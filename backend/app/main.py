from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager, suppress
import asyncio

from app.analysis.router import router as analysis_router
from app.budget.router import router as budget_router
from app.consumption.router import router as consumption_router
from app.consumption.automatic import router as automatic_router
from app.consumption.mailbox import router as mailbox_router
from app.consumption.mail_parsing import router as mail_parsing_router
from app.consumption.mailbox_jobs import scheduler
from app.distribution.router import router as distribution_router
from app.distribution.service import reconcile_consumption
from app.core.config import settings
from app.identity.router import router as identity_router
from app.identity.updates import router as updates_router


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        task = asyncio.create_task(scheduler())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(title="予算 API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=settings.allowed_origins,
                       allow_credentials=True, allow_methods=["GET", "POST", "PUT", "DELETE"],
                       allow_headers=["Content-Type"])
    app.include_router(identity_router)
    app.include_router(updates_router)
    app.include_router(consumption_router)
    app.include_router(mailbox_router)
    app.include_router(automatic_router)
    app.include_router(mail_parsing_router)
    app.include_router(budget_router)
    app.include_router(distribution_router)
    app.include_router(analysis_router)
    app.state.consumption_observer = reconcile_consumption

    @app.get("/api/v1/health", tags=["system"])
    async def health():
        return {"status": "ok"}

    return app


app = create_app()
