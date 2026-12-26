# Phase 3B — Backend Integration Notes

Phase 3B added frontend behaviour that runs entirely on the browser demo state (`localStorage['medmind-demo-v5']`, seed revision `2bf-2`, not bumped). This document lists what a later integration phase will need to replace.

It does **not** define endpoints or change any existing contract. Names below describe responsibilities, not APIs.

## 1. New demo state

| Field | Shape | Written by | Notes |
|---|---|---|---|
| `notifSeen` | `{ [lowerCaseEmail]: string[] }` (notification ids, ≤ 400 per account) | `markNotificationsRead(ids)` | Read state only. The notifications themselves are derived, not stored. |
| `conversations` | `{ [patientId]: Conversation[] }` (≤ 20 per patient, ≤ 80 messages each) | `saveConversation`, `deleteConversation`, `clearConversationHistory` | Always stored under the **signed-in actor's** `patientId`; a screen cannot pass another id. |
| `audit[].at` | ISO timestamp | `log()` | Added so admin notifications can be ordered; existing `time` kept. |

`Conversation = { id, title, createdAt, updatedAt, messages: Message[], usedEsc: string[] }`

`Message` keeps only `id, sender, time, text, actions, emergency, attachment, attachmentNote, intent, escalationRef` (`cleanMessage`).

The demo reset (removing the storage key) clears both new fields with the rest of the state.

## 2. In-app notifications (FR-17 — frontend part only)

**Today**
- `deriveNotifications(state, actor)` builds the list from history that already exists: appointment history entries, escalation history, report release and lab history, released notes, AI drafts pending review, and blocked audit events.
- Ids are deterministic (`appt:<id>:<historyIndex>`, `esc:…`, `rep:…`, `note:…`, `ai:…`, `lab:…`, `audit:…`), so re-deriving never duplicates.

**A backend will need to own:**
- **Event creation** at the moment of each state change (confirmation, reschedule, cancellation, check-in, completion, assistant request assigned or resolved, result released, second review requested, refused action).
- **Recipient resolution with server-side scope**, matching the 2B Final permission matrix:
  - patient: own items only;
  - desk: own organisation;
  - doctor: own schedule and drafts;
  - lab: own lab; review requests only to a reviewer who is not the author;
  - provider: administrative booking activity only;
  - admin: refused actions.
- **Content rules:** no clinical values in a notification, only a title, a reference and a link. The client already follows this; the server must enforce it.
- **Read state per user** (replaces `notifSeen`), with retention limits.
- **Delivery channels** (SMS, e-mail, push) if they are ever approved. The UI currently says "Nothing is sent by SMS, e-mail or push"; that text must change only when delivery really exists.

**Client integration point**
- Replace the derivation inside `useNotifications()` (`NotificationCentre.jsx`) with a fetched list.
- Keep `unreadOf`, the category labels and `stampLabel` for display.
- `markNotificationsRead` becomes a server call.

## 3. Assistant conversation history (FR-11 — frontend part only)

**Today**
- History lives in the browser per demo patient. The UI says "Stored only in this browser's demo data. Reset demo data removes it."

**A backend will need:**
- **Authenticated ownership:** a conversation belongs to exactly one patient account. The server must reject reads and writes for any other patient, regardless of the id sent.
- **Retention and deletion policy** (including "clear history"), consent wording, and audit of access. These are open decisions; the demo has no retention period.
- **Storage limits** equivalent to `CONV_LIMIT` and `MSG_LIMIT`, or a paging design.
- **Separation from the medical record:** chat history is not clinical documentation. Escalations remain their own records (existing escalation service).

**Client integration points**
- `saveConversation`, `deleteConversation` and `clearConversationHistory` in `DemoContext`.
- The pure helpers in `conversationService.js` (`upsertConversation`, `conversationsOf`, `historyGroup`) can stay for display.

**Real AI**
- Replies still come from the scripted `assistantService`.
- `?ask=` starter questions are UI only. A real model integration must keep the same guardrails: grounded answers from the patient's own released data, no diagnosis, emergency guidance without queueing, and no invented values.

## 4. Consultation (teleconsultation preview)

Nothing below exists in this build:
- camera or microphone access;
- media transport;
- connection measurement;
- recording;
- transcription.

The waiting-room checks and the "weak" and "lost" connection states are **demo controls**.

| UI element | Future responsibility |
|---|---|
| Device preview and checks | Browser media permissions; device enumeration; real error states (permission denied, no device) |
| Connection pill / weak / lost overlay | Real network quality signals and reconnection |
| In-call messages | A chat channel with retention rules (currently not saved) |
| Documents panel | Patient: own released reports only (already enforced by `patientCanSee`). Sharing into a call needs a consent and audit design. |
| Recording consent | Patient-only consent capture with timestamp and audit. The doctor view is read-only. Withdrawal rules are undecided. |
| Recording status strings | `Consent given (demo)`, `Not recorded (consent declined)`, `Nothing captured (demo)`. Replace with real states. |
| Doctor "Complete visit" | Already goes through `staffTransition(id, 'Completed')`. The server must apply the same lifecycle rule (own online visit, Confirmed / Checked In → Completed). |
| Patient "Leave call" | Must not change the appointment (unchanged rule, now explicit in the UI). |
| Post-call rating | Not stored. Needs a decision before any storage. |

## 5. Homepage guest search

- Searches `providers` from `mockProviders.js` (active providers; name, type, area, specialties).
- The future public directory endpoint must expose **only public facts** (no patient data, no internal status beyond active/suspended).
- Booking always goes through sign-in. **No deep-link return after sign-in exists** (`/login` has no `next` parameter); adding one is optional future work.

## 6. Splash and boot

These are client only and need no backend. If a real readiness check is ever added (for example a session refresh), the splash must still not claim a service is loading, and must not wait on the network.

## 7. Unchanged contracts

- No API client, service boundary or mock service signature from earlier phases was changed.
- New services (`notificationService.js`, `conversationService.js`, `utils/dayPart.js`) are pure functions with no network access.
