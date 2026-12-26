import { useState } from 'react'
import { useDemo } from '../../context/DemoContext'
import useCurrentUser from '../../hooks/useCurrentUser'
import { byId, doctors, providers } from '../../data/mockProviders'
import { specialtyLabel } from '../../utils/labels'
import { patients as seedPatients } from '../../data/mockPatients'
import { Btn, Badge, Modal, ScopeNote } from '../../components/common/ui'
import TimePicker from '../../components/patient/TimePicker'
import { statusText } from '../../components/patient/ApptCards'
import { fmtDate, fmt12 } from '../../utils/format'
import { tone } from '../../utils/status'
import { TODAY } from '../../utils/slots'
import { nowTime } from '../../utils/dates'
import { mergeOrgs } from '../../utils/orgs'
import { slotsFor, targetOf, CANCEL_REASONS } from '../../services/bookingService'
import { checkTransition, deskDayOf, STAFF_CANCEL_REASONS, STAFF_TEXT_MAX } from '../../services/appointmentLifecycle'
import { receptionPrepSummary } from '../../services/readiness'
import { paymentStatusOf, PAY_STATUS } from '../../services/paymentSimulation'
import { StaffPrepSummary } from '../../components/preparation/PrepParts'

/* Shared front-desk pieces (Phase 2B.2): action buttons, request details (F-10), cancel with a coded
   reason (F-11), reschedule with a reason (F-12) and walk-in booking (F-04 → F-09 adaptation).
   Administrative fields only: visit notes and clinical data are never shown to the front desk. */

export const useDesk = () => {
  const s = useDemo()
  const id = useCurrentUser()
  const ar = s.lang === 'ar'
  // The shared demo actor (role, tenant, labDesk …) so buttons follow exactly the rules the operations check.
  const actor = s.actor || { role: id.roleKey, orgId: id.orgId, staffId: id.staffId, name: s.user?.name || id.name }
  const L = (en, a) => (ar ? a : en)
  const allPatients = s.patients || seedPatients
  const patientName = a => byId(allPatients, a.patientId)?.name || a.patientName || a.patientId
  const patientPhone = a => byId(allPatients, a.patientId)?.phone || a.patientPhone || ''
  const whatFor = a => (a.doctorId ? `${byId(doctors, a.doctorId)?.name || ''} · ${specialtyLabel(a.specialty || byId(doctors, a.doctorId)?.specialty || '', ar)}` : a.serviceName ? `${a.serviceName} · ${L('lab test', 'تحليل')}` : '')
  const can = (a, to) => checkTransition(a, to, actor, { today: TODAY }).ok
  const canMove = a => a.providerId === actor.orgId && ['Pending', 'Confirmed'].includes(a.status) && a.date >= TODAY
  // English keeps the backend status words on the board; Arabic shows the translated word.
  const status = a => (ar ? statusText(a.status, true) : a.status)
  const providerName = idp => mergeOrgs(providers, s).find(p => p.id === idp)?.name || ''
  return { s, ar, L, actor, orgId: id.orgId, patientName, patientPhone, whatFor, can, canMove, status, providerName, allPatients }
}

export const reasonLabel = (code, ar) => {
  const r = STAFF_CANCEL_REASONS.find(x => x.id === code) || CANCEL_REASONS.find(x => x.id === code)
  return r ? (ar ? r.ar : r.en) : ''
}

const ERR = {
  'final-status': ['This appointment is already closed.', 'هذا الموعد مغلق بالفعل.'],
  'invalid-transition': ['That change is not allowed from the current status.', 'هذا التغيير غير مسموح من الحالة الحالية.'],
  'role-not-allowed': ['Your role cannot make this change.', 'لا يسمح دورك بهذا التغيير.'],
  'other-provider': ['This appointment belongs to another provider.', 'هذا الموعد يخص مقدم خدمة آخر.'],
  'not-desk-day': ['Patients can be checked in on the day of their visit only.', 'يمكن تسجيل حضور المريض في يوم الزيارة فقط.'],
  'online-no-check-in': ['Online visits have no front-desk check-in.', 'الزيارات عن بُعد لا تحتاج إلى تسجيل حضور.'],
  'lab-not-checked-in-here': ['Lab bookings are handled by the laboratory.', 'حجوزات التحاليل يتولاها المعمل.'],
  'specimen-collected': ['The specimen has already been collected, so this visit can no longer be cancelled here.', 'تم سحب العينة بالفعل، لذلك لا يمكن إلغاء هذه الزيارة من هنا.'],
  already: ['Nothing changed — it already has this status.', 'لم يتغير شيء — الحالة نفسها بالفعل.'],
  'reason-required': ['Choose a reason to continue.', 'اختر سببًا للمتابعة.'],
  'text-too-long': [`Keep the note under ${STAFF_TEXT_MAX} characters.`, `اجعل الملاحظة أقل من ${STAFF_TEXT_MAX} حرف.`],
  'same-slot': ['That is the current time. Choose a different one.', 'هذا هو الموعد الحالي. اختر وقتًا مختلفًا.'],
  'slot-unavailable': ['That time is not free. Choose another time.', 'هذا الوقت غير متاح. اختر وقتًا آخر.'],
  'past-slot': ['That time has passed. Choose another time.', 'انقضى هذا الوقت. اختر وقتًا آخر.'],
  'patient-conflict': ['The patient already has a booking at that time.', 'لدى المريض حجز آخر في ذلك الوقت.'],
  duplicate: ['The patient already has this booking.', 'لدى المريض هذا الحجز بالفعل.'],
  'not-reschedulable': ['Only upcoming pending or confirmed bookings can be moved.', 'يمكن نقل الحجوزات القادمة المعلقة أو المؤكدة فقط.'],
  'missing-patient': ['Choose a patient or enter a name.', 'اختر مريضًا أو أدخل اسمًا.'],
  'missing-doctor': ['Choose a doctor.', 'اختر طبيبًا.'],
  missing: ['Choose a time.', 'اختر وقتًا.']
}
export const errText = (code, ar) => (ERR[code] ? ERR[code][ar ? 1 : 0] : ar ? 'تعذّر تنفيذ التغيير.' : 'The change could not be made.')

/* Row actions — only the transitions the lifecycle allows for this desk user. */
export function DeskActions({ a, onDetails, onCancel, onReschedule, onDone, compact }) {
  const { s, L, can, canMove, ar } = useDesk()
  const run = to => {
    // F-10 confirm keeps its documented operation; the other steps use the checked lifecycle transition.
    const r = to === 'Confirmed' ? s.confirmAppointment(a.id) : s.staffTransition(a.id, to)
    onDone?.(r, a, to)
  }
  return (
    <div className="row-actions">
      {onDetails && !compact && <Btn o size="s" onClick={() => onDetails(a)}>{L('Details', 'التفاصيل')}</Btn>}
      {can(a, 'Confirmed') && <Btn size="s" onClick={() => run('Confirmed')}>{L('Confirm request', 'تأكيد الطلب')}</Btn>}
      {can(a, 'Checked In') && <Btn size="s" onClick={() => run('Checked In')}>{ar ? 'تسجيل الحضور' : 'Check in'}</Btn>}
      {can(a, 'Completed') && <Btn o size="s" onClick={() => run('Completed')}>{ar ? 'إنهاء الزيارة' : 'Complete'}</Btn>}
      {canMove(a) && onReschedule && <Btn o size="s" onClick={() => onReschedule(a)}>{ar ? 'تغيير الموعد' : 'Reschedule'}</Btn>}
      {can(a, 'Cancelled') && onCancel && <Btn o size="s" variant="danger" onClick={() => onCancel(a)}>{ar ? 'إلغاء…' : 'Cancel…'}</Btn>}
    </div>
  )
}

/* F-10 · Request / appointment details for the front desk. */
export function RequestDetails({ a, onClose, onCancel, onReschedule, onDone }) {
  const { s, ar, L, patientName, patientPhone, whatFor, status, providerName } = useDesk()
  const reason = reasonLabel(a.cancelReason, ar)
  // Final phase: administrative preparation and payment summary only (no form answers, no document content).
  const prep = (s.preparation || {})[a.id] ? receptionPrepSummary(s, a, s.actor, { today: TODAY }) : null
  return (
    <Modal title={`${L('Booking', 'الحجز')} ${a.id}`} onClose={onClose} closeLabel={L('Close', 'إغلاق')}>
      <div style={{ display: 'grid', gap: 12 }} data-testid="desk-details">
        <dl className="kv" style={{ margin: 0 }}>
          <div><dt>{L('Reference', 'المرجع')}</dt><dd><bdi>{a.id}</bdi>{a.encounter ? <> · <bdi className="mono">{a.encounter}</bdi></> : null}</dd></div>
          <div><dt>{L('Status', 'الحالة')}</dt><dd className="text"><Badge tone={tone(a.status)}>{status(a)}</Badge></dd></div>
          <div><dt>{L('Requested time', 'الموعد')}</dt><dd><bdi>{fmtDate(a.date)} · {a.time} ({fmt12(a.time)})</bdi></dd></div>
          {a.rescheduledFrom && <div><dt>{L('Previous time', 'الموعد السابق')}</dt><dd><bdi>{fmtDate(a.rescheduledFrom.date)} · {a.rescheduledFrom.time}</bdi></dd></div>}
          <div><dt>{L('Patient', 'المريض')}</dt><dd className="text">{patientName(a)} · <bdi className="mono">{a.patientId}</bdi>{a.unregistered ? ` · ${L('no MedMind profile', 'بدون ملف في MedMind')}` : ''}</dd></div>
          <div><dt>{L('Contact', 'التواصل')}</dt><dd><bdi>{patientPhone(a) || L('Not recorded', 'غير مسجل')}</bdi></dd></div>
          <div><dt>{a.doctorId ? L('Doctor', 'الطبيب') : L('Test', 'التحليل')}</dt><dd className="text">{whatFor(a)}</dd></div>
          <div><dt>{L('Provider · branch', 'مقدم الخدمة · الفرع')}</dt><dd className="text">{providerName(a.providerId)}{a.branch ? ` · ${a.branch}` : ''}</dd></div>
          <div><dt>{L('Visit type', 'نوع الزيارة')}</dt><dd className="text">{a.visit === 'Online' ? L('Online', 'عن بُعد') : L('In-person', 'حضوري')}</dd></div>
          <div><dt>{L('Source', 'المصدر')}</dt><dd className="text">{a.source === 'patient-app' ? L('Patient app request', 'طلب من تطبيق المريض') : a.walkIn ? L('Walk-in at the desk', 'زائر بدون موعد') : L('Front desk / sample data', 'مكتب الاستقبال / بيانات نموذجية')}</dd></div>
          {reason && <div><dt>{L('Cancellation reason', 'سبب الإلغاء')}</dt><dd className="text">{reason}{a.cancelNote ? ` — ${a.cancelNote}` : ''}</dd></div>}
        </dl>
        <p className="helper">{L('Visit notes and the medical record are visible to the clinician only.', 'ملاحظات الزيارة والسجل الطبي متاحة للطبيب فقط.')}</p>
        {prep && <StaffPrepSummary summary={prep} ar={ar} testid="desk-prep" />}
        {prep && <p className="helper">{L('Preparation never blocks check-in. Form answers and shared documents are for the clinician.', 'لا يمنع التحضير تسجيل الحضور. إجابات النموذج والمستندات المشاركة للطبيب.')}</p>}
        <div>
          <b style={{ fontSize: 13 }}>{L('Administrative history', 'السجل الإداري')}</b>
          {(a.history || []).length ? (
            <ol style={{ margin: '6px 0 0', paddingInlineStart: 18, display: 'grid', gap: 4, fontSize: 13 }} data-testid="desk-history">
              {a.history.map((h, i) => (
                <li key={i}><b>{ar ? statusText(h.status, true) : h.status}</b> · <bdi className="mono tn">{String(h.at).slice(0, 16).replace('T', ' ')}</bdi> · {h.by}{h.note ? ` — ${h.note}` : ''}</li>
              ))}
            </ol>
          ) : <p className="mu" style={{ margin: '6px 0 0' }}>{L('No changes recorded in this demo (sample booking).', 'لا توجد تغييرات مسجلة في هذا العرض (حجز نموذجي).')}</p>}
        </div>
        <DeskActions a={a} compact onCancel={onCancel} onReschedule={onReschedule} onDone={onDone} />
      </div>
    </Modal>
  )
}

/* F-11 · Cancel with a coded reason. Names the patient (destructive confirmation). */
export function StaffCancelDialog({ a, onClose, onDone }) {
  const { s, ar, L, patientName, whatFor } = useDesk()
  const paid = paymentStatusOf(s.payments, a.id).status === PAY_STATUS.PAID
  const [code, setCode] = useState('')
  const [text, setText] = useState('')
  const [err, setErr] = useState('')
  const go = () => {
    if (!code) { setErr(errText('reason-required', ar)); return }
    const r = s.staffCancel(a.id, code, text)
    if (!r.ok) { setErr(errText(r.error, ar)); return }
    onDone?.(r, a)
  }
  return (
    <Modal title={L(`Cancel ${patientName(a)}’s appointment?`, `إلغاء موعد ${patientName(a)}؟`)} onClose={onClose} closeLabel={L('Close', 'إغلاق')}>
      <p className="mu" style={{ fontSize: 14.5, lineHeight: 1.65 }}>
        {whatFor(a)} · <bdi>{fmtDate(a.date)} {L('at', '')} {fmt12(a.time)}</bdi>. {L('The slot is released. Nothing is sent to the patient from this demo.', 'يُتاح الوقت مجددًا. لا يُرسل شيء إلى المريض من هذا العرض.')}
      </p>
      {paid && <p className="helper" data-testid="desk-cancel-paid">{L('This visit was paid in advance (simulation). The payment stays in its history; MedMind does not refund automatically — a refund is the provider’s decision outside MedMind.', 'دُفعت هذه الزيارة مسبقًا (محاكاة). يبقى الدفع في سجلها؛ لا يسترد MedMind المبالغ تلقائيًا — الاسترداد قرار مقدم الخدمة خارج MedMind.')}</p>}
      <label>
        {L('Reason', 'السبب')}
        <select value={code} onChange={e => { setCode(e.target.value); setErr('') }} aria-invalid={!!err && !code}>
          <option value="">{L('Choose a reason', 'اختر السبب')}</option>
          {STAFF_CANCEL_REASONS.map(r => <option key={r.id} value={r.id}>{ar ? r.ar : r.en}</option>)}
        </select>
      </label>
      <label>
        {L('Note (optional)', 'ملاحظة (اختياري)')}
        <textarea rows={2} maxLength={STAFF_TEXT_MAX} value={text} onChange={e => setText(e.target.value)} />
        <span className="helper">{text.length}/{STAFF_TEXT_MAX} · {L('Administrative note — no clinical details.', 'ملاحظة إدارية — بدون تفاصيل طبية.')}</span>
      </label>
      {err && <p className="field-err" role="alert">{err}</p>}
      <div className="dialog-actions">
        <Btn variant="danger" onClick={go}>{L('Cancel appointment', 'إلغاء الموعد')}</Btn>
        <Btn o onClick={onClose}>{L('Keep appointment', 'الإبقاء على الموعد')}</Btn>
      </div>
    </Modal>
  )
}

/* F-12 · Reschedule: same doctor (or test and branch), slots from the booking service, reason required. */
export function StaffRescheduleDialog({ a, onClose, onDone }) {
  const { s, ar, L, patientName, whatFor } = useDesk()
  const [date, setDate] = useState(a.date)
  const [time, setTime] = useState('')
  const [reason, setReason] = useState('')
  const [err, setErr] = useState('')
  const all = mergeOrgs(providers, s)
  const getSlots = d => slotsFor(s, targetOf(a), d, { today: TODAY, now: nowTime(), providers: all, ignoreId: a.id })
  const go = () => {
    if (!time) return
    if (!reason.trim()) { setErr(errText('reason-required', ar)); return }
    const r = s.staffReschedule(a.id, date, time, reason)
    if (!r.ok) { if (r.error !== 'same-slot') setTime(''); setErr(errText(r.error, ar)); return }
    onDone?.(r, a, date, time)
  }
  return (
    <Modal wide title={L('Reschedule appointment', 'تغيير موعد الحجز')} onClose={onClose} closeLabel={L('Close', 'إغلاق')}>
      <div style={{ display: 'grid', gap: 12 }} data-testid="desk-reschedule">
        <p className="mu" style={{ margin: 0 }}>
          {patientName(a)} · <bdi className="mono">{a.id}</bdi> · {L('Current', 'الحالي')}: <bdi>{fmtDate(a.date)} · {a.time}</bdi>
          {time ? <> → <b>{L('New', 'الجديد')}: <bdi>{fmtDate(date)} · {time}</bdi></b></> : null}
        </p>
        <label>
          {L('Reason for the change (required)', 'سبب التغيير (مطلوب)')}
          <input value={reason} maxLength={STAFF_TEXT_MAX} onChange={e => { setReason(e.target.value); setErr('') }} placeholder={L('e.g. patient called to move the visit', 'مثال: اتصل المريض لتغيير الموعد')} />
        </label>
        {err && <p className="field-err" role="alert">{err}</p>}
        <TimePicker
          ar={ar}
          today={TODAY}
          title={L('Choose the new time', 'اختر الموعد الجديد')}
          subtitle={whatFor(a)}
          branch={a.branch}
          getSlots={getSlots}
          targetKey={a.id}
          date={date}
          time={time}
          onDate={d => { setDate(d || ''); setTime(''); setErr('') }}
          onTime={t => { setTime(t); setErr('') }}
          onBack={onClose}
          onContinue={go}
          continueLabel={L('Move to this time', 'النقل إلى هذا الموعد')}
          emptyAction={<Btn o size="s" onClick={onClose}>{L('Keep current time', 'الإبقاء على الموعد الحالي')}</Btn>}
        />
        <p className="helper">{a.status === 'Pending'
          ? L('The request keeps its Pending status — confirm it afterwards if the patient agreed.', 'يبقى الطلب «قيد الانتظار» — أكّده بعد ذلك إذا وافق المريض.')
          : L('The visit stays confirmed at the new time. The patient sees the change in their appointments.', 'تبقى الزيارة مؤكدة في الموعد الجديد. يرى المريض التغيير في مواعيده.')}</p>
      </div>
    </Modal>
  )
}

/* Walk-in (F-04 → F-08 → F-09 adaptation): a known MedMind patient, or a name without a profile
   (creating patients at the desk is blocked in V1: GAP-14 / F-16). Slots are this desk day's free slots. */
export function WalkInDialog({ onClose, onDone }) {
  const { s, ar, L, orgId, allPatients } = useDesk()
  const orgDoctors = doctors.filter(d => d.providerId === orgId)
  const day = deskDayOf(TODAY)
  const [mode, setMode] = useState('known')
  const [q, setQ] = useState('')
  const [pid, setPid] = useState('')
  const [name, setName] = useState('')
  const [phone, setPhone] = useState('')
  const [doctorId, setDoctorId] = useState(orgDoctors[0]?.id || '')
  const [time, setTime] = useState('')
  const [reason, setReason] = useState('')
  const [err, setErr] = useState('')
  const all = mergeOrgs(providers, s)
  const free = doctorId ? slotsFor(s, { kind: 'doctor', doctorId }, day, { today: TODAY, now: nowTime(), providers: all }).free : []
  const needle = q.trim().toLowerCase()
  const matches = needle.length >= 2 ? allPatients.filter(p => [p.name, p.id, p.phone].filter(Boolean).some(x => x.toLowerCase().includes(needle))).slice(0, 6) : []
  const chosen = byId(allPatients, pid)
  const submit = e => {
    e.preventDefault()
    if (mode === 'known' && !pid) { setErr(errText('missing-patient', ar)); return }
    if (mode === 'new' && !name.trim()) { setErr(errText('missing-patient', ar)); return }
    if (!time) { setErr(errText('missing', ar)); return }
    const r = s.registerWalkIn(mode === 'known'
      ? { patientId: pid, patientName: chosen?.name, patientPhone: chosen?.phone, doctorId, date: day, time, reason }
      : { patientName: name, patientPhone: phone, doctorId, date: day, time, reason })
    if (!r.ok) { setErr(errText(r.error, ar)); return }
    onDone?.(r)
  }
  return (
    <Modal title={L('Register walk-in', 'تسجيل زائر بدون موعد')} onClose={onClose} closeLabel={L('Close', 'إغلاق')}>
      <form onSubmit={submit} style={{ display: 'grid', gap: 14 }} noValidate data-testid="walkin-form">
        <p className="helper" style={{ margin: 0 }}>{L('Desk day', 'يوم المكتب')}: <bdi>{fmtDate(day)}</bdi>{day !== TODAY ? ` · ${L('the clinic is closed today, so the next clinic day is used', 'العيادة مغلقة اليوم، لذلك يُستخدم يوم العيادة التالي')}` : ''}</p>
        <fieldset style={{ border: 0, padding: 0, margin: 0, display: 'flex', gap: 16, flexWrap: 'wrap' }}>
          <legend className="sr-only">{L('Patient', 'المريض')}</legend>
          <label style={{ display: 'flex', gap: 6, alignItems: 'center' }}><input type="radio" style={{ width: 'auto' }} checked={mode === 'known'} onChange={() => setMode('known')} />{L('MedMind patient', 'مريض مسجل في MedMind')}</label>
          <label style={{ display: 'flex', gap: 6, alignItems: 'center' }}><input type="radio" style={{ width: 'auto' }} checked={mode === 'new'} onChange={() => setMode('new')} />{L('No MedMind profile', 'بدون ملف في MedMind')}</label>
        </fieldset>
        {mode === 'known' ? (
          <div style={{ display: 'grid', gap: 8 }}>
            <label>
              {L('Find patient (name, patient ID or phone)', 'ابحث عن المريض (الاسم أو رقم المريض أو الهاتف)')}
              <input value={q} onChange={e => { setQ(e.target.value); setPid(''); setErr('') }} placeholder={L('At least 2 characters', 'حرفان على الأقل')} />
            </label>
            {chosen ? (
              <p style={{ margin: 0 }} data-testid="walkin-chosen"><b>{chosen.name}</b> · <bdi className="mono">{chosen.id}</bdi> · <bdi>{chosen.phone}</bdi> <button type="button" className="btn ghost s" onClick={() => setPid('')}>{L('Change', 'تغيير')}</button></p>
            ) : needle.length >= 2 && (
              matches.length ? (
                <div className="card list" style={{ padding: 0 }}>
                  {matches.map(p => (
                    <button key={p.id} type="button" className="list-row" onClick={() => { setPid(p.id); setErr('') }} style={{ border: 0, background: 'transparent', textAlign: 'start', width: '100%' }}>
                      <span className="body"><b>{p.name}</b><span><bdi className="mono">{p.id}</bdi> · <bdi>{p.phone}</bdi></span></span>
                    </button>
                  ))}
                </div>
              ) : <p className="mu" style={{ margin: 0 }}>{L('No patient found. Use “No MedMind profile” to book by name.', 'لم يُعثر على مريض. استخدم «بدون ملف في MedMind» للحجز بالاسم.')}</p>
            )}
          </div>
        ) : (
          <>
            <ScopeNote gap="GAP-14">{L('Creating a patient profile at the desk is blocked in V1 (F-16). The visit is saved under a local walk-in number, never under another patient.', 'إنشاء ملف مريض من المكتب غير متاح في الإصدار الأول (F-16). تُحفظ الزيارة برقم زائر محلي، وليس باسم مريض آخر.')}</ScopeNote>
            <label>{L('Patient name', 'اسم المريض')}<input value={name} onChange={e => { setName(e.target.value); setErr('') }} placeholder={L('As on the national ID', 'كما في بطاقة الرقم القومي')} /></label>
            <label>{L('Phone (optional)', 'الهاتف (اختياري)')}<input value={phone} onChange={e => setPhone(e.target.value)} inputMode="tel" /></label>
          </>
        )}
        <label>
          {L('Doctor', 'الطبيب')}
          <select value={doctorId} onChange={e => { setDoctorId(e.target.value); setTime('') }}>
            {orgDoctors.map(d => <option key={d.id} value={d.id}>{d.name} ({specialtyLabel(d.specialty, ar)})</option>)}
          </select>
        </label>
        <label>
          {L('Free time on the desk day', 'وقت متاح في يوم المكتب')}
          <select value={time} onChange={e => { setTime(e.target.value); setErr('') }} disabled={!free.length}>
            <option value="">{free.length ? L('Choose a time', 'اختر وقتًا') : L('No free time left for this doctor', 'لا يوجد وقت متاح لهذا الطبيب')}</option>
            {free.map(t => <option key={t} value={t}>{t}</option>)}
          </select>
        </label>
        <label>
          {L('Reason for visit (optional, shared with the doctor)', 'سبب الزيارة (اختياري، يُشارك مع الطبيب)')}
          <textarea rows={2} value={reason} onChange={e => setReason(e.target.value)} />
        </label>
        {err && <p className="field-err" role="alert">{err}</p>}
        <div className="dialog-actions">
          <Btn type="submit">{L('Book walk-in', 'حجز الزائر')}</Btn>
          <Btn type="button" o onClick={onClose}>{L('Cancel', 'إلغاء')}</Btn>
        </div>
      </form>
    </Modal>
  )
}

export const outcomeText = (r, to, a, ar, name) => {
  if (!r?.ok) return { type: 'err', text: errText(r?.error, ar) }
  const who = `${name} · ${a.id}`
  const t = {
    Confirmed: ar ? `تم تأكيد ${who}. يرى المريض الحالة «مؤكد».` : `${who} confirmed. The patient now sees it as Confirmed.`,
    'Checked In': ar ? `تم تسجيل حضور ${who}. يظهر في قائمة الطبيب.` : `${who} checked in. It now shows on the doctor’s worklist.`,
    Completed: ar ? `اكتملت زيارة ${who}. تظهر في سجل المريض.` : `${who} completed. It now shows in the patient’s past visits.`
  }[to]
  return { type: 'success', text: t || (ar ? 'تم التحديث.' : 'Updated.') }
}

