import ResultTable from '../../components/common/ResultTable'
import AnalyteCards from '../../components/common/AnalyteCards'
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ChevronLeft, Sparkles, Printer, Download, FileText, CheckCircle2, AlertTriangle, ShieldCheck } from 'lucide-react'
import { useDemo } from '../../context/DemoContext'
import useCurrentUser from '../../hooks/useCurrentUser'
import { providers, byId } from '../../data/mockProviders'
import { Page, Btn, Badge, Table, Notice, KV, Crumbs, Segmented, useLoading, Skeleton } from '../../components/common/ui'
import FilePreview, { ReviewSummary } from '../../components/common/FilePreview'
import PatientProfile from '../../components/patient/PatientProfile'
import UploadReportModal, { CATS } from '../../components/patient/UploadReportModal'
import { fmtDate } from '../../utils/format'
import { reportCat } from '../../utils/labels'
import { patientReports, patientCanSee, patientStatusLabel, originOf, ORIGIN, isReleased } from '../../services/recordAccess'

export const Record = () => {
  const { patientId } = useCurrentUser()
  const ar = useDemo().lang === 'ar'
  return (
    <Page
      title={ar ? 'السجل الطبي' : 'Medical record'}
      sub={ar ? 'تاريخك لدى مقدمي الخدمة الذين زرتهم.' : 'Your history across the providers you have visited.'}
    >
      <PatientProfile patientId={patientId} viewer="patient" reportTo={r => '/patient/reports/' + r.id} />
    </Page>
  )
}

export function Reports() {
  const s = useDemo()
  const { patientId } = useCurrentUser()
  const load = useLoading()
  const [open, setOpen] = useState(false)
  const [ok, setOk] = useState('')
  const [f, setF] = useState({ cat: '', status: '', from: '', to: '' })
  const set = k => e => setF({ ...f, [k]: e.target.value })
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)

  // One visibility rule (services/recordAccess): released results, notes the doctor released, own uploads.
  // "Reviewed" lab results and approved-but-unreleased AI notes stay internal.
  const mine = patientReports(s, patientId)
  const statusOf = r => patientStatusLabel(r)
  const sourceOf = r => (r.source === 'patient' ? L('Uploaded by you', 'رفعته أنت') : r.source === 'ai_engine' ? L('Consultation note (signed by your doctor)', 'ملاحظة استشارة (وقّعها طبيبك)') : L('Issued by the facility', 'صادر عن المنشأة'))

  const rows = mine.filter(
    r =>
      (!f.cat || r.category === f.cat) &&
      (!f.status || statusOf(r) === f.status) &&
      (!f.from || r.date >= f.from) &&
      (!f.to || r.date <= f.to)
  )

  return (
    <Page
      title={L('Reports', 'التقارير')}
      sub={L('Reports appear here after the provider releases them.', 'تظهر التقارير هنا بعد أن يصدرها مقدم الخدمة.')}
      actions={<Btn onClick={() => { setOk(''); setOpen(true) }}>{L('Upload a document', 'رفع مستند')}</Btn>}
    >
      {ok && <Notice>{ok}</Notice>}

      <div className="card grid">
        <label>
          {L('Category', 'الفئة')}
          <select value={f.cat} onChange={set('cat')}>
            <option value="">{L('All categories', 'كل الفئات')}</option>
            {CATS.map(c => (
              <option key={c} value={c}>{reportCat(c, ar)}</option>
            ))}
          </select>
        </label>
        <label>
          {L('Status', 'الحالة')}
          <select value={f.status} onChange={set('status')}>
            <option value="">{L('All statuses', 'كل الحالات')}</option>
            {[...new Set(mine.map(statusOf))].map(x => (
              <option key={x} value={x}>{ar ? patientStatusLabel(mine.find(r => statusOf(r) === x), true) : x}</option>
            ))}
          </select>
        </label>
        <label>
          {L('From date', 'من تاريخ')}
          <input type="date" value={f.from} onChange={set('from')} />
        </label>
        <label>
          {L('To date', 'إلى تاريخ')}
          <input type="date" value={f.to} onChange={set('to')} />
        </label>
      </div>

      {load ? (
        <Skeleton />
      ) : (
        <Table
          rows={rows}
          empty={mine.length ? L('No reports match your filters.', 'لا توجد تقارير تطابق الفلاتر.') : L('No medical reports available yet.', 'لا توجد تقارير طبية بعد.')}
          listRow={r => ({ title: r.name, sub: <>{byId(providers, r.providerId)?.name || (r.source === 'patient' ? L('Uploaded by you', 'رفعته أنت') : reportCat(r.category, ar))} · <bdi>{fmtDate(r.date)}</bdi></>, lead: <FileText size={18} />, to: '/patient/reports/' + r.id })}
          cols={[
            { h: L('Document title', 'عنوان المستند'), k: 'name' },
            { h: L('Category', 'الفئة'), render: r => reportCat(r.category, ar) },
            { h: L('Source', 'المصدر'), render: sourceOf },
            { h: L('Date', 'التاريخ'), render: r => <bdi>{fmtDate(r.date)}</bdi> },
            {
              h: L('Status', 'الحالة'),
              render: r => <span className={r.source === 'patient' ? (r.status === 'Reviewed' ? 'badge navy' : 'badge warn') : 'badge success'} data-testid="patient-report-status">{patientStatusLabel(r, ar)}</span>
            },
            {
              h: L('Actions', 'الإجراءات'),
              render: r => (
                <div className="row">
                  <Btn o to={'/patient/reports/' + r.id}>{L('View report', 'عرض التقرير')}</Btn>
                  {originOf(r) !== ORIGIN.UPLOAD && (
                    <Btn o to="/patient/assistant">{L('Ask the assistant', 'اسأل المساعد')}</Btn>
                  )}
                </div>
              )
            }
          ]}
        />
      )}

      {open && (
        <UploadReportModal
          onClose={() => setOpen(false)}
          onDone={(id, t) => {
            setOpen(false)
            setOk(ar
              ? `اكتمل الرفع: «${t}» (${id}) أُضيف كملف رفعه المريض. حُفظ في سجلك وينتظر اطلاع فريق الرعاية.`
              : 'Upload complete: "' + t + '" (' + id + ') was added as "Uploaded by Patient". It is recorded in your profile and pending clinical review.'
            )
          }}
        />
      )}
    </Page>
  )
}

export function ReportDetail() {
  const { id } = useParams()
  const s = useDemo()
  const { patientId } = useCurrentUser()
  // Direct URLs use the same rule as the list: an unreleased draft or result is "not found" for the patient.
  const r = s.reports.find(x => x.id === id && patientCanSee(x, patientId))
  const [view, setView] = useState('ranges')

  if (!r) {
    return (
      <div>
        <Notice type="err">
          {s.lang === 'ar' ? 'التقرير غير موجود أو لا يُسمح لك بعرضه.' : 'Report not found or you are not authorized to view this document.'} <Link to="/patient/reports">{s.lang === 'ar' ? 'العودة إلى التقارير' : 'Back to Reports'}</Link>
        </Notice>
      </div>
    )
  }

  const mine = r.source === 'patient'
  const isAI = r.source === 'ai_engine' || r.category === 'Clinical Documentation'
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const prov = byId(providers, r.providerId)?.name || (mine ? L('Not shared with a provider', 'لم يُشارك مع مقدم خدمة') : L('Care facility', 'منشأة رعاية'))

  return (
    <div className="page-enter">
      {/* P-31: forest header band — back, title, provider · release date, sample/schema tags */}
      <header className="report-hero">
        <div className="rh-bar">
          <Link to="/patient/reports" className="rh-btn" aria-label={ar ? 'رجوع إلى التقارير' : 'Back to reports'}><ChevronLeft size={20} className="dir-icon" aria-hidden="true" /></Link>
          <span className="grow" />
          <button type="button" className="rh-btn" onClick={() => window.print()} aria-label={ar ? 'طباعة' : 'Print report'}><Printer size={18} aria-hidden="true" /></button>
        </div>
        <h1>{r.name}</h1>
        <p className="rh-meta">{prov} · {isReleased(r) || r.release?.status === 'released' ? (ar ? 'صدر ' : 'released ') : ''}<bdi>{fmtDate(r.date)}</bdi> · {reportCat(r.category, ar)}</p>
        <div className="rh-tags">
          <Badge>{patientStatusLabel(r, ar)}</Badge>
          {ar ? <span className="tag on-dark">بيانات نموذجية · ليست سريرية</span> : <span className="tag on-dark" dir="ltr">SAMPLE DATA · not clinical</span>}
          {!mine && !isAI && (ar ? <span className="tag on-dark">نموذج العرض · <bdi dir="ltr">DEC-14</bdi></span> : <span className="tag on-dark" dir="ltr">SCHEMA · DEC-14</span>)}
          {isAI && (ar ? <span className="tag on-dark">مسودة ذكاء اصطناعي · نموذج أولي</span> : <span className="tag on-dark" dir="ltr">AI DRAFT · PROTOTYPE</span>)}
        </div>
      </header>

      {mine && (
        <>
          <Notice type="warn">
            {ar
              ? `هذا مستند رفعته أنت. يُحفظ في سجلك الخاص ليرجع إليه فريق الرعاية، ولم يغيّره MedMind. وهو ليس نتيجة متحققًا منها${r.status === 'Reviewed' ? '؛ «اطّلع عليه فريق الرعاية» يعني فقط أن طبيبًا أو المعمل نظر إليه' : ''}.`
              : <>This is a document you uploaded. It is kept in your private record for your care team’s reference and has not been altered by MedMind. It is not a verified result{r.status === 'Reviewed' ? ': “seen by your care team” only means a clinician or the laboratory looked at it' : ''}.</>}
          </Notice>
          <FilePreview report={r} />
          <ReviewSummary r={r} />
        </>
      )}

      {/* AI Consultation Note / SOAP viewer */}
      {isAI && r.soap && (
        <div className="card" style={{ display: 'grid', gap: 16 }}>
          <h3 style={{ fontSize: 17 }}>{L('Consultation note (SOAP)', 'ملاحظة الاستشارة (SOAP)')}</h3>
          <div className="grid" style={{ gridTemplateColumns: '1fr 1fr', gap: 14 }}>
            <div style={{ border: '1px solid var(--line)', padding: 14, borderRadius: 8 }}>
              <b>{L('Subjective (chief complaint)', 'الشكوى الرئيسية')}</b>
              <p style={{ fontSize: 13, marginTop: 4 }}>{r.soap.subjective}</p>
            </div>
            <div style={{ border: '1px solid var(--line)', padding: 14, borderRadius: 8 }}>
              <b>{L('Objective (examination)', 'الفحص')}</b>
              <p style={{ fontSize: 13, marginTop: 4 }}>{r.soap.objective}</p>
            </div>
            <div style={{ border: '1px solid var(--line)', padding: 14, borderRadius: 8 }}>
              <b>{L('Assessment & diagnosis', 'التقييم والتشخيص')}</b>
              <p style={{ fontSize: 13, marginTop: 4 }}>{r.soap.assessment}</p>
            </div>
            <div style={{ border: '1px solid var(--line)', padding: 14, borderRadius: 8 }}>
              <b>{L('Plan & prescriptions', 'الخطة والوصفات')}</b>
              <p style={{ fontSize: 13, marginTop: 4, whiteSpace: 'pre-line' }}>{r.soap.plan}</p>
            </div>
          </div>

          {r.doctorApproval && (
            <div className="notice" style={{ background: '#E8F0DC', borderLeftColor: '#3C6B1F', display: 'flex', alignItems: 'center', gap: 8 }}>
              <ShieldCheck size={20} color="#3C6B1F" />
              <div style={{ fontSize: 13, color: '#183D35' }}>
                {L('Signed and approved by', 'وقّعه واعتمده')} <b>{r.doctorApproval.approvedBy}</b>. {L('Demo signature reference', 'مرجع التوقيع التجريبي')}: <bdi className="mono">{r.doctorApproval.digitalSignature}</bdi>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Regular Lab / Diagnostic Results Table */}
      {!mine && !isAI && (
        !isReleased(r) ? (
          <Notice type="warn">
            {L('This report is still being reviewed by the laboratory. It appears here once it is released.', 'ما زال المعمل يراجع هذا التقرير. يظهر هنا بعد إصداره.')}
          </Notice>
        ) : (
          <>
            <div className="row" style={{ justifyContent: 'space-between' }}>
              <h2 className="h-sec">{ar ? 'النتائج' : 'Results'}</h2>
              <Segmented label={ar ? 'طريقة العرض' : 'View'} options={[{ id: 'ranges', label: ar ? 'المدى' : 'Ranges' }, { id: 'table', label: ar ? 'جدول' : 'Table' }]} value={view} onChange={setView} style={{ width: 220 }} />
            </div>
            {view === 'ranges' ? <AnalyteCards results={r.results || []} ar={ar} /> : <ResultTable results={r.results || []} />}
            <Notice type="info" title={ar ? 'تحدث مع طبيبك عن هذه النتائج' : 'Talk to your doctor about these results'}>
              {ar ? 'لا يفسر MedMind النتائج. تظهر العلامات كما أصدرها المعمل.' : `MedMind does not interpret results. Flags appear exactly as ${prov} issued them.`}
            </Notice>
            <div className="row">
              <Btn o to="/patient/assistant">{L('Ask the demo assistant (prototype)', 'اسأل المساعد التجريبي (نموذج أولي)')}</Btn>
            </div>
          </>
        )
      )}
      <h2 className="h-sec">{ar ? 'تفاصيل التقرير' : 'Report details'}</h2>
      <KV
        items={{
          [L('Report date', 'تاريخ التقرير')]: fmtDate(r.date),
          ...(mine ? { [L('Uploaded on', 'تاريخ الرفع')]: fmtDate(r.uploadedAt), [L('File name', 'اسم الملف')]: r.fileName } : {}),
          [mine ? L('Shared with', 'مُشارك مع') : L('Provider', 'مقدم الخدمة')]: prov,
          [L('Encounter', 'الزيارة')]: r.encounter || '-',
          [L('Source', 'المصدر')]: mine ? L('Uploaded by you', 'رفعته أنت') : isAI ? L('AI-drafted note, signed and released by your doctor', 'ملاحظة بمسودة آلية، وقّعها طبيبك وأصدرها') : L('Issued by the facility', 'صادر عن المنشأة'),
          ...(r.description ? { [L('Description', 'الوصف')]: r.description } : {})
        }}
      />

    </div>
  )
}
