import {frameAt,frameCount,frameTime} from './comparison.mjs';
import {videoView} from './video-view.mjs';

// Clip seconds only. Replay files need not share a physics clock or a sample rate.
export function pairedTimeline(clips) {
  if(clips.length!==2 || clips.some(c=>!Number.isFinite(c.duration)||c.duration<=0))return null;
  const durations=clips.map(c=>c.duration),duration=Math.min(...durations);
  const fps=clips.every(c=>Number.isFinite(c.fps)&&c.fps>0)?Math.max(...clips.map(c=>c.fps)):null;
  const last=fps?frameTime(frameCount(duration,fps)-1,duration,fps):Math.max(0,duration-.001);
  const clamp=t=>Math.max(0,Math.min(last,Number.isFinite(t)?t:0));
  function step(time,delta){
    if(!fps)return clamp(time+delta*.1);
    return frameTime(frameAt(time,duration,fps)+delta,duration,fps);
  }
  // Media clocks may round a seek to microseconds. Replay must still restart.
  const atEnd=t=>t>=last-1e-6;
  return {duration,last,fps,step,clamp,atEnd,trimmed:Math.max(...durations)-duration>.001};
}

export function mountPairedPlayback(host,{left,right,lang='ko',startTime=0,onSelect,onClose}) {
  const text=(ko,en)=>lang==='en'?en:ko;
  function element(tag,cls,content){
    const el=document.createElement(tag);
    if(cls)el.className=cls;
    if(content!=null)el.textContent=content;
    return el;
  }
  function name(el,title){
    el.title=title;
    el.setAttribute('aria-label',title);
  }
  function button(content,title,action){
    const el=element('button','',content);
    el.type='button';
    name(el,title);
    el.onclick=action;
    return el;
  }
  const root=element('div','paired-playback'),row=element('div','paired-clips');
  const bar=element('div','paired-controls'),status=element('div','paired-status');
  root.setAttribute('role','group');
  root.setAttribute('aria-label',text('영상 비교','Video comparison'));
  status.setAttribute('role','status');
  root.append(row,bar,status);
  host.replaceChildren(root);

  let clock=null,playing=false,disposed=false,failed=false,raf=0,attempt=0,requested=0;
  const clips=[left,right];
  const videos=clips.map(({label,selected},index)=>{
    const box=element('div','paired-clip'),video=element('video');
    const open=()=>{
      if(!clock||failed||disposed||video.seeking)return;
      const at=currentTime();
      pauseAt(at);
      onSelect(index?'right':'left',at);
    };
    const caption=onSelect?button('',label+' · '+text('이 시점에서 단일 보기','Open this clip at this time'),open):element('div');
    caption.className='paired-label';
    caption.append(element('span','',label));
    if(selected)caption.append(element('small','paired-selected',text('선택됨','Selected')));
    if(onSelect){caption.disabled=true;caption.append(element('span','','↗'));}
    video.muted=true;
    video.playsInline=true;
    video.preload='auto';
    video.setAttribute('aria-label',label);
    video.onclick=toggle;
    box.append(caption,video);
    row.append(box);
    return video;
  });
  const play=button('▶',text('함께 재생','Play both'),toggle);
  const prev=button('│◀','',()=>move(-1)),next=button('▶│','',()=>move(1));
  play.className='primary';
  const seek=element('input'),time=element('span','paired-time');
  root.tabIndex=0;
  seek.type='range';
  seek.min=0;
  seek.value=0;
  seek.step='any';
  name(seek,text('영상 시작부터 경과한 시간 · 물리 계산 시각과 다를 수 있습니다.','Elapsed video time may differ from simulation time.'));
  seek.oninput=()=>pauseAt(Number(seek.value));
  bar.append(play,prev,next,seek,time,videoView(videos));
  if(onClose)bar.append(button('×',text('비교 닫기','Close comparison'),onClose));
  const controls=[play,prev,next,seek,...row.querySelectorAll('button.paired-label')];
  const currentTime=()=>clock?clock.clamp(Math.min(...videos.map(v=>v.currentTime))):0;
  function display(t){
    seek.value=t;
    const label=clock.trimmed?text('공통 구간 ','Shared '):text('영상 ','Clip ');
    time.textContent=label+t.toFixed(3)+' / '+clock.duration.toFixed(3)+' s';
    seek.setAttribute('aria-valuetext',time.textContent);
  }
  function setPlaying(value){
    playing=value;
    play.textContent=value?'Ⅱ':'▶';
    name(play,value?text('함께 일시정지','Pause both'):text('함께 재생','Play both'));
  }
  function pauseAt(t,message=''){
    ++attempt;
    setPlaying(false);
    cancelAnimationFrame(raf);
    videos.forEach(v=>v.pause());
    if(clock&&!failed){
      requested=clock.clamp(t);
      videos.forEach(v=>{v.currentTime=requested;});
      display(requested);
    }
    status.textContent=message;
  }
  // An unseekable clip can silently snap back to its first frame.
  function verifySeek(){
    if(disposed||!clock||playing||failed||videos.some(v=>v.seeking))return;
    if(videos.some(v=>Math.abs(v.currentTime-requested)>.001)){
      fail(text('두 영상을 같은 시점에 맞출 수 없습니다.','Could not seek both clips to the same time.'));
    }
  }
  function move(delta){
    if(clock&&!failed)pauseAt(clock.step(currentTime(),delta));
  }
  function tick(){
    if(!playing)return;
    const t=currentTime();
    if(Math.abs(videos[0].currentTime-videos[1].currentTime)>.05){
      pauseAt(t,text('재생이 어긋나 같은 시점에서 멈췄습니다.','Playback drifted. Both clips paused at the same time.'));
      return;
    }
    if(clock.atEnd(t)||videos.some(v=>v.ended)){pauseAt(clock.last);return;}
    display(t);
    raf=requestAnimationFrame(tick);
  }
  async function toggle(){
    if(disposed||failed||!clock)return;
    if(playing){pauseAt(currentTime());return;}
    if(clock.atEnd(currentTime()))pauseAt(0);
    const id=++attempt;
    status.textContent='';
    setPlaying(true);
    // Monitor from the first play request, even when one decoder is still waiting.
    raf=requestAnimationFrame(tick);
    try{
      await Promise.all(videos.map(v=>v.play()));
    }catch{
      if(id===attempt)pauseAt(currentTime(),text('두 영상을 함께 재생할 수 없습니다.','Unable to play both videos.'));
    }
  }
  function fail(message=text('영상을 불러올 수 없습니다.','Could not load the videos.')){
    if(disposed||failed)return;
    failed=true;
    controls.forEach(el=>el.disabled=true);
    pauseAt(0,message);
    time.textContent='—';
    seek.removeAttribute('aria-valuetext');
  }
  function ready(){
    if(disposed||failed||clock||videos.some(v=>v.readyState<1))return;
    clock=pairedTimeline(videos.map((v,i)=>({duration:v.duration,fps:clips[i].fps})));
    if(!clock){fail();return;}
    seek.max=clock.last;
    name(prev,clock.fps?text('이전 프레임 (,)','Previous frame (,)'):'−0.1 s (,)');
    name(next,clock.fps?text('다음 프레임 (.)','Next frame (.)'):'+0.1 s (.)');
    controls.forEach(el=>el.disabled=false);
    pauseAt(startTime);
  }
  root.onkeydown=e=>{
    if(e.altKey||e.ctrlKey||e.metaKey||e.defaultPrevented)return;
    if(e.key===','||e.key==='ArrowLeft')move(-1);
    else if(e.key==='.'||e.key==='ArrowRight')move(1);
    else if(e.key===' '&&(e.target===seek||e.target===root))toggle();
    else return;
    e.preventDefault();
    e.stopPropagation();
  };
  controls.forEach(el=>el.disabled=true);
  status.textContent=text('영상 불러오는 중…','Loading videos…');
  videos.forEach((v,i)=>{
    v.onloadedmetadata=ready;
    v.onseeked=verifySeek;
    v.onerror=()=>fail(text('영상을 불러올 수 없습니다. ','Could not load video. ')+clips[i].label);
    // Native controls and dialogs can pause a video outside our transport.
    // Ignore queued pause events from earlier seeks once playback has resumed.
    v.onpause=()=>{
      if(playing&&v.paused&&!v.ended&&!disposed&&!failed)pauseAt(currentTime());
    };
    v.onended=()=>{if(playing&&v.ended){cancelAnimationFrame(raf);tick();}};
    v.src=clips[i].url;
  });
  function cleanup(){
    if(disposed)return;
    disposed=true;
    playing=false;
    ++attempt;
    cancelAnimationFrame(raf);
    videos.forEach(v=>{
      v.onloadedmetadata=v.onseeked=v.onerror=v.onpause=v.onended=v.onclick=null;
      v.pause();
      v.removeAttribute('src');
      v.load();
    });
    root.remove();
  }
  cleanup.currentTime=()=>clock&&!failed&&!disposed?currentTime():null;
  cleanup.pause=()=>{
    if(playing)pauseAt(currentTime());
    return cleanup.currentTime();
  };
  return cleanup;
}
