// The offline snapshot has no reviewer session. Never start a DB search before authorization.
export const api = '/api/case-search';
export const source = document.querySelector('meta[name="case-source"]')?.content;
let initial = source === 'snapshot' ? fetch(api, {
  method:'POST', cache:'no-store', headers:{'Content-Type':'application/json'},
  body:JSON.stringify({compact:true, semantic:false, query:'', filters:{}}),
}).catch(() => null) : null;

export function takeInitial() {
  const pending = initial;
  initial = null;
  return pending;
}
