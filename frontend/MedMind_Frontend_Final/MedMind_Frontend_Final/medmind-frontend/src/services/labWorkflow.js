// MedMind laboratory workflow — MOCK operations and rules (Phase 2B Final, work package A).
//
// Plain JS (no React) so every rule is unit-tested under Node. DemoContext applies these to the shared
// demo state (localStorage). Nothing here talks to a server and none of it is production authorisation:
// a real backend must enforce the same role, tenant, status and four-eyes rules server-side.
//
// Three separate statuses (they describe different things and are never merged):
//   1. Appointment status — Pending · Confirmed · Checked In · Completed · Cancelled (appointmentLifecycle.js).
//      Confirm / cancel / reschedule / arrival of a lab booking is a FRONT-DESK job: the lab's receptionist
//      or provider admin (doc 03 §3.3 "Confirm pending booking: Adm, Rec"; lab_staff "—").
//   2. Specimen status (on the appointment, `a.specimen`) — Awaiting collection → Collected → In progress
//      → Resulted. L-05 documents "Collect specimen (type, barcode, collected at)" with "Barcode required";
//      L-01 counts received / accepted / collected / in progress / resulted. Lab staff only (doc 03 §3.9).
//   3. Report status (on the report) — Draft → Under Review → Reviewed → Released.
//      Backend statuses are draft · under_review · released · amended (doc 01 §6.5). The reviewer's
//      approval is shown as "Reviewed" and does NOT release: release is a second, explicit reviewer action
//      (L-07 "reviewer: Approve/Reject, Release (not own work)"). Four-eyes: REPORT_RELEASE_REQUIRES_
//      DISTINCT_REVIEWER=true — the reviewer must hold the diagnostic_reviewer add-on and must not be the
//      person who entered or submitted the result (SELF_REVIEW_NOT_ALLOWED).
// Not simulated: document quarantine (L-09), amendments after release (L-07 "Amend"), referrals (L-02/L-03)
// and lab walk-ins (L-10, GAP-07). See PHASE_2B_FINAL_IMPLEMENTATION_REPORT.md.

export const LAB_REPORT = Object.freeze({ DRAFT: 'Draft', UNDER_REVIEW: 'Under Review', REVIEWED: 'Reviewed', RELEASED: 'Released' })
// An older seed status kept for the radiology sample (R-3); treated exactly like a draft.
export const DRAFT_STATUSES = Object.freeze(['Draft', 'Processing'])

export const SPECIMEN = Object.freeze({ AWAITING: 'Awaiting collection', COLLECTED: 'Collected', IN_PROGRESS: 'In progress', RESULTED: 'Resulted' })
export const SPECIMEN_TYPES = Object.freeze([
  { id: 'blood-edta', en: 'Blood (EDTA tube)', ar: 'دم (أنبوب EDTA)' },
  { id: 'blood-serum', en: 'Blood (serum)', ar: 'دم (مصل)' },
  { id: 'urine', en: 'Urine', ar: 'بول' },
  { id: 'swab', en: 'Swab', ar: 'مسحة' },
  { id: 'other', en: 'Other', ar: 'أخرى' }
])
// Flags come from the lab's code list only (L-06). Demo code list; shown as issued, never interpreted.
export const FLAG_CODES = Object.freeze(['', 'N', 'H', 'L', 'A'])
export const RESULT_LIMITS = Object.freeze({ test: 80, value: 40, unit: 20, range: 40, rows: 30, comment: 500 })
export const REASON_MIN = 3

const BARCODE_RE = /^[A-Za-z0-9-]{4,32}$/
const NUMERIC_START = /^[<>≤≥]?\s*-?\d/
const NUMERIC_RE = /^[<>≤≥]?\s*-?\d+(\.\d+)?$/

export const isLabAppointment = a => !!a && (a.kind === 'lab' || (!a.doctorId && !!a.serviceName))
export const specimenStatus = a => a?.specimen?.status || SPECIMEN.AWAITING

const stamp = (actor, at) => ({ at, by: actor.name || actor.role, byId: actor.staffId || null, role: actor.role })

// ---------------------------------------------------------------------------
// Specimen (lab staff)
// ---------------------------------------------------------------------------

function labStaffOn(a, actor) {
  if (!a) return { ok: false, error: 'not-found' }
  if (actor.role !== 'lab') return { ok: false, error: 'role-not-allowed' }
  if (!isLabAppointment(a)) return { ok: false, error: 'not-a-lab-booking' }
  if (a.providerId !== actor.orgId) return { ok: false, error: 'other-provider' }
  return { ok: true }
}

/** L-05 Collect specimen: the patient must have arrived (checked in at the lab desk); barcode and type required. */
export function checkCollect(list, a, actor = {}, { barcode = '', type = '' } = {}) {
  const base = labStaffOn(a, actor)
  if (!base.ok) return base
  if (a.status !== 'Checked In') return { ok: false, error: 'not-arrived' }
  if (specimenStatus(a) !== SPECIMEN.AWAITING) return { ok: false, error: 'already-collected' }
  const code = String(barcode).trim()
  if (!code) return { ok: false, error: 'barcode-required' }
  if (!BARCODE_RE.test(code)) return { ok: false, error: 'barcode-format' }
  if (!SPECIMEN_TYPES.some(t => t.id === type)) return { ok: false, error: 'type-required' }
  if ((list || []).some(x => x.id !== a.id && x.providerId === a.providerId && x.specimen?.barcode === code)) return { ok: false, error: 'barcode-in-use' }
  return { ok: true }
}

export function applyCollect(list, a, actor = {}, { barcode = '', type = '', at = new Date().toISOString() } = {}) {
  const v = checkCollect(list, a, actor, { barcode, type })
  if (!v.ok) return v
  const typeLabel = SPECIMEN_TYPES.find(t => t.id === type).en
  return {
    ok: true,
    record: {
      ...a,
      specimen: {
        status: SPECIMEN.COLLECTED,
        barcode: String(barcode).trim(),
        type,
        collectedAt: at,
        collectedBy: actor.name || actor.role,
        history: [...(a.specimen?.history || []), { status: SPECIMEN.COLLECTED, ...stamp(actor, at), note: `${typeLabel} · barcode ${String(barcode).trim()}` }]
      }
    }
  }
}

/** Demo stage (L-01 counts "in progress"): the collected specimen is being processed. */
export function applyStartProcessing(a, actor = {}, { at = new Date().toISOString() } = {}) {
  const base = labStaffOn(a, actor)
  if (!base.ok) return base
  if (specimenStatus(a) !== SPECIMEN.COLLECTED) return { ok: false, error: 'not-collected' }
  return {
    ok: true,
    record: { ...a, specimen: { ...a.specimen, status: SPECIMEN.IN_PROGRESS, history: [...(a.specimen.history || []), { status: SPECIMEN.IN_PROGRESS, ...stamp(actor, at), note: 'Processing started' }] } }
  }
}

export const markResulted = (a, actor = {}, at = new Date().toISOString()) =>
  a && a.specimen && a.specimen.status !== SPECIMEN.RESULTED
    ? { ...a, specimen: { ...a.specimen, status: SPECIMEN.RESULTED, history: [...(a.specimen.history || []), { status: SPECIMEN.RESULTED, ...stamp(actor, at), note: 'Result submitted for review' }] } }
    : a

// ---------------------------------------------------------------------------
// Result values (L-06): analyte rows as issued by the lab — never generated, never interpreted.
// ---------------------------------------------------------------------------

export const emptyRow = () => ({ test: '', value: '', unit: '', range: '', flag: '' })
const clean = r => ({ test: String(r.test || '').trim(), value: String(r.value || '').trim(), unit: String(r.unit || '').trim(), range: String(r.range || '').trim(), flag: String(r.flag || '').trim() })
const isBlank = r => !r.test && !r.value && !r.unit && !r.range && !r.flag

/** Maps validateResults() row numbers (blank rows skipped) back to the rows as the form shows them. */
export const formErrors = (formRows, errors) => {
  const idx = (formRows || []).map((r, i) => ({ r: clean(r), i })).filter(x => !isBlank(x.r)).map(x => x.i)
  return (errors || []).map(e => ({ ...e, row: e.row < 0 ? e.row : idx[e.row] }))
}

/** Returns { ok, rows, errors: [{ row, field, code }] }. Blank rows are ignored; at least one row is required. */
export function validateResults(results) {
  const rows = (results || []).map(clean).filter(r => !isBlank(r))
  const errors = []
  if (!rows.length) return { ok: false, rows, errors: [{ row: -1, field: 'rows', code: 'no-results' }] }
  if (rows.length > RESULT_LIMITS.rows) errors.push({ row: -1, field: 'rows', code: 'too-many-rows' })
  rows.forEach((r, i) => {
    if (!r.test) errors.push({ row: i, field: 'test', code: 'required' })
    if (!r.value) errors.push({ row: i, field: 'value', code: 'required' })
    else if (NUMERIC_START.test(r.value) && !NUMERIC_RE.test(r.value)) errors.push({ row: i, field: 'value', code: 'number-format' })
    ;['test', 'value', 'unit', 'range'].forEach(f => { if (r[f].length > RESULT_LIMITS[f]) errors.push({ row: i, field: f, code: 'too-long' }) })
    if (!FLAG_CODES.includes(r.flag)) errors.push({ row: i, field: 'flag', code: 'flag-not-in-code-list' })
  })
  return { ok: errors.length === 0, rows, errors }
}

// ---------------------------------------------------------------------------
// Report lifecycle
// ---------------------------------------------------------------------------

const nextLabId = reports => 'LR-' + String((reports || []).reduce((mx, r) => {
  const m = /^LR-(\d+)$/.exec(String(r.id || ''))
  return m ? Math.max(mx, Number(m[1])) : mx
}, 100) + 1)

const entry = (status, actor, at, note) => ({ status, ...stamp(actor, at), note })
const ownWork = (r, actor) => !!actor.staffId && (r.lab?.authorId === actor.staffId || r.lab?.submittedById === actor.staffId)

export const activeReportFor = (reports, apptId) => (reports || []).find(r => r.appointmentId === apptId && r.source === 'provider')

/** L-06 Save draft: a new result report for a lab booking whose specimen has been collected. */
export function buildResultDraft(s, a, actor = {}, { results, comment = '', at = new Date().toISOString() } = {}) {
  const base = labStaffOn(a, actor)
  if (!base.ok) return base
  if (![SPECIMEN.COLLECTED, SPECIMEN.IN_PROGRESS].includes(specimenStatus(a))) return { ok: false, error: 'not-collected' }
  if (activeReportFor(s.reports, a.id)) return { ok: false, error: 'report-exists' }
  const v = validateResults(results)
  if (!v.ok) return { ok: false, error: 'invalid-results', errors: v.errors }
  if (String(comment).length > RESULT_LIMITS.comment) return { ok: false, error: 'text-too-long' }
  return {
    ok: true,
    record: {
      id: nextLabId(s.reports),
      name: a.serviceName,
      category: 'Laboratory Test',
      type: 'Laboratory',
      source: 'provider',
      patientId: a.patientId,
      providerId: a.providerId,
      branch: a.branch || '',
      appointmentId: a.id,
      encounter: a.encounter || '',
      specimenBarcode: a.specimen?.barcode || '',
      date: String(at).slice(0, 10),
      status: LAB_REPORT.DRAFT,
      results: v.rows,
      notes: String(comment).trim(),
      lab: { authorId: actor.staffId || null, authorName: actor.name || actor.role, createdAt: at },
      history: [entry(LAB_REPORT.DRAFT, actor, at, 'Result draft saved')]
    }
  }
}

function labStaffOnReport(r, actor) {
  if (!r) return { ok: false, error: 'not-found' }
  if (actor.role !== 'lab') return { ok: false, error: 'role-not-allowed' }
  if (r.source !== 'provider') return { ok: false, error: 'not-a-lab-result' }
  if (r.providerId !== actor.orgId) return { ok: false, error: 'other-provider' }
  return { ok: true }
}

/** Edit a draft (or a draft returned by the reviewer). */
export function applyDraftUpdate(r, actor = {}, { results, comment, at = new Date().toISOString() } = {}) {
  const base = labStaffOnReport(r, actor)
  if (!base.ok) return base
  if (!DRAFT_STATUSES.includes(r.status)) return { ok: false, error: 'not-a-draft' }
  const v = validateResults(results)
  if (!v.ok) return { ok: false, error: 'invalid-results', errors: v.errors }
  if (comment != null && String(comment).length > RESULT_LIMITS.comment) return { ok: false, error: 'text-too-long' }
  return {
    ok: true,
    record: {
      ...r,
      status: LAB_REPORT.DRAFT,
      results: v.rows,
      notes: comment != null ? String(comment).trim() : r.notes,
      lab: { ...(r.lab || {}), authorId: r.lab?.authorId || actor.staffId || null, authorName: r.lab?.authorName || actor.name || actor.role, editedAt: at },
      history: [...(r.history || []), entry(LAB_REPORT.DRAFT, actor, at, 'Draft updated')]
    }
  }
}

/** L-07 lab_staff "Submit": the draft goes to the review queue. Values are not changed on the way. */
export function applySubmit(r, actor = {}, { at = new Date().toISOString() } = {}) {
  const base = labStaffOnReport(r, actor)
  if (!base.ok) return base
  if (!DRAFT_STATUSES.includes(r.status)) return { ok: false, error: 'not-a-draft' }
  const v = validateResults(r.results)
  if (!v.ok) return { ok: false, error: 'invalid-results', errors: v.errors }
  return {
    ok: true,
    record: {
      ...r,
      status: LAB_REPORT.UNDER_REVIEW,
      returned: null,
      lab: { ...(r.lab || {}), submittedById: actor.staffId || null, submittedByName: actor.name || actor.role, submittedAt: at },
      history: [...(r.history || []), entry(LAB_REPORT.UNDER_REVIEW, actor, at, 'Submitted for review')]
    }
  }
}

function reviewerOn(r, actor) {
  const base = labStaffOnReport(r, actor)
  if (!base.ok) return base
  if (!actor.reviewer) return { ok: false, error: 'reviewer-role-required' }
  if (ownWork(r, actor)) return { ok: false, error: 'self-review-not-allowed' }
  return { ok: true }
}

/** L-07 reviewer "Approve / Reject". Approve records the review only — it does not release. */
export function applyReview(r, actor = {}, { decision, reason = '', at = new Date().toISOString() } = {}) {
  const base = reviewerOn(r, actor)
  if (!base.ok) return base
  if (r.status !== LAB_REPORT.UNDER_REVIEW) return { ok: false, error: 'not-under-review' }
  if (decision === 'approve') {
    return {
      ok: true,
      record: {
        ...r,
        status: LAB_REPORT.REVIEWED,
        lab: { ...(r.lab || {}), reviewedById: actor.staffId, reviewedByName: actor.name || actor.role, reviewedAt: at },
        history: [...(r.history || []), entry(LAB_REPORT.REVIEWED, actor, at, 'Reviewed and approved · not released yet')]
      }
    }
  }
  if (decision === 'reject') {
    const why = String(reason).trim()
    if (why.length < REASON_MIN) return { ok: false, error: 'reason-required' }
    if (why.length > RESULT_LIMITS.comment) return { ok: false, error: 'text-too-long' }
    return {
      ok: true,
      record: {
        ...r,
        status: LAB_REPORT.DRAFT,
        returned: { reason: why, by: actor.name || actor.role, byId: actor.staffId, at },
        history: [...(r.history || []), entry(LAB_REPORT.DRAFT, actor, at, `Returned for correction · ${why}`)]
      }
    }
  }
  return { ok: false, error: 'decision-required' }
}

/** L-07 reviewer "Release (not own work)": only a reviewed report can be released to the patient. */
export function applyRelease(r, actor = {}, { at = new Date().toISOString() } = {}) {
  const base = reviewerOn(r, actor)
  if (!base.ok) return base
  if (r.status !== LAB_REPORT.REVIEWED) return { ok: false, error: r.status === LAB_REPORT.UNDER_REVIEW ? 'review-first' : 'not-reviewed' }
  return {
    ok: true,
    record: {
      ...r,
      status: LAB_REPORT.RELEASED,
      releasedAt: at,
      lab: { ...(r.lab || {}), releasedById: actor.staffId, releasedByName: actor.name || actor.role, releasedAt: at },
      history: [...(r.history || []), entry(LAB_REPORT.RELEASED, actor, at, 'Released to the patient')]
    }
  }
}

/** Which lifecycle actions this lab user may take on report r (drives the buttons; the ops re-check). */
export function reportActions(r, actor = {}) {
  if (!r || labStaffOnReport(r, actor).ok === false) return []
  const out = []
  if (DRAFT_STATUSES.includes(r.status)) out.push('edit', 'submit')
  if (r.status === LAB_REPORT.UNDER_REVIEW && reviewerOn(r, actor).ok) out.push('approve', 'reject')
  if (r.status === LAB_REPORT.REVIEWED && reviewerOn(r, actor).ok) out.push('release')
  return out
}

// ---------------------------------------------------------------------------
// Patient uploads addressed to this lab (existing demo behaviour, kept): staff may record that they
// inspected the document. "Reviewed" never means verified, and an upload is never "Released".
// ---------------------------------------------------------------------------

export const UPLOAD_FLOW = Object.freeze({ 'Uploaded by Patient': 'Pending Review', 'Pending Review': 'Reviewed' })

export function applyUploadReview(r, actor = {}, { to, note = '', at = new Date().toISOString() } = {}) {
  if (!r) return { ok: false, error: 'not-found' }
  if (r.source !== 'patient') return { ok: false, error: 'not-an-upload' }
  if (actor.role !== 'lab') return { ok: false, error: 'role-not-allowed' }
  if (r.providerId !== actor.orgId) return { ok: false, error: 'other-provider' }
  if (UPLOAD_FLOW[r.status] !== to) return { ok: false, error: 'invalid-transition' }
  if (String(note).length > RESULT_LIMITS.comment) return { ok: false, error: 'text-too-long' }
  return {
    ok: true,
    record: {
      ...r,
      status: to,
      reviewNote: String(note).trim() || r.reviewNote || '',
      ...(to === 'Reviewed' ? { reviewedBy: actor.name || actor.role, reviewedAt: at } : {}),
      history: [...(r.history || []), entry(to, actor, at, to === 'Reviewed' ? 'Document inspected by lab staff (not a verification)' : 'Review started')]
    }
  }
}

// ---------------------------------------------------------------------------
// Queues and dashboard figures — all counted from shared state, scoped to one lab.
// ---------------------------------------------------------------------------

const byWhen = (x, y) => (String(x.date) + x.time).localeCompare(String(y.date) + y.time)
export const labAppointments = (list, orgId) => (list || []).filter(a => a.providerId === orgId && isLabAppointment(a))
export const labReports = (reports, orgId) => (reports || []).filter(r => r.providerId === orgId && r.source === 'provider')
export const labUploads = (reports, orgId) => (reports || []).filter(r => r.providerId === orgId && r.source === 'patient')

export const BOOKING_VIEWS = Object.freeze(['today', 'arrived', 'collected', 'upcoming', 'pending', 'all'])

export function labBookings(list, orgId, { view = 'today', today, q = '', patientName = a => a.patientName } = {}) {
  const needle = String(q).trim().toLowerCase()
  return labAppointments(list, orgId).filter(a => {
    const sp = specimenStatus(a)
    if (view === 'today' && !(a.date === today && a.status !== 'Cancelled')) return false
    if (view === 'arrived' && !(a.status === 'Checked In' && sp === SPECIMEN.AWAITING)) return false
    if (view === 'collected' && ![SPECIMEN.COLLECTED, SPECIMEN.IN_PROGRESS].includes(sp)) return false
    if (view === 'upcoming' && !(a.status === 'Confirmed' && String(a.date) >= today)) return false
    if (view === 'pending' && !(a.status === 'Pending' && String(a.date) >= today)) return false
    if (needle) {
      const hay = [a.id, a.encounter, a.patientId, a.serviceName, a.specimen?.barcode, patientName(a)].filter(Boolean).map(x => String(x).toLowerCase())
      if (!hay.some(x => x.includes(needle))) return false
    }
    return true
  }).sort(byWhen)
}

export function labDashboard(s, orgId, today) {
  const appts = labAppointments(s.appointments, orgId)
  const reps = labReports(s.reports, orgId)
  const ups = labUploads(s.reports, orgId)
  const withReport = new Set(reps.map(r => r.appointmentId).filter(Boolean))
  return {
    pendingRequests: appts.filter(a => a.status === 'Pending' && String(a.date) >= today).length,
    confirmed: appts.filter(a => a.status === 'Confirmed' && String(a.date) >= today).length,
    expectedToday: appts.filter(a => a.date === today && a.status === 'Confirmed').length,
    awaitingCollection: appts.filter(a => a.status === 'Checked In' && specimenStatus(a) === SPECIMEN.AWAITING).length,
    inProgress: appts.filter(a => [SPECIMEN.COLLECTED, SPECIMEN.IN_PROGRESS].includes(specimenStatus(a)) && !withReport.has(a.id)).length
      + reps.filter(r => DRAFT_STATUSES.includes(r.status)).length,
    awaitingReview: reps.filter(r => r.status === LAB_REPORT.UNDER_REVIEW).length,
    reviewedNotReleased: reps.filter(r => r.status === LAB_REPORT.REVIEWED).length,
    released: reps.filter(r => r.status === LAB_REPORT.RELEASED).length,
    uploadsToReview: ups.filter(r => ['Uploaded by Patient', 'Pending Review'].includes(r.status)).length
  }
}
