import { useState } from 'react'
import { Link, useParams, useNavigate } from 'react-router-dom'
import {
  Sparkles, CheckCircle2, AlertTriangle, FileText, Edit3, Save,
  XCircle, Printer, Download, Clock, User, ShieldCheck, History,
  ChevronDown, MessageSquare, Play, Pause, Stethoscope
} from 'lucide-react'
import { useDemo } from '../../context/DemoContext'
import { Page, Btn, Notice, Badge, Crumbs, Table, Modal, ScopeNote } from '../../components/common/ui'
import { byId, doctors, providers } from '../../data/mockProviders'
import { patients } from '../../data/mockPatients'
import useCurrentUser from '../../hooks/useCurrentUser'
import { fmtDate } from '../../utils/format'
import { originOf, ORIGIN, staffAccess, aiReleased } from '../../services/recordAccess'

// Draft status labels (the stored status stays English; only the label is translated).
const DRAFT_STATUS_AR = { 'Pending Review': 'بانتظار المراجعة', 'Under Review': 'قيد المراجعة', Approved: 'معتمدة', Rejected: 'مرفوضة' }
const draftStatus = (st, ar) => (ar ? DRAFT_STATUS_AR[st] || st : st)
const fmtWhen = (iso, ar) => new Date(iso).toLocaleString(ar ? 'ar-EG-u-nu-latn' : undefined)

export function DoctorAIReportsList() {
  const s = useDemo()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const { staffId } = useCurrentUser()
  const [statusFilter, setStatusFilter] = useState('')
  const [query, setQuery] = useState('')

  // AI clinical documentation drafts for this doctor only
  const aiReports = s.reports.filter(
    r => r.doctorId === staffId && (r.category === 'Clinical Documentation' || r.type === 'Consultation Note' || r.soap)
  )

  const filtered = aiReports.filter(r => {
    if (statusFilter && r.status !== statusFilter) return false
    if (query) {
      const q = query.toLowerCase()
      const pat = byId(patients, r.patientId)
      const matchPat = pat && pat.name.toLowerCase().includes(q)
      const matchEnc = r.encounter && r.encounter.toLowerCase().includes(q)
      const matchName = r.name && r.name.toLowerCase().includes(q)
      if (!matchPat && !matchEnc && !matchName) return false
    }
    return true
  })

  return (
    <Page
      title={L('AI report review', 'مراجعة تقارير الذكاء الاصطناعي')}
      sub={L('Review, edit and sign drafted consultation notes. Nothing is filed until you sign.', 'راجع مسودات ملاحظات الاستشارة وعدّلها ووقّعها. لا يُحفظ شيء في السجل قبل توقيعك.')}
    >
      <ScopeNote gap={L('D-10 · deferred', 'D-10 · مؤجّل')} title={L('Prototype outside V1 scope', 'نموذج أولي خارج نطاق الإصدار الأول')}>
        {L('AI-drafted notes (D-10) are deferred and V1 ships without AI. Drafts here are sample data; signing updates local demo data only.',
          'الملاحظات التي يصوغها الذكاء الاصطناعي (D-10) مؤجّلة، والإصدار الأول يصدر بدون ذكاء اصطناعي. المسودات هنا بيانات نموذجية، والتوقيع يحدّث بيانات العرض التجريبي المحلية فقط.')}
      </ScopeNote>
      <div className="notice ai" style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
        <Sparkles size={24} color="#A24C26" />
        <div>
          <b>{L('Physician Gatekeeper Policy:', 'سياسة اعتماد الطبيب:')}</b>{' '}
          {L('All AI-generated clinical documentation is strictly held in draft status. Reports are never shown to the patient until the licensed physician has verified and signed them, and then released them in a separate step.',
            'يبقى كل توثيق سريري يُنشئه الذكاء الاصطناعي مسودة. لا تظهر التقارير للمريض إلا بعد أن يتحقق منها الطبيب المرخّص ويوقّعها، ثم يصدرها في خطوة منفصلة.')}
        </div>
      </div>

      {/* Filter Bar */}
      <div className="card grid" style={{ gap: 14 }}>
        <label>
          {L('Search Patient or Encounter', 'ابحث عن مريض أو زيارة')}
          <input
            value={query}
            onChange={e => setQuery(e.target.value)}
            placeholder={L('e.g. Marwan Mohamed, #ENC-1022...', 'مثال: Marwan Mohamed، ‎#ENC-1022...')}
          />
        </label>
        <label>
          {L('Report Lifecycle Status', 'حالة التقرير')}
          <select value={statusFilter} onChange={e => setStatusFilter(e.target.value)}>
            <option value="">{L('All Statuses', 'كل الحالات')}</option>
            <option value="Pending Review">{L('Pending Review', 'بانتظار المراجعة')}</option>
            <option value="Under Review">{L('Under Review', 'قيد المراجعة')}</option>
            <option value="Approved">{L('Approved (signed)', 'معتمدة (موقّعة)')}</option>
            <option value="Rejected">{L('Rejected', 'مرفوضة')}</option>
          </select>
        </label>
      </div>

      {/* Reports Table */}
      <Table
        rows={filtered}
        empty={L('No AI clinical reports currently pending review.', 'لا توجد تقارير سريرية بالذكاء الاصطناعي بانتظار المراجعة حاليًا.')}
        cols={[
          {
            h: L('Encounter & Title', 'الزيارة والعنوان'),
            render: r => (
              <div>
                <Link className="pl" to={`/doctor/ai-reports/${r.id}`}>
                  <b>{r.name}</b>
                </Link>
                <div className="mu" style={{ fontSize: 12 }}>{r.encounter} | {fmtDate(r.date)}</div>
              </div>
            )
          },
          {
            h: L('Patient', 'المريض'),
            render: r => {
              const p = byId(patients, r.patientId)
              return p ? (
                <div>
                  <Link className="pl" to={`/doctor/patients/${p.id}`}>{p.name}</Link>
                  <div className="mu" style={{ fontSize: 11 }}>{L('ID', 'الرقم')}: <bdi>{p.id}</bdi></div>
                </div>
              ) : '-'
            }
          },
          {
            h: L('AI Confidence', 'ثقة الذكاء الاصطناعي'),
            render: r => (
              <span className="badge ai" style={{ fontSize: 11 }}>
                <Sparkles size={11} />
                <span>{r.confidenceScore ? (ar ? `${r.confidenceScore}% (توضيحي)` : `${r.confidenceScore}% (illustrative)`) : L('Illustrative', 'توضيحي')}</span>
              </span>
            )
          },
          {
            h: L('Status', 'الحالة'),
            render: r => {
              const colorClass =
                r.status === 'Approved' ? 'badge success' :
                r.status === 'Rejected' ? 'badge err' :
                r.status === 'Pending Review' ? 'badge warn' : 'badge'
              return <span className={colorClass}>{r.status === 'Approved' ? (aiReleased(r) ? L('Approved · released', 'معتمدة · صادرة') : L('Approved · not released', 'معتمدة · لم تصدر')) : draftStatus(r.status, ar)}</span>
            }
          },
          {
            h: L('Version', 'الإصدار'),
            render: r => <span className="mu">v{r.version || 1}</span>
          },
          {
            h: L('Actions', 'الإجراءات'),
            render: r => (
              <Btn to={`/doctor/ai-reports/${r.id}`}>
                {r.status === 'Approved' ? L('View Final Report', 'عرض التقرير النهائي') : L('Review & Sign', 'مراجعة وتوقيع')}
              </Btn>
            )
          }
        ]}
      />
    </Page>
  )
}

const SOAP_KEYS = [
  { k: 'subjective', l: 'S', title: 'Subjective (Chief Complaint & History)', titleAr: 'الذاتي (الشكوى الرئيسية والتاريخ المرضي)' },
  { k: 'objective', l: 'O', title: 'Objective (Physical Findings & Vitals)', titleAr: 'الموضوعي (الفحص السريري والعلامات الحيوية)' },
  { k: 'assessment', l: 'A', title: 'Assessment & Clinical Impression', titleAr: 'التقييم والانطباع السريري' },
  { k: 'plan', l: 'P', title: 'Plan (Rx, Diagnostics, Follow-up)', titleAr: 'الخطة (العلاج، الفحوص، المتابعة)' }
]

export function DoctorAIReportDetail() {
  const { id } = useParams()
  const s = useDemo()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)

  // Direct URLs follow the record rule: own AI drafts in any state, colleagues' notes once signed (with a care
  // relationship). Lab results, uploads and other doctors' unsigned drafts are "not found" here.
  const report = s.reports.find(r => r.id === id && originOf(r) === ORIGIN.AI && staffAccess(s, s.actor, r) === 'content')
  const patient = report ? byId(patients, report.patientId) : null
  const { staffId } = useCurrentUser()
  const doctor = report ? byId(doctors, report.doctorId) : byId(doctors, staffId)

  // Editing state for SOAP note
  const [isEditing, setIsEditing] = useState(false)
  const [soapData, setSoapData] = useState({
    subjective: report?.soap?.subjective || '',
    objective: report?.soap?.objective || '',
    assessment: report?.soap?.assessment || '',
    plan: report?.soap?.plan || ''
  })

  // Illustrative audio card (no recording exists in this demo)
  const [isPlayingAudio, setIsPlayingAudio] = useState(false)

  // Rejection dialog
  const [showRejectModal, setShowRejectModal] = useState(false)
  const [rejectReason, setRejectReason] = useState('')
  const [rejectErr, setRejectErr] = useState('')

  // Approval dialog — nothing is pre-ticked or pre-written on the clinician's behalf (REC-04).
  const [showSignModal, setShowSignModal] = useState(false)
  const emptyChecks = { subjective: false, objective: false, assessment: false, plan: false, attest: false }
  const [checks, setChecks] = useState(emptyChecks)
  const [doctorNotes, setDoctorNotes] = useState('')
  const [approveErr, setApproveErr] = useState('')
  const [actionNotice, setActionNotice] = useState(null) // { type, text }
  const [showRelease, setShowRelease] = useState(false)

  if (!report) {
    return (
      <div>
        <Notice type="err">
          {L('AI Clinical Report not found.', 'لم يُعثر على التقرير السريري.')} <Link to="/doctor/ai-reports">{L('Back to AI Reports', 'العودة إلى تقارير الذكاء الاصطناعي')}</Link>
        </Notice>
      </div>
    )
  }

  const isApproved = report.status === 'Approved'
  const isRejected = report.status === 'Rejected'
  const isDecided = isApproved || isRejected
  const saved = report.soap || {}
  const hasUnsaved = isEditing || SOAP_KEYS.some(({ k }) => (soapData[k] || '') !== (saved[k] || ''))
  const doneCount = Object.values(checks).filter(Boolean).length
  const allChecked = doneCount === Object.keys(emptyChecks).length
  const history = report.history || []

  const handleSaveDraft = () => {
    s.updateSOAPNote(report.id, soapData)
    setIsEditing(false)
    setActionNotice({ type: '', text: L('Your edits were saved to the draft (new version). The draft still needs your approval before it becomes part of the record.', 'حُفظت تعديلاتك في المسودة (إصدار جديد). ما زالت المسودة تحتاج إلى اعتمادك قبل أن تصبح جزءًا من السجل.') })
  }

  const handleCancelEdit = () => {
    setSoapData({ subjective: saved.subjective || '', objective: saved.objective || '', assessment: saved.assessment || '', plan: saved.plan || '' })
    setIsEditing(false)
  }

  const openApprove = () => {
    setChecks(emptyChecks)
    setDoctorNotes('')
    setApproveErr('')
    setShowSignModal(true)
  }

  const handleApprove = e => {
    e.preventDefault()
    if (hasUnsaved) { setApproveErr(L('Save or cancel your edits before approving.', 'احفظ تعديلاتك أو ألغِها قبل الاعتماد.')); return }
    if (!allChecked) { setApproveErr(L('Confirm each section and the attestation to approve.', 'أكّد كل قسم والإقرار حتى تعتمد المسودة.')); return }
    s.approveAIDraft(report.id, {
      name: doctor?.name || 'Clinician',
      notes: doctorNotes,
      checklist: { ...checks, at: new Date().toISOString() }
    })
    setShowSignModal(false)
    setActionNotice({ type: 'success', text: L('Draft approved. It is now shown in the patient’s record in this demo (local sample data — nothing is sent to an EHR).', 'اعتُمدت المسودة. تظهر الآن في سجل المريض في هذا العرض التجريبي (بيانات نموذجية محلية — لا يُرسل شيء إلى سجل صحي إلكتروني).') })
  }

  const handleReject = e => {
    e.preventDefault()
    if (!rejectReason.trim()) { setRejectErr(L('Give a reason for rejecting this draft.', 'اذكر سبب رفض هذه المسودة.')); return }
    s.rejectAIDraft(report.id, rejectReason.trim())
    setShowRejectModal(false)
    setActionNotice({ type: 'warn', text: L('Draft rejected. It stays out of the patient’s record.', 'رُفضت المسودة. تبقى خارج سجل المريض.') })
  }

  const statusBadge = isApproved ? 'badge success' : isRejected ? 'badge err' : 'badge warn'

  return (
    <Page
      title={report.name}
      sub={ar
        ? `الزيارة: ${report.encounter} | المريض: ${patient?.name} | الطبيب المعالج: ${doctor?.nameAr || doctor?.name}`
        : `Encounter: ${report.encounter} | Patient: ${patient?.name} | Attending: ${doctor?.name}`}
      actions={
        <div className="row">
          <button className="btn o" onClick={() => window.print()} title={L('Print or Save PDF', 'اطبع أو احفظ PDF')}>
            <Printer size={16} />
            <span>{L('Print / Export PDF', 'طباعة / تصدير PDF')}</span>
          </button>
          {!isDecided && (
            <button className="btn" onClick={openApprove} data-testid="open-approve">
              <CheckCircle2 size={16} />
              <span>{L('Review & approve', 'مراجعة واعتماد')}</span>
            </button>
          )}
        </div>
      }
    >
      <Crumbs
        items={[
          { to: '/doctor/ai-reports', l: L('AI Clinical Reports', 'التقارير السريرية بالذكاء الاصطناعي') },
          { l: report.encounter }
        ]}
      />

      {actionNotice && <Notice type={actionNotice.type}>{actionNotice.text}</Notice>}

      {/* Draft vs record status — a draft is never presented as part of the record (REC-04). */}
      {!isDecided && (
        <Notice type="warn" title={L('AI draft — not part of the patient record', 'مسودة ذكاء اصطناعي — ليست جزءًا من سجل المريض')} className="ai-draft-ribbon">
          {L('This draft is demo content. It becomes part of the record only after a clinician reviews each section and approves it. Until then the patient cannot see it.',
            'هذه المسودة محتوى تجريبي. لا تصبح جزءًا من السجل إلا بعد أن يراجع الطبيب كل قسم ويعتمده. وحتى ذلك الحين لا يراها المريض.')}
        </Notice>
      )}
      {isRejected && (
        <Notice type="err" title={L('Rejected — not released', 'مرفوضة — لم تصدر')}>
          {ar ? (
            <>رفضها {history.filter(h => h.status === 'Rejected').slice(-1)[0]?.by || 'الطبيب'}
              {report.rejectedAt ? ` في ${fmtWhen(report.rejectedAt, ar)}` : ''}. السبب: {report.rejectionReason || 'غير مسجّل'}. تبقى المسودة خارج سجل المريض.</>
          ) : (
            <>Rejected by {history.filter(h => h.status === 'Rejected').slice(-1)[0]?.by || 'the clinician'}
              {report.rejectedAt ? ` on ${new Date(report.rejectedAt).toLocaleString()}` : ''}. Reason: {report.rejectionReason || 'not recorded'}. The draft stays out of the patient’s record.</>
          )}
        </Notice>
      )}

      {/* Patient & Status Header Card */}
      <div className="card grid" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 220px), 1fr))', gap: 16 }}>
        <div>
          <span className="mu" style={{ fontSize: 12 }}>{L('Patient Identification', 'بيانات المريض')}</span>
          <h3 style={{ fontSize: 17 }}>{patient?.name}</h3>
          <p className="mu" style={{ fontSize: 12 }}>
            {L('ID', 'الرقم')}: <bdi>{patient?.id}</bdi> | {ar ? ({ Male: 'ذكر', Female: 'أنثى' })[patient?.gender] || patient?.gender : patient?.gender} | {L('DOB', 'تاريخ الميلاد')}: {fmtDate(patient?.dob)} | {L('Phone', 'الهاتف')}: <bdi>{patient?.phone}</bdi>
          </p>
          <div className="row" style={{ marginTop: 6 }}>
            <span className="badge type">{L('National ID', 'الرقم القومي')} <bdi className="mono">{patient?.nationalId || '—'}</bdi></span>
          </div>
        </div>

        <div>
          <span className="mu" style={{ fontSize: 12 }}>{L('Clinical Background', 'الخلفية السريرية')}</span>
          <div style={{ fontSize: 13, marginTop: 4 }}>
            <div><b>{L('Known Allergies:', 'الحساسية المعروفة:')}</b> <span style={{ fontWeight: 600 }}>{patient?.allergies?.join(', ') || L('None recorded', 'لا شيء مسجّل')}</span></div>
            <div><b>{L('Chronic Conditions:', 'الأمراض المزمنة:')}</b> {patient?.conditions?.join(', ') || L('None recorded', 'لا شيء مسجّل')}</div>
          </div>
        </div>

        <div>
          <span className="mu" style={{ fontSize: 12 }}>{L('Draft status', 'حالة المسودة')}</span>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 4, flexWrap: 'wrap' }}>
            <span className={statusBadge} data-testid="draft-status">{draftStatus(report.status, ar)}</span>
            {report.confidenceScore && (
              <span className="badge ai" style={{ whiteSpace: 'normal' }}>
                <Sparkles size={14} />
                <span>{ar ? `ثقة الذكاء الاصطناعي ${report.confidenceScore}% (توضيحي)` : `${report.confidenceScore}% AI confidence (illustrative)`}</span>
              </span>
            )}
          </div>
          <div style={{ fontSize: 11, color: '#635F59', marginTop: 4 }}>
            {L('Version', 'الإصدار')}: {report.version || 1} | {L('Confidence score is illustrative demo data', 'درجة الثقة بيانات تجريبية توضيحية')}
          </div>
        </div>
      </div>

      {/* Illustrative audio & sample transcript */}
      <div className="card" style={{ display: 'grid', gap: 14 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <button
              type="button"
              className="btn o"
              style={{ width: 38, height: 38, borderRadius: '50%', padding: 0 }}
              onClick={() => setIsPlayingAudio(!isPlayingAudio)}
              aria-pressed={isPlayingAudio}
              aria-label={L('Audio preview (demo — no recording exists)', 'معاينة الصوت (تجريبي — لا يوجد تسجيل)')}
            >
              {isPlayingAudio ? <Pause size={18} /> : <Play size={18} />}
            </button>
            <div>
              <b style={{ fontSize: 15 }}>{L('Consultation audio (illustrative)', 'صوت الاستشارة (توضيحي)')}</b>
              <div className="mu" style={{ fontSize: 12 }}>
                {report.audioDuration ? (ar ? `مدة نموذجية: ${report.audioDuration} · ` : `Sample duration: ${report.audioDuration} · `) : ''}{L('No recording exists in this demo; the transcript below is sample text.', 'لا يوجد تسجيل في هذا العرض التجريبي؛ النص أدناه نص نموذجي.')}
              </div>
            </div>
          </div>
          {isPlayingAudio && <span className="badge ai">{L('Demo — no audio plays', 'تجريبي — لا يُشغَّل صوت')}</span>}
        </div>

        <div style={{ background: '#FBF8F3', borderRadius: 10, border: '1px solid var(--line)', padding: 14, maxHeight: 220, overflowY: 'auto', display: 'grid', gap: 8 }}>
          {(report.transcript || []).length === 0 && <span className="mu" style={{ fontSize: 13 }}>{L('No sample transcript for this draft.', 'لا يوجد نص نموذجي لهذه المسودة.')}</span>}
          {(report.transcript || []).map((t, idx) => (
            <div key={idx} style={{ fontSize: 13, display: 'flex', gap: 8 }}>
              <span style={{ color: '#635F59', fontFamily: 'monospace', minWidth: 44 }}>{t.time}</span>
              <span style={{ fontWeight: 700, color: t.speaker.startsWith('Doctor') ? 'var(--teal-d)' : 'var(--navy)' }}>
                {t.speaker}:
              </span>
              <span>{t.text}</span>
            </div>
          ))}
        </div>
      </div>

      {/* Structured SOAP Note Editor & Review */}
      <div className="card" style={{ display: 'grid', gap: 18 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, flexWrap: 'wrap', borderBottom: '1px solid var(--line)', paddingBottom: 12 }}>
          <div>
            <h3 style={{ fontSize: 18 }}>{ar ? `ملاحظة SOAP منظَّمة${isApproved ? '' : ' (مسودة)'}` : `Structured SOAP Note ${isApproved ? '' : '(draft)'}`}</h3>
            <p className="mu" style={{ fontSize: 12 }}>
              {isApproved ? L('Approved by a clinician. Locked in this demo.', 'اعتمدها طبيب. مقفلة في هذا العرض التجريبي.') : L('Sample draft content. Review and correct each section before approving.', 'محتوى مسودة نموذجي. راجع كل قسم وصحّحه قبل الاعتماد.')}
            </p>
          </div>
          {!isDecided && (
            <div className="row">
              {isEditing ? (
                <>
                  <button className="btn" onClick={handleSaveDraft}>
                    <Save size={15} />
                    <span>{L('Save SOAP Changes', 'حفظ تعديلات SOAP')}</span>
                  </button>
                  <Btn o onClick={handleCancelEdit}>{L('Cancel', 'إلغاء')}</Btn>
                </>
              ) : (
                <Btn o onClick={() => setIsEditing(true)}>
                  <Edit3 size={15} />
                  <span>{L('Edit Note Sections', 'تعديل أقسام الملاحظة')}</span>
                </Btn>
              )}
            </div>
          )}
        </div>

        <div className="grid" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 320px), 1fr))', gap: 18 }}>
          {SOAP_KEYS.map(({ k, l, title: titleEn, titleAr }) => { const title = ar ? titleAr : titleEn; return (
            <div key={k} style={{ border: '1px solid var(--line)', borderRadius: 10, padding: 16, background: '#fff' }}>
              <div style={{ fontWeight: 800, color: 'var(--teal-d)', marginBottom: 8, display: 'flex', alignItems: 'center', gap: 6 }}>
                <span className="badge" style={{ padding: '2px 8px' }}>{l}</span>
                <span>{title}</span>
              </div>
              {isEditing ? (
                <textarea rows={5} aria-label={title} value={soapData[k]} onChange={e => setSoapData({ ...soapData, [k]: e.target.value })} />
              ) : (
                <p style={{ fontSize: 14, lineHeight: 1.6, whiteSpace: 'pre-line' }}>{soapData[k] || <span className="mu">{L('Not recorded in this draft.', 'غير مسجّل في هذه المسودة.')}</span>}</p>
              )}
            </div>
          ) })}
        </div>
      </div>

      {/* Illustrative AI notes — not clinical advice */}
      <div className="grid" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 320px), 1fr))' }}>
        <div className="card" style={{ borderInlineStart: '4px solid #8A5A00', display: 'grid', gap: 8 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, color: '#8A5A00', fontWeight: 700 }}>
            <AlertTriangle size={18} />
            <span>{L('Points flagged in the draft (illustrative)', 'نقاط نبّهت إليها المسودة (توضيحي)')}</span>
          </div>
          <p className="helper">{L('Sample text from the AI preview. Not clinical advice — the clinician decides.', 'نص نموذجي من معاينة الذكاء الاصطناعي. ليس نصيحة سريرية — القرار للطبيب.')}</p>
          <ul style={{ margin: 0, paddingInlineStart: 18, fontSize: 13, display: 'grid', gap: 4 }}>
            {(report.warnings || []).length === 0 && <li className="mu">{L('None in this draft.', 'لا شيء في هذه المسودة.')}</li>}
            {(report.warnings || []).map((w, idx) => <li key={idx}>{w}</li>)}
          </ul>
        </div>

        <div className="card" style={{ borderInlineStart: '4px solid var(--teal)', display: 'grid', gap: 8 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, color: 'var(--teal-d)', fontWeight: 700 }}>
            <CheckCircle2 size={18} />
            <span>{L('Follow-up suggested in the draft (illustrative)', 'متابعة مقترحة في المسودة (توضيحي)')}</span>
          </div>
          <p className="helper">{L('Sample text. Nothing here is ordered or scheduled.', 'نص نموذجي. لا يُطلب أو يُجدول شيء من هنا.')}</p>
          <ul style={{ margin: 0, paddingInlineStart: 18, fontSize: 13, display: 'grid', gap: 4 }}>
            {(report.recommendations || []).length === 0 && <li className="mu">{L('None in this draft.', 'لا شيء في هذه المسودة.')}</li>}
            {(report.recommendations || []).map((r, idx) => <li key={idx}>{r}</li>)}
          </ul>
        </div>
      </div>

      {/* Decision */}
      {isApproved ? (
        <div className="card" data-testid="approved-banner" style={{ background: '#E8F0DC', border: '1px solid #DCEBE4', display: 'grid', gap: 8 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, color: '#3C6B1F' }}>
            <ShieldCheck size={24} />
            <b style={{ fontSize: 16 }}>{L('Approved by clinician', 'اعتمدها الطبيب')}</b>
          </div>
          <div style={{ fontSize: 13, color: '#183D35', display: 'grid', gap: 4 }}>
            <div><b>{L('Approved by:', 'اعتمدها:')}</b> {report.doctorApproval?.approvedBy || L('Not recorded', 'غير مسجّل')}</div>
            <div><b>{L('Approved at:', 'وقت الاعتماد:')}</b> {report.doctorApproval?.approvedAt ? fmtWhen(report.doctorApproval.approvedAt, ar) : L('Not recorded', 'غير مسجّل')}</div>
            <div><b>{L('Sign-off reference (demo, not a cryptographic signature):', 'مرجع الاعتماد (تجريبي، ليس توقيعًا مشفّرًا):')}</b> <bdi style={{ fontFamily: 'monospace' }}>{report.doctorApproval?.digitalSignature || L('Not recorded', 'غير مسجّل')}</bdi></div>
            {report.doctorApproval?.doctorNotes ? <div><b>{L('Clinician note:', 'ملاحظة الطبيب:')}</b> “{report.doctorApproval.doctorNotes}”</div> : null}
          </div>
          {aiReleased(report) ? (
            <p data-testid="ai-released" style={{ margin: 0, fontSize: 13, color: '#183D35' }}>
              <b>{L('Released to the patient', 'صدرت للمريض')}</b> · {report.release?.at ? fmtWhen(report.release.at, ar) : ''}{report.release?.by ? ` · ${report.release.by}` : ''}
            </p>
          ) : (
            <div className="row" style={{ gap: 10, flexWrap: 'wrap', alignItems: 'center' }} data-testid="ai-not-released">
              <span style={{ fontSize: 13, color: '#183D35' }}><b>{L('Not released.', 'لم تصدر.')}</b> {L('Signed notes stay out of the patient’s view until you release them.', 'تبقى الملاحظات الموقّعة بعيدة عن نظر المريض حتى تصدرها.')}</span>
              {report.doctorId === staffId && <Btn size="s" data-testid="ai-release" onClick={() => setShowRelease(true)}>{L('Release to patient…', 'إصدار للمريض…')}</Btn>}
            </div>
          )}
        </div>
      ) : !isRejected && (
        <div className="card" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
          <div>
            <b style={{ fontSize: 15 }}>{L('Ready to decide on this draft?', 'هل أنت مستعد لاتخاذ قرار بشأن هذه المسودة؟')}</b>
            <p className="mu" style={{ fontSize: 13 }}>
              {L('Approving signs and locks the note. The patient sees it only after you release it in a separate step. Rejecting keeps it out of the record.',
                'الاعتماد يوقّع الملاحظة ويقفلها. لا يراها المريض إلا بعد أن تصدرها في خطوة منفصلة. الرفض يبقيها خارج السجل.')}
              {hasUnsaved && L(' Save or cancel your edits first.', ' احفظ تعديلاتك أو ألغِها أولًا.')}
            </p>
          </div>
          <div className="row">
            <button className="btn danger o" onClick={() => { setRejectReason(''); setRejectErr(''); setShowRejectModal(true) }}>
              <XCircle size={16} />
              <span>{L('Reject draft', 'رفض المسودة')}</span>
            </button>
            <button className="btn" onClick={openApprove} disabled={hasUnsaved}>
              <CheckCircle2 size={16} />
              <span>{L('Review & approve', 'مراجعة واعتماد')}</span>
            </button>
          </div>
        </div>
      )}

      {/* Review history */}
      <div className="card" style={{ display: 'grid', gap: 8 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <History size={18} aria-hidden="true" />
          <b>{L('Review history', 'سجل المراجعة')}</b>
        </div>
        <ol style={{ margin: 0, paddingInlineStart: 18, fontSize: 13, display: 'grid', gap: 4 }} data-testid="draft-history">
          <li>{L('Draft created (demo data)', 'أُنشئت المسودة (بيانات تجريبية)')}{report.date ? ` · ${fmtDate(report.date)}` : ''} · {L('version 1', 'الإصدار 1')}</li>
          {history.map((h, i) => (
            <li key={i}>
              <b>{draftStatus(h.status, ar)}</b> · {fmtWhen(h.at, ar)} · {h.by} · {L('version', 'الإصدار')} {h.version}
              {h.note ? ` · “${h.note}”` : ''}
            </li>
          ))}
          {isApproved && !history.some(h => h.status === 'Approved') && (
            <li><b>{draftStatus('Approved', ar)}</b> · {report.doctorApproval?.approvedBy || L('not recorded', 'غير مسجّل')} {L('(sample record)', '(سجل نموذجي)')}</li>
          )}
        </ol>
      </div>

      {/* Approval dialog */}
      {showRelease && (
        <Modal title={L('Release this note to the patient?', 'إصدار هذه الملاحظة للمريض؟')} onClose={() => setShowRelease(false)}>
          <p className="mu">{L('The patient will see this signed consultation note in their Reports and medical record. It stays locked. This is a demo: nothing is sent and no notification is delivered.',
            'سيرى المريض ملاحظة الاستشارة الموقّعة هذه في تقاريره وسجله الطبي، وتبقى مقفلة. هذا عرض تجريبي: لا يُرسل شيء ولا يُسلَّم أي إشعار.')}</p>
          <div className="dialog-actions">
            <Btn data-testid="ai-release-confirm" onClick={() => { const r = s.releaseAIDraft(report.id); setShowRelease(false); setActionNotice(r.ok ? { type: 'success', text: L('Released to the patient.', 'صدرت للمريض.') } : { type: 'err', text: L('This note could not be released.', 'تعذّر إصدار هذه الملاحظة.') }) }}>{L('Release to patient', 'إصدار للمريض')}</Btn>
            <Btn o onClick={() => setShowRelease(false)}>{L('Cancel', 'إلغاء')}</Btn>
          </div>
        </Modal>
      )}
      {showSignModal && (
        <Modal title={L('Approve AI draft', 'اعتماد مسودة الذكاء الاصطناعي')} onClose={() => setShowSignModal(false)}>
          <form onSubmit={handleApprove} style={{ display: 'grid', gap: 14 }} noValidate data-testid="approve-form">
            <p className="mu" style={{ fontSize: 13 }}>
              {L('Confirm that you have reviewed each section yourself. Nothing is pre-ticked: approval is your explicit decision.', 'أكّد أنك راجعت كل قسم بنفسك. لا يوجد شيء محدد مسبقًا: الاعتماد قرارك الصريح.')}
            </p>
            <fieldset style={{ border: 0, padding: 0, margin: 0, display: 'grid', gap: 8 }}>
              <legend className="helper" style={{ marginBottom: 6 }}>{ar ? `${doneCount} من 5 مؤكَّدة` : `${doneCount} of 5 confirmed`}</legend>
              {SOAP_KEYS.map(({ k, title, titleAr }) => (
                <label key={k} className="check">
                  <input type="checkbox" checked={checks[k]} onChange={e => { setChecks(c => ({ ...c, [k]: e.target.checked })); setApproveErr('') }} />
                  <span>{L('I reviewed', 'راجعت')} <b>{ar ? titleAr : title}</b></span>
                </label>
              ))}
              <label className="check">
                <input type="checkbox" checked={checks.attest} onChange={e => { setChecks(c => ({ ...c, attest: e.target.checked })); setApproveErr('') }} />
                <span>{L('I confirm this note is accurate and I approve it as the clinical record (demo attestation).', 'أؤكد أن هذه الملاحظة دقيقة وأعتمدها سجلًا سريريًا (إقرار تجريبي).')}</span>
              </label>
            </fieldset>
            <label>
              {L('Clinician note (optional)', 'ملاحظة الطبيب (اختياري)')}
              <textarea rows={3} value={doctorNotes} onChange={e => setDoctorNotes(e.target.value)} />
            </label>
            <div style={{ border: '1px solid var(--line)', padding: 12, borderRadius: 8, background: '#FBF8F3', fontSize: 12, display: 'grid', gap: 4 }}>
              <div><b>{L('Clinician:', 'الطبيب:')}</b> {ar ? doctor?.nameAr || doctor?.name : doctor?.name}{doctor?.title && !ar ? ` (${doctor.title})` : ''}</div>
              <div><b>{L('Affiliation:', 'جهة العمل:')}</b> {(ar ? byId(providers, doctor?.providerId)?.nameAr : null) || byId(providers, doctor?.providerId)?.name || L('Not recorded', 'غير مسجّل')}</div>
              <div><b>{L('Sign-off:', 'الاعتماد:')}</b> {L('a demo reference is stored with the approval. It is not a cryptographic or legally binding signature.', 'يُحفظ مرجع تجريبي مع الاعتماد. ليس توقيعًا مشفّرًا ولا ملزمًا قانونيًا.')}</div>
            </div>
            {approveErr && <span className="field-err" role="alert">{approveErr}</span>}
            <div className="dialog-actions">
              <Btn type="submit" disabled={!allChecked || hasUnsaved} data-testid="approve-submit">{L('Approve draft', 'اعتماد المسودة')}</Btn>
              <Btn type="button" o onClick={() => setShowSignModal(false)}>{L('Cancel', 'إلغاء')}</Btn>
            </div>
          </form>
        </Modal>
      )}

      {/* Rejection dialog */}
      {showRejectModal && (
        <Modal title={L('Reject AI draft', 'رفض مسودة الذكاء الاصطناعي')} onClose={() => setShowRejectModal(false)}>
          <form onSubmit={handleReject} style={{ display: 'grid', gap: 14 }} noValidate>
            <p className="mu" style={{ fontSize: 13 }}>
              {L('Say why this draft can’t be used. The reason is kept in the demo review history.', 'وضّح لماذا لا يمكن استخدام هذه المسودة. يُحفظ السبب في سجل المراجعة التجريبي.')}
            </p>
            <label>
              {L('Reason for rejecting', 'سبب الرفض')}
              <textarea
                rows={3}
                value={rejectReason}
                aria-invalid={!!rejectErr}
                onChange={e => { setRejectReason(e.target.value); if (rejectErr) setRejectErr('') }}
                placeholder={L('e.g. Sections don’t match the consultation', 'مثال: الأقسام لا تطابق الاستشارة')}
              />
              {rejectErr && <span className="field-err" role="alert">{rejectErr}</span>}
            </label>
            <div className="dialog-actions">
              <Btn type="submit" variant="danger">{L('Reject draft', 'رفض المسودة')}</Btn>
              <Btn type="button" o onClick={() => setShowRejectModal(false)}>{L('Cancel', 'إلغاء')}</Btn>
            </div>
          </form>
        </Modal>
      )}
    </Page>
  )
}
