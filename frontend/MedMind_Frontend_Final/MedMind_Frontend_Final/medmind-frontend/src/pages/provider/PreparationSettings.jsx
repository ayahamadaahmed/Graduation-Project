// Provider admin · Visit preparation (final frontend phase · GP §3.3.3 "provider-specific requirements").
//
// Minimal configuration, deliberately not a form builder: per visit type the provider admin chooses how payment is
// handled and which of four fixed steps patients are asked for (off / optional / required), plus the instruction
// text and the document label. Validated again by the state operation (services/preparationPolicy
// validatePrepSettings). Settings apply to visits the front desk confirms AFTER saving; confirmed visits keep theirs.
import { useState } from 'react'
import { ClipboardList, Save } from 'lucide-react'
import { useDemo } from '../../context/DemoContext'
import useCurrentUser from '../../hooks/useCurrentUser'
import { providers } from '../../data/mockProviders'
import { Page, Btn, Notice, ScopeNote, Segmented, EmptyState } from '../../components/common/ui'
import { mergeOrgs } from '../../utils/orgs'
import {
  visitKeysOf, settingsFormOf, PAYMENT_POLICY, STEP_TYPES, INSTRUCTIONS_MAX, DOC_LABEL_MAX
} from '../../services/preparationPolicy'
import { policyName, itemCopy } from '../../components/preparation/prepCopy'
import '../../styles/prepare.css'

const VISIT_LABEL = { 'In-person': ['In-person visits', 'الزيارات الحضورية'], Online: ['Online consultations', 'الاستشارات عن بُعد'], Lab: ['Lab tests', 'التحاليل المعملية'] }
// Policies offered per visit type. Lab prices are not in the sample data, so labs cannot take payments online;
// a required advance payment exists only where it can gate something (joining an online consultation).
const POLICIES_FOR = {
  'In-person': [PAYMENT_POLICY.AT_FACILITY, PAYMENT_POLICY.OPTIONAL, PAYMENT_POLICY.PRICE_PENDING, PAYMENT_POLICY.NONE],
  Online: [PAYMENT_POLICY.AT_FACILITY, PAYMENT_POLICY.OPTIONAL, PAYMENT_POLICY.REQUIRED, PAYMENT_POLICY.PRICE_PENDING, PAYMENT_POLICY.NONE],
  Lab: [PAYMENT_POLICY.PRICE_PENDING, PAYMENT_POLICY.NONE]
}
const ERR = {
  'not-authorised': ['Only a provider admin can change these settings.', 'يمكن لمدير المنشأة فقط تغيير هذه الإعدادات.'],
  'other-provider': ['These settings belong to another organisation.', 'هذه الإعدادات تخص منشأة أخرى.'],
  'provider-suspended': ['Your organisation is suspended, so settings cannot be changed.', 'منشأتك موقوفة، لذلك لا يمكن تغيير الإعدادات.'],
  'visit-type-not-offered': ['Your organisation does not offer this visit type.', 'منشأتك لا تقدم هذا النوع من الزيارات.'],
  'payment-policy-invalid': ['Choose how payment is handled.', 'اختر طريقة الدفع.'],
  'required-advance-online-only': ['A required advance payment is only possible for online consultations.', 'الدفع المسبق المطلوب متاح للاستشارات عن بُعد فقط.'],
  'lab-price-unknown': ['Test prices are not listed in MedMind, so labs cannot take payments online.', 'أسعار التحاليل غير مدرجة في MedMind، لذلك لا يمكن للمعامل تحصيل مدفوعات إلكترونية.'],
  'step-level-invalid': ['Choose off, optional or required for each step.', 'اختر: متوقف أو اختياري أو مطلوب لكل خطوة.'],
  'instructions-required': ['Write the instructions patients should read, or turn the step off.', 'اكتب التعليمات التي يقرؤها المرضى، أو أوقف الخطوة.'],
  'instructions-too-long': [`Keep the instructions to ${INSTRUCTIONS_MAX} characters.`, `اجعل التعليمات ${INSTRUCTIONS_MAX} حرفًا على الأكثر.`],
  'document-label-required': ['Say which document patients should share, or turn the step off.', 'حدد المستند الذي يشاركه المرضى، أو أوقف الخطوة.'],
  'document-label-too-long': [`Keep the document label to ${DOC_LABEL_MAX} characters.`, `اجعل وصف المستند ${DOC_LABEL_MAX} حرفًا على الأكثر.`]
}

export default function PreparationSettings() {
  const s = useDemo()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const { orgId } = useCurrentUser()
  const org = mergeOrgs(providers, s).find(o => o.id === orgId)
  const keys = visitKeysOf(org)
  const [key, setKey] = useState(keys[0] || 'In-person')

  if (!org || !keys.length) {
    return (
      <Page title={L('Visit preparation', 'التحضير للزيارة')}>
        <div className="card"><EmptyState compact icon={<ClipboardList size={28} />} title={L('No visit types to configure', 'لا توجد أنواع زيارات للإعداد')} text={L('Your organisation has no bookable visit types yet.', 'لا توجد لدى منشأتك أنواع زيارات قابلة للحجز بعد.')} /></div>
      </Page>
    )
  }

  return (
    <Page
      title={L('Visit preparation', 'التحضير للزيارة')}
      sub={L(`What ${org.name} asks patients to do after the front desk confirms a visit, and how payment is handled.`, `ما تطلبه ${org.nameAr || org.name} من المرضى بعد تأكيد الزيارة، وكيف يتم الدفع.`)}
    >
      {keys.length > 1 && (
        <Segmented label={L('Visit type', 'نوع الزيارة')} value={key} onChange={setKey} style={{ maxWidth: 520 }}
          options={keys.map(k => ({ id: k, label: L(VISIT_LABEL[k][0], VISIT_LABEL[k][1]) }))} />
      )}
      {/* Keyed by visit type so the form starts from that type's saved settings. */}
      <SettingsForm key={`${key}-${s.lang}`} org={org} visitKey={key} ar={ar} s={s} />
      <ScopeNote gap={L('GP §3.3.3 · DEMO', 'GP §3.3.3 · تجريبي')} title={L('How these settings are used', 'كيف تُستخدم هذه الإعدادات')}>
        {L(
          'Saved in this browser’s demo data. They apply to visits the front desk confirms after you save; visits already confirmed keep their steps. Amounts come only from each doctor’s listed fee — nothing is invented — and every payment is a labelled simulation with no gateway and no card details. Preparation never blocks check-in, lab work or clinical care.',
          'تُحفظ في بيانات العرض في هذا المتصفح. تنطبق على الزيارات التي يؤكدها مكتب الاستقبال بعد الحفظ؛ وتحتفظ الزيارات المؤكدة بخطواتها. تأتي المبالغ فقط من الرسوم المدرجة لكل طبيب — لا شيء مُختلق — وكل دفع محاكاة واضحة بلا بوابة دفع ولا بيانات بطاقة. لا يمنع التحضير تسجيل الحضور أو عمل المعمل أو الرعاية السريرية.'
        )}
      </ScopeNote>
    </Page>
  )
}

function SettingsForm({ org, visitKey, ar, s }) {
  const L = (en, a) => (ar ? a : en)
  const [f, setF] = useState(() => settingsFormOf(org, visitKey, s.lang))
  const [err, setErr] = useState(null)
  const [ok, setOk] = useState('')
  const setStep = (t, patch) => { setOk(''); setErr(null); setF(v => ({ ...v, steps: { ...v.steps, [t]: { ...v.steps[t], ...patch } } })) }
  const save = e => {
    e.preventDefault()
    const res = s.savePrepSettings(visitKey, { payment: f.payment, steps: f.steps })
    if (!res.ok) { setOk(''); setErr({ field: res.field, text: (ERR[res.error] || ['The settings could not be saved.', 'تعذّر حفظ الإعدادات.'])[ar ? 1 : 0] }); return }
    setErr(null)
    setOk(L('Saved. Visits confirmed from now on use these settings.', 'تم الحفظ. تستخدم الزيارات المؤكدة من الآن هذه الإعدادات.'))
  }
  const levelOpts = [['off', L('Off', 'متوقف')], ['recommended', L('Optional', 'اختياري')], ['mandatory', L('Required', 'مطلوب')]]
  return (
    <form className="card prep-settings" onSubmit={save} noValidate data-testid="prep-settings" data-visit={visitKey}>
      {f.source === 'provider' && <p className="helper">{L('Currently using MedMind’s sample settings for this demo provider. Saving makes them your own.', 'تُستخدم حاليًا الإعدادات النموذجية لهذا المقدم التجريبي. الحفظ يجعلها إعداداتك.')}</p>}
      {f.source === 'default' && <p className="helper">{L('No settings saved yet: patients are not asked for anything and pay as usual.', 'لا توجد إعدادات محفوظة بعد: لا يُطلب من المرضى شيء ويدفعون كالمعتاد.')}</p>}

      <fieldset style={{ border: 0, padding: 0, margin: 0, display: 'grid', gap: 8 }}>
        <legend className="h-sec" style={{ fontSize: 16, marginBottom: 6 }}>{L('Payment', 'الدفع')}</legend>
        {POLICIES_FOR[visitKey].map(p => (
          <label key={p} className="prep-check">
            <input type="radio" name={`pay-${visitKey}`} value={p} checked={f.payment === p} onChange={() => { setOk(''); setErr(null); setF(v => ({ ...v, payment: p })) }} data-testid={`prep-pay-${p}`} />
            <span>{policyName(p, ar)}</span>
          </label>
        ))}
        {err && err.field === 'payment' && <p className="field-err" role="alert">{err.text}</p>}
        {visitKey === 'Lab' && <span className="helper">{L('Test prices are not part of the sample data, so the lab confirms the price.', 'أسعار التحاليل ليست ضمن البيانات النموذجية، لذلك يؤكد المعمل السعر.')}</span>}
      </fieldset>

      <div>
        <h2 className="h-sec" style={{ fontSize: 16, margin: '4px 0 6px' }}>{L('Steps patients are asked for', 'الخطوات المطلوبة من المرضى')}</h2>
        {STEP_TYPES.map(t => {
          const st = f.steps[t] || { level: 'off' }
          const c = itemCopy({ type: t, label: null }, ar)
          return (
            <div className="prep-step-row" key={t} data-testid={`prep-step-${t}`}>
              <span className="ps-text"><b>{c.title}</b><span>{t === 'document' ? L('Patients upload a document; it is shared with your clinicians for that visit.', 'يرفع المرضى مستندًا يُشارك مع أطبائك لتلك الزيارة.') : c.text}</span></span>
              <label>
                <span className="sr-only">{c.title}</span>
                <select value={st.level} onChange={e => setStep(t, { level: e.target.value })} aria-label={c.title}>
                  {levelOpts.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                </select>
              </label>
              {t === 'instructions' && st.level !== 'off' && (
                <label className="ps-extra">
                  {L('Instructions patients read and confirm', 'التعليمات التي يقرؤها المرضى ويؤكدونها')}
                  <textarea rows={3} maxLength={INSTRUCTIONS_MAX} value={st.customText || ''} onChange={e => setStep(t, { customText: e.target.value })} aria-invalid={err?.field === 'instructions'} data-testid="prep-instr-text" />
                  <span className="helper">{(st.customText || '').length}/{INSTRUCTIONS_MAX} · {L('Administrative instructions only. Clinical preparation comes from the treating doctor or the lab.', 'تعليمات إدارية فقط. يأتي التحضير السريري من الطبيب المعالج أو المعمل.')}</span>
                  {err?.field === 'instructions' && <span className="field-err" role="alert">{err.text}</span>}
                </label>
              )}
              {t === 'document' && st.level !== 'off' && (
                <label className="ps-extra">
                  {L('Which document?', 'أي مستند؟')}
                  <input maxLength={DOC_LABEL_MAX} value={st.customLabel || ''} onChange={e => setStep(t, { customLabel: e.target.value })} aria-invalid={err?.field === 'document'} data-testid="prep-doc-label" />
                  {err?.field === 'document' && <span className="field-err" role="alert">{err.text}</span>}
                </label>
              )}
            </div>
          )
        })}
      </div>

      {err && !['payment', 'instructions', 'document'].includes(err.field) && <Notice type="err">{err.text}</Notice>}
      {ok && <Notice type="success"><span data-testid="prep-settings-saved">{ok}</span></Notice>}
      <div className="row"><Btn type="submit" data-testid="prep-settings-save"><Save size={16} aria-hidden="true" />{L('Save settings', 'حفظ الإعدادات')}</Btn></div>
    </form>
  )
}
