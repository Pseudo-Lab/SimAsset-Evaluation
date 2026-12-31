import {names as defaults,kr,registeredName} from './meeting/ui.mjs';
import {attribute,m,setText} from './i18n.mjs';

const aliasKey='simasset-asset-aliases-v1';
function aliases(){
  try {
    const entries=JSON.parse(localStorage.getItem(aliasKey)||'[]');
    return new Map(entries.filter(e=>Array.isArray(e)&&e.length===2&&e.every(v=>typeof v==='string')));
  } catch { return new Map(); }
}
const names=aliases();
export function onAliasChange(changed){
  window.addEventListener('storage',event=>{
    if(event.key!==aliasKey&&event.key!==null)return;
    const next=aliases();
    names.clear();next.forEach((value,key)=>names.set(key,value));
    changed();
  });
}
export function shortName(raw){
  const match=/^palatial_([nd]?\d+)-(.+)-[a-f0-9]{6}(_sim(?:_json)?)?$/i.exec(raw);
  const ko=typeof document==='undefined'||document.documentElement.lang!=='en';
  const registered=ko?registeredName(raw):null;
  if(!match){
    if(!registered)return raw;
    if(/^[nd]?\d+(?:_sim(?:_json)?)?$/i.test(raw))return registered+' · '+raw;
    return registered+(raw.endsWith('_sim')?' · sim':raw.endsWith('_sim_json')?' · sim_json':'');
  }
  const [,id,slug,suffix]=match;
  const label=registered||slug.replaceAll('-',' ');
  return label+' · '+id.toUpperCase()+(suffix||'');
}
// The queue API searches source identifiers. Resolve unambiguous display names only.
export function sharedQuery(text){
  if(!text)return text;
  const clean=s=>s.normalize('NFC').replace(/\s/g,'').toLowerCase();
  const term=clean(text);
  const matches=[...names,...Object.entries(defaults),...Object.entries(kr)]
    .filter(([id,name])=>clean(name).includes(term)||clean(name+' · '+(id.endsWith('_sim')?'sim':id))===term);
  const ids=[...new Set(matches.map(([id])=>id))];
  if(ids.length===1)return ids[0];
  // The queue matches substrings of raw IDs. Keep all variants of the same code.
  const code=ids.find(id=>Object.hasOwn(kr,id));
  if(code&&ids.every(id=>id===code||id==='trinix_'+code||id==='trinix_'+code+'_before'))return code;
  return text;
}
// Resolve exact, unique local aliases before a case query leaves the browser.
export function exactAlias(text){
  const normalized=s=>s.normalize('NFC').replace(/\s+/gu,'').toLowerCase();
  const term=normalized(text);
  if(!term)return null;
  const matches=[...names].filter(([,name])=>normalized(name)===term);
  return matches.length===1 ? matches[0][0] : null;
}
export function customName(raw){return names.get(raw);}
export function displayName(raw){return customName(raw)||shortName(raw);}
export function editName(raw,changed){
  const dialog=document.createElement('dialog');
  dialog.className='alias-editor';
  const add=(tag,key)=>{
    const el=document.createElement(tag);
    if(key)setText(el,m(key));
    dialog.append(el);
    return el;
  };
  const title=add('h3','에셋 별칭');title.id='alias-title';
  dialog.setAttribute('aria-labelledby',title.id);
  add('code').textContent=raw;
  add('p','이 브라우저에서 같은 원본 이름에만 적용됩니다.');
  const field=add('input');field.maxLength=48;field.value=names.get(raw)||'';
  field.placeholder=shortName(raw);attribute(field,'aria-label',m('에셋 별칭'));
  const error=add('p');error.setAttribute('role','alert');
  const save=value=>{
    const next=aliases();
    if(value)next.set(raw,value);else next.delete(raw);
    try{localStorage.setItem(aliasKey,JSON.stringify([...next]));}
    catch{setText(error,m('별칭을 저장할 수 없습니다.'));return;}
    names.clear();next.forEach((v,k)=>names.set(k,v));
    dialog.close();changed();
  };
  add('button','기본 이름으로').onclick=()=>save('');
  add('button','취소').onclick=()=>dialog.close();
  const apply=add('button','저장');apply.className='primary';
  apply.onclick=()=>save(field.value.trim().normalize('NFC'));
  field.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();apply.click();}};
  dialog.onclose=()=>dialog.remove();
  document.body.append(dialog);dialog.showModal();field.focus();
}

// Keep form nodes mounted when a pane is hidden so unsaved assessments survive.
export function pane({root,side,handle,toggle,key,right=false,min,maximum,opened,closed,external=false}){
  const widthKey='simasset-'+key+'-width', hiddenKey='simasset-'+key+'-hidden';
  const read=k=>{try{return localStorage.getItem(k);}catch{return null;}};
  const store=(k,v)=>{try{localStorage.setItem(k,String(v));}catch{/* Optional preference. */}};
  const wide=matchMedia('(min-width:1024px)');
  let width=Number(read(widthKey))||0,hidden=!external&&read(hiddenKey)==='true';
  const max=()=>Math.max(min,Math.floor(maximum(root.clientWidth)));
  const clamp=w=>Math.round(Math.max(min,Math.min(max(),w)));
  const layout=()=>{
    root.classList.toggle('pane-closed',hidden);
    if(!external)side.hidden=hidden;handle.hidden=hidden;
    if(toggle){
      toggle.setAttribute('aria-expanded',String(!hidden));
      const label=hidden?closed:opened;
      const text = typeof label==='function' ? label() : m(label);
      if (toggle.querySelector('svg')) toggle.title = toggle.ariaLabel = text;
      else setText(toggle,text);
    }
    const size=width&&wide.matches?clamp(width):0;
    root.classList.toggle('pane-sized',!!size);
    root.style.setProperty('--pane-size',size+'px');
    if(hidden||!wide.matches)return;
    const actual=side.offsetWidth;
    handle.style.left=(side.offsetLeft+(right?-1:actual))+'px';
    handle.setAttribute('aria-valuemin',min);
    handle.setAttribute('aria-valuemax',max());
    handle.setAttribute('aria-valuenow',actual);
  };
  if(toggle)toggle.onclick=()=>{hidden=!hidden;store(hiddenKey,hidden);layout();};
  const resize=w=>{width=w===0?0:clamp(w);layout();};
  const direction=right?-1:1;
  handle.onpointerdown=e=>{
    if(e.button!==0)return;
    e.preventDefault();handle.setPointerCapture(e.pointerId);
    const initial=side.offsetWidth;
    document.body.classList.add('resizing-list');
    handle.onpointermove=move=>resize(Math.max(1,initial+direction*(move.clientX-e.clientX)));
    handle.onlostpointercapture=()=>{
      handle.onpointermove=null;document.body.classList.remove('resizing-list');store(widthKey,width);
    };
  };
  handle.ondblclick=()=>{resize(0);store(widthKey,0);};
  handle.onkeydown=e=>{
    const values={ArrowRight:side.offsetWidth+direction*20,ArrowLeft:side.offsetWidth-direction*20,Home:min,End:max(),Enter:0};
    if(!Object.hasOwn(values,e.key))return;
    e.preventDefault();resize(values[e.key]);store(widthKey,width);
  };
  const observer=new ResizeObserver(layout);observer.observe(root);observer.observe(side);
  layout();
  return ()=>observer.disconnect();
}

export function divider(root,label){
  const handle=document.createElement('div');
  handle.className='split-handle';
  handle.tabIndex=0;handle.setAttribute('role','separator');handle.setAttribute('aria-orientation','vertical');
  attribute(handle,'aria-label',m(label));
  attribute(handle,'title',m('드래그 또는 방향키로 조절 · 두 번 누르면 초기화'));
  root.append(handle);
  return handle;
}
