import { Suspense, useEffect, useRef, useState } from 'react'
import { NavLink, Outlet, Link, Navigate, useNavigate, useLocation } from 'react-router-dom'
import {
  Globe, User as UserIcon, LogOut, RefreshCw, ChevronsUpDown,
  Lock
} from 'lucide-react'
import { useDemo } from '../context/DemoContext'
import { NAV } from '../utils/nav'
import { Badge, Btn, Modal, Notice, PortalCtx, Wordmark, useDialogFocus } from '../components/common/ui'
import NavItem, { ICONS } from '../components/navigation/NavItem'
import NotificationBell from '../components/navigation/NotificationCentre'
import Ember from '../components/common/Ember'
import { TODAY } from '../utils/slots'
import { RouteErrorBoundary, CrashProbe } from '../components/common/ErrorBoundary'
import { providers, byId } from '../data/mockProviders'

const T = {
  en: {
    demo: 'Demo · sample data', account: 'Account', profile: 'Profile & account', lang: 'العربية',
    langLabel: 'Switch to Arabic', switch: 'Switch demo account', signout: 'Sign out', more: 'More',
    menu: 'Menu', skip: 'Skip to content', platform: 'Platform admin · web', patientWeb: 'Patient · web',
    foot: 'MedMind · demo build · all records are sample data · changes stay in this browser until the end of the day', close: 'Close', me: 'Me', acct: 'Account',
    ask: 'Ask MedMind', askSub: 'Demo assistant'
  },
  ar: {
    demo: 'عرض توضيحي · بيانات نموذجية', account: 'الحساب', profile: 'الملف والحساب', lang: 'English',
    langLabel: 'التبديل إلى الإنجليزية', switch: 'تبديل حساب العرض', signout: 'تسجيل الخروج', more: 'المزيد',
    menu: 'القائمة', skip: 'تخطَّ إلى المحتوى', platform: 'إدارة المنصة · ويب', patientWeb: 'المريض · ويب',
    foot: 'MedMind · نسخة عرض توضيحي · جميع السجلات بيانات نموذجية · تبقى التغييرات في هذا المتصفح حتى نهاية اليوم', close: 'إغلاق', me: 'حسابي', acct: 'حسابي',
    ask: 'اسأل MedMind', askSub: 'المساعد التجريبي'
  }
}

const isPatientPortal = p => p === 'patient'

const initials = n => (n || '').replace(/^(Dr\.|Prof\.)\s*/i, '').replace(/\(.*?\)/g, '').trim()
  .split(/\s+/).slice(0, 2).map(w => w[0] || '').join('').toUpperCase()

// Phase 4: role names in Arabic (the account keeps its English role for data and tests).
const ROLE_AR = { patient: 'مريض', doctor: 'طبيب', reception: 'موظف استقبال', lab: 'فريق المعمل', provider: 'مدير مقدم الخدمة', admin: 'مدير المنصة' }
const roleText = (user, ar) => (ar && ROLE_AR[user.roleKey]) || user.role

/* ST-08 pattern — signed in, but this workspace belongs to another role. */
function AccessDenied({ user, cfg, lang }) {
  const ar = lang === 'ar'
  return (
    <div className="auth" style={{ alignItems: 'center', justifyContent: 'center', padding: 20 }}>
      <div className="card raised" style={{ maxWidth: 520, width: '100%', padding: 32, display: 'grid', gap: 14, textAlign: 'center', justifyItems: 'center' }}>
        <span className="ei" style={{ width: 72, height: 72, borderRadius: 999, display: 'grid', placeItems: 'center', background: 'radial-gradient(circle at 50% 30%, #FFFEFB, #EFE9E0)', boxShadow: 'inset 0 0 0 1px var(--border-subtle)', color: 'var(--forest-700)' }}>
          <Lock size={28} aria-hidden="true" />
        </span>
        <p className="eyebrow">403 · {ar ? 'غير مصرح' : 'Not authorised'}</p>
        <h1 style={{ fontSize: 26 }}>{ar ? 'هذه المساحة غير متاحة لحسابك' : 'This workspace isn’t available to your account'}</h1>
        <p className="mu" style={{ fontSize: 15, lineHeight: 1.6 }}>
          {ar
            ? `أنت مسجل الدخول بصفة ${roleText(user, true)}. هذا القسم مخصص لـ ${cfg.labelAr}.`
            : `You are signed in as ${user.role}. This area is for ${cfg.label} accounts.`}
        </p>
        <div className="row" style={{ justifyContent: 'center', marginTop: 6 }}>
          <Btn to={'/' + user.roleKey}>{ar ? 'الذهاب إلى مساحة عملي' : 'Go to my workspace'}</Btn>
          <Btn o to="/login">{ar ? 'تسجيل الدخول بحساب آخر' : 'Sign in with another account'}</Btn>
        </div>
      </div>
    </div>
  )
}

/* Signed in, but the platform or provider admin has since suspended the account or its provider, or changed its
   role (Phase 2B Final, WP D/E). The session keeps no permissions: every mock operation refuses it as well. */
const BLOCKED_TEXT = {
  'account-suspended': ['Your account is no longer active', 'حسابك لم يعد نشطًا', 'An administrator suspended this account or revoked its invitation. Contact your administrator if you think this is a mistake.', 'أوقف أحد المسؤولين هذا الحساب أو ألغى دعوته. تواصل مع المسؤول إذا كنت تعتقد أن هذا خطأ.'],
  'provider-suspended': ['Your organisation is suspended', 'منشأتك موقوفة', 'The platform administrator suspended this healthcare provider. Staff can’t use the workspace until it is activated again. Patient records are not affected.', 'أوقف مدير المنصة هذه المنشأة. لا يمكن للموظفين استخدام مساحة العمل حتى يُعاد تفعيلها. سجلات المرضى لا تتأثر.'],
  'role-changed': ['Your role has changed', 'تغيّر دورك', 'An administrator changed the role of this account. Sign in again to open the workspace for your new role.', 'غيّر أحد المسؤولين دور هذا الحساب. سجّل الدخول مرة أخرى لفتح مساحة العمل الخاصة بدورك الجديد.']
}
function SessionBlocked({ reason, lang, onSignOut }) {
  const ar = lang === 'ar'
  const [title, titleAr, text, textAr] = BLOCKED_TEXT[reason] || BLOCKED_TEXT['account-suspended']
  return (
    <div className="auth" style={{ alignItems: 'center', justifyContent: 'center', padding: 20 }} data-testid="session-blocked" data-reason={reason}>
      <div className="card raised" role="alert" style={{ maxWidth: 520, width: '100%', padding: 32, display: 'grid', gap: 14, textAlign: 'center', justifyItems: 'center' }}>
        <span className="ei" style={{ width: 72, height: 72, borderRadius: 999, display: 'grid', placeItems: 'center', background: 'radial-gradient(circle at 50% 30%, #FFFEFB, #EFE9E0)', boxShadow: 'inset 0 0 0 1px var(--border-subtle)', color: 'var(--forest-700)' }}>
          <Lock size={28} aria-hidden="true" />
        </span>
        <p className="eyebrow">{ar ? 'تم إيقاف الجلسة' : 'Session paused'}</p>
        <h1 style={{ fontSize: 26 }}>{ar ? titleAr : title}</h1>
        <p className="mu" style={{ fontSize: 15, lineHeight: 1.6 }}>{ar ? textAr : text}</p>
        <div className="row" style={{ justifyContent: 'center', marginTop: 6 }}>
          <Btn onClick={onSignOut}>{ar ? 'تسجيل الدخول مرة أخرى' : 'Sign in again'}</Btn>
        </div>
      </div>
    </div>
  )
}

/* Sidebar item with an optional section heading before it (Phase 3B grouped navigation). */
function NavGroupItem({ heading, children }) {
  return heading ? (<><p className="sb-group" aria-hidden="true">{heading}</p>{children}</>) : children
}

/* Bottom sheet used for "More" on the tab bar. */
function Sheet({ onClose, label, children }) {
  const ref = useDialogFocus(onClose)
  return (
    <div className="modal-overlay sheet-overlay" onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}>
      <div ref={ref} className="sheet" role="dialog" aria-modal="true" aria-label={label}>
        <div className="grabber" aria-hidden="true" />
        {children}
      </div>
    </div>
  )
}

/* Phase 4: shown in place of a page while its code chunk loads (route-level code splitting).
   Nothing appears for the first 250 ms, so fast loads never flash; after that a quiet skeleton with a
   status label. Never a full-screen spinner. */
function PageLoading({ ar }) {
  const [show, setShow] = useState(false)
  useEffect(() => { const t = setTimeout(() => setShow(true), 250); return () => clearTimeout(t) }, [])
  if (!show) return <div className="page-loading" aria-busy="true" />
  return (
    <div className="page-loading card" role="status" aria-busy="true" data-testid="page-loading">
      <span className="sr-only">{ar ? 'جارٍ تحميل الصفحة…' : 'Loading the page…'}</span>
      <div className="skel" style={{ width: '42%', height: 22 }} />
      <div className="skel" />
      <div className="skel" style={{ width: '70%' }} />
    </div>
  )
}

export default function PortalLayout({ portal }) {
  const { user, actor, logout, lang, toggleLang, updateUserProfile } = useDemo()
  const [showProfile, setShowProfile] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  const [sheetOpen, setSheetOpen] = useState(false)
  const [profilePhone, setProfilePhone] = useState(user?.phone || '+20 100 000 0002')
  const [profileSaved, setProfileSaved] = useState(false)
  const nav = useNavigate()
  const location = useLocation()
  const menuRef = useRef(null)
  const isFullScreenRoom = location.pathname.includes('/teleconsult/room/')
  const t = T[lang] || T.en
  const ar = lang === 'ar'

  const cfg = NAV[portal]

  // Close menus on route change and on outside click / Esc.
  useEffect(() => { setMenuOpen(false); setSheetOpen(false) }, [location.pathname])
  useEffect(() => {
    if (!menuOpen) return
    const onDown = e => { if (menuRef.current && !menuRef.current.contains(e.target)) setMenuOpen(false) }
    const onKey = e => { if (e.key === 'Escape') setMenuOpen(false) }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('keydown', onKey) }
  }, [menuOpen])

  // Guests are sent to sign in; the page they asked for is passed along so sign-in can return them to it.
  if (!user) return <Navigate to={portal === 'admin' ? '/login?portal=admin' : '/login'} replace state={{ from: { pathname: location.pathname, search: location.search } }} />
  if (user.roleKey !== portal) return <AccessDenied user={user} cfg={cfg} lang={lang} />
  if (actor?.blocked) return <SessionBlocked reason={actor.blocked} lang={lang} onSignOut={() => { logout(); nav(portal === 'admin' ? '/login?portal=admin' : '/login') }} />

  const org = user.orgId ? byId(providers, user.orgId) : null
  const orgLine = portal === 'admin' ? t.platform : portal === 'patient' ? t.patientWeb : (org?.name || user.role)
  const tenantLine = org?.tenantId || null
  const label = item => (ar ? item[3] || item[0] : item[0])
  const items = cfg.items
  // Tab bar = up to four role destinations + "Me" / "Account" (every mobile frame ends with it).
  // Phase 3B (approved decision 3): when the portal has an Ask entry (patient), the bar holds five
  // destinations with Ask in the centre and the account opens from the avatar in the app bar.
  const askItem = items.find(i => i[5] === 'ask')
  const tabCandidates = items.filter(i => i[4])
  let tabItems = askItem ? tabCandidates.filter(i => i !== askItem).slice(0, 4) : tabCandidates.slice(0, 4)
  if (askItem) tabItems = [...tabItems.slice(0, 2), askItem, ...tabItems.slice(2)]
  const sheetItems = items.filter(i => !tabItems.includes(i))
  const groupAt = idx => (cfg.groups || []).find(g => g[0] === idx)
  const onAssistant = location.pathname.startsWith('/patient/assistant')
  const todayLine = new Date(TODAY + 'T12:00:00').toLocaleDateString(ar ? 'ar-EG-u-nu-latn' : 'en-GB', { weekday: 'long', day: 'numeric', month: 'long' })
  const tabLabel = item => Array.isArray(item[4]) ? (ar ? item[4][1] : item[4][0]) : label(item)
  const isPatient = portal === 'patient'
  const isAdmin = portal === 'admin'
  // Phones say "Patient", not "Patient · web"; staff see their organisation.
  const shortLine = isPatient ? (ar ? cfg.labelAr : cfg.label) : orgLine
  const colCls = 'sb-col' + (isAdmin ? ' sb-admin-col' : isPatient ? ' sb-patient-col' : '')
  // Phase 4: the assistant is a full-height chat workspace on tablets and phones (styles/refine.css).
  const mainCls = 'main ' + (isAdmin ? 'main-admin' : isPatient ? 'main-patient' : 'main-pro') + (onAssistant ? ' main-asst' : '')
  const endFor = to => to.split('/').length < 3

  const signOut = () => { setMenuOpen(false); setSheetOpen(false); logout(); nav('/login') }
  const openProfile = () => { setMenuOpen(false); setSheetOpen(false); setProfilePhone(user.phone || '+20 100 000 0002'); setShowProfile(true) }

  const handleProfileSave = e => {
    e.preventDefault()
    updateUserProfile({ phone: profilePhone })
    setProfileSaved(true)
    setTimeout(() => setProfileSaved(false), 2500)
  }

  const accountActions = (
    <>
      <button type="button" onClick={openProfile}><UserIcon size={18} aria-hidden="true" />{t.profile}</button>
      <button type="button" onClick={() => { toggleLang(); setMenuOpen(false) }} lang={ar ? 'en' : 'ar'}>
        <Globe size={18} aria-hidden="true" />{t.lang}
      </button>
      <Link to="/login"><RefreshCw size={18} aria-hidden="true" />{t.switch}</Link>
      <hr />
      <button type="button" className="danger-item" onClick={signOut}><LogOut size={18} aria-hidden="true" />{t.signout}</button>
    </>
  )

  // Patient frames (P-07…P-44) carry no portal eyebrow; staff and admin frames do (A-01-web, PA-01).
  return (
    <PortalCtx.Provider value={{ eyebrow: isPatientPortal(portal) ? '' : (ar ? cfg.eyebrowAr : cfg.eyebrow), lang, demo: true }}>
      <a className="skip-link" href="#main">{t.skip}</a>
      <div className={'app app-' + portal}>
        {/* Sidebar (≥ 1280) / rail (1024–1279) */}
        <div className={colCls}>
          <nav className="sb" aria-label={ar ? cfg.labelAr : cfg.label}>
            <Link to={'/' + portal} className="sb-brand" aria-label={'MedMind — ' + orgLine}>
              <Wordmark />
              <span className="sb-org">{orgLine}</span>
            </Link>

            <div className="sb-nav">
              {items.map((item, idx) => {
                const g = groupAt(idx)
                return (
                  <NavGroupItem key={item[1]} heading={g ? (ar ? g[2] : g[1]) : null}>
                    <NavItem to={item[1]} label={label(item)} icon={item[2]} end={endFor(item[1])} />
                  </NavGroupItem>
                )
              })}
            </div>

            <div className="sb-foot" ref={menuRef}>
              {menuOpen && <div className="menu" role="menu" aria-label={t.account}>{accountActions}</div>}
              <button
                type="button"
                className="sb-user"
                aria-haspopup="menu"
                aria-expanded={menuOpen}
                onClick={() => setMenuOpen(o => !o)}
                title={user.name}
              >
                <span className="sb-avatar" aria-hidden="true">{user.avatar || initials(user.name)}</span>
                <span className="who">
                  <b dir="auto">{user.name}</b>
                  <span>{roleText(user, ar)}</span>
                </span>
                <ChevronsUpDown size={16} className="chev" aria-hidden="true" />
              </button>
            </div>
          </nav>
        </div>

        <main id="main" className={mainCls} tabIndex={-1}>
          <div className="main-inner">
            {!isFullScreenRoom && (
              <>
                {/* Web (≥ 1024): context line, Ask shortcut (patient), notifications */}
                <div className="topbar" data-testid="topbar">
                  <div className="tb-ctx"><span className="tb-dot" aria-hidden="true" /><span>{shortLine}</span><span aria-hidden="true">·</span><span>{todayLine}</span></div>
                  {isPatient && !onAssistant && (
                    <Link to="/patient/assistant" className="tb-btn" data-testid="ask-shortcut">
                      <Ember size="s" />{t.ask}
                    </Link>
                  )}
                  <NotificationBell variant="top" />
                </div>
                {/* Phones and tablets (≤ 1023): brand, notifications, account (patient) */}
                <div className="m-appbar" data-testid="m-appbar">
                  <Link to={'/' + portal} className="ab-brand" aria-label={'MedMind — ' + orgLine}>
                    <Wordmark />
                    <span className="ab-org">{shortLine}</span>
                  </Link>
                  <NotificationBell variant="bar" />
                  {askItem && (
                    <button type="button" className="ab-avatar" onClick={() => setSheetOpen(true)} aria-haspopup="dialog" aria-expanded={sheetOpen} aria-label={t.acct} data-qa="account-menu">
                      {user.avatar || initials(user.name)}
                    </button>
                  )}
                </div>
              </>
            )}
            <div key={location.pathname} className="page-transition">
              {/* A render error inside a portal screen keeps the shell and navigation usable (REC-01). */}
              <RouteErrorBoundary variant="page">
                <CrashProbe />
                <Suspense fallback={<PageLoading ar={ar} />}>
                  <Outlet />
                </Suspense>
              </RouteErrorBoundary>
            </div>
            {!isFullScreenRoom && <footer className="console-foot"><span>{t.foot}</span></footer>}
          </div>
        </main>

        {/* Bottom tab bar (≤ 1023): role destinations + Me / Account (P-07, D-01, F-01, L-01, A-01) */}
        <nav className="tabbar" aria-label={t.menu}>
          {tabItems.map(item => {
            const I = ICONS[item[2]]
            if (item === askItem) {
              return (
                <NavLink key={item[1]} to={item[1]} className="ask-tab" aria-label={label(item)}>
                  <span className="orb" aria-hidden="true"><Ember size="s" /></span><span aria-hidden="true">{tabLabel(item)}</span>
                </NavLink>
              )
            }
            return (
              <NavLink key={item[1]} to={item[1]} end={endFor(item[1])}>
                {({ isActive }) => (<><I size={22} strokeWidth={isActive ? 2 : 1.75} aria-hidden="true" /><span>{tabLabel(item)}</span><i aria-hidden="true" /></>)}
              </NavLink>
            )
          })}
          {!askItem && (
            <button type="button" onClick={() => setSheetOpen(true)} aria-haspopup="dialog" aria-expanded={sheetOpen} data-qa="account-menu">
              <UserIcon size={22} strokeWidth={1.75} aria-hidden="true" /><span>{isPatient ? t.acct : t.me}</span><i aria-hidden="true" />
            </button>
          )}
        </nav>

        {sheetOpen && (
          <Sheet onClose={() => setSheetOpen(false)} label={isPatient ? t.acct : t.me}>
            <div className="sheet-user">
              <span className="av" aria-hidden="true">{user.avatar || initials(user.name)}</span>
              <span><b dir="auto">{user.name}</b><span className="mu">{roleText(user, ar)} · {orgLine}</span></span>
            </div>
            {sheetItems.length > 0 && (
              <>
                <hr />
                <nav aria-label={ar ? cfg.labelAr : cfg.label}>
                  {sheetItems.map(item => {
                    const I = ICONS[item[2]]
                    return (
                      <NavLink key={item[1]} to={item[1]} end={endFor(item[1])}>
                        <I size={20} strokeWidth={1.75} aria-hidden="true" />{label(item)}
                      </NavLink>
                    )
                  })}
                </nav>
              </>
            )}
            <hr />
            <div className="sheet-list">{accountActions}</div>
          </Sheet>
        )}

        {showProfile && (
          <Modal title={ar ? 'الملف والحساب' : 'Profile & account'} onClose={() => setShowProfile(false)} closeLabel={t.close}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
              <div className="av" aria-hidden="true">{user.avatar || initials(user.name)}</div>
              <div style={{ display: 'grid', gap: 4 }}>
                <h3>{user.name}</h3>
                <p className="mu" dir="ltr" style={{ textAlign: 'start' }}><bdi>{user.email}</bdi></p>
                <div className="row" style={{ gap: 6 }}><Badge className="type">{roleText(user, ar)}</Badge></div>
              </div>
            </div>
            <dl className="kv" style={{ margin: 0 }}>
              <div><dt>{ar ? 'الدور' : 'Role'}</dt><dd>{user.roleKey}</dd></div>
              {user.nationalId && <div><dt>{ar ? 'الرقم القومي' : 'National ID'}</dt><dd><bdi>{user.nationalId}</bdi></dd></div>}
              {org && <div><dt>{ar ? 'المنشأة' : 'Organisation'}</dt><dd className="text">{org.name}</dd></div>}
              {tenantLine && <div><dt>{ar ? 'رمز المستأجر' : 'Tenant'}</dt><dd>{tenantLine}</dd></div>}
            </dl>
            {isPatient ? (
              <>
                <dl className="kv" style={{ margin: 0 }}>
                  <div><dt>{ar ? 'رقم الهاتف' : 'Phone'}</dt><dd><bdi>{user.phone || '+20 100 •••• 002'}</bdi></dd></div>
                </dl>
                <Notice title={ar ? 'تعديل الاسم أو الهاتف يتم في مكتب الاستقبال' : 'Name and phone changes are made at the front desk'}>
                  {ar ? 'لا يدعم الإصدار الأول تعديل الملف من التطبيق.' : 'V1 does not support editing your profile from the app (GAP-15).'}
                </Notice>
              </>
            ) : (
              <form onSubmit={handleProfileSave} style={{ display: 'grid', gap: 12 }}>
                <label>
                  {ar ? 'رقم الهاتف المسجل' : 'Registered phone number'}
                  <input type="tel" dir="ltr" value={profilePhone} onChange={e => setProfilePhone(e.target.value)} />
                  <span className="helper">{ar ? 'يُحفظ في بيانات العرض المحلية فقط.' : 'Saved to local demo data only.'}</span>
                </label>
                {profileSaved && (
                  <Notice type="success">{ar ? 'تم حفظ التعديلات' : 'Profile updated'}</Notice>
                )}
                <div className="dialog-actions">
                  <Btn type="submit">{ar ? 'حفظ التغييرات' : 'Save changes'}</Btn>
                  <Btn type="button" o onClick={() => setShowProfile(false)}>{t.close}</Btn>
                </div>
              </form>
            )}
          </Modal>
        )}
      </div>
    </PortalCtx.Provider>
  )
}
