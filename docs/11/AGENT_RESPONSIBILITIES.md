# MedMind - agent responsibilities and boundaries (Folder 11 WP3)

Status: approved direction (redesign of RAG + Medical Information on the existing foundation, 18 Dec 2026). The Booking Agent
(Global + Provider) is the frozen Folder 10 baseline and is only touched at the integration boundary in Folder 15.

## 1. Turn flow

```
client ─► existing authenticated route  (/api/v1/ai/chat · /api/v1/ai/global/chat · /api/v1/ai/channel/chat)
          tenant = server-side context (X-Tenant-ID validated by the existing tenancy layer); never a body field
   │
   ▼
Safety Guard ── emergency / self-harm ─► fixed bilingual reply; nothing else runs (existing medmind.safety.guard)
   │
   ▼
Context-aware router (deterministic: no extra model call)
   ├─ write workflow waiting for confirmation/verification
   │     ├─ clear medical-education question ─► Medical Information side answer; booking state untouched
   │     └─ anything else                    ─► Booking Agent (unchanged)
   ├─ clear medical-education question       ─► Medical Information Agent ─► medkb retrieval ─► Qdrant medmind_kb_v3
   ├─ provider-knowledge question            ─► Provider RAG route (moved to medkb retrieval in Folder 15, tenant + global scope)
   └─ everything else                        ─► Booking Agent ─► MCP / SQL (authoritative)
   │
   ▼
one response: existing fields unchanged + additive {agent, response_type, sources, booking_state, suggested_actions}
```

## 2. Responsibilities

| Component | Owns | Never |
|---|---|---|
| **Safety Guard** (`medmind.safety.guard`) | first decision of every turn; emergency and self-harm replies | depends on a model; can be skipped by a route |
| **Global Booking Agent** | cross-provider discovery, availability, lab and doctor booking, verification, confirmation, journal | answers medical-education questions from its planner prompt |
| **Provider Booking Agent** | one tenant's workflows and reads; provider-knowledge questions | reads another tenant's content |
| **Medical Information Agent** (`medkb.agent`, Folder 14) | general, grounded education in Arabic (Egyptian), English and Franco/mixed input: what a test measures, general preparation, what a specialty treats, when to see a clinician; cites its sources; says when evidence is insufficient | diagnoses; prescribes or changes medication; interprets a patient's own result or symptoms as a diagnosis; presents text as a clinician's confirmed opinion; reads patient records; changes booking state; states availability, prices, slots or turnaround |
| **Retrieval service** (`medkb.retrieval`) | embedding (BGE-M3, reused), server-side scope filter, thresholds, citations; ingestion into versioned collections | is a source for availability, slots, prices, services, eligibility or appointments |
| **Diagnostic Agents** (`app/integrations/diagnostic_agent_client.py`) | radiology / pathology analysis of private records | share a collection, prompt or index with the general knowledge base |

## 3. Visibility rules (enforced in the Qdrant filter, not in a prompt)

| Conversation | Sees |
|---|---|
| Global (no provider resolved) | `scope=global` |
| Global, provider resolved by the booking flow | `scope=global` + that provider's `provider_profile` |
| Provider chat (tenant T) | `scope=global` + `scope=tenant AND tenant_key=T` |
| Any | only `review_status ∈ MEDMIND_KB_ALLOWED_REVIEW` and `environment ∈ MEDMIND_KB_ENVIRONMENTS` |

A retrieved point outside these rules is a defect: retrieval raises instead of answering.

## 4. Hand-off rules between Medical Information and Booking

1. Medical Information returns at most **suggested actions** (`{"type": "book_lab_test", "lab_test": "CBC"}`); it never creates,
   confirms, verifies or edits a booking.
2. A follow-up such as "Book this test tomorrow" is handled by the Booking Agent. The router only supplies the last medical topic's
   catalog name as the referent; the Booking Agent re-checks it against its own lab catalog and MCP availability.
3. A medical question asked while a booking waits for confirmation leaves `pending_write`, the confirmation flag, locks, idempotency
   keys and the journal exactly as they were; the next booking message continues where it stopped.
4. Medical Information output never contains verification data and never satisfies a verification or confirmation step.

## 5. Models

Grounded answers use the existing provider order: Qwen primary, GPT fallback (same `llm_factory` clients and timeouts as the Booking
Agent). If both are unavailable the agent returns an extractive answer built only from the retrieved passages, marked as such.
Safety decisions are deterministic code, not prompt instructions.
