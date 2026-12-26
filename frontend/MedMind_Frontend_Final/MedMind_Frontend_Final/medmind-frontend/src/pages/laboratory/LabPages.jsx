import { useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { FlaskConical, FileText, ClipboardList, TestTube, ShieldCheck, Plus, Trash2, ChevronRight } from 'lucide-react'
import { useDemo } from '../../context/DemoContext'
import { providers, byId } from '../../data/mockProviders'
import { patients as seedPatients } from '../../data/mockPatients'
import { Page, Btn, Table, Badge, Notice, Crumbs, Modal, Tabs, ScopeNote } from '../../components/common/ui'
import ResultTable from '../../components/common/ResultTable'
import FilePreview, { ReviewSummary } from '../../components/common/FilePreview'
import { fmtDate, fmt12 } from '../../utils/format'
import { TODAY } from '../../utils/slots'
import { statusText } from '../../components/patient/ApptCards'
import {
  LAB_REPORT, DRAFT_STATUSES, SPECIMEN, SPECIMEN_TYPES, FLAG_CODES, RESULT_LIMITS, REASON_MIN, BOOKING_VIEWS,
  specimenStatus, labBookings, labDashboard, labReports, labUploads, activeReportFor, reportActions, emptyRow, validateResults, formErrors, UPLOAD_FLOW
} from '../../services/labWorkflow'
import { staffAccess, originOf, ORIGIN, ORIGIN_LABEL } from '../../services/recordAccess'
import { labPrepSummary } from '../../services/readiness'
import { StaffPrepSummary, ReadinessChip } from '../../components/preparation/PrepParts'

/* Laboratory workspace (Phase 2B Final, work package A).
   L-01 Lab home · L-04/L-05 lab bookings and specimen collection · L-06 result entry · L-07 report detail
   and lifecycle · L-08 review queue (web adaptation). Everything is scoped to the signed-in user's own lab
   and runs on the shared demo state; nothing is sent to a server. Appointment status, specimen status and
   report status are three different things and are always shown separately. */

const useLab = () => {
  const s = useDemo()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const actor = s.actor || {}
  const allPatients = s.patients || seedPatients
  // Minimal patient identity for lab work (L-03: name and record id — never national ID or phone).
  const patientName = x => byId(allPatients, x.patientId)?.name || x.patientName || x.patientId
  const org = byId(providers, actor.orgId)
  return { s, ar, L, actor, orgId: actor.orgId, org, patientName }
}

const ERR = {
  'role-not-allowed': ['Your role cannot do this.', 'لا يسمح دورك بهذا الإجراء.'],
  'other-provider': ['This belongs to another laboratory.', 'هذا يخص معملًا آخر.'],
  'not-a-lab-booking': ['This is not a lab booking.', 'هذا ليس حجز تحاليل.'],
  'not-arrived': ['The patient has not been checked in by the lab front desk yet.', 'لم يسجل مكتب استقبال المعمل حضور المريض بعد.'],
  'already-collected': ['The specimen has already been collected.', 'تم سحب العينة بالفعل.'],
  'barcode-required': ['Scan or type the specimen barcode.', 'امسح أو اكتب الباركود الخاص بالعينة.'],
  'barcode-format': ['Barcodes use 4–32 letters, digits or dashes.', 'يتكون الباركود من 4 إلى 32 حرفًا أو رقمًا أو شرطة.'],
  'barcode-in-use': ['This barcode is already used for another specimen.', 'هذا الباركود مستخدم لعينة أخرى.'],
  'type-required': ['Choose the specimen type.', 'اختر نوع العينة.'],
  'not-collected': ['Collect the specimen first.', 'اسحب العينة أولًا.'],
  'report-exists': ['A result already exists for this booking.', 'توجد نتيجة لهذا الحجز بالفعل.'],
  'invalid-results': ['Check the highlighted result rows.', 'راجع صفوف النتائج المحددة.'],
  'not-a-draft': ['Only a draft can be changed.', 'يمكن تعديل المسودة فقط.'],
  'reviewer-role-required': ['Only staff with the diagnostic reviewer role can review or release results.', 'يمكن فقط لأعضاء الفريق الحاصلين على دور المراجع التشخيصي مراجعة النتائج أو إصدارها.'],
  'self-review-not-allowed': ['You entered or submitted this result, so another reviewer must review and release it.', 'أنت من أدخل هذه النتيجة أو أرسلها، لذلك يجب أن يراجعها ويصدرها مراجع آخر.'],
  'not-under-review': ['This result is not waiting for review.', 'هذه النتيجة ليست بانتظار المراجعة.'],
  'review-first': ['Review the result before releasing it.', 'راجع النتيجة قبل إصدارها.'],
  'not-reviewed': ['Only a reviewed result can be released.', 'يمكن إصدار النتيجة بعد مراجعتها فقط.'],
  'reason-required': [`Write a reason of at least ${REASON_MIN} characters.`, `اكتب سببًا من ${REASON_MIN} أحرف على الأقل.`],
  'text-too-long': [`Keep it under ${RESULT_LIMITS.comment} characters.`, `اجعل النص أقل من ${RESULT_LIMITS.comment} حرف.`],
  'invalid-transition': ['That change is not allowed from the current status.', 'هذا التغيير غير مسموح من الحالة الحالية.']
}
const errText = (code, ar) => (ERR[code] ? ERR[code][ar ? 1 : 0] : ar ? 'تعذّر تنفيذ الإجراء.' : 'The action could not be completed.')

const REPORT_STEPS = [LAB_REPORT.DRAFT, LAB_REPORT.UNDER_REVIEW, LAB_REPORT.REVIEWED, LAB_REPORT.RELEASED]
const reportLabel = (st, ar) => (ar ? ({ Draft: 'مسودة', Processing: 'مسودة', 'Under Review': 'قيد المراجعة', Reviewed: 'تمت المراجعة · لم تصدر', Released: 'صادرة', 'Uploaded by Patient': 'رفعها المريض', 'Pending Review': 'قيد الاطلاع' })[st] || st : st === 'Reviewed' ? 'Reviewed · not released' : st === 'Processing' ? 'Draft' : st)
const specLabel = (st, ar) => (ar ? ({ 'Awaiting collection': 'بانتظار سحب العينة', Collected: 'تم سحب العينة', 'In progress': 'قيد التحليل', Resulted: 'صدرت النتيجة للمراجعة' })[st] || st : st)
const ReportBadge = ({ r, ar }) => <Badge className={r.status === 'Reviewed' ? 'navy' : ''} data-testid="report-status">{reportLabel(r.status, ar)}</Badge>

function Stepper({ status, ar }) {
  const at = REPORT_STEPS.indexOf(DRAFT_STATUSES.includes(status) ? LAB_REPORT.DRAFT : status)
  return (
    <ol className="row" style={{ listStyle: 'none', padding: 0, margin: 0, gap: 8, flexWrap: 'wrap' }} aria-label={ar ? 'مراحل التقرير' : 'Report lifecycle'} data-testid="report-stepper">
      {REPORT_STEPS.map((st, i) => (
        <li key={st} className={'tag' + (i === at ? ' dep' : '')} aria-current={i === at ? 'step' : undefined} style={{ opacity: i > at ? 0.6 : 1 }}>
          {i + 1}. {reportLabel(st, ar)}
        </li>
      ))}
    </ol>
  )
}

/* ------------------------------------------------------------------------------------------------
   L-01 · Lab home
   ------------------------------------------------------------------------------------------------ */
export function LabDash() {
  const { s, ar, L, actor, orgId, org, patientName } = useLab()
  const d = labDashboard(s, orgId, TODAY)
  const reps = labReports(s.reports, orgId)
  const latest = reps.filter(r => r.status === LAB_REPORT.RELEASED && r.results?.length).sort((x, y) => String(y.releasedAt || y.date).localeCompare(String(x.releasedAt || x.date)))[0]
  const arrived = labBookings(s.appointments, orgId, { view: 'arrived', today: TODAY })
  const collected = labBookings(s.appointments, orgId, { view: 'collected', today: TODAY }).filter(a => !activeReportFor(s.reports, a.id))
  const returned = reps.filter(r => DRAFT_STATUSES.includes(r.status) && r.returned)
  const drafts = reps.filter(r => DRAFT_STATUSES.includes(r.status) && !r.returned)
  const review = reps.filter(r => r.status === LAB_REPORT.UNDER_REVIEW)
  const reviewMine = review.filter(r => reportActions(r, actor).includes('approve'))
  const toRelease = reps.filter(r => reportActions(r, actor).includes('release'))
  const queueRows = [...review, ...reps.filter(r => r.status === LAB_REPORT.REVIEWED)]
  const dayText = new Date(TODAY + 'T00:00:00').toLocaleDateString(ar ? 'ar-EG-u-nu-latn' : 'en-GB', { weekday: 'short', day: 'numeric', month: 'short' })

  const tiles = [
    [L('Expected today', 'متوقع اليوم'), d.expectedToday, '/lab/bookings?view=today', 'tile-expected'],
    [L('Awaiting collection', 'بانتظار سحب العينة'), d.awaitingCollection, '/lab/bookings?view=arrived', 'tile-arrived'],
    [L('Tests in progress', 'تحاليل قيد التنفيذ'), d.inProgress, '/lab/bookings?view=collected', 'tile-progress'],
    [L('Awaiting review', 'بانتظار المراجعة'), d.awaitingReview, '/lab/queue?st=' + encodeURIComponent('Under Review'), 'tile-review'],
    [L('Reviewed · not released', 'تمت المراجعة · لم تصدر'), d.reviewedNotReleased, '/lab/queue?st=Reviewed', 'tile-reviewed'],
    [L('Released', 'صادرة'), d.released, '/lab/queue?st=Released', 'tile-released']
  ]
  // Plural-aware wording (Phase 4: one / many forms instead of "1 patients").
  const pl = (n, one, many, ar1, arMany) => (ar ? (n === 1 ? ar1 : arMany) : n === 1 ? one : many)
  const next = [
    arrived.length && { n: arrived.length, t: pl(arrived.length, 'patient checked in · collect the specimen', 'patients checked in · collect the specimens', 'مريض حضر · اسحب العينة', 'مرضى حضروا · اسحب العينات'), to: '/lab/bookings?view=arrived' },
    collected.length && { n: collected.length, t: pl(collected.length, 'specimen collected · enter the results', 'specimens collected · enter the results', 'عينة مسحوبة · أدخل النتائج', 'عينات مسحوبة · أدخل النتائج'), to: '/lab/bookings?view=collected' },
    returned.length && { n: returned.length, t: pl(returned.length, 'result returned for correction', 'results returned for correction', 'نتيجة أعيدت للتصحيح', 'نتائج أعيدت للتصحيح'), to: '/lab/queue?st=Draft' },
    drafts.length && { n: drafts.length, t: pl(drafts.length, 'result draft to finish and submit', 'result drafts to finish and submit', 'مسودة نتيجة لإكمالها وإرسالها', 'مسودات نتائج لإكمالها وإرسالها'), to: '/lab/queue?st=Draft' },
    actor.reviewer
      ? reviewMine.length && { n: reviewMine.length, t: pl(reviewMine.length, 'result waiting for your review', 'results waiting for your review', 'نتيجة بانتظار مراجعتك', 'نتائج بانتظار مراجعتك'), to: '/lab/queue?st=' + encodeURIComponent('Under Review') }
      : review.length && { n: review.length, t: pl(review.length, 'result waiting for a diagnostic reviewer', 'results waiting for a diagnostic reviewer', 'نتيجة بانتظار مراجع تشخيصي', 'نتائج بانتظار مراجع تشخيصي'), to: '/lab/queue?st=' + encodeURIComponent('Under Review') },
    toRelease.length && { n: toRelease.length, t: pl(toRelease.length, 'reviewed result you can release', 'reviewed results you can release', 'نتيجة تمت مراجعتها يمكنك إصدارها', 'نتائج تمت مراجعتها يمكنك إصدارها'), to: '/lab/queue?st=Reviewed' },
    d.uploadsToReview && { n: d.uploadsToReview, t: pl(d.uploadsToReview, 'patient upload addressed to this lab', 'patient uploads addressed to this lab', 'ملف رفعه مريض لهذا المعمل', 'ملفات رفعها مرضى لهذا المعمل'), to: '/lab/queue?src=patient' }
  ].filter(Boolean)

  return (
    <Page
      eyebrow={`${org?.name || ''} · ${dayText}`}
      title={ar ? 'المختبر' : 'Lab'}
      actions={<><Btn o to="/lab/bookings"><TestTube size={18} aria-hidden="true" /><span>{L('Lab bookings', 'حجوزات المعمل')}</span></Btn><Btn o to="/lab/queue"><FlaskConical size={18} aria-hidden="true" /><span>{ar ? 'قائمة التقارير' : 'Report queue'}</span></Btn></>}
    >
      <p className="mu" data-testid="lab-role">
        {actor.reviewer
          ? <><ShieldCheck size={16} aria-hidden="true" style={{ verticalAlign: '-3px' }} /> {L('Lab staff · diagnostic reviewer: you can review and release results you did not enter or submit.', 'فريق المعمل · مراجع تشخيصي: يمكنك مراجعة وإصدار النتائج التي لم تُدخلها أو ترسلها.')}</>
          : L('Lab staff: collect specimens, enter results and submit them for review. A diagnostic reviewer releases them.', 'فريق المعمل: سحب العينات وإدخال النتائج وإرسالها للمراجعة. يصدرها مراجع تشخيصي.')}
      </p>

      {/* Phase 4: one compact pipeline (specimens → results) replaces the six large tiles. Same figures, same links. */}
      <section className="focus-panel lab-pipe" aria-label={L('Specimens and results', 'العينات والنتائج')}>
        {[[L('Specimens', 'العينات'), tiles.slice(0, 3)], [L('Results', 'النتائج'), tiles.slice(3)]].map(([g, group]) => (
          <div key={g} className="lp-group" role="group" aria-label={g}>
            <p className="fp-label">{g}</p>
            <div className="lp-stats">
              {group.map(([l, n, to, tid]) => (
                <Link key={tid} to={to} className={'lp-stat' + (n && ['tile-arrived', 'tile-review'].includes(tid) ? ' is-due' : '')} data-testid={tid}><b className="tn">{n}</b><span>{l}</span></Link>
              ))}
            </div>
          </div>
        ))}
      </section>
      <p className="helper" data-testid="lab-desk-line">
        {ar
          ? `مكتب الاستقبال: ${d.pendingRequests} ${d.pendingRequests === 1 ? 'طلب حجز' : 'طلبات حجز'} بانتظار التأكيد · ${d.confirmed} ${d.confirmed === 1 ? 'حجز مؤكد قادم' : 'حجوزات مؤكدة قادمة'}. يؤكد مكتب استقبال المعمل الحجوزات وينقلها ويسجل الحضور، وليس فريق المعمل.`
          : `Front desk: ${d.pendingRequests} booking ${d.pendingRequests === 1 ? 'request' : 'requests'} waiting for confirmation · ${d.confirmed} confirmed upcoming. Bookings are confirmed, moved and checked in by the lab front desk, not by lab staff.`}
      </p>

      <div className="lab-grid">
        <section className="flat-section" aria-label={L('Next actions', 'الإجراءات التالية')}>
          <div className="section-head"><h2>{L('Next actions', 'الإجراءات التالية')}</h2></div>
          {next.length === 0 && <p className="mu">{L('Nothing is waiting for you right now.', 'لا شيء بانتظارك الآن.')}</p>}
          {next.map(item => (
            <Link key={item.t} to={item.to} className="list-row" data-testid="lab-next">
              <span className="lead" aria-hidden="true"><ClipboardList size={18} /></span>
              <span className="body"><b><bdi className="tn">{item.n}</bdi> {item.t}</b></span>
              <ChevronRight size={18} className="chev dir-icon" aria-hidden="true" />
            </Link>
          ))}
          <div className="section-head" style={{ marginTop: 12 }}><h2>{L('Arrived today', 'حضروا اليوم')}</h2><Link to="/lab/bookings">{L('All bookings', 'كل الحجوزات')}</Link></div>
          {arrived.length === 0 && <p className="mu">{L('No checked-in patient is waiting for collection.', 'لا يوجد مريض بانتظار سحب العينة.')}</p>}
          {arrived.slice(0, 5).map(a => (
            <Link key={a.id} to={'/lab/bookings?view=arrived&open=' + a.id} className="list-row">
              <span className="lead" aria-hidden="true"><TestTube size={18} /></span>
              <span className="body"><b><bdi className="tn">{a.time}</bdi> · {patientName(a)}</b><span>{a.serviceName} · {a.branch}</span></span>
              <Badge>{specLabel(specimenStatus(a), ar)}</Badge>
            </Link>
          ))}
        </section>

        {/* Phase 4: the review queue is the second priority; the full released result lives in the report. */}
        <section className="card raised lab-queue-card" aria-label={L('Review queue', 'قائمة المراجعة')} data-testid="lab-review-card">
          <div className="section-head"><h2>{L('Review queue', 'قائمة المراجعة')}</h2><Link to="/lab/queue">{L('Report queue', 'قائمة التقارير')}</Link></div>
          {queueRows.length === 0 && <p className="mu">{L('No result is waiting for review or release.', 'لا توجد نتيجة بانتظار المراجعة أو الإصدار.')}</p>}
          {queueRows.slice(0, 5).map(r => (
            <Link key={r.id} to={'/lab/review/' + r.id} className="list-row" data-testid="lab-review-row">
              <span className="lead" aria-hidden="true"><FileText size={18} /></span>
              <span className="body"><b>{r.name}</b><span>{patientName(r)} · <bdi className="mono">{r.encounter || r.id}</bdi></span></span>
              <ReportBadge r={r} ar={ar} />
            </Link>
          ))}
          {queueRows.length > 5 && <Link to="/lab/queue">{L(`View all ${queueRows.length}`, `عرض الكل (${queueRows.length})`)}</Link>}
          {latest && (
            <div className="lab-latest">
              <span className="helper">{L('Latest released', 'أحدث نتيجة صادرة')}</span>
              <Link to={`/lab/review/${latest.id}`} className="list-row">
                <span className="lead" aria-hidden="true"><ShieldCheck size={18} /></span>
                <span className="body"><b>{latest.name}</b><span>{patientName(latest)} · <bdi className="mono">{latest.encounter || latest.id}</bdi></span></span>
                <ReportBadge r={latest} ar={ar} />
              </Link>
              <details className="lab-latest-values" data-testid="lab-latest-values">
                <summary>{L('Show the issued values', 'عرض القيم الصادرة')}</summary>
                <ResultTable results={latest.results || []} empty={L('No result values yet.', 'لا توجد قيم بعد.')} />
              </details>
            </div>
          )}
        </section>
      </div>
    </Page>
  )
}

/* ------------------------------------------------------------------------------------------------
   L-04 / L-05 · Lab bookings and specimen collection (lab staff). Appointment changes stay with the desk.
   ------------------------------------------------------------------------------------------------ */
export function LabBookings() {
  const { s, ar, L, orgId, patientName } = useLab()
  const [params, setParams] = useSearchParams()
  const view = BOOKING_VIEWS.includes(params.get('view')) ? params.get('view') : 'today'
  const q = params.get('q') || ''
  const openId = params.get('open')
  const [collecting, setCollecting] = useState(null)
  const [msg, setMsg] = useState(null)
  const setP = patch => { const p = new URLSearchParams(params); Object.entries(patch).forEach(([k, v]) => (v ? p.set(k, v) : p.delete(k))); setParams(p, { replace: true }) }
  const rows = labBookings(s.appointments, orgId, { view, today: TODAY, q, patientName })
  const count = v => labBookings(s.appointments, orgId, { view: v, today: TODAY, patientName }).length
  const LBL = { today: L('Today', 'اليوم'), arrived: L('Arrived · collect', 'حضروا · سحب العينة'), collected: L('Collected · in progress', 'مسحوبة · قيد التحليل'), upcoming: L('Upcoming', 'القادمة'), pending: L('Requests', 'الطلبات'), all: L('All', 'الكل') }
  const open = openId && s.appointments.find(a => a.id === openId && a.providerId === orgId)

  const startProcessing = a => {
    const r = s.labStartProcessing(a.id)
    setMsg(r.ok ? { type: 'success', text: L(`Processing started for ${a.id}.`, `بدأ تحليل ${a.id}.`) } : { type: 'err', text: errText(r.error, ar) })
  }
  const actions = a => {
    const sp = specimenStatus(a)
    const rep = activeReportFor(s.reports, a.id)
    return (
      <div className="row-actions">
        {a.status === 'Checked In' && sp === SPECIMEN.AWAITING && <Btn size="s" onClick={() => setCollecting(a)}>{L('Collect specimen', 'سحب العينة')}</Btn>}
        {sp === SPECIMEN.COLLECTED && !rep && <Btn o size="s" onClick={() => startProcessing(a)}>{L('Start processing', 'بدء التحليل')}</Btn>}
        {[SPECIMEN.COLLECTED, SPECIMEN.IN_PROGRESS].includes(sp) && !rep && <Btn size="s" to={`/lab/bookings/${a.id}/results`}>{L('Enter results', 'إدخال النتائج')}</Btn>}
        {rep && <Btn o size="s" to={`/lab/review/${rep.id}`}>{L('Open result', 'فتح النتيجة')}</Btn>}
        {a.status === 'Confirmed' && <span className="helper">{L('Waiting for check-in at the front desk', 'بانتظار تسجيل الحضور في الاستقبال')}</span>}
        {a.status === 'Pending' && <span className="helper">{L('Request · the front desk confirms it', 'طلب · يؤكده مكتب الاستقبال')}</span>}
      </div>
    )
  }

  return (
    <Page title={L('Lab bookings', 'حجوزات المعمل')} sub={L('Bookings at your laboratory. The front desk confirms, moves and checks in bookings; you collect specimens and enter results.', 'الحجوزات في معملك. يؤكد مكتب الاستقبال الحجوزات وينقلها ويسجل الحضور؛ وأنت تسحب العينات وتدخل النتائج.')}>
      <Crumbs items={[{ to: '/lab', l: L('Lab', 'المختبر') }, { l: L('Lab bookings', 'حجوزات المعمل') }]} />
      {msg && <Notice type={msg.type}>{msg.text}</Notice>}
      <Tabs label={L('Booking views', 'عروض الحجوزات')} tabs={BOOKING_VIEWS.map(v => ({ id: v, label: LBL[v], count: count(v) }))} value={view} onChange={v => setP({ view: v, open: '' })} />
      <div className="card filters">
        <label>
          {L('Search', 'بحث')}
          <input value={q} onChange={e => setP({ q: e.target.value })} placeholder={L('Patient, reference, test or barcode', 'المريض أو المرجع أو التحليل أو الباركود')} />
        </label>
      </div>
      <Table
        rows={rows}
        caption={L('Lab bookings', 'حجوزات المعمل')}
        empty={L('No bookings in this view.', 'لا توجد حجوزات في هذا العرض.')}
        listRow={a => ({ title: `${a.time} · ${patientName(a)}`, sub: `${a.serviceName} · ${fmtDate(a.date)} · ${specLabel(specimenStatus(a), ar)}`, trailing: <Badge>{ar ? statusText(a.status, true) : a.status}</Badge>, onClick: () => setP({ open: a.id }) })}
        cols={[
          { h: L('When', 'الموعد'), render: a => <span style={{ display: 'grid' }}><bdi className="mono tn" style={{ whiteSpace: 'nowrap' }}>{fmtDate(a.date)} · {a.time}</bdi><span className="helper"><bdi className="mono">{a.id}</bdi></span></span> },
          { h: L('Patient', 'المريض'), render: a => <span style={{ display: 'grid' }}><b>{patientName(a)}</b><span className="helper"><bdi className="mono">{a.patientId}</bdi></span></span> },
          { h: L('Test · branch', 'التحليل · الفرع'), render: a => <span style={{ display: 'grid' }}>{a.serviceName}<span className="helper">{a.branch}</span></span> },
          { h: L('Appointment', 'الموعد'), render: a => {
            // Final phase: patient preparation status for information only — it never gates collection or results.
            const pv = (s.preparation || {})[a.id] && ['Confirmed', 'Checked In'].includes(a.status) ? labPrepSummary(s, a, s.actor, { today: TODAY }) : null
            return <span style={{ display: 'grid', gap: 4, justifyItems: 'start' }}><Badge data-testid="appt-status">{ar ? statusText(a.status, true) : a.status}</Badge>{pv && pv.hasPreparation && pv.required > 0 && <ReadinessChip r={{ ...pv, state: pv.done === pv.required ? 'ready' : pv.done ? 'partial' : 'required' }} ar={ar} testid="lab-readiness" />}</span>
          } },
          { h: L('Specimen', 'العينة'), render: a => <span style={{ display: 'grid', gap: 2 }}><Badge data-testid="specimen-status">{specLabel(specimenStatus(a), ar)}</Badge>{a.specimen?.barcode && <bdi className="mono helper">{a.specimen.barcode}</bdi>}</span> },
          { h: '', render: a => <span style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>{actions(a)}<Btn o size="s" onClick={() => setP({ open: a.id })}>{L('Details', 'التفاصيل')}</Btn></span> }
        ]}
      />
      <ScopeNote gap="GAP-07">{L('Referrals (L-02/L-03) and lab walk-ins (L-10) are not part of this demo. Bookings come from the patient app and the lab front desk.', 'الإحالات (L-02/L-03) وزوار المعمل بدون موعد (L-10) ليست جزءًا من هذا العرض. تأتي الحجوزات من تطبيق المريض ومكتب استقبال المعمل.')}</ScopeNote>

      {open && (
        <Modal title={`${L('Lab booking', 'حجز تحاليل')} ${open.id}`} onClose={() => setP({ open: '' })} closeLabel={L('Close', 'إغلاق')}>
          <div style={{ display: 'grid', gap: 12 }} data-testid="lab-booking-details">
            <dl className="kv" style={{ margin: 0 }}>
              <div><dt>{L('Patient', 'المريض')}</dt><dd className="text">{patientName(open)} · <bdi className="mono">{open.patientId}</bdi></dd></div>
              <div><dt>{L('Test', 'التحليل')}</dt><dd className="text">{open.serviceName}</dd></div>
              <div><dt>{L('Branch', 'الفرع')}</dt><dd className="text">{open.branch}</dd></div>
              <div><dt>{L('Time', 'الموعد')}</dt><dd><bdi>{fmtDate(open.date)} · {open.time} ({fmt12(open.time)})</bdi></dd></div>
              <div><dt>{L('Reference · encounter', 'المرجع · الزيارة')}</dt><dd><bdi className="mono">{open.id}{open.encounter ? ` · ${open.encounter}` : ''}</bdi></dd></div>
              <div><dt>{L('Doctor', 'الطبيب')}</dt><dd className="text">{L('None — lab bookings have no doctor', 'لا يوجد — حجوزات المعمل بلا طبيب')}</dd></div>
              <div><dt>{L('Appointment status', 'حالة الموعد')}</dt><dd className="text"><Badge>{ar ? statusText(open.status, true) : open.status}</Badge></dd></div>
              <div><dt>{L('Specimen status', 'حالة العينة')}</dt><dd className="text"><Badge>{specLabel(specimenStatus(open), ar)}</Badge>{open.specimen?.barcode ? <> · <bdi className="mono">{open.specimen.barcode}</bdi></> : null}</dd></div>
            </dl>
            {(s.preparation || {})[open.id] && (
              <>
                <StaffPrepSummary summary={labPrepSummary(s, open, s.actor, { today: TODAY })} ar={ar} testid="lab-prep" title={L('Patient preparation', 'تحضير المريض')} />
                <p className="helper">{L('For information only: it does not block collection or results. Follow your lab’s own preparation checks at collection.', 'للعلم فقط: لا يمنع سحب العينة أو النتائج. اتبع فحوص التحضير الخاصة بمعملك عند السحب.')}</p>
              </>
            )}
            {(open.specimen?.history || []).length > 0 && (
              <ol style={{ margin: 0, paddingInlineStart: 18, display: 'grid', gap: 4, fontSize: 13 }} data-testid="specimen-history">
                {open.specimen.history.map((h, i) => <li key={i}><b>{specLabel(h.status, ar)}</b> · <bdi className="mono tn">{String(h.at).slice(0, 16).replace('T', ' ')}</bdi> · {h.by}{h.note ? ` — ${h.note}` : ''}</li>)}
              </ol>
            )}
            <div className="dialog-actions">{actions(open)}</div>
          </div>
        </Modal>
      )}

      {collecting && (
        <CollectDialog
          a={collecting}
          onClose={() => setCollecting(null)}
          onDone={(a, code) => { setCollecting(null); setP({ open: '' }); setMsg({ type: 'success', text: L(`Specimen collected for ${a.id} · barcode ${code}. Next: enter the results.`, `تم سحب عينة ${a.id} · الباركود ${code}. التالي: إدخال النتائج.`) }) }}
        />
      )}
    </Page>
  )
}

function CollectDialog({ a, onClose, onDone }) {
  const { s, ar, L, patientName } = useLab()
  const [type, setType] = useState('')
  const [barcode, setBarcode] = useState('')
  const [err, setErr] = useState('')
  const submit = e => {
    e.preventDefault()
    const r = s.labCollect(a.id, { barcode, type })
    if (!r.ok) { setErr(errText(r.error, ar)); return }
    onDone(a, barcode.trim())
  }
  return (
    <Modal title={L('Collect specimen', 'سحب العينة')} onClose={onClose} closeLabel={L('Close', 'إغلاق')}>
      <form onSubmit={submit} noValidate style={{ display: 'grid', gap: 14 }} data-testid="collect-form">
        <p className="mu" style={{ margin: 0 }}>{patientName(a)} · <bdi className="mono">{a.patientId}</bdi> · {a.serviceName}</p>
        <label>
          {L('Specimen type', 'نوع العينة')}
          <select value={type} onChange={e => { setType(e.target.value); setErr('') }}>
            <option value="">{L('Choose a type', 'اختر النوع')}</option>
            {SPECIMEN_TYPES.map(t => <option key={t.id} value={t.id}>{ar ? t.ar : t.en}</option>)}
          </select>
        </label>
        <label>
          {L('Barcode', 'الباركود')}
          <input value={barcode} dir="ltr" onChange={e => { setBarcode(e.target.value); setErr('') }} placeholder="NDL-0010" aria-invalid={!!err} />
          <span className="helper">{L('Required to collect (L-05). Scanning is not simulated — type the label number.', 'مطلوب للسحب (L-05). المسح الضوئي غير متاح في العرض — اكتب رقم الملصق.')}</span>
        </label>
        <p className="helper" style={{ margin: 0 }}>{L('Collected at: now (recorded automatically).', 'وقت السحب: الآن (يُسجل تلقائيًا).')}</p>
        {err && <span className="field-err" role="alert">{err}</span>}
        <div className="dialog-actions">
          <Btn type="submit">{L('Record collection', 'تسجيل السحب')}</Btn>
          <Btn type="button" o onClick={onClose}>{L('Cancel', 'إلغاء')}</Btn>
        </div>
      </form>
    </Modal>
  )
}

/* ------------------------------------------------------------------------------------------------
   L-06 · Result entry — analyte rows as issued by the lab. Nothing is pre-filled or generated.
   ------------------------------------------------------------------------------------------------ */
function ResultEditor({ rows, setRows, errors, ar, L }) {
  const errFor = (i, f) => errors.find(e => e.row === i && e.field === f)
  const msg = code => ({
    required: L('Required', 'مطلوب'),
    'number-format': L('Use a number such as 4.2 or <0.5', 'استخدم رقمًا مثل 4.2 أو ‎<0.5'),
    'too-long': L('Too long', 'طويل جدًا'),
    'flag-not-in-code-list': L('Use a flag from the lab code list', 'استخدم رمزًا من قائمة المعمل')
  })[code] || code
  const set = (i, k) => e => setRows(rows.map((r, j) => (j === i ? { ...r, [k]: e.target.value } : r)))
  return (
    <div style={{ display: 'grid', gap: 10 }} data-testid="result-editor">
      {rows.map((r, i) => (
        <fieldset key={i} className="card" style={{ display: 'grid', gap: 8, gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 130px), 1fr))', alignItems: 'end', margin: 0 }}>
          <legend className="sr-only">{L(`Analyte ${i + 1}`, `المكوّن ${i + 1}`)}</legend>
          <label>{L('Analyte', 'المكوّن')}<input value={r.test} onChange={set(i, 'test')} aria-invalid={!!errFor(i, 'test')} maxLength={RESULT_LIMITS.test + 10} />{errFor(i, 'test') && <span className="field-err">{msg(errFor(i, 'test').code)}</span>}</label>
          <label>{L('Value', 'القيمة')}<input value={r.value} dir="ltr" onChange={set(i, 'value')} aria-invalid={!!errFor(i, 'value')} />{errFor(i, 'value') && <span className="field-err">{msg(errFor(i, 'value').code)}</span>}</label>
          <label>{L('Unit', 'الوحدة')}<input value={r.unit} dir="ltr" onChange={set(i, 'unit')} />{errFor(i, 'unit') && <span className="field-err">{msg(errFor(i, 'unit').code)}</span>}</label>
          <label>{L('Reference range (as issued)', 'المدى المرجعي (كما صدر)')}<input value={r.range} dir="ltr" onChange={set(i, 'range')} />{errFor(i, 'range') && <span className="field-err">{msg(errFor(i, 'range').code)}</span>}</label>
          <label>{L('Flag (lab code)', 'الرمز (قائمة المعمل)')}
            <select value={r.flag} onChange={set(i, 'flag')} aria-invalid={!!errFor(i, 'flag')}>
              {FLAG_CODES.map(f => <option key={f} value={f}>{f || L('None', 'بدون')}</option>)}
            </select>
          </label>
          <Btn type="button" o size="s" onClick={() => setRows(rows.length > 1 ? rows.filter((_, j) => j !== i) : [emptyRow()])} aria-label={L(`Remove analyte ${i + 1}`, `حذف المكوّن ${i + 1}`)}><Trash2 size={16} aria-hidden="true" /></Btn>
        </fieldset>
      ))}
      <div><Btn type="button" o size="s" onClick={() => setRows([...rows, emptyRow()])} disabled={rows.length >= RESULT_LIMITS.rows}><Plus size={16} aria-hidden="true" />{L('Add analyte', 'إضافة مكوّن')}</Btn></div>
      <p className="helper">{L('Enter values, units, ranges and flags exactly as issued by the analyser or report. MedMind does not interpret results. The analyte list per test needs the report schema (DEC-14).', 'أدخل القيم والوحدات والمديات والرموز كما صدرت تمامًا. لا يفسّر MedMind النتائج. قائمة المكوّنات لكل تحليل تحتاج مخطط التقرير (DEC-14).')}</p>
    </div>
  )
}

export function LabResultEntry() {
  const { id } = useParams()
  const { s, ar, L, orgId, patientName } = useLab()
  const nav = useNavigate()
  const a = s.appointments.find(x => x.id === id && x.providerId === orgId)
  const [rows, setRows] = useState([emptyRow(), emptyRow()])
  const [comment, setComment] = useState('')
  const [errors, setErrors] = useState([])
  const [err, setErr] = useState('')
  if (!a) return <Page title={L('Booking not available', 'الحجز غير متاح')}><Notice type="err">{L('This booking does not belong to your laboratory, or the link is wrong.', 'هذا الحجز لا يخص معملك، أو الرابط غير صحيح.')} <Link to="/lab/bookings">{L('Back to lab bookings', 'العودة إلى حجوزات المعمل')}</Link></Notice></Page>
  const existing = activeReportFor(s.reports, a.id)
  const save = e => {
    e.preventDefault()
    const v = validateResults(rows)
    setErrors(formErrors(rows, v.errors))
    const r = s.labSaveDraft({ apptId: a.id, results: rows, comment })
    if (!r.ok) { setErr(r.error === 'invalid-results' && v.errors.some(x => x.code === 'no-results') ? L('Enter at least one analyte with its value.', 'أدخل مكوّنًا واحدًا على الأقل مع قيمته.') : errText(r.error, ar)); return }
    nav(`/lab/review/${r.record.id}?saved=1`)
  }
  return (
    <Page title={L('Enter results', 'إدخال النتائج')} sub={`${a.serviceName} · ${patientName(a)} · ${a.id}`}>
      <Crumbs items={[{ to: '/lab/bookings', l: L('Lab bookings', 'حجوزات المعمل') }, { l: L('Enter results', 'إدخال النتائج') }]} />
      {existing ? (
        <Notice>{L('A result already exists for this booking.', 'توجد نتيجة لهذا الحجز بالفعل.')} <Link to={`/lab/review/${existing.id}`}>{L('Open it', 'افتحها')}</Link></Notice>
      ) : ![SPECIMEN.COLLECTED, SPECIMEN.IN_PROGRESS].includes(specimenStatus(a)) ? (
        <Notice type="warn">{L('Collect the specimen before entering results.', 'اسحب العينة قبل إدخال النتائج.')} <Link to="/lab/bookings?view=arrived">{L('Lab bookings', 'حجوزات المعمل')}</Link></Notice>
      ) : (
        <form onSubmit={save} noValidate style={{ display: 'grid', gap: 14 }} data-testid="result-form">
          <dl className="kv card" style={{ margin: 0 }}>
            <div><dt>{L('Patient', 'المريض')}</dt><dd className="text">{patientName(a)} · <bdi className="mono">{a.patientId}</bdi></dd></div>
            <div><dt>{L('Test', 'التحليل')}</dt><dd className="text">{a.serviceName}</dd></div>
            <div><dt>{L('Encounter · specimen', 'الزيارة · العينة')}</dt><dd><bdi className="mono">{a.encounter} · {a.specimen?.barcode}</bdi></dd></div>
          </dl>
          <ResultEditor rows={rows} setRows={setRows} errors={errors} ar={ar} L={L} />
          <label>{L('Comment for the reviewer (optional)', 'ملاحظة للمراجع (اختياري)')}<textarea rows={2} value={comment} onChange={e => setComment(e.target.value)} maxLength={RESULT_LIMITS.comment} /></label>
          {err && <span className="field-err" role="alert">{err}</span>}
          <div className="dialog-actions">
            <Btn type="submit">{L('Save draft', 'حفظ المسودة')}</Btn>
            <Btn type="button" o to="/lab/bookings">{L('Cancel', 'إلغاء')}</Btn>
          </div>
          <p className="helper">{L('A draft is visible to your lab only. Submit it for review next; the patient sees it only after a reviewer releases it.', 'المسودة مرئية لمعملك فقط. أرسلها للمراجعة بعد ذلك؛ ولا يراها المريض إلا بعد أن يصدرها مراجع.')}</p>
        </form>
      )}
    </Page>
  )
}

/* ------------------------------------------------------------------------------------------------
   L-08 · Report queue (own lab only: results and the patient uploads addressed to this lab)
   ------------------------------------------------------------------------------------------------ */
export function LabQueue() {
  const { s, ar, L, orgId, patientName } = useLab()
  const [params] = useSearchParams()
  const [f, setF] = useState({ st: params.get('st') || '', src: params.get('src') || '', q: '', from: '' })
  const set = k => e => setF({ ...f, [k]: e.target.value })
  const mine = [...labReports(s.reports, orgId), ...labUploads(s.reports, orgId)]
  const stMatch = r => !f.st || r.status === f.st || (f.st === 'Draft' && DRAFT_STATUSES.includes(r.status))
  const rows = mine
    .filter(r => stMatch(r) && (!f.src || (f.src === 'patient' ? r.source === 'patient' : r.source === 'provider')) && (!f.from || r.date >= f.from) &&
      (!f.q || [patientName(r), r.patientId, r.id, r.encounter, r.specimenBarcode].filter(Boolean).some(x => String(x).toLowerCase().includes(f.q.toLowerCase()))))
    .sort((x, y) => REPORT_STEPS.indexOf(x.status) - REPORT_STEPS.indexOf(y.status) || String(y.date).localeCompare(String(x.date)))
  const statuses = [...new Set(mine.map(r => (DRAFT_STATUSES.includes(r.status) ? 'Draft' : r.status)))]

  return (
    <Page title={ar ? 'قائمة التقارير' : 'Report queue'} sub={L('Results of your laboratory, and documents patients addressed to it. Nothing reaches the patient until a reviewer releases it; patient uploads are never released as verified results.', 'نتائج معملك والمستندات التي وجهها المرضى إليه. لا يصل شيء إلى المريض حتى يصدره مراجع؛ ولا تُصدر ملفات المرضى كنتائج موثقة.')}>
      <div className="card filter-bar">
        <label>{L('Patient or reference', 'المريض أو المرجع')}<input value={f.q} onChange={set('q')} placeholder={L('Name, ID, encounter or barcode', 'الاسم أو الرقم أو الزيارة أو الباركود')} /></label>
        <label>{L('Status', 'الحالة')}
          <select value={f.st} onChange={set('st')}>
            <option value="">{L('All statuses', 'كل الحالات')}</option>
            {statuses.map(x => <option key={x} value={x}>{reportLabel(x, ar)}</option>)}
          </select>
        </label>
        <label>{L('Source', 'المصدر')}
          <select value={f.src} onChange={set('src')}>
            <option value="">{L('All sources', 'كل المصادر')}</option>
            <option value="provider">{L('Lab results', 'نتائج المعمل')}</option>
            <option value="patient">{L('Patient uploads', 'ملفات المرضى')}</option>
          </select>
        </label>
        <label>{L('From', 'من')}<input type="date" value={f.from} onChange={set('from')} /></label>
      </div>
      <Table
        rows={rows}
        caption={L('Lab report queue', 'قائمة تقارير المعمل')}
        empty={L('No reports match your filters.', 'لا توجد تقارير تطابق الفلاتر.')}
        listRow={r => ({ title: `${r.name} · ${patientName(r)}`, sub: <><bdi className="mono">{r.encounter || r.id}</bdi> · {ORIGIN_LABEL[originOf(r)][ar ? 1 : 0]} · <bdi>{fmtDate(r.date)}</bdi></>, lead: <FileText size={18} />, trailing: <ReportBadge r={r} ar={ar} />, to: '/lab/review/' + r.id })}
        cols={[
          { h: L('Patient', 'المريض'), render: r => <span style={{ display: 'grid' }}><b>{patientName(r)}</b><span className="helper"><bdi className="mono">{r.patientId}</bdi></span></span> },
          { h: L('Report', 'التقرير'), render: r => <span style={{ display: 'grid' }}>{r.name}<span className="helper"><bdi className="mono">{r.id}{r.encounter ? ` · ${r.encounter}` : ''}</bdi></span></span> },
          { h: L('Source', 'المصدر'), render: r => ORIGIN_LABEL[originOf(r)][ar ? 1 : 0] },
          { h: L('Entered by', 'أدخلها'), render: r => r.lab?.authorName || (r.source === 'patient' ? L('Patient', 'المريض') : '—') },
          { h: L('Date', 'التاريخ'), render: r => <bdi className="nowrap">{fmtDate(r.date)}</bdi> },
          { h: L('Status', 'الحالة'), render: r => <ReportBadge r={r} ar={ar} /> },
          { h: '', render: r => <Btn o to={'/lab/review/' + r.id}>{ar ? 'مراجعة' : 'Review'}</Btn> }
        ]}
      />
      <p className="helper">{L('New results start from a lab booking once the specimen is collected (Lab bookings → Enter results).', 'تبدأ النتائج الجديدة من حجز المعمل بعد سحب العينة (حجوزات المعمل ← إدخال النتائج).')}</p>
    </Page>
  )
}

/* ------------------------------------------------------------------------------------------------
   L-07 · Report detail & lifecycle
   ------------------------------------------------------------------------------------------------ */
export function LabReview() {
  const { id } = useParams()
  // Keyed by id so the editable rows are re-read when another report is opened.
  return <LabReviewInner key={id} id={id} />
}

function LabReviewInner({ id }) {
  const [params] = useSearchParams()
  const { s, ar, L, actor, patientName } = useLab()
  const r = s.reports.find(x => x.id === id)
  const access = r ? staffAccess(s, actor, r) : null
  const [rows, setRows] = useState(() => (r?.results?.length ? r.results.map(x => ({ ...emptyRow(), ...x })) : [emptyRow()]))
  const [comment, setComment] = useState(r?.notes || '')
  const [errors, setErrors] = useState([])
  const [dlg, setDlg] = useState(null)
  const [reason, setReason] = useState('')
  const [note, setNote] = useState('')
  const [msg, setMsg] = useState(params.get('saved') ? { type: 'success', text: L('Draft saved. Check the values, then submit for review.', 'تم حفظ المسودة. راجع القيم ثم أرسلها للمراجعة.') } : null)

  if (!r || access !== 'content') {
    return (
      <Page title={L('Report not available', 'التقرير غير متاح')}>
        <Notice type="err">{L('This report does not belong to your laboratory, or the link is wrong.', 'هذا التقرير لا يخص معملك، أو الرابط غير صحيح.')} <Link to="/lab/queue">{L('Back to the report queue', 'العودة إلى قائمة التقارير')}</Link></Notice>
      </Page>
    )
  }

  const upload = originOf(r) === ORIGIN.UPLOAD
  const acts = reportActions(r, actor)
  const appt = r.appointmentId ? s.appointments.find(a => a.id === r.appointmentId) : null
  const own = !!actor.staffId && (r.lab?.authorId === actor.staffId || r.lab?.submittedById === actor.staffId)
  const done = (res, okText) => { setDlg(null); setReason(''); setMsg(res.ok ? { type: 'success', text: okText } : { type: 'err', text: errText(res.error, ar) }) }
  const saveDraft = () => {
    const v = validateResults(rows)
    setErrors(formErrors(rows, v.errors))
    const res = s.labSaveDraft({ reportId: r.id, results: rows, comment })
    done(res, L('Draft saved.', 'تم حفظ المسودة.'))
  }

  return (
    <Page
      title={(upload ? L('Patient upload: ', 'ملف المريض: ') : L('Result: ', 'النتيجة: ')) + r.name}
      sub={`${patientName(r)} · ${byId(providers, r.providerId)?.name || ''} · ${fmtDate(r.date)}`}
    >
      <Crumbs items={[{ to: '/lab/queue', l: ar ? 'قائمة التقارير' : 'Report Queue' }, { l: r.name }]} />
      {msg && <Notice type={msg.type}>{msg.text}</Notice>}

      <div className="row" style={{ gap: 8, flexWrap: 'wrap' }}>
        <ReportBadge r={r} ar={ar} />
        <span className="badge navy">{ORIGIN_LABEL[originOf(r)][ar ? 1 : 0]}</span>
      </div>

      {upload ? (
        <>
          <Notice type="warn">{L('Patient-uploaded document. Marking it inspected records that lab staff looked at it. It does not verify it, it is not a lab result, and it is never released as one.', 'مستند رفعه المريض. تسجيل الاطلاع يعني أن فريق المعمل نظر فيه فقط. لا يوثّقه، وليس نتيجة معملية، ولا يُصدر كنتيجة أبدًا.')}</Notice>
          <FilePreview report={r} />
          <ReviewSummary r={r} />
          {UPLOAD_FLOW[r.status] && (
            <div className="card" style={{ display: 'grid', gap: 10 }}>
              <label>{L('Note (optional)', 'ملاحظة (اختياري)')}<textarea rows={2} value={note} onChange={e => setNote(e.target.value)} maxLength={RESULT_LIMITS.comment} /></label>
              <div className="row">
                <Btn onClick={() => done(s.labUploadReview(r.id, UPLOAD_FLOW[r.status], note), r.status === 'Uploaded by Patient' ? L('Review started.', 'بدأ الاطلاع.') : L('Marked as inspected (not verified).', 'تم تسجيل الاطلاع (غير موثق).'))}>
                  {r.status === 'Uploaded by Patient' ? (ar ? 'بدء الاطلاع' : 'Start Review') : (ar ? 'تسجيل الاطلاع' : 'Mark as Reviewed')}
                </Btn>
              </div>
            </div>
          )}
        </>
      ) : (
        <>
          <Stepper status={r.status} ar={ar} />
          <dl className="kv card" style={{ margin: 0 }} data-testid="report-links">
            <div><dt>{L('Patient', 'المريض')}</dt><dd className="text">{patientName(r)} · <bdi className="mono">{r.patientId}</bdi></dd></div>
            <div><dt>{L('Test', 'التحليل')}</dt><dd className="text">{r.name}</dd></div>
            <div><dt>{L('Booking · encounter', 'الحجز · الزيارة')}</dt><dd><bdi className="mono">{r.appointmentId || '—'} · {r.encounter || '—'}</bdi></dd></div>
            <div><dt>{L('Specimen', 'العينة')}</dt><dd className="text"><bdi className="mono">{r.specimenBarcode || '—'}</bdi>{appt ? ` · ${specLabel(specimenStatus(appt), ar)}` : ''}</dd></div>
            <div><dt>{L('Appointment status', 'حالة الموعد')}</dt><dd className="text">{appt ? (ar ? statusText(appt.status, true) : appt.status) : '—'}</dd></div>
            <div><dt>{L('Entered by', 'أدخلها')}</dt><dd className="text">{r.lab?.authorName || '—'}</dd></div>
            {r.lab?.reviewedByName && <div><dt>{L('Reviewed by', 'راجعها')}</dt><dd className="text">{r.lab.reviewedByName}</dd></div>}
            {r.lab?.releasedByName && <div><dt>{L('Released by', 'أصدرها')}</dt><dd className="text">{r.lab.releasedByName}</dd></div>}
          </dl>

          {r.returned && DRAFT_STATUSES.includes(r.status) && <Notice type="warn" title={L('Returned for correction', 'أعيدت للتصحيح')}>{r.returned.reason} — {r.returned.by}</Notice>}
          {r.status === LAB_REPORT.UNDER_REVIEW && (own
            ? <div data-testid="self-review"><Notice type="warn">{errText('self-review-not-allowed', ar)}</Notice></div>
            : !actor.reviewer && <Notice>{L('Waiting for a diagnostic reviewer. The patient cannot see this result.', 'بانتظار مراجع تشخيصي. لا يستطيع المريض رؤية هذه النتيجة.')}</Notice>)}
          {r.status === LAB_REPORT.REVIEWED && <Notice type="warn" title={L('Reviewed — not released', 'تمت المراجعة — لم تصدر')}>{L('The patient cannot see this result until a reviewer releases it.', 'لا يستطيع المريض رؤية هذه النتيجة حتى يصدرها مراجع.')}{own ? ' ' + errText('self-review-not-allowed', ar) : ''}</Notice>}
          {r.status === LAB_REPORT.RELEASED && <Notice type="success">{L('Released: visible in the patient’s Reports and medical record. The patient would be notified here (notifications are not simulated).', 'صادرة: مرئية في تقارير المريض وملفه الطبي. سيُبلَّغ المريض عند هذه الخطوة (الإشعارات غير مفعلة في العرض).')}</Notice>}

          {acts.includes('edit') ? (
            <div style={{ display: 'grid', gap: 12 }}>
              <ResultEditor rows={rows} setRows={setRows} errors={errors} ar={ar} L={L} />
              <label>{L('Comment for the reviewer (optional)', 'ملاحظة للمراجع (اختياري)')}<textarea rows={2} value={comment} onChange={e => setComment(e.target.value)} maxLength={RESULT_LIMITS.comment} /></label>
            </div>
          ) : (
            <>
              <ResultTable results={r.results || []} empty={L('No result values yet.', 'لا توجد قيم بعد.')} />
              {r.notes && <p className="mu">{L('Lab comment', 'ملاحظة المعمل')}: {r.notes}</p>}
            </>
          )}

          <div className="row" style={{ gap: 8, flexWrap: 'wrap' }}>
            {acts.includes('edit') && <Btn o onClick={saveDraft}>{L('Save draft', 'حفظ المسودة')}</Btn>}
            {acts.includes('submit') && <Btn onClick={() => { const v = validateResults(rows); setErrors(formErrors(rows, v.errors)); if (!v.ok) { setMsg({ type: 'err', text: errText('invalid-results', ar) }); return } const sv = s.labSaveDraft({ reportId: r.id, results: rows, comment }); if (!sv.ok) { done(sv); return } setDlg('submit') }}>{L('Submit for review', 'إرسال للمراجعة')}</Btn>}
            {acts.includes('approve') && <Btn onClick={() => setDlg('approve')}>{L('Approve review', 'اعتماد المراجعة')}</Btn>}
            {acts.includes('reject') && <Btn o variant="danger" onClick={() => setDlg('reject')}>{L('Return for correction…', 'إعادة للتصحيح…')}</Btn>}
            {acts.includes('release') && <Btn onClick={() => setDlg('release')}>{L('Release to patient…', 'إصدار للمريض…')}</Btn>}
            <Btn o to="/lab/queue">{ar ? 'العودة إلى القائمة' : 'Back to Queue'}</Btn>
          </div>
        </>
      )}

      <div>
        <b style={{ fontSize: 13 }}>{L('History', 'السجل')}</b>
        {(r.history || []).length ? (
          <ol style={{ margin: '6px 0 0', paddingInlineStart: 18, display: 'grid', gap: 4, fontSize: 13 }} data-testid="report-history">
            {r.history.map((h, i) => <li key={i}><b>{reportLabel(h.status, ar)}</b> · <bdi className="mono tn">{String(h.at).slice(0, 16).replace('T', ' ')}</bdi> · {h.by}{h.note ? ` — ${h.note}` : ''}</li>)}
          </ol>
        ) : <p className="mu">{L('No recorded changes.', 'لا توجد تغييرات مسجلة.')}</p>}
      </div>

      {dlg === 'submit' && (
        <Modal title={L('Submit for review?', 'إرسال للمراجعة؟')} onClose={() => setDlg(null)} closeLabel={L('Close', 'إغلاق')}>
          <p className="mu">{L('The values are locked while a diagnostic reviewer checks them. A different reviewer must review and release this result.', 'تُقفل القيم أثناء مراجعتها من مراجع تشخيصي. يجب أن يراجع هذه النتيجة ويصدرها مراجع آخر.')}</p>
          <div className="dialog-actions"><Btn onClick={() => done(s.labSubmit(r.id), L('Submitted for review.', 'تم الإرسال للمراجعة.'))}>{L('Submit for review', 'إرسال للمراجعة')}</Btn><Btn o onClick={() => setDlg(null)}>{L('Cancel', 'إلغاء')}</Btn></div>
        </Modal>
      )}
      {dlg === 'approve' && (
        <Modal title={L('Approve this review?', 'اعتماد هذه المراجعة؟')} onClose={() => setDlg(null)} closeLabel={L('Close', 'إغلاق')}>
          <p className="mu">{L('Approving records your review. It does not release the result: the patient still cannot see it until it is released.', 'الاعتماد يسجل مراجعتك فقط ولا يصدر النتيجة: لن يراها المريض حتى تُصدر.')}</p>
          <div className="dialog-actions"><Btn onClick={() => done(s.labReview(r.id, 'approve'), L('Reviewed. Not released yet.', 'تمت المراجعة. لم تصدر بعد.'))}>{L('Approve review', 'اعتماد المراجعة')}</Btn><Btn o onClick={() => setDlg(null)}>{L('Cancel', 'إلغاء')}</Btn></div>
        </Modal>
      )}
      {dlg === 'reject' && (
        <Modal title={L('Return for correction', 'إعادة للتصحيح')} onClose={() => setDlg(null)} closeLabel={L('Close', 'إغلاق')}>
          <form noValidate style={{ display: 'grid', gap: 12 }} onSubmit={e => { e.preventDefault(); const res = s.labReview(r.id, 'reject', reason); if (!res.ok && ['reason-required', 'text-too-long'].includes(res.error)) { setMsg(null); setDlg('reject'); setErrors([{ row: -2, field: 'reason', code: res.error }]); return } done(res, L('Returned to the lab for correction.', 'أعيدت إلى المعمل للتصحيح.')) }}>
            <label>{L('Reason', 'السبب')}<textarea rows={3} value={reason} onChange={e => setReason(e.target.value)} maxLength={RESULT_LIMITS.comment} />
              {errors.some(x => x.field === 'reason') && <span className="field-err" role="alert">{errText(errors.find(x => x.field === 'reason').code, ar)}</span>}
            </label>
            <div className="dialog-actions"><Btn type="submit" variant="danger">{L('Return for correction', 'إعادة للتصحيح')}</Btn><Btn type="button" o onClick={() => setDlg(null)}>{L('Cancel', 'إلغاء')}</Btn></div>
          </form>
        </Modal>
      )}
      {dlg === 'release' && (
        <Modal title={L('Release to the patient?', 'إصدار النتيجة للمريض؟')} onClose={() => setDlg(null)} closeLabel={L('Close', 'إغلاق')}>
          <p className="mu">{L(`${patientName(r)} will see this result in their records. Values, units, ranges and flags are shown exactly as entered.`, `سيرى ${patientName(r)} هذه النتيجة في سجلاته. تُعرض القيم والوحدات والمديات والرموز كما أُدخلت تمامًا.`)}</p>
          <div className="dialog-actions"><Btn onClick={() => done(s.labRelease(r.id), L('Released to the patient.', 'صدرت للمريض.'))}>{L('Release to patient', 'إصدار للمريض')}</Btn><Btn o onClick={() => setDlg(null)}>{L('Cancel', 'إلغاء')}</Btn></div>
        </Modal>
      )}
    </Page>
  )
}
