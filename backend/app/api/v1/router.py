"""
app/api/v1/router.py
─────────────────────
Aggregates all endpoint routers under /api/v1.
"""
from fastapi import APIRouter

from app.api.v1.endpoints import auth, users, imports, review, audit, settings, brands

api_router = APIRouter(prefix="/api/v1")

api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(imports.router)
api_router.include_router(review.router)
api_router.include_router(audit.router)
api_router.include_router(settings.router)
api_router.include_router(brands.router)
