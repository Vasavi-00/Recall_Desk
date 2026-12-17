"""FastAPI dependency providers for auth, database, rate limiting, and services."""

from __future__ import annotations

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.agents.agent import SupportAgent
from app.core.config import Settings, get_settings
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.core.security import AuthenticatedActor, SlidingWindowRateLimiter, decode_access_token
from app.database.connection import DatabaseManager, get_db
from app.memory.memory import HindsightMemoryClient, get_memory_client
from app.services.auth_service import AuthService

_bearer_scheme = HTTPBearer(auto_error=False)
_rate_limiter: SlidingWindowRateLimiter | None = None


def get_rate_limiter(settings: Settings = Depends(get_settings)) -> SlidingWindowRateLimiter:
    global _rate_limiter
    if _rate_limiter is None:
        _rate_limiter = SlidingWindowRateLimiter(
            max_requests=settings.rate_limit_requests,
            window_seconds=settings.rate_limit_window_seconds,
        )
    return _rate_limiter


def reset_rate_limiter() -> None:
    global _rate_limiter
    if _rate_limiter is not None:
        _rate_limiter.reset()


def get_database() -> DatabaseManager:
    return get_db()


def get_agent(settings: Settings = Depends(get_settings)) -> SupportAgent:
    return SupportAgent(settings=settings, memory_client=get_memory_client())


def get_hindsight_client() -> HindsightMemoryClient:
    return get_memory_client()


def get_current_actor(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: DatabaseManager = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedActor:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError("Authentication credentials are required")
    claims = decode_access_token(credentials.credentials, settings=settings)
    return AuthService(db, settings=settings).get_actor_from_claims(claims)


def require_admin(actor: AuthenticatedActor = Depends(get_current_actor)) -> AuthenticatedActor:
    if actor.role != "admin":
        raise AuthorizationError("Administrator access required")
    return actor


def enforce_rate_limit(
    request: Request,
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> None:
    client_host = request.client.host if request.client else "unknown"
    token_hint = credentials.credentials[-12:] if credentials and credentials.credentials else "anon"
    limiter.check(f"{client_host}:{token_hint}")
