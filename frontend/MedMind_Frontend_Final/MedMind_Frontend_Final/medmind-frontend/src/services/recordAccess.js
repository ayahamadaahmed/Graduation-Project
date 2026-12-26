// MedMind record visibility — ONE rule for who may see which report, note or document
// (Phase 2B Final, work package B). Every patient and staff screen reads through these helpers:
// patient dashboard, Reports, report detail (direct URL included), medical record, the assistant,
// the doctor chart, staff report pages, the lab queue and the provider console.
//
// Plain JS, unit-tested. Frontend demo scoping only — the backend must enforce the same rules.
//
// Reviewed ≠ Released (U8, resolved here from the handoff):
//   - Lab / radiology results: the patient sees a result only once it is Released (or later Amended).
//     "Reviewed" means a reviewer approved it; it stays internal until a reviewer releases it
//     (doc 01 §6.5 statuses draft · under_review · released · amended; patient timeline = "released
//     clinical artefacts only"; L-07 four-eyes release).
//   - AI clinical drafts: clinician approval (2A) signs the note; releasing it to the patient is a
//     separate doctor action (discovery doc 10 §9: clinical note status draft · reviewed · signed and
//     release_status not_released · released · withheld; doc 01 §6.4 "Clinical notes write, sign,
//     review, release"; doc 03 §3.8 "Notes: write, sign, release").
//     So Approved ≠ Released for AI notes too.
//   - Doctor-written clinical notes: hidden from the patient until the doctor releases them.
//   - Patient uploads: always visible to their owner, always labelled as the patient's own upload,
//     never presented as verified, and shown with whatever review state they actually have.
import { doctorVisitsWith } from './appointmentLifecycle.js'

export const ORIGIN = Object.freeze({ UPLOAD: 'patient-upload', LAB: 'lab-result', RADIOLOGY: 'radiology-result', AI: 'ai-draft', REPORT: 'provider-report' })

export const originOf = r =>
  !r ? null
    : r.source === 'patient' ? ORIGIN.UPLOAD
      : r.source === 'ai_engine' ? ORIGIN.AI
        : r.type === 'Radiology' ? ORIGIN.RADIOLOGY
          : r.type === 'Laboratory' ? ORIGIN.LAB
            : ORIGIN.REPORT

export const ORIGIN_LABEL = Object.freeze({
  [ORIGIN.UPLOAD]: ['Uploaded by the patient', 'رفعه المريض'],
  [ORIGIN.LAB]: ['Laboratory result', 'نتيجة معملية'],
  [ORIGIN.RADIOLOGY]: ['Radiology report', 'تقرير أشعة'],
  [ORIGIN.AI]: ['AI documentation draft', 'مسودة توثيق بالذكاء الاصطناعي'],
  [ORIGIN.REPORT]: ['Provider report', 'تقرير مقدم الخدمة']
})

export const RELEASED_STATUSES = Object.freeze(['Released', 'Amended'])
export const isReleased = r => !!r && RELEASED_STATUSES.includes(r.status)
export const aiReleased = r => !!r && r.status === 'Approved' && r.release?.status === 'released'
export const noteReleased = n => !!n && n.release?.status === 'released'

/** Is this report part of the patient's own record view? */
export function patientCanSee(r, patientId) {
  if (!r || !patientId || r.patientId !== patientId) return false
  const o = originOf(r)
  if (o === ORIGIN.UPLOAD) return true
  if (o === ORIGIN.AI) return aiReleased(r)
  return isReleased(r)
}

export const patientReports = (s, patientId) => (s?.reports || []).filter(r => patientCanSee(r, patientId))
export const patientNotes = (s, patientId) => (s?.notes || []).filter(n => n.patientId === patientId && noteReleased(n))
// Released results from providers (what the assistant may quote): never uploads, never drafts.
export const releasedResults = (s, patientId) => patientReports(s, patientId).filter(r => [ORIGIN.LAB, ORIGIN.RADIOLOGY, ORIGIN.REPORT].includes(originOf(r)))

/** Care relationship (2B.2): a doctor has seen / is seeing the patient — a pending request is not one. */
export const hasCare = (s, actor, patientId) =>
  actor?.role === 'doctor' && doctorVisitsWith(s?.appointments || [], { staffId: actor.staffId, orgId: actor.orgId, patientId }).length > 0

/**
 * Staff access to a report: 'content' (values, file, SOAP), 'metadata' (title, origin, dates, status
 * only) or null (not shown at all).
 *   doctor   — care relationship required; released lab / radiology results and the patient's uploads;
 *              own AI drafts (any status); colleagues' AI notes once approved. Never unreleased results.
 *   lab      — own lab's results (any status) and uploads the patient addressed to this lab. Never AI
 *              documentation, never other providers' reports, never the full chart.
 *   provider — own organisation's reports as metadata only (doc 03 §3.8: provider admin has no
 *              clinical read).
 *   reception, admin (platform) — none.
 */
export function staffAccess(s, actor, r) {
  if (!r || !actor) return null
  const o = originOf(r)
  switch (actor.role) {
    case 'doctor': {
      if (o === ORIGIN.AI && r.doctorId === actor.staffId) return 'content'
      if (!hasCare(s, actor, r.patientId)) return null
      if (o === ORIGIN.AI) return r.status === 'Approved' ? 'content' : null
      if (o === ORIGIN.UPLOAD) return 'content'
      return isReleased(r) ? 'content' : null
    }
    case 'lab':
      if (r.providerId !== actor.orgId) return null
      return o === ORIGIN.AI ? null : 'content'
    case 'provider':
      return r.providerId === actor.orgId ? 'metadata' : null
    default:
      return null
  }
}

export const staffReports = (s, actor, patientId) =>
  (s?.reports || []).filter(r => (!patientId || r.patientId === patientId) && staffAccess(s, actor, r))

/** Doctor notes visible to staff: the treating doctors of this patient only. */
export const staffNotes = (s, actor, patientId) =>
  actor?.role === 'doctor' && hasCare(s, actor, patientId) ? (s?.notes || []).filter(n => n.patientId === patientId) : []

/** Can this doctor open the patient's chart at all? (2B.2 care relationship; pending requests don't count.) */
export const canOpenChart = (s, actor, patientId) => hasCare(s, actor, patientId)

// Patient-facing status words: an internal stage is never shown as if it were a result.
export function patientStatusLabel(r, ar = false) {
  const o = originOf(r)
  if (o === ORIGIN.UPLOAD) {
    if (r.status === 'Reviewed') return ar ? 'اطّلع عليه فريق الرعاية (ليس تحققًا)' : 'Seen by your care team (not a verification)'
    return ar ? 'لم تتم مراجعته بعد' : 'Not reviewed yet'
  }
  if (r.status === 'Amended') return ar ? 'معدّل' : 'Amended'
  return ar ? 'صادر' : 'Released'
}

// ---------------------------------------------------------------------------
// Patient uploads (P-30 adaptation) — validated again in the state operation, not only in the form.
// ---------------------------------------------------------------------------
export const UPLOAD_CATEGORIES = Object.freeze(['Laboratory Test', 'Radiology / Imaging', 'Medical Report', 'Prescription', 'Other'])
export const UPLOAD_TYPES = Object.freeze(['application/pdf', 'image/jpeg', 'image/png'])
export const UPLOAD_MAX_BYTES = 1.5 * 1024 * 1024
export const UPLOAD_TITLE_MAX = 120
export const UPLOAD_TEXT_MAX = 500

/** Returns { ok } or { ok:false, error, field }. today: ISO date; actor: the signed-in patient. */
export function validateUpload(s, u, actor = {}, { today = new Date().toISOString().slice(0, 10) } = {}) {
  if (actor.role !== 'patient' || !actor.patientId) return { ok: false, error: 'role-not-allowed' }
  if (!u) return { ok: false, error: 'missing' }
  if (u.patientId && u.patientId !== actor.patientId) return { ok: false, error: 'not-your-report' }
  const title = String(u.title || '').trim()
  if (!title) return { ok: false, error: 'title-required', field: 'title' }
  if (title.length > UPLOAD_TITLE_MAX) return { ok: false, error: 'title-too-long', field: 'title' }
  if (!UPLOAD_CATEGORIES.includes(u.category)) return { ok: false, error: 'category-required', field: 'category' }
  if (!u.date) return { ok: false, error: 'date-required', field: 'date' }
  if (String(u.date) > today) return { ok: false, error: 'date-in-future', field: 'date' }
  if (!UPLOAD_TYPES.includes(u.fileType)) return { ok: false, error: 'file-type', field: 'file' }
  if (!(u.fileSize > 0) || u.fileSize > UPLOAD_MAX_BYTES) return { ok: false, error: 'file-size', field: 'file' }
  if (String(u.description || '').length > UPLOAD_TEXT_MAX) return { ok: false, error: 'text-too-long', field: 'description' }
  if (u.encounter && !(s?.appointments || []).some(a => a.patientId === actor.patientId && a.encounter === u.encounter)) return { ok: false, error: 'encounter-not-yours', field: 'encounter' }
  return { ok: true }
}

/** A treating doctor records that they read a patient upload (2B.1/2B.2 behaviour, now checked). */
export function applyStaffUploadReview(s, r, actor = {}, { note = '', status, at = new Date().toISOString() } = {}) {
  if (!r) return { ok: false, error: 'not-found' }
  if (originOf(r) !== ORIGIN.UPLOAD) return { ok: false, error: 'not-an-upload' }
  if (actor.role !== 'doctor' || staffAccess(s, actor, r) !== 'content') return { ok: false, error: 'no-access' }
  if (!['Pending Review', 'Reviewed'].includes(status)) return { ok: false, error: 'invalid-transition' }
  const text = String(note).trim()
  if (!text) return { ok: false, error: 'note-required' }
  if (text.length > UPLOAD_TEXT_MAX) return { ok: false, error: 'text-too-long' }
  return {
    ok: true,
    record: {
      ...r, reviewNote: text, status, reviewedBy: `${actor.name} (${actor.staffId})`, reviewedAt: at,
      history: [...(r.history || []), { status, at, by: actor.name, role: 'doctor', note: status === 'Reviewed' ? 'Read by the treating doctor (not a verification)' : 'Doctor review in progress' }]
    }
  }
}

/** Approved AI note → released to the patient: the doctor who signed it, once. */
export function applyAIRelease(r, actor = {}, { at = new Date().toISOString() } = {}) {
  if (!r || originOf(r) !== ORIGIN.AI) return { ok: false, error: 'not-found' }
  if (actor.role !== 'doctor' || r.doctorId !== actor.staffId) return { ok: false, error: 'not-your-report' }
  if (r.status !== 'Approved') return { ok: false, error: 'approve-first' }
  if (r.release?.status === 'released') return { ok: false, error: 'already' }
  return {
    ok: true,
    record: { ...r, release: { status: 'released', at, by: actor.name }, history: [...(r.history || []), { status: 'Released', at, by: actor.name, version: r.version || 1, note: 'Released to the patient' }] }
  }
}

/** Doctor-written note → released to the patient (own note only). A released note is locked. */
export function applyNoteRelease(n, actor = {}, { at = new Date().toISOString() } = {}) {
  if (!n) return { ok: false, error: 'not-found' }
  if (actor.role !== 'doctor' || n.doctorId !== actor.staffId) return { ok: false, error: 'not-your-note' }
  if (n.release?.status === 'released') return { ok: false, error: 'already' }
  return { ok: true, record: { ...n, release: { status: 'released', at, by: actor.name } } }
}
