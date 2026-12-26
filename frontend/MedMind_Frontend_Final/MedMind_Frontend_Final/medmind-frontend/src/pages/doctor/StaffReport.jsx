import {useState} from 'react'
import {Link,useParams,useNavigate} from 'react-router-dom'
import {useDemo} from '../../context/DemoContext'
import {providers,doctors,byId} from '../../data/mockProviders'
import {patients} from '../../data/mockPatients'
import {Page,Btn,Badge,KV,Notice,Crumbs} from '../../components/common/ui'
import FilePreview,{ReviewSummary} from '../../components/common/FilePreview'
import {fmtDate} from '../../utils/format'
import ResultTable from '../../components/common/ResultTable'
import useCurrentUser from '../../hooks/useCurrentUser'
import {staffAccess,originOf,ORIGIN,ORIGIN_LABEL} from '../../services/recordAccess'
import {reportCat,reportStatusLabel} from '../../utils/labels'
// Report details for staff, through the one record rule (services/recordAccess):
//   doctor   — care relationship required; released results, the patient's uploads, signed AI notes. May record
//              that they read a patient upload (not a verification).
//   provider — own organisation's reports as METADATA only (doc 03 §3.8: provider admin has no clinical read):
//              no values, no file, no description, no review note.
export default function StaffReport({role}){
  const {id,rid}=useParams();const s=useDemo();const nav=useNavigate();const {staffId}=useCurrentUser();const p=byId(patients,id)
  const ar=s.lang==='ar';const L=(en,a)=>(ar?a:en)
  const found=s.reports.find(x=>x.id===rid&&x.patientId===id)
  const access=found&&s.actor?.role===role?staffAccess(s,s.actor,found):null
  const r=access?found:null
  const [note,setNote]=useState(r?.reviewNote||'');const [status,setStatus]=useState(r?.status==='Reviewed'?'Reviewed':'Pending Review');const [err,setErr]=useState('');const [ok,setOk]=useState('')
  const base=`/${role}/patients/${id}`
  if(!p||!r)return <Notice type="err">{L('This report isn’t available to your account. It may belong to another provider, not be released yet, or the patient may not be in your care.','هذا التقرير غير متاح لحسابك. قد يتبع مقدم خدمة آخر، أو لم يصدر بعد، أو أن المريض ليس ضمن رعايتك.')} <Link to={`/${role}/patients`}>{L('Back to patients','العودة إلى المرضى')}</Link></Notice>
  const content=access==='content'
  const upload=originOf(r)===ORIGIN.UPLOAD
  const can=role==='doctor'&&upload&&content;const doc=byId(doctors,staffId)
  const save=e=>{e.preventDefault();if(!note.trim()){setErr(L('Enter a review note before saving','اكتب ملاحظة المراجعة قبل الحفظ'));return}setErr('')
    const res=s.reviewReport(r.id,{reviewNote:note,status})
    if(!res?.ok){setErr(L('This review could not be saved for your account.','تعذّر حفظ هذه المراجعة لحسابك.'));return}
    setOk(L('Review saved (demo). Reading a patient upload does not verify it, and nothing is released by this action.','حُفظت المراجعة (تجريبي). الاطلاع على ملف رفعه المريض لا يعني التحقق منه، ولا يُصدر هذا الإجراء أي شيء.'))}
  const origin=ORIGIN_LABEL[originOf(r)][ar?1:0]
  const meta={[L('Report title','عنوان التقرير')]:r.name,[L('Report ID','رقم التقرير')]:r.id,[L('Patient','المريض')]:p.name+' ('+p.id+')',[L('Category','الفئة')]:reportCat(r.category,ar),[L('Report date','تاريخ التقرير')]:fmtDate(r.date),[L('Origin','المصدر')]:origin,[L('Status','الحالة')]:reportStatusLabel(r.status,ar),[L('Provider','مقدم الخدمة')]:(ar&&byId(providers,r.providerId)?.nameAr)||byId(providers,r.providerId)?.name||L('Not specified','غير محدد'),[L('Encounter','الزيارة')]:r.encounter||'-'}
  return <Page title={r.name} sub={reportCat(r.category,ar)}>
    <Crumbs items={[{to:`/${role}/patients`,l:L('Patients','المرضى')},{to:base,l:p.name},{l:r.name}]}/>
    <div className="row"><Badge status={r.status}>{reportStatusLabel(r.status,ar)}</Badge><span className="badge navy">{origin}</span></div>
    {!content?<>
      <Notice type="info" title={L('Metadata only','البيانات الوصفية فقط')}>{L('Provider administrators see that a report exists, its origin, dates and status. Result values, files and clinical notes are visible only to the treating clinicians, the issuing laboratory and the patient.','يرى مدير المنشأة أن التقرير موجود ومصدره وتواريخه وحالته فقط. قيم النتائج والملفات والملاحظات السريرية مرئية فقط للأطباء المعالجين والمعمل المُصدر والمريض.')}</Notice>
      <KV items={meta}/>
      <div><Link className="btn o" to={base}>{L('Back to patient','العودة إلى المريض')}</Link></div>
    </>:<>
      {/* D-06: values as issued first (analyte cards on phones), report ledger after */}
      {r.results?.length>0&&<ResultTable results={r.results}/>}
      <h2 className="h-sec">{L('Report details','تفاصيل التقرير')}</h2>
      <KV items={{...meta,[L('Uploaded on','تاريخ الرفع')]:r.uploadedAt?fmtDate(r.uploadedAt):'-',[L('File name','اسم الملف')]:r.fileName||'-',[L('File type','نوع الملف')]:r.fileType||'-',...(r.description?{[L('Description','الوصف')]:r.description}:{})}}/>
      <div><Link className="btn o" to={base}>{L('Open patient profile','فتح ملف المريض')}</Link></div>
      {upload?<FilePreview report={r}/>:<Notice>{originOf(r)===ORIGIN.AI?L('Signed consultation note. Its author manages release to the patient.','ملاحظة استشارة موقّعة. يتولى كاتبها إصدارها للمريض.'):L('Released provider report. Review and release are handled by the issuing laboratory.','تقرير صادر من مقدم الخدمة. يتولى المعمل المُصدر المراجعة والإصدار.')}</Notice>}
      {can?<form className="card grid" style={{gridTemplateColumns:'1fr'}} onSubmit={save} noValidate>
        <h2>{L('Doctor Review','مراجعة الطبيب')}</h2>
        <p className="mu">{L('Reviewer','المراجِع')}: {(ar&&doc?.nameAr)||doc?.name||L('Attending doctor','الطبيب المعالج')} (<bdi>{staffId}</bdi>) | {L('Last review','آخر مراجعة')}: {r.reviewedAt?new Date(r.reviewedAt).toLocaleString(ar?'ar-EG-u-nu-latn':'en-GB'):L('Not reviewed yet','لم تُراجع بعد')} | {L('Current status','الحالة الحالية')}: {reportStatusLabel(r.status,ar)}</p>
        <label>{L('Review note','ملاحظة المراجعة')}<textarea rows={5} value={note} onChange={e=>setNote(e.target.value)} maxLength={500}/></label>{err&&<span className="field-err" role="alert">{err}</span>}
        <label style={{maxWidth:260}}>{L('Review status','حالة المراجعة')}<select value={status} onChange={e=>setStatus(e.target.value)}><option value="Pending Review">{reportStatusLabel('Pending Review',ar)}</option><option value="Reviewed">{reportStatusLabel('Reviewed',ar)}</option></select></label>
        {ok&&<Notice>{ok}</Notice>}
        <div className="row"><button className="btn">{L('Save Review','حفظ المراجعة')}</button><Btn type="button" o onClick={()=>nav(base)}>{L('Close','إغلاق')}</Btn></div></form>
      :upload?<ReviewSummary r={r}/>:null}
    </>}
  </Page>
}
