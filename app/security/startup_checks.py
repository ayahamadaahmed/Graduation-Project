"""Start-up validation of the security configuration. The application refuses to start on any problem (fail closed).

Messages never contain secret values."""
import hmac
import re

from app.core.config import Settings
from app.security.tokens import ALGORITHM, MIN_SECRET_BYTES

TEST_ENVIRONMENT = "test"
_PLACEHOLDER = re.compile(r"change[-_ ]?me|placeholder|replace[-_ ]?(me|with|this)|your[-_ ]?(secret|key|jwt)|<[^>]*>|^example", re.I)


def account_problems(settings: Settings) -> list[str]:
    """Placeholder signing keys, and test-only modes outside the isolated integration database."""
    problems: list[str] = []
    for name in ("jwt_secret_key", "service_jwt_secret_key", "patient_jwt_secret_key", "platform_jwt_secret_key"):
        value = getattr(settings, name)
        if value is None:
            continue
        raw = value.get_secret_value().strip()
        if _PLACEHOLDER.search(raw) or len(set(raw)) < 8:
            problems.append(f"{name.upper()} looks like a placeholder; use a long random value.")
    test_only = []
    if settings.account_mail_mode == "test_outbox":
        test_only.append("ACCOUNT_MAIL_MODE=test_outbox")
    if settings.patient_otp_delivery in ("test_outbox", "console"):
        test_only.append(f"PATIENT_OTP_DELIVERY={settings.patient_otp_delivery}")
    if settings.tenant_header_policy in ("legacy", "verify"):
        test_only.append(f"TENANT_HEADER_POLICY={settings.tenant_header_policy}")
    if test_only and (settings.app_env.lower() != TEST_ENVIRONMENT or settings.db_name != settings.integration_db_name):
        problems.append(f"{', '.join(test_only)} allowed only with APP_ENV=test and DB_NAME={settings.integration_db_name}.")
    if settings.account_mail_mode == "smtp" and not (settings.smtp_host and settings.mail_from):
        problems.append("ACCOUNT_MAIL_MODE=smtp needs SMTP_HOST and MAIL_FROM.")
    if not 1 <= settings.patient_account_token_minutes <= 60:
        problems.append("PATIENT_ACCOUNT_TOKEN_MINUTES must be between 1 and 60.")
    if not 5 <= settings.password_reset_minutes <= 120 or not 1 <= settings.patient_invitation_hours <= 168:
        problems.append("PASSWORD_RESET_MINUTES (5-120) or PATIENT_INVITATION_HOURS (1-168) is out of range.")
    return problems


def security_problems(settings: Settings) -> list[str]:
    problems: list[str] = []

    if settings.jwt_algorithm != ALGORITHM:
        problems.append(f"JWT_ALGORITHM must be {ALGORITHM}.")

    secrets = {}
    for name, value in (("JWT_SECRET_KEY", settings.jwt_secret_key), ("SERVICE_JWT_SECRET_KEY", settings.service_jwt_secret_key)):
        if value is None:
            problems.append(f"{name} is required.")
            continue
        raw = value.get_secret_value().strip()
        if len(raw.encode("utf-8")) < MIN_SECRET_BYTES:
            problems.append(f"{name} must be at least {MIN_SECRET_BYTES} bytes.")
        secrets[name] = raw

    if len(secrets) == 2 and hmac.compare_digest(secrets["JWT_SECRET_KEY"].encode(), secrets["SERVICE_JWT_SECRET_KEY"].encode()):
        problems.append("JWT_SECRET_KEY and SERVICE_JWT_SECRET_KEY must be different.")

    if settings.jwt_staff_audience == settings.jwt_service_audience:
        problems.append("The staff and service audiences must be different.")

    # Patient verification (F2). The secret is optional (the feature then answers 503, never allows), but when present it must be
    # strong and different from the other two, and the delivery mode must be safe for the environment.
    if settings.patient_jwt_secret_key is not None:
        patient_raw = settings.patient_jwt_secret_key.get_secret_value().strip()
        if len(patient_raw.encode("utf-8")) < MIN_SECRET_BYTES:
            problems.append(f"PATIENT_JWT_SECRET_KEY must be at least {MIN_SECRET_BYTES} bytes.")
        for other_name, other in secrets.items():
            if hmac.compare_digest(patient_raw.encode(), other.encode()):
                problems.append(f"PATIENT_JWT_SECRET_KEY and {other_name} must be different.")
    if settings.platform_jwt_secret_key is not None:
        platform_raw = settings.platform_jwt_secret_key.get_secret_value().strip()
        if len(platform_raw.encode("utf-8")) < MIN_SECRET_BYTES:
            problems.append(f"PLATFORM_JWT_SECRET_KEY must be at least {MIN_SECRET_BYTES} bytes.")
        others = dict(secrets)
        if settings.patient_jwt_secret_key is not None:
            others["PATIENT_JWT_SECRET_KEY"] = settings.patient_jwt_secret_key.get_secret_value().strip()
        for other_name, other in others.items():
            if hmac.compare_digest(platform_raw.encode(), other.encode()):
                problems.append(f"PLATFORM_JWT_SECRET_KEY and {other_name} must be different.")
    if len({settings.jwt_staff_audience, settings.jwt_service_audience, settings.jwt_patient_audience, settings.jwt_platform_audience,
            settings.jwt_patient_account_audience}) != 5:
        problems.append("The staff, service, patient and platform audiences must all be different.")
    if not 1 <= settings.platform_token_minutes <= 30:
        problems.append("PLATFORM_TOKEN_MINUTES must be between 1 and 30.")
    if not 3 <= settings.login_max_failed_attempts <= 20:
        problems.append("LOGIN_MAX_FAILED_ATTEMPTS must be between 3 and 20.")
    if not 1 <= settings.login_lockout_minutes <= 1440:
        problems.append("LOGIN_LOCKOUT_MINUTES must be between 1 and 1440.")
    if settings.min_password_length < 12:
        problems.append("MIN_PASSWORD_LENGTH must be at least 12.")
    if not 1 <= settings.patient_token_minutes <= 15:
        problems.append("PATIENT_TOKEN_MINUTES must be between 1 and 15.")
    if not 1 <= settings.patient_join_token_minutes <= 120:
        problems.append("PATIENT_JOIN_TOKEN_MINUTES must be between 1 and 120.")
    if not 4 <= settings.patient_otp_length <= 8:
        problems.append("PATIENT_OTP_LENGTH must be between 4 and 8.")
    if not 1 <= settings.patient_otp_ttl_minutes <= 15:
        problems.append("PATIENT_OTP_TTL_MINUTES must be between 1 and 15.")
    if not 1 <= settings.patient_otp_max_attempts <= 10:
        problems.append("PATIENT_OTP_MAX_ATTEMPTS must be between 1 and 10.")
    if settings.patient_otp_delivery in ("test_outbox", "console") and settings.app_env.lower() != TEST_ENVIRONMENT:
        problems.append(f"PATIENT_OTP_DELIVERY={settings.patient_otp_delivery} is allowed only when APP_ENV=test.")

    if settings.jwt_access_token_minutes <= 0:
        problems.append("JWT_ACCESS_TOKEN_MINUTES must be greater than zero.")
    if settings.jwt_access_token_minutes > 60:
        problems.append("JWT_ACCESS_TOKEN_MINUTES must be at most 60.")      # Step 3 (G6): like the platform and patient caps
    problems.extend(staff_session_problems(settings))
    problems.extend(account_problems(settings))

    if settings.tenant_header_policy == "legacy":
        # Header-only behavior is allowed only in the isolated synthetic test environment.
        if settings.app_env.lower() != TEST_ENVIRONMENT:
            problems.append("TENANT_HEADER_POLICY=legacy is allowed only when APP_ENV=test.")

    if settings.clinical_notes_enabled:
        # B1.1: the clinical-note routes may never run on header-only or partly-integrated trust, and not outside the synthetic environments
        if settings.tenant_header_policy != "enforce":
            problems.append("CLINICAL_NOTES_ENABLED=true requires TENANT_HEADER_POLICY=enforce.")
        if settings.app_env.lower() not in ("development", TEST_ENVIRONMENT):
            problems.append("CLINICAL_NOTES_ENABLED=true is allowed only when APP_ENV is development or test.")

    if settings.consultation_sessions_enabled and not settings.clinical_notes_enabled:
        # H4c: the consultation-session routes use the clinical-notes identity chain; they never run without its own safeguards
        problems.append("CONSULTATION_SESSIONS_ENABLED=true requires CLINICAL_NOTES_ENABLED=true.")

    # MedMind online-consultation integration (2026-12-07): every flag needs the one before it; nothing here is on by default.
    if settings.consultation_room_enabled and not settings.consultation_sessions_enabled:
        problems.append("CONSULTATION_ROOM_ENABLED=true requires CONSULTATION_SESSIONS_ENABLED=true.")
    if settings.consultation_agent_enabled and not settings.consultation_room_enabled:
        problems.append("CONSULTATION_AGENT_ENABLED=true requires CONSULTATION_ROOM_ENABLED=true.")
    if settings.clinical_notes_workflow_enabled and not settings.clinical_notes_enabled:
        problems.append("CLINICAL_NOTES_WORKFLOW_ENABLED=true requires CLINICAL_NOTES_ENABLED=true.")
    if settings.clinical_notes_approval_enabled and not settings.clinical_notes_workflow_enabled:
        problems.append("CLINICAL_NOTES_APPROVAL_ENABLED=true requires CLINICAL_NOTES_WORKFLOW_ENABLED=true.")
    if not 3 <= settings.consultation_stt_rotate_after_s <= settings.consultation_stt_rotate_max_s <= 120:
        problems.append("CONSULTATION_STT_ROTATE_AFTER_S must be at least 3 and at most CONSULTATION_STT_ROTATE_MAX_S (at most 120).")
    if settings.consultation_room_enabled or settings.consultation_agent_enabled:
        if settings.livekit_api_key is None or settings.livekit_api_secret is None:
            problems.append("The consultation room needs LIVEKIT_API_KEY and LIVEKIT_API_SECRET.")
        elif len(settings.livekit_api_secret.get_secret_value()) < 32:
            problems.append("LIVEKIT_API_SECRET must be at least 32 characters.")
        remote = not any(h in settings.livekit_http_url for h in ("//127.0.0.1", "//localhost", "//[::1]"))
        if remote and not settings.livekit_allow_remote:
            problems.append("A LiveKit server that is not on this computer needs LIVEKIT_ALLOW_REMOTE=true.")
        if remote and not (settings.livekit_ws_url.startswith("wss://") and settings.livekit_http_url.startswith("https://")):
            problems.append("A remote LiveKit server needs wss:// and https:// URLs.")

    forbidden = {name.lower() for name in settings.forbidden_db_names}
    if settings.app_env.lower() == TEST_ENVIRONMENT and settings.db_name.lower() in forbidden:
        problems.append("The test environment must never use the original database.")

    return problems


def staff_session_problems(settings: Settings) -> list[str]:
    """Step 3: the session limits can only be made stricter; the cookie and proxy settings must be safe."""
    from app.security.allowed_origins import parse_origins
    from app.security.client_address import parse_networks
    from app.services.staff_session_service import RoleLimitError, parse_role_limits

    problems: list[str] = []
    if not 1 <= settings.staff_session_idle_minutes <= 30:
        problems.append("STAFF_SESSION_IDLE_MINUTES must be between 1 and 30.")
    if not 1 <= settings.staff_session_max_hours <= 12:
        problems.append("STAFF_SESSION_MAX_HOURS must be between 1 and 12.")
    for name, value, ceiling in (("STAFF_SESSION_IDLE_MINUTES_BY_ROLE", settings.staff_session_idle_minutes_by_role, settings.staff_session_idle_minutes),
                                 ("STAFF_SESSION_MAX_HOURS_BY_ROLE", settings.staff_session_max_hours_by_role, settings.staff_session_max_hours)):
        try:
            parse_role_limits(value, ceiling=ceiling)
        except RoleLimitError as exc:
            problems.append(f"{name}: {exc}")
    if not 0 <= settings.staff_refresh_reuse_grace_seconds <= 30:
        problems.append("STAFF_REFRESH_REUSE_GRACE_SECONDS must be between 0 and 30.")
    if not settings.staff_refresh_cookie_secure and settings.app_env.lower() not in ("development", TEST_ENVIRONMENT):
        problems.append("STAFF_REFRESH_COOKIE_SECURE=false is allowed only when APP_ENV is development or test.")
    rates = (settings.staff_login_rate_per_minute, settings.staff_refresh_rate_per_minute, settings.staff_login_account_rate_per_minute)
    if not all(1 <= rate <= 1000 for rate in rates):
        problems.append("STAFF_LOGIN_RATE_PER_MINUTE, STAFF_REFRESH_RATE_PER_MINUTE and STAFF_LOGIN_ACCOUNT_RATE_PER_MINUTE must be between 1 and 1000.")
    local = settings.app_env.lower() in ("development", TEST_ENVIRONMENT)
    try:
        origins = parse_origins(settings.cors_allowed_origins, local)
    except ValueError as exc:
        origins = ()
        problems.append(f"CORS_ALLOWED_ORIGINS: {exc}")
    if settings.staff_refresh_cookie_samesite == "none":
        # a cross-site cookie: the browser sends it to ANY site's request, so it must be Secure and only named origins may refresh
        if not settings.staff_refresh_cookie_secure:
            problems.append("STAFF_REFRESH_COOKIE_SAMESITE=none requires STAFF_REFRESH_COOKIE_SECURE=true.")
        if not origins:
            problems.append("STAFF_REFRESH_COOKIE_SAMESITE=none requires CORS_ALLOWED_ORIGINS (the exact frontend origins).")
    try:
        networks = parse_networks(settings.trusted_proxy_cidrs)
        if any(network.prefixlen == 0 for network in networks):
            problems.append("TRUSTED_PROXY_CIDRS must not trust every address (/0).")
    except ValueError:
        problems.append("TRUSTED_PROXY_CIDRS must be a comma-separated list of networks.")
    return problems


def assert_security_settings(settings: Settings) -> None:
    problems = security_problems(settings)
    if problems:
        raise RuntimeError("Security configuration refused: " + " ".join(problems))