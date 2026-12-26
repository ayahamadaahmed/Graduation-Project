// Seed Appointments for MedMind Platform
// Features In-person and Online Teleconsultation appointments across facilities, doctors, and patients.
// Dates are relative to the real current date (see data/seedDates.js) and every seeded time is a slot
// the doctor's availability rules actually offer, so the seed stays coherent with the scheduler.

import { SEED_ANCHOR, NEXT_VISIT_1, NEXT_VISIT_2, PAST_VISIT_1, PAST_VISIT_2, TODAY_SEED, REPORT_RECENT, REPORT_RECENT_2 } from './seedDates.js'
import { shiftISO } from '../utils/dates.js'

export const seedAppointments = [
  {
    id: 'APT-20470',
    patientId: 'P-1001',
    patientName: 'Patient A',
    providerId: 'pr1',
    doctorId: 'd1',
    date: SEED_ANCHOR,
    time: '09:00',
    visit: 'In-person',
    specialty: 'Dermatology',
    branch: 'Maadi Main Branch',
    status: 'Checked In',
    symptoms: 'Persistent erythematous rash on forearm with mild pruritus.',
    encounter: '#ENC-1020',
    teleconsultRoom: null
  },
  {
    id: 'APT-20471',
    patientId: 'P-1003',
    patientName: 'Patient B',
    providerId: 'pr1',
    doctorId: 'd3',
    date: SEED_ANCHOR,
    time: '09:30',
    visit: 'In-person',
    specialty: 'Cardiology',
    branch: 'Maadi Main Branch',
    status: 'Confirmed',
    symptoms: 'Follow-up for mild hypertension and occasional exertion palpitations.',
    encounter: '#ENC-1021',
    teleconsultRoom: null
  },
  {
    id: 'APT-20472',
    patientId: 'P-1002',
    patientName: 'Marwan Mohamed',
    providerId: 'pr1',
    doctorId: 'd1',
    date: SEED_ANCHOR,
    time: '10:30',
    visit: 'Online',
    specialty: 'Dermatology',
    branch: 'Maadi Main Branch',
    status: 'Confirmed',
    symptoms: 'Follow-up on topical steroid response for atopic eczema.',
    encounter: '#ENC-1022',
    teleconsultRoom: 'room-medmind-tele-20472',
    recordingConsent: 'Accepted',
    recordingStatus: 'Ready'
  },
  {
    id: 'APT-20473',
    patientId: 'P-1004',
    patientName: 'Patient C',
    providerId: 'pr2',
    doctorId: 'd2',
    date: SEED_ANCHOR,
    time: '12:00',
    visit: 'In-person',
    specialty: 'Internal Medicine',
    branch: 'Dokki Main Clinic',
    status: 'Confirmed',
    symptoms: 'Chronic asthma review and inhaler refill evaluation.',
    encounter: '#ENC-1023',
    teleconsultRoom: null
  },
  {
    id: 'APT-20474',
    patientId: 'P-1002',
    patientName: 'Marwan Mohamed',
    providerId: 'pr3',
    doctorId: 'd16',
    date: NEXT_VISIT_1,
    time: '16:30',
    visit: 'Online',
    specialty: 'Cardiology',
    branch: '6th of October Campus',
    status: 'Confirmed',
    symptoms: 'Periodic chest tightness after long runs, requested teleconsultation review.',
    encounter: '#ENC-1025',
    teleconsultRoom: 'room-medmind-tele-20474',
    recordingConsent: 'Awaiting Consent',
    recordingStatus: 'Not Started'
  },
  {
    id: 'APT-20475',
    patientId: 'P-1001',
    patientName: 'Patient A',
    providerId: 'pr7',
    doctorId: 'd13',
    date: NEXT_VISIT_2,
    time: '10:00',
    visit: 'Online',
    specialty: 'Cardiology',
    branch: '6th of October Cardiac Center',
    status: 'Confirmed',
    symptoms: 'Pediatric echocardiogram follow-up consultation.',
    encounter: '#ENC-1026',
    teleconsultRoom: 'room-medmind-tele-20475',
    recordingConsent: 'Accepted',
    recordingStatus: 'Ready'
  },
  {
    id: 'APT-20399',
    patientId: 'P-1002',
    patientName: 'Marwan Mohamed',
    providerId: 'pr2',
    doctorId: 'd2',
    date: PAST_VISIT_2,
    time: '11:00',
    visit: 'In-person',
    specialty: 'Internal Medicine',
    branch: 'Dokki Main Clinic',
    status: 'Completed',
    symptoms: 'Seasonal rhinitis exacerbation with sneezing and nasal congestion.',
    encounter: '#ENC-0988',
    teleconsultRoom: null
  },
  {
    id: 'APT-20380',
    patientId: 'P-1002',
    patientName: 'Marwan Mohamed',
    providerId: 'pr1',
    doctorId: 'd1',
    date: PAST_VISIT_1,
    time: '17:00',
    visit: 'Online',
    specialty: 'Dermatology',
    branch: 'Maadi Main Branch',
    status: 'Completed',
    symptoms: 'Facial eczema flare-up consultation.',
    encounter: '#ENC-0975',
    teleconsultRoom: 'room-medmind-tele-20380',
    recordingConsent: 'Accepted',
    recordingStatus: 'Completed',
    aiReportId: 'REP-AI-801'
  },
  // ---- Laboratory bookings (Phase 2B Final) -------------------------------------------------------
  // Labs open daily (provider hours), so these sit on today; times are 30-minute lab slots the lab offers.
  // kind 'lab' · doctorId null: a lab booking never carries a doctor. `specimen` is the lab's own
  // processing status and is kept apart from the appointment status (L-05).
  {
    id: 'APT-20479', kind: 'lab', patientId: 'P-1002', patientName: 'Marwan Mohamed', providerId: 'pr4', branch: 'Dokki Central Lab',
    doctorId: null, specialty: null, serviceName: 'CBC & Hematology', visit: 'In-person', date: REPORT_RECENT, time: '08:30',
    status: 'Completed', source: 'front-desk', encounter: '#ENC-1024', teleconsultRoom: null,
    specimen: { status: 'Resulted', barcode: 'NDL-0001', type: 'blood-edta', collectedAt: REPORT_RECENT + 'T08:41:00Z', collectedBy: 'Lab Staff 02 (Ahmed Rashed)', history: [] },
    history: [{ status: 'Confirmed', at: REPORT_RECENT + 'T07:10:00Z', by: 'Lab Front Desk (Mai Adel)', role: 'reception', note: 'Booked at the lab front desk (sample data)' }]
  },
  {
    id: 'APT-20480', kind: 'lab', patientId: 'P-1004', patientName: 'Farida Kamel (Patient C)', providerId: 'pr4', branch: 'Dokki Central Lab',
    doctorId: null, specialty: null, serviceName: 'CBC & Hematology', visit: 'In-person', date: TODAY_SEED, time: '10:00',
    status: 'Checked In', source: 'front-desk', encounter: '#ENC-1030', teleconsultRoom: null,
    history: [{ status: 'Checked In', at: TODAY_SEED + 'T09:55:00Z', by: 'Lab Front Desk (Mai Adel)', role: 'reception', note: 'Patient arrived · checked in at the lab desk (sample data)' }]
  },
  {
    id: 'APT-20481', kind: 'lab', patientId: 'P-1001', patientName: 'Amina El-Sayed (Patient A)', providerId: 'pr4', branch: 'Dokki Central Lab',
    doctorId: null, specialty: null, serviceName: 'Biochemistry & Renal Panels', visit: 'In-person', date: TODAY_SEED, time: '10:30',
    status: 'Checked In', source: 'front-desk', encounter: '#ENC-1031', teleconsultRoom: null,
    specimen: { status: 'In progress', barcode: 'NDL-0007', type: 'blood-serum', collectedAt: TODAY_SEED + 'T10:38:00Z', collectedBy: 'Lab Staff 02 (Ahmed Rashed)', history: [] },
    history: [{ status: 'Checked In', at: TODAY_SEED + 'T10:25:00Z', by: 'Lab Front Desk (Mai Adel)', role: 'reception', note: 'Patient arrived · checked in at the lab desk (sample data)' }]
  },
  {
    id: 'APT-20482', kind: 'lab', patientId: 'P-1003', patientName: 'Tarek Mahmoud (Patient B)', providerId: 'pr4', branch: 'Mohandessin Branch',
    doctorId: null, specialty: null, serviceName: 'Hormonal Profiles', visit: 'In-person', date: TODAY_SEED, time: '12:00',
    status: 'Confirmed', source: 'front-desk', encounter: '#ENC-1032', teleconsultRoom: null,
    history: [{ status: 'Confirmed', at: REPORT_RECENT + 'T16:00:00Z', by: 'Lab Front Desk (Mai Adel)', role: 'reception', note: 'Confirmed by the front desk (sample data)' }]
  },
  {
    id: 'APT-20483', kind: 'lab', patientId: 'P-1001', patientName: 'Amina El-Sayed (Patient A)', providerId: 'pr4', branch: 'Dokki Central Lab',
    doctorId: null, specialty: null, serviceName: 'Hormonal Profiles', visit: 'In-person', date: shiftISO(TODAY_SEED, 2), time: '09:00',
    status: 'Pending', source: 'patient-app', requestedAt: REPORT_RECENT + 'T19:20:00Z', encounter: '#ENC-1033', teleconsultRoom: null,
    symptoms: '',
    history: [{ status: 'Pending', at: REPORT_RECENT + 'T19:20:00Z', by: 'Patient', note: 'Requested in the patient app' }]
  },
  {
    id: 'APT-20484', kind: 'lab', patientId: 'P-1003', patientName: 'Tarek Mahmoud (Patient B)', providerId: 'pr4', branch: 'Dokki Central Lab',
    doctorId: null, specialty: null, serviceName: 'Biochemistry & Renal Panels', visit: 'In-person', date: REPORT_RECENT, time: '11:00',
    status: 'Completed', source: 'front-desk', encounter: '#ENC-1034', teleconsultRoom: null,
    specimen: { status: 'Resulted', barcode: 'NDL-0004', type: 'blood-serum', collectedAt: REPORT_RECENT + 'T11:12:00Z', collectedBy: 'Lab Staff 02 (Ahmed Rashed)', history: [] },
    history: [{ status: 'Completed', at: REPORT_RECENT + 'T11:30:00Z', by: 'Lab Front Desk (Mai Adel)', role: 'reception', note: 'Visit completed (sample data)' }]
  },
  {
    id: 'APT-20485', kind: 'lab', patientId: 'P-1004', patientName: 'Farida Kamel (Patient C)', providerId: 'pr4', branch: 'Mohandessin Branch',
    doctorId: null, specialty: null, serviceName: 'PCR & Molecular Biology', visit: 'In-person', date: REPORT_RECENT_2, time: '13:00',
    status: 'Completed', source: 'front-desk', encounter: '#ENC-1035', teleconsultRoom: null,
    specimen: { status: 'Resulted', barcode: 'NDL-0003', type: 'swab', collectedAt: REPORT_RECENT_2 + 'T13:06:00Z', collectedBy: 'Dr. Nadia Samir (Lab Director)', history: [] },
    history: [{ status: 'Completed', at: REPORT_RECENT_2 + 'T13:20:00Z', by: 'Lab Front Desk (Mai Adel)', role: 'reception', note: 'Visit completed (sample data)' }]
  },
  {
    // Another laboratory's booking: never visible to Nile Diagnostic Labs staff (tenant isolation check).
    id: 'APT-20486', kind: 'lab', patientId: 'P-1001', patientName: 'Amina El-Sayed (Patient A)', providerId: 'pr19', branch: 'Miami Branch',
    doctorId: null, specialty: null, serviceName: 'Thyroid Function Panels', visit: 'In-person', date: shiftISO(TODAY_SEED, 1), time: '09:30',
    status: 'Confirmed', source: 'front-desk', encounter: '#ENC-1036', teleconsultRoom: null,
    history: [{ status: 'Confirmed', at: REPORT_RECENT + 'T12:00:00Z', by: 'Front desk', role: 'reception', note: 'Confirmed by the front desk (sample data)' }]
  }
]
