// The Troop. Draw each pose from geometry so the clean reels can be captioned again.
function pose(index, frame, words) {
  const c = document.querySelector("canvas").getContext("2d")
  const ink="#221e39", white="#fff9e8", pink="#ff6582", gold="#ffce40", mint="#86e7ae"
  const t=frame*Math.PI/12, s=Math.sin(t), b=Math.cos(t*2), u=Math.sin(t*2)
  function paint(fill, w=5, stroke=ink) {
    if(fill){ c.fillStyle=fill;c.fill() }
    if(w){c.lineWidth=w;c.strokeStyle=stroke;c.stroke()}
  }
  function oval(x,y,rx,ry,fill,w=5,rot=0) {
    c.beginPath();c.ellipse(x,y,rx,ry,rot,0,2*Math.PI);paint(fill,w)
  }
  function box(x,y,w,h,r,fill,l=5) {
    c.beginPath();c.roundRect(x,y,w,h,r);paint(fill,l)
  }
  function path(d,fill,w=5,stroke=ink) {
    const p=new Path2D(d)
    if(fill){c.fillStyle=fill;c.fill(p)}
    if(w){c.lineWidth=w;c.strokeStyle=stroke;c.stroke(p)}
  }
  function at(x,y,r,f,k=1){c.save();c.translate(x,y);c.rotate(r);c.scale(k,k);f();c.restore()}
  function sparkle(x,y,k,f=white){
    at(x,y,0,()=>path("M0 -21 Q3 -2 16 0 Q2 4 0 21 Q-3 3 -16 0 Q-4 -2 0 -21",f,2.5),k)
  }
  function heart(x,y,k,r=0,f=pink) {
    at(x,y,r,()=>path("M0 32 C-82 -12 -24 -49 0 -19 C24 -49 82 -12 0 32Z",f),k)
  }
  function face(x,y,k=1){
    at(x,y,0,()=>{
      for(let d of [-1,1]) {
        oval(d*32,0,7,b<-.94?2:16,ink,0)
        oval(d*48,20,13,7,"#ff867d",0)
      }
      path("M-17 14 Q0 26 17 14 C14 47 -14 47 -17 14Z",ink,4)
      path("M-9 30 Q0 22 9 30 Q0 40 -9 30",pink,0)
    },k)
  }
  const bg=["#ffb8d1","#8981eb","#8de1eb","#ff9a63","#93d4ff","#ffd255","#61cec4","#b2a0fa"][index]
  c.save();c.scale(1.5,1.5);c.lineCap="round";c.lineJoin="round"
  box(0,0,480,360,0,bg,0)
  if(index%2===0){
    at(240,175,.07*s,()=>{
      for(let i=0;i<18;i++){c.rotate(Math.PI/9);path("M0 0 L-30 -340 H30 Z","#ffffff30",0)}
    })
  } else {
    for(let j=0;j<14;j++)for(let i=0;i<15;i++)
      oval(i*36+j%2*18,j*28,3,3,"#ffffff32",0)
  }
  if(index===0){ // an orange tabby, caught in the act
    at(240,192+6*b,.1*s,()=>{
      path("M-132 145 Q-100 65 -90 33 L86 33 Q113 66 136 145","#f78b2e")
      oval(0,117,73,63,white,0)
      path("M-130 -26 L-125 -135 Q-124 -162 -98 -143 L-48 -101 Q-4 -112 53 -100 L110 -142 Q128 -155 130 -125 L132 -28 C178 106 -163 115 -130 -26Z","#ff9b34",6)
      path("M-107 -65 L-105 -119 L-66 -87 Z M77 -87 L110 -119 L110 -59Z","#ff737c",3)
      path("M-35 -99 Q-27 -40 -16 -101 L-4 -102 Q7 -33 15 -102 L25 -101 Q36 -47 46 -99","#c85c21",0)
      for(const d of [-1,1])at(d*55,-19,0,()=>{
        oval(0,0,44,46,white)
        oval(14*s,-2,22,32,ink,0)
        oval(14*s+7,-16,6,8,white,0)
        for(let i=0;i<3;i++)path("M"+d*46+" "+(i*11+29)+" l"+d*57+" "+(i*14-10),null,4)
      })
      oval(0,37,42,22,white,0)
      path("M-10 18 H10 Q0 38 -10 18Z",pink,4)
      path("M0 28 Q-6 42 -19 33 M0 28 Q6 42 19 33",null,4)
    })
    at(406,85,-.15*s,()=>{c.font="900 80px Arial Black"; c.fillStyle=ink;c.fillText("?",-20,20)})
  }
  if(index===1){ // ambling ghost
    for(let i=0;i<6;i++)sparkle(40+i*78,50+150*(i%2),.45+.25*Math.sin(i+t),gold)
    at(242+s*42,170+b*12,.1*s,()=>{
      path("M-118 86 Q-89 50 -99 -11 C-120 -162 113 -157 98 -6 Q94 46 122 96 Q103 121 64 91 Q29 130 -3 98 Q-35 125 -61 93 Q-110 118 -118 86Z",white,6)
      path("M-78 7 C-157 -45 -152 38 -97 61 M74 10 C156 -49 146 39 98 61",white,6)
      face(6,-33,1.25)
      path("M-61 -75 Q-45 -94 -23 -93",null,9,"white")
    })
  }
  if(index===2){ // pond life
    for(let i=0;i<5;i++)oval(i*118,277+i%2*23,94,31,"#49b683",4)
    at(239,201+3*b,0,()=>{
      oval(0,88,113,90,"#80cf5e")
      oval(0,115,80,87,"#d3f899",0)
      path("M-126 -22 C-150 -118 -49 -165 -6 -95 C47 -165 149 -118 124 -20 C218 102 -221 109 -126 -22Z","#92da65",6)
      for(let d of [-1,1]){
        oval(d*72,-65,43,43,white)
        oval(d*72+12*s,-61,15,23,ink,0)
        path("M"+(d*72-43)+" -68 a43 43 0 0 1 86 0Z","#75bc53")
        oval(108*d,-6,20,10,"#ffa796",0)
      }
      path("M-71 11 Q0 6 71 11",null,6)
      at(0,85+9*s,0,()=>{
        oval(50,-5,31,24,white);oval(53,-5,14,11,"#92da65")
        box(-57,-41,114,82,19,white)
        oval(0,-39,54,11,"#8b4a36")
        heart(1,-1,.39)
        oval(-64,5,29,18,"#92da65");oval(65,5,29,18,"#92da65")
      })
    })
  }
  if(index===3){ // star with a very good attitude
    at(242,167+10*b,.12*s,()=>{
      path("M-42 -58 Q0 -205 45 -58 Q211 -65 77 35 Q128 187 0 91 Q-131 183 -78 32 Q-220 -68 -42 -58Z",gold,7)
      box(-90,-32,78,53,17,ink);box(8,-32,78,53,17,ink)
      path("M-13 -17 H10 M-100 -31 H99",null,9)
      path("M-73 5 l23 -26 M-55 6 l22 -25 M26 5 l23 -26 M46 5 l22 -26",null,7,"#817da3")
      path("M-24 42 Q5 69 31 36",null,6)
    })
    for(let i of [-1,1])at(240+i*169,107,0,()=>path("M-17 -15 L-2 -60 L4 -28 L22 -43 L0 16 L-4 -12Z",white),.9+b*.09)
  }
  if(index===4){ // floating hearts
    for(let i=0;i<6;i++)heart(39+i*81,330-(frame*5+i*75)%360,.42,.2*s,white)
    at(240,163,.13*s,()=>{
      heart(0,0,3.4+.18*u,0,"#ff526a")
      path("M-94 -40 Q-80 -69 -54 -62",null,11,"#ffb6b5")
      face(0,3,1.1)
    })
  }
  if(index===5){ // popcorn
    at(240,185,.06*u,()=>{
      box(-87,-34,174,165,18,white)
      for(let i=-2;i<3;i++)box(i*35-9,-32,18,161,1,"#fa4c43",0)
      for(let i=0;i<13;i++){
        let y=i<6?-53:-77
        at(-94+(i%7)*31,y-20*Math.sin(t*2+i)**2-(i%3===0?30*(1+b):0),s,()=>{
          path("M-16 7 C-42 -5 -17 -34 -5 -23 C9 -44 36 -20 21 -6 C46 8 12 33 4 19 C-12 40 -34 19 -16 7Z",white,3)
          oval(0,0,7,6,gold,0)
        })
      }
      box(-90,-46,180,22,6,"#fa4c43")
      oval(0,43,68,54,white,4)
      face(0,28,.9)
    })
  }
  if(index===6){ // a sleepy fried egg
    at(243,179,.13*s,()=>{
      path("M-163 8 C-177 -67 -90 -34 -76 -91 C-54 -161 65 -120 77 -80 C99 -41 159 -75 164 -2 C185 83 69 63 43 108 C12 149 -79 94 -85 64 Q-157 75 -163 8Z",white,6)
      oval(-4,-6,84,72+6*b,gold)
      path("M-58 -37 Q-43 -55 -27 -55",null,9,white)
      path("M-53 -8 q17 18 33 0 M14 -8 q17 18 33 0",null,5)
      oval(-2,23,10,11+6*b,ink,0)
    })
    at(355,93+10*s,.18,()=>{c.fillStyle=ink;c.font="900 50px Arial Black";c.fillText("Z",-2,0);c.font="900 32px Arial Black";c.fillText("Z",36,-31)})
  }
  if(index===7){ // saucer
    for(let i=0;i<7;i++)sparkle(42+i*65,47+(i*71)%230,.5+.3*Math.sin(t+i))
    at(241+48*s,146+13*b,.14*u,()=>{
      path("M-49 60 L-114 240 H114 L48 60","#fff68fa3",0)
      oval(0,-4,94,101,"#bff7fa")
      oval(0,-4,61,65,mint)
      for(let d of [-1,1])oval(29*d,-11,12,25,ink,0,.6*d)
      path("M-12 17 Q0 27 12 17",null,4)
      oval(0,50,153,38,"#7970bd")
      oval(0,39,153,38,"#e1dfff")
      for(let i=-2;i<3;i++)oval(i*55,58-i*i*4,10,9,(frame+3*i)%8<4?gold:pink,3)
    })
  }
  for(let d of [-1,1]){
    sparkle(240+d*186,159-53*d,.77+.25*u)
    sparkle(240+d*152,139+95*d,.52+.23*s,gold)
  }
  if(words) at(240,319,-.03,()=>{
    c.fillStyle=white;c.strokeStyle=ink;c.textAlign="center";c.lineWidth=10
    c.font="900 43px Arial Black, sans-serif"
    c.strokeText(words,0,0,425);c.fillText(words,0,0,425)
  })
  c.restore()
  return c.canvas.toDataURL().split(",")[1]
}
