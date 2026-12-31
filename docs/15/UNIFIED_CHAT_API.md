# MedMind unified chat API (Folder 15)

No new endpoint. The existing authenticated chat endpoints now answer medical-education questions too; authentication, the tenant
(server-side: `X-Tenant-ID` validated by the existing tenancy layer for provider chat; never accepted by Global chat), rate limits,
session rules and every booking safeguard are unchanged.

| Conversation | Endpoint | Medical answers come from |
|---|---|---|
| Global (all providers) | `POST /api/v1/ai/global/sessions`, then `POST /api/v1/ai/global/chat` | global medical content |
| Provider (one tenant) | `POST /api/v1/ai/chat` (+ `X-Tenant-ID`, existing auth) | global medical content (provider content is never mixed into medical answers) |
| Channels (voice, WhatsApp) | `POST /api/v1/ai/channel/chat` | as Global; the channel reads `reply` as before |

## Request (unchanged)

Global: `{"session_id": "...", "message": "What is a CBC test?"}` - Provider: `{"session_id": "...", "message": "...", "channel": "web"}`.
Language is automatic (Egyptian Arabic, English, Franco and mixed input; Franco is answered in Arabic).

## Response

Booking answers are **byte-identical to before** (the new fields are omitted). A medical answer adds:

| Field | Global | Provider | Meaning |
|---|---|---|---|
| `agent` | ✓ | ✓ | `"medical_information"` (absent = the Booking Agent answered) |
| `response_type` | ✓ (new) | ✓ (existing field) | `medical_answered` · `medical_insufficient` (no reliable information) · `medical_boundary` (dose / own result / diagnosis: fixed notice) · `medical_emergency` · `medical_unavailable` |
| `reply` | ✓ | ✓ | the answer: educational disclaimer, grounded text, source titles; plus "your booking is unchanged / still waiting for your confirmation" when a booking is in progress, or an offer to look for a laboratory |
| `sources` | ✓ | ✓ | `[{"document_id", "title", "section", "review_status"}]` - the knowledge passages the answer is based on (Folder 16: `review_status` `demo_only` = synthetic demo content, not medically reviewed; the reply then says so) |
| `suggested_actions` | ✓ | ✓ | `[{"type": "book_service", "service": "Complete Blood Count (CBC)"}, {"type": "book_specialty", "specialty": "Clinical Pathology"}]` - suggestions only; nothing is booked, held or verified |
| `booking_progress` | ✓ | ✓ | Global `{"in_progress": bool}`; Provider `{"awaiting_confirmation": bool, "in_progress": bool}` - the booking the medical answer left unchanged |
| `action` | `"answer"` | - | the existing Global value for an information answer |
| `intent` / `route` | - | `"medical_information"` | existing Provider fields |

Mapping to the illustrative contract of the request: `message` → `reply` (existing field), `booking_state` → `booking_progress`
(Global already has a `booking_state` field with another meaning: `not_applicable | discovery_only`).

### Example (Global)

```json
{"session_id": "g_…", "scope": "global", "action": "answer", "agent": "medical_information", "response_type": "medical_answered",
 "reply": "This is general educational information, not a diagnosis or a substitute for a clinician.\n\nA complete blood count (CBC) is a common blood test that measures …\n\nSource: Complete blood count (CBC) (Graduation-demo educational content, not yet medically reviewed.)\n\nIf you'd like, I can look for a laboratory that does this test.",
 "sources": [{"document_id": "shared/medical_education/lab_tests/cbc", "title": "Complete blood count (CBC)", "section": "What it measures", "review_status": "demo_only"}],
 "suggested_actions": [{"type": "book_service", "service": "Complete Blood Count (CBC)"}, {"type": "book_specialty", "specialty": "Clinical Pathology"}],
 "booking_progress": {"in_progress": false}, "providers": [], "applied_filters": [], "pending_filters": [], "...": "other existing fields at their defaults"}
```

Next message `"Book this test tomorrow"` → a normal Booking Agent answer (laboratory search for CBC), no `agent` field.

## Frontend example (JavaScript)

```js
async function sendGlobal(sessionId, text) {
  const res = await fetch("/api/v1/ai/global/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },   // your existing auth headers
    body: JSON.stringify({ session_id: sessionId, message: text }),
  });
  if (!res.ok) return showError(res.status);                             // 400/404/409/429/503 handled as before
  const data = await res.json();
  showBubble(data.reply);                                                // unchanged for every answer
  if (data.agent === "medical_information") {
    showSources(data.sources);                                           // e.g. small "Source:" chips
    for (const action of data.suggested_actions) {
      if (action.type === "book_service")
        showQuickReply(`Book ${action.service}`, () => sendGlobal(sessionId, `I want to book a ${action.service} test`));
    }
  } else {
    renderBookingWidgets(data);                                          // providers, slots, choices … exactly as today
  }
}
```

A quick reply sends an ordinary message: the Booking Agent then checks the test against its own catalog and MCP availability, and the
usual verification and confirmation steps apply. The frontend never sends a tenant, a verification value or a booking decision taken
from a medical answer.

## Switch and rollback

`MEDMIND_MEDICAL_INFO=off` in `.env` (restart) → every turn goes to the Booking Agent exactly as in Folder 10. A knowledge base that fails
to load disables only the medical answers (log line `medkb_disabled`), never booking.
