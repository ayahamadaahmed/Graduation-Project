// MedMind administration rules — provider admin (WP C) and platform admin (WP D), Phase 2B Final.
//
// Plain JS, unit-tested under Node. Every admin change in the demo goes through these checks inside the
// shared-state operations (DemoContext → mutate), not only through hidden buttons. A real backend must
// enforce the same rules server-side; nothing here is a security boundary.
//
// Documented sources (discovery docs 03 §3.5/§3.6, 17_Screen_Handoff PA-01..PA-03):
//   - Platform admin: creates and suspends providers, invites provider admins; platform-admin rights come
//     from an e-mail allowlist (PLATFORM_ADMIN_EMAILS), never from a role picker.
//   - Provider admin: creates doctors, invites staff, assigns the `diagnostic_reviewer` add-on; one
//     membership role per provider plus that optional add-on.
//   - Provider admin has no clinical read (doc 03 §3.8).
// Conservative demo rules (documented as such, not as production policy):
//   - provider admins invite Receptionist + Doctor (clinics) or Receptionist + Laboratory Staff (labs);
//     an invitation is a preview — no e-mail is sent, the account stays "Invited";
//   - nobody changes their own account; Doctor accounts need a doctor profile, so a role change to or
//     from Doctor is refused; patient accounts are never turned into staff accounts (or back);
//   - deactivating a doctor or a branch with upcoming bookings is refused (reschedule or cancel first);
//     a lab test taken off the menu stops NEW bookings only — existing bookings stay as booked;
//   - branch creation by provider admins stays a labelled demo rule while DEC-08 is open.
import { isLabProvider } from './bookingService.js'

export const ROLE_KEY = Object.freeze({ Patient: 'patient', Doctor: 'doctor', Receptionist: 'reception', 'Laboratory Staff': 'lab', 'Provider Admin': 'provider', 'Platform Admin': 'admin' })
export const roleKeyOf = role => ROLE_KEY[role] || null
export const STAFF_ROLES = Object.freeze(['Doctor', 'Receptionist', 'Laboratory Staff', 'Provider Admin'])
export const ACTIVE_APPT = Object.freeze(['Pending', 'Confirmed', 'Checked In'])
export const REASON_MIN = 3
export const REASON_MAX = 300
export const NAME_MAX = 80
export const BRANCH_NAME_MAX = 60
export const ADDRESS_MAX = 120
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/
const PHONE_RE = /^\+?[0-9 ()-]{6,20}$/

const no = (error, extra) => ({ ok: false, error, ...(extra || {}) })
const yes = extra => ({ ok: true, ...(extra || {}) })
const norm = v => String(v || '').trim()
const lower = v => norm(v).toLowerCase()

export function checkReason(reason) {
  const t = norm(reason)
  if (t.length < REASON_MIN) return no('reason-required')
  if (t.length > REASON_MAX) return no('text-too-long')
  return yes({ reason: t })
}

/** Upcoming active appointments matching pred (from today on). */
export const upcomingWhere = (s, pred, today) =>
  (s?.appointments || []).filter(a => ACTIVE_APPT.includes(a.status) && String(a.date) >= today && pred(a))

// ---------------------------------------------------------------------------
// Staff accounts
// ---------------------------------------------------------------------------

/** Roles a provider admin may invite at this organisation (never an admin role). */
export const invitableRoles = org => (isLabProvider(org) ? ['Receptionist', 'Laboratory Staff'] : ['Receptionist', 'Doctor'])

export const staffOf = (s, orgId) => (s?.users || []).filter(u => u.orgId === orgId && u.role !== 'Patient')

const nextUserId = users => 'U-' + ((users || []).reduce((mx, u) => { const n = /^U-(\d+)$/.exec(String(u.id || '')); return n ? Math.max(mx, Number(n[1])) : mx }, 0) + 1)

export function validateInvite(s, actor, org, input = {}) {
  if (actor?.role !== 'provider' || !org || actor.orgId !== org.id) return no('not-authorised')
  if (org.status && org.status !== 'Active') return no('provider-suspended')
  const name = norm(input.name)
  const email = lower(input.email)
  if (name.length < 2) return no('name-required', { field: 'name' })
  if (name.length > NAME_MAX) return no('name-too-long', { field: 'name' })
  if (!EMAIL_RE.test(email)) return no('email-invalid', { field: 'email' })
  if ((s?.users || []).some(u => lower(u.email) === email)) return no('email-in-use', { field: 'email' })
  if (['Provider Admin', 'Platform Admin'].includes(input.role)) return no('role-escalation', { field: 'role' })
  if (!invitableRoles(org).includes(input.role)) return no('role-not-allowed-here', { field: 'role' })
  return yes({ name, email })
}

export function buildInvite(s, actor, org, input, { at = new Date().toISOString() } = {}) {
  const v = validateInvite(s, actor, org, input)
  if (!v.ok) return v
  return yes({
    record: {
      id: nextUserId(s.users), name: v.name, email: v.email, role: input.role, orgId: org.id, status: 'Invited', last: 'Never signed in',
      invitedBy: actor.name, invitedAt: at, history: [{ status: 'Invited', at, by: actor.name, note: 'Invitation prepared (demo — no e-mail sent)' }]
    }
  })
}

export function invitationPreview(org, input = {}) {
  const name = norm(input.name) || '[name]'
  return {
    to: lower(input.email) || '[e-mail]',
    subject: `You're invited to ${org?.name || 'your clinic'} on MedMind`,
    body: `Hello ${name},\n\n${org?.name || 'Your organisation'} invited you to MedMind as ${input.role || '[role]'}. ` +
      'Open the link in this e-mail to set your password and sign in.\n\nThis is a demo preview. No e-mail is sent and no link exists.'
  }
}

// Allowed account status changes.
const STATUS_FLOW = { Active: ['Suspended'], Suspended: ['Active'], Invited: ['Revoked'] }

/**
 * Account status change. actor: provider (own organisation's staff, never admins) or admin (platform).
 * Suspending needs a reason; nobody changes their own account; the last active platform admin stays.
 */
export function checkStatusChange(s, actor, user, to, reason) {
  if (!user) return no('not-found')
  if (!actor || !['provider', 'admin'].includes(actor.role)) return no('not-authorised')
  if (actor.email && lower(actor.email) === lower(user.email)) return no('cannot-change-own-account')
  if (actor.role === 'provider') {
    if (user.orgId !== actor.orgId || user.role === 'Patient') return no('other-provider')
    if (['Provider Admin', 'Platform Admin'].includes(user.role)) return no('not-authorised')
  }
  if (!(STATUS_FLOW[user.status] || []).includes(to)) return no('invalid-transition')
  if (user.role === 'Platform Admin' && to === 'Suspended' &&
    (s?.users || []).filter(u => u.role === 'Platform Admin' && u.status === 'Active').length <= 1) return no('last-platform-admin')
  if (to === 'Suspended' || to === 'Revoked') {
    const r = checkReason(reason)
    if (!r.ok) return r
    return yes({ reason: r.reason })
  }
  return yes({ reason: norm(reason) })
}

export function applyStatusChange(s, actor, user, to, reason, { at = new Date().toISOString() } = {}) {
  const v = checkStatusChange(s, actor, user, to, reason)
  if (!v.ok) return v
  return yes({
    record: {
      ...user, status: to, ...(to === 'Suspended' ? { suspendReason: v.reason } : {}),
      history: [...(user.history || []), { status: to, at, by: actor.name, role: actor.role, note: v.reason || '' }]
    }
  })
}

/** Platform admin role change (with a reason). Provider admins never change roles. */
export function checkRoleChange(s, actor, user, role, reason, orgs = []) {
  if (!user) return no('not-found')
  if (actor?.role !== 'admin') return no('not-authorised')
  if (actor.email && lower(actor.email) === lower(user.email)) return no('cannot-change-own-account')
  if (role === 'Platform Admin' || user.role === 'Platform Admin') return no('platform-admin-allowlist')
  if (role === 'Patient' || user.role === 'Patient') return no('patient-account-fixed')
  if (role === user.role) return no('no-change')
  if (role === 'Doctor' || user.role === 'Doctor') return no('doctor-profile-required')
  if (!STAFF_ROLES.includes(role)) return no('role-not-allowed')
  const org = orgs.find(o => o.id === user.orgId)
  if (role === 'Laboratory Staff' && !isLabProvider(org)) return no('role-not-allowed-here')
  const r = checkReason(reason)
  if (!r.ok) return r
  return yes({ reason: r.reason })
}

export function applyRoleChange(s, actor, user, role, reason, orgs, { at = new Date().toISOString() } = {}) {
  const v = checkRoleChange(s, actor, user, role, reason, orgs)
  if (!v.ok) return v
  const { addOns, ...rest } = user
  // The reviewer add-on belongs to lab staff only; it does not survive a role change.
  return yes({
    record: {
      ...rest, ...(role === 'Laboratory Staff' && addOns ? { addOns } : {}), role,
      history: [...(user.history || []), { status: `Role: ${user.role} → ${role}`, at, by: actor.name, role: actor.role, note: v.reason }]
    }
  })
}

/** diagnostic_reviewer add-on: provider admin of the same laboratory, lab staff only. */
export function checkAddOn(s, actor, user, on, orgs = [], addOn = 'diagnostic_reviewer') {
  if (!user) return no('not-found')
  if (actor?.role !== 'provider' || user.orgId !== actor.orgId) return no('not-authorised')
  if (!isLabProvider(orgs.find(o => o.id === user.orgId))) return no('add-on-not-applicable')
  if (user.role !== 'Laboratory Staff') return no('add-on-not-applicable')
  if (user.status !== 'Active') return no('account-not-active')
  const has = (user.addOns || []).includes(addOn)
  if (has === !!on) return no('no-change')
  const reviewersLeft = staffOf(s, user.orgId).filter(u => u.status === 'Active' && (u.addOns || []).includes(addOn) && u.id !== user.id).length
  return yes({ reviewersLeft })
}

export function applyAddOn(s, actor, user, on, orgs, { at = new Date().toISOString(), addOn = 'diagnostic_reviewer' } = {}) {
  const v = checkAddOn(s, actor, user, on, orgs, addOn)
  if (!v.ok) return v
  const addOns = on ? [...(user.addOns || []), addOn] : (user.addOns || []).filter(x => x !== addOn)
  return yes({
    reviewersLeft: v.reviewersLeft,
    record: { ...user, addOns, history: [...(user.history || []), { status: on ? 'Reviewer add-on assigned' : 'Reviewer add-on removed', at, by: actor.name, role: actor.role }] }
  })
}

// ---------------------------------------------------------------------------
// Organisation configuration (provider admin, own organisation only)
// ---------------------------------------------------------------------------

const ownOrg = (actor, org) => actor?.role === 'provider' && !!org && actor.orgId === org.id

export const activeBranches = org => (org?.branches || []).filter(b => b.status !== 'Inactive')

export function validateBranch(actor, org, input = {}, { editingId } = {}) {
  if (!ownOrg(actor, org)) return no('not-authorised')
  const name = norm(input.name)
  if (name.length < 2) return no('name-required', { field: 'name' })
  if (name.length > BRANCH_NAME_MAX) return no('name-too-long', { field: 'name' })
  if ((org.branches || []).some(b => b.id !== editingId && lower(b.name) === lower(name))) return no('branch-exists', { field: 'name' })
  const address = norm(input.address)
  if (address.length > ADDRESS_MAX) return no('text-too-long', { field: 'address' })
  const phone = norm(input.phone)
  if (phone && !PHONE_RE.test(phone)) return no('phone-invalid', { field: 'phone' })
  if (editingId) {
    const cur = (org.branches || []).find(b => b.id === editingId)
    if (!cur) return no('not-found')
    // Renaming would orphan bookings and doctors that reference the branch by name.
    if (lower(cur.name) !== lower(name)) return no('branch-rename-not-supported', { field: 'name' })
  }
  return yes({ name, address, phone })
}

export function checkBranchStatus(s, actor, org, branchId, to, today, doctors = []) {
  if (!ownOrg(actor, org)) return no('not-authorised')
  const b = (org.branches || []).find(x => x.id === branchId)
  if (!b) return no('not-found')
  if (!['Active', 'Inactive'].includes(to) || (b.status || 'Active') === to) return no('no-change')
  if (to === 'Inactive') {
    if (activeBranches(org).length <= 1) return no('last-branch')
    const bookings = upcomingWhere(s, a => a.providerId === org.id && lower(a.branch) === lower(b.name), today)
    const docs = doctors.filter(d => d.providerId === org.id && lower(d.branch) === lower(b.name) && !isDoctorInactive(s, d.id))
    if (bookings.length || docs.length) return no('branch-in-use', { bookings: bookings.length, doctors: docs.length })
  }
  return yes({ branch: b })
}

export const isDoctorInactive = (s, doctorId) => s?.doctorEdits?.[doctorId]?.status === 'Inactive'

export function checkDoctorStatus(s, actor, doctor, to, reason, today) {
  if (!doctor) return no('not-found')
  if (actor?.role !== 'provider' || doctor.providerId !== actor.orgId) return no('not-authorised')
  const cur = isDoctorInactive(s, doctor.id) ? 'Inactive' : 'Active'
  if (!['Active', 'Inactive'].includes(to) || cur === to) return no('no-change')
  if (to === 'Inactive') {
    const r = checkReason(reason)
    if (!r.ok) return r
    const n = upcomingWhere(s, a => a.doctorId === doctor.id, today).length
    if (n) return no('doctor-has-appointments', { bookings: n })
    return yes({ reason: r.reason })
  }
  return yes({ reason: '' })
}

export function checkServiceToggle(s, actor, org, name, on, today) {
  if (!ownOrg(actor, org)) return no('not-authorised')
  if (!(org.services || []).includes(name)) return no('not-found')
  const off = (org.servicesOff || []).includes(name)
  if (off === !on) return no('no-change')
  const kept = upcomingWhere(s, a => a.providerId === org.id && a.kind === 'lab' && a.serviceName === name, today).length
  return yes({ kept })
}

// ---------------------------------------------------------------------------
// Derived figures for the admin dashboards (never stored, never invented)
// ---------------------------------------------------------------------------

export function providerFigures(s, org, today, doctors = []) {
  const id = org?.id
  const appts = (s?.appointments || []).filter(a => a.providerId === id)
  const staff = staffOf(s, id)
  const docs = doctors.filter(d => d.providerId === id)
  return {
    today: appts.filter(a => a.date === today && a.status !== 'Cancelled').length,
    pendingRequests: appts.filter(a => a.status === 'Pending' && String(a.date) >= today).length,
    checkedInToday: appts.filter(a => a.date === today && a.status === 'Checked In').length,
    upcomingConfirmed: appts.filter(a => a.status === 'Confirmed' && String(a.date) >= today).length,
    staffActive: staff.filter(u => u.status === 'Active').length,
    staffInvited: staff.filter(u => u.status === 'Invited').length,
    staffSuspended: staff.filter(u => u.status === 'Suspended').length,
    doctorsActive: docs.filter(d => !isDoctorInactive(s, d.id)).length,
    doctorsInactive: docs.filter(d => isDoctorInactive(s, d.id)).length,
    branchesActive: activeBranches(org).length,
    reportsInProgress: (s?.reports || []).filter(r => r.providerId === id && ['Draft', 'Processing', 'Under Review', 'Reviewed', 'Pending Review', 'Uploaded by Patient'].includes(r.status)).length
  }
}

export function platformFigures(s, orgs = [], doctors = [], patients = []) {
  const users = s?.users || []
  const allPatients = s?.patients?.length ? s.patients : patients
  return {
    providers: orgs.length,
    providersActive: orgs.filter(o => o.status === 'Active').length,
    providersSuspended: orgs.filter(o => o.status === 'Suspended').length,
    users: users.length,
    usersSuspended: users.filter(u => u.status === 'Suspended').length,
    usersInvited: users.filter(u => u.status === 'Invited').length,
    patients: allPatients.length,
    doctorsActive: doctors.filter(d => !isDoctorInactive(s, d.id)).length,
    appointments: (s?.appointments || []).length
  }
}
