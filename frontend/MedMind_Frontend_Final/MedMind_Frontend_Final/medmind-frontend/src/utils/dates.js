// Local-date helpers shared by the app and the seed data.
// Every value is a 'YYYY-MM-DD' string in the browser's local timezone, derived from new Date()
// so the demo always behaves correctly "today" instead of a frozen date.

const pad = n => String(n).padStart(2, '0')

export const isoDate = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`

// Today's local calendar date.
export const todayISO = () => isoDate(new Date())

// Local time now, 'HH:MM'.
export const nowTime = () => {
  const d = new Date()
  return `${pad(d.getHours())}:${pad(d.getMinutes())}`
}

export const parseISO = iso => new Date(iso + 'T00:00:00')

export const dowOf = iso => parseISO(iso).getDay()

export const shiftISO = (iso, days) => {
  const d = parseISO(iso)
  d.setDate(d.getDate() + days)
  return isoDate(d)
}

// Clinic working days: 0 = Sunday ... 6 = Saturday. Sun-Thu, matching the seeded availability rules.
export const WORKDAYS = [0, 1, 2, 3, 4]

export const isWorkday = iso => WORKDAYS.includes(dowOf(iso))

// First working day on or after iso.
export const workdayOnOrAfter = iso => {
  let d = iso
  for (let i = 0; i < 7; i++) {
    if (isWorkday(d)) return d
    d = shiftISO(d, 1)
  }
  return d
}

// The nth working day strictly after iso (n >= 1).
export const workdaysAfter = (iso, n) => {
  let d = iso
  for (let i = 0; i < n; i++) {
    d = shiftISO(d, 1)
    while (!isWorkday(d)) d = shiftISO(d, 1)
  }
  return d
}

// The nth working day strictly before iso (n >= 1).
export const workdaysBefore = (iso, n) => {
  let d = iso
  for (let i = 0; i < n; i++) {
    d = shiftISO(d, -1)
    while (!isWorkday(d)) d = shiftISO(d, -1)
  }
  return d
}

// count consecutive calendar dates starting at startISO.
export const rangeISO = (startISO, count) => Array.from({ length: count }, (_, i) => shiftISO(startISO, i))
