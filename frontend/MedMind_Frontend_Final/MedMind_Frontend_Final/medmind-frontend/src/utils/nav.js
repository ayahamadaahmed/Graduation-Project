// Navigation for the six MedMind role workspaces.
// Item tuple: [label EN, route, icon, label AR, tab?]. Truthy `tab` items fill the bottom tab bar
// (≤ 1023 px, max 4, followed by "Me" / "Account" as in every mobile frame: P-07, D-01, F-01, L-01, A-01).
// A string / [en, ar] pair in `tab` is the shorter tab label used by the frames (e.g. "Records").
// Everything stays reachable from the sidebar, the rail and the Me / Account sheet.
// Labels use sentence case to match the web frames (A-01-web, PA-01).
// Phase 3B: an optional 6th element 'ask' marks the assistant entry. On phones the patient tab bar then
// holds five destinations with Ask in the centre, and the account moves to the avatar in the app bar.
// `groups` = [[first item index, EN heading, AR heading], …] — sidebar section headings (web only).
import { DEMO_ACCOUNTS } from '../data/mockAdmin.js'

export const NAV = {
  patient: {
    label: 'Patient',
    labelAr: 'المريض',
    eyebrow: 'Patient',
    eyebrowAr: 'المريض',
    items: [
      ['Home', '/patient', 'Home', 'الرئيسية', true],
      ['Find care', '/patient/find-care', 'Search', 'ابحث عن رعاية', true],
      ['Book a visit', '/patient/book', 'CalendarPlus', 'احجز موعدًا'],
      ['Appointments', '/patient/appointments', 'CalendarDays', 'مواعيدي', ['Visits', 'زياراتي']],
      ['Video visits', '/patient/teleconsult', 'Video', 'الزيارات المرئية'],
      ['Medical record', '/patient/record', 'FileText', 'ملفي الطبي', ['Records', 'سجلاتي']],
      ['Reports', '/patient/reports', 'FileText', 'التقارير'],
      ['AI assistant', '/patient/assistant', 'Bot', 'المساعد الذكي', ['Ask', 'اسأل'], 'ask'],
      ['Messages', '/patient/messages', 'MessageCircle', 'الرسائل']
    ],
    groups: [[0, 'Care', 'الرعاية'], [5, 'Records', 'السجلات'], [7, 'Help', 'المساعدة']]
  },
  provider: {
    label: 'Provider admin',
    labelAr: 'إدارة المنشأة',
    eyebrow: 'Provider admin',
    eyebrowAr: 'إدارة المنشأة',
    items: [
      ['Overview', '/provider', 'BarChart3', 'نظرة عامة', true],
      ['Appointments', '/provider/appointments', 'CalendarDays', 'المواعيد', true],
      ['Patients', '/provider/patients', 'Users', 'المرضى', true],
      ['Doctors', '/provider/doctors', 'Stethoscope', 'الأطباء', true],
      ['Branches', '/provider/branches', 'Building', 'الفروع'],
      ['Visit preparation', '/provider/preparation', 'ClipboardList', 'التحضير للزيارة'],
      ['Diagnostic reports', '/provider/reports', 'FileText', 'التقارير التشخيصية'],
      ['Analytics', '/provider/analytics', 'Activity', 'التحليلات']
    ],
    groups: [[0, 'Operations', 'التشغيل'], [6, 'Insights', 'المؤشرات']]
  },
  doctor: {
    label: 'Doctor',
    labelAr: 'الطبيب',
    eyebrow: 'Doctor',
    eyebrowAr: 'الطبيب',
    items: [
      ['Today', '/doctor', 'Home', 'اليوم', true],
      ['Patients', '/doctor/patients', 'Users', 'المرضى', true],
      ['Schedule', '/doctor/schedule', 'CalendarClock', 'الجدول', true],
      ['Video clinic', '/doctor/teleconsult', 'Video', 'العيادة المرئية'],
      ['AI report review', '/doctor/ai-reports', 'Sparkles', 'مراجعة تقارير الذكاء الاصطناعي'],
      ['Analytics', '/doctor/analytics', 'Activity', 'التحليلات']
    ],
    groups: [[0, 'Clinic', 'العيادة'], [4, 'Review', 'المراجعة'], [5, 'Insights', 'المؤشرات']]
  },
  reception: {
    label: 'Front desk',
    labelAr: 'الاستقبال',
    eyebrow: 'Front desk',
    eyebrowAr: 'الاستقبال',
    items: [
      ['Front desk', '/reception', 'Home', 'مكتب الاستقبال', true],
      ['Appointments & requests', '/reception/requests', 'CalendarDays', 'المواعيد والطلبات', ['Requests', 'الطلبات']],
      ['AI escalations', '/reception/escalations', 'TriangleAlert', 'التصعيدات', ['Escalations', 'التصعيدات']]
    ]
  },
  lab: {
    label: 'Laboratory',
    labelAr: 'المختبر',
    eyebrow: 'Laboratory',
    eyebrowAr: 'المختبر',
    items: [
      ['Lab', '/lab', 'FlaskConical', 'المختبر', true],
      ['Lab bookings', '/lab/bookings', 'TestTube', 'حجوزات المعمل', ['Bookings', 'الحجوزات']],
      ['Report queue', '/lab/queue', 'ClipboardList', 'قائمة التقارير', ['Queue', 'القائمة']]
    ]
  },
  admin: {
    label: 'Platform admin',
    labelAr: 'إدارة المنصة',
    eyebrow: 'Platform admin',
    eyebrowAr: 'إدارة المنصة',
    items: [
      ['Overview', '/admin', 'LayoutGrid', 'نظرة عامة', true],
      ['Providers', '/admin/providers', 'Building2', 'مقدمو الخدمة', true],
      ['Users', '/admin/users', 'Users', 'المستخدمون', true],
      ['Roles & permissions', '/admin/roles', 'ShieldCheck', 'الأدوار والصلاحيات'],
      ['Analytics', '/admin/analytics', 'BarChart3', 'التحليلات'],
      ['Audit log', '/admin/audit', 'ScrollText', 'سجل التدقيق', true]
    ],
    groups: [[0, 'Platform', 'المنصة'], [4, 'Oversight', 'الرقابة']]
  }
}

export const DEMO = DEMO_ACCOUNTS.map(a => [
  a.roleKey,
  a.role,
  a.name,
  `/${a.roleKey}`
])
