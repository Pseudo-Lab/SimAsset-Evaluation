import {initializeLanguage} from './i18n.mjs';
import {displayName,onAliasChange} from './review-layout.mjs';
import {decodeFrame} from './thumbnail-frames.mjs';

const $=selector=>document.querySelector(selector);
const here=!!$('#inventory');
const t=(ko,en)=>document.documentElement.lang==='en'?en:ko;
const norm=s=>String(s).normalize('NFC').replace(/[ _-]+/g,'').toLowerCase();
const fmt=n=>typeof n==='number'&&Number.isFinite(n)?n.toLocaleString('en-US',{maximumSignificantDigits:6}):null;
function el(tag,text,cls){
  const node=document.createElement(tag);
  if(text!=null)node.textContent=text;
  if(cls)node.className=cls;
  return node;
}
function action(title,fn,cls){
  const b=el('button',title,cls); b.type='button';b.onclick=fn;return b;
}
function link(title,url){
  const l=el('a',title);l.href=url;return l;
}
const dictionary={
  mass:['질량','Mass','kg'],diagonal:['경계 상자 대각선','Bounding box diagonal','mm'],
  thickness_m:['두께','Thickness','mm'],density:['밀도','Density','kg/m³'],
  youngs_pa:['영률','Young’s modulus','MPa'],friction:['마찰계수','Friction',''],
  poisson:['푸아송비','Poisson ratio','']
};
const checks={drop:'떨어뜨리기',spin:'회전',pick:'파지',probe:'홈',joint:'관절',settle:'가만히 두기',incline:'빗면'};
function kind(r){
  if(r.tests.joint)return t('관절체','Articulated');
  if(r.kinds.includes('surface'))return t('유연체 · 표면','Soft · surface');
  if(r.kinds.includes('volume'))return t('유연체 · 부피','Soft · volume');
  if(r.kinds.includes('parts'))return t('다중 부품','Multiple parts');
  return r.archive||r.kinds.includes('rigid')?t('강체','Rigid'):t('미분류','Unclassified');
}
function family(r){
  const s=r.name.toLowerCase();
  return s.startsWith('trinix_')?'TRINIX':s.startsWith('libero_')?'LIBERO':s.startsWith('palatial_')?'Palatial':r.groups[0]||t('미분류','Unclassified');
}
function label(r){return displayName(r.name);}
function count(r){return Object.values(r.tests).reduce((a,b)=>a+b,0);}
const unknown=()=>t('미기록','Not recorded');
function measure(r,k){
  const p=r.fields[k];
  if(!p)return unknown();
  return [fmt(p.low)+(p.low===p.high?'':' ~ '+fmt(p.high)),dictionary[k][2]].join(' ').trim();
}
const frames=new Map();
const watch=new IntersectionObserver(entries=>{
  for(const {target,isIntersecting} of entries){
    if(!isIntersecting)continue;
    watch.unobserve(target);
    if(!target.isConnected)continue;
    if(target.dataset.cover){
      target.src=target.dataset.cover;
      continue;
    }
    const id=target.dataset.clip;
    if(!frames.has(id)){
      if(frames.size>=16)frames.delete(frames.keys().next().value);
      frames.set(id,decodeFrame(id));
    }
    frames.get(id).then(frame=>{
      if(!target.isConnected)return;
      const c=el('canvas');c.width=frame.width;c.height=frame.height;c.getContext('2d').drawImage(frame,0,0);
      target.replaceChildren(c);
    }).catch(()=>{frames.delete(id);target.textContent=t('영상 확인 필요','Preview unavailable');});
  }
});
function picture(r){
  const holder=el('span',t('대표 이미지 없음','No preview'),'asset-preview');
  if(r.cover_sha){
    const image=el('img');image.loading='lazy';image.alt=label(r);
    image.onerror=()=>holder.textContent=t('이미지 확인 필요','Image unavailable');
    image.dataset.cover='/api/catalog/'+encodeURIComponent(r.id)+'/cover';
    holder.replaceChildren(image);watch.observe(image);
  }else if(r.clip){
    holder.textContent=t('불러오는 중…','Loading…');
    holder.dataset.clip=r.clip;watch.observe(holder);
  }
  return holder;
}
const facets=new Map(),selected=new Map();
let rows,layout='grid',sort='featured',dialog,displayed=[];
function table(records){
  const result=el('table',null,'fact-table');
  for(const [title,value,basis] of records){
    const tr=el('tr');const th=el('th',title);th.scope='row';
    tr.append(th,el('td',value??unknown()),el('td',basis??''));result.append(tr);
  }
  return result;
}
function detail(r,side,tab='core'){
  const switcher=el('div',null,'fact-tabs');
  const data=el('div',null,'fact-rows');
  const source=t('실행 기록','Runs');
  const usd=r.usd;
  const tabs=[['core',t('기본 정보','Overview')],['physical',t('물성','Material')]];
  if(usd)tabs.push(['usd',t('대응 USD','USD counterpart')]);
  tabs.push(['source',t('출처','Sources')]);
  for(const [key,title] of tabs){
    const btn=action(title,()=>detail(r,side,key));btn.setAttribute('aria-pressed',String(tab===key));switcher.append(btn);
  }
  function field(k){
    const f=r.fields[k];
    return [t(...dictionary[k]),measure(r,k),f?(k==='mass'||k==='diagonal'?t('측정값','Metric'):'material')+' · '+fmt(f.n)+t('건',' runs'):''];
  }
  if(tab==='core'){
    data.append(table([
      [t('종류','Type'),kind(r),family(r)],
      [t('실행 엔진','Engine'),r.engines.join(' · '),r.archive?t('보관본','Archived'):t('로컬 DB','Local DB')],
      field('mass'),field('diagonal'),...(r.fields.thickness_m?[field('thickness_m')]:[]),
      [t('검사 실행','Runs'),fmt(count(r)),Object.keys(r.tests).length+t('개 검사',' tests')],
      ...Object.entries(r.tests).map(([key,n])=>[t(checks[key]||key,key),fmt(n),source])
    ]));
    if(r.fields.diagonal)data.prepend(el('p',t('대각선은 검사 자세에 따라 달라질 수 있습니다.','Diagonal length can vary with pose.'),'fact-caption'));
  }else if(tab==='physical'){
    data.append(table(Object.keys(dictionary).map(field)));
    data.append(el('p',t('범위는 확보한 실행에서 관측한 최솟값과 최댓값입니다.','Ranges show minima and maxima in available records.'),'fact-caption'));
  }else if(tab==='usd'&&usd){
    const size=usd.extent?.map(fmt).join(' × ');
    data.append(el('p',t('별도 USD 파일의 선언값입니다. 현재 실행에 적용된 값은 물성 탭에서 확인하세요.','Authored in a separate USD file. See Material for run values.'),'fact-caption'));
    data.append(table([
      [t('질량','Mass'),usd.usd_kg==null?null:fmt(usd.usd_kg)+' kg','USD'],
      [t('충돌 범위 X × Y × Z','Collision extent X × Y × Z'),size?size+' mm':null,'AABB'],
      [t('강체 수','Bodies'),fmt(usd.bodies)], [t('관절 수','Joints'),fmt(usd.joints)],
      [t('충돌 형상','Colliders'),fmt(usd.colliders),Object.keys(usd.shape||{}).join(', ')],
      [t('정지·동마찰·반발계수','Static · dynamic · restitution'),usd.contact?.map(set=>set.map(fmt).join(' / ')).join(', ')||null],
      [t('파일 ID','File ID'),usd.asset_id],['SHA-256',usd.usd_sha256]
    ]));
  }else{
    data.append(table([
      [t('원본 이름','Source name'),r.name], [t('변형 표기','Variant tag'),r.name.match(/_sim(?:_json)?$/)?.[0]||t('표기 없음','Untagged')],
      [t('버전 해시','Version hash'),r.version],['ID',r.id],
      [t('실행 묶음','Run namespace'),r.groups.join(' · ')],
      [t('대표 장면 실행','Cover run'),r.cover_run],
      ...Object.keys(dictionary).filter(k=>r.fields[k]).map(k=>[t(...dictionary[k]),r.fields[k].run,t('예시 실행','Example run')])
    ]));
  }
  side.replaceChildren(switcher,data);
}
function openInfo(items){
  if(!dialog){
    dialog=el('dialog',null,'inventory-dialog');dialog.setAttribute('aria-labelledby','fact-title');
    dialog.addEventListener('close',()=>{
      displayed=[];
      if(here){const u=new URL(location.href);u.searchParams.delete('asset');u.searchParams.delete('source');history.replaceState(null,'',u);}
    });
    document.body.append(dialog);
  }
  displayed=items;
  const top=el('div',null,'facts-title');
  const h=el('h2',items.length===1?label(items[0]):t('에셋 정보 비교','Compare asset properties'));h.id='fact-title';
  const close=action('×',()=>dialog.close());close.setAttribute('aria-label',t('닫기','Close'));top.append(h,close);
  const body=el('div',null,'facts-body');
  if(items.length===1){
    const r=items[0],image=el('div',null,'fact-image'),side=el('div',null,'facts-side');
    const preview=picture(r);
    if(r.clip||r.cover_sha){
      const zoom=action(t('확대','Zoom'),()=>{
        const on=preview.classList.toggle('is-zoomed');
        zoom.textContent=on?t('원래 크기','Reset zoom'):t('확대','Zoom');
        zoom.setAttribute('aria-pressed',String(on));
      },'catalog-zoom');
      image.append(zoom);
    }
    image.append(preview,el('span',r.name));detail(r,side);body.append(image,side);
    if(here){const u=new URL(location.href);u.searchParams.set('asset',r.id);history.replaceState(null,'',u);}
  }else{
    const [a,b]=items;
    for(const x of items){
      const col=el('div',null,'pair-col');col.append(el('strong',label(x)),picture(x));body.append(col);
    }
    body.append(table([[t('실행 엔진','Engine'),a.engines.join(', '),b.engines.join(', ')],
      ...Object.keys(dictionary).map(k=>[t(...dictionary[k]),measure(a,k),measure(b,k)]),
      [t('파일 해시','File hash'),a.version,b.version]]));
  }
  const actions=el('div',null,'fact-actions');
  if(items.length===1){
    const r=items[0];
    if(r.archive)actions.append(el('span',t('보관본 · 읽기 전용','Archive · read only')));
    if(r.archive&&r.case_path){
      const review=link(t('보관 사례 열기','Archived case'),'/catalog/cases/'+encodeURIComponent(r.id));
      review.target='_blank';review.rel='noopener';actions.append(review);
    }
    const code=r.comparison||r.usd?.short_id;
    if(code){
      const engine=link(t('엔진 비교','Engine comparison'),'/engines/?asset='+encodeURIComponent(code));actions.append(engine);
    }
    if(!r.archive&&here)actions.append(link(t('결과 검토 열기','Review asset'),'/?lang='+document.documentElement.lang+'#asset-'+r.id));
    if(!here){const l=link(t('도감에서 보기','Open catalog'),'/catalog?asset='+r.id);l.target='_blank';l.rel='noopener';actions.append(l);}
  }
  dialog.replaceChildren(top,body,actions);
  if(!dialog.open)dialog.showModal();
}
let detailTask;
async function showAsset(...ids){
  detailTask?.abort();
  const task=detailTask=new AbortController();
  try{
    const items=await Promise.all(ids.map(async id=>{
      const response=await fetch('/api/catalog?variant_id='+encodeURIComponent(id),{cache:'no-store',signal:task.signal});
      if(!response.ok)throw Error('catalog');
      const [item]=await response.json();
      if(item?.id!==id)throw Error('asset');
      return item;
    }));
    if(!task.signal.aborted)openInfo(items);
    return;
  }catch{if(task.signal.aborted)return;}
  const note=el('dialog',null,'inventory-dialog');note.append(el('p',t('이 에셋의 정보가 없습니다.','No information for this asset.')),action(t('닫기','Close'),()=>note.close()));document.body.append(note);note.onclose=()=>note.remove();note.showModal();
}

function filters(){
  const bar=$('#facets');bar.replaceChildren();
  const heading=el('div',null,'shelf-title');
  heading.append(el('strong',t('필터','Filters')),action(t('초기화','Reset'),()=>{facets.clear();$('#catalog-find').value='';render();}));
  bar.append(heading);
  for(const [name,key] of [[t('출처','Source'),family],[t('물리 유형','Type'),kind],[t('실행 엔진','Engine'),r=>r.engines.join(' · ')]]){
    const section=el('fieldset');section.append(el('legend',name));
    const options=new Set(rows.map(key));
    for(const name of options){
      const info=el('label'),box=el('input');box.type='checkbox';
      box.checked=facets.get(key)?.has(name)||false;
      box.onchange=()=>{
        const selected=facets.get(key)||new Set();
        box.checked?selected.add(name):selected.delete(name);
        facets.set(key,selected);list();
      };
      info.append(box,el('span',name),el('small',rows.filter(r=>key(r)===name).length));section.append(info);
    }
    bar.append(section);
  }
}
const rank=r=>r.rank??Number.MAX_SAFE_INTEGER;
function list(){
  const term=norm($('#catalog-find').value);
  const visible=rows.filter(r=>[...facets].every(([fn,s])=>!s.size||s.has(fn(r)))&&
    [label(r),r.name,r.id,r.version,family(r),kind(r),...r.engines,r.short_id,...r.groups].filter(Boolean).some(s=>norm(s).includes(term)));
  const byName=(a,b)=>label(a).localeCompare(label(b),document.documentElement.lang);
  visible.sort(sort==='name'?byName:sort==='count'?(a,b)=>count(b)-count(a)||byName(a,b):(a,b)=>rank(a)-rank(b)||byName(a,b));
  $('#catalog-count').textContent=visible.length+' / '+rows.length;
  const root=$('#catalog-items');
  root.querySelectorAll('[data-clip],[data-cover]').forEach(n=>watch.unobserve(n));root.replaceChildren();root.dataset.mode=layout;
  if(!visible.length)root.append(el('p',t('조건에 맞는 에셋이 없습니다.','No assets match these filters.')));
  for(const r of visible){
    const card=el('article',null,'specimen'),open=action('',()=>showAsset(r.id),'specimen-body');
    const meta=el('span',null,'caption'),summary=el('small');
    const short=[family(r),kind(r)];
    const k=r.fields.mass?'mass':r.fields.thickness_m?'thickness_m':null;
    if(k==='mass'&&r.fields.mass.low===r.fields.mass.high&&r.fields.mass.low>0&&r.fields.mass.low<1)short.push(fmt(r.fields.mass.low*1000)+' g');else if(k)short.push(measure(r,k));else short.push(fmt(count(r))+t('건',' runs'));
    summary.textContent=short.join(' · ');meta.append(el('strong',label(r)),summary);
    open.append(picture(r),meta);open.title=r.name;
    const check=el('input');check.type='checkbox';check.checked=selected.has(r.id);
    check.setAttribute('aria-label',t('비교 선택 ','Compare ')+label(r));check.title=check.getAttribute('aria-label');
    check.onchange=()=>{check.checked?selected.set(r.id,r):selected.delete(r.id);tray();};
    card.append(open,check);root.append(card);
  }
  root.setAttribute('aria-busy','false');tray();
}
function tray(){
  const slot=$('#selection');slot.hidden=!selected.size;slot.replaceChildren();
  $('#catalog-items').querySelectorAll('input').forEach(c=>c.disabled=!c.checked&&selected.size>=2);
  if(!selected.size)return;
  const compare=action(t('정보 비교','Compare')+' '+selected.size+'/2',()=>showAsset(...selected.keys()));
  compare.disabled=selected.size!==2;
  slot.append(el('span',[...selected.values()].map(label).join(' / ')),action(t('선택 해제','Clear'),()=>{selected.clear();list();}),compare);
}
function render(){
  if(!rows)return;
  document.title='SimAsset · '+t('에셋 도감','Asset catalog');
  $('#shelf h1').textContent=t('에셋 도감','Asset catalog');
  const find=$('#catalog-find');find.placeholder=t('에셋 이름, 별칭, ID 검색','Name, alias or ID');find.setAttribute('aria-label',find.placeholder);
  const controls=$('#display-controls');controls.replaceChildren();
  for(const [mode,title,path] of [['grid',t('이미지','Gallery'),'M3 3h7v7H3ZM14 3h7v7h-7ZM3 14h7v7H3ZM14 14h7v7h-7Z'],['list',t('목록','List'),'M3 5h18M3 12h18M3 19h18']]){
    const b=action('',()=>{layout=mode;render();});b.title=title;b.setAttribute('aria-label',title);b.setAttribute('aria-pressed',String(layout===mode));
    b.innerHTML='<svg viewBox="0 0 24 24" width="18" height="18" stroke="currentColor" stroke-width="1.8" fill="none" aria-hidden="true"><path d="'+path+'"/></svg>';controls.append(b);
  }
  const s=el('select');s.setAttribute('aria-label',t('정렬','Sort'));
  s.add(new Option(t('기본 순','Featured'),'featured'));s.add(new Option(t('이름 순','By name'),'name'));s.add(new Option(t('실행 많은 순','Run count'),'count'));s.value=sort;s.onchange=()=>{sort=s.value;list();};controls.append(s);
  filters();list();
}
if(here){
  initializeLanguage();
  $('#refresh').onclick=()=>location.reload();$('#catalog-find').oninput=list;
  try{
    const {cards}=await import('./catalog-start.mjs');
    rows=await cards;if(!rows)throw Error('inventory');render();
    const key=new URL(location.href).searchParams.get('asset');
    const source=new URL(location.href).searchParams.get('source');
    if(key)await showAsset(key);
    else if(source){
      const exact=rows.filter(r=>r.name===source);
      if(exact.length===1)await showAsset(exact[0].id);
      else{$('#catalog-find').value=source;list();}
    }
  }catch{const n=$('#catalog-items');n.textContent=t('목록을 열 수 없습니다. 새로고침해 주세요.','Unable to load catalog. Refresh to retry.');n.setAttribute('aria-busy','false');}
  onAliasChange(render);
}else{
  document.addEventListener('click',event=>{
    const info=event.target.closest('[data-asset-info]');
    if(!info)return;
    event.preventDefault();
    document.querySelectorAll('video').forEach(v=>v.pause());showAsset(info.dataset.assetInfo);
  });
  const follow=()=>{
    const id=location.hash.match(/^#asset-([0-9a-f-]{36})$/i)?.[1];
    const catalog=$('header.app-header a[href^="/catalog"]');
    if(catalog)catalog.href=id?'/catalog?asset='+id:'/catalog';
    const engines=$('header.app-header a[href^="/engines/"]');
    const name=$('#detail [data-source-asset]')?.dataset.sourceAsset;
    if(engines)engines.href=id&&name?'/engines/?asset='+encodeURIComponent(name):'/engines/';
  };
  let prior;
  new MutationObserver(()=>{const key=location.hash+($('#detail [data-source-asset]')?.dataset.sourceAsset??'');if(key!==prior){prior=key;follow();}}).observe($('#detail'),{subtree:true,childList:true});
  follow();
}
window.addEventListener('simasset-language-change',()=>{if(here){facets.clear();render();}if(dialog?.open)openInfo(displayed);});
