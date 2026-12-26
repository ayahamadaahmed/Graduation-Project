import {providers} from '../data/mockProviders.js'
// Merge catalog data with demo edits / newly created organizations from shared state.
export const mergeOrgs=(base,s)=>[...(base||providers),...s.customOrgs].map(o=>({status:'Active',...o,...(s.orgEdits[o.id]||{})}))
