"""Workspace settings endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_current_actor, get_database, require_admin
from app.core.config import Settings, get_settings
from app.core.security import AuthenticatedActor
from app.database.connection import DatabaseManager
from app.schemas.analytics import UpdateWorkspaceSettingsRequest, WorkspaceSettingsResponse
from app.services.settings_service import SettingsService

router = APIRouter(prefix="/api/settings", tags=["Settings"])


@router.get("", response_model=WorkspaceSettingsResponse)
def get_workspace_settings(
    _: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> WorkspaceSettingsResponse:
    return SettingsService(db, settings=settings).get_workspace_settings()


@router.patch("", response_model=WorkspaceSettingsResponse)
def update_workspace_settings(
    payload: UpdateWorkspaceSettingsRequest,
    actor: AuthenticatedActor = Depends(require_admin),
    db: DatabaseManager = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> WorkspaceSettingsResponse:
    return SettingsService(db, settings=settings).update_workspace_settings(actor, payload)
