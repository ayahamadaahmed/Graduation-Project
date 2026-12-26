// SAMPLE pre-visit preparation settings of a few demo providers (final frontend phase, GP §3.3.3 / §3.3.4).
//
// Prototype data, not clinical guidance. The instruction texts are administrative examples written for the
// demo and shown to patients labelled as sample instructions from the provider. They contain no clinical values
// (no fasting hours, doses or test-specific rules): where a test needs preparation, the text tells the patient to
// follow what their doctor or laboratory told them.
//
// Shape, per provider and visit type ('In-person' | 'Online' | 'Lab'):
//   payment: 'at-facility' | 'optional-advance' | 'required-advance' | 'price-pending' | 'none'
//   steps:   { 'confirm-info' | 'form' | 'instructions' | 'document': { level: 'off' | 'recommended' | 'mandatory', … } }
// Providers that are not listed here use the conservative default in services/preparationPolicy.js
// (doctor visits: pay at the facility; laboratory: price confirmed by the lab; no preparation steps) — which is
// exactly how every visit behaved before this phase. A provider admin can replace these settings for their own
// organisation (stored as orgEdits[orgId].preparation).

export const PREP_CONFIG = Object.freeze({
  // Al Salam International Hospital — in-person visits: arrival instructions to acknowledge; payment at the desk.
  // Online visits: details, a short administrative form and a required advance payment before joining.
  pr1: {
    'In-person': {
      payment: 'at-facility',
      steps: {
        instructions: {
          level: 'mandatory',
          text: {
            en: 'Please arrive 15 minutes before your appointment and check in at the reception desk of your branch. Bring your national ID card and your current medicines or a list of them.',
            ar: 'يُرجى الحضور قبل موعدك بـ 15 دقيقة وتسجيل الوصول في مكتب استقبال الفرع. أحضر بطاقة الرقم القومي وأدويتك الحالية أو قائمة بها.'
          }
        },
        'confirm-info': { level: 'recommended' }
      }
    },
    Online: {
      payment: 'required-advance',
      steps: {
        'confirm-info': { level: 'mandatory' },
        form: { level: 'mandatory' },
        instructions: {
          level: 'recommended',
          text: {
            en: 'Join from a quiet, private place with a stable internet connection. Open the waiting room a few minutes early to check your camera and microphone.',
            ar: 'انضم من مكان هادئ وخاص باتصال إنترنت مستقر. افتح غرفة الانتظار قبل الموعد ببضع دقائق للتحقق من الكاميرا والميكروفون.'
          }
        },
        document: {
          level: 'recommended',
          label: { en: 'Previous reports you want the doctor to see', ar: 'تقارير سابقة تريد أن يطّلع عليها الطبيب' }
        }
      }
    }
  },
  // Dar Al Fouad Hospital — paying in advance is offered but optional.
  pr3: {
    'In-person': { payment: 'optional-advance', steps: {} },
    Online: { payment: 'optional-advance', steps: { 'confirm-info': { level: 'recommended' } } }
  },
  // Nile Diagnostic Labs — test prices are not in the sample data, so the price is confirmed by the lab and no
  // online payment is offered. An instruction to acknowledge and an optional referral upload.
  pr4: {
    Lab: {
      payment: 'price-pending',
      steps: {
        instructions: {
          level: 'mandatory',
          text: {
            en: 'Bring your national ID card and the doctor’s request for the test, if you have one. If your doctor or the laboratory gave you preparation instructions for this test (for example about fasting), follow them. If you are unsure, call the laboratory before your visit.',
            ar: 'أحضر بطاقة الرقم القومي وطلب الطبيب للتحليل إن وُجد. إذا أعطاك طبيبك أو المعمل تعليمات تحضير لهذا التحليل (مثل الصيام) فاتّبعها. وإذا لم تكن متأكدًا فاتصل بالمعمل قبل زيارتك.'
          }
        },
        document: {
          level: 'recommended',
          label: { en: 'Doctor’s request or referral (if you have one)', ar: 'طلب الطبيب أو الإحالة (إن وُجد)' }
        }
      }
    }
  }
})
