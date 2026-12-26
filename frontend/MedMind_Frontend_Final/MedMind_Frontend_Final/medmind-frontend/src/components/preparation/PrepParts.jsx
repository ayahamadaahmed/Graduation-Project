// Shared pieces of the pre-visit preparation workflow (final frontend phase). Module-level components only.
// They render what the role selectors in services/readiness.js return — they never compute access themselves.
import { Link } from 'react-router-dom'
import { CheckCircle2, Circle, AlertTriangle, Info, ClipboardCheck, FileUp, CreditCard, Phone, BookOpen } from 'lucide-react'
import { Badge } from '../common/ui'
import { levelLabel, readinessCopy, itemCopy, itemStateLabel, policyCopy, fmtMoney } from './prepCopy'
import { LEVEL, REQUIRED_LEVELS } from '../../services/preparationPolicy'
import { READINESS, ITEM_STATE } from '../../services/readiness'
import '../../styles/prepare.css'

export const ITEM_ICON = { 'confirm-info': Phone, form: ClipboardCheck, instructions: BookOpen, document: FileUp, payment: CreditCard }
export const STATE_ICON = { [ITEM_STATE.DONE]: CheckCircle2, [ITEM_STATE.FAILED]: AlertTriangle, [ITEM_STATE.INFO]: Info, [ITEM_STATE.TODO]: Circle }

/** Readiness chip (icon + words, never colour alone). r: readinessOf(...) or a role summary. */
export function ReadinessChip({ r, ar, testid = 'readiness-chip', short = false }) {
  if (!r) return null
  const c = readinessCopy(r, ar)
  const Icon = r.state === READINESS.READY || r.state === READINESS.NONE ? CheckCircle2 : r.state === READINESS.ATTENTION ? AlertTriangle : Circle
  return (
    <Badge tone={c.tone} data-testid={testid} data-state={r.state}>
      <Icon size={13} aria-hidden="true" /> {short ? c.short : c.label}
    </Badge>
  )
}

/** Segmented meter: one segment per required step. */
export function ReadinessMeter({ r, label }) {
  if (!r || !r.required) return null
  return (
    <span className={'prep-meter' + (r.state === READINESS.ATTENTION ? ' warn' : '')} role="img" aria-label={label}>
      {Array.from({ length: r.required }, (_, i) => <i key={i} className={i < r.done ? 'on' : ''} />)}
    </span>
  )
}

export const LevelTag = ({ level, ar }) => (
  <span className={'tag' + (REQUIRED_LEVELS.includes(level) ? ' warn' : '')}>{levelLabel(level, ar)}</span>
)

/**
 * Booking review and request result: how payment works for this visit and which steps the provider will ask for
 * after the front desk confirms. plan: preparationPolicy.planFor(...) for the visit being booked.
 */
export function PolicyPreview({ plan, ar, lab, testid = 'prep-preview' }) {
  if (!plan) return null
  const pay = plan.items.find(i => i.type === 'payment')
  const steps = plan.items.filter(i => i.type !== 'payment')
  const pc = policyCopy(pay, ar, { lab })
  const L = (en, a) => (ar ? a : en)
  return (
    <div className="notice prep-preview" data-testid={testid} data-policy={pay?.policy}>
      <span className="n-title">{pc.title}</span>
      <span>{pc.text}</span>
      {steps.length > 0 ? (
        <>
          <span>{L('After the front desk confirms, your provider asks you to:', 'بعد تأكيد مكتب الاستقبال، يطلب منك مقدم الخدمة:')}</span>
          <ul>
            {steps.map(i => <li key={i.id}>{itemCopy(i, ar).title} · <span className="mu">{levelLabel(i.level, ar)}</span></li>)}
          </ul>
          <span className="helper">{L('You will find these under “Prepare for your visit” once the visit is confirmed.', 'ستجدها في «التحضير لزيارتك» بعد تأكيد الزيارة.')}</span>
        </>
      ) : (
        <span className="helper">{L('Your provider does not ask for any preparation steps for this visit.', 'لا يطلب مقدم الخدمة أي خطوات تحضير لهذه الزيارة.')}</span>
      )}
    </div>
  )
}

/** One-line payment status for staff who may see it (front desk only). p: payView from receptionPrepSummary. */
export function PaymentLine({ p, ar }) {
  if (!p) return null
  const L = (en, a) => (ar ? a : en)
  const pc = policyCopy(p, ar)
  const st = p.status === 'paid'
    ? <Badge tone="success">{L('Paid in advance (simulation)', 'مدفوع مسبقًا (محاكاة)')}{p.reference ? <> · <bdi className="mono">{p.reference}</bdi></> : null}</Badge>
    : p.status === 'failed'
      ? <Badge tone="warn">{L('Last simulated payment declined', 'رُفض آخر دفع محاكى')}</Badge>
      : (p.policy === 'optional-advance' || p.policy === 'required-advance')
        ? <Badge tone="neutral">{L('Not paid in advance', 'لم يُدفع مسبقًا')}</Badge>
        : null
  return (
    <div className="pm-row" data-testid="prep-payment-line" data-status={p.status}>
      <b>{L('Payment', 'الدفع')}:</b> <span>{pc.title}{p.amount != null ? ` · ${fmtMoney(p.amount, p.currency, ar)}` : ''}</span> {st}
    </div>
  )
}

/**
 * Treating doctor: what the patient prepared for this visit (doctorPrepView output). Acknowledgements with time,
 * administrative form answers and links to the documents they shared (opened through the normal record rules).
 * No payment information is passed in or shown.
 */
export function DoctorPrepCard({ view, ar, patientId, reports = [] }) {
  const L = (en, a) => (ar ? a : en)
  if (!view || !view.hasPreparation) return null
  const docs = view.documentIds.map(id => reports.find(r => r.id === id)).filter(Boolean)
  const stamp = at => String(at || '').slice(0, 16).replace('T', ' ')
  return (
    <section className="prep-mini" data-testid="doc-prep" aria-label={L('Pre-visit information from the patient', 'معلومات ما قبل الزيارة من المريض')}>
      <div className="pm-row">
        <b>{L('Pre-visit information from the patient', 'معلومات ما قبل الزيارة من المريض')}</b>
        <span className="mu">{ar ? `${view.done} من ${view.required} خطوات مطلوبة` : `${view.done} of ${view.required} required steps`}</span>
      </div>
      <ul>
        {view.items.map(i => (
          <li key={i.id} data-testid={`doc-prep-${i.id}`}>
            <span className={'pm-dot ' + i.state} aria-hidden="true" />
            <span><b>{itemCopy(i, ar).title}</b> · <span className="mu">{itemStateLabel(i.state, i, ar)}{i.at ? ` · ${stamp(i.at)}` : ''}</span></span>
            {i.type === 'confirm-info' && i.data && <span>· <bdi dir="ltr">{i.data.phone}</bdi></span>}
            {i.type === 'form' && i.data && (
              <span>· {L('Contact', 'التواصل')}: <bdi dir="ltr">{i.data.contactPhone}</bdi> · {L('Companion', 'مرافق')}: {i.data.companion === 'yes' ? L('yes', 'نعم') : L('no', 'لا')}{i.data.note ? <> · “{i.data.note}”</> : null}</span>
            )}
          </li>
        ))}
      </ul>
      {docs.length > 0 && (
        <div className="pm-row" style={{ alignItems: 'flex-start' }}>
          <FileUp size={14} aria-hidden="true" />
          <span>{L('Shared for this visit', 'مشاركة لهذه الزيارة')}: {docs.map((d, n) => <span key={d.id}>{n ? ', ' : ''}<Link to={`/doctor/patients/${patientId}/reports/${d.id}`}>{d.name}</Link></span>)} <span className="mu">· {L('uploaded by the patient, not verified', 'رفعها المريض، غير موثّقة')}</span></span>
        </div>
      )}
      <span className="helper">{L('Acknowledgements and form answers are administrative. They are not clinical findings.', 'التأكيدات وإجابات النموذج إدارية وليست نتائج سريرية.')}</span>
    </section>
  )
}

/**
 * Compact preparation summary for staff. summary: receptionPrepSummary / labPrepSummary / doctorPrepView output.
 * Shows step names and states only — no form answers, no document content (the doctor view adds those itself).
 */
export function StaffPrepSummary({ summary, ar, testid = 'staff-prep', title }) {
  const L = (en, a) => (ar ? a : en)
  if (!summary) return null
  const items = summary.items || []
  const has = summary.hasPreparation !== undefined ? summary.hasPreparation : items.length > 0
  const state = summary.state || (!has ? READINESS.NONE : summary.done === summary.required ? READINESS.READY : summary.done ? READINESS.PARTIAL : READINESS.REQUIRED)
  return (
    <section className="prep-mini" data-testid={testid} data-state={state} aria-label={title || L('Visit preparation', 'التحضير للزيارة')}>
      <div className="pm-row">
        <b>{title || L('Visit preparation', 'التحضير للزيارة')}</b>
        <ReadinessChip r={{ ...summary, state }} ar={ar} testid={testid + '-chip'} />
      </div>
      {has ? (
        <ul>
          {items.filter(i => i.level !== LEVEL.INFO).map(i => (
            <li key={i.id}>
              <span className={'pm-dot ' + i.state} aria-hidden="true" />
              <span>{itemCopy(i, ar).title}</span>
              <span className="mu">· {itemStateLabel(i.state, i, ar)} · {levelLabel(i.level, ar)}</span>
            </li>
          ))}
        </ul>
      ) : (
        <span className="helper">{L('No preparation steps were set for this visit.', 'لم تُحدَّد خطوات تحضير لهذه الزيارة.')}</span>
      )}
      {summary.documentsProvided > 0 && (
        <div className="pm-row"><FileUp size={14} aria-hidden="true" /> {ar ? `مستندات مشاركة: ${summary.documentsProvided}` : `Documents shared: ${summary.documentsProvided}`}</div>
      )}
      {summary.payment && <PaymentLine p={summary.payment} ar={ar} />}
    </section>
  )
}
