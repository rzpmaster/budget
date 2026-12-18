"""Deployment controls for the two GHCR images, independent of ledger roles."""

import json
import logging
import re
import threading
from typing import Annotated
from urllib.request import Request, urlopen

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.audit import record
from app.core.config import settings
from app.core.database import get_db
from app.identity.access import deployment_admin
from app.identity.models import Membership

router = APIRouter(prefix="/api/v1/organizations/{organization_id}/system/update", tags=["deployment"])
DeploymentAdmin = Annotated[Membership, Depends(deployment_admin)]
Database = Annotated[Session, Depends(get_db)]
log = logging.getLogger(__name__)
REVISION = r"^[a-f0-9]{40}$"
_lock = threading.Lock()
_failed_version: str | None = None


class UpdateRequest(BaseModel):
    version: str = Field(pattern=REVISION)


def _read_json(url: str, headers: dict[str, str]) -> dict:
    with urlopen(Request(url, headers=headers), timeout=5) as response:
        value = json.load(response)
    if not isinstance(value, dict):
        raise TypeError("Invalid registry response")
    return value


def _revision(image: str) -> str:
    if not re.fullmatch(r"ghcr\.io/[a-z0-9._-]+/[a-z0-9._-]+", image):
        raise ValueError("Expected a GHCR repository")
    repository = image.removeprefix("ghcr.io/")
    auth = _read_json(
        f"https://ghcr.io/token?service=ghcr.io&scope=repository:{repository}:pull", {}
    )
    index = _read_json(f"https://ghcr.io/v2/{repository}/manifests/latest", {
        "Authorization": f"Bearer {auth['token']}",
        "Accept": "application/vnd.oci.image.index.v1+json",
    })
    version = index["annotations"]["org.opencontainers.image.revision"]
    if not re.fullmatch(REVISION, version):
        raise ValueError("Missing release revision")
    return version


def available_release() -> str:
    if not settings.updater_url or not settings.updater_token or settings.image_tag != "latest":
        raise HTTPException(503, "updates_disabled")
    try:
        api = _revision(settings.api_image)
        web = _revision(settings.web_image)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        log.warning("Cannot read release metadata: %s", type(exc).__name__)
        raise HTTPException(502, "registry_unavailable") from None
    if api != web:
        raise HTTPException(409, "release_incomplete")
    return api


def running_web_version() -> str:
    try:
        version = _read_json("http://web:3000/build-info.json", {})["version"]
        if not re.fullmatch(REVISION, version):
            raise ValueError("Invalid web version")
        return version
    except (OSError, ValueError, TypeError, KeyError):
        raise HTTPException(502, "web_unavailable") from None


@router.get("")
def check_update(actor: DeploymentAdmin):
    return {"version": available_release(), "api_version": settings.app_version,
            "web_version": running_web_version()}


@router.get("/status")
def update_status(actor: DeploymentAdmin):
    return {"api_version": settings.app_version, "failed_version": _failed_version,
            "updating": _lock.locked()}


def trigger_container_update(version: str) -> None:
    global _failed_version
    try:
        request = Request(settings.updater_url, method="POST", headers={
            "Authorization": f"Bearer {settings.updater_token.get_secret_value()}",
        })
        # Watchtower may stop this process before returning. Only the running
        # release IDs can confirm success after the containers come back.
        with urlopen(request, timeout=180):
            pass
    except (OSError, ValueError) as exc:
        log.error("Updater request failed: %s", type(exc).__name__)
        _failed_version = version
    finally:
        _lock.release()


@router.post("", status_code=202)
def update_application(payload: UpdateRequest, background_tasks: BackgroundTasks,
                       actor: DeploymentAdmin, db: Database):
    global _failed_version
    if not _lock.acquire(blocking=False):
        raise HTTPException(409, "update_in_progress")
    try:
        if available_release() != payload.version:
            raise HTTPException(409, "release_changed")
        if settings.app_version == payload.version and running_web_version() == payload.version:
            raise HTTPException(409, "already_current")
        record(db, actor.organization_id, actor.user_id, actor.organization_id, "system.update",
               after=payload.model_dump_json())
        db.commit()
        _failed_version = None
        background_tasks.add_task(trigger_container_update, payload.version)
    except Exception:
        _lock.release()
        raise
    return {"status": "updating", "version": payload.version}
