// Start the public card request before the full gallery dependency graph is ready.
export const cards=document.getElementById('inventory')
  ?fetch('/api/catalog?cards=true',{cache:'no-store'}).then(response=>{
    if(!response.ok)throw Error('inventory');
    return response.json();
  }).catch(()=>null):null;
