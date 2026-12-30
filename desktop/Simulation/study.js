// Data only. No expression parser, generated markup, network or host bridge.
const StudyView = (() => {
  const operations = new Map(Object.entries({
    add:(a,b)=>a+b, sub:(a,b)=>a-b, mul:(a,b)=>a*b, div:(a,b)=>a/b,
    pow:Math.pow, min:Math.min, max:Math.max, floor:Math.floor, round:Math.round,
    sin_deg:a=>Math.sin(a*(Math.PI/180)), cos_deg:a=>Math.cos(a*(Math.PI/180)),
    if:(test,yes,no)=>test ? yes : no
  }));

  function evaluate(model, values) {
    const state = Object.assign(Object.create(null), values);
    for (const {id,op,args} of model.calculations) {
      const result = operations.get(op)(...args.map(a => typeof a === 'string' ? state[a] : a));
      if (!Number.isFinite(result)) throw new Error('Undefined result at '+id);
      state[id] = result;
    }
    return state;
  }

  function element(parent, tag, cls='', text='') {
    const child = document.createElement(tag);
    child.className = cls;
    child.textContent = text;
    parent.append(child);
    return child;
  }
  const format = (number, unit) => number + (unit ? (/^[%°:]/.test(unit) ? '' : ' ') + unit : '');

  function plot(canvas, model, values, input, output, current) {
    const g = canvas.getContext('2d');
    const w = canvas.width, h = canvas.height;
    g.clearRect(0,0,w,h);
    const steps = Math.round((input.max-input.min)/input.step);
    const count = Math.min(steps,128);
    const points = [];
    for (let i=0; i<=count; i++) {
      const n = Math.round(i*steps/count);
      try {
        const value = Number((input.min+n*input.step).toPrecision(14));
        points.push([n/steps,evaluate(model,{...values,[input.id]:value})[output.ref]]);
      } catch { points.push(null); }
    }
    const ys = [current,...points.filter(Boolean).map(p=>p[1])];
    const lo = Math.min(...ys), hi = Math.max(...ys);
    const x = t=>14+t*(w-28);
    const y = v=>hi===lo ? h/2 : 18+(hi-v)/(hi-lo)*(h-36);
    g.lineWidth=2;
    g.strokeStyle='#34535e';
    g.beginPath();
    for (const row of [18,h/2,h-18]) {g.moveTo(14,row);g.lineTo(w-14,row);}
    g.stroke();
    g.strokeStyle='#ffd088';
    g.lineWidth=5;
    g.beginPath();
    let gap=true;
    for (const point of points) {
      if (!point) {gap=true; continue;}
      g[gap?'moveTo':'lineTo'](x(point[0]),y(point[1]));
      gap=false;
    }
    g.stroke();
    const cx=x((values[input.id]-input.min)/(input.max-input.min));
    g.strokeStyle='#67ebd2';
    g.lineWidth=2;
    g.beginPath();g.moveTo(cx,4);g.lineTo(cx,h-4);g.stroke();
    g.beginPath();g.arc(cx,y(current),10,0,Math.PI*2);
    g.fillStyle='#67ebd2';g.fill();
    return [lo,hi];
  }

  function mount(root, model, onChange=()=>{}) {
    root.replaceChildren();
    root.classList.add('study');
    const defaults = Object.fromEntries(model.controls.map(c=>[c.id,c.value]));
    const values = {...defaults};
    const head = element(root,'div','study-row');
    element(head,'h2','',model.title);
    const reset = element(head,'button','','Reset');
    const grid = element(root,'div','study-grid');
    const form = element(grid,'div','study-form');
    const presetBar = element(form,'div','study-presets');
    const buttons = (model.presets || []).map(p=>{
      const b = element(presetBar,'button','',p.label);
      for (const [key,v] of Object.entries(p.values)) b.setAttribute('data-'+key,v);
      b.onclick=()=>{Object.assign(values,p.values);update();};
      return [b,p.values];
    });
    const controls = model.controls.map(c=>{
      const wrap=element(form,'div','study-control');
      const row=element(wrap,'div','study-row');
      const label=element(row,'label','',c.label);
      const toggle=c.kind==='toggle';
      const readout=toggle ? null : element(row,'output');
      const input=element(toggle?row:wrap,'input');
      input.type=toggle?'checkbox':'range';
      label.htmlFor=input.id=c.id;
      if (toggle) input.setAttribute('role','switch');
      else {input.min=c.min;input.max=c.max;input.step=c.step;}
      input.oninput=()=>{
        values[c.id]=toggle ? Number(input.checked) : input.valueAsNumber;
        update();
      };
      return {input,c,readout};
    });
    const results=element(grid,'div','study-results');
    const metrics=element(results,'div','study-metrics');
    const outputs=model.outputs.map(o=>{
      const tile=element(metrics,'div');
      element(tile,'small','',o.label);
      const value=element(tile,'strong');
      value.id=o.ref;
      return {o,value};
    });
    const error=element(results,'div','study-error');
    error.setAttribute('role','alert');
    const sliders=model.controls.filter(c=>c.kind!=='toggle');
    const chart=element(results,'div','study-chart');
    chart.hidden=!sliders.length;
    const axes=element(chart,'div','study-row');
    function axis(items,name) {
      const select=element(axes,'select');
      select.setAttribute('aria-label',name);
      items.forEach(item=>element(select,'option','',item.label));
      select.onchange=update;
      return ()=>items[select.selectedIndex];
    }
    const vertical=axis(model.outputs,'Plot output');
    element(axes,'span','','vs');
    const horizontal=axis(sliders,'Sweep input');
    const range=element(chart,'small');
    const canvas=element(chart,'canvas');
    canvas.width=640;canvas.height=210;
    const ends=element(chart,'div','study-row');
    const left=element(ends,'small'), right=element(ends,'small');
    element(root,'p','study-note',model.assumptions);
    const details=element(root,'details');
    element(details,'summary','','Settings for chat');
    const settings=element(details,'textarea');
    settings.readOnly=true;
    settings.onclick=()=>settings.select();
    reset.onclick=()=>{Object.assign(values,defaults);update();};
    function update() {
      for (const {input,c,readout} of controls) {
        if (readout) {
          input.value=values[c.id];
          readout.textContent=format(values[c.id],c.unit);
        } else input.checked=Boolean(values[c.id]);
      }
      for (const [button,p] of buttons)
        button.setAttribute('aria-pressed',String(Object.keys(p).every(k=>values[k]===p[k])));
      settings.value=model.title+' · '+JSON.stringify(values);
      error.textContent='';
      let state;
      try { state=evaluate(model,values); }
      catch (e) {
        error.textContent=e.message;
        outputs.forEach(({value})=>value.textContent='—');
        chart.hidden=true;
        return;
      }
      for (const {o,value} of outputs)
        value.textContent=format(state[o.ref].toFixed(o.digits??2),o.unit);
      if (sliders.length) {
        chart.hidden=false;
        const a=horizontal(), b=vertical();
        const bounds=plot(canvas,model,values,a,b,state[b.ref]);
        range.textContent=bounds.map(v=>format(v.toFixed(b.digits??2),b.unit)).join(' – ');
        left.textContent=format(a.min,a.unit);
        right.textContent=format(a.max,a.unit);
      }
      onChange(state);
    }
    update();
    return update;
  }
  return {mount,evaluate};
})();
