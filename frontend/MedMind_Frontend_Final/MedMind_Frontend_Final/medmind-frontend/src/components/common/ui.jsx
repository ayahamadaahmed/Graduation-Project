// MedMind shared UI — Living Light components (doc 16 §6–7, boards F4–F6, F10).
// The exported names and props are the ones the pages already use; new optional props are additive.
import { createContext, useContext, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { X, Loader2, ChevronRight } from 'lucide-react'

/* --------------------------------------------------------------------------
   Portal context — lets <Page> show the portal eyebrow and sample-data tag
   without every page having to pass them.
   -------------------------------------------------------------------------- */
export const PortalCtx = createContext({ eyebrow: '', lang: 'en', demo: false })
export const usePortal = () => useContext(PortalCtx)

/* --------------------------------------------------------------------------
   Status → chip tone. Appointment statuses follow the backend enum colours
   (confirmed FOR700 · pending TER500 · completed FOR400 · cancelled LIME500 ·
   no_show LIME800). Everything else uses the feedback kinds. Icon + word, never colour alone.
   -------------------------------------------------------------------------- */
export { tone } from '../../utils/status.js'
import { tone } from '../../utils/status.js'

export const Badge = ({ children, className = '', tone: forced, status, ...rest }) => {
  // Explicit variant classes passed by callers win over the derived tone.
  // `status` is the stored (English) value: pass it when the visible text is a translated label,
  // so the chip keeps the same colour in Arabic.
  const explicit = /\b(success|warn|err|info|navy|type|ai|new|confirmed|pending|completed|cancelled|noshow|locked|neutral)\b/.test(className)
  const t = forced || (explicit ? '' : tone(status ?? (typeof children === 'string' ? children : String(children))))
  const cls = ['badge', t, className.replace(/\bbadge\b/, '')].filter(Boolean).join(' ').replace(/\s+/g, ' ').trim()
  return <span className={cls} {...rest}>{children}</span>
}

/* --------------------------------------------------------------------------
   Banner. type: '' (info) · warn · err · success · lock · scope.
   role=alert only for errors (board F5).
   -------------------------------------------------------------------------- */
export const Notice = ({ type = '', title, children, className = '', style }) => (
  <div className={('notice ' + type + ' ' + className).trim()} role={type === 'err' ? 'alert' : 'status'} style={style}>
    {title && <span className="n-title">{title}</span>}
    {children}
  </div>
)

/* Scope note — marks demo behaviour the V1 backend does not provide (doc 18, doc 23).
   The feature keeps working on local demo data; the note says so plainly. */
export const ScopeNote = ({ gap, title, children }) => (
  <Notice type="scope" title={title}>
    {children}
    {gap && <> <span className="tag dep" style={{ marginInlineStart: 4 }}>{gap}</span></>}
  </Notice>
)

/* --------------------------------------------------------------------------
   Page head — mono eyebrow · Alexandria title · actions (A-01-web, PA-01)
   -------------------------------------------------------------------------- */
export const Page = ({ title, sub, children, actions, eyebrow, sample }) => {
  const portal = usePortal()
  const eb = eyebrow ?? portal.eyebrow
  const showSample = sample ?? portal.demo
  return (
    <div className="page-enter">
      <header className="ph">
        <div className="ph-text">
          {eb && <p className={'eyebrow' + (eyebrow == null ? ' is-default' : '')}>{eb}</p>}
          <h1>{title}</h1>
          {sub && <p className="sub">{sub}</p>}
        </div>
        {(actions || showSample) && (
          <div className="ph-actions">
            {actions}
            {showSample && <span className="tag" dir={portal.lang === 'ar' ? undefined : 'ltr'} title={portal.lang === 'ar' ? 'بيانات توضيحية للعرض فقط' : 'Demo build: every record on this page is sample data'}>{portal.lang === 'ar' ? 'بيانات نموذجية' : 'SAMPLE DATA'}</span>}
          </div>
        )}
      </header>
      {children}
    </div>
  )
}

/* KPI — operational counts only; numbers are never animated (doc 16 §4). */
export const Kpi = ({ n, l, to, hint }) => {
  const c = (
    <div className="card kpi">
      <b className="tn">{n}</b>
      <span className="mu">{l}</span>
      {hint && <span className="helper">{hint}</span>}
    </div>
  )
  return to ? (
    <Link to={to} style={{ textDecoration: 'none', color: 'inherit', borderRadius: 16 }} aria-label={`${n} ${l}`}>
      {c}
    </Link>
  ) : c
}

/* Button. `o` = secondary (kept for existing markup); `variant` = accent | ghost | danger | onfocus | onfocus2;
   `size` = s | l; `loading` keeps the label and shows a spinner (aria-busy). */
export const Btn = ({ to, o, variant, size, full, loading, className = '', children, disabled, ...p }) => {
  const cls = ['btn', o && 'o', variant, size, full && 'full', className].filter(Boolean).join(' ')
  const content = loading ? (<><Loader2 size={16} className="spin" aria-hidden="true" />{children}</>) : children
  return to ? (
    <Link to={to} className={cls} {...p}>{content}</Link>
  ) : (
    <button className={cls} disabled={disabled || loading} aria-busy={loading || undefined} {...p}>{content}</button>
  )
}

/* --------------------------------------------------------------------------
   Table — sticky header; becomes a card list under 768 (data-label per cell).
   Optional: onRowClick(row) (whole row is the target), selectedId, foot.
   -------------------------------------------------------------------------- */
export function Table({ cols, rows, empty = 'No data', onRowClick, selectedId, foot, caption, emptyAction, listRow }) {
  if (!rows.length)
    return (
      <div className="card">
        <EmptyState title={empty} action={emptyAction} compact />
      </div>
    )
  // Phones: when the screen supplies `listRow(row) → { title, sub, lead, trailing, to, onClick, actions }`, the
  // rows render as list rows (D-03, L-08, A-07, P-30 frames) instead of the labelled card fallback.
  // `actions` (buttons) get their own line under the row; such a row is never a link or a button itself.
  const list = listRow && (
    <div className="card tw only-narrow table-list">
      {rows.map((r, i) => {
        const L = listRow(r)
        const inner = (
          <>
            {L.lead && <span className="lead" aria-hidden="true">{L.lead}</span>}
            <span className="body"><b>{L.title}</b>{L.sub && <span>{L.sub}</span>}</span>
            {L.trailing}
            {(L.to || L.onClick) && <ChevronRight size={18} className="chev dir-icon" aria-hidden="true" />}
          </>
        )
        return L.to ? <Link key={r.id ?? i} to={L.to} className="list-row">{inner}</Link>
          : L.onClick ? <button key={r.id ?? i} type="button" className="list-row pick" onClick={L.onClick}>{inner}</button>
            : <div key={r.id ?? i} className={'list-row' + (L.actions ? ' has-actions' : '')}>{inner}{L.actions && <div className="row-actions">{L.actions}</div>}</div>
      })}
      {foot && <div className="table-foot">{foot}</div>}
    </div>
  )
  return (
    <>
    {list}
    <div className={'card tw' + (listRow ? ' only-wide' : '')}>
      <table className="cards">
        {caption && <caption className="sr-only">{caption}</caption>}
        <thead>
          <tr>
            {cols.map((c, i) => (
              <th key={c.h + i} scope="col" className={c.num ? 'num' : undefined}>{c.h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr
              key={r.id ?? i}
              className={['table-row-hover', onRowClick && 'row-link', selectedId != null && r.id === selectedId && 'is-selected'].filter(Boolean).join(' ')}
              onClick={onRowClick ? e => { if (!e.target.closest('a,button,select,input,label')) onRowClick(r) } : undefined}
            >
              {cols.map((c, j) => (
                <td key={c.h + j} data-label={c.h} className={c.num ? 'num' : undefined}>
                  {c.render ? c.render(r) : <bdi>{r[c.k]}</bdi>}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {foot && <div className="table-foot">{foot}</div>}
    </div>
    </>
  )
}

export function Async({ state, children }) {
  if (state.loading) return <Skeleton />
  if (state.error) return <Notice type="err" title="We couldn't load this">{String(state.error)}</Notice>
  return children(state.data)
}

/* Key–value ledger: labels muted, values in Mono (PA-03 detail). */
export const KV = ({ items, mono = true }) => (
  <div className="card">
    <dl className="kv" style={{ margin: 0 }}>
      {Object.entries(items).map(([k, v]) => (
        <div key={k}>
          <dt>{k}</dt>
          <dd className={mono && (typeof v === 'string' || typeof v === 'number') ? '' : 'text'}>
            {typeof v === 'string' || typeof v === 'number' ? <bdi>{v}</bdi> : v}
          </dd>
        </div>
      ))}
    </dl>
  </div>
)

/* --------------------------------------------------------------------------
   Dialog — centred ≤ 560; focus trapped and restored; Esc closes (doc 16 §7).
   -------------------------------------------------------------------------- */
const FOCUSABLE = 'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])'

export function useDialogFocus(onClose) {
  const ref = useRef(null)
  useEffect(() => {
    const prev = document.activeElement
    const node = ref.current
    const first = node?.querySelector('input:not([type=hidden]):not([disabled]),select,textarea') || node?.querySelector(FOCUSABLE)
    first?.focus()
    const onKey = e => {
      if (e.key === 'Escape') { e.stopPropagation(); onClose?.() }
      if (e.key === 'Tab' && node) {
        const f = [...node.querySelectorAll(FOCUSABLE)].filter(el => el.offsetParent !== null)
        if (!f.length) return
        const a = f[0], z = f[f.length - 1]
        if (e.shiftKey && document.activeElement === a) { e.preventDefault(); z.focus() }
        else if (!e.shiftKey && document.activeElement === z) { e.preventDefault(); a.focus() }
      }
    }
    document.addEventListener('keydown', onKey)
    const body = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = body
      if (prev && prev.focus) prev.focus()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  return ref
}

export function Modal({ title, onClose, children, wide, closeLabel = 'Close' }) {
  const ref = useDialogFocus(onClose)
  return (
    <div className="modal-overlay" onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}>
      <div
        ref={ref}
        className={'card modal-content' + (wide ? ' wide' : '')}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        style={{ position: 'relative' }}
      >
        <button type="button" className="icon-btn ghost modal-close" onClick={onClose} aria-label={closeLabel}>
          <X size={20} aria-hidden="true" />
        </button>
        <h2>{title}</h2>
        {children}
      </div>
    </div>
  )
}

/* Confirmation — names the object; destructive actions use the destructive button. */
export const Confirm = ({ title, text, yes = 'Confirm', no = 'Cancel', onYes, onNo, destructive }) => (
  <Modal title={title} onClose={onNo}>
    <p className="mu" style={{ fontSize: 14.5, lineHeight: 1.65 }}>{text}</p>
    <div className="dialog-actions">
      <Btn variant={destructive ? 'danger' : undefined} onClick={onYes}>{yes}</Btn>
      <Btn o onClick={onNo}>{no}</Btn>
    </div>
  </Modal>
)

/* Line tabs (4+ sections). Accepts strings or {id, label, count}. */
export const Tabs = ({ tabs, value, onChange, label }) => {
  const ar = usePortal().lang === 'ar'
  return (
  <div className="tabs" role="tablist" aria-label={label ?? (ar ? 'الأقسام' : 'Sections')}>
    {tabs.map(t => {
      const id = typeof t === 'string' ? t : t.id
      const text = typeof t === 'string' ? t : t.label
      const on = id === value
      return (
        <button key={id} type="button" role="tab" aria-selected={on} className={'tab' + (on ? ' on' : '')} onClick={() => onChange(id)}>
          {text}
          {typeof t === 'object' && t.count != null && <span className="count tn">{t.count}</span>}
        </button>
      )
    })}
  </div>
  )
}

/* Segmented control (2–4 peer views). */
export const Segmented = ({ options, value, onChange, label = 'View', style }) => (
  <div className="seg" role="tablist" aria-label={label} style={style}>
    {options.map(o => {
      const id = typeof o === 'string' ? o : o.id
      const text = typeof o === 'string' ? o : o.label
      return (
        <button key={id} type="button" role="tab" aria-selected={id === value} onClick={() => onChange(id)}>
          {text}
        </button>
      )
    })}
  </div>
)

export const Crumbs = ({ items }) => (
  <nav className="crumbs" aria-label={usePortal().lang === 'ar' ? 'مسار التنقل' : 'Breadcrumb'}>
    {items.map((c, i) => (
      <span key={i} style={{ display: 'inline-flex', gap: 6 }}>
        {c.to ? <Link to={c.to}>{c.l}</Link> : <span aria-current="page">{c.l}</span>}
        {i < items.length - 1 && <span aria-hidden="true">/</span>}
      </span>
    ))}
  </nav>
)

/* Empty state — always one recovery action when there is one to offer. */
export const EmptyState = ({ icon, title, text, action, compact }) => (
  <div className="empty" style={compact ? { padding: '20px 12px' } : undefined}>
    {icon && <span className="ei" aria-hidden="true">{icon}</span>}
    <h3 style={compact ? { fontFamily: 'var(--font-body)', fontSize: 15, fontWeight: 500, color: 'var(--text-secondary)' } : undefined}>{title}</h3>
    {text && <p>{text}</p>}
    {action}
  </div>
)

/* Toast — auto-dismisses after 4 s (8 s with an action). */
export function Toast({ children, onDone, ms = 4000, icon }) {
  useEffect(() => {
    const t = setTimeout(() => onDone?.(), ms)
    return () => clearTimeout(t)
  }, [ms, onDone])
  return <div className="toast" role="status">{icon}{children}</div>
}

/* Skeleton only after 300 ms (never a full-screen spinner). */
export const useLoading = (ms = 300) => {
  const [l, setL] = useState(true)
  useEffect(() => {
    const t = setTimeout(() => setL(false), ms)
    return () => clearTimeout(t)
  }, [ms])
  return l
}

export const Skeleton = () => (
  <div className="card" aria-busy="true" aria-label="Loading">
    <div className="skel" />
    <div className="skel" style={{ width: '70%' }} />
    <div className="skel" style={{ width: '40%' }} />
  </div>
)

/* Wordmark — "Med" + terracotta "Mind" */
export const Wordmark = ({ onDark, size, as: As = 'span', ...p }) => (
  <As className={'wordmark' + (onDark ? ' on-dark' : '') + (size === 'l' ? ' l' : '')} {...p}>
    Med<span>Mind</span>
  </As>
)
