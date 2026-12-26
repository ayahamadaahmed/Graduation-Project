// MedMind Longitudinal Patient Records (EHR)
// Includes demographic data, Egyptian National IDs, conditions, allergies, medications, and clinical history.
// Recent history entries are relative to the real current date (see data/seedDates.js).

import { PAST_VISIT_1, REPORT_RECENT } from './seedDates.js'

export const patients = [
  {
    id: 'P-1001',
    name: 'Amina El-Sayed (Patient A)',
    nationalId: '29004020101884',
    dob: '1990-04-02',
    gender: 'Female',
    bloodType: 'A+',
    governorate: 'Cairo',
    district: 'Maadi',
    phone: '+20 100 000 0001',
    email: 'amina@demo.med',
    orgIds: ['pr1', 'pr7'],
    allergies: ['Penicillin', 'Sulfa drugs'],
    conditions: ['Essential Hypertension', 'Mild Bronchial Asthma'],
    medications: ['Amlodipine 5mg (Daily)', 'Ventolin Inhaler (PRN)'],
    insurance: {
      provider: 'Misr Insurance Healthcare',
      policyNumber: 'POL-MISR-9921',
      status: 'Active'
    },
    history: [
      { date: '2021-03-01', text: 'Hypertension diagnosed by cardiologist, initiated Amlodipine.' },
      { date: '2023-08-15', text: 'Acute mild asthma exacerbation following seasonal dust.' },
      { date: '2026-09-10', text: 'Routine cardiac checkup at Al Salam Hospital, BP 125/80 mmHg.' }
    ]
  },
  {
    id: 'P-1002',
    name: 'Marwan Mohamed',
    nationalId: '30106180102456',
    dob: '2001-06-18',
    gender: 'Male',
    bloodType: 'O+',
    governorate: 'Giza',
    district: 'Dokki',
    phone: '+20 100 000 0002',
    email: 'marwan@demo.med',
    orgIds: ['pr1', 'pr2', 'pr3', 'pr4'],
    allergies: ['Penicillin (Moderate rash)'],
    conditions: ['Atopic Eczema', 'Seasonal Allergic Rhinitis'],
    medications: ['Hydrocortisone 1% Topical (BD)', 'Cetirizine 10mg (Nocte)', 'Vitamin D3 2000 IU (Daily)'],
    insurance: {
      provider: 'Universal Health Insurance (Egypt)',
      policyNumber: 'UHI-GIZA-88319',
      status: 'Active'
    },
    history: [
      { date: '2023-03-20', text: 'Seasonal allergic rhinitis diagnosed, prescribed Cetirizine.' },
      { date: '2024-05-12', text: 'Atopic dermatitis patch observed on flexor surface, topical corticosteroid prescribed.' },
      { date: PAST_VISIT_1, text: 'Teleconsultation with Dr. Salma Hassan regarding eczema maintenance.' },
      { date: REPORT_RECENT, text: 'CBC blood panel completed at Nile Diagnostic Labs.' }
    ]
  },
  {
    id: 'P-1003',
    name: 'Tarek Mahmoud (Patient B)',
    nationalId: '28511230103772',
    dob: '1985-11-23',
    gender: 'Male',
    bloodType: 'B+',
    governorate: 'Cairo',
    district: 'Nasr City',
    phone: '+20 100 000 0003',
    email: 'tarek@demo.med',
    orgIds: ['pr1', 'pr3'],
    allergies: ['Latex'],
    conditions: ['Type 2 Diabetes Mellitus', 'Hyperlipidemia'],
    medications: ['Metformin 850mg (BD)', 'Atorvastatin 20mg (OD)'],
    insurance: {
      provider: 'Allianz Egypt Healthcare',
      policyNumber: 'POL-ALZ-7734',
      status: 'Active'
    },
    history: [
      { date: '2019-09-15', text: 'Type 2 Diabetes Mellitus diagnosed with HbA1c 7.8%.' },
      { date: '2022-04-10', text: 'Lipid panel demonstrated elevated LDL, initiated Atorvastatin.' },
      { date: '2026-08-30', text: 'Routine diabetic foot and eye exam normal.' }
    ]
  },
  {
    id: 'P-1004',
    name: 'Farida Kamel (Patient C)',
    nationalId: '27801300109918',
    dob: '1978-01-30',
    gender: 'Female',
    bloodType: 'AB+',
    governorate: 'Giza',
    district: 'Haram',
    phone: '+20 100 000 0004',
    email: 'farida@demo.med',
    orgIds: ['pr2', 'pr8'],
    allergies: ['None recorded'],
    conditions: ['Moderate Persistent Asthma', 'Osteoarthritis of Left Knee'],
    medications: ['Symbicort Inhaler 160/4.5 (BD)', 'Glucosamine & Chondroitin'],
    insurance: {
      provider: 'Bupa Egypt Health',
      policyNumber: 'BUP-CAI-11029',
      status: 'Active'
    },
    history: [
      { date: '2015-06-01', text: 'Asthma diagnosed following spirometry assessment.' },
      { date: '2024-02-18', text: 'Mild bilateral knee crepitus, physical therapy advised.' }
    ]
  }
]
