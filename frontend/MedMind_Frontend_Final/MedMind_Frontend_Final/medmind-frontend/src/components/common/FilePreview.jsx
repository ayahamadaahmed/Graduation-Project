import {useEffect,useState} from 'react'
import {Notice} from './ui'
import {useDemo} from '../../context/DemoContext'
import {reportStatusLabel} from '../../utils/labels'
const IMG=['image/jpeg','image/png']
// Data URLs are converted to a blob URL so PDFs and large images open reliably (new tab, download, iframe).
function useBlobUrl(src){
  const [st,set]=useState({url:'',err:'',busy:!!src})
  useEffect(()=>{
    if(!src){set({url:'',err:'',busy:false});return}
    if(!src.startsWith('data:')){set({url:src,err:'',busy:false});return}
    let dead=false,u='';set({url:'',err:'',busy:true})
    fetch(src).then(r=>r.blob()).then(b=>{if(dead)return;u=URL.createObjectURL(b);set({url:u,err:'',busy:false})}).catch(()=>{if(!dead)set({url:'',err:'open-failed',busy:false})})
    return()=>{dead=true;if(u)URL.revokeObjectURL(u)}
  },[src])
  return st
}
export default function FilePreview({report:r}){
  const {url,err,busy}=useBlobUrl(r.fileUrl)
  const ar=useDemo().lang==='ar';const L=(en,a)=>(ar?a:en)
  if(!r.fileUrl)return <Notice type="warn">{L('No preview available for this demo report.','لا تتوفر معاينة لهذا التقرير التجريبي.')}{r.fileName?(ar?` الملف «${r.fileName}» مُدرج، لكن محتواه غير محفوظ في هذا العرض التجريبي (سجل نموذجي، أو بلغ تخزين المتصفح حده).`:` The file "${r.fileName}" is listed, but its contents are not stored in this demo (placeholder record, or the browser storage limit was reached).`):''}</Notice>
  if(busy)return <Notice>{L('Loading file...','جارٍ تحميل الملف...')}</Notice>
  if(err)return <Notice type="err">{L('The stored file could not be opened.','تعذّر فتح الملف المحفوظ.')}</Notice>
  const img=IMG.includes(r.fileType)
  const act=<div className="row" style={{marginTop:10}}><a className="btn o" href={url} target="_blank" rel="noopener noreferrer">{img?L('Open larger','فتح بحجم أكبر'):L('Open','فتح')}</a><a className="btn o" href={url} download={r.fileName||'report'}>{L('Download','تنزيل')}</a></div>
  if(img)return <div className="card"><img alt={L('Uploaded file for ','الملف المرفوع لـ ')+r.name} src={url} style={{maxWidth:'100%',maxHeight:520,borderRadius:8,display:'block'}}/>{act}</div>
  if(r.fileType==='application/pdf')return <div className="card"><iframe title={L('PDF preview of ','معاينة PDF لـ ')+r.name} src={url} style={{width:'100%',height:520,border:'1px solid var(--line)',borderRadius:8}}/>{act}</div>
  return <div className="card"><Notice type="warn">{ar?`لا تتوفر معاينة لهذا النوع من الملفات (${r.fileType||'غير معروف'}).`:`Preview is not supported for this file type (${r.fileType||'unknown'}).`}</Notice>{act}</div>
}
export function ReviewSummary({r}){
  const ar=useDemo().lang==='ar';const L=(en,a)=>(ar?a:en)
  if(!r.reviewedAt)return null
  return <div className="card" style={{display:'grid',gap:6}}><h3>{L('Doctor review','مراجعة الطبيب')}</h3><p className="mu">{L('Reviewer','المراجِع')}: {r.reviewedBy} | {new Date(r.reviewedAt).toLocaleString(ar?'ar-EG-u-nu-latn':'en-GB')} | {L('Status','الحالة')}: {reportStatusLabel(r.status,ar)}</p><p style={{whiteSpace:'pre-wrap'}}>{r.reviewNote}</p><p className="mu">{L('A review note is not a verified diagnosis and does not release the report.','ملاحظة المراجعة ليست تشخيصًا مؤكدًا ولا تُصدر التقرير.')}</p></div>
}
