// MedMind assistant — MOCK reply engine (Phase 2A).
//
// This is a demonstration stand-in for the future AI orchestrator (SRS FR-06…FR-11, FR-33, FR-34).
// It is plain JS (no React) so it can be unit-tested under Node and swapped for a real
// integration without rewriting the chat interface: the UI only depends on the reply shape below.
//
// Reply shape:
//   {
//     intent:   'emergency' | 'escalation' | 'report' | 'medication' | 'booking' |
//               'appointments' | 'discovery' | 'greeting' | 'fallback',
//     text:     string                      // already localised (ar | en)
//     actions:  [{ kind: 'link', label, to } | { kind: 'escalate', label }]
//     emergency?: true                      // UI shows the emergency guidance card
//     attachmentNote?: string               // shown when the message carried a (demo) attachment
//   }
//
// Rules this mock follows (audit 06 §3, REC-02):
//   - Only data from the context is used. A missing value is reported as missing, never filled in.
//   - Lab values are read back as issued (value, unit, printed range, printed flag). No clinical
//     conclusion ("normal", "no abnormalities", diagnoses) is ever generated.
//   - No claims about AI models, accreditation, real provider networks or certification.
//   - Emergency-sounding messages get safety guidance. This is a keyword fallback, not a validated
//     emergency-detection or triage capability, and the reply says so. No emergency number is
//     hard-coded (the number is pending verification, DEC-13).
//   - A front-desk request is never offered as a substitute for urgent care.

import { fmtDate } from '../utils/format.js'

// Arabic-tolerant normalisation: lower-case, strip diacritics/tatweel, unify alef / ya / ta marbuta forms.
export const normalise = s =>
  String(s || '')
    .toLowerCase()
    .replace(/[\u064B-\u0652\u0640]/g, '')
    .replace(/[أإآ]/g, 'ا')
    .replace(/ى/g, 'ي')
    .replace(/ة/g, 'ه')

const KEYWORDS = {
  emergency: [
    'chest pain', "can't breathe", 'cant breathe', 'cannot breathe', 'not breathing', 'difficulty breathing',
    'unconscious', 'passed out', 'fainted', 'severe bleeding', 'bleeding heavily', 'heart attack', 'stroke',
    'seizure', 'suicid', 'kill myself', 'overdose', 'poisoning', 'emergency',
    'الم في الصدر', 'وجع في صدري', 'الم في صدري', 'ضيق تنفس', 'ضيق في التنفس', 'مش قادر اتنفس', 'مش قادره اتنفس',
    'لا استطيع التنفس', 'اغماء', 'فقد الوعي', 'نزيف', 'جلطه', 'تشنج', 'انتحار', 'تسمم', 'طوارئ', 'حاله طارئه'
  ],
  escalation: [
    'reception', 'receptionist', 'front desk', 'front-desk', 'human', 'real person', 'a person', 'speak to someone',
    'talk to someone', 'staff member', 'escalat', 'complaint', 'call me back', 'callback',
    'موظف', 'استقبال', 'مساعده بشريه', 'شخص حقيقي', 'اكلم حد', 'شكوي', 'تحويل'
  ],
  report: [
    'cbc', 'blood count', 'blood test', 'lab result', 'test result', 'result', 'report', 'renal', 'kidney',
    'تحليل', 'نتيجه', 'نتائج', 'تقرير', 'صوره دم', 'كلي'
  ],
  medication: ['medication', 'medicine', 'drug', 'dose', 'dosage', 'allerg', 'ادويه', 'دواء', 'علاج', 'جرعه', 'حساسيه'],
  booking: ['book', 'booking', 'reserve', 'new appointment', 'حجز', 'احجز', 'موعد جديد'],
  appointments: ['appointment', 'my visit', 'upcoming', 'next visit', 'schedule', 'مواعيدي', 'موعدي', 'زياره', 'موعد'],
  discovery: [
    'doctor', 'clinic', 'hospital', 'lab', 'laborator', 'specialist', 'specialty', 'provider', 'find care',
    'طبيب', 'دكتور', 'عياد', 'مستشف', 'معمل', 'مختبر', 'تخصص'
  ],
  greeting: ['hello', ' hi ', 'hey', 'help', 'what can you do', 'مرحبا', 'السلام', 'اهلا', 'مساعده']
}

const ORDER = ['emergency', 'escalation', 'report', 'medication', 'booking', 'appointments', 'discovery', 'greeting']

export function detectIntent(query) {
  const q = ' ' + normalise(query) + ' '
  for (const intent of ORDER) {
    if (KEYWORDS[intent].some(k => q.includes(normalise(k)))) return intent
  }
  return 'fallback'
}

const t = (lang, en, ar) => (lang === 'ar' ? ar : en)
const link = (label, to) => ({ kind: 'link', label, to })

// --- Report read-back ------------------------------------------------------

const readBackLine = (r, lang) => {
  const name = r.test || t(lang, 'Unnamed test', 'فحص بدون اسم')
  const hasValue = r.value !== undefined && r.value !== null && String(r.value).trim() !== ''
  if (!hasValue) return t(lang, `${name}: not recorded in this report`, `${name}: غير مسجَّل في هذا التقرير`)
  const unit = r.unit ? ' ' + r.unit : ''
  const range = r.range ? t(lang, ` (range printed on the report: ${r.range})`, ` (المدى المطبوع في التقرير: ${r.range})`) : ''
  const flag = r.flag ? t(lang, ` · flag as issued: ${r.flag}`, ` · العلامة كما صدرت: ${r.flag}`) : ''
  return `${name}: ${r.value}${unit}${range}${flag}`
}

const pickReport = (query, reports, lang = 'en') => {
  const q = normalise(query)
  const withResults = reports.filter(r => Array.isArray(r.results) && r.results.length)
  const byName = re => withResults.find(r => re.test(r.name || ''))
  if (/cbc|blood count|صوره دم|تحليل دم/.test(q)) return { wanted: 'CBC', report: byName(/cbc|blood count/i) }
  if (/renal|kidney|كلي/.test(q)) return { wanted: t(lang, 'renal panel', 'وظائف الكلى'), report: byName(/renal/i) }
  const latest = [...withResults].sort((a, b) => String(b.date).localeCompare(String(a.date)))[0]
  return { wanted: null, report: latest }
}

function reportReply(query, ctx) {
  const { lang } = ctx
  const { wanted, report } = pickReport(query, ctx.reports || [], lang)
  if (!report) {
    return {
      intent: 'report',
      text: wanted
        ? t(lang, `I couldn't find a released ${wanted} report in your demo record. Results appear here only after the laboratory releases them.`,
            `لم أجد تقرير ${wanted} صادرًا في سجلك التجريبي. تظهر النتائج هنا فقط بعد أن يصدرها المختبر.`)
        : t(lang, "I couldn't find a released report with results in your demo record yet.",
            'لا يوجد في سجلك التجريبي حتى الآن تقرير صادر يحتوي على نتائج.'),
      actions: [link(t(lang, 'Open my reports', 'فتح تقاريري'), '/patient/reports')]
    }
  }
  const lines = report.results.slice(0, 6).map(r => '• ' + readBackLine(r, lang)).join('\n')
  const more = report.results.length > 6 ? t(lang, `\n…and ${report.results.length - 6} more in the full report.`, `\n…و${report.results.length - 6} نتائج أخرى في التقرير الكامل.`) : ''
  const date = report.date ? fmtDate(report.date) : t(lang, 'an unrecorded date', 'تاريخ غير مسجَّل')
  return {
    intent: 'report',
    text:
      t(lang, `Here is what your released report "${report.name}" (${date}) states:\n`, `هذا ما يذكره تقريرك الصادر "${report.name}" (${date}):\n`) +
      lines + more + '\n\n' +
      t(lang, "I can only repeat what the report says. I can't interpret results or tell you what they mean for your health — your doctor can explain them.",
        'يمكنني فقط تكرار ما ورد في التقرير، ولا أستطيع تفسير النتائج أو توضيح ما تعنيه لصحتك — يمكن لطبيبك شرحها لك.'),
    actions: [link(t(lang, 'View full report', 'عرض التقرير كاملًا'), `/patient/reports/${report.id}`)]
  }
}

// --- Other intents ----------------------------------------------------------

function emergencyReply(ctx) {
  const { lang } = ctx
  return {
    intent: 'emergency',
    emergency: true,
    text: t(
      lang,
      "This assistant is a demo. It can't assess symptoms and it isn't an emergency or triage service.\n\nIf this might be an emergency, call your local emergency number or go to the nearest emergency department now. Don't wait for a reply here, and don't use a front-desk request for urgent care.",
      'هذا المساعد تجريبي، ولا يستطيع تقييم الأعراض، وليس خدمة طوارئ أو فرز.\n\nإذا كانت الحالة قد تكون طارئة، اتصل الآن برقم الطوارئ المحلي أو توجَّه إلى أقرب قسم طوارئ. لا تنتظر ردًا هنا، ولا تستخدم طلب مكتب الاستقبال للحالات العاجلة.'
    ),
    actions: []
  }
}

function escalationReply(ctx) {
  const { lang, openEscalation } = ctx
  if (openEscalation) {
    return {
      intent: 'escalation',
      text: t(lang,
        `You already have an open front-desk request (${openEscalation.ref}, status: ${openEscalation.status}). I didn't create another one — you can follow it in "Your front-desk requests" on this page.`,
        `لديك بالفعل طلب مفتوح لمكتب الاستقبال (${openEscalation.ref}، الحالة: ${openEscalation.status}). لم أنشئ طلبًا آخر — يمكنك متابعته في "طلباتك لمكتب الاستقبال" في هذه الصفحة.`),
      actions: []
    }
  }
  return {
    intent: 'escalation',
    text: t(lang,
      "I can add a request to the provider's front-desk queue so a staff member can follow up. In this demo the request is saved in the demo queue only — no message, call or notification is sent. For anything urgent, don't wait for the front desk: contact emergency services.",
      'يمكنني إضافة طلب إلى قائمة مكتب الاستقبال لدى مقدم الخدمة ليتابعه أحد الموظفين. في هذا العرض التجريبي يُحفظ الطلب في القائمة التجريبية فقط — لا تُرسل أي رسالة أو مكالمة أو إشعار. للحالات العاجلة لا تنتظر مكتب الاستقبال: تواصل مع خدمات الطوارئ.'),
    actions: [{ kind: 'escalate', label: t(lang, 'Request front-desk help', 'طلب مساعدة مكتب الاستقبال') }]
  }
}

function medicationReply(ctx) {
  const { lang, patient = {} } = ctx
  const meds = Array.isArray(patient.medications) ? patient.medications : []
  const allergies = Array.isArray(patient.allergies) ? patient.allergies : []
  const medText = meds.length
    ? t(lang, `Medications listed in your demo record: ${meds.join(', ')}.`, `الأدوية المسجلة في سجلك التجريبي: ${meds.join('، ')}.`)
    : t(lang, 'No medications are recorded in your demo record.', 'لا توجد أدوية مسجلة في سجلك التجريبي.')
  const allergyText = allergies.length
    ? t(lang, `Recorded allergies: ${allergies.join(', ')}.`, `الحساسية المسجلة: ${allergies.join('، ')}.`)
    : t(lang, 'No allergies are recorded.', 'لا توجد حساسية مسجلة.')
  return {
    intent: 'medication',
    text: `${medText}\n${allergyText}\n\n` + t(lang,
      "I can't advise on starting, stopping or changing any medication. Please ask your doctor or pharmacist.",
      'لا أستطيع تقديم نصيحة بشأن بدء أي دواء أو إيقافه أو تغييره. يرجى سؤال طبيبك أو الصيدلي.'),
    actions: [link(t(lang, 'Open my medical record', 'فتح ملفي الطبي'), '/patient/record')]
  }
}

function bookingReply(ctx) {
  const { lang } = ctx
  return {
    intent: 'booking',
    text: t(lang,
      "You can choose a provider, doctor, visit type and time in the booking flow. In this release a booking request made in the app is handed to the provider's front desk — nothing is confirmed from here.",
      'يمكنك اختيار مقدم الخدمة والطبيب ونوع الزيارة والموعد من خلال خطوات الحجز. في هذا الإصدار يُحوَّل طلب الحجز من التطبيق إلى مكتب استقبال مقدم الخدمة — ولا يتم تأكيد أي شيء من هنا.'),
    actions: [link(t(lang, 'Start a booking request', 'بدء طلب حجز'), '/patient/book'), link(t(lang, 'Find care', 'ابحث عن رعاية'), '/patient/find-care')]
  }
}

const ACTIVE = ['Confirmed', 'Checked In', 'Pending']

function appointmentsReply(ctx) {
  const { lang, appointments = [], doctors = [], today = '' } = ctx
  const upcoming = appointments
    .filter(a => ACTIVE.includes(a.status) && (!today || String(a.date) >= today))
    .sort((a, b) => (String(a.date) + a.time).localeCompare(String(b.date) + b.time))
  if (!upcoming.length) {
    return {
      intent: 'appointments',
      text: t(lang, 'There are no upcoming appointments in your demo record.', 'لا توجد مواعيد قادمة في سجلك التجريبي.'),
      actions: [link(t(lang, 'Start a booking request', 'بدء طلب حجز'), '/patient/book')]
    }
  }
  // Same view as the dashboard and appointments page (Phase 2B.1): Pending requests are reported as
  // waiting for the front desk, never as confirmed; lab bookings name the test, not a doctor.
  const next = upcoming[0]
  const isLab = next.kind === 'lab' || (!next.doctorId && next.serviceName)
  const doc = doctors.find(d => d.id === next.doctorId)
  const who = isLab
    ? t(lang, `for ${next.serviceName}`, `لتحليل ${next.serviceName}`)
    : t(lang, `with ${doc?.name || 'a clinician (name not recorded)'}`, `مع ${doc?.name || 'طبيب (الاسم غير مسجَّل)'}`)
  const date = next.date ? fmtDate(next.date) : t(lang, 'date not recorded', 'التاريخ غير مسجَّل')
  const time = next.time || t(lang, 'time not recorded', 'الوقت غير مسجَّل')
  const visit = next.visit ? ` (${next.visit})` : ''
  const pending = upcoming.filter(a => a.status === 'Pending').length
  const confirmed = upcoming.length - pending
  const head = next.status === 'Pending'
    ? t(lang, `Your next requested appointment (pending — the front desk has not confirmed it yet): ${date} at ${time} ${who}${visit}.`,
        `أقرب موعد طلبته (قيد الانتظار — لم يؤكده مكتب الاستقبال بعد): ${date} الساعة ${time} ${who}${visit}.`)
    : t(lang, `Your next appointment in the demo record: ${date} at ${time} ${who}${visit}.`,
        `موعدك القادم في السجل التجريبي: ${date} الساعة ${time} ${who}${visit}.`)
  const tally = t(lang,
    `You have ${upcoming.length} upcoming in total: ${confirmed} confirmed, ${pending} pending front-desk confirmation.`,
    `لديك ${upcoming.length} موعد قادم إجمالًا: ${confirmed} مؤكد، و${pending} بانتظار تأكيد مكتب الاستقبال.`)
  return {
    intent: 'appointments',
    text: `${head} ${tally}`,
    actions: [link(t(lang, 'Manage appointments', 'إدارة المواعيد'), '/patient/appointments')]
  }
}

function discoveryReply(query, ctx) {
  const { lang, providers = [], governorates = [] } = ctx
  const q = normalise(query)
  const gov = governorates.find(g => q.includes(normalise(g.name)) || (g.nameAr && q.includes(normalise(g.nameAr))))
  const inGov = gov ? providers.filter(p => p.governorate === gov.name) : null
  const scope = gov
    ? t(lang, `${inGov.length} of them in ${gov.name}`, `منها ${inGov.length} في ${gov.nameAr || gov.name}`)
    : ''
  return {
    intent: 'discovery',
    text: t(lang,
      `The demo directory lists ${providers.length} sample providers${scope ? ', ' + scope : ''}. You can filter them by governorate, specialty and facility type in Find care. These are sample listings for this prototype.`,
      `يضم الدليل التجريبي ${providers.length} مقدم خدمة نموذجيًا${scope ? '، ' + scope : ''}. يمكنك تصفيتهم حسب المحافظة والتخصص ونوع المنشأة من "ابحث عن رعاية". هذه بيانات نموذجية لهذا العرض التجريبي.`),
    actions: [link(t(lang, 'Open Find care', 'فتح ابحث عن رعاية'), '/patient/find-care')]
  }
}

function greetingReply(ctx) {
  const { lang } = ctx
  return {
    intent: 'greeting',
    text: t(lang,
      'Hello. In this demo I can repeat what your released reports say (without interpreting them), list your upcoming appointments, help you find care, start a booking request, or send a request to the front desk.',
      'مرحبًا. في هذا العرض التجريبي يمكنني تكرار ما تذكره تقاريرك الصادرة (دون تفسيرها)، وعرض مواعيدك القادمة، ومساعدتك في البحث عن رعاية، وبدء طلب حجز، أو إرسال طلب إلى مكتب الاستقبال.'),
    actions: []
  }
}

function fallbackReply(ctx) {
  const { lang } = ctx
  const base = {
    intent: 'fallback',
    text: t(lang,
      "I'm not sure I can help with that in this demo. I can repeat what a released report says, show your appointments, help you find care or start a booking request. Would you like me to send your question to the front desk instead?",
      'لست متأكدًا من أنني أستطيع المساعدة في ذلك ضمن هذا العرض التجريبي. يمكنني تكرار ما يذكره تقرير صادر، أو عرض مواعيدك، أو مساعدتك في البحث عن رعاية، أو بدء طلب حجز. هل تريد أن أرسل سؤالك إلى مكتب الاستقبال بدلًا من ذلك؟'),
    actions: []
  }
  if (!ctx.openEscalation) base.actions.push({ kind: 'escalate', label: t(lang, 'Ask the front desk', 'اسأل مكتب الاستقبال') })
  return base
}

// --- Entry points -----------------------------------------------------------

export function buildMockReply(query, ctx = {}) {
  const lang = ctx.lang === 'ar' ? 'ar' : 'en'
  const c = { ...ctx, lang }
  const intent = detectIntent(query)
  let reply
  switch (intent) {
    case 'emergency': reply = emergencyReply(c); break
    case 'escalation': reply = escalationReply(c); break
    case 'report': reply = reportReply(query, c); break
    case 'medication': reply = medicationReply(c); break
    case 'booking': reply = bookingReply(c); break
    case 'appointments': reply = appointmentsReply(c); break
    case 'discovery': reply = discoveryReply(query, c); break
    case 'greeting': reply = greetingReply(c); break
    default: reply = fallbackReply(c)
  }
  if (ctx.attachment && intent !== 'emergency') {
    reply.attachmentNote = t(lang,
      "I can't open attachments in this demo — the file wasn't uploaded or read. To add a document to your record, use Upload in Medical record.",
      'لا أستطيع فتح المرفقات في هذا العرض التجريبي — لم يتم رفع الملف أو قراءته. لإضافة مستند إلى سجلك استخدم "رفع" في ملفي الطبي.')
    if (!reply.actions.some(a => a.to === '/patient/record')) reply.actions = [...reply.actions, link(t(lang, 'Open my medical record', 'فتح ملفي الطبي'), '/patient/record')]
  }
  return reply
}

// Future integration point: replace the body with the real assistant call once its contract exists.
// No endpoint is assumed here (no assistant contract is documented in the handoff; DEC-11 / GAP-19).
export function getAssistantReply(query, ctx, { delayMs = 700 } = {}) {
  return new Promise(resolve => setTimeout(() => resolve(buildMockReply(query, ctx)), delayMs))
}
