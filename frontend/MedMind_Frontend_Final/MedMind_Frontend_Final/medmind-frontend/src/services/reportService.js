import {USE_MOCK,delay} from './apiClient.js'
// Report upload/retrieval. NO confirmed backend endpoints exist yet, so only demo mode works.
// PROPOSED (unconfirmed) contract, for backend discussion only:
//   POST multipart/form-data  {title,category,report_date,provider_id?,encounter_id?,description?,file}  -> {id,status:'Uploaded by Patient'}
//   GET list for current patient, GET one, PATCH review status, POST release (staff only; backend enforces auth + tenant isolation)
export const buildUploadFormData=p=>{const fd=new FormData();['title','category','date','providerId','encounter','description'].forEach(k=>p[k]&&fd.append(k,p[k]));if(p.file)fd.append('file',p.file);return fd}
export async function uploadReport(p){
  if(!USE_MOCK)throw new Error('Report upload endpoint is not available yet. Nothing was uploaded.')
  // Demo mode: file kept only in this browser session/localStorage as a data URL, not on any server.
  await delay(null,900)
  return {title:p.title,category:p.category,date:p.date,providerId:p.providerId,encounter:p.encounter,description:p.description,patientId:p.patientId,fileName:p.file.name,fileType:p.file.type,fileSize:p.file.size,fileUrl:p.dataUrl}
}
