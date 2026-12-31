// The shared ID can only group tabs for revocation. Only this tab holds its
// server-issued token. Never restore a reviewer from a name or a browser ID.
const ROOT='/api/reviewer-session';
const BROWSER='simasset-review-browser', TOKEN='simasset-review-token', SIGNAL='simasset-review-changed';
const WARNING=5*60_000;
const manual=Object.freeze({});
const randomId=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('');

export function canReviseRun(writer,row){
  return Boolean(writer && (writer.reviewer_id??null)===(row.reviewer_id??null));
}

// A refresh must not silently rebase another tab's unsaved work on a newer row.
// An explicit null means the draft started before the first judgment.
export function revisionBase(writer,draft,field,latest){
  return writer.reviewer_id && Object.hasOwn(draft,field)?draft[field]:latest??null;
}

export class ReviewerSession {
  writer=null; // null = browsing, manual = legacy form, otherwise an immutable selection per form
  reviewers=[];
  busy=false;
  deadline=Infinity;
  lastTouch=0;
  pendingSaves=new Set();
  constructor(request,{changed,warn,failed,includeQueues=false},host=window){
    this.includeQueues=includeQueues;
    this.request=request;
    this.changed=changed;
    this.warn=warn;
    this.failed=failed;
    this.host=host;
  }
  get enabled(){return this.writer!==manual;}

  headers(writer=this.writer){
    if(writer===manual)return {};
    return {'X-Reviewer-Browser':this.browser,...(writer?.token?{'X-Reviewer-Session':writer.token}:{})};
  }

  async open(){
    const host=this.host;
    let token,previousBrowser;
    try{
      previousBrowser=this.browser=host.localStorage.getItem(BROWSER);
      // Only a departing page hands off its selection. A live opener's
      // sessionStorage can be cloned into a new tab, so keep it empty otherwise.
      token=host.sessionStorage.getItem(TOKEN);
      host.sessionStorage.removeItem(TOKEN);
      if(host.opener && host.performance?.getEntriesByType('navigation')[0]?.type!=='reload')token=null;
    }catch{/* The legacy form still works with storage blocked. */}
    const url=this.includeQueues&&this.browser&&token?ROOT+'?include_queues=true':ROOT;
    const info=await this.request(url,{headers:this.browser&&token?this.headers({token}):{}});
    if(info.enabled===false){this.writer=manual;return;}
    this.reviewers=info.reviewers;
    try{
      // Another tab might have initialized the shared ID during the GET.
      if(!host.localStorage.getItem(BROWSER))host.localStorage.setItem(BROWSER,randomId());
      this.browser=host.localStorage.getItem(BROWSER);
      if(!this.browser)throw Error();
    }catch{throw Error('브라우저 저장소를 사용할 수 없어 조회만 가능합니다.');}
    if(info.session && token && previousBrowser===this.browser){
      this.use(info.session,token);
      if(this.includeQueues && info.queues)this.initialQueues={writer:this.writer,data:info.queues};
    }
    else if(token)this.failed('평가자를 다시 선택해주세요.');
    host.addEventListener('pagehide',()=>{
      try{
        if(this.writer)host.sessionStorage.setItem(TOKEN,this.writer.token);
      }catch{/* A new selection will be required. */}
    });
    host.addEventListener('pageshow',e=>{
      if(e.persisted){
        try{host.sessionStorage.removeItem(TOKEN);}catch{}
        this.check();
      }
    });
    host.addEventListener('focus',()=>this.check());
    host.addEventListener('storage',e=>{
      if(e.key===SIGNAL)this.check();
      if((e.key===BROWSER || e.key===null) && e.newValue!==this.browser){
        this.browser=e.newValue;
        if(this.writer)this.lost();
        else this.changed();
      }
    });
    for(const event of ['pointerdown','keydown','input','wheel']){
      host.addEventListener(event,e=>{
        if(e.isTrusted && Date.now()-this.lastTouch>=30_000)this.check(true);
      },{passive:true});
    }
  }

  schedule(seconds){
    this.host.clearTimeout(this.timer);
    this.deadline=seconds===null?Infinity:Date.now()+seconds*1000;
    const tick=()=>{
      const left=this.deadline-Date.now();
      if(left<=0){this.lost();return;}
      this.warn(left<=WARNING);
      if(Number.isFinite(left))this.timer=this.host.setTimeout(tick,left>WARNING?left-WARNING:left);
    };
    tick();
  }

  use(session,token){
    this.writer=session?Object.freeze({reviewer_id:session.reviewer_id,name:session.name,token}):null;
    this.lastTouch=Date.now();
    this.schedule(session?.expires_in??null);
  }

  lost(){
    if(!this.writer || !this.enabled)return;
    this.use(null);
    this.changed();
    this.failed('평가 세션이 종료되었거나 변경되었습니다. 평가자를 다시 선택해주세요.');
  }

  async check(touch=false){
    const writer=this.writer;
    if(!writer?.token || this.busy)return;
    if(Date.now()>=this.deadline){this.lost();return;}
    if(touch)this.lastTouch=Date.now();
    const sequence=this.latestCheck=Symbol();
    try{
      const result=await this.request(touch?ROOT+'/activity':ROOT,{method:touch?'POST':'GET',headers:this.headers(writer)});
      if(this.busy || this.writer!==writer || this.latestCheck!==sequence)return;
      if(!touch)this.reviewers=result.reviewers??[];
      const session=touch?result:result.session;
      if(session?.reviewer_id!==writer.reviewer_id){this.lost();return;}
      this.schedule(session.expires_in);
    }catch(error){
      if(this.busy || this.writer!==writer || this.latestCheck!==sequence)return;
      if(error.status===403)this.lost();
      else this.failed('평가 세션을 확인할 수 없습니다. 연결을 확인해주세요.');
    }
  }

  async change(id,confirmDiscard){
    if(this.busy || !this.enabled || !this.browser || !confirmDiscard())return false;
    const writer=this.writer;
    this.busy=true;
    try{
      const response=await this.request(ROOT,{
        method:id?'POST':'DELETE',headers:{...this.headers(writer),'Content-Type':'application/json'},
        body:id?JSON.stringify({reviewer_id:id}):undefined
      });
      if(this.writer!==writer)return false;
      this.use(response.session,response.token);
      try{this.host.localStorage.setItem(SIGNAL,randomId());}catch{/* The server also checks every write. */}
      this.changed();
      return true;
    }catch(error){
      if(error.status===403 && writer)this.lost();
      else this.failed(error.message);
      return false;
    }finally{this.busy=false;}
  }

  checkWriter(writer){
    if(!writer || writer!==this.writer)return false;
    if(Date.now()<this.deadline)return true;
    this.lost();
    return false;
  }

  async save(writer,path,data){
    if(!this.checkWriter(writer) || this.busy || this.pendingSaves.has(path))return null;
    this.pendingSaves.add(path);
    try{
      const body=Object.hasOwn(data,'reviewer')
        ?{...data,reviewer:writer.name??data.reviewer.trim()}:data;
      const saved=await this.request(path,{method:'POST',headers:{...this.headers(writer),'Content-Type':'application/json'},
        body:JSON.stringify(body)});
      // A delayed timer must not let a response from an expired writer reach the form.
      if(!this.checkWriter(writer))return null;
      if(writer===manual){
        try{this.host.localStorage.setItem('simasset-reviewer',data.reviewer.trim());}catch{}
      }else this.check();
      return writer===this.writer?saved:null;
    }catch(error){
      if(!this.checkWriter(writer))return null;
      if(error.status===403 && writer!==manual){this.lost();return null;}
      throw error;
    }finally{
      this.pendingSaves.delete(path);
    }
  }
}
