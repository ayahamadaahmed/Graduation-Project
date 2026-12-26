// MedMind Clinical AI Documentation & SOAP Engine Service Adapter
// Connects to FastAPI AI microservices: Whisper Speech-to-Text & AraBERT Clinical NLU
// Documented in Graduation Project Report (Section 3.6 Implementation Chapter)
// Proposed Backend Contracts:
// POST /api/v1/ai/pipeline/transcribe (Audio stream -> Whisper bilingual transcription)
// POST /api/v1/ai/pipeline/extract-soap (Transcript -> Structured SOAP JSON note)
// GET  /api/v1/ai/reports/:id (Fetch AI draft with confidence score & warnings)
// PUT  /api/v1/ai/reports/:id/soap (Doctor edit SOAP fields)
// POST /api/v1/ai/reports/:id/approve (Doctor digital sign-off -> publish to EHR)
// POST /api/v1/ai/reports/:id/reject (Doctor rejection with clinical rationale)

import { apiGet, apiPost, apiPut, USE_MOCK, delay } from './apiClient.js'
import { seedReports } from '../data/mockReports.js'

export async function getAIDrafts(doctorId) {
  if (USE_MOCK) {
    await delay(null, 200)
    return seedReports.filter(r => r.category === 'Clinical Documentation')
  }
  return apiGet('/api/v1/ai/reports', { doctor_id: doctorId })
}

export async function getAIDraftById(reportId) {
  if (USE_MOCK) {
    await delay(null, 150)
    return seedReports.find(r => r.id === reportId)
  }
  return apiGet(`/api/v1/ai/reports/${reportId}`)
}

export async function saveSOAPEdits(reportId, soapPayload) {
  if (USE_MOCK) {
    await delay(null, 250)
    return { status: 'saved', version: 2 }
  }
  return apiPut(`/api/v1/ai/reports/${reportId}/soap`, soapPayload)
}

export async function approveAndSignReport(reportId, doctorSignoff) {
  if (USE_MOCK) {
    await delay(null, 350)
    return {
      status: 'approved',
      digitalSignature: 'SIG-VERIFIED-MOCK-' + Date.now(),
      publishedToEHR: true
    }
  }
  return apiPost(`/api/v1/ai/reports/${reportId}/approve`, doctorSignoff)
}

export async function rejectAIDraft(reportId, reason) {
  if (USE_MOCK) {
    await delay(null, 250)
    return { status: 'rejected', reason }
  }
  return apiPost(`/api/v1/ai/reports/${reportId}/reject`, { reason })
}
