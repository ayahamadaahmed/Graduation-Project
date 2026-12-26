import 'package:flutter/material.dart';

/// Minimal AR/EN strings. Arabic is the default; numerals stay Western.
/// Replace with ARB + gen-l10n when the string count grows.
extension L10nX on BuildContext {
  bool get isAr => Localizations.localeOf(this).languageCode == 'ar';

  /// Inline bilingual string: `context.t('عربي', 'English')`.
  String t(String ar, String en) => isAr ? ar : en;

  String tr(String key, [Map<String, String> args = const {}]) {
    final lang = isAr ? 'ar' : 'en';
    var s = _strings[key]?[lang] ?? key;
    args.forEach((k, v) => s = s.replaceAll('{$k}', v));
    return s;
  }
}

const _strings = <String, Map<String, String>>{
  // shell
  'tagline': {'ar': 'رعاية أوضح، خطوة بخطوة', 'en': 'Clearer care, step by step'},
  'welcome.title': {
    'ar': 'حجز المواعيد ونتائجك الطبية في مكان واحد',
    'en': 'Appointments and medical results in one place'
  },
  'welcome.body': {
    'ar':
        'عيادات ومستشفيات ومعامل في مصر. اعرف المواعيد المتاحة والأسعار، وتابع نتائجك عندما يصدرها مقدم الخدمة.',
    'en':
        'Clinics, hospitals and labs in Egypt. See available times and prices, and follow your results when your provider releases them.'
  },
  'language': {'ar': 'اللغة', 'en': 'Language'},
  'continue': {'ar': 'متابعة', 'en': 'Continue'},
  'choose.title': {'ar': 'كيف ستستخدم MedMind؟', 'en': 'How will you use MedMind?'},
  'choose.patient': {'ar': 'أنا مريض', 'en': "I'm a patient"},
  'choose.patient.body': {
    'ar': 'ابحث عن طبيب أو معمل، واعرف المواعيد، وتابع نتائجك.',
    'en': 'Find a doctor or lab, see times, and follow your results.'
  },
  'choose.pro': {
    'ar': 'أعمل في عيادة أو مستشفى أو معمل',
    'en': 'I work at a clinic, hospital or lab'
  },
  'choose.pro.body': {
    'ar': 'سجّل الدخول بحساب مؤسستك أو بدعوة من المسؤول.',
    'en': "Sign in with your organisation's account or an invitation from your admin."
  },
  'choose.later': {
    'ar': 'يمكن التغيير لاحقًا من الإعدادات.',
    'en': 'You can change this later in settings.'
  },
  'pro.unavailable.title': {
    'ar': 'تطبيق المهنيين غير متاح هنا',
    'en': 'Professional app not in this build'
  },
  'pro.unavailable.body': {
    'ar': 'هذه النسخة مخصصة للمرضى فقط.',
    'en': 'This build is for patients only.'
  },
  'ok': {'ar': 'حسنًا', 'en': 'OK'},
  'offline.title': {'ar': 'تعذّر الوصول إلى MedMind', 'en': "Can't reach MedMind"},
  'offline.body': {
    'ar':
        'تحقق من اتصالك بالإنترنت. إذا كان الاتصال يعمل، فقد تكون الخدمة تحت الصيانة لفترة قصيرة.',
    'en':
        'Check your internet connection. If it works, the service may be briefly down for maintenance.'
  },
  'retry': {'ar': 'إعادة المحاولة', 'en': 'Try again'},
  'offline.saved': {'ar': 'عرض ما حفظناه سابقًا', 'en': 'View what we saved earlier'},
  'saved.unavailable': {
    'ar': 'لا توجد بيانات محفوظة بعد.',
    'en': 'Nothing is saved on this device yet.'
  },
  'error.title': {'ar': 'حدث خطأ من جانبنا', 'en': 'Something went wrong on our side'},
  'error.body': {
    'ar': 'لم نفقد أي بيانات. حاول مرة أخرى بعد قليل. إذا تكرر الأمر، أرسل رقم الطلب للدعم.',
    'en': "You haven't lost any data. Try again shortly. If it keeps happening, send the request ID to support."
  },
  'request.id': {'ar': 'رقم الطلب', 'en': 'Request ID'},
  'copy': {'ar': 'نسخ', 'en': 'Copy'},
  'copied': {'ar': 'تم نسخ رقم الطلب', 'en': 'Request ID copied'},
  'session.title': {'ar': 'انتهت جلستك', 'en': 'Your session ended'},
  'session.body': {
    'ar': 'سجّلنا خروجك لحماية حسابك لأن الجلسة انتهت. سجّل الدخول للمتابعة من حيث توقفت.',
    'en': 'We signed you out to protect your account because the session ended. Sign in to continue where you left off.'
  },
  'about.title': {'ar': 'عن MedMind والشروط', 'en': 'About MedMind and terms'},
  'about.emergency.title': {'ar': 'رقم الطوارئ قيد التحقق', 'en': 'Emergency number being verified'},
  'about.emergency.body': {
    'ar': 'في حالة الطوارئ اتصل بخدمة الإسعاف المحلية. الرقم المعروض في التطبيق (123) لم يُعتمد نهائيًا بعد.',
    'en': 'In an emergency call your local ambulance service. The number shown in the app (123) is not final yet.'
  },
  'about.terms': {'ar': 'شروط الاستخدام', 'en': 'Terms of use'},
  'about.privacy': {'ar': 'إشعار الخصوصية', 'en': 'Privacy notice'},
  'about.consent': {'ar': 'الموافقة على معالجة البيانات', 'en': 'Consent to data processing'},
  'about.disclaimer': {'ar': 'إخلاء المسؤولية الطبية', 'en': 'Medical disclaimer'},
  'about.disclaimer.sub': {'ar': 'MedMind لا يقدم تشخيصًا طبيًا', 'en': 'MedMind does not provide medical diagnosis'},
  'about.licenses': {'ar': 'تراخيص البرمجيات', 'en': 'Software licences'},
  'about.draft': {'ar': 'مسودة · بانتظار المراجعة القانونية', 'en': 'Draft · pending legal review'},
  'about.draft.body': {
    'ar': 'هذا النص مسودة مؤقتة بانتظار المراجعة القانونية.',
    'en': 'This text is a temporary draft pending legal review.'
  },
  'version': {'ar': 'الإصدار', 'en': 'Version'},
  // auth
  'signin.title': {'ar': 'تسجيل الدخول', 'en': 'Sign in'},
  'signin.sub': {'ar': 'استخدم رقمك القومي وكلمة المرور.', 'en': 'Use your national ID and password.'},
  'nid': {'ar': 'الرقم القومي', 'en': 'National ID'},
  'nid.helper': {'ar': '14 رقمًا كما في بطاقتك', 'en': '14 digits, as on your ID card'},
  'password': {'ar': 'كلمة المرور', 'en': 'Password'},
  'password.show': {'ar': 'إظهار كلمة المرور', 'en': 'Show password'},
  'password.hide': {'ar': 'إخفاء كلمة المرور', 'en': 'Hide password'},
  'forgot': {'ar': 'نسيت كلمة المرور؟', 'en': 'Forgot your password?'},
  'signin.submitting': {'ar': 'جارٍ تسجيل الدخول...', 'en': 'Signing in...'},
  'signin.activate.pre': {'ar': 'زرت مقدم خدمة على MedMind من قبل؟ ', 'en': 'Visited a provider on MedMind before? '},
  'signin.activate.link': {'ar': 'فعّل حسابك', 'en': 'Activate your account'},
  'signin.new': {'ar': 'جديد على MedMind؟ كيف تحصل على حساب', 'en': 'New to MedMind? How to get an account'},
  'signin.pro': {'ar': 'أعمل في مؤسسة طبية ←', 'en': 'I work at a medical organisation →'},
  'err.invalid.title': {'ar': 'لم نتمكن من تسجيل دخولك', 'en': "We couldn't sign you in"},
  'err.invalid.body': {'ar': 'تأكد من الرقم القومي وكلمة المرور ثم حاول مرة أخرى.', 'en': 'Check your national ID and password, then try again.'},
  'err.invalid.field': {'ar': 'بيانات الدخول غير صحيحة', 'en': 'Incorrect sign-in details'},
  'err.locked.title': {'ar': 'تم إيقاف تسجيل الدخول مؤقتًا', 'en': 'Sign-in is paused for now'},
  'err.locked.body': {'ar': 'محاولات كثيرة غير صحيحة. حاول مرة أخرى بعد حوالي 15 دقيقة.', 'en': 'Too many incorrect attempts. Try again in about 15 minutes.'},
  'err.network': {'ar': 'تعذّر الاتصال بالخادم. تحقق من الإنترنت وعنوان الـ API.', 'en': "Can't reach the server. Check your internet and the API address."},
  'err.timeout': {'ar': 'تأخر الخادم في الرد. حاول مرة أخرى.', 'en': 'The server took too long. Try again.'},
  'err.generic': {'ar': 'حدث خطأ غير متوقع. حاول مرة أخرى.', 'en': 'Something unexpected happened. Try again.'},
  'err.nid': {'ar': 'الرقم القومي يجب أن يكون 14 رقمًا', 'en': 'National ID must be 14 digits'},
  'err.required': {'ar': 'هذا الحقل مطلوب', 'en': 'This field is required'},
  'err.phone': {'ar': 'رقم هاتف غير صحيح', 'en': 'Invalid phone number'},
  'err.pw.short': {'ar': '10 أحرف على الأقل', 'en': 'At least 10 characters'},
  'err.pw.match': {'ar': 'كلمتا المرور غير متطابقتين', 'en': 'Passwords do not match'},
  'err.code': {'ar': 'الرمز يجب أن يكون 6 أرقام', 'en': 'The code must be 6 digits'},
  'activate.title': {'ar': 'تفعيل حسابك', 'en': 'Activate your account'},
  'activate.info.title': {'ar': 'للمرضى المسجّلين فقط', 'en': 'Registered patients only'},
  'activate.info.body': {
    'ar': 'يجب أن تكون قد زرت مقدم خدمة على MedMind من قبل. إن لم تكن مسجّلًا، يسجّلك مكتب الاستقبال في أول زيارة.',
    'en': 'You must have visited a MedMind provider before. If you are not registered, the front desk registers you on your first visit.'
  },
  'activate.phone': {'ar': 'رقم الهاتف المسجّل لدى مقدم الخدمة', 'en': 'Phone number registered with your provider'},
  'activate.terms.pre': {'ar': 'أوافق على ', 'en': 'I agree to the '},
  'activate.terms': {'ar': 'شروط الاستخدام', 'en': 'terms of use'},
  'activate.terms.and': {'ar': ' و', 'en': ' and '},
  'activate.privacy': {'ar': 'إشعار الخصوصية', 'en': 'privacy notice'},
  'activate.never': {'ar': 'لم تزر أي مقدم خدمة بعد؟', 'en': "Haven't visited a provider yet?"},
  'err.delivery.title': {'ar': 'تعذّر إرسال الرمز الآن', 'en': "We can't send the code right now"},
  'err.delivery.body': {
    'ar': 'خدمة الرسائل غير متاحة مؤقتًا. لم يتغير شيء في حسابك. حاول مرة أخرى بعد دقائق.',
    'en': 'The messaging service is temporarily unavailable. Nothing changed in your account. Try again in a few minutes.'
  },
  'verify.title': {'ar': 'تأكيد رقم الهاتف', 'en': 'Confirm your phone'},
  'verify.body': {
    'ar': 'إذا كانت بياناتك مطابقة لسجلّك، فقد أرسلنا رمزًا من 6 أرقام إلى رقم الهاتف المسجّل.',
    'en': 'If your details match your record, we sent a 6-digit code to the registered phone number.'
  },
  'verify.reenter': {'ar': 'أعد إدخال كلمة المرور', 'en': 'Re-enter your password'},
  'verify.reenter.helper': {'ar': 'مطلوبة لإتمام التحقق', 'en': 'Needed to finish verification'},
  'confirm': {'ar': 'تأكيد', 'en': 'Confirm'},
  'resend.in': {'ar': 'إعادة الإرسال بعد {t}', 'en': 'Resend in {t}'},
  'resend.now': {'ar': 'إرسال رمز جديد', 'en': 'Send a new code'},
  'resend.sending': {'ar': 'جارٍ الإرسال...', 'en': 'Sending...'},
  'err.code.invalid': {'ar': 'الرمز غير صحيح أو انتهت صلاحيته. اطلب رمزًا جديدًا إن لزم.', 'en': 'The code is incorrect or has expired. Request a new one if needed.'},
  'ready.title': {'ar': 'حسابك جاهز', 'en': 'Your account is ready'},
  'ready.sub': {'ar': 'يمكنك الآن البحث عن الرعاية ومتابعة حسابك.', 'en': 'You can now search for care and follow your account.'},
  'ready.levels': {'ar': 'مستويان للحساب', 'en': 'Two account levels'},
  'ready.phone': {'ar': 'رقم الهاتف مؤكَّد — الآن', 'en': 'Phone confirmed — now'},
  'ready.phone.body': {'ar': 'ابحث وتصفّح مقدمي الخدمة والمواعيد المتاحة.', 'en': 'Search and browse providers and available times.'},
  'ready.id': {'ar': 'الهوية موثَّقة — في مكتب الاستقبال', 'en': 'Identity verified — at the front desk'},
  'ready.id.body': {
    'ar': 'يفتح سجلاتك ونتائجك والحجز من التطبيق. أحضر بطاقتك القومية لأي مكتب استقبال.',
    'en': 'Unlocks your records, results and booking in the app. Bring your national ID card to any front desk.'
  },
  'start': {'ar': 'ابدأ', 'en': 'Start'},
  'ready.how': {'ar': 'كيف أوثّق هويتي؟', 'en': 'How do I verify my identity?'},
  'forgot.title': {'ar': 'نسيت كلمة المرور', 'en': 'Forgot password'},
  'forgot.body': {
    'ar': 'أدخل رقمك القومي. إذا كان لديك حساب، سنرسل رمزًا إلى رقم الهاتف المسجّل.',
    'en': 'Enter your national ID. If you have an account, we will send a code to the registered phone number.'
  },
  'forgot.send': {'ar': 'إرسال الرمز', 'en': 'Send code'},
  'forgot.sent.title': {'ar': 'إذا كان لديك حساب، أرسلنا رمزًا', 'en': 'If you have an account, we sent a code'},
  'forgot.sent.body': {'ar': 'يصل الرمز إلى الرقم المسجّل في ملفك خلال دقيقة تقريبًا.', 'en': 'The code reaches the number on your file within about a minute.'},
  'forgot.nocode': {'ar': 'لم يصلك؟ ', 'en': "Didn't get it? "},
  'forgot.enter': {'ar': 'إدخال الرمز', 'en': 'Enter code'},
  'reset.title': {'ar': 'كلمة مرور جديدة', 'en': 'New password'},
  'reset.code': {'ar': 'رمز التحقق', 'en': 'Verification code'},
  'reset.new': {'ar': 'كلمة المرور الجديدة', 'en': 'New password'},
  'reset.confirm': {'ar': 'تأكيد كلمة المرور', 'en': 'Confirm password'},
  'reset.save': {'ar': 'حفظ كلمة المرور', 'en': 'Save password'},
  'reset.done.title': {'ar': 'تم تغيير كلمة المرور', 'en': 'Password changed'},
  'reset.done.body': {'ar': 'سجّل الدخول بكلمة المرور الجديدة.', 'en': 'Sign in with your new password.'},
  'new.title': {'ar': 'جديد على MedMind؟', 'en': 'New to MedMind?'},
  'new.body': {
    'ar': 'في هذا الإصدار يُنشأ ملفك لدى مقدم الخدمة نفسه، في أول زيارة، عن طريق مكتب الاستقبال. بعدها تفعّل حسابك في التطبيق.',
    'en': 'In this version your file is created by the provider itself, at your first visit, through the front desk. Then you activate your account in the app.'
  },
  'new.1': {'ar': 'اختر مقدم خدمة', 'en': 'Choose a provider'},
  'new.1b': {'ar': 'عيادة أو مستشفى أو معمل على MedMind.', 'en': 'A clinic, hospital or lab on MedMind.'},
  'new.2': {'ar': 'زُر مكتب الاستقبال ومعك بطاقتك القومية', 'en': 'Visit the front desk with your national ID'},
  'new.2b': {'ar': 'يسجّلك الموظف ويضيف رقم هاتفك إلى ملفك.', 'en': 'Staff register you and add your phone number to your file.'},
  'new.3': {'ar': 'فعّل حسابك في التطبيق', 'en': 'Activate your account in the app'},
  'new.3b': {'ar': 'برقمك القومي ورقم الهاتف المسجّل، ثم رمز يصلك على هاتفك.', 'en': 'With your national ID and registered phone, then a code sent to your phone.'},
  'new.browse': {'ar': 'يمكنك تصفّح الأطباء والمعامل والمواعيد المتاحة دون حساب.', 'en': 'You can browse doctors, labs and available times without an account.'},
  'new.find': {'ar': 'ابحث عن مقدم خدمة', 'en': 'Find a provider'},
  'new.activate': {'ar': 'زرت مقدم خدمة من قبل — فعّل حسابي', 'en': 'I visited a provider — activate my account'},
  'soon': {'ar': 'هذه الشاشة ستُضاف في الخطوة التالية.', 'en': 'This screen is coming in the next milestone.'},
  // home placeholder + sign out
  'home.title': {'ar': 'الرئيسية', 'en': 'Home'},
  'home.hello': {'ar': 'أهلًا', 'en': 'Hello'},
  'home.placeholder': {'ar': 'الشاشة الرئيسية قادمة في الخطوة التالية. هذه بياناتك الحقيقية من الخادم.', 'en': 'The real home screen comes next. This is your live data from the server.'},
  'signout': {'ar': 'تسجيل الخروج', 'en': 'Sign out'},
  'signout.title': {'ar': 'تسجيل الخروج؟', 'en': 'Sign out?'},
  'signout.body': {'ar': 'ستحتاج إلى رقمك القومي وكلمة المرور للدخول مرة أخرى.', 'en': 'You will need your national ID and password to sign in again.'},
  'cancel': {'ar': 'إلغاء', 'en': 'Cancel'},
  'dob': {'ar': 'تاريخ الميلاد', 'en': 'Date of birth'},
  'idstate': {'ar': 'حالة الهوية', 'en': 'Identity status'},
  'idstate.unverified': {'ar': 'غير مؤكَّد', 'en': 'Unverified'},
  'idstate.contact_verified': {'ar': 'الهاتف مؤكَّد', 'en': 'Phone confirmed'},
  'idstate.identity_verified': {'ar': 'الهوية موثَّقة', 'en': 'Identity verified'},
  'idstate.suspended': {'ar': 'موقوف', 'en': 'Suspended'},
};
