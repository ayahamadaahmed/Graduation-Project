# Online consultation and clinical notes: API

All paths start with `/api/v1`. Every id, `consultation_id` included, is the positive integer of the database; a `note_id` looks like `note_…`. Errors are `{"detail": {"code", "message"}}` with fixed texts: no id, name or clinical text is ever echoed.

## Who calls what

| Caller | Credential |
|---|---|
| Doctor Portal | `Authorization: Bearer <staff access token>`; role doctor; the consultation must be the doctor's own |
| Patient Portal | `Authorization: Bearer <patient account token>` from `/auth/sign-in` |
| Phone / WhatsApp agents | service token **and** `X-Patient-Credential` issued for the intent `join` |

## Flow

1. Doctor: `POST /staff/consultation-sessions` `{appointment_id, patient_id}` → `201 {consultation_id, revision, agent, consent, …}`. The appointment must be confirmed and online. A second open answers `409 SESSION_ALREADY_OPEN`: use `POST /staff/consultation-sessions/lookup` with the same body to find it.
2. Patient: `GET /patient/consultations` lists the patient's open consultations.
3. Both: `POST …/room-token` → `{room, ws_url, token, expires_at, agent_notice}`. Show `agent_notice`. The token lasts at most 10 minutes: **on every reconnect ask for a new one** (same identity). The room is open from 15 minutes before the slot to 30 minutes after it.
4. Both consent: doctor `POST /staff/consultation-sessions/{id}/doctor-consent`, patient `POST /patient/consultations/{id}/consent`, body `{"action": "granted" | "withdrawn"}`. Nothing is transcribed until `recording_authorized` is true. A withdrawal stops it at once and may be sent at any time.
5. Doctor: `GET /staff/consultation-sessions/{id}/transcript`, polled during the call.
6. Doctor: `POST /staff/consultation-sessions/{id}/close` `{"expected_revision": n}` → status `closing` while the last words are written down, then `closed` (normally within 25 seconds). Poll `GET /staff/consultation-sessions/{id}`.
7. Doctor: `POST /staff/clinical-notes/consultations/{id}/start` → the SOAP draft. `created: false` means the consultation already had its note and this is it.
8. Doctor reviews, then approves. The approved note is in `GET /staff/patients/{patient_id}/clinical-notes`. An older record this version cannot display is listed with `readable: false` and no text.

## Session state (`GET /staff/consultation-sessions/{id}`)

`status`: `open`, `closing`, `closed`, `failed`. `agent`: `none`, `starting`, `running`, `released`, `failed` (could not start; tried again every 15 s), `lost` (its worker stopped; another takes over within 30 s). Show the doctor anything other than `running` during a call: **nothing is being transcribed**.

## Transcript lines

| Field | Meaning |
|---|---|
| `speaker` | `doctor`, `patient` or `unknown` |
| `speaker_status` | `confirmed_by_doctor`; `attributed` = automatic, from whose microphone it was; `unknown` |
| `possible_speaker_change` | a doctor line that reads as if the patient speaks in it: ask the doctor to look |
| `completeness.potentially_incomplete` | show it. `reasons` are codes: `agent_restarted`, `agent_lost_at_end`, `stt_backup_used` (information only), … |

Correct a line: `POST …/transcript/{utterance_seq}/correct` `{"role": "doctor" | "patient" | "mixed", "text": "…"}` (either or both). `mixed` = two people speak in this line; it names nobody. The first record is never changed.

An automatic speaker is never enough for an assessment, a prescription or a plan. Those statements are withheld and flagged until the doctor confirms the speaker, on the transcript before the draft or with `/speakers` after it.

## Notes (`/staff/clinical-notes/consultations/{id}`)

| Route | Body |
|---|---|
| `POST /start` | none |
| `GET /notes`, `GET /notes/{note_id}` | |
| `POST /notes/{note_id}/edit` | `{"base_version": n, "soap": {…}, "change_summary": "…"}` → a new version |
| `POST /notes/{note_id}/speakers` | `{"version": n, "segments": {"7": "doctor"}}` → a **new** note replaces this draft; the old one is kept |
| `POST /notes/{note_id}/approve` | `{"version": n, "acknowledged_flag_ids": ["…"]}`: every blocking flag must be acknowledged |
| `POST /notes/{note_id}/reject` | `{"reason": "…"}` |

## Supporting agents (`/staff/clinical-notes/consultations/{id}/notes/{note_id}/agents`)

`{agent}`: `care-plan`, `follow-up`, `referral`, `patient-instructions`, `coding-suggestions`. They work only from an **approved** note, start only when the doctor asks, and send nothing to anyone.

| Route | Body |
|---|---|
| `POST /{agent}/draft` | none; for `patient-instructions` `{"care_plan_id": "…", "language": "ar" \| "en"}` of an approved care plan. Asked again: the same records |
| `GET /{agent}` | |
| `POST /referral/create` | `{"specialty", "reason", "urgency", "destination_ref"}`: a referral the doctor writes |
| `GET /coding-suggestions/search?q=` | a code in the clinic's own list |
| `POST /{agent}/{record_id}/edit` | `{"base_revision": n, …}` |
| `POST /{agent}/{record_id}/{action}` | `{"base_revision": n, "reason": "…"}` |

Actions: care plan and instructions `approve`, `discard`, `withdraw`; follow-up `accept`, `dismiss`, `complete`, `cancel`; referral `approve`, `discard`, `cancel`; coding `confirm`, `discard`, `withdraw`.

Every edit, action and create needs an `Idempotency-Key` header (8 to 64 characters). Send the same key again after a lost answer: it is done once. `base_revision` is the revision the doctor was looking at.

An approved referral enters the clinic's list `clinical_notes.referral` as `pending`; once booking has moved it on, it can no longer be cancelled here. A referral is approved only for this clinic itself (`destination_ref` = the clinic's provider id) and a specialty in the clinic's own list. Coding needs a code list the clinic supplies (see DEPLOYMENT.md); confirmed codes stay with the note.

## Care relationships

| Route | Who | Body |
|---|---|---|
| `POST /admin/care-relationships/approve` | Provider Admin | `{"appointment_id": n}`: the appointment's doctor may see this patient's records here → `opened` or `active` |
| `POST /admin/care-relationships/end` | Provider Admin | `{"doctor_id": n, "patient_id": n}` → `ended` or `none` |
| `POST /staff/care-relationships/end` | the doctor | `{"patient_id": n}`: gives up their own access |

An approval needs a confirmed online appointment from yesterday to tomorrow. After `end`, or 30 days after the appointment, the doctor's requests for this patient answer `404`.

## Codes worth handling

| HTTP | Code | Do |
|---|---|---|
| 409 | `OUTSIDE_WINDOW`, `SESSION_NOT_OPEN`, `APPOINTMENT_NOT_ONLINE`, `APPOINTMENT_NOT_CONFIRMED` | tell the user |
| 409 | `SESSION_CHANGED`, `VERSION_CONFLICT` | read again, then retry |
| 409 | `CONSULTATION_NOT_ENDED`, `TRANSCRIPT_NOT_FINAL` | wait, then retry `/start` |
| 409 | `NO_TRANSCRIPT` | nothing was transcribed: write the note by hand elsewhere |
| 409 | `BLOCKING_FLAGS_UNACKNOWLEDGED` | show the flags |
| 409 | `CHART_CHANGED` | the patient's chart now conflicts with the note (for example a new allergy): save an edit, review the new flags, approve again |
| 403 | `CONSENT_NOT_ACTIVE` | no consent was given: no note is made |
| 403 | `CONSENT_REQUIRED` | the patient's latest consent decision is a withdrawal: the agents stop |
| 503 | `CHART_UNAVAILABLE` | allergies and medicines could not be read: no note is made or approved unchecked |
| 409 | `CARE_RELATIONSHIP_APPROVAL_REQUIRED` | the patient has earlier records here: a Provider Admin must approve this doctor first |
| 503 | `DB_CONTEXT_NOT_CONFIGURED` | the database refused the identity of this request (the server log has the reason): nothing was read |
| 409 | `INVALID_TRANSITION` | the note is final, or was recorded before this version and can only be read |
| 503 | `CODING_REFERENCE_UNAVAILABLE` | no code list is configured |
| 404 | `CONSULTATION_NOT_FOUND` | one answer for missing, foreign and forbidden |
| 502, 503, 504 | `LLM_…`, `NOTE_MODEL_UNAVAILABLE`, `CONSULTATION_SESSIONS_UNAVAILABLE` | nothing was stored; retry is safe |
