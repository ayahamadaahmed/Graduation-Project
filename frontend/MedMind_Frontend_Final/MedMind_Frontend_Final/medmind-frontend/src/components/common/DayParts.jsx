import { Link } from 'react-router-dom'
import { ChevronRight } from 'lucide-react'
import { Badge } from './ui'

const mins = t => { const [h, m] = t.split(':').map(Number); return h * 60 + m }
const hhmm = m => `${String(Math.floor(m / 60)).padStart(2, '0')}:00`

/* Day timeline inside a focus panel (D-01-tablet / D-01-R1).
   One dot per visit, placed by time: completed = mint, no-show = ring, the current / next visit =
   terracotta with a halo, later visits = limestone. Hour ticks in Mono under the track (tablet only). */
export function DayTimeline({ items, currentId, ticks = true, label }) {
  if (!items.length) return null
  const ts = items.map(i => mins(i.time))
  const start = Math.floor(Math.min(...ts) / 60) * 60
  const end = Math.max(start + 300, Math.ceil((Math.max(...ts) + 30) / 60) * 60)
  const pos = m => ((m - start) / (end - start)) * 100
  const cur = items.find(i => i.id === currentId)
  const done = cur ? pos(mins(cur.time)) : 0
  const hours = []
  for (let m = start; m <= end; m += 60) hours.push(m)
  return (
    <div className={'day-tl' + (ticks ? ' with-ticks' : '')} role="img" aria-label={label}>
      <div className="track" />
      <div className="done" style={{ width: done + '%' }} />
      {items.map(i => {
        const kind = i.id === currentId ? 'now'
          : i.status === 'Completed' || i.status === 'Checked In' ? 'past'
            : /no.?show/i.test(i.status) ? 'miss' : 'next'
        return <span key={i.id} className={'dot ' + kind} style={{ insetInlineStart: `calc(${pos(mins(i.time))}% - 6px)` }} />
      })}
      {ticks && hours.map(h => (
        <span key={h} className="tick tn" dir="ltr" style={{ insetInlineStart: pos(h) + '%' }}>{hhmm(h)}</span>
      ))}
    </div>
  )
}

/* Time list for phones (D-01-R1, F-01, L-01): Mono time · name + sub · status chip, grouped by part of day. */
export function TimeList({ rows, group = true, ar }) {
  const parts = [
    ['morning', ar ? 'صباحًا' : 'Morning', r => mins(r.time) < 12 * 60],
    ['afternoon', ar ? 'ظهرًا' : 'Afternoon', r => mins(r.time) >= 12 * 60 && mins(r.time) < 17 * 60],
    ['evening', ar ? 'مساءً' : 'Evening', r => mins(r.time) >= 17 * 60]
  ]
  const blocks = group ? parts.map(([k, l, f]) => [k, l, rows.filter(f)]).filter(b => b[2].length) : [['all', null, rows]]
  return (
    <div className="time-list">
      {blocks.map(([k, l, rs]) => (
        <section key={k}>
          {l && <h3 className="section-head"><span>{l} · <bdi className="tn">{rs.length}</bdi></span></h3>}
          {rs.map(r => {
            const inner = (
              <>
                <bdi className="tl-time tn">{r.time}</bdi>
                <span className="tl-body"><b>{r.title}</b>{r.sub && <span>{r.sub}</span>}</span>
                {r.status && <Badge>{r.status}</Badge>}
                {r.to && <ChevronRight size={18} className="chev dir-icon" aria-hidden="true" />}
              </>
            )
            return r.to
              ? <Link key={r.id} to={r.to} className={'tl-row' + (r.current ? ' is-current' : '')}>{inner}</Link>
              : <div key={r.id} className={'tl-row' + (r.current ? ' is-current' : '')}>{inner}</div>
          })}
        </section>
      ))}
    </div>
  )
}
