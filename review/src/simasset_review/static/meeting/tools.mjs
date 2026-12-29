import {sceneLink} from './scene-link.mjs';
import {words} from './decision-evidence.mjs';
import {$} from './ui.mjs';

export function installMeetingTools({bridge,choose,select,setMeeting,state}) {
  const menu=$('meetingTools'), status=$('toolStatus'), live=$('live'), follow=$('follow');
  let source=null, running=false, tick=null, busy=false, following=false, invite=false;
  function refresh(){
    const {clock,comparison}=state();
    const available=clock?.ready() && !comparison;
    const canShare=available && typeof bridge.present==='function';
    $('copyScene').hidden=!available;
    $('liveHelp').hidden=!canShare;
    live.hidden=!canShare||invite;
    follow.hidden=!canShare||!invite;
  }
  refresh();
  menu.addEventListener('toggle',refresh);
  for (const event of ['loadeddata','seeked','error']) $('stage').addEventListener(event,refresh,true);
  const sizes=['standard','large','larger'];
  function resize(value) {
    document.body.dataset.readSize=sizes.includes(value)?value:'standard';
    $('fontSize').value=document.body.dataset.readSize;
  }
  try { resize(localStorage.getItem('simasset-reading')); } catch { resize('standard'); }
  $('fontSize').onchange=e=>{
    resize(e.target.value);
    try { localStorage.setItem('simasset-reading',e.target.value); } catch {}
  };
  function position(){
    const {selected,run,clock,comparison}=state();
    if (!clock?.ready() || comparison) throw Error();
    return {variant_id:selected.variant_id,round_id:selected.round_id,run_id:run.run_id,
      seconds:Number(clock.time().toFixed(3))};
  }
  async function move(point) {
    let current=state();
    if(point.round_id!==current.selected.round_id) throw Error();
    if(current.selected.variant_id!==point.variant_id){
      const row=current.rows.find(r=>r.variant_id===point.variant_id);
      if(!row) throw Error();
      await choose(row);
      current=state();
    }
    const target=current.shared?.runs.find(r=>r.run_id===point.run_id);
    if(!target) throw Error();
    if(current.run!==target) await select(target);
    if(!state().meeting) setMeeting(true);
    if(state().comparison) $('same').click();
    const player=state().clock;
    if(!player || state().run!==target) throw Error();
    for(let i=0;i<100&&!player.ready()&&!player.failed?.()&&state().clock===player;i++)
      await new Promise(resolve=>setTimeout(resolve,100));
    if(state().clock!==player||!player.ready()||!player.seek(point.seconds,true)) throw Error();
  }
  function warn(message){status.textContent=message;menu.open=true;}
  function stop(){
    clearInterval(tick);
    if(running&&!following) bridge.present(source,null).catch(()=>{});
    running=following=false;
    live.textContent=words('실시간 공유 및 링크 복사','Share live and copy link');
    follow.textContent=words('발표자 따라가기','Follow presenter');
    $('liveStop').hidden=true;
    live.disabled=follow.disabled=false;
    status.textContent='';
  }
  async function update(){
    if(!running||busy||document.hidden) return;
    busy=true;
    try {
      if(following){
        const target=await bridge.present(source);
        if(running && following) await move(target);
      }else await bridge.present(source,position());
    }catch{
      stop();warn(words('연결 종료 · 서버 지원과 공개 상태를 확인하세요.','Stopped. Check server support and visibility.'));
    }finally {busy=false;}
  }
  async function copy(room){
    const url=sceneLink(location.origin,position(),room);
    try {await navigator.clipboard.writeText(url);status.textContent=words('링크를 복사했습니다.','Link copied.');}
    catch {status.textContent=url;}
  }
  $('copyScene').onclick=()=>copy().catch(()=>warn(words('영상을 먼저 열고 재생 준비가 끝날 때까지 기다려 주세요.','Wait until the video is ready.')));
  $('nextPending').onclick=()=>{
    const {rows,selected}=state();
    const i=rows.findIndex(r=>r.variant_id===selected.variant_id);
    const next=[...rows.slice(i+1),...rows.slice(0,i)].find(r=>r.decided===false);
    if(next){menu.open=false;choose(next);}
    else status.textContent=words('다른 미확정 에셋이 없습니다.','No other undecided assets.');
  };
  live.onclick=async()=>{
    if(running) return;
    source=crypto.randomUUID?.()??Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,'0')).join('').replace(/^(........)(....)(....)(....)(............)$/,'$1-$2-$3-$4-$5');
    running=true;live.disabled=follow.disabled=true;
    await update();
    if(!running)return;
    $('liveStop').hidden=false;
    tick=setInterval(update,2000);
    await copy(source).catch(stop);
  };
  follow.onclick=()=>{
    if(!source||running)return;
    running=following=true;live.disabled=follow.disabled=true;
    $('liveStop').hidden=false;tick=setInterval(update,2000);update();
  };
  $('liveStop').onclick=stop;
  document.addEventListener('pointerdown',e=>{if(!menu.contains(e.target))menu.open=false;});
  window.addEventListener('pagehide',stop,{once:true});
  return {refresh, async start(scene){
    if(!scene)return;
    if(scene.meeting&&state().run&&!state().meeting)setMeeting(true);
    if(!scene.run_id)return;
    try{
      await move(scene);
      if(scene.room){source=scene.room;invite=true;refresh();menu.open=true;}
    }catch{warn(words('공유한 실행 또는 시점을 열 수 없습니다.','Shared scene unavailable.'));}
  }};
}
