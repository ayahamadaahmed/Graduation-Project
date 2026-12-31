"""Browser cookies of a staff session (feature adoption Step 3).

  refresh cookie  HttpOnly, Secure, SameSite (strict by default), Path=/api/v1/auth: JavaScript can never read it, and the browser
                  sends it only to the login, refresh and logout endpoints. It is never put in localStorage or a response body.
  CSRF cookie     readable by the frontend (not HttpOnly), Secure, SameSite, Path=/: the frontend copies it into the X-CSRF-Token
                  header of POST /auth/refresh. The server keeps only a hash of it. The login response body carries the same value
                  for a frontend served from another host.

With Secure (the default) the names carry the browser-enforced ``__Secure-`` prefix. Secure=false is accepted only in
APP_ENV development / test (startup check), where the prefix is dropped because browsers refuse it without Secure.
"""
from datetime import datetime, timezone

from fastapi import Request, Response

from app.core.config import Settings

REFRESH_COOKIE = "medmind_staff_refresh"
CSRF_COOKIE = "medmind_staff_csrf"
CSRF_HEADER = "X-CSRF-Token"
REFRESH_PATH = "/api/v1/auth"


def cookie_name(base: str, settings: Settings) -> str:
    return ("__Secure-" + base) if settings.staff_refresh_cookie_secure else base


def _seconds_until(moment: datetime | None) -> int:
    if moment is None:
        return 0
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return max(0, int((moment - datetime.now(timezone.utc)).total_seconds()))


def set_session_cookies(response: Response, *, refresh_token: str, csrf_token: str | None, session_expires_at: datetime | None,
                        settings: Settings) -> None:
    max_age = _seconds_until(session_expires_at)
    common = {"secure": bool(settings.staff_refresh_cookie_secure), "samesite": settings.staff_refresh_cookie_samesite, "max_age": max_age}
    response.set_cookie(cookie_name(REFRESH_COOKIE, settings), refresh_token, httponly=True, path=REFRESH_PATH, **common)
    if csrf_token is not None:
        response.set_cookie(cookie_name(CSRF_COOKIE, settings), csrf_token, httponly=False, path="/", **common)


def clear_session_cookies(response: Response, settings: Settings) -> None:
    secure, samesite = bool(settings.staff_refresh_cookie_secure), settings.staff_refresh_cookie_samesite
    response.delete_cookie(cookie_name(REFRESH_COOKIE, settings), path=REFRESH_PATH, secure=secure, httponly=True, samesite=samesite)
    response.delete_cookie(cookie_name(CSRF_COOKIE, settings), path="/", secure=secure, httponly=False, samesite=samesite)


def read_refresh_cookie(request: Request, settings: Settings) -> str | None:
    value = request.cookies.get(cookie_name(REFRESH_COOKIE, settings))
    return value or None


def read_csrf_header(request: Request) -> str | None:
    value = request.headers.get(CSRF_HEADER)
    return value.strip() if value and value.strip() else None
