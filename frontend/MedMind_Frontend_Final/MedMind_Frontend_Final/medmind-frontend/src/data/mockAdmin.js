// MedMind User Accounts, RBAC Roles, and Permissions

import { DEMO_PATIENT_ID, DEMO_DOCTOR_ID, DEMO_ORG_ID } from './identity.js'

// Each demo account carries the ids the app resolves its session identity from
// (see hooks/useCurrentUser.js): patientId for a patient session, staffId for a staff
// session, and orgId for the tenant scope.
export const DEMO_ACCOUNTS = [
  {
    roleKey: 'patient',
    role: 'Patient',
    name: 'Marwan Mohamed',
    email: 'marwan@demo.med',
    password: 'Password@2026',
    patientId: DEMO_PATIENT_ID,
    staffId: null,
    orgId: null,
    avatar: 'MM',
    description: 'Registered Patient with EHR & Active Teleconsultations'
  },
  {
    roleKey: 'doctor',
    role: 'Doctor',
    name: 'Dr. Salma Hassan',
    email: 'salma@demo.med',
    password: 'Password@2026',
    patientId: null,
    staffId: DEMO_DOCTOR_ID,
    orgId: DEMO_ORG_ID,
    avatar: 'SH',
    description: 'Consultant Dermatologist at Al Salam International Hospital'
  },
  {
    roleKey: 'reception',
    role: 'Receptionist',
    name: 'Reception 01 (Dalia Nabil)',
    email: 'rec1@demo.med',
    password: 'Password@2026',
    patientId: null,
    staffId: 'stf-rec-01',
    orgId: DEMO_ORG_ID,
    avatar: 'DN',
    description: 'Front Desk & Patient Triage Officer'
  },
  {
    roleKey: 'provider',
    role: 'Provider Admin',
    name: 'Provider Admin (Karim Fouad)',
    email: 'padmin@demo.med',
    password: 'Password@2026',
    patientId: null,
    staffId: 'stf-adm-01',
    orgId: DEMO_ORG_ID,
    avatar: 'KF',
    description: 'Hospital Administrator (Al Salam International Hospital)'
  },
  {
    roleKey: 'lab',
    role: 'Laboratory Staff',
    name: 'Lab Staff 02 (Ahmed Rashed)',
    email: 'lab2@demo.med',
    password: 'Password@2026',
    patientId: null,
    staffId: 'stf-lab-01',
    orgId: 'pr4',
    avatar: 'AR',
    description: 'Clinical Laboratory Specialist (Nile Diagnostic Labs)'
  },
  {
    roleKey: 'admin',
    role: 'Platform Admin',
    name: 'Platform Admin (System Supervisor)',
    email: 'admin@demo.med',
    password: 'Password@2026',
    patientId: null,
    staffId: 'stf-sys-01',
    orgId: null,
    avatar: 'PA',
    description: 'Platform Super Administrator with Multi-Tenant Governance'
  }
]

// Additional staff sign-ins for the laboratory journey (Phase 2B Final). Kept OUT of DEMO_ACCOUNTS on
// purpose: DEMO_ACCOUNTS is the one-account-per-portal list the six portals, the role guard and the
// earlier test suites are keyed on. These two use the existing reception and lab portals:
//   - the lab's front desk: lab bookings are confirmed, rescheduled, cancelled and checked in by the
//     lab's receptionist or provider admin, not by lab staff (doc 03 §3.3);
//   - a second lab staff member holding the diagnostic_reviewer add-on: release needs a reviewer who
//     did not enter or submit the result (four-eyes, doc 01 §6.5 · L-07 SELF_REVIEW_NOT_ALLOWED).
export const STAFF_DEMO_ACCOUNTS = [
  {
    roleKey: 'reception',
    role: 'Receptionist',
    name: 'Lab Front Desk (Mai Adel)',
    email: 'labdesk@demo.med',
    password: 'Password@2026',
    patientId: null,
    staffId: 'stf-rec-04',
    orgId: 'pr4',
    avatar: 'MA',
    description: 'Front desk at Nile Diagnostic Labs (lab bookings and arrivals)'
  },
  {
    roleKey: 'lab',
    role: 'Laboratory Staff',
    name: 'Dr. Nadia Samir (Lab Director)',
    email: 'labreview@demo.med',
    password: 'Password@2026',
    patientId: null,
    staffId: 'stf-lab-02',
    orgId: 'pr4',
    avatar: 'NS',
    description: 'Laboratory staff with the diagnostic reviewer add-on (Nile Diagnostic Labs)'
  },
  {
    // Provider admin of the laboratory: invites lab staff and assigns the diagnostic_reviewer add-on
    // (doc 03 §3.6 — only the provider admin assigns it). Added in Phase 2B Final, work package C.
    roleKey: 'provider',
    role: 'Provider Admin',
    name: 'Lab Admin (Hesham Wahba)',
    email: 'labadmin@demo.med',
    password: 'Password@2026',
    patientId: null,
    staffId: 'stf-adm-04',
    orgId: 'pr4',
    avatar: 'HW',
    description: 'Provider admin of Nile Diagnostic Labs (staff, tests, branches)'
  }
]

export const ALL_DEMO_ACCOUNTS = [...DEMO_ACCOUNTS, ...STAFF_DEMO_ACCOUNTS]
export const findDemoAccount = email => ALL_DEMO_ACCOUNTS.find(a => a.email.toLowerCase() === String(email || '').trim().toLowerCase())

// The one add-on role a provider admin may assign (doc 03 §3.6, doc 01 "Only this role is assignable").
export const REVIEWER_ADD_ON = 'diagnostic_reviewer'

export const seedUsers = [
  { id: 'U-1', name: 'Marwan Mohamed', email: 'marwan@demo.med', role: 'Patient', orgId: null, status: 'Active', last: 'Just now' },
  { id: 'U-2', name: 'Dr. Salma Hassan', email: 'salma@demo.med', role: 'Doctor', orgId: 'pr1', status: 'Active', last: '10 min ago' },
  { id: 'U-3', name: 'Dr. Omar Ali', email: 'omar@demo.med', role: 'Doctor', orgId: 'pr2', status: 'Active', last: 'Yesterday' },
  { id: 'U-4', name: 'Reception 01 (Dalia Nabil)', email: 'rec1@demo.med', role: 'Receptionist', orgId: 'pr1', status: 'Active', last: '5 min ago' },
  { id: 'U-5', name: 'Lab Staff 02 (Ahmed Rashed)', email: 'lab2@demo.med', role: 'Laboratory Staff', orgId: 'pr4', status: 'Active', last: '30 min ago' },
  { id: 'U-6', name: 'Provider Admin (Karim Fouad)', email: 'padmin@demo.med', role: 'Provider Admin', orgId: 'pr1', status: 'Active', last: '1 hour ago' },
  { id: 'U-7', name: 'Platform Admin (System Supervisor)', email: 'admin@demo.med', role: 'Platform Admin', orgId: null, status: 'Active', last: 'Just now' },
  { id: 'U-8', name: 'Dr. Hana Fouad', email: 'hana@demo.med', role: 'Doctor', orgId: 'pr5', status: 'Active', last: '3 days ago' },
  { id: 'U-9', name: 'Dr. Ahmed Khaled', email: 'ahmed@demo.med', role: 'Doctor', orgId: 'pr1', status: 'Active', last: '4 hours ago' },
  { id: 'U-10', name: 'Lab Front Desk (Mai Adel)', email: 'labdesk@demo.med', role: 'Receptionist', orgId: 'pr4', status: 'Active', last: '20 min ago' },
  { id: 'U-11', name: 'Dr. Nadia Samir (Lab Director)', email: 'labreview@demo.med', role: 'Laboratory Staff', orgId: 'pr4', status: 'Active', last: '1 hour ago', addOns: ['diagnostic_reviewer'] },
  { id: 'U-12', name: 'Lab Admin (Hesham Wahba)', email: 'labadmin@demo.med', role: 'Provider Admin', orgId: 'pr4', status: 'Active', last: '2 hours ago' }
]

export const roles = [
  'Patient',
  'Doctor',
  'Receptionist',
  'Provider Admin',
  'Laboratory Staff',
  'Platform Admin'
]

export const permissions = [
  'View Patients',
  'View Medical Records',
  'Create Clinical Notes',
  'Review AI Documentation Drafts',
  'Approve Clinical Reports',
  'Release Laboratory Reports',
  'Manage Appointments',
  'Patient Check-In',
  'Conduct Teleconsultations',
  'Manage Doctors',
  'Manage Healthcare Facilities',
  'View Operational Analytics',
  'View Audit Logs'
]

export const defaultGrants = {
  Patient: [
    'View Medical Records',
    'Manage Appointments',
    'Conduct Teleconsultations'
  ],
  Doctor: [
    'View Patients',
    'View Medical Records',
    'Create Clinical Notes',
    'Review AI Documentation Drafts',
    'Approve Clinical Reports',
    'Conduct Teleconsultations'
  ],
  Receptionist: [
    'View Patients',
    'Manage Appointments',
    'Patient Check-In'
  ],
  'Laboratory Staff': [
    'Release Laboratory Reports'
  ],
  'Provider Admin': [
    'View Patients',
    'Manage Appointments',
    'Manage Doctors',
    'View Operational Analytics'
  ],
  'Platform Admin': [
    'Manage Healthcare Facilities',
    'View Operational Analytics',
    'View Audit Logs'
  ]
}
