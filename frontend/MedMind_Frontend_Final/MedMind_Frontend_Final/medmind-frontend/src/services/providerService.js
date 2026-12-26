import {apiGet,USE_MOCK,delay} from './apiClient.js'
import {providers,doctors} from '../data/mockProviders.js'
// Catalog (read-only) endpoints. apiClient camelizes response keys and snakeizes query params,
// so these return the same shapes the mock branch returns.
export const listProviders=()=>USE_MOCK?delay(providers):apiGet('/api/v1/providers/current')
export const listBranches=()=>USE_MOCK?delay(providers.flatMap(p=>p.branches)):apiGet('/api/v1/branches')
export const listSpecialties=()=>USE_MOCK?delay([...new Set(providers.flatMap(p=>p.specialties))]):apiGet('/api/v1/specialties')
export const listServices=()=>USE_MOCK?delay([...new Set(providers.flatMap(p=>p.services))]):apiGet('/api/v1/services')
export const listDoctors=()=>USE_MOCK?delay(doctors):apiGet('/api/v1/doctors')
export const getSlots=(slotDate)=>USE_MOCK?delay(['09:00','09:30','10:00','10:30','16:00','16:30','17:00'],250):apiGet('/api/v1/slots',{slot_date:slotDate})
