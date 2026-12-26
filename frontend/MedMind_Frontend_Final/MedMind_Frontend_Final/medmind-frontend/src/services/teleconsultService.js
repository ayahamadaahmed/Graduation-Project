// MedMind Teleconsultation & WebRTC Session Service Adapter
// Proposed Backend Contracts:
// GET  /api/v1/teleconsult/sessions (List online consultation sessions)
// POST /api/v1/teleconsult/rooms/:id/join (Get WebRTC ICE servers, tokens, signaling credentials)
// POST /api/v1/teleconsult/rooms/:id/consent (Record participant recording consent)
// POST /api/v1/teleconsult/rooms/:id/end (Conclude session and trigger AI documentation pipeline)

import { apiGet, apiPost, USE_MOCK, delay } from './apiClient.js'
import { seedAppointments } from '../data/mockAppointments.js'

export async function getUpcomingSessions(patientId) {
  if (USE_MOCK) {
    await delay(null, 200)
    return seedAppointments.filter(a => a.visit === 'Online' && a.status === 'Confirmed')
  }
  return apiGet('/api/v1/teleconsult/sessions', { patient_id: patientId })
}

export async function joinTeleconsultRoom(appointmentId) {
  if (USE_MOCK) {
    await delay(null, 300)
    return {
      roomId: `room-medmind-${appointmentId}`,
      signalingUrl: 'wss://telehealth.medmind.demo/ws',
      iceServers: [{ urls: 'stun:stun.l.google.com:19302' }],
      status: 'Ready'
    }
  }
  return apiPost(`/api/v1/teleconsult/rooms/${appointmentId}/join`)
}

export async function recordConsent(appointmentId, consentGranted) {
  if (USE_MOCK) {
    await delay(null, 150)
    return { status: 'recorded', consent: consentGranted ? 'Accepted' : 'Declined' }
  }
  return apiPost(`/api/v1/teleconsult/rooms/${appointmentId}/consent`, { consent: consentGranted })
}

export async function endTeleconsultation(appointmentId, durationSeconds) {
  if (USE_MOCK) {
    await delay(null, 250)
    return {
      status: 'ended',
      appointmentId,
      duration: durationSeconds,
      aiPipelineTriggered: true
    }
  }
  return apiPost(`/api/v1/teleconsult/rooms/${appointmentId}/end`, { duration_seconds: durationSeconds })
}
