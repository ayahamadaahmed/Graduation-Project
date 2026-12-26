# Phase 2A — Backend Integration Notes

These notes cover the mock interactions that Phase 2A introduced or changed, the data shapes they use, where the boundaries between interface, state and service sit, and which operations will need real APIs later. **They do not define or change any official backend contract.** Where the handoff or SRS documents no contract, these notes say so rather than invent one.

## 1. Boundaries

```
UI (React)                      Shared demo state                 Mock service (plain JS)
─────────────────────────       ───────────────────────────       ─────────────────────────────
AIChatInterface.jsx  ──────────▶ getAssistantReply(query, ctx) ──▶ assistantService.js (replies)
   │ escalate confirm            DemoContext.createEscalation ──▶ escalationService.buildEscalation
ReceptionPages.jsx   ──────────▶ assignEscalation / resolve…  ──▶ escalationService.applyTransition
DoctorAIReports.jsx  ──────────▶ approveAIDraft / rejectAIDraft / updateSOAPNote (DemoContext)
ErrorBoundary.jsx    (UI only — no data)
                                 localStorage 'medmind-demo-v5'  (persistence + cross-portal sharing)
```

- **The UI depends only on the reply and record shapes below,** not on how they are produced.
- **`assistantService.js` and `escalationService.js` are pure functions** with no React and no I/O. They hold the business rules (intent routing, read-back rules, lifecycle, duplicate guard, scoping) and are unit-tested in `test-suite.js`.
- **`DemoContext` acts as the stand-in backend:**
  - it calls the pure functions;
  - it re-checks the rules inside the state updater (concurrency guard);
  - it writes the audit entry;
  - it persists to localStorage.

  When a real API exists, the context actions are where the calls go. The screens should not need to change.

## 2. Assistant (REC-02)

**Integration point.** `getAssistantReply(query, ctx, { delayMs })` in `src/services/assistantService.js` returns a `Promise<Reply>`. It currently resolves a local mock reply after a short delay.

**Context the UI passes in** (all from the shared state, already limited to what the patient may see):

| Field | Source today |
|---|---|
| `lang` | `s.lang` (`en` or `ar`) |
| `patient` | Patient record (`medications`, `allergies`, `orgIds`, `name`) |
| `reports` | `visibleReports(s, patientId, 'patient')` filtered to `Released` |
| `appointments` | the patient's appointments |
| `doctors`, `providers`, `governorates` | sample directory (`mockProviders.js`) |
| `today` | `TODAY` |
| `openEscalation` | `{ ref, status }` of the patient's active request, or `null` |
| `attachment` | boolean (the demo attachment is never uploaded) |

**Reply shape the UI renders:**

```js
{
  intent: 'emergency'|'escalation'|'report'|'medication'|'booking'|'appointments'|'discovery'|'greeting'|'fallback',
  text: string,                                   // already localised
  actions: [{ kind: 'link', label, to } | { kind: 'escalate', label }],
  emergency?: true,                               // UI shows the emergency notice
  attachmentNote?: string
}
```

**Future integration.** SRS FR-06…FR-11, FR-33 and FR-34 describe the AI orchestrator. The handoff documents **no assistant endpoint, request schema or streaming format**, so the actual call is still undecided (see the open decisions in `docs/product-experience-audit/00_AUDIT_SUMMARY.md`; GAP-19). A real implementation must:

- send only data the patient is authorised to see, and resolve that server-side (not trust the client context);
- keep the safety behaviour now covered by tests:
  - no invented values;
  - no clinical interpretation of results unless clinically governed;
  - emergency guidance without triage claims;
  - a verified emergency number, once confirmed;
- map its response to the reply shape above, or the UI rendering will need a small adapter;
- decide where conversation history is stored. The current UI keeps it in memory for the visit only.

## 3. Front-desk escalations (REC-03)

**Record shape** (`escalationService.buildEscalation`):

```js
{
  id, ref,                       // 'ESC-01001' … (demo sequence; a backend would issue IDs)
  tenantId, providerName,        // provider queue (multi-tenant scope)
  patientId, patientName,
  topic: 'booking'|'unanswered'|'access'|'other',
  note,                          // optional, ≤ 280 chars, typed by the patient
  channel: 'assistant', lang,
  status: 'Open'|'Assigned'|'Resolved',
  createdAt, updatedAt,          // ISO timestamps
  assignee: { id, name } | null,
  resolution: { note, at, by } | null,
  history: [{ status, at, by: { id, name, role } }]
}
```

The record deliberately has **no transcript and no clinical data**.

**Operations that will need real APIs:**

| Mock operation (today) | Rule enforced in the mock | Future API need |
|---|---|---|
| `createEscalation(input)` | One active request per patient per facility; patient must be registered with the facility (UI choice) | Create an escalation in a tenant queue; return a server-issued reference; idempotency key against double submits |
| `escalationsForPatient(list, patientId)` | Patient sees only their own requests | List the current patient's escalations, with status |
| `escalationsForTenant(list, orgId)` | Staff see only their own facility | List the tenant queue (filters: active, resolved), authorised by staff role and tenant |
| `assignEscalation(id)` | Open → Assigned only; assignee = signed-in staff | Assign / claim, with concurrency control (two staff claiming at once) |
| `resolveEscalation(id, note)` | Assigned → Resolved only; note required | Resolve with a patient-visible note |
| Status shown to the patient | Read from shared state | Push or poll for status changes (none exists in the demo; same browser only) |
| Notifications | **None.** The UI states that nothing is sent. | If ever required, a notification service; scope not decided |

**Mapping to documentation.** The SRS `EscalationState` (open → assigned → resolved) matches the lifecycle used here. No escalation endpoint is documented in the handoff's backend–UI mapping. The patient-facing assistant is outside V1 scope according to the handoff (it carries a "V1 exclusion" scope note), so whether this API will exist depends on the scope decision recorded in the audit. Not resolved here.

**Seed data.** `seedEscalations(TODAY, 'pr1', …)` adds two sample requests at pr1. They are for demo only and should be removed when a real API is connected.

## 4. AI clinical draft review (REC-04)

**Changed state fields on AI report records** (`s.reports`, mock data in `mockReports.js`):

| Field | Meaning |
|---|---|
| `status` | `Pending Review` → (`Under Review` after edits) → `Approved` or `Rejected`, final in the demo |
| `version` | Incremented on each saved edit |
| `doctorApproval` | `{ approvedBy, approvedAt, digitalSignature: 'SIG-DEMO-…', doctorNotes, checklist: { subjective, objective, assessment, plan, attest, at } }` |
| `rejectionReason`, `rejectedAt` | Set on rejection |
| `history[]` | `{ status: 'Edited'|'Approved'|'Rejected', at, by, version, note? }` |

**Operations that will need real APIs:**

| Mock action | Future API need |
|---|---|
| `updateSOAPNote(id, soap)` | Save a draft revision (versioned) |
| `approveAIDraft(id, { name, notes, checklist })` | Clinician approval / sign-off, with the identity taken from the authenticated session (not the client), an attestation record, and a real signature mechanism if one is required. The `SIG-DEMO-` reference is not a signature. |
| `rejectAIDraft(id, reason)` | Rejection with a reason |
| Patient visibility rule (`status === 'Approved'`) | Must be enforced server-side when records are released |

No AI documentation pipeline (transcription, extraction, SOAP generation) is called, and none is shown as running. The teleconsult end-of-call screen labels those steps "planned · not run". Real audio capture and processing would need consent capture, storage and processing services, none of which have contracts in the handoff.

## 5. Error Boundary

The Error Boundary is UI only and needs no backend. If error reporting is added later, `componentDidCatch` is where the error and its `ERR-…` reference would be sent to a monitoring service. That must exclude record data. No such service is configured now.

## 6. Unchanged

- Service adapter contracts (`src/services/apiClient.js`, `appointmentService.js`, `patientService.js` and others) were not modified.
- No API base URL, endpoint, token handling or authentication behaviour was changed.
- The demo reset still clears `medmind-demo-v5` and restores the seed, now including the escalation seed.
