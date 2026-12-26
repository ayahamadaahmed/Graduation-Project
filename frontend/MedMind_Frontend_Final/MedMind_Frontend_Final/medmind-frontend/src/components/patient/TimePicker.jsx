import { useEffect, useState } from 'react'
import { ChevronLeft, ChevronRight, MapPin, Sun, Sunrise, Moon } from 'lucide-react'
import { saturdayWeeks, inRange, groupSlots } from '../../services/bookingService'
import { dayPartOf, dayPartLabel, dayPartMood } from '../../utils/dayPart'
import DaySky from '../common/DaySky'

/* P-20 / P-20-lab · Choose a time — dark header (back, context line, branch, month, Saturday-first
   day strip over the 14-day bookable range), slots grouped Morning / Afternoon / Evening in 24 h mono
   with ranges derived from the actual slots, taken slots struck through, past slots hidden, and a
   sticky "Selected · Continue" bar. The visual identity is unchanged (Phase 2B.1 is functional only).
   Slots come from `getSlots(date) → { all, free }` (services/bookingService), so a real availability
   API can replace the source without touching this component.
   Phase 3B (concept 07, approved): the header light follows the part of day of the SELECTED time —
   warm sunrise for morning, bright daylight for afternoon, moonlit navy for evening — with a sun or moon
   on a sky arc at the visit time. Before a time is chosen it follows the first free slot of the chosen day
   (never the device clock). Only atmosphere changes: slot times, the unavailable state, the Continue bar
   and focus rings are never tinted, and every validation rule above is unchanged. */
const ICONS = { m: Sunrise, a: Sun, e: Moon }
const PART_OF_GROUP = { m: 'morning', a: 'afternoon', e: 'evening' }
const PART_ICON = { morning: Sunrise, afternoon: Sun, evening: Moon }
// Western numerals in both languages (doc 23).
const loc = ar => (ar ? 'ar-EG-u-nu-latn' : 'en-GB')

const dayParts = (iso, ar) => {
  const d = new Date(iso + 'T12:00:00')
  return {
    dow: d.toLocaleDateString(loc(ar), { weekday: 'short' }),
    num: d.getDate(),
    mon: d.toLocaleDateString(loc(ar), { month: 'short' }),
    month: d.toLocaleDateString(loc(ar), { month: 'long', year: 'numeric' })
  }
}

export default function TimePicker({
  ar, title, subtitle, branch, branchControl, today, getSlots, targetKey,
  date, time, onDate, onTime, onBack, onContinue, continueLabel, emptyAction
}) {
  const weeks = saturdayWeeks(today)
  const freeCount = d => (inRange(d, today) ? getSlots(d).free.length : 0)
  const firstFree = weeks.flat().find(d => freeCount(d) > 0) || null
  const [notice, setNotice] = useState('')

  // Land on the first day with a free slot when the chosen day has none (also when the doctor,
  // test or branch changes).
  useEffect(() => {
    if (date && freeCount(date) > 0) return
    if (firstFree !== date) onDate(firstFree)
  }, [targetKey]) // eslint-disable-line react-hooks/exhaustive-deps

  const { all, free } = date ? getSlots(date) : { all: [], free: [] }

  // A picked time that is no longer free (taken meanwhile, now in the past, or not offered on the new
  // date) is cleared, with a message, so an invalid time can never reach the review step.
  useEffect(() => {
    if (time && !free.includes(time)) {
      onTime('')
      setNotice(ar ? 'لم يعد الوقت الذي اخترته متاحًا. اختر وقتًا آخر.' : 'The time you picked is no longer available. Choose another time.')
    }
  }, [time, date, free.join('|')]) // eslint-disable-line react-hooks/exhaustive-deps

  const weekOf = d => Math.max(0, weeks.findIndex(w => w.includes(d)))
  const [wk, setWk] = useState(weekOf(date || firstFree || today))
  useEffect(() => { if (date) setWk(weekOf(date)) }, [date]) // eslint-disable-line react-hooks/exhaustive-deps
  const shown = weeks[wk] || weeks[0]
  const head = dayParts(shown.find(d => inRange(d, today)) || shown[0], ar)
  const sel = date ? dayParts(date, ar) : null
  const groups = groupSlots(all)
  // Scene: the selected time, else the first free slot of the chosen day, else none (brand forest).
  const part = dayPartOf(time) || dayPartOf(free[0]) || null
  const PartIcon = part ? PART_ICON[part] : null

  return (
    <div className="tp" data-daypart={part || 'none'} data-testid="time-picker">
      <div className="tp-head" data-daypart={part || 'none'}>
        <div className="dp-layers head" aria-hidden="true">
          {['none', 'morning', 'afternoon', 'evening'].map(l => <i key={l} data-l={l} className={(part || 'none') === l ? 'on' : ''} />)}
        </div>
        <div className="tp-top">
          <button type="button" className="tp-back" onClick={onBack} aria-label={ar ? 'رجوع' : 'Back'}>
            <ChevronLeft size={20} className="dir-icon" aria-hidden="true" />
          </button>
          <div className="tp-title">
            <h2>{title || (ar ? 'اختر موعدًا' : 'Choose a time')}</h2>
            {subtitle && <p>{subtitle}</p>}
          </div>
        </div>
        <div className="tp-scene">
          <span className="tp-mood" data-testid="tp-mood">
            {PartIcon && <PartIcon size={15} aria-hidden="true" />}
            <span>{dayPartMood(part, ar)}{time ? <> · <bdi className="mono">{time}</bdi></> : null}</span>
          </span>
          <DaySky part={part} time={time || free[0]} className="sm" />
        </div>
        {branchControl || (branch && (
          <div className="tp-branch"><MapPin size={18} aria-hidden="true" /><span>{branch}</span></div>
        ))}
        <div className="tp-month">
          <b>{head.month}</b>
          <span>{ar ? 'توقيت القاهرة' : 'Cairo time'}</span>
          <button type="button" className="tp-pg" disabled={wk === 0} onClick={() => setWk(wk - 1)} aria-label={ar ? 'الأسبوع السابق' : 'Previous week'}>
            <ChevronLeft size={18} className="dir-icon" aria-hidden="true" />
          </button>
          <button type="button" className="tp-pg" disabled={wk >= weeks.length - 1} onClick={() => setWk(wk + 1)} aria-label={ar ? 'الأسبوع التالي' : 'Next week'}>
            <ChevronRight size={18} className="dir-icon" aria-hidden="true" />
          </button>
        </div>
        <div className="tp-days" role="group" aria-label={ar ? 'الأيام (السبت أولًا)' : 'Days (week starts Saturday)'}>
          {shown.map(d => {
            const p = dayParts(d, ar)
            const ok = inRange(d, today)
            const n = freeCount(d)
            const why = !ok ? (d < today ? (ar ? 'يوم مضى' : 'past') : (ar ? 'خارج نطاق الحجز' : 'outside the booking range')) : n ? `${n} ${ar ? 'مواعيد متاحة' : 'free slots'}` : (ar ? 'لا مواعيد' : 'no free slots')
            return (
              <button
                key={d}
                type="button"
                aria-pressed={date === d}
                disabled={!ok || n === 0}
                onClick={() => { setNotice(''); onDate(d) }}
                aria-label={`${p.dow} ${p.num} ${p.mon} · ${why}`}
              >
                <span className="tp-dow">{p.dow}</span>
                <span className="tp-num mono tn">{p.num}</span>
                <span className={'tp-dot' + (n ? ' on' : '')} aria-hidden="true" />
              </button>
            )
          })}
        </div>
      </div>

      <div className="tp-body">
        <div className="dp-layers page" aria-hidden="true">
          {['none', 'morning', 'afternoon', 'evening'].map(l => <i key={l} data-l={l} className={(part || 'none') === l ? 'on' : ''} />)}
        </div>
        {notice && <p className="field-err" role="alert">{notice}</p>}
        {!firstFree ? (
          <div className="empty" data-testid="tp-no-availability" style={{ padding: '8px 0' }}>
            <p><b>{ar ? 'لا توجد مواعيد متاحة خلال 14 يومًا' : 'No free times in the next 14 days'}</b></p>
            <p className="mu">{ar ? 'جرّب طبيبًا أو فرعًا آخر، أو تواصل مع مكتب الاستقبال.' : 'Try another doctor or branch, or contact the front desk.'}</p>
            {emptyAction}
          </div>
        ) : !all.length ? (
          <p className="mu">{ar ? 'لا توجد مواعيد في هذا اليوم. اختر يومًا آخر.' : 'No slots on this day. Choose another day.'}</p>
        ) : null}
        {groups.map(g => {
          const Icon = ICONS[g.id]
          return (
            <section key={g.id} className={'tp-group' + (PART_OF_GROUP[g.id] === part ? ' cur' : '')} aria-label={ar ? g.ar : g.en}>
              <div className="tp-gh">
                <span className="tp-ic" aria-hidden="true"><Icon size={17} /></span>
                <b>{ar ? g.ar : g.en}</b>
                <span className="tp-rule" aria-hidden="true" />
                <bdi className="mono tn">{g.range}</bdi>
              </div>
              <div className="tp-slots" dir="ltr">
                {g.slots.map(t => {
                  const booked = !free.includes(t)
                  return (
                    <button
                      key={t}
                      type="button"
                      className="mono tn"
                      disabled={booked}
                      aria-pressed={time === t}
                      aria-label={booked ? `${t} · ${ar ? 'محجوز' : 'booked'}` : t}
                      onClick={() => { setNotice(''); onTime(t) }}
                    >
                      {t}
                    </button>
                  )
                })}
              </div>
            </section>
          )
        })}
      </div>

      <div className="tp-bar">
        <div>
          <span className="mu">{ar ? 'المختار' : 'Selected'}</span>
          <b>{sel && time ? <>{sel.dow} {sel.num} {sel.mon} · <bdi className="mono tn">{time}</bdi></> : ar ? 'لم يتم اختيار وقت' : 'No time chosen'}</b>
        </div>
        {time && part && <span className="dp-chip" data-testid="tp-daypart">{PartIcon && <PartIcon size={13} aria-hidden="true" />}{dayPartLabel(part, ar)}</span>}
        <button type="button" className="btn" disabled={!time} onClick={onContinue}>{continueLabel || (ar ? 'متابعة' : 'Continue')}</button>
      </div>
    </div>
  )
}
