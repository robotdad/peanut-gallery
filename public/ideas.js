"use strict"

function offerIdea(grid,query){
  grid.innerHTML='<div class="empty offer"><h3>No GIF here yet. Let’s make one.</h3>'+
    (state.ideas?'<p>Press Enter to make this GIF.</p>':'')+
     '<button id="startIdea" class="primary">'+(state.ideas?"Make this GIF":"Find a scene")+'</button>' +
    '<button id="clearIdea">Clear search</button></div>'
  act($("#startIdea"),()=>maker(state.ideas?"Idea":"Library",{query},true))
  act($("#clearIdea"),()=>{$("#search").value="";draw();$("#search").focus()})
}
function showChoice(root,pick,mode){
  const block=document.createElement("div")
  block.className="cutNote stack"
  block.innerHTML='<b>'+esc(pick.title)+'</b><p>'+esc(pick.scene)+'</p>'+
    (pick.caption?'<strong>“'+esc(pick.caption)+'”</strong>':"")
  if(mode==="YouTube"){
    const url="https://www.youtube.com/results?search_query="+encodeURIComponent(pick.title+" "+pick.scene)
    block.innerHTML+='<a class="btn secondary" href="'+url+'" target="_blank" rel="noreferrer">Search YouTube ↗</a>'+
      '<small>Paste a permitted clip below. Your caption will come with it.</small>'
  }
  root.prepend(block)
}
async function stillFor(img,pick){
  try{
    const response=await api("still",{source:pick.source,kind:pick.kind,at:pick.start+.45},true)
    const blob=await response.blob()
    if(blob.size&&img.isConnected){
      const url=URL.createObjectURL(blob)
      img.onload=()=>{img.hidden=false;URL.revokeObjectURL(url)}
      img.onerror=()=>URL.revokeObjectURL(url)
      img.src=url
    }
  }catch{/* The timed dialogue is still useful without a thumbnail. */}
}
function showPitches(list,data,choose){
  list.replaceChildren()
  const line=(type,text)=>{
    const node=document.createElement(type)
    node.textContent=text
    list.append(node)
  }
  if(data.notice)line("p",data.notice)
  if(data.ready.length){
    line("p",data.creative?(data.ready.length>1?"Pick a scene, or mix a scene and caption by number.":"Try this cut, or tell me what to change."):"Pick any line to try it, or tell me which scene you want.")
  }
  function card(pick){
    const el=document.createElement("article"), ready=pick.start!=null
    el.className="pitch"
    el.innerHTML='<div class="pitchHead">'+(ready?'<img hidden class="still" alt="">':"")+
      '<div><b>'+(ready?(data.ready.indexOf(pick)+1)+". ":"")+esc(pick.label||pick.title)+'</b>'+
      (ready?'<small>'+stamp(pick.start)+' · '+(pick.end-pick.start).toFixed(1)+' sec</small><p>“'+esc(pick.quote)+'”</p>':
        '<p>'+esc(pick.scene)+'</p>')+'</div></div>'
    if(!pick.source){
      const info=document.createElement("small")
      info.textContent=pick.ambiguous?"A few titles could fit. Choose one below.":"Still looking for this scene. You can use a video link."
      el.append(info)
    }
    if(data.creative){
      const reason=document.createElement("p")
      reason.textContent=pick.scene
      el.append(reason)
    }
    const choices=[...pick.captions]
    const recommendedOriginal=data.creative&&choices.includes(pick.quote)
    if(data.creative&&ready&&!recommendedOriginal)choices.push(pick.quote)
    else if(!data.creative&&(ready||!choices.length))choices.push("")
    for(const caption of choices){
      const btn=document.createElement("button")
      btn.className="secondary pitchChoice"
      const recommended=data.creative&&caption===pick.captions[0]
      btn.textContent=(recommended?"Caption "+(data.ready.indexOf(pick)+1)+" · ":"")+(data.creative&&caption===pick.quote?"Keep the original line":data.creative&&!caption?"Play without text":caption||(ready?"Use the original line":"Choose a clip"))
      act(btn,()=>choose({...pick,caption,silent:data.creative?!caption:pick.silent}))
      el.append(btn)
    }
    list.append(el)
    if(ready)stillFor(el.querySelector(".still"),pick)
  }
  data.ready.forEach(card)
  if(data.leads.length){
    line("h3","Possible scenes")
    line("p","Found the source. The exact moment still needs locating.")
    data.leads.forEach(card)
  }
  if(data.missing.length){
    line("h3","Bring your own clip")
    line("p","Pick a caption to take with you.")
    data.missing.forEach(card)
  }
  if(!data.ready.length&&!data.leads.length&&!data.missing.length){
    line("h3","No cut found yet")
    line("p","Try a few words of dialogue, a different description or a YouTube link.")
    const btn=document.createElement("button")
    btn.className="secondary"
    btn.textContent="Use YouTube"
    act(btn,()=>choose(null))
    list.append(btn)
  }

}
