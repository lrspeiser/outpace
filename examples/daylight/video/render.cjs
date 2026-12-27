// Compose unmodified native recordings with the real Daylight viewer loaded from each run.
// Usage: node render.cjs session-directory frames-directory [preview]
const fs=require('node:fs'), path=require('node:path'), assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const {chromium}=require('playwright-core');
const [src,out,preview]=process.argv.slice(2);
const fps=12, duration=98.56;
const session=(...p)=>path.join(src,...p);
const read=p=>fs.readFileSync(p,'utf8');
const log=read(session('timeline.jsonl')).trim().split('\n').map(JSON.parse);
const events=Object.fromEntries(log.map(row=>[row.event,row.uptime]));
const frames=fs.readdirSync(session('frames')).filter(f=>f.endsWith('.jpg')).sort((a,b)=>parseFloat(a)-parseFloat(b));
const prompts=JSON.parse(read(session('workspace/desktop/chat-history.json'))).messages.filter(m=>m.role==='user').map(m=>m.text);
assert.equal(prompts.length,3);
const v2=session('workspace/v2');
const parts={};
for(const dir of fs.readdirSync(v2)){
  const source=path.join(v2,dir,'source.json');
  if(fs.existsSync(source)){
    const {stage,kind,ceiling}=JSON.parse(read(source));
    if(kind==='daylight.template'){
      assert.equal(ceiling,90);
      parts[stage]=path.dirname(source);
    }
  }
}
for(const stage of ['assembly','test']){
  const opened=log.find(row=>row.event===stage+'-opened');
  assert.equal(opened.lampParts,11);assert.equal(opened.lampFromChat,true);
}
const kit=path.join(parts.test,'daylight-kit.zip');
const report=JSON.parse(execFileSync('unzip',['-p',kit,'Daylight/simulation.json']));
assert.match(report.board,/parity passed.*29 holes and 45 traces/);
assert.deepEqual(report.pwm_percent,{ceiling:90,night:90,office:53,sunlight:5,manual:90});
const names=execFileSync('unzip',['-Z1',kit],{encoding:'utf8'}).trim().split('\n');
for(const name of ['Daylight-fabrication.zip','buy.csv','DigiKey.csv','firmware/daylight.hex','BUILD.md'])
  assert(names.includes('Daylight/'+name));
assert.equal(names.filter(n=>n.endsWith('.stl')).length,5);

const clamp=x=>Math.min(1,Math.max(0,x));
const mix=(a,b,x)=>a+(b-a)*clamp(x);
const ease=x=>.5-.5*Math.cos(Math.PI*clamp(x));
const segment=(t,a,b)=>clamp((t-a)/(b-a));
// Times reference the recorded narration with the listening pauses in build.sh.
// Each stop is film seconds, native capture time and a crop [center x, center y, width].
const full=[710,396,1420], split=[820,407,1185], prompt=[504,672,670];
const keys=[];
for(const [stage,t0,typed,submit,done,open] of [
  ['base',0,7.7,10.75,14.2,null],
  ['assembly',20.05,24.4,27.3,30.2,34.2],
  ['test',44.45,48.9,52.7,60.2,66.85]
]){
  const e=s=>events[stage+'-'+s];
  const first=stage==='base', last=stage==='test';
  const view=first?[829,454,800]:prompt;
  keys.push([t0,first?events.record:e('begin')-.45,first?full:split],
            [typed-3, e('begin'),view],[typed,e('typed')+.17,view],
            [submit-.08,e('submit')-.48,view],
            [submit,e('submit')-.24,view],
            // Omit the connection handshake and speed up the agent wait.
            [submit+.14,e('submit')+5,first?[832,590,1000]:prompt],
            [mix(submit,done,.57),mix(e('submit'),e('done'),.65),first?[832,590,1000]:prompt],
            [done-.33,e('done')-1,split],[done,e('done'),split]);
  if(first)keys.push([17.25,e('done')+.8,split],[19.9,e('done')+2,[1048,439,710]]);
  if(open)keys.push([done+.6,e('done')+.1,split],
                   [done+1.65,e('done')+.2,[561,last?540:446,669]],
                   [open-1.55,e('done')+.25,[561,last?540:446,669]],
                   [open-.1,e('open'),[561,last?540:446,669]]);
}
function nativeShot(t){
  const i=keys.findLastIndex(k=>k[0]<=t), [a,srcA,viewA]=keys[i];
  const [b,srcB,viewB]=keys[i+1]||[a+1,srcA,viewA];
  const x=segment(t,a,b);
  const stamp=mix(srcA,srcB,x);
  const f=frames.findLast(file=>parseFloat(file)<=stamp)||frames[0];
  const [cx,cy,width]=viewA.map((v,j)=>mix(v,viewB[j],ease(x)));
  const scale=1440/width;
  const left=Math.min(0,Math.max(1440-1420*scale,720-cx*scale));
  const top=Math.min(0,Math.max(804-855*scale,402-cy*scale));
  return {f,transform:'translate('+left+'px,'+top+'px) scale('+scale+')'};
}

const headers=[
  [0,'Outpace','New project   /   Design chat   ·   Development build'],
  [3.7,'Prompt 1',prompts[0]],
  [10.75,'Sped up','The template supplies the board, firmware and dimensions.'],
  [14.2,'Base','Six parts   ·   122 mm base   ·   No solid overlaps'],
  [20.05,'Prompt 2',prompts[1]],
  [27.3,'Sped up','Adding the arm, shade, LED and sensor'],
  [30.2,'Assembly','Open wiring & build kit'],
  [34.2,'3D wiring','Ghost shell changes transparency. The printed parts stay in place.'],
  [39.3,'3D wiring','J2   Green wires to the sensor      /      J5   Gold wires to the LED'],
  [44.45,'Design chat','Close the wiring window and return to the same project.'],
  [45.6,'Prompt 3',prompts[2]],
  [52.7,'Sped up','Checking the board in KiCad and reading back the exported files'],
  [60.2,'KiCad','29 holes and 45 traces match the design.'],
  [65,'Check','Open wiring & build kit'],
  [66.85,'Simulation','Set ambient light to Night, Office, then Sunlight.'],
  [71.5,'Simulation','LED output drops from 90% to 53% to 5%.'],
  [76.45,'Manual','Switch off Auto-dim to hold the dial setting.'],
  [79.65,'Schematic','J2 and R1 feed the LIGHT signal to the controller.'],
  [83.67,'PCB layout','Select LIGHT to highlight the sensor connection.'],
  [86.95,'Build','Drag Separation to inspect the five printed pieces and six electronics models.'],
  [90.6,'Build kit','Download the project files and review BUILD.md before making a prototype.']
];

async function film(){
  fs.mkdirSync(out,{recursive:true});
  const browser=await chromium.launch({
    executablePath:process.env.CHROME||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    headless:true,args:['--enable-unsafe-swiftshader']});
  try{
    const page=await browser.newPage({viewport:{width:1440,height:900},offline:true,acceptDownloads:true});
    const failures=[];
    page.on('pageerror',e=>failures.push(e.message));
    await page.setContent(`<style>${read(path.join(__dirname,'story.css'))}</style>
      <header><b>Daylight</b><i></i><small></small><div id="caption"></div></header>
      <div id="stage"><img id="app"><iframe hidden></iframe>
      <div id="pointer" hidden><svg width="21" height="25" viewBox="0 0 21 25"><path d="M1 1L19 14L12 15L16 22L12 24L8 16L2 22Z" fill="#fff" stroke="#071215" stroke-width="1.4"/></svg></div>
      <div id="files" hidden><small>Inside the download</small><h1>Daylight-kit.zip</h1>
      <dl><dt>print/</dt><dd>Five STL files</dd>
      <dt>Daylight-fabrication.zip</dt><dd>Gerbers and drill files for the bare board</dd>
      <dt>firmware/daylight.hex</dt><dd>Program the ATtiny85</dd>
      <dt>buy.csv   +   DigiKey.csv</dt><dd>Materials and board components</dd>
      <dt>BUILD.md</dt><dd>Assembly and bench checks</dd></dl>
      <p>Digital checks passed. Physical testing is still pending.</p></div></div>`);
    let loaded,frame,lastFile,downloaded=false;
    const saves=new Set([0,6,12,16,19,23,29,32,34.6,36,40,47,57,63,68,70,72,78,81,85,89,94]);
    for(let n=0;n<Math.ceil(fps*duration);n++){
      const t=n/fps;
      const capture=!preview||[...saves].some(s=>Math.round(s*fps)===n);
      const viewer=t>=66.85?'test':t>=34.2&&t<44.45?'assembly':null;
      if(viewer&&viewer!==loaded){
        const b64=file=>fs.readFileSync(path.join(parts[viewer],file)).toString('base64');
        // WKWebView injects the checked mesh and the native save panel writes this zip.
        // For offline Chrome, give the viewer the same bytes via its browser download link.
        const html=read(session('Daylight.html')).replace('<head>',`<head><script>window.daylightMesh='${b64('assembly.glb')}';window.daylightLimit=90;<\/script>`)
          .replace(/(id="kit"[^>]+;base64,)[^"]+/,(_,prefix)=>prefix+b64('daylight-kit.zip'));
        await page.evaluate(html=>{const node=document.querySelector('iframe');node.hidden=false;node.srcdoc=html},html);
        frame=page.frames()[1];
        await frame.waitForSelector('#model canvas');
        await frame.waitForFunction(()=>typeof wiringScene!=='undefined'&&Object.keys(wiringScene.items).length===11);
        loaded=viewer;
      }
      if(!capture&&!viewer)continue;
      const [,phase,caption]=headers.findLast(h=>h[0]<=t);
      const shot=viewer?{}:nativeShot(t);
      if(shot.f&&lastFile!==shot.f){
        lastFile=shot.f;
        shot.data='data:image/jpeg;base64,'+fs.readFileSync(session('frames',shot.f)).toString('base64');
      }
      await page.evaluate(async({phase,caption,shot,viewer,t})=>{
        document.querySelector('small').textContent=phase;
        document.querySelector('#caption').textContent=caption;
        const img=document.querySelector('#app');
        img.hidden=!!viewer;
        document.querySelector('iframe').hidden=!viewer;
        document.querySelector('#pointer').hidden=!viewer||t>92;
        document.querySelector('#files').hidden=t<92;
        if(shot.data){img.src=shot.data;await img.decode()}
        if(shot.transform)img.style.transform=shot.transform;
      },{phase,caption,shot,viewer,t});
      if(viewer){
        const point=await frame.evaluate(t=>{
          const el=q=>document.querySelector(q);
          const moves=t<45?[[35.05,'#ghost'],[38.4,'#ghost']]:
            [[67.62,'[data-light="5"]'],[69.14,'[data-light="48"]'],[70.65,'[data-light="95"]'],
             [77.68,'#auto'],[79.72,'[data-tab=sch]'],[83.7,'[data-tab=board]'],
             [85.05,'LIGHT'],[87.12,'[data-tab=build]'],[88.1,'#spread'],[91.7,'#kit']];
          const control=id=>id==='LIGHT'?[...document.querySelectorAll('#net button')].find(b=>b.textContent==='LIGHT'):el(id);
          const center=id=>{const r=control(id).getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]};
          let pos=window.lastPos||[800,168];
          for(const [time,id] of moves){
            if(t<time-.5)break;
            const next=center(id);
            if(id==='#spread'){
              const r=el(id).getBoundingClientRect();
              const s=Math.min(1,Math.max(0,(t-time)/1.62));
              const value=Math.round(50-50*Math.cos(s*Math.PI));
              next[0]=r.x+7+(r.width-14)*value/100;
              if(t>=time){
                el(id).value=value;
                el(id).dispatchEvent(new Event('input',{bubbles:true}));
              }
            }
            if(t<time){
              const k=(t-time+.5)*2;
              return {x:pos[0]*(1-k)+next[0]*k,y:pos[1]*(1-k)+next[1]*k};
            }
            if(time>(window.lastClick||0)){
              if(id!=='#kit'&&id!=='#spread')control(id).click();
              window.lastClick=time;
            }
            pos=next;
          }
          window.lastPos=pos;
          return {x:pos[0],y:pos[1]};
        },t);
        await page.evaluate(({x,y})=>{const p=document.querySelector('#pointer');p.style.left=x+'px';p.style.top=y+'px'},point);
        if(t>=91.7&&!downloaded){
          const event=page.waitForEvent('download');await frame.click('#kit');
          const saved=await event;
          assert.deepEqual(fs.readFileSync(await saved.path()),fs.readFileSync(kit));
          downloaded=true;
        }
      }
      if(capture)await page.screenshot({type:'jpeg',quality:94,path:path.join(out,String(n).padStart(4,'0')+'.jpg')});
      if(n%120===0)console.log(t,'seconds');
    }
    assert(downloaded);assert.deepEqual(failures,[]);
  }finally{await browser.close()}
}
film().catch(e=>{console.error(e);process.exitCode=1});
