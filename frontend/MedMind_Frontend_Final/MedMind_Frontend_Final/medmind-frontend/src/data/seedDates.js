// Seed dates, anchored on the real current date.
// The demo seed used to be frozen on 2026-10-09, which made "today's appointments" wrong and
// offered past days for booking. Everything below is derived from today instead:
//   - the anchor is today when the clinic works today, otherwise the next working day
//   - future visits land on real working days so the slots they use are actually offered
//   - past visits and reports are counted back from the anchor
import { todayISO, workdayOnOrAfter, workdaysAfter, workdaysBefore, shiftISO } from '../utils/dates.js'

export const TODAY_SEED = todayISO()
export const SEED_ANCHOR = workdayOnOrAfter(TODAY_SEED)

export const NEXT_VISIT_1 = workdaysAfter(SEED_ANCHOR, 1)
export const NEXT_VISIT_2 = workdaysAfter(SEED_ANCHOR, 2)

export const PAST_VISIT_1 = workdaysBefore(SEED_ANCHOR, 12)
export const PAST_VISIT_2 = workdaysBefore(SEED_ANCHOR, 18)

// Reports are counted back from today, not from the anchor: on a Friday or Saturday the anchor is
// the next clinic day (Sunday), so "anchor - 1" would date a report in the future.
export const REPORT_RECENT = shiftISO(TODAY_SEED, -1)
export const REPORT_RECENT_2 = shiftISO(TODAY_SEED, -2)
export const REPORT_OLD = shiftISO(TODAY_SEED, -21)
export const REPORT_OLD_2 = shiftISO(TODAY_SEED, -9)

// Timestamp used by the approved seed AI report.
export const PAST_VISIT_1_APPROVED_AT = PAST_VISIT_1 + 'T18:15:00Z'
