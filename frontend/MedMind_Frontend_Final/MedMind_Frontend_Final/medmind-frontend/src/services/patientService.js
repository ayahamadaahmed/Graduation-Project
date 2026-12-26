// MedMind Patient Service Adapter
// Reads the longitudinal patient record. Demo mode returns the seeded EHR data; the interactive demo
// state (uploads, notes, releases) is owned by context/DemoContext.jsx.
// With VITE_USE_MOCK=false these calls go to the proposed backend contracts:
//   GET /api/v1/patients/me
//   GET /api/v1/patients/:id
//   GET /api/v1/patients/:id/reports
//   GET /api/v1/patients/:id/appointments
import { apiGet, USE_MOCK, delay } from './apiClient.js'
import { patients } from '../data/mockPatients.js'
import { seedReports } from '../data/mockReports.js'
import { seedAppointments } from '../data/mockAppointments.js'

export async function getMyProfile() {
  if (USE_MOCK) {
    await delay(null, 120)
    return patients[0]
  }
  return apiGet('/api/v1/patients/me')
}

export async function getPatient(patientId) {
  if (USE_MOCK) {
    await delay(null, 120)
    return patients.find(p => p.id === patientId) || null
  }
  return apiGet(`/api/v1/patients/${patientId}`)
}

export async function listPatientReports(patientId) {
  if (USE_MOCK) {
    await delay(null, 150)
    return seedReports.filter(r => r.patientId === patientId)
  }
  return apiGet(`/api/v1/patients/${patientId}/reports`)
}

export async function listPatientAppointments(patientId) {
  if (USE_MOCK) {
    await delay(null, 150)
    return seedAppointments.filter(a => a.patientId === patientId)
  }
  return apiGet(`/api/v1/patients/${patientId}/appointments`)
}
