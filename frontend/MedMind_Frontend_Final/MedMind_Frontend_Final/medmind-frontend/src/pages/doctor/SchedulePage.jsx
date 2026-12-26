import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { useDemo } from '../../context/DemoContext'
import { patients as seedPatients } from '../../data/mockPatients'
import { byId } from '../../data/mockProviders'
import { Page, Btn, Table, Notice, Tabs, Badge, Confirm, ScopeNote } from '../../components/common/ui'
import { statusText } from '../../components/patient/ApptCards'
import { offered, addDays, conflicts, dow, TODAY } from '../../utils/slots'
import { shiftISO } from '../../utils/dates'
import { fmtDate, fmt12 } from '../../utils/format'
import { tone } from '../../utils/status'
import useCurrentUser from '../../hooks/useCurrentUser'

/* D-13 / D-14 · Schedule (web adaptation, Phase 2B.2 readability pass). The availability rules drive the
   patient's bookable slots. A change that would leave a pending request or a confirmed / checked-in visit
   without a slot is refused (DemoContext.tryChange) — existing appointments are never silently dropped.
   Working-hours editing has no backend contract yet (GAP-09); there is no external calendar sync. */
const D = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
const D_AR = ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة', 'السبت']
const blank = { kind: 'work', days: [0, 1, 2, 3, 4], start: '09:00', end: '12:00', duration: 30 }
const SPAN = { Day: 1, Week: 7, Month: 30 }
const SLOT_TONE = { Available: 'success', Blocked: 'neutral' }

export default function Schedule() {
  const s = useDemo()
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const { staffId } = useCurrentUser()
  const [view, setView] = useState('Week')
  const [day, setDay] = useState(TODAY)
  const [f, setF] = useState(blank)
  const [edit, setEdit] = useState(null)
  const [msg, setMsg] = useState(null)
  const [conf, setConf] = useState(null)
  const [bl, setBl] = useState({ date: '', reason: '' })

  const allPatients = s.patients || seedPatients
  // Walk-ins registered without a MedMind profile have no patient record: fall back to the booked name.
  const pName = a => byId(allPatients, a.patientId)?.name || a.patientName || a.patientId
  const dayName = d => (ar ? D_AR : D)[dow(d)]
  const rules = s.availability.filter(r => r.doctorId === staffId)
  const blocked = s.blocked.filter(b => b.doctorId === staffId)
  const mine = s.appointments.filter(a => a.doctorId === staffId && a.status !== 'Cancelled')
  const bad = conflicts(s).filter(id => s.appointments.find(a => a.id === id)?.doctorId === staffId)
  const range = addDays(day, SPAN[view])

  const res = r => setMsg(r.ok ? { ok: true, t: L('Schedule updated (demo). Patients see the new free times when booking.', 'تم تحديث الجدول (تجريبي). يرى المرضى الأوقات المتاحة الجديدة عند الحجز.') } : { ok: false, t: r.error })
  const submit = e => {
    e.preventDefault()
    if (!f.days.length) return setMsg({ ok: false, t: L('Choose at least one day.', 'اختر يومًا واحدًا على الأقل.') })
    if (f.start >= f.end) return setMsg({ ok: false, t: L('The end time must be after the start time.', 'يجب أن يكون وقت الانتهاء بعد وقت البدء.') })
    const r = edit ? s.updateRule(edit, { ...f, duration: +f.duration }) : s.addRule({ ...f, doctorId: staffId, duration: +f.duration })
    res(r)
    if (r.ok) { setF(blank); setEdit(null) }
  }
  const toggleDay = d => setF({ ...f, days: f.days.includes(d) ? f.days.filter(x => x !== d) : [...f.days, d] })
  const move = n => setDay(shiftISO(day, n * SPAN[view]))

  const info = d => {
    const o = offered(s, staffId, d)
    const appts = mine.filter(a => a.date === d)
    const n = sts => appts.filter(a => sts.includes(a.status)).length
    return {
      id: d, o, appts, blocked: blocked.some(x => x.date === d),
      free: o.filter(t => !appts.some(a => a.time === t)).length,
      pending: n(['Pending']), confirmed: n(['Confirmed', 'Checked In']), done: n(['Completed', 'No Show'])
    }
  }

  const dayRows = () => {
    const i = info(day)
    const times = [...new Set([...i.o, ...i.appts.map(a => a.time)])].sort()
    return times.map(t => {
      const ap = i.appts.find(a => a.time === t)
      return { id: t, t, ap, off: i.o.includes(t) }
    })
  }
  const slotLabel = r => (r.ap ? (ar ? statusText(r.ap.status, true) : r.ap.status === 'Pending' ? 'Pending request' : r.ap.status) : L('Available', 'متاح'))
  const chartLink = a => (a.unregistered || a.status === 'Pending' ? null : `/doctor/patients/${a.patientId}?appt=${a.id}`)
  const dayI = info(day)

  return (
    <Page
      title={L('Schedule', 'الجدول')}
      sub={L('Your availability drives what patients can book. Booked visits and pending requests are never overwritten.', 'توفرك يحدد ما يمكن للمرضى حجزه. لا تُستبدل الزيارات المحجوزة ولا الطلبات المعلقة أبدًا.')}
      actions={<Link className="btn o" to="/doctor">{L('Today', 'اليوم')}</Link>}
    >
      <ScopeNote gap="GAP-09">
        {L('Editing working hours from the doctor app needs the schedule contract (D-13, D-14). Rules here change local demo availability only; nothing syncs to an external calendar.',
          'تعديل ساعات العمل من تطبيق الطبيب يتطلب واجهة الجدول (D-13، D-14). القواعد هنا تغيّر التوفر التجريبي المحلي فقط؛ ولا تتم مزامنة أي تقويم خارجي.')}
      </ScopeNote>
      {bad.length > 0 && <Notice type="err">{L('Booked appointments outside your availability', 'مواعيد محجوزة خارج توفرك')}: <bdi className="mono">{bad.join(', ')}</bdi></Notice>}
      {msg && <Notice type={msg.ok ? 'success' : 'err'}>{msg.t}</Notice>}

      <div className="row" style={{ alignItems: 'flex-end', gap: 10, flexWrap: 'wrap' }}>
        <Tabs tabs={[['Day', 'يوم'], ['Week', 'أسبوع'], ['Month', 'شهر']].map(([id, a]) => ({ id, label: ar ? a : id }))} value={view} onChange={setView} label={L('Schedule view', 'طريقة العرض')} />
        <div className="row" style={{ gap: 6, alignItems: 'flex-end' }} role="group" aria-label={L('Date navigation', 'التنقل بين التواريخ')}>
          <Btn o size="s" onClick={() => move(-1)} aria-label={L(`Previous ${view.toLowerCase()}`, 'السابق')}><ChevronLeft size={18} className="dir-icon" aria-hidden="true" /></Btn>
          <label style={{ maxWidth: 200 }}>
            {L('Start date', 'تاريخ البدء')}
            <input type="date" value={day} onChange={e => e.target.value && setDay(e.target.value)} />
          </label>
          <Btn o size="s" onClick={() => move(1)} aria-label={L(`Next ${view.toLowerCase()}`, 'التالي')}><ChevronRight size={18} className="dir-icon" aria-hidden="true" /></Btn>
          {day !== TODAY && <Btn o size="s" onClick={() => setDay(TODAY)}>{L('Today', 'اليوم')}</Btn>}
        </div>
      </div>

      {view === 'Day' ? (
        <>
          <p className="mu" data-testid="sched-day-head"><b>{dayName(day)} <bdi className="tn">{fmtDate(day)}</bdi></b> · {dayI.blocked ? L('Blocked', 'محجوب') : `${dayI.free} ${L('free', 'متاح')} · ${dayI.confirmed} ${L('booked', 'محجوز')} · ${dayI.pending} ${L('pending', 'معلق')}`}</p>
          <Table
            caption={L('Slots on this day', 'الأوقات في هذا اليوم')}
            rows={dayRows()}
            empty={dayI.blocked ? L('This date is blocked', 'هذا التاريخ محجوب') : L('No availability on this date', 'لا يوجد توفر في هذا التاريخ')}
            cols={[
              { h: L('Time', 'الوقت'), render: r => <bdi className="tn">{fmt12(r.t)}</bdi> },
              { h: L('Status', 'الحالة'), render: r => <Badge tone={r.ap ? tone(r.ap.status) : SLOT_TONE.Available}>{slotLabel(r)}</Badge> },
              { h: L('Patient', 'المريض'), render: r => (r.ap ? (chartLink(r.ap) ? <Link className="pl" to={chartLink(r.ap)}>{pName(r.ap)}</Link> : <span>{pName(r.ap)}{r.ap.status === 'Pending' ? <span className="helper"> · {L('not confirmed yet', 'لم يُؤكد بعد')}</span> : null}</span>) : '—') },
              { h: L('Visit', 'الزيارة'), render: r => (r.ap ? `${r.ap.visit}${r.ap.walkIn ? ' · ' + L('Walk-in', 'بدون موعد') : ''}` : '') },
              { h: L('Note', 'ملاحظة'), render: r => (r.ap && !r.off ? L('Outside current availability (conflict)', 'خارج التوفر الحالي (تعارض)') : '') }
            ]}
          />
        </>
      ) : (
        <Table
          caption={L('Availability by day', 'التوفر حسب اليوم')}
          rows={range.map(info)}
          onRowClick={r => { setDay(r.id); setView('Day') }}
          cols={[
            { h: L('Date', 'التاريخ'), render: r => <span>{dayName(r.id)} <bdi className="tn">{fmtDate(r.id)}</bdi>{r.id === TODAY ? <span className="tag" style={{ marginInlineStart: 6 }}>{L('Today', 'اليوم')}</span> : null}</span> },
            { h: L('Free slots', 'أوقات متاحة'), render: r => <bdi className="tn">{r.free}</bdi> },
            { h: L('Booked', 'محجوز'), render: r => <bdi className="tn">{r.confirmed}</bdi> },
            { h: L('Pending requests', 'طلبات معلقة'), render: r => <bdi className="tn">{r.pending}</bdi> },
            { h: L('Status', 'الحالة'), render: r => (r.blocked ? <Badge tone={SLOT_TONE.Blocked}>{L('Blocked', 'محجوب')}</Badge> : r.o.length ? <Badge tone="success">{L('Open', 'مفتوح')}</Badge> : <span className="mu">{L('No availability', 'لا يوجد توفر')}</span>) },
            { h: '', render: r => <Btn o size="s" onClick={e => { e.stopPropagation(); setDay(r.id); setView('Day') }}>{L('Open day', 'فتح اليوم')}</Btn> }
          ]}
        />
      )}

      <h2>{L('Availability rules', 'قواعد التوفر')}</h2>
      <Table
        rows={rules}
        empty={L('No rules yet', 'لا توجد قواعد بعد')}
        cols={[
          { h: L('Type', 'النوع'), render: r => (r.kind === 'work' ? L('Working hours', 'ساعات العمل') : L('Break', 'استراحة')) },
          { h: L('Days', 'الأيام'), render: r => r.days.map(d => (ar ? D_AR : D)[d]).join(ar ? '، ' : ', ') },
          { h: L('Time', 'الوقت'), render: r => <bdi className="tn">{r.start} - {r.end}</bdi> },
          { h: L('Slot', 'المدة'), render: r => (r.kind === 'work' ? `${r.duration} ${L('min', 'دقيقة')}` : '-') },
          { h: L('Status', 'الحالة'), render: r => <Badge tone={r.enabled ? 'success' : 'neutral'}>{r.enabled ? L('Enabled', 'مفعّل') : L('Disabled', 'معطّل')}</Badge> },
          {
            h: L('Actions', 'الإجراءات'),
            render: r => (
              <div className="row">
                <Btn o size="s" onClick={() => { setEdit(r.id); setF({ kind: r.kind, days: r.days, start: r.start, end: r.end, duration: r.duration }) }}>{L('Edit', 'تعديل')}</Btn>
                <Btn o size="s" onClick={() => res(s.updateRule(r.id, { enabled: !r.enabled }))}>{r.enabled ? L('Disable', 'تعطيل') : L('Enable', 'تفعيل')}</Btn>
                <Btn o size="s" onClick={() => setConf(r.id)}>{L('Remove', 'حذف')}</Btn>
              </div>
            )
          }
        ]}
      />

      <h2>{edit ? L('Edit rule', 'تعديل القاعدة') : L('Add availability or break', 'إضافة توفر أو استراحة')}</h2>
      <form className="card grid" onSubmit={submit} noValidate>
        <label>
          {L('Type', 'النوع')}
          <select value={f.kind} onChange={e => setF({ ...f, kind: e.target.value })}>
            <option value="work">{L('Working hours', 'ساعات العمل')}</option>
            <option value="break">{L('Break / unavailable', 'استراحة / غير متاح')}</option>
          </select>
        </label>
        <label>{L('Start', 'البدء')}<input type="time" value={f.start} onChange={e => setF({ ...f, start: e.target.value })} /></label>
        <label>{L('End', 'الانتهاء')}<input type="time" value={f.end} onChange={e => setF({ ...f, end: e.target.value })} /></label>
        {f.kind === 'work' && <label>{L('Appointment duration (min)', 'مدة الموعد (دقيقة)')}<input type="number" min={5} step={5} value={f.duration} onChange={e => setF({ ...f, duration: e.target.value })} /></label>}
        <fieldset style={{ border: 0, padding: 0 }}>
          <legend className="mu">{L('Days', 'الأيام')}</legend>
          <div className="row">
            {D.map((d, i) => (
              <label key={d} style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
                <input style={{ width: 'auto' }} type="checkbox" checked={f.days.includes(i)} onChange={() => toggleDay(i)} />{(ar ? D_AR : D)[i]}
              </label>
            ))}
          </div>
        </fieldset>
        <p className="helper" style={{ gridColumn: '1 / -1', margin: 0 }}>{L('A change that would leave a booked visit or a pending request without its time is refused — move or cancel that appointment first.', 'يُرفض أي تغيير يترك زيارة محجوزة أو طلبًا معلقًا بدون وقته — انقل الموعد أو ألغه أولًا.')}</p>
        <div className="row">
          <button className="btn">{edit ? L('Save changes', 'حفظ التغييرات') : L('Add', 'إضافة')}</button>
          {edit && <Btn type="button" o onClick={() => { setEdit(null); setF(blank) }}>{L('Cancel edit', 'إلغاء التعديل')}</Btn>}
        </div>
      </form>

      <h2>{L('Blocked dates', 'التواريخ المحجوبة')}</h2>
      <form
        className="card row"
        noValidate
        onSubmit={e => {
          e.preventDefault()
          if (!bl.date || bl.date < TODAY) return setMsg({ ok: false, t: L('Choose a valid future date to block', 'اختر تاريخًا مستقبليًا صالحًا لحجبه') })
          const r = s.blockDate({ doctorId: staffId, ...bl })
          res(r)
          if (r.ok) setBl({ date: '', reason: '' })
        }}
      >
        <label>{L('Date', 'التاريخ')}<input type="date" min={TODAY} value={bl.date} onChange={e => setBl({ ...bl, date: e.target.value })} /></label>
        <label>{L('Reason', 'السبب')}<input value={bl.reason} onChange={e => setBl({ ...bl, reason: e.target.value })} /></label>
        <button className="btn">{L('Block date', 'حجب التاريخ')}</button>
      </form>
      <Table
        rows={blocked}
        empty={L('No blocked dates', 'لا توجد تواريخ محجوبة')}
        cols={[
          { h: L('Date', 'التاريخ'), render: b => <bdi className="tn">{fmtDate(b.date)}</bdi> },
          { h: L('Reason', 'السبب'), k: 'reason' },
          { h: '', render: b => <Btn o size="s" onClick={() => res(s.unblock(b.id))}>{L('Unblock', 'إلغاء الحجب')}</Btn> }
        ]}
      />
      {conf && (
        <Confirm
          title={L('Remove this rule?', 'حذف هذه القاعدة؟')}
          text={L('Patients will no longer see slots from this rule. This is refused if it would leave booked visits or pending requests without a slot.', 'لن يرى المرضى أوقات هذه القاعدة. يُرفض الحذف إذا ترك زيارات محجوزة أو طلبات معلقة بدون وقت.')}
          yes={L('Remove', 'حذف')}
          onNo={() => setConf(null)}
          onYes={() => { res(s.removeRule(conf)); setConf(null) }}
        />
      )}
    </Page>
  )
}
