// Assistant conversation history (Phase 3B) — frontend demo state only.
//
// Conversations live in the shared demo state under `conversations[patientId]` and therefore in this
// browser's local storage. They are owned by one demo patient: DemoContext stores them under the signed-in
// actor's patientId (never an id passed in by a screen), so one patient can never read or change another
// patient's history. "Reset demo data" removes them with the rest of the demo state.
//
// This is not medical-record storage and not server-side chat history (FR-11 would need a backend with
// retention, consent and audit rules). Nothing here is sent anywhere.

export const CONV_LIMIT = 20 // conversations kept per patient (oldest dropped first)
export const MSG_LIMIT = 80 // messages kept per conversation
export const TITLE_MAX = 60

/** Title from the first question: trimmed, single line, ≤ TITLE_MAX characters. */
export function titleFrom(text, fallback = 'Conversation') {
  const t = String(text || '').replace(/\s+/g, ' ').trim()
  if (!t) return fallback
  return t.length > TITLE_MAX ? t.slice(0, TITLE_MAX - 1).trimEnd() + '…' : t
}

export const newConversationId = (now = Date.now()) => 'conv-' + now.toString(36) + '-' + Math.floor(Math.random() * 1e6).toString(36)

// Only the fields a message needs to render again; nothing derived from other patients.
const MSG_FIELDS = ['id', 'sender', 'time', 'text', 'actions', 'emergency', 'attachment', 'attachmentNote', 'intent', 'escalationRef']
export const cleanMessage = m => Object.fromEntries(MSG_FIELDS.filter(k => m && m[k] !== undefined).map(k => [k, m[k]]))

/** Conversations of one patient, newest first. */
export const conversationsOf = (map, patientId) =>
  [...((map || {})[patientId] || [])].sort((a, b) => String(b.updatedAt).localeCompare(String(a.updatedAt)))

/**
 * Insert or replace a conversation for `patientId`. Returns the new map.
 * conv: { id, title, createdAt, updatedAt, messages, usedEsc }
 */
export function upsertConversation(map, patientId, conv) {
  if (!patientId || !conv || !conv.id) return map || {}
  const list = (map || {})[patientId] || []
  const rec = {
    id: conv.id,
    title: titleFrom(conv.title),
    createdAt: conv.createdAt || new Date().toISOString(),
    updatedAt: conv.updatedAt || new Date().toISOString(),
    messages: (conv.messages || []).slice(-MSG_LIMIT).map(cleanMessage),
    usedEsc: [...new Set(conv.usedEsc || [])]
  }
  const others = list.filter(c => c.id !== conv.id)
  const next = [rec, ...others].sort((a, b) => String(b.updatedAt).localeCompare(String(a.updatedAt))).slice(0, CONV_LIMIT)
  return { ...(map || {}), [patientId]: next }
}

export function removeConversation(map, patientId, id) {
  if (!patientId) return map || {}
  const list = (map || {})[patientId] || []
  return { ...(map || {}), [patientId]: list.filter(c => c.id !== id) }
}

export function clearConversations(map, patientId) {
  if (!patientId) return map || {}
  const next = { ...(map || {}) }
  delete next[patientId]
  return next
}

/** Group label for the history list: Today, Earlier this week, Older. */
export function historyGroup(iso, today) {
  const d = String(iso || '').slice(0, 10)
  if (!d) return 'older'
  if (d === today) return 'today'
  const diff = (Date.parse(today) - Date.parse(d)) / 86400000
  return diff >= 0 && diff < 7 ? 'week' : 'older'
}
