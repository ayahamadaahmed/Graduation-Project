// Wording for pre-visit preparation, payment policy and readiness (final frontend phase). Plain JS so the unit
// suite can check that every state and policy has an English and an Arabic label. Screens never build these
// strings themselves, so the patient, front desk, doctor and lab see the same words for the same state.

import { PAYMENT_POLICY, LEVEL } from '../../services/preparationPolicy.js'
import { READINESS, ITEM_STATE } from '../../services/readiness.js'

const pick = (ar, en, a) => (ar ? a : en)
const money = (amount, currency, ar) => (amount == null ? '' : ar ? `${amount} ${currency === 'EGP' ? 'جنيه' : currency}` : `${currency} ${amount}`)
export const fmtMoney = money

/** Short policy name + one-sentence explanation for the patient. lab: the provider is a laboratory. */
export function policyCopy(p, ar, { lab = false } = {}) {
  const amt = p ? money(p.amount, p.currency, ar) : ''
  switch (p && p.policy) {
    case PAYMENT_POLICY.REQUIRED:
      return {
        title: pick(ar, 'Advance payment required', 'الدفع المسبق مطلوب'),
        text: pick(ar, `The fee (${amt}) is paid in advance, before you can join the online consultation.`, `تُدفع الرسوم (${amt}) مسبقًا قبل أن تتمكن من الانضمام إلى الاستشارة عن بُعد.`)
      }
    case PAYMENT_POLICY.OPTIONAL:
      return {
        title: pick(ar, 'Pay in advance or at the facility', 'ادفع مسبقًا أو لدى المنشأة'),
        text: pick(ar, `You can pay the fee (${amt}) in advance here, or pay at the facility on the day. Both are fine.`, `يمكنك دفع الرسوم (${amt}) مسبقًا هنا، أو الدفع لدى المنشأة يوم الزيارة. كلاهما مقبول.`)
      }
    case PAYMENT_POLICY.AT_FACILITY:
      return {
        title: pick(ar, 'Pay at the facility', 'الدفع لدى المنشأة'),
        text: pick(ar, `The fee (${amt}) is paid at the reception desk on the day. Nothing is paid in the app.`, `تُدفع الرسوم (${amt}) في مكتب الاستقبال يوم الزيارة. لا يُدفع شيء من التطبيق.`)
      }
    case PAYMENT_POLICY.PRICE_PENDING:
      return {
        title: lab ? pick(ar, 'Price confirmed by the lab', 'يؤكد المعمل السعر') : pick(ar, 'Price confirmed by the provider', 'يؤكد مقدم الخدمة السعر'),
        text: lab
          ? pick(ar, 'Test prices are not listed in MedMind, so the lab confirms the price. There is no online payment for this booking.', 'أسعار التحاليل غير مدرجة في MedMind، لذلك يؤكد المعمل السعر. لا يوجد دفع إلكتروني لهذا الحجز.')
          : pick(ar, 'No fee is listed for this visit, so the provider confirms the price. There is no online payment for this booking.', 'لا توجد رسوم مدرجة لهذه الزيارة، لذلك يؤكد مقدم الخدمة السعر. لا يوجد دفع إلكتروني لهذا الحجز.')
      }
    case PAYMENT_POLICY.NONE:
      return {
        title: pick(ar, 'No payment through MedMind', 'لا دفع عبر MedMind'),
        text: pick(ar, 'This provider does not collect any payment through MedMind for this visit.', 'لا يحصّل مقدم الخدمة أي مبلغ عبر MedMind لهذه الزيارة.')
      }
    default:
      return { title: pick(ar, 'Payment', 'الدفع'), text: '' }
  }
}

/** Name of a payment policy for provider-admin settings (no amount). */
export function policyName(policy, ar) {
  return {
    [PAYMENT_POLICY.AT_FACILITY]: pick(ar, 'Pay at the facility', 'الدفع لدى المنشأة'),
    [PAYMENT_POLICY.OPTIONAL]: pick(ar, 'Optional advance payment', 'دفع مسبق اختياري'),
    [PAYMENT_POLICY.REQUIRED]: pick(ar, 'Advance payment required before joining (online only)', 'دفع مسبق مطلوب قبل الانضمام (عن بُعد فقط)'),
    [PAYMENT_POLICY.PRICE_PENDING]: pick(ar, 'Price confirmed by the provider — no online payment', 'يؤكد مقدم الخدمة السعر — دون دفع إلكتروني'),
    [PAYMENT_POLICY.NONE]: pick(ar, 'No payment through MedMind', 'لا دفع عبر MedMind')
  }[policy] || policy
}

/** Title + short description of a checklist item. */
export function itemCopy(item, ar) {
  switch (item && item.type) {
    case 'confirm-info':
      return { title: pick(ar, 'Confirm your contact details', 'أكّد بيانات التواصل'), text: pick(ar, 'Check the phone number the provider uses to reach you about this visit.', 'تحقق من رقم الهاتف الذي يستخدمه مقدم الخدمة للتواصل معك بشأن هذه الزيارة.') }
    case 'form':
      return { title: pick(ar, 'Short pre-visit form', 'نموذج قصير قبل الزيارة'), text: pick(ar, 'A few administrative details for the clinic. No medical questions.', 'بعض البيانات الإدارية للعيادة. لا توجد أسئلة طبية.') }
    case 'instructions':
      return { title: pick(ar, 'Read the visit instructions', 'اقرأ تعليمات الزيارة'), text: pick(ar, 'Instructions from the provider for the day of your visit.', 'تعليمات من مقدم الخدمة ليوم زيارتك.') }
    case 'document':
      return { title: pick(ar, 'Share a document', 'شارك مستندًا'), text: item.customLabel || (item.label ? pick(ar, item.label.en, item.label.ar) : pick(ar, 'A document for this visit', 'مستند لهذه الزيارة')) }
    case 'payment':
      return { title: pick(ar, 'Payment', 'الدفع'), text: '' }
    default:
      return { title: item ? item.type : '', text: '' }
  }
}

/** The instruction text to show (provider-admin text, else the sample text in the reader's language). */
export const instructionText = (item, ar) => (item.customText ? item.customText : item.text ? pick(ar, item.text.en, item.text.ar) : '')

export function levelLabel(level, ar) {
  return {
    [LEVEL.GATING]: pick(ar, 'Required before joining', 'مطلوب قبل الانضمام'),
    [LEVEL.MANDATORY]: pick(ar, 'Required', 'مطلوب'),
    [LEVEL.RECOMMENDED]: pick(ar, 'Optional', 'اختياري'),
    [LEVEL.INFO]: pick(ar, 'For information', 'للعلم')
  }[level] || ''
}

export function itemStateLabel(state, item, ar) {
  if (item && item.type === 'payment') {
    return {
      [ITEM_STATE.DONE]: pick(ar, 'Paid (simulation)', 'مدفوع (محاكاة)'),
      [ITEM_STATE.FAILED]: pick(ar, 'Declined — try again', 'مرفوض — حاول مجددًا'),
      [ITEM_STATE.TODO]: pick(ar, 'Not paid yet', 'لم يُدفع بعد'),
      [ITEM_STATE.INFO]: pick(ar, 'For information', 'للعلم')
    }[state]
  }
  if (item && item.type === 'document') {
    return { [ITEM_STATE.DONE]: pick(ar, 'Shared', 'تمت المشاركة'), [ITEM_STATE.TODO]: pick(ar, 'Not shared yet', 'لم تتم المشاركة بعد'), [ITEM_STATE.INFO]: pick(ar, 'For information', 'للعلم') }[state] || ''
  }
  return {
    [ITEM_STATE.DONE]: pick(ar, 'Done', 'تم'),
    [ITEM_STATE.TODO]: pick(ar, 'To do', 'مطلوب منك'),
    [ITEM_STATE.FAILED]: pick(ar, 'Needs attention', 'يحتاج انتباهًا'),
    [ITEM_STATE.INFO]: pick(ar, 'For information', 'للعلم')
  }[state] || ''
}

/** Readiness chip text and tone. r: readinessOf(...) result (or a role summary with state/done/required). */
export function readinessCopy(r, ar) {
  if (!r) return { label: '', tone: 'neutral' }
  const prog = ar ? `${r.done} من ${r.required}` : `${r.done} of ${r.required}`
  switch (r.state) {
    case READINESS.NONE: return { label: pick(ar, 'Ready · nothing to prepare', 'جاهز · لا يلزم تحضير'), tone: 'success', short: pick(ar, 'Ready', 'جاهز') }
    case READINESS.REQUIRED: return { label: pick(ar, 'Preparation needed', 'يلزم التحضير'), tone: 'pending', short: prog }
    case READINESS.PARTIAL: return { label: pick(ar, `In progress · ${prog}`, `قيد التنفيذ · ${prog}`), tone: 'pending', short: prog }
    case READINESS.READY: return { label: pick(ar, 'Ready for the visit', 'جاهز للزيارة'), tone: 'success', short: pick(ar, 'Ready', 'جاهز') }
    case READINESS.ATTENTION: return { label: pick(ar, `Action needed · ${prog}`, `إجراء مطلوب · ${prog}`), tone: 'warn', short: prog }
    case READINESS.AWAITING: return { label: pick(ar, 'Waiting for confirmation', 'بانتظار التأكيد'), tone: 'neutral', short: pick(ar, 'Awaiting', 'بانتظار') }
    case READINESS.CLOSED: return { label: pick(ar, 'Visit closed', 'الزيارة مغلقة'), tone: 'neutral', short: pick(ar, 'Closed', 'مغلقة') }
    default: return { label: r.state, tone: 'neutral', short: r.state }
  }
}

/** Patient-facing messages for refused preparation actions (never blames the patient; says what to do). */
export function prepErrorText(code, ar) {
  return {
    'phone-required': pick(ar, 'Enter a phone number.', 'أدخل رقم الهاتف.'),
    'phone-invalid': pick(ar, 'Enter an Egyptian mobile number, for example 01012345678.', 'أدخل رقم هاتف محمول مصريًا، مثل 01012345678.'),
    'companion-required': pick(ar, 'Choose whether someone is coming with you.', 'اختر ما إذا كان أحد سيرافقك.'),
    'note-too-long': pick(ar, 'Shorten the note to 300 characters.', 'اختصر الملاحظة إلى 300 حرف.'),
    'acknowledge-required': pick(ar, 'Tick the box to confirm you have read the instructions.', 'ضع علامة لتأكيد قراءة التعليمات.'),
    already: pick(ar, 'This step is already done — nothing changed.', 'هذه الخطوة مكتملة — لم يتغير شيء.'),
    'already-paid': pick(ar, 'This visit is already paid (simulation). Nothing was charged again.', 'هذه الزيارة مدفوعة بالفعل (محاكاة). لم يُخصم شيء مرة أخرى.'),
    'no-online-payment': pick(ar, 'Online payment is not offered for this visit.', 'الدفع الإلكتروني غير متاح لهذه الزيارة.'),
    'awaiting-confirmation': pick(ar, 'This visit is waiting for the front desk. Preparation opens once it is confirmed.', 'هذه الزيارة بانتظار مكتب الاستقبال. يُتاح التحضير بعد التأكيد.'),
    'prep-closed': pick(ar, 'This visit can no longer be changed here.', 'لم يعد بالإمكان تعديل هذه الزيارة هنا.'),
    'not-your-appointment': pick(ar, 'This appointment is not on your account.', 'هذا الموعد ليس على حسابك.'),
    'no-preparation': pick(ar, 'Your provider has not asked for any preparation for this visit.', 'لم يطلب مقدم الخدمة أي تحضير لهذه الزيارة.')
  }[code] || pick(ar, 'That did not work. Check the details and try again.', 'لم تنجح العملية. راجع البيانات وحاول مرة أخرى.')
}
