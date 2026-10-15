from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.budget.router import router as budget_router
from app.consumption.router import router as consumption_router
from app.core.config import settings
from app.identity.router import router as identity_router


def create_app() -> FastAPI:
    app = FastAPI(title="予算 API", version="0.1.0")
    app.add_middleware(CORSMiddleware, allow_origins=settings.allowed_origins,
                       allow_credentials=True, allow_methods=["GET", "POST", "PUT", "DELETE"],
                       allow_headers=["Content-Type"])
    app.include_router(identity_router)
    app.include_router(consumption_router)
    app.include_router(budget_router)

    @app.get("/api/v1/health", tags=["system"])
    async def health():
        return {"status": "ok"}

    return app


app = create_app()
