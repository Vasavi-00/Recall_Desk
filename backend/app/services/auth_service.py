"""Authentication and registration service with customer-isolated bank assignment."""

from __future__ import annotations

import re

from app.core.config import Settings, get_settings
from app.core.exceptions import AuthenticationError, DuplicateError, ValidationError
from app.core.security import AuthenticatedActor, create_access_token, hash_password, verify_password
from app.database.connection import DatabaseManager
from app.database.repositories import AuditRepository, CustomerRepository, UserRepository, new_id
from app.memory.memory import get_customer_bank_id
from app.schemas.auth import (
    AuthResponse,
    ChangePasswordRequest,
    LoginRequest,
    RegisterRequest,
    UpdateAccountRequest,
    UserSummary,
)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AuthService:
    def __init__(self, db: DatabaseManager, settings: Settings | None = None):
        self.db = db
        self.settings = settings or get_settings()
        self.users = UserRepository(db)
        self.customers = CustomerRepository(db)
        self.audit = AuditRepository(db)

    def _allocate_bank_id(self, full_name: str, customer_id: str) -> str:
        base_bank_id = get_customer_bank_id(full_name)
        existing = self.customers.get_by_bank_id(base_bank_id)
        if existing is None:
            return base_bank_id
        # Avoid colliding two distinct customers with the same display name
        return f"{base_bank_id}-{customer_id.split('_')[-1][:6]}"

    def register(self, payload: RegisterRequest) -> AuthResponse:
        email = payload.email.strip().lower()
        if not _EMAIL_RE.match(email):
            raise ValidationError("Please enter a valid email address")

        full_name = payload.full_name.strip()
        if len(full_name) < 2:
            raise ValidationError("Full name must be at least 2 characters")

        if self.users.get_by_email(email) is not None:
            raise DuplicateError("An account with this email already exists")

        try:
            pw_hash = hash_password(payload.password)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        user_id = new_id("usr")
        customer_id = new_id("cust")
        bank_id = self._allocate_bank_id(full_name, customer_id)

        self.users.create_user(
            user_id=user_id,
            email=email,
            password_hash=pw_hash,
            full_name=full_name,
            role="customer",
        )
        self.customers.create_profile(
            customer_id=customer_id,
            user_id=user_id,
            full_name=full_name,
            email=email,
            bank_id=bank_id,
        )
        self.audit.log_event(
            event_type="auth.register",
            resource_type="user",
            resource_id=user_id,
            actor_user_id=user_id,
            customer_id=customer_id,
            detail={"role": "customer"},
        )

        token = create_access_token(
            user_id=user_id,
            email=email,
            role="customer",
            customer_id=customer_id,
            bank_id=bank_id,
            settings=self.settings,
        )
        return AuthResponse(
            access_token=token,
            expires_in_minutes=self.settings.jwt_exp_minutes,
            user=UserSummary(
                user_id=user_id,
                email=email,
                full_name=full_name,
                role="customer",
                customer_id=customer_id,
                bank_id=bank_id,
            ),
        )

    def login(self, payload: LoginRequest) -> AuthResponse:
        email = payload.email.strip().lower()
        user = self.users.get_by_email(email)
        if user is None or not verify_password(payload.password, user["password_hash"]):
            raise AuthenticationError("Invalid email or password")
        if not user.get("is_active", 1):
            raise AuthenticationError("This account is disabled")

        profile = self.customers.get_by_user_id(user["id"])
        customer_id = profile["id"] if profile else None
        bank_id = profile["bank_id"] if profile else None

        self.audit.log_event(
            event_type="auth.login",
            resource_type="user",
            resource_id=user["id"],
            actor_user_id=user["id"],
            customer_id=customer_id,
            detail={"role": user["role"]},
        )

        token = create_access_token(
            user_id=user["id"],
            email=user["email"],
            role=user["role"],
            customer_id=customer_id,
            bank_id=bank_id,
            settings=self.settings,
        )
        return AuthResponse(
            access_token=token,
            expires_in_minutes=self.settings.jwt_exp_minutes,
            user=UserSummary(
                user_id=user["id"],
                email=user["email"],
                full_name=user["full_name"],
                role=user["role"],
                customer_id=customer_id,
                bank_id=bank_id,
            ),
        )

    def get_actor_from_claims(self, claims: dict) -> AuthenticatedActor:
        user = self.users.get_by_id(claims["sub"])
        if user is None or not user.get("is_active", 1):
            raise AuthenticationError("User account not found or inactive")
        profile = self.customers.get_by_user_id(user["id"])
        return AuthenticatedActor(
            user_id=user["id"],
            email=user["email"],
            full_name=user["full_name"],
            role=user["role"],
            customer_id=profile["id"] if profile else None,
            bank_id=profile["bank_id"] if profile else None,
        )

    def change_password(self, actor: AuthenticatedActor, payload: ChangePasswordRequest) -> dict:
        user = self.users.get_by_id(actor.user_id)
        if user is None or not verify_password(payload.current_password, user["password_hash"]):
            raise AuthenticationError("Current password is incorrect")
        try:
            new_hash = hash_password(payload.new_password)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        self.users.update_user_password(actor.user_id, new_hash)
        self.audit.log_event(
            event_type="auth.password_changed",
            resource_type="user",
            resource_id=actor.user_id,
            actor_user_id=actor.user_id,
            customer_id=actor.customer_id,
        )
        return {"updated": True, "message": "Password updated successfully."}

    def update_account(self, actor: AuthenticatedActor, payload: UpdateAccountRequest) -> UserSummary:
        self.users.update_user_name(actor.user_id, payload.full_name)
        if actor.customer_id:
            self.customers.update_profile(customer_id=actor.customer_id, full_name=payload.full_name)
        user = self.users.get_by_id(actor.user_id)
        profile = self.customers.get_by_user_id(actor.user_id)
        return UserSummary(
            user_id=user["id"],
            email=user["email"],
            full_name=user["full_name"],
            role=user["role"],
            customer_id=profile["id"] if profile else None,
            bank_id=profile["bank_id"] if profile else None,
        )
