"use strict"
const $ = selector => document.querySelector(selector)
const $$ = selector => [...document.querySelectorAll(selector)]
const icons = {
  chat:"M4 4h16q2 0 2 2v10q0 2-2 2H9l-6 4V6q0-2 1-2ZM8 9h9M8 13h5",
  send:"M12 20V4m-7 7 7-7 7 7",
  edit:"M4 16 16 4q2-2 4 0t0 4L8 20l-5 1zM14 6l4 4M4 16l4 4",
  share:"M12 15V2m-5 5 5-5 5 5M6 10H5q-2 0-2 2v8q0 2 2 2h14q2 0 2-2v-8q0-2-2-2h-1",
  copy:"M10 8h9q2 0 2 2v10q0 2-2 2h-9q-2 0-2-2V10q0-2 2-2ZM15 5V4q0-2-2-2H5Q3 2 3 4v10q0 2 2 2",
  dice:"M5 3h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2V5q0-2 2-2ZM7 7h.2M17 7h.2M12 12h.2M7 17h.2M17 17h.2",
  plus:"M12 5v14M5 12h14", close:"M6 6l12 12M18 6L6 18",
  user:"M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0M4 21a8 7 0 0 1 16 0",
  grid:"M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  search:"M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0M16 16l5 5",
  family:"M13 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0M2 21v-1a7 6 0 0 1 14 0v1M16 4q6 4 0 8M18 15q4 1 4 6",
  heart:"M12 21C8 18 2 14 2 8.7 2 3 9 2 12 7c3-5 10-4 10 1.7 0 5.3-6 9.3-10 12.3Z",
  sort:"M8 20V4L4 8M16 4v16l4-4", down:"M6 9l6 6 6-6",
  pause:"M8 5v14M16 5v14", play:"M6 4l13 8-13 8z",
  download:"M12 3v12l-5-5m5 5 5-5M3 15v3q0 3 3 3h12q3 0 3-3v-3",
  lock:"M5 11h14v10H5zM8 11V7a4 4 0 0 1 8 0v4M12 15v2",
  wand:"M3 18 15 6l3 3L6 21zM11 10l3 3M5 3v5M2.5 5.5h5M19 15v6M16 18h6M19 2v3M17.5 3.5h3"
}
function icon(name) {
  return '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="'+icons[name]+'"/></svg>'
}
$$("[data-icon]").forEach(el=>el.innerHTML=icon(el.dataset.icon))
const esc = value => String(value).replace(/[<>&"']/g,v=>"&#"+v.charCodeAt(0)+";")
const modal=$("#modal"), inside=$("#inside"), studio=$("#studio"), expand=$("#expand")
let state={items:[]}, tab="all", paused=false
let previewURL, view=0, timer

function message(text){
  const box=modal.open||!studio.hidden?$("#error"):$("#notice")
  box.textContent=text
  box.hidden=false
  if(modal.open||!studio.hidden)box.scrollIntoView({block:"nearest"})
  else{
    clearTimeout(timer)
    timer=setTimeout(()=>box.hidden=true,4100)
  }
}
function act(el, fn) {
  el.onclick=async event=>{
    event.preventDefault()
    if(el.disabled)return
    const version=view
    el.disabled=true
    $("#error").hidden=true
    try{await fn(event)}
    catch(e){if(version===view)message(e.message)}
    finally{el.disabled=false}
  }
}
async function api(path, data, binary=false) {
  const res=await fetch("/api/"+path,data===undefined?{}:{
    method:"POST",headers:{"Content-Type":"application/json","X-Troop":"1"},body:JSON.stringify(data)
  })
  if(!res.ok){
    if(res.status===401 && (state.hosted || path==="gallery")){
      location.replace("/login")
      throw Error("Please sign in again.")
    }
    const json=await res.json().catch(()=>({}))
    throw Error(json.detail || "The server couldn't finish that. Please try again.")
  }
  return binary?res:res.json()
}
function clean(){
  view++
  if(previewURL) URL.revokeObjectURL(previewURL)
  previewURL=null
}
let galleryY=0
function setExpanded(expanded){
  studio.classList.toggle("expanded",expanded)
  expand.textContent=expanded?"Restore":"Expand"
  expand.setAttribute("aria-pressed",String(expanded))
}
expand.onclick=()=>setExpanded(!studio.classList.contains("expanded"))
// Each conversation owns its DOM and its in-flight request, even while another is visible.
const drafts=new Map()
let selectedDraft=null, draftOwner=null
let draftSync=null
function rememberSync(sync){
  try{sessionStorage.setItem("pg-sync:"+sync.owner,JSON.stringify({versions:sync.versions,pending:sync.pending}))}catch{}
}
function snapshot(entry){
  const {draft,phase}=entry
  const take=draft.takes?.at(-1)
  return {draft:{...draft,takes:[],kept:null},phase,preview:take?.blob?{...take,blob:undefined}:draft.recover||null}
}
function restoreEntry({draft,phase,preview}){
  if(preview)draft.recover=preview
  if(phase==="Opening")phase="Ready"
  if(phase==="Cooking"&&draft.last)draft.interrupted=true
  drafts.set(draft.id,{draft,phase:draft.interrupted?"Interrupted":phase})
}
function storeDrafts(id){
  if(!draftSync||!id)return
  const sync=draftSync
  const value=drafts.has(id)?snapshot(drafts.get(id)):null
  sync.pending[id]=JSON.parse(JSON.stringify(value))
  try{sessionStorage.setItem("pg-drafts:"+sync.owner,JSON.stringify([...drafts.values()].map(snapshot)))}catch{}
  rememberSync(sync)
  clearTimeout(sync.timer)
  sync.timer=setTimeout(()=>flushDrafts(sync),250)
}
async function flushDrafts(sync){
  if(sync!==draftSync||sync.running)return
  sync.running=true
  try{
    for(const id of Object.keys(sync.pending)){
      const value=sync.pending[id]
      const revision=sync.versions[id]||0
      const body=JSON.stringify({id,revision,owner:sync.owner,snapshot:value})
      const response=await fetch("/api/drafts",{method:"POST",headers:{"Content-Type":"application/json","X-Troop":"1"},
        body,keepalive:new Blob([body]).size<60000})
      if(sync!==draftSync)return
      if(response.status===409){
        const entry=drafts.get(id)
        if(entry&&sync.pending[id]){
          // Keep concurrent work as a separate private draft on the account.
          const fork=uuid()
          entry.draft.id=fork
          drafts.delete(id)
          drafts.set(fork,entry)
          if(selectedDraft===id)selectedDraft=fork
          sync.pending[fork]=snapshot(entry)
          updateDraftList()
          message("This draft changed on another device. Both versions are in Your drafts.")
        }
        delete sync.pending[id]
        delete sync.versions[id]
      }else{
        if(!response.ok)throw Error("Draft sync unavailable")
        sync.versions[id]=(await response.json()).revision
      }
      if(sync.pending[id]===value)delete sync.pending[id]
      rememberSync(sync)
    }
  }catch{
    if(sync===draftSync){
      message("Draft is on this device. Trying to sync again…")
      sync.timer=setTimeout(()=>flushDrafts(sync),5000)
    }
    return
  }finally{sync.running=false}
  if(Object.keys(sync.pending).length)void flushDrafts(sync)
}
async function restoreDrafts(owner){
  if(owner!==draftOwner){
    for(const entry of drafts.values())entry.dispose?.()
    drafts.clear()
    selectedDraft=null
    draftOwner=owner
    draftSync=null
    if(owner){
      let saved=[],metadata={}
      try{
        saved=JSON.parse(sessionStorage.getItem("pg-drafts:"+owner)||"[]")
        metadata=JSON.parse(sessionStorage.getItem("pg-sync:"+owner)||"{}")
      }catch{}
      draftSync={owner,pending:metadata.pending||{},versions:metadata.versions||{}}
      for(const record of saved){
        if(!record.draft?.id)continue
        if(!(record.draft.id in draftSync.versions)&&!(record.draft.id in draftSync.pending))draftSync.pending[record.draft.id]=structuredClone(record)
        restoreEntry(record)
      }
    }
  }
  const sync=draftSync
  if(sync){
    await flushDrafts(sync)
    const rows=await api("drafts")
    if(sync!==draftSync)return
    const present=new Set(rows.map(row=>row.id))
    for(const {id,revision,snapshot:record} of rows){
      const existing=drafts.get(id)
      if(id in sync.pending||["Cooking","Opening"].includes(existing?.phase)||existing?.root?.isConnected)continue
      if(existing&&sync.versions[id]===revision)continue
      existing?.dispose?.()
      restoreEntry(record)
      sync.versions[id]=revision
    }
    for(const [id,entry] of drafts){
      if(!present.has(id)&&!(id in sync.pending)&&sync.versions[id]&&!entry.root?.isConnected&&!["Cooking","Opening"].includes(entry.phase)){
        entry.dispose?.()
        drafts.delete(id)
      }
    }
    try{sessionStorage.setItem("pg-drafts:"+owner,JSON.stringify([...drafts.values()].map(snapshot)))}catch{}
    rememberSync(sync)
  }
  if(!drafts.has(selectedDraft))selectedDraft=null
  updateDraftList()
}
function updateDraftList(){
  const select=$("#draftList")
  select.replaceChildren()
  for(const [id,{draft,phase}] of drafts){
    const name=draft.takes?.at(-1)?.title||draft.recover?.title||draft.log?.find(m=>m.mine)?.text||draft.original?.title||draft.typed||"New GIF"
    select.add(new Option(phase+" · "+name,id,false,id===selectedDraft))
  }
  $("#resumeDrafts").hidden=!drafts.size
  $("#resumeDrafts").textContent="Your drafts ("+drafts.size+")"
}
function openDraft(id){
  const entry=drafts.get(id)
  if(!entry)return
  if(!entry.root){
    if(entry.draft.original)return makeVersion(entry.draft.original,entry.draft)
    return maker("Idea",entry.draft)
  }
  show(entry.draft.original?"Edit GIF":"Make a GIF","","conversation")
  inside.append(entry.root)
  entry.reveal?.()
  selectedDraft=id
  $(".draftBar").hidden=false
  updateDraftList()
}
$("#newDraft").onclick=()=>{
  const active=drafts.get(selectedDraft)
  if(active?.root?.isConnected&&!active.draft.original&&!active.draft.typed&&!active.draft.log?.length){
    active.root.querySelector("textarea")?.focus()
    return
  }
  maker("Idea",{query:""})
}
$("#draftList").onchange=e=>openDraft(e.target.value)
$("#resumeDrafts").onclick=()=>openDraft(selectedDraft||drafts.keys().next().value)
function forgetDraft(id){
  drafts.get(id)?.dispose?.()
  drafts.delete(id)
  if(selectedDraft===id)selectedDraft=null
  updateDraftList()
  storeDrafts(id)
}
$("#closeDraft").onclick=()=>{
  if(!confirm("Discard this unsaved draft?"))return
  forgetDraft(selectedDraft)
  if(drafts.size)openDraft(drafts.keys().next().value)
  else closeStudio()
}
function leaveStudio(){
  if(studio.hidden)return
  clean()
  inside.replaceChildren()
  modal.append(inside,$("#error"))
  studio.hidden=true
  document.body.classList.remove("making")
  document.title="Peanut Gallery · Family GIFs"
  window.scrollTo(0,galleryY)
  $("#make").focus({preventScroll:true})
}
function closeStudio(){
  leaveStudio()
  if(history.state?.studio)history.back()
}
$("#galleryBack").onclick=closeStudio
window.addEventListener("popstate",()=>{
  if(!history.state?.studio)leaveStudio()
  else if(studio.hidden){
    if(drafts.size)openDraft(selectedDraft||drafts.keys().next().value)
    else maker()
  }
})
function show(title, content, type=""){
  $(".draftBar").hidden=true
  clean()
  $("#notice").hidden=true
  $("#error").hidden=true
  if(["conversation","ideas conversation","library","wide"].includes(type)){
    if(modal.open)modal.close()
    if(studio.hidden){
      galleryY=window.scrollY
      if(!history.state?.studio)history.pushState({studio:true},"","#make")
      studio.hidden=false
      document.body.classList.add("making")
      studio.append(inside,$("#error"))
    }
    document.title=title+" · Peanut Gallery"
    $("#studioTitle").textContent=title
    studio.className=type
    setExpanded(expand.getAttribute("aria-pressed")==="true")
    inside.innerHTML=content
    window.scrollTo(0,0)
    $("#galleryBack").focus({preventScroll:true})
    return
  }
  if(!studio.hidden)closeStudio()
  modal.className=type
  inside.innerHTML='<h2 id="heading">'+esc(title)+'</h2>'+content
  if(!modal.open)modal.showModal()
  modal.scrollTop=0
}
modal.onclose=()=>{if(studio.hidden&&!modal.open){clean();inside.replaceChildren()}}
$(".close").onclick=()=>modal.close()
function needsLogin(fn){
  return state.name?fn():account()
}
async function refresh(){
  const latest=await api("gallery")
  await restoreDrafts(latest.draft_owner)
  // Returning from Messages should not reload every animation.
  if(JSON.stringify(latest)===JSON.stringify(state))return
  state=latest

  const account=$("#account")
  $("#make").disabled=false
  account.hidden=state.workstation
  $('[data-tab="family"]').hidden=state.workstation
  account.textContent=state.name?Array.from(state.name)[0].toUpperCase():state.first?"Set up":"Sign in"
  account.title=state.name||"Account"
  account.className=state.name?"":"guest"
  draw()
}

// On phones, use the preview bytes for the share sheet. Calling share() after
// waiting for a second network request can lose the original tap on Safari.
const canSend=typeof navigator.share==="function"
const canCopy=!!(navigator.clipboard?.write && window.ClipboardItem?.supports?.("image/gif"))
const prepared=new Map()
// Keep a bounded history for quick reversals without holding the whole gallery.
const recent=new Map()
const fileTitle=i=>i.title.replace(/[^\p{L}\p{N} _-]+/gu,"").trim().slice(0,80)||"Reaction"
async function gifFile(i,signal){
  const res=await fetch("/g/"+i.id,{signal})
  if(!res.ok||res.headers.get("Content-Type")?.split(";")[0]!=="image/gif")
    throw Error("This GIF is unavailable. Refresh the gallery and try again.")
  return new File([await res.blob()],fileTitle(i)+".gif",{type:"image/gif"})
}
function release(id){
  recent.delete(id)
  const entry=prepared.get(id)
  if(!entry)return
  entry.controller.abort()
  if(entry.url)URL.revokeObjectURL(entry.url)
  prepared.delete(id)
}
const previews=(canSend||canCopy)&&window.IntersectionObserver?new IntersectionObserver(entries=>{
  for(const {target:img,isIntersecting} of entries){
    const i=img.item
    if(!img.isConnected)continue
    if(!isIntersecting){
      const entry=prepared.get(i.id)
      if(entry?.file)recent.set(i.id,img)
      else if(entry)release(i.id)
      continue
    }
    recent.delete(i.id)
    if(!prepared.has(i.id)){
      const entry={controller:new AbortController()}
      prepared.set(i.id,entry)
      gifFile(i,entry.controller.signal).then(file=>{
        if(entry.controller.signal.aborted)return
        entry.file=file
        entry.url=URL.createObjectURL(file)
        img.src=entry.url
      }).catch(()=>{
        if(!entry.controller.signal.aborted)img.src="/g/"+i.id
      })
    }
  }
  let bytes=0
  for(const [index,[id,img]] of [...recent].reverse().entries()){
    bytes+=prepared.get(id).file.size
    if(index<24&&bytes<=64*1024*1024)continue
    // Leave a small still in place while an older animation reloads.
    if(img.naturalWidth&&img.naturalHeight&&!img.still){
      const still=document.createElement("canvas")
      const scale=Math.min(1,192/Math.max(img.naturalWidth,img.naturalHeight))
      still.width=Math.max(1,Math.round(img.naturalWidth*scale))
      still.height=Math.max(1,Math.round(img.naturalHeight*scale))
      const ctx=still.getContext("2d")
      if(ctx){
        ctx.drawImage(img,0,0,still.width,still.height)
        still.className="poster"
        img.still=still
        img.before(still)
      }
    }
    img.classList.remove("loaded")
    img.removeAttribute("src")
    release(id)
  }
},{rootMargin:"300px 0px"}):null


const copyHelp="Nothing was copied. "+(canSend?"Tap Send GIF to choose a messaging app.":"Download the GIF, then attach it to your message.")
// Chromium can report canShare=true before its platform file-size check.
const largeShare=file=>file?.size>50*1024*1024
const sendHelp="This browser doesn’t offer sharing here. Download the GIF to attach it."
function bindTransfer(root,i,ready){
  const copy=root.querySelector(".copy")
  const transfer=root.querySelector(".transfer")
  const active=()=>root.isConnected&&(root!==inside || modal.open&&transfer?.isConnected)
  const send=root.querySelector(".send")
  function hint(text,file){
    if(!active())return
    if(root!==inside || file)focusGif(i,text,file)
    else{
      $("#transferHint").textContent=text
      $("#transferHint").hidden=false
    }
  }
  const smaller=root===inside?root.querySelector(".sendSmaller"):null
  let compact
  function refused(reason,file){
    if(!active())return
    const size=(file.size/1e6).toFixed(1)
    if(compact===file)return hint(reason+" Download the GIF to attach it.")
    const text=reason+" Try a smaller copy instead of the "+size+" MB original, or download it to attach."
    if(root!==inside)focusGif(i,text,file)
    else hint(text)
    inside.querySelector(".sendSmaller").hidden=false
    inside.querySelector(".moreActions").open=true
  }
  async function shareFile(file,existing){
    if(!active())return
    const payload={files:[file]}
    try{
      if(navigator.canShare&&!navigator.canShare(payload))
        return refused("Your browser can’t share this file.",file)
      await navigator.share(payload)
    }catch(e){
      if(e.name==="AbortError")return
      if(e.name==="InvalidStateError")return hint("Close the other share window and try again.")
      if(largeShare(file))return refused("This GIF may be too large to send.",file)
      if(!existing&&e.name==="NotAllowedError")return hint("Your GIF is ready. Tap Send GIF to choose an app.",file)
      refused(e.name==="NotAllowedError"?"Your browser blocked sharing this GIF.":"Couldn’t open the share menu.",file)
    }
  }
  if(smaller)act(smaller,async()=>{
    if(!compact){
      hint("Making a smaller copy. Your original stays as it is.")
      const response=await fetch("/g/"+i.id+"/small")
      if(!response.ok||response.headers.get("Content-Type")?.split(";")[0]!=="image/gif")
        return hint("Couldn’t make a smaller copy. Try again or download the original.")
      compact=new File([await response.blob()],fileTitle(i)+".gif",{type:"image/gif"})
      if(!active())return
      smaller.textContent="Send smaller GIF…"
      hint("Smaller GIF ready. Tap Send smaller GIF to choose an app.")
      if(!navigator.userActivation?.isActive)return
    }
    await shareFile(compact,true)
  })
  if(send)act(send,async()=>{
    if(state.file_copy&&root!==inside)return focusGif(i)
    if(!canSend)return hint(sendHelp)
    const existing=ready||prepared.get(i.id)?.file
    const file=existing||await gifFile(i)
    await shareFile(file,existing)
  })
  const saveVideo=root.querySelector(".saveVideo")
  if(saveVideo)act(saveVideo,async()=>{
    if(copy)copy.disabled=true
    hint("Preparing a silent MP4…")
    try{
      const response=await api("video/"+i.id,{},true)
      const video=await response.blob()
      if(!active())return
      if(video.type!=="video/mp4"||!video.size)throw Error("Couldn’t make an MP4. Save the GIF instead.")
      const link=document.createElement("a")
      link.href=URL.createObjectURL(video)
      link.download=fileTitle(i)+".mp4"
      link.click()
      setTimeout(()=>URL.revokeObjectURL(link.href),60000)
      hint("Downloading "+link.download)
    }catch(e){hint(e.message)}
    finally{if(copy)copy.disabled=false}
  })
  if(copy)act(copy,async()=>{
    if(state.file_copy){
      if(saveVideo)saveVideo.disabled=true
      try{
        const result=await api("copy/"+i.id,{})
        if(!result.copied)return hint(copyHelp)
        if(!active())return
        if(root===inside)hint("GIF copied.")
        else message("GIF copied.")
      }catch(e){hint(e.message)}
      finally{if(saveVideo)saveVideo.disabled=false}
      return
    }
    if(!canCopy)return hint(copyHelp)
    try{
      const data=ready||prepared.get(i.id)?.file||gifFile(i)
      await navigator.clipboard.write([new ClipboardItem({"image/gif":data})])
      if(root===inside)hint("GIF copied.")
      else message("GIF copied.")
    }catch{hint(copyHelp)}
  })
}
function draw(savedId=null){
  if(!state.items || state.workstation===undefined)return
  const shelf=tab==="hidden"||tab==="review"
  $('[data-tab="hidden"]').hidden=!shelf&&!state.items.some(i=>i.hidden)
  $$("nav [data-tab]").forEach(el=>el.setAttribute("aria-pressed",el.dataset.tab===(shelf?"hidden":tab)))
  $("#shelf").hidden=!shelf
  $("#shelfTitle").textContent=tab==="review"?"Delete review":"Hidden GIFs"
  $("#shelfText").textContent=tab==="review"?"Only hidden family GIFs with zero favorites appear here. Nothing is deleted automatically.":
    "Creators and admins can restore family GIFs. Anyone who favorited one can still find it in Favorites."
  $("#review").hidden=!state.owner
  $("#review").textContent=tab==="review"?"Back to hidden":"Delete review ("+state.items.filter(i=>i.review).length+")"
  $("#motion").innerHTML=paused?icon("play")+"Play all":icon("pause")+"Pause all"
  const normalize=value=>value.trim().toLowerCase().replace(/[’']/g,"").replace(/[^\p{L}\p{N}]+/gu," ").trim()
  const query=normalize($("#search").value)
  const items=state.items.filter(i=>(tab==="review"?i.review:tab==="hidden"?i.hidden:
    tab==="favorites"?i.favorite&&(!i.hidden||i.archived):!i.hidden&&(tab==="all"&&!i.mine_only||tab==="family"&&i.shared||tab==="mine"&&i.mine))
    && normalize([i.title,i.caption,i.by,i.keywords].join(" ")).includes(query))
  if($("#sort").value==="az") items.sort((a,b)=>a.title.localeCompare(b.title))
  if($("#sort").value==="old") items.reverse()
  const grid=$("#grid")
  previews?.disconnect()
  recent.clear()
  const keep=new Set(paused||!previews?[savedId]:items.map(i=>i.id))
  for(const [id,entry] of prepared)if(!keep.has(id)||!entry.file)release(id)
  $("#random").hidden=!state.workstation||shelf||items.length<2
  $("#random").onclick=()=>focusGif(items[Math.floor(Math.random()*items.length)])
  if(!items.length){
    if(query&&state.name&&!shelf){
      offerIdea(grid,$("#search").value.trim())
      return
    }
    const text=query?"Try another movie, quote or title.":state.first?"Choose a fresh password for this preview.":!state.name?"Sign in to browse private and shared GIFs.":{
      hidden:"The cutting room floor is spotless.",review:"No family cuts are waiting for deletion.",
      family:"Be the first to share a GIF with the family.",mine:"Start with a scene or a line you remember.",
      favorites:"Tap the heart on a GIF to pin it here.",all:"Somebody has to start it. Might as well be you."
    }[tab]
    const heading=query?"No matches":state.first?"Pull up a seat.":!state.name?"Welcome back":{
      all:"Suspiciously quiet in here.",family:"For once, nobody has an opinion.",mine:"No GIFs yet.",favorites:"Tough crowd.",
      hidden:"Nothing hidden.",review:"All clear."
    }[tab]
    grid.innerHTML='<div class="empty"><h3>'+heading+'</h3><p>'+text+'</p><button class="primary">'+
      (query?"Clear search":state.first?"Create test profile":!state.name?"Sign in":shelf||tab==="favorites"?"Browse GIFs":"Make a GIF")+'</button></div>'
    act($(".empty button"),()=>{
      if(query){$("#search").value="";draw()}
      else if(!state.name) account()
      else if(shelf||tab==="favorites"){tab="all";draw()}
      else maker()
    })
    return
  }
  grid.replaceChildren()
  for(const i of items){
    const tile=document.createElement("article")
    tile.className="export"
    const title=esc(i.title)
    const credit=i.example?'<button class="by film" title="Show all from '+esc(i.by)+'">'+esc(i.by)+'</button>':
      '<div class="by">'+(state.workstation?(i.mine_only?"Mine only":"Made here"):icon(i.shared?"family":"lock")+' '+(i.shared?"Family":"Private")+' · '+(i.mine?"You":esc(i.by)))+'</div>'
    tile.innerHTML='<div class="cover"><button class="tile" aria-label="Open '+title+'"><img alt="" loading="lazy"></button></div>'+
      '<div class="meta"><div class="credit"><button class="title">'+title+'</button>'+credit+'</div>'+
      '<button class="icon heart" title="Favorite" aria-label="Favorite '+title+'" aria-pressed="'+i.favorite+'">'+icon("heart")+'</button>'+
      '<button class="icon copy" title="Copy" aria-label="Copy '+title+'">'+icon("copy")+'</button>'+
      '<button class="icon send" title="Send GIF" aria-label="Send '+title+'">'+icon("share")+'<span class="sendLabel">Send</span></button></div>'
    bindTransfer(tile,i)
    if(i.example)act(tile.querySelector(".film"),()=>{tab="all";$("#search").value=i.by;draw()})
    const img=tile.querySelector("img")
    img.onload=()=>{
      img.still?.remove()
      img.still=null
      img.classList.add("loaded")
    }
    img.onerror=()=>img.classList.remove("loaded")
    if(previews&&!paused){
      img.item=i
      const current=prepared.get(i.id)
      if(current)img.src=current.url
      previews.observe(img)
    }else img.src=prepared.get(i.id)?.url||"/g/"+i.id
    if(paused){
      const freeze=()=>{
        const cv=document.createElement("canvas")
        cv.width=img.naturalWidth;cv.height=img.naturalHeight
        cv.getContext("2d").drawImage(img,0,0)
        img.replaceWith(cv)
      }
      if(img.complete&&img.naturalWidth)freeze()
      else img.onload=freeze
    }
    for(const button of tile.querySelectorAll(".tile,.title"))act(button,()=>focusGif(i))
    act(tile.querySelector(".heart"),()=>needsLogin(async()=>{
      await api("heart/"+i.id,{enabled:!i.favorite})
      if(i.hidden)return refresh()
      i.favorite=!i.favorite
      if(tab==="favorites")draw()
      else tile.querySelector(".heart").setAttribute("aria-pressed",i.favorite)
    }))
    grid.append(tile)
  }
}
function hideScope(i){
  return i.manage&&(i.mine||state.workstation||i.archived)?"gallery":"me"
}
function hideLabel(i,scope){
  if(i.hidden)return scope==="gallery"&&i.shared?"Restore to family":"Restore"
  if(scope==="me")return "Hide for me"
  return i.shared?"Hide from family":"Hide"
}
async function setHidden(i,scope){
  await api("hide/"+i.id,{enabled:!i.hidden,scope})
  modal.close()
  await refresh()
  message(i.hidden?"Restored to the gallery":"Moved to Hidden")
}
function confirmDelete(i){
  const review=tab==="review"&&i.review
  const what=i.example?"This removes the starter from this gallery. The original source stays intact.":
    "This permanently deletes the saved GIF. The source clip and other versions stay intact."
  show("Delete “"+i.title+"”?",'<div class="stack"><p>'+what+'</p>'+
    '<div class="line"><button id="cancelDelete" class="secondary">Keep GIF</button>'+
    '<button id="confirmDelete" class="danger">Delete GIF</button></div></div>')
  act($("#cancelDelete"),()=>focusGif(i))
  act($("#confirmDelete"),async()=>{
    await api("delete/"+i.id,{scope:review?"review":"private",confirm:true})
    modal.close()
    await refresh()
    message("GIF removed")
  })
}
function renameGif(i){
  show("Rename GIF",'<form class="stack" id="renameForm">'+
    '<label>GIF name<input id="gifName" required maxlength="70" autocomplete="off"></label>'+
    (i.shared?'<small>Your family will see the new name.</small>':"")+
    '<div class="transfer"><button class="primary" type="submit">Save name</button>'+
    '<button class="secondary" type="button" id="cancelRename">Cancel</button></div></form>')
  const form=$("#renameForm"), name=$("#gifName"), save=form.querySelector("button")
  name.value=i.title
  name.focus()
  name.select()
  name.oninput=()=>{save.disabled=!name.value.trim()}
  $("#cancelRename").onclick=()=>focusGif(i)
  form.onsubmit=async event=>{
    event.preventDefault()
    if(save.disabled||!name.value.trim())return
    if(name.value.trim()===i.title)return focusGif(i)
    save.disabled=name.disabled=$("#cancelRename").disabled=true
    try{
      await api("rename/"+i.id,{title:name.value.trim()})
      release(i.id)
      await refresh()
      const updated=state.items.find(item=>item.id===i.id)
      if(form.isConnected&&modal.open&&updated)focusGif(updated,"GIF renamed.")
    }catch(e){
      if(!form.isConnected)return
      save.disabled=name.disabled=$("#cancelRename").disabled=false
      message(e.message)
    }
  }
}
function focusGif(i,hint="",ready){
  const parent=state.items.find(item=>item.id===i.parent)
  const canDelete=i.mine&&!i.shared||tab==="review"&&i.review
  const scope=hideScope(i)
  const canRestore=!i.archived||i.manage
  const copyButton=state.file_copy||canCopy?'<button class="copy '+(state.file_copy?'primary':'secondary')+'">'+icon("copy")+'Copy</button>':""
  const sendButton=canSend?'<button class="send '+(state.file_copy?'secondary':'primary')+'">'+icon("share")+'Send GIF…</button>':""
  const download='<a class="btn '+(canSend||state.file_copy?'secondary':'primary')+'" href="/g/'+i.id+'?download=true" download>'+icon("download")+'Download GIF</a>'
  const primary=state.file_copy?copyButton:sendButton||download
  const alternatives=[copyButton,sendButton,download].filter(action=>action!==primary).join("")
  const file=ready||prepared.get(i.id)?.file
  const localUrl=file?URL.createObjectURL(file):null
  const imageUrl=localUrl||"/g/"+i.id
  show(i.title,'<div class="stack"><img class="big" src="'+esc(imageUrl)+'" alt="'+esc(i.title)+'"><p>'+
    (i.example?esc(i.by):state.workstation?(i.mine_only?"Mine only":"Made here"):(i.archived&&i.shared?"Hidden from the family gallery":i.shared?"In the family gallery":"Only you can see this")+" · "+esc(i.by))+
    (i.protected?" · Kept in Favorites":i.hidden?" · Hidden":"")+'</p>'+
    (!hint&&!canSend&&!state.file_copy?'<small>To text this GIF, download it and attach it to your message.</small>':"")+
    '<p id="transferHint" role="status" '+(hint?"":"hidden")+'>'+esc(hint)+'</p>'+
    (canSend?'<button '+(largeShare(file)?"":"hidden")+' class="secondary sendSmaller" id="sendSmaller">Send a smaller copy…</button>':"")+
    '<div class="transfer">'+primary+'<button id="remix" class="secondary">'+icon("edit")+'Edit GIF</button></div>'+
    '<button class="secondary" id="backToGallery">Back to gallery</button>'+
    (i.mine&&!state.workstation?'<button class="secondary" id="sendCopy">Send a copy…</button><div id="copyRecipients" hidden></div>':"")+
    (parent?'<button id="parent">Original · '+esc(parent.title)+'</button>':"")+
    '<details class="moreActions" '+(i.hidden||hint===sendHelp||hint===copyHelp?"open":"")+'><summary>More options</summary><div class="manage">'+alternatives+
    (i.mine?'<button id="rename" class="secondary">Rename</button>':"")+
    '<button class="secondary saveVideo">'+icon("download")+'Download video</button>'+
    '<a class="btn secondary" href="/g/'+i.id+'/small" download>'+icon("download")+'Download smaller GIF</a>'+
    (i.mine&&!state.workstation&&!i.hidden?'<button id="visibility" class="secondary">'+icon(i.shared?"lock":"family")+(i.shared?"Make private":"Add to family gallery")+'</button>':"")+
    (canRestore?'<button id="hide">'+hideLabel(i,scope)+'</button>':"")+
    (canDelete?'<button id="delete" class="delete">Delete</button>':"")+'</div>'+
    (i.shared&&!i.hidden&&i.manage?'<small>Hide from family removes this GIF from the gallery. People who favorited it can still open it.'+(i.mine?' Make it private to remove family access.':'')+'</small>':"")+
    (i.mine&&state.workstation&&!i.hidden?'<button id="placement" class="secondary">'+(i.mine_only?"Add to All GIFs":"Keep in Mine only")+'</button>':"")+
    (i.manage&&!i.mine&&!state.workstation&&!i.hidden?'<button id="archive">Hide from family gallery</button>':"")+
    '</details></div>',"focus")
  $("#backToGallery").onclick=()=>modal.close()
  if($("#rename"))$("#rename").onclick=()=>renameGif(i)
  if($("#sendCopy"))act($("#sendCopy"),async()=>{
    const panel=$("#copyRecipients")
    const people=await api("recipients")
    if(!panel.isConnected)return
    panel.hidden=false
    panel.textContent=people.length?"Who should get a private, editable copy?":"No other members yet."
    for(const person of people){
      const button=document.createElement("button")
      button.textContent=person.name
      const request_id=uuid()
      act(button,async()=>{
        await api("send-copy/"+i.id,{recipient:person.uid,request_id})
        panel.textContent="Sent to "+person.name+". They’ll find it in Mine."
      })
      panel.append(button)
    }
  })
  previewURL=localUrl
  bindTransfer(inside,i,file)
  act($("#remix"),()=>makeVersion(i))
  if($("#parent"))act($("#parent"),()=>focusGif(parent))
  if($("#placement"))act($("#placement"),async()=>{
    await api("mine-only/"+i.id,{enabled:!i.mine_only})
    modal.close()
    await refresh()
    message(i.mine_only?"Added to All GIFs":"Kept in Mine")
  })
  if($("#hide"))act($("#hide"),()=>setHidden(i,scope))
  if($("#archive"))act($("#archive"),()=>setHidden(i,"gallery"))
  if($("#delete"))act($("#delete"),()=>confirmDelete(i))
  if($("#visibility"))act($("#visibility"),async()=>{
    const current=view
    await api("share/"+i.id,{enabled:!i.shared})
    await refresh()
    const updated=state.items.find(item=>item.id===i.id)
    if(updated&&modal.open&&current===view){
      focusGif(updated,updated.shared?"Added to the family gallery.":"Back to private.")
      $(".moreActions").open=true
      $("#visibility")?.focus({preventScroll:true})
    }
  })
}
function account(join=state.first){
  if(state.hosted){
    show("Hi, "+state.name+"!",'<div class="stack">'+
      '<a class="btn secondary" href="/login?manage=1">Account and devices</a>'+
      (state.owner?'<a class="btn secondary" href="/admin/updates">App updates</a>':"")+
      '<button id="logout">Sign out</button></div>')
    act($("#logout"),async()=>{
      const res=await fetch("/auth/logout",{method:"POST",headers:{"Content-Type":"application/json","X-House":"1"},body:"{}"})
      if(!res.ok)throw Error("Couldn’t sign out. Please try again.")
      location.replace("/login")
    })
    return
  }
  if(state.name){
    show("Hi, "+state.name+"!",'<div class="stack">'+
      (state.owner?'<p>Test sharing with another local profile. Codes work once for 24 hours.</p><button id="invite" class="secondary">'+icon("family")+'Create test code</button><input aria-label="Invite code" readonly id="code" hidden>':"")+
      '<button id="logout">Sign out</button></div>')
    if(state.owner)act($("#invite"),async()=>{
      const code=$("#code")
      code.value=(await api("invite",{})).code;code.hidden=false;code.select()
    })
    act($("#logout"),async()=>{
      if(draftSync)await flushDrafts(draftSync)
      await api("logout",{})
      sessionStorage.removeItem("pg-drafts:"+draftOwner)
      sessionStorage.removeItem("pg-sync:"+draftOwner)
      location.replace("/")
    })
    return
  }
  show(state.first?"Local preview":join?"Create test profile":"Welcome back",'<form class="stack" id="login"><p>'+
    (state.first?"Choose a name and a fresh password for this preview.":join?"Use a one-time code from the local preview.":"Sign in with your local test profile.")+
    '</p><label>Name<input required maxlength="32" autocomplete="username" id="username"></label>'+
    '<label>Password<input required type="password" autocomplete="'+(join?"new":"current")+'-password" minlength="8" maxlength="160" placeholder="At least 8 characters" id="password"></label>'+
    (join&&!state.first?'<label>Invite code<input required id="inviteCode"></label>':"")+
    '<button class="primary" type="submit">'+(join?"Create account":"Sign in")+'</button>'+
    (state.first?"":'<button type="button" id="switch">'+(join?"I already have an account":"I have an invite")+'</button>')+'</form>')
  if($("#switch"))act($("#switch"),()=>account(!join))
  $("#login").onsubmit=async e=>{
    e.preventDefault()
    const submit=$("#login button")
    submit.disabled=true
    try{
      await api("login",{name:$("#username").value,password:$("#password").value,join,invite:$("#inviteCode")?.value||""})
      modal.close();await refresh()
    }catch(err){message(err.message)}
    finally{submit.disabled=false}
  }
}
function maker(mode="Idea",draft={query:$("#search").value.trim()},run=false){
  show("Make a GIF",'<div class="stack" id="source"></div>',mode==="Idea"?"ideas conversation":"library")
  const source=$("#source")
  if(mode==="Idea")return gifChat(source,draft,run)
  const choice=draft.choice
  const open=(kind,id,label)=>{
    if(!choice&&kind!=="youtube")return edit(kind,id,label)
    draft.pending={...choice,kind,source:id,label,caption:choice?.caption||""}
    return maker("Idea",draft)
  }
  if(mode==="Library"){
    source.innerHTML=''+
      '<label>Title or episode<input type="search" placeholder="What are we watching?" maxlength="150" id="query"></label>'+
      '<button id="go" class="primary">'+icon("search")+'Find title</button><p id="resultHint" aria-live="polite"></p><div class="results"></div>'
    $("#query").value=(choice?.title||draft.query||"").slice(0,150)
    $("#query").onkeydown=e=>{if(e.key==="Enter")$("#go").click()}
    act($("#go"),async()=>{
      const query=$("#query").value.trim()
      if(!query)throw Error("Enter part of a film or show title.")
      const hint=$("#resultHint"), list=$(".results")
      hint.textContent="Checking the library…";list.replaceChildren()
      const results=await Promise.allSettled(["Movies","TV"].map(async kind=>{
        const group=await api("search",{kind,query})
        return {...group,items:group.items.map(item=>({...item,kind}))}
      })).finally(()=>hint.textContent="")
      const groups=results.filter(r=>r.status==="fulfilled").map(r=>r.value)
      if(!groups.length)throw Error("Couldn’t reach your videos. Try again in a moment.")
      const data={items:groups.flatMap(g=>g.items),partial:groups.length!==results.length||groups.some(g=>g.partial)}
      hint.textContent=(data.items.length?"Choose a file to trim or find a moment.":"No matches here.")+
        (data.partial?" Partial search. Try a more specific title or episode.":"")
      for(const r of data.items){
        const btn=document.createElement("button")
        btn.textContent=r.label
        act(btn,()=>open(r.kind,r.id,r.label))
        list.append(btn)
      }
    })
  }else{
    source.innerHTML='<label>Video link<input id="link" type="url" placeholder="https://youtu.be/…"></label>'+
      '<label>Start at<input id="offset" value="0:00"></label><p>Fetch up to 20 seconds. Unused sources expire after seven days. Saved GIFs stay.</p>'+
      '<button id="fetch" class="primary">Fetch clip</button><div id="recent" class="results"></div>'
    const recent=$("#recent")
    api("imports").then(items=>{
      if(items.length)recent.innerHTML="<p>Your recent clips</p>"
      for(const item of items){
        const btn=document.createElement("button")
        btn.textContent=item.label+(item.expires?" · expires "+new Date(item.expires*1000).toLocaleDateString():" · saved source")
        act(btn,()=>open("youtube",item.id,item.label))
        recent.append(btn)
      }
    }).catch(()=>recent.textContent="Recent clips unavailable.")
    $("#link").oninput=e=>{
      try{
        const url=new URL(e.target.value)
        const start=url.searchParams.get("t")||url.searchParams.get("start")
        if(start&&/^\d+s?$/.test(start))$("#offset").value=stamp(parseInt(start,10))
      }catch{}
    }
    act($("#fetch"),async()=>{
      const btn=$("#fetch"), version=view
      btn.textContent="Getting your clip…"
      const result=await api("import",{url:$("#link").value,start:Math.floor(seconds($("#offset").value))}).finally(()=>btn.textContent="Fetch clip")
      if(version===view)await open("youtube",result.id,result.label)
    })
  }
  if(choice)showChoice(source,choice,mode)
  const back=document.createElement("button")
  back.className="backToChat"
  back.textContent="← Back to chat"
  act(back,()=>maker("Idea",draft))
  source.prepend(back)
}
function seconds(text){
  const parts=text.trim().split(":")
  if(parts.length>3||parts.some(v=>!/^\d+(\.\d+)?$/.test(v)))throw Error("Use seconds, m:ss or h:mm:ss.")
  return Math.round(parts.reduce((n,v)=>60*n+Number(v),0)*1000)/1000
}
function stamp(num){
  const ms=Math.round(num*1000), m=Math.floor(ms/60000)
  return (m>=60?Math.floor(m/60)+":"+String(m%60).padStart(2,"0"):m)+":"+String(Math.floor(ms/1000)%60).padStart(2,"0")+
    (ms%1000?"."+String(ms%1000).padStart(3,"0").replace(/0+$/,""):"")
}
const uuid=()=>crypto.randomUUID()
function nextTitle(label){
  const prefix=label.replace(/ · Take \d+$/,"").slice(0,55)+" · Take "
  const titles=new Set(state.items.map(item=>item.title))
  let number=Number(label.match(/ · Take (\d{1,8})$/)?.[1]||1)+1
  while(titles.has(prefix+number))number++
  return prefix+number
}
function saveOptions(){
  return '<div class="savePanel"><div id="saveChoice"><div class="saveRow">'+
    '<button class="primary" id="save"></button><button class="secondary" id="saveNew">Keep both…</button></div>'+
    '<small id="saveNote"></small></div>'+
    '<div id="audience" hidden role="group" aria-labelledby="audienceQuestion">'+
    '<strong id="audienceQuestion">'+(state.workstation?"Add this GIF to All GIFs?":"Who can see this GIF in Peanut Gallery?")+'</strong>'+
    '<div class="saveRow"><button class="primary" id="savePrivate">'+(state.workstation?"Keep in Mine":icon("lock")+"Only me")+'</button>'+
    '<button class="secondary" id="saveLibrary">'+(state.workstation?"Add to All GIFs":icon("family")+"My family")+'</button>'+
    '<button id="cancelSave">Back</button></div></div></div>'
}
function bindSaving(original,draft,commit){
  const save=$("#save"), copy=$("#saveNew"), note=$("#saveNote")
  const choice=$("#saveChoice"), audience=$("#audience")
  function reset(){
    const adjust=original&&!draft?.separate
    choice.hidden=false
    audience.hidden=true
    copy.hidden=!adjust
    save.textContent=adjust?(original.shared?"Save family edit":"Save edit"):original?"Save as new…":"Save GIF…"
    note.hidden=!original
    if(!original)return
    const personal=!state.workstation&&(!original.mine&&!original.example||!original.manage)
    const visibility=state.workstation?(original.mine_only?"Stays in Mine":"Stays in All GIFs"):
      original.shared?"Stays shared with family":"Stays private"
    note.textContent=adjust?visibility+(original.hidden?"":personal?". The old version is hidden only for you.":". Find the old version in Hidden."):
      "Keeps the original too."
  }
  function ask(){
    choice.hidden=true
    audience.hidden=false
    $("#savePrivate").focus({preventScroll:true})
    audience.scrollIntoView({block:"nearest"})
  }
  function create(library){
    return commit({save_as_new:true,shared:!state.workstation&&library,mine_only:state.workstation&&!library})
  }
  act(save,()=>original&&!draft?.separate?commit({shared:!!original.shared}):ask())
  act(copy,ask)
  act($("#savePrivate"),()=>create(false))
  act($("#saveLibrary"),()=>create(true))
  act($("#cancelSave"),()=>{reset();save.focus({preventScroll:true})})
  reset()
  return reset
}
async function saveGif(payload,preview,stay=false){
  const current=view
  const result=await api("render",payload)
  if(!stay&&view===current){
    tab="mine";$("#search").value="";$("#sort").value="new"
  }
  let ready
  if(result.item){
    // A confirmed save includes everything needed to show the result immediately.
    const parent=state.items.find(i=>i.id===result.item.parent)
    if(parent&&result.parent_flags)Object.assign(parent,result.parent_flags)
    state.items=[result.item,...state.items.filter(i=>i.id!==result.id)]
    if(preview?.blob&&preview.previewId===result.id){
      ready=new File([preview.blob],fileTitle(result.item)+".gif",{type:"image/gif"})
      release(result.id)
      prepared.set(result.id,{file:ready,url:URL.createObjectURL(ready),controller:new AbortController()})
    }
    draw(result.id)
  }else await refresh()
  if(stay)return result.item||state.items.find(i=>i.id===result.id)
  if(view===current){
    const saved=state.items.find(i=>i.id===result.id)
    if(saved)focusGif(saved,state.workstation?"GIF saved.":saved.shared?"Saved to the family gallery.":"Saved. Only you can see this GIF in the gallery.",ready)
  }
}
async function edit(kind,id,label,cut=null,original=null,draft=null,versionBlob=null){
  const version=view
  const data=cut||await api("details",{kind,source:id})
  if(version!==view)return
  const source={kind,source:data.source}, tracks=data.tracks.filter(x=>x.kind==="text")
  const ordered=[...tracks,...data.tracks.filter(x=>x.kind!=="text")]
  const duration=Math.floor(data.duration*1000)/1000
  function placementControls(single=false){
    const inherit=single?"":'<option value="">Default</option>'
    return '<div class="placement"><div class="line">'+
      '<label>Vertical<select class="vertical" '+(single?'id="position"':'')+'>'+inherit+
      '<option value="bottom">Bottom</option><option value="middle">Middle</option><option value="top">Top</option></select></label>'+
      '<label>Horizontal<select class="alignment">'+inherit+'<option value="center">Center</option><option value="left">Left</option><option value="right">Right</option></select></label></div>'+
      '<details><summary>Fine-tune placement</summary><div class="line">'+
      '<label>Across (%)<input class="anchorX" type="number" inputmode="decimal" min="0" max="100" step="any" placeholder="Auto"></label>'+
      '<label>Down (%)<input class="anchorY" type="number" inputmode="decimal" min="0" max="100" step="any" placeholder="Auto"></label></div>'+
      '<small>Measured from the top left. Clear a number to use the menu above.</small></details></div>'
  }
  function setupPlacement(box,placement){
    const horizontal=box.querySelector(".alignment"), vertical=box.querySelector(".vertical")
    const x=box.querySelector(".anchorX"), y=box.querySelector(".anchorY")
    if(placement?.alignment)horizontal.value=placement.alignment
    if(placement?.position)vertical.value=placement.position
    if(placement?.x!=null)x.value=Number((placement.x*100).toFixed(8))
    if(placement?.y!=null)y.value=Number((placement.y*100).toFixed(8))
    box.querySelector("details").open=!!(x.value||y.value)
    horizontal.oninput=()=>{x.value=""}
    vertical.oninput=()=>{y.value=""}
    box.oninput=changed
  }
  function placementValue(box){
    const alignment=box.querySelector(".alignment").value
    const vertical=box.querySelector(".vertical")
    const placement={}
    if(!vertical.id&&vertical.value)placement.position=vertical.value
    if(alignment&&(!vertical.id||alignment!=="center"))placement.alignment=alignment
    for(const axis of ["x","y"]){
      const el=box.querySelector(".anchor"+axis.toUpperCase())
      if(!el.validity.valid)throw Error("Choose a position between 0 and 100%.")
      if(el.value!=="")placement[axis]=el.valueAsNumber/100
    }
    return Object.keys(placement).length?placement:undefined
  }
  const provider=state.provider==="gemini"?"Gemini":"ChatGPT"
  show(original?"Edit GIF":"Make a GIF",(draft?'<button class="secondary" id="backIdeas">← Back to chat</button>':"")+'<div class="editor"><div class="stack"><p>'+esc(label)+' · '+stamp(duration)+'</p>'+
    '<div class="preview"><img hidden id="sample" alt="Preview of your cut"><p id="pending">Preview your cut here</p></div>'+
    '<div class="line"><label>Start<input id="start" value="0:00"></label><label>End<input id="end" value="'+stamp(Math.min(duration,3))+'"></label></div>'+
    '<div class="line"><button class="secondary" id="earlier">− 1 sec</button><button class="secondary" id="later">+ 1 sec</button><button class="primary" id="preview">Preview</button></div>'+
    '<small id="info">Up to 12 seconds · GIFs are silent</small>'+
    (cut?'<small class="cutNote">'+(cut.flattened?"Editing the saved animation. Existing text is baked in. Trim it or add a caption.":"Your original stays intact. Adjust the cut, edit the dialogue or write a new caption.")+'</small>':"")+'</div>'+
    '<div class="stack">'+
    (ordered.length?'<label>Subtitle track<select id="track">'+ordered.map(x=>'<option data-kind="'+esc(x.kind)+'" value="'+esc(x.id)+'">'+esc(x.language)+'</option>').join("")+'</select></label>':"")+
    '<details><summary>Find a moment</summary><div class="stack">'+
    '<p>Try “at 1:24”, “2 seconds later”'+(tracks.length?' or a line from the subtitles.':'. This file has no searchable text captions.')+'</p>'+
    '<div id="thread" aria-live="polite"></div><input aria-label="Moment clue" id="clue" maxlength="600" placeholder="Where’s the good bit?">'+
    '<button id="ask" class="secondary">Find moment</button>'+
    (state.provider&&kind!=="gif"?'<p>Search uses the title, your clue and relevant subtitles with '+provider+'.</p><label class="check"><input type="checkbox" id="frames">Also allow up to 12 still frames</label><button id="smart" class="primary">Find scene</button>':"")+
    '</div></details><label>GIF name<input maxlength="70" value="'+esc(label.slice(0,70))+'" id="title"></label>'+
    '<label class="check"><input type="checkbox" id="timed">Time each line of dialogue</label>'+
    '<label id="whole">Caption<textarea id="caption" rows="2" maxlength="100" placeholder="Go on, say the quiet part…"></textarea></label>'+
    '<div class="stack" hidden id="dialogue"><small>Seconds from the start of your cut. Turn off timed lines to write a single caption.</small><small id="outside" role="status" hidden></small><div class="stack" id="lines"></div><button class="secondary" id="addLine">Add line</button></div>'+
    '<div id="defaultPlacement">Caption defaults'+placementControls(true)+'</div>'+
    (data.tracks.length?'<label class="check"><input type="checkbox" id="subtitles" checked>Include source subtitles</label>':"")+
    '<button id="checkEdit" class="secondary">Preview edit</button>'+saveOptions()+'</div></div>',"wide")
  const current=view
  let proposal={}, request=uuid(), revision=0, busy=false, readyPreview=null
  const range=()=>[seconds($("#start").value),seconds($("#end").value)]
  // Keep dialogue anchored to the footage across trims. Extending the cut
  // restores clipped lines, including any changes to the words.
  const anchors=new WeakMap()
  function fitLines(){
    if(!cut)return
    let start,end
    try{[start,end]=range()}catch{return}
    if(end<=start||end>duration+.001)return
    let outside=0
    for(const row of $$("#lines fieldset")){
      const times=anchors.get(row)
      if(!times)continue
      row.hidden=times.end<=start||times.start>=end
      if(row.hidden){outside++;continue}
      row.querySelector(".from").value=Number((Math.max(times.start,start)-start).toFixed(3))
      row.querySelector(".until").value=Number((Math.min(times.end,end)-start).toFixed(3))
    }
    $("#outside").hidden=!outside
    $("#outside").textContent=outside+" outside this cut. Extend it to bring the dialogue back."
  }
  function changed(){
    revision++
    request=uuid()
    $("#pending").hidden=false
    $("#pending").textContent="Preview to see changes"
  }
  function move(start,end){
    const length=Math.min(12,duration,Math.max(.15,end-start))
    start=Math.max(0,Math.min(duration-length,start))
    $("#start").value=stamp(start)
    $("#end").value=stamp(Math.min(duration,start+length))
    fitLines()
    changed()
  }
  function nudge(delta){const [a,b]=range();move(a+delta,b+delta)}
  act($("#earlier"),()=>nudge(-1))
  act($("#later"),()=>nudge(1))
  const defaultPlacement=$("#defaultPlacement .placement")
  setupPlacement(defaultPlacement,cut?.placement)
  for(const el of $$("#start,#end,#caption,#subtitles,#track"))el.oninput=changed
  $("#start").onchange=$("#end").onchange=fitLines
  function addLine(line){
    const rows=$$("#lines fieldset")
    if(rows.length>=12)throw Error("Up to 12 lines per GIF.")
    const [start,end]=range()
    const last=rows.filter(row=>!row.hidden).at(-1)
    const from=last?Number(last.querySelector(".until").value):0
    const row=document.createElement("fieldset")
    row.innerHTML='<div class="line"><label>From<input type="number" step=".001" min="0" class="from"></label><label>To<input type="number" step=".001" min="0" class="until"></label><button class="icon" aria-label="Remove line">'+icon("close")+'</button></div><input aria-label="Dialogue" maxlength="120" class="words" placeholder="What did they say?">'
    row.insertAdjacentHTML("beforeend",placementControls())
    setupPlacement(row.querySelector(".placement"),line?.placement)
    row.querySelector(".from").value=line?.start??from
    row.querySelector(".until").value=line?.end??Number(Math.min(end-start,from+2).toFixed(3))
    row.querySelector(".words").value=line?.text||""
    function anchor(){
      const [base]=range()
      const a=row.querySelector(".from").valueAsNumber,b=row.querySelector(".until").valueAsNumber
      if(Number.isFinite(a)&&Number.isFinite(b)&&b>a)
        anchors.set(row,{start:Number((base+a).toFixed(3)),end:Number((base+b).toFixed(3))})
      else anchors.delete(row)
    }
    if(cut)anchor()
    row.oninput=e=>{
      changed()
      if(cut&&e.target.matches(".from,.until")){try{anchor()}catch{anchors.delete(row)}}
    }
    act(row.querySelector("button"),()=>{row.remove();changed()})
    $("#lines").append(row)
    changed()
  }
  act($("#addLine"),()=>addLine())
  $("#timed").onchange=()=>{
    const timed=$("#timed").checked
    $("#whole").hidden=timed
    $("#dialogue").hidden=!timed
    if($("#subtitles"))$("#subtitles").parentElement.hidden=timed
    if(timed&&!$("#lines").childElementCount)addLine()
    changed()
  }
  $("#title").oninput=()=>request=uuid()
  if(cut){
    $("#title").value=original?nextTitle(label):label.slice(0,70)
    $("#start").value=stamp(cut.start)
    $("#end").value=stamp(cut.end)
    $("#caption").value=cut.caption
    $("#position").value=cut.position
    if($("#track")&&ordered.some(t=>t.id===cut.track))$("#track").value=cut.track
    if($("#subtitles"))$("#subtitles").checked=cut.subtitles
    for(const line of cut.lines)addLine(line)
    $("#timed").checked=cut.lines.length>0
    $("#timed").onchange()
    $("#pending").hidden=true
    if(versionBlob)previewURL=URL.createObjectURL(versionBlob)
    $("#sample").src=previewURL||"/g/"+original.id
    $("#sample").hidden=false
    $("#info").textContent=versionBlob?"Your preview":"Original · Preview to check your changes"
  }
  async function produce(save){
    if(busy)return
    const [start,end]=range(), title=$("#title").value.trim()
    if(!title)throw Error("Give your GIF a name.")
    if(start>=end||end-start>12.0001||end>duration+.001)throw Error("Choose up to 12 seconds inside the video.")
    const timed=$("#timed").checked
    fitLines()
    const lines=timed?$$("#lines fieldset:not([hidden])").map(row=>({
      start:row.querySelector(".from").valueAsNumber,end:row.querySelector(".until").valueAsNumber,
      text:row.querySelector(".words").value.trim(),placement:placementValue(row)})):[]
    if(timed&&!lines.length)throw Error("Add a line inside this cut or turn off timed dialogue.")
    if(lines.some(l=>!l.text||!Number.isFinite(l.start)||!Number.isFinite(l.end)))throw Error("Add dialogue and both times for each line.")
    const payload={...source,...proposal,surface_plan:data.surface_plan||null,start,end,title,request_id:request,caption:timed?"":$("#caption").value,lines,
      parent:original?.id,...(save||{}),
      track:$("#track")?.value||null,position:$("#position").value,placement:placementValue(defaultPlacement),subtitles:!timed&&!!$("#subtitles")?.checked}
    const pending=$("#pending"), rev=revision
    busy=true
    const saveButton=document.activeElement?.closest(".savePanel button")
    const previousContent=saveButton?Array.from(saveButton.childNodes):[]
    if(save&&saveButton)saveButton.textContent="Saving…"
    pending.textContent=save?"Saving your GIF…":"Making your preview…"
    pending.hidden=false
    if(!save)pending.closest(".preview").scrollIntoView({block:"nearest"})
    const controls=$$(".editor button,.editor input,.editor select,.editor textarea")
    controls.forEach(el=>el.disabled=true)
    try{
      if(save){
        await saveGif(payload,readyPreview)
      }else{
        const result=await api("preview",payload,true)
        const blob=await result.blob()
        if(view!==current||rev!==revision)return
        readyPreview={blob,previewId:result.headers.get("X-Preview-Id")}
        if(previewURL)URL.revokeObjectURL(previewURL)
        previewURL=URL.createObjectURL(blob)
        const sample=$("#sample")
        sample.onload=()=>sample.scrollIntoView({block:"nearest"})
        sample.src=previewURL
        sample.hidden=false
        pending.hidden=true
        $("#info").textContent=(blob.size/1048576).toFixed(2)+" MB · "+(end-start).toFixed(2)+" seconds"+
          (payload.subtitles?" · Subtitles: "+result.headers.get("X-Captions"):"")
      }
    }catch(e){pending.textContent="Try again";throw e}
    finally{busy=false;controls.forEach(el=>el.disabled=false);if(save&&saveButton)saveButton.replaceChildren(...previousContent)}
  }
  act($("#preview"),()=>produce(false))
  act($("#checkEdit"),()=>produce(false))
  bindSaving(original,draft,produce)
  const thread=$("#thread")
  function bubble(text,mine=false,handler){
    const node=document.createElement(handler?"button":"div")
    node.className="bubble"+(mine?" me":"")
    node.textContent=text
    thread.append(node)
    if(handler)act(node,handler)
    thread.scrollTop=thread.scrollHeight
  }
  async function ask(smart){
    const query=$("#clue").value.trim()
    if(!query)throw Error("Enter a clue first.")
    bubble(query,true)
    $("#clue").value=""
    if(!smart){
      const at=query.match(/^(?:at |jump to |start at )?(\d+(?::\d+){0,2}(?:\.\d+)?)$/i)
      const shift=query.match(/^(\d+(?:\.\d+)?)\s*(?:s|seconds?)?\s*(earlier|later)$/i)
      if(at||shift){
        if(at){
          const start=seconds(at[1])
          if(start>=duration)return bubble("That's past the end. Try an earlier time.")
          move(start,Math.min(duration,start+3));proposal={}
        }else nudge(Number(shift[1])*(shift[2].toLowerCase()==="earlier"?-1:1))
        return bubble("Cut set to "+$("#start").value+" – "+$("#end").value+". Press Preview to check.")
      }
      if($("#track")?.selectedOptions[0]?.dataset.kind!=="text")return bubble("This track has no searchable text. Try a timestamp instead.")
    }
    const answer=smart?await api("find",{...source,query,request_id:uuid(),frames:$("#frames").checked,consent:true}):
      await api("quote",{...source,query,track:$("#track").value})
    if(current!==view)return
    if(!answer.hits.length)return bubble(answer.hint)
    bubble("Pick a proposed cut and preview it.")
    for(const hit of answer.hits){
      bubble(stamp(hit.start)+" · "+hit.text+(hit.uncertainty?" · "+hit.uncertainty:""),false,()=>{
        proposal=smart?{finding:answer.finding,candidate:hit.id}:{}
        move(hit.start,hit.end)
        bubble("Cut selected. Preview to check the timing.")
      })
    }
    thread.scrollTop=0
  }
  act($("#ask"),()=>ask(false))
  $("#clue").onkeydown=e=>{if(e.key==="Enter")$("#ask").click()}
  if($("#smart"))act($("#smart"),()=>ask(true))
  if(draft)act($("#backIdeas"),()=>original?makeVersion(original,draft):maker("Idea",draft))
}
act($("#account"),()=>account())
act($("#make"),()=>needsLogin(()=>$("#startIdea")?$("#startIdea").click():maker()))
function collection(next){
  if(["hidden","review"].some(t=>t===tab||t===next))$("#search").value=""
  tab=next
  draw()
}
for(const el of $$("nav [data-tab]"))act(el,()=>collection(el.dataset.tab))
act($("#review"),()=>collection(tab==="review"?"hidden":"review"))
// Opening a filtered gallery never submits an idea to a provider.
const initialSearch=new URLSearchParams(location.search).get("q")
if(initialSearch)$("#search").value=initialSearch.slice(0,600)
$("#search").oninput=draw
function submitSearch(){
  if($("#startIdea"))$("#startIdea").click()
  else $("#search").focus()
}
$("#submitSearch").onclick=submitSearch
$("#search").onkeydown=e=>{
  if(e.key==="Enter"&&!e.isComposing){e.preventDefault();submitSearch()}
}
$("#sort").onchange=draw
$("#motion").onclick=()=>{paused=!paused;draw()}
document.addEventListener("keydown",e=>{
  if(!studio.hidden){
    if(e.key==="Escape"&&!e.isComposing)closeStudio()
    return
  }
  if(e.key==="/"&&!modal.open&&document.activeElement!==$("#search")){e.preventDefault();$("#search").focus()}
})
window.addEventListener("pageshow",async()=>{
  try{
    await refresh()
    if(location.hash==="#make"&&state.name&&studio.hidden){
      if(!history.state?.studio)history.replaceState(null,"",location.pathname+location.search)
      if(drafts.size)openDraft(drafts.keys().next().value)
      else maker()
    }
  }catch(e){message(e.message)}
})
document.addEventListener("visibilitychange",()=>{
  if(document.hidden&&draftSync)void flushDrafts(draftSync)
  if(!document.hidden&&studio.hidden&&!modal.open)refresh().catch(e=>message(e.message))
})

const viewOptions=$(".viewOptions"), motion=$("#motion")
const narrowGallery=matchMedia("(max-width:590px)")
function placeMotion(){
  if(narrowGallery.matches)$(".viewMenu").prepend(motion)
  else viewOptions.before(motion)
}
placeMotion()
narrowGallery.addEventListener("change",placeMotion)
document.addEventListener("click",event=>{
  if(!viewOptions.contains(event.target))viewOptions.open=false
})
viewOptions.addEventListener("keydown",event=>{
  if(event.key==="Escape"){viewOptions.open=false;viewOptions.querySelector("summary").focus()}
})
