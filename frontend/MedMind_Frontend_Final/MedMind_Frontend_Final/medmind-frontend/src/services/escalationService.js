// MedMind front-desk escalations — MOCK record model and lifecycle (Phase 2A, REC-03).
//
// Plain JS (no React) so the rules are unit-tested under Node. DemoContext stores the records in the
// shared demo state (localStorage), which is what connects the patient assistant to the reception
// escalations queue across the two portals. Nothing here sends a message or notifies anyone.
//
// Lifecycle (SRS EscalationState: open → assigned → resolved):
//   Open ──assign──▶ Assigned ──resolve──▶ Resolved
//
// Data minimisation: a record carries who asked, which provider queue it belongs to, a topic the
// patient chose, and an optional short note the patient typed. No conversation transcript and no
// clinical data is copied into it.
//
// Future integration: these records map to an escalation queue API (FR-10, FR-11). No endpoint is
// documented in the handoff yet, so none is assumed here.

export const ESC_STATUS = Object.freeze({ OPEN: 'Open', ASSIGNED: 'Assigned', RESOLVED: 'Resolved' })

export const ESC_TOPICS = Object.freeze([
  { id: 'booking', en: 'Booking or appointment', ar: 'حجز أو موعد' },
  { id: 'unanswered', en: 'Question the assistant couldn’t answer', ar: 'سؤال لم يُجب عنه المساعد' },
  { id: 'access', en: 'Account or access', ar: 'الحساب أو الدخول' },
  { id: 'other', en: 'Something else', ar: 'موضوع آخر' }
])

export const NOTE_MAX = 280

// UI helpers shared by the patient assistant and the reception queue.
export const ESC_BADGE = Object.freeze({ [ESC_STATUS.OPEN]: 'warn', [ESC_STATUS.ASSIGNED]: 'info', [ESC_STATUS.RESOLVED]: 'success' })
const STATUS_AR = { [ESC_STATUS.OPEN]: 'مفتوح', [ESC_STATUS.ASSIGNED]: 'تم الإسناد', [ESC_STATUS.RESOLVED]: 'تم الحل' }
export const statusLabel = (status, lang = 'en') => (lang === 'ar' ? STATUS_AR[status] || status : status)

export const topicLabel = (id, lang = 'en') => {
  const tp = ESC_TOPICS.find(x => x.id === id) || ESC_TOPICS[ESC_TOPICS.length - 1]
  return lang === 'ar' ? tp.ar : tp.en
}

const TRANSITIONS = {
  [ESC_STATUS.OPEN]: [ESC_STATUS.ASSIGNED],
  [ESC_STATUS.ASSIGNED]: [ESC_STATUS.RESOLVED],
  [ESC_STATUS.RESOLVED]: []
}

export const canTransition = (from, to) => (TRANSITIONS[from] || []).includes(to)

export const isActive = e => e && e.status !== ESC_STATUS.RESOLVED

// One active request per patient per provider queue (prevents duplicate submissions).
export const findActiveEscalation = (list = [], patientId, tenantId) =>
  list.find(e => e.patientId === patientId && (tenantId == null || e.tenantId === tenantId) && isActive(e)) || null

const newestFirst = (a, b) => (Date.parse(b.createdAt) || 0) - (Date.parse(a.createdAt) || 0)

export const escalationsForTenant = (list = [], tenantId) => list.filter(e => e.tenantId === tenantId).sort(newestFirst)

export const escalationsForPatient = (list = [], patientId) => list.filter(e => e.patientId === patientId).sort(newestFirst)

// Timestamps are ISO strings; show them in the viewer's local time (date YYYY-MM-DD, time HH:MM).
const pad = n => String(n).padStart(2, '0')
export const localStamp = iso => {
  const d = new Date(iso)
  if (isNaN(d)) return { date: '', time: '' }
  return { date: `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`, time: `${pad(d.getHours())}:${pad(d.getMinutes())}` }
}

export const nextEscalationRef = (list = []) => {
  const max = list.reduce((m, e) => Math.max(m, Number(String(e.ref || '').replace(/\D/g, '')) || 0), 1000)
  return 'ESC-' + String(max + 1).padStart(5, '0')
}

// Builds a new Open record. Returns { ok, record, duplicate?, error? } without mutating `list`.
export function buildEscalation(list = [], input = {}, now = new Date().toISOString()) {
  const { patientId, patientName, tenantId, providerName, topic, note = '', lang = 'en', channel = 'assistant' } = input
  if (!patientId || !tenantId) return { ok: false, error: 'missing-context' }
  const existing = findActiveEscalation(list, patientId, tenantId)
  if (existing) return { ok: false, duplicate: true, record: existing }
  const ref = nextEscalationRef(list)
  const actor = { id: patientId, name: patientName || patientId, role: 'Patient' }
  const record = {
    id: ref,
    ref,
    tenantId,
    providerName: providerName || tenantId,
    patientId,
    patientName: patientName || patientId,
    topic: ESC_TOPICS.some(x => x.id === topic) ? topic : 'other',
    note: String(note).trim().slice(0, NOTE_MAX),
    channel,
    lang,
    status: ESC_STATUS.OPEN,
    createdAt: now,
    updatedAt: now,
    assignee: null,
    resolution: null,
    history: [{ status: ESC_STATUS.OPEN, at: now, by: actor }]
  }
  return { ok: true, record }
}

// Applies a lifecycle step. Returns { ok, record?, error? }; never mutates `record`.
export function applyTransition(record, to, actor = {}, extra = {}, now = new Date().toISOString()) {
  if (!record) return { ok: false, error: 'not-found' }
  if (!canTransition(record.status, to)) return { ok: false, error: `cannot move from ${record.status} to ${to}` }
  const by = { id: actor.id || 'unknown', name: actor.name || 'Staff', role: actor.role || 'Receptionist' }
  const next = { ...record, status: to, updatedAt: now, history: [...(record.history || []), { status: to, at: now, by }] }
  if (to === ESC_STATUS.ASSIGNED) next.assignee = { id: by.id, name: by.name }
  if (to === ESC_STATUS.RESOLVED) {
    const note = String(extra.note || '').trim()
    if (!note) return { ok: false, error: 'resolution-note-required' }
    next.resolution = { note: note.slice(0, NOTE_MAX), at: now, by }
  }
  return { ok: true, record: next }
}

// Sample queue items for the demo seed (other demo patients at the receptionist's facility).
export const seedEscalations = (todayISO, tenantId = 'pr1', providerName = 'Demo provider') => {
  const at = h => `${todayISO}T${h}:00`
  const a = buildEscalation([], { patientId: 'P-1003', patientName: 'Tarek Mahmoud (Patient B)', tenantId, providerName, topic: 'booking', note: 'Asked to move a follow-up visit to an evening slot.' }, at('08:45')).record
  const b0 = buildEscalation([a], { patientId: 'P-1001', patientName: 'Amina El-Sayed (Patient A)', tenantId, providerName, topic: 'access', note: 'Cannot see a released report.' }, at('09:10')).record
  const b1 = applyTransition(b0, ESC_STATUS.ASSIGNED, { id: 'stf-rec-01', name: 'Reception 01 (Dalia Nabil)' }, {}, at('09:20')).record
  const b = applyTransition(b1, ESC_STATUS.RESOLVED, { id: 'stf-rec-01', name: 'Reception 01 (Dalia Nabil)' }, { note: 'Explained that the report appears after the lab releases it.' }, at('09:35')).record
  return [a, b]
}
