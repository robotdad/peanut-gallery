// Run via tests/browser.cjs --phones [--webkit] against its isolated gallery.
const {devices}=require("playwright")
const assert=require("node:assert/strict")
const fs=require("node:fs")
const {execFileSync}=require("node:child_process")

module.exports=async function phones(browser,root,temp){
  const engine=browser.browserType().name()
  const models=engine==="webkit"?["iPhone SE","iPhone SE (3rd gen)","iPhone 15 Pro","iPhone 15 Pro Max"]:
    ["Galaxy S9+","Galaxy S24","Pixel 5","Pixel 7"]
  console.log(engine,browser.version(),temp)
  fs.copyFileSync(temp+"/examples/Reaction.gif",temp+"/examples/Why is the cork on the fork.gif")
  const plain=await browser.newPage({...devices[models[0]]})
  await plain.goto(root,{waitUntil:"networkidle",timeout:10000})
  await plain.waitForSelector(".tile",{timeout:8000})
  assert.equal(await plain.locator(".logo img").count(),1)
  await plain.close()
  fs.mkdirSync(temp+"/branding")
  execFileSync("ffmpeg",["-v","error","-f","lavfi","-i","color=c=orange:size=80x64","-frames:v","1",temp+"/branding/logo.png"])
  for(const model of models){
    for(const orientation of [""," landscape"]){
      const name=model+orientation
      const device=devices[name]
      const {width,height}=device.viewport
      const p=await browser.newPage({...device,colorScheme:orientation?"dark":"light"})
      const errors=[]
      p.on("pageerror",error=>errors.push(error.message))
      p.setDefaultTimeout(8000)
      const snapshot=step=>p.screenshot({path:temp+"/"+name+"-"+step+".png",scale:"css"})
      async function fits(step){
        const sizes=await p.evaluate(()=>{
          const dialog=document.querySelector("dialog[open]")
          return [document.documentElement.scrollWidth,dialog?dialog.scrollWidth-dialog.clientWidth:0]
        })
        assert.deepEqual(sizes,[width,0],name+" "+step+" horizontal overflow "+sizes)
      }
      try{
        await p.route("**/api/gallery",async route=>{
          const res=await route.fetch()
          await route.fulfill({json:{...await res.json(),ideas:"codex"}})
        })
        await p.route("**/api/chat/*",route=>{
          const {cut}=route.request().postDataJSON()
          return route.fulfill({json:{cut:{...cut,caption:"Nope!"}}})
        })
        await p.goto(root,{waitUntil:"domcontentloaded"})
        await p.waitForSelector(".tile")
        await p.waitForFunction(()=>document.querySelector(".tile img")?.naturalWidth>0)
        await p.waitForSelector(".personal")
        assert.deepEqual(await p.locator(".logo img").evaluateAll(els=>els.map(i=>i.naturalWidth>0)),[true,true])
        const logo=await p.locator(".logo").boundingBox(), make=await p.locator("#make").boundingBox()
        assert.ok(logo.x+logo.width<=make.x && Math.abs(make.y-logo.y)<20,name+" header wrapped")
        await fits("gallery")
        await snapshot("gallery")
        await p.fill("#search","coffee")
        assert.equal(await p.locator("article").count(),1)
        await p.tap(".tile")
        await p.waitForSelector(".big")
        await fits("detail")
        await snapshot("detail")
        for(const button of await p.locator(".transfer > *").all()){
          const box=await button.boundingBox()
          assert.ok(box.width>=44 && box.height>=44 && box.y>=0 && box.y+box.height<=height+1,
            name+" action outside viewport "+JSON.stringify(box))
        }
        await p.tap("#remix")
        await p.waitForSelector("#instruction")
        assert.equal(await p.locator("dialog[open]").count(),0)
        assert.equal(await p.isVisible("#grid"),false)
        assert.equal(await p.locator("#start").count(),0)
        await p.waitForSelector("#manual:enabled")
        const checkGap=async()=>{
          const image=await p.locator("#sample").boundingBox(), box=await p.locator(".writeMessage").boundingBox()
          const gap=box.y-image.y-image.height
          assert.ok(gap>=-1&&gap<=14,name+" gap after preview "+gap)
        }
        await checkGap()
        assert.match(await p.innerText(".cutNote"),/baked in/)
        await fits("describe")
        await snapshot("describe")
        await p.fill("#instruction",'Caption it "Nope!"')
        await p.tap("#revise")
        await p.waitForSelector('#sample[src^="blob:"]',{timeout:20000})
        await p.waitForSelector("#save:enabled")
        await checkGap()
        const save=await p.locator("#save").boundingBox()
        assert.ok(save.y>=0 && save.y+save.height<=height+1,name+" chat save outside viewport")
        await snapshot("chat-preview")
        await p.locator("#save").tap({trial:true})
        await fits("preview")
        await p.tap("#undo")
        await p.waitForSelector('#sample[src^="/g/"]')
        await p.tap("#manual")
        await p.waitForSelector("#saveNew")
        assert.match(await p.innerText(".cutNote"),/baked in/)
        await fits("version")
        await p.check("#timed")
        await p.fill(".words","Another take")
        await fits("dialogue")
        await p.locator("#saveNew").tap({trial:true})
        await p.locator("#save").tap({trial:true})
        await snapshot("version")
        await p.tap("#checkEdit")
        await p.waitForSelector('#sample[src^="blob:"]',{timeout:20000})
        await p.waitForFunction(()=>{
          const image=document.querySelector("#sample")
          const box=image.getBoundingClientRect(), dialog={top:0,bottom:innerHeight}
          return image.naturalWidth>0&&box.top>=dialog.top-1&&box.bottom<=dialog.bottom+1
        })
        await p.goBack()
        await p.tap(".tile")
        await openOptions(p)
        await p.tap("#hide")
        await p.tap("[data-tab=hidden]")
        await fits("hidden")
        await p.tap("#review")
        await p.tap(".tile")
        await p.waitForSelector("#delete")
        await fits("review")
        await openOptions(p)
        await p.tap("#hide")
        await p.waitForSelector(".empty")
        await p.tap("[data-tab=all]")
        await p.tap("#make")
        await fits("idea")
        await p.tap(".sourceOptions summary")
        await p.tap("#findTitle")
        await p.fill("#query","Test reel")
        await p.tap("#go")
        await p.tap(".results button")
        await p.tap("#preview")
        await p.waitForSelector("#sample:visible,#error:visible",{timeout:20000})
        if(await p.isVisible("#error"))throw Error(name+" preview: "+await p.innerText("#error"))
        await p.waitForFunction(()=>{
          const image=document.querySelector("#sample")
          if(!image?.naturalWidth)return false
          const box=image.getBoundingClientRect(), dialog={top:0,bottom:innerHeight}
          return box.top>=dialog.top-1 && box.bottom<=dialog.bottom+1
        })
        await fits("editor")
        await snapshot("editor")
        await p.locator("#save").scrollIntoViewIfNeeded()
        await p.locator("#save").tap({trial:true})
        assert.deepEqual(errors,[])
        console.log("PASS",name,width,height)
      }catch(error){
        await snapshot("failure")
        throw error
      }finally{await p.context().close()}
    }
  }
}

async function openOptions(page){
  const summary=page.locator(".moreActions summary")
  await summary.waitFor()
  if(!await summary.evaluate(el=>el.parentElement.open))await summary.click()
}
