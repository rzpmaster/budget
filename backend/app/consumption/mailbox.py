"""Organization-scoped QQ mailbox configuration; fetching/parsing is a separate increment."""
from pathlib import Path
import os
import re

from cryptography.fernet import Fernet
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, SecretStr, field_validator
from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.audit import record
from app.core.config import settings
from app.core.database import Base, get_db
from app.identity.access import administrator
from app.identity.models import Membership


class MailboxConnection(Base):
    __tablename__ = "mailbox_connections"
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    email: Mapped[str] = mapped_column(String(254))
    encrypted_code: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(default=1)


def cipher() -> Fernet:
    configured = os.environ.get("MAILBOX_ENCRYPTION_KEY") or (
        settings.mailbox_encryption_key.get_secret_value() if settings.mailbox_encryption_key else None
    )
    if configured:
        return Fernet(configured.encode())
    # Persist independently of the database; never return or commit the key.
    path = Path(__file__).resolve().parents[2] / ".mailbox.key"
    try:
        with path.open("xb") as handle:
            os.chmod(path, 0o600)
            handle.write(Fernet.generate_key())
    except FileExistsError:
        pass
    return Fernet(path.read_bytes())


class MailboxInput(BaseModel):
    email: str = Field(max_length=254)
    authorization_code: SecretStr | None = None
    version: int = Field(ge=0)

    @field_validator("email")
    @classmethod
    def qq_address(cls, value: str) -> str:
        value = value.strip().lower()
        if not re.fullmatch(r"[a-z0-9._+-]+@qq\.com", value):
            raise ValueError("请输入 QQ 邮箱地址（@qq.com）")
        return value

router = APIRouter(prefix="/api/v1/organizations/{organization_id}/mailbox", tags=["mailbox"])


def public(connection: MailboxConnection | None):
    return {"email": connection.email if connection else "", "configured": bool(connection),
            "version": connection.version if connection else 0,
            "host": "imap.qq.com", "port": 993, "tls": True,
            "status": "configured_unverified" if connection else "not_configured",
            "sync_available": False}


@router.get("")
def read_mailbox(actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    return public(db.get(MailboxConnection, actor.organization_id))


@router.put("")
def save_mailbox(payload: MailboxInput, actor: Membership = Depends(administrator),
                 db: Session = Depends(get_db)):
    from sqlalchemy import update

    connection = db.get(MailboxConnection, actor.organization_id)
    code = payload.authorization_code.get_secret_value().strip() if payload.authorization_code else ""
    if code and not 8 <= len(code) <= 256:
        raise HTTPException(422, "请填写有效的独立邮箱授权码")
    if not connection and not code:
        raise HTTPException(422, "首次配置必须填写邮箱授权码")
    if connection and connection.email != payload.email and not code:
        raise HTTPException(422, "更换邮箱时必须重新填写授权码")
    values = {"email": payload.email}
    if code:
        values["encrypted_code"] = cipher().encrypt(code.encode()).decode()
    if connection:
        result = db.execute(update(MailboxConnection).where(
            MailboxConnection.organization_id == actor.organization_id,
            MailboxConnection.version == payload.version,
        ).values(**values, version=payload.version + 1))
        if result.rowcount != 1:
            raise HTTPException(409, "邮箱配置已更新，请刷新后重试")
    else:
        if payload.version != 0:
            raise HTTPException(409, "邮箱配置已变化，请刷新后重试")
        from sqlalchemy.exc import IntegrityError
        connection = MailboxConnection(organization_id=actor.organization_id, **values)
        db.add(connection)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "邮箱配置已更新，请刷新后重试") from None
    record(db, actor.organization_id, actor.user_id, actor.organization_id, "mailbox.configure")
    db.commit()
    return public(db.get(MailboxConnection, actor.organization_id))
