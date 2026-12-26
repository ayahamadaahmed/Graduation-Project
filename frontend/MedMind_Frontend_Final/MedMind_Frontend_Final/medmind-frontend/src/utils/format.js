// Phase 4: dates and 12-hour times follow the interface language (Arabic month names and ص/م, Latin digits).
// DemoProvider calls setFormatLang during render, so every child formats in the current language.
let LANG='en'
export const setFormatLang=l=>{LANG=l==='ar'?'ar':'en'}
export const fmtDate=d=>new Date(d+'T00:00:00').toLocaleDateString(LANG==='ar'?'ar-EG-u-nu-latn':'en-GB',{day:'2-digit',month:'short',year:'numeric'})
export const fmt12=t=>{const[h,m]=t.split(':').map(Number);return `${h%12||12}:${String(m).padStart(2,'0')} ${LANG==='ar'?(h<12?'ص':'م'):(h<12?'AM':'PM')}`}
