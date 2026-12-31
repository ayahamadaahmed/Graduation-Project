# MedMind Booking Agent: integration handoff

This guide is for the developer who connects a frontend, a voice gateway or WhatsApp to the Booking Agent. It describes only the contracts that exist in the code at Folder 08. Values and secrets are never given here: environment variables are listed by name only.

## 1. Entry points

| Process | Start (from the Backend folder) | Default address |
|---|---|---|
| Backend (FastAPI) | `uvicorn app.main:app --host 127.0.0.1 --port 8000` | `http://127.0.0.1:8000` |
| MCP server (tools the agent uses) | `python -m mcp_server.http_server` | `http://127.0.0.1:9000/mcp` (`MCP_URL`) |

The agent code is the installed package `agent/medmind` (`pip install -e agent`). The application builds it at start-up. There is no separate agent process.

**Health checks:**

- `GET /health/live`: liveness, no dependencies.
- `GET /health`: readiness, which runs `SELECT 1` on the database and answers 503 if it is down. Note: its body names the database (audit finding L2), so do not expose it publicly.

## 2. Endpoints

All paths below start with `/api/v1` (the health checks in section 1 do not).

| Method and path | Who may call | Purpose |
|---|---|---|
| `POST /ai/global/sessions` | anonymous, rate limited | Create a Global (all providers) conversation. Body: none. 201 → `{"session_id", "scope": "global"}`. A request with `X-Tenant-ID` is refused (400). |
| `POST /ai/global/chat` | anonymous, rate limited | One turn of the Global conversation. Body: `{"session_id": <from /sessions>, "message": ≤4000 chars}`. |
| `POST /ai/chat` | service credential, scope `ai:chat` | One turn with ONE provider's Booking Agent. Header `X-Tenant-ID` must be the credential's provider. Body below. |
| `POST /ai/channel/chat` | service credential, scope `ai:chat` | Voice, WhatsApp or mobile gateways. Header `X-Tenant-ID` = one of the credential's providers. Body below. |
| `POST /ai/warmup` | service credential, scope `ai:chat` | Builds the provider's agent ahead of the first call. Not in the public schema. |
| `POST /post-call/booking-confirmation` | service credential, scope `postcall:write` | After a call: send the booking confirmation for an appointment reference. |

**Service credential.** Send `Authorization: Bearer <service token>`. Tokens are issued by the Backend's service-token tooling, with scopes and the tenants the token may act for.

**Rate limits (anonymous Global only).** Defaults: 10 sessions and 30 chats per minute per client (`GLOBAL_AI_RATE_*`). When exceeded the answer is 429 with `Retry-After`.

## 3. Request and response schemas

**`POST /ai/chat` request**

```json
{"session_id": "1..128 chars, chosen by the caller", "message": "1..4000 chars",
 "channel": "web | mobile | voice | whatsapp", "attachment_ids": ["≤20 items, each ≤128 chars"]}
```

**`POST /ai/chat` response.** Main fields:

- `session_id`, `reply`, `stage`, `language`;
- `response_type` (section 6), `awaiting_confirmation`;
- `appointment_reference` (set when a booking, change or cancellation is confirmed by the Backend);
- `error_code`, `operation_type`, `operation_status`.

The `nlu_*` and `nlg_*` fields are diagnostics. Do not build behaviour on them.

**`POST /ai/channel/chat` request**

```json
{"session_id": "the gateway's call/chat id (1..128)", "message": "1..4000", "channel": "voice | whatsapp | mobile | web",
 "line": "all | provider"}
```

- `line="all"` is the MedMind number. It uses the Global conversation; the server maps the gateway's id to a Global session.
- `line="provider"` is a provider's own number. It behaves exactly as `/ai/chat` for that provider.

**`POST /ai/channel/chat` response:** `session_id, line, reply, stage, intent, language, response_type, appointment_reference, provider_tenant_id`.

**`POST /ai/global/chat` response.**

- Always present: `session_id`, `scope="global"`, `action` (`search | clarify | answer`), `reply`, `providers`, `applied_filters`, `pending_filters`.
- Present when relevant: `doctors`, `slots`, `services`, `choices`, `slot_choices`, `selected_provider`, `selected_slot`, `handoff`, `booking_state`, `info`.
- `pending_filters` names what is being asked, for example `target_date`, `consultation_mode`, `lab_tests`, `search_target`, `manage_place`.
- Show `reply` to the patient. Treat everything else as display data. Never send it back as authority.

## 4. Sessions

- **Global sessions** are issued by the server only (`/ai/global/sessions`).
  - They expire after `GLOBAL_SESSION_TTL_SECONDS` idle (default 7200).
  - They are capped at `GLOBAL_SESSION_MAX`; when full, the answer is 503 with `Retry-After: 60`.
  - An unknown or expired id is refused. Create a new session; do not reuse an old id.
- **Provider sessions** (`/ai/chat`) use the caller's `session_id` within one tenant.
  - The same id from another tenant is refused.
  - They expire after `PROVIDER_SESSION_TTL_SECONDS` (default 7200).
- **One message at a time per conversation** (Provider and, since Folder 08, Global).
  - A message sent while the previous one runs waits up to 40 s.
  - After that it gets the reply "I am still working on your previous message…" (`response_type="previous_message_in_progress"` on the Provider) and changes nothing.
  - Do not send messages of one conversation in parallel.
- **State backend.** Conversation state is in process memory (`STATE_BACKEND=memory`, one worker). Redis is implemented but not enabled for verified-patient workflows.

## 5. Scopes, verification, confirmation, idempotency

- **Global scope:** public, read-only discovery (providers, doctors, services, lab tests, free times) across verified providers.
  - Booking, cancelling and rescheduling are **handed over** to the chosen provider's Booking Agent in the same conversation, with a single-use server ticket.
  - A channel line acts only at the providers its credential names.
- **Provider scope:** one tenant; every catalog read and write goes through that tenant's MCP tools.
- **Patient verification:** identity is the patient's phone, verified by a one-time code that the agent sends and the patient types in the chat.
  - The resulting credential is short-lived and stays on the server. It never reaches the client, a log, a model or Redis.
  - Clients never send identity, tenant or credential fields; such fields in a body are ignored.
- **Confirmation:** nothing is written until the patient has seen a summary and confirmed. A changed detail after that needs a new summary and a new confirmation.
- **Idempotency:**
  - Every write carries a server-generated idempotency key, recorded in the journal **before** it is sent.
  - If the outcome is unknown (timeout, dropped connection), the agent says so. It never says "nothing was booked".
  - The same request with the **same key** is sent again only after the patient's confirmation. The Backend then replays its stored answer, so a second booking is not created.
  - No other booking, cancellation or change for that session is sent until the outcome is known.

## 6. Cancel and reschedule

**Through the conversation:**

1. The patient asks to cancel or reschedule.
2. Global first asks which place (`pending_filters=["manage_place"]`).
3. The phone is verified with a code.
4. The patient chooses the appointment and confirms.

Behaviour:

- A lab appointment cannot be moved; it can be cancelled after a yes.
- A reschedule takes a new free time of the same doctor.

**Outcome `response_type` values (selection):**

| Group | Values |
|---|---|
| Confirmed | `booking_created`, `booking_cancelled`, `booking_rescheduled` |
| Awaiting the patient | `booking_confirmation`, `cancel_confirmation`, `reschedule_confirmation`, `ask_verification_code` |
| Outcome not known | `write_outcome_unconfirmed`, `write_outcome_open`, `confirm_unresolved_write`, `write_reconciliation` |
| Blocked until the earlier request is resolved | `earlier_request_unresolved` |
| Time taken | `lab_slot_unavailable` (and a refreshed list of times) |
| Service problems | `verification_failed`, `verification_unavailable`, `service_unavailable`, `state_unavailable` |
| Busy | `previous_message_in_progress` |

## 7. HTTP errors and retries

| Status | Meaning | Client action |
|---|---|---|
| 400 | Invalid header (for example `X-Tenant-ID` on Global); a body too complex (`REQUEST_TOO_COMPLEX`) | Fix the request |
| 401 / 403 | Missing or invalid service credential, wrong scope, provider not in the credential | Do not retry |
| 404 | Unknown route or a disabled one | Do not retry |
| 409 | The conversation changed meanwhile (rare since the turn lock), or a choice is no longer available | Send the message again |
| 413 | Body larger than 64 KB (`REQUEST_TOO_LARGE`) | Do not retry |
| 422 | Schema validation (lengths, channel, `attachment_ids`) | Fix the request |
| 429 | Global rate limit | Retry after `Retry-After` |
| 503 | A dependency is down: models, catalog, state store, or the Global session cap. Global answers `{"detail", "reply", "retryable": true}`; show `reply`. | Retry the same message later. A confirmed write is never repeated by a retry: the server's journal decides. |

## 8. Environment variables (names only)

| Area | Variables |
|---|---|
| Application | `APP_ENV` (development or test locally; any other value is treated as production), `TENANT_HEADER_POLICY`, `CORS_ALLOWED_ORIGINS`, `TRUSTED_PROXY_CIDRS` |
| Database | `DB_SERVER`, `DB_NAME`, `DB_DRIVER`, `DB_TRUSTED_CONNECTION`, `DB_USER`, `DB_PASSWORD`, `DB_ENCRYPT`, `DB_TRUST_SERVER_CERTIFICATE`, `INTEGRATION_DB_NAME`, `FORBIDDEN_DB_NAMES` |
| Tokens | `JWT_SECRET_KEY`, `SERVICE_JWT_SECRET_KEY`, `PATIENT_JWT_SECRET_KEY`, `PLATFORM_JWT_SECRET_KEY`, `JWT_ISSUER`, `JWT_*_AUDIENCE`, `SERVICE_TOKEN_MAX_MINUTES`, `NATIONAL_ID_HASH_KEY`, `NATIONAL_ID_ENCRYPTION_KEY` |
| Patient codes | `PATIENT_OTP_*` (`PATIENT_OTP_DELIVERY` test modes only with `APP_ENV=test`) |
| MCP | `MCP_URL`, `MCP_AUTH_MODE`, `MCP_JWT_SECRET_KEY`, `MCP_JWT_ISSUER`, `MCP_JWT_AUDIENCE` |
| Models | `GROQ_API_KEY`, `OPENAI_API_KEY`, `QWEN_PLANNER_MODEL`, `QWEN_SERVICE_TIER`, `QWEN_PLANNER_TIMEOUT`, `QWEN_PRIMARY_BUDGET`, `QWEN_FALLBACK_HEDGE_DELAY`, `QWEN_PLANNER_MAX_TOKENS`, `PLANNER_FALLBACK_MODEL`, `GPT_PLANNER_TIMEOUT`, `UNDERSTANDING_TIMEOUT`, `GLOBAL_REPLY_GENERATION`, `GLOBAL_REPLY_BUDGET_SECONDS`, `GLOBAL_PLANNER_PRIMARY_FAILURE_THRESHOLD`, `GLOBAL_PLANNER_PRIMARY_COOLDOWN_SECONDS` |
| Sessions and state | `STATE_BACKEND`, `STATE_REDIS_URL`, `STATE_ENCRYPTION_KEY` (required with Redis), `STATE_REDIS_NAMESPACE`, `GLOBAL_SESSION_TTL_SECONDS`, `GLOBAL_SESSION_MAX`, `PROVIDER_SESSION_TTL_SECONDS`, `PROVIDER_SESSION_MAX`, `TURN_LOCK_LEASE_SECONDS` |
| Limits | `GLOBAL_AI_RATE_SESSIONS_PER_MINUTE`, `GLOBAL_AI_RATE_CHAT_PER_MINUTE`, `GLOBAL_AI_RATE_WINDOW_SECONDS`, `AI_REQUEST_MAX_BYTES`, `AI_REQUEST_MAX_DEPTH`, `AI_REQUEST_MAX_ITEMS`, `MEDMIND_TURN_DEADLINE_SECONDS`, `MEDMIND_GLOBAL_TURN_DEADLINE_SECONDS` |
| Test environment only | `GLOBAL_HANDOFF_BOOKING`, `GLOBAL_AI_TOOL_TRACE`, `GLOBAL_AI_STATE_TRACE` |

## 9. Limitations (Folder 08)

- One Backend worker. State is in memory; a restart ends conversations, and an unresolved write's journal is lost with its session (report B1).
- Booking from the Global chat is enabled only in the integration test environment (`GLOBAL_HANDOFF_BOOKING`, `APP_ENV=test`, the integration database).
- Insurance, clinical notes, diagnostics and the medical-information (RAG) agent are outside this contract.
- CH6 (the Voice Gateway's own client) is deferred to the Voice AI phase.
- The readiness health check discloses the database name (L2).

## 10. Local start and check

1. Start the MCP server: `python -m mcp_server.http_server`.
2. Start the Backend: `uvicorn app.main:app --port 8000`.
3. `GET http://127.0.0.1:8000/health/live` → `{"status": "ok"}`.
4. `POST /api/v1/ai/global/sessions` → `session_id`.
5. `POST /api/v1/ai/global/chat` with that id and `"I need a Complete Blood Count test"` → a list of laboratories (`action="search"`).
