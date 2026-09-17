from datetime import UTC, date, datetime
from decimal import Decimal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.database import Base, engine, get_db
from app.models import (
    AuditLog,
    BudgetProject,
    Category,
    MonthlyBudgetRule,
    Organization,
    Transaction,
    TransactionType,
)
from app.schemas import (
    BudgetAdjustmentInput,
    BudgetProjectCreate,
    BudgetProjectRead,
    CategoryCreate,
    CategoryRead,
    ExecutionOverview,
    MonthlyBudgetCreate,
    MonthlyBudgetRead,
    TransactionCreate,
    TransactionRead,
    TransactionUpdate,
)
from app.security import Membership, current_membership, migrate_legacy_accounts
from app.security import router as auth_router
from app.services import execution_overview

app = FastAPI(title=settings.app_name, version="0.1.0")
app.include_router(auth_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup() -> None:
    Base.metadata.create_all(engine)
    with next(get_db()) as db:
        migrate_legacy_accounts(db)
        if not settings.seed_demo_data:
            return
        organization = db.scalar(select(Organization))
        if not organization:
            organization = Organization(name="我的家庭")
            db.add(organization)
            db.flush()
            for name, color, icon in [
                ("餐饮", "#d65a3a", "utensils"),
                ("娱乐", "#395f6b", "sparkles"),
                ("房租水电", "#d5a33f", "house"),
                ("交通", "#75826a", "train"),
                ("未分类", "#9f9a90", "circle-help"),
            ]:
                db.add(Category(organization_id=organization.id, name=name, color=color, icon=icon))
            db.commit()
        if not settings.seed_demo_data:
            return
        categories = {
            item.name: item
            for item in db.scalars(
                select(Category).where(Category.organization_id == organization.id)
            ).all()
        }
        if not db.scalar(
            select(MonthlyBudgetRule.id).where(
                MonthlyBudgetRule.organization_id == organization.id
            )
        ):
            for name, amount in [("餐饮", 2400), ("房租水电", 5200), ("娱乐", 800), ("交通", 600)]:
                db.add(
                    MonthlyBudgetRule(
                        organization_id=organization.id,
                        category_id=categories[name].id,
                        base_amount=Decimal(amount),
                        effective_from_month=date(2026, 1, 1),
                    )
                )
        if not db.scalar(
            select(BudgetProject.id).where(BudgetProject.organization_id == organization.id)
        ):
            db.add_all(
                [
                    BudgetProject(
                        organization_id=organization.id,
                        name="秋日川西",
                        description="十月双人旅行",
                        amount=Decimal(12000),
                        planned_start_date=date(2026, 10, 1),
                    ),
                    BudgetProject(
                        organization_id=organization.id,
                        name="书房焕新",
                        description="跨月家居项目",
                        amount=Decimal(6500),
                    ),
                ]
            )
        if not db.scalar(select(Transaction.id).where(Transaction.organization_id == organization.id)):
            for merchant, category, amount, day in [
                ("山野小馆", "餐饮", 168, 17),
                ("城市电力", "房租水电", 326, 16),
                ("银幕电影", "娱乐", 98, 15),
                ("地铁出行", "交通", 6, 17),
            ]:
                db.add(
                    Transaction(
                        organization_id=organization.id,
                        transaction_at=date(2026, 9, day),
                        merchant_name=merchant,
                        amount=Decimal(amount),
                        transaction_type=TransactionType.expense,
                        category_id=categories[category].id,
                    )
                )
        db.commit()


def current_organization_id(request: Request, user: Membership = Depends(current_membership)) -> str:
    if (request.method not in ('GET', 'HEAD', 'OPTIONS')
            and '/transactions' not in request.url.path and user.role != 'admin'):
        raise HTTPException(403, '此操作需要管理员权限')
    return user.organization_id


@app.get("/api/v1/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/v1/categories", response_model=list[CategoryRead])
def list_categories(
    db: Session = Depends(get_db), organization_id: str = Depends(current_organization_id)
):
    return db.scalars(
        select(Category).where(Category.organization_id == organization_id).order_by(Category.name)
    ).all()


@app.post("/api/v1/categories", response_model=CategoryRead, status_code=status.HTTP_201_CREATED)
def create_category(
    payload: CategoryCreate,
    db: Session = Depends(get_db),
    organization_id: str = Depends(current_organization_id),
):
    category = Category(organization_id=organization_id, **payload.model_dump())
    if db.scalar(select(Category.id).where(Category.organization_id == organization_id,
                                           Category.name == payload.name)):
        raise HTTPException(409, '分类名称已存在')
    db.add(category)
    db.commit()
    db.refresh(category)
    return category


@app.get("/api/v1/transactions", response_model=list[TransactionRead])
def list_transactions(
    db: Session = Depends(get_db), organization_id: str = Depends(current_organization_id)
):
    return db.scalars(
        select(Transaction)
        .options(selectinload(Transaction.category))
        .where(Transaction.organization_id == organization_id, Transaction.deleted_at.is_(None))
        .order_by(Transaction.transaction_at.desc())
    ).all()


@app.post("/api/v1/transactions", response_model=TransactionRead, status_code=status.HTTP_201_CREATED)
def create_transaction(
    payload: TransactionCreate,
    db: Session = Depends(get_db),
    organization_id: str = Depends(current_organization_id),
):
    category = db.get(Category, payload.category_id)
    if not category or category.organization_id != organization_id:
        raise HTTPException(status_code=404, detail="消费分类不存在")
    if payload.budget_project_id:
        project = db.scalar(select(BudgetProject).where(
            BudgetProject.id == payload.budget_project_id,
            BudgetProject.organization_id == organization_id,
        ))
        if not project:
            raise HTTPException(status_code=404, detail="项目不存在")
        if project.currency != payload.currency:
            raise HTTPException(status_code=422, detail="消费币种与预算币种不一致")
    transaction = Transaction(organization_id=organization_id, **payload.model_dump())
    db.add(transaction)
    db.flush()
    db.add(AuditLog(organization_id=organization_id, entity_id=transaction.id,
                    action="transaction.create", after_json=payload.model_dump_json()))
    db.commit()
    return db.scalar(
        select(Transaction)
        .options(selectinload(Transaction.category))
        .where(Transaction.id == transaction.id)
    )


@app.put("/api/v1/transactions/{transaction_id}", response_model=TransactionRead)
def update_transaction(transaction_id: str, payload: TransactionUpdate,
                       db: Session = Depends(get_db),
                       organization_id: str = Depends(current_organization_id)):
    item = db.scalar(select(Transaction).where(Transaction.id == transaction_id,
                     Transaction.organization_id == organization_id, Transaction.deleted_at.is_(None)))
    if not item:
        raise HTTPException(404, "消费不存在")
    if item.version != payload.version:
        raise HTTPException(409, "消费已被修改，请刷新后重试")
    category = db.scalar(select(Category).where(Category.id == payload.category_id,
                         Category.organization_id == organization_id))
    if not category:
        raise HTTPException(404, "分类不存在")
    if payload.budget_project_id:
        project = db.scalar(select(BudgetProject).where(BudgetProject.id == payload.budget_project_id,
                            BudgetProject.organization_id == organization_id))
        if not project or project.currency != payload.currency:
            raise HTTPException(422, "项目不存在或币种不一致")
    before = TransactionRead.model_validate(item).model_dump_json()
    for key, value in payload.model_dump(exclude={"version"}).items():
        setattr(item, key, value)
    item.version += 1
    db.add(AuditLog(organization_id=organization_id, entity_id=item.id,
                   action="transaction.update", before_json=before,
                   after_json=payload.model_dump_json()))
    db.commit()
    db.refresh(item)
    return item


@app.delete("/api/v1/transactions/{transaction_id}")
def delete_transaction(transaction_id: str, version: int = Query(ge=1),
                       db: Session = Depends(get_db),
                       organization_id: str = Depends(current_organization_id)):
    item = db.scalar(select(Transaction).where(Transaction.id == transaction_id,
                     Transaction.organization_id == organization_id, Transaction.deleted_at.is_(None)))
    if not item:
        raise HTTPException(404, "消费不存在")
    if item.version != version:
        raise HTTPException(409, "消费已被修改，请刷新后重试")
    before = TransactionRead.model_validate(item).model_dump_json()
    item.deleted_at = datetime.now(UTC)
    item.version += 1
    db.add(AuditLog(organization_id=organization_id, entity_id=item.id,
                   action="transaction.delete", before_json=before))
    db.commit()
    return {"status": "deleted"}


@app.get("/api/v1/budget-projects", response_model=list[BudgetProjectRead])
def list_projects(
    db: Session = Depends(get_db), organization_id: str = Depends(current_organization_id)
):
    return db.scalars(
        select(BudgetProject)
        .where(BudgetProject.organization_id == organization_id)
        .order_by(BudgetProject.name)
    ).all()


@app.post(
    "/api/v1/budget-projects",
    response_model=BudgetProjectRead,
    status_code=status.HTTP_201_CREATED,
)
def create_project(
    payload: BudgetProjectCreate,
    db: Session = Depends(get_db),
    organization_id: str = Depends(current_organization_id),
):
    project = BudgetProject(organization_id=organization_id, **payload.model_dump())
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


@app.put("/api/v1/budget-projects/{project_id}/amount", response_model=BudgetProjectRead)
def adjust_project(project_id: str, payload: BudgetAdjustmentInput,
                   db: Session = Depends(get_db),
                   organization_id: str = Depends(current_organization_id)):
    project = db.scalar(select(BudgetProject).where(BudgetProject.id == project_id,
                        BudgetProject.organization_id == organization_id))
    if not project:
        raise HTTPException(404, "项目不存在")
    if project.version != payload.version:
        raise HTTPException(409, "预算已被修改，请刷新后重试")
    before = BudgetProjectRead.model_validate(project).model_dump_json()
    project.amount = payload.amount
    project.version += 1
    db.add(AuditLog(organization_id=organization_id, entity_id=project.id,
                   action="budget.adjust", before_json=before,
                   after_json=payload.model_dump_json()))
    db.commit()
    db.refresh(project)
    return project


@app.get("/api/v1/audit-logs")
def audit_logs(db: Session = Depends(get_db),
               organization_id: str = Depends(current_organization_id)):
    return db.scalars(select(AuditLog).where(AuditLog.organization_id == organization_id)
                      .order_by(AuditLog.created_at.desc()).limit(200)).all()


@app.get("/api/v1/monthly-budgets", response_model=list[MonthlyBudgetRead])
def list_monthly_budgets(
    db: Session = Depends(get_db), organization_id: str = Depends(current_organization_id)
):
    return db.scalars(
        select(MonthlyBudgetRule)
        .options(selectinload(MonthlyBudgetRule.category))
        .where(MonthlyBudgetRule.organization_id == organization_id)
    ).all()


@app.post(
    "/api/v1/monthly-budgets",
    response_model=MonthlyBudgetRead,
    status_code=status.HTTP_201_CREATED,
)
def create_monthly_budget(
    payload: MonthlyBudgetCreate,
    db: Session = Depends(get_db),
    organization_id: str = Depends(current_organization_id),
):
    category = db.get(Category, payload.category_id)
    if not category or category.organization_id != organization_id:
        raise HTTPException(status_code=404, detail="消费分类不存在")
    rule = MonthlyBudgetRule(organization_id=organization_id, **payload.model_dump())
    if db.scalar(select(MonthlyBudgetRule.id).where(
        MonthlyBudgetRule.organization_id == organization_id,
        MonthlyBudgetRule.category_id == payload.category_id,
    )):
        raise HTTPException(status_code=409, detail="该分类已有月度预算")
    db.add(rule)
    db.commit()
    return db.scalar(
        select(MonthlyBudgetRule)
        .options(selectinload(MonthlyBudgetRule.category))
        .where(MonthlyBudgetRule.id == rule.id)
    )


@app.get("/api/v1/budget-execution/overview", response_model=ExecutionOverview)
def overview(
    year: int | None = Query(default=None, ge=2000, le=2200),
    month: int | None = Query(default=None, ge=1, le=12),
    db: Session = Depends(get_db),
    organization_id: str = Depends(current_organization_id),
):
    today = datetime.now(UTC).date()
    return execution_overview(db, organization_id, year or today.year, month or today.month)
