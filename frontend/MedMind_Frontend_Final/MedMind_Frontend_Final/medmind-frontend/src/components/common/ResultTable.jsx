// Laboratory result table (doc 16 §1 "Clinical", DEC-14).
// Values, units and ranges are rendered exactly as issued, in IBM Plex Mono and ink.
// A flag (e.g. H, L) is shown only if the report carries one, as an ink outline — never red;
// the critical-flag colour is unassigned until clinical sign-off (CLIN-01). No interpretation is derived.
// Until the report schema (DEC-14) lands, analyte rows are sample data and labelled as such.
// Phones (≤ 767) show the same values as P-31 / D-06 analyte cards instead of a labelled card table.
import AnalyteCards from './AnalyteCards'
import { useDemo } from '../../context/DemoContext'

export default function ResultTable({ results = [], empty }) {
  const ar = useDemo().lang === 'ar'
  const sample = ar ? <span className="tag">بيانات نموذجية</span> : <span className="tag" dir="ltr">SAMPLE DATA</span>
  if (empty == null) empty = ar ? 'لا توجد قيم نتائج في هذا التقرير.' : 'No result values on this report.'
  if (!results.length) return <div className="card"><p className="mu">{empty}</p></div>
  return (
    <>
    <div className="only-narrow"><AnalyteCards results={results} ar={ar} /><p className="helper" style={{ marginTop: 8 }}>{sample} {ar ? 'القيم كما أصدرها المعمل.' : 'Values as issued by the laboratory.'}</p></div>
    <div className="card tw only-wide">
      <table className="cards">
        <caption className="sr-only">{ar ? 'قيم النتائج كما صدرت' : 'Result values as issued'}</caption>
        <thead>
          <tr>
            <th scope="col">{ar ? 'التحليل' : 'Test'}</th>
            <th scope="col" className="num">{ar ? 'القيمة' : 'Value'}</th>
            <th scope="col">{ar ? 'الوحدة' : 'Unit'}</th>
            <th scope="col">{ar ? 'المدى المرجعي' : 'Reference range'}</th>
            <th scope="col">{ar ? 'العلامة' : 'Flag'}</th>
          </tr>
        </thead>
        <tbody>
          {results.map((r, i) => (
            <tr key={r.test + i}>
              <td data-label={ar ? 'التحليل' : 'Test'}><b style={{ fontWeight: 500 }}>{r.test}</b></td>
              <td data-label={ar ? 'القيمة' : 'Value'} className="num"><span style={{ fontSize: 15, fontWeight: 500 }}><bdi>{r.value}</bdi></span></td>
              <td data-label={ar ? 'الوحدة' : 'Unit'}><span className="mono" style={{ fontSize: 12.5, color: 'var(--text-secondary)' }}><bdi>{r.unit}</bdi></span></td>
              <td data-label={ar ? 'المدى المرجعي' : 'Reference range'}><span className="mono" style={{ fontSize: 12.5, color: 'var(--text-secondary)' }}><bdi>{r.range}</bdi></span></td>
              <td data-label={ar ? 'العلامة' : 'Flag'}>
                {r.flag
                  ? <span className="mono" style={{ display: 'inline-block', padding: '0 6px', borderRadius: 4, boxShadow: 'inset 0 0 0 1.5px var(--clinical-flag)', fontWeight: 600, fontSize: 12.5 }} aria-label={ar ? `العلامة ${r.flag}، كما صدرت` : `Flag ${r.flag}, as issued`}>{r.flag}</span>
                  : <span className="mu" aria-label={ar ? 'بلا علامة' : 'No flag'}>—</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="table-foot">
        {sample}
        <span className="helper">{ar ? 'القيم كما أصدرها المعمل. اسأل طبيبك عن معناها بالنسبة لك.' : 'Values as issued by the laboratory. Ask your doctor what they mean for you.'}</span>
      </div>
    </div>
    </>
  )
}
