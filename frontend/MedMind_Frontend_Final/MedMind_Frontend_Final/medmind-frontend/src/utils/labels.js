// Phase 4 · Arabic labels for values that stay in English in the data (filters and tests use the English value).
import { SPECIALTIES } from '../data/mockProviders.js'

const REPORT_CAT_AR = {
  'Laboratory Test': 'تحليل معملي',
  'Radiology / Imaging': 'أشعة وتصوير',
  'Medical Report': 'تقرير طبي',
  Prescription: 'وصفة طبية',
  'Clinical Documentation': 'توثيق سريري',
  Other: 'أخرى'
}
export const reportCat = (c, ar) => (ar ? REPORT_CAT_AR[c] || c : c)

const VISIT_AR = { 'In-person': 'حضوري', Online: 'عن بُعد' }
export const visitLabel = (v, ar) => (ar ? VISIT_AR[v] || v : v)

// Specialties that appear in provider data but are not in the 10-item SPECIALTIES filter list (kept at 10).
export const EXTRA_SPEC_AR = { Radiology: 'الأشعة' }
/** Specialty name in the interface language (the stored id stays English). */
export const specialtyLabel = (sp, ar) => (ar ? SPECIALTIES.find(x => x.id === sp)?.labelAr || EXTRA_SPEC_AR[sp] || sp : sp)

// Final phase · display labels for stored enum values (roles, account / organisation / document statuses).
// The stored value and every check made on it stay English; only the words shown change.

export const ROLE_AR = Object.freeze({
  Patient: 'مريض',
  Doctor: 'طبيب',
  Receptionist: 'موظف استقبال',
  'Laboratory Staff': 'موظف معمل',
  'Provider Admin': 'مدير منشأة',
  'Platform Admin': 'مدير المنصة'
})

export const ACCOUNT_STATUS_AR = Object.freeze({
  Active: 'نشط',
  Suspended: 'موقوف',
  Invited: 'مدعو',
  Inactive: 'غير نشط',
  Revoked: 'دعوة ملغاة'
})

export const ORG_STATUS_AR = Object.freeze({
  Active: 'نشط',
  Suspended: 'موقوف',
  'Pending verification': 'بانتظار التحقق',
  Pending: 'بانتظار التحقق',
  Inactive: 'غير نشط'
})

// Staff-facing document statuses (administrative views show the stage, never a result value).
export const REPORT_STATUS_AR = Object.freeze({
  Draft: 'مسودة',
  Processing: 'قيد المعالجة',
  'Under Review': 'قيد المراجعة',
  Reviewed: 'تمت المراجعة',
  Released: 'صادر',
  Amended: 'معدّل',
  'Uploaded by Patient': 'رفعه المريض',
  'Pending Review': 'بانتظار الاطلاع',
  Approved: 'معتمد',
  Rejected: 'مرفوض'
})

/** label(map, value, ar) → the Arabic label when there is one, otherwise the stored value. */
export const label = (map, value, ar) => (ar ? map[value] || value : value)
export const roleLabel = (role, ar) => label(ROLE_AR, role, ar)
export const accountStatusLabel = (st, ar) => label(ACCOUNT_STATUS_AR, st, ar)
export const orgStatusLabel = (st, ar) => label(ORG_STATUS_AR, st, ar)
export const reportStatusLabel = (st, ar) => label(REPORT_STATUS_AR, st, ar)
