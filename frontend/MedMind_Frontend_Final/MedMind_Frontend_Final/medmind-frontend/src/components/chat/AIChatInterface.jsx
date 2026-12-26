import { useState, useRef, useEffect } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  Send, Mic, Paperclip, Calendar, Search, FileText, ArrowRight, AlertTriangle, LifeBuoy, X,
  Plus, History, Trash2, Video, Upload, MessageSquare, Info, ChevronRight, Sunrise, Sun, Moon, HeartPulse
} from 'lucide-react'
import { useDemo } from '../../context/DemoContext'
import { providers, doctors, byId, GOVERNORATES } from '../../data/mockProviders'
import { patients } from '../../data/mockPatients'
import useCurrentUser from '../../hooks/useCurrentUser'
import useMedia from '../../hooks/useMedia'
import { Btn, Badge, Notice, Confirm, useDialogFocus } from '../common/ui'
import Ember from '../common/Ember'
import { fmtDate } from '../../utils/format'
import { TODAY } from '../../utils/slots'
import { releasedResults } from '../../services/recordAccess'
import { mergeOrgs } from '../../utils/orgs'
import { getAssistantReply } from '../../services/assistantService'
import {
  ESC_TOPICS, NOTE_MAX, ESC_BADGE, ESC_STATUS, topicLabel, statusLabel,
  findActiveEscalation, escalationsForPatient, localStamp
} from '../../services/escalationService'
import { conversationsOf, newConversationId, titleFrom, historyGroup } from '../../services/conversationService'
import { dayPartOf } from '../../utils/dayPart'

// Phase 2A: the chat renders replies from the mock assistant service (services/assistantService.js).
// The service decides WHAT to say; this component only renders the reply shape, so a future AI
// integration can replace getAssistantReply() without rewriting the interface.
//
// Phase 3B: the assistant becomes a workspace — conversation history (web: left column; phones: a sheet),
// the conversation with the ember mark, and a context column with the patient's next visit, released
// reports, booking requests and front-desk requests. History is local demo state owned by the signed-in
// patient (services/conversationService, DemoContext.saveConversation); nothing is stored on a server.
// Every Phase 2A rule is unchanged: no invented values, the honest fallback, emergency guidance without a
// triage claim and never a front-desk request for an emergency, one active request per provider.

const clock = () => new Date().toLocaleTimeString('en-US', { hour12: false, hour: '2-digit', minute: '2-digit' })
const mmss = n => `${String(Math.floor(n / 60)).padStart(2, '0')}:${String(n % 60).padStart(2, '0')}`
const ACTIVE_APPT = ['Confirmed', 'Checked In', 'Pending']
const DP_ICON = { morning: Sunrise, afternoon: Sun, evening: Moon }

function HistorySheet({ label, onClose, children, className = '' }) {
  const ref = useDialogFocus(onClose)
  return (
    <div className="modal-overlay sheet-overlay" onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}>
      <div ref={ref} className={'sheet ' + className} role="dialog" aria-modal="true" aria-label={label}>
        <div className="grabber" aria-hidden="true" />
        {children}
      </div>
    </div>
  )
}

// Front-desk request status card inside the chat (module level: stable identity across renders — final phase code review).
function EscCard({ refId, escalations, lang }) {
  const L = (en, a) => (lang === 'ar' ? a : en)
  const e = (escalations || []).find(x => x.ref === refId)
  if (!e) return null
  return (
    <div className="card asst-esc" data-testid="esc-status">
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
        <b style={{ fontSize: 13 }}><bdi className="mono">{e.ref}</bdi> · {e.providerName}</b>
        <Badge className={ESC_BADGE[e.status]}>{statusLabel(e.status, lang)}</Badge>
      </div>
      <span className="mu" style={{ fontSize: 12 }}>
        {topicLabel(e.topic, lang)}
        {e.assignee && e.status !== ESC_STATUS.RESOLVED && <> · {L('Assigned to', 'أُسند إلى')} {e.assignee.name}</>}
      </span>
      {e.resolution && (
        <span style={{ fontSize: 12 }}>
          <b>{L('Front-desk reply (demo):', 'رد مكتب الاستقبال (تجريبي):')}</b> {e.resolution.note}
        </span>
      )}
    </div>
  )
}

export default function AIChatInterface() {
  const s = useDemo()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const chatEndRef = useRef(null)
  const listRef = useRef(null)
  const mounted = useRef(true)
  const submitting = useRef(false)

  const { patientId } = useCurrentUser()
  const me = (s.patients || []).find(p => p.id === patientId) || patients.find(p => p.id === patientId) || { name: s.user?.name || 'Patient' }
  const firstName = (me.name || '').split(' ')[0]

  // Providers the patient is registered with — the only queues a request can go to.
  const myProviders = (me.orgIds || []).map(id => byId(providers, id)).filter(Boolean)
  const myAppts = s.appointments
    .filter(a => a.patientId === patientId && ACTIVE_APPT.includes(a.status) && String(a.date) >= TODAY)
    .sort((a, b) => (String(a.date) + a.time).localeCompare(String(b.date) + b.time))
  const nextAppt = myAppts[0]
  const pendingCount = myAppts.filter(a => a.status === 'Pending').length
  const defaultTenant = (nextAppt && myProviders.some(p => p.id === nextAppt.providerId) ? nextAppt.providerId : myProviders[0]?.id) || ''
  const released = releasedResults(s, patientId).sort((a, b) => String(b.date).localeCompare(String(a.date)))

  const myEscalations = escalationsForPatient(s.escalations || [], patientId)
  const activeEsc = findActiveEscalation(s.escalations || [], patientId, null)
  const history = conversationsOf(s.conversations, patientId)

  const greetingMsg = () => ({
    id: 1,
    sender: 'ai',
    time: clock(),
    text: ar
      ? `أهلاً ${firstName}. أنا المساعد التجريبي في MedMind. يمكنني تكرار ما تذكره تقاريرك الصادرة، وعرض مواعيدك القادمة، ومساعدتك في البحث عن رعاية، وبدء طلب حجز، أو إرسال طلب إلى مكتب الاستقبال. لا أقدّم نصائح طبية.`
      : `Hello ${firstName}. I'm the MedMind demo assistant. I can repeat what your released reports say, list your upcoming appointments, help you find care, start a booking request, or send a request to the front desk. I can't give medical advice.`,
    actions: []
  })

  const [messages, setMessages] = useState(() => [greetingMsg()])
  const [conv, setConv] = useState(null) // { id, title, createdAt } once the first question is sent
  const [inputTxt, setInputTxt] = useState('')
  const [isTyping, setIsTyping] = useState(false)
  const [isRecordingVoice, setIsRecordingVoice] = useState(false)
  const [recordingSeconds, setRecordingSeconds] = useState(0)
  const [attachedFile, setAttachedFile] = useState(null)
  const [escForm, setEscForm] = useState(null) // { msgId, tenantId, topic, note }
  const [usedEscMsgs, setUsedEscMsgs] = useState([])
  const [histOpen, setHistOpen] = useState(false)
  const [confirmClear, setConfirmClear] = useState(false)
  const [restored, setRestored] = useState('')
  // Phase 4: below 1180 px the context cards move into a "Your care" sheet, so on tablets and phones the
  // conversation is the whole workspace instead of sitting above a long column of cards.
  const narrow = useMedia('(max-width: 1179px)')
  const [ctxOpen, setCtxOpen] = useState(false)
  const inputRef = useRef(null)

  useEffect(() => () => { mounted.current = false }, [])

  // Phase 4: keep the composer above an on-screen keyboard. Where the browser resizes the layout for the
  // keyboard (viewport meta interactive-widget=resizes-content), the gap below is 0; where it only shrinks
  // the visual viewport (iOS Safari), the gap is published as --asst-kb and the phone workspace shrinks by it.
  useEffect(() => {
    const vv = window.visualViewport
    if (!vv) return undefined
    const root = document.documentElement
    const sync = () => {
      const typing = document.activeElement === inputRef.current
      const gap = typing ? Math.max(0, Math.round(window.innerHeight - vv.height - vv.offsetTop)) : 0
      root.style.setProperty('--asst-kb', gap + 'px')
    }
    vv.addEventListener('resize', sync)
    vv.addEventListener('scroll', sync)
    document.addEventListener('focusin', sync)
    document.addEventListener('focusout', sync)
    return () => {
      vv.removeEventListener('resize', sync); vv.removeEventListener('scroll', sync)
      document.removeEventListener('focusin', sync); document.removeEventListener('focusout', sync)
      root.style.removeProperty('--asst-kb')
    }
  }, [])

  useEffect(() => {
    let timer = null
    if (isRecordingVoice) timer = setInterval(() => setRecordingSeconds(n => n + 1), 1000)
    else setRecordingSeconds(0)
    return () => clearInterval(timer)
  }, [isRecordingVoice])

  // Keep the newest message in view inside the conversation (not the whole page).
  useEffect(() => {
    const el = listRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [messages, isTyping, escForm])

  // Save the open conversation to local demo history whenever it changes (owned by this patient).
  useEffect(() => {
    if (!conv) return
    s.saveConversation({ ...conv, updatedAt: new Date().toISOString(), messages, usedEsc: usedEscMsgs })
  }, [messages, usedEscMsgs]) // eslint-disable-line react-hooks/exhaustive-deps

  const pushAi = msg => setMessages(prev => [...prev, { id: Date.now() + Math.random(), sender: 'ai', time: clock(), actions: [], ...msg }])

  const handleSend = textToSend => {
    const q = (textToSend || inputTxt).trim()
    if (!q || isTyping) return
    const attachment = attachedFile
    if (!conv) setConv({ id: newConversationId(), title: titleFrom(q), createdAt: new Date().toISOString() })
    setRestored('')
    setMessages(prev => [...prev, { id: Date.now(), sender: 'user', time: clock(), text: q, attachment }])
    setInputTxt('')
    setAttachedFile(null)
    setIsTyping(true)

    const ctx = {
      lang: s.lang,
      patient: me,
      // Only released provider results (services/recordAccess) — never drafts, "Reviewed" results or uploads.
      reports: releasedResults(s, patientId),
      appointments: s.appointments.filter(a => a.patientId === patientId),
      doctors: doctors.filter(d => s.doctorEdits?.[d.id]?.status !== 'Inactive'),
      // Suspended providers are not suggested (same rule as Find care).
      providers: mergeOrgs(providers, s).filter(o => o.status === 'Active'),
      governorates: GOVERNORATES,
      today: TODAY,
      openEscalation: activeEsc ? { ref: activeEsc.ref, status: statusLabel(activeEsc.status, s.lang) } : null,
      attachment: !!attachment
    }

    getAssistantReply(q, ctx).then(reply => {
      if (!mounted.current) return
      pushAi({ text: reply.text, actions: reply.actions || [], emergency: !!reply.emergency, attachmentNote: reply.attachmentNote, intent: reply.intent })
      setIsTyping(false)
    })
  }

  const startNew = () => {
    if (isTyping) return
    setConv(null); setMessages([greetingMsg()]); setUsedEscMsgs([]); setEscForm(null); setAttachedFile(null); setInputTxt(''); setRestored(''); setHistOpen(false)
  }
  const openConversation = c => {
    if (isTyping) return
    setConv({ id: c.id, title: c.title, createdAt: c.createdAt })
    setMessages(c.messages?.length ? c.messages : [greetingMsg()])
    setUsedEscMsgs(c.usedEsc || [])
    setEscForm(null); setAttachedFile(null); setInputTxt(''); setHistOpen(false)
    setRestored(c.title)
  }
  const removeConversation = c => {
    s.deleteConversation(c.id)
    if (conv?.id === c.id) startNew()
  }

  const openEscForm = (msg) => {
    if (activeEsc) {
      pushAi({ text: L(`You already have an open front-desk request (${activeEsc.ref}). I didn't create another one.`, `لديك بالفعل طلب مفتوح لمكتب الاستقبال (${activeEsc.ref}). لم أنشئ طلبًا آخر.`), escalationRef: activeEsc.ref })
      setUsedEscMsgs(u => [...u, msg.id])
      return
    }
    const topic = msg.intent === 'fallback' ? 'unanswered' : msg.intent === 'booking' || msg.intent === 'appointments' ? 'booking' : 'other'
    setEscForm({ msgId: msg.id, tenantId: defaultTenant, topic, note: '' })
  }

  // A starter question from an in-app link (/patient/assistant?ask=…, e.g. the home "Ask MedMind" card):
  // sent once as if typed, then removed from the address so a reload does not repeat it.
  const [params, setParams] = useSearchParams()
  const askedRef = useRef(false)
  useEffect(() => {
    const q = (params.get('ask') || '').trim()
    if (!q || askedRef.current) return
    askedRef.current = true
    const rest = new URLSearchParams(params); rest.delete('ask'); setParams(rest, { replace: true })
    handleSend(q.slice(0, 300))
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const submitEscalation = e => {
    e.preventDefault()
    if (!escForm || submitting.current) return // repeated clicks / double submit guard
    submitting.current = true
    const provider = byId(providers, escForm.tenantId)
    const res = s.createEscalation({
      patientId,
      patientName: me.name,
      tenantId: escForm.tenantId,
      providerName: provider?.name,
      topic: escForm.topic,
      note: escForm.note,
      lang: s.lang
    })
    setUsedEscMsgs(u => [...u, escForm.msgId])
    setEscForm(null)
    if (res.ok) {
      pushAi({
        text: L(
          `Your request ${res.record.ref} was added to the demo front-desk queue for ${res.record.providerName}. Status: Open. In this demo no message, call or notification is sent — the status below updates when the front desk works on it in the Reception portal.`,
          `تمت إضافة طلبك ${res.record.ref} إلى قائمة مكتب الاستقبال التجريبية لدى ${res.record.providerName}. الحالة: مفتوح. في هذا العرض التجريبي لا تُرسل أي رسالة أو مكالمة أو إشعار — تتحدّث الحالة أدناه عندما يعمل مكتب الاستقبال على الطلب من بوابة الاستقبال.`
        ),
        escalationRef: res.record.ref
      })
    } else if (res.duplicate) {
      pushAi({ text: L(`You already have an open request for this provider (${res.record.ref}). I didn't create another one.`, `لديك بالفعل طلب مفتوح لدى مقدم الخدمة هذا (${res.record.ref}). لم أنشئ طلبًا آخر.`), escalationRef: res.record.ref })
    } else {
      pushAi({ text: L("I couldn't add the request because your provider couldn't be identified in the demo record. Please contact the provider's front desk directly.", 'تعذّرت إضافة الطلب لأنه لم يمكن تحديد مقدم الخدمة في السجل التجريبي. يرجى التواصل مع مكتب الاستقبال مباشرة.') })
    }
    // Released on the next tick so a burst of clicks on the same render cannot submit twice.
    setTimeout(() => { submitting.current = false }, 0)
  }

  const handleVoiceSimulate = () => {
    if (isRecordingVoice) {
      setIsRecordingVoice(false)
      // Demo only: no audio is captured; a sample question is inserted instead of a transcription.
      handleSend(L('What does my latest released report say?', 'ماذا يذكر آخر تقرير صادر لي؟'))
    } else {
      setIsRecordingVoice(true)
    }
  }

  const handleMockAttachment = () => setAttachedFile({ name: 'sample-document.pdf', size: L('demo file — not uploaded', 'ملف تجريبي — لم يُرفع') })

  const groupName = g => g === 'today' ? L('Today', 'اليوم') : g === 'week' ? L('Earlier this week', 'في وقت سابق هذا الأسبوع') : L('Older', 'أقدم')
  const historyList = (
    <div className="asst-hist-in">
      <Btn type="button" full onClick={startNew} disabled={isTyping} data-testid="conv-new">
        <Plus size={16} aria-hidden="true" />{L('New conversation', 'محادثة جديدة')}
      </Btn>
      {history.length === 0 ? (
        <div className="asst-hist-empty" data-testid="conv-empty">
          <MessageSquare size={20} aria-hidden="true" />
          <p>{L('No saved conversations yet. Questions you ask are kept in this browser only, for this demo patient.', 'لا توجد محادثات محفوظة بعد. تُحفظ أسئلتك في هذا المتصفح فقط، لهذا المريض التجريبي.')}</p>
        </div>
      ) : (
        <>
          {['today', 'week', 'older'].map(g => {
            const items = history.filter(c => historyGroup(c.updatedAt, TODAY) === g)
            if (!items.length) return null
            return (
              <div key={g} className="asst-hist-group">
                <p className="asst-hist-h">{groupName(g)}</p>
                <ul>
                  {items.map(c => (
                    <li key={c.id} className={conv?.id === c.id ? 'cur' : ''} data-testid="conv-item">
                      <button type="button" className="asst-hist-open" onClick={() => openConversation(c)} aria-current={conv?.id === c.id ? 'true' : undefined} disabled={isTyping}>
                        <span className="t">{c.title}</span>
                        <span className="m"><bdi className="mono">{localStamp(c.updatedAt).time}</bdi> · {(() => { const n = c.messages?.filter(m => m.sender === 'user').length || 0; return ar ? `${n} ${n === 1 ? 'سؤال' : 'أسئلة'}` : `${n} ${n === 1 ? 'question' : 'questions'}` })()}</span>
                      </button>
                      <button type="button" className="asst-hist-del" onClick={() => removeConversation(c)} aria-label={L(`Delete conversation: ${c.title}`, `حذف المحادثة: ${c.title}`)} title={L('Delete', 'حذف')} data-testid="conv-delete">
                        <Trash2 size={15} aria-hidden="true" />
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )
          })}
          <button type="button" className="asst-hist-clear" onClick={() => setConfirmClear(true)} data-testid="conv-clear">{L('Clear history', 'مسح السجل')}</button>
        </>
      )}
      <p className="asst-hist-note">{L('Stored only in this browser’s demo data. Reset demo data removes it.', 'محفوظة فقط في بيانات العرض في هذا المتصفح. تُحذف عند إعادة ضبط بيانات العرض.')}</p>
    </div>
  )

  const nextPart = nextAppt ? dayPartOf(nextAppt.time) : null
  const NextIcon = DP_ICON[nextPart] || Calendar

  const started = messages.some(m => m.sender === 'user')
  const suggestions = [
    L('What does my latest CBC report say?', 'ماذا يذكر تقرير صورة الدم (CBC) الأخير؟'),
    L('Find care in Giza', 'ابحث عن رعاية في الجيزة'),
    L('Book an appointment', 'أريد حجز موعد جديد'),
    L('What medications are in my record?', 'ما هي الأدوية المسجلة بملفي؟'),
    L('Ask the front desk for help', 'تحويل لموظف الاستقبال')
  ]
  const starters = [
    [FileText, suggestions[0]],
    [Calendar, L('When is my next visit?', 'متى زيارتي القادمة؟')],
    [Search, suggestions[1]],
    [LifeBuoy, suggestions[4]]
  ]

  // Context cards (next visit, released reports, front-desk requests, shortcuts) — one definition, shown in
  // the web column (≥ 1180 px) or in the "Your care" sheet (narrower screens).
  const ctxCards = (
    <>
      <section className="card asst-ctx-card" data-daypart={nextPart || 'none'}>
        <h2 className="asst-col-h"><NextIcon size={16} aria-hidden="true" />{L('Next visit', 'الزيارة القادمة')}</h2>
        {nextAppt ? (
          <>
            <p className="asst-ctx-big"><bdi>{fmtDate(nextAppt.date)}</bdi> · <bdi className="mono">{nextAppt.time}</bdi></p>
            <p className="mu" style={{ fontSize: 13 }}>
              {nextAppt.doctorId ? byId(doctors, nextAppt.doctorId)?.name : nextAppt.serviceName}
              {nextAppt.status === 'Pending' ? L(' · requested, not confirmed yet', ' · مطلوب، لم يُؤكَّد بعد') : ''}
            </p>
            <button type="button" className="asst-ask" onClick={() => handleSend(L('show my appointments', 'اعرض مواعيدي'))} disabled={isTyping}>
              <Ember size="s" />{L('Ask about my appointments', 'اسأل عن مواعيدي')}
            </button>
          </>
        ) : (
          <p className="mu" style={{ fontSize: 13 }}>{L('No upcoming visits.', 'لا توجد زيارات قادمة.')} <Link to="/patient/book">{L('Book a visit', 'احجز موعدًا')}</Link></p>
        )}
        {pendingCount > 0 && <p className="asst-ctx-note">{ar ? `${pendingCount} طلب حجز بانتظار مكتب الاستقبال` : `${pendingCount} booking ${pendingCount === 1 ? 'request' : 'requests'} waiting for the front desk`}</p>}
      </section>

      <section className="card asst-ctx-card">
        <h2 className="asst-col-h"><FileText size={16} aria-hidden="true" />{L('Released reports', 'التقارير الصادرة')}</h2>
        {released.length === 0 ? (
          <p className="mu" style={{ fontSize: 13 }}>{L('No released reports yet. Results appear after the lab or doctor releases them.', 'لا توجد تقارير صادرة بعد. تظهر النتائج بعد أن يصدرها المختبر أو الطبيب.')}</p>
        ) : (
          <ul className="asst-ctx-list">
            {released.slice(0, 3).map(r => (
              <li key={r.id}><Link to={`/patient/reports/${r.id}`}><span>{r.name}</span><ChevronRight size={15} className="dir-icon" aria-hidden="true" /></Link></li>
            ))}
          </ul>
        )}
        {released.length > 0 && (
          <button type="button" className="asst-ask" onClick={() => handleSend(L('What does my latest released report say?', 'ماذا يذكر آخر تقرير صادر لي؟'))} disabled={isTyping}>
            <Ember size="s" />{L('Ask what my latest report says', 'اسأل عمّا يذكره آخر تقرير')}
          </button>
        )}
      </section>

      {/* Patient-side status of front-desk requests (live from the shared demo queue) */}
      <section className="card asst-ctx-card" aria-labelledby="my-esc-h" data-testid="my-escalations">
        <h2 id="my-esc-h" className="asst-col-h"><LifeBuoy size={16} aria-hidden="true" />{L('Your front-desk requests', 'طلباتك لمكتب الاستقبال')}</h2>
        <p className="mu" style={{ fontSize: 12, margin: '0 0 8px' }}>
          {L('Demo queue only — no message or notification is sent. Status changes when the front desk works on a request in the Reception portal.', 'قائمة تجريبية فقط — لا تُرسل رسائل أو إشعارات. تتغيّر الحالة عندما يعمل مكتب الاستقبال على الطلب من بوابة الاستقبال.')}
        </p>
        {myEscalations.length === 0 ? (
          <p className="mu" style={{ fontSize: 13, margin: 0 }}>{L('You have no front-desk requests.', 'لا توجد لديك طلبات لمكتب الاستقبال.')}</p>
        ) : (
          <ul className="asst-esc-list">
            {myEscalations.map(e => (
              <li key={e.ref} data-testid="my-esc-row">
                <span style={{ fontSize: 13, minWidth: 0 }}>
                  <bdi className="mono">{e.ref}</bdi> · {e.providerName} · {topicLabel(e.topic, s.lang)}
                  <span className="mu"> · {fmtDate(localStamp(e.createdAt).date)} {localStamp(e.createdAt).time}</span>
                  {e.resolution && <span className="mu" style={{ display: 'block', fontSize: 12 }}>{L('Reply:', 'الرد:')} {e.resolution.note}</span>}
                </span>
                <Badge className={ESC_BADGE[e.status]}>{statusLabel(e.status, s.lang)}</Badge>
              </li>
            ))}
          </ul>
        )}
      </section>

      <nav className="asst-go" aria-label={L('Go to', 'انتقل إلى')}>
        <Link to="/patient/find-care"><Search size={17} aria-hidden="true" /><span>{L('Find care', 'ابحث عن رعاية')}</span></Link>
        <Link to="/patient/book"><Calendar size={17} aria-hidden="true" /><span>{L('Book a visit', 'احجز زيارة')}</span></Link>
        <Link to="/patient/reports"><Upload size={17} aria-hidden="true" /><span>{L('Upload a report', 'رفع تقرير')}</span></Link>
        <Link to="/patient/teleconsult"><Video size={17} aria-hidden="true" /><span>{L('Video visits', 'الزيارات المرئية')}</span></Link>
      </nav>
    </>
  )

  return (
    <div className="asst" data-testid="assistant-workspace">
      {/* History — web column */}
      <aside className="asst-hist card" aria-label={L('Conversation history', 'سجل المحادثات')}>
        <h2 className="asst-col-h"><History size={16} aria-hidden="true" />{L('Conversations', 'المحادثات')}</h2>
        {historyList}
      </aside>

      {/* Conversation */}
      <section className="asst-conv card" aria-label={L('Conversation with the demo assistant', 'محادثة مع المساعد التجريبي')}>
        <header className="asst-head">
          <Ember size="l" think={isTyping} />
          <div className="asst-head-t">
            <h2>{L('MedMind assistant', 'مساعد MedMind')}</h2>
            <p><span className="badge ai">{L('Demo', 'تجريبي')}</span><span className="asst-conv-t">{conv ? conv.title : L('New conversation', 'محادثة جديدة')}</span></p>
          </div>
          <div className="asst-head-a">
            <button type="button" className="icon-btn asst-hist-btn" onClick={() => setHistOpen(true)} aria-haspopup="dialog" data-testid="conv-history-btn"
              aria-label={history.length ? L(`Conversation history, ${history.length} saved`, `سجل المحادثات، ${history.length} محفوظة`) : L('Conversation history', 'سجل المحادثات')} title={L('Conversation history', 'سجل المحادثات')}>
              <History size={18} aria-hidden="true" />
              {history.length > 0 && <span className="asst-count" aria-hidden="true">{history.length > 9 ? '9+' : history.length}</span>}
            </button>
            {narrow && (
              <button type="button" className="icon-btn asst-ctx-btn" onClick={() => setCtxOpen(true)} aria-haspopup="dialog" data-testid="asst-ctx-btn"
                aria-label={L('Your care: next visit, reports and requests', 'رعايتك: الزيارة القادمة والتقارير والطلبات')} title={L('Your care', 'رعايتك')}>
                <HeartPulse size={18} aria-hidden="true" />
              </button>
            )}
            <button type="button" className="icon-btn" onClick={startNew} disabled={isTyping} aria-label={L('Start a new conversation', 'بدء محادثة جديدة')} title={L('New conversation', 'محادثة جديدة')}>
              <Plus size={18} aria-hidden="true" />
            </button>
          </div>
        </header>

        {/* One consolidated limits line (replaces the separate banners) */}
        <details className="asst-limits">
          <summary>
            <Info size={15} aria-hidden="true" />
            <span>{L('Scripted demo replies from your sample records · not medical advice · not an emergency service', 'ردود تجريبية مُعدّة من سجلاتك النموذجية · ليست نصيحة طبية · ليست خدمة طوارئ')}</span>
          </summary>
          <ul>
            <li>{L('MedMind V1 ships without AI features; this assistant is a prototype outside V1 scope and is not connected to any clinical service.', 'يصدر الإصدار الأول من MedMind بلا ميزات ذكاء اصطناعي؛ هذا المساعد نموذج أولي خارج نطاق الإصدار الأول وغير متصل بأي خدمة سريرية.')}</li>
            <li>{L('It repeats what your released reports say, word for word. It does not interpret results or give medical advice.', 'يكرر ما تذكره تقاريرك الصادرة حرفيًا. لا يفسّر النتائج ولا يقدّم نصائح طبية.')}</li>
            <li>{L('It cannot detect or assess emergencies. If something might be urgent, contact emergency services — don’t wait for a reply here.', 'لا يستطيع اكتشاف الحالات الطارئة أو تقييمها. إذا كان الأمر عاجلًا فتواصل مع خدمات الطوارئ — لا تنتظر ردًا هنا.')}</li>
            <li>{L('Voice and attachments are simulated: no audio is recorded and no file is uploaded or read.', 'الصوت والمرفقات محاكاة: لا يُسجَّل أي صوت ولا يُرفع أي ملف أو يُقرأ.')}</li>
          </ul>
        </details>

        {restored && (
          <p className="asst-restored" role="status">{L('Opened a saved conversation:', 'تم فتح محادثة محفوظة:')} <b>{restored}</b></p>
        )}

        <div className="chat-messages asst-msgs" ref={listRef} aria-live="polite">
          {messages.map(m => {
            const isUser = m.sender === 'user'
            return (
              <div key={m.id} data-testid={isUser ? 'msg-user' : 'msg-ai'} className={'asst-msg ' + (isUser ? 'u' : 'a') + (m.emergency ? ' emergency' : '')}>
                {isUser
                  ? <span className="asst-av" aria-hidden="true">{(firstName || 'P').slice(0, 1)}</span>
                  : <Ember size="s" />}
                <div className="asst-msg-col">
                  <div className={'bub ' + (isUser ? 'u' : 'a')}>
                    {m.emergency && (
                      <Notice type="err" title={L('Possible emergency', 'حالة قد تكون طارئة')} style={{ marginBottom: 10 }}>
                        <span style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                          <AlertTriangle size={14} aria-hidden="true" />
                          {L('Not a triage service', 'ليس خدمة فرز')}
                        </span>
                      </Notice>
                    )}

                    <div style={{ whiteSpace: 'pre-line' }}>{m.text}</div>

                    {m.attachment && (
                      <div className="asst-att">
                        <FileText size={14} aria-hidden="true" />
                        <span>{L('Attached:', 'مرفق:')} {m.attachment.name} ({m.attachment.size})</span>
                      </div>
                    )}

                    {m.attachmentNote && (
                      <p className="mu" style={{ marginTop: 8, fontSize: 12 }}>{m.attachmentNote}</p>
                    )}

                    {m.actions?.length > 0 && (
                      <div className="asst-actions">
                        {m.actions.map(a => a.kind === 'link' ? (
                          <Btn key={a.to + a.label} to={a.to} o size="s">
                            <span>{a.label}</span>
                            <ArrowRight size={13} aria-hidden="true" className="dir-icon" />
                          </Btn>
                        ) : a.kind === 'escalate' && !usedEscMsgs.includes(m.id) && escForm?.msgId !== m.id ? (
                          <Btn key="escalate" type="button" size="s" data-testid="esc-open" onClick={() => openEscForm(m)}>
                            <LifeBuoy size={13} aria-hidden="true" />
                            <span>{a.label}</span>
                          </Btn>
                        ) : null)}
                      </div>
                    )}

                    {escForm?.msgId === m.id && (
                      <form onSubmit={submitEscalation} data-testid="esc-form" className="asst-esc-form">
                        <label>
                          {L('Send to', 'إرسال إلى')}
                          <select value={escForm.tenantId} onChange={e => setEscForm(f => ({ ...f, tenantId: e.target.value }))} required>
                            {myProviders.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
                          </select>
                        </label>
                        <label>
                          {L('Topic', 'الموضوع')}
                          <select value={escForm.topic} onChange={e => setEscForm(f => ({ ...f, topic: e.target.value }))}>
                            {ESC_TOPICS.map(tp => <option key={tp.id} value={tp.id}>{ar ? tp.ar : tp.en}</option>)}
                          </select>
                        </label>
                        <label>
                          {L('Short note (optional)', 'ملاحظة قصيرة (اختياري)')}
                          <textarea rows={2} maxLength={NOTE_MAX} value={escForm.note} onChange={e => setEscForm(f => ({ ...f, note: e.target.value }))} />
                          <span className="helper">
                            {L(
                              `${escForm.note.length}/${NOTE_MAX} · Only your name, this topic and your note are shared with the front desk — not this conversation or your medical record.`,
                              `${escForm.note.length}/${NOTE_MAX} · يُشارَك مع مكتب الاستقبال اسمك وهذا الموضوع وملاحظتك فقط — وليس هذه المحادثة أو ملفك الطبي.`
                            )}
                          </span>
                        </label>
                        <div className="dialog-actions" style={{ justifyContent: 'flex-start' }}>
                          <Btn type="submit" size="s" data-testid="esc-submit" disabled={!escForm.tenantId}>{L('Send request', 'إرسال الطلب')}</Btn>
                          <Btn type="button" size="s" o onClick={() => setEscForm(null)}>{L('Cancel', 'إلغاء')}</Btn>
                        </div>
                      </form>
                    )}

                    {m.escalationRef && <EscCard refId={m.escalationRef} escalations={s.escalations} lang={s.lang} />}
                  </div>
                  <div className="bub-time">{m.time}</div>
                </div>
              </div>
            )
          })}

          {!started && !isTyping && (
            <div className="asst-starters" role="group" aria-labelledby="asst-starters-h" data-testid="asst-starters">
              <p id="asst-starters-h" className="asst-starters-h">{L('You could ask', 'يمكنك أن تسأل')}</p>
              {starters.map(([I, q]) => (
                <button key={q} type="button" onClick={() => handleSend(q)}>
                  <I size={17} aria-hidden="true" /><span>{q}</span><ChevronRight size={16} className="dir-icon" aria-hidden="true" />
                </button>
              ))}
            </div>
          )}

          {isTyping && (
            <div className="asst-msg a asst-typing">
              <Ember size="s" think />
              <div className="bub a">
                <span className="asst-dots" aria-hidden="true"><i /><i /><i /></span>
                <span className="mu" style={{ fontSize: 12.5 }}>{L('Preparing a reply…', 'جارٍ تجهيز الرد…')}</span>
              </div>
            </div>
          )}
          <div ref={chatEndRef} />
        </div>

        {/* Suggested questions — after the first question (a new conversation shows them as starter rows) */}
        {started && (
          <div className="asst-suggest" role="group" aria-labelledby="asst-suggest-h">
            <span className="lbl" id="asst-suggest-h">{L('Suggestions', 'اقتراحات')}</span>
            {suggestions.map(q => (
              <button key={q} type="button" className="chip" onClick={() => handleSend(q)} disabled={isTyping}>
                {q}
              </button>
            ))}
          </div>
        )}

        {attachedFile && (
          <div className="asst-attached">
            <FileText size={14} aria-hidden="true" />
            <span>{L('Demo attachment:', 'مرفق تجريبي:')} <b>{attachedFile.name}</b> ({attachedFile.size})</span>
            <button type="button" aria-label={L('Remove attachment', 'إزالة المرفق')} onClick={() => setAttachedFile(null)}>
              <X size={14} aria-hidden="true" />
            </button>
          </div>
        )}

        {/* Composer */}
        <form className="asst-composer" onSubmit={e => { e.preventDefault(); handleSend() }}>
          <button
            type="button"
            className="asst-tool"
            onClick={handleMockAttachment}
            title={L('Attach a file (demo — nothing is uploaded)', 'إرفاق ملف (تجريبي — لا يُرفع شيء)')}
            aria-label={L('Attach a file (demo — nothing is uploaded)', 'إرفاق ملف (تجريبي — لا يُرفع شيء)')}
          >
            <Paperclip size={18} aria-hidden="true" />
          </button>

          <button
            type="button"
            className={'asst-tool' + (isRecordingVoice ? ' rec' : '')}
            onClick={handleVoiceSimulate}
            title={isRecordingVoice ? L('Insert a sample question', 'إدراج سؤال نموذجي') : L('Voice input (demo — no audio is recorded)', 'إدخال صوتي (تجريبي — لا يُسجَّل أي صوت)')}
            aria-label={isRecordingVoice ? L('Insert a sample question', 'إدراج سؤال نموذجي') : L('Voice input (demo — no audio is recorded)', 'إدخال صوتي (تجريبي — لا يُسجَّل أي صوت)')}
            aria-pressed={isRecordingVoice}
          >
            <Mic size={18} aria-hidden="true" />
          </button>

          {isRecordingVoice ? (
            <div className="asst-rec" role="status">
              <span className="asst-rec-dot" aria-hidden="true" />
              <span>
                {L('Demo voice input — no audio is captured', 'إدخال صوتي تجريبي — لا يُلتقط أي صوت')} · <bdi className="mono">{mmss(recordingSeconds)}</bdi> · {L('select the mic again to insert a sample question', 'اضغط الميكروفون مرة أخرى لإدراج سؤال نموذجي')}
              </span>
            </div>
          ) : (
            <input
              ref={inputRef}
              className="asst-input"
              enterKeyHint="send"
              value={inputTxt}
              onChange={e => setInputTxt(e.target.value)}
              aria-label={L('Message the demo assistant', 'رسالة إلى المساعد التجريبي')}
              placeholder={L('Ask about your reports, appointments or finding care…', 'اسأل عن تقاريرك أو مواعيدك أو البحث عن رعاية…')}
            />
          )}

          <button type="submit" className="btn asst-send" disabled={(!inputTxt.trim() && !isRecordingVoice) || isTyping}>
            <Send size={16} aria-hidden="true" />
            <span>{L('Send', 'إرسال')}</span>
          </button>
        </form>
      </section>

      {/* Context — what the assistant can help with right now (from the same shared demo state) */}
      {!narrow && (
        <aside className="asst-ctx" aria-label={L('Your care at a glance', 'رعايتك في لمحة')}>
          {ctxCards}
        </aside>
      )}

      {narrow && ctxOpen && (
        <HistorySheet label={L('Your care at a glance', 'رعايتك في لمحة')} onClose={() => setCtxOpen(false)} className="asst-ctx-sheet">
          <h2 className="asst-col-h" style={{ marginBottom: 10 }}><HeartPulse size={16} aria-hidden="true" />{L('Your care', 'رعايتك')}</h2>
          <div className="asst-ctx" onClick={e => { if (e.target.closest('a, button')) setCtxOpen(false) }}>
            {ctxCards}
          </div>
        </HistorySheet>
      )}

      {histOpen && (
        <HistorySheet label={L('Conversation history', 'سجل المحادثات')} onClose={() => setHistOpen(false)}>
          <h2 className="asst-col-h" style={{ marginBottom: 10 }}><History size={16} aria-hidden="true" />{L('Conversations', 'المحادثات')}</h2>
          {historyList}
        </HistorySheet>
      )}

      {confirmClear && (
        <Confirm
          title={L('Clear conversation history?', 'مسح سجل المحادثات؟')}
          text={L('All saved conversations for this demo patient are removed from this browser. Front-desk requests and your records are not affected.', 'تُحذف جميع المحادثات المحفوظة لهذا المريض التجريبي من هذا المتصفح. لا تتأثر طلبات مكتب الاستقبال ولا سجلاتك.')}
          yes={L('Clear history', 'مسح السجل')}
          no={L('Keep history', 'الإبقاء على السجل')}
          destructive
          onYes={() => { s.clearConversationHistory(); setConfirmClear(false); startNew() }}
          onNo={() => setConfirmClear(false)}
        />
      )}
    </div>
  )
}
