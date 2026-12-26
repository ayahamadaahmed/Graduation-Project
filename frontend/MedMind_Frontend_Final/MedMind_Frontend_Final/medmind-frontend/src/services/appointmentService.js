// MedMind Appointment Service Adapter
// Demo mode reads the seeded appointments and echoes writes; the interactive demo state is owned by
// context/DemoContext.jsx (it has to be, because availability rules and conflict checks live there).
// With VITE_USE_MOCK=false these calls go to the proposed backend contracts:
//   GET   /api/v1/appointments?patient_id=&doctor_id=&status=
//   GET   /api/v1/appointments/:id
//   POST  /api/v1/appointments
//   PATCH /api/v1/appointments/:id          (status / reschedule)
import { apiGet, apiPost, apiPatch, USE_MOCK, delay } from './apiClient.js'
import { seedAppointments } from '../data/mockAppointments.js'

const matches = (a, { patientId, doctorId, status }) =>
  (!patientId || a.patientId === patientId) && (!doctorId || a.doctorId === doctorId) && (!status || a.status === status)

export async function listAppointments(filters = {}) {
  if (USE_MOCK) {
    await delay(null, 200)
    return seedAppointments.filter(a => matches(a, filters))
  }
  return apiGet('/api/v1/appointments', {
    patientId: filters.patientId,
    doctorId: filters.doctorId,
    status: filters.status
  })
}

export async function getAppointment(id) {
  if (USE_MOCK) {
    await delay(null, 120)
    return seedAppointments.find(a => a.id === id) || null
  }
  return apiGet(`/api/v1/appointments/${id}`)
}

// Demo mode does not persist here: the booking wizard writes through DemoContext.book so the
// availability and conflict checks stay in one place. This branch only shows the shape the API returns.
export async function createAppointment(payload) {
  if (USE_MOCK) {
    await delay(null, 250)
    return { ...payload, id: 'APT-DEMO-' + Date.now(), status: 'Confirmed' }
  }
  return apiPost('/api/v1/appointments', payload)
}

export async function updateAppointmentStatus(id, status) {
  if (USE_MOCK) {
    await delay(null, 150)
    return { id, status }
  }
  return apiPatch(`/api/v1/appointments/${id}`, { status })
}

export async function rescheduleAppointment(id, { date, time }) {
  if (USE_MOCK) {
    await delay(null, 150)
    return { id, date, time, status: 'Confirmed' }
  }
  return apiPatch(`/api/v1/appointments/${id}`, { date, time, status: 'Confirmed' })
}
