// Ember — the assistant's presence mark (Phase 3B, approved decision 7).
// A warm terracotta point of light. It breathes only while a reply is being prepared (`think`) and is
// static otherwise; under reduced motion the breathing stops (see styles/evolved.css).
// It is decorative: the surrounding control or message carries the accessible name.
export default function Ember({ size = 'm', think = false, className = '' }) {
  const cls = ['ember', size === 's' ? 's' : size === 'l' ? 'l' : size === 'xl' ? 'xl' : '', think ? 'think' : '', className].filter(Boolean).join(' ')
  return <span className={cls} aria-hidden="true"><i /></span>
}
