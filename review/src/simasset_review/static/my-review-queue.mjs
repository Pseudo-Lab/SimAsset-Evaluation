export class MyReviewQueue {
  #ticket=0;
  rounds=[];

  reset(){
    this.#ticket++;
    this.rounds=[];this.sharedAvailable=undefined;
  }

  async refresh(session,request,includeShared=false){
    const writer=session.writer;
    const ticket=++this.#ticket;
    if(!writer?.reviewer_id || !session.checkWriter(writer))return false;
    const current=()=>ticket===this.#ticket && session.checkWriter(writer);
    try{
      const initial=session.initialQueues;
      delete session.initialQueues;
      const data=includeShared&&initial?.writer===writer?initial.data:await request('/api/my-review-queue'+(includeShared?'?include_shared=true':''),{headers:session.headers(writer)});
      if(!current())return false;
      this.rounds=data.rounds;
      this.sharedAvailable=data.shared_available;
      return true;
    }catch(error){
      if(!current())return false;
      if(error.status===403){session.lost();return false;}
      throw error;
    }
  }
}

export function roundProgress(round){
  const files=round?.files??[];
  const submitted=files.filter(file=>file.submitted).length;
  return {total:files.length,submitted,pending:files.length-submitted};
}

export function filterMyReviews(round,filter){
  const files=round?.files??[];
  if(filter==='submitted')return files.filter(file=>file.submitted);
  if(filter==='pending')return files.filter(file=>!file.submitted);
  return files;
}

export function nextPendingReview(round,currentId){
  const files=round?.files??[];
  const index=files.findIndex(file=>file.variant_id===currentId);
  return [...files.slice(index+1),...files.slice(0,Math.max(0,index))].find(file=>!file.submitted);
}

export function takeMyReviewPreference(storage,key,writer){
  try{
    const saved=JSON.parse(storage.getItem(key));
    storage.removeItem(key);
    if(writer?.reviewer_id && saved?.owner===writer.reviewer_id)return saved;
  }catch{/* Optional preference. */}
}
