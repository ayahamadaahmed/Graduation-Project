import { useState } from 'react'
import { useDemo } from '../../context/DemoContext'
import { uploadReport } from '../../services/reportService'
import { Modal, Btn, Notice } from '../common/ui'
import useCurrentUser from '../../hooks/useCurrentUser'
import { providers, byId } from '../../data/mockProviders'
import { TODAY } from '../../utils/slots'
import { fmtDate } from '../../utils/format'
import { UPLOAD_CATEGORIES, UPLOAD_TYPES, UPLOAD_MAX_BYTES, UPLOAD_TITLE_MAX, UPLOAD_TEXT_MAX } from '../../services/recordAccess'

// Same limits as the state operation (services/recordAccess validateUpload), which checks them again.
export const CATS = [...UPLOAD_CATEGORIES]
const OK = Object.fromEntries(UPLOAD_TYPES.map(x => [x, 1]))
const MAX = UPLOAD_MAX_BYTES
// Category values stay in English (they are stored and matched); only the visible option text is translated.
const CAT_AR = { 'Laboratory Test': 'تحليل معملي', 'Radiology / Imaging': 'أشعة / تصوير', 'Medical Report': 'تقرير طبي', 'Prescription': 'وصفة طبية', 'Other': 'أخرى' }

/* A labelled field with its error (module level — never redefined while the dialog renders). */
const Field = ({ label, error, children }) => (
  <label>{label}{children}{error && <span className="field-err" role="alert">{error}</span>}</label>
)

/**
 * Patient upload (P-30 adaptation). Normal mode: the patient chooses whether to share it with a provider and which
 * appointment it relates to. Preparation mode (prepLink = { apptId, itemId, providerName, label }): the upload is for
 * a preparation step, so provider and appointment are fixed by that visit (checked again by the state operation).
 */
export default function UploadReportModal({ onClose, onDone, prepLink = null }) {
  const s = useDemo()
  const ar = s.lang === 'ar'
  const T = (en, a) => (ar ? a : en)
  const { patientId } = useCurrentUser()
  const mine = s.appointments.filter(a => a.patientId === patientId && a.encounter && a.status !== 'Cancelled').sort((a, b) => b.date.localeCompare(a.date))
  const [f, setF] = useState({ title: '', category: CATS[0], date: '', providerId: '', encounter: '', description: '' })
  const [file, setFile] = useState(null)
  const [url, setUrl] = useState('')
  const [err, setErr] = useState({})
  const [busy, setBusy] = useState(false)
  const [fail, setFail] = useState('')
  const set = k => e => setF({ ...f, [k]: e.target.value })

  const pick = e => {
    const x = e.target.files[0]
    setUrl(''); setFile(null)
    if (!x) return
    const msg = !OK[x.type] ? T('Unsupported file type. Use PDF, JPG, JPEG or PNG.', 'نوع الملف غير مدعوم. استخدم PDF أو JPG أو JPEG أو PNG.') : x.size > MAX ? T('File is too large (max 1.5 MB in demo mode).', 'الملف كبير جدًا (الحد 1.5 ميجابايت في الوضع التجريبي).') : ''
    setErr(o => ({ ...o, file: msg }))
    if (msg) return
    setFile(x)
    const r = new FileReader(); r.onload = () => setUrl(r.result); r.readAsDataURL(x)
  }

  const submit = async e => {
    e.preventDefault()
    const x = {}
    if (!f.title.trim()) x.title = T('Report title is required', 'عنوان التقرير مطلوب')
    else if (f.title.trim().length > UPLOAD_TITLE_MAX) x.title = T(`Use at most ${UPLOAD_TITLE_MAX} characters`, `استخدم ${UPLOAD_TITLE_MAX} حرفًا على الأكثر`)
    if (f.description.length > UPLOAD_TEXT_MAX) x.description = T(`Use at most ${UPLOAD_TEXT_MAX} characters`, `استخدم ${UPLOAD_TEXT_MAX} حرفًا على الأكثر`)
    if (!f.date) x.date = T('Report date is required', 'تاريخ التقرير مطلوب')
    else if (f.date > TODAY) x.date = T('Report date cannot be in the future', 'لا يمكن أن يكون تاريخ التقرير في المستقبل')
    if (!file) x.file = err.file || T('Select a file to upload', 'اختر ملفًا لرفعه')
    setErr(x)
    if (Object.keys(x).length) return
    setBusy(true); setFail('')
    try {
      const dataUrl = url || await new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = () => rej(new Error(T('Could not read the selected file.', 'تعذّرت قراءة الملف المحدد.'))); r.readAsDataURL(file) })
      const meta = await uploadReport({ ...f, ...(prepLink ? { providerId: '', encounter: '' } : {}), file, dataUrl, patientId })
      const id = s.uploadReport(prepLink ? { ...meta, prepLink: { apptId: prepLink.apptId, itemId: prepLink.itemId } } : meta)
      if (!id) { setFail(T('The document could not be saved. Check the fields and try again. Nothing was uploaded.', 'تعذّر حفظ المستند. راجع الحقول وحاول مرة أخرى. لم يُرفع أي شيء.')); setBusy(false); return }
      onDone(id, meta.title)
    } catch (ex) { setFail(ex.message); setBusy(false) }
  }

  return (
    <Modal title={prepLink ? T('Share a document for your visit', 'شارك مستندًا لزيارتك') : T('Upload a report', 'رفع تقرير')} onClose={busy ? () => {} : onClose} closeLabel={T('Close', 'إغلاق')}>
      <Notice type="warn">{T(
        'Demo mode: the file stays in this browser only. It is saved as “Uploaded by you”. A care team may look at it, but MedMind never marks it as a verified result, and it is not a diagnosis.',
        'وضع تجريبي: يبقى الملف في هذا المتصفح فقط، ويُحفظ بوصف «رفعته أنت». قد يطّلع عليه فريق الرعاية، لكن MedMind لا يعتبره نتيجة موثّقة أبدًا، وهو ليس تشخيصًا.'
      )}</Notice>
      {prepLink && (
        <Notice className="prep-link-note">
          <span data-testid="upload-prep-link">{T(`For: ${prepLink.label}. Shared with ${prepLink.providerName} for appointment ${prepLink.apptId} only — the treating clinician can open it; front-desk staff cannot.`, `لـ: ${prepLink.label}. يُشارك مع ${prepLink.providerName} للموعد ${prepLink.apptId} فقط — يمكن للطبيب المعالج فتحه، ولا يمكن لموظفي الاستقبال.`)}</span>
        </Notice>
      )}
      <form className="grid" style={{ marginTop: 12, gridTemplateColumns: '1fr' }} onSubmit={submit} noValidate>
        <Field label={T('Report title', 'عنوان التقرير')} error={err.title}><input value={f.title} onChange={set('title')} /></Field>
        <Field label={T('Report category', 'فئة التقرير')} error={err.category}>
          <select value={f.category} onChange={set('category')}>{CATS.map(c => <option key={c} value={c}>{ar ? CAT_AR[c] || c : c}</option>)}</select>
        </Field>
        <Field label={T('Report date', 'تاريخ التقرير')} error={err.date}><input type="date" value={f.date} onChange={set('date')} max={TODAY} /></Field>
        {!prepLink && (
          <>
            <Field label={T('Share with a laboratory or clinic (optional)', 'المشاركة مع معمل أو عيادة (اختياري)')} error={err.providerId}>
              <select value={f.providerId} onChange={set('providerId')} data-testid="upload-provider">
                <option value="">{T('Don’t share — keep it in my record', 'لا تشارك — احتفظ به في سجلي')}</option>
                {providers.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
              <span className="helper">{T('The provider you choose can see this document in its review queue. Doctors who are treating you can also open it. Other providers cannot.', 'يرى مقدم الخدمة الذي تختاره هذا المستند في قائمة المراجعة لديه، ويمكن للأطباء المعالجين لك فتحه أيضًا. لا يمكن لمقدمي الخدمة الآخرين ذلك.')}</span>
            </Field>
            <Field label={T('Related appointment (optional)', 'الموعد المرتبط (اختياري)')} error={err.encounter}>
              <select value={f.encounter} onChange={set('encounter')} data-testid="upload-encounter">
                <option value="">{T('None', 'لا يوجد')}</option>
                {mine.map(a => <option key={a.id} value={a.encounter}>{fmtDate(a.date)} · {a.serviceName || a.visit} · {byId(providers, a.providerId)?.name} · {a.status} ({a.encounter})</option>)}
              </select>
            </Field>
          </>
        )}
        <Field label={T('Description (optional)', 'الوصف (اختياري)')} error={err.description}><textarea rows={2} value={f.description} onChange={set('description')} maxLength={UPLOAD_TEXT_MAX} /></Field>
        <Field label={T('File (PDF, JPG, JPEG or PNG, max 1.5 MB)', 'الملف (PDF أو JPG أو JPEG أو PNG، بحد أقصى 1.5 ميجابايت)')} error={err.file}>
          <input type="file" accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png" onChange={pick} />
        </Field>
        {file && url && (file.type === 'application/pdf'
          ? <iframe title={T('PDF preview', 'معاينة PDF')} src={url} style={{ width: '100%', height: 260, border: '1px solid var(--line)', borderRadius: 8 }} />
          : <img alt={T('Preview of selected file', 'معاينة الملف المحدد')} src={url} style={{ maxWidth: '100%', maxHeight: 260, borderRadius: 8 }} />)}
        {fail && <Notice type="err">{fail}</Notice>}
        <div className="row">
          <button className="btn" disabled={busy}>{busy ? T('Uploading...', 'جارٍ الرفع...') : T('Upload', 'رفع')}</button>
          <Btn type="button" o onClick={onClose} disabled={busy}>{T('Cancel', 'إلغاء')}</Btn>
        </div>
      </form>
    </Modal>
  )
}
