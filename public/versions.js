"use strict"

function makeVersion(original,draft={original}){
  show("Make a version",'<div id="source"></div>',"conversation")
  return gifChat($("#source"),draft)
}

function gifChat(root,draft,run=false){
  const original=draft.original, current=view
  const alive=()=>view===current&&root.isConnected
  const provider=state.ideas
  const service={codex:"ChatGPT via Codex","openai-chatgpt":"ChatGPT",gemini:"Gemini"}[provider]
  const log=draft.log??=[], takes=draft.takes??=[]
  const latest=()=>takes.at(-1)
  const hint=service?service+" receives messages, scene labels, captions and timing. Video stays here.":
    "The gallery administrator can check the host sign-in."
  root.innerHTML='<div class="chatFeed" role="log" aria-label="GIF conversation">'+
    '<div id="messages"></div><div id="examples"></div><div id="pitches"></div>'+
    '<div id="currentTake" hidden><div class="take"><small id="takeName"></small>'+
    '<button id="manual">Fine-tune manually</button><button id="undo" hidden>Undo</button></div>'+
    '<small hidden class="cutNote">The original lettering is baked in. I can trim this GIF or add a caption.</small>'+
    '<div class="preview"><img id="sample" alt="Current GIF"></div></div>'+
    '<div id="reply"></div><p id="editProgress" role="status" hidden></p></div>'+
    '<div class="composer"><div class="writeMessage">'+
    '<textarea rows="2" maxlength="600" enterkeyhint="send" aria-label="Message Peanut Gallery" id="'+(original?"instruction":"idea")+'"></textarea>'+
    '<button class="primary" aria-label="Send message" id="'+(original?"revise":"pitch")+'">'+icon("send")+'</button></div>'+
    '<div id="keepTake" hidden>'+saveOptions()+'</div>'+
    '<small>'+hint+'</small></div>'
  const input=root.querySelector("textarea"), send=$(".writeMessage button"), feed=$(".chatFeed")
  const messages=$("#messages"), examples=$("#examples"), list=$("#pitches"), reply=$("#reply")
  const progress=$("#editProgress"), sample=$("#sample"), undo=$("#undo")
  let busy=false, request=uuid()
  const bottom=()=>{feed.scrollTop=feed.scrollHeight}
  function bubble(text,mine=false,target=messages){
    const msg=document.createElement("div")
    msg.className="chatLine"+(mine?" me":"")
    msg.textContent=text
    target.append(msg)
  }
  function say(text,mine=false){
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
  const kept=button($("#currentTake .take"),"Kept take",()=>{
    takes.push(draft.kept)
    draft.unresolved=null
    display()
    controls()
    bottom()
  })
  function controls(){
    for(const el of root.querySelectorAll("input,button,textarea"))el.disabled=busy
    for(const el of $$(".tabs button"))el.disabled=busy
    $("#keepTake").hidden=busy||!latest()?.blob||!!input.value.trim()
    $("#manual").hidden=!latest()
    undo.hidden=takes.length<2
    kept.hidden=!draft.kept||latest()===draft.kept
    input.disabled=send.disabled=busy||!service
    input.placeholder=!service?"Chat offline":latest()||original?"Tell me what to change…":log.length>1?"Tell me more…":"Describe the GIF you want…"
  }
  async function work(fn){
    if(busy)return
    busy=true
    controls()
    const wait=setTimeout(()=>{
      if(alive()&&progress.textContent==="Rendering the loop…")
        status("Still rendering. Outtake checks the full source the first time it opens a movie.")
    },15000)
    reply.replaceChildren()
    try{await fn()}
    catch(e){
      if(alive()){
        bubble(e.message,false,reply)
        if(draft.last)button(reply,"Try again",()=>{input.value=draft.last;send.click()})
      }
    }finally{
      clearTimeout(wait)
      busy=false
      if(alive()){
        status("")
        controls()
        bottom()
        if(matchMedia("(pointer:fine)").matches)input.focus({preventScroll:true})
      }
    }
  }
  function display(){
    if(previewURL)URL.revokeObjectURL(previewURL)
    previewURL=null
    const take=latest()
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
  function payload({source,cut,title}){
    return {...cut,kind:source.kind,source:source.source,track:source.track||null,
      title,request_id:request,parent:original?.id}
  }
  async function render(take,answer){
    status("Rendering the loop…")
    const response=await api("preview",payload(take),true)
    const blob=await response.blob()
    if(!alive())return
    const words=take.cut.caption||take.cut.lines.map(l=>l.text).join(" ")
    const title=original?take.title:(words||take.label).slice(0,70)
    if(original&&take.source.source!==takes[0].source.source)draft.separate=true
    takes.push({...take,blob,title})
    if(takes.length>7)takes.splice(1,1)
    draft.suggestions=null
    say(answer)
    display()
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
    details.open=!data.ready.length
    showPitches(cards,data,pick=>work(async()=>{
      details.open=false
      if(pick)say(pick.caption||pick.label||pick.title,true)
      await choose(pick)
    }))
  }
  async function choose(pick){
    draft.choice=pick
    if(!pick?.source)return maker(pick?.ambiguous?"Library":"YouTube",draft)
    status("Opening the footage…")
    const {kind,source:id,label,caption=""}=pick
    const info=await api("details",{kind,source:id})
    if(!alive())return
    const source={...info,kind,source:id,flattened:false}
    let start=pick.start,end=pick.end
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
        break
      }
      if(start==null){
        say("I found "+label+" but couldn’t place that scene. Do you remember any dialogue, or should we try another idea?")
        draft.unresolved=pick
        return
      }
    }
    start=start??0
    end=Math.min(end??3,Math.floor(info.duration*1000)/1000)
    const title=(caption||pick.quote||label).slice(0,70)
    const cut={start,end,caption:caption||pick.quote?.slice(0,100)||"",position:"bottom",lines:[],subtitles:false}
    draft.unresolved=null
    await render({source,cut,title,label},"Here’s my cut of "+label+". "+(cut.caption?"“"+cut.caption+"”":""))
  }
  async function present(data){
    draft.suggestions=null
    list.replaceChildren()
    draft.results=data
    draft.choice=draft.unresolved=null
    options(data)
    if(data.ready.length){
      const n=data.ready.length
      say(n===1?"I found a match. I’ll try it now.":"I found "+n+" matches. I’ll try the first. You can ask for another.")
      const first=data.ready[0]
      await choose({...first,caption:first.captions[0]||""})
    }else if(data.leads.length){
      const pick=data.leads[0]
      await choose({...pick,caption:pick.captions[0]||""})
    }else{
      say(data.missing.length?"I couldn’t find that scene here. Try another idea or bring a permitted YouTube clip.":
        "No matches yet. Try a line of dialogue or another idea.")
    }
  }
  function suggestions(items){
    draft.suggestions=items
    const summary=items.map((s,i)=>(i+1)+". "+s).join("\n")
    log.push({text:summary,mine:false})
    draft.pendingSummary=summary
    bubble("Pick a caption or tell me what to change.",false,reply)
    for(const [i,text] of items.entries())button(reply,(i+1)+". "+text,()=>submit("Use caption "+(i+1)))
  }
  function back(){
    if(takes.length<2)return say("You’re at the first take.")
    takes.pop()
    draft.suggestions=null
    say("Back to the previous take.")
    display()
  }
  function submit(query){
    if(!query||busy)return
    return work(async()=>{
      examples.replaceChildren()
      input.value=""
      if(draft.pendingSummary){
        bubble(draft.pendingSummary)
        draft.pendingSummary=null
      }
      draft.last=query
      const take=latest()
      const history=log.slice(-10).map(m=>(m.mine?"User: ":"Editor: ")+m.text.slice(0,600))
      const ready=draft.results?.ready||[]
      const scenes=ready.map((p,i)=>[i+1,p.label,p.quote,...p.captions].join(" · ").slice(0,260))
      say(query,true)
      status(take?"Working on your cut…":"Thinking up a scene…")
      const body={query,provider,history,scenes,unresolved:draft.unresolved?.label?.slice(0,180)||""}
      if(take){
        const {kind,source,duration,flattened}=take.source
        Object.assign(body,{cut:take.cut,media:{kind,source},duration,flattened})
      }
      const result=await api("chat"+(original?"/"+original.id:""),body)
      if(!alive())return
      if(result.separate&&original){draft.separate=true;resetSave()}
      if(result.pin&&take?.blob){
        draft.kept=take
        say("I’ll keep that take in this chat. Save it before you leave.")
      }
      if(result.question)return say(result.question)
      if(result.undo)return back()
      if(result.reply&&!result.cut)say(result.reply)
      if(result.matches)return present(result.matches)
      if(result.suggestions?.length)return suggestions(result.suggestions)
      if(result.scene){
        const pick=ready[result.scene-1]
        if(!pick)return say("That scene isn’t in this list. Which one should I try?")
        return choose({...pick,caption:pick.captions[0]||""})
      }
      if(take&&result.cut){
        const cut=result.cut
        const text=cut.caption||cut.lines.map(l=>l.text).join(" / ")
        await render({...take,cut},result.reply||(text?"Here’s the new take. “"+text+"”":"Here’s the clean loop."))
      }else if(result.separate&&!result.reply)say("I’ll keep the original. What should we change?")
    })
  }
  act(send,()=>submit(input.value.trim()))
  input.oninput=()=>{resetSave();controls();bottom()}
  input.onkeydown=e=>{
    if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();send.click()}
  }
  act(undo,()=>{reply.replaceChildren();back();controls();bottom()})
  const resetSave=bindSaving(original,draft,options=>work(async()=>{
    status("Saving your GIF…")
    await saveGif({...payload(latest()),...options})
  }))
  act($("#manual"),()=>{
    const {cut,source,blob,title}=latest()
    return edit(source.kind,source.source,original?.title||title,{...source,...cut},original||null,draft,blob)
  })
  for(const item of log)bubble(item.text,item.mine)
  draft.pendingSummary=null
  if(!service)bubble(original?"Chat is offline. Fine-tune manually is still available.":"Chat is offline. You can still find a clip in Library or import one from YouTube.")
  if(!log.length&&service)say(original?"What should change? I can cut a shot, rewrite a line or give you caption ideas.":
    "What’s the bit? Tell me what happened or describe a scene. I’ll find a clip and try a caption.")
  if(!original&&log.length===1){
    for(const example of (service?["IT won’t let me install packages","Kirk screaming Khan, but make it Patch!!!"]:[])){
      button(examples,example,()=>{input.value=example;input.focus();controls()})
    }
    input.value=draft.query||""
  }
  if(draft.results)options(draft.results)
  display()
  controls()
  if(original&&!latest())return work(async()=>{
    status("Opening the original…")
    input.disabled=!service
    const source=await api("remix/"+original.id,{})
    if(!alive())return
    const {start,end,caption,position,lines,subtitles}=source
    takes.push({cut:{start,end,caption,position,lines,subtitles},source,title:nextTitle(original.title),label:original.title})
    display()
  })
  if(draft.pending){
    const pick=draft.pending
    draft.pending=null
    return work(()=>choose(pick))
  }
  if(run&&service)send.click()
  else if(matchMedia("(pointer:fine)").matches)input.focus()
  bottom()
}
