"""Aggregate every versioned (``/api/v1``) router."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import auth, exercises, plans, users

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(exercises.router)
api_router.include_router(plans.router)
