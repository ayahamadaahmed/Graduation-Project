import { useId } from 'react'
import { skyPosition } from '../../utils/dayPart'

// The sky arc used by the booking themes and the next-visit card (Phase 3B, concept 07).
// A sun (morning, afternoon) or moon (evening) sits on a dotted arc at the visit time. Purely
// decorative (aria-hidden): the time and the part of day are always written as text next to it.
// The body moves with a CSS transform transition (--dur-scene); reduced motion makes it instant.
export default function DaySky({ part, time, className = '' }) {
  const uid = useId().replace(/:/g, '')
  const p = skyPosition(time || (part === 'evening' ? '18:30' : part === 'afternoon' ? '15:00' : '09:00'))
  const ev = part === 'evening'
  const none = !part
  return (
    <div className={'sky ' + className} data-part={part || 'none'} aria-hidden="true">
      <svg viewBox="0 0 240 112" focusable="false">
        <defs>
          <radialGradient id={'gs' + uid} cx="50%" cy="50%" r="50%"><stop offset="0" stopColor="#FFE3B8" stopOpacity=".9" /><stop offset="1" stopColor="#FFE3B8" stopOpacity="0" /></radialGradient>
          <radialGradient id={'gm' + uid} cx="50%" cy="50%" r="50%"><stop offset="0" stopColor="#E7EAF2" stopOpacity=".55" /><stop offset="1" stopColor="#E7EAF2" stopOpacity="0" /></radialGradient>
        </defs>
        <path className="arc" d="M20 104 A100 92 0 0 1 220 104" />
        <g className="stars" style={{ opacity: ev ? 1 : 0 }}>
          <circle cx="40" cy="30" r="1.2" /><circle cx="78" cy="14" r="1" /><circle cx="150" cy="22" r="1.3" />
          <circle cx="196" cy="40" r="1" /><circle cx="112" cy="46" r=".9" /><circle cx="60" cy="62" r=".8" />
        </g>
        <line className="hz" x1="0" y1="104" x2="240" y2="104" />
        <line className="hz-now" x1="104" y1="104" x2="136" y2="104" style={{ opacity: none ? 0 : 1 }} />
        <g className="body" style={{ transform: `translate(${p.x}px, ${p.y}px)` }}>
          <circle className="glow" r="26" fill={`url(#gs${uid})`} style={{ opacity: ev ? 0 : none ? 0.4 : 1 }} />
          <circle className="glow" r="22" fill={`url(#gm${uid})`} style={{ opacity: ev ? 1 : 0 }} />
          <g className="rays" stroke="#F6DC9A" strokeWidth="1.6" strokeLinecap="round" style={{ opacity: part === 'afternoon' ? 1 : 0 }}>
            <path d="M0 -17v-5M0 17v5M17 0h5M-17 0h-5M12 -12l3.5 -3.5M-12 12l-3.5 3.5M12 12l3.5 3.5M-12 -12l-3.5 -3.5" />
          </g>
          <circle className="sun" r="10" style={{ opacity: ev ? 0 : 1 }} />
          <path className="moon" d="M6 -9 A10 10 0 1 0 9 6 A8 8 0 1 1 6 -9z" style={{ opacity: ev ? 1 : 0 }} />
        </g>
      </svg>
    </div>
  )
}
