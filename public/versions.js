"use strict"

// Render only assistant replies. Never load images or accept HTML from a message.
const chatMarkdown=markdownit({html:false,breaks:true}).disable("image")
chatMarkdown.validateLink=url=>/^https:\/\//i.test(url) && URL.canParse(url)
chatMarkdown.renderer.rules.link_open=(tokens,index,options,env,renderer)=>{
  tokens[index].attrSet("target","_blank")
  tokens[index].attrSet("rel","noopener noreferrer")
  return renderer.renderToken(tokens,index,options)
}

function makeVersion(original,draft={original}){
  show("Edit GIF",'<div id="source"></div>',"conversation")
  return gifChat($("#source"),draft)
}

function gifChat(root,draft,run=false){
  const $=selector=>root.querySelector(selector)
  const original=draft.original
  draft.id??=uuid()
  drafts.get(draft.id)?.dispose?.()
  let previewURL=null
  const entry={draft,root,phase:"Draft",dispose:()=>{if(previewURL)URL.revokeObjectURL(previewURL)}}
  drafts.set(draft.id,entry)
  selectedDraft=draft.id
  document.querySelector(".draftBar").hidden=false
  updateDraftList()
  const alive=()=>drafts.get(draft.id)===entry
  const provider=state.ideas
  const service={codex:"ChatGPT via Amplifier Agent","openai-chatgpt":"ChatGPT",gemini:"Gemini"}[provider]
  const log=draft.log??=[], takes=draft.takes??=[]
  const pending=draft.followups??=[]
  const latest=()=>takes.at(-1)
  root.innerHTML='<div class="chatFeed" role="log" aria-label="GIF conversation">'+
    '<div id="messages"></div><div id="examples"></div><div id="pitches"></div>'+
    '<div id="currentTake" hidden><div class="take"><small id="takeName"></small>'+
    '<button id="manual">Adjust timing or text</button><button id="undo" hidden>Undo</button></div>'+
    '<small hidden class="cutNote">The original lettering is baked in. I can trim this GIF or add a caption.</small>'+
    '<div class="preview"><img id="sample" alt="Current GIF"></div>'+
    '<details id="transcript" hidden><summary>Add a video transcript</summary><label>Timestamped YouTube transcript <input type="file" accept=".txt,text/plain"></label><small role="status"></small></details></div>'+
    '<div id="reply"></div><p id="editProgress" role="status" hidden></p></div>'+
    '<div id="followups" aria-live="polite" hidden></div>'+
    '<div class="composer">'+
    (!original&&service&&!log.length?'<h2 class="intro">What’s the bit?</h2>':"")+
    '<div class="writeMessage">'+
    '<textarea rows="2" maxlength="600" enterkeyhint="send" aria-label="Message Peanut Gallery" id="'+(original?"instruction":"idea")+'"></textarea>'+
    '<button class="primary" aria-label="Send message" id="'+(original?"revise":"pitch")+'">'+icon("send")+'</button></div>'+
    '<div id="keepTake" hidden>'+saveOptions()+
    '<label class="continueLabel"><input type="checkbox" id="keepEditing">Keep working here after saving</label></div>'+
    '<small id="savedTake" role="status" hidden></small>'+
    (!original?'<details class="sourceOptions"><summary>Choose a clip yourself</summary><button id="findTitle">Find a title</button><button id="attachClip">Use a video link</button></details>':'')+
    '</div>'
  const input=root.querySelector("textarea"), send=$(".writeMessage button"), feed=$(".chatFeed")
  const messages=$("#messages"), examples=$("#examples"), list=$("#pitches"), reply=$("#reply")
  const progress=$("#editProgress"), sample=$("#sample"), undo=$("#undo")
  const transcript=$("#transcript")
  transcript.querySelector("input").onchange=async event=>{
    const file=event.target.files[0],take=latest()
    if(!file||take?.source.kind!=="youtube")return
    const status=transcript.querySelector("small")
    try{
      if(file.size>500000)throw Error("Choose a transcript smaller than 500 KB.")
      const result=await api("clip-transcript",{source:take.source.source,transcript:await file.text()})
      status.textContent=result.cues+" timed cues ready for chat."
    }catch(error){status.textContent=error.message}
    event.target.value=""
  }
  let busy=false, takingNotes=false, request=uuid()
  const bottom=()=>{feed.scrollTop=feed.scrollHeight}
  entry.reveal=()=>{
    if(root.isConnected&&latest()?.blob){
      requestAnimationFrame(()=>{if(root.isConnected)bottom()})
    }
  }
  function bubble(text,mine=false,target=messages){
    const msg=document.createElement("div")
    msg.className="chatLine"+(mine?" me":"")
    if(mine)msg.textContent=text
    else msg.innerHTML=chatMarkdown.render(text)
    target.append(msg)
  }
  function say(text,mine=false){
    root.querySelector(".intro")?.remove()
    log.push({text,mine})
    bubble(text,mine)
    bottom()
  }
  function button(parent,text,fn){
    const el=document.createElement("button")
    el.className="secondary"
    el.textContent=text
    parent.append(el)
    act(el,fn)
    return el
  }
  function status(text){
    progress.hidden=!text
    progress.textContent=text
    if(text)bottom()
  }
  const kept=button($("#currentTake .take"),"Previous preview",()=>{
    takes.push(draft.kept)
    draft.unresolved=null
    display()
    controls()
    bottom()
  })
  function showPending(){
    const panel=$("#followups")
    panel.hidden=!pending.length
    panel.replaceChildren()
    if(!pending.length)return
    const label=document.createElement("small")
    label.textContent=busy?"Up next in this draft":"Waiting to send"
    panel.append(label)
    for(const [index,text] of pending.entries()){
      const row=document.createElement("div")
      const words=document.createElement("span")
      words.textContent=text
      row.append(words)
      const remove=document.createElement("button")
      remove.textContent="Remove"
      remove.onclick=()=>{pending.splice(index,1);controls();storeDrafts(draft.id)}
      row.append(remove)
      panel.append(row)
    }
    if(!busy)button(panel,"Send next",sendNext)
  }
  function sendNext(){
    if(!busy&&alive()&&pending.length)submit(pending.shift())
  }
  const stay=$("#keepEditing"), savedTake=$("#savedTake")
  stay.onchange=()=>{draft.keepEditing=stay.checked;storeDrafts(draft.id)}
  function controls(){
    for(const el of root.querySelectorAll("input,button,textarea")){
      if(el!==input&&el!==send)el.disabled=busy
    }

    const hideSave=busy||pending.length>0||!latest()?.blob||!!input.value.trim()
    $("#keepTake").hidden=hideSave||!!latest()?.saved
    savedTake.hidden=hideSave||!latest()?.saved
    savedTake.textContent=latest()?.saved||""
    stay.checked=draft.keepEditing??(draft.results?.ready?.length>1)
    $("#manual").hidden=!latest()
    undo.hidden=takes.length<2
    kept.hidden=!draft.kept||latest()===draft.kept
    input.disabled=!service||(busy&&!takingNotes)
    send.disabled=input.disabled||!input.value.trim()
    showPending()
    input.placeholder=!service?"Chat offline":takingNotes?"Add a thought to this GIF…":latest()||original?"Tell me what to change…":log.length>1?"Tell me more…":"A line you remember, a scene, or a joke…"
  }
  async function work(fn,retry,allowFollowups=false,persist=true){
    if(busy)return
    busy=true
    takingNotes=allowFollowups
    let finished=false
    // A reopened draft can already contain a waiting note from another device.
    // Only auto-send notes queued here while the preview was opening.
    const opening=!!draft.recover&&!persist
    const autoSend=allowFollowups&&(!opening||!pending.length)
    entry.phase=opening?"Opening":"Cooking"
    updateDraftList()
    controls()
    const wait=setTimeout(()=>{
      if(alive()&&progress.textContent==="Rendering the loop…")
        status("Still making your GIF…")
    },15000)
    reply.replaceChildren()
    try{await fn();finished=true}
    catch(e){
      if(alive()){
        const failure=document.createElement("p")
        failure.className="chatStatus"
        failure.setAttribute("role","alert")
        failure.textContent=e.message
        entry.phase="Needs attention"
        reply.append(failure)
        if(retry)button(reply,"Try again",retry)
      }
    }finally{
      clearTimeout(wait)
      busy=false
      takingNotes=false
      if(alive()){
        if(entry.phase==="Cooking"||entry.phase==="Opening")entry.phase=latest()?.blob?"Ready":"Your turn"
        updateDraftList()
        if(persist)storeDrafts(draft.id)
        status("")
        controls()
        bottom()
        if(finished&&autoSend&&pending.length)sendNext()
        else if(root.isConnected&&matchMedia("(pointer:fine)").matches)input.focus({preventScroll:true})
      }
    }
  }
  function display(){
    if(previewURL)URL.revokeObjectURL(previewURL)
    previewURL=null
    const take=latest()
    transcript.hidden=take?.source.kind!=="youtube"
    $("#currentTake").hidden=!take&&!original
    if(!take&&!original)return
    if(take?.blob)previewURL=URL.createObjectURL(take.blob)
    sample.src=previewURL||"/g/"+original.id
    sample.alt=take?.cut.caption||take?.cut.lines.map(l=>l.text).join(" ")||take?.title||original.title
    sample.onload=()=>{if(alive())bottom()}
    $("#takeName").textContent=take?.blob?take.label+" · "+(take.cut.end-take.cut.start).toFixed(2)+"s cut":"Original · "+original.title
    $(".cutNote").hidden=!take?.source.flattened
    resetSave()
    request=uuid()
  }
  function payload({source,cut,title,request:takeRequest}){
    return {...cut,kind:source.kind,source:source.source,track:source.track||null,
      title,request_id:takeRequest||request,parent:original?.id}
  }
  let turnTrace=null
  function reportPreview(outcome){
    if(turnTrace)api("preview-status",{trace_id:turnTrace,outcome}).catch(()=>{})
    turnTrace=null
  }
  async function render(take,answer){
    status("Rendering the loop…")
    const words=take.cut.caption||take.cut.lines.map(l=>l.text).join(" ")
    const title=original?take.title:(words||take.label).slice(0,70)
    const preview={...take,title,request:uuid()}
    const response=await api("preview",payload(preview),true)
    const blob=await response.blob()
    if(!alive())return
    if(original&&take.source.source!==takes[0].source.source)draft.separate=true
    const previous=latest()
    if(previous?.blob?.size===blob.size){
      const a=new Uint8Array(await blob.arrayBuffer())
      const b=new Uint8Array(await previous.blob.arrayBuffer())
      if(a.every((byte,i)=>byte===b[i])){
        reportPreview("identical")
        throw Error("That edit produced the same GIF. Your previous preview is still here.")
      }
    }
    if(!alive())return
    takes.push({...preview,blob,previewId:response.headers.get("X-Preview-Id")})
    if(takes.length>7)takes.splice(1,1)
    draft.suggestions=null
    display()
    try{
      await sample.decode()
      await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))
    }catch(error){
      if(alive()){takes.pop();display()}
      throw Error("The new preview could not be displayed.")
    }
    if(alive())reportPreview("displayed")
    if(alive()&&answer)say(answer)
  }
  function options(data){
    list.replaceChildren()
    const details=document.createElement("details")
    const summary=document.createElement("summary")
    summary.textContent=data.ready.length?"Scenes & captions · "+data.ready.length+" ready":"Scene ideas"
    details.append(summary)
    const cards=document.createElement("div")
    details.append(cards)
    list.append(details)
    details.open=true
    showPitches(cards,data,pick=>work(async()=>{
      if(pick)say(pick.caption||pick.label||pick.title,true)
      await choose(pick)
    },null,true))
  }
  async function choose(pick,answer=""){
    draft.choice=pick
    if(!pick?.source&&!root.isConnected)return
    if(!pick?.source)return maker(pick?.ambiguous?"Library":"YouTube",draft)
    status("Opening the footage…")
    const {kind,source:id,label,caption=""}=pick
    const info=await api("details",{kind,source:id})
    if(!alive())return
    const source={...info,kind,source:id,flattened:false}
    let start=pick.start,end=pick.end, quote=pick.quote||""
    if(start==null&&kind!=="youtube"){
      status("Checking dialogue in the source…")
      for(const track of info.tracks.filter(t=>t.kind==="text").slice(0,3)){
        if(!pick.clue)break
        const {hits}=await api("quote",{kind,source:id,query:pick.clue,track:track.id})
        if(!alive())return
        if(!hits.length)continue
        start=Math.max(0,hits[0].start-.35)
        end=Math.min(start+12,hits[0].end+.55)
        source.track=track.id
        quote=hits[0].text
        break
      }
      if(start==null){
        status("No verified moment in "+label+".")
        draft.unresolved=pick
        return
      }
    }
    start=start??0
    end=Math.min(end??3,Math.floor(info.duration*1000)/1000)
    const title=(caption||pick.quote||label).slice(0,70)
    const cut={start,end,surface_plan:pick.surface_plan||null,caption:pick.silent||pick.lines?.length?"":caption||quote.slice(0,100)||"",position:pick.position||"bottom",placement:pick.placement,lines:pick.lines||[],subtitles:false}
    draft.unresolved=null
    await render({source,cut,title,label},answer)
  }
  async function present(data,answer=""){
    draft.suggestions=null
    list.replaceChildren()
    draft.results=data
    draft.choice=draft.unresolved=null
    options(data)
    if(data.creative){
      if(answer)say(answer)
      return
    }
    if(data.ready.length){
      const first=data.ready[0]
      await choose({...first,caption:first.captions[0]||""},answer)
    }else if(data.leads.length){
      const pick=data.leads[0]
      await choose({...pick,caption:pick.captions[0]||""})
    }else{
      status("No verified clip selected.")
    }
  }
  function back(){
    if(takes.length<2)return
    takes.pop()
    draft.suggestions=null

    display()
  }
  function submit(query,retrying=false){
    if(!query||busy)return
    return work(async()=>{
      examples.replaceChildren()
      draft.last=query
      const take=latest()
      const prior=retrying?log.slice(0,-1):log
      const history=prior.slice(-10).map(m=>(m.mine?"User: ":"Editor: ")+m.text.slice(0,600))
      const ready=draft.results?.ready||[]
      const scenes=ready.map((p,i)=>[i+1,p.label,p.quote,...p.captions].join(" · ").slice(0,260))
      if(!retrying)say(query,true)
      updateDraftList();storeDrafts(draft.id)
      status(take?"Working on your cut…":"Thinking up a scene…")
      const body={query,provider,history,scenes,unresolved:draft.unresolved?.label?.slice(0,180)||""}
      if(draft.results?.creative)body.options=ready.map(p=>({label:p.label.slice(0,300),quote:p.quote,caption:p.captions[0]}))
      if(take){
        const {kind,source,duration,flattened}=take.source
        Object.assign(body,{cut:take.cut,media:{kind,source},duration,flattened})
      }
      let result
      do{
        result=await api("chat"+(original?"/"+original.id:""),body)
        if(!result.waiting)break
        status("Waiting for a free editor…")
        await new Promise(resolve=>setTimeout(resolve,1500+Math.random()*500))
      }while(alive())
      if(!alive())return
      if(result.separate&&original){draft.separate=true;resetSave()}
      if(result.undo){back();if(result.reply)say(result.reply);return}
      if(result.mix){
        const {scene,caption}=result.mix
        const pick=ready[scene-1]
        return choose({...pick,silent:caption>0&&!ready[caption-1].captions[0],caption:caption?ready[caption-1].captions[0]:""},result.reply)
      }
      if(result.reply&&!result.cut&&!result.matches){
        if(take){
          const note=document.createElement("small")
          note.className="chatStatus"
          note.textContent="Preview unchanged"
          messages.append(note)
        }
        say(result.reply)
      }
      if(result.matches||take&&result.cut){
        turnTrace=result.trace_id
        try{
          if(result.matches)return await present(result.matches,result.reply)
          await render({...take,saved:null,cut:result.cut},result.reply||"")
          if(alive()&&!draft.results?.creative)list.replaceChildren()
        }catch(error){reportPreview("preview_error");throw error}
        finally{turnTrace=null}
      }
    },()=>submit(query,true),true)
  }
  send.onclick=()=>{
    const query=input.value.trim()
    if(!query||input.disabled)return
    input.value=""
    draft.typed=""
    if(busy||pending.length){
      pending.push(query)
      storeDrafts(draft.id)
      controls()
    }else submit(query)
    if(root.isConnected)input.focus({preventScroll:true})
  }
  input.oninput=()=>{draft.typed=input.value;storeDrafts(draft.id);resetSave();controls();bottom()}
  input.onkeydown=e=>{
    if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();send.click()}
  }
  act(undo,()=>{reply.replaceChildren();back();controls();bottom()})
  const resetSave=bindSaving(original,draft,options=>work(async()=>{
    status("Saving your GIF…")
    const take=latest(), keep=stay.checked
    const saved=await saveGif({...payload(take),...options},take,keep)
    if(!keep)return forgetDraft(draft.id)
    if(!alive())return
    take.saved=saved?.shared?"Saved to Family.":"Saved to Mine."
    if(state.workstation&&!saved?.mine_only)take.saved="Saved to All GIFs."
    draft.separate=true
    resetSave()
    if(draft.results)options(draft.results)
  }))
  act($("#manual"),()=>{
    const {cut,source,blob,title}=latest()
    return edit(source.kind,source.source,original?.title||title,{...source,...cut},original||null,draft,blob)
  })
  for(const item of log)bubble(item.text,item.mine)
  if(!service){
    const offline=document.createElement("p")
    offline.className="chatStatus"
    offline.textContent="Chat is unavailable right now."
    reply.append(offline)
  }
  if(!service&&!original)$(".sourceOptions").open=true
  if(!original)act($("#attachClip"),()=>maker("YouTube",draft))
  if(!original)act($("#findTitle"),()=>maker("Library",draft))
  if(!original&&!log.length)input.value=draft.query||""
  if(draft.typed)input.value=draft.typed
  if(draft.results)options(draft.results)
  display()
  controls()
  function showInterrupted(){
    if(!draft.interrupted)return
    delete draft.interrupted
    const note=document.createElement("p")
    note.textContent="This request started in another tab or session. You can retry it here if it didn’t finish there."
    reply.append(note)
    button(reply,"Try again",()=>submit(draft.last,true))
  }
  if(draft.recover){
    const take=draft.recover
    return work(async()=>{
      if(original&&!takes.length)takes.push({...take,blob:null})
      await render(take)
      delete draft.recover
      showInterrupted()
    },null,true,false)
  }
  if(draft.interrupted){
    showInterrupted()
  }
  if(original&&!latest())return work(async()=>{
    status("Opening the original…")
    const source=await api("remix/"+original.id,{})
    if(!alive())return
    if(!service)return edit(source.kind,source.source,original.title,source,original)
    const {start,end,caption,position,placement,lines,subtitles,surface_plan}=source
    takes.push({cut:{start,end,caption,position,placement,lines,subtitles,surface_plan},source,title:nextTitle(original.title),label:original.title})
    display()
  },null,true)
  if(draft.pending){
    const pick=draft.pending
    draft.pending=null
    return work(()=>choose(pick),null,true)
  }
  if(run&&service)send.click()
  else if(root.isConnected&&matchMedia("(pointer:fine)").matches)input.focus()
  bottom()
}
