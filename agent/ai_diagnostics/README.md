# ai_diagnostics: the diagnostic conversation

Images are recognised, read by the existing models, explained in Egyptian Arabic or English, and asked about, in one conversation.

| Where | What |
|---|---|
| `Diagnostic Agent` (own service, port 9100) | reads images: `POST /v1/images/recognize` (which examination it is), `/v1/radiology/analyze`, `/v1/pathology/analyze`; no text for patients, no database |
| `agent/ai_diagnostics` (this package) | the conversation: which image goes where, several images, what is remembered, the explanations, follow-up questions, the hand-over to booking; no HTTP, no database, no tenant |
| `app`, Global patient chat | `POST /api/v1/ai/global/chat/images` for images, then the ordinary `POST /api/v1/ai/global/chat`; belongs to the session the server issued; no tenant, nothing stored (`app/api/global_diagnostics.py`) |
| `app`, one provider's channel | `POST /api/v1/diagnostics/chat`, the credential and tenant, the Diagnostic Agent client, optional storage through the existing analysis service |

| File | |
|---|---|
| `assistant.py` | one turn: safety, images, "what is this image?", booking hand-over, follow-up answers |
| `routing.py` | certain: read it; unsure: the patient's words or a question; not supported: no model reads it |
| `pipeline.py` | each image on its own, a few at a time; a failure stays with its image |
| `exams.py`, `lab_terms.py` | the fixed words for each finding and laboratory value. **Provisional: to be reviewed by a clinician** |
| `explanation.py` | the complete answer composed from the result |
| `writer.py` | Qwen, then GPT, may reword that answer; `checked` refuses a new number or finding, a lost value, certainty, treatment, technology |
| `followup.py` | which examination and what a question means, without a model |
| `records.py` | what is remembered (structured results only), sealed and expiring with the conversations of `medmind.state` |
| `safety_guard.py` | emergencies first, on the shared rules of `medmind.safety.guard` |

Not a second conversation engine: booking, places, prices and general medical questions go to the Global Booking Agent.

A laboratory report is read by a service outside this computer. It is sent only when the operator allowed it (`DIAGNOSTIC_CHAT_EXTERNAL_LABS=on`, off by default) and the patient answered yes to a question
that names that image. `pipeline.Consent` fits one image; the Backend's readers check both again right before the call. Scans never leave this computer.

General explanations of a term come from the Medical RAG through its bridge (`rag_agent.medical_information.chat.current()`); the question holds only the term. Its numbers are never used as the report's ranges.

In the Global patient chat, what the booking engine is told is the wanted doctor, never a result. After its reply, only a clear question about a result comes back here ("الأول" is then a doctor of its list, not image 1).

Settings (all optional): `GLOBAL_DIAGNOSTIC_CHAT` on, `GLOBAL_DIAGNOSTIC_AT_ONCE` 4, `GLOBAL_AI_RATE_IMAGES_PER_MINUTE` 6, `DIAGNOSTIC_CHAT_EXTERNAL_LABS` off, `DIAGNOSTIC_CHAT_STORE` off, `DIAGNOSTIC_CHAT_TECHNICAL` off, `DIAGNOSTIC_CHAT_MAX_IMAGES` 6, `DIAGNOSTIC_CHAT_CONCURRENCY` 3, `DIAGNOSTIC_CHAT_TTL_SECONDS` 7200,
`DIAGNOSTIC_CHAT_PRIMARY_TIMEOUT` 6, `DIAGNOSTIC_CHAT_FALLBACK_TIMEOUT` 10.

Removed on 2026-12-26: `attachment.py`, `conversation.py`, `snapshot.py`, `fast_lane.py`. They needed the old booking session state or a type chosen by hand.
