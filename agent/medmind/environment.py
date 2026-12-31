"""Folder 08 (WP7): the ONE reading of APP_ENV for the agent package, fail closed.

Before this module six agent modules read ``APP_ENV`` themselves, each with its own list of "production" names ({production, prod,
staging} in two places, {production, prod, staging, stage} in another, exact "test" elsewhere). A value none of the lists knew
("live", "prod-eu", "Production1", a typo) was silently treated as a relaxed environment: a non-durable booking journal was accepted
and a tenant scope was not required.

Rules:
  * ``app_env()``      the value as written, trimmed and lower-case; unset or empty -> "development" (the application's own default,
                       app.core.config.Settings.app_env);
  * ``is_relaxed()``   True ONLY for the known local values ("development", "dev", "local", "test"); every other value - known
                       production names, unknown names and typos alike - is protected;
  * ``is_protected()`` the opposite: production rules apply;
  * ``is_test()``      exactly "test" (the synthetic integration environment; test-only switches need it).
The application's start-up checks (app.security.startup_checks) keep their own comparisons against "test" / "development", which
already fail closed for an unknown value.
"""
from __future__ import annotations

import os

RELAXED_ENVIRONMENTS = frozenset({"development", "dev", "local", "test"})
TEST_ENVIRONMENT = "test"


def app_env() -> str:
    value = (os.getenv("APP_ENV") or "").strip().lower()
    return value or "development"


def is_relaxed(env: str | None = None) -> bool:
    return (app_env() if env is None else (env or "development").strip().lower()) in RELAXED_ENVIRONMENTS


def is_protected(env: str | None = None) -> bool:
    return not is_relaxed(env)


def is_test(env: str | None = None) -> bool:
    return (app_env() if env is None else (env or "").strip().lower()) == TEST_ENVIRONMENT
