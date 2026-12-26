import { useEffect, useState } from 'react'

/** True while the media query matches (Phase 4). Used where a screen needs a different structure on
 *  narrow viewports, not just different styling — e.g. the assistant's context sheet. */
export default function useMedia(query) {
  const get = () => typeof window !== 'undefined' && !!window.matchMedia?.(query).matches
  const [on, setOn] = useState(get)
  useEffect(() => {
    const mq = window.matchMedia?.(query)
    if (!mq) return undefined
    const sync = () => setOn(mq.matches)
    sync()
    mq.addEventListener?.('change', sync)
    return () => mq.removeEventListener?.('change', sync)
  }, [query])
  return on
}
