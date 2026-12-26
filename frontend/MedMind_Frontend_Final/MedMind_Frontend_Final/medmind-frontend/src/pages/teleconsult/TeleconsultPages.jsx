import { useState, useEffect, useRef } from 'react'
import { createPortal } from 'react-dom'
import { Link, useParams } from 'react-router-dom'
import {
  Video, VideoOff, Mic, MicOff, PhoneOff, MonitorUp, MessageSquare, ShieldCheck, Check,
  FileText, Sparkles, Star, Wifi, WifiOff, Info, LogOut, Stethoscope, CalendarClock, Camera, AlertTriangle, RotateCcw, X,
  ShieldOff, Clock
} from 'lucide-react'
import { useDemo } from '../../context/DemoContext'
import { Page, Btn, Notice, Crumbs, ScopeNote } from '../../components/common/ui'
import DaySky from '../../components/common/DaySky'
import { byId, doctors, providers } from '../../data/mockProviders'
import { specialtyLabel, reportStatusLabel } from '../../utils/labels'
import { patients } from '../../data/mockPatients'
import useCurrentUser from '../../hooks/useCurrentUser'
import { fmtDate, fmt12 } from '../../utils/format'
import { dayPartOf, dayPartLabel } from '../../utils/dayPart'
import { originOf, ORIGIN, patientCanSee, staffAccess } from '../../services/recordAccess'
import { statusText } from '../../components/patient/ApptCards'
import { joinCheck, doctorPrepView } from '../../services/readiness'
import { TODAY } from '../../utils/slots'

/* Online consultations — Phase 3B, WP-F.
   Before (waiting room: device preview, consent, connection), during (call stage, messages, documents,
   visit details) and after (summary and next steps), for the patient and the doctor.
   Everything is simulated: no camera, microphone, screen or network is accessed, and nothing is recorded.
   Lifecycle rules are unchanged from Phase 2B.2: a patient leaving the call changes nothing; only the
   doctor's "complete visit" control completes the visit (staffTransition → Completed). */

const L = (ar, en, a) => (ar ? a : en)
const initials = n => String(n || '').replace(/\(.*?\)/g, '').replace(/^(Dr\.|د\.)\s*/, '').trim().split(/\s+/).slice(0, 2).map(w => w[0] || '').join('').toUpperCase()
const cleanName = n => String(n || '').replace(/\s*\(.*?\)\s*/g, ' ').trim()
const fmtClock = sec => `${String(Math.floor(sec / 60)).padStart(2, '0')}:${String(sec % 60).padStart(2, '0')}`

// Phase 4: recording consent has three states, shown the same way on every screen with an icon and words
// (never colour alone): given, declined, or not yet provided. Only the patient can change it.
export const consentState = a => (a?.recordingConsent === 'Accepted' ? 'given' : a?.recordingConsent === 'Declined' ? 'declined' : 'pending')
const CONSENT_TXT = {
  given: ['Recording consent given', 'تم منح موافقة التسجيل'],
  declined: ['Recording declined', 'تم رفض التسجيل'],
  pending: ['Consent not yet provided', 'لم تُقدَّم الموافقة بعد']
}
const CONSENT_IC = { given: ShieldCheck, declined: ShieldOff, pending: Clock }
const consentText = (st, ar) => (ar ? CONSENT_TXT[st][1] : CONSENT_TXT[st][0])
function ConsentChip({ state, ar, className = '' }) {
  const I = CONSENT_IC[state]
  return (
    <span className={'tc-cons ' + className} data-state={state} data-testid="tc-consent-chip">
      <I size={14} aria-hidden="true" />{consentText(state, ar)}
    </span>
  )
}
// Recording status words (demo state). Nothing is ever recorded in this prototype.
const REC_TXT = {
  'Consent given (demo)': ['Consent given · nothing recorded (demo)', 'تمت الموافقة · لم يُسجَّل شيء (تجريبي)'],
  'Nothing captured (demo)': ['Consent given · nothing captured (demo)', 'تمت الموافقة · لم يُلتقط شيء (تجريبي)'],
  'Not recorded (consent declined)': ['Not recorded · consent declined', 'لم يُسجَّل · رُفضت الموافقة'],
  'Not recorded (no consent given)': ['Not recorded · no consent given', 'لم يُسجَّل · لم تُقدَّم موافقة'],
  Completed: ['Completed (sample record)', 'مكتمل (سجل نموذجي)'],
  Ready: ['Ready (sample record)', 'جاهز (سجل نموذجي)'],
  'Not Started': ['Not started', 'لم يبدأ']
}
const recLabel = (st, ar) => (st ? (REC_TXT[st] ? REC_TXT[st][ar ? 1 : 0] : st) : (ar ? 'لم يُسجَّل' : 'Not recorded'))

function DayLayers({ part }) {
  return (
    <div className="dp-layers head" aria-hidden="true">
      {['none', 'morning', 'afternoon', 'evening'].map(l => <i key={l} data-l={l} className={l === (part || 'none') ? 'on' : ''} />)}
    </div>
  )
}

export function TeleconsultHub({ role = 'patient' }) {
  const s = useDemo()
  const ar = s.lang === 'ar'
  const { patientId, staffId } = useCurrentUser()

  const mine = s.appointments.filter(a =>
    a.visit === 'Online' && (role === 'patient' ? a.patientId === patientId : a.doctorId === staffId)
  )
  const activeOrUpcoming = mine.filter(a => ['Confirmed', 'Checked In'].includes(a.status))
    .slice().sort((a, b) => (a.date + a.time).localeCompare(b.date + b.time))
  const completed = mine.filter(a => a.status === 'Completed')
  const [next, ...rest] = activeOrUpcoming

  const who = a => role === 'patient' ? cleanName(byId(doctors, a.doctorId)?.name) : cleanName(byId(patients, a.patientId)?.name)

  return (
    <Page
      title={L(ar, 'Video visits', 'الزيارات المرئية')}
      sub={L(ar, 'Workflow demo: no audio or video is captured or transmitted.', 'عرض لسير العمل: لا يُلتقط أو يُنقل أي صوت أو صورة.')}
    >
      <ScopeNote gap="DEC-15" title={L(ar, 'Prototype outside V1 scope', 'نموذج خارج نطاق الإصدار الأول')}>
        {L(ar,
          'Video consultations are excluded from MedMind V1. These screens demonstrate the planned flow on sample appointments. AI clinical documentation from consented consultation audio is also planned only: this demo captures no audio and runs no model.',
          'الاستشارات المرئية مستبعدة من الإصدار الأول. توضّح هذه الشاشات المسار المخطط على مواعيد نموذجية. كذلك التوثيق السريري بالذكاء الاصطناعي من صوت الاستشارة بموافقة المريض مخطط فقط: لا يلتقط هذا العرض أي صوت ولا يشغّل أي نموذج.')}
      </ScopeNote>

      {next ? (
        <section className="tc-next" data-daypart={dayPartOf(next.time) || undefined} data-testid="tc-next" aria-labelledby="tc-next-h">
          <DayLayers part={dayPartOf(next.time)} />
          <DaySky part={dayPartOf(next.time)} time={next.time} />
          <p className="tc-next-ey"><Video size={14} aria-hidden="true" />{L(ar, 'Next online visit', 'زيارتك المرئية القادمة')} · <span>{statusText(next.status, ar)}</span></p>
          <h2 id="tc-next-h">{who(next)}</h2>
          <p className="tc-next-meta">
            <span><CalendarClock size={14} aria-hidden="true" /> {fmtDate(next.date)} · <bdi className="mono">{fmt12(next.time)}</bdi> · {dayPartLabel(dayPartOf(next.time), ar)}</span>
            <span>{role === 'patient' ? `${byId(doctors, next.doctorId)?.title || ''} · ${specialtyLabel(next.specialty || '', ar)}` : `${L(ar, 'Patient', 'المريض')} ${next.patientId}`}</span>
            <span>{byId(providers, next.providerId)?.name} · <bdi className="mono">{next.encounter}</bdi></span>
          </p>
          <p className="tc-next-consent"><ConsentChip state={consentState(next)} ar={ar} className="on-dark" /></p>
          <div className="row">
            <Btn className="onfocus" to={`/${role}/teleconsult/room/${next.id}`}><Video size={16} aria-hidden="true" /><span>{L(ar, 'Enter Waiting Room', 'ادخل غرفة الانتظار')}</span></Btn>
            {role === 'doctor' && <Btn className="onfocus2" to={`/doctor/patients/${next.patientId}`}>{L(ar, 'Open Chart', 'افتح الملف')}</Btn>}
          </div>
        </section>
      ) : (
        <div className="card tc-empty">
          <span className="tc-empty-ic" aria-hidden="true"><Video size={26} /></span>
          <h3>{L(ar, 'No upcoming online consultations', 'لا توجد استشارات مرئية قادمة')}</h3>
          <p className="mu">{role === 'patient'
            ? L(ar, 'Online visits appear here once the front desk confirms them.', 'تظهر الزيارات المرئية هنا بعد أن يؤكدها مكتب الاستقبال.')
            : L(ar, 'Confirmed online visits on your schedule appear here.', 'تظهر هنا الزيارات المرئية المؤكدة في جدولك.')}</p>
          {role === 'patient' && <Btn to="/patient/book">{L(ar, 'Book Online Consultation', 'احجز استشارة مرئية')}</Btn>}
        </div>
      )}

      {rest.length > 0 && (
        <>
          <h2 className="tc-h2">{L(ar, 'Upcoming Online Sessions', 'الجلسات المرئية القادمة')}</h2>
          <div className="tc-list">
            {rest.map(a => (
              <article key={a.id} className="tc-item lift" data-daypart={dayPartOf(a.time) || undefined} data-testid="tc-item">
                <span className="tc-item-time"><bdi className="mono">{fmt12(a.time)}</bdi><small>{fmtDate(a.date)} · {dayPartLabel(dayPartOf(a.time), ar)}</small></span>
                <span className="tc-item-main">
                  <b>{who(a)}</b>
                  <span className="tc-item-tags"><span className="badge">{statusText(a.status, ar)}</span><ConsentChip state={consentState(a)} ar={ar} /></span>
                </span>
                <Btn o to={`/${role}/teleconsult/room/${a.id}`} className="tc-item-go"><Video size={15} aria-hidden="true" /><span>{L(ar, 'Waiting room', 'غرفة الانتظار')}</span></Btn>
              </article>
            ))}
          </div>
        </>
      )}

      <h2 className="tc-h2">{L(ar, 'Past Consultations & AI Reports', 'سجل الجلسات السابقة والتقارير')}</h2>
      {completed.length === 0 ? (
        <p className="mu">{L(ar, 'No completed online visits yet.', 'لا توجد زيارات مرئية مكتملة بعد.')}</p>
      ) : (
        <div className="card tw tc-past">
          <table className="cards">
            <thead>
              <tr>
                <th>{L(ar, 'Date', 'التاريخ')}</th>
                <th>{L(ar, 'Encounter', 'الزيارة')}</th>
                <th>{role === 'patient' ? L(ar, 'Doctor', 'الطبيب') : L(ar, 'Patient', 'المريض')}</th>
                <th>{L(ar, 'Recording', 'التسجيل')}</th>
                <th>{L(ar, 'AI documentation', 'التوثيق بالذكاء الاصطناعي')}</th>
                <th><span className="sr-only">{L(ar, 'Action', 'إجراء')}</span></th>
              </tr>
            </thead>
            <tbody>
              {completed.map(a => {
                // Patients see a note only once it is signed AND released; doctors see their own AI drafts.
                const rep = s.reports.find(r => r.encounter === a.encounter && originOf(r) === ORIGIN.AI &&
                  (role === 'patient' ? patientCanSee(r, a.patientId) : staffAccess(s, s.actor, r) === 'content'))
                return (
                  <tr key={a.id}>
                    <td data-label={L(ar, 'Date', 'التاريخ')}>{fmtDate(a.date)}</td>
                    <td data-label={L(ar, 'Encounter', 'الزيارة')}><b className="mono">{a.encounter}</b></td>
                    <td data-label={role === 'patient' ? L(ar, 'Doctor', 'الطبيب') : L(ar, 'Patient', 'المريض')}>{who(a)}</td>
                    <td data-label={L(ar, 'Recording', 'التسجيل')}><span className="badge">{recLabel(a.recordingStatus, ar)}</span></td>
                    <td data-label={L(ar, 'AI documentation', 'التوثيق بالذكاء الاصطناعي')}>
                      {rep ? (
                        <span className="badge ai" style={{ fontSize: 11 }}>
                          <Sparkles size={11} aria-hidden="true" />
                          <span>{role === 'patient' ? L(ar, 'Released by your doctor', 'أصدره طبيبك') : reportStatusLabel(rep.status, ar)} ({rep.confidenceScore ? `${rep.confidenceScore}% ${L(ar, 'illustrative', 'توضيحي')}` : L(ar, 'illustrative', 'توضيحي')})</span>
                        </span>
                      ) : (
                        <span className="mu">{role === 'patient' ? L(ar, 'Not released yet', 'لم يصدر بعد') : L(ar, 'Not generated', 'لم يُنشأ')}</span>
                      )}
                    </td>
                    <td className="tc-past-go">
                      {rep && (
                        <Btn o to={role === 'doctor' ? `/doctor/ai-reports/${rep.id}` : `/patient/reports/${rep.id}`}>
                          {L(ar, 'View Report', 'عرض التقرير')}
                        </Btn>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </Page>
  )
}

// Simulated problems a reviewer can switch on to see the failure states (nothing is measured).
const SIM = ['none', 'camera-blocked', 'weak', 'lost']
const SIM_LABEL = { none: ['No problem', 'بلا مشكلة'], 'camera-blocked': ['Camera blocked', 'الكاميرا محظورة'], weak: ['Weak connection', 'اتصال ضعيف'], lost: ['Connection lost', 'انقطاع الاتصال'] }

// Final phase (D-1): a module-level component. It used to be declared inside TeleconsultRoom, so every render
// (the call timer re-renders once a second) created a new component type, React remounted the <details>
// and it closed by itself about a second after being opened. Declared here, its identity is stable and its
// open/closed state survives timer ticks and new chat messages.
function SimControls({ inCall, sim, onSim, ar }) {
  return (
    <details className="tc-sim" data-testid="tc-sim">
      <summary><Info size={14} aria-hidden="true" />{L(ar, 'Demo controls · simulate a problem', 'أدوات العرض · محاكاة مشكلة')}</summary>
      <div className="tc-sim-row" role="radiogroup" aria-label={L(ar, 'Simulated problem', 'المشكلة المحاكاة')}>
        {SIM.filter(k => inCall || k !== 'lost').map(k => (
          <button key={k} type="button" role="radio" aria-checked={sim === k} className={'chip' + (sim === k ? ' on' : '')} onClick={() => onSim(k)}>{SIM_LABEL[k][ar ? 1 : 0]}</button>
        ))}
      </div>
      <p>{L(ar, 'These switch the screen into its error states. Nothing is measured.', 'تُظهر هذه حالات الخطأ في الشاشة. لا يُقاس أي شيء.')}</p>
    </details>
  )
}

export function TeleconsultRoom({ role = 'patient' }) {
  const { id } = useParams()
  const s = useDemo()
  const ar = s.lang === 'ar'
  const { patientId, staffId } = useCurrentUser()
  const appt = s.appointments.find(a => a.id === id)
  const doc = appt ? byId(doctors, appt.doctorId) : byId(doctors, staffId)
  const pat = appt ? byId(patients, appt.patientId) : byId(patients, patientId)

  // Stage: 'waiting' (before) | 'in_call' (during) | 'ended' (after)
  const [stage, setStage] = useState('waiting')
  const [endedBy, setEndedBy] = useState(null) // 'left' | 'completed'

  const [micOn, setMicOn] = useState(true)
  const [camOn, setCamOn] = useState(true)
  const [sim, setSim] = useState('none')
  // Consent lives on the shared appointment (only the patient changes it), so every screen shows the same state.
  const cState = consentState(appt)
  const consentAccepted = cState === 'given'

  const [sharing, setSharing] = useState(false)
  // On phones the call is full screen (portalled to <body>) and the side panel starts closed.
  const phoneQuery = '(max-width: 767px)'
  const [phone, setPhone] = useState(() => typeof window !== 'undefined' && window.matchMedia?.(phoneQuery).matches)
  useEffect(() => {
    const mq = window.matchMedia?.(phoneQuery)
    if (!mq) return undefined
    const on = () => setPhone(mq.matches)
    mq.addEventListener?.('change', on)
    return () => mq.removeEventListener?.('change', on)
  }, [])
  const [panel, setPanel] = useState(() => (typeof window !== 'undefined' && window.matchMedia?.('(max-width: 767px)').matches ? null : 'chat')) // 'chat' | 'docs' | 'visit' | null
  const [callDuration, setCallDuration] = useState(0)
  const [chatMessages, setChatMessages] = useState(() => [
    { from: 'system', text: L(ar, 'Demo session opened. No audio or video leaves this browser tab.', 'بدأت جلسة تجريبية. لا يغادر أي صوت أو صورة هذه الصفحة.') },
    { from: 'other', text: role === 'patient'
      ? L(ar, 'Good day. I can see your booking details — tell me how you are feeling today.', 'مرحبًا. أرى تفاصيل حجزك — أخبرني كيف تشعر اليوم.')
      : L(ar, 'Hello doctor, I am ready when you are.', 'مرحبًا دكتور، أنا جاهز عندما تكون جاهزًا.') }
  ])
  const [newMsg, setNewMsg] = useState('')
  const [rating, setRating] = useState(0)
  const chatEnd = useRef(null)

  useEffect(() => {
    if (stage !== 'in_call') return undefined
    const interval = setInterval(() => setCallDuration(prev => prev + 1), 1000)
    return () => clearInterval(interval)
  }, [stage])
  useEffect(() => { chatEnd.current?.scrollIntoView?.({ block: 'nearest' }) }, [chatMessages.length])

  // End of a demo call. No audio was captured, so no documentation pipeline runs (Phase 2A, Task F).
  // Only the doctor's "complete visit" ends the visit, through the lifecycle rules (own online visit,
  // Confirmed or Checked In → Completed). Leaving the room changes nothing (Phase 2B.2).
  const handleEndCall = () => {
    setStage('ended'); setEndedBy('completed'); setSharing(false)
    if (role === 'doctor' && appt) s.staffTransition(appt.id, 'Completed')
    if (consentAccepted) s.setRecordingStatus(appt?.id || id, 'Nothing captured (demo)')
  }
  const handleLeave = () => { setStage('ended'); setEndedBy('left'); setSharing(false) }

  const handleSendMessage = e => {
    e.preventDefault()
    if (!newMsg.trim()) return
    setChatMessages(prev => [...prev, { from: 'me', text: newMsg.trim() }])
    setNewMsg('')
  }

  if (!appt) {
    return (
      <div data-testid="room-closed">
        <Notice type="err">{L(ar, 'Appointment not found.', 'الموعد غير موجود.')} <Link to={`/${role}/teleconsult`}>{L(ar, 'Back to video visits', 'العودة إلى الزيارات المرئية')}</Link></Notice>
      </div>
    )
  }

  // Only the patient and doctor of this appointment can open its room, and only once it is confirmed
  // (a pending request is not a visit; cancelled and completed visits are closed). Phase 2B.2.
  const own = role === 'patient' ? appt.patientId === patientId : appt.doctorId === staffId
  const openable = ['Confirmed', 'Checked In'].includes(appt.status) && appt.visit === 'Online'
  if (!own || (!openable && stage === 'waiting')) {
    const why = !own
      ? L(ar, 'This visit is not one of your appointments.', 'هذه الزيارة ليست ضمن مواعيدك.')
      : appt.status === 'Pending'
        ? L(ar, 'The front desk has not confirmed this request yet, so there is no waiting room.', 'لم يؤكد مكتب الاستقبال هذا الطلب بعد، لذلك لا تتوفر غرفة انتظار.')
        : appt.status === 'Completed'
          ? L(ar, 'This visit has ended.', 'انتهت هذه الزيارة.')
          : appt.status === 'Cancelled'
            ? L(ar, 'This visit was cancelled.', 'أُلغيت هذه الزيارة.')
            : L(ar, 'There is no video room for this appointment.', 'لا تتوفر غرفة فيديو لهذا الموعد.')
    return (
      <div data-testid="room-closed">
        <Notice type={own ? '' : 'err'} title={L(ar, 'Video room not available', 'غرفة الفيديو غير متاحة')}>
          {why} <Link to={role === 'patient' ? '/patient/appointments' : '/doctor'}>{role === 'patient' ? L(ar, 'My appointments', 'مواعيدي') : L(ar, 'Today', 'اليوم')}</Link>
        </Notice>
      </div>
    )
  }

  const part = dayPartOf(appt.time)
  const other = role === 'patient' ? cleanName(doc?.name) : cleanName(pat?.name)
  const me = role === 'patient' ? cleanName(pat?.name) : cleanName(doc?.name)
  const camBlocked = sim === 'camera-blocked'
  const videoOn = camOn && !camBlocked
  const net = sim === 'weak' ? 'weak' : sim === 'lost' ? 'lost' : 'ok'
  const netLabel = { ok: L(ar, 'Connection stable', 'الاتصال مستقر'), weak: L(ar, 'Weak connection', 'اتصال ضعيف'), lost: L(ar, 'Connection lost', 'انقطع الاتصال') }[net]
  const myReports = role === 'patient' ? s.reports.filter(r => patientCanSee(r, appt.patientId)).slice(0, 4) : []
  // Final phase (§8): a REQUIRED advance payment set by the provider for this online visit must be done before the
  // patient joins. Derived from the visit's preparation record and the payment ledger; never blocks the doctor.
  const join = role === 'patient' ? joinCheck(appt, s, { today: TODAY }) : { ok: true }
  const docPrep = role === 'doctor' ? doctorPrepView(s, appt, s.actor, { today: TODAY }) : null

  // BEFORE — waiting room, device preview and consent
  if (stage === 'waiting') {
    const checks = [
      [Camera, L(ar, 'Camera', 'الكاميرا'), camBlocked ? 'err' : camOn ? 'ok' : 'off',
        camBlocked ? L(ar, 'Blocked by the browser (simulated). Allow camera access in the address bar, then try again.', 'محظورة من المتصفح (محاكاة). اسمح بالوصول إلى الكاميرا من شريط العنوان ثم أعد المحاولة.')
          : camOn ? L(ar, 'Ready (simulated preview)', 'جاهزة (معاينة محاكاة)') : L(ar, 'Off — you can join with audio only', 'متوقفة — يمكنك الانضمام بالصوت فقط')],
      [Mic, L(ar, 'Microphone', 'الميكروفون'), micOn ? 'ok' : 'off', micOn ? L(ar, 'Ready (simulated)', 'جاهز (محاكاة)') : L(ar, 'Muted — you can unmute in the call', 'مكتوم — يمكنك إلغاء الكتم أثناء المكالمة')],
      [Wifi, L(ar, 'Connection', 'الاتصال'), net === 'weak' ? 'warn' : 'ok', net === 'weak' ? L(ar, 'Weak (simulated). Video may pause to keep audio clear.', 'ضعيف (محاكاة). قد يتوقف الفيديو للحفاظ على وضوح الصوت.') : L(ar, 'Not measured in this demo', 'لا يُقاس في هذا العرض')]
    ]
    return (
      <Page
        title={L(ar, 'Waiting room', 'غرفة الانتظار')}
        sub={`${appt.encounter} · ${fmtDate(appt.date)} · ${fmt12(appt.time)}`}
      >
        <Crumbs items={[{ to: `/${role}/teleconsult`, l: L(ar, 'Video visits', 'الزيارات المرئية') }, { l: L(ar, 'Waiting room', 'غرفة الانتظار') }]} />
        <div className="tc-before" data-testid="tc-before">
          <section className="tc-preview-card" aria-labelledby="tc-dev-h">
            <h2 id="tc-dev-h" className="tc-card-h">{L(ar, 'Check your camera and microphone', 'تحقق من الكاميرا والميكروفون')}</h2>
            <div className="tc-preview" data-daypart={part || undefined}>
              <DayLayers part={part} />
              <span className="tc-sim-tag">{L(ar, 'Simulated preview · camera not accessed', 'معاينة محاكاة · لا وصول إلى الكاميرا')}</span>
              <div className="tc-self">
                {videoOn
                  ? <span className="tc-mono lg" aria-hidden="true">{initials(me)}</span>
                  : <span className="tc-off"><VideoOff size={26} aria-hidden="true" /><b>{camBlocked ? L(ar, 'Camera blocked', 'الكاميرا محظورة') : L(ar, 'Camera off', 'الكاميرا متوقفة')}</b></span>}
              </div>
              <div className="tc-preview-ctrls">
                <button type="button" className={'tc-ctl' + (micOn ? '' : ' off')} aria-pressed={!micOn} aria-label={micOn ? L(ar, 'Mute microphone', 'كتم الميكروفون') : L(ar, 'Unmute microphone', 'إلغاء كتم الميكروفون')} onClick={() => setMicOn(v => !v)}>{micOn ? <Mic size={18} /> : <MicOff size={18} />}</button>
                <button type="button" className={'tc-ctl' + (camOn ? '' : ' off')} aria-pressed={!camOn} aria-label={camOn ? L(ar, 'Turn camera off', 'إيقاف الكاميرا') : L(ar, 'Turn camera on', 'تشغيل الكاميرا')} onClick={() => setCamOn(v => !v)}>{camOn ? <Video size={18} /> : <VideoOff size={18} />}</button>
              </div>
            </div>
            <ul className="tc-checks">
              {checks.map(([I, n, st, d]) => (
                <li key={n} data-state={st}><span className="ic" aria-hidden="true"><I size={16} /></span><span><b>{n}</b><small>{d}</small></span></li>
              ))}
            </ul>
            <SimControls inCall={false} sim={sim} onSim={setSim} ar={ar} />
          </section>

          <section className="tc-join-card" aria-labelledby="tc-join-h">
            <p className="tc-join-ey">{role === 'patient' ? L(ar, 'Your doctor', 'طبيبك') : L(ar, 'Your patient', 'مريضك')}</p>
            <div className="tc-join-who">
              <span className="tc-mono" aria-hidden="true">{initials(other)}</span>
              <span><h2 id="tc-join-h">{other}</h2><small>{role === 'patient' ? `${doc?.title || ''} · ${specialtyLabel(appt.specialty || '', ar)}` : `${L(ar, 'Patient', 'المريض')} ${appt.patientId}`}</small></span>
            </div>
            <dl className="tc-facts">
              <div><dt>{L(ar, 'When', 'الموعد')}</dt><dd>{fmtDate(appt.date)} · <bdi className="mono">{fmt12(appt.time)}</bdi></dd></div>
              <div><dt>{L(ar, 'Where', 'المكان')}</dt><dd>{byId(providers, appt.providerId)?.name}</dd></div>
              <div><dt>{L(ar, 'Reason', 'السبب')}</dt><dd>{appt.symptoms || L(ar, 'Not given', 'غير محدد')}</dd></div>
            </dl>

            <div className="tc-consent">
              <p className="tc-consent-h"><ShieldCheck size={16} aria-hidden="true" />{L(ar, 'Session Recording & AI Consent', 'موافقة التسجيل والذكاء الاصطناعي')}</p>
              <p className="mu">{L(ar,
                'Recording a consultation would need the patient’s explicit consent under applicable data-protection law; this prototype’s compliance has not been assessed. This demo records nothing.',
                'تسجيل الاستشارة يحتاج إلى موافقة صريحة من المريض وفق قوانين حماية البيانات المعمول بها؛ ولم يُقيَّم امتثال هذا النموذج. هذا العرض لا يسجّل شيئًا.')}</p>
              <div className="tc-consent-now" aria-live="polite"><ConsentChip state={cState} ar={ar} /></div>
              {role === 'patient' ? (
                <>
                  <label className="tc-consent-box">
                    <input
                      type="checkbox"
                      checked={consentAccepted}
                      onChange={e => s.updateRecordingConsent(appt.id, e.target.checked ? 'Accepted' : 'Declined')}
                    />
                    <span><b>{L(ar, 'I grant informed consent', 'أمنح موافقتي المستنيرة')}</b> {L(ar, 'to the recording of this consultation for physician documentation and AI SOAP note generation. In this demo nothing is recorded.', 'على تسجيل هذه الاستشارة لتوثيق الطبيب وإنشاء ملاحظة SOAP بالذكاء الاصطناعي. لا يُسجَّل شيء في هذا العرض.')}</span>
                  </label>
                  {cState === 'pending' && (
                    <Btn type="button" o size="s" className="tc-decline" data-testid="tc-decline" onClick={() => s.updateRecordingConsent(appt.id, 'Declined')}>
                      <ShieldOff size={15} aria-hidden="true" />{L(ar, 'Decline recording', 'أرفض التسجيل')}
                    </Btn>
                  )}
                  <p className="tc-consent-state">{cState === 'given'
                    ? L(ar, 'You can withdraw consent before joining by unticking the box.', 'يمكنك سحب الموافقة قبل الانضمام بإلغاء تحديد المربع.')
                    : cState === 'declined'
                      ? L(ar, 'You declined recording. The visit goes ahead with nothing recorded; you can still change your mind before joining.', 'رفضت التسجيل. تتم الزيارة دون أي تسجيل، ويمكنك تغيير رأيك قبل الانضمام.')
                      : L(ar, 'Choose before joining. If you join without choosing, nothing is recorded.', 'اختر قبل الانضمام. إذا انضممت دون اختيار فلن يُسجَّل شيء.')}</p>
                </>
              ) : (
                // Consent is the patient's to give: the doctor sees its state and cannot grant it for them.
                <p className="tc-consent-box ro" data-testid="tc-consent-status">
                  <b>{L(ar, 'Patient consent', 'موافقة المريض')}:</b>{' '}
                  {cState === 'given' ? L(ar, 'given', 'ممنوحة') : cState === 'declined' ? L(ar, 'declined', 'مرفوضة') : L(ar, 'not provided yet', 'لم تُقدَّم بعد')}
                  {' · '}{L(ar, 'only the patient can change it.', 'المريض وحده يمكنه تغييرها.')}
                </p>
              )}
            </div>

            {!join.ok && (
              <Notice type="warn" title={L(ar, 'Advance payment needed before joining', 'يلزم الدفع المسبق قبل الانضمام')}>
                <span data-testid="tc-join-blocked">{L(ar, 'Your provider asks for the consultation fee in advance for online visits. Complete it under “Prepare for your visit”, then come back here.', 'يطلب مقدم الخدمة رسوم الاستشارة مسبقًا للزيارات عن بُعد. أكملها في «استعد لزيارتك» ثم عُد إلى هنا.')}</span>{' '}
                <Link to={`/patient/prepare/${appt.id}`} data-testid="tc-join-prepare">{L(ar, 'Prepare for your visit', 'استعد لزيارتك')}</Link>
              </Notice>
            )}
            {docPrep && docPrep.patientCanJoin === false && (
              <p className="tc-fine" data-testid="tc-patient-step">{L(ar, 'Your patient still has a required pre-visit step to finish before they can join.', 'ما زال لدى مريضك خطوة مطلوبة قبل الزيارة ليتمكن من الانضمام.')}</p>
            )}
            <button
              type="button"
              className="btn tc-join"
              disabled={!join.ok}
              aria-describedby={!join.ok ? 'tc-join-why' : undefined}
              onClick={() => {
                if (!joinCheck(appt, s, { today: TODAY }).ok && role === 'patient') return
                setStage('in_call')
                s.setRecordingStatus(appt.id, cState === 'given' ? 'Consent given (demo)' : cState === 'declined' ? 'Not recorded (consent declined)' : 'Not recorded (no consent given)')
              }}
            >
              <Video size={18} aria-hidden="true" />
              <span>{L(ar, 'Join video consultation room', 'انضم إلى غرفة الاستشارة المرئية')}</span>
            </button>
            {!join.ok && <span id="tc-join-why" className="sr-only">{L(ar, 'Joining opens after the required advance payment.', 'يُتاح الانضمام بعد الدفع المسبق المطلوب.')}</span>}
            <p className="tc-fine">{role === 'patient'
              ? L(ar, 'Leaving the call does not end your visit — your doctor completes it.', 'مغادرة المكالمة لا تنهي زيارتك — طبيبك هو من يُكملها.')
              : L(ar, 'You complete the visit from inside the call when you are done.', 'تُكمل الزيارة من داخل المكالمة عند الانتهاء.')}</p>
          </section>
        </div>
      </Page>
    )
  }

  // DURING — call stage
  if (stage === 'in_call') {
    const tabs = [['chat', MessageSquare, L(ar, 'Messages', 'الرسائل')], ['docs', FileText, L(ar, 'Documents', 'المستندات')], ['visit', Stethoscope, L(ar, 'Visit', 'الزيارة')]]
    const call = (
      <div className={'tc-call' + (panel ? ' with-panel' : '')} data-testid="tc-call" data-daypart={part || undefined} dir={ar ? 'rtl' : 'ltr'} lang={ar ? 'ar' : 'en'} role={phone ? 'dialog' : undefined} aria-modal={phone ? 'true' : undefined} aria-label={phone ? L(ar, 'Video call', 'مكالمة مرئية') : undefined}>
        <header className="tc-bar">
          <span className="tc-bar-who">
            <span className={'tc-net ' + net} aria-hidden="true" />
            <b>{other}</b><small className="mono">{appt.encounter}</small>
          </span>
          <span className="tc-bar-meta">
            <span className={'tc-pill net-' + net}>{net === 'lost' ? <WifiOff size={13} aria-hidden="true" /> : <Wifi size={13} aria-hidden="true" />}{netLabel}{sim !== 'none' && net !== 'ok' ? L(ar, ' (simulated)', ' (محاكاة)') : ''}</span>
            <span className="tc-pill consent" data-state={cState}>{(() => { const I = CONSENT_IC[cState]; return <I size={13} aria-hidden="true" /> })()}{cState === 'given' ? L(ar, 'Consent given · nothing recorded', 'تمت الموافقة · لا تسجيل') : cState === 'declined' ? L(ar, 'Recording declined · nothing recorded', 'رُفض التسجيل · لا تسجيل') : L(ar, 'No consent · nothing recorded', 'لا موافقة · لا تسجيل')}</span>
            <span className="tc-time mono" aria-label={L(ar, 'Call time', 'مدة المكالمة')}>{fmtClock(callDuration)}</span>
            <span className="tc-pill demo">{L(ar, 'Demo session', 'جلسة تجريبية')}</span>
          </span>
        </header>

        <div className="tc-body">
          <section className={'tc-stage' + (net === 'lost' ? ' is-lost' : '')} aria-label={L(ar, 'Call stage (simulated)', 'منطقة المكالمة (محاكاة)')}>
            <DayLayers part={part} />
            {sharing && <p className="tc-banner"><MonitorUp size={14} aria-hidden="true" />{L(ar, 'You are presenting (simulated). Nothing is shared.', 'أنت تعرض شاشتك (محاكاة). لا تتم مشاركة أي شيء.')}</p>}
            {net === 'weak' && <p className="tc-banner warn"><AlertTriangle size={14} aria-hidden="true" />{L(ar, 'Weak connection (simulated). Video paused to keep audio clear.', 'اتصال ضعيف (محاكاة). توقف الفيديو للحفاظ على وضوح الصوت.')}</p>}
            <div className="tc-remote">
              <span className={'tc-mono xl' + (net === 'weak' ? ' dim' : '')} aria-hidden="true">{initials(other)}</span>
              <b>{other}</b>
              <small>{L(ar, 'Demo session: no live media is streamed', 'جلسة تجريبية: لا يُبث أي وسائط حية')}</small>
            </div>
            <div className="tc-pip" aria-label={L(ar, 'Your video (simulated)', 'الفيديو الخاص بك (محاكاة)')}>
              {videoOn ? <span className="tc-mono" aria-hidden="true">{initials(me)}</span> : <VideoOff size={20} aria-hidden="true" />}
              <small>{L(ar, 'You', 'أنت')}{micOn ? '' : ' · ' + L(ar, 'muted', 'مكتوم')}</small>
            </div>
            {net === 'lost' && (
              <div className="tc-lost" role="alert">
                <WifiOff size={28} aria-hidden="true" />
                <b>{L(ar, 'Connection lost (simulated)', 'انقطع الاتصال (محاكاة)')}</b>
                <p>{L(ar, 'Your visit is still open. Reconnect, or leave and rejoin from the waiting room.', 'زيارتك ما زالت مفتوحة. أعد الاتصال، أو غادر وانضم مجددًا من غرفة الانتظار.')}</p>
                <div className="row">
                  <button type="button" className="btn onfocus" autoFocus onClick={() => setSim('none')}><RotateCcw size={16} aria-hidden="true" />{L(ar, 'Reconnect', 'أعد الاتصال')}</button>
                  <button type="button" className="btn onfocus2" onClick={handleLeave}>{L(ar, 'Leave', 'غادر')}</button>
                </div>
              </div>
            )}

            <div className="tc-ctrls" role="toolbar" aria-label={L(ar, 'Call controls', 'أدوات المكالمة')}>
              <button type="button" className={'video-btn ' + (micOn ? '' : 'danger')} onClick={() => setMicOn(v => !v)} aria-pressed={!micOn}
                title={micOn ? 'Mute microphone' : 'Unmute microphone'} aria-label={micOn ? L(ar, 'Mute microphone', 'كتم الميكروفون') : L(ar, 'Unmute microphone', 'إلغاء كتم الميكروفون')}>
                {micOn ? <Mic size={20} /> : <MicOff size={20} />}
              </button>
              <button type="button" className={'video-btn ' + (camOn ? '' : 'danger')} onClick={() => setCamOn(v => !v)} aria-pressed={!camOn}
                title={camOn ? 'Turn camera off' : 'Turn camera on'} aria-label={camOn ? L(ar, 'Turn camera off', 'إيقاف الكاميرا') : L(ar, 'Turn camera on', 'تشغيل الكاميرا')}>
                {camOn ? <Video size={20} /> : <VideoOff size={20} />}
              </button>
              <button type="button" className={'video-btn ' + (sharing ? 'active' : '')} onClick={() => setSharing(v => !v)} aria-pressed={sharing}
                title="Share screen" aria-label={L(ar, 'Present your screen (simulated)', 'اعرض شاشتك (محاكاة)')}>
                <MonitorUp size={20} />
              </button>
              <button type="button" className={'video-btn ' + (panel ? 'active' : '')} onClick={() => setPanel(p => (p ? null : 'chat'))} aria-pressed={!!panel}
                title="Toggle in-call chat" aria-label={L(ar, 'Show or hide the side panel', 'إظهار اللوحة الجانبية أو إخفاؤها')}>
                <MessageSquare size={20} />
              </button>
              {role === 'doctor' ? (
                <>
                  <button type="button" className="video-btn tc-leave" onClick={handleLeave} title="Leave without completing"
                    aria-label={L(ar, 'Leave the call without completing the visit', 'غادر المكالمة دون إكمال الزيارة')}>
                    <LogOut size={19} className="dir-icon" />
                  </button>
                  <button type="button" className="video-btn danger tc-end" onClick={handleEndCall} title="End Consultation"
                    aria-label={L(ar, 'End the call and complete the visit', 'أنهِ المكالمة وأكمل الزيارة')}>
                    <PhoneOff size={20} aria-hidden="true" /><span>{L(ar, 'Complete visit', 'أكمل الزيارة')}</span>
                  </button>
                </>
              ) : (
                <button type="button" className="video-btn danger tc-end" onClick={handleLeave} title="Leave the call"
                  aria-label={L(ar, 'Leave the call', 'غادر المكالمة')}>
                  <PhoneOff size={20} aria-hidden="true" /><span>{L(ar, 'Leave call', 'غادر المكالمة')}</span>
                </button>
              )}
            </div>
          </section>

          {panel && (
            <aside className="tc-panel" aria-label={L(ar, 'Call side panel', 'اللوحة الجانبية للمكالمة')}>
              <div className="tc-tabs" role="tablist">
                {tabs.map(([k, I, n]) => (
                  <button key={k} type="button" role="tab" aria-selected={panel === k} className={panel === k ? 'on' : ''} onClick={() => setPanel(k)}><I size={15} aria-hidden="true" />{n}</button>
                ))}
                <button type="button" className="tc-tabs-x" aria-label={L(ar, 'Close panel', 'أغلق اللوحة')} onClick={() => setPanel(null)}><X size={16} /></button>
              </div>

              {panel === 'chat' && (
                <div className="tc-chat">
                  <div className="tc-msgs" aria-live="polite">
                    {chatMessages.map((m, i) => (
                      <div key={i} className={'tc-msg ' + m.from}>
                        {m.from !== 'system' && <small>{m.from === 'me' ? L(ar, 'You', 'أنت') : other}</small>}
                        <p>{m.text}</p>
                      </div>
                    ))}
                    <span ref={chatEnd} />
                  </div>
                  <form onSubmit={handleSendMessage} className="tc-compose">
                    <input value={newMsg} onChange={e => setNewMsg(e.target.value)} aria-label={L(ar, 'Message in this call', 'رسالة في هذه المكالمة')} placeholder={L(ar, 'Type a message…', 'اكتب رسالة…')} />
                    <button className="btn" type="submit" disabled={!newMsg.trim()}>{L(ar, 'Send', 'إرسال')}</button>
                  </form>
                  <p className="tc-fine">{L(ar, 'Messages stay in this demo tab and are not saved.', 'تبقى الرسائل في هذه الصفحة التجريبية ولا تُحفظ.')}</p>
                </div>
              )}

              {panel === 'docs' && (
                <div className="tc-docs">
                  {role === 'patient' ? (
                    <>
                      <p className="mu">{L(ar, 'Your released reports, for reference during the visit. Only you can see this list; sharing into the call is not part of this demo.', 'تقاريرك الصادرة للرجوع إليها أثناء الزيارة. هذه القائمة مرئية لك فقط؛ ومشاركتها في المكالمة ليست جزءًا من هذا العرض.')}</p>
                      {myReports.length ? myReports.map(r => (
                        <div key={r.id} className="tc-doc"><span className="ic" aria-hidden="true"><FileText size={15} /></span><span><b>{r.name}</b><small>{r.date ? fmtDate(r.date) : ''}</small></span></div>
                      )) : <p className="mu">{L(ar, 'No released reports yet.', 'لا توجد تقارير صادرة بعد.')}</p>}
                    </>
                  ) : (
                    <>
                      <p className="mu">{L(ar, 'The patient’s chart opens in a new tab so the call keeps running.', 'يُفتح ملف المريض في علامة تبويب جديدة لتستمر المكالمة.')}</p>
                      <a className="btn o" href={`/doctor/patients/${appt.patientId}`} target="_blank" rel="noopener noreferrer"><FileText size={15} aria-hidden="true" />{L(ar, 'Patient chart (new tab)', 'ملف المريض (تبويب جديد)')}</a>
                    </>
                  )}
                </div>
              )}

              {panel === 'visit' && (
                <dl className="tc-facts in-panel">
                  <div><dt>{L(ar, 'Encounter', 'الزيارة')}</dt><dd className="mono">{appt.encounter}</dd></div>
                  <div><dt>{L(ar, 'Scheduled', 'الموعد')}</dt><dd>{fmtDate(appt.date)} · {fmt12(appt.time)}</dd></div>
                  <div><dt>{L(ar, 'Reason', 'السبب')}</dt><dd>{appt.symptoms || L(ar, 'Not given', 'غير محدد')}</dd></div>
                  <div><dt>{L(ar, 'Recording', 'التسجيل')}</dt><dd>{consentText(cState, ar)} · {L(ar, 'nothing is recorded in this demo', 'لا يُسجَّل شيء في هذا العرض')}</dd></div>
                  <div><dt>{L(ar, 'Ending', 'الإنهاء')}</dt><dd>{role === 'patient' ? L(ar, 'Leaving does not end the visit; your doctor completes it.', 'المغادرة لا تنهي الزيارة؛ طبيبك يُكملها.') : L(ar, '“Complete visit” ends the call and marks the visit completed.', '«أكمل الزيارة» ينهي المكالمة ويجعل الزيارة مكتملة.')}</dd></div>
                </dl>
              )}
              <SimControls inCall sim={sim} onSim={setSim} ar={ar} />
            </aside>
          )}
        </div>
      </div>
    )
    return phone ? createPortal(call, document.body) : call
  }

  // AFTER — summary and next steps
  const completedNow = endedBy === 'completed'
  const stillOpen = ['Confirmed', 'Checked In'].includes(s.appointments.find(a => a.id === appt.id)?.status)
  return (
    <Page
      title={completedNow && role === 'doctor' ? L(ar, 'Visit completed', 'اكتملت الزيارة') : L(ar, 'You left the call', 'غادرت المكالمة')}
      sub={`${L(ar, 'Call time', 'مدة المكالمة')} ${fmtClock(callDuration)} · ${appt.encounter}`}
    >
      <div className="tc-after" data-testid="tc-after" data-ended={endedBy}>
        <section className="tc-sum" data-daypart={part || undefined}>
          <DayLayers part={part} />
          <span className="tc-sum-ic" aria-hidden="true">{completedNow && role === 'doctor' ? <Check size={28} /> : <LogOut size={26} className="dir-icon" />}</span>
          <h2>{completedNow && role === 'doctor'
            ? L(ar, 'The visit is marked completed', 'تم تسجيل الزيارة كمكتملة')
            : role === 'patient' ? L(ar, 'Your visit is still with your doctor', 'زيارتك ما زالت لدى طبيبك') : L(ar, 'The visit is still open', 'الزيارة ما زالت مفتوحة')}</h2>
          <p>{completedNow && role === 'doctor'
            ? L(ar, 'The patient will see it under past visits. This was a demo session: no audio or video was transmitted or recorded.', 'سيراها المريض ضمن الزيارات السابقة. كانت هذه جلسة تجريبية: لم يُنقل أو يُسجَّل أي صوت أو صورة.')
            : role === 'patient'
              ? L(ar, `Leaving the call does not end the visit. ${other} completes it and any note appears in your reports only after it is released.`, `مغادرة المكالمة لا تنهي الزيارة. ${other} يُكملها، وتظهر أي ملاحظة في تقاريرك فقط بعد إصدارها.`)
              : L(ar, 'You left without completing. Rejoin from the waiting room, or complete it from your schedule.', 'غادرت دون إكمال. انضم مجددًا من غرفة الانتظار، أو أكملها من جدولك.')}</p>
          {stillOpen && <button type="button" className="btn onfocus" onClick={() => { setStage('waiting'); setEndedBy(null); setSim('none') }}><RotateCcw size={16} aria-hidden="true" />{L(ar, 'Rejoin the waiting room', 'عُد إلى غرفة الانتظار')}</button>}
        </section>

        {role === 'patient' && (
          <section className="card tc-rate" aria-labelledby="tc-rate-h">
            <h3 id="tc-rate-h">{L(ar, 'How was the call?', 'كيف كانت المكالمة؟')}</h3>
            <div className="tc-stars" role="radiogroup" aria-label={L(ar, 'Rating', 'التقييم')}>
              {[1, 2, 3, 4, 5].map(star => (
                <button key={star} type="button" role="radio" aria-checked={rating === star} aria-label={`${star} / 5`} onClick={() => setRating(star)}>
                  <Star size={24} fill={star <= rating ? '#BC5F35' : 'none'} stroke={star <= rating ? '#BC5F35' : '#B9AE9E'} aria-hidden="true" />
                </button>
              ))}
            </div>
            <p className="tc-fine">{rating ? L(ar, 'Thank you. Ratings stay in this demo and are not sent anywhere.', 'شكرًا لك. يبقى التقييم في هذا العرض ولا يُرسل إلى أي جهة.') : L(ar, 'Optional. Ratings are not sent anywhere in this demo.', 'اختياري. لا تُرسل التقييمات إلى أي جهة في هذا العرض.')}</p>
          </section>
        )}

        {consentAccepted ? (
          <section className="card tc-pipe" aria-labelledby="tc-pipe-h">
            <h3 id="tc-pipe-h"><Sparkles size={18} color="#A24C26" aria-hidden="true" /> {L(ar, 'AI clinical documentation (planned)', 'التوثيق السريري بالذكاء الاصطناعي (مخطط)')}</h3>
            <p className="mu">{L(ar, 'These steps are illustrative: nothing was captured during this demo call and no model was run.', 'هذه الخطوات توضيحية: لم يُلتقط أي شيء أثناء هذه المكالمة التجريبية ولم يُشغَّل أي نموذج.')}</p>
            <ol className="tc-steps">
              {[
                [L(ar, 'Audio capture (planned)', 'التقاط الصوت (مخطط)'), L(ar, 'Consented consultation audio would be taken from the call', 'سيُؤخذ صوت الاستشارة المُوافَق عليه من المكالمة')],
                [L(ar, 'Transcription (planned)', 'التفريغ النصي (مخطط)'), L(ar, 'Arabic and English speech would be converted to text for review', 'سيُحوَّل الكلام العربي والإنجليزي إلى نص للمراجعة')],
                [L(ar, 'Clinical information extraction (planned)', 'استخراج المعلومات السريرية (مخطط)'), L(ar, 'Key points would be organised into draft note sections', 'ستُنظَّم النقاط الرئيسية في أقسام مسودة الملاحظة')],
                [L(ar, 'Draft SOAP note for physician review (planned)', 'مسودة ملاحظة SOAP لمراجعة الطبيب (مخطط)'), L(ar, 'A draft would wait for the doctor to review, correct and approve', 'ستنتظر المسودة أن يراجعها الطبيب ويصححها ويعتمدها')]
              ].map(([h, d], i) => (
                <li key={h}><span className="n mono">{i + 1}</span><span><b>{h}</b><small>{d}</small></span><span className="badge">{L(ar, 'Illustrative · not run', 'توضيحي · لم يُشغَّل')}</span></li>
              ))}
            </ol>
            <div className="notice ai tc-pipe-foot">
              <span>{role === 'doctor'
                ? L(ar, 'No draft was created from this call. Sample AI drafts are available in AI reports to preview the review and approval flow.', 'لم تُنشأ أي مسودة من هذه المكالمة. تتوفر مسودات نموذجية في تقارير الذكاء الاصطناعي لمعاينة مسار المراجعة والاعتماد.')
                : L(ar, 'No draft was created from this call. In the full product, a note appears in your reports only after your doctor approves it.', 'لم تُنشأ أي مسودة من هذه المكالمة. في المنتج الكامل تظهر الملاحظة في تقاريرك فقط بعد أن يعتمدها طبيبك.')}</span>
              <Btn to={role === 'doctor' ? '/doctor/ai-reports' : '/patient/reports'}>{role === 'doctor' ? L(ar, 'Open sample AI drafts', 'افتح المسودات النموذجية') : L(ar, 'My reports', 'تقاريري')}</Btn>
            </div>
          </section>
        ) : (
          <div className="notice">{L(ar, 'Recording consent was declined for this consultation. No AI transcription or automated SOAP note was generated.', 'رُفضت موافقة التسجيل لهذه الاستشارة. لم يُنشأ أي تفريغ نصي أو ملاحظة SOAP آلية.')}</div>
        )}

        <div className="row tc-after-links">
          {role === 'doctor' && <Btn to={`/doctor/patients/${appt.patientId}`}>{L(ar, 'Write the visit note', 'اكتب ملاحظة الزيارة')}</Btn>}
          <Btn o={role === 'doctor'} to={`/${role}/teleconsult`}>{L(ar, 'Back to video visits', 'العودة إلى الزيارات المرئية')}</Btn>
          <Btn o to={role === 'patient' ? '/patient/appointments' : '/doctor'}>{role === 'patient' ? L(ar, 'My appointments', 'مواعيدي') : L(ar, 'Today', 'اليوم')}</Btn>
        </div>
      </div>
    </Page>
  )
}
