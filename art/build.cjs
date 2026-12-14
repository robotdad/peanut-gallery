// Offline build only. Playwright draws original loops, FFmpeg encodes the reels and shareable stickers.
const {chromium}=require("playwright")
const {spawnSync}=require("node:child_process")
const fs=require("node:fs"), path=require("node:path")
const dir=path.resolve(__dirname,"../../projects/loop-troop/starters")
const names=["Wait, what?", "Just vibing", "I see.", "Nailed it!", "Love you!", "Spill the tea", "Five more minutes", "I'm out"]
async function main(){
  fs.mkdirSync(dir,{recursive:true})
  const browser=await chromium.launch()
  try {
    const page=await browser.newPage()
    await page.setContent('<canvas width="720" height="540"></canvas>')
    await page.addScriptTag({path:path.join(__dirname,"loops.js")})
    for(const [i,name] of names.entries()){
      for(const sticker of [true,false]){
        const frames=[]
        for(let f=0;f<24;f++)frames.push(Buffer.from(await page.evaluate(args=>pose(...args),[i,f,sticker?name.toUpperCase():""]),"base64"))
        const args=sticker?["-filter_complex","scale=480:-1:flags=lanczos,split[a][b];[a]palettegen[p];[b][p]paletteuse=dither=bayer","-loop","0"]:["-pix_fmt","yuv420p","-c:v","libx264","-crf","14"]
        const file=path.join(dir,name.replace(/[?]/g,"")+(sticker?".gif":".mp4"))
        const r=spawnSync("ffmpeg",["-loglevel","error","-y","-f","image2pipe","-framerate","12","-i","-",...args,file],{input:Buffer.concat(frames)})
        if(r.status!==0)throw Error(r.error||r.stderr)
        console.log(file)
      }
    }
  }finally{await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})
