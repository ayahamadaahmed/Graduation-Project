// MedMind verification suite.
// Every check below asserts something real and the process exits non-zero if any check fails.
// Run with: npm test

import { readFileSync, readdirSync, statSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

import { providers, doctors, dates, OWNERSHIP_CATEGORIES, SPECIALTIES, GOVERNORATES, byId } from './src/data/mockProviders.js'
import { seedAppointments } from './src/data/mockAppointments.js'
import { seedReports } from './src/data/mockReports.js'
import { patients } from './src/data/mockPatients.js'
import { DEMO_ACCOUNTS, roles } from './src/data/mockAdmin.js'
import { seedAvailability } from './src/data/mockAvailability.js'
import { TODAY, offered, freeSlots, conflicts } from './src/utils/slots.js'
import { todayISO, isWorkday, workdayOnOrAfter, shiftISO } from './src/utils/dates.js'
import { resolveIdentity } from './src/utils/identity.js'
import * as apiClient from './src/services/apiClient.js'
import * as appointmentService from './src/services/appointmentService.js'
import * as patientService from './src/services/patientService.js'
import { tone } from './src/utils/status.js'
import { NAV } from './src/utils/nav.js'
import { detectIntent, buildMockReply } from './src/services/assistantService.js'
import {
  ESC_STATUS, buildEscalation, applyTransition, findActiveEscalation, escalationsForTenant,
  escalationsForPatient, canTransition, seedEscalations, NOTE_MAX
} from './src/services/escalationService.js'
import {
  RANGE_DAYS, NOTES_MAX, CANCEL_REASONS, isLabProvider, labTestsOf, bookableDates, inRange, saturdayWeeks, groupSlots,
  labOffered, slotsFor, nextFree, upcomingFor, patientGroups, canPatientCancel, validateRequest, buildRequest,
  applyCancel, applyReschedule, applyConfirm
} from './src/services/bookingService.js'
import {
  FINAL_STATUSES, VISIT_STATUSES, STAFF_CANCEL_REASONS, deskDayOf, allowedTargets, checkTransition, applyTransition as apptTransition,
  applyStaffCancel, applyStaffReschedule, buildWalkIn, adminView, deskQueue, doctorDay, doctorVisitsWith, chartContext,
  noteEncounters, noteEncounterOk
} from './src/services/appointmentLifecycle.js'
import {
  LAB_REPORT, SPECIMEN, FLAG_CODES, checkCollect, applyCollect, applyStartProcessing, buildResultDraft, applyDraftUpdate, applySubmit,
  applyReview, applyRelease, reportActions, validateResults, formErrors, labBookings, labDashboard, labReports, applyUploadReview, isLabAppointment
} from './src/services/labWorkflow.js'
import {
  ORIGIN, originOf, patientCanSee, patientReports, releasedResults, staffAccess, staffReports, canOpenChart, validateUpload,
  applyStaffUploadReview, applyAIRelease, applyNoteRelease, patientNotes, UPLOAD_MAX_BYTES
} from './src/services/recordAccess.js'
import { STAFF_DEMO_ACCOUNTS, ALL_DEMO_ACCOUNTS, findDemoAccount, seedUsers as seedUserList } from './src/data/mockAdmin.js'
import {
  invitableRoles, validateInvite, buildInvite, invitationPreview, checkStatusChange, applyStatusChange, checkRoleChange, applyRoleChange,
  checkAddOn, applyAddOn, validateBranch, checkBranchStatus, activeBranches, checkDoctorStatus, checkServiceToggle, providerFigures,
  platformFigures, roleKeyOf, isDoctorInactive
} from './src/services/adminPolicy.js'
import { PERMISSION_MATRIX, MATRIX_ROLES, CELL_LABEL, cellOf } from './src/data/permissionMatrix.js'
import { mergeOrgs } from './src/utils/orgs.js'
import { applyAccountRole } from './src/services/session.js'
import { runFinalPhase } from './test-final-phase.js'

const ROOT = fileURLToPath(new URL('.', import.meta.url))

let passed = 0
const failures = []

async function test(name, fn) {
  try {
    await fn()
    passed++
    console.log(`PASS  ${name}`)
  } catch (error) {
    failures.push({ name, message: error.message })
    console.log(`FAIL  ${name}\n      ${error.message}`)
  }
}

const assert = (condition, message) => {
  if (!condition) throw new Error(message)
}

const assertEqual = (actual, expected, message) => {
  if (actual !== expected) throw new Error(`${message} (expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)})`)
}

const walk = dir => {
  const out = []
  for (const entry of readdirSync(dir)) {
    const full = path.join(dir, entry)
    if (statSync(full).isDirectory()) out.push(...walk(full))
    else out.push(full)
  }
  return out
}

const sourceFiles = walk(path.join(ROOT, 'src'))
const readSource = file => readFileSync(file, 'utf8')

console.log('=== MedMind core verification ===\n')

// ---------------------------------------------------------------------------
// Catalogue and demo accounts
// ---------------------------------------------------------------------------

await test('Provider catalogue has at least 20 facilities', () => {
  assert(providers.length >= 20, `only ${providers.length} providers`)
})

await test('All six ownership sectors are represented', () => {
  const counts = {}
  providers.forEach(p => {
    counts[p.ownership] = (counts[p.ownership] || 0) + 1
  })
  const missing = OWNERSHIP_CATEGORIES.filter(c => !counts[c.id]).map(c => c.id)
  assertEqual(missing.length, 0, `ownership sectors with no facility: ${missing.join(', ')}`)
})

await test('Facilities cover Cairo, Giza and Alexandria', () => {
  const covered = [...new Set(providers.map(p => p.governorate))]
  const missing = GOVERNORATES.filter(g => !covered.includes(g.name)).map(g => g.name)
  assertEqual(missing.length, 0, `governorates with no facility: ${missing.join(', ')}`)
})

await test('Ten clinical specialties are defined', () => {
  assertEqual(SPECIALTIES.length, 10, 'specialty count')
})

await test('Every doctor belongs to a real facility', () => {
  const orphans = doctors.filter(d => !providers.some(p => p.id === d.providerId))
  assertEqual(orphans.length, 0, `orphaned doctors: ${orphans.map(d => d.id).join(', ')}`)
})

await test('Six demo accounts cover all six roles', () => {
  assertEqual(DEMO_ACCOUNTS.length, 6, 'demo account count')
  const missing = roles.filter(r => !DEMO_ACCOUNTS.some(a => a.role === r))
  assertEqual(missing.length, 0, `roles without a demo account: ${missing.join(', ')}`)
})

// ---------------------------------------------------------------------------
// Session identity (no hardcoded ME / DOC)
// ---------------------------------------------------------------------------

await test('Each demo account carries the ids its portal needs', () => {
  DEMO_ACCOUNTS.forEach(a => {
    if (a.roleKey === 'patient') {
      assert(a.patientId, `${a.roleKey} account has no patientId`)
      assert(byId(patients, a.patientId), `${a.roleKey} patientId ${a.patientId} is not a seeded patient`)
    } else {
      assert(a.staffId, `${a.roleKey} account has no staffId`)
    }
  })
  const doctorAccount = DEMO_ACCOUNTS.find(a => a.roleKey === 'doctor')
  assert(byId(doctors, doctorAccount.staffId), `doctor staffId ${doctorAccount.staffId} is not in the doctor directory`)
})

await test('A patient session resolves to that patient', () => {
  const patientAccount = DEMO_ACCOUNTS.find(a => a.roleKey === 'patient')
  const identity = resolveIdentity(patientAccount)
  assertEqual(identity.patientId, patientAccount.patientId, 'patient id')
  assertEqual(identity.staffId, null, 'a patient session must not resolve a staff id')
})

await test('A doctor session resolves to that doctor and their tenant', () => {
  const doctorAccount = DEMO_ACCOUNTS.find(a => a.roleKey === 'doctor')
  const identity = resolveIdentity(doctorAccount)
  assertEqual(identity.staffId, doctorAccount.staffId, 'staff id')
  assertEqual(identity.doctorId, doctorAccount.staffId, 'doctor id alias')
  assertEqual(identity.orgId, doctorAccount.orgId, 'tenant id')
})

await test('A newly registered patient resolves to their own record', () => {
  const identity = resolveIdentity({ roleKey: 'patient', name: 'New Patient', patientId: 'P-9001' })
  assertEqual(identity.patientId, 'P-9001', 'registered patient id')
  assertEqual(identity.staffId, null, 'registered patient staff id')
})

// Final phase (D-2): this check used to assert the defect itself ("a session with no user still opens the demo
// as the demo patient"). That expectation is obsolete: a missing session is a guest with no ids at all.
await test('A session with no user is a guest, never the demo patient (D-2)', () => {
  const identity = resolveIdentity(null)
  assertEqual(identity.roleKey, 'guest', 'guest role')
  assertEqual(identity.patientId, null, 'a guest must not resolve to a patient record')
  assertEqual(identity.staffId, null, 'a guest has no staff id')
  assertEqual(identity.orgId, null, 'a guest has no tenant')
  assert(identity.isGuest && !identity.isPatient && !identity.isStaff, 'guest flags')
})

await test('No source file imports the old hardcoded patient or doctor id', () => {
  const offenders = []
  sourceFiles.forEach(file => {
    const source = readSource(file)
    if (/import\s*\{[^}]*\bME\b[^}]*\}\s*from\s*'[^']*mockPatients'/.test(source)) offenders.push(path.relative(ROOT, file))
    if (/export\s+const\s+DOC\s*=/.test(source)) offenders.push(path.relative(ROOT, file))
  })
  assertEqual(offenders.length, 0, `files still hardcoding identity: ${offenders.join(', ')}`)
})

// ---------------------------------------------------------------------------
// Dates: everything derives from the real current date
// ---------------------------------------------------------------------------

await test('TODAY is the real local date', () => {
  assertEqual(TODAY, todayISO(), 'TODAY must equal the current local date')
})

await test('No source file hardcodes the old frozen date', () => {
  const offenders = sourceFiles.filter(file => /['"]2026-10-09['"]/.test(readSource(file))).map(f => path.relative(ROOT, f))
  assertEqual(offenders.length, 0, `files with a frozen 2026-10-09 literal: ${offenders.join(', ')}`)
})

await test('Booking dates start today and run for 14 days', () => {
  assertEqual(dates.length, 14, 'booking date count')
  assertEqual(dates[0], TODAY, 'first bookable date')
  assertEqual(dates[13], shiftISO(TODAY, 13), 'last bookable date')
})

await test('Active seed appointments are today or later and use slots the doctor offers', () => {
  const state = { appointments: seedAppointments, availability: seedAvailability, blocked: [] }
  const active = seedAppointments.filter(a => ['Confirmed', 'Checked In'].includes(a.status))
  assert(active.length > 0, 'no active seed appointments')
  active.forEach(a => {
    assert(a.date >= TODAY, `${a.id} is active but dated ${a.date}, before today ${TODAY}`)
    // Phase 2B Final: lab bookings carry no doctor; their slots come from the lab's opening hours.
    if (a.kind === 'lab') assert(!a.doctorId && labOffered(byId(providers, a.providerId), a.date).includes(a.time), `${a.id} books ${a.time} on ${a.date}, which lab ${a.providerId} does not offer`)
    else assert(offered(state, a.doctorId, a.date).includes(a.time), `${a.id} books ${a.time} on ${a.date}, which ${a.doctorId} does not offer`)
  })
})

await test('Seed appointments raise no availability conflicts', () => {
  const state = { appointments: seedAppointments, availability: seedAvailability, blocked: [] }
  assertEqual(conflicts(state).length, 0, 'conflicting seed appointments')
})

await test('The seed has appointments on the current clinic day', () => {
  const anchor = workdayOnOrAfter(TODAY)
  const todays = seedAppointments.filter(a => a.date === anchor)
  assert(todays.length > 0, `no seeded appointment on ${anchor}`)
  if (isWorkday(TODAY)) assertEqual(anchor, TODAY, 'anchor day on a working day')
})

await test('Slot maths excludes booked times and breaks', () => {
  const state = { appointments: seedAppointments, availability: seedAvailability, blocked: [] }
  const anchor = workdayOnOrAfter(TODAY)
  const offeredToday = offered(state, 'd1', anchor)
  assert(!offeredToday.includes('11:30'), '11:30 falls inside the seeded 11:30-12:00 break')
  const booked = seedAppointments.filter(a => a.doctorId === 'd1' && a.date === anchor && a.status !== 'Cancelled').map(a => a.time)
  const free = freeSlots(state, 'd1', anchor)
  booked.forEach(t => assert(!free.includes(t), `${t} is booked but still offered as free`))
})

await test('Seed report dates are in the past and recent', () => {
  seedReports.forEach(r => {
    assert(r.date <= TODAY, `${r.id} is dated ${r.date}, after today`)
    assert(r.date >= shiftISO(TODAY, -400), `${r.id} is dated ${r.date}, more than a year ago`)
  })
})

// ---------------------------------------------------------------------------
// API client and services
// ---------------------------------------------------------------------------

await test('apiClient exposes the verbs and helpers the services use', () => {
  ;['apiGet', 'apiPost', 'apiPut', 'apiPatch', 'apiDelete', 'getToken', 'setToken', 'setUnauthorizedHandler', 'camelize', 'snakeize', 'ApiError', 'USE_MOCK'].forEach(name => {
    assert(name in apiClient, `apiClient is missing ${name}`)
  })
})

await test('Every service import resolves against apiClient exports', () => {
  const servicesDir = path.join(ROOT, 'src', 'services')
  const broken = []
  readdirSync(servicesDir).forEach(file => {
    const source = readFileSync(path.join(servicesDir, file), 'utf8')
    const re = /import\s*\{([^}]+)\}\s*from\s*'\.\/apiClient'/g
    let match
    while ((match = re.exec(source))) {
      match[1]
        .split(',')
        .map(x => x.trim().split(/\s+as\s+/)[0])
        .filter(Boolean)
        .forEach(name => {
          if (!(name in apiClient)) broken.push(`${file}: ${name}`)
        })
    }
  })
  assertEqual(broken.length, 0, `unknown apiClient imports: ${broken.join(', ')}`)
})

await test('apiClient maps snake_case to camelCase and back', () => {
  const mapped = apiClient.camelize({
    patient_id: 'P-1',
    nested_thing: { staff_id: 'd1', items: [{ org_id: 'pr1' }] }
  })
  assertEqual(mapped.patientId, 'P-1', 'top-level key')
  assertEqual(mapped.nestedThing.staffId, 'd1', 'nested key')
  assertEqual(mapped.nestedThing.items[0].orgId, 'pr1', 'array item key')
  assertEqual(apiClient.snakeize({ staffId: 'd1', orgId: 'pr1' }).staff_id, 'd1', 'snakeize key')
  assertEqual(apiClient.toSnake('appointmentId'), 'appointment_id', 'toSnake')
  assertEqual(apiClient.toCamel('appointment_id'), 'appointmentId', 'toCamel')
})

await test('Token helpers are safe without browser storage', () => {
  assertEqual(apiClient.getToken(), null, 'no token before login')
  apiClient.setToken('unit-test-token') // must not throw in Node
  apiClient.setToken(null)
  assertEqual(apiClient.getToken(), null, 'token cleared')
})

await test('ApiError carries status and the API detail body', () => {
  const error = new apiClient.ApiError('Invalid slot', { status: 422, detail: 'Slot is already booked', code: 'http' })
  assert(error instanceof Error, 'ApiError must be an Error')
  assertEqual(error.status, 422, 'status')
  assertEqual(error.detail, 'Slot is already booked', 'detail')
})

await test('Appointment service reads seeded appointments in demo mode', async () => {
  const list = await appointmentService.listAppointments({ patientId: 'P-1002' })
  assert(list.length > 0, 'no appointments returned')
  assert(list.every(a => a.patientId === 'P-1002'), 'patient filter leaked other patients')
})

await test('Patient service reads the seeded record in demo mode', async () => {
  const record = await patientService.getPatient('P-1002')
  assert(record && record.id === 'P-1002', 'patient record not returned')
  assertEqual(await patientService.getPatient('P-0000'), null, 'unknown patient')
})

// ---------------------------------------------------------------------------
// Routes
// ---------------------------------------------------------------------------

await test('App.jsx declares no duplicate routes', () => {
  const source = readFileSync(path.join(ROOT, 'src', 'App.jsx'), 'utf8')
  const routes = []
  let portal = null
  source.split('\n').forEach(raw => {
    const line = raw.trim()
    const portalMatch = line.match(/element=\{<PortalLayout portal="(\w+)" \/>\}/)
    if (portalMatch) {
      portal = portalMatch[1]
      routes.push('/' + portal)
      return
    }
    if (line === '</Route>') {
      portal = null
      return
    }
    const child = line.match(/^<Route path="([^"]*)" element=/)
    if (!child || !portal) return
    if (child[1]) routes.push(`/${portal}/${child[1]}`)
  })
  const seen = new Set()
  const duplicates = routes.filter(r => (seen.has(r) ? true : (seen.add(r), false)))
  assertEqual(duplicates.length, 0, `duplicate routes: ${duplicates.join(', ')}`)
  assert(routes.length >= 40, `only ${routes.length} portal routes parsed`)
})

await test('Every sidebar link points at a declared route', () => {
  const source = readFileSync(path.join(ROOT, 'src', 'App.jsx'), 'utf8')
  const declared = new Set()
  let portal = null
  source.split('\n').forEach(raw => {
    const line = raw.trim()
    const portalMatch = line.match(/element=\{<PortalLayout portal="(\w+)" \/>\}/)
    if (portalMatch) {
      portal = portalMatch[1]
      declared.add('/' + portal)
      return
    }
    if (line === '</Route>') {
      portal = null
      return
    }
    const child = line.match(/^<Route path="([^"]*)" element=/)
    if (!child || !portal) return
    if (child[1] && !child[1].includes(':')) declared.add(`/${portal}/${child[1]}`)
  })
  const navSource = readFileSync(path.join(ROOT, 'src', 'utils', 'nav.js'), 'utf8')
  const links = [...navSource.matchAll(/'(\/[^']*)'/g)].map(m => m[1])
  const dead = links.filter(link => !declared.has(link))
  assertEqual(dead.length, 0, `sidebar links with no route: ${dead.join(', ')}`)
})


// ---------------------------------------------------------------------------
// Design system and V1 scope (UI correction pass, Dec 2026)
// ---------------------------------------------------------------------------

const css = readFileSync(path.join(ROOT, 'src', 'styles', 'global.css'), 'utf8')
const read = (...p) => readFileSync(path.join(ROOT, 'src', ...p), 'utf8')

// Values copied from the handoff tokens.json (primitive + key semantic roles).
const HANDOFF_TOKENS = {
  '--limestone-0': '#FFFEFB', '--limestone-50': '#FBF8F3', '--limestone-100': '#F5F1EA', '--limestone-150': '#EFE9E0',
  '--limestone-200': '#E6DFD4', '--limestone-300': '#D6CDBF', '--limestone-400': '#ADA598', '--limestone-500': '#827C72',
  '--limestone-600': '#635F59', '--limestone-700': '#48504B', '--limestone-800': '#2D3532', '--limestone-900': '#18201D',
  '--forest-50': '#EEF5F1', '--forest-100': '#DCEBE4', '--forest-200': '#B8D5C9', '--forest-300': '#8DB9A8',
  '--forest-400': '#5F9885', '--forest-500': '#3D7A67', '--forest-600': '#2B6151', '--forest-700': '#1F4D42',
  '--forest-800': '#183D35', '--forest-900': '#112D27', '--forest-950': '#0B1F1B',
  '--terracotta-50': '#FCF1EA', '--terracotta-100': '#F7E2D5', '--terracotta-200': '#EFC4AA', '--terracotta-300': '#E4A27F',
  '--terracotta-400': '#D38259', '--terracotta-500': '#BC5F35', '--terracotta-600': '#A24C26', '--terracotta-700': '#853D1F',
  '--terracotta-800': '#67301A', '--terracotta-900': '#4B2414',
  '--success': '#3C6B1F', '--success-bg': '#E8F0DC', '--warning': '#8A5A00', '--warning-bg': '#FBF0D6',
  '--error': '#A3213F', '--error-bg': '#F8E3E8', '--info': '#2D5A86', '--info-bg': '#E3ECF5', '--action-destructive': '#A3213F'
}

await test('global.css defines every handoff colour token with the approved value', () => {
  const bad = Object.entries(HANDOFF_TOKENS).filter(([k, v]) => !new RegExp(`${k}:\\s*${v};`, 'i').test(css))
  assertEqual(bad.length, 0, `tokens missing or changed: ${bad.map(b => b[0]).join(', ')}`)
})

await test('Approved type families and radius/elevation tokens are wired', () => {
  ;['Alexandria', 'IBM Plex Sans', 'IBM Plex Mono', 'Noto Sans Arabic'].forEach(f => assert(css.includes(`'${f}'`), `font ${f} missing from global.css`))
  ;['--radius-m: 12px', '--radius-l: 16px', '--radius-xl: 24px'].forEach(t => assert(css.includes(t), `${t} missing`))
  assert(css.includes('0 1px 0 rgba(255, 255, 255, .8) inset, 0 1px 2px rgba(24, 32, 29, .06)'), 'elevation.1 value changed')
  // Phase 3B (approved decision 8): the same four families are self-hosted instead of loaded from Google Fonts.
  // Each family must be declared in fonts.css, every referenced file must exist, the licences must ship with
  // them, main.jsx must import fonts.css, and index.html must not request fonts from a third party.
  const fontsCss = read('styles', 'fonts.css')
  ;['Alexandria', 'IBM Plex Sans', 'IBM Plex Mono', 'Noto Sans Arabic'].forEach(f => assert(fontsCss.includes(`font-family: '${f}'`), `fonts.css does not declare ${f}`))
  const urls = [...fontsCss.matchAll(/url\('\.\.\/assets\/fonts\/([^']+)'\)/g)].map(m => m[1])
  assert(urls.length >= 10, 'fonts.css references too few font files')
  urls.forEach(u => assert(statSync(path.join(ROOT, 'src', 'assets', 'fonts', u)).size > 1000, `font file ${u} missing or empty`))
  ;['OFL-alexandria.txt', 'OFL-ibmplexsans.txt', 'OFL-ibmplexmono.txt', 'OFL-notosansarabic.txt'].forEach(l =>
    assert(/SIL Open Font License/.test(readFileSync(path.join(ROOT, 'src', 'assets', 'fonts', l), 'utf8')), `licence ${l} missing`))
  assert(/import '\.\/styles\/fonts\.css'/.test(read('main.jsx')), 'main.jsx does not import fonts.css')
  const html = readFileSync(path.join(ROOT, 'index.html'), 'utf8')
  assert(!/fonts\.googleapis|fonts\.gstatic/.test(html), 'index.html still requests third-party fonts')
})

await test('Appointment statuses map to the backend-enum chip tones', () => {
  assertEqual(tone('Confirmed'), 'confirmed', 'Confirmed')
  assertEqual(tone('Pending'), 'pending', 'Pending')
  assertEqual(tone('Completed'), 'completed', 'Completed')
  assertEqual(tone('Cancelled'), 'cancelled', 'Cancelled')
  assertEqual(tone('no_show'), 'noshow', 'no_show')
  assertEqual(tone('Active'), 'success', 'Active')
  assertEqual(tone('Suspended'), 'info', 'Suspended')
  assertEqual(tone('Pending Review'), 'warn', 'Pending Review')
  assertEqual(tone('No Active Visit'), 'neutral', '"No Active Visit" must not read as success')
})

await test('Every portal nav item has an Arabic label and a known icon', () => {
  const navItem = read('components', 'navigation', 'NavItem.jsx')
  Object.entries(NAV).forEach(([portal, cfg]) => {
    assert(cfg.labelAr && cfg.eyebrowAr, `${portal} has no Arabic portal label`)
    cfg.items.forEach(([en, to, icon, ar]) => {
      assert(ar && ar.trim(), `${portal} ${en} has no Arabic label`)
      assert(new RegExp(`\\b${icon}\\b`).test(navItem), `${portal} ${en} uses unknown icon ${icon}`)
    })
    assert(cfg.items.some(i => i[4]), `${portal} has no tab-bar items`)
  })
})

await test('KPI numbers are not animated (doc 16 §4: no count-up)', () => {
  const ui = read('components', 'common', 'ui.jsx')
  assert(!/AnimatedCounter/.test(ui), 'ui.jsx still uses AnimatedCounter for KPIs')
})

await test('No ratings or reviews are shown to patients (DEC-15)', () => {
  const findCare = read('pages', 'patient', 'FindCarePages.jsx')
  assert(!/\.rating\b|Highest Rated|★/.test(findCare), 'FindCarePages still renders ratings')
})

await test('Patient booking never claims a confirmed provider booking (GAP-01)', () => {
  const findCare = read('pages', 'patient', 'FindCarePages.jsx')
  assert(!/Confirmed Successfully|registered and verified/i.test(findCare), 'booking result still claims a confirmed booking')
  assert(/handed to the front desk/i.test(findCare), 'booking result does not explain the front-desk handoff')
})

await test('Out-of-V1 demo features carry a scope note', () => {
  const need = [
    ['pages', 'patient', 'PatientPages.jsx'],
    ['pages', 'patient', 'FindCarePages.jsx'],
    ['pages', 'teleconsult', 'TeleconsultPages.jsx'],
    ['pages', 'doctor', 'DoctorAIReports.jsx'],
    ['pages', 'receptionist', 'ReceptionPages.jsx']
  ]
  const missing = need.filter(p => !/<ScopeNote/.test(read(...p))).map(p => p.join('/'))
  assertEqual(missing.length, 0, `no scope note in: ${missing.join(', ')}`)
})

await test('Lab values render through the shared ink-only result table', () => {
  const rt = read('components', 'common', 'ResultTable.jsx')
  assert(!/#A3213F|var\(--error\)|color:\s*'red'/i.test(rt), 'result table colours flags red')
  ;[['pages', 'laboratory', 'LabPages.jsx'], ['pages', 'patient', 'RecordPages.jsx']].forEach(p =>
    assert(/<ResultTable/.test(read(...p)), `${p.join('/')} does not use ResultTable`))
})

await test('P-31 analyte cards stay ink-only and derive nothing beyond the printed range', () => {
  const ac = read('components', 'common', 'AnalyteCards.jsx')
  assert(!/#A3213F|var\(--error\)|--warning|color:\s*'red'/i.test(ac), 'analyte cards use a severity colour')
  assert(!/\b(high|low|abnormal|normal)\b['"]/i.test(ac), 'analyte cards label a value high/low/normal themselves')
  assert(/r\.flag/.test(ac), 'analyte cards must show the lab-issued flag')
  assert(/<AnalyteCards/.test(read('pages', 'patient', 'RecordPages.jsx')), 'patient report detail does not use AnalyteCards')
  const chip = css.match(/^\.chip-flag \{[^}]*\}/m)?.[0] || ''
  assert(/--clinical-flag/.test(chip) && !/--error|#A3213F/.test(chip), 'lab-flag chip is not the ink outline')
})

await test('Pages do not hardcode another organisation name', () => {
  const offenders = sourceFiles
    .filter(f => f.includes(`${path.sep}pages${path.sep}`))
    .filter(f => /Al Salam International Hospital|Nile Diagnostic Labs/.test(readFileSync(f, 'utf8')))
    .map(f => path.relative(ROOT, f))
  assertEqual(offenders.length, 0, `hardcoded organisation names in: ${offenders.join(', ')}`)
})

await test('Pages do not nest a second .main layout wrapper', () => {
  const offenders = sourceFiles
    .filter(f => f.includes(`${path.sep}pages${path.sep}`) && f.endsWith('.jsx'))
    .filter(f => /className="main"/.test(readFileSync(f, 'utf8')))
    .map(f => path.relative(ROOT, f))
  assertEqual(offenders.length, 0, `nested .main in: ${offenders.join(', ')}`)
})

// ---------------------------------------------------------------------------
// Phase 2A — stability and connected frontend workflows (REC-01 … REC-04)
// ---------------------------------------------------------------------------

const p2aPatient = patients.find(p => p.id === 'P-1002')
const p2aReports = seedReports.filter(r => r.patientId === 'P-1002' && r.status === 'Released')
const p2aCtx = (over = {}) => ({
  lang: 'en', patient: p2aPatient, reports: p2aReports,
  appointments: seedAppointments.filter(a => a.patientId === 'P-1002'),
  doctors, providers, governorates: GOVERNORATES, today: TODAY, openEscalation: null, ...over
})

await test('2A · assistant chat imports every shared component and helper it uses (crash fix)', () => {
  const src = read('components', 'chat', 'AIChatInterface.jsx')
  const importBlock = src.split('\n').filter(l => /^import|^\s+[A-Za-z, ]+$|^}\s*from/.test(l)).join('\n')
  for (const name of ['Btn', 'Badge', 'Notice', 'byId']) {
    if (new RegExp(`\\b${name}\\b`).test(src.replace(importBlock, ''))) {
      assert(new RegExp(`import[^;]*\\b${name}\\b[^;]*from`).test(src), `${name} is used but not imported`)
    }
  }
  assert(/getAssistantReply/.test(src), 'chat does not use the assistant service')
})

await test('2A · assistant copy makes no model, network, accreditation or stage-count claims', () => {
  const src = read('components', 'chat', 'AIChatInterface.jsx') + read('services', 'assistantService.js')
  const banned = /AraBERT|Whisper|20\+|13-stage|13-Stage|accredited|Al Salam|Dar Al Fouad|Ain Shams|officer has been notified|live Reception/i
  assert(!banned.test(src.replace(/^\s*\/\/.*$/gm, '')), `banned claim found: ${src.replace(/^\s*\/\/.*$/gm, '').match(banned)?.[0]}`)
})

await test('2A · intents: emergency wins over everything, escalation, report, booking, discovery, fallback', () => {
  assertEqual(detectIntent('I have chest pain and want to book'), 'emergency', 'chest pain')
  assertEqual(detectIntent('عندي ألم في الصدر'), 'emergency', 'Arabic chest pain')
  assertEqual(detectIntent('Ask the front desk for help'), 'escalation', 'front desk')
  assertEqual(detectIntent('تحويل لموظف الاستقبال'), 'escalation', 'Arabic escalation')
  assertEqual(detectIntent('What does my latest CBC report say?'), 'report', 'CBC')
  assertEqual(detectIntent('Book an appointment'), 'booking', 'booking')
  assertEqual(detectIntent('Find care in Giza'), 'discovery', 'suggestion chip "Find care in Giza"')
  assertEqual(detectIntent('find a doctor in Giza'), 'discovery', 'discovery')
  assertEqual(detectIntent('what is the weather'), 'fallback', 'unsupported')
})

await test('2A · report read-back uses the record values and never labels them normal', () => {
  const r = buildMockReply('What does my latest CBC report say?', p2aCtx())
  const cbc = p2aReports.find(x => /cbc/i.test(x.name))
  assert(cbc, 'fixture CBC report missing')
  for (const row of cbc.results.slice(0, 6)) assert(r.text.includes(String(row.value)), `value ${row.value} for ${row.test} not read back`)
  assert(!/\bnormal\b|no acute|abnormalit|reassuring|anaemi|anemi/i.test(r.text), 'reply draws a clinical conclusion')
  assert(r.actions.some(a => a.to === `/patient/reports/${cbc.id}`), 'no link to the full report')
})

await test('2A · a missing value is reported as missing, never invented', () => {
  const broken = { id: 'R-X', name: 'CBC (fixture)', date: TODAY, status: 'Released', results: [
    { test: 'Hemoglobin', value: '', unit: 'g/dL', range: '13.5-17.5' },
    { test: 'WBC', unit: 'x10^3/uL' },
    { test: 'Platelets', value: null }
  ] }
  const r = buildMockReply('explain my CBC', p2aCtx({ reports: [broken] }))
  assertEqual((r.text.match(/not recorded in this report/g) || []).length, 3, 'each missing value must say "not recorded"')
  assert(!/14\.2|6\.8|265/.test(r.text), 'old invented fallback values appear')
  const ar = buildMockReply('اشرح تحليل صورة الدم', p2aCtx({ lang: 'ar', reports: [broken] }))
  assert(/غير مسجَّل/.test(ar.text), 'Arabic missing-value wording')
  const none = buildMockReply('explain my CBC', p2aCtx({ reports: [] }))
  assert(/couldn't find/i.test(none.text) && !/\d+\.\d/.test(none.text), 'no report → no numbers')
})

await test('2A · emergency reply: safety guidance, no number, no escalation, no triage claim', () => {
  for (const lang of ['en', 'ar']) {
    const r = buildMockReply(lang === 'ar' ? 'ضيق في التنفس' : "I can't breathe", p2aCtx({ lang }))
    assertEqual(r.intent, 'emergency', `${lang} intent`)
    assert(r.emergency === true, `${lang} emergency flag`)
    assert(!/\d/.test(r.text), `${lang} reply hard-codes a number`)
    assertEqual(r.actions.length, 0, `${lang} emergency reply offers actions (escalation must not replace urgent care)`)
  }
  const en = buildMockReply('chest pain', p2aCtx())
  assert(/isn't an emergency or triage service/.test(en.text), 'reply must say it is not a triage service')
  assert(/don't use a front-desk request/i.test(en.text), 'reply must say a front-desk request is not for urgent care')
})

await test('2A · unsupported requests get a fallback that offers the front desk (once)', () => {
  const r = buildMockReply('what is the weather', p2aCtx())
  assertEqual(r.intent, 'fallback', 'intent')
  assert(r.actions.some(a => a.kind === 'escalate'), 'fallback offers no escalation')
  const open = buildMockReply('what is the weather', p2aCtx({ openEscalation: { ref: 'ESC-01001', status: 'Open' } }))
  assert(!open.actions.some(a => a.kind === 'escalate'), 'fallback offers a second escalation while one is open')
  const esc = buildMockReply('I want a human', p2aCtx({ openEscalation: { ref: 'ESC-01001', status: 'Open' } }))
  assert(/ESC-01001/.test(esc.text) && esc.actions.length === 0, 'escalation reply must point to the open request')
  assert(/no message, call or notification is sent/.test(buildMockReply('I want a human', p2aCtx()).text), 'escalation reply must not claim delivery')
})

await test('2A · every reply action is a known route or the escalate action', () => {
  const routes = ['/patient/reports', '/patient/record', '/patient/book', '/patient/find-care', '/patient/appointments']
  const qs = ['cbc', 'renal', 'medications', 'book', 'my appointments', 'doctor in Giza', 'hello', 'weather', 'reception']
  for (const q of qs) {
    const r = buildMockReply(q, p2aCtx({ attachment: true }))
    for (const a of r.actions) {
      if (a.kind === 'escalate') continue
      assert(a.kind === 'link' && routes.some(x => a.to === x || a.to.startsWith(x + '/')), `"${q}" → unknown action ${JSON.stringify(a)}`)
    }
    assert(r.attachmentNote && /can't open attachments/.test(r.attachmentNote), `"${q}" attachment note missing`)
  }
})

await test('2A · escalation lifecycle: Open → Assigned → Resolved only, resolution needs a note', () => {
  assert(canTransition('Open', 'Assigned') && canTransition('Assigned', 'Resolved'), 'valid steps')
  assert(!canTransition('Open', 'Resolved') && !canTransition('Resolved', 'Open') && !canTransition('Assigned', 'Open'), 'invalid steps allowed')
  const { record } = buildEscalation([], { patientId: 'P-1002', patientName: 'Marwan', tenantId: 'pr1', providerName: 'X', topic: 'booking', note: 'x'.repeat(400) }, '2026-12-24T10:00:00')
  assertEqual(record.status, ESC_STATUS.OPEN, 'new status')
  assertEqual(record.note.length, NOTE_MAX, 'note is capped')
  assert(record.ref && record.tenantId === 'pr1' && record.createdAt && record.history.length === 1, 'reference, tenant, timestamp, history')
  assert(!('transcript' in record) && !('reports' in record) && !('medications' in record), 'record carries clinical/conversation data')
  const skip = applyTransition(record, ESC_STATUS.RESOLVED, { id: 's' }, { note: 'done' })
  assert(!skip.ok, 'Open → Resolved allowed')
  const a = applyTransition(record, ESC_STATUS.ASSIGNED, { id: 'stf-rec-01', name: 'Reception 01' })
  assert(a.ok && a.record.assignee.id === 'stf-rec-01', 'assign')
  assert(!applyTransition(a.record, ESC_STATUS.RESOLVED, { id: 's' }, { note: '  ' }).ok, 'resolve without note allowed')
  const r = applyTransition(a.record, ESC_STATUS.RESOLVED, { id: 'stf-rec-01', name: 'Reception 01' }, { note: 'Called back' })
  assert(r.ok && r.record.resolution.note === 'Called back' && r.record.history.length === 3, 'resolve')
  assertEqual(record.status, ESC_STATUS.OPEN, 'transitions must not mutate the original')
})

await test('2A · duplicate escalations are prevented per patient and provider', () => {
  const first = buildEscalation([], { patientId: 'P-1002', tenantId: 'pr1', topic: 'other' })
  const again = buildEscalation([first.record], { patientId: 'P-1002', tenantId: 'pr1', topic: 'booking' })
  assert(!again.ok && again.duplicate && again.record.ref === first.record.ref, 'second active request created')
  const other = buildEscalation([first.record], { patientId: 'P-1002', tenantId: 'pr2', topic: 'other' })
  assert(other.ok && other.record.ref !== first.record.ref, 'refs must be unique')
  assert(!buildEscalation([], { tenantId: 'pr1' }).ok, 'missing patient accepted')
  const ctx = read('context', 'DemoContext.jsx')
  assert(/createEscalation[\s\S]{0,400}findActiveEscalation/.test(ctx), 'state update does not re-check for duplicates')
  assert(/submitting\.current/.test(read('components', 'chat', 'AIChatInterface.jsx')), 'chat has no double-submit guard')
})

await test('2A · escalations stay scoped to the provider queue and the patient', () => {
  const seed = seedEscalations(TODAY, 'pr1', 'Demo')
  const mine = buildEscalation(seed, { patientId: 'P-1002', tenantId: 'pr2', topic: 'other' }).record
  const list = [...seed, mine]
  assert(!escalationsForTenant(list, 'pr1').some(e => e.ref === mine.ref), 'pr2 request visible to pr1')
  assert(escalationsForTenant(list, 'pr2').some(e => e.ref === mine.ref), 'pr2 request missing from pr2')
  assert(escalationsForPatient(list, 'P-1002').every(e => e.patientId === 'P-1002'), 'patient sees other patients')
  assertEqual(findActiveEscalation(seed, 'P-1002', null), null, 'demo patient starts with no active request')
  const rec = read('pages', 'receptionist', 'ReceptionPages.jsx')
  assert(/escalationsForTenant\(s\.escalations[^)]*orgId\)/.test(rec), 'reception does not filter by its own facility')
  assert(!/useState\(\[\s*\{\s*id: 1,\s*(type|a):/.test(rec), 'reception still uses hard-coded escalation rows')
})

await test('2A · clinician approval is explicit: nothing pre-filled, checklist required, decisions final', () => {
  const src = read('pages', 'doctor', 'DoctorAIReports.jsx')
  assert(!/verified and approved following teleconsultation/i.test(src), 'attestation text is pre-filled')
  assert(/const \[doctorNotes, setDoctorNotes\] = useState\(''\)/.test(src), 'notes not empty by default')
  assert(/attest: false/.test(src) && /disabled=\{!allChecked/.test(src), 'approval does not require the checklist')
  assert(!/256-bit|SHA Digital Signature|Officially Verified|Whisper/.test(src), 'misleading signature/model wording')
  const ctx = read('context', 'DemoContext.jsx')
  assert(/r\.status !== 'Approved' && r\.status !== 'Rejected'/.test(ctx), 'decided drafts can be re-decided')
  assert(/history: \[\.\.\.\(r\.history \|\| \[\]\), \{ status: 'Approved'/.test(ctx), 'approval not recorded in history')
  assert(!/doctorNotes: doctorSignoff\.notes \|\| 'Approved/.test(ctx), 'approval invents a clinician note')
})

await test('2A · patients only see clinician-approved AI notes (release workflow unchanged)', () => {
  const prof = read('components', 'patient', 'PatientProfile.jsx')
  // Original expectation (2A): an inline `r.status === 'Approved'` filter in PatientProfile.
  // Updated expectation (Phase 2B Final, Approved ≠ Released — discovery doc 10 §9, doc 01 §6.4): the profile reads
  // through services/recordAccess, and a patient sees an AI note only when it is clinician-approved AND released.
  // The 2A guarantee — never an unapproved draft — is kept and checked on behaviour, not on source text.
  assert(/visibleReports\(s, patientId, viewer, s\.actor\)/.test(prof) && /originOf\(r\) === ORIGIN\.AI/.test(prof), 'profile does not use the shared record rule')
  assert(!/viewer === 'staff' \? true/.test(prof), 'staff override that shows every draft is back')
  const ai = (status, release) => ({ id: 'X', patientId: 'P-1', source: 'ai_engine', category: 'Clinical Documentation', status, ...(release ? { release: { status: release } } : {}) })
  for (const st of ['Pending Review', 'Under Review', 'Rejected', 'Draft']) {
    assert(!patientCanSee(ai(st), 'P-1') && !patientCanSee(ai(st, 'released'), 'P-1'), `unapproved draft (${st}) visible to the patient`)
  }
  assert(!patientCanSee(ai('Approved'), 'P-1'), 'approved but unreleased note visible to the patient')
  assert(patientCanSee(ai('Approved', 'released'), 'P-1'), 'approved and released note hidden from its patient')
  assert(!patientCanSee(ai('Approved', 'released'), 'P-2'), 'note visible to another patient')
  assert(!/confidenceScore \|\| 96/.test(prof), 'invented confidence fallback')
})

await test('2A · error boundary exists, hides internals and wraps app and portal screens', () => {
  const eb = read('components', 'common', 'ErrorBoundary.jsx')
  assert(/getDerivedStateFromError/.test(eb) && /componentDidCatch/.test(eb), 'not an error boundary')
  assert(!/error\.message|error\.stack|\{error\}|componentStack/.test(eb.replace(/console\.error\([^)]*\)/, '')), 'fallback may expose error details')
  assert(/window\.location\.reload/.test(eb) && /href=\{home\}/.test(eb), 'recovery actions missing')
  assert(/import\.meta\.env\?\.DEV/.test(eb.slice(eb.indexOf('export function CrashProbe'))), 'crash probe is not dev-only')
  assert(/RouteErrorBoundary/.test(read('main.jsx')), 'app not wrapped')
  assert(/<RouteErrorBoundary variant="page">[\s\S]*<Outlet \/>/.test(read('layouts', 'PortalLayout.jsx')), 'portal outlet not wrapped')
  assert(/AccessDenied/.test(read('layouts', 'PortalLayout.jsx')) && /NotFound/.test(read('App.jsx')), '403/404 routing changed')
})

await test('2A · changed screens make no unverified compliance, live or recording claims', () => {
  const tele = read('pages', 'teleconsult', 'TeleconsultPages.jsx')
  assert(!/Whisper|AraBERT|● REC|Running MedMind|built for Egypt's Personal Data Protection/.test(tele), 'teleconsult claims remain')
  assert(!/setAiPipelineStep|Processing\.\.\./.test(tele), 'teleconsult still animates a pipeline that does not run')
  const foot = read('components', 'common', 'AppFooter.jsx')
  assert(!/PDPL 151\/2020 Data Protection|Full Physician Sign-Off/.test(foot), 'footer compliance claims remain')
  assert(!/>\s*Live\s*</.test(read('pages', 'public', 'Home.jsx')), 'homepage still says Live')
})

// ---------------------------------------------------------------------------
// Phase 2B.1 — patient experience and appointment booking (REC-11, REC-08/15/23 patient parts)
// ---------------------------------------------------------------------------

const b1State = (extra = []) => ({ appointments: [...seedAppointments, ...extra], availability: seedAvailability, blocked: [] })
const b1Opts = { today: TODAY, now: '00:00', providers }
// A clinic day (Sun–Thu) inside the 14-day range, at least two days out, for doctor d1 (pr1).
const b1Day = workdayOnOrAfter(shiftISO(TODAY, 2))
const b1Free = (s, target, d = b1Day) => slotsFor(s, target, d, b1Opts).free
const b1Lab = providers.find(p => p.id === 'pr4')
const b1Req = (over = {}) => ({ kind: 'doctor', patientId: 'P-1002', patientName: 'Marwan', providerId: 'pr1', branch: byId(doctors, 'd1').branch, doctorId: 'd1', specialty: byId(doctors, 'd1').specialty, visit: 'In-person', date: b1Day, ...over })

await test('2B.1 · 14-day range, Saturday-first weeks and slot groups derived from the slots', () => {
  assertEqual(bookableDates(TODAY).length, RANGE_DAYS, 'range length')
  assert(inRange(TODAY, TODAY) && !inRange(shiftISO(TODAY, RANGE_DAYS), TODAY) && !inRange(shiftISO(TODAY, -1), TODAY), 'range edges')
  const weeks = saturdayWeeks(TODAY)
  assert(weeks.every(w => w.length === 7 && new Date(w[0] + 'T12:00:00').getDay() === 6), 'weeks must start on Saturday')
  assert(bookableDates(TODAY).every(d => weeks.flat().includes(d)), 'every bookable date is in a week')
  const g = groupSlots(['09:00', '09:30', '12:30', '16:00', '17:30', '19:30'])
  assertEqual(g.map(x => x.id).join(','), 'm,a,e', 'groups')
  assertEqual(g[0].range, '09:00–09:30', 'morning range from slots')
  assertEqual(g[1].range, '12:30–16:00', 'afternoon range from slots')
  assertEqual(g[2].range, '17:30–19:30', 'evening range from slots')
  assert(groupSlots(['09:00']).length === 1, 'empty groups are dropped')
})

await test('2B.1 · slots: booked times are not free, past times are hidden, out-of-range dates have none', () => {
  const s = b1State()
  const free = b1Free(s, { kind: 'doctor', doctorId: 'd1' })
  assert(free.length > 0, 'd1 has free slots on a clinic day')
  const held = { ...b1Req({ id: 'APT-T1', time: free[0] }), status: 'Pending' }
  assert(!b1Free(b1State([held]), { kind: 'doctor', doctorId: 'd1' }).includes(free[0]), 'a pending request must hold its slot')
  assert(b1Free(b1State([{ ...held, status: 'Cancelled' }]), { kind: 'doctor', doctorId: 'd1' }).includes(free[0]), 'a cancelled booking releases its slot')
  const late = slotsFor(s, { kind: 'doctor', doctorId: 'd1' }, TODAY, { today: TODAY, now: '23:59', providers })
  assertEqual(late.all.length, 0, 'past slots on today must be hidden')
  assertEqual(slotsFor(s, { kind: 'doctor', doctorId: 'd1' }, shiftISO(TODAY, RANGE_DAYS + 1), b1Opts).all.length, 0, 'out-of-range date offers slots')
})

await test('2B.1 · laboratory booking is test-first, branch-level and needs no doctor', () => {
  assert(isLabProvider(b1Lab), 'pr4 is a lab')
  const tests = labTestsOf(b1Lab)
  assert(tests.length > 0 && !tests.some(x => /home sampling/i.test(x)), 'lab tests exclude home sampling')
  assert(labOffered(b1Lab, b1Day).length > 0, 'lab offers slots from its published hours')
  const branch = b1Lab.branches[0].name
  const target = { kind: 'lab', providerId: 'pr4', branch }
  const time = b1Free(b1State(), target)[0]
  const base = { kind: 'lab', patientId: 'P-1002', providerId: 'pr4', branch, serviceName: tests[0], date: b1Day, time }
  const ok = buildRequest(b1State(), base, b1Opts)
  assert(ok.ok, 'lab request without a doctor must be valid: ' + ok.error)
  assertEqual(ok.record.doctorId, null, 'lab record has no doctor')
  assertEqual(ok.record.serviceName, tests[0], 'lab record keeps the test')
  assertEqual(validateRequest(b1State(), { ...base, doctorId: 'd1' }, b1Opts).error, 'lab-has-no-doctor', 'doctor on a lab request')
  assertEqual(validateRequest(b1State(), { ...base, serviceName: '' }, b1Opts).error, 'missing-test', 'lab request without a test')
  const other = b1Lab.branches[1]?.name
  assert(other, 'fixture: lab has a second branch')
  assert(b1Free(b1State([{ ...ok.record, status: 'Pending' }]), { kind: 'lab', providerId: 'pr4', branch: other }).includes(time), 'another branch is not blocked')
})

await test('2B.1 · a request is saved as Pending (never Confirmed) with a stable reference and history', () => {
  const s = b1State()
  const time = b1Free(s, { kind: 'doctor', doctorId: 'd1' })[0]
  const r = buildRequest(s, b1Req({ time, notes: 'x'.repeat(NOTES_MAX + 50) }), { ...b1Opts, at: '2026-12-24T10:00:00Z' })
  assert(r.ok, 'valid request: ' + r.error)
  assertEqual(r.record.status, 'Pending', 'status')
  assertEqual(r.record.source, 'patient-app', 'source')
  assert(/^APT-\d+$/.test(r.record.id) && !seedAppointments.some(a => a.id === r.record.id), 'new unique reference')
  assertEqual(r.record.symptoms.length, NOTES_MAX, 'notes capped at 2000')
  assert(r.record.history.length === 1 && r.record.history[0].status === 'Pending', 'history')
  assertEqual(validateRequest(s, b1Req({ doctorId: '' , time }), b1Opts).error, 'missing-doctor', 'doctor visit needs a doctor')
})

await test('2B.1 · duplicate, taken, past and clashing requests are refused', () => {
  const s0 = b1State()
  // Fixture: t1 must be free for d1 AND for a second pr1 doctor, so the clash check below is not
  // pre-empted by a seed booking on the second doctor (the seed shifts with the current date).
  const d2 = doctors.find(d => d.providerId === 'pr1' && d.id !== 'd1')
  const freeD2 = b1Free(s0, { kind: 'doctor', doctorId: d2.id })
  const freeD1 = b1Free(s0, { kind: 'doctor', doctorId: 'd1' })
  const t1 = freeD1.find(x => freeD2.includes(x))
  const t2 = freeD1.find(x => x !== t1)
  assert(t1 && t2, 'fixture: a time free for both pr1 doctors')
  const first = buildRequest(s0, b1Req({ time: t1 }), b1Opts).record
  const s1 = b1State([first])
  const dup = validateRequest(s1, b1Req({ time: t1 }), b1Opts)
  assertEqual(dup.error, 'duplicate', 'repeat submission'); assertEqual(dup.existing.id, first.id, 'points at the existing request')
  assertEqual(validateRequest(s1, b1Req({ patientId: 'P-1001', time: t1 }), b1Opts).error, 'slot-unavailable', 'slot held by another patient')
  assertEqual(validateRequest(s1, b1Req({ date: shiftISO(TODAY, -1), time: t2 }), b1Opts).error, 'past-slot', 'past date')
  assert(d2 && offered(s1, d2.id, b1Day).includes(t1), 'fixture: a second pr1 doctor offers the same time')
  assertEqual(validateRequest(s1, b1Req({ doctorId: d2.id, time: t1 }), b1Opts).error, 'patient-conflict', 'patient double-booked at the same time')
  assertEqual(validateRequest(s1, b1Req({ time: '03:00' }), b1Opts).error, 'slot-unavailable', 'time the doctor does not offer')
})

await test('2B.1 · patient views: requests are separate from confirmed visits; cancelled is never upcoming', () => {
  const s0 = b1State()
  const time = b1Free(s0, { kind: 'doctor', doctorId: 'd1' })[0]
  const req = buildRequest(s0, b1Req({ time }), b1Opts).record
  const list = [...seedAppointments, req]
  const g = patientGroups(list, 'P-1002', TODAY)
  assert(g.requests.some(a => a.id === req.id) && !g.upcoming.some(a => a.id === req.id), 'pending request is under Requests only')
  assert(g.upcoming.every(a => a.status !== 'Pending'), 'upcoming tab has no pending')
  assert(upcomingFor(list, 'P-1002', TODAY).some(a => a.id === req.id), 'dashboard list includes the request')
  const cancelled = applyCancel(req, { reason: 'mistake', today: TODAY }).record
  const g2 = patientGroups([...seedAppointments, cancelled], 'P-1002', TODAY)
  assert(g2.cancelled.some(a => a.id === req.id) && !g2.requests.some(a => a.id === req.id) && !upcomingFor([...seedAppointments, cancelled], 'P-1002', TODAY).some(a => a.id === req.id), 'cancel removes it from upcoming and requests')
  assert(!Object.values(patientGroups(list, 'P-1001', TODAY)).flat().some(a => a.id === req.id), 'other patients never see it')
})

await test('2B.1 · cancel needs a reason; cancelled / past bookings cannot be changed by the patient', () => {
  const s0 = b1State()
  const time = b1Free(s0, { kind: 'doctor', doctorId: 'd1' })[0]
  const req = buildRequest(s0, b1Req({ time }), b1Opts).record
  assertEqual(applyCancel(req, { today: TODAY }).error, 'reason-required', 'reason')
  assert(CANCEL_REASONS.length >= 3, 'reasons listed')
  const done = applyCancel(req, { reason: 'cant-attend', today: TODAY })
  assert(done.ok && done.record.status === 'Cancelled' && done.record.cancelReason === 'cant-attend', 'cancelled with reason')
  assertEqual(applyCancel(done.record, { reason: 'other', today: TODAY }).error, 'already-cancelled', 'cancel twice')
  const past = seedAppointments.find(a => a.patientId === 'P-1002' && a.status === 'Completed')
  assert(!canPatientCancel(past, TODAY), 'completed visit cancellable')
  assertEqual(applyCancel(past, { reason: 'other', today: TODAY }).error, 'not-cancellable', 'patient cancels a completed visit')
})

await test('2B.1 · reschedule validates the new slot and goes back to the front desk as Pending', () => {
  const s0 = b1State()
  const [t1, t2] = b1Free(s0, { kind: 'doctor', doctorId: 'd1' })
  const conf = { ...buildRequest(s0, b1Req({ time: t1 }), b1Opts).record, status: 'Confirmed' }
  const s1 = b1State([conf])
  assertEqual(applyReschedule(s1, conf, { date: b1Day, time: t1, ...b1Opts }).error, 'same-slot', 'same slot')
  assertEqual(applyReschedule(s1, conf, { date: b1Day, time: '03:00', ...b1Opts }).error, 'slot-unavailable', 'unoffered slot')
  const blocker = { ...conf, id: 'APT-T9', patientId: 'P-1001', time: t2, status: 'Confirmed' }
  assertEqual(applyReschedule(b1State([conf, blocker]), conf, { date: b1Day, time: t2, ...b1Opts }).error, 'slot-unavailable', 'slot taken by someone else')
  const ok = applyReschedule(s1, conf, { date: b1Day, time: t2, ...b1Opts })
  assert(ok.ok, 'valid reschedule: ' + ok.error)
  assertEqual(ok.record.status, 'Pending', 'rescheduled booking awaits the front desk')
  assert(ok.record.rescheduledFrom.time === t1 && ok.record.rescheduledFrom.status === 'Confirmed', 'previous slot kept')
  const confirmed = applyConfirm(ok.record, { by: 'Reception 01' })
  assert(confirmed.ok && confirmed.record.status === 'Confirmed', 'front desk confirms pending')
  assert(!applyConfirm(confirmed.record).ok, 'only pending can be confirmed')
})

await test('2B.1 · seed and pending requests raise no conflicts; nextFree finds a real free slot', () => {
  const s0 = b1State()
  const n = nextFree(s0, { kind: 'doctor', doctorId: 'd1' }, b1Opts)
  assert(n && b1Free(s0, { kind: 'doctor', doctorId: 'd1' }, n.date).includes(n.time), 'nextFree is free')
  const req = buildRequest(s0, b1Req({ time: b1Free(s0, { kind: 'doctor', doctorId: 'd1' })[0] }), b1Opts).record
  assertEqual(conflicts(b1State([req])).length, 0, 'a valid pending request is not a conflict')
})

await test('2B.1 · assistant appointment reply matches the shared view (pending, lab, cancelled)', () => {
  const s0 = b1State()
  const time = b1Free(s0, { kind: 'doctor', doctorId: 'd1' })[0]
  const tests = labTestsOf(b1Lab)
  const labTarget = { kind: 'lab', providerId: 'pr4', branch: b1Lab.branches[0].name }
  const lab = buildRequest(s0, { kind: 'lab', patientId: 'P-1002', providerId: 'pr4', branch: labTarget.branch, serviceName: tests[0], date: b1Day, time: b1Free(s0, labTarget)[0] }, b1Opts)
  assert(lab.ok, 'lab fixture must be valid: ' + lab.error)
  const mine = seedAppointments.filter(a => a.patientId === 'P-1002')
  const onlyPending = [{ ...buildRequest(s0, b1Req({ time }), b1Opts).record }]
  const r1 = buildMockReply('my appointments', p2aCtx({ appointments: onlyPending }))
  assert(/pending/i.test(r1.text) && /not confirmed/i.test(r1.text), 'pending must be described as not confirmed: ' + r1.text)
  const r2 = buildMockReply('my appointments', p2aCtx({ appointments: [lab.record] }))
  assert(r2.text.includes(tests[0]) && !/a clinician/.test(r2.text), 'lab reply names the test, not a clinician')
  const cancelledOnly = mine.map(a => ({ ...a, status: 'Cancelled' }))
  assert(/no upcoming appointments/i.test(buildMockReply('my appointments', p2aCtx({ appointments: cancelledOnly })).text), 'cancelled shown as upcoming')
  const active = mine.filter(a => ['Pending', 'Confirmed', 'Checked In'].includes(a.status) && a.date >= TODAY)
  assert(buildMockReply('my appointments', p2aCtx()).text.includes(`${active.length} upcoming`), 'count matches upcomingFor')
  assertEqual(upcomingFor(mine, 'P-1002', TODAY).length, active.length, 'dashboard helper count')
})

await test('2B.1 · booking screens: front-desk handoff, no payment / verification steps, no confirmed claim', () => {
  const fc = read('pages', 'patient', 'FindCarePages.jsx')
  assert(/requestBooking\(/.test(fc) && !/s\.book\(/.test(fc), 'patient booking must create a request, not a confirmed booking')
  assert(!/nationalId|National ID|Confirm Patient Identification|Insurance|Pay now|card number/i.test(fc), 'booking asks for identity / payment details')
  assert(!/\|\| 400|\|\| 300|Platform & AI Services Free/.test(fc), 'invented fee fallbacks remain')
  assert(/handed to the front desk/i.test(fc) && /No message, call or notification is sent/.test(fc), 'handoff and no-delivery wording')
  assert(/test=/.test(fc) && /Tests/.test(fc), 'lab tests tab with test-first booking link')
  assert(/setParams\(/.test(fc), 'Find care filters are kept in the URL')
  assert(/submitting\.current/.test(fc), 'double submit guard')
  const pp = read('pages', 'patient', 'PatientPages.jsx')
  assert(/patientGroups\(/.test(pp) && /upcomingFor\(/.test(pp), 'dashboard and appointments use the shared helpers')
  assert(/cancelAppointment\(/.test(pp) && /requestReschedule\(/.test(pp) && !/setStatus\(/.test(pp), 'patient changes go through the request rules')
  const tp = read('components', 'patient', 'TimePicker.jsx')
  assert(/Sunrise/.test(tp) && /Sun\b/.test(tp) && /Moon/.test(tp), 'Sunrise / Sun / Moon indicators kept')
  assert(/ar-EG-u-nu-latn/.test(tp) && /ar-EG-u-nu-latn/.test(read('components', 'patient', 'ApptCards.jsx')), 'Western numerals in Arabic dates')
  // Phase 2B.2 moved the desk row actions into DeskDialogs.jsx; the check reads both desk files.
  const rc = read('pages', 'receptionist', 'ReceptionPages.jsx') + read('pages', 'receptionist', 'DeskDialogs.jsx')
  assert(/confirmAppointment\(/.test(rc) && /value="Pending"/.test(rc), 'front desk can see and confirm pending requests')
})

// ---------------------------------------------------------------------------
// Phase 2B.2 — doctor and front-desk workflows, connected appointment lifecycle (local demo rules)
// ---------------------------------------------------------------------------

const REC = { role: 'reception', orgId: 'pr1', staffId: 'stf-rec-01', name: 'Front desk' }
const REC_OTHER = { role: 'reception', orgId: 'pr2', staffId: 'stf-rec-02', name: 'Other desk' }
const DOC = { role: 'doctor', orgId: 'pr1', staffId: 'd1', name: 'Dr. Salma Hassan' }
const PAT = { role: 'patient', patientId: 'P-1002', name: 'Marwan' }
const deskDay = deskDayOf(TODAY)
const b2Appt = (over = {}) => ({ id: 'APT-T' + Math.random().toString(36).slice(2, 7), encounter: '#ENC-T1', kind: 'doctor', patientId: 'P-1002', providerId: 'pr1', doctorId: 'd1', visit: 'In-person', date: deskDay, time: '10:00', status: 'Pending', history: [], ...over })

await test('2B.2 · transition table: who may move which status (front desk confirms, checks in; doctor completes own video visit)', () => {
  assertEqual(allowedTargets('Pending', 'reception').sort().join(','), 'Cancelled,Confirmed', 'desk on pending')
  assertEqual(allowedTargets('Pending', 'patient').join(','), 'Cancelled', 'patient on pending')
  assertEqual(allowedTargets('Pending', 'doctor').length, 0, 'doctor cannot act on a pending request')
  assertEqual(allowedTargets('Confirmed', 'reception').sort().join(','), 'Cancelled,Checked In', 'desk on confirmed')
  FINAL_STATUSES.forEach(st => ['reception', 'doctor', 'patient'].forEach(r => assertEqual(allowedTargets(st, r).length, 0, `${st} is final for ${r}`)))
  assert(checkTransition(b2Appt(), 'Confirmed', REC, { today: TODAY }).ok, 'desk confirms a pending request')
  assertEqual(checkTransition(b2Appt(), 'Confirmed', PAT, { today: TODAY }).error, 'role-not-allowed', 'patient cannot confirm')
  assertEqual(checkTransition(b2Appt(), 'Checked In', REC, { today: TODAY }).error, 'invalid-transition', 'pending cannot be checked in')
  assertEqual(checkTransition(b2Appt(), 'Completed', REC, { today: TODAY }).error, 'invalid-transition', 'pending cannot be completed')
})

await test('2B.2 · invalid confirmations and changes are rejected (cancelled, already confirmed, another provider, unknown)', () => {
  assertEqual(checkTransition(b2Appt({ status: 'Cancelled' }), 'Confirmed', REC, { today: TODAY }).error, 'final-status', 'cancelled cannot be confirmed')
  assertEqual(checkTransition(b2Appt({ status: 'Completed' }), 'Cancelled', REC, { today: TODAY }).error, 'final-status', 'completed cannot be cancelled')
  assertEqual(checkTransition(b2Appt({ status: 'Confirmed' }), 'Confirmed', REC, { today: TODAY }).error, 'already', 'double confirm')
  assertEqual(checkTransition(b2Appt(), 'Confirmed', REC_OTHER, { today: TODAY }).error, 'other-provider', 'another provider’s request')
  assertEqual(checkTransition(null, 'Confirmed', REC, { today: TODAY }).error, 'not-found', 'unknown appointment')
  assertEqual(checkTransition(b2Appt({ patientId: 'P-1003' }), 'Cancelled', PAT, { today: TODAY }).error, 'not-your-appointment', 'patient cannot cancel someone else’s')
})

await test('2B.2 · check-in: confirmed, in-person, doctor visit, on the desk day only', () => {
  const ok = apptTransition(b2Appt({ status: 'Confirmed' }), 'Checked In', REC, { today: TODAY, at: '2026-12-27T08:00:00Z' })
  assert(ok.ok && ok.record.status === 'Checked In', 'check-in applies')
  assertEqual(ok.record.history.at(-1).status, 'Checked In', 'history entry')
  assertEqual(ok.record.history.at(-1).role, 'reception', 'history role')
  assertEqual(checkTransition(b2Appt({ status: 'Confirmed', visit: 'Online' }), 'Checked In', REC, { today: TODAY }).error, 'online-no-check-in', 'online visit')
  assertEqual(checkTransition(b2Appt({ status: 'Confirmed', kind: 'lab', doctorId: null }), 'Checked In', REC, { today: TODAY }).error, 'lab-not-checked-in-here', 'lab request')
  assertEqual(checkTransition(b2Appt({ status: 'Confirmed', date: shiftISO(deskDay, 1) }), 'Checked In', REC, { today: TODAY }).error, 'not-desk-day', 'future day')
})

await test('2B.2 · completion follows the demo workflow: desk completes a checked-in visit; doctor only their own video visit', () => {
  assert(checkTransition(b2Appt({ status: 'Checked In' }), 'Completed', REC, { today: TODAY }).ok, 'desk completes checked-in')
  assertEqual(checkTransition(b2Appt({ status: 'Confirmed' }), 'Completed', REC, { today: TODAY }).error, 'role-not-allowed', 'desk cannot complete before arrival')
  assert(checkTransition(b2Appt({ status: 'Confirmed', visit: 'Online' }), 'Completed', DOC, { today: TODAY }).ok, 'doctor ends own video visit')
  assertEqual(checkTransition(b2Appt({ status: 'Confirmed' }), 'Completed', DOC, { today: TODAY }).error, 'in-person-completed-at-desk', 'doctor in-person')
  assertEqual(checkTransition(b2Appt({ status: 'Confirmed', visit: 'Online', doctorId: 'd2' }), 'Completed', DOC, { today: TODAY }).error, 'not-your-patient', 'another doctor’s visit')
  assertEqual(checkTransition(b2Appt({ status: 'Confirmed', visit: 'Online' }), 'Completed', PAT, { today: TODAY }).error, 'role-not-allowed', 'patient never completes')
})

await test('2B.2 · staff cancel needs a coded reason (F-11) and keeps the note internal', () => {
  const a = b2Appt({ status: 'Confirmed' })
  assertEqual(applyStaffCancel(a, { code: '', actor: REC, today: TODAY }).error, 'reason-required', 'reason required')
  assertEqual(applyStaffCancel(a, { code: 'other', text: 'x'.repeat(501), actor: REC, today: TODAY }).error, 'text-too-long', '500 chars max')
  assertEqual(applyStaffCancel(a, { code: 'other', actor: REC_OTHER, today: TODAY }).error, 'other-provider', 'tenant')
  const r = applyStaffCancel(a, { code: STAFF_CANCEL_REASONS[0].id, text: 'called', actor: REC, today: TODAY })
  assert(r.ok && r.record.status === 'Cancelled' && r.record.cancelledBy === 'front-desk' && r.record.cancelReason === STAFF_CANCEL_REASONS[0].id, 'cancel applied with code')
  assertEqual(applyStaffCancel(r.record, { code: 'other', actor: REC, today: TODAY }).error, 'already', 'no double cancel')
  assertEqual(applyStaffCancel({ ...r.record, status: 'Completed' }, { code: 'other', actor: REC, today: TODAY }).error, 'final-status', 'completed visit cannot be cancelled')
})

await test('2B.2 · staff reschedule validates the replacement slot with the 2B.1 rules and keeps the status (F-12)', () => {
  const s0 = b1State()
  const free = b1Free(s0, { kind: 'doctor', doctorId: 'd1' })
  const a = { ...b1Req({ time: free[0] }), id: 'APT-R1', status: 'Confirmed', history: [] }
  const s = b1State([a])
  const opts = { actor: REC, today: TODAY, now: '00:00', providers, reason: 'Patient asked' }
  assertEqual(applyStaffReschedule(s, a, { ...opts, date: a.date, time: a.time }).error, 'same-slot', 'same slot')
  assertEqual(applyStaffReschedule(s, a, { ...opts, date: a.date, time: free[1], reason: ' ' }).error, 'reason-required', 'reason')
  assertEqual(applyStaffReschedule(s, a, { ...opts, date: a.date, time: '03:00' }).error, 'slot-unavailable', 'unoffered time')
  assert(!applyStaffReschedule(s, a, { ...opts, date: shiftISO(TODAY, -3), time: free[1] }).ok, 'past date refused')
  const taken = seedAppointments.find(x => x.doctorId === 'd1' && x.date >= TODAY && ['Confirmed', 'Pending'].includes(x.status))
  if (taken) assert(!applyStaffReschedule(s, a, { ...opts, date: taken.date, time: taken.time }).ok, 'taken slot refused')
  assertEqual(applyStaffReschedule(s, a, { ...opts, actor: REC_OTHER, date: a.date, time: free[1] }).error, 'other-provider', 'tenant')
  assertEqual(applyStaffReschedule(s, { ...a, status: 'Checked In' }, { ...opts, date: a.date, time: free[1] }).error, 'not-reschedulable', 'checked-in visit')
  const r = applyStaffReschedule(s, a, { ...opts, date: a.date, time: free[1] })
  assert(r.ok && r.record.time === free[1] && r.record.status === 'Confirmed', 'moved, still confirmed')
  assertEqual(r.record.rescheduledFrom.time, free[0], 'old time kept')
})

await test('2B.2 · walk-ins: unregistered patients get their own WI- id (never the demo patient), own-provider doctors only', () => {
  const s = b1State()
  const day = deskDayOf(TODAY)
  const t = slotsFor(s, { kind: 'doctor', doctorId: 'd1' }, day, { today: TODAY, now: '00:00', providers }).free[0]
  const base = { patientName: 'Walk In', patientPhone: '01000000000', doctors, date: day, time: t, actor: REC, today: TODAY, now: '00:00', providers }
  const r = buildWalkIn(s, { ...base, doctorId: 'd1' })
  assert(r.ok, 'walk-in built: ' + r.error)
  assert(/^WI-\d{4}$/.test(r.record.patientId) && r.record.patientId !== 'P-1002', 'own walk-in id, not the demo patient')
  assert(r.record.status === 'Confirmed' && r.record.walkIn && r.record.unregistered && r.record.source === 'front-desk', 'walk-in flags')
  const other = doctors.find(d => d.providerId !== 'pr1')
  assert(!buildWalkIn(s, { ...base, doctorId: other.id }).ok, 'another provider’s doctor refused')
  assert(!buildWalkIn(s, { ...base, doctorId: 'd1', actor: { ...REC, role: 'patient' } }).ok, 'only the front desk registers walk-ins')
  const busy = seedAppointments.filter(a => a.patientId === 'P-1003' && a.date === day && a.status !== 'Cancelled').map(a => a.time)
  const freeD1 = slotsFor(s, { kind: 'doctor', doctorId: 'd1' }, day, { today: TODAY, now: '00:00', providers }).free
  const tk = freeD1.find(x => !busy.includes(x))
  const known = buildWalkIn(s, { ...base, time: tk, doctorId: 'd1', patientId: 'P-1003' })
  assert(known.ok && known.record.patientId === 'P-1003' && !known.record.unregistered, 'known MedMind patient keeps their id: ' + known.error)
  const clash = freeD1.find(x => busy.includes(x))
  if (clash) assertEqual(buildWalkIn(s, { ...base, time: clash, doctorId: 'd1', patientId: 'P-1003' }).error, 'patient-conflict', 'patient already booked at that time')
})

await test('2B.2 · front-desk queue: pending requests on any date, scoped to the provider, searchable by reference', () => {
  const far = b2Appt({ id: 'APT-FAR', date: shiftISO(TODAY, 12), status: 'Pending' })
  const near = b2Appt({ id: 'APT-NEAR', date: shiftISO(TODAY, 2), status: 'Pending' })
  const elsewhere = b2Appt({ id: 'APT-PR2', providerId: 'pr2', doctorId: 'd3', status: 'Pending' })
  const past = b2Appt({ id: 'APT-OLD', date: shiftISO(TODAY, -2), status: 'Pending' })
  const list = [...seedAppointments, far, near, elsewhere, past]
  const q = deskQueue(list, 'pr1', { view: 'pending', today: TODAY })
  assert(q.some(a => a.id === 'APT-FAR') && q.some(a => a.id === 'APT-NEAR'), 'pending on different dates are listed together')
  assert(!q.some(a => a.id === 'APT-PR2'), 'another provider’s request is not listed')
  assert(!q.some(a => a.id === 'APT-OLD'), 'past requests are hidden unless asked')
  assert(deskQueue(list, 'pr1', { view: 'pending', today: TODAY, includePast: true }).some(a => a.id === 'APT-OLD'), 'past on request')
  assert(q.every((a, i) => i === 0 || (q[i - 1].date + q[i - 1].time) <= (a.date + a.time)), 'soonest first')
  assertEqual(deskQueue(list, 'pr1', { view: 'all', today: TODAY, q: 'apt-far' }).map(a => a.id).join(), 'APT-FAR', 'search by reference')
  assert(deskQueue(list, 'pr1', { view: 'all', today: TODAY }).every(a => a.providerId === 'pr1'), 'all views scoped')
})

await test('2B.2 · front desk sees administrative fields only (no visit notes or clinical data)', () => {
  const v = adminView({ ...b2Appt(), symptoms: 'chest pain', notes: 'x', diagnosis: 'y' })
  assert(!('symptoms' in v) && !('notes' in v) && !('diagnosis' in v), 'clinical fields stripped')
  assert(v.id && v.patientId && v.status && v.date, 'administrative fields kept')
  const desk = read('pages', 'receptionist', 'ReceptionPages.jsx') + read('pages', 'receptionist', 'DeskDialogs.jsx')
  assert(!/\.symptoms\b/.test(desk), 'front-desk screens never render visit notes')
  assert(!/PatientProfile/.test(desk), 'front-desk screens do not embed the clinical profile')
})

await test('2B.2 · doctor worklist: own provider only; pending apart and not visits; cancelled and lab requests excluded', () => {
  const day = deskDay
  const list = [
    b2Appt({ id: 'W1', status: 'Checked In', time: '11:00' }),
    b2Appt({ id: 'W2', status: 'Confirmed', time: '09:00' }),
    b2Appt({ id: 'W3', status: 'Pending', time: '12:00' }),
    b2Appt({ id: 'W4', status: 'Cancelled', time: '13:00' }),
    b2Appt({ id: 'W5', status: 'Completed', time: '08:00' }),
    b2Appt({ id: 'W6', status: 'Confirmed', doctorId: 'd2' }),
    b2Appt({ id: 'W7', status: 'Confirmed', providerId: 'pr2' }),
    b2Appt({ id: 'W8', status: 'Confirmed', kind: 'lab', doctorId: null })
  ]
  const w = doctorDay(list, { staffId: 'd1', orgId: 'pr1', day })
  assertEqual(w.checkedIn.map(a => a.id).join(), 'W1', 'checked in')
  assertEqual(w.confirmed.map(a => a.id).join(), 'W2', 'confirmed (other doctor, other provider and lab excluded)')
  assertEqual(w.pending.map(a => a.id).join(), 'W3', 'pending listed apart')
  assert(!w.visits.some(a => ['W3', 'W4'].includes(a.id)), 'pending and cancelled are not visits')
  assertEqual(w.completed.map(a => a.id).join(), 'W5', 'completed')
})

await test('2B.2 · chart context and notes keep the patient and encounter: mismatches and pending requests are refused', () => {
  const list = [
    b2Appt({ id: 'C1', encounter: '#ENC-C1', status: 'Checked In' }),
    b2Appt({ id: 'C2', encounter: '#ENC-C2', status: 'Confirmed' }),
    b2Appt({ id: 'C3', encounter: '#ENC-C3', status: 'Pending' }),
    b2Appt({ id: 'C4', encounter: '#ENC-C4', status: 'Completed', patientId: 'P-1003' }),
    b2Appt({ id: 'C5', encounter: '#ENC-C5', status: 'Checked In', doctorId: 'd2' })
  ]
  const ctx = { staffId: 'd1', orgId: 'pr1', patientId: 'P-1002' }
  assert(chartContext(list, { ...ctx, apptId: 'C1' }).ok, 'own checked-in visit')
  assertEqual(chartContext(list, { ...ctx, apptId: 'C3' }).error, 'not-a-visit', 'pending request')
  assertEqual(chartContext(list, { ...ctx, apptId: 'C4' }).error, 'patient-mismatch', 'other patient’s appointment')
  assertEqual(chartContext(list, { ...ctx, apptId: 'C5' }).error, 'not-your-appointment', 'other doctor’s appointment')
  assertEqual(chartContext(list, { ...ctx, apptId: 'nope' }).error, 'not-found', 'unknown id')
  assertEqual(doctorVisitsWith(list, ctx).map(a => a.id).sort().join(), 'C1,C2', 'care relationship = visits only')
  assertEqual(noteEncounters(list, ctx).map(a => a.encounter).join(), '#ENC-C1', 'notes only on visits that took place')
  assert(!noteEncounterOk(list, ctx, '#ENC-C2') && !noteEncounterOk(list, ctx, '#ENC-C4') && !noteEncounterOk(list, ctx, '#ENC-C5'), 'mismatched encounters refused')
  assert(VISIT_STATUSES.includes('Confirmed') && !VISIT_STATUSES.includes('Pending'), 'visit statuses')
})

await test('2B.2 · screens use the checked operations (no raw status writes from the desk, doctor or video room)', () => {
  const desk = read('pages', 'receptionist', 'ReceptionPages.jsx') + read('pages', 'receptionist', 'DeskDialogs.jsx')
  assert(!/setStatus\(/.test(desk) && !/rescheduleAppointment\(/.test(desk) && !/s\.book\(/.test(desk), 'desk uses lifecycle operations')
  assert(/staffTransition\(/.test(desk) && /staffCancel\(/.test(desk) && /staffReschedule\(/.test(desk) && /registerWalkIn\(/.test(desk), 'desk operations present')
  assert(/deskQueue\(/.test(desk) && /data-testid="desk-pending"/.test(desk), 'request queue and pending notice')
  const room = read('pages', 'teleconsult', 'TeleconsultPages.jsx')
  assert(/staffTransition\(appt\.id, 'Completed'\)/.test(room) && !/setStatus\([^)]*'Completed'/.test(room), 'ending a video visit goes through the lifecycle rules')
  assert(/room-closed/.test(room), 'video room refuses pending, ended or someone else’s visit')
  const doc = read('pages', 'doctor', 'DoctorPages.jsx')
  assert(/doctorDay\(/.test(doc) && /doctorVisitsWith\(/.test(doc) && /chartContext\(/.test(doc) && /noteEncounterOk\(/.test(doc), 'doctor pages use the scoped helpers')
  assert(!/encounter: visit\.encounter[^}]*\}\)\s*$/m.test(doc.split('useState(emptyNote)')[0]), 'note form is not pre-filled on load')
  const ctx = read('context', 'DemoContext.jsx')
  assert(/noteEncounterOk\(/.test(ctx), 'saveNote checks the encounter')
  const resolveFn = ctx.slice(ctx.indexOf('resolveEscalation'), ctx.indexOf('resolveEscalation') + 900)
  assert(!/appointments/.test(resolveFn), 'resolving an escalation does not touch appointments')
  const sched = read('pages', 'doctor', 'SchedulePage.jsx')
  assert(!/byId\(patients,\s*r\.ap\.patientId\)\.name/.test(sched), 'schedule never crashes on a walk-in without a record')
})

await test('2B.2 · navigation: request queue reachable from the front-desk nav; six portals unchanged', () => {
  assert(NAV.reception.items.some(i => i[1] === '/reception/requests'), 'requests nav item')
  assert(NAV.reception.items.filter(i => i[4]).length <= 4, 'bottom tab bar holds at most 4 items')
  assertEqual(Object.keys(NAV).sort().join(), 'admin,doctor,lab,patient,provider,reception', 'six portals')
  assert(/path="requests"/.test(read('App.jsx')), 'route registered')
})

// ---------------------------------------------------------------------------
// Phase 2B Final · WP A — laboratory workflow (mock rules, shared demo state)
// ---------------------------------------------------------------------------
const LAB_STAFF = { role: 'lab', orgId: 'pr4', staffId: 'stf-lab-01', name: 'Lab Staff 02 (Ahmed Rashed)', reviewer: false }
const LAB_REVIEWER = { role: 'lab', orgId: 'pr4', staffId: 'stf-lab-02', name: 'Dr. Nadia Samir (Lab Director)', reviewer: true }
const OTHER_LAB_REVIEWER = { role: 'lab', orgId: 'pr19', staffId: 'stf-x', name: 'Other lab reviewer', reviewer: true }
const LAB_DESK = { role: 'reception', orgId: 'pr4', staffId: 'stf-rec-04', name: 'Lab Front Desk (Mai Adel)', labDesk: true }
const CLINIC_DESK = { role: 'reception', orgId: 'pr1', staffId: 'stf-rec-01', name: 'Reception 01' }
const labState = () => ({ appointments: seedAppointments.map(a => ({ ...a })), reports: seedReports.map(r => ({ ...r })), availability: seedAvailability, blocked: [] })
const seedAppt = id => ({ ...seedAppointments.find(a => a.id === id) })
const seedRep = id => ({ ...seedReports.find(r => r.id === id) })
const CBC_ROWS = [{ test: 'Hemoglobin', value: '13.1', unit: 'g/dL', range: '13.0 - 17.5', flag: '' }, { test: 'Platelets', value: '<5', unit: 'x10^3/uL', range: '150 - 450', flag: 'L' }]

await test('2B-F · lab demo accounts: extra staff sign-ins at the lab, kept out of the six-portal list', () => {
  assertEqual(DEMO_ACCOUNTS.length, 6, 'six portal accounts unchanged')
  // WP A: lab front desk + lab reviewer; WP C: the lab's provider admin (assigns the reviewer add-on).
  assertEqual(STAFF_DEMO_ACCOUNTS.map(a => a.email).join(), 'labdesk@demo.med,labreview@demo.med,labadmin@demo.med', 'three extra staff accounts')
  assert(STAFF_DEMO_ACCOUNTS.every(a => a.orgId === 'pr4' && ['reception', 'lab', 'provider'].includes(a.roleKey)), 'all three at the lab')
  assertEqual(findDemoAccount('LABREVIEW@demo.med')?.staffId, 'stf-lab-02', 'case-insensitive lookup')
  assertEqual(ALL_DEMO_ACCOUNTS.length, 9, 'all sign-ins')
  STAFF_DEMO_ACCOUNTS.forEach(a => assert(seedUserList.some(u => u.email === a.email && u.orgId === a.orgId && u.status === 'Active'), `${a.email} missing from the user directory`))
  const rev = seedUserList.find(u => u.email === 'labreview@demo.med')
  assert(rev && rev.addOns.includes('diagnostic_reviewer'), 'reviewer add-on in the user directory')
  assert(!seedUserList.find(u => u.email === 'lab2@demo.med').addOns, 'lab2 holds no reviewer add-on')
})

await test('2B-F · a patient lab booking reaches only its own lab (no doctor assigned)', () => {
  const s = labState()
  const prov = byId(providers, 'pr4')
  const date = shiftISO(TODAY, 3)
  const time = labOffered(prov, date)[4]
  const res = buildRequest(s, { kind: 'lab', patientId: 'P-1002', providerId: 'pr4', branch: prov.branches[0].name, serviceName: labTestsOf(prov)[0], date, time }, { today: TODAY, now: '00:00', providers })
  assert(res.ok, 'lab request built: ' + res.error)
  assertEqual(res.record.doctorId, null, 'no doctor')
  assertEqual(res.record.kind, 'lab', 'kind lab')
  assert(isLabAppointment(res.record), 'recognised as a lab booking')
  const list = [...s.appointments, res.record]
  assert(deskQueue(list, 'pr4', { view: 'pending', today: TODAY }).some(a => a.id === res.record.id), 'in the lab desk queue')
  assert(!deskQueue(list, 'pr19', { view: 'pending', today: TODAY }).some(a => a.id === res.record.id), 'not in another lab queue')
  assert(!deskQueue(list, 'pr1', { view: 'pending', today: TODAY }).some(a => a.id === res.record.id), 'not in a clinic queue')
  assert(labBookings(list, 'pr4', { view: 'pending', today: TODAY }).some(a => a.id === res.record.id), 'visible to lab staff as a request')
  assert(!doctorDay(list, { staffId: 'd1', orgId: 'pr1', day: date }).visits.some(a => a.id === res.record.id), 'never on a doctor worklist')
})

await test('2B-F · lab bookings: the lab front desk confirms and checks in; lab staff and clinic desks cannot', () => {
  const pending = seedAppt('APT-20483')
  assert(checkTransition(pending, 'Confirmed', LAB_DESK, { today: TODAY }).ok, 'lab desk confirms')
  assertEqual(checkTransition(pending, 'Confirmed', LAB_STAFF, { today: TODAY }).error, 'role-not-allowed', 'lab staff cannot confirm (doc 03 §3.3)')
  assertEqual(checkTransition(pending, 'Confirmed', CLINIC_DESK, { today: TODAY }).error, 'other-provider', 'clinic desk cannot confirm')
  const expected = seedAppt('APT-20482')
  assert(checkTransition(expected, 'Checked In', LAB_DESK, { today: TODAY }).ok, 'lab desk checks in today')
  assertEqual(checkTransition(expected, 'Checked In', { ...LAB_DESK, labDesk: false }, { today: TODAY }).error, 'lab-not-checked-in-here', 'only a laboratory desk checks in lab bookings')
  const moved = applyStaffReschedule(labState(), pending, { date: shiftISO(TODAY, 4), time: labOffered(byId(providers, 'pr4'), shiftISO(TODAY, 4))[3], reason: 'Patient asked', actor: LAB_DESK, today: TODAY, now: '00:00', providers })
  assert(moved.ok && moved.record.status === 'Pending' && moved.record.doctorId === null, 'lab desk reschedule validated, still no doctor')
})

await test('2B-F · specimen collection (L-05): arrival, barcode and type required; own lab staff only', () => {
  const s = labState()
  assertEqual(checkCollect(s.appointments, seedAppt('APT-20482'), LAB_STAFF, { barcode: 'NDL-0099', type: 'blood-edta' }).error, 'not-arrived', 'confirmed but not checked in')
  const arrived = seedAppt('APT-20480')
  assertEqual(checkCollect(s.appointments, arrived, LAB_STAFF, { barcode: '', type: 'blood-edta' }).error, 'barcode-required', 'barcode required')
  assertEqual(checkCollect(s.appointments, arrived, LAB_STAFF, { barcode: 'a b', type: 'blood-edta' }).error, 'barcode-format', 'barcode format')
  assertEqual(checkCollect(s.appointments, arrived, LAB_STAFF, { barcode: 'NDL-0099', type: '' }).error, 'type-required', 'type required')
  assertEqual(checkCollect(s.appointments, arrived, LAB_STAFF, { barcode: 'NDL-0007', type: 'blood-edta' }).error, 'barcode-in-use', 'barcode unique in the lab')
  assertEqual(checkCollect(s.appointments, arrived, OTHER_LAB_REVIEWER, { barcode: 'NDL-0099', type: 'blood-edta' }).error, 'other-provider', 'another lab')
  assertEqual(checkCollect(s.appointments, arrived, LAB_DESK, { barcode: 'NDL-0099', type: 'blood-edta' }).error, 'role-not-allowed', 'front desk does not collect')
  const ok = applyCollect(s.appointments, arrived, LAB_STAFF, { barcode: 'NDL-0099', type: 'blood-edta' })
  assert(ok.ok && ok.record.specimen.status === SPECIMEN.COLLECTED && ok.record.specimen.barcode === 'NDL-0099', 'collected')
  assertEqual(ok.record.status, 'Checked In', 'appointment status untouched by specimen collection')
  assertEqual(ok.record.specimen.history.at(-1).byId, 'stf-lab-01', 'specimen history keeps who collected')
  assertEqual(checkTransition(ok.record, 'Cancelled', LAB_DESK, { today: TODAY }).error, 'specimen-collected', 'a collected visit is not cancelled at the desk')
  assertEqual(applyStartProcessing(ok.record, LAB_STAFF).record.specimen.status, SPECIMEN.IN_PROGRESS, 'processing stage')
})

await test('2B-F · result entry (L-06): values validated, never generated; linked to patient, test, booking and encounter', () => {
  assertEqual(validateResults([]).errors[0].code, 'no-results', 'at least one row')
  assertEqual(validateResults([{ test: 'Hb', value: '' }]).errors[0].code, 'required', 'value required')
  assertEqual(validateResults([{ test: 'Hb', value: '4..2' }]).errors[0].code, 'number-format', 'numeric format')
  assertEqual(validateResults([{ test: 'Hb', value: '4.2', flag: 'X' }]).errors[0].code, 'flag-not-in-code-list', 'flag code list')
  assert(validateResults([{ test: 'PCR', value: 'Not detected' }]).ok, 'text results allowed')
  assertEqual(formErrors([{ test: '' }, { test: 'Hb', value: '' }], validateResults([{ test: '' }, { test: 'Hb', value: '' }]).errors)[0].row, 1, 'errors map back to the form row')
  const s = labState()
  assertEqual(buildResultDraft(s, seedAppt('APT-20480'), LAB_STAFF, { results: CBC_ROWS }).error, 'not-collected', 'specimen first')
  const appt = seedAppt('APT-20481')
  const d = buildResultDraft(s, appt, LAB_STAFF, { results: CBC_ROWS })
  assert(d.ok, 'draft built')
  const r = d.record
  assertEqual([r.patientId, r.providerId, r.appointmentId, r.encounter, r.name, r.specimenBarcode].join('|'), ['P-1001', 'pr4', 'APT-20481', '#ENC-1031', 'Biochemistry & Renal Panels', 'NDL-0007'].join('|'), 'links kept')
  assertEqual(r.status, LAB_REPORT.DRAFT, 'starts as a draft')
  assert(!('doctorId' in r), 'no doctor on a lab result')
  assertEqual(r.results[1].value, '<5', 'value kept exactly as entered')
  assertEqual(r.results[1].flag, 'L', 'flag kept as issued')
  assertEqual(r.lab.authorId, 'stf-lab-01', 'author recorded')
  assertEqual(buildResultDraft({ ...s, reports: [...s.reports, r] }, appt, LAB_STAFF, { results: CBC_ROWS }).error, 'report-exists', 'one result per booking')
  assertEqual(buildResultDraft(s, appt, OTHER_LAB_REVIEWER, { results: CBC_ROWS }).error, 'other-provider', 'another lab cannot enter results')
})

await test('2B-F · four-eyes review and release (L-07): Reviewed is not Released; the author never reviews or releases', () => {
  const s = labState()
  const draft = buildResultDraft(s, seedAppt('APT-20481'), LAB_STAFF, { results: CBC_ROWS }).record
  assertEqual(applyRelease(draft, LAB_REVIEWER).error, 'not-reviewed', 'a draft cannot be released')
  const sub = applySubmit(draft, LAB_STAFF).record
  assertEqual(sub.status, LAB_REPORT.UNDER_REVIEW, 'submitted')
  assertEqual(JSON.stringify(sub.results), JSON.stringify(draft.results), 'values unchanged on submit')
  assertEqual(applyDraftUpdate(sub, LAB_STAFF, { results: CBC_ROWS }).error, 'not-a-draft', 'locked while under review')
  assertEqual(applyReview(sub, LAB_STAFF, { decision: 'approve' }).error, 'reviewer-role-required', 'plain lab staff cannot review')
  assertEqual(applyReview(sub, { ...LAB_REVIEWER, staffId: 'stf-lab-01' }, { decision: 'approve' }).error, 'self-review-not-allowed', 'author holding the add-on still cannot review own work')
  assertEqual(applyReview(sub, OTHER_LAB_REVIEWER, { decision: 'approve' }).error, 'other-provider', 'reviewer of another lab')
  assertEqual(applyRelease(sub, LAB_REVIEWER).error, 'review-first', 'release needs a review first')
  const rejected = applyReview(sub, LAB_REVIEWER, { decision: 'reject', reason: 'no' })
  assertEqual(rejected.error, 'reason-required', 'rejection reason ≥ 3 characters')
  const back = applyReview(sub, LAB_REVIEWER, { decision: 'reject', reason: 'Platelet value needs re-check' }).record
  assert(back.status === LAB_REPORT.DRAFT && back.returned.reason.startsWith('Platelet'), 'returned to draft with the reason')
  const reviewed = applyReview(sub, LAB_REVIEWER, { decision: 'approve' }).record
  assertEqual(reviewed.status, LAB_REPORT.REVIEWED, 'approve records the review')
  assert(!patientCanSee(reviewed, 'P-1001'), 'reviewed result still hidden from the patient')
  assertEqual(applyRelease(reviewed, { ...LAB_REVIEWER, staffId: 'stf-lab-01' }).error, 'self-review-not-allowed', 'author cannot release')
  const released = applyRelease(reviewed, LAB_REVIEWER).record
  assertEqual(released.status, LAB_REPORT.RELEASED, 'released')
  assert(patientCanSee(released, 'P-1001') && !patientCanSee(released, 'P-1002'), 'visible to its patient only')
  assertEqual(released.history.map(h => h.status).join('>'), 'Draft>Under Review>Reviewed>Released', 'full transition history')
  assertEqual(reportActions(seedRep('LR-102'), LAB_REVIEWER).length, 0, 'reviewer gets no actions on her own submitted result')
  assertEqual(reportActions(seedRep('LR-101'), LAB_REVIEWER).join(), 'approve,reject', 'reviewer actions on a colleague’s result')
  assertEqual(reportActions(seedRep('LR-101'), LAB_STAFF).length, 0, 'author has no review actions')
})

await test('2B-F · lab dashboard figures are counted from shared state and scoped to one lab', () => {
  const s = labState()
  const d = labDashboard(s, 'pr4', TODAY)
  assertEqual(JSON.stringify(d), JSON.stringify({ pendingRequests: 1, confirmed: 1, expectedToday: 1, awaitingCollection: 1, inProgress: 1, awaitingReview: 2, reviewedNotReleased: 0, released: 2, uploadsToReview: 1 }), 'pr4 figures')
  const o = labDashboard(s, 'pr19', TODAY)
  assertEqual(o.awaitingReview + o.released + o.awaitingCollection + o.uploadsToReview, 0, 'another lab sees none of them')
  assertEqual(o.confirmed, 1, 'its own booking only')
  assert(labReports(s.reports, 'pr4').every(r => r.providerId === 'pr4' && r.source === 'provider'), 'report scoping')
})

await test('2B-F · patient uploads addressed to a lab: inspected, never released or verified', () => {
  const up = seedRep('R-5')
  assertEqual(applyUploadReview(up, LAB_STAFF, { to: 'Released' }).error, 'invalid-transition', 'never released')
  assertEqual(applyUploadReview(up, OTHER_LAB_REVIEWER, { to: 'Pending Review' }).error, 'other-provider', 'other lab')
  const started = applyUploadReview(up, LAB_STAFF, { to: 'Pending Review' }).record
  const seen = applyUploadReview(started, LAB_STAFF, { to: 'Reviewed', note: 'Readable scan' }).record
  assert(seen.status === 'Reviewed' && seen.source === 'patient', 'keeps provenance')
  assertEqual(applyUploadReview(seedRep('R-4'), LAB_STAFF, { to: 'Pending Review' }).error, 'other-provider', 'an upload not addressed to this lab is out of reach')
})

// ---------------------------------------------------------------------------
// Phase 2B Final · WP B — one record-visibility rule (Reviewed ≠ Released, provenance, care relationship)
// ---------------------------------------------------------------------------
const PATIENT_ACTOR = id => ({ role: 'patient', patientId: id, name: 'Patient ' + id })
const PROV_ADMIN = { role: 'provider', orgId: 'pr4', staffId: 'stf-adm-x', name: 'Lab provider admin' }
const OTHER_DOC = { role: 'doctor', orgId: 'pr2', staffId: 'd-none', name: 'Doctor without visits' }

await test('2B-F · Reviewed ≠ Released: a lab result reaches the patient only after a reviewer releases it', () => {
  const s = labState()
  const a = { ...seedAppt('APT-20481') } // P-1001, in progress at pr4
  let r = buildResultDraft(s, a, LAB_STAFF, { results: CBC_ROWS }).record
  const seen = rec => { const st = { ...s, reports: [...s.reports, rec] }; return { list: patientReports(st, 'P-1001').some(x => x.id === rec.id), ai: releasedResults(st, 'P-1001').some(x => x.id === rec.id), direct: patientCanSee(rec, 'P-1001') } }
  const hidden = rec => { const v = seen(rec); return !v.list && !v.ai && !v.direct }
  assert(hidden(r), 'draft visible')
  r = applySubmit(r, LAB_STAFF).record
  assert(hidden(r), 'under review visible')
  r = applyReview(r, LAB_REVIEWER, { decision: 'approve' }).record
  assertEqual(r.status, LAB_REPORT.REVIEWED, 'reviewed')
  assert(hidden(r), 'Reviewed result visible to the patient before release')
  r = applyRelease(r, LAB_REVIEWER).record
  const v = seen(r)
  assert(v.list && v.ai && v.direct, 'released result not visible in list, assistant and direct link')
  assert(!patientCanSee(r, 'P-1002'), 'released result visible to another patient')
  assert(!patientCanSee({ ...r, status: 'Reviewed' }, 'P-1001') && patientCanSee({ ...r, status: 'Amended' }, 'P-1001'), 'status mapping')
})

await test('2B-F · every patient screen reads the same rule (dashboard, reports, detail, record, assistant, teleconsult)', () => {
  const uses = (file, re) => assert(re.test(file), 'missing shared rule')
  const rec = read('pages', 'patient', 'RecordPages.jsx')
  uses(rec, /const mine = patientReports\(s, patientId\)/)
  uses(rec, /s\.reports\.find\(x => x\.id === id && patientCanSee\(x, patientId\)\)/)
  assert(!/r\.status === 'Reviewed' \|\| r\.status === 'Approved'/.test(rec), 'old Reviewed/Approved filter still in Reports')
  uses(read('pages', 'patient', 'PatientPages.jsx'), /patientReports\(s, patientId\)/)
  uses(read('components', 'chat', 'AIChatInterface.jsx'), /reports: releasedResults\(s, patientId\)/)
  uses(read('components', 'patient', 'PatientProfile.jsx'), /visibleNotes\(s, patientId, viewer, s\.actor\)/)
  uses(read('pages', 'teleconsult', 'TeleconsultPages.jsx'), /patientCanSee\(r, a\.patientId\)/)
  uses(read('utils', 'record.js'), /viewer === 'patient'\s*\? patientReports\(s, pid\)/)
})

await test('2B-F · direct links: unreleased drafts and other patients’ reports are rejected', () => {
  const s = labState()
  const draft = seedRep('REP-AI-802')
  assert(!patientCanSee(draft, 'P-1002'), 'unapproved AI draft reachable by its patient')
  assert(!patientCanSee(seedRep('LR-101'), 'P-1003'), 'result under review reachable by its patient')
  assert(!patientCanSee(seedRep('R-1'), 'P-1003'), 'another patient’s released result reachable')
  assert(patientCanSee(seedRep('R-1'), 'P-1002') && patientCanSee(seedRep('REP-AI-801'), 'P-1002'), 'own released records hidden')
  assertEqual(patientReports(s, 'P-1002').map(r => r.id).sort().join(), ['R-1', 'R-2', 'R-4', 'REP-AI-801'].sort().join(), 'Marwan sees exactly his released records and his upload')
})

await test('2B-F · patient uploads keep their provenance and reach only the addressed provider and treating doctors', () => {
  const s = labState()
  const me = PATIENT_ACTOR('P-1002')
  const ok = { title: 'Old CBC', category: 'Laboratory Test', date: '2026-11-01', fileType: 'application/pdf', fileSize: 2048 }
  assert(validateUpload(s, ok, me, { today: TODAY }).ok, 'valid upload refused')
  const err = (u, actor = me) => validateUpload(s, { ...ok, ...u }, actor, { today: TODAY }).error
  assertEqual(err({}, LAB_STAFF), 'role-not-allowed', 'only patients upload')
  assertEqual(err({ title: '  ' }), 'title-required', 'title')
  assertEqual(err({ date: '2099-01-01' }), 'date-in-future', 'future date')
  assertEqual(err({ fileType: 'text/html' }), 'file-type', 'type')
  assertEqual(err({ fileSize: UPLOAD_MAX_BYTES + 1 }), 'file-size', 'size')
  assertEqual(err({ patientId: 'P-1003' }), 'not-your-report', 'someone else’s record')
  const otherEnc = seedAppointments.find(a => a.patientId !== 'P-1002' && a.encounter).encounter
  assertEqual(err({ encounter: otherEnc }), 'encounter-not-yours', 'linked to another patient’s visit')
  const up = seedRep('R-5') // P-1003, addressed to pr4
  assertEqual(originOf(up), ORIGIN.UPLOAD, 'origin')
  assert(patientCanSee(up, 'P-1003') && patientCanSee({ ...up, status: 'Reviewed' }, 'P-1003'), 'owner always sees own upload')
  assertEqual(staffAccess(s, LAB_STAFF, up), 'content', 'addressed lab')
  assertEqual(staffAccess(s, OTHER_LAB_REVIEWER, up), null, 'another lab')
  assertEqual(staffAccess(s, PROV_ADMIN, up), 'metadata', 'provider admin: metadata only')
  assertEqual(staffAccess(s, OTHER_DOC, up), null, 'doctor without care relationship')
  assertEqual(staffAccess(s, CLINIC_DESK, up), null, 'front desk')
  assert(!releasedResults({ reports: [{ ...up, status: 'Reviewed' }] }, 'P-1003').length, 'an inspected upload is never quoted as a result')
  const ctx = read('context', 'DemoContext.jsx')
  assert(/validateUpload\(s, r, actor, \{ today: TODAY \}\)/.test(ctx) && /patientId: actor\.patientId/.test(ctx), 'state operation does not re-check the upload or trusts the form’s patient id')
  // Final phase: the modal was reformatted and localised; same check, tolerant of whitespace (documented in FINAL_TEST_REPORT).
  assert(/if\s*\(!id\)\s*\{\s*setFail/.test(read('components', 'patient', 'UploadReportModal.jsx')), 'refused upload reported as success')
})

await test('2B-F · doctors read records only with a care relationship; never unreleased results', () => {
  const s = labState()
  assert(canOpenChart(s, DOC, 'P-1002'), 'treating doctor cannot open the chart')
  assertEqual(staffAccess(s, DOC, seedRep('R-1')), 'content', 'released result of own patient')
  assertEqual(staffAccess(s, DOC, seedRep('R-4')), 'content', 'own patient’s upload')
  assertEqual(staffAccess(s, OTHER_DOC, seedRep('R-1')), null, 'no visit, no access')
  const pendingOnly = { ...s, appointments: s.appointments.filter(a => !(a.patientId === 'P-1003' && a.doctorId === 'd1')).concat([{ ...seedAppointments.find(a => a.doctorId === 'd1'), id: 'APT-X', patientId: 'P-1003', status: 'Pending' }]) }
  assert(!canOpenChart(pendingOnly, DOC, 'P-1003'), 'a pending request opens the chart')
  const withCare = { ...s, appointments: [...s.appointments, { ...seedAppointments.find(a => a.doctorId === 'd1'), id: 'APT-Y', patientId: 'P-1003', status: 'Completed' }] }
  assertEqual(staffAccess(withCare, DOC, seedRep('LR-101')), null, 'result under review visible to a treating doctor')
  assertEqual(staffAccess(s, LAB_STAFF, seedRep('REP-AI-801')), null, 'lab staff read AI documentation')
  assertEqual(staffAccess(s, PROV_ADMIN, seedRep('LR-101')), 'metadata', 'provider admin gets metadata, never content')
  assert(staffReports(s, PROV_ADMIN).every(r => r.providerId === 'pr4'), 'provider admin sees other providers’ reports')
  const sr = read('pages', 'doctor', 'StaffReport.jsx')
  assert(/staffAccess\(s,s\.actor,found\)/.test(sr) && /const content=access==='content'/.test(sr) && /Metadata only/.test(sr), 'staff report page does not separate content from metadata')
})

await test('2B-F · clinical drafts stay apart from finalised records; release is a separate, own-doctor step', () => {
  const s = labState()
  const colleague = { role: 'doctor', orgId: 'pr1', staffId: 'd2', name: 'Colleague' }
  const draft = seedRep('REP-AI-802')
  assertEqual(staffAccess(s, DOC, draft), 'content', 'author sees own draft')
  assertEqual(staffAccess({ ...s, appointments: [...s.appointments, { ...seedAppointments.find(a => a.doctorId === 'd1'), id: 'APT-Z', doctorId: 'd2', status: 'Completed' }] }, colleague, draft), null, 'colleague reads an unsigned draft')
  assertEqual(applyAIRelease(draft, DOC).error, 'approve-first', 'release before approval')
  const approved = { ...draft, status: 'Approved' }
  assertEqual(applyAIRelease(approved, colleague).error, 'not-your-report', 'another doctor releases it')
  const rel = applyAIRelease(approved, DOC)
  assert(rel.ok && rel.record.release.status === 'released' && rel.record.history.at(-1).status === 'Released', 'release not recorded')
  assertEqual(applyAIRelease(rel.record, DOC).error, 'already', 'released twice')
  const note = { id: 'N-1', patientId: 'P-1002', doctorId: 'd1', release: { status: 'not_released' } }
  assert(!patientNotes({ notes: [note] }, 'P-1002').length, 'unreleased note visible to the patient')
  assertEqual(applyNoteRelease(note, colleague).error, 'not-your-note', 'colleague releases the note')
  const nr = applyNoteRelease(note, DOC).record
  assert(patientNotes({ notes: [nr] }, 'P-1002').length === 1 && !patientNotes({ notes: [nr] }, 'P-1003').length, 'released note scoping')
  const ctx = read('context', 'DemoContext.jsx')
  assert(/released-note-locked/.test(ctx) && /releaseAIDraft: reportId => mutate\(/.test(ctx) && /releaseNote: id => mutate\(/.test(ctx), 'release operations not checked in state')
  assert(/data-testid="ai-release"/.test(read('pages', 'doctor', 'DoctorAIReports.jsx')) && /data-testid="note-release-confirm"/.test(read('pages', 'doctor', 'DoctorPages.jsx')), 'release actions missing in the doctor portal')
})

// ---------------------------------------------------------------------------
// Phase 2B Final · WP C / D / E — provider administration, platform administration, permissions
// ---------------------------------------------------------------------------

const adminState = (extra = {}) => ({
  users: seedUserList.map(u => ({ ...u })), appointments: seedAppointments.map(a => ({ ...a })), reports: seedReports.map(r => ({ ...r })),
  customOrgs: [], orgEdits: {}, doctorEdits: {}, availability: seedAvailability, blocked: [], ...extra
})
const LAB_ADMIN = { role: 'provider', orgId: 'pr4', email: 'labadmin@demo.med', name: 'Lab Admin (Hesham Wahba)' }
const CLINIC_ADMIN = { role: 'provider', orgId: 'pr1', email: 'padmin@demo.med', name: 'Provider Admin (Karim Fouad)' }
const PLATFORM = { role: 'admin', email: 'admin@demo.med', name: 'Platform Admin (System Supervisor)' }
const userBy = (s, email) => s.users.find(u => u.email === email)
const orgOf = (s, id) => mergeOrgs(providers, s).find(o => o.id === id)

await test('2B-F · provider admin invitations: own organisation, invitable roles only, no escalation, preview only', () => {
  const s = adminState()
  const lab = orgOf(s, 'pr4')
  const clinic = orgOf(s, 'pr1')
  assertEqual(invitableRoles(lab).join(), 'Receptionist,Laboratory Staff', 'lab invitable roles')
  assertEqual(invitableRoles(clinic).join(), 'Receptionist,Doctor', 'clinic invitable roles')
  const ok = { name: 'Rana Said', email: 'rana@lab.example', role: 'Laboratory Staff' }
  assertEqual(validateInvite(s, LAB_ADMIN, lab, { ...ok, role: 'Provider Admin' }).error, 'role-escalation', 'provider admin invited')
  assertEqual(validateInvite(s, LAB_ADMIN, lab, { ...ok, role: 'Platform Admin' }).error, 'role-escalation', 'platform admin invited')
  assertEqual(validateInvite(s, LAB_ADMIN, lab, { ...ok, role: 'Doctor' }).error, 'role-not-allowed-here', 'doctor invited at a lab')
  assertEqual(validateInvite(s, LAB_ADMIN, lab, { ...ok, email: 'LAB2@demo.med' }).error, 'email-in-use', 'existing e-mail')
  assertEqual(validateInvite(s, LAB_ADMIN, lab, { ...ok, email: 'rana@' }).error, 'email-invalid', 'invalid e-mail')
  assertEqual(validateInvite(s, LAB_ADMIN, lab, { ...ok, name: 'R' }).error, 'name-required', 'short name')
  assertEqual(validateInvite(s, CLINIC_ADMIN, lab, ok).error, 'not-authorised', 'another provider invites into the lab')
  assertEqual(validateInvite(s, { ...LAB_ADMIN, role: 'reception' }, lab, ok).error, 'not-authorised', 'receptionist invites')
  assertEqual(validateInvite(s, { ...LAB_ADMIN, role: 'admin' }, lab, ok).error, 'not-authorised', 'platform admin uses the provider invite')
  assertEqual(validateInvite(s, LAB_ADMIN, { ...lab, status: 'Suspended' }, ok).error, 'provider-suspended', 'suspended provider invites')
  const inv = buildInvite(s, LAB_ADMIN, lab, ok, { at: '2026-12-25T10:00:00Z' })
  assert(inv.ok && inv.record.status === 'Invited' && inv.record.orgId === 'pr4' && inv.record.role === 'Laboratory Staff', 'invite record')
  assert(!s.users.some(u => u.id === inv.record.id), 'invite id reused')
  assert(/No e-mail is sent/.test(invitationPreview(lab, ok).body), 'preview does not say that no e-mail is sent')
  const pol = read('services', 'adminPolicy.js')
  assert(!/fetch\(|mailto:|XMLHttpRequest/.test(pol), 'admin policy performs network or e-mail calls')
  assert(/Staff invitation prepared \(demo — no e-mail sent\)/.test(read('context', 'DemoContext.jsx')), 'invite audit label')
})

await test('2B-F · account status: reasons required, own organisation only, never own account or the last platform admin', () => {
  const s = adminState()
  const lab2 = userBy(s, 'lab2@demo.med')
  assertEqual(checkStatusChange(s, LAB_ADMIN, lab2, 'Suspended', '').error, 'reason-required', 'suspend without reason')
  const sus = applyStatusChange(s, LAB_ADMIN, lab2, 'Suspended', 'Left the laboratory', { at: 'T' })
  assert(sus.ok && sus.record.status === 'Suspended' && sus.record.suspendReason === 'Left the laboratory' && sus.record.history.at(-1).by === LAB_ADMIN.name, 'suspend record')
  assertEqual(checkStatusChange(s, LAB_ADMIN, userBy(s, 'rec1@demo.med'), 'Suspended', 'reason').error, 'other-provider', 'other provider staff')
  assertEqual(checkStatusChange(s, LAB_ADMIN, userBy(s, 'marwan@demo.med'), 'Suspended', 'reason').error, 'other-provider', 'patient account by provider')
  assertEqual(checkStatusChange(s, CLINIC_ADMIN, userBy(s, 'admin@demo.med'), 'Suspended', 'reason').error, 'other-provider', 'platform admin by provider')
  assertEqual(checkStatusChange(s, LAB_ADMIN, userBy(s, 'labadmin@demo.med'), 'Suspended', 'reason').error, 'cannot-change-own-account', 'own account')
  assertEqual(checkStatusChange(s, PLATFORM, userBy(s, 'admin@demo.med'), 'Suspended', 'reason').error, 'cannot-change-own-account', 'admin own account')
  assertEqual(checkStatusChange(s, { ...PLATFORM, email: 'second@admin.example' }, userBy(s, 'admin@demo.med'), 'Suspended', 'reason').error, 'last-platform-admin', 'last platform admin')
  assertEqual(checkStatusChange(s, LAB_ADMIN, lab2, 'Revoked', 'reason').error, 'invalid-transition', 'active account revoked')
  assertEqual(checkStatusChange(s, { ...LAB_ADMIN, role: 'lab' }, lab2, 'Suspended', 'reason').error, 'not-authorised', 'lab staff suspends')
  const back = applyStatusChange({ ...s, users: s.users.map(u => (u.id === lab2.id ? sus.record : u)) }, LAB_ADMIN, sus.record, 'Active', '')
  assert(back.ok && back.record.status === 'Active', 'reactivation without reason')
  const invited = buildInvite(s, LAB_ADMIN, orgOf(s, 'pr4'), { name: 'New Person', email: 'new@lab.example', role: 'Receptionist' }).record
  assertEqual(checkStatusChange(s, LAB_ADMIN, invited, 'Revoked', '').error, 'reason-required', 'revoke without reason')
  assert(applyStatusChange(s, LAB_ADMIN, invited, 'Revoked', 'Sent by mistake').record.status === 'Revoked', 'revoke record')
  assertEqual(checkStatusChange(s, PLATFORM, userBy(s, 'rec1@demo.med'), 'Suspended', 'Security review').ok, true, 'platform admin suspends staff')
})

await test('2B-F · role changes: platform admin only, with a reason; never Platform Admin, patient or doctor accounts', () => {
  const s = adminState()
  const orgs = mergeOrgs(providers, s)
  const rec1 = userBy(s, 'rec1@demo.med')
  assertEqual(checkRoleChange(s, PLATFORM, rec1, 'Platform Admin', 'promote', orgs).error, 'platform-admin-allowlist', 'promotion to platform admin')
  assertEqual(checkRoleChange(s, { ...PLATFORM, email: 'other@admin.example' }, userBy(s, 'admin@demo.med'), 'Receptionist', 'x y z', orgs).error, 'platform-admin-allowlist', 'platform admin demoted')
  assertEqual(checkRoleChange(s, PLATFORM, userBy(s, 'admin@demo.med'), 'Receptionist', 'x y z', orgs).error, 'cannot-change-own-account', 'own role')
  assertEqual(checkRoleChange(s, PLATFORM, userBy(s, 'marwan@demo.med'), 'Receptionist', 'x y z', orgs).error, 'patient-account-fixed', 'patient to staff')
  assertEqual(checkRoleChange(s, PLATFORM, rec1, 'Patient', 'x y z', orgs).error, 'patient-account-fixed', 'staff to patient')
  assertEqual(checkRoleChange(s, PLATFORM, userBy(s, 'salma@demo.med'), 'Receptionist', 'x y z', orgs).error, 'doctor-profile-required', 'doctor demoted')
  assertEqual(checkRoleChange(s, PLATFORM, rec1, 'Doctor', 'x y z', orgs).error, 'doctor-profile-required', 'receptionist to doctor')
  assertEqual(checkRoleChange(s, PLATFORM, rec1, 'Laboratory Staff', 'x y z', orgs).error, 'role-not-allowed-here', 'lab staff at a clinic')
  assertEqual(checkRoleChange(s, PLATFORM, rec1, 'Receptionist', 'x y z', orgs).error, 'no-change', 'same role')
  assertEqual(checkRoleChange(s, PLATFORM, rec1, 'Provider Admin', '', orgs).error, 'reason-required', 'no reason')
  assertEqual(checkRoleChange(s, CLINIC_ADMIN, rec1, 'Provider Admin', 'x y z', orgs).error, 'not-authorised', 'provider admin changes roles')
  const ch = applyRoleChange(s, PLATFORM, rec1, 'Provider Admin', 'Clinic manager on leave', orgs, { at: 'T' })
  assert(ch.ok && ch.record.role === 'Provider Admin' && ch.record.history.at(-1).status === 'Role: Receptionist → Provider Admin', 'role change record')
  const rev = applyRoleChange(s, PLATFORM, userBy(s, 'labreview@demo.med'), 'Receptionist', 'Moves to the front desk', orgs)
  assert(rev.ok && !rev.record.addOns, 'reviewer add-on survives a role change')
  assertEqual(roleKeyOf('Provider Admin'), 'provider', 'role key mapping')
  const ctx = read('context', 'DemoContext.jsx')
  // Final phase: the sign-in role rule moved from DemoContext into services/session.js (applyAccountRole), which
  // sign-in calls; the same rule is also checked by behaviour in the FINAL · session section below.
  assert(/const key = acct \? roleKeyOf\(acct\.role\) : null/.test(read('services', 'session.js')) && /applyAccountRole\(found, s\.users/.test(ctx), 'sign-in does not use the account’s current role')
  assertEqual(applyAccountRole({ email: 'rec1@demo.med', roleKey: 'reception', role: 'Receptionist' }, [{ email: 'rec1@demo.med', role: 'Provider Admin' }]).roleKey, 'provider', 'sign-in takes the role the platform admin set')
  assert(/acctKey && acctKey !== id\.roleKey \? 'role-changed'/.test(ctx), 'a changed role does not pause the open session')
})

await test('2B-F · reviewer add-on: lab provider admin only, lab staff only; without it results cannot be approved', () => {
  const s = adminState()
  const orgs = mergeOrgs(providers, s)
  const labreview = userBy(s, 'labreview@demo.med')
  const off = applyAddOn(s, LAB_ADMIN, labreview, false, orgs)
  assert(off.ok && off.reviewersLeft === 0 && !off.record.addOns.includes('diagnostic_reviewer'), 'remove add-on')
  assertEqual(checkAddOn(s, LAB_ADMIN, labreview, true, orgs).error, 'no-change', 'add-on assigned twice')
  assertEqual(checkAddOn(s, CLINIC_ADMIN, labreview, false, orgs).error, 'not-authorised', 'other provider assigns add-on')
  assertEqual(checkAddOn(s, { ...LAB_ADMIN, role: 'admin' }, labreview, false, orgs).error, 'not-authorised', 'platform admin assigns add-on')
  assertEqual(checkAddOn(s, LAB_ADMIN, userBy(s, 'labdesk@demo.med'), true, orgs).error, 'add-on-not-applicable', 'add-on for a receptionist')
  assert(applyAddOn(s, LAB_ADMIN, userBy(s, 'lab2@demo.med'), true, orgs).ok, 'assign add-on to lab staff')
  const report = { id: 'LR-X', source: 'provider', providerId: 'pr4', status: LAB_REPORT.UNDER_REVIEW, lab: { authorId: 'stf-lab-01', submittedById: 'stf-lab-01' }, history: [] }
  const base = { role: 'lab', orgId: 'pr4', staffId: 'stf-lab-02', name: 'Reviewer' }
  assertEqual(applyReview(report, { ...base, reviewer: false }, { decision: 'approve' }).error, 'reviewer-role-required', 'approval without the add-on')
  assert(applyReview(report, { ...base, reviewer: true }, { decision: 'approve' }).ok, 'approval with the add-on')
  assert(/reviewer: id\.roleKey === 'lab' && !!acct && acct\.status === 'Active' && \(acct\.addOns \|\| \[\]\)\.includes\(REVIEWER_ADD_ON\)/.test(read('context', 'DemoContext.jsx')), 'reviewer flag not read from the current account')
})

await test('2B-F · branches, services and doctor status: validated, own organisation, never silently invalidating bookings', () => {
  const s = adminState()
  const clinic = orgOf(s, 'pr1')
  const first = clinic.branches[0]
  assertEqual(validateBranch(CLINIC_ADMIN, clinic, { name: first.name.toUpperCase() }).error, 'branch-exists', 'duplicate branch')
  assertEqual(validateBranch(CLINIC_ADMIN, clinic, { name: 'X' }).error, 'name-required', 'short branch name')
  assertEqual(validateBranch(CLINIC_ADMIN, clinic, { name: 'Maadi Branch', phone: 'call me' }).error, 'phone-invalid', 'phone validation')
  assertEqual(validateBranch(LAB_ADMIN, clinic, { name: 'Maadi Branch' }).error, 'not-authorised', 'other provider adds a branch')
  assertEqual(validateBranch(CLINIC_ADMIN, clinic, { name: 'Renamed' }, { editingId: first.id }).error, 'branch-rename-not-supported', 'rename orphaning bookings')
  assert(validateBranch(CLINIC_ADMIN, clinic, { name: 'Maadi Branch', address: '9 Road 9', phone: '+20 2 2358 0000' }).ok, 'valid branch')
  const used = clinic.branches.find(b => checkBranchStatus(s, CLINIC_ADMIN, clinic, b.id, 'Inactive', TODAY, doctors).error === 'branch-in-use')
  assert(used, 'no in-use branch found in the seed')
  const inUse = checkBranchStatus(s, CLINIC_ADMIN, clinic, used.id, 'Inactive', TODAY, doctors)
  assert(inUse.bookings + inUse.doctors > 0, 'in-use counts missing')
  const single = { ...clinic, branches: [first] }
  assertEqual(checkBranchStatus(s, CLINIC_ADMIN, single, first.id, 'Inactive', TODAY, doctors).error, 'last-branch', 'last branch deactivated')
  assertEqual(activeBranches({ branches: [{ id: 'a' }, { id: 'b', status: 'Inactive' }] }).length, 1, 'inactive branch listed')
  const d1 = doctors.find(d => d.id === 'd1')
  assertEqual(checkDoctorStatus(s, CLINIC_ADMIN, d1, 'Inactive', '').error, 'reason-required', 'deactivate without reason')
  const busy = checkDoctorStatus(s, CLINIC_ADMIN, d1, 'Inactive', 'On leave', TODAY)
  assert(busy.error === 'doctor-has-appointments' && busy.bookings > 0, 'doctor with bookings deactivated')
  assertEqual(checkDoctorStatus(s, LAB_ADMIN, d1, 'Inactive', 'On leave', TODAY).error, 'not-authorised', 'other provider deactivates a doctor')
  // Every pr1 doctor has upcoming bookings in the seed: once the desk cancels d3's, d3 can be deactivated.
  const d3 = doctors.find(d => d.id === 'd3')
  assertEqual(checkDoctorStatus(s, CLINIC_ADMIN, d3, 'Inactive', 'On leave', TODAY).error, 'doctor-has-appointments', 'd3 with a booking')
  const sCancelled = { ...s, appointments: s.appointments.map(a => (a.doctorId === 'd3' && a.date >= TODAY ? { ...a, status: 'Cancelled' } : a)) }
  assert(checkDoctorStatus(sCancelled, CLINIC_ADMIN, d3, 'Inactive', 'On leave', TODAY).ok, 'doctor without bookings cannot be deactivated')
  const free = d3
  const sOff = { ...sCancelled, doctorEdits: { [free.id]: { status: 'Inactive' } } }
  assert(isDoctorInactive(sOff, free.id) && offered(sOff, free.id, TODAY).length === 0, 'inactive doctor still offers slots')
  assert(/!isDoctorInactive\(s, d\.id\)/.test(read('pages', 'patient', 'FindCarePages.jsx')), 'discovery lists inactive doctors')
  // Lab test off the menu: new bookings refused, existing bookings kept.
  const lab = orgOf(s, 'pr4')
  const test0 = labTestsOf(lab)[0]
  const tog = checkServiceToggle(s, LAB_ADMIN, lab, test0, false, TODAY)
  assert(tog.ok && typeof tog.kept === 'number', 'service toggle')
  assertEqual(checkServiceToggle(s, CLINIC_ADMIN, lab, test0, false, TODAY).error, 'not-authorised', 'other provider toggles a service')
  const labOff = { ...lab, servicesOff: [test0] }
  assert(!labTestsOf(labOff).includes(test0), 'switched-off test still listed')
  const req = { kind: 'lab', patientId: 'P-1002', providerId: 'pr4', serviceName: test0, date: TODAY, time: '23:59' }
  assertEqual(validateRequest(s, req, { today: TODAY, providers: [labOff] }).error, 'test-unavailable', 'new booking for a switched-off test')
  const existing = s.appointments.find(a => a.kind === 'lab' && a.providerId === 'pr4')
  assert(existing, 'no seeded lab booking')
  assertEqual(validateRequest(s, { ...req, serviceName: existing.serviceName }, { today: TODAY, providers: [{ ...lab, servicesOff: [existing.serviceName] }], ignoreId: existing.id }).error === 'test-unavailable', false, 'reschedule of a booked test refused')
})

await test('2B-F · admin dashboard figures are counted from shared state', () => {
  const s = adminState()
  const lab = orgOf(s, 'pr4')
  const f0 = providerFigures(s, lab, TODAY, doctors)
  const s1 = { ...s, users: [...s.users, buildInvite(s, LAB_ADMIN, lab, { name: 'New Person', email: 'n@lab.example', role: 'Receptionist' }).record] }
  assertEqual(providerFigures(s1, lab, TODAY, doctors).staffInvited, f0.staffInvited + 1, 'invited count')
  assertEqual(f0.pendingRequests, s.appointments.filter(a => a.providerId === 'pr4' && a.status === 'Pending' && a.date >= TODAY).length, 'pending count')
  const orgs = mergeOrgs(providers, s)
  const p0 = platformFigures(s, orgs, doctors, patients)
  const s2 = { ...s, users: s.users.map(u => (u.email === 'rec1@demo.med' ? { ...u, status: 'Suspended' } : u)), orgEdits: { pr2: { status: 'Suspended' } } }
  const p1 = platformFigures(s2, mergeOrgs(providers, s2), doctors, patients)
  assert(p1.usersSuspended === p0.usersSuspended + 1 && p1.providersSuspended === p0.providersSuspended + 1 && p1.providersActive === p0.providersActive - 1, 'platform figures')
  assertEqual(p0.appointments, s.appointments.length, 'appointment count')
  const pp = read('pages', 'provider', 'ProviderPages.jsx')
  assert(/providerFigures\(/.test(pp) && /a\.orgId === ORG/.test(pp), 'provider dashboard not derived or not scoped')
  assert(/platformFigures\(/.test(read('pages', 'admin', 'AdminPages.jsx')), 'platform overview not derived')
  assert(/isReleased\(r\) \|\| aiReleased\(r\)/.test(read('pages', 'analytics', 'AnalyticsPages.jsx')), 'analytics counts reviewed reports as released')
})

await test('2B-F · shared-state operations refuse unauthorised callers (not only hidden buttons)', () => {
  const ctx = read('context', 'DemoContext.jsx')
  assert(!/setUserRole\s*:/.test(ctx) && !/setUserStatus\s*:/.test(ctx) && !/loginWithRole\s*:/.test(ctx), 'unchecked role/status/login shortcuts still exist')
  assert(/me\.role !== 'patient' \|\| !input \|\| input\.patientId !== me\.patientId/.test(ctx), 'requestBooking accepts other patients')
  for (const op of ['addRule', 'updateRule', 'removeRule', 'blockDate', 'unblock']) {
    const at = ctx.indexOf(op + ':')
    assert(at > 0 && /ownSchedule\(/.test(ctx.slice(at, at + 400)), op + ' does not check the doctor’s own schedule')
  }
  for (const op of ['updateRecordingConsent', 'setRecordingStatus']) {
    const at = ctx.indexOf(op + ':')
    assert(at > 0 && /visitParticipant\(/.test(ctx.slice(at, at + 400)), op + ' does not check the visit participant')
  }
  for (const op of ['createOrg', 'suspendOrg', 'setOrgStatus', 'editOrg', 'inviteStaff', 'setAccountStatus', 'changeUserRole', 'setReviewerAddOn', 'addBranch', 'setBranchStatus', 'setDoctorStatus', 'setServiceOffered']) {
    assert(new RegExp(op + '\\s*:').test(ctx), op + ' missing')
  }
  assert(/role: blocked \? 'blocked'/.test(ctx), 'a blocked session keeps permissions')
  assert(/orgId: st\.user\?\.orgId \|\| null/.test(ctx), 'audit entries carry no organisation')
  assert(/'role-escalation'/.test(ctx) && /'last-platform-admin'/.test(ctx), 'refusals not audited as Blocked')
  const layout = read('layouts', 'PortalLayout.jsx')
  assert(/actor\?\.blocked/.test(layout) && /data-testid="session-blocked"/.test(layout), 'no blocked-session screen')
  const admin = read('pages', 'admin', 'AdminPages.jsx')
  assert(/s\.changeUserRole\(/.test(admin) && /s\.setAccountStatus\(/.test(admin), 'admin users page bypasses the checked operations')
  assert(!/type="checkbox"/.test(admin.slice(admin.indexOf('export function AdminRoles'))) && /PERMISSION_MATRIX\.map/.test(admin), 'roles page still edits permissions')
  assert(!/s\.reports|s\.notes|mockReports/.test(admin), 'platform admin pages read clinical records')
})

await test('2B-F · permission matrix: least privilege, every cell names its enforcing rule', () => {
  const ids = new Set()
  for (const row of PERMISSION_MATRIX) {
    assert(!ids.has(row.id), 'duplicate row ' + row.id); ids.add(row.id)
    assert(row.where && row.label[0] && row.label[1], 'row without rule or label ' + row.id)
    for (const r of Object.keys(row.cells)) assert(MATRIX_ROLES.includes(r) && CELL_LABEL[row.cells[r]], `bad cell ${row.id}/${r}`)
  }
  const clinical = ['chart', 'notes', 'ai', 'specimen', 'release', 'inspect']
  for (const id of clinical) {
    const row = PERMISSION_MATRIX.find(x => x.id === id)
    assertEqual(cellOf(row, 'admin'), 'no', 'platform admin has clinical permission ' + id)
    assertEqual(cellOf(row, 'provider'), 'no', 'provider admin has clinical permission ' + id)
  }
  const recs = PERMISSION_MATRIX.find(x => x.id === 'records')
  assert(cellOf(recs, 'admin') === 'no' && cellOf(recs, 'provider') === 'metadata' && cellOf(recs, 'reception') === 'no', 'record access too broad')
  assertEqual(cellOf(PERMISSION_MATRIX.find(x => x.id === 'release'), 'lab'), 'add-on', 'release without add-on')
  for (const id of ['orgs', 'roles']) assert(MATRIX_ROLES.filter(r => cellOf(PERMISSION_MATRIX.find(x => x.id === id), r) !== 'no').join() === 'admin', id + ' not admin-only')
  // Matches adminPolicy: only a provider admin invites (own organisation); the platform admin may change status.
  assertEqual(MATRIX_ROLES.filter(r => cellOf(PERMISSION_MATRIX.find(x => x.id === 'invite'), r) !== 'no').join(), 'provider', 'invite row not provider-only')
  assertEqual(validateInvite({ users: [] }, { role: 'admin', email: 'admin@demo.med' }, { id: 'pr1', status: 'Active' }, { name: 'New Desk', email: 'new.desk@demo.med', role: 'Receptionist' }).error, 'not-authorised', 'platform admin can invite')
  const st = PERMISSION_MATRIX.find(x => x.id === 'staff-status')
  assert(cellOf(st, 'provider') === 'own' && cellOf(st, 'admin') === 'yes', 'staff status row wrong')
})

// ---------------------------------------------------------------------------
// Phase 3B — new pure services (day parts, in-app notifications, assistant history) and wiring
// ---------------------------------------------------------------------------

await test('3B · day parts use the booking boundaries and the sky arc stays in its box', async () => {
  const { dayPartOf, skyPosition, DAY_PARTS, dayPartLabel } = await import('./src/utils/dayPart.js')
  assertEqual(DAY_PARTS.join(), 'morning,afternoon,evening', 'parts')
  assertEqual(dayPartOf('09:30'), 'morning', '09:30'); assertEqual(dayPartOf('11:59'), 'morning', '11:59')
  assertEqual(dayPartOf('12:00'), 'afternoon', '12:00'); assertEqual(dayPartOf('16:30'), 'afternoon', '16:30')
  assertEqual(dayPartOf('17:00'), 'evening', '17:00'); assertEqual(dayPartOf('19:30'), 'evening', '19:30')
  assert(!dayPartOf('') && !dayPartOf(null) && !dayPartOf('nonsense'), 'invalid time gets a part')
  for (const t of ['06:00', '09:00', '13:00', '18:30', '21:00', '23:30']) {
    const p = skyPosition(t)
    assert(p.x >= 0 && p.x <= 240 && p.y >= 0 && p.y <= 112, `sky position out of box for ${t}: ${JSON.stringify(p)}`)
  }
  assert(dayPartLabel('evening', true) && dayPartLabel('evening') !== dayPartLabel('evening', true), 'labels not bilingual')
})

await test('3B · notifications are role-scoped, never about the patient’s own action, and carry no clinical values', async () => {
  const N = await import('./src/services/notificationService.js')
  const at = (d, t) => `${d}T${t}:00.000Z`
  const st = {
    appointments: [
      { id: 'A1', patientId: 'P-1', providerId: 'pr1', doctorId: 'd1', date: '2026-12-27', time: '09:30', history: [
        { status: 'Pending', by: 'Patient', at: at('2026-12-20', '10:00') },
        { status: 'Confirmed', by: 'Reception 01', at: at('2026-12-21', '10:00') }] },
      { id: 'A2', patientId: 'P-2', providerId: 'pr1', doctorId: 'd1', date: '2026-12-28', time: '16:00', history: [
        { status: 'Pending', by: 'Patient', at: at('2026-12-22', '10:00') },
        { status: 'Confirmed', by: 'Reception 01', at: at('2026-12-23', '10:00') }] }
    ],
    reports: [
      { id: 'R-OK', patientId: 'P-1', source: 'provider', status: 'Released', releasedAt: at('2026-12-24', '09:00'), name: 'CBC', results: [{ value: '13.8' }] },
      { id: 'R-NO', patientId: 'P-1', source: 'provider', status: 'Under Review', name: 'Lipid panel' }
    ],
    escalations: [], notes: [], audit: [{ id: 7, result: 'Blocked', user: 'x', action: 'Unauthorized access blocked', at: at('2026-12-24', '14:00') }]
  }
  const pat = N.deriveNotifications(st, { role: 'patient', patientId: 'P-1', email: 'p1@demo.med' })
  const ids = pat.map(n => n.id)
  assert(ids.includes('appt:A1:1'), 'confirmation missing for the patient')
  assert(!ids.includes('appt:A1:0'), 'patient notified of their own request')
  assert(!ids.some(i => i.startsWith('appt:A2')), 'patient sees another patient’s visit')
  assert(ids.includes('rep:R-OK') && !ids.includes('rep:R-NO'), 'unreleased result notified')
  assert(!JSON.stringify(pat).includes('13.8'), 'notification carries a clinical value')
  const desk = N.deriveNotifications(st, { role: 'reception', orgId: 'pr1', email: 'desk@demo.med' })
  assert(desk.some(n => n.id === 'appt:A2:0') && !desk.some(n => n.id.startsWith('rep:')), 'desk scope wrong')
  assertEqual(N.deriveNotifications(st, { role: 'reception', orgId: 'pr9' }).length, 0, 'other organisation sees requests')
  assert(N.deriveNotifications(st, { role: 'admin' }).every(n => n.cat === 'admin'), 'admin sees non-admin items')
  assertEqual(N.deriveNotifications(st, { role: 'blocked' }).length, 0, 'blocked account gets notifications')
  // Stable ids: deriving twice gives the same list (no duplicates on reload), sorted newest first.
  assertEqual(JSON.stringify(N.deriveNotifications(st, { role: 'patient', patientId: 'P-1' }).map(n => n.id)), JSON.stringify(ids), 'ids not stable')
  assertEqual(new Set(ids).size, ids.length, 'duplicate ids')
  assert(pat.every((n, i) => i === 0 || String(pat[i - 1].at) >= String(n.at)), 'not newest first')
  // Read state: per lower-cased e-mail, idempotent, capped.
  let seen = N.markSeen({}, 'P1@Demo.Med', [ids[0]])
  seen = N.markSeen(seen, 'p1@demo.med', [ids[0]])
  assertEqual(N.seenFor(seen, 'p1@demo.med').length, 1, 'mark read not idempotent / case-insensitive')
  assertEqual(N.unreadOf(pat, N.seenFor(seen, 'p1@demo.med')).length, pat.length - 1, 'unread count wrong')
  assertEqual(N.markSeen({}, '', ['x']).constructor, Object, 'no e-mail should be a no-op')
  assert(N.seenFor(N.markSeen({}, 'a@b', Array.from({ length: 500 }, (_, i) => 'n' + i)), 'a@b').length <= 400, 'read list not capped')
  const src = read('services', 'notificationService.js') + read('components', 'navigation', 'NotificationCentre.jsx')
  assert(/Nothing is sent by SMS, e-mail or push/.test(src), 'no-delivery statement missing')
})

await test('3B · assistant history is owned by one patient, capped, and cleared by reset', async () => {
  const C = await import('./src/services/conversationService.js')
  let map = {}
  map = C.upsertConversation(map, 'P-1', { id: 'c1', title: 'When is my next visit?', updatedAt: '2026-12-25T10:00:00Z', messages: [{ id: 1, sender: 'user', text: 'hi', secret: 'x' }] })
  map = C.upsertConversation(map, 'P-2', { id: 'c9', title: 'Other patient', updatedAt: '2026-12-25T11:00:00Z', messages: [] })
  assertEqual(C.conversationsOf(map, 'P-1').length, 1, 'P-1 history')
  assert(!C.conversationsOf(map, 'P-1').some(c => c.id === 'c9'), 'one patient sees another’s history')
  assert(!('secret' in C.conversationsOf(map, 'P-1')[0].messages[0]), 'unknown message fields stored')
  assertEqual(C.upsertConversation(map, '', { id: 'zz' }), map, 'no patient id should change nothing')
  for (let i = 0; i < 30; i++) map = C.upsertConversation(map, 'P-1', { id: 'k' + i, title: 't', updatedAt: `2026-12-${String(1 + (i % 28)).padStart(2, '0')}T00:00:00Z`, messages: Array.from({ length: 100 }, (_, j) => ({ id: j, sender: 'user', text: 'm' })) })
  assert(C.conversationsOf(map, 'P-1').length <= C.CONV_LIMIT, 'conversation cap')
  assert(C.conversationsOf(map, 'P-1').every(c => c.messages.length <= C.MSG_LIMIT), 'message cap')
  assert(C.titleFrom('x'.repeat(200)).length <= C.TITLE_MAX && C.titleFrom('   ') === 'Conversation', 'title rules')
  map = C.removeConversation(map, 'P-1', C.conversationsOf(map, 'P-1')[0].id)
  map = C.clearConversations(map, 'P-1')
  assertEqual(C.conversationsOf(map, 'P-1').length, 0, 'clear history')
  assertEqual(C.conversationsOf(map, 'P-2').length, 1, 'clearing one patient touched another')
  assertEqual(C.historyGroup('2026-12-25T09:00:00Z', '2026-12-25'), 'today', 'today group')
  assertEqual(C.historyGroup('2026-12-21T09:00:00Z', '2026-12-25'), 'week', 'week group')
  assertEqual(C.historyGroup('2026-11-01T09:00:00Z', '2026-12-25'), 'older', 'older group')
  const ctx = read('context', 'DemoContext.jsx')
  assert(/saveConversation/.test(ctx) && /clearConversationHistory/.test(ctx), 'conversation actions missing')
  const fn = ctx.slice(ctx.indexOf('saveConversation'), ctx.indexOf('saveConversation') + 600)
  assert(/patientId/.test(fn) && /actor/i.test(fn), 'history not stored under the signed-in actor')
})

await test('3B · splash, homepage and consultation keep their rules', () => {
  const sp = read('components', 'common', 'Splash.jsx')
  assert(/max-width: 767px/.test(sp) && /sessionStorage/.test(sp) && /prefers-reduced-motion/.test(sp), 'splash rules (phone only, once per session, reduced motion)')
  assert(!/progress|Loading services|Connecting to/i.test(sp.replace(/\/\*[\s\S]*?\*\//g, '')), 'splash claims progress or services')
  assert(/<Splash\s*\/>/.test(read('main.jsx')) && !/<RouteErrorBoundary>[\s\S]*<Splash/.test(read('main.jsx')), 'splash must sit outside the error boundary')
  const home = read('pages', 'public', 'Home.jsx')
  assert(/to="\/register"/.test(home), 'homepage must keep registration (decision 4)')
  assert(!/\b(HIPAA|ISO 27001|certified|\d+%\s+of|trusted by|\b1\d{2}\b emergency)/i.test(home), 'homepage carries unsupported claims or an emergency number')
  // Phase 4: the directory search moved to services/directorySearch.js; Home must use it and it must keep the Active filter.
  const dir = read('services', 'directorySearch.js')
  assert(/searchDirectory\(/.test(home) && /status === 'Active'/.test(dir) && /to="\/login"/.test(home), 'guest search must show active sample providers and send booking to sign-in')
  const tc = read('pages', 'teleconsult', 'TeleconsultPages.jsx')
  assert(/handleLeave/.test(tc) && /title="Leave the call"/.test(tc) && /title="End Consultation"/.test(tc), 'patient leave and doctor complete must stay distinct')
  const leave = tc.slice(tc.indexOf('const handleLeave'), tc.indexOf('const handleLeave') + 200)
  assert(!/staffTransition|setStatus/.test(leave), 'leaving the call must not change the visit')
  // Phase 4: the patient branch is a fragment (checkbox + "Decline recording"); still patient-only.
  assert(/role === 'patient' \? \(\s*(<>\s*)?<label className="tc-consent-box">/.test(tc), 'only the patient can give recording consent')
})

// ---------------------------------------------------------------------------
// Phase 4 · final refinement
// ---------------------------------------------------------------------------

await test('P4 · directory search: counts every match, searches doctors and services, Arabic-normalised', async () => {
  const d = await import('./src/services/directorySearch.js')
  const st = { appointments: [], doctorEdits: {}, customOrgs: [], orgEdits: {} }
  const cardio = d.searchDirectory('cardiology', '', false, st)
  assert(cardio.length > 4, 'expected more cardiology matches than one page')
  assert(cardio.every(r => r.status === 'Active'), 'inactive providers in public results')
  assert(cardio.every(r => Array.isArray(r.matched)), 'results do not say what matched')
  const hassan = d.searchDirectory('Hassan', '', false, st)
  assert(hassan.length >= 1 && hassan.some(r => r.matched.some(m => m.kind === 'doctor' && /Hassan/.test(m.label))), 'doctor name search does not report the doctor')
  assert(d.searchDirectory('CBC', '', false, st).length >= 1, 'service search finds nothing')
  assertEqual(d.searchDirectory('zzzz', '', false, st).length, 0, 'nonsense query matched')
  assertEqual(d.norm('مستشفى'), d.norm('مستشفي'), 'ى / ي not normalised')
  assertEqual(d.norm('الإسكندرية'), d.norm('الاسكندريه'), 'hamza / taa marbuta not normalised')
  const qalb = d.searchDirectory('القلب', '', true, st)
  assertEqual(qalb.length, d.searchDirectory('قلب', '', true, st).length, 'the definite article changes Arabic results')
  assert(qalb.length >= 1, 'Arabic specialty search finds nothing')
  const giza = d.searchDirectory('cardiology', 'Giza', false, st)
  assert(giza.length >= 1 && giza.length < cardio.length, 'location does not narrow the results')
})

await test('P4 · dates and 12-hour times follow the interface language', async () => {
  const f = await import('./src/utils/format.js')
  f.setFormatLang('en')
  assert(/Dec/.test(f.fmtDate('2026-12-27')) && /PM$/.test(f.fmt12('16:30')), 'English formatting changed')
  f.setFormatLang('ar')
  assert(/ديسمبر/.test(f.fmtDate('2026-12-27')) && /27/.test(f.fmtDate('2026-12-27')), 'Arabic date not localised (Latin digits expected)')
  assert(/م$/.test(f.fmt12('16:30')) && /ص$/.test(f.fmt12('09:00')), 'Arabic AM / PM markers missing')
  f.setFormatLang('en')
  assert(/setFormatLang\(s\.lang\)/.test(read('context', 'DemoContext.jsx')), 'provider does not set the formatting language during render')
})

await test('P4 · route-level code splitting keeps every route and permission wrapper', () => {
  const app = read('App.jsx')
  assert(/import \{ lazy \} from 'react'/.test(app) && /const page = \(load, name\) => lazy\(/.test(app), 'portal pages are not lazy')
  assert((app.match(/=\s*page\(/g) || []).length >= 25, 'fewer lazy page entries than expected')
  assert(/HOME_MODULE\[role\]\(\)/.test(app), 'signed-in role module is not prefetched')
  const layout = read('layouts', 'PortalLayout.jsx')
  assert(/<Suspense fallback=\{<PageLoading/.test(layout) && /<RouteErrorBoundary/.test(layout), 'lazy pages need Suspense inside the error boundary')
  assert(/role="status"/.test(layout) && /data-testid="page-loading"/.test(layout), 'loading state not announced')
})

await test('P4 · consultation consent is tri-state and only the patient changes it', () => {
  const tc = read('pages', 'teleconsult', 'TeleconsultPages.jsx')
  assert(/export const consentState = a => \(a\?\.recordingConsent === 'Accepted' \? 'given' : a\?\.recordingConsent === 'Declined' \? 'declined' : 'pending'\)/.test(tc), 'consent state mapping changed')
  assert(/Consent not yet provided/.test(tc) && /Recording declined/.test(tc) && /Recording consent given/.test(tc), 'three consent states not named')
  assert(/data-testid="tc-decline"/.test(tc) && /cState === 'pending'/.test(tc), 'decline only offered while consent is pending')
  assert(/is-lost/.test(tc) && /autoFocus/.test(tc), 'lost state must hide tiles and focus Reconnect')
})

await test('P4 · dashboards stay on real figures (no invented metrics, plurals, totals add up)', () => {
  const prov = read('pages', 'provider', 'ProviderPages.jsx')
  assert(/key: 'Pending'/.test(prov) && /key: 'Checked In'/.test(prov), 'provider status breakdown misses statuses')
  assert(/const other = inWin\.filter\(a => !known\.includes\(a\.status\)\)/.test(prov), 'unknown statuses are dropped from the total')
  assert(!/booking request\(s\)|patient\(s\)|report\(s\)/.test(prov), 'provider wording uses (s) plurals')
  const lab = read('pages', 'laboratory', 'LabPages.jsx')
  assert(!/request\(s\)/.test(lab) && /const pl = \(n, one, many/.test(lab), 'lab wording uses (s) plurals')
  assert(/labDashboard\(s, orgId, TODAY\)/.test(lab) && /data-testid=\{tid\}/.test(lab), 'lab figures must come from labDashboard')
  const desk = read('pages', 'receptionist', 'ReceptionPages.jsx')
  assert(!/action-tile/.test(desk.slice(0, desk.indexOf('export function Requests'))) && /data-testid="desk-kpis"/.test(desk), 'reception still repeats tiles and KPI cards')
  const admin = read('pages', 'admin', 'AdminPages.jsx')
  assert(/platformFigures\(s, o, doctors, patients\)/.test(admin) && /result=Blocked/.test(admin), 'admin overview must use platform figures and link to filtered audit')
  const charts = read('components', 'common', 'Charts.jsx')
  assert(/\(\(i \+ 0\.5\) \/ n\) \* w/.test(charts), 'chart points must be centred on their day columns')
})

await test('P4 · refinement styles: overlays not trapped, RTL password padding, assistant workspace, safe areas', () => {
  const css = read('styles', 'refine.css')
  assert(/\.page-transition\s*\{\s*animation-fill-mode:\s*backwards/.test(css), 'page transition would trap fixed overlays')
  assert(/\.main\.main-asst\s*\{[^}]*height:\s*calc\(100dvh - var\(--asst-kb/.test(css), 'assistant is not a full-height workspace')
  assert(/env\(safe-area-inset-bottom\)/.test(css) && /\.tp-bar\s*\{\s*bottom:\s*calc\(92px/.test(css), 'booking bar ignores the tab bar / safe area')
  assert(/prefers-reduced-motion/.test(css), 'refinement animations ignore reduced motion')
  assert(!/style=\{\{ paddingInlineEnd: 52 \}\}/.test(read('pages', 'auth', 'Auth.jsx')), 'inline password padding is back (breaks RTL)')
  assert(/interactive-widget=resizes-content/.test(readFileSync(path.join(ROOT, 'index.html'), 'utf8')), 'viewport does not resize for the keyboard')
})

// Final phase checks (session, preparation, simulated payment, readiness, notifications): test-final-phase.js
await runFinalPhase({ test, assert, assertEqual, read })

// ---------------------------------------------------------------------------
// Summary
// ---------------------------------------------------------------------------

console.log('')
if (failures.length) {
  console.log(`=== ${failures.length} check(s) failed, ${passed} passed ===`)
  failures.forEach(f => console.log(` - ${f.name}: ${f.message}`))
  process.exitCode = 1
} else {
  console.log(`=== All ${passed} checks passed ===`)
}
