import json
from datetime import UTC, date, datetime
from decimal import Decimal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, inspect, select, text
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.database import Base, engine, get_db
from app.models import (
    AnnualPlan,
    AuditLog,
    BudgetProject,
    Category,
    MonthlyAllocation,
    MonthlyBudgetRule,
    Organization,
    PlanItem,
    Transaction,
    TransactionType,
)
from app.schemas import (
    AllocationInput,
    AnnualPlanCreate,
    AnnualPlanOverview,
    AnnualPlanRead,
    BudgetAdjustmentInput,
    BudgetProjectCreate,
    BudgetProjectRead,
    CategoryCreate,
    CategoryRead,
    ExecutionOverview,
    MonthlyBudgetCreate,
    MonthlyBudgetRead,
    PlanItemCreateRequest,
    PlanItemRead,
    PlanItemReorder,
    PlanItemUpdate,
    TransactionCreate,
    TransactionRead,
    TransactionUpdate,
)
from app.security import Membership, current_membership, migrate_legacy_accounts
from app.security import router as auth_router
from app.services import annual_plan_overview, execution_overview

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
    if engine.dialect.name == "sqlite":
        columns = {column["name"] for column in inspect(engine).get_columns("transactions")}
        if "plan_item_id" not in columns:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE transactions ADD COLUMN plan_item_id VARCHAR(36)"))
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
    if payload.plan_item_id:
        plan_item = db.scalar(select(PlanItem).join(AnnualPlan).where(
            PlanItem.id == payload.plan_item_id,
            AnnualPlan.organization_id == organization_id,
        ))
        if not plan_item:
            raise HTTPException(status_code=404, detail="计划项不存在")
        if db.scalar(select(PlanItem.id).where(PlanItem.parent_id == plan_item.id)):
            raise HTTPException(status_code=422, detail="消费只能归入叶子计划项")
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
    if payload.plan_item_id:
        plan_item = db.scalar(select(PlanItem).join(AnnualPlan).where(
            PlanItem.id == payload.plan_item_id,
            AnnualPlan.organization_id == organization_id,
        ))
        if not plan_item or db.scalar(select(PlanItem.id).where(PlanItem.parent_id == plan_item.id)):
            raise HTTPException(422, "计划项不存在或不是叶子项")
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


@app.get("/api/v1/plans", response_model=list[AnnualPlanRead])
def list_plans(db: Session = Depends(get_db), organization_id: str = Depends(current_organization_id)):
    return db.scalars(select(AnnualPlan).options(
        selectinload(AnnualPlan.items).selectinload(PlanItem.allocations)
    ).where(AnnualPlan.organization_id == organization_id).order_by(AnnualPlan.year.desc())).all()


@app.post("/api/v1/plans", response_model=AnnualPlanRead, status_code=status.HTTP_201_CREATED)
def create_plan(payload: AnnualPlanCreate, db: Session = Depends(get_db),
                organization_id: str = Depends(current_organization_id)):
    if db.scalar(select(AnnualPlan.id).where(AnnualPlan.organization_id == organization_id,
                                             AnnualPlan.year == payload.year)):
        raise HTTPException(409, "该年度已有 Plan")
    plan = AnnualPlan(organization_id=organization_id, **payload.model_dump())
    db.add(plan); db.commit(); db.refresh(plan)
    return plan


@app.post("/api/v1/plans/{plan_id}/items", response_model=PlanItemRead,
          status_code=status.HTTP_201_CREATED)
def create_plan_item(plan_id: str, payload: PlanItemCreateRequest, db: Session = Depends(get_db),
                     organization_id: str = Depends(current_organization_id)):
    plan = db.scalar(select(AnnualPlan).where(AnnualPlan.id == plan_id,
                                              AnnualPlan.organization_id == organization_id))
    if not plan:
        raise HTTPException(404, "Plan 不存在")
    if plan.status.value == "archived":
        raise HTTPException(409, "已归档 Plan 不能修改计划")
    if payload.parent_id:
        parent = db.scalar(select(PlanItem).where(PlanItem.id == payload.parent_id,
                                                  PlanItem.annual_plan_id == plan_id))
        if not parent or parent.parent_id:
            raise HTTPException(422, "计划项最多两层")
        children_total = db.scalar(select(func.coalesce(func.sum(PlanItem.total_amount), 0)).where(
            PlanItem.parent_id == parent.id
        ))
        if (Decimal(parent.total_amount) > 0
                and Decimal(children_total) + payload.total_amount > Decimal(parent.total_amount)):
            raise HTTPException(422, "子项预算合计不能超过父项目总额")
    month_numbers = [allocation.month for allocation in payload.allocations]
    if len(month_numbers) != len(set(month_numbers)):
        raise HTTPException(422, "同一个月份不能重复设置预算")
    if sum((allocation.amount for allocation in payload.allocations), Decimal(0)) > payload.total_amount:
        raise HTTPException(422, "月份预算合计不能超过项目总额")
    item = PlanItem(
        annual_plan_id=plan_id,
        **payload.model_dump(exclude={"allocations"}),
    )
    db.add(item)
    db.flush()
    for allocation in payload.allocations:
        db.add(MonthlyAllocation(plan_item_id=item.id, **allocation.model_dump()))
    db.commit()
    return db.scalar(
        select(PlanItem)
        .options(selectinload(PlanItem.allocations))
        .where(PlanItem.id == item.id)
    )
    return item


@app.put("/api/v1/plan-items/{item_id}/allocations", response_model=PlanItemRead)
def set_allocations(item_id: str, payload: list[AllocationInput], db: Session = Depends(get_db),
                    organization_id: str = Depends(current_organization_id)):
    item = db.scalar(select(PlanItem).options(selectinload(PlanItem.allocations)).join(AnnualPlan).where(
        PlanItem.id == item_id, AnnualPlan.organization_id == organization_id,
    ))
    if not item:
        raise HTTPException(404, "计划项不存在")
    if item.plan.status.value == "archived":
        raise HTTPException(409, "已归档 Plan 不能修改计划")
    if sum((value.amount for value in payload), Decimal(0)) > Decimal(item.total_amount):
        raise HTTPException(422, "月份安排合计不能超过项目总额")
    existing = {value.month: value for value in item.allocations}
    for value in payload:
        if value.month in existing:
            existing[value.month].amount = value.amount
        else:
            db.add(MonthlyAllocation(plan_item_id=item.id, **value.model_dump()))
    for month, allocation in existing.items():
        if month not in {value.month for value in payload}:
            db.delete(allocation)
    item.version += 1
    db.commit()
    return db.scalar(select(PlanItem).options(selectinload(PlanItem.allocations)).where(PlanItem.id == item.id))


@app.put("/api/v1/plan-items/{item_id}", response_model=PlanItemRead)
def update_plan_item(item_id: str, payload: PlanItemUpdate,
                     db: Session = Depends(get_db),
                     organization_id: str = Depends(current_organization_id)):
    item = db.scalar(select(PlanItem).options(selectinload(PlanItem.allocations)).join(AnnualPlan).where(
        PlanItem.id == item_id, AnnualPlan.organization_id == organization_id,
    ))
    if not item:
        raise HTTPException(404, "计划项不存在")
    if item.plan.status.value == "archived":
        raise HTTPException(409, "已归档 Plan 不能修改计划")
    if item.version != payload.version:
        raise HTTPException(409, "计划项已被修改，请刷新后重试")
    children_total = Decimal(db.scalar(select(func.coalesce(func.sum(PlanItem.total_amount), 0)).where(
        PlanItem.parent_id == item.id
    )))
    has_children = children_total > 0 or bool(db.scalar(select(PlanItem.id).where(PlanItem.parent_id == item.id)))
    if has_children and payload.total_amount < children_total:
        raise HTTPException(422, "父项目总额不能小于子项预算合计")
    if has_children and payload.parent_id:
        raise HTTPException(422, "包含子项的父计划项不能再归入其他父项")
    if payload.parent_id:
        if payload.parent_id == item.id:
            raise HTTPException(422, "计划项不能作为自己的父项")
        parent = db.scalar(select(PlanItem).where(
            PlanItem.id == payload.parent_id, PlanItem.annual_plan_id == item.annual_plan_id,
        ))
        if not parent or parent.parent_id:
            raise HTTPException(422, "计划项最多两层")
        siblings_total = Decimal(db.scalar(select(func.coalesce(func.sum(PlanItem.total_amount), 0)).where(
            PlanItem.parent_id == parent.id, PlanItem.id != item.id,
        )))
        if (Decimal(parent.total_amount) > 0
                and siblings_total + payload.total_amount > Decimal(parent.total_amount)):
            raise HTTPException(422, "子项预算合计不能超过父项目总额")
    replacement_allocations = payload.allocations
    if replacement_allocations is not None:
        month_numbers = [allocation.month for allocation in replacement_allocations]
        if len(month_numbers) != len(set(month_numbers)):
            raise HTTPException(422, "同一个月份不能重复设置预算")
    allocated = sum(
        (allocation.amount for allocation in replacement_allocations), Decimal(0)
    ) if replacement_allocations is not None else sum(
        (Decimal(value.amount) for value in item.allocations), Decimal(0)
    )
    if allocated > payload.total_amount:
        raise HTTPException(422, "新项目总额不能小于已安排月份合计")
    before = PlanItemRead.model_validate(item).model_dump_json()
    for key, value in payload.model_dump(exclude={"version", "allocations"}).items():
        setattr(item, key, value)
    if replacement_allocations is not None:
        for allocation in list(item.allocations):
            db.delete(allocation)
        db.flush()
        for allocation in replacement_allocations:
            db.add(MonthlyAllocation(plan_item_id=item.id, **allocation.model_dump()))
    item.version += 1
    db.add(AuditLog(organization_id=organization_id, entity_id=item.id,
                    action="plan_item.update", before_json=before,
                    after_json=payload.model_dump_json()))
    db.commit()
    return db.scalar(select(PlanItem).options(selectinload(PlanItem.allocations)).where(PlanItem.id == item.id))


@app.put("/api/v1/plans/{plan_id}/items/reorder", response_model=list[PlanItemRead])
def reorder_plan_items(plan_id: str, payload: PlanItemReorder,
                       db: Session = Depends(get_db),
                       organization_id: str = Depends(current_organization_id)):
    plan = db.scalar(select(AnnualPlan).where(
        AnnualPlan.id == plan_id, AnnualPlan.organization_id == organization_id,
    ))
    if not plan:
        raise HTTPException(404, "Plan 不存在")
    if plan.status.value == "archived":
        raise HTTPException(409, "已归档 Plan 不能调整排序")
    parent_ids = [group.parent_id for group in payload.groups]
    if len(parent_ids) != len(set(parent_ids)):
        raise HTTPException(422, "同一父项目不能重复出现在排序请求中")
    requested_ids = [item_id for group in payload.groups for item_id in group.item_ids]
    if not requested_ids:
        raise HTTPException(422, "排序列表不能为空")
    if len(requested_ids) != len(set(requested_ids)):
        raise HTTPException(422, "排序列表不能包含重复子项")
    parents = db.scalars(select(PlanItem).where(
        PlanItem.annual_plan_id == plan_id,
        PlanItem.id.in_(parent_ids),
        PlanItem.parent_id.is_(None),
    )).all()
    if len(parents) != len(parent_ids):
        raise HTTPException(422, "目标父项目无效")
    siblings = db.scalars(select(PlanItem).where(
        PlanItem.annual_plan_id == plan_id,
        PlanItem.parent_id.in_(parent_ids),
    )).all()
    sibling_by_id = {item.id: item for item in siblings}
    if set(requested_ids) != set(sibling_by_id):
        raise HTTPException(422, "排序列表必须包含涉及父项目的全部子项")
    parent_by_id = {item.id: item for item in parents}
    for group in payload.groups:
        group_total = sum((Decimal(sibling_by_id[item_id].total_amount) for item_id in group.item_ids), Decimal(0))
        parent_total = Decimal(parent_by_id[group.parent_id].total_amount)
        if parent_total > 0 and group_total > parent_total:
            raise HTTPException(422, f"移动后子项预算合计不能超过“{parent_by_id[group.parent_id].name}”总额")
    before = [{"id": item.id, "parent_id": item.parent_id, "sort_order": item.sort_order} for item in siblings]
    for group in payload.groups:
        for sort_order, item_id in enumerate(group.item_ids):
            item = sibling_by_id[item_id]
            item.parent_id = group.parent_id
            item.sort_order = sort_order
            item.version += 1
    db.add(AuditLog(
        organization_id=organization_id,
        entity_id=parent_ids[0],
        action="plan_item.reorder",
        before_json=json.dumps(before, ensure_ascii=False),
        after_json=payload.model_dump_json(),
    ))
    db.commit()
    updated = db.scalars(select(PlanItem).options(selectinload(PlanItem.allocations)).where(
        PlanItem.id.in_(requested_ids),
    )).all()
    updated_by_id = {item.id: item for item in updated}
    return [updated_by_id[item_id] for item_id in requested_ids]


@app.delete("/api/v1/plan-items/{item_id}")
def delete_plan_item(item_id: str, version: int = Query(ge=1),
                     db: Session = Depends(get_db),
                     organization_id: str = Depends(current_organization_id)):
    item = db.scalar(select(PlanItem).options(
        selectinload(PlanItem.children), selectinload(PlanItem.allocations)
    ).join(AnnualPlan).where(
        PlanItem.id == item_id, AnnualPlan.organization_id == organization_id,
    ))
    if not item:
        raise HTTPException(404, "计划项不存在")
    if item.plan.status.value == "archived":
        raise HTTPException(409, "已归档 Plan 不能删除计划项")
    if item.version != version:
        raise HTTPException(409, "计划项已被修改，请刷新后重试")
    target_ids = [item.id, *(child.id for child in item.children)]
    transaction_count = db.scalar(select(func.count()).select_from(Transaction).where(
        Transaction.plan_item_id.in_(target_ids)
    )) or 0
    if transaction_count:
        raise HTTPException(409, "计划项已有消费记录，不能删除；可修改名称或停止使用")
    snapshot = {
        "id": item.id, "name": item.name, "total_amount": str(item.total_amount),
        "children": [{"id": child.id, "name": child.name,
                      "total_amount": str(child.total_amount)} for child in item.children],
    }
    for child in list(item.children):
        db.delete(child)
    db.delete(item)
    db.add(AuditLog(organization_id=organization_id, entity_id=item.id,
                    action="plan_item.delete", before_json=json.dumps(snapshot, ensure_ascii=False)))
    db.commit()
    return {"status": "deleted"}


@app.get("/api/v1/plans/overview", response_model=AnnualPlanOverview)
def plan_overview(year: int = Query(ge=2000, le=2200), month: int = Query(ge=1, le=12),
                  db: Session = Depends(get_db),
                  organization_id: str = Depends(current_organization_id)):
    result = annual_plan_overview(db, organization_id, year, month)
    if not result:
        raise HTTPException(404, "该年度尚未创建 Plan")
    return result
