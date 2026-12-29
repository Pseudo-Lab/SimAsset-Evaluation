// Pan is a fraction of the distance to each edge, shared across paired views.
// The source is object-fit: contain. Do not pan into letterbox bars.
export function limits(w,h,vw,vh,zoom){
  const fit=vw&&vh?Math.min(w/vw,h/vh):0;
  return [Math.max(0,(vw*fit*zoom-w)/2),Math.max(0,(vh*fit*zoom-h)/2)];
}
export function shift(start,delta,limit){
  return limit?Math.max(-1,Math.min(1,start+delta/limit)):0;
}

export function videoView(videos){
  const tools=document.createElement('div');
  tools.className='video-view-tools';
  let zoom=1,x=0,y=0;
  const bounds=v=>limits(v.clientWidth,v.clientHeight,v.videoWidth,v.videoHeight,zoom);
  function draw(){
    for(const v of videos){
      const [dx,dy]=bounds(v);
      v.style.transform=zoom===1?'':`translate(${x*dx}px,${y*dy}px) scale(${zoom})`;
      v.classList.toggle('magnified',zoom>1);
    }
    minus.disabled=zoom===1;
    plus.disabled=zoom===6;
    reset.textContent=zoom*100+'%';
  }
  function scale(value){
    zoom=Math.max(1,Math.min(6,value));
    if(zoom===1)x=y=0;
    draw();
  }
  function action(text,ko,en,fn){
    const b=document.createElement('button');
    b.type='button';b.textContent=text;
    b.title=document.documentElement.lang==='en'?en:ko;
    b.setAttribute('aria-label',b.title);b.onclick=fn;tools.append(b);
    return b;
  }
  const minus=action('−','영상 축소','Zoom out',()=>scale(zoom-.5));
  const reset=action('100%','원본 배율로 복귀','Reset zoom and position',()=>scale(1));
  const plus=action('+','영상 확대','Zoom in',()=>scale(zoom+.5));
  const observer=new ResizeObserver(()=>draw());
  for(const v of videos){
    const frame=document.createElement('div');
    frame.className='video-viewport';v.replaceWith(frame);frame.append(v);
    v.draggable=false;
    let drag=null,moved=false;
    v.addEventListener('pointerdown',e=>{
      moved=false;
      if(zoom===1||e.button!==0||!e.isPrimary||v.controls)return;
      drag={id:e.pointerId,left:e.clientX,top:e.clientY,x,y};
      v.setPointerCapture(e.pointerId);
    });
    v.addEventListener('pointermove',e=>{
      if(drag?.id!==e.pointerId)return;
      const dx=e.clientX-drag.left,dy=e.clientY-drag.top;
      if(!moved&&Math.hypot(dx,dy)<3)return;
      moved=true;
      const [w,h]=bounds(v);
      x=shift(drag.x,dx,w);y=shift(drag.y,dy,h);draw();
    });
    v.addEventListener('lostpointercapture',()=>{drag=null;});
    v.addEventListener('click',e=>{
      if(moved){e.stopImmediatePropagation();moved=false;}
    },true);
    v.addEventListener('loadedmetadata',draw);
    // A native full-screen player or fallback controls must stay unobstructed.
    v.addEventListener('fullscreenchange',()=>scale(1));
    observer.observe(frame);
  }
  tools.addEventListener('keydown',e=>{
    const arrows={ArrowUp:[0,.1],ArrowDown:[0,-.1],ArrowLeft:[.1,0],ArrowRight:[-.1,0]};
    if(!Object.hasOwn(arrows,e.key)||zoom===1)return;
    e.preventDefault();e.stopPropagation();
    const [dx,dy]=arrows[e.key];x=shift(x,dx,1);y=shift(y,dy,1);draw();
  });
  draw();
  return tools;
}
