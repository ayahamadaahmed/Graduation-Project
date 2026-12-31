"""Throttling of the staff login and refresh (feature adoption Step 3).

It works ALONGSIDE the per-account lockout (user_account_security), which stays as it is. Two windows:
  * per client address (login and refresh): one address cannot try many accounts. The address comes from
    app/security/client_address.py (TRUSTED_PROXY_CIDRS; IPv6 per /64);
  * per account name (login only): rotating addresses does not help against ONE account, and it also covers e-mails that are not
    accounts (the lockout only exists for real accounts). The key is a SHA-256 of the normalized e-mail, never the e-mail itself.
A sliding window in the memory of ONE process (the limiter of app/security/rate_limit.py, its own instance, bounded in size): with
several processes the real limit is the configured one times their number. Nothing but the bucket, the key and timestamps is kept;
never an e-mail, a password or a token.

Off unless STAFF_LOGIN_THROTTLE_ENABLED=true.
"""
from __future__ import annotations

import hashlib
import math

from fastapi import HTTPException, Request, status

from app.core.config import Settings, get_settings
from app.security.client_address import client_address
from app.security.rate_limit import SlidingWindowRateLimiter

BUCKET_LOGIN = "staff_login"
BUCKET_REFRESH = "staff_refresh"
BUCKET_LOGIN_ACCOUNT = "staff_login_account"
WINDOW_SECONDS = 60.0

_limiter = SlidingWindowRateLimiter(max_keys=50_000)


def reset_for_tests() -> None:
    _limiter.reset()


def _refuse(wait: float, message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail={"code": "TOO_MANY_ATTEMPTS", "message": message},
        headers={"Retry-After": str(max(1, math.ceil(wait)))},
    )


def enforce(request: Request, bucket: str, settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    if not settings.staff_login_throttle_enabled:
        return
    limit = settings.staff_login_rate_per_minute if bucket == BUCKET_LOGIN else settings.staff_refresh_rate_per_minute
    wait = _limiter.check(bucket, client_address(request, settings.trusted_proxy_cidrs), limit, WINDOW_SECONDS)
    if wait is not None:
        raise _refuse(wait, "Too many attempts from this address. Try again later.")


def account_key(email: str) -> str:
    return hashlib.sha256(("medmind-staff-login:" + (email or "").strip().lower()).encode("utf-8")).hexdigest()[:32]


def enforce_account(email: str, settings: Settings | None = None) -> None:
    """Login attempts per account name, whatever the address (same answer for real and unknown e-mails: no enumeration)."""
    settings = settings or get_settings()
    if not settings.staff_login_throttle_enabled:
        return
    wait = _limiter.check(BUCKET_LOGIN_ACCOUNT, account_key(email), settings.staff_login_account_rate_per_minute, WINDOW_SECONDS)
    if wait is not None:
        raise _refuse(wait, "Too many attempts. Try again later.")
