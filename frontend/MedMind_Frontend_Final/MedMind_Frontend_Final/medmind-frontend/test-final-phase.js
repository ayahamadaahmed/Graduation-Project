// FINAL PHASE unit checks: session (D-2 / D-3), pre-visit preparation, simulated payment, readiness, notifications.
// Pure domain checks with labelled in-memory fixtures (no browser, no real storage). Run from test-suite.js
// (npm test), which passes its test / assert helpers so the counts and exit code stay in one place.

import { providers, doctors } from './src/data/mockProviders.js'
import { seedAppointments } from './src/data/mockAppointments.js'
import { patients } from './src/data/mockPatients.js'
import { ALL_DEMO_ACCOUNTS, seedUsers } from './src/data/mockAdmin.js'
import { TODAY } from './src/utils/slots.js'
import { shiftISO } from './src/utils/dates.js'
import { mergeOrgs } from './src/utils/orgs.js'
import { applyCancel } from './src/services/bookingService.js'
import {
  AUTH_REV, publicAccount, demoDigest, checkCredentials, applyAccountRole, restoreSessionUser, migrateStoredSession,
  buildRegistration, landingFor
} from './src/services/session.js'
import { STORAGE_KEY, loadDemoState, saveDemoState, saveSessionNow } from './src/services/demoStore.js'
import * as P from './src/services/preparationPolicy.js'
import * as PS from './src/services/preparationService.js'
import * as PAY from './src/services/paymentSimulation.js'
import * as RD from './src/services/readiness.js'
import * as N from './src/services/notificationService.js'

export async function runFinalPhase({ test, assert, assertEqual, read }) {
  const fakeStorage = (init = {}) => { const m = { ...init }; return { getItem: k => (k in m ? m[k] : null), setItem: (k, v) => { m[k] = String(v) }, removeItem: k => { delete m[k] }, dump: m } }
  const demoPw = ALL_DEMO_ACCOUNTS[0].password // read from the sample data; never printed
  const ctxAcc = { demoAccounts: ALL_DEMO_ACCOUNTS }
  const seedLike = { seedDate: TODAY, seedRev: '2bf-2', authRev: AUTH_REV, user: null, token: null, appointments: [], reports: [], credentials: {}, users: seedUsers, patients, preparation: {}, payments: [], lang: 'en' }
  const ORGS = mergeOrgs(providers, { customOrgs: [], orgEdits: {} })
  const PAT = { role: 'patient', patientId: 'P-1002', name: 'Marwan Mohamed' }
  const OTHER = { role: 'patient', patientId: 'P-1001', name: 'Patient A' }
  const FUT = shiftISO(TODAY, 6)
  const apt = (o = {}) => ({ id: 'APT-T1', patientId: 'P-1002', providerId: 'pr1', doctorId: 'd1', visit: 'Online', status: 'Confirmed', date: FUT, time: '10:00', encounter: '#ENC-T1', history: [], ...o })
  const labApt = (o = {}) => ({ id: 'APT-L1', kind: 'lab', patientId: 'P-1002', providerId: 'pr4', doctorId: null, serviceName: 'CBC & Hematology', visit: 'In-person', status: 'Confirmed', date: FUT, time: '09:00', encounter: '#ENC-L1', ...o })
  const withPrep = (a, extra = {}) => {
    const det = PS.determinePreparation(a, { orgs: ORGS, doctors, at: '2026-12-25T09:00:00Z' })
    return { appointments: [a], reports: [], payments: [], preparation: { [a.id]: det.record }, ...extra }
  }
  const task = (s, id, item, input, at) => PS.applyPrepTask(s, id, item, input, PAT, { at }).record

  await test('FINAL · guest start: a fresh browser has no session; a legacy auto-signed-in snapshot keeps its data but not its session', () => {
    const fresh = loadDemoState(seedLike, { today: TODAY, storage: fakeStorage(), ctx: ctxAcc })
    assertEqual(fresh.event, 'fresh', 'fresh load')
    assertEqual(fresh.state.user, null, 'fresh browser is signed in')
    const legacy = { ...seedLike, user: { ...ALL_DEMO_ACCOUNTS[0] }, token: 'mock-jwt-token-medmind-marwan-2026', appointments: [{ id: 'KEEP-ME' }] }
    delete legacy.authRev
    delete legacy.preparation
    delete legacy.payments
    const l = loadDemoState(seedLike, { today: TODAY, storage: fakeStorage({ [STORAGE_KEY]: JSON.stringify(legacy) }), ctx: ctxAcc })
    assertEqual(l.event, 'session-dropped', 'legacy session event')
    assertEqual(l.state.user, null, 'legacy demo session restored')
    assertEqual(l.state.token, null, 'legacy token kept')
    assert(l.state.appointments.some(a => a.id === 'KEEP-ME'), 'legacy records were discarded')
    assert(Array.isArray(l.state.payments) && typeof l.state.preparation === 'object', 'new slices missing after load (backward compatibility)')
    const other = loadDemoState(seedLike, { today: TODAY, storage: fakeStorage({ [STORAGE_KEY]: JSON.stringify({ ...seedLike, seedDate: '2020-01-01', lang: 'ar' }) }), ctx: ctxAcc })
    assert(other.event === 'reseeded' && other.state.lang === 'ar' && other.state.user === null, 'stale day re-seed')
    assertEqual(loadDemoState(seedLike, { today: TODAY, storage: fakeStorage({ [STORAGE_KEY]: '{not json' }), ctx: ctxAcc }).event, 'unreadable', 'corrupt storage')
  })

  await test('FINAL · session restore: re-resolved by e-mail, password stripped, ids from the account, unknown → guest', () => {
    const tampered = { ...seedLike, user: { ...ALL_DEMO_ACCOUNTS[0], patientId: 'P-1001', orgId: 'pr9' }, token: 'tok' }
    const r = loadDemoState(seedLike, { today: TODAY, storage: fakeStorage({ [STORAGE_KEY]: JSON.stringify(tampered) }), ctx: ctxAcc })
    assertEqual(r.state.user.email, 'marwan@demo.med', 'session lost')
    assertEqual(r.state.user.patientId, 'P-1002', 'tampered patient id trusted')
    assert(!('password' in r.state.user), 'password kept in the session')
    assertEqual(restoreSessionUser({ email: 'ghost@demo.med', roleKey: 'admin' }, ctxAcc), null, 'unknown account restored')
    assertEqual(restoreSessionUser({ email: 'rec1@demo.med', roleKey: 'admin' }, { ...ctxAcc, users: seedUsers }).roleKey, 'reception', 'stored role escalation trusted')
    assertEqual(restoreSessionUser({ email: 'marwan@demo.med', roleKey: 'patient', ephemeral: true }, ctxAcc), null, 'tab-only session survived the tab')
    assert(restoreSessionUser({ email: 'marwan@demo.med', roleKey: 'patient', ephemeral: true }, { ...ctxAcc, tabSession: true }), 'tab-only session lost on reload')
    assertEqual(migrateStoredSession(null).user, null, 'invalid stored data')
    assertEqual(applyAccountRole({ email: 'rec1@demo.med', roleKey: 'reception', role: 'Receptionist' }, [{ email: 'rec1@demo.med', role: 'Provider Admin' }]).roleKey, 'provider', 'platform-admin role change ignored at sign-in')
  })

  await test('FINAL · credentials: demo password required, wrong password and unknown account refused alike, no length bypass (D-3)', () => {
    assert(checkCredentials('marwan@demo.med', demoPw, ctxAcc).ok, 'demo account refused')
    assert(checkCredentials(' MARWAN@demo.med ', demoPw, ctxAcc).ok, 'e-mail not normalised')
    assertEqual(checkCredentials('marwan@demo.med', 'any-long-password', ctxAcc).error, 'wrong-password', 'wrong password accepted')
    assertEqual(checkCredentials('salma@demo.med', 'xxxxxxxxxxxxxx', ctxAcc).error, 'wrong-password', 'length-only bypass still works')
    assertEqual(checkCredentials('nobody@demo.med', demoPw, ctxAcc).error, 'unknown-account', 'unknown account accepted')
    assertEqual(checkCredentials('marwan@demo.med', '', ctxAcc).error, 'missing', 'empty password')
    assert(!('password' in checkCredentials('marwan@demo.med', demoPw, ctxAcc).account), 'session account carries the password')
    assertEqual(publicAccount({ email: 'a', password: 'x', digest: 'y' }).password, undefined, 'publicAccount keeps secrets')
    const ctx = read('context', 'DemoContext.jsx')
    assert(!/password\.length < 6/.test(ctx) && !/password && password\.length/.test(ctx), 'password-length check is back in sign-in')
    const auth = read('pages', 'auth', 'Auth.jsx')
    assert(!/useState\('[^']*@demo\.med'\)/.test(auth), 'the sign-in form is pre-filled with a demo account again')
  })

  await test('FINAL · registration: new account can sign in again; duplicate e-mails refused; only a digest is stored', () => {
    const reg = buildRegistration({ email: 'new.patient@example.test', password: 'Long-enough-1' }, { ...ctxAcc, users: seedUsers })
    assert(reg.ok && reg.credential.digest.startsWith('fnv1a-demo:') && !JSON.stringify(reg).includes('Long-enough-1'), 'credential record wrong or stores the password')
    const creds = { [reg.key]: { ...reg.credential, patientId: 'P-1100' } }
    const ok = checkCredentials('new.patient@example.test', 'Long-enough-1', { ...ctxAcc, credentials: creds, patients: [{ id: 'P-1100', name: 'New Patient' }] })
    assert(ok.ok && ok.account.patientId === 'P-1100' && ok.account.roleKey === 'patient', 'registered account cannot sign in')
    assertEqual(checkCredentials('new.patient@example.test', 'wrong-password-1', { ...ctxAcc, credentials: creds }).error, 'wrong-password', 'registered wrong password accepted')
    assertEqual(buildRegistration({ email: 'marwan@demo.med', password: 'Long-enough-1' }, ctxAcc).error, 'email-taken', 'demo e-mail registered again')
    assertEqual(buildRegistration({ email: 'new.patient@example.test', password: 'Long-enough-1' }, { ...ctxAcc, credentials: creds }).error, 'email-taken', 'duplicate registration')
    assertEqual(buildRegistration({ email: 'x@example.test', password: 'short' }, ctxAcc).error, 'weak-password', 'weak password')
    assertEqual(demoDigest('A@x.test', 'p'), demoDigest('a@x.test', 'p'), 'digest not case-insensitive on e-mail')
    const restored = restoreSessionUser({ email: 'new.patient@example.test', roleKey: 'patient' }, { ...ctxAcc, credentials: creds, patients: [{ id: 'P-1100', name: 'New Patient' }] })
    assertEqual(restored && restored.patientId, 'P-1100', 'registered session not restored after reload')
  })

  await test('FINAL · sign-in landing and immediate session write (no race with the next screen)', () => {
    const pat = publicAccount(ALL_DEMO_ACCOUNTS[0])
    assertEqual(landingFor(pat, { pathname: '/patient/appointments', search: '?tab=upcoming' }), '/patient/appointments?tab=upcoming', 'not returned to the requested page')
    assertEqual(landingFor(pat, { pathname: '/doctor/patients' }), '/patient', 'sent into another portal')
    assertEqual(landingFor(pat, null), '/patient', 'home portal')
    assertEqual(landingFor(pat, { pathname: '/patientx' }), '/patient', 'prefix match too loose')
    const st = fakeStorage({ [STORAGE_KEY]: JSON.stringify(seedLike) })
    assert(saveSessionNow(pat, 'tok-1', { storage: st }), 'session not written')
    const stored = JSON.parse(st.dump[STORAGE_KEY])
    assertEqual(stored.user.email, 'marwan@demo.med', 'stored user')
    assertEqual(stored.authRev, AUTH_REV, 'auth marker')
    saveSessionNow(null, null, { storage: st })
    assertEqual(JSON.parse(st.dump[STORAGE_KEY]).user, null, 'sign-out not written at once')
    assert(saveDemoState({ ...seedLike, reports: [{ id: 'R', fileUrl: 'data:x' }] }, { storage: st }), 'state save')
  })

  await test('FINAL · "remember me" off: a second tab starts as a guest without signing the first tab out; sign-out is never undone', () => {
    const pat = { ...publicAccount(ALL_DEMO_ACCOUNTS[0]), ephemeral: true }
    const st = fakeStorage({ [STORAGE_KEY]: JSON.stringify(seedLike) })
    saveSessionNow(pat, 'tok-tab1', { storage: st })                                   // tab 1 signs in, remember me off
    const tab2 = loadDemoState(seedLike, { today: TODAY, storage: st, ctx: { ...ctxAcc, tabSession: false } })
    assertEqual(tab2.state.user, null, 'second tab restored a tab-only session')
    saveDemoState({ ...tab2.state, appointments: [apt()] }, { storage: st, tabSession: false })   // tab 2 saves its (guest) state
    const kept = JSON.parse(st.dump[STORAGE_KEY])
    assertEqual(kept.user && kept.user.email, 'marwan@demo.med', 'second tab erased the first tab\'s session')
    assertEqual(kept.appointments.length, 1, 'second tab\'s data not saved')
    const tab1 = loadDemoState(seedLike, { today: TODAY, storage: st, ctx: { ...ctxAcc, tabSession: true } })
    assertEqual(tab1.state.user && tab1.state.user.email, 'marwan@demo.med', 'first tab lost its session on reload')
    saveSessionNow(null, null, { storage: st })                                          // tab 1 signs out
    saveDemoState({ ...tab2.state }, { storage: st, tabSession: false })                 // tab 2 saves again
    assertEqual(JSON.parse(st.dump[STORAGE_KEY]).user, null, 'a signed-out session was written back')
    // Expectation updated in the session-stability patch: sign-out reaches storage through saveSessionNow, the only
    // session writer. An ordinary save from a tab that is a guest in memory must NOT erase a remembered session
    // (that was the cross-tab defect: a guest tab signed out another tab's newer session).
    const remembered = fakeStorage({ [STORAGE_KEY]: JSON.stringify({ ...seedLike, user: publicAccount(ALL_DEMO_ACCOUNTS[0]), token: 't' }) })
    saveDemoState({ ...seedLike, user: null, token: null }, { storage: remembered, tabSession: false })
    assertEqual((JSON.parse(remembered.dump[STORAGE_KEY]).user || {}).email, 'marwan@demo.med', 'a guest tab\'s ordinary save erased a remembered session')
    saveSessionNow(null, null, { storage: remembered })
    assertEqual(JSON.parse(remembered.dump[STORAGE_KEY]).user, null, 'a remembered session must still be replaceable by sign-out')
  })

  await test('SESSION PATCH · a stale tab cannot resurrect a signed-out session or overwrite a newer one; its records are still saved', () => {
    const pat = publicAccount(ALL_DEMO_ACCOUNTS[0])
    const doc = publicAccount(ALL_DEMO_ACCOUNTS.find(a => a.email === 'salma@demo.med'))
    const st = fakeStorage({ [STORAGE_KEY]: JSON.stringify({ ...seedLike, user: pat, token: 'tok-pat' }) })
    const tab2 = loadDemoState(seedLike, { today: TODAY, storage: st, ctx: ctxAcc }).state          // tab 2 holds the session in memory
    assertEqual(tab2.user && tab2.user.email, 'marwan@demo.med', 'fixture: tab 2 signed in')
    saveSessionNow(null, null, { storage: st })                                                       // tab 1 signs out
    assert(saveDemoState({ ...tab2, appointments: [apt()] }, { storage: st }), 'stale tab save')     // tab 2: unrelated change
    const after = JSON.parse(st.dump[STORAGE_KEY])
    assertEqual(after.user, null, 'a stale tab wrote the signed-out session back')
    assertEqual(after.token, null, 'a stale tab wrote the signed-out token back')
    assertEqual(after.appointments.length, 1, 'the stale tab\'s record change was not saved')
    assertEqual(loadDemoState(seedLike, { today: TODAY, storage: st, ctx: ctxAcc }).state.user, null, 'reload after sign-out restored a session')
    saveSessionNow(doc, 'tok-doc', { storage: st })                                                   // tab 1 signs in as the doctor
    saveDemoState({ ...tab2, appointments: [apt(), apt({ id: 'APT-T2' })] }, { storage: st })          // tab 2 still thinks: patient
    const newer = JSON.parse(st.dump[STORAGE_KEY])
    assertEqual(newer.user && newer.user.email, 'salma@demo.med', 'a stale tab overwrote a newer session (contradictory identity)')
    assertEqual(newer.token, 'tok-doc', 'newer token replaced')
    assertEqual(newer.appointments.length, 2, 'records saved alongside the newer session')
    const reloaded = loadDemoState(seedLike, { today: TODAY, storage: st, ctx: ctxAcc }).state
    assertEqual(reloaded.user && reloaded.user.roleKey, 'doctor', 'reload keeps the valid (newer) session')
  })

  await test('SESSION PATCH · first save, daily re-seed and a tab from an earlier day', () => {
    const empty = fakeStorage()
    assert(saveDemoState({ ...seedLike, user: null, token: null }, { storage: empty }), 'first save')
    assertEqual(JSON.parse(empty.dump[STORAGE_KEY]).seedDate, TODAY, 'first visit writes the seed')
    const yesterday = shiftISO(TODAY, -1)
    const old = fakeStorage({ [STORAGE_KEY]: JSON.stringify({ ...seedLike, seedDate: yesterday, user: publicAccount(ALL_DEMO_ACCOUNTS[0]), token: 't', appointments: [apt()] }) })
    const re = loadDemoState(seedLike, { today: TODAY, storage: old, ctx: ctxAcc })
    assertEqual(re.event, 'reseeded', 'another day re-seeds (existing behaviour kept)')
    saveDemoState(re.state, { storage: old })
    const fresh = JSON.parse(old.dump[STORAGE_KEY])
    assertEqual(fresh.seedDate, TODAY, 'the re-seed replaces the older snapshot')
    assertEqual(fresh.user, null, 'the re-seed does not carry the earlier day\'s session')
    assertEqual(fresh.appointments.length, 0, 'records of the earlier day are not carried over')
    const later = fakeStorage({ [STORAGE_KEY]: JSON.stringify({ ...seedLike, seedDate: shiftISO(TODAY, 1), appointments: [apt()] }) })
    assert(saveDemoState({ ...seedLike, user: publicAccount(ALL_DEMO_ACCOUNTS[0]), token: 't' }, { storage: later }), 'stale-day save handled')
    const kept = JSON.parse(later.dump[STORAGE_KEY])
    assertEqual(kept.seedDate, shiftISO(TODAY, 1), 'a tab from an earlier day overwrote a later day\'s snapshot')
    assertEqual(kept.user, null, 'a tab from an earlier day wrote its session into a later snapshot')
  })

  await test('SESSION PATCH · open tabs follow each other; the session is written only by the session operations', () => {
    const ctx = read('context', 'DemoContext.jsx')
    assert(/addEventListener\('storage'/.test(ctx) && /removeEventListener\('storage'/.test(ctx), 'no cross-tab storage listener')
    assert(/e\.key !== STORAGE_KEY/.test(ctx), 'listener must react to the demo key only')
    assert(/onStorage[\s\S]{0,400}loadDemoState\(initialSeed/.test(ctx), 'another tab\'s snapshot must go through the same load rules as a reload')
    assert(/if \(s === adopted\.current\) return/.test(ctx), 'a snapshot taken over from storage must not be written back (no echo between tabs)')
    assert(/saveDemoState\(s\)/.test(ctx) && !/saveDemoState\(s, \{ tabSession/.test(ctx), 'saves records without passing a session decision')
    assert(/updateUserProfile[\s\S]{0,500}saveSessionNow\(/.test(ctx), 'profile edits change the session, so they must use saveSessionNow')
    const store = read('services', 'demoStore.js')
    assert(!/otherTabSession/.test(store), 'the per-case "other tab" workaround is replaced by the general rule')
  })

  await test('FINAL · payment policy: per provider and visit type; fees from the directory only; lab price unknown', () => {
    const pr1 = ORGS.find(o => o.id === 'pr1')
    const pr2 = ORGS.find(o => o.id === 'pr2')
    const pr4 = ORGS.find(o => o.id === 'pr4')
    const online = P.effectivePayment(apt(), pr1, doctors)
    assertEqual(online.policy, 'required-advance', 'pr1 online policy')
    assertEqual(online.amount, 350, 'online fee from d1')
    assertEqual(online.level, 'gating', 'required advance gates joining')
    const inPerson = P.effectivePayment(apt({ visit: 'In-person' }), pr1, doctors)
    assertEqual(inPerson.policy, 'at-facility', 'pr1 in-person')
    assertEqual(inPerson.amount, 450, 'in-person fee')
    assertEqual(inPerson.level, 'informational', 'pay at facility is information only')
    assertEqual(P.effectivePayment(apt({ providerId: 'pr2', doctorId: 'd2', visit: 'In-person' }), pr2, doctors).policy, 'at-facility', 'default policy changed')
    const lab = P.effectivePayment(labApt(), pr4, doctors)
    assert(lab.policy === 'price-pending' && lab.amount === null, 'lab price invented')
    const noFee = P.effectivePayment(apt({ doctorId: 'd-none' }), pr1, doctors)
    assert(noFee.policy === 'price-pending' && noFee.amount === null, 'missing fee invented')
    const adminInPersonRequired = { ...pr1, preparation: { 'In-person': { payment: 'required-advance', steps: {} } } }
    assertEqual(P.effectivePayment(apt({ visit: 'In-person' }), adminInPersonRequired, doctors).policy, 'optional-advance', 'required advance would block in-person check-in')
    assert(!P.hasActions(P.planFor(apt({ providerId: 'pr2', doctorId: 'd2', visit: 'In-person' }), pr2, doctors)), 'unconfigured provider got an artificial checklist')
  })

  await test('FINAL · provider settings: own organisation only, no required advance outside online, lab prices never payable', () => {
    const pr1 = ORGS.find(o => o.id === 'pr1')
    const pr4 = ORGS.find(o => o.id === 'pr4')
    const ADM = { role: 'provider', orgId: 'pr1' }
    const good = P.validatePrepSettings(ADM, pr1, 'Online', { payment: 'optional-advance', steps: { instructions: { level: 'mandatory', customText: 'Join 5 minutes early.' }, form: { level: 'off' } } })
    assert(good.ok && good.value.steps.instructions.customText === 'Join 5 minutes early.' && !good.value.steps.form, 'valid settings refused')
    assertEqual(P.validatePrepSettings({ role: 'provider', orgId: 'pr4' }, pr1, 'Online', { payment: 'none' }).error, 'other-provider', 'other tenant edits settings')
    assertEqual(P.validatePrepSettings({ role: 'reception', orgId: 'pr1' }, pr1, 'Online', { payment: 'none' }).error, 'not-authorised', 'reception edits settings')
    assertEqual(P.validatePrepSettings(ADM, pr1, 'In-person', { payment: 'required-advance' }).error, 'required-advance-online-only', 'required advance for in-person')
    assertEqual(P.validatePrepSettings({ role: 'provider', orgId: 'pr4' }, pr4, 'Lab', { payment: 'optional-advance' }).error, 'lab-price-unknown', 'lab payable amount invented')
    assertEqual(P.validatePrepSettings(ADM, pr1, 'Online', { payment: 'none', steps: { instructions: { level: 'mandatory', customText: ' ' } } }).error, 'instructions-required', 'empty instructions')
    assertEqual(P.validatePrepSettings(ADM, pr1, 'Online', { payment: 'none', steps: { instructions: { level: 'mandatory', customText: 'x'.repeat(401) } } }).error, 'instructions-too-long', 'long instructions')
    assertEqual(P.validatePrepSettings(ADM, pr1, 'Lab', { payment: 'price-pending' }).error, 'visit-type-not-offered', 'visit type not offered')
    assertEqual(P.validatePrepSettings(ADM, { ...pr1, status: 'Suspended' }, 'Online', { payment: 'none' }).error, 'provider-suspended', 'suspended provider edits settings')
    const own = { ...pr1, preparation: { Online: good.value } }
    assertEqual(P.resolvePolicy(own, 'Online').source, 'provider-admin', 'provider-admin settings ignored')
    assertEqual(P.resolvePolicy(pr1, 'Online').source, 'provider', 'sample settings')
    assertEqual(P.resolvePolicy(ORGS.find(o => o.id === 'pr2'), 'Online').source, 'default', 'default policy')
    const form = P.settingsFormOf(pr1, 'Online', 'en')
    assert(form.payment === 'required-advance' && form.steps.instructions.customText.length > 0 && form.steps.form.level === 'mandatory', 'settings form of the sample policy')
  })

  await test('FINAL · preparation is set at confirmation, idempotently; seeded and pending visits get none', () => {
    const det = PS.determinePreparation(apt(), { orgs: ORGS, doctors })
    assert(det.ok && det.created, 'not created on confirmation')
    assertEqual(det.record.items.map(i => i.id).join(','), 'confirm-info,form,instructions,document,payment', 'pr1 online checklist')
    const again = PS.determinePreparation(apt(), { orgs: ORGS, doctors, existing: det.record })
    assert(again.ok && !again.created && again.record === det.record, 're-confirmation replaced the record')
    assertEqual(PS.determinePreparation(apt({ status: 'Pending' }), { orgs: ORGS, doctors }).error, 'not-confirmed', 'pending request got preparation')
    const seeded = seedAppointments.find(a => a.id === 'APT-20472')
    assertEqual(RD.readinessOf(seeded, { preparation: {} }, { today: TODAY }).state, 'none', 'a visit from before this phase got an artificial checklist')
    const instr = det.record.items.find(i => i.id === 'instructions')
    assert(instr.sample === true && instr.text.en && instr.text.ar, 'sample instructions not labelled or not bilingual')
    assertEqual(RD.readinessOf(seeded, {}, { today: TODAY }).state, 'none', 'state without preparation slices (backward compatibility)')
  })

  await test('FINAL · preparation tasks: own visit only, open status only, validated, acknowledgement once', () => {
    const s = withPrep(apt())
    assertEqual(PS.applyPrepTask(s, 'APT-T1', 'instructions', { acknowledged: true }, OTHER).error, 'not-your-appointment', 'another patient completed a step')
    assertEqual(PS.applyPrepTask(s, 'APT-T1', 'instructions', { acknowledged: true }, { role: 'reception', orgId: 'pr1' }).error, 'role-not-allowed', 'staff completed a patient step')
    assertEqual(PS.applyPrepTask(s, 'APT-T1', 'instructions', { acknowledged: true }, { role: 'guest' }).error, 'role-not-allowed', 'a guest completed a step')
    const ack = PS.applyPrepTask(s, 'APT-T1', 'instructions', { acknowledged: true }, PAT, { at: 'T1' })
    assert(ack.ok && ack.record.tasks.instructions.done && ack.record.tasks.instructions.at === 'T1', 'acknowledgement not recorded')
    assertEqual(PS.applyPrepTask({ ...s, preparation: { 'APT-T1': ack.record } }, 'APT-T1', 'instructions', { acknowledged: true }, PAT).error, 'already', 'acknowledged twice')
    assertEqual(PS.applyPrepTask(s, 'APT-T1', 'instructions', {}, PAT).error, 'acknowledge-required', 'acknowledged without ticking')
    assertEqual(PS.applyPrepTask(s, 'APT-T1', 'form', { contactPhone: '123', companion: 'no' }, PAT).field, 'contactPhone', 'invalid phone accepted')
    assertEqual(PS.applyPrepTask(s, 'APT-T1', 'form', { contactPhone: '01001234567', companion: 'maybe' }, PAT).error, 'companion-required', 'invalid choice accepted')
    assertEqual(PS.applyPrepTask(s, 'APT-T1', 'form', { contactPhone: '01001234567', companion: 'no', note: 'x'.repeat(301) }, PAT).error, 'note-too-long', 'long note accepted')
    assert(PS.applyPrepTask(s, 'APT-T1', 'form', { contactPhone: '01001234567', companion: 'yes', note: 'Wheelchair access' }, PAT).ok, 'valid form refused')
    assert(PS.applyPrepTask(s, 'APT-T1', 'confirm-info', { phone: '+201001234567' }, PAT).ok, 'details confirmation refused')
    assertEqual(PS.applyPrepTask(s, 'APT-T1', 'payment', {}, PAT).error, 'not-a-task', 'payment completed as a task')
    assertEqual(PS.applyPrepTask(s, 'APT-T1', 'nope', {}, PAT).error, 'not-requested', 'unknown step accepted')
    assertEqual(PS.applyPrepTask({ ...s, appointments: [apt({ status: 'Pending' })] }, 'APT-T1', 'instructions', { acknowledged: true }, PAT).error, 'awaiting-confirmation', 'edited while pending')
    assertEqual(PS.applyPrepTask({ ...s, appointments: [apt({ status: 'Cancelled' })] }, 'APT-T1', 'instructions', { acknowledged: true }, PAT).error, 'prep-closed', 'edited after cancellation')
    assertEqual(PS.applyPrepTask({ ...s, preparation: {} }, 'APT-T1', 'instructions', { acknowledged: true }, PAT).error, 'no-preparation', 'edited a visit without preparation')
  })

  await test('FINAL · document step: linked to appointment, step, patient and provider; never reviewed; doctor may open, reception may not', () => {
    const s = withPrep(apt())
    const c = PS.checkPrepUpload(s, { apptId: 'APT-T1', itemId: 'document' }, PAT)
    assert(c.ok && c.providerId === 'pr1' && c.encounter === '#ENC-T1' && c.link.itemId === 'document', 'link not resolved')
    assertEqual(PS.checkPrepUpload(s, { apptId: 'APT-T1' }, OTHER).error, 'not-your-appointment', 'another patient linked a document')
    const inP = apt({ id: 'APT-T9', visit: 'In-person' })
    assertEqual(PS.checkPrepUpload(withPrep(inP), { apptId: 'APT-T9', itemId: 'document' }, PAT).error, 'not-requested', 'document linked where none was requested')
    const upload = { id: 'R-900', source: 'patient', patientId: 'P-1002', providerId: 'pr1', encounter: '#ENC-T1', linkedTo: c.link, status: 'Uploaded by Patient', history: [{ at: 'T2' }] }
    const st = { ...s, reports: [upload] }
    assertEqual(RD.readinessOf(apt(), st, { today: TODAY }).items.find(i => i.id === 'document').state, 'done', 'document step not derived from the upload')
    const doc = RD.doctorPrepView(st, apt(), { role: 'doctor', staffId: 'd1', orgId: 'pr1' }, { today: TODAY })
    assert(doc.documentIds.includes('R-900') && !doc.items.some(i => i.type === 'payment'), 'doctor view wrong (documents / finance)')
    const desk = RD.receptionPrepSummary(st, apt(), { role: 'reception', orgId: 'pr1' }, { today: TODAY })
    assert(desk.documentsProvided === 1 && !JSON.stringify(desk).includes('R-900'), 'reception sees document content or ids')
    assert(!JSON.stringify(desk.items).includes('contactPhone'), 'reception sees form answers')
    assertEqual(RD.receptionPrepSummary(st, apt(), { role: 'reception', orgId: 'pr2' }), null, 'other organisation sees the summary')
    assertEqual(RD.doctorPrepView(st, apt(), { role: 'doctor', staffId: 'd3', orgId: 'pr1' }), null, 'another doctor sees preparation')
    assertEqual(RD.receptionPrepSummary(st, apt(), { role: 'admin' }), null, 'platform admin sees patient preparation')
  })

  await test('FINAL · simulated payment: success, failure then retry, no duplicate, own confirmed visit only, unknown price never payable', () => {
    let s = withPrep(apt())
    const fail = PAY.simulatePayment(s, 'APT-T1', 'failed', PAT, { at: 'T1' })
    assert(fail.ok && fail.attempt.outcome === 'failed' && fail.attempt.reference === null && fail.attempt.simulated, 'failed attempt')
    s = { ...s, payments: [fail.attempt] }
    assertEqual(PAY.paymentStatusOf(s.payments, 'APT-T1').status, 'failed', 'failed status')
    assertEqual(RD.readinessOf(apt(), s, { today: TODAY }).state, 'attention', 'declined payment does not ask for attention')
    const ok = PAY.simulatePayment(s, 'APT-T1', 'succeeded', PAT, { at: 'T2' })
    assert(ok.ok && ok.attempt.attemptNo === 2 && ok.attempt.amount === 350 && ok.attempt.currency === 'EGP' && ok.attempt.reference, 'retry')
    s = { ...s, payments: [...s.payments, ok.attempt] }
    assertEqual(PAY.simulatePayment(s, 'APT-T1', 'succeeded', PAT).error, 'already-paid', 'paid twice')
    assertEqual(PAY.simulatePayment(s, 'APT-T1', 'maybe', PAT).error, 'outcome-invalid', 'unknown outcome')
    assertEqual(PAY.simulatePayment(withPrep(apt()), 'APT-T1', 'succeeded', OTHER).error, 'not-your-appointment', 'another patient paid')
    assertEqual(PAY.simulatePayment(withPrep(apt()), 'APT-T1', 'succeeded', { role: 'reception', orgId: 'pr1' }).error, 'role-not-allowed', 'staff paid for the patient')
    assertEqual(PAY.simulatePayment({ ...withPrep(apt()), appointments: [apt({ status: 'Pending' })] }, 'APT-T1', 'succeeded', PAT).error, 'awaiting-confirmation', 'paid before confirmation')
    assertEqual(PAY.simulatePayment(withPrep(labApt()), 'APT-L1', 'succeeded', PAT).error, 'no-online-payment', 'unknown lab price paid')
    const inP = apt({ id: 'APT-T2', visit: 'In-person' })
    assertEqual(PAY.simulatePayment(withPrep(inP), 'APT-T2', 'succeeded', PAT).error, 'no-online-payment', 'pay-at-facility paid online')
  })

  await test('FINAL · cancel and reschedule keep preparation and payments; no refund, no second payment', () => {
    let s = withPrep(apt())
    const ok = PAY.simulatePayment(s, 'APT-T1', 'succeeded', PAT, { at: 'T2' })
    s = { ...s, payments: [ok.attempt] }
    const cancelled = applyCancel(apt(), { reason: 'cant-attend', today: TODAY }).record
    assertEqual(PAY.paymentAfterChange(cancelled, s.payments), 'paid-before-cancellation', 'cancelled paid visit not flagged for a provider refund')
    assertEqual(PAY.paymentStatusOf(s.payments, 'APT-T1').status, 'paid', 'cancellation removed the payment')
    assertEqual(RD.readinessOf(cancelled, s, { today: TODAY }).state, 'closed', 'cancelled visit still preparing')
    const moved = { ...apt(), status: 'Pending', rescheduledFrom: { date: FUT, time: '10:00', status: 'Confirmed' } }
    assertEqual(RD.readinessOf(moved, s, { today: TODAY }).state, 'awaiting-confirmation', 'rescheduled request')
    const reconfirmed = { ...moved, status: 'Confirmed' }
    const det = PS.determinePreparation(reconfirmed, { orgs: ORGS, doctors, existing: s.preparation['APT-T1'] })
    assert(!det.created && det.record === s.preparation['APT-T1'], 're-confirmation reset the preparation')
    assertEqual(PAY.simulatePayment({ ...s, appointments: [reconfirmed] }, 'APT-T1', 'succeeded', PAT).error, 'already-paid', 'asked to pay again after reschedule')
    assertEqual(PAY.paymentAfterChange(reconfirmed, s.payments), 'paid-kept-after-reschedule', 'payment kept after reschedule')
  })

  await test('FINAL · readiness: none, required, partial, ready, attention; gating blocks joining only the online call', () => {
    const s0 = withPrep(apt())
    const r0 = RD.readinessOf(apt(), s0, { today: TODAY })
    assert(r0.state === 'required' && r0.required === 3 && r0.done === 0 && !r0.canJoin && r0.blockedBy === 'payment', 'initial readiness')
    assertEqual(RD.joinCheck(apt(), s0, { today: TODAY }).reason, 'advance-payment-required', 'join not gated')
    const s1 = { ...s0, preparation: { 'APT-T1': task(s0, 'APT-T1', 'confirm-info', { phone: '01001234567' }, 'T1') } }
    assertEqual(RD.readinessOf(apt(), s1, { today: TODAY }).state, 'partial', 'partial')
    const s2 = { ...s1, preparation: { 'APT-T1': task(s1, 'APT-T1', 'form', { contactPhone: '01001234567', companion: 'no' }, 'T2') } }
    const s3 = { ...s2, payments: [PAY.simulatePayment(s2, 'APT-T1', 'succeeded', PAT).attempt] }
    const r3 = RD.readinessOf(apt(), s3, { today: TODAY })
    assert(r3.state === 'ready' && r3.canJoin && r3.optional === 2 && r3.optionalDone === 0, 'ready with optional steps left')
    assert(RD.joinCheck(apt(), s3, { today: TODAY }).ok, 'join refused when ready')
    const soon = apt({ date: TODAY })
    assertEqual(RD.readinessOf(soon, withPrep(soon), { today: TODAY }).state, 'attention', 'visit today with open steps')
    const inP = apt({ id: 'APT-T3', visit: 'In-person' })
    const rin = RD.readinessOf(inP, withPrep(inP), { today: TODAY })
    assert(rin.canJoin && rin.required === 1 && rin.items.find(i => i.type === 'payment').level === 'informational', 'in-person visit gated')
    const pr3 = apt({ id: 'APT-T4', providerId: 'pr3', doctorId: 'd16' })
    assertEqual(RD.readinessOf(pr3, withPrep(pr3), { today: TODAY }).state, 'ready', 'only optional steps should read as ready')
    const pr2 = apt({ id: 'APT-T5', providerId: 'pr2', doctorId: 'd2', visit: 'In-person' })
    assertEqual(RD.readinessOf(pr2, withPrep(pr2), { today: TODAY }).state, 'none', 'no requirements → no preparation required')
    assertEqual(RD.readinessOf(apt({ status: 'Completed' }), s3, { today: TODAY }).state, 'closed', 'completed visit')
    assert(RD.prepTodo(s0, 'P-1002', { today: TODAY }).length === 1 && RD.prepTodo(s3, 'P-1002', { today: TODAY }).length === 0, 'dashboard to-do list')
    assertEqual(RD.patientPrepView(s3, apt(), 'P-1001'), null, 'another patient sees the preparation')
    const lab = labApt({ id: 'APT-L2' })
    const ls = RD.labPrepSummary(withPrep(lab), lab, { role: 'lab', orgId: 'pr4' })
    assert(ls.hasPreparation && ls.required === 1 && !JSON.stringify(ls).includes('payment'), 'lab summary wrong or shows payment')
    assertEqual(RD.labPrepSummary(withPrep(lab), lab, { role: 'lab', orgId: 'pr19' }), null, 'another lab sees the booking preparation')
  })

  await test('FINAL · notifications: preparation, readiness, reminder and payment items with stable ids; details links; no duplicates', () => {
    const base = withPrep(apt())
    const paid = PAY.simulatePayment(base, 'APT-T1', 'succeeded', PAT, { at: '2026-12-25T10:00:00Z' }).attempt
    const t1 = task(base, 'APT-T1', 'confirm-info', { phone: '01001234567' }, '2026-12-25T10:01:00Z')
    const t2 = task({ ...base, preparation: { 'APT-T1': t1 } }, 'APT-T1', 'form', { contactPhone: '01001234567', companion: 'no' }, '2026-12-25T10:02:00Z')
    const s = { ...base, preparation: { 'APT-T1': t2 }, payments: [paid], escalations: [], notes: [], audit: [] }
    s.appointments = [{ ...apt(), history: [{ status: 'Pending', by: 'Patient', at: '2026-12-24T09:00:00Z' }, { status: 'Confirmed', by: 'Reception 01', at: '2026-12-25T09:00:00Z' }] }]
    const list = N.deriveNotifications(s, { role: 'patient', patientId: 'P-1002' }, { today: TODAY })
    const ids = list.map(n => n.id)
    assert(ids.includes('prep:APT-T1:set') && ids.includes('prep:APT-T1:ready') && ids.includes('pay:' + paid.id), 'preparation notifications missing: ' + ids.join(','))
    assertEqual(list.find(n => n.id === 'appt:APT-T1:1').to, '/patient/appointments?tab=upcoming&open=APT-T1', 'confirmation does not open the appointment details')
    assertEqual(list.find(n => n.id === 'prep:APT-T1:set').to, '/patient/prepare/APT-T1', 'preparation link')
    assertEqual(list.find(n => n.id === 'prep:APT-T1:ready').at, '2026-12-25T10:02:00Z', 'ready time is the last required step')
    assertEqual(new Set(ids).size, ids.length, 'duplicate notification ids')
    assertEqual(JSON.stringify(N.deriveNotifications(s, { role: 'patient', patientId: 'P-1002' }, { today: TODAY }).map(n => n.id)), JSON.stringify(ids), 'ids not stable')
    assert(!N.deriveNotifications(s, { role: 'patient', patientId: 'P-1001' }, { today: TODAY }).some(n => n.ref === 'APT-T1'), 'another patient notified')
    assert(!N.deriveNotifications(s, { role: 'doctor', staffId: 'd1' }, { today: TODAY }).some(n => n.id.startsWith('pay:')), 'doctor notified about payment')
    const soon = apt({ date: TODAY })
    const rem = N.deriveNotifications({ ...withPrep(soon), escalations: [], notes: [], audit: [] }, { role: 'patient', patientId: 'P-1002' }, { today: TODAY })
    assert(rem.some(n => n.id === `prep:APT-T1:reminder:${TODAY}`), 'in-app reminder missing for a visit today')
  })

  await test('FINAL · UI wiring: D-1 component identity; joining checked against readiness; payment simulation labelled, no card fields', () => {
    const room = read('pages', 'teleconsult', 'TeleconsultPages.jsx')
    assert(/^function SimControls\(/m.test(room) && !/const SimControls = /.test(room), 'D-1: demo controls declared inside the room again')
    assert(/joinCheck\(/.test(room), 'joining the online visit is not checked against readiness')
    const prep = read('pages', 'patient', 'PreparePage.jsx')
    assert(/simulat/i.test(prep) && !/cvv|card number|cardNumber|expiry/i.test(prep), 'payment simulation must be labelled and must not ask for card data')
  })

  await test('FINAL · a11y: checkboxes and radios keep a visible keyboard focus outline despite the global input:focus reset', () => {
    const css = read('styles', 'global.css')
    assert(/input:focus,[^{]*\{[^}]*outline:\s*none/.test(css), 'expected the global text-input focus reset (context for this check)')
    assert(/input\[type="checkbox"\]:focus-visible,\s*input\[type="radio"\]:focus-visible\s*\{[^}]*outline:\s*2px solid/.test(css), 'checkbox / radio focus-visible outline missing')
  })

  await test('FINAL · Arabic: text in the mono face (tags, codes, dates) uses the self-hosted Arabic font, not a monospaced system fallback', () => {
    const css = read('styles', 'global.css')
    const fonts = read('styles', 'fonts.css')
    const mono = (css.match(/--font-mono:\s*([^;]+);/) || [])[1] || ''
    const fams = mono.split(',').map(f => f.trim().replace(/['"]/g, ''))
    assert(fams[0] === 'IBM Plex Mono', 'Latin text keeps IBM Plex Mono first')
    assert(fams.indexOf('Noto Sans Arabic') === 1, 'Noto Sans Arabic must follow IBM Plex Mono, before any system monospace fallback')
    assert(/font-family:\s*'Noto Sans Arabic'[^}]*unicode-range:\s*U\+0600-06FF/.test(fonts), 'Noto Sans Arabic is self-hosted for the Arabic range')
    assert(/\[dir="rtl"\]\s*\.tag:not\(\[dir="ltr"\]\)\s*\{\s*letter-spacing:\s*0/.test(css), 'Arabic tags have no letter-spacing')
  })
}
