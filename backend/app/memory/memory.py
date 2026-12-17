"""Hindsight client lifecycle, bank ID compatibility, retries, and health checks."""

from __future__ import annotations

import asyncio
import re
import time
from typing import Any, Awaitable, Callable, TypeVar

from hindsight_client import Hindsight

from app.core.config import Settings, get_settings
from app.core.exceptions import ConfigurationError, MemoryServiceError, MemoryUnavailableError
from app.core.logging import get_logger

logger = get_logger("memory.client")

T = TypeVar("T")

_EXISTING_BANK_PHRASES = ("already exists", "already_exist", "duplicate", "409")
_NON_RETRYABLE_PHRASES = (
    "unauthorized",
    "forbidden",
    "invalid api key",
    "401",
    "403",
    "400",
    "404",
    "not found",
    "422",
    "this event loop is already running",
)


def get_customer_bank_id(customer_name: str) -> str:
    """
    Generate deterministic customer memory bank ID preserving legacy format.

    Examples:
        "Alex Morgan" -> "customer-alex-morgan"
        "Sarah Lee"   -> "customer-sarah-lee"
    """
    if not customer_name or not customer_name.strip():
        raise ValueError("Customer name cannot be empty")

    slug = re.sub(r"[^a-z0-9]+", "-", customer_name.strip().lower()).strip("-")
    if not slug:
        raise ValueError("Customer name must contain alphanumeric characters")
    return f"customer-{slug}"


def resolve_bank_id(
    *,
    bank_id: str | None = None,
    customer_name: str | None = None,
) -> str:
    """Prefer an authenticated database-backed bank_id; fall back to legacy slug derivation."""
    if bank_id and bank_id.strip():
        return bank_id.strip()
    if customer_name and customer_name.strip():
        return get_customer_bank_id(customer_name)
    raise ValueError("Either bank_id or customer_name must be provided")


def is_bank_not_found_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return ("not found" in msg or "404" in msg) and "bank" in msg


def _is_existing_bank_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(phrase in msg for phrase in _EXISTING_BANK_PHRASES)


def _is_retryable_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    if any(phrase in msg for phrase in _NON_RETRYABLE_PHRASES):
        return False
    return True


class HindsightMemoryClient:
    """Managed Hindsight client wrapper with bounded retries, timeouts, and health checks."""

    def __init__(self, settings: Settings | None = None, client: Hindsight | None = None):
        self._settings = settings or get_settings()
        self._client = client
        self._closed = False
        self._known_banks: set[str] = set()

    def _ensure_client(self) -> Hindsight:
        if self._closed:
            raise MemoryUnavailableError("Hindsight client is already closed")
        if self._client is not None:
            return self._client

        api_key = self._settings.hindsight_api_key
        if not api_key:
            raise ConfigurationError("HINDSIGHT_API_KEY is missing in environment configuration")

        self._client = Hindsight(
            base_url=self._settings.hindsight_base_url,
            api_key=api_key,
            timeout=self._settings.hindsight_timeout_seconds,
        )
        return self._client

    @property
    def raw_client(self) -> Hindsight:
        """Expose underlying SDK instance (lazy initialized)."""
        return self._ensure_client()

    def _run_with_retry_sync(self, op_name: str, fn: Callable[[], T]) -> T:
        max_attempts = max(1, self._settings.hindsight_max_retries + 1)
        last_error: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            try:
                return fn()
            except ConfigurationError:
                raise
            except Exception as exc:
                last_error = exc
                if not _is_retryable_error(exc) or attempt == max_attempts:
                    break
                delay = min(2.0, 0.4 * (2 ** (attempt - 1)))
                logger.warning(
                    f"Hindsight {op_name} transient failure (attempt {attempt}/{max_attempts}); retrying",
                    extra={"extra_fields": {"error": str(exc), "delay_s": delay}},
                )
                time.sleep(delay)

        logger.error(
            f"Hindsight {op_name} failed",
            extra={"extra_fields": {"error": str(last_error)}},
        )
        raise MemoryUnavailableError(f"Hindsight {op_name} failed: {last_error}") from last_error

    async def _run_with_retry_async(self, op_name: str, fn: Callable[[], Awaitable[T]]) -> T:
        max_attempts = max(1, self._settings.hindsight_max_retries + 1)
        last_error: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            try:
                return await asyncio.wait_for(
                    fn(),
                    timeout=self._settings.hindsight_timeout_seconds,
                )
            except ConfigurationError:
                raise
            except Exception as exc:
                last_error = exc
                if not _is_retryable_error(exc) or attempt == max_attempts:
                    break
                delay = min(2.0, 0.4 * (2 ** (attempt - 1)))
                logger.warning(
                    f"Hindsight async {op_name} transient failure (attempt {attempt}/{max_attempts}); retrying",
                    extra={"extra_fields": {"error": str(exc), "delay_s": delay}},
                )
                await asyncio.sleep(delay)

        logger.error(
            f"Hindsight async {op_name} failed",
            extra={"extra_fields": {"error": str(last_error)}},
        )
        raise MemoryUnavailableError(f"Hindsight {op_name} failed: {last_error}") from last_error

    def ensure_bank(self, bank_id: str, display_name: str | None = None) -> str:
        """Create or reuse a customer memory bank synchronously."""
        if bank_id in self._known_banks:
            return bank_id
        client = self._ensure_client()
        bank_name = f"RecallDesk - {display_name}" if display_name else f"RecallDesk - {bank_id}"

        def _create() -> None:
            try:
                client.create_bank(bank_id=bank_id, name=bank_name)
            except Exception as exc:
                if _is_existing_bank_error(exc):
                    return
                raise

        self._run_with_retry_sync("create_bank", _create)
        self._known_banks.add(bank_id)
        return bank_id

    async def aensure_bank(self, bank_id: str, display_name: str | None = None) -> str:
        """Create or reuse a customer memory bank asynchronously."""
        if bank_id in self._known_banks:
            return bank_id
        client = self._ensure_client()
        bank_name = f"RecallDesk - {display_name}" if display_name else f"RecallDesk - {bank_id}"

        async def _create() -> None:
            try:
                await client.acreate_bank(bank_id=bank_id, name=bank_name)
            except Exception as exc:
                if _is_existing_bank_error(exc):
                    return
                raise

        await self._run_with_retry_async("acreate_bank", _create)
        self._known_banks.add(bank_id)
        return bank_id

    def retain(self, bank_id: str, **kwargs: Any) -> Any:
        client = self._ensure_client()
        return self._run_with_retry_sync("retain", lambda: client.retain(bank_id=bank_id, **kwargs))

    async def aretain(self, bank_id: str, **kwargs: Any) -> Any:
        client = self._ensure_client()
        return await self._run_with_retry_async("aretain", lambda: client.aretain(bank_id=bank_id, **kwargs))

    def recall(self, bank_id: str, query: str, **kwargs: Any) -> Any:
        client = self._ensure_client()
        return self._run_with_retry_sync("recall", lambda: client.recall(bank_id=bank_id, query=query, **kwargs))

    async def arecall(self, bank_id: str, query: str, **kwargs: Any) -> Any:
        client = self._ensure_client()
        return await self._run_with_retry_async("arecall", lambda: client.arecall(bank_id=bank_id, query=query, **kwargs))

    def reflect(self, bank_id: str, query: str, **kwargs: Any) -> Any:
        client = self._ensure_client()
        return self._run_with_retry_sync("reflect", lambda: client.reflect(bank_id=bank_id, query=query, **kwargs))

    async def areflect(self, bank_id: str, query: str, **kwargs: Any) -> Any:
        client = self._ensure_client()
        return await self._run_with_retry_async("areflect", lambda: client.areflect(bank_id=bank_id, query=query, **kwargs))

    def list_memories(self, bank_id: str, **kwargs: Any) -> Any:
        client = self._ensure_client()
        return self._run_with_retry_sync("list_memories", lambda: client.list_memories(bank_id=bank_id, **kwargs))

    async def alist_memories(self, bank_id: str, **kwargs: Any) -> Any:
        client = self._ensure_client()
        return await self._run_with_retry_async("alist_memories", lambda: client.alist_memories(bank_id=bank_id, **kwargs))

    async def ahealth_check(self) -> dict[str, Any]:
        """Verify Hindsight service reachability and configuration."""
        if not self._settings.hindsight_api_key:
            return {"status": "unconfigured", "available": False, "detail": "HINDSIGHT_API_KEY missing"}
        try:
            client = self._ensure_client()
            version = await asyncio.wait_for(
                client.aget_version(),
                timeout=min(10.0, self._settings.hindsight_timeout_seconds),
            )
            return {
                "status": "healthy",
                "available": True,
                "api_version": getattr(version, "api_version", "unknown"),
            }
        except Exception as exc:
            logger.warning("Hindsight health check failed", extra={"extra_fields": {"error": str(exc)}})
            return {"status": "unavailable", "available": False, "detail": str(exc)}

    def close(self) -> None:
        if self._client is not None and not self._closed:
            try:
                self._client.close()
            finally:
                self._closed = True
                self._client = None

    async def aclose(self) -> None:
        if self._client is not None and not self._closed:
            try:
                await self._client.aclose()
            except RuntimeError:
                pass
            finally:
                self._closed = True
                self._client = None


_shared_client: HindsightMemoryClient | None = None


def get_memory_client() -> HindsightMemoryClient:
    """Return shared managed HindsightMemoryClient."""
    global _shared_client
    if _shared_client is None or _shared_client._closed:
        _shared_client = HindsightMemoryClient()
    return _shared_client


def close_shared_memory_client() -> None:
    """Close shared HindsightMemoryClient if initialized."""
    global _shared_client
    if _shared_client is not None:
        _shared_client.close()
        _shared_client = None


async def aclose_shared_memory_client() -> None:
    """Asynchronously close shared HindsightMemoryClient if initialized."""
    global _shared_client
    if _shared_client is not None:
        await _shared_client.aclose()
        _shared_client = None
