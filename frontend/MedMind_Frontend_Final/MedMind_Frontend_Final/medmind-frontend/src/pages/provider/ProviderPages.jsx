import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { Building2, Plus, TriangleAlert, ChevronRight, Search, FileText, Mail, ShieldCheck } from 'lucide-react'
import { useDemo } from '../../context/DemoContext'
import useCurrentUser from '../../hooks/useCurrentUser'
import { providers, doctors, byId, dates, catLabel } from '../../data/mockProviders'
import { DEMO_ORG_ID } from '../../data/identity'
import { patients } from '../../data/mockPatients'
import { Page, Table, Badge, Btn, Notice, Crumbs, Modal, Segmented, ScopeNote, EmptyState, Tabs, Confirm } from '../../components/common/ui'
import { FocusAreaChart, Distribution, HBars, Sparkline } from '../../components/common/Charts'
import { shiftISO } from '../../utils/dates'
import ApptTable from '../../components/common/ApptTable'
import { fmtDate, fmt12 } from '../../utils/format'
import { nextSlot, TODAY } from '../../utils/slots'
import { mergeOrgs } from '../../utils/orgs'
import { isLabProvider } from '../../services/bookingService'
import { staffReports, originOf, ORIGIN_LABEL } from '../../services/recordAccess'
import {
  providerFigures, invitableRoles, invitationPreview, staffOf, activeBranches, isDoctorInactive, upcomingWhere, checkAddOn
} from '../../services/adminPolicy'
import { adminError } from '../../components/common/adminErrors'
import { statusText } from '../../components/patient/ApptCards'
import { REVIEWER_ADD_ON } from '../../data/mockAdmin'
import { roleLabel, accountStatusLabel, reportStatusLabel, reportCat } from '../../utils/labels'
import { specAr } from '../../services/directorySearch'

const ACTIVE = ['Confirmed', 'Checked In']
const APPT_FILTER = ['Pending', 'Confirmed', 'Checked In', 'Completed', 'No Show', 'Cancelled']
const VISIT_STATE_AR = { 'Checked In': 'تم الحضور', Confirmed: 'مؤكد', 'No Active Visit': 'لا توجد زيارة نشطة' }
const DAY_AR = ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة', 'السبت']
const specLabel = (sp, ar) => (ar ? specAr(sp) || sp : sp)
const originText = (r, ar) => ORIGIN_LABEL[originOf(r)][ar ? 1 : 0]

// Patients visible to a facility: their own org list plus anyone with an encounter there.
// Always called with the signed-in admin's organisation (the default is kept for older callers only).
export const orgPatients = (s, orgId = DEMO_ORG_ID) =>
  patients.filter(p => p.orgIds.includes(orgId) || s.appointments.some(a => a.patientId === p.id && a.providerId === orgId))

/* A-01-web · Overview — forest focus panel (appointments in the window + daily series),
   "Needs attention" card, status distribution and visit-type breakdown.
   Every number is counted from the demo appointment/report data; nothing is invented
   (booking-success % and channel analytics need /analytics/* and are not shown). */
const WINDOWS = [
  { id: 'today', label: 'Today', ar: 'اليوم', from: 0, to: 0 },
  { id: 'next7', label: 'Next 7 days', ar: 'الأيام السبعة القادمة', from: 0, to: 6 },
  { id: 'last30', label: 'Last 30 days', ar: 'آخر 30 يومًا', from: -29, to: 0 },
  { id: 'all', label: 'All', ar: 'الكل', from: null, to: null }
]
// Phase 4: every appointment status is counted, so the breakdown always adds up to the period total
// (the 3B header listed Confirmed / Completed / Cancelled only and left Pending and Checked In out).
const STATUS_ROWS = [
  { key: 'Pending', en: 'Requested', ar: 'طلبات', color: 'var(--appt-pending)', ring: true },
  { key: 'Confirmed', en: 'Confirmed', ar: 'مؤكدة', color: 'var(--appt-confirmed)' },
  { key: 'Checked In', en: 'Checked in', ar: 'تم الحضور', color: 'var(--forest-500)' },
  { key: 'Completed', en: 'Completed', ar: 'مكتملة', color: 'var(--appt-completed)' },
  { key: 'Cancelled', en: 'Cancelled', ar: 'ملغاة', color: 'var(--appt-cancelled)' },
  { key: 'No Show', en: 'No show', ar: 'لم يحضر', color: 'var(--appt-noshow)', optional: true }
]
const dayLabel = (iso, ar) => new Date(iso + 'T00:00:00').toLocaleDateString(ar ? 'ar-EG-u-nu-latn' : 'en-GB', { weekday: 'short', day: 'numeric' })

// Shared by the provider console pages: the signed-in admin's organisation as merged demo state.
function useOrg() {
  const s = useDemo()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const { orgId: ORG } = useCurrentUser()
  const org = mergeOrgs(providers, s).find(o => o.id === ORG)
  return { s, ar, L, ORG, org, lab: isLabProvider(org), actor: s.actor || {} }
}

export function ProvDash() {
  const { s, ar, L, ORG, org, lab } = useOrg()
  const prov = org
  const [win, setWin] = useState('next7')
  const all = s.appointments.filter(a => a.providerId === ORG)
  const w = WINDOWS.find(x => x.id === win)
  const days = w.from == null
    ? [...new Set(all.map(a => a.date))].sort()
    : Array.from({ length: w.to - w.from + 1 }, (_, i) => shiftISO(TODAY, w.from + i))
  const inWin = w.from == null ? all : all.filter(a => a.date >= days[0] && a.date <= days[days.length - 1])
  const count = st => inWin.filter(a => a.status === st).length
  const series = days.map(d => ({ label: dayLabel(d, ar), value: inWin.filter(a => a.date === d).length }))
  // A-01-web: "Sat 5 – Fri 11 Dec" (month once when both ends share it)
  const loc = ar ? 'ar-EG-u-nu-latn' : 'en-GB'
  const dd = (iso, o) => new Date(iso + 'T00:00:00').toLocaleDateString(loc, o)
  const rangeText = !days.length ? '—'
    : days.length === 1 ? dd(days[0], { weekday: 'short', day: 'numeric', month: 'short' })
      : days[0].slice(0, 7) === days[days.length - 1].slice(0, 7)
        ? `${dd(days[0], { weekday: 'short', day: 'numeric' })} – ${dd(days[days.length - 1], { weekday: 'short', day: 'numeric', month: 'short' })}`
        : `${dd(days[0], { day: 'numeric', month: 'short' })} – ${dd(days[days.length - 1], { day: 'numeric', month: 'short' })}`
  // Every figure is counted from the shared demo state (services/adminPolicy providerFigures).
  const fig = providerFigures(s, org, TODAY, doctors)
  const todays = all.filter(a => a.date === TODAY && a.status !== 'Cancelled').sort((a, b) => a.time.localeCompare(b.time))
  const pl = (n, one, many) => (n === 1 ? one : many)
  const attention = [
    fig.pendingRequests > 0 && { n: fig.pendingRequests, t: L(pl(fig.pendingRequests, 'booking request waiting for your front desk', 'booking requests waiting for your front desk'), 'طلب حجز بانتظار مكتب الاستقبال'), to: '/provider/appointments?st=Pending', id: 'att-requests' },
    fig.checkedInToday > 0 && { n: fig.checkedInToday, t: L(pl(fig.checkedInToday, 'patient checked in today', 'patients checked in today'), 'مريض حضر اليوم'), to: '/provider/appointments?st=' + encodeURIComponent('Checked In'), id: 'att-checked-in' },
    fig.reportsInProgress > 0 && { n: fig.reportsInProgress, t: L(pl(fig.reportsInProgress, 'report not yet released (status only)', 'reports not yet released (status only)'), 'تقرير لم يصدر بعد (الحالة فقط)'), to: '/provider/reports', id: 'att-reports' },
    fig.staffInvited > 0 && { n: fig.staffInvited, t: L(pl(fig.staffInvited, 'staff invitation not accepted yet', 'staff invitations not accepted yet'), 'دعوة موظف لم تُقبل بعد'), to: '/provider/doctors?tab=staff', id: 'att-invites' },
    fig.doctorsInactive > 0 && { n: fig.doctorsInactive, t: L(pl(fig.doctorsInactive, 'doctor profile inactive', 'doctor profiles inactive'), 'ملف طبيب غير نشط'), to: '/provider/doctors', id: 'att-inactive' }
  ].filter(Boolean)
  const visitRows = [['In-person', L('In person', 'حضوري')], ['Online', L('Online', 'عن بُعد')]].map(([v, l]) => ({ label: l, value: inWin.filter(a => a.visit === v).length }))
  const known = STATUS_ROWS.map(r => r.key)
  const other = inWin.filter(a => !known.includes(a.status)).length
  const statusRows = [
    ...STATUS_ROWS.filter(r => !r.optional || count(r.key) > 0).map(r => ({ label: ar ? r.ar : r.en, value: count(r.key), color: r.color, ring: r.ring })),
    ...(other ? [{ label: L('Other', 'أخرى'), value: other, color: 'var(--limestone-400)' }] : [])
  ]
  const chartLabel = `${L('Appointments per day', 'المواعيد في كل يوم')}: ${series.map(p => `${p.label} ${p.value}`).join(', ')}`

  return (
    <Page
      eyebrow={`${L('Provider admin', 'مدير مقدم الخدمة')} · ${prov?.name || L('All branches', 'كل الفروع')}`}
      title={ar ? 'نظرة عامة' : 'Overview'}
      actions={<Segmented label={L('Period', 'الفترة')} options={WINDOWS.map(x => ({ id: x.id, label: ar ? x.ar : x.label }))} value={win} onChange={setWin} />}
    >
      <div className="grid-2 prov-top">
        <section className="focus-panel" aria-label={L('Appointments', 'المواعيد')}>
          <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', alignItems: 'flex-start' }}>
            <div style={{ flex: 1, display: 'grid', gap: 4, minWidth: 150 }}>
              <p className="fp-label">{L('Appointments', 'المواعيد')} · <bdi>{rangeText}</bdi></p>
              <p className="fp-hero" data-testid="prov-total">{inWin.length}</p>
              <p className="fp-delta">{L(`${all.length} on record across all dates`, `${all.length} مسجلة في كل التواريخ`)}</p>
            </div>
            {series.length > 1 && <span className="only-narrow"><Sparkline width={110} points={series} label={chartLabel} /></span>}
          </div>
          {/* All statuses, adding up to the total above */}
          <ul className="prov-stats" aria-label={L('Appointments by status in this period', 'المواعيد حسب الحالة في هذه الفترة')} data-testid="prov-status-stats">
            {statusRows.map(r => (
              <li key={r.label} className="fp-stat"><b className="tn">{r.value}</b><span>{r.label}</span></li>
            ))}
          </ul>
          {series.length > 1 ? (
            <div className="only-wide"><FocusAreaChart points={series} label={chartLabel} /></div>
          ) : (
            <div style={{ display: 'grid', gap: 6, marginTop: 6 }}>
              {todays.length === 0 && <p className="mu">{L('No appointments today.', 'لا توجد مواعيد اليوم.')}</p>}
              {todays.map(a => (
                <div key={a.id} className="hero-row">
                  <span className="dot" aria-hidden="true" />
                  <span className="time"><bdi>{fmt12(a.time)}</bdi></span>
                  <b>{byId(patients, a.patientId)?.name || a.patientName}</b>
                  <span className="spacer mu">{byId(doctors, a.doctorId)?.name || a.serviceName}</span>
                  <span style={{ color: 'var(--text-on-dark-secondary)', fontSize: 12.5 }}>{statusText(a.status, ar)}</span>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="card raised prov-side" aria-label={L('Needs attention', 'يحتاج إلى متابعة')}>
          <h3 className="prov-side-h">{L('Needs attention', 'يحتاج إلى متابعة')}</h3>
          {attention.length === 0 && <p className="mu">{L('Nothing needs your attention right now.', 'لا شيء يحتاج إلى متابعتك الآن.')}</p>}
          {attention.map(item => (
            <Link key={item.id} to={item.to} className="list-row prov-att" data-testid={item.id}>
              <TriangleAlert size={20} color="var(--warning)" aria-hidden="true" style={{ flex: 'none' }} />
              <span className="body"><b style={{ fontWeight: 600 }}><bdi className="tn">{item.n}</bdi> {item.t}</b></span>
              <ChevronRight size={18} className="chev dir-icon" aria-hidden="true" />
            </Link>
          ))}
          <div className="prov-side-sect">
            <h3 className="prov-side-h">{L('By status', 'حسب الحالة')} <span className="mu">· {L(`${inWin.length} in this period`, `${inWin.length} في هذه الفترة`)}</span></h3>
            <Distribution label={L('Appointments by status', 'المواعيد حسب الحالة')} rows={statusRows} />
          </div>
        </section>
      </div>

      <div className="grid-split">
        <section style={{ display: 'grid', gap: 10, alignContent: 'start' }}>
          <div className="section-head"><h2>{L('By visit type', 'حسب نوع الزيارة')}</h2></div>
          <HBars mono={false} label={L('Appointments by visit type', 'المواعيد حسب نوع الزيارة')} rows={visitRows} />
          <p className="helper">{L('In-person and online visits in this period.', 'الزيارات الحضورية وعن بُعد في هذه الفترة.')}</p>
        </section>
        <section style={{ display: 'grid', gap: 10, alignContent: 'start' }}>
          <div className="section-head"><h2>{L('Organisation', 'المنشأة')}</h2><Link to="/provider/doctors">{L('Staff', 'الفريق')}</Link></div>
          <p className="helper" data-testid="prov-figures">
            {L(`${fig.staffActive} active staff ${pl(fig.staffActive, 'account', 'accounts')} · ${fig.branchesActive} active ${pl(fig.branchesActive, 'branch', 'branches')}${lab ? '' : ` · ${fig.doctorsActive} active ${pl(fig.doctorsActive, 'doctor', 'doctors')}`}. Booking requests from the patient app are confirmed by your front desk.`,
              `${fig.staffActive} حساب موظف نشط · ${fig.branchesActive} فرع نشط${lab ? '' : ` · ${fig.doctorsActive} طبيب نشط`}. يؤكد مكتب الاستقبال طلبات الحجز القادمة من تطبيق المريض.`)}
          </p>
        </section>
      </div>

      <div className="section-head"><h2>{L('Upcoming appointments', 'المواعيد القادمة')}</h2><Link to="/provider/appointments">{L('All appointments', 'كل المواعيد')}</Link></div>
      <ApptTable showPatient profileBase="/provider/patients/" rows={all.filter(a => ACTIVE.includes(a.status) && a.date >= TODAY)} empty={L('No upcoming appointments.', 'لا توجد مواعيد قادمة.')} />

      <div className="section-head"><h2>{L('Recent activity', 'النشاط الأخير')}</h2></div>
      <Table
        rows={s.audit.filter(a => a.orgId === ORG).slice(0, 5)}
        empty={L('No recorded activity by your organisation yet.', 'لا يوجد نشاط مسجل لمنشأتك بعد.')}
        listRow={a => ({ title: a.action, sub: <><bdi className="mono">{a.time}</bdi> · {a.user} · <bdi className="mono">{a.resource}</bdi></> })}
        cols={[
          { h: L('Time', 'الوقت'), render: a => <span className="mono"><bdi>{a.time}</bdi></span> },
          { h: L('Actor', 'المنفذ'), k: 'user' },
          { h: L('Action', 'الإجراء'), k: 'action' },
          { h: L('Resource', 'المورد'), render: a => <span className="mono">{a.resource}</span> }
        ]}
      />
    </Page>
  )
}

export function ProvAppts() {
  const { s, ar, L, ORG, lab } = useOrg()
  const [params] = useSearchParams()
  const [f, setF] = useState({ st: params.get('st') || '', doc: '', q: '' })
  const set = k => e => setF({ ...f, [k]: e.target.value })

  const rows = s.appointments.filter(
    a =>
      a.providerId === ORG &&
      (!f.st || a.status === f.st) &&
      (!f.doc || a.doctorId === f.doc) &&
      (!f.q || (byId(patients, a.patientId)?.name || a.patientName || '').toLowerCase().includes(f.q.toLowerCase()))
  )

  return (
    <Page title={L('Appointments', 'المواعيد')} sub={L('Every appointment at your organisation, newest dates last. The front desk confirms, moves and checks in bookings.', 'كل المواعيد في منشأتك. يؤكد مكتب الاستقبال الحجوزات وينقلها ويسجل الحضور.')}>
      <div className="card filters">
        <label>
          {L('Patient', 'المريض')}
          <input value={f.q} onChange={set('q')} placeholder={L('Patient name...', 'اسم المريض...')} />
        </label>
        <label>
          {L('Status', 'الحالة')}
          <select value={f.st} onChange={set('st')}>
            <option value="">{L('All statuses', 'كل الحالات')}</option>
            {APPT_FILTER.map(x => (
              <option key={x} value={x}>{statusText(x, ar)}</option>
            ))}
          </select>
        </label>
        {!lab && (
          <label>
            {L('Doctor', 'الطبيب')}
            <select value={f.doc} onChange={set('doc')}>
              <option value="">{L('All doctors', 'كل الأطباء')}</option>
              {doctors.filter(d => d.providerId === ORG).map(d => (
                <option key={d.id} value={d.id}>{ar ? `${d.nameAr || d.name} (${specLabel(d.specialty, ar)})` : `${d.name} (${d.specialty})`}</option>
              ))}
            </select>
          </label>
        )}
      </div>

      <ApptTable showPatient profileBase="/provider/patients/" rows={rows} empty={L('No appointments match these filters.', 'لا توجد مواعيد تطابق هذه التصفية.')} />
      <p className="helper">{L('Check-in, completion and no-show changes need the day-worklist contracts (GAP-07, GAP-08); in this demo they update local sample data only.', 'تغييرات الحضور والإكمال وعدم الحضور تحتاج عقود قائمة عمل اليوم (GAP-07، GAP-08)؛ وفي هذا العرض تحدّث البيانات النموذجية المحلية فقط.')}</p>
    </Page>
  )
}

export function ProvPatients() {
  const { s, ar, L, ORG, org } = useOrg()
  const [q, setQ] = useState('')
  const [st, setSt] = useState('')
  const stateText = v => (ar ? VISIT_STATE_AR[v] || v : v)

  const rows = orgPatients(s, ORG)
    .filter(p => (p.name + p.id).toLowerCase().includes(q.toLowerCase()))
    .map(p => {
      const ap = s.appointments.filter(a => a.patientId === p.id && a.providerId === ORG)
      return {
        ...p,
        nx: ap.filter(a => ACTIVE.includes(a.status) && a.date >= TODAY).map(a => a.date).sort()[0],
        last: ap.filter(a => a.status === 'Completed').map(a => a.date).sort().pop(),
        state: ap.some(a => a.status === 'Checked In')
          ? 'Checked In'
          : ap.some(a => a.status === 'Confirmed')
          ? 'Confirmed'
          : 'No Active Visit'
      }
    })
    .filter(p => !st || p.state === st)

  return (
    <Page title={L('Patients', 'المرضى')} sub={L(`Patients with a record or a visit at ${org?.name || 'your organisation'}. Administrative view: visits and document status only.`, `المرضى الذين لهم سجل أو زيارة في ${org?.name || 'منشأتك'}. عرض إداري: الزيارات وحالة المستندات فقط.`)}>
      <div className="card filters">
        <label>
          {L('Search', 'بحث')}
          <span className="field-box">
            <Search size={18} className="lead" aria-hidden="true" />
            <input value={q} onChange={e => setQ(e.target.value)} placeholder={L('Name or patient ID', 'الاسم أو رقم المريض')} />
          </span>
        </label>
        <label>
          {L('Visit state', 'حالة الزيارة')}
          <select value={st} onChange={e => setSt(e.target.value)}>
            <option value="">{L('All', 'الكل')}</option>
            {['Checked In', 'Confirmed', 'No Active Visit'].map(v => <option key={v} value={v}>{stateText(v)}</option>)}
          </select>
        </label>
      </div>

      <Table
        rows={rows}
        empty={L('No patients match your search criteria.', 'لا يوجد مرضى يطابقون البحث.')}
        listRow={p => ({ title: p.name, sub: <bdi className="mono">{p.id}</bdi>, lead: <span className="av-s">{p.name.split(' ').map(w => w[0]).slice(0, 2).join('')}</span>, to: '/provider/patients/' + p.id })}
        cols={[
          {
            h: L('Patient', 'المريض'),
            render: p => (
              <span style={{ display: 'grid' }}>
                <Link className="pl" to={'/provider/patients/' + p.id}>{p.name}</Link>
                <span className="mu mono"><bdi>{p.id}</bdi></span>
              </span>
            )
          },
          { h: L('Next visit', 'الزيارة القادمة'), render: p => <span className="mono"><bdi>{p.nx ? fmtDate(p.nx) : '—'}</bdi></span> },
          { h: L('Last visit', 'آخر زيارة'), render: p => <span className="mono"><bdi>{p.last ? fmtDate(p.last) : '—'}</bdi></span> },
          { h: L('State', 'الحالة'), render: p => <Badge status={p.state}>{stateText(p.state)}</Badge> },
          {
            h: '',
            render: p => <Btn o size="s" to={'/provider/patients/' + p.id}>{L('Visits & documents', 'الزيارات والمستندات')}</Btn>
          }
        ]}
      />
    </Page>
  )
}

/* Provider admin patient page — administrative data only (doc 03 §3.8: no clinical read). The clinical
   record (history, allergies, medications, notes, results, AI notes) is for treating clinicians and the patient. */
export function ProvPatient() {
  const { id } = useParams()
  const { s, ar, L, ORG, org, actor } = useOrg()
  const p = byId(patients, id)

  if (!p || !orgPatients(s, ORG).some(x => x.id === id)) {
    return (
      <div>
        <Notice type="err">
          {L('Unauthorized: this patient does not belong to your organization.', 'غير مصرّح: هذا المريض لا يتبع منشأتك.')} <Link to="/provider/patients">{L('Back to Patients', 'العودة إلى المرضى')}</Link>
        </Notice>
      </div>
    )
  }
  const appts = s.appointments.filter(a => a.patientId === id && a.providerId === ORG)
  const docs = staffReports(s, actor, id).sort((a, b) => String(b.date).localeCompare(String(a.date)))

  return (
    <Page eyebrow={L('Provider admin · Patient', 'مدير المنشأة · مريض')} title={p.name}>
      <Crumbs items={[{ to: '/provider/patients', l: L('Patients', 'المرضى') }, { l: p.name }]} />
      <div data-testid="prov-patient-admin">
        <Notice type="info" title={L('Administrative view', 'عرض إداري')}>
          {L('Visits at your organisation and the status of its documents. Medical history, allergies, medications, clinical notes and result values are visible only to treating clinicians, the issuing laboratory and the patient.',
            'الزيارات في منشأتك وحالة مستنداتها. التاريخ المرضي والحساسية والأدوية والملاحظات السريرية وقيم النتائج مرئية فقط للأطباء المعالجين والمعمل المُصدر والمريض.')}
        </Notice>
      </div>
      <dl className="kv card" style={{ margin: 0 }}>
        <div><dt>{L('Patient ID', 'رقم المريض')}</dt><dd><bdi className="mono">{p.id}</bdi></dd></div>
        <div><dt>{L('Visits at', 'الزيارات في')} {org?.name}</dt><dd className="tn">{appts.length}</dd></div>
        <div><dt>{L('Next visit', 'الزيارة القادمة')}</dt><dd><bdi>{appts.filter(a => ACTIVE.includes(a.status) && a.date >= TODAY).map(a => fmtDate(a.date)).sort()[0] || '—'}</bdi></dd></div>
      </dl>
      <div className="section-head"><h2>{L('Appointments', 'المواعيد')}</h2></div>
      <ApptTable rows={appts} empty={L('No appointments at your organisation.', 'لا توجد مواعيد في منشأتك.')} />
      <div className="section-head"><h2>{L('Documents (status only)', 'المستندات (الحالة فقط)')}</h2></div>
      <Table
        rows={docs}
        empty={L('No documents at your organisation.', 'لا توجد مستندات في منشأتك.')}
        listRow={r => ({ title: r.name, sub: <>{originText(r, ar)} · <bdi>{fmtDate(r.date)}</bdi></>, trailing: <Badge status={r.status}>{reportStatusLabel(r.status, ar)}</Badge>, to: `/provider/patients/${id}/reports/${r.id}` })}
        cols={[
          { h: L('Document', 'المستند'), render: r => <Link className="pl" to={`/provider/patients/${id}/reports/${r.id}`}>{r.name}</Link> },
          { h: L('Origin', 'المصدر'), render: r => originText(r, ar) },
          { h: L('Date', 'التاريخ'), render: r => <bdi className="mono">{fmtDate(r.date)}</bdi> },
          { h: L('Status', 'الحالة'), render: r => <Badge status={r.status}>{reportStatusLabel(r.status, ar)}</Badge> }
        ]}
      />
    </Page>
  )
}

const DAY = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
const hoursOf = (s, doctorId, ar = false) =>
  (s.availability || []).filter(r => r.doctorId === doctorId && r.kind === 'work' && r.enabled)
    .map(r => `${r.days.map(d => (ar ? DAY_AR : DAY)[d]).join(ar ? '، ' : ' ')} ${r.start}–${r.end}`)

/* Doctors & staff — doctor profiles (status, hours, bookings) and staff accounts (invite preview, suspend,
   reviewer add-on). Every action runs through the checked DemoContext operations (services/adminPolicy). */
export function ProvDoctors() {
  const { s, ar, L, ORG, org, lab, actor } = useOrg()
  const [params, setParams] = useSearchParams()
  const tab = lab ? 'staff' : params.get('tab') === 'staff' ? 'staff' : 'doctors'
  const [sp, setSp] = useState('')
  const [q, setQ] = useState('')
  const [msg, setMsg] = useState(null)
  const [dlg, setDlg] = useState(null) // { kind, target, reason, err }
  const ds = doctors.filter(d => d.providerId === ORG && (!sp || d.specialty === sp) &&
    (!q || (d.name + ' ' + d.specialty).toLowerCase().includes(q.toLowerCase())))
  const staff = staffOf(s, ORG).filter(u => !q || (u.name + ' ' + u.email + ' ' + u.role).toLowerCase().includes(q.toLowerCase()))
  // inDialog: keep the form open and show the refusal next to the fields; otherwise close and show it above.
  const done = (res, okText, inDialog) => {
    if (res?.ok) { setDlg(null); setMsg({ type: 'success', text: okText }); return }
    if (inDialog) setDlg(d => (d ? { ...d, err: adminError(res, ar) } : d))
    else { setDlg(null); setMsg({ type: 'err', text: adminError(res, ar) }) }
  }
  const close = () => setDlg(null)
  const me = u => actor.email && u.email.toLowerCase() === actor.email
  // Shared by the wide table and the phone list rows.
  const doctorActions = d => isDoctorInactive(s, d.id)
    ? <Btn o size="s" onClick={() => setDlg({ kind: 'doc-on', target: d })}>{L('Reactivate', 'إعادة التفعيل')}</Btn>
    : <Btn o size="s" variant="danger" onClick={() => setDlg({ kind: 'doc-off', target: d, reason: '', err: '' })}>{L('Deactivate…', 'إيقاف…')}</Btn>
  const staffActions = u => {
    if (me(u)) return <span className="helper">{L('Your account', 'حسابك')}</span>
    if (u.role === 'Provider Admin') return <span className="helper">{L('Managed by the platform admin', 'يديره مدير المنصة')}</span>
    const reviewer = (u.addOns || []).includes(REVIEWER_ADD_ON)
    const canAddOn = lab && u.role === 'Laboratory Staff' && u.status === 'Active'
    return (
      <span style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
        {u.status === 'Active' && <Btn o size="s" variant="danger" onClick={() => setDlg({ kind: 'suspend', target: u, reason: '', err: '' })}>{L('Suspend…', 'إيقاف…')}</Btn>}
        {u.status === 'Suspended' && <Btn o size="s" onClick={() => setDlg({ kind: 'reactivate', target: u })}>{L('Reactivate', 'إعادة التفعيل')}</Btn>}
        {u.status === 'Invited' && <Btn o size="s" onClick={() => setDlg({ kind: 'revoke', target: u, reason: '', err: '' })}>{L('Revoke invitation…', 'إلغاء الدعوة…')}</Btn>}
        {canAddOn && <Btn o size="s" onClick={() => setDlg({ kind: reviewer ? 'addon-off' : 'addon-on', target: u })}>{reviewer ? L('Remove reviewer…', 'إزالة المراجع…') : L('Make reviewer…', 'تعيين مراجعًا…')}</Btn>}
      </span>
    )
  }

  return (
    <Page
      title={lab ? L('Staff', 'الموظفون') : L('Doctors & staff', 'الأطباء والموظفون')}
      sub={L(`People at ${org?.name || 'your organisation'}. Changes stay in this browser’s demo data; no e-mail is sent.`, `العاملون في ${org?.name || 'منشأتك'}. تبقى التغييرات في بيانات العرض بهذا المتصفح؛ ولا تُرسل رسائل.`)}
      actions={<Btn onClick={() => setDlg({ kind: 'invite', name: '', email: '', role: invitableRoles(org)[0], err: '' })}><Mail size={18} aria-hidden="true" /><span>{L('Invite staff…', 'دعوة موظف…')}</span></Btn>}
    >
      {msg && <div data-testid="prov-msg"><Notice type={msg.type}>{msg.text}</Notice></div>}
      {!lab && <Tabs label={L('People', 'الأشخاص')} tabs={[{ id: 'doctors', label: L('Doctors', 'الأطباء'), count: doctors.filter(d => d.providerId === ORG).length }, { id: 'staff', label: L('Staff accounts', 'حسابات الموظفين'), count: staffOf(s, ORG).length }]} value={tab} onChange={v => { setParams(v === 'staff' ? { tab: 'staff' } : {}, { replace: true }); setMsg(null) }} />}
      <div className="card filters">
        <label>
          {L('Search', 'بحث')}
          <span className="field-box">
            <Search size={18} className="lead" aria-hidden="true" />
            <input value={q} onChange={e => setQ(e.target.value)} placeholder={tab === 'doctors' ? L('Name or specialty', 'الاسم أو التخصص') : L('Name, e-mail or role', 'الاسم أو البريد أو الدور')} />
          </span>
        </label>
        {tab === 'doctors' && (
          <label>
            {L('Specialty', 'التخصص')}
            <select value={sp} onChange={e => setSp(e.target.value)}>
              <option value="">{L('All specialties', 'كل التخصصات')}</option>
              {[...new Set(doctors.filter(d => d.providerId === ORG).map(d => d.specialty))].map(x => (
                <option key={x} value={x}>{specLabel(x, ar)}</option>
              ))}
            </select>
          </label>
        )}
      </div>

      {tab === 'doctors' ? (
        <>
          <Table
            rows={ds}
            listRow={d => ({ title: ar ? d.nameAr || d.name : d.name, sub: `${specLabel(d.specialty, ar)} · ${d.branch}`, lead: <span className="av-s">{d.name.replace(/^Dr\.\s*/, '').split(' ').map(w => w[0]).slice(0, 2).join('')}</span>, trailing: <Badge status={isDoctorInactive(s, d.id) ? 'Inactive' : 'Active'}>{accountStatusLabel(isDoctorInactive(s, d.id) ? 'Inactive' : 'Active', ar)}</Badge>, actions: doctorActions(d) })}
            cols={[
              { h: L('Doctor', 'الطبيب'), render: d => <span style={{ display: 'grid' }}><b>{ar ? d.nameAr || d.name : d.name}</b><span className="mu">{specLabel(d.specialty, ar)}</span></span> },
              { h: L('Branch', 'الفرع'), k: 'branch' },
              { h: L('Weekly hours', 'ساعات العمل'), render: d => <span className="helper" style={{ display: 'grid' }}>{hoursOf(s, d.id, ar).map(h => <bdi key={h}>{h}</bdi>)}{!hoursOf(s, d.id).length && '—'}</span> },
              {
                h: L('Next available slot', 'أقرب موعد متاح'),
                render: d => {
                  if (isDoctorInactive(s, d.id)) return <span className="mu">{L('Not bookable', 'غير متاح للحجز')}</span>
                  const n = nextSlot(s, d.id, dates)
                  return n ? <span className="mono"><bdi>{fmtDate(n.date)} · {fmt12(n.time)}</bdi></span> : <span className="mu">{L('None in the next 14 days', 'لا يوجد خلال الأيام الـ14 القادمة')}</span>
                }
              },
              { h: L('Upcoming bookings', 'الحجوزات القادمة'), render: d => <span className="tn">{upcomingWhere(s, a => a.doctorId === d.id, TODAY).length}</span> },
              { h: L('Status', 'الحالة'), render: d => <Badge data-testid="doctor-status" status={isDoctorInactive(s, d.id) ? 'Inactive' : 'Active'}>{accountStatusLabel(isDoctorInactive(s, d.id) ? 'Inactive' : 'Active', ar)}</Badge> },
              { h: '', render: doctorActions }
            ]}
          />
          <p className="helper">{L('Hours come from each doctor’s weekly rules (doctor schedule). Who edits them — the doctor or the provider admin — is open decision DEC-06. Adding a doctor profile (specialty, fees, schedule) needs the doctor onboarding contract; here you can invite the doctor’s account.', 'تأتي الساعات من قواعد كل طبيب الأسبوعية. من يعدلها — الطبيب أم مدير المنشأة — قرار مفتوح (DEC-06). إضافة ملف طبيب تحتاج عقد تسجيل الأطباء؛ هنا يمكنك دعوة حساب الطبيب.')}</p>
        </>
      ) : (
        <Table
          rows={staff}
          empty={L('No staff accounts match.', 'لا توجد حسابات مطابقة.')}
          listRow={u => ({ title: u.name, sub: <><bdi className="mono">{u.email}</bdi> · {roleLabel(u.role, ar)}{(u.addOns || []).includes(REVIEWER_ADD_ON) ? L(' · reviewer', ' · مراجع') : ''}</>, trailing: <Badge status={u.status}>{accountStatusLabel(u.status, ar)}</Badge>, actions: staffActions(u) })}
          cols={[
            { h: L('Account', 'الحساب'), render: u => <span style={{ display: 'grid' }}><b>{u.name}{me(u) ? ` (${L('you', 'أنت')})` : ''}</b><span className="mu mono"><bdi>{u.email}</bdi></span></span> },
            { h: L('Role', 'الدور'), render: u => <span style={{ display: 'grid', gap: 4 }}>{roleLabel(u.role, ar)}{(u.addOns || []).includes(REVIEWER_ADD_ON) && <span className="badge navy" data-testid="reviewer-badge"><ShieldCheck size={12} aria-hidden="true" /> {L('Diagnostic reviewer', 'مراجع تشخيصي')}</span>}</span> },
            { h: L('Status', 'الحالة'), render: u => <Badge data-testid="account-status" status={u.status}>{accountStatusLabel(u.status, ar)}</Badge> },
            { h: '', render: staffActions }
          ]}
        />
      )}
      <ScopeNote gap={<bdi dir="ltr">doc 03 §3.6</bdi>}>{L('Provider admins invite receptionists and doctors (clinics) or receptionists and laboratory staff (laboratories), and assign the diagnostic reviewer add-on. Admin roles are never given from here.', 'يدعو مدير المنشأة موظفي الاستقبال والأطباء (العيادات) أو موظفي الاستقبال وفريق المعمل (المعامل)، ويعين إضافة المراجع التشخيصي. لا تُمنح أدوار الإدارة من هنا.')}</ScopeNote>

      {dlg?.kind === 'invite' && (
        <Modal title={L('Invite a staff member', 'دعوة موظف')} onClose={close} closeLabel={L('Close', 'إغلاق')}>
          <form noValidate style={{ display: 'grid', gap: 12 }} data-testid="invite-form" onSubmit={e => { e.preventDefault(); done(s.inviteStaff({ name: dlg.name, email: dlg.email, role: dlg.role }), L(`Invitation prepared for ${dlg.email.trim()}. No e-mail was sent (demo).`, `تم تجهيز دعوة ${dlg.email.trim()}. لم تُرسل أي رسالة (عرض تجريبي).`), true) }}>
            <label>{L('Full name', 'الاسم الكامل')}<input value={dlg.name} onChange={e => setDlg({ ...dlg, name: e.target.value, err: '' })} maxLength={90} /></label>
            <label>{L('Work e-mail', 'البريد الإلكتروني للعمل')}<input type="email" dir="ltr" value={dlg.email} onChange={e => setDlg({ ...dlg, email: e.target.value, err: '' })} /></label>
            <label>{L('Role', 'الدور')}
              <select value={dlg.role} onChange={e => setDlg({ ...dlg, role: e.target.value, err: '' })}>
                {invitableRoles(org).map(r => <option key={r} value={r}>{roleLabel(r, ar)}</option>)}
              </select>
            </label>
            <div className="card" data-testid="invite-preview" style={{ display: 'grid', gap: 4, background: 'var(--surface-2, #FBF8F3)' }}>
              {(() => { const pv = invitationPreview(org, dlg); return <><span className="helper">{L('Preview — not sent', 'معاينة — لن تُرسل')}</span><b style={{ fontSize: 13 }}>{pv.subject}</b><span className="mono helper" dir="ltr">{L('To', 'إلى')}: {pv.to}</span><p style={{ whiteSpace: 'pre-line', fontSize: 13, margin: 0 }}>{pv.body}</p></> })()}
            </div>
            {dlg.err && <span className="field-err" role="alert">{dlg.err}</span>}
            <div className="dialog-actions"><Btn type="submit">{L('Prepare invitation', 'تجهيز الدعوة')}</Btn><Btn type="button" o onClick={close}>{L('Cancel', 'إلغاء')}</Btn></div>
          </form>
        </Modal>
      )}
      {['suspend', 'revoke', 'doc-off'].includes(dlg?.kind) && (
        <Modal title={dlg.kind === 'doc-off' ? L(`Deactivate ${dlg.target.name}?`, `إيقاف ${dlg.target.name}؟`) : dlg.kind === 'revoke' ? L(`Revoke the invitation for ${dlg.target.name}?`, `إلغاء دعوة ${dlg.target.name}؟`) : L(`Suspend ${dlg.target.name}?`, `إيقاف ${dlg.target.name}؟`)} onClose={close} closeLabel={L('Close', 'إغلاق')}>
          <form noValidate style={{ display: 'grid', gap: 12 }} data-testid="reason-form" onSubmit={e => {
            e.preventDefault()
            if (dlg.kind === 'doc-off') done(s.setDoctorStatus(dlg.target.id, 'Inactive', dlg.reason), L(`${dlg.target.name} is inactive and no longer bookable.`, `${dlg.target.name} غير نشط ولم يعد متاحًا للحجز.`), true)
            else done(s.setAccountStatus(dlg.target.id, dlg.kind === 'revoke' ? 'Revoked' : 'Suspended', dlg.reason), dlg.kind === 'revoke' ? L('Invitation revoked.', 'تم إلغاء الدعوة.') : L(`${dlg.target.name} is suspended and can’t sign in.`, `تم إيقاف ${dlg.target.name} ولا يمكنه تسجيل الدخول.`), true)
          }}>
            <p className="mu" style={{ margin: 0 }}>{dlg.kind === 'doc-off'
              ? L('Patients can no longer find or book this doctor. A doctor with upcoming bookings can’t be deactivated — nothing is cancelled automatically.', 'لن يتمكن المرضى من العثور على هذا الطبيب أو حجزه. لا يمكن إيقاف طبيب لديه حجوزات قادمة — لا يُلغى شيء تلقائيًا.')
              : dlg.kind === 'revoke' ? L('The invitation can no longer be used. The record is kept for the audit trail.', 'لن يمكن استخدام الدعوة. يُحتفظ بالسجل للتدقيق.')
                : L('The account can’t sign in or make changes until it is reactivated. Nothing is deleted.', 'لا يمكن للحساب تسجيل الدخول أو إجراء تغييرات حتى يُعاد تفعيله. لا يُحذف شيء.')}</p>
            <label>{L('Reason', 'السبب')}<textarea rows={3} value={dlg.reason} onChange={e => setDlg({ ...dlg, reason: e.target.value, err: '' })} maxLength={300} /></label>
            {dlg.err && <span className="field-err" role="alert">{dlg.err}</span>}
            <div className="dialog-actions">
              <Btn type="submit" variant="danger">{dlg.kind === 'doc-off' ? L('Deactivate doctor', 'إيقاف الطبيب') : dlg.kind === 'revoke' ? L('Revoke invitation', 'إلغاء الدعوة') : L('Suspend account', 'إيقاف الحساب')}</Btn>
              <Btn type="button" o onClick={close}>{L('Cancel', 'إلغاء')}</Btn>
            </div>
          </form>
        </Modal>
      )}
      {dlg?.kind === 'reactivate' && <Confirm title={L(`Reactivate ${dlg.target.name}?`, `إعادة تفعيل ${dlg.target.name}؟`)} text={L('The account can sign in again with its current role.', 'يمكن للحساب تسجيل الدخول مرة أخرى بدوره الحالي.')} yes={L('Reactivate', 'إعادة التفعيل')} onNo={close} onYes={() => done(s.setAccountStatus(dlg.target.id, 'Active'), L('Account reactivated.', 'تمت إعادة تفعيل الحساب.'))} />}
      {dlg?.kind === 'doc-on' && <Confirm title={L(`Reactivate ${dlg.target.name}?`, `إعادة تفعيل ${dlg.target.name}؟`)} text={L('Patients can find and book this doctor again, within the doctor’s weekly hours.', 'يمكن للمرضى العثور على الطبيب وحجزه مرة أخرى ضمن ساعاته الأسبوعية.')} yes={L('Reactivate', 'إعادة التفعيل')} onNo={close} onYes={() => done(s.setDoctorStatus(dlg.target.id, 'Active'), L('Doctor reactivated.', 'تمت إعادة تفعيل الطبيب.'))} />}
      {['addon-on', 'addon-off'].includes(dlg?.kind) && (() => {
        const on = dlg.kind === 'addon-on'
        const chk = checkAddOn(s, actor, dlg.target, on, mergeOrgs(providers, s), REVIEWER_ADD_ON)
        return (
          <Confirm
            title={on ? L(`Make ${dlg.target.name} a diagnostic reviewer?`, `تعيين ${dlg.target.name} مراجعًا تشخيصيًا؟`) : L(`Remove the reviewer add-on from ${dlg.target.name}?`, `إزالة إضافة المراجع من ${dlg.target.name}؟`)}
            text={on
              ? L('Reviewers approve and release results entered by other lab staff — never their own (four-eyes rule).', 'يعتمد المراجعون النتائج التي أدخلها زملاؤهم ويصدرونها — وليس نتائجهم (مبدأ العينين الأربع).')
              : (chk.ok && chk.reviewersLeft === 0 ? L('No other reviewer will be left: results can’t be released until someone else gets the add-on. ', 'لن يبقى مراجع آخر: لا يمكن إصدار النتائج حتى يحصل شخص آخر على الإضافة. ') : '') + L('They keep their lab staff role.', 'يحتفظ بدوره في المعمل.')}
            yes={on ? L('Make reviewer', 'تعيين مراجعًا') : L('Remove reviewer', 'إزالة المراجع')}
            destructive={!on}
            onNo={close}
            onYes={() => done(s.setReviewerAddOn(dlg.target.id, on), on ? L('Reviewer add-on assigned.', 'تم تعيين إضافة المراجع.') : L('Reviewer add-on removed.', 'تمت إزالة إضافة المراجع.'))}
          />
        )
      })()}
    </Page>
  )
}

/* Branches & services — stored as organisation edits in the shared demo state, so patient discovery,
   booking and the platform console read the same data. Nothing invalidates existing bookings. */
export function ProvBranches() {
  const { s, ar, L, org, lab } = useOrg()
  const [showAdd, setShowAdd] = useState(false)
  const [newBranch, setNewBranch] = useState({ name: '', address: '', phone: '' })
  const [addErr, setAddErr] = useState('')
  const [edit, setEdit] = useState(null)
  const [dlg, setDlg] = useState(null)
  const [msg, setMsg] = useState(null)

  const branches = org?.branches || []
  const services = org?.services || []
  const off = org?.servicesOff || []
  const keptFor = name => upcomingWhere(s, a => a.providerId === org?.id && a.kind === 'lab' && a.serviceName === name, TODAY).length

  return (
    <Page
      title={L('Branches', 'الفروع')}
      sub={L(`Branches and services of ${org?.name || 'your organisation'}.`, `فروع وخدمات ${org?.name || 'منشأتك'}.`)}
      actions={
        <Btn onClick={() => { setAddErr(''); setShowAdd(true) }}>
          <Plus size={18} aria-hidden="true" />
          <span>{L('Add branch', 'إضافة فرع')}</span>
        </Btn>
      }
    >
      <ScopeNote gap="DEC-08 · GAP-10" title={L('Branch changes are demo-only', 'تغييرات الفروع تجريبية فقط')}>
        {L('Whether provider admins may create branches is open decision DEC-08, and editing services has no V1 contract (GAP-10). Changes here stay in this browser’s demo data and reach patient search and booking.', 'هل يحق لمدير المنشأة إنشاء فروع؟ قرار مفتوح (DEC-08)، وتعديل الخدمات بلا عقد في V1 (GAP-10). تبقى التغييرات في بيانات العرض وتصل إلى بحث المرضى والحجز.')}
      </ScopeNote>
      {msg && <div data-testid="prov-msg"><Notice type={msg.type}>{msg.text}</Notice></div>}
      {branches.length === 0 ? (
        <div className="card"><EmptyState icon={<Building2 size={28} />} title={L('No branches yet', 'لا توجد فروع بعد')} action={<Btn onClick={() => setShowAdd(true)}>{L('Add branch', 'إضافة فرع')}</Btn>} /></div>
      ) : (
        <div className="grid">
          {branches.map(b => {
            const inactive = b.status === 'Inactive'
            return (
              <div key={b.id} className="card" data-testid="branch-card" style={{ display: 'flex', gap: 14, alignItems: 'flex-start', opacity: inactive ? 0.75 : 1 }}>
                <span className="logo-sm" aria-hidden="true"><Building2 size={20} /></span>
                <div style={{ display: 'grid', gap: 4, minWidth: 0, flex: 1 }}>
                  <b style={{ fontSize: 15 }}>{b.name}</b>
                  <span className="mu mono"><bdi>{b.id}</bdi></span>
                  {b.address && <span className="mu">{b.address}</span>}
                  {b.phone && <bdi className="mu mono">{b.phone}</bdi>}
                  <span><Badge data-testid="branch-status" status={inactive ? 'Inactive' : 'Active'}>{accountStatusLabel(inactive ? 'Inactive' : 'Active', ar)}</Badge></span>
                  <span style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 4 }}>
                    <Btn o size="s" onClick={() => setEdit({ id: b.id, name: b.name, address: b.address || '', phone: b.phone || '', err: '' })}>{L('Edit details', 'تعديل التفاصيل')}</Btn>
                    {inactive
                      ? <Btn o size="s" onClick={() => { const r = s.setBranchStatus(b.id, 'Active'); setMsg(r.ok ? { type: 'success', text: L('Branch reactivated.', 'تمت إعادة تفعيل الفرع.') } : { type: 'err', text: adminError(r, ar) }) }}>{L('Reactivate', 'إعادة التفعيل')}</Btn>
                      : <Btn o size="s" variant="danger" onClick={() => setDlg({ kind: 'branch-off', target: b })}>{L('Deactivate…', 'إيقاف…')}</Btn>}
                  </span>
                </div>
              </div>
            )
          })}
        </div>
      )}

      <div className="section-head"><h2>{lab ? L('Tests offered', 'التحاليل المتاحة') : L('Services', 'الخدمات')}</h2></div>
      <Table
        rows={services.map(name => ({ id: name, name }))}
        empty={L('No services listed.', 'لا توجد خدمات.')}
        cols={[
          { h: lab ? L('Test', 'التحليل') : L('Service', 'الخدمة'), render: r => <b>{r.name}</b> },
          { h: L('New bookings', 'الحجوزات الجديدة'), render: r => <Badge data-testid="service-status" status={off.includes(r.name) ? 'Not offered' : 'Offered'}>{off.includes(r.name) ? L('Not offered', 'غير متاح') : L('Offered', 'متاح')}</Badge> },
          ...(lab ? [{ h: L('Upcoming bookings', 'الحجوزات القادمة'), render: r => <span className="tn">{keptFor(r.name)}</span> }] : []),
          {
            h: '',
            render: r => off.includes(r.name)
              ? <Btn o size="s" onClick={() => { const res = s.setServiceOffered(r.name, true); setMsg(res.ok ? { type: 'success', text: L(`${r.name} is offered again.`, `${r.name} متاح مرة أخرى.`) } : { type: 'err', text: adminError(res, ar) }) }}>{L('Offer again', 'إتاحته مرة أخرى')}</Btn>
              : <Btn o size="s" onClick={() => setDlg({ kind: 'service-off', target: r.name })}>{L('Stop new bookings…', 'إيقاف الحجوزات الجديدة…')}</Btn>
          }
        ]}
      />

      {showAdd && (
        <Modal title={L('Add branch', 'إضافة فرع')} onClose={() => setShowAdd(false)} closeLabel={L('Close', 'إغلاق')}>
          <form
            noValidate
            onSubmit={e => {
              e.preventDefault()
              const r = s.addBranch(newBranch)
              if (!r.ok) { setAddErr(adminError(r, ar)); return }
              setNewBranch({ name: '', address: '', phone: '' })
              setAddErr('')
              setShowAdd(false)
              setMsg({ type: 'success', text: L('Branch added. Patients see it in search and lab booking.', 'تمت إضافة الفرع. يراه المرضى في البحث وحجز التحاليل.') })
            }}
            style={{ display: 'grid', gap: 12 }}
          >
            <label>
              {L('Branch name', 'اسم الفرع')}
              <input
                value={newBranch.name}
                onChange={e => { setNewBranch({ ...newBranch, name: e.target.value }); setAddErr('') }}
                placeholder={L('e.g. Sheikh Zayed', 'مثال: الشيخ زايد')}
                aria-invalid={!!addErr}
                maxLength={70}
              />
            </label>
            <label>
              {L('Address', 'العنوان')} <span className="helper">{L('optional', 'اختياري')}</span>
              <input value={newBranch.address} onChange={e => setNewBranch({ ...newBranch, address: e.target.value })} maxLength={130} />
            </label>
            <label>
              {L('Phone', 'الهاتف')} <span className="helper">{L('optional', 'اختياري')}</span>
              <input type="tel" dir="ltr" value={newBranch.phone} onChange={e => { setNewBranch({ ...newBranch, phone: e.target.value }); setAddErr('') }} />
            </label>
            {addErr && <span className="field-err" role="alert">{addErr}</span>}
            <div className="dialog-actions">
              <Btn type="submit">{L('Add branch', 'إضافة فرع')}</Btn>
              <Btn type="button" o onClick={() => setShowAdd(false)}>{L('Cancel', 'إلغاء')}</Btn>
            </div>
          </form>
        </Modal>
      )}
      {edit && (
        <Modal title={L('Edit branch details', 'تعديل تفاصيل الفرع')} onClose={() => setEdit(null)} closeLabel={L('Close', 'إغلاق')}>
          <form noValidate style={{ display: 'grid', gap: 12 }} onSubmit={e => {
            e.preventDefault()
            const r = s.updateBranch(edit.id, edit)
            if (!r.ok) { setEdit({ ...edit, err: adminError(r, ar) }); return }
            setEdit(null); setMsg({ type: 'success', text: L('Branch details saved.', 'تم حفظ تفاصيل الفرع.') })
          }}>
            <label>{L('Branch name', 'اسم الفرع')}<input value={edit.name} disabled /><span className="helper">{L('Names can’t be changed: bookings and doctors refer to them.', 'لا يمكن تغيير الاسم: الحجوزات والأطباء مرتبطون به.')}</span></label>
            <label>{L('Address', 'العنوان')}<input value={edit.address} onChange={e => setEdit({ ...edit, address: e.target.value, err: '' })} maxLength={130} /></label>
            <label>{L('Phone', 'الهاتف')}<input type="tel" dir="ltr" value={edit.phone} onChange={e => setEdit({ ...edit, phone: e.target.value, err: '' })} /></label>
            {edit.err && <span className="field-err" role="alert">{edit.err}</span>}
            <div className="dialog-actions"><Btn type="submit">{L('Save changes', 'حفظ التغييرات')}</Btn><Btn type="button" o onClick={() => setEdit(null)}>{L('Cancel', 'إلغاء')}</Btn></div>
          </form>
        </Modal>
      )}
      {dlg?.kind === 'branch-off' && (
        <Confirm
          title={L(`Deactivate ${dlg.target.name}?`, `إيقاف ${dlg.target.name}؟`)}
          text={L('Patients no longer see this branch in search or lab booking. A branch with upcoming bookings or assigned doctors can’t be deactivated.', 'لن يرى المرضى هذا الفرع في البحث أو حجز التحاليل. لا يمكن إيقاف فرع لديه حجوزات قادمة أو أطباء.')}
          yes={L('Deactivate branch', 'إيقاف الفرع')}
          destructive
          onNo={() => setDlg(null)}
          onYes={() => { const r = s.setBranchStatus(dlg.target.id, 'Inactive'); setDlg(null); setMsg(r.ok ? { type: 'success', text: L('Branch deactivated.', 'تم إيقاف الفرع.') } : { type: 'err', text: adminError(r, ar) }) }}
        />
      )}
      {dlg?.kind === 'service-off' && (
        <Confirm
          title={L(`Stop new bookings for ${dlg.target}?`, `إيقاف الحجوزات الجديدة لـ ${dlg.target}؟`)}
          text={L(`Patients can no longer book it. ${keptFor(dlg.target)} upcoming booking(s) stay as booked — nothing is cancelled.`, `لن يتمكن المرضى من حجزه. تبقى ${keptFor(dlg.target)} حجوزات قادمة كما هي — لا يُلغى شيء.`)}
          yes={L('Stop new bookings', 'إيقاف الحجوزات الجديدة')}
          onNo={() => setDlg(null)}
          onYes={() => { const r = s.setServiceOffered(dlg.target, false); setDlg(null); setMsg(r.ok ? { type: 'success', text: L(`${dlg.target} is no longer offered for new bookings.`, `${dlg.target} لم يعد متاحًا للحجوزات الجديدة.`) } : { type: 'err', text: adminError(r, ar) }) }}
        />
      )}
    </Page>
  )
}

/* Diagnostic reports — this organisation's documents as METADATA (doc 03 §3.8: no clinical read). */
export function ProvReports() {
  const { s, ar, L, actor } = useOrg()
  const rows = staffReports(s, actor).sort((a, b) => String(b.date).localeCompare(String(a.date)))

  return (
    <Page title={L('Diagnostic reports', 'التقارير التشخيصية')} sub={L('Documents issued by or addressed to your organisation — title, origin, date and status only. Result values and files stay with clinicians, the laboratory and the patient.', 'المستندات الصادرة من منشأتك أو الموجهة إليها — العنوان والمصدر والتاريخ والحالة فقط.')}>
      <Table
        rows={rows}
        empty={L('No reports yet.', 'لا توجد تقارير بعد.')}
        listRow={r => ({ title: r.name, sub: <>{byId(patients, r.patientId)?.name || L('Patient', 'مريض')} · <bdi>{fmtDate(r.date)}</bdi></>, lead: <FileText size={18} />, trailing: <Badge status={r.status}>{reportStatusLabel(r.status, ar)}</Badge>, to: `/provider/patients/${r.patientId}/reports/${r.id}` })}
        cols={[
          { h: L('Document', 'المستند'), render: r => <span style={{ display: 'grid' }}><Link className="pl" to={`/provider/patients/${r.patientId}/reports/${r.id}`}>{r.name}</Link><span className="mu">{reportCat(r.category, ar)}</span></span> },
          {
            h: L('Patient', 'المريض'),
            render: r => (
              <Link className="pl" to={'/provider/patients/' + r.patientId}>
                {byId(patients, r.patientId)?.name || L('Patient', 'مريض')}
              </Link>
            )
          },
          { h: L('Source', 'المصدر'), render: r => originText(r, ar) },
          { h: L('Date', 'التاريخ'), render: r => <span className="mono"><bdi>{fmtDate(r.date)}</bdi></span> },
          { h: L('Status', 'الحالة'), render: r => <Badge status={r.status}>{reportStatusLabel(r.status, ar)}</Badge> }
        ]}
      />
    </Page>
  )
}
