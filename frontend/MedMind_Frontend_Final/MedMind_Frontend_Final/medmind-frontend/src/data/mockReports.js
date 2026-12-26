// MedMind Diagnostic & AI Clinical Reports
// Encapsulates laboratory results, imaging, and AI-generated SOAP notes from teleconsultations.
// Report dates are relative to the real current date so the demo record stays recent.

import { TODAY_SEED, PAST_VISIT_1, PAST_VISIT_1_APPROVED_AT, REPORT_RECENT, REPORT_RECENT_2, REPORT_OLD, REPORT_OLD_2 } from './seedDates.js'

const cbc = [
  { test: 'Hemoglobin', value: '14.2', unit: 'g/dL', range: '13.0 - 17.5' },
  { test: 'White Blood Cells (WBC)', value: '6.8', unit: 'x10^3/uL', range: '4.0 - 11.0' },
  { test: 'Platelets Count', value: '265', unit: 'x10^3/uL', range: '150 - 450' },
  { test: 'Red Blood Cells (RBC)', value: '4.9', unit: 'x10^6/uL', range: '4.5 - 5.9' },
  { test: 'Hematocrit (PCV)', value: '42.5', unit: '%', range: '40.0 - 52.0' }
]

const renalPanel = [
  { test: 'Serum Creatinine', value: '0.9', unit: 'mg/dL', range: '0.6 - 1.3' },
  { test: 'Blood Urea Nitrogen (BUN)', value: '18', unit: 'mg/dL', range: '7 - 20' },
  { test: 'Uric Acid', value: '5.2', unit: 'mg/dL', range: '3.5 - 7.2' },
  { test: 'Estimated GFR', value: '> 90', unit: 'mL/min/1.73m2', range: '> 60' }
]

// Who entered, reviewed and released a seeded lab result (four-eyes: the reviewer is never the author).
const REVIEWER = { id: 'stf-lab-02', name: 'Dr. Nadia Samir (Lab Director)' }
function labMeta(day, authorId, authorName, released) {
  return {
    authorId, authorName, createdAt: `${day}T09:30:00Z`,
    submittedById: authorId, submittedByName: authorName, submittedAt: `${day}T11:00:00Z`,
    ...(released ? { reviewedById: REVIEWER.id, reviewedByName: REVIEWER.name, reviewedAt: `${day}T14:00:00Z`, releasedById: REVIEWER.id, releasedByName: REVIEWER.name, releasedAt: `${day}T14:30:00Z` } : {})
  }
}
function labHistory(day, authorName, released) {
  const h = [
    { status: 'Draft', at: `${day}T09:30:00Z`, by: authorName, role: 'lab', note: 'Result draft saved' },
    { status: 'Under Review', at: `${day}T11:00:00Z`, by: authorName, role: 'lab', note: 'Submitted for review' }
  ]
  if (released) {
    h.push({ status: 'Reviewed', at: `${day}T14:00:00Z`, by: REVIEWER.name, role: 'lab', note: 'Reviewed and approved · not released yet' })
    h.push({ status: 'Released', at: `${day}T14:30:00Z`, by: REVIEWER.name, role: 'lab', note: 'Released to the patient' })
  }
  return h
}

export const seedReports = [
  {
    id: 'R-1',
    name: 'Complete Blood Count (CBC)',
    category: 'Laboratory Test',
    type: 'Laboratory',
    source: 'provider',
    patientId: 'P-1002',
    providerId: 'pr4',
    branch: 'Dokki Central Lab',
    appointmentId: 'APT-20479',
    encounter: '#ENC-1024',
    specimenBarcode: 'NDL-0001',
    date: REPORT_RECENT,
    status: 'Released',
    releasedAt: `${REPORT_RECENT}T14:30:00Z`,
    results: cbc,
    notes: 'Sample verified by automated cell counter.',
    lab: labMeta(REPORT_RECENT, 'stf-lab-01', 'Lab Staff 02 (Ahmed Rashed)', true),
    history: labHistory(REPORT_RECENT, 'Lab Staff 02 (Ahmed Rashed)', true),
    doctorApproval: {
      approvedBy: 'Dr. Nadia Samir (Lab Director)',
      approvedAt: `${REPORT_RECENT}T14:30:00Z`,
      digitalSignature: 'SIG-DEMO-LAB-49912'
    }
  },
  {
    id: 'R-2',
    name: 'Comprehensive Renal Function Panel',
    category: 'Laboratory Test',
    type: 'Laboratory',
    source: 'provider',
    patientId: 'P-1002',
    providerId: 'pr4',
    branch: 'Dokki Central Lab',
    encounter: '#ENC-0988',
    date: REPORT_OLD,
    status: 'Released',
    releasedAt: `${REPORT_OLD}T10:15:00Z`,
    results: renalPanel,
    notes: '',
    lab: labMeta(REPORT_OLD, 'stf-lab-01', 'Lab Staff 02 (Ahmed Rashed)', true),
    history: labHistory(REPORT_OLD, 'Lab Staff 02 (Ahmed Rashed)', true),
    doctorApproval: {
      approvedBy: 'Dr. Nadia Samir (Lab Director)',
      approvedAt: `${REPORT_OLD}T10:15:00Z`,
      digitalSignature: 'SIG-DEMO-LAB-01294'
    }
  },
  {
    id: 'R-3',
    name: 'Digital Chest X-Ray (PA & Lateral)',
    category: 'Radiology / Imaging',
    type: 'Radiology',
    source: 'provider',
    patientId: 'P-1003',
    providerId: 'pr5',
    encounter: '#ENC-1021',
    date: REPORT_RECENT_2,
    status: 'Processing',
    results: [
      { test: 'Bilateral Lung Fields', value: 'Clear', unit: '-', range: 'Normal expansion' },
      { test: 'Cardiothoracic Ratio', value: '0.48', unit: '-', range: '< 0.50 (Normal)' },
      { test: 'Costophrenic Angles', value: 'Sharp', unit: '-', range: 'Normal' }
    ],
    notes: 'Awaiting final radiologist sign-off.'
  },
  {
    id: 'R-4',
    name: 'Outside Vitamin D & Calcium Panel',
    category: 'Laboratory Test',
    type: 'Laboratory',
    source: 'patient',
    patientId: 'P-1002',
    providerId: '',
    encounter: '',
    date: REPORT_OLD_2,
    uploadedAt: REPORT_OLD_2,
    status: 'Reviewed',
    fileName: 'vitamin-d-lab-report.pdf',
    fileType: 'application/pdf',
    fileUrl: '',
    results: [
      { test: '25-OH Vitamin D', value: '28.4', unit: 'ng/mL', range: '30.0 - 100.0 (Insufficiency)' }
    ],
    description: 'Uploaded by patient from external clinic checkup.',
    notes: 'Patient informed to continue prescribed oral Vitamin D3 maintenance dose.',
    reviewNote: 'Acknowledged mild insufficiency. Maintain current OTC supplement.',
    reviewedBy: 'Dr. Salma Hassan (d1)',
    reviewedAt: `${REPORT_OLD_2}T11:45:00Z`
  },
  // Dedicated AI-Generated Clinical Documentation & SOAP Note Reports
  {
    id: 'REP-AI-801',
    name: 'AI Clinical Documentation & SOAP Note (Teleconsultation #ENC-0975)',
    category: 'Clinical Documentation',
    type: 'Consultation Note',
    source: 'ai_engine',
    patientId: 'P-1002',
    providerId: 'pr1',
    doctorId: 'd1',
    encounter: '#ENC-0975',
    date: PAST_VISIT_1,
    status: 'Approved',
    confidenceScore: 96,
    version: 2,
    audioDuration: '14 min 32 sec',
    audioUrl: '/demo-audio/consult-0975.mp3',
    transcript: [
      { speaker: 'Doctor (Dr. Salma Hassan)', time: '00:05', text: 'Good afternoon Marwan, how are you feeling today with the skin flare-up?' },
      { speaker: 'Patient (Marwan Mohamed)', time: '00:15', text: 'Hello doctor. The redness on both cheeks and forearms flared up three days ago. It feels very itchy and slightly dry.' },
      { speaker: 'Doctor (Dr. Salma Hassan)', time: '00:32', text: 'Understood. Have you been exposed to any new soaps, detergents, or changes in humidity?' },
      { speaker: 'Patient (Marwan Mohamed)', time: '00:46', text: 'I started using a scented body wash last week, and I suspect that triggered it. The hydrocortisone ointment helps temporarily.' },
      { speaker: 'Doctor (Dr. Salma Hassan)', time: '01:05', text: 'Let’s discontinue the scented body wash immediately. I will prescribe a mild non-steroidal barrier repair cream, along with an oral antihistamine at bedtime to control nighttime pruritus.' },
      { speaker: 'Patient (Marwan Mohamed)', time: '01:28', text: 'Thank you doctor. Should I schedule an in-person visit if it doesn’t resolve in a week?' },
      { speaker: 'Doctor (Dr. Salma Hassan)', time: '01:38', text: 'Yes, if no improvement within 7 to 10 days, book an in-person examination at our Maadi clinic.' }
    ],
    soap: {
      subjective: 'Patient reports a 3-day history of recurrent pruritic erythematous facial and flexor forearm lesions. Notes onset after initiating a scented body cleanser. Reports partial transient relief with OTC 1% hydrocortisone.',
      objective: 'Visual tele-examination demonstrates discrete erythematous maculopapular patches over bilateral malar regions and forearm flexor surfaces. Mild xerosis. No secondary weeping, crusting, or lichenification.',
      assessment: 'Acute flare of Atopic Dermatitis / Allergic Contact Dermatitis, mild-to-moderate severity. Triggered by scented personal hygiene product.',
      plan: '1. Immediate cessation of fragranced cleansers; switch to hypoallergenic syndet bar.\n2. Apply Ceramide-rich barrier repair emollient twice daily.\n3. Cetirizine 10mg orally once daily at bedtime for 7 days.\n4. Short 3-day taper of 1% Hydrocortisone ointment for acute inflammation.\n5. Follow up in 7-10 days if symptoms fail to improve.'
    },
    clinicalSummary: '25-year-old male with history of eczema presented via teleconsultation with acute contact flare-up triggered by perfumed hygiene cleanser. Reassured and commenced on gentle barrier therapy and oral H1 antagonist.',
    warnings: [
      'Documented Penicillin allergy on file (Patient has no known adverse reactions to topical agents or antihistamines).'
    ],
    recommendations: [
      'Avoid hot water baths to preserve skin lipid barrier.',
      'Maintain patch test consideration if recurrent flares occur.'
    ],
    doctorApproval: {
      approvedBy: 'Dr. Salma Hassan',
      approvedAt: PAST_VISIT_1_APPROVED_AT,
      digitalSignature: 'SIG-VERIFIED-DOC-SALMA-9921',
      doctorNotes: 'SOAP note verified and approved following teleconsultation. Accurate representation of clinical dialogue.'
    },
    // Approval signs the note; releasing it to the patient is a separate doctor action (doc 01 §6.4).
    release: { status: 'released', at: PAST_VISIT_1_APPROVED_AT, by: 'Dr. Salma Hassan' }
  },
  {
    id: 'REP-AI-802',
    name: 'AI Clinical Documentation Draft (Teleconsultation #ENC-1022)',
    category: 'Clinical Documentation',
    type: 'Consultation Note',
    source: 'ai_engine',
    patientId: 'P-1002',
    providerId: 'pr1',
    doctorId: 'd1',
    encounter: '#ENC-1022',
    // Drafted today: dating it on the next clinic day put it in the future on Fridays/Saturdays.
    date: TODAY_SEED,
    status: 'Pending Review',
    confidenceScore: 94,
    version: 1,
    audioDuration: '11 min 45 sec',
    audioUrl: '/demo-audio/consult-1022.mp3',
    transcript: [
      { speaker: 'Doctor (Dr. Salma Hassan)', time: '00:03', text: 'Welcome back Marwan. We are reviewing your follow-up results today.' },
      { speaker: 'Patient (Marwan Mohamed)', time: '00:14', text: 'Hi Doctor. The barrier cream worked very well, facial redness is 90% cleared.' },
      { speaker: 'Doctor (Dr. Salma Hassan)', time: '00:28', text: 'Excellent. Any residual itching at night or side effects from the antihistamine?' },
      { speaker: 'Patient (Marwan Mohamed)', time: '00:40', text: 'No itching now, and no daytime drowsiness. Very comfortable.' }
    ],
    soap: {
      subjective: 'Patient returns for follow-up of facial atopic eczema. Reports 90% resolution of pruritus and erythema following barrier repair regimen. Tolerating medications without adverse effects.',
      objective: 'Follow-up video teleconsultation shows significant clearance of facial erythema. Skin appears well-hydrated with intact barrier integrity.',
      assessment: 'Resolving Atopic Dermatitis flare. Excellent treatment compliance.',
      plan: '1. Discontinue topical corticosteroid completely.\n2. Continue daily fragrance-free emollient maintenance.\n3. Discontinue Cetirizine as pruritus has fully subsided.\n4. Routine dermatological review as needed.'
    },
    clinicalSummary: 'Successful clinical resolution of acute facial dermatitis flare. Maintenance emollient regimen maintained, active pharmaceutical agents discontinued.',
    warnings: [
      'AI Recommendation: Verify that patient has completely ceased topical steroid use to avoid topical steroid withdrawal.'
    ],
    recommendations: [
      'Maintain diligent skin barrier hydration throughout autumn/winter transition.'
    ],
    doctorApproval: null
  },
  // ---- Laboratory results in the review queue (Phase 2B Final) ------------------------------------
  {
    id: 'LR-101',
    name: 'Biochemistry & Renal Panels',
    category: 'Laboratory Test',
    type: 'Laboratory',
    source: 'provider',
    patientId: 'P-1003',
    providerId: 'pr4',
    branch: 'Dokki Central Lab',
    appointmentId: 'APT-20484',
    encounter: '#ENC-1034',
    specimenBarcode: 'NDL-0004',
    date: REPORT_RECENT,
    status: 'Under Review',
    results: [
      { test: 'Serum Creatinine', value: '1.1', unit: 'mg/dL', range: '0.6 - 1.3', flag: '' },
      { test: 'Blood Urea Nitrogen (BUN)', value: '16', unit: 'mg/dL', range: '7 - 20', flag: '' },
      { test: 'Serum Potassium', value: '4.2', unit: 'mmol/L', range: '3.5 - 5.1', flag: '' }
    ],
    notes: '',
    lab: labMeta(REPORT_RECENT, 'stf-lab-01', 'Lab Staff 02 (Ahmed Rashed)', false),
    history: labHistory(REPORT_RECENT, 'Lab Staff 02 (Ahmed Rashed)', false)
  },
  {
    // Entered and submitted by the reviewer herself: she may not review or release it (four-eyes).
    id: 'LR-102',
    name: 'PCR & Molecular Biology',
    category: 'Laboratory Test',
    type: 'Laboratory',
    source: 'provider',
    patientId: 'P-1004',
    providerId: 'pr4',
    branch: 'Mohandessin Branch',
    appointmentId: 'APT-20485',
    encounter: '#ENC-1035',
    specimenBarcode: 'NDL-0003',
    date: REPORT_RECENT_2,
    status: 'Under Review',
    results: [
      { test: 'SARS-CoV-2 RNA (RT-PCR)', value: 'Not detected', unit: '', range: 'Not detected', flag: '' }
    ],
    notes: '',
    lab: labMeta(REPORT_RECENT_2, 'stf-lab-02', 'Dr. Nadia Samir (Lab Director)', false),
    history: labHistory(REPORT_RECENT_2, 'Dr. Nadia Samir (Lab Director)', false)
  },
  {
    // A patient's own document, addressed to the lab. It stays the patient's upload: staff can record
    // that they inspected it, never release or verify it.
    id: 'R-5',
    name: 'Outside Thyroid Panel (scanned)',
    category: 'Laboratory Test',
    type: 'Laboratory',
    source: 'patient',
    patientId: 'P-1003',
    providerId: 'pr4',
    encounter: '',
    date: REPORT_OLD_2,
    uploadedAt: REPORT_OLD_2,
    status: 'Uploaded by Patient',
    fileName: 'thyroid-panel-scan.pdf',
    fileType: 'application/pdf',
    fileUrl: '',
    results: [],
    description: 'Scanned copy from another laboratory.',
    notes: ''
  }
]
