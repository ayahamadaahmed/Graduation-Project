import { useState } from 'react'
import { Link, useParams, useSearchParams, useNavigate } from 'react-router-dom'
import {
  Building2, Plus, BarChart3, Search, Check, ChevronLeft, ChevronRight
} from 'lucide-react'
import { useDemo } from '../../context/DemoContext'
import {
  providers, doctors, byId, FACILITY_TYPES, OWNERSHIP_CATEGORIES,
  GOVERNORATES, catLabel
} from '../../data/mockProviders'
import { patients } from '../../data/mockPatients'
import { roles } from '../../data/mockAdmin'
import { mergeOrgs } from '../../utils/orgs'
import { TODAY } from '../../utils/slots'
import { platformFigures, isDoctorInactive, upcomingWhere, staffOf, STAFF_ROLES } from '../../services/adminPolicy'
import { isLabProvider } from '../../services/bookingService'
import { adminError } from '../../components/common/adminErrors'
import { PERMISSION_MATRIX, MATRIX_ROLES, MATRIX_ROLE_LABEL, CELL_LABEL, cellOf } from '../../data/permissionMatrix'
import { Page, Btn, Table, Badge, Notice, Crumbs, Modal, Confirm, Tabs, EmptyState, ScopeNote } from '../../components/common/ui'
import { roleLabel, accountStatusLabel, orgStatusLabel, specialtyLabel } from '../../utils/labels'

const orgs = s => mergeOrgs(providers, s)
const usersOf = (s, id) => s.users.filter(u => u.orgId === id)

const seedAudit = [
  { time: '14:09', user: 'Reception 01', role: 'Receptionist', action: 'Unauthorized access blocked', resource: 'Patient record', result: 'Blocked' },
  { time: '14:05', user: 'Lab Staff 02', role: 'Laboratory Staff', action: 'Diagnostic report released', resource: 'R-1', result: 'Success' },
  { time: '13:50', user: 'Dr. Salma Hassan', role: 'Doctor', action: 'AI SOAP note approved and signed', resource: 'REP-AI-801', result: 'Success' }
]

const auditRows = s => [...s.audit, ...seedAudit].map((a, i) => ({ ...a, id: i }))

const RESULT_AR = { Success: 'نجح', Blocked: 'محظور' }
// Final phase · localisation: organisation lifecycle words and category labels in the reader's language.
const orgStatus = orgStatusLabel
const typeLabel = (id, ar) => { const f = FACILITY_TYPES.find(c => c.id === id) || OWNERSHIP_CATEGORIES.find(c => c.id === id); return f ? (ar ? f.labelAr || f.label : f.label) : catLabel(id) }
const auditCols = ar => [
  { h: ar ? 'الوقت' : 'Time', render: a => <span className="mono"><bdi>{a.time}</bdi></span> },
  { h: ar ? 'المنفذ' : 'Actor', render: a => <span style={{ display: 'grid' }}><span>{a.user}</span><span className="mu">{roleLabel(a.role, ar)}</span></span> },
  { h: ar ? 'الإجراء' : 'Action', k: 'action' },
  { h: ar ? 'المورد' : 'Resource', render: a => <span className="mono"><bdi>{a.resource}</bdi></span> },
  { h: ar ? 'النتيجة' : 'Result', render: a => <Badge className={a.result === 'Blocked' ? 'err' : 'success'}>{ar ? RESULT_AR[a.result] || a.result : a.result}</Badge> }
]

/* PA-01 · Platform overview (Phase 4): a compact network strip (each figure links to its console page),
   the audit trail as the main content, and a side list of account states that need review. Every figure
   comes from platformFigures / the audit rows — nothing is invented and no clinical data is read. */
// Overview figure tile (module level so its identity is stable across renders — final phase code review).
function OvStat({ x }) {
  const body = <><span className="mu">{x.l}</span><b className="tn">{x.n}</b>{x.d && <span className="helper">{x.d}</span>}</>
  return x.to
    ? <Link to={x.to} className={'kpi desk-stat' + (x.due ? ' is-due' : '')} data-testid={x.id}>{body}</Link>
    : <div className="kpi desk-stat is-static" data-testid={x.id}>{body}</div>
}

export function AdminOv() {
  const s = useDemo()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const o = orgs(s)
  // Counted from the shared demo state (services/adminPolicy platformFigures) — no clinical data is read.
  const fig = platformFigures(s, o, doctors, patients)
  const audit = auditRows(s)
  const blocked = audit.filter(a => a.result === 'Blocked').length
  const strip = [
    { to: '/admin/providers', n: fig.providers, l: L('Providers', 'مقدمو الخدمة'), d: L(`${fig.providersActive} active`, `${fig.providersActive} نشط`), id: 'ov-providers' },
    { to: '/admin/users', n: fig.users, l: L('User accounts', 'حسابات المستخدمين'), d: fig.usersInvited ? L(`${fig.usersInvited} invited`, `${fig.usersInvited} مدعو`) : L('all accepted', 'كلها مقبولة'), id: 'ov-users' },
    { to: '/admin/roles', n: roles.length, l: L('Roles', 'الأدوار'), d: L('permission matrix', 'مصفوفة الصلاحيات'), id: 'ov-roles' },
    { to: '/admin/audit', n: audit.length, l: L('Audit events', 'أحداث التدقيق'), d: blocked ? L(`${blocked} blocked`, `${blocked} محظور`) : L('none blocked', 'لا يوجد محظور'), id: 'ov-audit', due: blocked > 0 },
    { n: fig.doctorsActive, l: L('Active doctors', 'الأطباء النشطون'), id: 'ov-doctors' },
    { n: fig.appointments, l: L('Appointments', 'المواعيد'), d: L('sample data', 'بيانات نموذجية'), id: 'ov-appts' },
    { n: fig.patients, l: L('Patients (sample)', 'المرضى (نموذجي)'), id: 'ov-patients' }
  ]
  const review = [
    blocked && { n: blocked, t: L(blocked === 1 ? 'blocked access attempt in the audit log' : 'blocked access attempts in the audit log', 'محاولة وصول محظورة في سجل التدقيق'), to: '/admin/audit?result=Blocked', id: 'rv-blocked' },
    fig.providersSuspended && { n: fig.providersSuspended, t: L(fig.providersSuspended === 1 ? 'provider suspended' : 'providers suspended', 'مقدم خدمة موقوف'), to: '/admin/providers', id: 'rv-prov-suspended' },
    fig.usersSuspended && { n: fig.usersSuspended, t: L(fig.usersSuspended === 1 ? 'user account suspended' : 'user accounts suspended', 'حساب مستخدم موقوف'), to: '/admin/users', id: 'rv-user-suspended' },
    fig.usersInvited && { n: fig.usersInvited, t: L(fig.usersInvited === 1 ? 'invitation not accepted yet' : 'invitations not accepted yet', 'دعوة لم تُقبل بعد'), to: '/admin/users', id: 'rv-invited' }
  ].filter(Boolean)
  return (
    <Page
      eyebrow={L('Platform admin · Network', 'مدير المنصة · الشبكة')}
      title={ar ? 'نظرة عامة على المنصة' : 'Overview'}
      actions={<Btn o to="/admin/analytics"><BarChart3 size={18} aria-hidden="true" /><span>{L('Analytics', 'التحليلات')}</span></Btn>}
    >
      <section aria-label={L('Network at a glance', 'الشبكة في لمحة')}>
        <div className="desk-strip admin-strip" data-testid="admin-strip">
          {strip.map(x => <OvStat key={x.id} x={x} />)}
        </div>
      </section>

      <div className="admin-ov-grid">
        <section className="admin-audit" aria-label={L('Recent audit events', 'أحدث أحداث التدقيق')}>
          <div className="section-head"><h2>{L('Recent audit events', 'أحدث أحداث التدقيق')}</h2><Link to="/admin/audit">{L('Open the audit log', 'فتح سجل التدقيق')}</Link></div>
          <Table cols={auditCols(ar)} rows={audit.slice(0, 6)} foot={<span>{L('Showing', 'عرض')} <b className="tn">1–{Math.min(6, audit.length)}</b> {L(`of ${audit.length}`, `من ${audit.length}`)}</span>} />
        </section>

        <aside className="card raised admin-review" aria-label={L('Needs review', 'يحتاج إلى مراجعة')}>
          <h3 className="prov-side-h">{L('Needs review', 'يحتاج إلى مراجعة')}</h3>
          {review.length === 0 && <p className="mu">{L('No blocked events, suspensions or open invitations.', 'لا توجد أحداث محظورة أو إيقافات أو دعوات مفتوحة.')}</p>}
          {review.map(item => (
            <Link key={item.id} to={item.to} className="list-row prov-att" data-testid={item.id}>
              <span className="body"><b style={{ fontWeight: 600 }}><bdi className="tn">{item.n}</bdi> {item.t}</b></span>
              <ChevronRight size={18} className="chev dir-icon" aria-hidden="true" />
            </Link>
          ))}
          <div className="prov-side-sect">
            <p className="helper" style={{ margin: 0 }}><b>{L('Tenant boundaries', 'حدود المنشآت')}</b> · {L('Platform admins manage providers and accounts. Patient records stay with each provider and are not readable from the platform console.', 'يدير مدير المنصة مقدمي الخدمة والحسابات. تبقى سجلات المرضى لدى كل مقدم خدمة ولا يمكن قراءتها من لوحة المنصة.')}</p>
          </div>
        </aside>
      </div>
    </Page>
  )
}

/* PA-02 · Create provider — two-column form: identity, locale, contact (17_Screen_Handoff §PA-02).
   Demo only: saves through the existing createOrg sample-data action; nothing is sent to a server. */
const TZ_RE = /^[A-Za-z]+(?:\/[A-Za-z0-9_+-]+)+$/
const CUR_RE = /^[A-Z]{3}$/
const KEY_RE = /^[a-z0-9-]+$/
const slugify = v => v.toLowerCase().normalize('NFKD').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '')

export function AdminProviderNew() {
  const s = useDemo()
  const nav = useNavigate()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const [nf, setNf] = useState({
    name: '', tenantKey: '', slug: '', category: '', ownership: 'private',
    language: 'ar', timezone: 'Africa/Cairo', currency: 'EGP', email: '',
    governorate: 'Cairo', location: '', phone: ''
  })
  const [touched, setTouched] = useState({})
  const [err, setErr] = useState({})
  const set = (k, v) => setNf(f => {
    const next = { ...f, [k]: v }
    if (k === 'name') {
      if (!touched.slug) next.slug = slugify(v)
      if (!touched.tenantKey) next.tenantKey = slugify(v).split('-').filter(Boolean).map(w => w[0]).join('').slice(0, 6)
    }
    return next
  })
  const mark = k => v => { setTouched(t => ({ ...t, [k]: true })); set(k, v) }
  const existing = orgs(s)

  const create = e => {
    e.preventDefault()
    const x = {}
    if (!nf.name.trim()) x.name = L('Enter the provider’s legal name', 'أدخل الاسم القانوني لمقدم الخدمة')
    if (!KEY_RE.test(nf.tenantKey)) x.tenantKey = L('Use lowercase letters, numbers and hyphens', 'استخدم حروفًا إنجليزية صغيرة وأرقامًا وشرطات')
    else if (existing.some(o => (o.tenantKey || '').toLowerCase() === nf.tenantKey)) x.tenantKey = L('This tenant key is already in use', 'مفتاح المنشأة هذا مستخدم بالفعل')
    if (!KEY_RE.test(nf.slug)) x.slug = L('Use lowercase letters, numbers and hyphens', 'استخدم حروفًا إنجليزية صغيرة وأرقامًا وشرطات')
    else if (existing.some(o => o.slug === nf.slug)) x.slug = L('This slug is already in use', 'هذا المعرّف المختصر مستخدم بالفعل')
    if (!nf.category) x.category = L('Choose a provider type', 'اختر نوع مقدم الخدمة')
    if (!TZ_RE.test(nf.timezone)) x.timezone = L('Use an IANA timezone, e.g. Africa/Cairo', 'استخدم منطقة زمنية بصيغة IANA، مثل Africa/Cairo')
    if (!CUR_RE.test(nf.currency)) x.currency = L('Use a 3-letter ISO 4217 code, e.g. EGP', 'استخدم رمز عملة ISO 4217 من 3 أحرف، مثل EGP')
    if (nf.email && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(nf.email)) x.email = L('Enter a valid e-mail address', 'أدخل بريدًا إلكترونيًا صحيحًا')
    if (!nf.location.trim()) x.location = L('Enter the address', 'أدخل العنوان')
    setErr(x)
    if (Object.keys(x).length) return
    const id = s.createOrg(nf)
    nav('/admin/providers/' + id)
  }

  const F = ({ k, label, req, help, children, full }) => (
    <label style={full ? { gridColumn: '1 / -1' } : undefined}>
      <span>{label}{req && <span className="req" aria-hidden="true"> *</span>}</span>
      {children}
      {help && !err[k] && <span className="helper">{help}</span>}
      {err[k] && <span className="field-err" role="alert">{err[k]}</span>}
    </label>
  )

  return (
    <Page
      eyebrow={L('Platform admin · Network', 'إدارة المنصة · الشبكة')}
      title={L('Create provider', 'إنشاء مقدم خدمة')}
    >
      <Crumbs items={[{ to: '/admin/providers', l: L('Providers', 'مقدمو الخدمة') }, { l: L('Create provider', 'إنشاء مقدم خدمة') }]} />
      <form noValidate onSubmit={create} className="pa-form">
        <section className="card form-card">
          <h2 className="fc-h">{L('Identity', 'الهوية')}</h2>
          <div className="form-2col">
            {F({ k: 'name', label: L('Name', 'الاسم'), req: true, children: <input value={nf.name} onChange={e => set('name', e.target.value)} aria-invalid={!!err.name} placeholder={L('e.g. Fictiva Heart Centre', 'مثال: مركز فيكتيفا للقلب')} /> })}
            {F({ k: 'tenantKey', label: L('Tenant key', 'مفتاح المنشأة'), req: true, help: L('Lowercase, used in organisation codes', 'حروف صغيرة، يُستخدم في رموز المنشأة'), children: <input className="mono" dir="ltr" value={nf.tenantKey} onChange={e => mark('tenantKey')(e.target.value)} aria-invalid={!!err.tenantKey} /> })}
            {F({ k: 'slug', label: L('Slug', 'المعرّف المختصر'), req: true, children: <input className="mono" dir="ltr" value={nf.slug} onChange={e => mark('slug')(e.target.value)} aria-invalid={!!err.slug} /> })}
            {F({ k: 'category', label: L('Type', 'النوع'), req: true, children: (
              <select value={nf.category} onChange={e => set('category', e.target.value)} aria-invalid={!!err.category}>
                <option value="">{L('Choose a type', 'اختر النوع')}</option>
                {FACILITY_TYPES.map(c => <option key={c.id} value={c.id}>{ar ? c.labelAr || c.label : c.label}</option>)}
              </select>
            ) })}
          </div>
          <h2 className="fc-h">{L('Locale', 'اللغة والمنطقة')}</h2>
          <div className="form-2col">
            {F({ k: 'language', label: L('Default language', 'اللغة الافتراضية'), children: (
              <select value={nf.language} onChange={e => set('language', e.target.value)}>
                <option value="ar">{L('Arabic (ar)', 'العربية (ar)')}</option>
                <option value="en">{L('English (en)', 'الإنجليزية (en)')}</option>
              </select>
            ) })}
            {F({ k: 'timezone', label: L('Timezone', 'المنطقة الزمنية'), children: <input className="mono" dir="ltr" value={nf.timezone} onChange={e => set('timezone', e.target.value)} aria-invalid={!!err.timezone} /> })}
            {F({ k: 'currency', label: L('Currency', 'العملة'), children: <input className="mono" dir="ltr" maxLength={3} value={nf.currency} onChange={e => set('currency', e.target.value.toUpperCase())} aria-invalid={!!err.currency} /> })}
            {F({ k: 'email', label: L('Contact e-mail', 'البريد الإلكتروني للتواصل'), children: <input type="email" dir="ltr" value={nf.email} onChange={e => set('email', e.target.value)} aria-invalid={!!err.email} placeholder="admin@provider.example" /> })}
          </div>
          <h2 className="fc-h">{L('Contact', 'التواصل')}</h2>
          <div className="form-2col">
            {F({ k: 'ownership', label: L('Ownership', 'الملكية'), children: (
              <select value={nf.ownership} onChange={e => set('ownership', e.target.value)}>
                {OWNERSHIP_CATEGORIES.map(o => <option key={o.id} value={o.id}>{ar ? o.labelAr || o.label : o.label}</option>)}
              </select>
            ) })}
            {F({ k: 'governorate', label: L('Governorate', 'المحافظة'), children: (
              <select value={nf.governorate} onChange={e => set('governorate', e.target.value)}>
                {GOVERNORATES.map(g => <option key={g.id} value={g.name}>{ar ? g.nameAr : `${g.name} (${g.nameAr})`}</option>)}
              </select>
            ) })}
            {F({ k: 'location', label: L('Address', 'العنوان'), req: true, children: <input value={nf.location} onChange={e => set('location', e.target.value)} aria-invalid={!!err.location} placeholder={L('Street, district, city', 'الشارع، الحي، المدينة')} /> })}
            {F({ k: 'phone', label: L('Phone', 'الهاتف'), help: L('Optional', 'اختياري'), children: <input type="tel" dir="ltr" value={nf.phone} onChange={e => set('phone', e.target.value)} placeholder="+20 2 …" /> })}
          </div>
        </section>
        <div className="form-actions">
          <Btn type="submit">{L('Create provider', 'إنشاء مقدم خدمة')}</Btn>
          <Btn o to="/admin/providers">{L('Cancel', 'إلغاء')}</Btn>
        </div>
        <ScopeNote>{L('Sample data only: the provider is added to this browser’s demo store. Nothing is sent to POST /admin/providers.', 'بيانات نموذجية فقط: يُضاف مقدم الخدمة إلى بيانات العرض في هذا المتصفح. لا يُرسل شيء إلى POST /admin/providers.')}</ScopeNote>
      </form>
    </Page>
  )
}

/* PA-01 · Providers list — lifecycle tabs with counts, search, table, limit/offset paging. */
const LIFECYCLE = [
  { id: 'all', label: 'All', labelAr: 'الكل', test: () => true },
  { id: 'Active', label: 'Active', labelAr: 'نشط', test: o => o.status === 'Active' },
  { id: 'Pending', label: 'Pending verification', labelAr: 'بانتظار التحقق', test: o => /Pending/.test(o.status) },
  { id: 'Suspended', label: 'Suspended', labelAr: 'موقوف', test: o => /Suspend|Inactive/.test(o.status) }
]
const PAGE_SIZE = 8

export function AdminProviders() {
  const s = useDemo()
  const nav = useNavigate()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const [cat, setCat] = useState('')
  const [own, setOwn] = useState('')
  const [q, setQ] = useState('')
  const [tab, setTab] = useState('all')
  const [offset, setOffset] = useState(0)

  const base = orgs(s).filter(
    o =>
      (!cat || o.category === cat) &&
      (!own || o.ownership === own) &&
      (o.name + ' ' + o.tenantId + ' ' + o.id).toLowerCase().includes(q.toLowerCase())
  )
  const lc = LIFECYCLE.find(x => x.id === tab)
  const list = base.filter(lc.test)
  const pageRows = list.slice(offset, offset + PAGE_SIZE)
  const resetPage = fn => v => { fn(v); setOffset(0) }


  return (
    <Page
      eyebrow={L('Platform admin · Network', 'إدارة المنصة · الشبكة')}
      title={L('Providers', 'مقدمو الخدمة')}
      actions={
        <>
          <span className="field-box" style={{ width: 300, maxWidth: '100%' }}>
            <Search size={18} className="lead" aria-hidden="true" />
            <input aria-label={L('Search providers', 'ابحث في مقدمي الخدمة')} value={q} onChange={e => resetPage(setQ)(e.target.value)} placeholder={L('Search name or tenant key', 'ابحث بالاسم أو مفتاح المنشأة')} />
          </span>
          <Btn to="/admin/providers/new">
            <Plus size={18} aria-hidden="true" />
            <span>{L('Create provider', 'إنشاء مقدم خدمة')}</span>
          </Btn>
        </>
      }
    >
      <Tabs
        label={L('Lifecycle', 'حالة المنشأة')}
        tabs={LIFECYCLE.map(l => ({ id: l.id, label: ar ? l.labelAr : l.label, count: base.filter(l.test).length }))}
        value={tab}
        onChange={resetPage(setTab)}
      />

      <div className="row" style={{ gap: 12 }}>
        <label style={{ minWidth: 220 }}>
          <span className="sr-only">{L('Type', 'النوع')}</span>
          <select value={cat} onChange={e => resetPage(setCat)(e.target.value)} aria-label={L('Type', 'النوع')}>
            <option value="">{L('All types', 'كل الأنواع')}</option>
            {FACILITY_TYPES.map(c => <option key={c.id} value={c.id}>{ar ? c.labelAr || c.label : c.label}</option>)}
          </select>
        </label>
        <label style={{ minWidth: 220 }}>
          <span className="sr-only">{L('Ownership', 'الملكية')}</span>
          <select value={own} onChange={e => resetPage(setOwn)(e.target.value)} aria-label={L('Ownership', 'الملكية')}>
            <option value="">{L('All ownership sectors', 'كل قطاعات الملكية')}</option>
            {OWNERSHIP_CATEGORIES.map(o => <option key={o.id} value={o.id}>{ar ? o.labelAr || o.label : o.label}</option>)}
          </select>
        </label>
      </div>

      <Table
        rows={pageRows}
        empty={L('No providers match these filters.', 'لا يوجد مقدمو خدمة يطابقون هذه الفلاتر.')}
        caption={L('Providers', 'مقدمو الخدمة')}
        listRow={o => ({ title: o.name, sub: <>{o.location} · <bdi className="mono">{o.tenantId}</bdi></>, trailing: <Badge status={o.status}>{orgStatus(o.status, ar)}</Badge>, to: '/admin/providers/' + o.id })}
        emptyAction={(q || cat || own || tab !== 'all') ? <Btn o size="s" onClick={() => { setQ(''); setCat(''); setOwn(''); setTab('all'); setOffset(0) }}>{L('Clear filters', 'مسح الفلاتر')}</Btn> : null}
        onRowClick={o => nav('/admin/providers/' + o.id)}
        cols={[
          {
            h: L('Provider', 'مقدم الخدمة'),
            render: o => (
              <span style={{ display: 'grid' }}>
                <Link className="pl" to={'/admin/providers/' + o.id}>{o.name}</Link>
                <span className="mu">{o.location}</span>
              </span>
            )
          },
          { h: L('Tenant key', 'مفتاح المنشأة'), render: o => <span className="mono"><bdi>{o.tenantId}</bdi></span> },
          { h: L('Type', 'النوع'), render: o => typeLabel(o.category, ar) },
          { h: L('Ownership', 'الملكية'), render: o => <Badge className="type">{OWNERSHIP_CATEGORIES.some(x => x.id === o.ownership) ? typeLabel(o.ownership, ar) : L('Private', 'خاص')}</Badge> },
          { h: L('Doctors', 'الأطباء'), num: true, render: o => doctors.filter(d => d.providerId === o.id).length },
          { h: L('Lifecycle', 'حالة المنشأة'), render: o => <Badge status={o.status}>{orgStatus(o.status, ar)}</Badge> }
        ]}
        foot={
          <>
            <span>{L('Showing', 'عرض')} <b className="tn">{list.length ? offset + 1 : 0}–{Math.min(offset + PAGE_SIZE, list.length)}</b> {L('of', 'من')} <b className="tn">{list.length}</b></span>
            <span className="grow" />
            <Btn o size="s" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))} aria-label={L('Previous page', 'الصفحة السابقة')}><ChevronLeft size={18} className="dir-icon" aria-hidden="true" /></Btn>
            <span className="mono tn" aria-live="polite">{Math.floor(offset / PAGE_SIZE) + 1} / {Math.max(1, Math.ceil(list.length / PAGE_SIZE))}</span>
            <Btn o size="s" disabled={offset + PAGE_SIZE >= list.length} onClick={() => setOffset(offset + PAGE_SIZE)} aria-label={L('Next page', 'الصفحة التالية')}><ChevronRight size={18} className="dir-icon" aria-hidden="true" /></Btn>
          </>
        }
      />

    </Page>
  )
}

/* PA-03 · Provider detail — lifecycle chip, Activate / Suspend… (reason required), tabs, ledger. */
export function AdminOrg() {
  const { id } = useParams()
  const s = useDemo()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const o = orgs(s).find(x => x.id === id)
  // Final phase code review: every hook runs before the early return below (it was declared after it).
  const [orgErr, setOrgErr] = useState('')
  const [tab, setTab] = useState('details')
  const [activate, setActivate] = useState(false)
  const [suspend, setSuspend] = useState(null)
  const [ed, setEd] = useState(null)

  if (!o) {
    return (
      <div className="card">
        <EmptyState icon={<Building2 size={28} />} title={L('Provider not found', 'مقدم الخدمة غير موجود')} text={L('It may have been removed, or the link is wrong.', 'ربما أُزيل، أو الرابط غير صحيح.')} action={<Btn to="/admin/providers">{L('Back to providers', 'العودة إلى مقدمي الخدمة')}</Btn>} />
      </div>
    )
  }

  const ds = doctors.filter(d => d.providerId === id)
  const us = usersOf(s, id)
  const upcoming = upcomingWhere(s, a => a.providerId === id, TODAY).length
  const active = o.status === 'Active'
  const own = OWNERSHIP_CATEGORIES.some(x => x.id === o.ownership) ? typeLabel(o.ownership, ar) : L('Private', 'خاص')
  const activeWord = st => (st === 'Inactive' ? L('Inactive', 'غير نشط') : L('Active', 'نشط'))

  return (
    <Page
      eyebrow={L('Platform admin · Provider', 'إدارة المنصة · مقدم الخدمة')}
      title={o.name}
      actions={
        <>
          <Badge status={o.status}>{orgStatus(o.status, ar)}</Badge>
          <Btn o onClick={() => setEd({ name: o.name, location: o.location || '', phone: o.phone || '' })}>{L('Edit details', 'تعديل البيانات')}</Btn>
          {active
            ? <Btn o variant="danger" onClick={() => setSuspend({ reason: '', err: '' })}>{L('Suspend…', 'إيقاف…')}</Btn>
            : <Btn onClick={() => setActivate(true)}><Check size={18} aria-hidden="true" />{L('Activate', 'تفعيل')}</Btn>}
        </>
      }
    >
      <Crumbs items={[{ to: '/admin/providers', l: L('Providers', 'مقدمو الخدمة') }, { l: o.name }]} />
      {orgErr && <Notice type="err">{orgErr}</Notice>}

      <Tabs
        label={L('Provider sections', 'أقسام مقدم الخدمة')}
        tabs={[
          { id: 'details', label: L('Details', 'البيانات') },
          { id: 'branches', label: L('Branches', 'الفروع'), count: o.branches?.length || 0 },
          { id: 'doctors', label: L('Doctors', 'الأطباء'), count: ds.length },
          { id: 'users', label: L('Users', 'المستخدمون'), count: us.length },
          { id: 'activity', label: L('Activity', 'النشاط') }
        ]}
        value={tab}
        onChange={setTab}
      />

      {tab === 'details' && (
        <>
          <div className="card raised" style={{ maxWidth: 760, padding: '6px 24px' }}>
            <dl className="kv" style={{ margin: 0 }}>
              <div><dt>{L('Tenant key', 'مفتاح المنشأة')}</dt><dd><bdi>{o.tenantId}</bdi></dd></div>
              <div><dt>{L('Provider ID', 'رقم مقدم الخدمة')}</dt><dd><bdi>{o.id}</bdi></dd></div>
              <div><dt>{L('Type', 'النوع')}</dt><dd className="text">{typeLabel(o.category, ar)}</dd></div>
              <div><dt>{L('Ownership', 'الملكية')}</dt><dd className="text">{own}</dd></div>
              <div><dt>{L('Address', 'العنوان')}</dt><dd className="text">{o.location || '—'}</dd></div>
              <div><dt>{L('Phone', 'الهاتف')}</dt><dd><bdi>{o.phone || '—'}</bdi></dd></div>
              <div><dt>{L('Timezone', 'المنطقة الزمنية')}</dt><dd><bdi>Africa/Cairo</bdi></dd></div>
              <div><dt>{L('Branches', 'الفروع')}</dt><dd>{o.branches?.length || 0}</dd></div>
              {o.suspendReason && o.status !== 'Active' && <div><dt>{L('Suspension reason', 'سبب الإيقاف')}</dt><dd className="text">{o.suspendReason}</dd></div>}
            </dl>
          </div>
          {!active && (
            <Notice title={L('Activating sets the provider to verified and active', 'التفعيل يجعل مقدم الخدمة موثّقًا ونشطًا')}>
              {L('It then appears in patient search and booking.', 'يظهر بعدها في بحث المرضى والحجز.')}
            </Notice>
          )}
        </>
      )}

      {tab === 'branches' && (
        <Table rows={o.branches || []} empty={L('No branches yet.', 'لا توجد فروع بعد.')} cols={[{ h: L('Branch', 'الفرع'), k: 'name' }, { h: L('Branch ID', 'رقم الفرع'), render: b => <span className="mono"><bdi>{b.id}</bdi></span> }, { h: L('Status', 'الحالة'), render: b => <Badge>{activeWord(b.status)}</Badge> }]} />
      )}
      {tab === 'doctors' && (
        <Table
          rows={ds}
          empty={L('No doctors registered.', 'لا يوجد أطباء مسجلون.')}
          cols={[
            { h: L('Doctor', 'الطبيب'), render: d => <span style={{ display: 'grid' }}><b>{ar && d.nameAr ? d.nameAr : d.name}</b><span className="mu">{specialtyLabel(d.specialty, ar)}</span></span> },
            { h: L('Branch', 'الفرع'), k: 'branch' },
            { h: L('Profile', 'الملف'), render: d => <Badge status={isDoctorInactive(s, d.id) ? 'Inactive' : 'Active'}>{isDoctorInactive(s, d.id) ? L('Inactive', 'غير نشط') : L('Active', 'نشط')}</Badge> }
          ]}
        />
      )}
      {tab === 'users' && (
        <Table
          rows={us}
          empty={L('No user accounts for this provider.', 'لا توجد حسابات مستخدمين لمقدم الخدمة هذا.')}
          emptyAction={<Btn o size="s" to={'/admin/users?org=' + id}>{L('Open users', 'فتح المستخدمين')}</Btn>}
          cols={[
            { h: L('User', 'المستخدم'), render: u => <span style={{ display: 'grid' }}><b>{u.name}</b><span className="mu mono"><bdi>{u.email}</bdi></span></span> },
            { h: L('Role', 'الدور'), render: u => roleLabel(u.role, ar) },
            { h: L('Status', 'الحالة'), render: u => <Badge status={u.status}>{accountStatusLabel(u.status, ar)}</Badge> }
          ]}
        />
      )}
      {tab === 'activity' && (
        <Table rows={auditRows(s).filter(a => a.resource === id)} empty={L('No audit events for this provider yet.', 'لا توجد أحداث تدقيق لمقدم الخدمة هذا بعد.')} cols={auditCols(ar)} />
      )}

      {activate && (
        <Confirm
          title={L(`Activate ${o.name}?`, `تفعيل ${o.name}؟`)}
          text={L('The provider becomes active and appears in patient search. This change is recorded in the audit log.', 'يصبح مقدم الخدمة نشطًا ويظهر في بحث المرضى. يُسجَّل هذا التغيير في سجل التدقيق.')}
          yes={L('Activate', 'تفعيل')}
          no={L('Cancel', 'إلغاء')}
          onNo={() => setActivate(false)}
          onYes={() => { const r = s.setOrgStatus(id, 'Active'); setActivate(false); setOrgErr(r?.ok === false ? adminError(r) : '') }}
        />
      )}

      {suspend && (
        <Modal title={L(`Suspend ${o.name}?`, `إيقاف ${o.name}؟`)} onClose={() => setSuspend(null)} closeLabel={L('Close', 'إغلاق')}>
          <form
            noValidate
            style={{ display: 'grid', gap: 14 }}
            onSubmit={e => {
              e.preventDefault()
              if (!suspend.reason.trim()) { setSuspend({ ...suspend, err: L('Enter a reason for the suspension', 'أدخل سبب الإيقاف') }); return }
              const r = s.suspendOrg(id, suspend.reason.trim())
              if (r?.ok === false) { setSuspend({ ...suspend, err: adminError(r) }); return }
              setSuspend(null)
            }}
          >
            <p className="mu" style={{ fontSize: 14.5, lineHeight: 1.65 }}>
              {L('Suspended providers are hidden from patient search and booking. Staff sign-in is blocked until the provider is activated again.', 'يُخفى مقدم الخدمة الموقوف من بحث المرضى والحجز، ويُمنع دخول موظفيه حتى يُعاد تفعيله.')}
            </p>
            <p className="helper" data-testid="suspend-impact" style={{ margin: 0 }}>
              {ar
                ? `${upcoming} موعد قادم يبقى محجوزًا ولا يُلغى تلقائيًا · ${staffOf(s, id).filter(u => u.status === 'Active').length} حساب موظف نشط يفقد الوصول. لا تتأثر سجلات المرضى.`
                : `${upcoming} upcoming appointment(s) stay booked and are not cancelled automatically · ${staffOf(s, id).filter(u => u.status === 'Active').length} active staff account(s) lose access. Patient records are not affected.`}
            </p>
            <label>
              {L('Reason', 'السبب')}
              <textarea value={suspend.reason} onChange={e => setSuspend({ reason: e.target.value, err: '' })} aria-invalid={!!suspend.err} />
              {suspend.err && <span className="field-err" role="alert">{suspend.err}</span>}
            </label>
            <div className="dialog-actions">
              <Btn type="submit" variant="danger">{L('Suspend provider', 'إيقاف مقدم الخدمة')}</Btn>
              <Btn type="button" o onClick={() => setSuspend(null)}>{L('Cancel', 'إلغاء')}</Btn>
            </div>
          </form>
        </Modal>
      )}

      {ed && (
        <Modal title={L('Edit provider details', 'تعديل بيانات مقدم الخدمة')} onClose={() => setEd(null)} closeLabel={L('Close', 'إغلاق')}>
          <form
            noValidate
            style={{ display: 'grid', gap: 14 }}
            onSubmit={e => {
              e.preventDefault()
              if (!ed.name.trim()) { setEd({ ...ed, err: L('Enter the provider’s legal name', 'أدخل الاسم القانوني لمقدم الخدمة') }); return }
              const { err, ...patch } = ed
              const r = s.editOrg(id, patch)
              if (r?.ok === false) { setEd({ ...ed, err: adminError(r) }); return }
              setEd(null)
            }}
          >
            <label>
              {L('Legal name', 'الاسم القانوني')}
              <input value={ed.name} onChange={e => setEd({ ...ed, name: e.target.value, err: '' })} aria-invalid={!!ed.err} />
              {ed.err && <span className="field-err" role="alert">{ed.err}</span>}
            </label>
            <label>
              {L('Address', 'العنوان')}
              <input value={ed.location} onChange={e => setEd({ ...ed, location: e.target.value })} />
            </label>
            <label>
              {L('Phone', 'الهاتف')}
              <input type="tel" dir="ltr" value={ed.phone} onChange={e => setEd({ ...ed, phone: e.target.value })} />
            </label>
            <div className="dialog-actions">
              <Btn type="submit">{L('Save changes', 'حفظ التغييرات')}</Btn>
              <Btn type="button" o onClick={() => setEd(null)}>{L('Cancel', 'إلغاء')}</Btn>
            </div>
          </form>
        </Modal>
      )}
    </Page>
  )
}

// Platform admin account management (WP D). Every change goes through DemoContext → services/adminPolicy:
// role changes need a reason and never grant Platform Admin (allowlist) or touch patient / doctor accounts;
// suspending needs a reason; nobody changes their own account; nothing is deleted.
export function AdminUsers() {
  const s = useDemo()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const [sp] = useSearchParams()
  const [q, setQ] = useState('')
  const [role, setRole] = useState('')
  const [status, setStatus] = useState('')
  const [org, setOrg] = useState(sp.get('org') || '')
  const [dlg, setDlg] = useState(null)
  const [msg, setMsg] = useState(null)
  const all = orgs(s)
  const me = u => s.actor?.email && u.email.toLowerCase() === s.actor.email
  const statuses = [...new Set(s.users.map(u => u.status))]

  const rows = s.users.filter(
    u =>
      (!role || u.role === role) &&
      (!status || u.status === status) &&
      (!org || u.orgId === org) &&
      (u.name + u.email).toLowerCase().includes(q.toLowerCase())
  )
  const done = (res, okText, inDialog) => {
    if (res?.ok) { setDlg(null); setMsg({ type: 'success', text: okText }); return }
    if (inDialog) setDlg(d => (d ? { ...d, err: adminError(res, ar) } : d))
    else { setDlg(null); setMsg({ type: 'err', text: adminError(res, ar) }) }
  }
  const close = () => setDlg(null)
  // Roles a platform admin may assign to this account (adminPolicy.checkRoleChange decides again on submit).
  const targetRoles = u => {
    const lab = isLabProvider(all.find(x => x.id === u.orgId))
    return STAFF_ROLES.filter(r => r !== u.role && r !== 'Doctor' && (r !== 'Laboratory Staff' || lab))
  }
  const roleFixed = u =>
    u.role === 'Platform Admin' ? L('Allowlist only', 'قائمة السماح فقط')
      : u.role === 'Patient' ? L('Patient account', 'حساب مريض')
        : u.role === 'Doctor' ? L('Linked to a doctor profile', 'مرتبط بملف طبيب') : ''

  const actions = u => {
    if (me(u)) return <span className="mu" data-testid="own-account">{L('Your account', 'حسابك')}</span>
    return (
      <span style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        {!roleFixed(u) && u.status !== 'Revoked' && targetRoles(u).length > 0 && (
          <Btn o size="s" onClick={() => setDlg({ kind: 'role', target: u, role: targetRoles(u)[0], reason: '', err: '' })}>{L('Change role…', 'تغيير الدور…')}</Btn>
        )}
        {u.status === 'Active' && u.role !== 'Platform Admin' && (
          <Btn o size="s" variant="danger" onClick={() => setDlg({ kind: 'suspend', target: u, reason: '', err: '' })}>{L('Suspend…', 'إيقاف…')}</Btn>
        )}
        {u.status === 'Suspended' && <Btn o size="s" onClick={() => setDlg({ kind: 'reactivate', target: u })}>{L('Reactivate', 'إعادة التفعيل')}</Btn>}
        {u.status === 'Invited' && <Btn o size="s" variant="danger" onClick={() => setDlg({ kind: 'revoke', target: u, reason: '', err: '' })}>{L('Revoke invitation…', 'إلغاء الدعوة…')}</Btn>}
      </span>
    )
  }

  return (
    <Page eyebrow={L('Platform admin · Accounts', 'مدير المنصة · الحسابات')} title={L('Users', 'المستخدمون')} sub={L('Accounts, roles and the provider each account belongs to.', 'الحسابات والأدوار والمنشأة التي ينتمي إليها كل حساب.')}>
      <ScopeNote title={L('Demo account changes', 'تغييرات حسابات تجريبية')}>
        {L('Changes are saved in this browser’s demo data and written to the audit log. Platform Admin access comes from an allowlist and can’t be granted here. Nothing is deleted.', 'تُحفظ التغييرات في بيانات العرض في هذا المتصفح وتُسجّل في سجل التدقيق. صلاحية مدير المنصة تأتي من قائمة سماح ولا تُمنح هنا. لا يُحذف شيء.')}
      </ScopeNote>
      {msg && <div data-testid="admin-user-msg"><Notice type={msg.type}>{msg.text}</Notice></div>}
      <div className="card filters">
        <label>
          {L('Search', 'بحث')}
          <span className="field-box">
            <Search size={18} className="lead" aria-hidden="true" />
            <input value={q} onChange={e => setQ(e.target.value)} placeholder={L('Name or e-mail', 'الاسم أو البريد')} />
          </span>
        </label>
        <label>
          {L('Role', 'الدور')}
          <select value={role} onChange={e => setRole(e.target.value)}>
            <option value="">{L('All roles', 'كل الأدوار')}</option>
            {roles.map(r => (
              <option key={r} value={r}>{roleLabel(r, ar)}</option>
            ))}
          </select>
        </label>
        <label>
          {L('Status', 'الحالة')}
          <select value={status} onChange={e => setStatus(e.target.value)} data-testid="user-status-filter">
            <option value="">{L('All statuses', 'كل الحالات')}</option>
            {statuses.map(x => <option key={x} value={x}>{accountStatusLabel(x, ar)}</option>)}
          </select>
        </label>
        <label>
          {L('Provider', 'المنشأة')}
          <select value={org} onChange={e => setOrg(e.target.value)}>
            <option value="">{L('All providers', 'كل المنشآت')}</option>
            {all.map(o => (
              <option key={o.id} value={o.id}>{o.name}</option>
            ))}
          </select>
        </label>
      </div>

      <Table
        rows={rows}
        empty={L('No user accounts match your filters.', 'لا توجد حسابات تطابق التصفية.')}
        listRow={u => ({ title: u.name, sub: <><bdi className="mono">{u.email}</bdi> · {roleLabel(u.role, ar)}</>, trailing: <Badge status={u.status}>{accountStatusLabel(u.status, ar)}</Badge>, actions: actions(u) })}
        cols={[
          {
            h: L('User', 'المستخدم'),
            render: u => (
              <span style={{ display: 'grid' }}>
                <b>{u.name}</b>
                <span className="mu mono"><bdi>{u.email}</bdi></span>
              </span>
            )
          },
          {
            h: L('Role', 'الدور'),
            render: u => (
              <span style={{ display: 'grid' }} data-testid="user-role">
                <span>{roleLabel(u.role, ar)}{(u.addOns || []).includes('diagnostic_reviewer') ? L(' · reviewer', ' · مراجع') : ''}</span>
                {roleFixed(u) && <span className="mu" style={{ fontSize: 12 }}>{roleFixed(u)}</span>}
              </span>
            )
          },
          {
            h: L('Provider', 'المنشأة'),
            render: u => byId(all, u.orgId)?.name || <span className="mu">{L('Platform', 'المنصة')}</span>
          },
          {
            h: L('Status', 'الحالة'),
            render: u => (
              <span style={{ display: 'grid', gap: 2 }}>
                <span data-testid="user-status"><Badge className={u.status === 'Active' ? 'badge success' : u.status === 'Invited' ? 'badge' : 'badge err'}>{accountStatusLabel(u.status, ar)}</Badge></span>
                {u.status === 'Suspended' && u.suspendReason && <span className="mu" style={{ fontSize: 12 }}>{u.suspendReason}</span>}
              </span>
            )
          },
          { h: L('Actions', 'الإجراءات'), render: actions }
        ]}
      />

      {dlg?.kind === 'role' && (
        <Modal title={L(`Change the role of ${dlg.target.name}`, `تغيير دور ${dlg.target.name}`)} onClose={close} closeLabel={L('Close', 'إغلاق')}>
          <form noValidate style={{ display: 'grid', gap: 12 }} data-testid="role-form" onSubmit={e => {
            e.preventDefault()
            done(s.changeUserRole(dlg.target.id, dlg.role, dlg.reason), L(`${dlg.target.name} is now ${dlg.role}. The change applies from their next action.`, `أصبح ${dlg.target.name} ${roleLabel(dlg.role, true)}. يسري التغيير من إجرائه التالي.`), true)
          }}>
            <p className="mu" style={{ margin: 0 }}>{L(`Current role: ${dlg.target.role}. Platform Admin can’t be assigned here, and patient and doctor accounts keep their role.`, `الدور الحالي: ${roleLabel(dlg.target.role, true)}. لا يمكن تعيين مدير المنصة هنا، وتحتفظ حسابات المرضى والأطباء بأدوارها.`)}</p>
            <label>{L('New role', 'الدور الجديد')}
              <select value={dlg.role} onChange={e => setDlg({ ...dlg, role: e.target.value, err: '' })}>
                {targetRoles(dlg.target).map(r => <option key={r} value={r}>{roleLabel(r, ar)}</option>)}
              </select>
            </label>
            <label>{L('Reason', 'السبب')}<textarea rows={3} value={dlg.reason} onChange={e => setDlg({ ...dlg, reason: e.target.value, err: '' })} maxLength={300} /></label>
            {dlg.err && <span className="field-err" role="alert">{dlg.err}</span>}
            <div className="dialog-actions">
              <Btn type="submit">{L('Change role', 'تغيير الدور')}</Btn>
              <Btn type="button" o onClick={close}>{L('Cancel', 'إلغاء')}</Btn>
            </div>
          </form>
        </Modal>
      )}
      {['suspend', 'revoke'].includes(dlg?.kind) && (
        <Modal title={dlg.kind === 'revoke' ? L(`Revoke the invitation for ${dlg.target.name}?`, `إلغاء دعوة ${dlg.target.name}؟`) : L(`Suspend ${dlg.target.name}?`, `إيقاف ${dlg.target.name}؟`)} onClose={close} closeLabel={L('Close', 'إغلاق')}>
          <form noValidate style={{ display: 'grid', gap: 12 }} data-testid="user-reason-form" onSubmit={e => {
            e.preventDefault()
            done(s.setAccountStatus(dlg.target.id, dlg.kind === 'revoke' ? 'Revoked' : 'Suspended', dlg.reason), dlg.kind === 'revoke' ? L('Invitation revoked.', 'تم إلغاء الدعوة.') : L(`${dlg.target.name} is suspended and can’t sign in.`, `تم إيقاف ${dlg.target.name} ولا يمكنه تسجيل الدخول.`), true)
          }}>
            <p className="mu" style={{ margin: 0 }}>{dlg.kind === 'revoke'
              ? L('The invitation can no longer be used. The record is kept for the audit trail.', 'لن يمكن استخدام الدعوة. يُحتفظ بالسجل للتدقيق.')
              : L('The account can’t sign in or make changes until it is reactivated. Nothing is deleted.', 'لا يمكن للحساب تسجيل الدخول أو إجراء تغييرات حتى يُعاد تفعيله. لا يُحذف شيء.')}</p>
            <label>{L('Reason', 'السبب')}<textarea rows={3} value={dlg.reason} onChange={e => setDlg({ ...dlg, reason: e.target.value, err: '' })} maxLength={300} /></label>
            {dlg.err && <span className="field-err" role="alert">{dlg.err}</span>}
            <div className="dialog-actions">
              <Btn type="submit" variant="danger">{dlg.kind === 'revoke' ? L('Revoke invitation', 'إلغاء الدعوة') : L('Suspend account', 'إيقاف الحساب')}</Btn>
              <Btn type="button" o onClick={close}>{L('Cancel', 'إلغاء')}</Btn>
            </div>
          </form>
        </Modal>
      )}
      {dlg?.kind === 'reactivate' && <Confirm title={L(`Reactivate ${dlg.target.name}?`, `إعادة تفعيل ${dlg.target.name}؟`)} text={L('The account can sign in again with its current role.', 'يمكن للحساب تسجيل الدخول مرة أخرى بدوره الحالي.')} yes={L('Reactivate', 'إعادة التفعيل')} onNo={close} onYes={() => done(s.setAccountStatus(dlg.target.id, 'Active'), L('Account reactivated.', 'تمت إعادة تفعيل الحساب.'))} />}
    </Page>
  )
}

// Read-only view of the permission rules the prototype enforces (data/permissionMatrix.js). Roles are not
// edited from the browser: each cell is checked by the mock operation named in "Enforced by".
export function AdminRoles() {
  const s = useDemo()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const i = ar ? 1 : 0
  const [selectedRole, setSelectedRole] = useState(roles[1])
  const roleUsers = s.users.filter(u => u.role === selectedRole)

  return (
    <Page
      eyebrow={L('Platform admin · Access', 'مدير المنصة · الصلاحيات')}
      title={L('Roles & permissions', 'الأدوار والصلاحيات')}
      sub={L('What each of the six roles can do in this prototype.', 'ما يمكن لكل دور من الأدوار الستة فعله في هذا النموذج.')}
    >
      <ScopeNote title={L('Read-only permission matrix', 'مصفوفة صلاحيات للقراءة فقط')}>
        {L('These rules are checked by the demo’s operations, not only by hiding buttons. In production the backend enforces them from the staff token; they can’t be edited here.', 'تتحقق عمليات العرض من هذه القواعد، وليس بإخفاء الأزرار فقط. في الإنتاج يفرضها الخادم من رمز الموظف؛ ولا يمكن تعديلها هنا.')}
      </ScopeNote>

      <div className="card tw" data-testid="permission-matrix">
        <table className="cards">
          <caption className="sr-only">{L('Permission matrix', 'مصفوفة الصلاحيات')}</caption>
          <thead>
            <tr>
              <th scope="col">{L('Operation', 'العملية')}</th>
              {MATRIX_ROLES.map(r => <th scope="col" key={r}>{MATRIX_ROLE_LABEL[r][i]}</th>)}
            </tr>
          </thead>
          <tbody>
            {PERMISSION_MATRIX.map(row => (
              <tr key={row.id}>
                <td>
                  <span style={{ display: 'grid' }}>
                    <b style={{ fontWeight: 600 }}>{row.label[i]}</b>
                    <span className="mu mono" style={{ fontSize: 11 }}>{L('Enforced by', 'يُفرض في')}: <bdi dir="ltr" lang="en" translate="no">{row.where}</bdi></span>
                  </span>
                </td>
                {MATRIX_ROLES.map(r => {
                  const c = cellOf(row, r)
                  return <td key={r} data-label={MATRIX_ROLE_LABEL[r][i]} className={c === 'no' ? 'mx-no' : undefined}>{c === 'no' ? <span className="mu" aria-label={L('Not allowed', 'غير مسموح')}>—</span> : <span><Badge className={c === 'yes' || c === 'own' ? 'badge success' : 'badge'}>{CELL_LABEL[c][i]}</Badge></span>}</td>
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="section-head"><h2>{L('Users by role', 'المستخدمون حسب الدور')}</h2></div>
      <div className="card" style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }} role="group" aria-label={L('Choose a role', 'اختر دورًا')}>
        {roles.map(r => (
          <button
            key={r}
            type="button"
            className={'opt' + (r === selectedRole ? ' sel' : '')}
            aria-pressed={r === selectedRole}
            onClick={() => setSelectedRole(r)}
            style={{ flex: '1 1 160px' }}
          >
            <b>{roleLabel(r, ar)}</b>
            <div className="mu" style={{ fontSize: 12 }}>
              {s.users.filter(u => u.role === r && u.status === 'Active').length} {L('active', 'نشط')} · {s.users.filter(u => u.role === r).length} {L('total', 'الإجمالي')}
            </div>
          </button>
        ))}
      </div>
      <Table
        rows={roleUsers}
        empty={L('No users currently assigned to this role.', 'لا يوجد مستخدمون بهذا الدور حاليًا.')}
        cols={[
          { h: L('User', 'المستخدم'), k: 'name' },
          { h: L('E-mail', 'البريد'), render: u => <span className="mono"><bdi>{u.email}</bdi></span> },
          { h: L('Provider', 'المنشأة'), render: u => byId(orgs(s), u.orgId)?.name || <span className="mu">{L('Platform', 'المنصة')}</span> },
          { h: L('Status', 'الحالة'), render: u => <Badge status={u.status}>{accountStatusLabel(u.status, ar)}</Badge> }
        ]}
      />
    </Page>
  )
}

export function AdminAudit() {
  const s = useDemo()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const [params] = useSearchParams()
  const [q, setQ] = useState('')
  const [r, setR] = useState(['Success', 'Blocked'].includes(params.get('result')) ? params.get('result') : '')

  const rows = auditRows(s).filter(
    a =>
      (!r || a.result === r) &&
      (a.action + a.user + a.resource + a.role).toLowerCase().includes(q.toLowerCase())
  )

  return (
    <Page
      eyebrow={L('Platform admin · Compliance', 'مدير المنصة · الامتثال')}
      title={L('Audit log', 'سجل التدقيق')}
      sub={L('Sign-in, booking, clinical-review and administration events, newest first.', 'أحداث تسجيل الدخول والحجز والمراجعة السريرية والإدارة، الأحدث أولًا.')}
    >
      <div className="card filters">
        <label>
          {L('Search', 'بحث')}
          <span className="field-box">
            <Search size={18} className="lead" aria-hidden="true" />
            <input value={q} onChange={e => setQ(e.target.value)} placeholder={L('Actor, action or resource', 'المنفذ أو الإجراء أو المورد')} />
          </span>
        </label>
        <label>
          {L('Result', 'النتيجة')}
          <select value={r} onChange={e => setR(e.target.value)}>
            <option value="">{L('All results', 'كل النتائج')}</option>
            <option value="Success">{L('Success', 'نجح')}</option>
            <option value="Blocked">{L('Blocked', 'محظور')}</option>
          </select>
        </label>
      </div>

      <Table cols={auditCols(ar)} rows={rows} empty={L('No audit events match these filters.', 'لا توجد أحداث تدقيق تطابق هذه الفلاتر.')} foot={<span>{L('Showing', 'عرض')} <b className="tn">{rows.length}</b> {L('events', 'حدث')}</span>} />
    </Page>
  )
}
