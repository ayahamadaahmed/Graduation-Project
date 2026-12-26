// Status → chip tone (doc 16 §1 "Appointment status", board F4).
// Appointment statuses follow the backend enum colours: confirmed FOR700 · pending TER500 ·
// completed FOR400 · cancelled LIME500 · no_show LIME800. Everything else maps to a feedback kind.
// Chips always show icon + word, never colour alone. Plain JS so it can be unit-tested under Node.
export const tone = raw => {
  const s = String(raw || '')
  if (/no[-_ ]?show/i.test(s)) return 'noshow'
  if (/^No /i.test(s)) return 'neutral'
  if (/^Confirmed$/i.test(s)) return 'confirmed'
  if (/^Completed$|Checked In/i.test(s)) return 'completed'
  if (/^Cancel/i.test(s)) return 'cancelled'
  if (/Suspend|Inactive|Archived|Draft|Signed out|ended/i.test(s)) return 'info'
  if (/Denied|Blocked|Fail|Reject|Error|Couldn/i.test(s)) return 'err'
  if (/^Pending$|Resched|Await/i.test(s)) return 'pending'
  if (/Pending|Under Review|Process|Uploaded|Review required|Needs|Check details|Not verified/i.test(s)) return 'warn'
  if (/Locked|Read only/i.test(s)) return 'locked'
  if (/Active|Released|Approved|Success|Verified|Resolved|Reviewed|Saved|Signed|Ready|Accepting|Online|Live|Enabled/i.test(s)) return 'success'
  return 'neutral'
}
