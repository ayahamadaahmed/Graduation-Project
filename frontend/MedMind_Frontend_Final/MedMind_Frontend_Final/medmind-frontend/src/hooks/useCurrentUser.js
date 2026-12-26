// Who is signed in. Every page reads patientId / staffId / orgId from here instead of
// hardcoding a demo patient, doctor or tenant. The resolution rules live in utils/identity.js
// so they can be tested without React.
import { useDemo } from '../context/DemoContext'
import { resolveIdentity } from '../utils/identity.js'

export { resolveIdentity, FALLBACK_PATIENT_ID, FALLBACK_DOCTOR_ID, FALLBACK_ORG_ID } from '../utils/identity.js'

export default function useCurrentUser() {
  const s = useDemo()
  return resolveIdentity(s?.user)
}
