"""
Config Service — FastAPI Application

Control plane for the self-learning agents platform.
Manages teams, channels, tokens, knowledge CRUD, and analytics.
"""

import uuid

import structlog
from fastapi import FastAPI, Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from src.api.routes.analytics import router as analytics_router
from src.api.routes.channels import router as channels_router
from src.api.routes.config import router as config_router
from src.api.routes.installations import router as installations_router
from src.api.routes.knowledge import router as knowledge_router
from src.api.routes.teaching import router as teaching_router
from src.api.routes.integrations import router as integrations_router
from src.api.routes.oauth import router as oauth_router
from src.api.routes.tokens import router as tokens_router
from src.db.database import engine

logger = structlog.get_logger(__name__)


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Propagate or generate X-Request-ID for distributed tracing."""

    async def dispatch(self, request: Request, call_next):
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        structlog.contextvars.bind_contextvars(request_id=request_id)

        response: Response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response


def create_app() -> FastAPI:
    app = FastAPI(
        title="Self-Learning Agents Config Service",
        version="0.1.0",
    )

    app.add_middleware(RequestIDMiddleware)

    @app.on_event("startup")
    async def startup():
        from sqlalchemy import text

        from src.core.seed import seed_defaults
        from src.db.database import async_session_factory, engine
        from src.db.models import Base

        async with engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            await conn.run_sync(Base.metadata.create_all)

        async with async_session_factory() as session:
            await seed_defaults(session)

        logger.info("startup_complete")

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    app.include_router(config_router, prefix="/api/v1/config", tags=["config"])
    app.include_router(channels_router, prefix="/api/v1/channels", tags=["channels"])
    app.include_router(tokens_router, prefix="/api/v1/tokens", tags=["tokens"])
    app.include_router(knowledge_router, prefix="/api/v1/knowledge", tags=["knowledge"])
    app.include_router(teaching_router, prefix="/api/v1/teaching", tags=["teaching"])
    app.include_router(analytics_router, prefix="/api/v1/analytics", tags=["analytics"])
    app.include_router(
        integrations_router, prefix="/api/v1/integrations", tags=["integrations"]
    )
    app.include_router(
        oauth_router, prefix="/api/v1/oauth", tags=["oauth"]
    )
    app.include_router(
        installations_router, prefix="/api/v1/installations", tags=["installations"]
    )

    @app.on_event("shutdown")
    async def shutdown():
        await engine.dispose()

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    from src.core.settings import settings

    uvicorn.run(app, host=settings.host, port=settings.port)
