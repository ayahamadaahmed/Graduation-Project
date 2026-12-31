from functools import lru_cache
from typing import Literal
from urllib.parse import quote_plus

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import SecretStr
from pathlib import Path

class Settings(BaseSettings):
    app_name: str = "MedMind Booking Backend"
    app_env: str = "development"
    diagnostic_storage_dir: Path = Path(
        "data/diagnostics"
    )

    diagnostic_max_upload_bytes: int = (
        10 * 1024 * 1024
    )

    db_server: str = "localhost"
    db_name: str = ""          # no default database: a missing DB_NAME stops the start (never a silently chosen one)
    db_driver: str = "ODBC Driver 18 for SQL Server"
    
    # Windows authentication only when .env asks for it (DB_TRUSTED_CONNECTION=true); otherwise DB_USER and DB_PASSWORD are needed.
    db_trusted_connection: bool = False
    db_user: str | None = None
    db_password: str | None = None

    db_encrypt: bool = True
    db_trust_server_certificate: bool = True
    national_id_hash_key: SecretStr | None = None
    national_id_encryption_key: SecretStr | None = None

    jwt_secret_key: SecretStr | None = None
    jwt_algorithm: str = "HS256"
    jwt_access_token_minutes: int = 15

    # ---- P2-06 trusted authentication context ----
    # Separate secret for service credentials (never the same value as jwt_secret_key).
    service_jwt_secret_key: SecretStr | None = None
    jwt_issuer: str = "medmind-backend"
    jwt_staff_audience: str = "medmind-staff"
    jwt_service_audience: str = "medmind-service"
    service_token_max_minutes: int = 60

    # ---- Patient verification (F2, one-time code) ----
    # Third, separate secret and audience: a staff or service token can never be accepted as a verified-patient credential.
    patient_jwt_secret_key: SecretStr | None = None
    jwt_patient_audience: str = "medmind-patient"
    patient_token_minutes: int = 10          # life of a verified-patient credential (hard cap 15, checked at start-up)
    # Online consultation join credential (intent "join"): longer than a booking credential so the patient can still WITHDRAW consent late in a
    # call. Hard cap 120 (patient_auth.JOIN_TOKEN_HARD_CAP_MINUTES). The challenge row is re-read on every use, so it can be revoked at once.
    patient_join_token_minutes: int = 60
    patient_otp_length: int = 6
    patient_otp_ttl_minutes: int = 5         # how long a code can be used
    patient_otp_max_attempts: int = 5        # wrong codes allowed per challenge before it locks
    patient_otp_resend_cooldown_seconds: int = 60
    patient_otp_max_per_subject_per_hour: int = 5      # challenges per provider and national-ID hash
    patient_otp_max_per_service_per_hour: int = 300    # challenges per provider and calling service
    # disabled     = no code can be delivered (secure default; starting a challenge still answers normally)
    # test_outbox  = codes are kept in memory for the automated tests; ONLY allowed when APP_ENV=test
    # console      = the code is printed in the server window like a message on the patient's phone; ONLY allowed when APP_ENV=test
    patient_otp_delivery: Literal["disabled", "test_outbox", "console"] = "disabled"

    # ---- Platform Admin (P3-01 to P3-04) ----
    # Fourth, separate secret and audience: a staff, service or patient token is never a platform credential, nor the reverse.
    platform_jwt_secret_key: SecretStr | None = None
    jwt_platform_audience: str = "medmind-platform"
    platform_token_minutes: int = 10          # hard cap 30, checked at start-up
    # Lockout after repeated wrong passwords (platform accounts always; staff accounts when account_security_enabled is true)
    login_max_failed_attempts: int = 5
    login_lockout_minutes: int = 15
    # false = the staff login and staff requests do not read dbo.user_account_security (use it ONLY after that table exists, i.e.
    # after the Platform Admin tables were created by the separately approved script). Platform routes always need the tables.
    account_security_enabled: bool = False
    # Step 2 AI conversation storage: false = nothing is recorded and the escalation routes answer 503. Set it to true ONLY after the
    # four tables exist (the separately approved SQL package DB_FINAL/sql/p120_ai_*.sql).
    ai_conversation_storage_enabled: bool = False
    # ---- Step 3 staff login sessions (refresh tokens, logout, revocation) ----
    # false = login, tokens and every route behave exactly as before and the session routes answer 503. Set it to true ONLY after
    # dbo.staff_sessions and dbo.staff_refresh_tokens exist (the separately approved SQL package DB_FINAL/sql/p121_ss_*.sql).
    staff_sessions_enabled: bool = False
    staff_session_idle_minutes: int = 30          # no activity for this long ends the session (1..30)
    staff_session_max_hours: int = 12             # absolute end of a session after login (1..12)
    # stricter limits for sensitive roles, e.g. "doctor=15,lab_staff=20" (minutes) and "doctor=8" (hours); never looser than above
    staff_session_idle_minutes_by_role: str = ""
    staff_session_max_hours_by_role: str = ""
    staff_refresh_cookie_secure: bool = True      # false is refused outside APP_ENV development / test
    # strict: frontend and API on the same site (default). lax: same site, top-level navigations too. none: a frontend on ANOTHER
    # site; then Secure, CORS_ALLOWED_ORIGINS and an Origin check of every cookie refresh are required (start-up refuses otherwise)
    staff_refresh_cookie_samesite: Literal["strict", "lax", "none"] = "strict"
    staff_mobile_refresh_enabled: bool = True     # native apps: refresh token in the response body, kept in the OS secure store
    staff_refresh_reuse_grace_seconds: int = 10   # a parallel refresh inside this window is told to retry (409), not treated as theft
    # per-address throttling of /auth/login and /auth/refresh, alongside the per-account lockout
    staff_login_throttle_enabled: bool = False
    staff_login_rate_per_minute: int = 10
    staff_refresh_rate_per_minute: int = 30
    staff_login_account_rate_per_minute: int = 10  # per account name, whatever the address (IP rotation does not help)
    # reverse proxies whose X-Forwarded-For is believed (comma-separated networks); empty = the direct peer is the client
    trusted_proxy_cidrs: str = ""
    # exact browser origins allowed to call the API with credentials (credentialed CORS); empty = none, exactly as before
    # tenant keys, separated by commas, that patients never see in searches and lists ("demo-*": every key that begins so). For test places;
    # their records, staff and own bookings stay as they are. Empty: nothing is hidden.
    patient_hidden_tenants: str = ""
    cors_allowed_origins: str = ""
    min_password_length: int = 12

    # ---- patient accounts and account e-mail ----
    jwt_patient_account_audience: str = "medmind-patient-account"   # signed with patient_jwt_secret_key
    patient_account_token_minutes: int = 10
    # disabled = nothing is sent (routes that need mail answer 503); test_outbox = files in a local folder, ONLY with APP_ENV=test on
    # the integration database; smtp = a real mail server
    account_mail_mode: Literal["disabled", "test_outbox", "smtp"] = "disabled"
    account_mail_outbox_dir: str = ""             # empty = .medmind_outbox in the user's home folder
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: SecretStr | None = None
    mail_from: str = ""
    account_link_base_url: str = ""               # frontend address for the links; empty = the code itself is sent
    staff_email_domain: str = "medmind.com"       # generated staff sign-in addresses
    mail_institutional_domain_confirmed: bool = False   # true only once that domain is yours and has a mail service
    patient_invitation_hours: int = 72
    password_reset_minutes: int = 30
    password_reset_max_per_hour: int = 5
    integration_db_name: str = "MedMind_1213_Integration"
    # B1 clinical notes (2026-11-30): OFF by default. In B1.1 it gates nothing but the stub handlers (they answer 404 while it is false). Turning it on
    # is refused at start-up unless TENANT_HEADER_POLICY=enforce and APP_ENV is development or test; the routes are ALSO disabled in the route registry.
    clinical_notes_enabled: bool = False
    # H4c (2026-12-07): the doctor's consultation-session routes. OFF by default; refused at start-up unless CLINICAL_NOTES_ENABLED is also true (which
    # itself needs TENANT_HEADER_POLICY=enforce and APP_ENV development or test). The routes are ALSO disabled in the route registry.
    consultation_sessions_enabled: bool = False
    # MedMind online-consultation integration (2026-12-07). EVERY flag is OFF by default and each needs the one before it.
    #   consultation_room_enabled         doctor/patient room join + patient consent/state routes + the doctor's transcript routes
    #                                     (needs CONSULTATION_SESSIONS_ENABLED)
    #   consultation_agent_enabled        the Clinical Notes agent runs INSIDE this process and joins each open consultation as a visible AI participant
    #                                     (needs CONSULTATION_ROOM_ENABLED; ONE worker only). It captures audio only after both consents.
    #   clinical_notes_workflow_enabled   the six clinical-note routes do real work (needs CLINICAL_NOTES_ENABLED)
    #   clinical_notes_approval_enabled   a doctor may APPROVE a note. Also needs the reviewed migration that lets the database store status
    #                                     'approved' (ck_clinical_notes_status); without it the database itself still refuses.
    consultation_room_enabled: bool = False
    consultation_agent_enabled: bool = False
    clinical_notes_workflow_enabled: bool = False
    clinical_notes_approval_enabled: bool = False
    # How the agent names a speaker: track_owner (default: the verified owner of the audio track, labelled as automatic) or unknown_only (never).
    consultation_attribution_mode: Literal["track_owner", "unknown_only"] = "track_owner"
    # Speech-to-text works on a stretch of speech once it ends: a stream is closed at the first pause after this many seconds of audio (and at the latest
    # after the second number), so the transcript trails the call by about this much. Shorter = more calls to the provider.
    consultation_stt_rotate_after_s: int = 15
    consultation_stt_rotate_max_s: int = 45
    # LiveKit server (the one MedMind runs; a local livekit-server for development). The key pair signs room tokens and creates rooms; never logged.
    # A server that is not on this computer needs LIVEKIT_ALLOW_REMOTE=true AND a wss:// URL.
    livekit_ws_url: str = "ws://127.0.0.1:7880"
    livekit_http_url: str = "http://127.0.0.1:7880"
    livekit_api_key: SecretStr | None = None
    livekit_api_secret: SecretStr | None = None
    livekit_allow_remote: bool = False

    # legacy  = today's header-only behavior; ONLY allowed in the isolated synthetic test environment (APP_ENV=test)
    # verify  = a token's tenant wins and a conflicting header is refused, but unintegrated routes stay reachable; NOT secure completion
    # enforce = protected routes need a verified credential; unintegrated sensitive routes are disabled (secure default)
    tenant_header_policy: Literal["legacy", "verify", "enforce"] = "enforce"

    # In the test environment the application refuses to start on any of these databases.
    forbidden_db_names: tuple[str, ...] = ("MedMind_Booking_DB", "MedMind_1213")

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",    
    )

    @property
    def database_url(self) -> str:
        if not self.db_name.strip():
            raise ValueError("DB_NAME is not set. Set it in .env; no database is chosen by default.")

        connection_parts = [
            f"DRIVER={{{self.db_driver}}}",
            f"SERVER={self.db_server}",
            f"DATABASE={self.db_name}",
        ]

        if self.db_trusted_connection:
            connection_parts.append("Trusted_Connection=yes")
        else:
            if not self.db_user or not self.db_password:
                raise ValueError(
                    "DB_USER and DB_PASSWORD are required when "
                    "DB_TRUSTED_CONNECTION=false."
                )
            connection_parts.extend(
                [
                    f"UID={self.db_user}",
                    f"PWD={self.db_password}",
                ]
            )

        connection_parts.extend(
            [
                f"Encrypt={'yes' if self.db_encrypt else 'no'}",
                (
                    "TrustServerCertificate="
                    f"{'yes' if self.db_trust_server_certificate else 'no'}"
                ),
            ]
        )

        odbc_connection_string = ";".join(connection_parts)
        return (
            "mssql+pyodbc:///?odbc_connect="
            f"{quote_plus(odbc_connection_string)}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()