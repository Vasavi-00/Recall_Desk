"""Workspace settings persistence service."""

from __future__ import annotations

from app.core.config import Settings, get_settings
from app.core.exceptions import AuthorizationError
from app.core.security import AuthenticatedActor
from app.database.connection import DatabaseManager
from app.database.repositories import AuditRepository, WorkspaceSettingsRepository
from app.schemas.analytics import UpdateWorkspaceSettingsRequest, WorkspaceSettingsResponse


class SettingsService:
    def __init__(self, db: DatabaseManager, settings: Settings | None = None):
        self.db = db
        self.cfg = settings or get_settings()
        self.repo = WorkspaceSettingsRepository(db)
        self.audit = AuditRepository(db)

    def get_workspace_settings(self) -> WorkspaceSettingsResponse:
        stored = self.repo.get_all()
        return WorkspaceSettingsResponse(
            workspace_name=str(stored.get("workspace_name") or "RecallDesk Production"),
            default_reflection_on_complex=bool(stored.get("default_reflection_on_complex", True)),
            memory_recall_max_tokens=self.cfg.hindsight_recall_max_tokens,
            groq_model=self.cfg.groq_model,
            hindsight_base_url=self.cfg.hindsight_base_url,
            audit_retention_days=self.cfg.audit_retention_days,
            notifications_enabled=bool(stored.get("notifications_enabled", True)),
        )

    def update_workspace_settings(
        self,
        actor: AuthenticatedActor,
        payload: UpdateWorkspaceSettingsRequest,
    ) -> WorkspaceSettingsResponse:
        if actor.role != "admin":
            raise AuthorizationError("Administrator access required to modify workspace settings")
        updates: dict = {}
        if payload.workspace_name is not None:
            updates["workspace_name"] = payload.workspace_name.strip()
        if payload.default_reflection_on_complex is not None:
            updates["default_reflection_on_complex"] = payload.default_reflection_on_complex
        if payload.notifications_enabled is not None:
            updates["notifications_enabled"] = payload.notifications_enabled
        if updates:
            self.repo.set_many(updates)
            self.audit.log_event(
                event_type="settings.updated",
                resource_type="workspace_settings",
                actor_user_id=actor.user_id,
                detail=updates,
            )
        return self.get_workspace_settings()
