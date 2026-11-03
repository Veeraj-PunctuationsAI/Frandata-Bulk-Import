"""
app/main.py
────────────
FastAPI application factory with:
  - Startup: DB seeding, local upload dir
  - CORS, global exception handlers
  - All API routers registered under /api/v1
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

import structlog
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.logging import configure_logging
from app.api.v1.router import api_router

configure_logging()
logger = structlog.get_logger(__name__)


# ── Lifespan (startup / shutdown) ─────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("app.starting", env=settings.APP_ENV, use_local=settings.USE_LOCAL)

    # ── Ensure local upload directory exists ──────────────────────────────
    if settings.USE_LOCAL:
        Path(settings.LOCAL_UPLOAD_DIR).mkdir(parents=True, exist_ok=True)
        logger.info("storage.local_dir_ready", path=settings.LOCAL_UPLOAD_DIR)

    # ── Seed database (SYNC now) ───────────────────────────────────────────
    from app.db.session import SessionLocal
    from app.db.seed import run_seed

    db = SessionLocal()
    try:
        run_seed(db)     # ✅ no await
        db.commit()      # ✅ sync
        logger.info("db.seeded")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    logger.info("app.ready", docs="/docs")
    yield

    # ── Shutdown ───────────────────────────────────────────────────────────
    from app.db.session import engine
    engine.dispose()   # ✅ sync
    logger.info("app.shutdown")


# ── App factory ────────────────────────────────────────────────────────────

def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.APP_NAME,
        version="1.0.0",
        description=(
            "Franchisee Import Tool API – bulk data loader with AI-assisted matching, "
            "role-based review workflow, and full audit trail."
        ),
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    # ── GZip Compression ──────────────────────────────────────────────────
    from fastapi.middleware.gzip import GZipMiddleware
    app.add_middleware(GZipMiddleware, minimum_size=1000)

    # ── CORS ───────────────────────────────────────────────────────────────
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"] if not settings.IS_PRODUCTION else [
            "https://your-frontend-domain.com"
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── Global exception handlers ──────────────────────────────────────────

    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        logger.error(
            "unhandled_exception",
            path=request.url.path,
            method=request.method,
            error=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "An unexpected error occurred. Please try again."},
        )

    # ── Routers ────────────────────────────────────────────────────────────
    app.include_router(api_router)

    # ── Health check ──────────────────────────────────────────────────────
    @app.get("/health", tags=["Health"])
    async def health_check():
        return {
            "status": "ok",
            "env": settings.APP_ENV,
            "storage": "local" if settings.USE_LOCAL else "azure",
        }

    return app


app = create_app()