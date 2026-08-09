"""Сборка маршрутов API v1."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.routes import (
    admin,
    agents,
    auth,
    billing,
    companies,
    files,
    projects,
    runs,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(companies.router)
api_router.include_router(billing.router)
api_router.include_router(projects.router)
api_router.include_router(runs.router)
api_router.include_router(files.router)
api_router.include_router(agents.router)
api_router.include_router(admin.router)
