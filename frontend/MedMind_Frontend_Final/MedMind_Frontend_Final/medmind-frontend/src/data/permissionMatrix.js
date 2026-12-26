// The permission matrix as IMPLEMENTED in the frontend prototype (Phase 2B Final, work package E).
// Shown read-only on the platform admin "Roles & permissions" screen and copied into
// docs/product-experience-implementation/phase-2b-final/PHASE_2B_FINAL_PERMISSIONS_MATRIX.md.
// `where` names the mock operation / rule that enforces the cell — not only a hidden button.
// Values: 'yes' · 'own' (own records / own organisation) · 'care' (care relationship) · 'add-on'
// (diagnostic_reviewer add-on, never own work) · 'metadata' (title, origin, date, status only) · 'no'.
export const MATRIX_ROLES = Object.freeze(['patient', 'doctor', 'reception', 'lab', 'provider', 'admin'])
export const MATRIX_ROLE_LABEL = Object.freeze({
  patient: ['Patient', 'المريض'], doctor: ['Doctor', 'الطبيب'], reception: ['Front desk', 'الاستقبال'],
  lab: ['Lab staff', 'فريق المعمل'], provider: ['Provider admin', 'مدير المنشأة'], admin: ['Platform admin', 'مدير المنصة']
})
export const CELL_LABEL = Object.freeze({
  yes: ['Yes', 'نعم'], own: ['Own', 'الخاص'], care: ['Care relationship', 'علاقة رعاية'], 'add-on': ['Reviewer add-on', 'إضافة المراجع'],
  metadata: ['Metadata only', 'بيانات وصفية فقط'], no: ['—', '—']
})

const row = (id, en, ar, cells, where) => ({ id, label: [en, ar], cells, where })
export const PERMISSION_MATRIX = Object.freeze([
  row('book', 'Request a booking (doctor or lab test)', 'طلب حجز (طبيب أو تحليل)', { patient: 'own' }, 'bookingService.validateRequest · DemoContext.requestBooking'),
  row('patient-change', 'Cancel or reschedule own booking', 'إلغاء أو إعادة جدولة حجزه', { patient: 'own' }, 'bookingService.applyCancel / applyReschedule'),
  row('desk', 'Confirm, move or cancel bookings at the desk', 'تأكيد الحجوزات أو نقلها أو إلغاؤها', { reception: 'own' }, 'appointmentLifecycle.checkTransition (lab bookings: lab front desk only)'),
  row('checkin', 'Check patients in / complete visits', 'تسجيل الحضور / إنهاء الزيارة', { reception: 'own' }, 'appointmentLifecycle.checkTransition (desk day)'),
  row('chart', 'Open a patient chart', 'فتح ملف المريض', { doctor: 'care' }, 'recordAccess.canOpenChart · DocChart'),
  row('notes', 'Write, edit and release clinical notes', 'كتابة الملاحظات السريرية وتعديلها وإصدارها', { doctor: 'own' }, 'DemoContext.saveNote / updateNote / releaseNote'),
  row('ai', 'Approve, reject and release AI drafts', 'اعتماد مسودات الذكاء الاصطناعي ورفضها وإصدارها', { doctor: 'own' }, 'DemoContext.aiGuard · recordAccess.applyAIRelease'),
  row('records', 'Read results, notes and documents', 'قراءة النتائج والملاحظات والمستندات', { patient: 'own', doctor: 'care', lab: 'own', provider: 'metadata' }, 'recordAccess.patientCanSee / staffAccess'),
  row('upload', 'Upload a document to own record', 'رفع مستند إلى سجله', { patient: 'own' }, 'recordAccess.validateUpload (re-checked in state)'),
  row('specimen', 'Collect specimens, enter and submit results', 'سحب العينات وإدخال النتائج وإرسالها', { lab: 'own' }, 'labWorkflow.checkCollect / buildResultDraft / applySubmit'),
  row('release', 'Approve and release lab results', 'اعتماد نتائج المعمل وإصدارها', { lab: 'add-on' }, 'labWorkflow.applyReview / applyRelease (four-eyes)'),
  row('inspect', 'Inspect patient uploads (never verify)', 'الاطلاع على ملفات المرضى (دون توثيق)', { doctor: 'care', lab: 'own' }, 'recordAccess.applyStaffUploadReview · labWorkflow.applyUploadReview'),
  row('escalation', 'Handle front-desk requests from the assistant', 'معالجة طلبات المساعد للاستقبال', { reception: 'own' }, 'escalationService.applyTransition'),
  row('invite', 'Invite staff (demo preview, no e-mail sent)', 'دعوة الموظفين (معاينة تجريبية دون إرسال بريد)', { provider: 'own' }, 'adminPolicy.validateInvite (own organisation, never an admin role)'),
  row('staff-status', 'Suspend, reactivate or revoke staff accounts', 'إيقاف حسابات الموظفين أو إعادة تفعيلها أو إلغاء دعوتها', { provider: 'own', admin: 'yes' }, 'adminPolicy.checkStatusChange (never own account; last platform admin kept)'),
  row('addon', 'Assign the diagnostic reviewer add-on', 'تعيين إضافة المراجع التشخيصي', { provider: 'own' }, 'adminPolicy.checkAddOn'),
  row('config', 'Branches, services and doctor profile status', 'الفروع والخدمات وحالة ملفات الأطباء', { provider: 'own' }, 'adminPolicy.validateBranch / checkBranchStatus / checkServiceToggle / checkDoctorStatus'),
  row('orgs', 'Create, edit, suspend or activate providers', 'إنشاء المنشآت أو تعديلها أو إيقافها أو تفعيلها', { admin: 'yes' }, 'DemoContext.createOrg / editOrg / suspendOrg / setOrgStatus'),
  row('roles', 'Change an account’s role (never to Platform Admin)', 'تغيير دور حساب (وليس إلى مدير منصة)', { admin: 'yes' }, 'adminPolicy.checkRoleChange'),
  row('audit', 'Read the audit log', 'قراءة سجل التدقيق', { provider: 'own', admin: 'yes' }, 'AdminAudit · provider dashboard (own organisation)')
])

export const cellOf = (rowDef, role) => rowDef.cells[role] || 'no'
