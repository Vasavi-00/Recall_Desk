"""Authentication, account profile, and password management endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status

from app.api.deps import enforce_rate_limit, get_current_actor, get_database
from app.core.config import Settings, get_settings
from app.core.security import AuthenticatedActor
from app.database.connection import DatabaseManager
from app.schemas.auth import (
    AuthResponse,
    ChangePasswordRequest,
    LoginRequest,
    RegisterRequest,
    UpdateAccountRequest,
    UserSummary,
)
from app.services.auth_service import AuthService

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    _: None = Depends(enforce_rate_limit),
    db: DatabaseManager = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> AuthResponse:
    return AuthService(db, settings=settings).register(payload)


@router.post("/login", response_model=AuthResponse)
def login(
    payload: LoginRequest,
    _: None = Depends(enforce_rate_limit),
    db: DatabaseManager = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> AuthResponse:
    return AuthService(db, settings=settings).login(payload)


@router.patch("/account", response_model=UserSummary)
def update_account(
    payload: UpdateAccountRequest,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> UserSummary:
    return AuthService(db, settings=settings).update_account(actor, payload)


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> dict:
    return AuthService(db, settings=settings).change_password(actor, payload)
