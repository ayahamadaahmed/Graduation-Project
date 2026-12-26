import { useState, useEffect } from 'react'

/**
 * AnimatedCounter
 * Smoothly interpolates an integer from 0 to target value on mount.
 * If value contains non-numeric strings (e.g. "99.98%", "4.8 / 5"),
 * it fades in cleanly without breaking.
 */
export function AnimatedCounter({ value, duration = 400 }) {
  const [display, setDisplay] = useState(0)
  const numericValue = typeof value === 'number' ? value : parseInt(value, 10)

  useEffect(() => {
    // If not a pure parseable number, display raw value
    if (isNaN(numericValue) || typeof value === 'string' && value.includes('.')) {
      setDisplay(value)
      return
    }

    let start = 0
    const end = numericValue
    if (start === end) {
      setDisplay(end)
      return
    }

    const startTime = performance.now()

    const animate = currentTime => {
      const elapsed = currentTime - startTime
      const progress = Math.min(elapsed / duration, 1)
      // Ease out cubic
      const easeProgress = 1 - Math.pow(1 - progress, 3)
      const currentVal = Math.floor(start + (end - start) * easeProgress)

      setDisplay(currentVal)

      if (progress < 1) {
        requestAnimationFrame(animate)
      } else {
        setDisplay(end)
      }
    }

    const frame = requestAnimationFrame(animate)
    return () => cancelAnimationFrame(frame)
  }, [value, duration, numericValue])

  return <span className="counter-fade">{display}</span>
}

/**
 * PageTransition
 * Light wrapper applying smooth page entrance animation
 */
export function PageTransition({ children, className = '' }) {
  return <div className={`page-transition ${className}`}>{children}</div>
}

/**
 * AnimatedCard
 * Preserves the exact card styling with subtle hover lift and smooth transition
 */
export function AnimatedCard({ children, className = '', interactive = true, style = {}, ...props }) {
  const cls = `card ${interactive ? 'card-interactive' : ''} ${className}`.trim()
  return (
    <div className={cls} style={style} {...props}>
      {children}
    </div>
  )
}

/**
 * LoadingSkeleton
 * Reusable animated skeleton with smooth shimmer
 */
export function LoadingSkeleton({ lines = 3, height = 16, style = {} }) {
  return (
    <div className="card loading-skeleton-container" aria-busy="true" style={style}>
      {Array.from({ length: lines }, (_, i) => {
        const width = i === 0 ? '90%' : i === lines - 1 ? '50%' : '75%'
        return (
          <div
            key={i}
            className="skel"
            style={{
              height,
              width,
              marginBottom: i === lines - 1 ? 0 : 12
            }}
          />
        )
      })}
    </div>
  )
}
