import { useState, useRef } from 'react'
import { Link, useParams, useNavigate, useSearchParams } from 'react-router-dom'
import {
  Hospital, Sparkles, Stethoscope, FlaskConical, ScanLine, HeartHandshake,
  MapPin, Phone, Clock, Calendar, Video, AlertCircle, ArrowLeft, ShieldCheck,
  ChevronRight, X, Pencil, Info
} from 'lucide-react'
import { useDemo } from '../../context/DemoContext'
import useAsync from '../../hooks/useAsync'
import useCurrentUser from '../../hooks/useCurrentUser'
import { listProviders } from '../../services/providerService'
import {
  providers, doctors, byId, FACILITY_TYPES, OWNERSHIP_CATEGORIES,
  SPECIALTIES, GOVERNORATES, catLabel
} from '../../data/mockProviders'
import { patients } from '../../data/mockPatients'
import { mergeOrgs } from '../../utils/orgs'
import { activeBranches, isDoctorInactive } from '../../services/adminPolicy'
import { TODAY } from '../../utils/slots'
import { nowTime } from '../../utils/dates'
import {
  isLabProvider, isHospital, labTestsOf, slotsFor, nextFree, NOTES_MAX
} from '../../services/bookingService'
import { Page, Btn, Notice, Async, KV, Crumbs, ScopeNote, Tabs, Segmented, EmptyState } from '../../components/common/ui'
import TimePicker from '../../components/patient/TimePicker'
import { fmtDate, fmt12 } from '../../utils/format'
import { EXTRA_SPEC_AR, visitLabel } from '../../utils/labels'
import { planFor } from '../../services/preparationPolicy'
import { PolicyPreview } from '../../components/preparation/PrepParts'
import { policyCopy } from '../../components/preparation/prepCopy'

const ICON_MAP = { Hospital, Sparkles, Stethoscope, FlaskConical, ScanLine, HeartHandshake }

// Doctor profiles the provider admin set inactive are not listed or bookable (Phase 2B Final).
const docsOf = (o, s) => doctors.filter(d => d.providerId === o.id && !isDoctorInactive(s, d.id))
// What a provider can be booked for in this demo: doctors (clinic / hospital / centre) or lab tests.
const bookKind = (o, s) => (isLabProvider(o) ? (labTestsOf(o).length ? 'lab' : null) : docsOf(o, s).length ? 'doctor' : null)
const spLabel = (id, ar) => { const x = SPECIALTIES.find(v => v.id === id); return x ? (ar ? x.labelAr : x.label) : (ar && EXTRA_SPEC_AR[id]) || id }
const slotOpts = (all) => ({ today: TODAY, now: nowTime(), providers: all })

/* ==========================================================================
   P-08 / P-09 · Find care — search, facility type, filters. Filters live in the URL so returning
   from a provider profile keeps them (Phase 2B.1).
   ========================================================================== */
const FILTER_KEYS = ['cat', 'ownership', 'gov', 'dist', 'sp', 'visit', 'q', 'sort']

export function FindCare() {
  const s = useDemo()
  const ar = s.lang === 'ar'
  const st = useAsync(listProviders, [])
  const [params, setParams] = useSearchParams()

  const f = Object.fromEntries(FILTER_KEYS.map(k => [k, params.get(k) || (k === 'sort' ? 'name' : '')]))
  const setF = next => {
    const p = new URLSearchParams()
    FILTER_KEYS.forEach(k => { if (next[k] && !(k === 'sort' && next[k] === 'name')) p.set(k, next[k]) })
    setParams(p, { replace: true })
  }
  const set = k => e => setF({ ...f, [k]: e.target.value })
  const blank = Object.fromEntries(FILTER_KEYS.map(k => [k, k === 'sort' ? 'name' : '']))

  return (
    <Page
      title={ar ? 'ابحث عن رعاية' : 'Find care'}
      sub={ar ? 'المستشفيات والعيادات والمعامل ومراكز الأشعة في الدليل التجريبي.' : 'Hospitals, clinics, laboratories and imaging centres in the sample directory.'}
    >
      <Async state={st}>
        {base => {
          const all = mergeOrgs(base, s).filter(o => o.status === 'Active')
          const currentGov = GOVERNORATES.find(g => g.name === f.gov)
          const availableDistricts = currentGov ? currentGov.districts : []

          const filtered = all.filter(o => {
            if (f.cat && o.category !== f.cat) return false
            if (f.ownership && o.ownership !== f.ownership) return false
            if (f.gov && o.governorate !== f.gov) return false
            if (f.dist && o.district !== f.dist) return false
            if (f.sp && !o.specialties.includes(f.sp) && !docsOf(o, s).some(d => d.specialty === f.sp)) return false
            if (f.visit && !o.visits.includes(f.visit)) return false
            if (f.q) {
              const q = f.q.trim().toLowerCase()
              const hay = [
                o.name, o.nameAr, o.location, o.district, o.governorate,
                ...(o.specialties || []), ...(o.services || []),
                ...docsOf(o, s).flatMap(d => [d.name, d.nameAr, d.specialty])
              ].filter(Boolean).map(x => String(x).toLowerCase())
              if (!hay.some(x => x.includes(q))) return false
            }
            return true
          }).sort((a, b) => (f.sort === 'doctors' ? docsOf(b, s).length - docsOf(a, s).length : a.name.localeCompare(b.name)))

          const active = FILTER_KEYS.filter(k => k !== 'sort' && f[k])
          const chipLabel = k => {
            if (k === 'cat') { const c = FACILITY_TYPES.find(x => x.id === f.cat); return c ? (ar ? c.labelAr : c.label) : f.cat }
            if (k === 'ownership') { const c = OWNERSHIP_CATEGORIES.find(x => x.id === f.ownership); return c ? (ar ? c.labelAr : c.label) : f.ownership }
            if (k === 'gov') return ar ? currentGov?.nameAr || f.gov : f.gov
            if (k === 'sp') return spLabel(f.sp, ar)
            if (k === 'q') return `“${f.q}”`
            return f[k]
          }

          return (
            <>
              <div className="grid" role="group" aria-label={ar ? 'أنواع المنشآت' : 'Facility types'} style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(150px, 1fr))', gap: 12 }}>
                <button type="button" className={'cat' + (!f.cat ? ' on' : '')} aria-pressed={!f.cat} onClick={() => setF({ ...f, cat: '' })}>
                  <Hospital size={22} color="var(--teal)" aria-hidden="true" />
                  <b>{all.length}</b>
                  <span>{ar ? 'جميع المنشآت' : 'All facilities'}</span>
                </button>
                {FACILITY_TYPES.map(c => {
                  const IconComp = ICON_MAP[c.icon] || Hospital
                  return (
                    <button key={c.id} type="button" className={'cat' + (f.cat === c.id ? ' on' : '')} aria-pressed={f.cat === c.id} onClick={() => setF({ ...f, cat: c.id })}>
                      <IconComp size={22} color="var(--teal)" aria-hidden="true" />
                      <b>{all.filter(o => o.category === c.id).length}</b>
                      <span>{ar ? c.labelAr : c.label}</span>
                    </button>
                  )
                })}
              </div>

              <div className="card filters">
                <label>
                  {ar ? 'بحث بالاسم أو الطبيب أو التخصص' : 'Search facility, doctor or specialty'}
                  <input value={f.q} onChange={set('q')} placeholder={ar ? 'مثال: جلدية، معمل، د. سلمى' : 'e.g. dermatology, lab, Dr. Salma'} />
                </label>
                <label>
                  {ar ? 'المحافظة' : 'Governorate'}
                  <select value={f.gov} onChange={e => setF({ ...f, gov: e.target.value, dist: '' })}>
                    <option value="">{ar ? 'جميع المحافظات' : 'All governorates'}</option>
                    {GOVERNORATES.map(g => <option key={g.id} value={g.name}>{ar ? g.nameAr : g.name}</option>)}
                  </select>
                </label>
                <label>
                  {ar ? 'المنطقة / الحي' : 'District'}
                  <select value={f.dist} onChange={set('dist')} disabled={!f.gov}>
                    <option value="">{ar ? 'جميع المناطق' : 'All districts'}</option>
                    {availableDistricts.map(d => <option key={d} value={d}>{d}</option>)}
                  </select>
                </label>
                <label>
                  {ar ? 'التخصص' : 'Specialty'}
                  <select value={f.sp} onChange={set('sp')}>
                    <option value="">{ar ? 'جميع التخصصات' : 'All specialties'}</option>
                    {SPECIALTIES.map(sp => <option key={sp.id} value={sp.id}>{ar ? sp.labelAr : sp.label}</option>)}
                  </select>
                </label>
                <label>
                  {ar ? 'تبعية المنشأة' : 'Ownership'}
                  <select value={f.ownership} onChange={set('ownership')}>
                    <option value="">{ar ? 'جميع القطاعات' : 'All ownership types'}</option>
                    {OWNERSHIP_CATEGORIES.map(o => <option key={o.id} value={o.id}>{ar ? o.labelAr : o.label}</option>)}
                  </select>
                </label>
                <label>
                  {ar ? 'نوع الزيارة' : 'Visit type'}
                  <select value={f.visit} onChange={set('visit')}>
                    <option value="">{ar ? 'أي نوع' : 'Any'}</option>
                    <option value="In-person">{ar ? 'حضوري' : 'In-person'}</option>
                    <option value="Online">{ar ? 'عن بُعد' : 'Online'}</option>
                  </select>
                </label>
                <label>
                  {ar ? 'ترتيب حسب' : 'Sort by'}
                  <select value={f.sort} onChange={set('sort')}>
                    <option value="name">{ar ? 'الاسم أبجديًا' : 'Name (A–Z)'}</option>
                    <option value="doctors">{ar ? 'عدد الأطباء' : 'Most doctors'}</option>
                  </select>
                </label>
                {active.length > 0 && (
                  <div style={{ display: 'flex', alignItems: 'flex-end' }}>
                    <Btn o onClick={() => setF(blank)}>{ar ? 'مسح الفلاتر' : 'Clear filters'}</Btn>
                  </div>
                )}
              </div>

              <p className="mu" role="status" aria-live="polite" data-testid="fc-count">
                {ar ? `${filtered.length} منشأة مطابقة` : `${filtered.length} ${filtered.length === 1 ? 'facility matches' : 'facilities match'}`}
              </p>

              {filtered.length ? (
                <div className="grid">
                  {filtered.map(o => {
                    const ds = docsOf(o, s)
                    const kind = bookKind(o, s)
                    const ownershipObj = OWNERSHIP_CATEGORIES.find(x => x.id === o.ownership)
                    const tests = labTestsOf(o)
                    return (
                      <div key={o.id} className="card" data-testid="fc-card" style={{ display: 'grid', gap: 12, minWidth: 0, overflowWrap: 'anywhere', alignContent: 'start' }}>
                        <div style={{ display: 'flex', gap: 12 }}>
                          <span className="logo-sm" aria-hidden="true">{o.name[0]}</span>
                          <div>
                            <h3 style={{ fontSize: 16 }}>{ar && o.nameAr ? o.nameAr : o.name}</h3>
                            <div className="row" style={{ marginTop: 4 }}>
                              <span className="badge type">{(() => { const t = FACILITY_TYPES.find(x => x.id === o.category); return t ? (ar ? t.labelAr : t.label) : catLabel(o.category) })()}</span>
                              {ownershipObj && <span className="badge navy" style={{ fontSize: 11 }}>{ar ? ownershipObj.labelAr : ownershipObj.label}</span>}
                            </div>
                          </div>
                        </div>
                        <div className="mu" style={{ fontSize: 12, display: 'grid', gap: 4 }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}><MapPin size={14} color="var(--teal)" aria-hidden="true" /><span>{o.location}</span></div>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}><Phone size={14} color="var(--teal)" aria-hidden="true" /><bdi>{o.phone}</bdi></div>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}><Clock size={14} color="var(--teal)" aria-hidden="true" /><span>{o.hours}</span></div>
                        </div>
                        {isLabProvider(o) ? (
                          <div style={{ fontSize: 13 }}>
                            <b>{ar ? 'التحاليل:' : 'Tests:'}</b> <span className="mu">{tests.slice(0, 4).join(', ') || (ar ? 'غير مدرجة' : 'None listed')}</span>
                          </div>
                        ) : (
                          <>
                            <div style={{ fontSize: 13 }}>
                              <b>{ar ? 'التخصصات:' : 'Specialties:'}</b>{' '}
                              <span className="mu">{o.specialties.slice(0, 4).map(x => spLabel(x, ar)).join(ar ? '، ' : ', ') + (o.specialties.length > 4 ? '…' : '')}</span>
                            </div>
                            <div style={{ fontSize: 13 }}>
                              <b>{ar ? 'الأطباء:' : 'Doctors:'}</b>{' '}
                              <span className="mu">{ds.length ? ds.map(d => (ar && d.nameAr ? d.nameAr : d.name)).join(ar ? '، ' : ', ') : (ar ? 'لا يوجد أطباء مدرجون للحجز' : 'No doctors listed for booking')}</span>
                            </div>
                          </>
                        )}
                        <div className="row" style={{ marginTop: 4 }}>
                          <Btn o to={'/patient/providers/' + o.id}>{ar ? 'تفاصيل المنشأة' : 'View facility'}</Btn>
                          {kind === 'doctor' && <Btn to={'/patient/book?provider=' + o.id}>{ar ? 'احجز زيارة' : 'Book a visit'}</Btn>}
                          {kind === 'lab' && <Btn to={'/patient/book?provider=' + o.id}>{ar ? 'احجز تحليلًا' : 'Book a test'}</Btn>}
                        </div>
                        {!kind && <p className="helper">{ar ? 'الحجز عبر الهاتف مع مكتب الاستقبال.' : 'Book by phone with the front desk.'}</p>}
                      </div>
                    )
                  })}
                </div>
              ) : (
                <div className="card" data-testid="fc-empty">
                  <EmptyState
                    icon={<AlertCircle size={28} />}
                    title={ar ? 'لا توجد منشآت مطابقة' : 'No facilities match your search'}
                    text={ar ? 'أزل أحد الفلاتر أدناه أو امسحها جميعًا لعرض المزيد.' : 'Remove one of the filters below, or clear them all to see more.'}
                    action={
                      <div style={{ display: 'grid', gap: 10, justifyItems: 'center' }}>
                        <div className="row" style={{ justifyContent: 'center' }}>
                          {active.map(k => (
                            <button key={k} type="button" className="btn o s" onClick={() => setF({ ...f, [k]: '', ...(k === 'gov' ? { dist: '' } : {}) })} aria-label={(ar ? 'إزالة الفلتر ' : 'Remove filter ') + chipLabel(k)}>
                              {chipLabel(k)} <X size={14} aria-hidden="true" />
                            </button>
                          ))}
                        </div>
                        <Btn onClick={() => setF(blank)}>{ar ? 'مسح كل الفلاتر' : 'Clear all filters'}</Btn>
                      </div>
                    }
                  />
                </div>
              )}
            </>
          )
        }}
      </Async>
    </Page>
  )
}

/* ==========================================================================
   P-11 / P-12 / P-13 · Provider profile — dark hero, tabs. Clinics and hospitals list doctors
   (booking carries the provider and doctor); laboratories list tests (test-first, no doctor).
   ========================================================================== */
const initials = n => n.replace(/^(Dr\.?|د\.)\s*/, '').split(/\s+/).slice(0, 2).map(w => w[0]).join(/[\u0600-\u06FF]/.test(n) ? ' ' : '')

export function ProviderDetails() {
  const { id } = useParams()
  const s = useDemo()
  const nav = useNavigate()
  const ar = s.lang === 'ar'
  const all = mergeOrgs(providers, s)
  const o = all.find(x => x.id === id)
  const lab = isLabProvider(o)
  const [tab, setTab] = useState(lab ? 'tests' : 'doctors')

  if (!o || o.status !== 'Active') {
    return (
      <Notice type="err">
        {ar ? 'المنشأة غير موجودة أو غير متاحة.' : 'Facility not found or unavailable.'} <Link to="/patient/find-care">{ar ? 'العودة إلى البحث' : 'Back to Find care'}</Link>
      </Notice>
    )
  }

  const ds = docsOf(o, s)
  const tests = labTestsOf(o)
  const kind = bookKind(o, s)
  const ownershipObj = OWNERSHIP_CATEGORIES.find(x => x.id === o.ownership)
  const name = ar && o.nameAr ? o.nameAr : o.name
  const tabs = [
    ...(lab ? [{ id: 'tests', label: ar ? 'التحاليل' : 'Tests', count: tests.length }] : [{ id: 'doctors', label: ar ? 'الأطباء' : 'Doctors', count: ds.length }]),
    { id: 'overview', label: ar ? 'نظرة عامة' : 'Overview' },
    ...(lab ? [] : [{ id: 'services', label: ar ? 'الخدمات' : 'Services' }]),
    { id: 'branches', label: ar ? 'الفروع' : 'Branches', count: activeBranches(o).length }
  ]
  const back = () => (window.history.length > 1 ? nav(-1) : nav('/patient/find-care'))

  return (
    <div className="page-enter prov-profile">
      <div className="pp-top">
        <button type="button" className="icon-btn" onClick={back} aria-label={ar ? 'رجوع إلى البحث' : 'Back to Find care'}>
          <ArrowLeft size={20} className="dir-icon" aria-hidden="true" />
        </button>
        <Crumbs items={[{ to: '/patient/find-care', l: ar ? 'البحث عن رعاية' : 'Find care' }, { l: name }]} />
      </div>

      <section className="pp-hero">
        <div className="pp-id">
          <span className="pp-ic" aria-hidden="true">{lab ? <FlaskConical size={24} /> : <Hospital size={24} />}</span>
          <div>
            <h1>{name}</h1>
            <div className="pp-chips">
              <span className="tag on-dark">{(() => { const t = FACILITY_TYPES.find(x => x.id === o.category); return t ? (ar ? t.labelAr : t.label) : catLabel(o.category) })()}</span>
              {ownershipObj && <span className="pp-own"><ShieldCheck size={14} aria-hidden="true" />{ar ? ownershipObj.labelAr : ownershipObj.label}</span>}
            </div>
          </div>
        </div>
        <p className="pp-line">
          {activeBranches(o).length} {ar ? 'فروع' : activeBranches(o).length === 1 ? 'branch' : 'branches'} · {o.governorate} · {o.visits.map(v => <bdi key={v} className="pp-visit">{visitLabel(v, ar)}</bdi>)}
        </p>
        <div className="fp-actions">
          {kind === 'doctor' && (
            <Btn variant="onfocus" to={'/patient/book?provider=' + o.id}><Calendar size={18} aria-hidden="true" />{ar ? 'احجز موعدًا' : 'Book a visit'}</Btn>
          )}
          {kind === 'lab' && (
            <Btn variant="onfocus" to={'/patient/book?provider=' + o.id}><FlaskConical size={18} aria-hidden="true" />{ar ? 'احجز تحليلًا' : 'Book a test'}</Btn>
          )}
          {!kind && <span className="pp-line"><Phone size={14} aria-hidden="true" /> {ar ? 'للحجز اتصل بـ' : 'To book, call'} <bdi>{o.phone}</bdi></span>}
        </div>
      </section>

      <Tabs tabs={tabs} value={tab} onChange={setTab} label={ar ? 'أقسام مقدم الخدمة' : 'Provider sections'} />

      {tab === 'doctors' && (
        ds.length ? (
          <div className="doc-cards">
            {ds.map(d => {
              const n = nextFree(s, { kind: 'doctor', doctorId: d.id }, slotOpts(all))
              return (
                <Link key={d.id} className="doc-card" to={`/patient/book?provider=${o.id}&doctor=${d.id}`} aria-label={`${ar ? 'احجز مع' : 'Book with'} ${d.name}`}>
                  <div className="dc-main">
                    <span className="dc-av" aria-hidden="true">{initials(ar && d.nameAr ? d.nameAr : d.name)}</span>
                    <div className="dc-body">
                      <b>{ar && d.nameAr ? d.nameAr : d.name}</b>
                      <span className="dc-sub">{spLabel(d.specialty, ar)} · {d.exp} {ar ? 'سنة خبرة' : 'yrs experience'}</span>
                      <div className="dc-chips">{(o.visits || []).map(v => <span key={v} className="dc-tag">{visitLabel(v, ar)}</span>)}</div>
                    </div>
                  </div>
                  <div className="dc-foot">
                    <span>{d.branch} · <span className="mono tn">EGP {d.fee}</span></span>
                    <span className={n ? 'dc-next' : 'mu'}>{n ? <><bdi>{fmtDate(n.date)}</bdi> <bdi className="mono tn">{n.time}</bdi></> : (ar ? 'اتصل بالمنشأة' : 'Call facility')}</span>
                  </div>
                </Link>
              )
            })}
          </div>
        ) : (
          <Notice>{ar ? 'لا يوجد أطباء متاحون للحجز. تواصل مع الاستقبال مباشرة.' : 'No doctors are listed for booking. Contact the front desk directly.'} <bdi>{o.phone}</bdi></Notice>
        )
      )}

      {tab === 'tests' && (
        tests.length ? (
          <div className="card list" data-testid="lab-tests">
            {tests.map(t => (
              <Link key={t} to={`/patient/book?provider=${o.id}&test=${encodeURIComponent(t)}`} className="list-row">
                <span className="lead" aria-hidden="true"><FlaskConical size={18} /></span>
                <span className="body">
                  <b>{t}</b>
                  <span>{ar ? 'تحليل واحد لكل حجز · السعر وتعليمات التحضير يؤكدها المعمل' : 'One test per booking · price and preparation are confirmed by the lab'}</span>
                </span>
                <ChevronRight size={18} className="chev dir-icon" aria-hidden="true" />
              </Link>
            ))}
          </div>
        ) : (
          <Notice>{ar ? 'لا توجد تحاليل مدرجة للحجز. تواصل مع المعمل.' : 'No tests are listed for booking. Contact the lab.'} <bdi>{o.phone}</bdi></Notice>
        )
      )}

      {tab === 'overview' && (
        <KV
          items={{
            [ar ? 'المحافظة' : 'Governorate']: o.governorate,
            [ar ? 'الحي' : 'District']: o.district,
            [ar ? 'العنوان' : 'Address']: o.location,
            [ar ? 'الهاتف' : 'Phone']: o.phone,
            [ar ? 'ساعات العمل' : 'Hours']: o.hours,
            [ar ? 'أنواع الزيارة' : 'Visits']: o.visits.map(v => visitLabel(v, ar)).join(ar ? '، ' : ', ')
          }}
        />
      )}

      {tab === 'services' && (
        <div className="card" style={{ display: 'grid', gap: 14 }}>
          <div>
            <h2 className="h-sec">{ar ? 'التخصصات' : 'Specialties'}</h2>
            <div className="dc-chips" style={{ marginTop: 8 }}>{o.specialties.map(x => <span key={x} className="dc-tag">{spLabel(x, ar)}</span>)}</div>
          </div>
          <div>
            <h2 className="h-sec">{ar ? 'الخدمات' : 'Services'}</h2>
            <div className="dc-chips" style={{ marginTop: 8 }}>{o.services.filter(x => !(o.servicesOff || []).includes(x)).map(x => <span key={x} className="dc-tag">{x}</span>)}</div>
          </div>
        </div>
      )}

      {tab === 'branches' && (
        <div className="card list">
          {activeBranches(o).map(b => (
            <div key={b.id} className="list-row">
              <span className="lead" aria-hidden="true"><MapPin size={18} /></span>
              <span className="body"><b>{b.name}</b><span>{o.governorate}{o.phone ? ' · ' : ''}<bdi>{o.phone}</bdi></span></span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

/* ==========================================================================
   Booking — condensed to the handoff path (REC-11, doc 22 journeys 2–4):
     doctor visit:  Provider → Doctor (hospital: specialty first) → Visit type* → Time → Review
     lab test:      Provider → Test (one test, no doctor)                      → Time → Review
   (* only when the provider offers more than one visit type). Steps already known from the entry
   point (provider page, doctor card, lab test, assistant) are pre-filled and skipped; every step
   stays editable from the step bar or the review. The result is a PENDING request saved in the shared
   demo state for the front desk to confirm — never a confirmed booking (P-24, GAP-01).
   ========================================================================== */
const STEP_LABELS = {
  provider: { en: 'Provider', ar: 'مقدم الخدمة' },
  doctor: { en: 'Doctor', ar: 'الطبيب' },
  test: { en: 'Test', ar: 'التحليل' },
  pick: { en: 'Doctor or test', ar: 'الطبيب أو التحليل' },
  visit: { en: 'Visit type', ar: 'نوع الزيارة' },
  time: { en: 'Date & time', ar: 'التاريخ والوقت' },
  review: { en: 'Review', ar: 'المراجعة' }
}

export function Book() {
  const s = useDemo()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const [params] = useSearchParams()
  const nav = useNavigate()
  const { patientId } = useCurrentUser()
  const me = (s.patients || []).find(p => p.id === patientId) || byId(patients, patientId) || { name: s.user?.name }
  const all = mergeOrgs(providers, s).filter(o => o.status === 'Active')
  const bookable = all.filter(o => bookKind(o, s))
  const submitting = useRef(false)

  // Entry context from the URL (provider page, doctor card, lab test, assistant).
  const [b, setB] = useState(() => {
    const pDoc = byId(doctors, params.get('doctor'))
    const pProv = bookable.find(o => o.id === (params.get('provider') || pDoc?.providerId))
    const pTest = params.get('test')
    const okDoc = pDoc && pProv && pDoc.providerId === pProv.id && !isLabProvider(pProv) && !isDoctorInactive(s, pDoc.id)
    return {
      providerId: pProv ? pProv.id : '',
      doctorId: okDoc ? pDoc.id : '',
      specialty: okDoc ? pDoc.specialty : params.get('sp') || '',
      serviceName: pProv && labTestsOf(pProv).includes(pTest) ? pTest : '',
      branch: '',
      visit: 'In-person',
      visitOk: false, // the patient confirms the visit type when the provider offers more than one
      date: '',
      time: '',
      notes: ''
    }
  })
  const [filt, setFilt] = useState({ q: '', gov: params.get('gov') || '', type: '' })
  const [err, setErr] = useState('')
  const [result, setResult] = useState(null)

  const prov = all.find(o => o.id === b.providerId)
  const isLab = isLabProvider(prov)
  const doc = byId(doctors, b.doctorId)
  const branch = isLab ? b.branch || activeBranches(prov)[0]?.name || '' : doc?.branch || ''
  const visits = !prov || isLab ? ['In-person'] : prov.visits?.length ? prov.visits : ['In-person']
  const target = isLab ? { kind: 'lab', providerId: prov?.id, branch } : { kind: 'doctor', doctorId: b.doctorId }
  const getSlots = d => slotsFor(s, target, d, slotOpts(all))

  const steps = ['provider', prov ? (isLab ? 'test' : 'doctor') : 'pick', ...(prov && !isLab && visits.length > 1 ? ['visit'] : []), 'time', 'review']
  const done = {
    provider: !!prov,
    doctor: !!doc,
    test: !!b.serviceName,
    pick: false,
    visit: !!b.visit && b.visitOk,
    time: !!(b.date && b.time),
    review: false
  }
  const firstOpen = () => steps.find(x => !done[x]) || 'review'
  const [step, setStep] = useState(firstOpen)
  const canOpen = x => steps.slice(0, steps.indexOf(x)).every(y => done[y])
  const go = x => { setErr(''); setStep(x); window.scrollTo?.({ top: 0 }) }
  const next = () => { const i = steps.indexOf(step); go(steps[Math.min(i + 1, steps.length - 1)]) }
  const prev = () => { const i = steps.indexOf(step); go(steps[Math.max(i - 1, 0)]) }
  const patch = p => { setErr(''); setB(v => ({ ...v, ...p })) }

  // Changing an earlier choice clears only the choices that depend on it.
  const chooseProvider = o => {
    if (o.id !== b.providerId) {
      const keepDoc = doc && doc.providerId === o.id
      patch({
        providerId: o.id,
        doctorId: keepDoc ? b.doctorId : '',
        serviceName: labTestsOf(o).includes(b.serviceName) ? b.serviceName : '',
        branch: '',
        visit: (o.visits || []).includes(b.visit) ? b.visit : 'In-person',
        time: ''
      })
    }
    setErr(''); setStep(isLabProvider(o) ? 'test' : 'doctor')
  }
  const chooseDoctor = d => { patch({ doctorId: d.id, specialty: d.specialty, ...(d.id !== b.doctorId ? { time: '' } : {}) }); setStep(visits.length > 1 ? 'visit' : 'time') }
  const chooseTest = t => { patch({ serviceName: t }); setStep('time') }

  const fee = !isLab && doc ? (b.visit === 'Online' ? doc.onlineFee : doc.fee) : null
  // Final phase: the provider's payment and preparation policy for this visit (preview; it is set at confirmation).
  const plan = prov ? planFor({ kind: isLab ? 'lab' : 'doctor', doctorId: isLab ? null : b.doctorId, visit: b.visit, providerId: prov.id }, prov, doctors) : null
  const payItem = plan ? plan.items.find(i => i.type === 'payment') : null
  const contact = prov && (
    <span><Phone size={14} aria-hidden="true" /> <bdi>{prov.phone}</bdi>{prov.location ? ` · ${prov.location}` : ''}</span>
  )

  const submit = e => {
    e?.preventDefault?.()
    if (submitting.current) return // repeated clicks
    submitting.current = true
    const res = s.requestBooking({
      kind: isLab ? 'lab' : 'doctor',
      patientId,
      patientName: me.name,
      patientPhone: me.phone,
      providerId: prov.id,
      branch,
      doctorId: isLab ? null : b.doctorId,
      specialty: isLab ? null : doc?.specialty,
      serviceName: isLab ? b.serviceName : null,
      visit: b.visit,
      date: b.date,
      time: b.time,
      notes: b.notes
    })
    setTimeout(() => { submitting.current = false }, 0)
    if (res.ok) { setResult(res.record); return }
    if (res.error === 'duplicate') { setResult({ ...res.existing, duplicate: true }); return }
    if (res.error === 'slot-unavailable' || res.error === 'past-slot') {
      patch({ time: '' })
      setStep('time')
      setErr(L('That time was just taken or has passed. Choose another time.', 'هذا الوقت حُجز للتو أو انقضى. اختر وقتًا آخر.'))
      return
    }
    if (res.error === 'test-unavailable') {
      // The lab stopped offering this test after the page was opened (provider admin, Phase 2B Final).
      patch({ serviceName: '', time: '' })
      setStep('test')
      setErr(L('This lab no longer offers that test for new bookings. Choose another test.', 'لم يعد هذا المعمل يقدم هذا التحليل للحجوزات الجديدة. اختر تحليلًا آخر.'))
      return
    }
    if (res.error === 'patient-conflict') {
      setErr(L(`You already have a booking at this time (${res.existing.id}). Choose another time.`, `لديك حجز آخر في هذا الوقت (${res.existing.id}). اختر وقتًا آخر.`))
      return
    }
    setErr(L('Some details are missing. Check each step and try again.', 'بعض البيانات ناقصة. راجع كل خطوة وحاول مرة أخرى.'))
  }

  /* ---------- Result: request saved, handed to the front desk (P-24) ---------- */
  if (result) {
    const rp = all.find(o => o.id === result.providerId)
    const rd = byId(doctors, result.doctorId)
    const rPlan = rp ? planFor(result, rp, doctors) : null
    return (
      <Page
        title={result.duplicate ? L('You already sent this request', 'أرسلت هذا الطلب من قبل') : L('Booking request saved', 'تم حفظ طلب الحجز')}
        sub={L('In V1 a patient booking is handed to the front desk to confirm.', 'في الإصدار الأول يُحوَّل حجز المريض إلى مكتب الاستقبال للتأكيد.')}
      >
        <div className="card raised" data-testid="booking-result" style={{ display: 'grid', gap: 18, padding: 28, maxWidth: 680, width: '100%', margin: '0 auto' }}>
          <Notice title={L('Not confirmed yet — status: Pending', 'لم يُؤكَّد بعد — الحالة: قيد الانتظار')}>
            {L(
              `Your request is saved in this demo and handed to the front desk of ${rp?.name} to confirm. No message, call or notification is sent from this prototype.`,
              `حُفظ طلبك في هذا العرض التجريبي وحُوِّل إلى مكتب استقبال ${rp?.name} لتأكيده. لا تُرسل أي رسالة أو مكالمة أو إشعار من هذا النموذج.`
            )}
          </Notice>
          <dl className="kv" style={{ margin: 0 }}>
            <div><dt>{L('Request reference', 'مرجع الطلب')}</dt><dd><bdi data-testid="booking-ref">{result.id}</bdi></dd></div>
            <div><dt>{L('Status', 'الحالة')}</dt><dd className="text"><span className="badge pending">{L('Pending', 'قيد الانتظار')}</span></dd></div>
            <div><dt>{L('Provider', 'مقدم الخدمة')}</dt><dd className="text">{rp?.name}{result.branch ? ` · ${result.branch}` : ''}</dd></div>
            <div><dt>{result.kind === 'lab' ? L('Test', 'التحليل') : L('Doctor', 'الطبيب')}</dt><dd className="text">{result.kind === 'lab' ? result.serviceName : `${rd?.name} · ${spLabel(rd?.specialty, ar)}`}</dd></div>
            <div><dt>{L('Visit type', 'نوع الزيارة')}</dt><dd className="text">{result.kind === 'lab' ? L('Lab test', 'تحليل معملي') : result.visit === 'Online' ? L('Online', 'عن بُعد') : L('In-person', 'حضوري')}</dd></div>
            <div><dt>{L('Requested time', 'الموعد المطلوب')}</dt><dd><bdi>{fmtDate(result.date)} · {result.time}</bdi></dd></div>
          </dl>
          <div className="notice" style={{ display: 'grid', gap: 6 }}>
            <span className="n-title">{L('What happens next', 'ماذا بعد؟')}</span>
            <ol style={{ margin: 0, paddingInlineStart: 18, display: 'grid', gap: 4 }}>
              <li>{L('The front desk reviews the request and confirms the time, or contacts you to change it.', 'يراجع مكتب الاستقبال الطلب ويؤكد الموعد أو يتواصل معك لتغييره.')} {L('They check the requested time against the schedule and your contact details.', 'يتحقق من الموعد المطلوب مقابل الجدول ومن بيانات التواصل الخاصة بك.')}</li>
              <li>{L('You can follow it under Appointments → Requests, change the time or withdraw it there.', 'يمكنك متابعته من المواعيد ← الطلبات، وتغيير الوقت أو سحبه من هناك.')}</li>
              <li>{L('Once it is confirmed, the same booking moves to Upcoming, you get an in-app notification, and any preparation your provider asks for opens under “Prepare for your visit”.', 'بعد التأكيد ينتقل الحجز نفسه إلى «القادمة»، ويصلك إشعار داخل التطبيق، ويُتاح أي تحضير يطلبه مقدم الخدمة في «استعد لزيارتك».')}</li>
              <li>{L('Need it sooner? Call the front desk:', 'تحتاجه أسرع؟ اتصل بمكتب الاستقبال:')} <bdi>{rp?.phone || L('not listed', 'غير مدرج')}</bdi></li>
            </ol>
          </div>
          {!result.duplicate && <PolicyPreview plan={rPlan} ar={ar} lab={result.kind === 'lab'} testid="result-policy" />}
          <div className="row">
            <Btn to="/patient/appointments?tab=requests">{L('View my requests', 'عرض طلباتي')}</Btn>
            <Btn o to="/patient">{L('Back to home', 'العودة للرئيسية')}</Btn>
          </div>
        </div>
      </Page>
    )
  }

  /* ---------- Wizard ---------- */
  const providerList = bookable.filter(o => {
    if (filt.type && bookKind(o, s) !== filt.type) return false
    if (filt.gov && o.governorate !== filt.gov) return false
    if (b.specialty && !isLabProvider(o) && !docsOf(o, s).some(d => d.specialty === b.specialty) && filt.type !== 'lab') return false
    if (filt.q) {
      const q = filt.q.trim().toLowerCase()
      const hay = [o.name, o.nameAr, o.district, o.location, ...labTestsOf(o), ...docsOf(o, s).flatMap(d => [d.name, d.nameAr, d.specialty])].filter(Boolean).map(x => x.toLowerCase())
      if (!hay.some(x => x.includes(q))) return false
    }
    return true
  })
  const provDocs = prov && !isLab ? docsOf(prov, s) : []
  const docSpecs = [...new Set(provDocs.map(d => d.specialty))]
  const showSpecFirst = isHospital(prov) && docSpecs.length > 1 // hospital: department-first (journey 3)
  const shownDocs = provDocs.filter(d => !showSpecFirst || !b.specialty || d.specialty === b.specialty)

  return (
    <Page
      title={L('Book a visit', 'احجز موعدًا')}
      sub={L('Choose the care, a time, then review. The front desk confirms your request.', 'اختر الرعاية والموعد ثم راجع. يؤكد مكتب الاستقبال طلبك.')}
    >
      <ScopeNote gap="GAP-01" title={L('Patient booking ends with a front-desk handoff in V1', 'ينتهي حجز المريض بالتحويل إلى مكتب الاستقبال في الإصدار الأول')}>
        {L(
          'This demo saves your request as Pending in local sample data, so it shows in your appointments and on the front-desk board. Nothing is sent to a provider.',
          'يحفظ هذا العرض طلبك بحالة «قيد الانتظار» في البيانات التجريبية المحلية، فيظهر في مواعيدك وعلى لوحة مكتب الاستقبال. لا يُرسل شيء إلى مقدم الخدمة.'
        )}
      </ScopeNote>

      {/* Step bar — completed steps can be reopened to change a choice */}
      <nav aria-label={L('Booking steps', 'خطوات الحجز')}>
        <ol className="row stepper-row" style={{ listStyle: 'none', margin: 0, padding: '0 0 8px', overflowX: 'auto', flexWrap: 'nowrap' }}>
          {steps.map((x, i) => {
            const on = x === step
            const ok = done[x] && !on
            return (
              <li key={x}>
                <button
                  type="button"
                  className={'step' + (on ? ' on' : '')}
                  aria-current={on ? 'step' : undefined}
                  disabled={!on && !canOpen(x)}
                  onClick={() => go(x)}
                  style={{ border: 0, whiteSpace: 'nowrap', cursor: !on && canOpen(x) ? 'pointer' : 'default', ...(ok ? { background: 'var(--mint)', color: 'var(--teal-d)' } : {}) }}
                >
                  {i + 1}. {ar ? STEP_LABELS[x].ar : STEP_LABELS[x].en}{ok ? ' ✓' : ''}
                </button>
              </li>
            )
          })}
        </ol>
      </nav>

      {err && <Notice type="err"><span style={{ display: 'flex', alignItems: 'center', gap: 8 }}><AlertCircle size={18} aria-hidden="true" />{err}</span></Notice>}

      {/* STEP · Provider */}
      {step === 'provider' && (
        <div className="card" style={{ display: 'grid', gap: 16 }} data-testid="step-provider">
          <h2 className="h-sec">{L('Where would you like to go?', 'إلى أين تريد الذهاب؟')}</h2>
          <div className="filters" style={{ display: 'grid', gap: 12, gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 200px), 1fr))' }}>
            <label>
              {L('Search', 'بحث')}
              <input value={filt.q} onChange={e => setFilt({ ...filt, q: e.target.value })} placeholder={L('Name, area, doctor or test', 'الاسم أو المنطقة أو الطبيب أو التحليل')} />
            </label>
            <label>
              {L('Governorate', 'المحافظة')}
              <select value={filt.gov} onChange={e => setFilt({ ...filt, gov: e.target.value })}>
                <option value="">{L('All governorates', 'جميع المحافظات')}</option>
                {GOVERNORATES.map(g => <option key={g.id} value={g.name}>{ar ? g.nameAr : g.name}</option>)}
              </select>
            </label>
            <label>
              {L('Specialty', 'التخصص')}
              <select value={b.specialty} onChange={e => patch({ specialty: e.target.value })}>
                <option value="">{L('Any specialty', 'أي تخصص')}</option>
                {SPECIALTIES.map(sp => <option key={sp.id} value={sp.id}>{ar ? sp.labelAr : sp.label}</option>)}
              </select>
            </label>
          </div>
          <Segmented
            label={L('Type of booking', 'نوع الحجز')}
            value={filt.type}
            onChange={v => setFilt({ ...filt, type: v })}
            options={[
              { id: '', label: L('All', 'الكل') },
              { id: 'doctor', label: L('Doctor visit', 'زيارة طبيب') },
              { id: 'lab', label: L('Lab test', 'تحليل معملي') }
            ]}
            style={{ maxWidth: 420 }}
          />
          {providerList.length ? (
            <div className="grid">
              {providerList.map(o => {
                const k = bookKind(o, s)
                return (
                  <button key={o.id} type="button" className={'opt' + (b.providerId === o.id ? ' sel' : '')} aria-pressed={b.providerId === o.id} onClick={() => chooseProvider(o)} style={{ display: 'grid', gap: 6 }}>
                    <span style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                      <b>{ar && o.nameAr ? o.nameAr : o.name}</b>
                      <span className="badge" style={{ fontSize: 10 }}>{k === 'lab' ? L('Lab tests', 'تحاليل') : L('Doctor visits', 'زيارات أطباء')}</span>
                    </span>
                    <span className="mu" style={{ fontSize: 12 }}>{o.location}</span>
                    <span style={{ fontSize: 12, color: 'var(--teal)' }}>
                      {k === 'lab' ? `${labTestsOf(o).length} ${L('tests', 'تحاليل')}` : `${docsOf(o, s).length} ${L(docsOf(o, s).length === 1 ? 'doctor' : 'doctors', 'أطباء')}`}
                    </span>
                  </button>
                )
              })}
            </div>
          ) : (
            <EmptyState
              compact
              title={L('No bookable providers match', 'لا يوجد مقدمو خدمة مطابقون')}
              text={L('Change the search, governorate or specialty, or browse everything in Find care.', 'غيّر البحث أو المحافظة أو التخصص، أو تصفّح كل شيء في «ابحث عن رعاية».')}
              action={<div className="row" style={{ justifyContent: 'center' }}><Btn o size="s" onClick={() => { setFilt({ q: '', gov: '', type: '' }); patch({ specialty: '' }) }}>{L('Clear filters', 'مسح الفلاتر')}</Btn><Btn o size="s" to="/patient/find-care">{L('Open Find care', 'فتح ابحث عن رعاية')}</Btn></div>}
            />
          )}
          <p className="helper">{L('Only providers with doctors or tests listed for booking appear here. Others take bookings by phone — see Find care.', 'يظهر هنا فقط مقدمو الخدمة الذين لديهم أطباء أو تحاليل مدرجة للحجز. الآخرون يحجزون هاتفيًا — راجع «ابحث عن رعاية».')}</p>
        </div>
      )}

      {/* STEP · Doctor (clinic: doctor-first; hospital: specialty first) */}
      {step === 'doctor' && prov && (
        <div className="card" style={{ display: 'grid', gap: 16 }} data-testid="step-doctor">
          <h2 className="h-sec">{L(`Choose a doctor at ${prov.name}`, `اختر طبيبًا في ${prov.nameAr || prov.name}`)}</h2>
          {showSpecFirst && (
            <Segmented
              label={L('Department / specialty', 'القسم / التخصص')}
              value={docSpecs.includes(b.specialty) ? b.specialty : ''}
              onChange={v => patch({ specialty: v })}
              options={[{ id: '', label: L('All', 'الكل') }, ...docSpecs.map(x => ({ id: x, label: spLabel(x, ar) }))]}
            />
          )}
          {shownDocs.length ? (
            <div className="grid">
              {shownDocs.map(d => {
                const nx = nextFree(s, { kind: 'doctor', doctorId: d.id }, slotOpts(all))
                return (
                  <button key={d.id} type="button" className={'opt' + (b.doctorId === d.id ? ' sel' : '')} aria-pressed={b.doctorId === d.id} onClick={() => chooseDoctor(d)} style={{ display: 'grid', gap: 8 }}>
                    <span style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
                      <span className="av" aria-hidden="true" style={{ width: 44, height: 44, fontSize: 16 }}>{initials(d.name)}</span>
                      <span style={{ display: 'grid' }}>
                        <b>{ar && d.nameAr ? d.nameAr : d.name}</b>
                        <span className="mu" style={{ fontSize: 12 }}>{spLabel(d.specialty, ar)} · {d.branch}</span>
                      </span>
                    </span>
                    <span style={{ fontSize: 12 }}>{L('Fee', 'الرسوم')}: <bdi className="mono tn">EGP {d.fee}</bdi>{prov.visits.includes('Online') ? <> · {L('online', 'عن بُعد')} <bdi className="mono tn">EGP {d.onlineFee}</bdi></> : null}</span>
                    <span style={{ fontSize: 12, color: 'var(--teal)' }}>
                      {L('Next free', 'أقرب موعد')}: {nx ? <bdi>{fmtDate(nx.date)} {nx.time}</bdi> : L('none in 14 days — call the facility', 'لا يوجد خلال 14 يومًا — اتصل بالمنشأة')}
                    </span>
                  </button>
                )
              })}
            </div>
          ) : (
            <Notice type="warn">{L('No doctors are listed for this specialty here. Choose another specialty or provider.', 'لا يوجد أطباء مدرجون لهذا التخصص هنا. اختر تخصصًا أو مقدم خدمة آخر.')}</Notice>
          )}
          <div className="row"><Btn o onClick={prev}><ArrowLeft size={16} className="dir-icon" aria-hidden="true" />{L('Change provider', 'تغيير مقدم الخدمة')}</Btn></div>
        </div>
      )}

      {/* STEP · Test (lab: one test, no doctor) */}
      {step === 'test' && prov && (
        <div className="card" style={{ display: 'grid', gap: 16 }} data-testid="step-test">
          <h2 className="h-sec">{L(`Choose one test at ${prov.name}`, `اختر تحليلًا واحدًا في ${prov.nameAr || prov.name}`)}</h2>
          <p className="helper"><Info size={14} aria-hidden="true" /> {L('One test per booking. No doctor is needed for a lab test. Price and preparation are confirmed by the lab.', 'تحليل واحد لكل حجز. لا يلزم اختيار طبيب للتحليل. يؤكد المعمل السعر وتعليمات التحضير.')}</p>
          <div className="grid">
            {labTestsOf(prov).map(t => (
              <button key={t} type="button" className={'opt' + (b.serviceName === t ? ' sel' : '')} aria-pressed={b.serviceName === t} onClick={() => chooseTest(t)}>
                <b><FlaskConical size={16} aria-hidden="true" /> {t}</b>
              </button>
            ))}
          </div>
          <div className="row"><Btn o onClick={prev}><ArrowLeft size={16} className="dir-icon" aria-hidden="true" />{L('Change provider', 'تغيير مقدم الخدمة')}</Btn></div>
        </div>
      )}

      {/* STEP · Visit type */}
      {step === 'visit' && doc && (
        <div className="card" style={{ display: 'grid', gap: 18 }} data-testid="step-visit">
          <h2 className="h-sec">{L(`How would you like to see ${doc.name}?`, `كيف تريد مقابلة ${doc.nameAr || doc.name}؟`)}</h2>
          <div className="grid" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 240px), 1fr))' }}>
            {visits.map(v => (
              <button key={v} type="button" className={'opt' + (b.visit === v ? ' sel' : '')} aria-pressed={b.visit === v} onClick={() => patch({ visit: v })} style={{ padding: 20, display: 'grid', gap: 8 }}>
                {v === 'Online' ? <Video size={26} color="var(--teal)" aria-hidden="true" /> : <Hospital size={26} color="var(--teal)" aria-hidden="true" />}
                <b style={{ fontSize: 17 }}>{v === 'Online' ? L('Online', 'عن بُعد') : L('In-person', 'حضوري')}</b>
                <span className="mu" style={{ fontSize: 13 }}>
                  {v === 'Online'
                    ? L('Video visit preview — no audio or video is transmitted in this demo.', 'معاينة زيارة فيديو — لا يُنقل صوت أو فيديو في هذا العرض.')
                    : L(`At ${doc.branch}.`, `في ${doc.branch}.`)}
                </span>
                <span style={{ fontSize: 14, fontWeight: 700 }}>{L('Fee', 'الرسوم')}: <bdi className="mono tn">EGP {v === 'Online' ? doc.onlineFee : doc.fee}</bdi></span>
              </button>
            ))}
          </div>
          <div className="row">
            <Btn o onClick={prev}><ArrowLeft size={16} className="dir-icon" aria-hidden="true" />{L('Back', 'رجوع')}</Btn>
            <Btn onClick={() => { patch({ visitOk: true }); go('time') }}>{L('Continue to next step', 'المتابعة إلى الخطوة التالية')}<ChevronRight size={16} className="dir-icon" aria-hidden="true" /></Btn>
          </div>
        </div>
      )}

      {/* STEP · Date & time (P-20 / P-20-lab) */}
      {step === 'time' && prov && (isLab ? b.serviceName : doc) && (
        <TimePicker
          ar={ar}
          today={TODAY}
          getSlots={getSlots}
          targetKey={isLab ? `lab:${prov.id}:${branch}` : `doc:${b.doctorId}`}
          subtitle={isLab ? `${b.serviceName} · ${prov.name}` : `${doc.name} · ${spLabel(doc.specialty, ar)} · ${visitLabel(b.visit, ar)}`}
          branch={isLab ? null : branch}
          branchControl={isLab ? (
            <label className="tp-branch" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <MapPin size={18} aria-hidden="true" />
              <span className="sr-only">{L('Branch', 'الفرع')}</span>
              <select value={branch} onChange={e => patch({ branch: e.target.value, time: '' })} aria-label={L('Branch', 'الفرع')} style={{ minHeight: 40 }}>
                {activeBranches(prov).map(x => <option key={x.id} value={x.name}>{x.name}</option>)}
              </select>
            </label>
          ) : null}
          date={b.date}
          time={b.time}
          onDate={d => patch({ date: d || '', time: '' })}
          onTime={t => patch({ time: t })}
          onBack={prev}
          onContinue={() => b.time && go('review')}
          emptyAction={<div className="row" style={{ justifyContent: 'center' }}><Btn o size="s" onClick={prev}>{isLab ? L('Choose another test', 'اختر تحليلًا آخر') : L('Choose another doctor', 'اختر طبيبًا آخر')}</Btn>{contact}</div>}
        />
      )}

      {/* STEP · Review (P-21) */}
      {step === 'review' && prov && (
        <form className="card" style={{ display: 'grid', gap: 18 }} onSubmit={submit} data-testid="step-review">
          <h2 className="h-sec">{L('Review your request', 'راجع طلبك')}</h2>
          <dl className="kv" style={{ margin: 0 }} data-testid="review-ledger">
            {[
              ['provider', L('Provider', 'مقدم الخدمة'), `${prov.name}`],
              isLab ? ['test', L('Test', 'التحليل'), b.serviceName] : ['doctor', L('Doctor', 'الطبيب'), doc ? `${doc.name} · ${spLabel(doc.specialty, ar)}` : '—'],
              ...(!isLab ? [[visits.length > 1 ? 'visit' : null, L('Visit type', 'نوع الزيارة'), b.visit === 'Online' ? L('Online (link available after the front desk confirms)', 'عن بُعد (الرابط بعد تأكيد مكتب الاستقبال)') : L('In-person', 'حضوري')]] : []),
              [isLab ? 'time' : null, L('Branch', 'الفرع'), `${branch}${prov.location ? ' · ' + prov.location : ''}`],
              ['time', L('Date & time', 'التاريخ والوقت'), b.date && b.time ? `${fmtDate(b.date)} · ${b.time} (${fmt12(b.time)})` : '—'],
              // Lab tests have no listed price: the row keeps its Phase 2B.1 wording; the policy preview below explains it.
              [null, L('Fee', 'الرسوم'), fee != null ? `${L(`EGP ${fee}`, `${fee} جنيه`)} · ${policyCopy(payItem, ar, { lab: isLab }).title}` : isLab ? L('Confirmed by the lab', 'يؤكدها المعمل') : policyCopy(payItem, ar, { lab: isLab }).title],
              [null, L('Patient', 'المريض'), `${me.name || '—'}${me.phone ? ' · ' + me.phone : ''}`]
            ].map(([to, k, v]) => (
              <div key={k}>
                <dt>{k}</dt>
                <dd className="text" style={{ display: 'flex', gap: 10, alignItems: 'center', justifyContent: 'flex-end', flexWrap: 'wrap' }}>
                  <span>{v}</span>
                  {to && <button type="button" className="btn ghost s" onClick={() => go(to)} aria-label={`${L('Change', 'تغيير')} ${k}`}><Pencil size={14} aria-hidden="true" />{L('Change', 'تغيير')}</button>}
                </dd>
              </div>
            ))}
          </dl>
          <p className="helper">{L('Your name and phone come from your account. To change them, contact the front desk.', 'الاسم ورقم الهاتف من حسابك. لتغييرهما تواصل مع مكتب الاستقبال.')}</p>
          <label>
            {L('Reason for visit or notes (optional)', 'سبب الزيارة أو ملاحظات (اختياري)')}
            <textarea rows={3} maxLength={NOTES_MAX} value={b.notes} onChange={e => patch({ notes: e.target.value })} />
            <span className="helper">{b.notes.length}/{NOTES_MAX} · {L('Shared with the provider with your request. For an emergency, call your local emergency number — don’t book.', 'تُرسل مع طلبك إلى مقدم الخدمة. في الطوارئ اتصل برقم الطوارئ المحلي — لا تحجز.')}</span>
          </label>
          <PolicyPreview plan={plan} ar={ar} lab={isLab} testid="review-policy" />
          <div className="notice" style={{ display: 'grid', gap: 4 }}>
            <span className="n-title">{L('What happens next', 'ماذا بعد؟')}</span>
            <span>{L('Your request is saved as Pending and handed to the front desk, who confirm the time. Nothing is confirmed from the app.', 'يُحفظ طلبك بحالة «قيد الانتظار» ويُحوَّل إلى مكتب الاستقبال الذي يؤكد الموعد. لا يتم التأكيد من التطبيق.')}</span>
            {contact}
          </div>
          <div className="row">
            <Btn type="button" o onClick={prev}><ArrowLeft size={16} className="dir-icon" aria-hidden="true" />{L('Back', 'رجوع')}</Btn>
            <Btn type="submit" data-testid="booking-submit" disabled={!(b.date && b.time)}>{L('Send booking request', 'إرسال طلب الحجز')}</Btn>
          </div>
        </form>
      )}

      {step === 'pick' && (
        <Notice>{L('Choose a provider first.', 'اختر مقدم الخدمة أولًا.')} <button type="button" className="btn o s" onClick={() => go('provider')}>{L('Choose provider', 'اختر مقدم الخدمة')}</button></Notice>
      )}
    </Page>
  )
}
