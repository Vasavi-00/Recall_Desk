"""Idempotent seed helper for demo accounts matching existing Hindsight customer banks."""

from __future__ import annotations

import json
from pathlib import Path

from app.core.config import DATA_DIR
from app.core.logging import get_logger
from app.core.security import hash_password
from app.database.connection import DatabaseManager, utcnow_iso
from app.database.repositories import CustomerRepository, UserRepository

logger = get_logger("services.seed")

_DEFAULT_KB_ARTICLES = [
    {
        "id": "kb_auth_login_cookies",
        "title": "Resolving Sign-In Loops and Stale Session Errors",
        "category": "authentication",
        "product_version": "All",
        "symptom_keywords": ["login", "sign in", "session", "redirect", "chrome", "cookies", "incognito"],
        "steps": [
            "Confirm whether an error message appears or if the page reloads continuously.",
            "Test sign-in in a private/incognito browser window with third-party cookies allowed for the auth domain.",
            "If password reset already failed to resolve the issue, capture the exact browser status code rather than resetting again.",
        ],
        "summary": "Safe verification path for persistent browser sign-in issues without repeating failed password resets.",
    },
    {
        "id": "kb_oauth_invalid_grant",
        "title": "Diagnosing OAuth2 invalid_grant Failures",
        "category": "authentication",
        "product_version": "API v2+",
        "symptom_keywords": ["oauth", "oauth2", "invalid_grant", "pkce", "redirect_uri", "token"],
        "steps": [
            "Verify the token request redirect_uri matches the authorization request byte-for-byte.",
            "Ensure the authorization code is used once within its expiration window and client system clocks are synced.",
            "Confirm code_verifier matches code_challenge when using PKCE.",
        ],
        "summary": "Checklist for OAuth token exchange rejections caused by stale codes, mismatched URIs, clock drift, or PKCE mismatch.",
    },
    {
        "id": "kb_app_crash_diagnostics",
        "title": "Diagnosing Recurring Desktop Application Startup Crashes",
        "category": "application_crash",
        "product_version": "2.4.x",
        "symptom_keywords": ["crash", "closing", "startup", "windows", "logs", "safe mode", "cache"],
        "steps": [
            "Collect recent application crash logs or Windows Event Viewer fault details before modifying settings.",
            "Launch in Safe Mode to rule out third-party plugins or startup hooks.",
            "If cache clearing only fixed the issue briefly, inspect crash logs for version regressions or corrupted config.",
        ],
        "summary": "Evidence-first diagnostics for desktop startup crashes where temporary cache clears did not hold.",
    },
    {
        "id": "kb_payment_decline_safety",
        "title": "Handling Repeated Card Declines Without Duplicate Charges",
        "category": "payment",
        "product_version": "Billing",
        "symptom_keywords": ["payment", "card", "declined", "checkout", "charge", "billing", "double charge"],
        "steps": [
            "Inspect the exact checkout decline code before retrying payment.",
            "Verify billing ZIP/CVV and complete any 3D Secure prompt from your card issuer.",
            "Check pending authorization holds on your bank statement before retrying to prevent perceived duplicate charges.",
        ],
        "summary": "Verification checklist for checkout declines and authorization holds.",
    },
    {
        "id": "kb_proxy_429_cookies",
        "title": "Fixing HTTP 429 Rate Limits and Session Cookie Drops Behind a Reverse Proxy",
        "category": "authentication",
        "product_version": "Web / Proxy",
        "symptom_keywords": ["429", "proxy", "nginx", "cloudflare", "apache", "cookie", "session", "rate limit", "too many requests"],
        "steps": [
            "Ensure the proxy sets X-Forwarded-For, X-Real-IP, X-Forwarded-Proto, and Host headers so rate limits track real client IPs instead of the shared proxy IP.",
            "Confirm ProxyPassReverseCookieDomain / proxy cookie forwarding preserves SameSite, Secure, and HttpOnly attributes without rewriting the domain.",
            "Verify whether an upstream CDN or WAF edge rule is throttling /login bursts separately from the application server.",
        ],
        "summary": "Isolates shared-IP 429 throttling and stripped Set-Cookie headers across Nginx, Apache, HAProxy, and Cloudflare reverse proxies.",
    },
    {
        "id": "kb_mfa_time_skew",
        "title": "Resolving 2FA / TOTP Code Rejections When Password Reset Already Failed",
        "category": "authentication",
        "product_version": "All",
        "symptom_keywords": ["2fa", "mfa", "totp", "authenticator", "otp", "expired", "locked", "sso", "verification code"],
        "steps": [
            "Check device OS time synchronization (NTP automatic date and time); TOTP codes fail silently if clock drift exceeds 30 seconds.",
            "Confirm whether single-use recovery/backup codes succeed to separate authenticator clock drift from account/SSO lockouts.",
            "Capture the exact login screen error code or SSO assertion status before requesting an MFA reset.",
        ],
        "summary": "Separates TOTP clock drift from enterprise SSO policy lockouts without repeating password resets.",
    },
    {
        "id": "kb_desktop_sync_lock",
        "title": "Recovering Desktop Startup Crashes Caused by Locked Background Sync State",
        "category": "technical_error",
        "product_version": "2.4.x",
        "symptom_keywords": ["sync", "crash", "lock", "startup", "freeze", "localappdata", "cache", "reinstall", "safe mode"],
        "steps": [
            "Launch the desktop executable once with --disable-sync (or --safe-mode) to isolate whether background indexing or plugins trigger termination.",
            "Inspect %LOCALAPPDATA%\\RecallDesk or the app profile directory for stale .lock files in sync_state.json when reinstalling did not help.",
            "Capture the Faulting module name and Exception code from Windows Event Viewer -> Application Logs if the crash persists.",
        ],
        "summary": "Layer-2 recovery steps when restarting and reinstalling did not stop a startup sync crash.",
    },
    {
        "id": "kb_webhook_signature_timeout",
        "title": "Debugging Webhook HMAC Signature Mismatches and Timeout Retries",
        "category": "technical_error",
        "product_version": "API v2+",
        "symptom_keywords": ["webhook", "hmac", "signature", "timeout", "504", "retry", "json", "payload", "raw body"],
        "steps": [
            "Verify the HMAC SHA-256 signature against the exact raw unparsed request bytes before JSON deserialization or whitespace formatting.",
            "Return HTTP 200 immediately upon signature verification and enqueue heavy processing asynchronously to prevent 504 timeout retries.",
            "Confirm webhook endpoint secret rotation matches the active environment rather than an older staging secret.",
        ],
        "summary": "Checklist for signature verification mismatches and timeout retry loops on webhook consumers.",
    },
]


def seed_initial_accounts(db: DatabaseManager, sample_file: Path | None = None) -> None:
    """Create default demo customer & admin accounts and base knowledge articles idempotently."""
    users = UserRepository(db)
    customers = CustomerRepository(db)

    now = utcnow_iso()
    for kb in _DEFAULT_KB_ARTICLES:
        existing_kb = db.fetch_one("SELECT id FROM knowledge_articles WHERE id = ?", (kb["id"],))
        if not existing_kb:
            db.execute(
                """
                INSERT INTO knowledge_articles
                    (id, title, category, product_version, symptom_keywords_json, steps_json, summary, verified_count, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    kb["id"],
                    kb["title"],
                    kb["category"],
                    kb["product_version"],
                    json.dumps(kb["symptom_keywords"]),
                    json.dumps(kb["steps"]),
                    kb["summary"],
                    now,
                    now,
                ),
            )

    path = sample_file or (DATA_DIR / "sample_customers.json")
    records: list[dict] = []
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                records = loaded
        except Exception as exc:
            logger.warning("Could not parse sample_customers.json", extra={"extra_fields": {"error": str(exc)}})

    for entry in records:
        email = entry["email"].strip().lower()
        if users.get_by_email(email) is not None:
            continue
        user_id = entry["user_id"]
        role = entry.get("role", "customer")
        users.create_user(
            user_id=user_id,
            email=email,
            password_hash=hash_password(entry["demo_password"]),
            full_name=entry["full_name"],
            role=role,
        )
        if role == "customer":
            customers.create_profile(
                customer_id=entry["customer_id"],
                user_id=user_id,
                full_name=entry["full_name"],
                email=email,
                bank_id=entry["bank_id"],
                tier=entry.get("tier", "standard"),
                preferences=entry.get("preferences") or {},
                constraints=entry.get("constraints") or [],
            )
        logger.info("Seeded account", extra={"extra_fields": {"email": email, "role": role}})
