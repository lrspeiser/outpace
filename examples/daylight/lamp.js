'use strict';
const $ = id => document.getElementById(id);
const all = css => [...document.querySelectorAll(css)];
const press=(el,on)=>el.setAttribute('aria-pressed',String(on));
const clamp=(v,lo,hi)=>Math.min(hi,Math.max(lo,v));
const pct=v=>Math.round(v*100)+'%';
if(window.webkit?.messageHandlers?.saveDaylight) $('download').onclick=e=>{
  e.preventDefault(); window.webkit.messageHandlers.saveDaylight.postMessage('save');
};
if(window.webkit?.messageHandlers?.saveDaylight) $('kit').onclick=e=>{
  e.preventDefault(); window.webkit.messageHandlers.saveDaylight.postMessage('kit');
};
let tab='lamp', chosen='All', front=true, back=true;
let redraw=()=>{}, changeLight=()=>{};
for(const b of all('[data-tab]')) b.onclick=()=>{
  tab=b.dataset.tab;
  for(const n of all('[data-tab]')) {
    press(n,n===b);
    $(n.dataset.tab).hidden=n!==b;
  }
  if(tab==='build') drawKit(); else redraw();
};
$('zoom').onclick=()=>document.querySelector('.sheet svg').style.width='185%';
$('fit').onclick=()=>document.querySelector('.sheet svg').style.width='100%';
for(const label of ['All',...new Set(layout.tracks.map(t=>t[0]))]){
  const b=document.createElement('button'); b.textContent=label;
  b.onclick=()=>{chosen=label;paintPCB()}; $('net').append(b);
}
$('front').onclick=()=>{front=!front;paintPCB()};
$('back').onclick=()=>{back=!back;paintPCB()};
function paintPCB(){
  press($('front'),front);press($('back'),back);
  all('#net button').forEach(b=>press(b,chosen===b.textContent));
  const match=n=>chosen==='All'||chosen===n;
  let html='<rect x="0" y="0" width="44" height="28" rx=".3" stroke="#76d5b9" stroke-width=".14" fill="#113f3b"/>';
  const refs=[];
  for(const [net,z,path] of layout.tracks){
    if(z?!back:!front)continue;
    html+='<polyline points="'+path.map(p=>p.join(',')).join(' ')+'" stroke="'+(z?'#60b7ff':'#ff967c')+'" fill="none" stroke-width=".26" stroke-linejoin="round" opacity="'+(match(net)?1:.11)+'"/>';
  }
  for(const [ref,part] of Object.entries(layout.parts)){
    const [x,y]=part.pads[0], w=Math.max(...part.pads.map(p=>p[0]))-x, h=Math.max(...part.pads.map(p=>p[1]))-y;
    html+='<rect x="'+(x-1)+'" y="'+(y-1)+'" width="'+(w+2)+'" height="'+(h+2)+'" fill="none" stroke="#84b5aa" stroke-width=".07"/>';
    html+='<text text-anchor="middle" x="'+(x+w/2)+'" y="'+(y-1.42)+'" font-size="1.1" font-weight="bold" fill="#eefcfa">'+ref+'</text>';
    part.pads.forEach(([px,py,net],i)=>{
      if(chosen===net)refs.push(ref+'.'+(i+1));
      html+='<g opacity="'+(match(net)?1:.32)+'"><title>'+ref+'.'+(i+1)+' · '+part.value+' · '+net+'</title><rect x="'+(px-.65)+'" y="'+(py-.65)+'" width="1.30" height="1.30" rx="'+(i?.65:0)+'" fill="#ffd087"/><circle cx="'+px+'" cy="'+py+'" r=".35" fill="#08191a"/></g>';
    });
  }
  $('pcb').innerHTML=html;
  $('route').textContent=chosen==='All'?'10 footprints · Two layers · Coral is front copper, blue is back. Select a net to trace its pads.':chosen+'   /   '+refs.join('   •   ');
}
paintPCB();
// A model of a high-side LDR and 10k resistor, not a calibrated lux meter.
function sample(ambient,limit,auto){
  const kohm=10*Math.pow(.1,ambient/100);
  const adc=Math.round(1023*10/(10+kohm));
  // Use the same rounding at half steps as firmware/control.h.
  const offset=auto?clamp(adc-666,0,236):0;
  const pwm=Math.floor((255*limit*(23600-94*offset)+1180000)/2360000);
  return {kohm,adc,pwm,ratio:pwm/255};
}
function update(){
  const a=+$('light').value,l=+$('limit').value,auto=$('auto').checked;
  const {kohm,adc,pwm,ratio}=sample(a,l,auto);
  $('power').textContent=pct(ratio);$('dim').textContent=pct(1-ratio);
  $('lux').textContent=a+'%';$('cap').textContent=l+'%';$('level').style.width=pct(ratio);
  $('volts').textContent=(5*adc/1023).toFixed(2)+' V';
  $('duty').textContent='PWM  '+pwm+' / 255';
  $('amps').textContent='≈ '+(ratio*2000/330).toFixed(2)+' mA avg';
  $('explain').textContent=(auto?'Brighter surroundings reduce LED output. ':'Manual override holds the dial setting. ')+'J2 · '+kohm.toFixed(1)+' kΩ   /   ADC '+adc;
  all('[data-light]').forEach(b=>press(b,+b.dataset.light===a));
  const points=Array.from({length:101},(_,i)=>(3+i*2.74)+','+(88-82*sample(i,l,auto).ratio)).join(' ');
  const x=3+a*2.74,y=88-82*ratio;
  $('plot').innerHTML='<path d="M3 6H277M3 47H277M3 88H277" stroke="#304954"/><polyline points="'+points+'" stroke="#ffd088" stroke-width="2.5" fill="none"/><path d="M'+x+' 6V88" stroke="#67ebd2" stroke-dasharray="3 3"/><circle cx="'+x+'" cy="'+y+'" r="4.5" fill="#67ebd2" stroke="#101f26"/>';
  changeLight(ratio,l);
}
for(const id of ['light','limit','auto']) $(id).oninput=update;
all('[data-light]').forEach(b=>b.onclick=()=>{$('light').value=b.dataset.light;update()});
update();
function sceneView(){
  const T=THREE, host=$('model'), renderer=new T.WebGLRenderer({alpha:true,antialias:true});
  renderer.setPixelRatio(Math.min(2,devicePixelRatio));host.appendChild(renderer.domElement);
  const scene=new T.Scene(), camera=new T.PerspectiveCamera(30,1,.05,80);
  const orbit=new T.OrbitControls(camera,renderer.domElement);
  orbit.enablePan=false;orbit.maxPolarAngle=1.56;orbit.minDistance=4;orbit.maxDistance=22;
  function mesh(geo,mat,x,y,z){
    const m=new T.Mesh(geo,mat);m.position.set(x,y,z);scene.add(m);return m;
  }
  const metal=(color,roughness=.35,metalness=.45)=>new T.MeshStandardMaterial({color,roughness,metalness});
  const flat=color=>new T.MeshBasicMaterial({color});
  const shell=metal(0xaec2cd,.24,.45), rim=metal(0x7899a4), dark=metal(0x18282f), gold=metal(0xeeb762), sensor=flat(0x44e6d0);
  const cyl=(x,y,z,r,h,m,r2=r)=>mesh(new T.CylinderGeometry(r,r2,h,80),m,x,y,z);
  const box=(x,y,z,w,h,d,m)=>mesh(new T.BoxGeometry(w,h,d),m,x,y,z);
  const ring=(x,y,z,r,t,m)=>{let a=mesh(new T.TorusGeometry(r,t,10,90),m,x,y,z);a.rotation.x=Math.PI/2;return a};
  const tube=(points,r,m)=>mesh(new T.TubeGeometry(new T.CatmullRomCurve3(points.map(p=>new T.Vector3(...p))),Math.max(30,points.length*10),r,10,false),m,0,0,0);
  const sun=new T.DirectionalLight(0xfff8e9,3.4);sun.position.set(-4,6,3);scene.add(sun);
  const edge=new T.DirectionalLight(0x9fcfff,3.2);edge.position.set(2,2,-6);scene.add(edge);
  scene.add(new T.HemisphereLight(0xf3ffff,0x526478,1.65));
  const pool=new T.PointLight(0xffcd75,4,6);pool.position.set(.98,2.9,0);scene.add(pool);
  // The optical head, tubular arm and weighted enclosure share a removable shell.
  cyl(-.32,.08,0,1.28,.12,dark);cyl(-.32,.31,0,1.23,.37,shell,1.28);
  ring(-.32,.49,0,1.22,.025,rim);ring(-.32,.14,0,1.275,.018,rim);
  const neck=[[-1.12,.48,0],[-1.12,1,0],[-1.12,3.69,0],[-1.05,4,0],[-.81,4.14,0],[.8,4.14,0],[1.06,4.03,0],[1.1,3.7,0]];
  tube(neck,.126,shell);cyl(-1.12,.59,0,.18,.19,rim);
  for(let y of [.52,.65,3.41,3.48])ring(-1.12,y,0,.128,.017,rim);
  cyl(1.1,3.78,0,.25,.22,rim);cyl(1.1,3.47,0,.35,.5,shell,.99);cyl(1.1,3.18,0,.99,.08,shell);
  ring(1.1,3.14,0,.99,.025,rim);ring(1.1,3.72,0,.35,.018,rim);
  const emitter=flat(0xffdc99);
  cyl(1.1,3.18,0,.82,.045,emitter);
  cyl(1.1,3.33,0,.18,.15,gold);ring(1.1,3.26,0,.24,.024,emitter);
  // The photocell faces upward, outside the beam.
  cyl(1.1,4.05,0,.153,.37,dark);cyl(1.1,4.25,0,.158,.06,gold);
  ring(1.1,4.29,0,.146,.017,sensor);
  tube([[-.09,-.05],[.08,-.05],[.08,0],[-.08,0],[-.08,.05],[.09,.05]].map(([x,z])=>[1.1+x,4.29,z]),.011,dark);
  // A board-space grid unit is 1.27 mm. Reuse the PCB pad positions in the enclosure.
  const bx=-.38,bz=-.16,s=.032;
  const px=x=>bx+(x-22)*s,pz=z=>bz+(z-14)*s;
  box(bx,.22,bz,44*s,.05,28*s,metal(0x098479));
  const pads={};
  for(const [ref,part] of Object.entries(layout.parts)){
    pads[ref]=part.pads.map(([x,z])=>[px(x),.303,pz(z)]);
    for(const [x,y,z] of pads[ref])cyl(x,.268,z,.019,.07,gold);
    const p=pads[ref][0];
    if(ref[0]==='J')box(p[0],.26,(p[2]+pads[ref].at(-1)[2])/2,.068,.045,part.pads.length*.064,dark);
    if(ref[0]==='R')box(p[0]+3*s,.27,p[2],.14,.048,.05,metal(0x8ed8fb));
  }
  box(px(22),.299,pz(14),.16,.106,.27,dark);
  cyl(px(26),.30,pz(6),.049,.1,metal(0xcf8052));
  for(const [,z,path] of layout.tracks)if(!z)for(let i=1;i<path.length;i++){
    const [a,b]=path[i-1],[c,d]=path[i];
    box(px((a+c)/2),.247,pz((b+d)/2),s*Math.abs(c-a)+.008,.005,s*Math.abs(b-d)+.008,gold);
  }
  const wireColors=[0x38dbc8,0x58ffdf,0xffb43d,0xffe0a2];
  for(let i=0;i<4;i++){
    const offset=(i-1.5)*.045, input=i<2;
    const start=pads[input?'J2':'J5'][i%2];
    const route=[start,[start[0],.353,start[2]],[-1.09,.4,offset],...neck.slice(0,-1).map(([x,y])=>[x-offset*.65,y+offset*.65,offset*.8])];
    if(input)route.push([1.1,4.23,offset]);else route.push([1.1,3.78,offset],[1.1,3.33,offset]);
    tube(route,.018,flat(wireColors[i]));
  }
  const cable=metal(0x586e80);
  pads.J1.forEach((p,i)=>tube([p,[p[0],.31,-.7],[-.75,.29,-1.22],[-.82,.14,-1.6],[-2,.05,-1.98],[-3,.05,-1.99]].map(([x,y,z],k)=>[x+(k?i*.05:0),y,z]),.025,cable));
  pads.J3.forEach((p,i)=>tube([p,[p[0],.36,p[2]],[.39,.4,.12+i*.06],[.42,.48,.18+i*.03]],.013,flat(0xb5c0fc)));
  pads.J4.forEach((p,i)=>tube([p,[p[0],.36,p[2]],[-.32+i*.06,.41,.52],[-.32+i*.06,.5,.66]],.012,flat(0xc2a1fe)));
  cyl(.42,.56,.18,.19,.15,rim);ring(.42,.63,.18,.179,.012,gold);
  const dial=box(.42,.643,.18,.022,.012,.12,dark);
  const oled=document.createElement('canvas');oled.width=384;oled.height=128;
  const ctx=oled.getContext('2d'),texture=new T.CanvasTexture(oled);texture.colorSpace=T.SRGBColorSpace;
  box(-.31,.513,.68,.85,.035,.36,dark);
  const lcd=mesh(new T.PlaneGeometry(.8,.31),new T.MeshBasicMaterial({map:texture}),-.31,.535,.68);
  lcd.rotation.x=-Math.PI/2;
  const glow=document.createElement('canvas');glow.width=glow.height=256;const g=glow.getContext('2d');
  const grad=g.createRadialGradient(128,128,0,128,128,128);grad.addColorStop(0,'#ffdc8c');grad.addColorStop(.46,'#ffc4759f');grad.addColorStop(1,'#ffc47500');g.fillStyle=grad;g.fillRect(0,0,256,256);
  const light=mesh(new T.PlaneGeometry(5,5),new T.MeshBasicMaterial({map:new T.CanvasTexture(glow),transparent:true,depthWrite:false,blending:T.AdditiveBlending}),1.1,0,0);light.rotation.x=-Math.PI/2;
  const cone=cyl(1.1,1.57,0,.82,3.12,new T.MeshBasicMaterial({color:0xffce79,transparent:true,depthWrite:false,blending:T.AdditiveBlending}),1.78);
  const notes=[
    ['J2 · LDR','Ambient sensor',[1.1,4.28,0],55,-45],
    ['J5 · LED','Lamp',[1.1,3.23,0],104,0],
    ['U1 · PWM','Controller',[-.53,.31,0],-190,-85],
    ['J3 · LIMIT','Brightness dial',[.42,.62,.18],64,-68],
    ['J4 · OLED','Display',[-.31,.53,.68],30,29]
  ].map(([ref,name,pos,dx,dy])=>{
    const el=document.createElement('div');el.className='pin';el.innerHTML='<b>'+ref+'</b>'+name+'<i></i>';$('tags').append(el);
    return {el,pos:new T.Vector3(...pos),dx,dy};
  });
  function render(){
    if(tab!=='lamp'||!host.clientHeight)return;
    renderer.render(scene,camera);
    const w=host.clientWidth,h=host.clientHeight;
    for(const {el,pos,dx,dy} of notes){
      const vec=pos.clone().project(camera),x=(vec.x+1)*w/2,y=(1-vec.y)*h/2;
      el.hidden=x<0||x>w||y<0||y>h;
      const l=clamp(x+dx,7,w-el.offsetWidth-8),t=clamp(y+dy,54,h-el.offsetHeight-43);
      el.style.left=l+'px';el.style.top=t+'px';
      const offset=dx<0?el.offsetWidth:0,u=x-l-offset,v=y-t-el.offsetHeight/2;
      el.lastChild.style.cssText='left:'+offset+'px;width:'+Math.hypot(u,v)+'px;transform:rotate('+Math.atan2(v,u)+'rad)';
    }
  }
  let ghost=true;
  function shade(){
    shell.transparent=ghost;shell.opacity=ghost?.19:1;shell.depthWrite=!ghost;shell.needsUpdate=true;
    press($('ghost'),ghost);render();
  }
  $('ghost').onclick=()=>{ghost=!ghost;shade()};
  $('labels').onclick=()=>{$('tags').hidden=!$('tags').hidden;press($('labels'),!$('tags').hidden);render()};
  function reset(){
    camera.position.set(3.3,5.95,10.8);orbit.target.set(.06,2.1,0);orbit.update();render();
  }
  $('reset').onclick=reset;orbit.addEventListener('change',render);
  redraw=()=>{
    if(!host.clientWidth||!host.clientHeight)return;
    camera.aspect=host.clientWidth/host.clientHeight;
    camera.fov=30/Math.min(1,Math.max(.56,camera.aspect*1.19));
    camera.updateProjectionMatrix();renderer.setSize(host.clientWidth,host.clientHeight);render();
  };
  new ResizeObserver(redraw).observe(host);
  changeLight=(ratio,limit)=>{
    pool.intensity=ratio*5;light.material.opacity=ratio*.86;cone.material.opacity=ratio*.082;
    emitter.color.setRGB(.055+.945*ratio,.048+.75*ratio,.042+.36*ratio);
    ctx.fillStyle='#0c151b';ctx.fillRect(0,0,384,128);ctx.fillStyle='#54ffcc';ctx.font='bold 87px monospace';ctx.fillText(pct(ratio),18,91);
    for(let i=0;i<5;i++){ctx.fillStyle=i<Math.round(5*ratio)?'#77ffe1':'#203e44';ctx.fillRect(271+i*19,84-i*13,12,17+i*13)}
    texture.needsUpdate=true;dial.rotation.y=(50-limit)*.048;dial.position.x=.42-.1*Math.sin(dial.rotation.y);dial.position.z=.18-.1*Math.cos(dial.rotation.y);
    notes[1].el.childNodes[1].nodeValue='LED · '+pct(ratio);notes[4].el.childNodes[1].nodeValue='Output · '+pct(ratio);
    render();
  };
  reset();shade();redraw();update();
}
try {sceneView()} catch(error) {
  $('model').innerHTML='<p style="margin:90px 24px">3D needs WebGL 2. The schematic, board and controls are available.</p>';
  console.error(error);
}

// This compact reader is for the fixed, indexed, identity-pose Outpace GLB in the kit.
// Reuse the very same vertices as the Mac sample, including the drilled laminate.
let kitScene;
function drawKit(){
  if(!kitScene) {
    try {kitScene=makeKitScene()} catch(error){
      $('physical').textContent='WebGL 2 required. The build kit contains STEP and printable files.';
      console.error(error);return;
    }
  }
  kitScene.draw();
}
function makeKitScene(){
  const T=THREE,host=$('physical'),scene=new T.Scene();
  const renderer=new T.WebGLRenderer({alpha:true,antialias:true});
  renderer.setPixelRatio(Math.min(devicePixelRatio,2));host.appendChild(renderer.domElement);
  const camera=new T.PerspectiveCamera(32,1,1,3000),orbit=new T.OrbitControls(camera,renderer.domElement);
  orbit.enablePan=false;orbit.minDistance=100;orbit.maxDistance=1300;
  const bytes=Uint8Array.from(atob(buildMesh),c=>c.charCodeAt(0));
  const end=20+new DataView(bytes.buffer).getUint32(12,true);
  const doc=JSON.parse(new TextDecoder().decode(bytes.subarray(20,end)));
  function buffer(id,Type,width){
    const acc=doc.accessors[id],view=doc.bufferViews[acc.bufferView];
    return new T.BufferAttribute(new Type(bytes.buffer,end+8+(view.byteOffset||0),acc.count*width),width);
  }
  const items={};
  for (const node of doc.nodes.filter(n=>n.mesh!==undefined)){
    const primitive=doc.meshes[node.mesh].primitives[0],key=node.name.split(' ')[0];
    const g=new T.BufferGeometry();
    g.setAttribute('position',buffer(primitive.attributes.POSITION,Float32Array,3));
    g.setIndex(buffer(primitive.indices,Uint32Array,1));g.computeVertexNormals();g.rotateX(-Math.PI/2);
    const [r,gc,b]=doc.materials[primitive.material].pbrMetallicRoughness.baseColorFactor;
    const m=new T.MeshStandardMaterial({color:new T.Color().setRGB(r,gc,b,T.SRGBColorSpace),roughness:.56,metalness:.18});
    const mesh=new T.Mesh(g,m);scene.add(mesh);items[key]=mesh;
  }
  scene.add(new T.HemisphereLight(0xffffff,0x708ab0,1.6));
  for(const [x,y,z,intensity,color] of [[110,200,110,2.25,0xfff2da],[-100,100,-190,2.7,0xc9ebff],[-50,-80,80,.65,0xbcd8ff]]){
    const light=new T.DirectionalLight(color,intensity);light.position.set(x,y,z);scene.add(light);
  }
  const offsets={base:[0,-42,0],controller:[-64,-3,20],socket_and_mcu:[-64,6,20],screen:[-64,42,39],dial:[58,10,25],housing:[42,26,-10],arm:[0,75,0],cover:[-80,75,-20],shade:[62,40,0],photocell:[0,109,0],led:[34,60,0]};
  function render(){if(tab==='build')renderer.render(scene,camera)}
  function draw(){
    if(!host.clientWidth||tab!=='build')return;
    const s=+$('spread').value/100;
    for(const [id,mesh] of Object.entries(items)) mesh.position.set(...offsets[id]).multiplyScalar(s);
    $('extent').textContent=pct(s);
    const a=host.clientWidth/host.clientHeight;
    camera.aspect=a;camera.fov=(35+s*18)/Math.min(1,Math.max(.55,a*1.16));
    camera.updateProjectionMatrix();
    renderer.setSize(host.clientWidth,host.clientHeight);
    render();
  }
  function reset(){camera.position.set(210,248,388);orbit.target.set(8,86,0);orbit.update();draw()}
  $('spread').oninput=draw;
  $('assemble').onclick=()=>{$('spread').value=0;draw()};
  $('explode').onclick=()=>{$('spread').value=100;draw()};
  $('resetKit').onclick=reset;
  orbit.addEventListener('change',render);new ResizeObserver(draw).observe(host);
  reset();
  return {camera,items,orbit,draw,render};
}
