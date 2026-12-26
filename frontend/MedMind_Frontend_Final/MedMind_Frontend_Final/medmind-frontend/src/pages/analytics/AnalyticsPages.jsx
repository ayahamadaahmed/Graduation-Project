import { useState } from 'react'
import {
  BarChart3, TrendingUp, Users, Calendar, Video, Clock,
  CheckCircle2, ShieldCheck, MapPin, Building2, Activity
} from 'lucide-react'
import { useDemo } from '../../context/DemoContext'
import { Page, Kpi, Table, Badge, Tabs } from '../../components/common/ui'
import { providers, doctors, byId, GOVERNORATES, FACILITY_TYPES, OWNERSHIP_CATEGORIES } from '../../data/mockProviders'
import { patients } from '../../data/mockPatients'
import useCurrentUser from '../../hooks/useCurrentUser'
import { TODAY } from '../../utils/slots'
import { isReleased, aiReleased } from '../../services/recordAccess'
import { specAr } from '../../services/directorySearch'

const RANGES = [['Today', 'اليوم'], ['Week', 'الأسبوع'], ['Month', 'الشهر'], ['Year-to-Date', 'منذ بداية العام']]

export function PlatformAnalytics() {
  const s = useDemo()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const [range, setRange] = useState('Month')

  // Platform metrics
  const totalFacilities = providers.length
  const totalPatients = patients.length
  const totalDoctors = doctors.length
  const totalAppointments = s.appointments.length
  const onlineConsultations = s.appointments.filter(a => a.visit === 'Online').length
  const todayAppointments = s.appointments.filter(a => a.date === TODAY).length
  // Released to patients only (services/recordAccess — Reviewed or Approved is not released).
  const releasedReports = s.reports.filter(r => isReleased(r) || aiReleased(r)).length
  const aiDrafts = s.reports.filter(r => r.category === 'Clinical Documentation')
  const aiDraftCount = aiDrafts.length
  const approvalRate = aiDraftCount ? Math.round((aiDrafts.filter(r => r.status === 'Approved').length / aiDraftCount) * 100) : 0
  const awaitingReview = s.reports.filter(r => ['Pending Review', 'Under Review', 'Uploaded by Patient'].includes(r.status)).length

  return (
    <Page
      eyebrow={L('Platform admin · Network', 'مسؤول المنصة · الشبكة')}
      title={L('Analytics', 'تحليلات المنصة')}
      sub={L('Counts across providers, governorates and appointments, from sample data.', 'أعداد عبر مقدّمي الخدمة والمحافظات والمواعيد، من بيانات تجريبية.')}
    >
      <div className="row" style={{ justifyContent: 'space-between' }}>
        <Tabs tabs={RANGES.map(([id, a]) => ({ id, label: ar ? a : id }))} value={range} onChange={setRange} label={L('Range', 'الفترة')} />
        <span className="badge">{L('Demo data · not measured telemetry', 'بيانات تجريبية · ليست قياسات فعلية')}</span>
      </div>

      {/* Top Metric Cards */}
      <div className="grid">
        <Kpi n={totalFacilities} l={L('Healthcare facilities', 'المنشآت الصحية')} />
        <Kpi n={totalDoctors} l={L('Licensed physicians', 'الأطباء المرخّصون')} />
        <Kpi n={totalAppointments} l={L('Total booked appointments', 'إجمالي المواعيد المحجوزة')} />
        <Kpi n={onlineConsultations} l={L('AI teleconsultations', 'الاستشارات عن بُعد')} />
        <Kpi n={todayAppointments} l={L('Appointments today', 'مواعيد اليوم')} />
        <Kpi n={releasedReports} l={L('Reports released to patients', 'تقارير أُتيحت للمرضى')} />
      </div>

      {/* Distribution Grids */}
      <div className="grid" style={{ gridTemplateColumns: '1fr 1fr', gap: 20 }}>
        {/* Governorate Distribution */}
        <div className="card" style={{ display: 'grid', gap: 14 }}>
          <h3 style={{ fontSize: 16 }}>{L('Governorate Geographic Distribution', 'التوزيع الجغرافي حسب المحافظة')}</h3>
          <div style={{ display: 'grid', gap: 10 }}>
            {GOVERNORATES.map(g => {
              const count = providers.filter(o => o.governorate === g.name).length
              const pct = Math.round((count / totalFacilities) * 100)
              return (
                <div key={g.id} style={{ display: 'grid', gap: 4 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13 }}>
                    <b>{ar ? g.nameAr : `${g.name} (${g.nameAr})`}</b>
                    <span>{ar ? `${count} منشأة (${pct}%)` : `${count} facilities (${pct}%)`}</span>
                  </div>
                  <div style={{ height: 8, background: '#E6DFD4', borderRadius: 4, overflow: 'hidden' }}>
                    <div style={{ width: `${pct}%`, height: '100%', background: 'var(--teal)' }} />
                  </div>
                </div>
              )
            })}
          </div>
        </div>

        {/* Ownership Categories */}
        <div className="card" style={{ display: 'grid', gap: 14 }}>
          <h3 style={{ fontSize: 16 }}>{L('Healthcare Ownership Categories', 'فئات ملكية المنشآت الصحية')}</h3>
          <div style={{ display: 'grid', gap: 10 }}>
            {OWNERSHIP_CATEGORIES.map(o => {
              const count = providers.filter(p => p.ownership === o.id).length
              const pct = Math.round((count / totalFacilities) * 100) || 5
              return (
                <div key={o.id} style={{ display: 'grid', gap: 4 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13 }}>
                    <b>{ar ? o.labelAr : o.label}</b>
                    <span>{ar ? `${count} منشأة (${pct}%)` : `${count} facilities (${pct}%)`}</span>
                  </div>
                  <div style={{ height: 8, background: '#E6DFD4', borderRadius: 4, overflow: 'hidden' }}>
                    <div style={{ width: `${pct}%`, height: '100%', background: '#A24C26' }} />
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      </div>

      {/* Platform activity. These are counts from the demo data, not measured telemetry:
          no latency, uptime or accuracy figure is claimed anywhere in this prototype. */}
      <h2>{L('Platform Activity', 'نشاط المنصة')}</h2>
      <div className="grid" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))' }}>
        <div className="card">
          <span className="mu">{L('AI SOAP drafts in the demo', 'مسودات SOAP بالذكاء الاصطناعي في العرض التجريبي')}</span>
          <b style={{ fontSize: 24, display: 'block', marginTop: 4 }}>{aiDraftCount}</b>
          <span style={{ fontSize: 11, color: 'var(--teal)' }}>{L('Illustrative records', 'سجلات توضيحية')}</span>
        </div>
        <div className="card">
          <span className="mu">{L('Physician approval rate', 'نسبة اعتماد الأطباء')}</span>
          <b style={{ fontSize: 24, display: 'block', marginTop: 4 }}>{approvalRate}%</b>
          <span style={{ fontSize: 11, color: 'var(--teal)' }}>{L('Derived from the demo drafts', 'محسوبة من المسودات التجريبية')}</span>
        </div>
        <div className="card">
          <span className="mu">{L('Appointments today', 'مواعيد اليوم')}</span>
          <b style={{ fontSize: 24, display: 'block', marginTop: 4 }}>{todayAppointments}</b>
          <span style={{ fontSize: 11, color: 'var(--teal)' }}>{L('Live demo state', 'حالة العرض التجريبي الحالية')}</span>
        </div>
        <div className="card">
          <span className="mu">{L('Reports awaiting review', 'تقارير بانتظار المراجعة')}</span>
          <b style={{ fontSize: 24, display: 'block', marginTop: 4 }}>{awaitingReview}</b>
          <span style={{ fontSize: 11, color: 'var(--teal)' }}>{L('Live demo state', 'حالة العرض التجريبي الحالية')}</span>
        </div>
      </div>
    </Page>
  )
}

export function ProviderAnalytics() {
  const s = useDemo()
  // Scoped to the signed-in provider administrator's tenant.
  const { orgId } = useCurrentUser()
  const prov = providers.find(p => p.id === orgId)
  const appts = s.appointments.filter(a => a.providerId === orgId)

  const inPersonCount = appts.filter(a => a.visit === 'In-person').length
  const onlineCount = appts.filter(a => a.visit === 'Online').length
  const branches = [...new Set(appts.map(a => a.branch))].sort()
  const completedCount = appts.filter(a => a.status === 'Completed').length
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const pctOf = n => Math.round((n / (appts.length || 1)) * 100)

  return (
    <Page
      title={L('Analytics', 'التحليلات')}
      sub={ar
        ? `${prov?.nameAr || prov?.name || 'مؤسستك'} · أعداد من المواعيد والتقارير التجريبية`
        : `${prov?.name || 'Your organisation'} · counts from sample appointments and reports`}
    >
      <div className="grid">
        <Kpi n={appts.length} l={L('Total bookings', 'إجمالي الحجوزات')} />
        <Kpi n={inPersonCount} l={L('In-person clinic visits', 'زيارات العيادة الحضورية')} />
        <Kpi n={onlineCount} l={L('Teleconsultations', 'الاستشارات عن بُعد')} />
        <Kpi n={completedCount} l={L('Completed visits', 'الزيارات المكتملة')} />
      </div>

      <div className="grid" style={{ gridTemplateColumns: '1fr 1fr' }}>
        <div className="card" style={{ display: 'grid', gap: 12 }}>
          <h3 style={{ fontSize: 16 }}>{L('Consultation Modality Breakdown', 'توزيع أنواع الاستشارات')}</h3>
          <div style={{ display: 'grid', gap: 8 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13 }}>
              <span>{L('In-person clinic visits', 'زيارات العيادة الحضورية')}</span>
              <b>{inPersonCount} ({Math.round((inPersonCount / (appts.length || 1)) * 100)}%)</b>
            </div>
            <div style={{ height: 10, background: '#E6DFD4', borderRadius: 5, overflow: 'hidden' }}>
              <div style={{ width: `${Math.round((inPersonCount / (appts.length || 1)) * 100)}%`, height: '100%', background: 'var(--teal)' }} />
            </div>

            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13, marginTop: 8 }}>
              <span>{L('Virtual teleconsultations', 'استشارات افتراضية عن بُعد')}</span>
              <b>{onlineCount} ({Math.round((onlineCount / (appts.length || 1)) * 100)}%)</b>
            </div>
            <div style={{ height: 10, background: '#E6DFD4', borderRadius: 5, overflow: 'hidden' }}>
              <div style={{ width: `${Math.round((onlineCount / (appts.length || 1)) * 100)}%`, height: '100%', background: '#A24C26' }} />
            </div>
          </div>
        </div>

        <div className="card" style={{ display: 'grid', gap: 12 }}>
          <h3 style={{ fontSize: 16 }}>{L('Branch Operational Workload', 'عبء العمل التشغيلي للفروع')}</h3>
          <div style={{ display: 'grid', gap: 10, fontSize: 13 }}>
            {branches.length ? (
              branches.map(b => {
                const n = appts.filter(a => a.branch === b).length
                return (
                  <div key={b}>
                    <b>{b}:</b> {ar ? `${n} من ${appts.length} موعدًا (${pctOf(n)}%)` : `${n} of ${appts.length} appointments (${pctOf(n)}%)`}
                  </div>
                )
              })
            ) : (
              <div className="mu">{L('No appointments recorded for this facility yet.', 'لا توجد مواعيد مسجّلة لهذه المنشأة بعد.')}</div>
            )}
            <div className="mu">{L('Patient waiting time is not tracked in this demo.', 'لا يُتتبَّع وقت انتظار المرضى في هذا العرض التجريبي.')}</div>
          </div>
        </div>
      </div>
    </Page>
  )
}

export function DoctorAnalytics() {
  const s = useDemo()
  // Scoped to the signed-in doctor.
  const { staffId } = useCurrentUser()
  const doctor = byId(doctors, staffId)
  const myAppts = s.appointments.filter(a => a.doctorId === staffId)
  const myAIReports = s.reports.filter(r => r.doctorId === staffId)
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)

  return (
    <Page
      title={L('Analytics', 'التحليلات')}
      sub={ar
        ? `${doctor?.nameAr || doctor?.name || 'الطبيب'} · ${specAr(doctor?.specialty) || doctor?.specialty || 'الممارسة السريرية'}`
        : `${doctor?.name || 'Doctor'} · ${doctor?.specialty || 'Clinical practice'}`}
    >
      <div className="grid">
        <Kpi n={myAppts.length} l={L('Total encounters', 'إجمالي اللقاءات')} />
        <Kpi n={myAIReports.length} l={L('AI SOAP notes generated', 'ملاحظات SOAP المُنشأة بالذكاء الاصطناعي')} />
        <Kpi n={myAIReports.filter(r => r.status === 'Approved').length} l={L('Approved & signed', 'معتمدة وموقّعة')} />
        <Kpi n={myAppts.filter(a => a.status === 'Completed').length} l={L('Completed consultations', 'الاستشارات المكتملة')} />
      </div>

      <div className="card" style={{ display: 'grid', gap: 12 }}>
        <h3 style={{ fontSize: 16 }}>{L('Documentation Efficiency', 'كفاءة التوثيق')}</h3>
        <p className="mu" style={{ fontSize: 13 }}>
          {L('Charting-time savings from AI-assisted documentation have not been measured. A pilot would need to compare documentation time with and without the assistant before any figure is quoted here.',
            'لم يُقَس توفير وقت التوثيق الناتج عن التوثيق بمساعدة الذكاء الاصطناعي. يلزم إجراء تجربة تقارن وقت التوثيق مع المساعد وبدونه قبل ذكر أي رقم هنا.')}
        </p>
      </div>
    </Page>
  )
}
