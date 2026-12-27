import {firstClip} from './view-model.mjs';

// A preview is identified by an exact run, never by a display name or asset alias.
export function coverRuns(runs,namespace=''){
  const groups=new Map();
  for(const run of runs){
    if(!run.videos || (namespace&&run.source_namespace!==namespace))continue;
    if(!groups.has(run.variant_id))groups.set(run.variant_id,[]);
    groups.get(run.variant_id).push(run);
  }
  return new Map([...groups].map(([id,group])=>[id,firstClip(group)]));
}

export function visualClip(detail,run){
  if(detail?.run_id!==run.run_id || (detail.variant_id&&detail.variant_id!==run.variant_id))return;
  return detail.artifacts?.find(a=>a.artifact_type==='video'&&a.filename==='clip_visual.mp4')?.artifact_id;
}

export function decodeFrame(id){
  return new Promise((resolve,reject)=>{
    const video=document.createElement('video');
    video.muted=true;video.playsInline=true;video.preload='auto';
    const timer=setTimeout(()=>finish(),12000);
    function finish(frame){
      clearTimeout(timer);
      video.onloadeddata=video.onerror=null;
      video.removeAttribute('src');video.load();
      if(frame)resolve(frame);else reject(new Error('Frame unavailable'));
    }
    video.onerror=()=>finish();
    video.onloadeddata=()=>{
      const canvas=document.createElement('canvas');
      const ratio=Math.min(1,960/Math.max(video.videoWidth,video.videoHeight));
      canvas.width=Math.max(1,Math.round(ratio*video.videoWidth));
      canvas.height=Math.max(1,Math.round(ratio*video.videoHeight));
      try{canvas.getContext('2d').drawImage(video,0,0,canvas.width,canvas.height);}
      catch{return finish();}
      finish(canvas);
    };
    video.src='/api/artifacts/'+id;
  });
}

// Coalesce list and heading requests. Limit network loads and active decoders even
// during fast scrolling. Only small thumbnail canvases remain in the list itself.
export function frameQueue(load,limit=2,capacity=8){
  const cache=new Map(),jobs=new Map();
  let active=0;
  function pump(){
    while(active<limit){
      const waiting=[...jobs.values()].filter(job=>!job.running);
      const job=waiting.find(j=>j.priority)||waiting[0];
      if(!job)return;
      const id=job.run.run_id;
      if(!job.targets.some(t=>t.visible())){jobs.delete(id);continue;}
      active++;job.running=true;
      load(job.run).catch(()=>null).then(frame=>{
        jobs.delete(id);active--;
        if(frame){
          cache.set(id,frame);
          if(cache.size>capacity)cache.delete(cache.keys().next().value);
        }
        pump();
        for(const target of job.targets)if(target.visible())target.paint(frame);
      });
    }
  }
  return (run,target,priority=false)=>{
    const id=run.run_id;
    if(cache.has(id)){target.paint(cache.get(id));return;}
    if(!jobs.has(id))jobs.set(id,{run,targets:[]});
    const job=jobs.get(id);
    job.priority ||= priority;
    if(!job.targets.includes(target))job.targets.push(target);
    pump();
  };
}
