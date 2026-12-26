import { useState } from 'react'
import { Link, useParams, useNavigate, useSearchParams } from 'react-router-dom'
import { Sparkles, Video, Users, ClipboardList, Search, PenLine } from 'lucide-react'
import { useDemo } from '../../context/DemoContext'
import useCurrentUser from '../../hooks/useCurrentUser'
import { byId, providers, doctors } from '../../data/mockProviders'
import { patients as seedPatients } from '../../data/mockPatients'
import { Page, Kpi, Btn, Table, Notice, Crumbs, Badge, Modal } from '../../components/common/ui'
import { dayPartOf, dayPartLabel } from '../../utils/dayPart'
import { DayTimeline, TimeList } from '../../components/common/DayParts'
import PatientProfile from '../../components/patient/PatientProfile'
import { statusText } from '../../components/patient/ApptCards'
import { fmtDate } from '../../utils/format'
import { tone } from '../../utils/status'
import { noteReleased } from '../../services/recordAccess'
import { TODAY } from '../../utils/slots'
import { doctorDay, doctorVisitsWith, chartContext, noteEncounters, noteEncounterOk, VISIT_STATUSES } from '../../services/appointmentLifecycle'
import { visitLabel, specialtyLabel, reportStatusLabel } from '../../utils/labels'
import { doctorPrepView } from '../../services/readiness'
import { DoctorPrepCard } from '../../components/preparation/PrepParts'
import { readinessCopy } from '../../components/preparation/prepCopy'

const ACTIVE = ['Confirmed', 'Checked In']

const longDay = (iso, ar) => new Date(iso + 'T00:00:00').toLocaleDateString(ar ? 'ar-EG-u-nu-latn' : 'en-GB', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })

// Chart link for a visit: carries the appointment so the chart opens in that encounter's context.
// Unregistered walk-ins (no MedMind profile, GAP-14) have no chart to open.
const chartTo = a => (a.unregistered ? null : `/doctor/patients/${a.patientId}?appt=${a.id}`)

/* D-01 "Today" — D-01-tablet (≥ 768) and D-01-R1 (phone). The day list needs the worklist contract
   (GAP-07 / GAP-08); in this demo it is built from the doctor's own appointments in the shared demo state
   (Phase 2B.2): checked-in patients first, then confirmed visits; pending requests are listed apart and are
   never treated as visits; cancelled bookings leave the worklist. */
export function DocDash() {
  const s = useDemo()
  const go = useNavigate()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const { staffId, orgId } = useCurrentUser()
  const doctor = byId(doctors, staffId)
  const facility = byId(providers, doctor?.providerId)
  const allPatients = s.patients || seedPatients
  const pName = a => byId(allPatients, a.patientId)?.name || a.patientName || a.patientId
  const mine = s.appointments.filter(a => a.doctorId === staffId && (!orgId || a.providerId === orgId))
  const pendingAIReps = s.reports.filter(r => r.doctorId === staffId && r.source === 'ai_engine' && r.status !== 'Approved')
  // The day shown: today when the doctor has visits today, otherwise the next day that has visits.
  const days = [...new Set(mine.filter(a => a.date >= TODAY && VISIT_STATUSES.includes(a.status)).map(a => a.date))].sort()
  const day = days.includes(TODAY) || !days.length ? TODAY : days[0]
  const isToday = day === TODAY
  const w = doctorDay(s.appointments, { staffId, orgId, day })
  const current = w.checkedIn[0] || w.confirmed[0]
  const st = a => (ar ? statusText(a.status, ar) : a.status)
  // Worklist order: who is waiting, then who is expected, then the rest of the day.
  const worklist = [...w.checkedIn, ...w.confirmed, ...w.completed, ...w.noShow]
  const upcoming = mine.filter(a => a.date > day && ACTIVE.includes(a.status)).sort((x, y) => (x.date + x.time).localeCompare(y.date + y.time)).slice(0, 5)
  const pendingAll = mine.filter(a => a.status === 'Pending' && a.date >= TODAY).sort((x, y) => (x.date + x.time).localeCompare(y.date + y.time))
  const tiles = [
    [L('Checked in · waiting', 'تم الحضور · ينتظر'), w.checkedIn.length],
    [L('Confirmed · expected', 'مؤكد · متوقع'), w.confirmed.length],
    [L('Completed', 'المكتمل'), w.completed.length],
    [L('Requests not confirmed', 'طلبات غير مؤكدة'), w.pending.length]
  ]
  const nextAction = a => {
    if (a.status === 'Checked In') return L('Open chart and write the note', 'افتح الملف واكتب الملاحظة')
    if (a.status === 'Confirmed') return a.visit === 'Online' ? L('Join the video room at the time', 'ادخل غرفة الفيديو في الموعد') : L('Waiting for check-in at the desk', 'بانتظار تسجيل الحضور في الاستقبال')
    if (a.status === 'Completed') return L('Visit completed', 'اكتملت الزيارة')
    return ''
  }

  return (
    <Page
      eyebrow={longDay(day, ar)}
      title={isToday ? L('Today', 'اليوم') : L('Next clinic day', 'يوم العيادة التالي')}
      sub={isToday ? null : L('No visits booked today — showing your next clinic day.', 'لا توجد زيارات اليوم — يظهر يوم العيادة التالي.')}
      actions={<Btn o to="/doctor/patients"><Users size={18} aria-hidden="true" /><span>{L('Find a patient', 'ابحث عن مريض')}</span></Btn>}
    >
      <div className="today-grid">
        <section className="focus-panel dp-panel" aria-label={L('Next patient', 'المريض التالي')} data-testid="doc-focus" data-daypart={(current && dayPartOf(current.time)) || 'none'}>
          {/* The panel takes the light of the visit's hour, as on the patient's next-visit card (Phase 3B). */}
          <div className="dp-layers head" aria-hidden="true">{['none', 'morning', 'afternoon', 'evening'].map(l => <i key={l} data-l={l} className={l === ((current && dayPartOf(current.time)) || 'none') ? 'on' : ''} />)}</div>
          {current ? (
            <>
              <p className="fp-label">{current.status === 'Checked In' ? L('Checked in · waiting', 'تم الحضور · ينتظر') : L('Next patient', 'المريض التالي')} · <bdi className="tn">{current.time}</bdi> · {dayPartLabel(dayPartOf(current.time), ar)}</p>
              <h2 className="fp-name">{pName(current)}</h2>
              <p className="fp-meta tn" dir="ltr"><bdi>{current.patientId} · {current.encounter || current.id} · {visitLabel(current.visit, ar)} · {current.branch || facility?.name}</bdi></p>
              <DayTimeline items={worklist} currentId={current.id} label={ar ? `الخط الزمني لليوم: ${worklist.length} زيارات` : `Day timeline: ${worklist.length} visits`} />
              <div className="row fp-actions">
                {chartTo(current)
                  ? <Btn variant="onfocus" size="s" to={chartTo(current)}><ClipboardList size={16} aria-hidden="true" />{ar ? 'فتح الملف' : 'Open chart'}</Btn>
                  : <span className="fp-meta">{L('Walk-in without a MedMind profile — no chart yet (GAP-14).', 'زائر بدون ملف في MedMind — لا يوجد ملف بعد (GAP-14).')}</span>}
                {current.visit === 'Online' && <Btn variant="onfocus2" size="s" to={`/doctor/teleconsult/room/${current.id}`}><Video size={16} aria-hidden="true" />{L('Video room', 'غرفة الفيديو')}</Btn>}
              </div>
            </>
          ) : (
            <>
              <p className="fp-label">{L('Next patient', 'المريض التالي')}</p>
              <h2 className="fp-name">{L('No upcoming visits', 'لا توجد زيارات قادمة')}</h2>
              <p className="fp-meta">{L('Confirmed visits appear here. Requests still waiting for the front desk are listed below.', 'تظهر الزيارات المؤكدة هنا. الطلبات التي تنتظر الاستقبال مدرجة بالأسفل.')}</p>
            </>
          )}
        </section>
        <div className="kpi-grid two only-wide" data-testid="doc-kpis">
          {tiles.map(([l, n]) => <Kpi key={l} n={n} l={l} />)}
        </div>
      </div>

      <div className="only-wide">
        <Table
          caption={L('Worklist', 'قائمة العمل')}
          empty={L('No confirmed visits on this day.', 'لا توجد زيارات مؤكدة في هذا اليوم.')}
          rows={worklist}
          selectedId={current?.id}
          onRowClick={a => chartTo(a) && go(chartTo(a))}
          cols={[
            { h: L('Time', 'الوقت'), render: a => <bdi className="mono tn">{a.time}</bdi> },
            { h: L('Patient', 'المريض'), render: a => chartTo(a) ? <Link className="pl plain" to={chartTo(a)} onClick={e => e.stopPropagation()}>{pName(a)}</Link> : <span>{pName(a)} <span className="tag">{L('Walk-in · no profile', 'زائر · بدون ملف')}</span></span> },
            { h: L('Patient ID', 'رقم المريض'), render: a => <bdi className="mono">{a.patientId}</bdi> },
            { h: L('Visit', 'الزيارة'), render: a => <span style={{ display: 'grid' }}>{visitLabel(a.visit, ar)} · {specialtyLabel(a.specialty, ar)}<span className="helper"><bdi className="mono">{a.encounter || a.id}</bdi></span></span> },
            { h: L('Status', 'الحالة'), render: a => {
              const pv = (s.preparation || {})[a.id] ? doctorPrepView(s, a, s.actor, { today: TODAY }) : null
              return <span style={{ display: 'grid', gap: 2, justifyItems: 'start' }}><Badge tone={tone(a.status)}>{st(a)}</Badge><span className="helper">{nextAction(a)}</span>{pv && pv.hasPreparation && pv.required > 0 && <span className="helper" data-testid="doc-wl-prep">{L('Pre-visit steps', 'خطوات ما قبل الزيارة')}: {readinessCopy({ state: pv.done === pv.required ? 'ready' : pv.done ? 'partial' : 'required', done: pv.done, required: pv.required }, ar).short}</span>}</span>
            } },
            {
              h: '', render: a => (
                <span style={{ display: 'inline-flex', gap: 6 }} onClick={e => e.stopPropagation()}>
                  {a.status === 'Checked In' && chartTo(a) && <Btn size="s" to={chartTo(a)}><PenLine size={16} aria-hidden="true" />{L('Write note', 'كتابة ملاحظة')}</Btn>}
                  {a.visit === 'Online' && ACTIVE.includes(a.status) && <Btn size="s" o to={`/doctor/teleconsult/room/${a.id}`}><Video size={16} aria-hidden="true" />{L('Video', 'فيديو')}</Btn>}
                </span>
              )
            }
          ]}
        />
      </div>
      <div className="only-narrow">
        {worklist.length
          ? <TimeList ar={ar} rows={worklist.map(a => ({ id: a.id, time: a.time, title: pName(a), sub: `${visitLabel(a.visit, ar)} · ${nextAction(a)}`, status: st(a), to: chartTo(a), current: a.id === current?.id }))} />
          : <p className="mu">{L('No confirmed visits on this day.', 'لا توجد زيارات مؤكدة في هذا اليوم.')}</p>}
      </div>
      {w.cancelled.length > 0 && <p className="helper">{ar ? `${w.cancelled.length} حجز ملغى في هذا اليوم (غير معروض).` : `${w.cancelled.length} cancelled ${w.cancelled.length === 1 ? 'booking' : 'bookings'} on this day (not shown).`}</p>}

      {pendingAll.length > 0 && (
        <section aria-label={L('Requests not confirmed yet', 'طلبات لم تُؤكد بعد')} data-testid="doc-pending">
          <div className="section-head"><h2>{L('Requests not confirmed yet', 'طلبات لم تُؤكد بعد')} · <bdi className="tn">{pendingAll.length}</bdi></h2></div>
          <p className="helper">{L('Patients asked for these times. The front desk has not confirmed them, so they are not visits yet and the chart stays closed. The time is held.', 'طلب المرضى هذه الأوقات ولم يؤكدها الاستقبال بعد، لذا ليست زيارات بعد ويبقى الملف مغلقًا. الوقت محجوز.')}</p>
          {pendingAll.slice(0, 5).map(a => (
            <div key={a.id} className="list-row" style={{ cursor: 'default' }}>
              <span className="body"><b>{pName(a)}</b><span><bdi className="tn">{fmtDate(a.date)} · {a.time}</bdi> · {visitLabel(a.visit, ar)}</span></span>
              <Badge tone={tone(a.status)}>{st(a)}</Badge>
            </div>
          ))}
        </section>
      )}

      {upcoming.length > 0 && (
        <section aria-label={L('Upcoming visits', 'الزيارات القادمة')} data-testid="doc-upcoming">
          <div className="section-head"><h2>{L('Upcoming visits', 'الزيارات القادمة')}</h2><Link to="/doctor/schedule">{L('Schedule', 'الجدول')}</Link></div>
          {upcoming.map(a => (
            <Link key={a.id} to={chartTo(a) || '/doctor/schedule'} className="list-row">
              <span className="body"><b>{pName(a)}</b><span><bdi className="tn">{fmtDate(a.date)} · {a.time}</bdi> · {visitLabel(a.visit, ar)}</span></span>
              <Badge tone={tone(a.status)}>{st(a)}</Badge>
            </Link>
          ))}
        </section>
      )}
      <p className="helper">{L('The full day list arrives with the worklist API (GAP-07). In this demo it is built from the shared sample appointments; check-in and completion follow the demo rules (GAP-08).', 'قائمة اليوم الكاملة تتطلب واجهة قائمة العمل (GAP-07). في هذا العرض تُبنى من المواعيد النموذجية المشتركة؛ ويتبع تسجيل الحضور والإنهاء قواعد العرض (GAP-08).')} <Link to="/doctor/schedule">{L('All my appointments', 'كل المواعيد')}</Link></p>

      {pendingAIReps.length > 0 && (
        <section aria-label={L('AI report drafts', 'مسودات تقارير الذكاء الاصطناعي')}>
          <div className="section-head"><h2>{L('AI report drafts', 'مسودات تقارير الذكاء الاصطناعي')} <span className="tag">{L('PROTOTYPE · NOT V1', 'نموذج أولي · خارج الإصدار الأول')}</span></h2><Link to="/doctor/ai-reports">{L('All', 'الكل')}</Link></div>
          {pendingAIReps.slice(0, 3).map(r => (
            <Link key={r.id} to={`/doctor/ai-reports/${r.id}`} className="list-row">
              <span className="lead" aria-hidden="true"><Sparkles size={18} /></span>
              <span className="body"><b>{r.name}</b><span>{byId(allPatients, r.patientId)?.name} · <bdi>{fmtDate(r.date)}</bdi>{r.encounter ? <> · <bdi className="mono">{r.encounter}</bdi></> : null}</span></span>
              <Badge status={r.status}>{reportStatusLabel(r.status, ar)}</Badge>
            </Link>
          ))}
        </section>
      )}
    </Page>
  )
}

export function DocPatients() {
  const s = useDemo()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const [q, setQ] = useState('')
  const { staffId, orgId } = useCurrentUser()
  const allPatients = s.patients || seedPatients
  // Care relationship = a real visit with this doctor at their provider (not a pending request).
  const visits = s.appointments.filter(a => a.doctorId === staffId && (!orgId || a.providerId === orgId) && VISIT_STATUSES.includes(a.status))
  const ids = [...new Set(visits.map(a => a.patientId))]

  const row = p => {
    const ap = visits.filter(a => a.patientId === p.id)
    const last = ap.filter(a => a.status === 'Completed').map(a => a.date).sort().pop()
    const nx = ap.filter(a => ACTIVE.includes(a.status)).map(a => a.date).sort()[0]
    return { ...p, last, nx }
  }

  const patientList = allPatients.filter(p => ids.includes(p.id) && (p.name + p.id).toLowerCase().includes(q.toLowerCase())).map(row)

  return (
    <Page
      title={L('Patients', 'المرضى')}
      sub={L('Patients with a confirmed, checked-in or completed visit with you. Opening a chart is recorded in the audit log.', 'المرضى الذين لديهم زيارة مؤكدة أو حضروا أو اكتملت زيارتهم معك. فتح الملف يُسجل في سجل التدقيق.')}
    >
      <label style={{ maxWidth: 400 }}>
        {L('Search', 'بحث')}
        <span className="field-box">
          <Search size={18} className="lead" aria-hidden="true" />
          <input value={q} onChange={e => setQ(e.target.value)} placeholder={L('Name or patient ID', 'الاسم أو رقم المريض')} />
        </span>
      </label>

      <Table
        empty={L('No patients match your search criteria.', 'لا يوجد مرضى يطابقون البحث.')}
        rows={patientList}
        listRow={p => ({ title: p.name, sub: <bdi className="mono">{p.id}{p.nx ? ` · ${L('next', 'التالي')} ${fmtDate(p.nx)}` : ''}</bdi>, lead: <span className="av-s">{p.name.split(' ').map(w => w[0]).slice(0, 2).join('')}</span>, to: '/doctor/patients/' + p.id })}
        cols={[
          {
            h: L('Patient', 'المريض'),
            render: p => (
              <span style={{ display: 'grid' }}>
                <Link className="pl" to={'/doctor/patients/' + p.id}>{p.name}</Link>
                <span className="mu mono"><bdi>{p.id}</bdi></span>
              </span>
            )
          },
          { h: L('National ID', 'الرقم القومي'), render: p => <span className="mono"><bdi>{p.nationalId || '—'}</bdi></span> },
          { h: L('Last visit', 'آخر زيارة'), render: p => <span className="mono"><bdi>{p.last ? fmtDate(p.last) : '—'}</bdi></span> },
          { h: L('Next visit', 'الزيارة التالية'), render: p => <span className="mono"><bdi>{p.nx ? fmtDate(p.nx) : '—'}</bdi></span> },
          {
            h: '',
            render: p => <Btn o size="s" to={'/doctor/patients/' + p.id}>{ar ? 'فتح الملف' : 'Open chart'}</Btn>
          }
        ]}
      />
    </Page>
  )
}

const emptyNote = { encounter: '', reason: '', observations: '', assessment: '', plan: '', medications: '', followup: '' }

export function DocChart() {
  const { id } = useParams()
  const [params] = useSearchParams()
  const s = useDemo()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const allPatients = s.patients || seedPatients
  const p = byId(allPatients, id)
  const [f, setF] = useState(emptyNote)
  const [edit, setEdit] = useState(null)
  const [err, setErr] = useState({})
  const [ok, setOk] = useState('')
  const [releasing, setReleasing] = useState(null)
  const { staffId, orgId } = useCurrentUser()
  const doctor = byId(doctors, staffId)
  const scope = { staffId, orgId, patientId: id }

  // Only real visits open the chart: a pending request is not a care relationship yet (Phase 2B.2).
  const enc = doctorVisitsWith(s.appointments, scope)
  const onlyPending = !enc.length && s.appointments.some(a => a.doctorId === staffId && a.patientId === id && a.status === 'Pending')

  if (!p || !enc.length) {
    return (
      <div>
        <Notice type="err" title={L('You can’t open this chart', 'لا يمكنك فتح هذا الملف')}>
          {onlyPending
            ? L('This patient’s request with you is not confirmed by the front desk yet, so their record isn’t available. ', 'طلب هذا المريض معك لم يؤكده الاستقبال بعد، لذا سجله غير متاح. ')
            : L('This patient has no visit with you, so their record isn’t available. ', 'ليس لهذا المريض زيارة معك، لذا سجله غير متاح. ')}
          <Link to="/doctor/patients">{L('Back to patients', 'العودة إلى المرضى')}</Link>
        </Notice>
      </div>
    )
  }

  // The visit the chart was opened from (?appt=) — validated against this doctor and this patient.
  const ctx = chartContext(s.appointments, { ...scope, apptId: params.get('appt') })
  const visit = ctx.ok ? ctx.appointment : null
  const writable = noteEncounters(s.appointments, scope)
  const visitWritable = visit && writable.some(a => a.id === visit.id)
  const draft = visit && s.reports.find(r => r.source === 'ai_engine' && r.patientId === id && r.encounter && r.encounter === visit.encounter)

  // Own notes (editable until released). Colleagues' notes are read-only in the record's Clinical notes tab.
  const notes = s.notes.filter(n => n.patientId === id && n.doctorId === staffId)
  // Encounters a note can be attached to: this patient's checked-in / completed visits with this doctor.
  // When editing, the note's own encounter stays selectable.
  const options = [...writable]
  if (edit && f.encounter && !options.some(a => a.encounter === f.encounter)) {
    const own = enc.find(a => a.encounter === f.encounter)
    options.push(own || { id: 'edit', encounter: f.encounter, date: '', visit: '' })
  }

  const save = e => {
    e.preventDefault()
    const x = {}
    if (!f.encounter) x.encounter = L('Select an encounter', 'اختر زيارة')
    else if (!edit && !noteEncounterOk(s.appointments, scope, f.encounter)) x.encounter = L('Choose a checked-in or completed visit with you.', 'اختر زيارة تم فيها الحضور أو اكتملت معك.')
    if (!f.reason.trim()) x.reason = L('Chief complaint is required', 'الشكوى الرئيسية مطلوبة')
    if (!f.assessment.trim()) x.assessment = L('Assessment is required', 'التقييم مطلوب')
    setErr(x)
    if (Object.keys(x).length) return

    if (edit) {
      const r = s.updateNote(edit, f)
      if (!r?.ok) { setErr({ encounter: r?.error === 'released-note-locked' ? L('A released note can’t be changed.', 'لا يمكن تعديل ملاحظة صادرة.') : L('You can only change your own notes.', 'يمكنك تعديل ملاحظاتك فقط.') }); return }
      setOk(L('Note updated.', 'تم تحديث الملاحظة.'))
    } else {
      const a = enc.find(v => v.encounter === f.encounter)
      const r = s.saveNote({ ...f, patientId: id, doctorId: staffId, apptId: a?.id, providerId: a?.providerId || doctor?.providerId })
      if (!r?.ok) { setErr({ encounter: L('Choose a checked-in or completed visit with you.', 'اختر زيارة تم فيها الحضور أو اكتملت معك.') }); return }
      setOk(L('Note saved. The patient does not see it until you release it.', 'تم حفظ الملاحظة. لا يراها المريض حتى تصدرها.'))
    }
    setF(emptyNote)
    setEdit(null)
    setTimeout(() => setOk(''), 3500)
  }

  const set = k => e => setF({ ...f, [k]: e.target.value })

  return (
    <Page
      eyebrow={L('Doctor · Patient chart', 'الطبيب · ملف المريض')}
      title={p.name}
    >
      <Crumbs
        items={[
          { to: '/doctor', l: L('Today', 'اليوم') },
          { to: '/doctor/patients', l: L('Patients', 'المرضى') },
          { l: p.name }
        ]}
      />

      {/* Visit context (Phase 2B.2): the encounter this chart was opened from, validated */}
      {visit && (
        <section className="card" data-testid="chart-visit" aria-label={L('This visit', 'هذه الزيارة')} style={{ display: 'grid', gap: 10 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap', alignItems: 'flex-start' }}>
            <div>
              <p className="eyebrow" style={{ margin: 0 }}>{L('This visit', 'هذه الزيارة')}</p>
              <h3 style={{ margin: '2px 0' }}><bdi className="mono">{visit.encounter || visit.id}</bdi> · <bdi className="tn">{fmtDate(visit.date)} · {visit.time}</bdi></h3>
              <p className="mu" style={{ margin: 0 }}>{visitLabel(visit.visit, ar)} · {specialtyLabel(visit.specialty, ar)} · {visit.branch}{visit.walkIn ? ` · ${L('Walk-in', 'بدون موعد')}` : ''}</p>
            </div>
            <Badge tone={tone(visit.status)}>{ar ? statusText(visit.status, ar) : visit.status}</Badge>
          </div>
          <div className="row" style={{ gap: 8, flexWrap: 'wrap' }}>
            {visitWritable
              ? <Btn size="s" onClick={() => { setEdit(null); setErr({}); setF({ ...emptyNote, encounter: visit.encounter }); document.getElementById('note-form')?.scrollIntoView({ behavior: 'smooth', block: 'start' }) }}><PenLine size={16} aria-hidden="true" />{L('Write a note for this visit', 'كتابة ملاحظة لهذه الزيارة')}</Btn>
              : <span className="helper">{L('A note can be written once the patient is checked in.', 'يمكن كتابة الملاحظة بعد تسجيل حضور المريض.')}</span>}
            {visit.visit === 'Online' && ACTIVE.includes(visit.status) && <Btn o size="s" to={`/doctor/teleconsult/room/${visit.id}`}><Video size={16} aria-hidden="true" />{L('Video room', 'غرفة الفيديو')}</Btn>}
            {draft && <Btn o size="s" to={`/doctor/ai-reports/${draft.id}`} style={{ whiteSpace: 'normal', height: 'auto', textAlign: 'start', maxWidth: '100%' }}><Sparkles size={16} aria-hidden="true" />{L('AI draft for this visit', 'مسودة الذكاء الاصطناعي لهذه الزيارة')} · {draft.status}</Btn>}
          </div>
          {draft && draft.status !== 'Approved' && <p className="helper" style={{ margin: 0 }}>{L('The AI draft is not part of the record until you review and approve it. Patients do not see it.', 'مسودة الذكاء الاصطناعي ليست جزءًا من السجل حتى تراجعها وتعتمدها. لا يراها المرضى.')}</p>}
          {/* Final phase (GP §3.3.4): what the patient prepared for this visit — no payment details */}
          <DoctorPrepCard view={doctorPrepView(s, visit, s.actor, { today: TODAY })} ar={ar} patientId={id} reports={s.reports} />
        </section>
      )}
      {!ctx.ok && ctx.error !== 'none' && (
        <Notice type="warn">{L('The visit link did not match a visit of this patient with you, so it was ignored.', 'رابط الزيارة لا يطابق زيارة لهذا المريض معك، لذا تم تجاهله.')}</Notice>
      )}

      {/* Patient Profile with Clinical Privileges */}
      <PatientProfile
        patientId={id}
        viewer="staff"
        canReview
        reportTo={r => `/doctor/patients/${id}/reports/${r.id}`}
      />

      {/* Existing Notes */}
      {notes.length > 0 && (
        <>
          <div className="section-head"><h2>{L('Your notes', 'ملاحظاتك')}</h2></div>
          <Table
            rows={notes}
            cols={[
              { h: L('Date', 'التاريخ'), render: n => <span className="mono"><bdi>{fmtDate(n.date)}</bdi></span> },
              { h: L('Encounter', 'الزيارة'), render: n => <span className="mono"><bdi>{n.encounter}</bdi></span> },
              { h: L('Chief complaint', 'الشكوى الرئيسية'), k: 'reason' },
              { h: L('Assessment', 'التقييم'), k: 'assessment' },
              { h: L('Shared with patient', 'مشاركة مع المريض'), render: n => <Badge data-testid="note-release" tone={noteReleased(n) ? 'success' : 'warn'}>{noteReleased(n) ? L('Released', 'صادرة') : L('Not released', 'غير صادرة')}</Badge> },
              {
                h: '',
                render: n => noteReleased(n) ? <span className="helper">{L('Locked after release', 'مقفلة بعد الإصدار')}</span> : (
                  <span className="row-actions" style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  <Btn o size="s" onClick={() => setReleasing(n)}>{L('Release to patient…', 'إصدار للمريض…')}</Btn>
                  <Btn
                    o
                    size="s"
                    onClick={() => {
                      setF({
                        encounter: n.encounter,
                        reason: n.reason,
                        observations: n.observations,
                        assessment: n.assessment,
                        plan: n.plan,
                        medications: n.medications,
                        followup: n.followup
                      })
                      setEdit(n.id)
                      setOk('')
                    }}
                  >
                    {L('Edit note', 'تعديل الملاحظة')}
                  </Btn>
                  </span>
                )
              }
            ]}
          />
        </>
      )}
      {releasing && (
        <Modal title={L('Release this note to the patient?', 'إصدار هذه الملاحظة للمريض؟')} onClose={() => setReleasing(null)} closeLabel={L('Close', 'إغلاق')}>
          <p className="mu">{L(`The patient will see the note for ${releasing.encounter} in their medical record. After release the note is locked and can’t be edited.`, `سيرى المريض ملاحظة ${releasing.encounter} في ملفه الطبي. بعد الإصدار تُقفل الملاحظة ولا يمكن تعديلها.`)}</p>
          <div className="dialog-actions">
            <Btn data-testid="note-release-confirm" onClick={() => { const r = s.releaseNote(releasing.id); setReleasing(null); setOk(r.ok ? L('Note released to the patient.', 'تم إصدار الملاحظة للمريض.') : L('This note could not be released.', 'تعذر إصدار هذه الملاحظة.')) }}>{L('Release to patient', 'إصدار للمريض')}</Btn>
            <Btn o onClick={() => setReleasing(null)}>{L('Cancel', 'إلغاء')}</Btn>
          </div>
        </Modal>
      )}

      {/* Clinical Note Creation Form */}
      <div className="section-head" id="note-form"><h2>{edit ? L('Edit note', 'تعديل الملاحظة') : L('New clinical note', 'ملاحظة سريرية جديدة')}</h2></div>
      {ok && <Notice type="success">{ok}</Notice>}

      <form className="card" onSubmit={save} noValidate style={{ display: 'grid', gap: 14, gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 320px), 1fr))' }}>
        <label style={{ gridColumn: '1 / -1', maxWidth: 520 }}>
          {L('Encounter', 'الزيارة')}
          <select value={f.encounter} onChange={set('encounter')} aria-invalid={!!err.encounter} disabled={!!edit}>
            <option value="">{L('Select an encounter', 'اختر زيارة')}</option>
            {options.map(a => (
              <option key={a.id} value={a.encounter}>
                {a.encounter}{a.date ? ` (${fmtDate(a.date)} - ${visitLabel(a.visit, ar)} · ${ar ? statusText(a.status, ar) : a.status})` : ''}
              </option>
            ))}
          </select>
          {err.encounter && <span className="field-err" role="alert">{err.encounter}</span>}
          <span className="helper">{writable.length
            ? L('Only visits that took place (checked in or completed) with you can hold a note.', 'يمكن إرفاق الملاحظة فقط بزيارة تمت معك (تم الحضور أو اكتملت).')
            : L('No visit with this patient has started yet. A note can be written once the patient is checked in.', 'لم تبدأ أي زيارة مع هذا المريض بعد. يمكن كتابة الملاحظة بعد تسجيل الحضور.')}</span>
        </label>

        {[
          ['reason', L('Chief complaint (subjective)', 'الشكوى الرئيسية (ذاتي)')],
          ['observations', L('Examination findings (objective)', 'نتائج الفحص (موضوعي)')],
          ['assessment', L('Assessment', 'التقييم')],
          ['plan', L('Plan', 'الخطة')],
          ['medications', L('Medications (dose and route)', 'الأدوية (الجرعة وطريقة الإعطاء)')],
          ['followup', L('Follow-up and orders', 'المتابعة والطلبات')]
        ].map(([k, l]) => (
          <label key={k}>
            {l}
            <textarea rows={3} value={f[k]} onChange={set(k)} aria-invalid={!!err[k]} />
            {err[k] && <span className="field-err" role="alert">{err[k]}</span>}
          </label>
        ))}

        <div className="row" style={{ gridColumn: '1 / -1' }}>
          <Btn type="submit">
            {edit ? L('Save changes', 'حفظ التغييرات') : (ar ? 'حفظ الملاحظة' : 'Save note')}
          </Btn>
          {edit && (
            <Btn o type="button" onClick={() => { setEdit(null); setF(emptyNote) }}>
              {L('Cancel', 'إلغاء')}
            </Btn>
          )}
        </div>
      </form>
    </Page>
  )
}
