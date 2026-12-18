import hashlib
from datetime import UTC
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db, utc_now
from app.identity.models import LoginSession, Membership, Organization, User

COOKIE_NAME = "yusuan_session"


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def check_origin(request: Request) -> None:
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    origin = request.headers.get("origin")
    if origin and origin not in settings.allowed_origins:
        raise HTTPException(403, "请求来源不被允许")


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    check_origin(request)
    login = db.get(LoginSession, digest(request.cookies.get(COOKIE_NAME, "")))
    if not login or login.expires_at.replace(tzinfo=UTC) <= utc_now():
        raise HTTPException(401, "请先登录")
    user = db.get(User, login.user_id)
    if not user:
        raise HTTPException(401, "会话已失效")
    return user


def current_member(organization_id: str, user: User = Depends(current_user),
                   db: Session = Depends(get_db)) -> Membership:
    member = db.get(Membership, (organization_id, user.id))
    organization = db.get(Organization, organization_id)
    if not member or not organization or organization.deleted_at is not None:
        raise HTTPException(403, "无权访问此组织")
    return member


def administrator(member: Membership = Depends(current_member)) -> Membership:
    if member.role != "admin":
        raise HTTPException(403, "需要组织管理员权限")
    return member


def is_super_admin(user_id: str) -> bool:
    # Email addresses are not verified at registration. Only configured account IDs count.
    return bool(user_id) and user_id in {entry.strip() for entry in settings.super_admin_ids.split(",")}


def deployment_admin(member: Annotated[Membership, Depends(current_member)]) -> Membership:
    if not is_super_admin(member.user_id):
        raise HTTPException(403, "仅超级管理员可以更新应用")
    return member


def can_edit_consumption(member: Membership, creator_id: str) -> bool:
    return (member.role == "admin" or member.user_id == creator_id
            or member.consumption_access == "edit")
