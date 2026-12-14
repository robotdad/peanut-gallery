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
  const hint=service?service+" may receive messages, editable captions and timing. Frames stay local.":
    "Local mode · Search by dialogue, describe a shot to cut, or say Caption it “Nope!”"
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
    '<small>'+hint+'</small>'+(service?'<button id="localIdea" aria-pressed="false">Use local only</button>':"")+'</div>'
  const input=root.querySelector("textarea"), send=$(".writeMessage button"), feed=$(".chatFeed")
  const messages=$("#messages"), examples=$("#examples"), list=$("#pitches"), reply=$("#reply")
  const progress=$("#editProgress"), sample=$("#sample"), undo=$("#undo")
  const local=$("#localIdea")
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
    input.placeholder=latest()||original?"Tell me what to change…":!provider||draft.local?"Movie, show or line of dialogue…":log.length>1?"Tell me more…":"Describe the GIF you want…"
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
        say("I found "+label+" but couldn’t place that scene. Quote a line in quotation marks or ask for another idea.")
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
  async function search(query,history,service,fresh=false){
    const previous=draft.results
    const previousIdeas=[...(previous?.ready||[]),...(previous?.leads||[]),...(previous?.missing||[])]
    const avoided=new Set([latest()?.cut.caption,...previousIdeas.flatMap(p=>p.captions)].filter(Boolean)
      .map(c=>c.trim().toLowerCase()))
    const failed=draft.unresolved
    if(fresh){
      draft.unresolved=null
      draft.suggestions=null
      list.replaceChildren()
      if(service){
        const context="Previous attempts to avoid. Change the joke and premise, not just the wording. "+JSON.stringify({
          captions:[...avoided].slice(0,6),unavailable:failed?.label})
        history=[...history.slice(-5),context.slice(0,600)]
      }
    }
    status("Looking for a scene that fits…")
    const data=await api("ideas",{query,history,provider:service})
    if(!alive())return
    if(fresh){
      const rejected=query.match(/(?:don[’']?t|stop|quit|no more)\s+(?:keep\s+)?(?:doing\s+|using\s+|repeating\s+)?(.+?)(?:\s+over and over|\s+again|[.!?]|$)/i)?.[1]?.toLowerCase()
      for(const group of ["ready","leads","missing"]){
        data[group]=data[group].filter(p=>{
          if(failed?.source && p.source===failed.source && p.start==null)return false
          const lines=p.captions.filter(c=>!avoided.has(c.trim().toLowerCase())&&(!rejected||!c.toLowerCase().includes(rejected)))
          if(!lines.length&&p.captions.length)return false
          p.captions=lines
          return true
        })
      }
    }
    if(fresh&&!data.ready.length&&!data.leads.length&&!data.missing.length){
      draft.results=null
      say(service?"I couldn’t find a different match. Try another angle or a line of dialogue.":
        "Local search needs a movie, show or a few words of dialogue."+(latest()?" Your previous take is still here.":""))
      return
    }
    draft.results=data
    draft.choice=draft.unresolved=null
    if(data.notice)say(data.notice)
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
    draft.history=[...(draft.history||[]),"Caption options:\n"+summary].slice(-6)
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
      const service=draft.local?null:provider
      const history=service?(draft.history||[]).slice(-6):[]
      if(service)draft.history=[...history,query].slice(-6)
      say(query,true)
      if(/^undo[.!]?$/i.test(query))return back()
      const literalEdit=/^(?:please )?(?:caption|recaption|change the (?:caption|text)|replace|write|set (?:the )?(?:caption|text)|say)\b/i.test(query)
      if(!literalEdit&&/\b(?:look|search|check|read|see|find out)\b.{0,35}\b(?:bluesky|bsky|twitter|reddit|online|the web)\b/i.test(query)){
        say(service?"I can’t read live posts here. Paste the relevant text or tell me the joke in a sentence and I’ll pitch scenes around it.":
          "I can’t read live posts here. Local search can match a title or dialogue. You can caption the clip once you have a match.")
        draft.needsContext=true
        return
      }
      if(draft.needsContext&&!literalEdit){
        draft.needsContext=false
        return search(query,history,service,true)
      }
      const take=latest()
      if(literalEdit&&take){
        draft.needsContext=false
        draft.unresolved=null
      }
      if(original){
        // Only the user's own save intent can change the default. Quoted captions
        // and provider replies never authorize a change of audience or a save.
        const intent=query.match(/^(?:please\s+)?(?:(?:save|keep)(?: this| it)? as (?:a )?(?:new|separate)(?: one| gif| version| copy)?|keep both|keep the original(?: gif)?|(?:make|create)(?: this| it)? (?:a )?(?:new|separate) (?:one|gif|copy|version))(?=$|[.,!:;\s])/i)
        if(intent&&!/^\s+(?:caption|text|line|timing|words|subtitles)\b/i.test(query.slice(intent[0].length))){
          draft.separate=true
          resetSave()
          query=query.slice(intent[0].length).replace(/^[.,!:;\s-]*(?:and\s+)?/i,"")
          if(!query){
            say(take?.blob?"I’ll keep both. Choose Save as new when you’re ready.":"I’ll keep the original. What should change in the new one?")
            return
          }
        }
      }
      const ready=draft.results?.ready||[]
      const number=query.match(/^(?:(?:try|show me|use|go with|let.s (?:do|try))\s+)?(?:the )?(?:(scene|option|caption|number)\s*)?#?(first|second|third|fourth|fifth|[1-5])(?: (?:one|scene|caption|option))?[.!]?$/i)
      if(number){
        const n=Number(number[2])||["","first","second","third","fourth","fifth"].indexOf(number[2].toLowerCase())
        const line=draft.suggestions?.[n-1]
        if(take&&line&&!/scene/i.test(query)){
          const cut={...take.cut,caption:line,subtitles:false,lines:[]}
          return render({...take,cut},"Here’s “"+line+"”")
        }
        if(ready[n-1])return choose({...ready[n-1],caption:ready[n-1].captions[0]||""})
      }
      if(/^((show me|try|use) )?(another|next|different) (one|scene|clip)[.!]?$/i.test(query)){
        const next=ready.find(p=>!takes.some(t=>t.source.source===p.source))
        if(next)return choose({...next,caption:next.captions[0]||""})
      }
      const keep=take?.blob && /^(?:no[, ]+)?(?:please )?(?:keep|save) (?:that|this|it|the one|the first|the current)\b/i.test(query)
      if(keep){
        draft.kept=take
        say("I’ll keep this take in the chat. Use Save GIF to put it in the gallery before closing.")
      }
      const fresh=/\b(?:new|another|different|other|more|fresh) (?:ideas?|ones?|gifs?|scenes?|jokes?|clips?|angles?|suggestions?)\b|\b(?:don[’']?t keep|stop repeating|over and over|instead of that|try again)\b/i.test(query)
      if(keep&&!fresh&&!/\b(?:find|need|but|however|suggest|want|now)\b/i.test(query))return
      const clue=query.match(/^(?:(?:the )?(?:line|quote|dialogue)(?: is| was)?[: ,]+|["“])(.+?)["”]?$/i)
      if(draft.unresolved&&clue)return choose({...draft.unresolved,clue:clue[1].slice(0,200)})
      if(draft.unresolved||keep||fresh&&!literalEdit)return search(query,history,service,true)
      if(!take||/^(?:find|search for|look for|new gif|different scene|another scene)\b/i.test(query))
        return search(query,history,service)
      status("Working on that edit…")
      const {kind,source,duration,flattened}=take.source
      const result=await api("revise"+(original?"/"+original.id:""),{
        query,provider:service,history,cut:take.cut,media:{kind,source},duration,flattened})
      if(!alive())return
      if(result.search)return search(result.search,history,service)
      if(result.suggestions?.length)return suggestions(result.suggestions)
      if(result.question){say(result.question);return}
      const text=result.caption||result.lines.map(l=>l.text).join(" / ")
      const timing=result.start!==take.cut.start||result.end!==take.cut.end
      const answer=timing?"I adjusted the cut. How’s this?":text?"Here’s the new take. “"+text+"”":"Here’s the clean loop."
      await render({...take,cut:result},answer)
    })
  }
  act(send,()=>submit(input.value.trim()))
  input.oninput=()=>{resetSave();controls();bottom()}
  input.onkeydown=e=>{
    if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();send.click()}
  }
  act(undo,()=>{reply.replaceChildren();back();controls();bottom()})
  if(local){
    function mode(){
      local.setAttribute("aria-pressed",String(!!draft.local))
      local.textContent=draft.local?"Use "+service:"Use local only"
      $(".composer small").textContent=draft.local?"Local only · Captions, trims, shot matching and library search.":hint
    }
    act(local,()=>{draft.local=!draft.local;draft.history=[];mode()})
    mode()
  }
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
  if(!log.length)say(original?(service?"What should change? I can cut a shot, rewrite a line or give you caption ideas.":
    "What should change? Try a new caption, a trim or a shot to cut."):
    service?"What’s the bit? Tell me what happened or describe a scene. I’ll find a clip and try a caption.":
    "Give me a title or a few words of dialogue. Once we have a cut, tell me what the caption should say.")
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
    input.disabled=false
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
  if(run)send.click()
  else if(matchMedia("(pointer:fine)").matches)input.focus()
  bottom()
}
