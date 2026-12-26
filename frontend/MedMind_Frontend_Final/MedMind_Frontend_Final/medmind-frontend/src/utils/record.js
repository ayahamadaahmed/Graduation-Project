import { providers, doctors, byId } from '../data/mockProviders.js'
import { patientReports, patientNotes, staffReports, staffNotes, staffAccess, patientStatusLabel } from '../services/recordAccess.js'
// Record views read through services/recordAccess.js (Phase 2B Final): one visibility rule for every screen.
//   viewer 'patient' — released results, released AI notes and doctor notes, and the patient's own uploads.
//   viewer 'staff'   — what the signed-in staff member may open with content (care relationship, own lab).
//                      Without an actor nothing is returned: no role means no access.
export const visibleReports = (s, pid, viewer, actor) =>
  viewer === 'patient'
    ? patientReports(s, pid)
    : staffReports(s, actor, pid).filter(r => staffAccess(s, actor, r) === 'content')

export const visibleNotes = (s, pid, viewer, actor) => (viewer === 'patient' ? patientNotes(s, pid) : staffNotes(s, actor, pid))

export function buildRecord(s, pid, viewer = 'patient', actor) {
  const rows = []
  s.appointments
    .filter(a => a.patientId === pid && ['Completed', 'Checked In'].includes(a.status))
    .forEach(a => rows.push({ date: a.date, type: 'Visit', provider: byId(providers, a.providerId)?.name, doctor: byId(doctors, a.doctorId)?.name, encounter: a.encounter, status: a.status }))
  visibleReports(s, pid, viewer, actor).forEach(r =>
    rows.push({ date: r.date, type: r.name + (r.source === 'patient' ? ' (patient upload)' : ''), provider: byId(providers, r.providerId)?.name || '-', doctor: '-', encounter: r.encounter || '-', status: viewer === 'patient' ? patientStatusLabel(r) : r.status })
  )
  visibleNotes(s, pid, viewer, actor).forEach(n =>
    rows.push({ date: n.date, type: 'Clinical Note', provider: byId(providers, n.providerId)?.name, doctor: byId(doctors, n.doctorId)?.name, encounter: n.encounter, status: n.release?.status === 'released' ? 'Released' : 'Not released' })
  )
  return rows.sort((a, b) => b.date.localeCompare(a.date)).map((r, i) => ({ ...r, id: i }))
}
