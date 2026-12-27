// Drive the real local example, including both WebGL scenes, with a fixed time base.
// node render.cjs /scratch/Daylight.html /scratch/frames [preview]
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright-core');
const [html, destination, preview] = process.argv.slice(2);
const fps = 12;
const shot = n => path.join(destination, String(n).padStart(4,'0')+'.jpg');

async function film() {
  fs.mkdirSync(destination, {recursive:true});
  const browser = await chromium.launch({
    executablePath: process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    headless:true, args:['--enable-unsafe-swiftshader']
  });
  try {
    const page = await browser.newPage({viewport:{width:1280,height:800},offline:true});
    page.on('pageerror',e=>console.error(e));
    // Expose only the camera on the in-memory copy so we can orbit without mouse timing.
    const source = fs.readFileSync(html,'utf8').replace('reset();shade();redraw();update();',
      'window.rig={camera,orbit,render};reset();shade();redraw();update();');
    await page.setContent(source);
    await page.addStyleTag({path:path.join(__dirname,'story.css')});
    for(const name of ['install','check']){
      const data = fs.readFileSync(path.join(path.dirname(html),name+'.png')).toString('base64');
      await page.evaluate(({name,data})=>{
        const panel = document.createElement('img');
        panel.id=name;
        panel.className='mac';
        panel.src='data:image/png;base64,'+data;
        panel.hidden=true;
        document.querySelector('section').append(panel);
      },{name,data});
    }
    await page.evaluate(() => {
      document.querySelector('main').insertAdjacentHTML('beforeend','<div id="story"></div>');
      document.querySelector('[data-tab=build]').click();
      if(!window.rig || !kitScene || Object.keys(kitScene.items).length!==11) throw Error('WebGL or sample missing');
      for(const [ambient,expected] of [[5,230],[48,135],[95,14]])
        if(sample(ambient,90,true).pwm!==expected) throw Error('Update narration and captions');
    });
    const times = preview ? [0,5,7.9,9.8,12,13.7,15.8,19,22.8,25,29.5,33.9,36.2,39.3,45,49,55,60,63,68,72,74,77,84] :
      Array.from({length:Math.ceil(fps*85.5)},(_,i)=>i/fps);
    let previous;
    for(const t of times){
      const n=Math.round(t*fps);
      if(!preview && n%120===0) console.log(t,'seconds');
      const frame=shot(n);
      if(fs.existsSync(frame)) fs.unlinkSync(frame);
      // Reuse held shots at full quality.
      if(!preview && [[42.4,46.95],[47.2,48.1],[48.5,51],[51.4,53.6],[54,57],[57.4,58.25],[58.6,59.5],[60,61.15],[61.5,65.65]]
        .some(([lo,hi])=>t>=lo && t<hi)) {
        fs.linkSync(previous,frame);
        continue;
      }
      await page.evaluate(storyboard,t);
      await page.screenshot({path:frame, type:'jpeg', quality:96,animations:'disabled'});
      previous=frame;
    }
  } finally {await browser.close()}
}

function storyboard(t){
  const smooth=(lo,hi)=>{
    const v=clamp((t-lo)/(hi-lo),0,1);
    return v*v*(3-2*v);
  };
  const view=name=>{if(tab!==name) document.querySelector('[data-tab='+name+']').click()};
  const toggle=(id,on)=>{if(($(id).getAttribute('aria-pressed')==='true')!==on) $(id).click()};
  const controls=t>=28.9 && t<41 || t>=78.65;
  $('story').hidden=controls;
  document.querySelector('aside').hidden=!controls;
  document.body.classList.toggle('wide',!controls);
  const card=(eyebrow,title,desc,rows=[])=>{
    $('story').innerHTML='<div class="eyebrow">'+eyebrow+'</div><h2>'+title+'</h2><p>'+desc+'</p>'+
      rows.map(([key,value,hot])=>'<div class="fact '+(hot?'hot':'')+'"><strong>'+key+'</strong><span>'+value+'</span></div>').join('');
  };
  const mark=(id,yes)=>$(id).classList.toggle('focus',yes);
  $('install').hidden=t<51.2 || t>=57.15;
  $('check').hidden=t<57.15 || t>=61.3;
  document.body.classList.toggle('setup',t>=51.2 && t<61.3);
  mark('kit',t>=69.4 && t<78.65);
  mark('ghost',t>=21.3 && t<23);
  mark('limit',t>=29 && t<31.3);
  mark('auto',t>=37.3 && t<39.5);
  $('light').value=Math.round(t<4.3 ? 5+90*smooth(.7,3.6) :
    t<41 ? 5+43*smooth(32.8,33.4)+47*smooth(34.8,35.45) :
    t<78.65 ? 48 : 48-43*smooth(80.5,81.5)+90*smooth(81.95,84));
  $('limit').value=Math.round(t<21 ? 90 : t<31 ? 48+42*smooth(29.2,30.7) : 90);
  $('auto').checked=!(t>=38.3 && t<41);
  update();
  document.querySelector('footer span').textContent=t>=78.65 ?
    'Bench test to perform   /   Simulated response shown   /   5 V prototype' :
    'Outpace   /   Daylight   /   Development build     ·     5 V prototype     ·     Simulation';
  if(t<4.3 || (t>=21 && t<41) || t>=78.65) {
    view('lamp');
    toggle('ghost',t>=22.15 && t<41);
    toggle('labels',t>=22.15 && t<41);
    const angle=t<4.3 ? -.42+t*.21 : t<41 ? -.35+.90*smooth(21,29)+.14*smooth(29,41) : .6-.72*smooth(78,85);
    rig.camera.position.set(10.1*Math.sin(angle),5.95,10.1*Math.cos(angle));
    rig.orbit.target.set(.06,2.1,0);rig.orbit.update();rig.render();
    if(t<4.3) card('OUTPACE  /  PROJECT 01','Daylight','A lamp that dims as the room gets brighter.',
      [['LED output',$('power').textContent,true],['Power','5 V DC'],['Control','ATtiny85']]);
    else if(t<28.9) card('02   /   WIRING STUDY','Inside the shell','Follow the two pairs through the arm. The routing view is illustrative.',
      [['J2  ·  Photocell','Input',t<26],['J5  ·  White LED','Output',t>=26],['J4  ·  Display','I²C']]);
  } else if(t<21 || t>=65.8) {
    view('build');
    const {camera,items,orbit,render}=kitScene;
    const intro=t<21;
    const spread=intro?0:t<69.4?75*smooth(65.8,67.8):75*(1-smooth(69.4,71.5));
    $('spread').value=Math.round(spread);
    kitScene.draw();
    document.querySelector('#build .sceneNote').hidden=intro;
    const starts={base:6.75,controller:8.55,socket_and_mcu:9.35,screen:10.7,dial:10.35,
      housing:11.8,arm:13.95,cover:14.8,shade:15.2,led:15.85,photocell:16.9};
    for(const [id,mesh] of Object.entries(items)){
      const start=starts[id];
      if(!Number.isFinite(start)) throw Error('Unknown part '+id);
      mesh.visible=!intro || t<6.75 || t>=start;
      if(intro && t>=6.75){
        const fly=1-smooth(start,start+.76);
        mesh.position.set(id==='shade'?fly*67:0,fly*(id==='base'?28:id==='housing'?28:55),id==='cover'?-45*fly:0);
      }
    }
    const low=t>=6.75 && t<21 ? 1-smooth(13.4,14.95) : 0;
    const detail=t>=6.75 && t<21 ? smooth(16.6,18.65) : 0;
    const a=intro ? .95-.6*smooth(4.3,7)-.87*smooth(7,13.5)+.97*smooth(13.5,18) : .9-1.5*smooth(65.8,78.65);
    const r=388-low*190-detail*265;
    camera.position.set(r*Math.sin(a)+47*detail,235-66*low+32*detail,r*Math.cos(a));
    orbit.target.set(4+43*detail,87-low*67+detail*75,0);
    orbit.update();render();
    if(t<6.75) card('01   /   START HERE','Open Daylight','Choose Open Daylight lamp on the welcome screen, then select Build.',
      [['Printed parts','05',true],['Electronics models','06']]);
    else if(t<14) card('01   /   ENCLOSURE','Make room','Seat the PCB above the floor. Leave clearance for solder joints and cables.',
      [['Base','Ø 122 mm',t<8.55],['PCB','55.88 × 35.56 mm',t>=8.55&&t<10.4],['Dial hole','Ø 8.4 mm',t>=10.4&&t<11.8],['OLED window','30 × 12 mm',t>=11.8]]);
    else if(t<21) card('01   /   LIGHT PATH',t<17?'Route the wires':'Look upward',t<17?'The arm prints with its channel open. A separate cover closes the back.':'The photocell faces the room. Check for stray light from the LED on the bench.',
      [['Photocell','Above',t>=17],['White LED','Below',t<17]]);
    else if(t<69.4) card('05   /   DIGITAL FIT','Five print files','The STEP assembly reopened with 11 valid solids. All 55 pairs passed the nominal overlap check.',
      [['Closed meshes','5 / 5',true],['Physical fit','Pending']]);
    else if(t<73.55) card('06   /   BUILD KIT','Order the PCB','Review Daylight-fabrication.zip in the board shop preview before ordering.',
      [['Copper layers','02',true],['Plated drills','29'],['Substrate','1.6 mm FR-4']]);
    else if(t<76.05) card('06   /   SOURCING','Buy the parts','Import DigiKey.csv for the board parts. Open buy.csv for the display, sensor, wire and hardware.',
      [['U1','ATTINY85-20PU',true],['J2','Adafruit 161'],['J4','Adafruit 4440']]);
    else card('06   /   FIRMWARE','Flash the chip','Program the loose ATtiny85 before inserting it into the socket.',
      [['Image','daylight.hex',true],['Clock','1 MHz'],['Programmer','USBtiny']]);
  } else {
    view(t<47?'sch':'board');
    if(t<47) card('03   /   SCHEMATIC','Read the light','Brighter light lowers the photocell resistance. The voltage at LIGHT rises.',
      [['J2','Photocell'],['R1','10 kΩ'],['U1  ·  Pin 2','ADC3',true]]);
    else {
      const net=t>=48.25 && t<51.2?'LIGHT':'All';
      if(chosen!==net) all('#net button').find(b=>b.textContent===net).click();
      if(t<51.2) card('03   /   TWO LAYERS','Trace LIGHT','Click the net name to isolate the copper between the sensor, the resistor and the chip.',
        [['Sensor','J2.2',true],['Divider','R1.1'],['Input','U1.2',true]]);
      else if(t<57.15) card('04   /   MAC SETUP  ·  RECAP','Check for KiCad',t<53.7?'Outpace checks the Mac application folders and the command line.':'Choose Download & Install KiCad. Outpace verifies the download and the application signature.',
        [['Version','10.0.9'],['Download','1.41 GB',t>=53.7],['Location','~/Applications']]);
      else if(t<61.3) card('04   /   KICAD 10.0.9','Run the checks','Select Check lamp in KiCad to repeat the checks on the bundled files.',
        [['Schematic  ·  ERC','Passed',true],['Board  ·  DRC','Passed',t>=58.45],['Schematic parity','Passed',t>=59.8]]);
      else card('05   /   FABRICATION','Read it back','Outpace compared the exported drill file and straight copper traces with the PCB design.',
        [['Plated drills','29 / 29',true],['Front segments','33 / 33',true],['Back segments','12 / 12',true]]);
    }
  }
}

film().catch(e=>{console.error(e); process.exitCode=1});
