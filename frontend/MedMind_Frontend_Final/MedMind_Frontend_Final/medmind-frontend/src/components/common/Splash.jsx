import { useEffect, useRef, useState } from 'react'
import { useDemo } from '../../context/DemoContext'

/* Mobile opening (Phase 3B, WP-C · approved decision 2).
   Ember → light → horizon → wordmark, continuing from the CSS boot panel in index.html.
   Rules:
   - Phones only (≤ 767 px). The web never shows it.
   - It is an overlay on top of the already-rendered app: it never delays the app or blocks a route.
   - Once per browser session (sessionStorage). The first ever open on this device gets the full sequence
     (~2.5 s + 0.5 s hand-off); after that a short one (~0.9 s + 0.3 s); reduced motion gets a still
     wordmark (~0.6 s + 0.12 s fade).
   - Tap anywhere, "Skip" or Escape ends it at once. No progress bar, no "loading services" claims.
   - Automated browsers (navigator.webdriver) skip it so scripted checks are not delayed; QA can force it
     with ?splash=first or ?splash=returning (still phone width only).
   - It sits outside the route error boundary and always ends on its own timer, so it can never hide a
     recovery screen. */

const SEEN = 'medmind-splash-session'
const RETURNING = 'medmind-splash-returning'
const TIMING = { first: [2500, 500], returning: [900, 300], still: [600, 120] }

function decide() {
  try {
    if (!window.matchMedia('(max-width: 767px)').matches) return null
    const force = new URLSearchParams(window.location.search).get('splash')
    const forced = force === 'first' || force === 'returning'
    if (!forced && (navigator.webdriver || sessionStorage.getItem(SEEN))) return null
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return 'still'
    if (forced) return force
    return localStorage.getItem(RETURNING) ? 'returning' : 'first'
  } catch (e) {
    return null // storage or matchMedia unavailable: go straight to the app
  }
}

export default function Splash() {
  const { lang } = useDemo()
  const [mode] = useState(decide)
  const [phase, setPhase] = useState(mode ? 'in' : 'done')
  const timers = useRef([])

  useEffect(() => {
    if (!mode) return undefined
    try { sessionStorage.setItem(SEEN, '1'); localStorage.setItem(RETURNING, '1') } catch (e) { /* ignore */ }
    const [hold, out] = TIMING[mode]
    timers.current.push(setTimeout(() => setPhase('out'), hold))
    timers.current.push(setTimeout(() => setPhase('done'), hold + out))
    const onKey = e => { if (e.key === 'Escape') skip() }
    window.addEventListener('keydown', onKey)
    return () => { timers.current.forEach(clearTimeout); window.removeEventListener('keydown', onKey) }
  }, [mode]) // eslint-disable-line react-hooks/exhaustive-deps

  function skip() {
    if (!mode) return
    timers.current.forEach(clearTimeout)
    setPhase('out')
    timers.current = [setTimeout(() => setPhase('done'), TIMING[mode][1])]
  }

  if (phase === 'done') return null
  const ar = lang === 'ar'
  return (
    <div className={`splash ${mode} ${phase}`} data-testid="splash" data-mode={mode} onClick={skip} style={{ '--splash-out': TIMING[mode][1] + 'ms' }}>
      <span className="splash-light" aria-hidden="true" />
      <span className="splash-glow" aria-hidden="true" />
      <span className="splash-horizon" aria-hidden="true" />
      <div className="splash-in" aria-hidden="true">
        <span className="splash-ember" />
        <span className="splash-wm">Med<b>Mind</b></span>
        <span className="splash-tag" lang={ar ? 'ar' : 'en'} dir={ar ? 'rtl' : 'ltr'}>{ar ? 'رعاية أوضح، خطوة بخطوة.' : 'Clearer care, step by step.'}</span>
      </div>
      {mode !== 'still' && (
        <button type="button" className="splash-skip" onClick={e => { e.stopPropagation(); skip() }}>{ar ? 'تخطَّ' : 'Skip'}</button>
      )}
    </div>
  )
}
