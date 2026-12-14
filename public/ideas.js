"use strict"

function ideaHint(){
  const service={codex:"ChatGPT via Codex","openai-chatgpt":"ChatGPT",gemini:"Gemini"}[state.ideas]
  return service?"Chat with "+service+". Footage stays local.":
    "Chat is offline. You can still search the library."
}
function ideaButton(){
  return state.ideas?icon("chat")+"Start a GIF chat":"Search the library"
}
function offerIdea(grid,query){
  grid.innerHTML='<div class="empty offer"><h3>No GIF here yet. Let’s make one.</h3>'+
    (state.ideas?'<p>Try this as a scene, a quote or a joke. No movie title needed.</p>':'')+
    '<button id="startIdea" class="primary">'+ideaButton()+'</button>'+
    '<button id="clearIdea">Clear search</button><small>'+ideaHint()+'</small></div>'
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
    line("p","Pick any line to try it, or tell me which scene you want.")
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
      info.textContent=pick.ambiguous?"Several possible files. Choose a source below.":"No matching title in the local index. Try a permitted YouTube clip."
      el.append(info)
    }
    const choices=[...pick.captions]
    if(ready||!choices.length)choices.push("")
    for(const caption of choices){
      const btn=document.createElement("button")
      btn.className="secondary pitchChoice"
      btn.textContent=caption||(ready?"Use the original line":"Choose a clip")
      act(btn,()=>choose({...pick,caption}))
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
  line("small","Searched titles and "+data.indexed+" local subtitle files."+(data.partial?" Some folders were skipped.":""))
}
