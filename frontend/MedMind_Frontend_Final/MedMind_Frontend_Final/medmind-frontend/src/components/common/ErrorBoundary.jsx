import { Component } from 'react'
import { useLocation } from 'react-router-dom'
import { AlertTriangle } from 'lucide-react'
import { useDemo } from '../../context/DemoContext'
import { Wordmark } from './ui'

// Phase 2A (REC-01): an unexpected render error must not leave a blank page.
// The fallback follows the empty-state pattern used by the 404 screen (board F5): it says what
// happened in plain words, shows a short reference, and offers two recovery actions.
// It never shows the error message, stack trace or any record data.
// Routing is untouched: 403 (AccessDenied) and 404 (NotFound) still render through their routes.

const COPY = {
  en: {
    eyebrow: 'Something went wrong',
    title: 'This screen couldn’t be shown',
    text: 'An unexpected problem stopped this screen from loading. Your demo data hasn’t been changed. Try reloading the screen, or go back to a safe page.',
    reload: 'Reload this screen',
    workspace: 'Go to my workspace',
    home: 'Go to MedMind home',
    ref: 'Reference'
  },
  ar: {
    eyebrow: 'حدث خطأ',
    title: 'تعذّر عرض هذه الشاشة',
    text: 'حالت مشكلة غير متوقعة دون تحميل هذه الشاشة. لم تتغيّر بياناتك التجريبية. جرّب إعادة تحميل الشاشة أو العودة إلى صفحة آمنة.',
    reload: 'إعادة تحميل الشاشة',
    workspace: 'الذهاب إلى مساحة عملي',
    home: 'الذهاب إلى الصفحة الرئيسية',
    ref: 'المرجع'
  }
}

export function ErrorFallback({ lang = 'en', home = '/', signedIn = false, refId, variant = 'screen' }) {
  const c = COPY[lang === 'ar' ? 'ar' : 'en']
  const body = (
    <div className="empty" role="alert" data-testid="error-boundary" style={{ margin: 'auto', maxWidth: 520 }}>
      <span className="ei" aria-hidden="true"><AlertTriangle size={30} /></span>
      <p className="eyebrow">{c.eyebrow}</p>
      <h1 style={{ fontSize: 26 }}>{c.title}</h1>
      <p>{c.text}</p>
      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', justifyContent: 'center' }}>
        {/* Plain elements on purpose: recovery must work even if the router state is what failed. */}
        <button type="button" className="btn" onClick={() => window.location.reload()}>{c.reload}</button>
        <a className="btn o" href={home}>{signedIn ? c.workspace : c.home}</a>
      </div>
      {refId && <p className="helper" style={{ marginTop: 12 }}>{c.ref}: <bdi className="mono">{refId}</bdi></p>}
    </div>
  )
  if (variant === 'page') return <div style={{ padding: '32px 0', display: 'flex' }}>{body}</div>
  return (
    <div className="auth" dir={lang === 'ar' ? 'rtl' : 'ltr'} style={{ flexDirection: 'column', alignItems: 'center', padding: '32px 16px' }}>
      <a href="/" style={{ textDecoration: 'none', alignSelf: 'center' }}><Wordmark /></a>
      {body}
    </div>
  )
}

export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props)
    this.state = { refId: null }
  }

  static getDerivedStateFromError() {
    return { refId: 'ERR-' + Date.now().toString(36).toUpperCase() }
  }

  componentDidCatch(error) {
    // Developer diagnostics only (console); nothing technical is shown to the user.
    if (import.meta.env?.DEV) console.error('[MedMind] render error caught by ErrorBoundary', this.state.refId, error)
  }

  componentDidUpdate(prev) {
    // Navigating to another route clears the error so the new screen can render.
    if (this.state.refId && prev.resetKey !== this.props.resetKey) this.setState({ refId: null })
  }

  render() {
    if (this.state.refId) {
      const { lang, home, signedIn, variant } = this.props
      return <ErrorFallback lang={lang} home={home} signedIn={signedIn} variant={variant} refId={this.state.refId} />
    }
    return this.props.children
  }
}

// Reads language, home route and location so the boundary can localise and reset on navigation.
export function RouteErrorBoundary({ children, variant = 'screen' }) {
  const { user, lang } = useDemo()
  const loc = useLocation()
  return (
    <ErrorBoundary
      lang={lang}
      home={user ? '/' + user.roleKey : '/'}
      signedIn={!!user}
      variant={variant}
      resetKey={loc.pathname + loc.search}
    >
      {children}
    </ErrorBoundary>
  )
}

// Development-only controlled crash used to test recovery.
//   ?mm-test-crash      → throws inside the portal screen (portal boundary, shell stays usable)
//   ?mm-test-crash=app  → throws at app level (full-screen boundary)
// import.meta.env.DEV is statically false in production builds, so this never throws there.
export function CrashProbe({ scope = 'page' }) {
  if (import.meta.env?.DEV && typeof window !== 'undefined') {
    const v = new URLSearchParams(window.location.search).get('mm-test-crash')
    if (v !== null && (scope === 'app') === (v === 'app')) throw new Error('Controlled test crash (development only)')
  }
  return null
}
