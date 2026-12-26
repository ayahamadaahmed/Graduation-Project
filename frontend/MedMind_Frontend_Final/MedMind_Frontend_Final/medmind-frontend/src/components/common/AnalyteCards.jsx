import { Info, Flag } from 'lucide-react'

// Patient result view — P-31 / P-31-EN.
// Each analyte: name, value as issued (Mono 24) with unit, and — only when both the value and the
// printed reference range are numeric — a range bar: the printed range is the band from 25 % to 75 %,
// the value is a 3 px ink marker. Below: the lab's own flag as an outline chip ("Lab flag: H"), or a
// neutral "Within printed range" chip when the value sits inside the printed range. Nothing else is
// derived (no colour by severity, no interpretation — CLIN-01, DEC-14). Values are sample data.
const num = v => (v != null && /^-?\d+(\.\d+)?$/.test(String(v).trim()) ? parseFloat(v) : null)
const parseRange = r => {
  const m = String(r || '').match(/^\s*(-?\d+(?:\.\d+)?)\s*[-–]\s*(-?\d+(?:\.\d+)?)\s*$/)
  return m ? [parseFloat(m[1]), parseFloat(m[2]), m[1], m[2]] : null
}

export default function AnalyteCards({ results = [], ar }) {
  if (!results.length) return <div className="card"><p className="mu">{ar ? 'لا توجد قيم في هذا التقرير.' : 'No result values on this report.'}</p></div>
  return (
    <section className="analytes" aria-label={ar ? 'النتائج كما صدرت' : 'Result values as issued'}>
      {results.map((r, i) => {
        const v = num(r.value)
        const rg = parseRange(r.range)
        const pos = v != null && rg && rg[1] > rg[0] ? Math.min(98, Math.max(2, 25 + ((v - rg[0]) / (rg[1] - rg[0])) * 50)) : null
        const inside = pos != null && v >= rg[0] && v <= rg[1]
        return (
          <div key={r.test + i} className="analyte">
            <div className="an-head">
              <p className="an-name">{r.test}</p>
              <p className="an-value tn" dir="ltr"><bdi>{r.value}</bdi>{r.unit && r.unit !== '-' && <span>{r.unit}</span>}</p>
            </div>
            {pos != null && (
              <div className="an-bar" dir="ltr" aria-hidden="true">
                <div className="track" />
                <div className="band" />
                <div className="marker" style={{ left: `calc(${pos}% - 1.5px)` }} />
                <span className="lo tn">{rg[2]}</span>
                <span className="hi tn">{rg[3]}</span>
              </div>
            )}
            <div className="an-foot">
              {r.flag
                ? <span className="chip-flag"><Flag size={13} aria-hidden="true" />{ar ? 'علامة المعمل' : 'Lab flag'}: <bdi>{r.flag}</bdi></span>
                : inside ? <span className="chip-neutral"><Info size={13} aria-hidden="true" />{ar ? 'ضمن المدى المطبوع' : 'Within printed range'}</span> : <span />}
              <span className="grow" />
              {r.range && (ar ? <span className="an-ref tn">المدى المرجعي <bdi dir="ltr">{r.range}</bdi></span> : <span className="an-ref tn" dir="ltr">ref {r.range}</span>)}
            </div>
          </div>
        )
      })}
    </section>
  )
}
