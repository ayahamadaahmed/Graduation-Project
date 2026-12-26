// Messages for services/adminPolicy refusals (English / Arabic). Shared by the provider and platform consoles.
const M = {
  'not-authorised': ['Your account can’t make this change.', 'لا يمكن لحسابك إجراء هذا التغيير.'],
  'provider-suspended': ['Your organisation is suspended, so no changes can be made.', 'منشأتك موقوفة، لذا لا يمكن إجراء تغييرات.'],
  'name-required': ['Enter a name (at least 2 characters).', 'أدخل اسمًا (حرفان على الأقل).'],
  'name-too-long': ['The name is too long.', 'الاسم طويل جدًا.'],
  'email-invalid': ['Enter a valid e-mail address.', 'أدخل بريدًا إلكترونيًا صحيحًا.'],
  'email-in-use': ['An account with this e-mail already exists.', 'يوجد حساب بهذا البريد بالفعل.'],
  'role-escalation': ['Admin roles can’t be given from here. Platform admins invite provider admins.', 'لا يمكن منح أدوار الإدارة من هنا. مدير المنصة يدعو مديري المنشآت.'],
  'role-not-allowed-here': ['This role isn’t available for this type of organisation.', 'هذا الدور غير متاح لهذا النوع من المنشآت.'],
  'role-not-allowed': ['This role can’t be assigned.', 'لا يمكن تعيين هذا الدور.'],
  'cannot-change-own-account': ['You can’t change your own account.', 'لا يمكنك تغيير حسابك.'],
  'other-provider': ['This account belongs to another organisation.', 'هذا الحساب يتبع منشأة أخرى.'],
  'invalid-transition': ['This status change isn’t possible.', 'تغيير الحالة هذا غير ممكن.'],
  'last-platform-admin': ['The last active platform admin can’t be suspended.', 'لا يمكن إيقاف آخر مدير منصة نشط.'],
  'reason-required': ['Enter a reason (at least 3 characters).', 'أدخل سببًا (3 أحرف على الأقل).'],
  'text-too-long': ['The text is too long.', 'النص طويل جدًا.'],
  'add-on-not-applicable': ['The reviewer add-on is only for laboratory staff of a laboratory.', 'إضافة المراجع مخصصة لفريق المعمل فقط.'],
  'account-not-active': ['The account isn’t active.', 'الحساب غير نشط.'],
  'no-change': ['Nothing to change.', 'لا يوجد ما يتغير.'],
  'branch-exists': ['A branch with this name already exists.', 'يوجد فرع بهذا الاسم بالفعل.'],
  'phone-invalid': ['Enter a phone number with digits only (6–20).', 'أدخل رقم هاتف بالأرقام فقط (6–20).'],
  'branch-rename-not-supported': ['Branch names can’t be changed: bookings and doctors refer to them.', 'لا يمكن تغيير اسم الفرع: الحجوزات والأطباء مرتبطون به.'],
  'last-branch': ['The last active branch can’t be deactivated.', 'لا يمكن إيقاف آخر فرع نشط.'],
  'not-found': ['This item no longer exists.', 'هذا العنصر غير موجود.'],
  'platform-admin-allowlist': ['Platform admin rights come from the configured allowlist, not from this screen.', 'صلاحيات مدير المنصة تأتي من القائمة المعتمدة، وليس من هذه الشاشة.'],
  'patient-account-fixed': ['Patient accounts can’t be turned into staff accounts (or back).', 'لا يمكن تحويل حساب مريض إلى حساب موظف (أو العكس).'],
  'doctor-profile-required': ['Doctor accounts need a doctor profile, created by the provider. The role can’t be switched here.', 'حسابات الأطباء تحتاج ملف طبيب تنشئه المنشأة. لا يمكن تبديل الدور هنا.']
}

export function adminError(res, ar = false) {
  const code = res?.error
  if (code === 'branch-in-use') {
    return ar
      ? `الفرع مستخدم: ${res.bookings || 0} حجز قادم و${res.doctors || 0} طبيب. انقلها أو ألغها أولًا.`
      : `This branch is in use: ${res.bookings || 0} upcoming booking(s) and ${res.doctors || 0} doctor(s). Move or cancel them first.`
  }
  if (code === 'doctor-has-appointments') {
    return ar
      ? `لدى الطبيب ${res.bookings} حجز قادم. أعد جدولتها أو ألغها أولًا؛ لا يُلغى أي حجز تلقائيًا.`
      : `This doctor has ${res.bookings} upcoming booking(s). Reschedule or cancel them first — nothing is cancelled automatically.`
  }
  const m = M[code]
  return m ? m[ar ? 1 : 0] : (ar ? 'تعذر إجراء التغيير.' : 'The change could not be made.')
}
