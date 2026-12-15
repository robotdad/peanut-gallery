// Explicit opt-in only. Replaces the Windows clipboard with a disposable GIF.
const {chromium}=require("playwright")
const {execFileSync,spawn}=require("node:child_process")
const fs=require("node:fs"), path=require("node:path")
const assert=require("node:assert/strict")

async function check(){
  if(process.platform!=="win32"||!process.argv.includes("--replace-clipboard"))
    throw Error("This test requires Windows and --replace-clipboard.")
  const dir=path.resolve("../projects/loop-troop-checks")
  fs.mkdirSync(dir,{recursive:true})
  const temp=fs.mkdtempSync(path.join(dir,"clipboard-"))
  fs.mkdirSync(path.join(temp,"examples"))
  const file=path.join(temp,"examples","Clipboard test.gif")
  execFileSync("ffmpeg",["-v","error","-f","lavfi","-i","testsrc2=size=280x160:rate=10:duration=1",file])
  const root="http://127.0.0.1:18797"
  const server=spawn("../outtake/.venv/Scripts/python.exe",["-X","utf8","server.py","--port","18797","--workstation"],
    {windowsHide:true,stdio:"inherit",env:{...process.env,TROOP_DATA:temp,TROOP_NAS:temp}})
  let browser
  try{
    let gallery
    for(let i=0;i<80;i++){
      if(server.exitCode!==null)throw Error("Test server stopped")
      try{gallery=await (await fetch(root+"/api/gallery")).json();break}catch{}
      await new Promise(r=>setTimeout(r,150))
    }
    assert.ok(gallery?.file_copy)
    assert.deepEqual(gallery.items.map(i=>i.title),["Clipboard test"])
    // Headless Chromium can have a clipboard separate from the Windows desktop.
    browser=await chromium.launch({channel:process.argv.includes("--edge")?"msedge":"chromium",headless:false})
    const context=await browser.newContext()
    await context.route("**/*",route=>/^(blob|data):/.test(route.request().url())||route.request().url().startsWith(root+"/")?route.continue():route.abort())
    const p=await context.newPage()
    p.setDefaultTimeout(9000)
    await p.goto(root)
    console.log(await p.evaluate(()=>navigator.userAgent))
    await p.click(".send")
    const copied=p.waitForResponse(r=>r.url().startsWith(root+"/api/copy/"))
    await p.click(".transfer .copy")
    const response=await copied
    assert.equal(response.status(),200,await response.text())
    await p.getByText("GIF copied.").waitFor()
    const target=await context.newPage()
    await target.bringToFront()
    await target.setContent('<div contenteditable="true">Local paste test</div>')
    await target.evaluate(()=>{
      document.addEventListener("paste",async event=>{
        event.preventDefault()
        window.formats=[...event.clipboardData.items].map(i=>[i.kind,i.type])
        for(const item of event.clipboardData.items){
          if(item.type!=="image/gif")continue
          const source=item.getAsFile()
          if(!source?.name.startsWith("pg-example_"))continue
          // Exercise the data URI round trip used by web editors.
          const reader=new FileReader()
          reader.onload=async()=>{
            const uri=reader.result
            const type=uri.slice(5).split(";")[0]
            const blob=await (await fetch(uri)).blob()
            const file=new File([blob],"pasted.gif",{type})
            const el=new Image()
            el.onerror=()=>{window.failure="decode failed"}
            el.onload=async()=>{
              window.pasted={type,width:el.width,
                bytes:Array.from(new Uint8Array(await file.arrayBuffer()))}
              URL.revokeObjectURL(el.src)
            }
            el.src=URL.createObjectURL(file)
            document.body.append(el)
          }
          reader.readAsDataURL(source)
        }
      })
    })
    async function checkPaste(){
      await target.bringToFront()
      await target.evaluate(()=>{window.pasted=null;window.formats=null})
      await target.locator("div").click()
      await target.keyboard.press("Control+v")
      console.log("Paste formats",await target.evaluate(()=>window.formats))
      await target.waitForFunction(()=>window.pasted||window.failure,null,{timeout:6000})
      assert.equal(await target.evaluate(()=>window.failure),undefined)
      const result=await target.evaluate(()=>window.pasted)
      assert.equal(result.type,"image/gif")
      assert.equal(result.width,280)
      assert.ok(fs.readFileSync(file).equals(Buffer.from(result.bytes)))
      console.log("Ctrl+V and decode OK",result.type,result.bytes.length,"bytes")
    }
    await checkPaste()
    await p.bringToFront()
    const download=p.waitForEvent("download")
    await openOptions(p)
    await p.click(".saveVideo")
    const saved=await download
    assert.equal(saved.suggestedFilename(),"Clipboard test.mp4")
    // Saving a video must leave the copied GIF alone.
    await checkPaste()
  }finally{
    await browser?.close()
    server.kill()
  }
}
check().catch(error=>{console.error(error);process.exitCode=1})

async function openOptions(page){
  const summary=page.locator(".moreActions summary")
  await summary.waitFor()
  if(!await summary.evaluate(el=>el.parentElement.open))await summary.click()
}
