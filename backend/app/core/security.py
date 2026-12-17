"""Password hashing, stateless HS256 JWT tokens, and sliding-window rate limiting."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any

from app.core.config import Settings, get_settings
from app.core.exceptions import AuthenticationError, RateLimitError


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def hash_password(password: str) -> str:
    """Hash a password using scrypt with a random 16-byte salt."""
    if not password or len(password) < 8:
        raise ValueError("Password must be at least 8 characters long")
    salt = secrets.token_bytes(16)
    n, r, p = 16384, 8, 1
    derived = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${_b64url_encode(salt)}${_b64url_encode(derived)}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against a stored scrypt hash in constant time."""
    try:
        scheme, n_str, r_str, p_str, salt_b64, digest_b64 = stored_hash.split("$")
        if scheme != "scrypt":
            return False
        salt = _b64url_decode(salt_b64)
        expected = _b64url_decode(digest_b64)
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_str),
            r=int(r_str),
            p=int(p_str),
            dklen=len(expected),
        )
        return hmac.compare_digest(derived, expected)
    except Exception:
        return False


def create_access_token(
    *,
    user_id: str,
    email: str,
    role: str,
    customer_id: str | None,
    bank_id: str | None,
    settings: Settings | None = None,
    expires_in_minutes: int | None = None,
) -> str:
    """Create a signed HS256 JWT containing verified identity and bank claims."""
    cfg = settings or get_settings()
    now = int(time.time())
    ttl = (expires_in_minutes if expires_in_minutes is not None else cfg.jwt_exp_minutes) * 60
    header = {"alg": cfg.jwt_algorithm, "typ": "JWT"}
    payload: dict[str, Any] = {
        "sub": user_id,
        "email": email,
        "role": role,
        "customer_id": customer_id,
        "bank_id": bank_id,
        "iat": now,
        "exp": now + ttl,
        "jti": secrets.token_hex(12),
    }
    header_seg = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_seg = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_seg}.{payload_seg}".encode("ascii")
    sig = hmac.new(cfg.jwt_secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header_seg}.{payload_seg}.{_b64url_encode(sig)}"


def decode_access_token(token: str, settings: Settings | None = None) -> dict[str, Any]:
    """Validate and decode an HS256 JWT token."""
    cfg = settings or get_settings()
    if not token or token.count(".") != 2:
        raise AuthenticationError("Invalid authentication token")
    try:
        header_seg, payload_seg, sig_seg = token.split(".")
        header = json.loads(_b64url_decode(header_seg))
        if header.get("alg") != cfg.jwt_algorithm or header.get("typ") != "JWT":
            raise AuthenticationError("Unsupported token header")
        signing_input = f"{header_seg}.{payload_seg}".encode("ascii")
        expected_sig = hmac.new(cfg.jwt_secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
        provided_sig = _b64url_decode(sig_seg)
        if not hmac.compare_digest(expected_sig, provided_sig):
            raise AuthenticationError("Invalid token signature")
        payload = json.loads(_b64url_decode(payload_seg))
    except AuthenticationError:
        raise
    except Exception as exc:
        raise AuthenticationError("Malformed authentication token") from exc

    exp = payload.get("exp")
    if not isinstance(exp, int) or exp < int(time.time()):
        raise AuthenticationError("Authentication token has expired")
    if not payload.get("sub"):
        raise AuthenticationError("Token missing subject claim")
    return payload


@dataclass
class AuthenticatedActor:
    """Verified caller identity attached to every protected request."""

    user_id: str
    email: str
    full_name: str
    role: str
    customer_id: str | None
    bank_id: str | None


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter keyed by client/user."""

    def __init__(self, max_requests: int = 60, window_seconds: int = 60):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._buckets[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                raise RateLimitError("Too many requests. Please wait a moment and try again.")
            bucket.append(now)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
