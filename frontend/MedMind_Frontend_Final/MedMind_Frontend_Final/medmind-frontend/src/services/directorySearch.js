// Public sample-directory search (homepage, guests) — Phase 4.
// Pure function over the sample directory and the demo state, so it can be unit-tested and later replaced
// by a directory search API without touching the page.
import { providers, doctors, catLabel, SPECIALTIES, FACILITY_TYPES, GOVERNORATES } from '../data/mockProviders.js'
import { EXTRA_SPEC_AR } from '../utils/labels.js'
import { mergeOrgs } from '../utils/orgs.js'

// Phase 4 search. Matching is accent- and letter-form-insensitive in Arabic (hamza forms, alef maqsura,
// taa marbuta, diacritics, tatweel) and case-insensitive in English. Every word typed must be found in the
// provider's searchable text; the definite article "ال" is ignored at the start of an Arabic word.
export const norm = v => String(v || '').toLowerCase()
  .replace(/[\u064B-\u0652\u0670\u0640]/g, '')
  .replace(/[أإآٱ]/g, 'ا').replace(/ى/g, 'ي').replace(/ة/g, 'ه').replace(/ؤ/g, 'و').replace(/ئ/g, 'ي')
  .replace(/\s+/g, ' ').trim()
export const words = v => norm(v).split(' ').filter(Boolean).map(w => (w.length > 3 ? w.replace(/^ال/, '') : w))
export const govAr = g => GOVERNORATES.find(x => x.name === g)?.nameAr || ''
export const specAr = sp => SPECIALTIES.find(x => x.id === sp)?.labelAr || EXTRA_SPEC_AR[sp] || ''

/** Public sample-directory search for guests. Returns every active match (the page shows them in pages)
 *  and, for each, the specialties, services or doctors that matched, so the card can say why it is listed.
 *  Inactive doctors and suspended providers (demo admin edits) are excluded. */
export function searchDirectory(q, where, ar, s) {
  const qw = words(q), ww = words(where)
  if (!qw.length && !ww.length) return []
  const orgs = s ? mergeOrgs(providers, s) : providers
  const activeDoc = d => !(s?.doctorEdits?.[d.id]?.status === 'Inactive')
  return orgs.filter(p => p.status === 'Active').map(p => {
    const fields = [
      { kind: 'name', text: [p.name, p.nameAr] },
      { kind: 'type', text: [catLabel(p.category), FACILITY_TYPES.find(f => f.id === p.category)?.labelAr] },
      ...(p.specialties || []).map(sp => ({ kind: 'specialty', label: ar ? specAr(sp) || sp : sp, text: [sp, specAr(sp)] })),
      ...(p.services || []).map(sv => ({ kind: 'service', label: sv, text: [sv] })),
      ...doctors.filter(d => d.providerId === p.id && activeDoc(d)).map(d => ({ kind: 'doctor', label: ar ? d.nameAr || d.name : d.name, text: [d.name, d.nameAr, d.specialty, specAr(d.specialty)] }))
    ].map(f => ({ ...f, hay: norm(f.text.filter(Boolean).join(' ')) }))
    const place = norm([p.governorate, govAr(p.governorate), p.district, p.location].filter(Boolean).join(' '))
    const hits = new Set()
    const okQ = qw.every(w => {
      let found = place.includes(w)
      fields.forEach((f, i) => { if (f.hay.includes(w)) { found = true; hits.add(i) } })
      return found
    })
    const okW = ww.every(w => place.includes(w))
    if (!okQ || !okW) return null
    const matched = [...hits].map(i => fields[i]).filter(f => f.label).map(f => ({ kind: f.kind, label: f.label }))
    return { ...p, label: ar ? p.nameAr || p.name : p.name, matched: matched.slice(0, 3) }
  }).filter(Boolean)
}

