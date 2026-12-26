// "Prepare for your visit" (final frontend phase · GP §3.3.3 Pre-Session Preparation, §3.3.4 Requirements Completion).
//
// One page per confirmed appointment. It lists exactly the steps the provider set when the front desk confirmed the
// visit (stored in s.preparation, see services/preparationService.js), lets the patient complete them, and shows the
// readiness derived from them (services/readiness.js). Nothing here is clinical: instructions are acknowledged
// (not a medical check), documents are shared but never "reviewed" by MedMind, and payment is a labelled
// simulation — no gateway, no card or bank details, no money.
import { useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { CalendarDays, Video, Clock, FileText, ShieldCheck, Upload, CheckCircle2 } from 'lucide-react'
import { useDemo } from '../../context/DemoContext'
import useCurrentUser from '../../hooks/useCurrentUser'
import { providers } from '../../data/mockProviders'
import { patients } from '../../data/mockPatients'
import { Page, Btn, Notice, ScopeNote, Modal, EmptyState, Badge, Crumbs } from '../../components/common/ui'
import { DateTile, apptTitle, statusText, isLabAppt } from '../../components/patient/ApptCards'
import UploadReportModal from '../../components/patient/UploadReportModal'
import { ReadinessChip, ReadinessMeter, LevelTag, ITEM_ICON, STATE_ICON } from '../../components/preparation/PrepParts'
import { itemCopy, itemStateLabel, policyCopy, instructionText, prepErrorText, fmtMoney } from '../../components/preparation/prepCopy'
import { patientPrepView, READINESS, ITEM_STATE, joinCheck } from '../../services/readiness'
import { isPayableOnline, LEVEL } from '../../services/preparationPolicy'
import { FORM_NOTE_MAX } from '../../services/preparationService'
import { PAY_OUTCOME, PAY_STATUS, paymentAfterChange } from '../../services/paymentSimulation'
import { fmtDate } from '../../utils/format'
import { tone } from '../../utils/status'
import { TODAY } from '../../utils/slots'
import { mergeOrgs } from '../../utils/orgs'
import { dayPartOf, dayPartMood } from '../../utils/dayPart'

const provName = (s, id) => mergeOrgs(providers, s).find(p => p.id === id)?.name || ''
const stamp = at => String(at || '').slice(0, 16).replace('T', ' ')

export default function PreparePage() {
  const s = useDemo()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const { id } = useParams()
  const { patientId } = useCurrentUser()
  const a = s.appointments.find(x => x.id === id && x.patientId === patientId) || null
  const v = a ? patientPrepView(s, a, patientId, { today: TODAY }) : null
  const [msg, setMsg] = useState(null)
  const [upload, setUpload] = useState(false)
  const [paying, setPaying] = useState(false)

  const crumbs = <Crumbs items={[{ to: '/patient/appointments', l: L('Appointments', 'مواعيدي') }, { l: L('Prepare for your visit', 'استعد لزيارتك') }]} />

  if (!a || !v) {
    return (
      <Page title={L('Prepare for your visit', 'استعد لزيارتك')}>
        {crumbs}
        <div className="card" data-testid="prep-not-found">
          <EmptyState compact icon={<CalendarDays size={28} />} title={L('Appointment not found', 'الموعد غير موجود')}
            text={L('This appointment is not on your account. Open it from your appointments.', 'هذا الموعد ليس على حسابك. افتحه من مواعيدك.')}
            action={<Btn o size="s" to="/patient/appointments">{L('View appointments', 'عرض المواعيد')}</Btn>} />
        </div>
      </Page>
    )
  }

  const prov = provName(s, a.providerId)
  const lab = isLabAppt(a)
  const part = dayPartOf(a.time)
  const join = a.visit === 'Online' ? joinCheck(a, s, { today: TODAY }) : null
  const detailsTo = `/patient/appointments?tab=${a.status === 'Pending' ? 'requests' : a.date < TODAY || ['Completed', 'No Show'].includes(a.status) ? 'past' : a.status === 'Cancelled' ? 'cancelled' : 'upcoming'}&open=${a.id}`
  const done = (text) => setMsg({ type: 'success', text })
  const fail = (code) => setMsg({ type: 'err', text: prepErrorText(code, ar) })
  const runTask = (itemId, input, okText) => {
    const res = s.completePrepTask(a.id, itemId, input)
    if (res.ok) done(okText)
    else fail(res.error)
    return res
  }
  const afterChange = paymentAfterChange(a, s.payments)
  const counted = v.items.filter(i => i.level !== LEVEL.INFO && i.type !== 'payment').length

  return (
    <Page
      title={L('Prepare for your visit', 'استعد لزيارتك')}
      sub={L('What your provider asked for before this visit. Complete the required steps; optional ones are up to you.', 'ما طلبه مقدم الخدمة قبل هذه الزيارة. أكمل الخطوات المطلوبة؛ والاختيارية حسب رغبتك.')}
    >
      {crumbs}

      {/* Summary: the visit, its status and readiness */}
      <section className="card prep-head" data-testid="prep-summary" data-daypart={part || 'none'}>
        <div className="ph-appt">
          <DateTile date={a.date} ar={ar} month />
          <div style={{ minWidth: 0 }}>
            <h2>{apptTitle(a, ar)}</h2>
            <p>{prov}{a.branch ? ` · ${a.branch}` : ''}</p>
            <p><Clock size={14} aria-hidden="true" /> <bdi className="tn">{fmtDate(a.date)} · {a.time}</bdi> · {a.visit === 'Online' ? L('Online', 'عن بُعد') : lab ? L('Lab test', 'تحليل معملي') : L('In-person', 'حضوري')}{part ? <span className="mu"> · {dayPartMood(part, ar)}</span> : null}</p>
            <p><bdi className="mono">{a.id}</bdi> · <Badge tone={tone(a.status)}>{statusText(a.status, ar)}</Badge></p>
          </div>
        </div>
        <div className="ph-ready">
          <ReadinessChip r={v} ar={ar} testid="prep-readiness" />
          <ReadinessMeter r={v} label={ar ? `${v.done} من ${v.required} خطوات مطلوبة مكتملة` : `${v.done} of ${v.required} required steps done`} />
          {v.required > 0 && <small>{ar ? `${v.done} من ${v.required} خطوات مطلوبة مكتملة` : `${v.done} of ${v.required} required steps done`}</small>}
        </div>
      </section>

      {msg && (
        <Notice type={msg.type} className="prep-msg">
          <span data-testid="prep-msg">{msg.text}</span> <button type="button" className="btn ghost s" onClick={() => setMsg(null)}>{L('Dismiss', 'إخفاء')}</button>
        </Notice>
      )}

      {v.state === READINESS.AWAITING && (
        <Notice title={L('Waiting for the front desk', 'بانتظار مكتب الاستقبال')}>
          <span data-testid="prep-awaiting">{v.prep
            ? L('This visit is waiting for the front desk to confirm a new time. What you already completed is kept; the steps open again once it is confirmed.', 'هذه الزيارة بانتظار تأكيد مكتب الاستقبال للموعد الجديد. ما أكملته محفوظ، وتُتاح الخطوات مجددًا بعد التأكيد.')
            : L('Preparation opens once the front desk confirms this request. Your provider’s steps, if any, appear here then.', 'يُتاح التحضير بعد أن يؤكد مكتب الاستقبال هذا الطلب. تظهر هنا خطوات مقدم الخدمة، إن وُجدت.')}</span>{' '}
          <Link to={detailsTo}>{L('Request details', 'تفاصيل الطلب')}</Link>
        </Notice>
      )}

      {v.state === READINESS.CLOSED && (
        <Notice>
          <span data-testid="prep-closed">{a.status === 'Cancelled' ? L('This visit was cancelled. Nothing more is needed here.', 'أُلغيت هذه الزيارة. لا يلزم شيء آخر هنا.') : L('This visit is closed. Nothing more is needed here.', 'هذه الزيارة مغلقة. لا يلزم شيء آخر هنا.')}</span>
          {afterChange === 'paid-before-cancellation' && <> {L('Your simulated advance payment is kept in the history below. MedMind does not refund automatically — refunds are decided by the provider.', 'يبقى دفعك المسبق المحاكى في السجل أدناه. لا يسترد MedMind المبالغ تلقائيًا — يقرر مقدم الخدمة الاسترداد.')}</>}
        </Notice>
      )}

      {/* No requirements: ready, with no artificial checklist */}
      {v.state === READINESS.NONE && (
        <section className="card prep-none" data-testid="prep-none">
          <span className="ic" aria-hidden="true"><CheckCircle2 size={22} /></span>
          <div>
            <h2>{L('Ready · nothing to prepare', 'جاهز · لا يلزم أي تحضير')}</h2>
            <p>{L('Your provider has not asked for anything before this visit. Come at your appointment time.', 'لم يطلب مقدم الخدمة أي شيء قبل هذه الزيارة. احضر في موعدك.')}</p>
            {v.payment && <p style={{ marginTop: 6 }}><b>{policyCopy(v.payment, ar, { lab }).title}.</b> {policyCopy(v.payment, ar, { lab }).text}</p>}
          </div>
        </section>
      )}

      {/* The checklist */}
      {v.prep && v.state !== READINESS.NONE && (
        <section className="card" aria-labelledby="prep-steps-h" style={{ display: 'grid', gap: 16 }}>
          <h2 id="prep-steps-h" className="h-sec" style={{ fontSize: 17 }}>{counted > 0 ? L('Your steps', 'خطواتك') : L('Payment', 'الدفع')}</h2>
          <ol className="prep-list" data-testid="prep-list">
            {v.items.map(item => (
              <PrepItem key={item.id} item={item} a={a} v={v} s={s} ar={ar} prov={prov} lab={lab}
                editable={v.state !== READINESS.CLOSED && v.state !== READINESS.AWAITING}
                onTask={runTask} onUpload={() => setUpload(true)} onPay={() => setPaying(true)} />
            ))}
          </ol>
        </section>
      )}

      {/* Online consultation: joining depends on the gating step only */}
      {a.visit === 'Online' && ['Confirmed', 'Checked In'].includes(a.status) && (
        <section className="card" data-testid="prep-join" style={{ display: 'grid', gap: 10 }}>
          <h2 className="h-sec" style={{ fontSize: 16 }}><Video size={18} aria-hidden="true" /> {L('Online consultation', 'الاستشارة عن بُعد')}</h2>
          {join && join.ok
            ? <p className="mu" style={{ margin: 0 }}>{L('You can open the waiting room. The doctor starts the visit at the appointment time.', 'يمكنك فتح غرفة الانتظار. يبدأ الطبيب الزيارة في موعدها.')}</p>
            : <p className="mu" style={{ margin: 0 }} data-testid="prep-join-blocked">{L('You can join once the required advance payment is done.', 'يمكنك الانضمام بعد إتمام الدفع المسبق المطلوب.')}</p>}
          <div className="row"><Btn o={!(join && join.ok)} to={`/patient/teleconsult/room/${a.id}`}><Video size={16} aria-hidden="true" />{L('Open the waiting room', 'افتح غرفة الانتظار')}</Btn></div>
        </section>
      )}

      <div className="row">
        <Btn o to={detailsTo}>{L('Appointment details', 'تفاصيل الموعد')}</Btn>
        <Btn o to="/patient/appointments">{L('All appointments', 'كل المواعيد')}</Btn>
      </div>

      <ScopeNote gap="DEMO" title={L('How this works in the prototype', 'كيف يعمل هذا في النموذج الأولي')}>
        {L(
          'Steps and answers are saved on sample data in this browser and shown to the care team in this demo; nothing is sent to a provider. Confirming instructions is not a medical check. Shared documents are not reviewed or verified by MedMind. Payments are simulations — no gateway, no card details, no money.',
          'تُحفظ الخطوات والإجابات على بيانات تجريبية في هذا المتصفح وتظهر لفريق الرعاية في هذا العرض؛ لا يُرسل شيء إلى مقدم الخدمة. تأكيد قراءة التعليمات ليس فحصًا طبيًا. لا يراجع MedMind المستندات المشاركة ولا يتحقق منها. المدفوعات محاكاة — بلا بوابة دفع ولا بيانات بطاقة ولا أموال.'
        )}
      </ScopeNote>

      {upload && (
        <UploadReportModal
          prepLink={{ apptId: a.id, itemId: 'document', providerName: prov, label: itemCopy(v.items.find(i => i.type === 'document') || { type: 'document' }, ar).text }}
          onClose={() => setUpload(false)}
          onDone={(rid, title) => { setUpload(false); done(L(`“${title}” is shared with ${prov} for this visit.`, `تمت مشاركة «${title}» مع ${prov} لهذه الزيارة.`)) }}
        />
      )}

      {paying && (
        <PaymentSimulation a={a} v={v} s={s} ar={ar} prov={prov}
          onClose={() => setPaying(false)}
          onResult={(res, outcome) => {
            setPaying(false)
            if (!res.ok) { fail(res.error); return }
            if (outcome === PAY_OUTCOME.SUCCEEDED) done(L(`Simulated payment recorded · reference ${res.attempt.reference}. No money moved.`, `تم تسجيل الدفع المحاكى · المرجع ${res.attempt.reference}. لم تُحوَّل أي أموال.`))
            else setMsg({ type: 'warn', text: L('The simulated payment was declined. Nothing was charged. You can try again.', 'رُفض الدفع المحاكى. لم يُخصم أي مبلغ. يمكنك المحاولة مرة أخرى.') })
          }} />
      )}
    </Page>
  )
}

/* One checklist step. Module level (never defined inside another component's render). */
function PrepItem({ item, a, v, s, ar, prov, lab, editable, onTask, onUpload, onPay }) {
  const L = (en, x) => (ar ? x : en)
  const c = itemCopy(item, ar)
  const Icon = item.state === ITEM_STATE.DONE ? STATE_ICON[ITEM_STATE.DONE] : ITEM_ICON[item.type]
  const task = ((v.prep && v.prep.tasks) || {})[item.id]
  return (
    <li className="prep-item" data-state={item.state} data-type={item.type} data-testid={`prep-item-${item.id}`}>
      <span className="prep-dot" aria-hidden="true"><Icon size={16} /></span>
      <div className="prep-body">
        <div className="prep-item-head">
          <h3>{item.type === 'payment' ? policyCopy(item, ar, { lab }).title : c.title}</h3>
          <span className="tags">
            {item.level !== LEVEL.INFO && <LevelTag level={item.level} ar={ar} />}
            <span className={'tag' + (item.state === ITEM_STATE.DONE ? ' ok' : item.state === ITEM_STATE.FAILED ? ' warn' : '')} data-testid={`prep-state-${item.id}`}>{itemStateLabel(item.state, item, ar)}</span>
          </span>
        </div>
        {item.type === 'instructions' && <InstructionsStep item={item} task={task} ar={ar} editable={editable} onTask={onTask} prov={prov} />}
        {item.type === 'confirm-info' && <ConfirmInfoStep item={item} task={task} ar={ar} editable={editable} onTask={onTask} s={s} a={a} />}
        {item.type === 'form' && <FormStep item={item} task={task} ar={ar} editable={editable} onTask={onTask} s={s} a={a} />}
        {item.type === 'document' && <DocumentStep item={item} v={v} ar={ar} editable={editable} onUpload={onUpload} prov={prov} c={c} />}
        {item.type === 'payment' && <PaymentStep item={item} v={v} a={a} ar={ar} lab={lab} onPay={onPay} />}
        {task && task.done && item.type !== 'instructions' && (
          <span className="prep-done-line"><CheckCircle2 size={14} aria-hidden="true" /> {L('Saved', 'حُفظ')} <bdi className="mono tn">{stamp(task.at)}</bdi></span>
        )}
      </div>
    </li>
  )
}

function InstructionsStep({ item, task, ar, editable, onTask, prov }) {
  const L = (en, x) => (ar ? x : en)
  const [ack, setAck] = useState(false)
  const [err, setErr] = useState('')
  const text = instructionText(item, ar)
  return (
    <>
      {item.sample && <span className="helper">{L(`Sample instructions from ${prov} (illustrative demo text).`, `تعليمات نموذجية من ${prov} (نص توضيحي تجريبي).`)}</span>}
      <p className="prep-instr" data-testid="prep-instructions">{text}</p>
      {task && task.done ? (
        <span className="prep-done-line"><CheckCircle2 size={14} aria-hidden="true" /> {L('You confirmed you read these instructions', 'أكدت قراءة هذه التعليمات')} · <bdi className="mono tn">{stamp(task.at)}</bdi></span>
      ) : editable ? (
        <>
          <label className="prep-check">
            <input type="checkbox" checked={ack} onChange={e => { setAck(e.target.checked); setErr('') }} data-testid="prep-ack-box" aria-describedby={err ? 'prep-ack-err' : undefined} />
            <span>{L('I have read these instructions.', 'قرأت هذه التعليمات.')}</span>
          </label>
          {err && <p className="field-err" id="prep-ack-err" role="alert">{err}</p>}
          <div className="prep-actions">
            <Btn size="s" data-testid="prep-ack" onClick={() => {
              if (!ack) { setErr(L('Tick the box to confirm you have read the instructions.', 'ضع علامة لتأكيد قراءة التعليمات.')); return }
              onTask(item.id, { acknowledged: true }, L('Thanks — the provider can see you read the instructions.', 'شكرًا — يرى مقدم الخدمة أنك قرأت التعليمات.'))
            }}>{L('Confirm I have read them', 'تأكيد القراءة')}</Btn>
            <span className="helper">{L('This records that you read them. It is not a medical check.', 'يسجّل هذا أنك قرأتها. وليس فحصًا طبيًا.')}</span>
          </div>
        </>
      ) : null}
    </>
  )
}

const phoneOf = (s, a) => ((s.patients || []).find(p => p.id === a.patientId) || patients.find(p => p.id === a.patientId) || {}).phone || a.patientPhone || ''

function ConfirmInfoStep({ item, task, ar, editable, onTask, s, a }) {
  const L = (en, x) => (ar ? x : en)
  const [phone, setPhone] = useState(task?.data?.phone || s.user?.phone || phoneOf(s, a))
  const [err, setErr] = useState('')
  return (
    <>
      <p>{itemCopy(item, ar).text}</p>
      {editable ? (
        <form className="prep-form" noValidate onSubmit={e => {
          e.preventDefault()
          const res = onTask(item.id, { phone }, L('Contact details confirmed.', 'تم تأكيد بيانات التواصل.'))
          setErr(res.ok ? '' : res.field === 'phone' ? prepErrorText(res.error, ar) : '')
        }}>
          <label>
            {L('Phone number for this visit', 'رقم الهاتف لهذه الزيارة')}
            <input type="tel" inputMode="tel" autoComplete="tel" value={phone} onChange={e => { setPhone(e.target.value); setErr('') }} aria-invalid={!!err} aria-describedby={err ? 'prep-phone-err' : undefined} data-testid="prep-phone" dir="ltr" />
            {err && <span className="field-err" id="prep-phone-err" role="alert">{err}</span>}
          </label>
          <div className="prep-actions full"><Btn size="s" type="submit" data-testid="prep-confirm-info">{task?.done ? L('Update details', 'تحديث البيانات') : L('Confirm details', 'تأكيد البيانات')}</Btn></div>
        </form>
      ) : task?.data ? <p><bdi dir="ltr">{task.data.phone}</bdi></p> : null}
    </>
  )
}

function FormStep({ item, task, ar, editable, onTask, s, a }) {
  const L = (en, x) => (ar ? x : en)
  const d = task?.data || {}
  const [f, setF] = useState({ contactPhone: d.contactPhone || s.user?.phone || phoneOf(s, a), companion: d.companion || '', note: d.note || '' })
  const [err, setErr] = useState({})
  const set = k => e => { setF({ ...f, [k]: e.target.value }); setErr({ ...err, [k]: '' }) }
  return (
    <>
      <p>{itemCopy(item, ar).text}</p>
      {editable ? (
        <form className="prep-form" noValidate data-testid="prep-form" onSubmit={e => {
          e.preventDefault()
          const res = onTask(item.id, f, L('Form saved. The clinic sees it with your appointment.', 'حُفظ النموذج. تراه العيادة مع موعدك.'))
          setErr(res.ok || !res.field ? {} : { [res.field]: prepErrorText(res.error, ar) })
        }}>
          <label>
            {a.visit === 'Online' ? L('Number to call if the video drops', 'رقم للاتصال إذا انقطع الفيديو') : L('Number to reach you on the day', 'رقم للتواصل معك يوم الزيارة')}
            <input type="tel" inputMode="tel" dir="ltr" value={f.contactPhone} onChange={set('contactPhone')} aria-invalid={!!err.contactPhone} data-testid="prep-form-phone" />
            {err.contactPhone && <span className="field-err" role="alert">{err.contactPhone}</span>}
          </label>
          <label>
            {L('Will someone be with you?', 'هل سيرافقك أحد؟')}
            <select value={f.companion} onChange={set('companion')} aria-invalid={!!err.companion} data-testid="prep-form-companion">
              <option value="">{L('Choose', 'اختر')}</option>
              <option value="no">{L('No, just me', 'لا، أنا فقط')}</option>
              <option value="yes">{L('Yes, a family member or carer', 'نعم، أحد أفراد الأسرة أو مرافق')}</option>
            </select>
            {err.companion && <span className="field-err" role="alert">{err.companion}</span>}
          </label>
          <label className="full">
            {L('Note for the clinic (optional, not medical)', 'ملاحظة للعيادة (اختيارية، غير طبية)')}
            <textarea rows={2} maxLength={FORM_NOTE_MAX} value={f.note} onChange={set('note')} data-testid="prep-form-note" />
            <span className="helper">{f.note.length}/{FORM_NOTE_MAX} · {L('For example access needs or language. Symptoms are discussed with the doctor.', 'مثل احتياجات الوصول أو اللغة. تُناقش الأعراض مع الطبيب.')}</span>
            {err.note && <span className="field-err" role="alert">{err.note}</span>}
          </label>
          <div className="prep-actions full"><Btn size="s" type="submit" data-testid="prep-form-save">{task?.done ? L('Update form', 'تحديث النموذج') : L('Save form', 'حفظ النموذج')}</Btn></div>
        </form>
      ) : null}
    </>
  )
}

function DocumentStep({ v, ar, editable, onUpload, prov, c }) {
  const L = (en, x) => (ar ? x : en)
  return (
    <>
      <p>{c.text}</p>
      {v.documents.length > 0 && (
        <ul className="prep-docs" data-testid="prep-docs">
          {v.documents.map(d => (
            <li key={d.id}><FileText size={16} aria-hidden="true" /><span><Link to={`/patient/reports/${d.id}`}>{d.name}</Link> · <span className="mu">{L('Uploaded by you · not reviewed', 'رفعته أنت · غير مُراجَع')}</span></span></li>
          ))}
        </ul>
      )}
      {editable && (
        <div className="prep-actions">
          <Btn size="s" o={v.documents.length > 0} onClick={onUpload} data-testid="prep-upload"><Upload size={16} aria-hidden="true" />{v.documents.length ? L('Share another document', 'شارك مستندًا آخر') : L('Upload a document', 'ارفع مستندًا')}</Btn>
          <span className="helper">{L(`Shared with ${prov} for this visit only. Front-desk staff do not see its content.`, `يُشارك مع ${prov} لهذه الزيارة فقط. لا يرى موظفو الاستقبال محتواه.`)}</span>
        </div>
      )}
    </>
  )
}

function PaymentStep({ item, v, a, ar, lab, onPay }) {
  const L = (en, x) => (ar ? x : en)
  const pc = policyCopy(item, ar, { lab })
  const p = v.payment
  const payable = isPayableOnline(item) && a.status === 'Confirmed'
  return (
    <>
      {item.amount != null && <span className="prep-amount"><bdi>{fmtMoney(item.amount, item.currency, ar)}</bdi></span>}
      <p>{pc.text}</p>
      {p && p.status === PAY_STATUS.PAID && (
        <span className="prep-done-line" data-testid="prep-paid"><ShieldCheck size={14} aria-hidden="true" /> {L('Paid in advance (simulation) · reference', 'مدفوع مسبقًا (محاكاة) · المرجع')} <bdi className="mono">{p.reference}</bdi></span>
      )}
      {payable && p && p.status !== PAY_STATUS.PAID && (
        <div className="prep-actions">
          <Btn size="s" o={item.level !== LEVEL.GATING} onClick={onPay} data-testid="prep-pay">
            {p.status === PAY_STATUS.FAILED ? L('Try the payment again', 'أعد محاولة الدفع') : L('Pay in advance (simulation)', 'ادفع مسبقًا (محاكاة)')}
          </Btn>
          {item.level !== LEVEL.GATING && <span className="helper">{L('Or pay at the facility — both are fine.', 'أو ادفع لدى المنشأة — كلاهما مقبول.')}</span>}
        </div>
      )}
      {isPayableOnline(item) && a.status === 'Checked In' && p && p.status !== PAY_STATUS.PAID && (
        <span className="helper">{L('You are checked in — any payment is handled at the desk.', 'تم تسجيل وصولك — يتم أي دفع في مكتب الاستقبال.')}</span>
      )}
      {p && p.attempts > 0 && <PaymentHistory apptId={a.id} ar={ar} />}
    </>
  )
}

function PaymentHistory({ apptId, ar }) {
  const s = useDemo()
  const L = (en, x) => (ar ? x : en)
  const list = (s.payments || []).filter(p => p.apptId === apptId)
  return (
    <details>
      <summary className="helper" style={{ cursor: 'pointer' }}>{L(`Simulated payment attempts (${list.length})`, `محاولات الدفع المحاكى (${list.length})`)}</summary>
      <ul className="prep-attempts" data-testid="prep-attempts">
        {list.map(p => (
          <li key={p.id}>
            <bdi className="mono tn">{stamp(p.at)}</bdi>
            <span>{p.outcome === PAY_OUTCOME.SUCCEEDED ? L('Succeeded', 'نجح') : L('Declined', 'رُفض')}</span>
            <bdi>{fmtMoney(p.amount, p.currency, ar)}</bdi>
            {p.reference && <bdi className="mono">{p.reference}</bdi>}
          </li>
        ))}
      </ul>
    </details>
  )
}

/* The simulation sheet: two outcome buttons, no card fields, clearly not a real payment. */
function PaymentSimulation({ a, v, s, ar, prov, onClose, onResult }) {
  const L = (en, x) => (ar ? x : en)
  const busy = useRef(false)
  const item = v.items.find(i => i.type === 'payment')
  const run = outcome => {
    if (busy.current) return // a double click records one attempt
    busy.current = true
    const res = s.simulatePrepPayment(a.id, outcome)
    onResult(res, outcome)
  }
  return (
    <Modal title={L('Advance payment — simulation', 'الدفع المسبق — محاكاة')} onClose={onClose} closeLabel={L('Close', 'إغلاق')}>
      <div className="prep-sim" data-testid="prep-sim">
        <span className="sim-tag">{L('Simulation · no money moves', 'محاكاة · لا تُحوَّل أموال')}</span>
        <p>{L('MedMind has no payment gateway in this prototype. No card or bank details are asked for or stored, and nothing is charged. Choose an outcome to see how the visit is updated.', 'لا توجد بوابة دفع في هذا النموذج الأولي. لا تُطلب أو تُحفظ أي بيانات بطاقة أو حساب بنكي، ولا يُخصم أي مبلغ. اختر نتيجة لترى كيف تتحدّث الزيارة.')}</p>
        <dl className="kv" style={{ margin: 0 }}>
          <div><dt>{L('Visit', 'الزيارة')}</dt><dd className="text">{apptTitle(a, ar)} · {prov}</dd></div>
          <div><dt>{L('Date & time', 'التاريخ والوقت')}</dt><dd><bdi>{fmtDate(a.date)} · {a.time}</bdi></dd></div>
          <div><dt>{L('Amount (from the provider’s listed fee)', 'المبلغ (من الرسوم المدرجة لمقدم الخدمة)')}</dt><dd><bdi className="mono tn">{fmtMoney(item?.amount, item?.currency, ar)}</bdi></dd></div>
        </dl>
        <div className="prep-actions">
          <Btn onClick={() => run(PAY_OUTCOME.SUCCEEDED)} data-testid="sim-pay-success">{L('Simulate a successful payment', 'محاكاة دفع ناجح')}</Btn>
          <Btn o onClick={() => run(PAY_OUTCOME.FAILED)} data-testid="sim-pay-fail">{L('Simulate a declined payment', 'محاكاة دفع مرفوض')}</Btn>
        </div>
      </div>
    </Modal>
  )
}
