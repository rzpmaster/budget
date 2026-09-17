"""Local session authentication; sessions and passwords are stored only as hashes."""
import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, ForeignKey, String, inspect, select, text
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.config import settings
from app.database import Base, get_db
from app.models import Category, Organization, uuid_str

router = APIRouter(prefix="/api/v1/auth")


class User(Base):
    __tablename__ = 'accounts'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(256))


class Membership(Base):
    __tablename__ = 'memberships'
    user_id: Mapped[str] = mapped_column(ForeignKey('accounts.id'), primary_key=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey('organizations.id'), primary_key=True)
    role: Mapped[str] = mapped_column(String(20), default='member')


class Invitation(Base):
    __tablename__ = 'invitations'
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey('organizations.id'))
    email: Mapped[str] = mapped_column(String(254))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


def migrate_legacy_accounts(db: Session):
    if not inspect(db.get_bind()).has_table('users'):
        return
    for row in db.execute(text('SELECT id, email, password_hash, organization_id, role FROM users')).mappings():
        if not db.get(User, row['id']):
            db.add(User(id=row['id'], email=row['email'], password_hash=row['password_hash']))
            db.flush()
            db.add(Membership(user_id=row['id'], organization_id=row['organization_id'], role=row['role']))
    db.commit()


class LoginSession(Base):
    __tablename__ = 'account_sessions'
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey('accounts.id'))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=12, max_length=200)


def password_hash(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 600_000).hex()
    return f'{salt}:{digest}'


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get('yusuan_session', '')
    session = db.get(LoginSession, hashlib.sha256(token.encode()).hexdigest())
    if not session or session.expires_at.replace(tzinfo=UTC) < datetime.now(UTC):
        raise HTTPException(401, '请先登录')
    user = db.get(User, session.user_id)
    if not user:
        raise HTTPException(401, '会话已失效')
    if request.method not in ('GET','HEAD','OPTIONS'):
        origin = request.headers.get('origin')
        if origin and origin not in settings.cors_origins:
            raise HTTPException(403, '请求来源不被允许')
    return user


def issue_session(user: User, response: Response, db: Session):
    token = secrets.token_urlsafe(32)
    db.add(LoginSession(token_hash=hashlib.sha256(token.encode()).hexdigest(), user_id=user.id,
                        expires_at=datetime.now(UTC)+timedelta(hours=12)))
    db.commit()
    response.set_cookie('yusuan_session',token,httponly=True,samesite='lax',max_age=43200,
                        secure=settings.secure_cookies)
    return {'email':user.email}


@router.get('/status')
def status(db: Session = Depends(get_db)):
    return {'needs_setup':db.scalar(select(User.id).limit(1)) is None}


@router.post('/register')
def setup(payload: Credentials, response: Response, db: Session = Depends(get_db)):
    if db.scalar(select(User.id).where(User.email == payload.email.strip().lower())):
        raise HTTPException(409, '该邮箱已注册，请登录')
    user = User(email=payload.email.strip().lower(),
                password_hash=password_hash(payload.password))
    db.add(user)
    db.flush()
    return issue_session(user,response,db)


@router.post('/login')
def login(payload: Credentials, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email==payload.email.strip().lower()))
    if not user or not hmac.compare_digest(user.password_hash,
                         password_hash(payload.password,user.password_hash.split(':')[0])):
        raise HTTPException(401, '邮箱或密码不正确')
    return issue_session(user,response,db)


@router.get('/me')
def me(user: User = Depends(current_user)):
    return {'email':user.email}


def current_membership(request: Request, user: User = Depends(current_user),
                       db: Session = Depends(get_db)) -> Membership:
    member = db.get(Membership, (user.id, request.headers.get('X-Organization-Id', '')))
    if not member:
        raise HTTPException(403, '请选择你已加入的家庭或组织')
    return member


class OrganizationInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)


@router.get('/organizations')
def organizations(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return [{'id': org.id, 'name': org.name, 'role': member.role}
            for org, member in db.execute(select(Organization, Membership).join(
                Membership, Membership.organization_id == Organization.id
            ).where(Membership.user_id == user.id))]


@router.post('/organizations', status_code=201)
def create_organization(payload: OrganizationInput, user: User = Depends(current_user),
                        db: Session = Depends(get_db)):
    if not payload.name.strip():
        raise HTTPException(422, '名称不能为空')
    org = Organization(name=payload.name.strip())
    db.add(org)
    db.flush()
    db.add(Membership(user_id=user.id, organization_id=org.id, role='admin'))
    for name in ['餐饮', '娱乐', '房租水电', '交通', '未分类']:
        db.add(Category(organization_id=org.id, name=name))
    db.commit()
    return {'id':org.id, 'name':org.name, 'role':'admin'}


class InviteInput(BaseModel):
    email: str = Field(min_length=3, max_length=254)


@router.post('/invitations')
def invite(payload: InviteInput, member: Membership = Depends(current_membership),
           db: Session = Depends(get_db)):
    if member.role != 'admin':
        raise HTTPException(403, '只有该组织管理员可以邀请成员')
    token = secrets.token_urlsafe(32)
    db.add(Invitation(token_hash=hashlib.sha256(token.encode()).hexdigest(),
                      organization_id=member.organization_id, email=payload.email.strip().lower(),
                      expires_at=datetime.now(UTC)+timedelta(days=7)))
    db.commit()
    return {'token':token}


class AcceptInput(BaseModel):
    token: str = Field(min_length=20, max_length=200)


@router.post('/invitations/accept')
def accept(payload: AcceptInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    invitation = db.get(Invitation, hashlib.sha256(payload.token.encode()).hexdigest())
    if not invitation or invitation.email != user.email or invitation.expires_at.replace(tzinfo=UTC) < datetime.now(UTC):
        raise HTTPException(400, '邀请码无效、已过期或与登录邮箱不符')
    if not db.get(Membership, (user.id, invitation.organization_id)):
        db.add(Membership(user_id=user.id, organization_id=invitation.organization_id))
    db.delete(invitation)
    db.commit()
    return {'status':'joined'}


@router.post('/logout')
def logout(request: Request, response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    token = request.cookies.get('yusuan_session','')
    session = db.get(LoginSession,hashlib.sha256(token.encode()).hexdigest())
    if session:
        db.delete(session)
        db.commit()
    response.delete_cookie('yusuan_session')
    return {'status':'ok'}
