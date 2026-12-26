import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Search, MapPin, Clock, Check, CalendarCheck, Stethoscope, FileText, MessageCircle, Globe,
  ShieldCheck, Lock, AlertTriangle, Video, Mic, PhoneOff, ArrowRight, Sunrise, Sun, Moon, FlaskConical, Eye, Hourglass
} from 'lucide-react'
import { useDemo } from '../../context/DemoContext'
import { Wordmark } from '../../components/common/ui'
import Ember from '../../components/common/Ember'
import DaySky from '../../components/common/DaySky'
import AppFooter from '../../components/common/AppFooter'
import { catLabel, FACILITY_TYPES, SPECIALTIES } from '../../data/mockProviders'
import { searchDirectory, govAr, specAr } from '../../services/directorySearch'
import useMedia from '../../hooks/useMedia'

/* Public homepage — Phase 3B (concept 03, hero A "lit stage").
   Task first: a search over the PUBLIC sample directory (names, type, area, specialties — no patient data),
   then the real product on stage. Every preview is built from MedMind's own components and labelled as
   sample data; there are no statistics, testimonials, certifications or partner claims.
   Booking, records and the assistant stay behind sign-in: the search never opens a protected screen.
   Registration stays available (approved decision 4); how accounts are activated in production is open. */

const T = {
  en: {
    nav: [['Find care', '#find'], ['How it works', '#how'], ['For providers', '#providers'], ['Safety', '#safety']],
    lang: 'العربية', signin: 'Sign in', join: 'Create account',
    eyebrow: 'Clinics, hospitals and labs in Egypt · sample directory',
    h1a: 'Your appointments and medical results,', h1b: 'in one place',
    lead: 'See open times, request a visit in a few steps, and read your results once the provider releases them.',
    what: 'What do you need?', whatPh: 'Specialty, doctor, test or lab', where: 'Where?', wherePh: 'Area or governorate', find: 'Find care',
    popular: 'Popular', preview: 'Product preview · sample data',
    results: (n, shown) => shown < n ? `Showing ${shown} of ${n} matches in the sample directory` : `${n} ${n === 1 ? 'match' : 'matches'} in the sample directory`,
    none: 'No sample providers match. Try another specialty or area.',
    more: n => `Show ${n} more`, fewer: 'Show fewer', matchOn: 'Matches',
    searchNote: 'Searches provider names, doctors, specialties, facility types and listed services or tests (services are listed in English), and the governorate, district or address.',
    book: 'Sign in to book', resultsNote: 'Booking, records and the assistant need a patient account. Results come from the demo’s sample directory.',
    clear: 'Clear',
    howEy: 'How it works', howH: 'From search to released results', howP: 'Six steps, each one a real MedMind screen. Nothing is confirmed or released until the provider does it.',
    steps: [
      ['Find care', 'Search by specialty, doctor, test or area. See fees and the next open time.'],
      ['Pick a time', 'Open slots are grouped by morning, afternoon and evening. Unavailable times are never selectable.'],
      ['The front desk confirms', 'Your request stays “Pending” until the provider’s front desk confirms it.'],
      ['Visit', 'In person at the branch, or as an online visit when the provider offers one.'],
      ['Results are released', 'Reports appear only after the lab or doctor releases them — exactly as issued.'],
      ['Ask about your care', 'The demo assistant answers from your MedMind data and hands off to the front desk.']
    ],
    screen: 'Screen preview · sample data',
    dpEy: 'Light follows your day', dpH: 'Your visit, in the light of its hour',
    dpP: 'Morning, afternoon or evening — the booking screen and your next-visit card take on the light of the time you chose. Text and statuses stay exactly the same.',
    next: 'Your next visit', confirmed: 'Confirmed', parts: { morning: 'Morning', afternoon: 'Afternoon', evening: 'Evening' },
    helpEy: 'Around your visit', helpH: 'Help when you need it — clearly labelled',
    asstTag: 'Demo assistant', asstH: 'Ask about appointments and released reports',
    asstP: 'It answers from your MedMind data, offers the next step, and passes anything else to the front desk. It never diagnoses.',
    asstQ: 'Can I move my visit to the evening?', asstA: 'Dr. Salma Hassan has 18:30 free on Sun 27 Dec. Moving it sends a new request to the front desk.', asstBtn: 'Review the 18:30 slot',
    tcTag: 'Preview · depends on your provider', tcH: 'Online consultations',
    tcP: 'A calm waiting room, a device check, and a clear summary after the visit — when your provider offers online visits. This demo transmits no audio or video.',
    you: 'You',
    accEy: 'Getting started', accH: 'Three steps to your first visit',
    acc: [
      ['Create an account or sign in', 'This demo offers self-registration and sample accounts.'],
      ['Find care and request a time', 'Choose a provider, a doctor or test, and an open slot.'],
      ['Follow your visit and results', 'The front desk confirms; results appear when they are released.']
    ],
    accNote: 'How patient accounts are activated for real providers is still being decided. Nothing here creates a real medical record.',
    provEy: 'For providers', provH: 'One calm workspace for every role',
    provP: 'Front desk, doctors, lab and administrators each get their own view of the same day — with release rules built in.',
    provList: ['Booking requests, arrivals and visits on one desk board', 'Lab reports reviewed and approved by a second person before release', 'AI drafts stay drafts until a clinician approves them'],
    staff: 'Staff sign in', board: ['Requests', 'Arrived', 'In visit'], pending: 'Pending', checkedIn: 'Checked in', inVisit: 'In visit', samplePatients: 'Preview · sample patients',
    safeEy: 'Safety', safeH: 'What MedMind will and won’t do',
    safe: [
      [FileText, 'Results as issued', 'MedMind shows released reports exactly as the provider issued them, and does not interpret them.'],
      [Lock, 'Released, then visible', 'Nothing appears in your records until your doctor or lab releases it.'],
      [MessageCircle, 'No diagnosis', 'The assistant answers about your care and hands off to people. It never diagnoses.'],
      [AlertTriangle, 'Emergencies', 'MedMind is not for emergencies. Contact your local emergency services or go to the nearest emergency department.']
    ],
    closeH: 'Clearer care, step by step.', closeFind: 'Find a clinic, hospital or lab',
    tagline: 'Graduation-project prototype · sample data'
  },
  ar: {
    nav: [['ابحث عن رعاية', '#find'], ['كيف يعمل', '#how'], ['لمقدمي الخدمة', '#providers'], ['الأمان', '#safety']],
    lang: 'English', signin: 'تسجيل الدخول', join: 'إنشاء حساب',
    eyebrow: 'عيادات ومستشفيات ومعامل في مصر · دليل نموذجي',
    h1a: 'مواعيدك ونتائجك الطبية،', h1b: 'في مكان واحد',
    lead: 'اطّلع على المواعيد المتاحة، واطلب زيارة في خطوات قليلة، واقرأ نتائجك بعد أن يصدرها مقدم الخدمة.',
    what: 'ماذا تحتاج؟', whatPh: 'تخصص أو طبيب أو تحليل أو معمل', where: 'أين؟', wherePh: 'المنطقة أو المحافظة', find: 'ابحث عن رعاية',
    popular: 'الأكثر بحثًا', preview: 'معاينة للمنتج · بيانات نموذجية',
    results: (n, shown) => shown < n ? `عرض ${shown} من ${n} نتيجة في الدليل النموذجي` : `${n} ${n === 1 ? 'نتيجة' : 'نتائج'} في الدليل النموذجي`,
    none: 'لا يوجد مقدمو خدمة نموذجيون مطابقون. جرّب تخصصًا أو منطقة أخرى.',
    more: n => `عرض ${n} أخرى`, fewer: 'عرض أقل', matchOn: 'يطابق',
    searchNote: 'يبحث في أسماء مقدمي الخدمة والأطباء والتخصصات وأنواع المنشآت والخدمات والتحاليل المدرجة (الخدمات مدرجة بالإنجليزية)، وفي المحافظة أو الحي أو العنوان.',
    book: 'سجّل الدخول للحجز', resultsNote: 'الحجز والسجلات والمساعد تحتاج إلى حساب مريض. النتائج من الدليل النموذجي للعرض.',
    clear: 'مسح',
    howEy: 'كيف يعمل', howH: 'من البحث إلى النتائج الصادرة', howP: 'ست خطوات، كل منها شاشة حقيقية في MedMind. لا يُؤكَّد أو يصدر شيء حتى يقوم به مقدم الخدمة.',
    steps: [
      ['ابحث عن رعاية', 'ابحث حسب التخصص أو الطبيب أو التحليل أو المنطقة. اطّلع على الرسوم وأقرب موعد متاح.'],
      ['اختر موعدًا', 'المواعيد المتاحة مجمّعة صباحًا وظهرًا ومساءً. المواعيد غير المتاحة لا يمكن اختيارها.'],
      ['يؤكد مكتب الاستقبال', 'يبقى طلبك «قيد الانتظار» حتى يؤكده مكتب استقبال مقدم الخدمة.'],
      ['الزيارة', 'حضوريًا في الفرع، أو زيارة عن بُعد عندما يقدّمها مقدم الخدمة.'],
      ['تصدر النتائج', 'تظهر التقارير فقط بعد أن يصدرها المعمل أو الطبيب — كما صدرت تمامًا.'],
      ['اسأل عن رعايتك', 'يجيب المساعد التجريبي من بياناتك في MedMind ويحوّل إلى مكتب الاستقبال.']
    ],
    screen: 'معاينة شاشة · بيانات نموذجية',
    dpEy: 'الضوء يتبع يومك', dpH: 'زيارتك، في ضوء ساعتها',
    dpP: 'صباحًا أو ظهرًا أو مساءً — تأخذ شاشة الحجز وبطاقة زيارتك القادمة ضوء الوقت الذي اخترته. النصوص والحالات لا تتغير.',
    next: 'زيارتك القادمة', confirmed: 'مؤكد', parts: { morning: 'الصباح', afternoon: 'بعد الظهر', evening: 'المساء' },
    helpEy: 'حول زيارتك', helpH: 'مساعدة عند الحاجة — بوضوح',
    asstTag: 'مساعد تجريبي', asstH: 'اسأل عن مواعيدك وتقاريرك الصادرة',
    asstP: 'يجيب من بياناتك في MedMind، ويقترح الخطوة التالية، ويحوّل ما عدا ذلك إلى مكتب الاستقبال. لا يشخّص أبدًا.',
    asstQ: 'هل يمكنني نقل زيارتي إلى المساء؟', asstA: 'لدى د. سلمى حسن موعد متاح 18:30 يوم الأحد 27 ديسمبر. النقل يرسل طلبًا جديدًا إلى مكتب الاستقبال.', asstBtn: 'راجع موعد 18:30',
    tcTag: 'معاينة · حسب مقدم الخدمة', tcH: 'الاستشارات عن بُعد',
    tcP: 'غرفة انتظار هادئة، وفحص للأجهزة، وملخص واضح بعد الزيارة — عندما يقدّم مقدم الخدمة الزيارات عن بُعد. لا يُنقل في هذا العرض صوت أو صورة.',
    you: 'أنت',
    accEy: 'البداية', accH: 'ثلاث خطوات لزيارتك الأولى',
    acc: [
      ['أنشئ حسابًا أو سجّل الدخول', 'يتيح هذا العرض التسجيل الذاتي وحسابات نموذجية.'],
      ['ابحث عن رعاية واطلب موعدًا', 'اختر مقدم الخدمة والطبيب أو التحليل وموعدًا متاحًا.'],
      ['تابع زيارتك ونتائجك', 'يؤكد مكتب الاستقبال، وتظهر النتائج عند صدورها.']
    ],
    accNote: 'لم يُحسم بعد كيف تُفعَّل حسابات المرضى لدى مقدمي الخدمة الحقيقيين. لا يُنشئ أي شيء هنا سجلًا طبيًا حقيقيًا.',
    provEy: 'لمقدمي الخدمة', provH: 'مساحة عمل هادئة لكل دور',
    provP: 'لكل من الاستقبال والأطباء والمعمل والإدارة عرضه الخاص لنفس اليوم — مع قواعد الإصدار مدمجة.',
    provList: ['طلبات الحجز والوصول والزيارات على لوحة استقبال واحدة', 'تقارير المعمل تُراجع ويعتمدها شخص ثانٍ قبل الإصدار', 'مسودات الذكاء الاصطناعي تبقى مسودات حتى يعتمدها الطبيب'],
    staff: 'دخول الموظفين', board: ['الطلبات', 'وصلوا', 'في الزيارة'], pending: 'قيد الانتظار', checkedIn: 'تم تسجيل الوصول', inVisit: 'في الزيارة', samplePatients: 'معاينة · مرضى نموذجيون',
    safeEy: 'الأمان', safeH: 'ما يفعله MedMind وما لا يفعله',
    safe: [
      [FileText, 'النتائج كما صدرت', 'يعرض MedMind التقارير الصادرة كما أصدرها مقدم الخدمة تمامًا، ولا يفسّرها.'],
      [Lock, 'تصدر، ثم تظهر', 'لا يظهر شيء في سجلاتك حتى يصدره طبيبك أو المعمل.'],
      [MessageCircle, 'لا تشخيص', 'يجيب المساعد عن رعايتك ويحوّل إلى الأشخاص. لا يشخّص أبدًا.'],
      [AlertTriangle, 'الطوارئ', 'MedMind ليس للطوارئ. تواصل مع خدمات الطوارئ المحلية أو توجّه إلى أقرب قسم طوارئ.']
    ],
    closeH: 'رعاية أوضح، خطوة بخطوة.', closeFind: 'ابحث عن عيادة أو مستشفى أو معمل',
    tagline: 'نموذج أولي لمشروع تخرج · بيانات نموذجية'
  }
}

const STEP_ICON = [Search, Clock, Check, Stethoscope, FileText, MessageCircle]
const POPULAR = ['Dermatology', 'Pediatrics', 'Cardiology', 'Dentistry']
/* Small previews built from MedMind's own UI language (not screenshots, not device frames). */
function SlotPreview({ ar }) {
  return (
    <div className="hx-float hx-slots" aria-hidden="true">
      <p className="hx-mini-h"><Sunrise size={14} />{ar ? 'الأحد 27 ديسمبر · صباحًا' : 'Sun 27 Dec · Morning'}</p>
      <div className="hx-slot-grid" dir="ltr">
        <span className="off">09:00</span><span className="on">09:30</span><span>10:00</span><span>11:00</span>
      </div>
    </div>
  )
}
function RecordPreview({ ar }) {
  return (
    <div className="hx-float hx-rec" aria-hidden="true">
      <p className="hx-mini-h">{ar ? 'جديد في سجلاتك' : 'New in your records'}</p>
      <div className="hx-rec-row"><span className="ic"><FlaskConical size={16} /></span><span><b>{ar ? 'صورة دم كاملة' : 'Complete Blood Count'}</b><small>{ar ? 'أصدره المعمل · 24 ديسمبر' : 'Released by the lab · 24 Dec'}</small></span></div>
    </div>
  )
}
function VisitCard({ ar, part, time, t, compact }) {
  const I = { morning: Sunrise, afternoon: Sun, evening: Moon }[part]
  return (
    <div className={'hx-visit' + (compact ? ' compact' : '')} data-daypart={part} aria-hidden={compact ? 'true' : undefined}>
      <div className="dp-layers head" aria-hidden="true">{['morning', 'afternoon', 'evening'].map(l => <i key={l} data-l={l} className={l === part ? 'on' : ''} />)}</div>
      <DaySky part={part} time={time} />
      <div className="hx-visit-top"><span>{t.next}</span><span className="hx-ok"><Check size={12} />{t.confirmed}</span></div>
      <div className="hx-visit-main">
        <span className="hx-date" aria-hidden="true"><small>{ar ? 'الأحد' : 'Sun'}</small><b>27</b><small>{ar ? 'ديسمبر' : 'Dec'}</small></span>
        <span className="hx-visit-t">
          <b>{ar ? 'د. سلمى حسن' : 'Dr. Salma Hassan'}</b>
          <small>{ar ? 'الأمراض الجلدية · فرع المعادي' : 'Dermatology · Maadi Main Branch'}</small>
          <small className="hx-part"><I size={13} />{t.parts[part]} · <bdi className="mono">{time}</bdi></small>
        </span>
      </div>
    </div>
  )
}
function StepScreen({ i, ar }) {
  const L = (en, a) => (ar ? a : en)
  switch (i) {
    case 0: return (
      <div className="hx-screen">
        <p className="hx-screen-h">{L('Dermatology near Maadi', 'الأمراض الجلدية قرب المعادي')} <span className="tag">{L('SAMPLE', 'نموذج')}</span></p>
        {[['SH', L('Dr. Salma Hassan', 'د. سلمى حسن'), L('Maadi Main Branch · EGP 450', 'فرع المعادي · 450 جنيه'), L('Sun 09:30', 'الأحد 09:30')],
          ['KA', L('Dr. Karim Adel', 'د. كريم عادل'), L('Zamalek Clinic · EGP 400', 'عيادة الزمالك · 400 جنيه'), L('Mon 16:00', 'الإثنين 16:00')]].map(r => (
          <div key={r[0]} className="hx-row"><span className="av">{r[0]}</span><span className="grow"><b>{r[1]}</b><small>{r[2]}</small></span><span className="pill mono">{r[3]}</span></div>
        ))}
      </div>)
    case 1: return (
      <div className="hx-screen">
        <p className="hx-screen-h">{L('Choose a time', 'اختر موعدًا')}</p>
        {[[Sunrise, L('Morning', 'صباحًا'), ['09:00', '09:30', '10:00']], [Sun, L('Afternoon', 'ظهرًا'), ['12:00', '16:00', '16:30']], [Moon, L('Evening', 'مساءً'), ['17:30', '18:30', '19:00']]].map(([I, n, s], gi) => (
          <div key={n} className="hx-grp"><p><I size={14} />{n}</p><div className="hx-slot-grid" dir="ltr">{s.map((x, k) => <span key={x} className={gi === 0 && k === 0 ? 'off' : gi === 1 && k === 1 ? 'on' : ''}>{x}</span>)}</div></div>
        ))}
      </div>)
    case 2: return (
      <div className="hx-screen">
        <p className="hx-screen-h">{L('Your request', 'طلبك')}</p>
        <div className="hx-row"><span className="ic"><Hourglass size={16} /></span><span className="grow"><b>{L('Pending · front desk to confirm', 'قيد الانتظار · بانتظار تأكيد الاستقبال')}</b><small>{L('Mon 28 Dec · 16:00 · Dr. Salma Hassan', 'الإثنين 28 ديسمبر · 16:00 · د. سلمى حسن')}</small></span></div>
        <p className="hx-note">{L('Not confirmed yet. The front desk confirms or contacts you.', 'لم يُؤكَّد بعد. يؤكده مكتب الاستقبال أو يتواصل معك.')}</p>
      </div>)
    case 3: return (
      <div className="hx-screen">
        <p className="hx-screen-h">{L('Today', 'اليوم')}</p>
        <div className="hx-row"><span className="ic"><MapPin size={16} /></span><span className="grow"><b>{L('Maadi Main Branch', 'فرع المعادي الرئيسي')}</b><small>{L('Check in at the front desk · 09:30', 'سجّل وصولك في الاستقبال · 09:30')}</small></span></div>
        <div className="hx-row"><span className="ic"><Video size={16} /></span><span className="grow"><b>{L('Or an online visit', 'أو زيارة عن بُعد')}</b><small>{L('When your provider offers it', 'عندما يقدّمها مقدم الخدمة')}</small></span></div>
      </div>)
    case 4: return (
      <div className="hx-screen">
        <p className="hx-screen-h">{L('Complete Blood Count', 'صورة دم كاملة')} <span className="tag">{L('Released', 'صادر')}</span></p>
        {[['Hemoglobin', '13.8', 'g/dL', 64], ['WBC', '6.2', '10³/µL', 46], ['Platelets', '245', '10³/µL', 52]].map(r => (
          <div key={r[0]} className="hx-res" dir="ltr"><span>{r[0]}</span><b className="mono">{r[1]}</b><small>{r[2]}</small><i><em style={{ insetInlineStart: r[3] + '%' }} /></i></div>
        ))}
        <p className="hx-note">{L('Shown exactly as issued. Ask your doctor what it means for you.', 'معروضة كما صدرت تمامًا. اسأل طبيبك عن معناها بالنسبة لك.')}</p>
      </div>)
    default: return (
      <div className="hx-screen">
        <p className="hx-screen-h"><Ember size="s" /> {L('MedMind assistant', 'مساعد MedMind')}</p>
        <div className="hx-bub u">{L('When is my next visit?', 'متى زيارتي القادمة؟')}</div>
        <div className="hx-bub a">{L('Sun 27 Dec at 09:30 with Dr. Salma Hassan (confirmed).', 'الأحد 27 ديسمبر الساعة 09:30 مع د. سلمى حسن (مؤكد).')}</div>
      </div>)
  }
}

export default function Home() {
  const { lang, toggleLang, user } = useDemo()
  const ar = lang === 'ar'
  const t = T[lang] || T.en
  const [q, setQ] = useState('')
  const [where, setWhere] = useState('')
  const [run, setRun] = useState(null) // { q, where } after a search
  const [step, setStep] = useState(0)
  const inputRef = useRef(null)
  const demo = useDemo()
  const phone = useMedia('(max-width: 767px)')
  const results = useMemo(() => (run ? searchDirectory(run.q, run.where, ar, demo) : []), [run, ar, demo])
  const PAGE = 4
  const [shown, setShown] = useState(PAGE)
  const visible = results.slice(0, shown)
  // After a search, bring the results into view and move focus to their heading (on phones they sit below
  // the preview stage, so otherwise nothing visible changes). Smooth only when motion is allowed.
  const resultsRef = useRef(null)
  useEffect(() => {
    if (!run || !resultsRef.current) return
    const calm = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    resultsRef.current.scrollIntoView({ behavior: calm ? 'auto' : 'smooth', block: 'start' })
    resultsRef.current.focus({ preventScroll: true })
  }, [run])

  const submit = e => { e.preventDefault(); if (q.trim() || where.trim()) { setRun({ q, where }); setShown(PAGE) } }
  const pick = sp => { setQ(sp); setRun({ q: sp, where }); setShown(PAGE) }
  const focusSearch = () => { document.getElementById('find')?.scrollIntoView({ behavior: 'smooth', block: 'start' }); setTimeout(() => inputRef.current?.focus(), 350) }

  return (
    <div className="pub hx">
      <header className="pub-h hx-h">
        <Link to="/" className="pub-brand" aria-label="MedMind"><Wordmark /></Link>
        <nav className="pub-nav" aria-label={ar ? 'أقسام الصفحة' : 'Page sections'}>
          {t.nav.map(([label, href]) => <a key={href} className="l" href={href}>{label}</a>)}
        </nav>
        <div className="pub-actions">
          <button type="button" className="btn ghost hx-lang" onClick={toggleLang} lang={ar ? 'en' : 'ar'}><Globe size={16} aria-hidden="true" /><span>{t.lang}</span></button>
          {user ? (
            // Signed in (final phase): the header offers the user's own portal instead of sign-in / sign-up.
            <Link to={'/' + user.roleKey} className="btn hx-join" data-testid="home-my-portal">{ar ? 'بوابتي' : 'My portal'}</Link>
          ) : (
            <>
              <Link to="/login" className="btn o">{t.signin}</Link>
              <Link to="/register" className="btn hx-join">{t.join}</Link>
            </>
          )}
        </div>
      </header>

      {/* Hero — lit stage */}
      <section className="hx-hero" id="find" aria-labelledby="hx-title">
        <div className="hx-hero-copy">
          <span className="hx-eyebrow"><MapPin size={14} aria-hidden="true" />{t.eyebrow}</span>
          <h1 id="hx-title">{t.h1a} <em>{t.h1b}</em></h1>
          <p className="hx-lead">{t.lead}</p>
          <form className="hx-search" role="search" onSubmit={submit} aria-label={t.find}>
            <label className="hx-field">
              <span>{t.what}</span>
              <input ref={inputRef} value={q} onChange={e => setQ(e.target.value)} placeholder={t.whatPh} />
            </label>
            <label className="hx-field">
              <span>{t.where}</span>
              <input value={where} onChange={e => setWhere(e.target.value)} placeholder={t.wherePh} />
            </label>
            <button type="submit" className="btn hx-find"><Search size={17} aria-hidden="true" />{t.find}</button>
          </form>
          <div className="hx-popular">
            <span>{t.popular}</span>
            {POPULAR.map(sp => (
              <button key={sp} type="button" className="chip" onClick={() => pick(sp)}>{ar ? SPECIALTIES.find(x => x.id === sp)?.labelAr || sp : sp}</button>
            ))}
          </div>
        </div>

        <div className="hx-stage" aria-label={t.preview} role="img">
          <span className="hx-stage-tag"><Eye size={14} aria-hidden="true" />{t.preview}</span>
          <VisitCard ar={ar} part="morning" time="09:30" t={t} compact />
          <SlotPreview ar={ar} />
          <RecordPreview ar={ar} />
          <div className="hx-float hx-ask" aria-hidden="true"><Ember size="s" /><span>{ar ? 'متى زيارتي القادمة؟' : 'When is my next visit?'}</span></div>
        </div>
      </section>

      {run && (
        <section className="hx-results" aria-live="polite" data-testid="home-results">
          <div className="hx-results-h">
            <h2 ref={resultsRef} tabIndex={-1}>{t.results(results.length, Math.min(shown, results.length))}</h2>
            <button type="button" className="btn ghost s" onClick={() => { setRun(null); setQ(''); setWhere('') }}>{t.clear}</button>
          </div>
          {results.length === 0 ? <p className="mu">{t.none}</p> : (
            <>
              <div className="hx-results-grid" id="hx-results-grid">
                {visible.map(p => (
                  <article key={p.id} className="hx-prov lift" data-testid="home-result">
                    <p className="hx-prov-cat">{ar ? FACILITY_TYPES.find(f => f.id === p.category)?.labelAr || catLabel(p.category) : catLabel(p.category)}</p>
                    <h3>{p.label}</h3>
                    <p className="mu"><MapPin size={13} aria-hidden="true" /> {[p.district, ar ? govAr(p.governorate) || p.governorate : p.governorate].filter(Boolean).join(ar ? '، ' : ', ')}</p>
                    {p.matched.length > 0 ? (
                      <p className="hx-prov-match" data-testid="home-result-match"><span>{t.matchOn}:</span> {p.matched.map(m => <bdi key={m.kind + m.label} className={'dc-tag m-' + m.kind}>{m.label}</bdi>)}</p>
                    ) : (
                      <div className="hx-prov-tags">{(p.specialties || []).slice(0, 3).map(sp => <span key={sp} className="dc-tag">{ar ? specAr(sp) || sp : sp}</span>)}</div>
                    )}
                    {/* Opens the provider's booking page; a guest is asked to sign in first and returned here afterwards. */}
                    <Link to={'/patient/providers/' + p.id} className="btn o s" data-testid="home-result-book">{user?.roleKey === 'patient' ? (ar ? 'احجز' : 'Book') : t.book}<ArrowRight size={14} className="dir-icon" aria-hidden="true" /></Link>
                  </article>
                ))}
              </div>
              {results.length > PAGE && (
                <div className="hx-results-more">
                  {shown < results.length
                    ? <button type="button" className="btn o" aria-controls="hx-results-grid" onClick={() => setShown(results.length)} data-testid="home-results-more">{t.more(results.length - shown)}</button>
                    : <button type="button" className="btn ghost" aria-controls="hx-results-grid" onClick={() => setShown(PAGE)}>{t.fewer}</button>}
                </div>
              )}
            </>
          )}
          <p className="hx-results-note">{t.resultsNote} {t.searchNote}</p>
        </section>
      )}

      {/* Journey */}
      <section className="hx-sect" id="how" aria-labelledby="hx-how">
        <p className="hx-ey">{t.howEy}</p>
        <h2 id="hx-how" className="hx-h2">{t.howH}</h2>
        <p className="hx-p">{t.howP}</p>
        <div className="hx-journey">
          <ol className="hx-steps">
            {t.steps.map(([h, p], i) => {
              const I = STEP_ICON[i]
              return (
                <li key={h}>
                  <button type="button" className={'hx-step' + (step === i ? ' on' : '')} aria-pressed={step === i} onClick={() => setStep(i)}>
                    <span className="ic" aria-hidden="true"><I size={17} /></span>
                    <span><b>{h}</b><small>{p}</small></span>
                  </button>
                </li>
              )
            })}
          </ol>
          <div className="hx-journey-stage">
            <div key={step} className="hx-journey-screen"><StepScreen i={step} ar={ar} /></div>
            <div className="hx-journey-foot"><span>{t.screen}</span><bdi className="mono">{step + 1} / 6</bdi></div>
          </div>
        </div>
      </section>

      {/* Day parts */}
      <section className="hx-sect" aria-labelledby="hx-dp">
        <p className="hx-ey">{t.dpEy}</p>
        <h2 id="hx-dp" className="hx-h2">{t.dpH}</h2>
        <p className="hx-p">{t.dpP}</p>
        {/* Phones: one card at a time in a swipeable row (keyboard-scrollable when it is a scroller). */}
        <div className="hx-dp-row" {...(phone ? { tabIndex: 0, role: 'region', 'aria-label': t.dpH } : {})}>
          <VisitCard ar={ar} part="morning" time="09:30" t={t} />
          <VisitCard ar={ar} part="afternoon" time="16:00" t={t} />
          <VisitCard ar={ar} part="evening" time="18:30" t={t} />
        </div>
      </section>

      {/* Help around the visit */}
      <section className="hx-sect" aria-labelledby="hx-help">
        <p className="hx-ey">{t.helpEy}</p>
        <h2 id="hx-help" className="hx-h2">{t.helpH}</h2>
        <div className="hx-help">
          <article className="hx-card">
            <span className="hx-tag"><Ember size="s" />{t.asstTag}</span>
            <h3>{t.asstH}</h3>
            <p>{t.asstP}</p>
            <div className="hx-chat" aria-hidden="true">
              <div className="hx-bub u">{t.asstQ}</div>
              <div className="hx-bub a">{t.asstA}<span className="hx-bub-btn"><CalendarCheck size={13} />{t.asstBtn}</span></div>
            </div>
          </article>
          <article className="hx-card">
            <span className="hx-tag warn"><Video size={14} aria-hidden="true" />{t.tcTag}</span>
            <h3>{t.tcH}</h3>
            <p>{t.tcP}</p>
            <div className="hx-call" aria-hidden="true">
              <div className="hx-tile"><span className="av">SH</span><small>{ar ? 'د. سلمى حسن' : 'Dr. Salma Hassan'}</small></div>
              <div className="hx-tile"><span className="av me">MM</span><small>{t.you}</small></div>
              <div className="hx-ctrls"><span><Mic size={14} /></span><span><Video size={14} /></span><span className="end"><PhoneOff size={14} /></span></div>
            </div>
          </article>
        </div>
      </section>

      {/* Getting started — registration stays (decision 4) */}
      <section className="hx-sect hx-center" aria-labelledby="hx-acc">
        <p className="hx-ey">{t.accEy}</p>
        <h2 id="hx-acc" className="hx-h2">{t.accH}</h2>
        <ol className="hx-acc">
          {t.acc.map(([h, p], i) => (
            <li key={h}><span className={'num' + (i === 2 ? ' last' : '')}>{i + 1}</span><b>{h}</b><small>{p}</small></li>
          ))}
        </ol>
        <div className="hx-acc-cta">
          <Link to="/register" className="btn">{t.join}</Link>
          <Link to="/login" className="btn o">{t.signin}</Link>
        </div>
        <p className="hx-fine">{t.accNote}</p>
      </section>

      {/* For providers */}
      <section className="hx-sect" id="providers" aria-labelledby="hx-prov">
        <div className="hx-provs">
          <div className="hx-provs-copy">
            <p className="hx-ey on-dark">{t.provEy}</p>
            <h2 id="hx-prov">{t.provH}</h2>
            <p>{t.provP}</p>
            <ul>{t.provList.map(x => <li key={x}><Check size={16} aria-hidden="true" />{x}</li>)}</ul>
            <Link to="/login" className="btn onfocus">{t.staff}</Link>
          </div>
          <div className="hx-board-wrap">
            <div className="hx-board" aria-hidden="true">
              {[
                [t.board[0], [['Marwan M.', '09:30 · Dr. S. Hassan', 'pending'], ['Hoda A.', '16:00 · Dr. S. Hassan', 'pending']]],
                [t.board[1], [['Omar K.', '09:00 · Room 2', 'in']]],
                [t.board[2], [['Sara N.', '08:30 · Dr. S. Hassan', 'visit']]]
              ].map(([h, cards]) => (
                <div key={h} className="hx-col">
                  <p><b>{h}</b><span className="mono">{cards.length}</span></p>
                  {cards.map(c => (
                    <div key={c[0]} className="hx-bcard">
                      <b>{c[0]}</b><small className="mono" dir="ltr">{c[1]}</small>
                      <span className={'hx-st ' + c[2]}>{c[2] === 'pending' ? t.pending : c[2] === 'in' ? t.checkedIn : t.inVisit}</span>
                    </div>
                  ))}
                </div>
              ))}
            </div>
            <p className="hx-board-cap">{t.samplePatients}</p>
          </div>
        </div>
      </section>

      {/* Safety */}
      <section className="hx-sect" id="safety" aria-labelledby="hx-safe">
        <p className="hx-ey">{t.safeEy}</p>
        <h2 id="hx-safe" className="hx-h2">{t.safeH}</h2>
        <div className="hx-safe">
          {t.safe.map(([I, h, p]) => (
            <article key={h} className="hx-safe-card"><span className="ic" aria-hidden="true"><I size={18} /></span><h3>{h}</h3><p>{p}</p></article>
          ))}
        </div>
      </section>

      {/* Close */}
      <section className="hx-close">
        <span className="hx-rule" aria-hidden="true" />
        <h2>{t.closeH}</h2>
        <div className="row" style={{ justifyContent: 'center' }}>
          <button type="button" className="btn" onClick={focusSearch}><Search size={16} aria-hidden="true" />{t.closeFind}</button>
          <Link to="/login" className="btn o">{t.signin}</Link>
        </div>
        <p className="hx-fine"><ShieldCheck size={14} aria-hidden="true" /> {t.tagline}</p>
      </section>

      <div className="pub-foot">
        <AppFooter />
      </div>
    </div>
  )
}
