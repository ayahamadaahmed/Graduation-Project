# MedMind Diagnostics API (Folder 20.3)

For frontend and mobile developers. Every diagnostic request goes to the **Backend** (`/api/v1`). Apps never call the
Diagnostic Agent or the database directly.

Results are **clinical decision support**. They are stored for clinician review and are not a diagnosis. Each answer
carries `clinical_use` and the model's `limitations`; show both with the result.

## Contents

1. [Authentication](#authentication)
2. [Staff analysis (doctor app)](#staff-analysis-doctor-app)
3. [Chat workflow (patient / AI chat channel)](#chat-workflow-patient--ai-chat-channel)
4. [Reading results (EHR)](#reading-results-ehr)
5. [Attachment lifecycle](#attachment-lifecycle)
6. [Errors](#errors)
7. [Duplicates and concurrency](#duplicates-and-concurrency)
8. [Timeouts and retries](#timeouts-and-retries)
9. [Configuration (Backend .env)](#configuration-backend-env)

## Authentication

| route group | credential | headers |
| --- | --- | --- |
| `/staff/...` | staff access token from staff sign-in | `Authorization: Bearer <staff access token>`, `X-Tenant-ID: <tenant key>` |
| `/diagnostics/...` | the AI chat channel's service credential with scope `diagnostics:write` | `Authorization: Bearer <service token>`, `X-Tenant-ID: <tenant key>` |

The tenant always comes from the verified credential. `X-Tenant-ID` only selects it and must match.

**Who may run a staff analysis:** a **doctor** of the provider who has a verified care relationship with the patient
(an encounter or appointment). Everyone else gets 403: Provider Admins, receptionists, lab staff, other services and
AI agents. A patient or encounter belonging to another provider answers 404 and never reveals that it exists elsewhere.

## Staff analysis (doctor app)

### Radiology

`POST /api/v1/staff/patients/{patient_id}/diagnostics/radiology` (`multipart/form-data`)

| field | required | value |
| --- | --- | --- |
| `file` | yes | JPEG or PNG image; the server checks the file's real signature and the size limit |
| `modality` | yes | `brain_mri`, `kidney_ct` or `chest_xray` |
| `encounter_id` | no | integer: an encounter of this patient at this provider |

```bash
curl -X POST "$API/api/v1/staff/patients/1330/diagnostics/radiology" \
  -H "Authorization: Bearer $STAFF_TOKEN" -H "X-Tenant-ID: syn-clinic-a" \
  -F modality=kidney_ct -F encounter_id=2128 -F "file=@normal_test.jpg;type=image/jpeg"
```

**201 Created**

```json
{
  "attachment_id": "3f9c0e8a1b2d4c5e6f708192a3b4c5d6",
  "attachment_status": "processed",
  "kind": "radiology",
  "report": {
    "report_type": "radiology",
    "report_id": 412,
    "encounter_id": 2128,
    "status": "processed",
    "href": "/api/v1/staff/patients/1330/reports/radiology/412"
  },
  "diagnostic_request_id": 9051,
  "result": {
    "modality": "kidney_ct",
    "classification": "normal",
    "probabilities": {"cyst": 0.01, "normal": 0.97, "stone": 0.01, "tumor": 0.01},
    "confidence": 0.97,
    "model_name": "medmind_kidney_ct",
    "model_version": "medmind_kidney_ct_model.keras@sha256:21c428f48326c76c",
    "inference_latency_ms": 184.2,
    "limitations": ["Decision-support classification only. ..."]
  },
  "clinical_use": "decision_support_only: stored for clinician review; not a diagnosis"
}
```

`model_version` names the exact frozen weights. The Backend stores the result only when this version is registered in
the model registry.

### Pathology (lab report image)

`POST /api/v1/staff/patients/{patient_id}/diagnostics/pathology` (`multipart/form-data`)

Fields: `file` (JPEG or PNG of a lab report) and an optional `encounter_id`.

The answer has the same shape as radiology, with:

- `kind: "pathology"`;
- `report.report_type: "pathology"`;
- `report.href` pointing to `/reports/lab/{id}`;
- `diagnostic_request_id: null`;
- a `result` holding `document_type`, `unreadable_fields`, `result_count` and `results[]`.

Each entry of `results[]` has:

- `result_index`, `panel`, `raw_name`, `canonical_name`;
- `value`, `unit`;
- `reference_min`, `reference_max`, `reference_text`;
- `flag`, `mapping_status`.

Pathology needs the Agent's vision provider to be configured. Without it the answer is
`503 DIAGNOSTIC_AGENT_ERROR` with `agent_code: "PATHOLOGY_SERVICE_NOT_CONFIGURED"`.

## Chat workflow (patient / AI chat channel)

The booking assistant (`POST /api/v1/ai/chat`) does not take attachments; it answers 422 `ATTACHMENTS_NOT_SUPPORTED`.
In a chat session the channel uses these three calls instead:

1. **Upload.** `POST /api/v1/diagnostics/attachments` (multipart) with `session_id` (the chat session) and `file`.
   `patient_id` and `encounter_id` are optional. The answer is **201** with `attachment_id`.
2. **Analyse.** `POST /api/v1/diagnostics/attachments/{attachment_id}/analysis` with a JSON body:

   ```json
   {"kind": "radiology", "modality": "chest_xray"}
   ```

   or

   ```json
   {"kind": "pathology"}
   ```

   The answer is **201**, with the same body as a staff analysis, except that `report.href` is always `null`. The chat
   channel cannot read the EHR; a doctor reads the report there.
3. **Poll (optional).** `GET /api/v1/diagnostics/attachments/{attachment_id}` returns:

   ```json
   {"attachment_id": "...", "attachment_status": "processed", "patient_bound": true, "encounter_id": null,
    "report": {"report_type": "radiology", "report_id": 415, "encounter_id": null, "status": "processed", "href": null}}
   ```

   Use it after a client timeout. The status route works even while the Agent is down.

An attachment without a patient can still be analysed. Its report is kept without a diagnostic request, which is
created only once a patient is known.

## Reading results (EHR)

These are the existing staff routes, with the same doctor and care-relationship rule; every read is audited.

- `GET /api/v1/staff/patients/{patient_id}/reports`: lab and radiology reports (`kind`, `subtype` = modality,
  `status`, `encounter_id`).
- `GET /api/v1/staff/patients/{patient_id}/reports/radiology/{report_id}`: the report with its assessment
  (classification, probabilities, confidence, model name and version, limitations).
- `GET /api/v1/staff/patients/{patient_id}/reports/lab/{report_id}`: the lab report with its results.

## Attachment lifecycle

```
stored ──analyse──▶ processing ──▶ processed          (report stored in the same transaction)
                         │
                         ├──▶ failed  ──analyse again──▶ processing      (Agent error, timeout, storage failure)
                         └──▶ stored                    (another analysis of the same type won this encounter: A14)
processing for longer than DIAGNOSTIC_PROCESSING_STALE_SECONDS can be taken over (a crashed worker's claim)
```

## Errors

Every error body has this shape:

```json
{"detail": {"code": "...", "message": "...", "attachment_id": "...", "attachment_status": "failed", "agent_code": "...", "existing_report": {...}}}
```

Only `code` and `message` are always present; the other keys appear when they apply.

| HTTP | code | when |
| --- | --- | --- |
| 400 | `INVALID_DIAGNOSTIC_ATTACHMENT` | empty file, or the declared type does not match the file (e.g. a PNG sent as image/jpeg) |
| 400 | `DIAGNOSTIC_PATIENT_REQUIRED` | encounter without patient (upload route) |
| 403 | `STAFF_PERMISSION_DENIED` | not a doctor |
| 403 | `CARE_RELATIONSHIP_REQUIRED` | doctor without a care relationship with this patient |
| 403 | `PERMISSION_DENIED` | the role lacks `ehr.record.view` |
| 404 | `PATIENT_NOT_FOUND` / `DIAGNOSTIC_PATIENT_NOT_FOUND` | no such patient at this provider |
| 404 | `DIAGNOSTIC_ENCOUNTER_NOT_FOUND` | the encounter is not this patient's at this provider |
| 404 | `DIAGNOSTIC_ATTACHMENT_NOT_FOUND` | unknown attachment, or another provider's |
| 409 | `DIAGNOSTIC_ALREADY_EXISTS_FOR_ENCOUNTER` | A14: a report of this modality already exists in this encounter; `existing_report` points to it |
| 409 | `DIAGNOSTIC_ALREADY_ANALYZED` | this attachment already has a report |
| 409 | `DIAGNOSTIC_DUPLICATE_IMAGE` | the same image was already analysed for this patient |
| 409 | `DIAGNOSTIC_ANALYSIS_IN_PROGRESS` | another request is analysing this attachment now |
| 413 | `DIAGNOSTIC_FILE_TOO_LARGE` | over `DIAGNOSTIC_MAX_UPLOAD_BYTES` |
| 415 | `UNSUPPORTED_DIAGNOSTIC_FILE_TYPE` | not a JPEG or PNG |
| 422 | (validation) | bad modality, kind or id format |
| 422 | `DIAGNOSTIC_INPUT_REJECTED` | the Agent refused the image (`agent_code`, e.g. `INVALID_DIAGNOSTIC_IMAGE`) |
| 500 | `DIAGNOSTIC_FILE_UNAVAILABLE` | the stored file could not be read |
| 502 | `DIAGNOSTIC_AGENT_INVALID_RESPONSE` / `DIAGNOSTIC_AGENT_ERROR` | the Agent's answer was unusable |
| 503 | `DIAGNOSTIC_AGENT_UNAVAILABLE` | the Agent cannot be reached |
| 503 | `DIAGNOSTIC_AGENT_ERROR` | the Agent's provider is unavailable or not configured (`agent_code`) |
| 503 | `MODEL_VERSION_NOT_REGISTERED` | the Agent used weights that are not registered; nothing was stored |
| 503 | `DIAGNOSTIC_PERSISTENCE_FAILED` / `DIAGNOSTIC_STORAGE_UNAVAILABLE` | the database or the file storage failed |
| 504 | `DIAGNOSTIC_AGENT_TIMEOUT` | the Agent did not answer within the deadline; the attachment is `failed` and can be analysed again |

`existing_report.href` is filled only for a staff caller authorized for that patient. The chat channel gets only the
report's id, type and status.

## Duplicates and concurrency

- **Same attachment twice.** `409 DIAGNOSTIC_ALREADY_ANALYZED`, with the existing report.
- **Same image again for the same patient.** `409 DIAGNOSTIC_DUPLICATE_IMAGE`.
- **Same modality in the same encounter (A14).** The database allows one request per encounter and type, so the
  answer is `409 DIAGNOSTIC_ALREADY_EXISTS_FOR_ENCOUNTER` with the existing report. On the staff route this is checked
  before the file is stored or sent to the Agent.
- **Simultaneous submissions.** Within one Backend worker, analyses of the same encounter and type run one after the
  other, so the second gets the 409 without a second Agent call. Across workers, the database index decides: the losing
  analysis is rolled back whole and answered with the same 409. No index was changed.
- Analyses without an encounter are not limited by A14.

## Timeouts and retries

- `504 DIAGNOSTIC_AGENT_TIMEOUT` or `503 DIAGNOSTIC_AGENT_UNAVAILABLE`: the attachment is `failed`. Analyse **the same
  `attachment_id`** again later; there is no need to upload it again.
- `409 DIAGNOSTIC_ANALYSIS_IN_PROGRESS`: wait, then poll `GET /api/v1/diagnostics/attachments/{attachment_id}`.
- Do not retry 4xx answers other than 409 `IN_PROGRESS`.

## Configuration (Backend .env)

| variable | default | meaning |
| --- | --- | --- |
| `DIAGNOSTIC_AGENT_URL` | `http://127.0.0.1:9100` | the Diagnostic Agent |
| `DIAGNOSTIC_AGENT_TIMEOUT_SECONDS` | 15 | HTTP read timeout of one Agent call (60 recommended on a CPU-only demo machine) |
| `DIAGNOSTIC_ANALYSIS_DEADLINE_SECONDS` | 60 | whole Agent call, end to end |
| `DIAGNOSTIC_PROCESSING_STALE_SECONDS` | 300 | after this, a `processing` claim may be taken over |
| `DIAGNOSTIC_MAX_UPLOAD_BYTES` | (existing setting) | upload size limit |
