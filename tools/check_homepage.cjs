// Run with the same Node dependencies and browser as the Daylight renderer.
const {chromium}=require('playwright-core');
const fs=require('node:fs');
const assert=require('node:assert/strict');
const origin=process.argv[2] || 'http://127.0.0.1:8368/';

async function check() {
  const browser=await chromium.launch({
    executablePath:process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    args:['--enable-unsafe-swiftshader']
  });
  try {
    for(const width of [1280,390]){
      const page=await browser.newPage({viewport:{width,height:860},acceptDownloads:true});
      const errors=[];
      page.on('pageerror',e=>errors.push(e.message));
      await page.goto(origin+'#daylight');
      const names=await page.locator('.playlist [data-film]').evaluateAll(els=>els.map(el=>el.dataset.film));
      assert.equal(names.length,9);
      const prompts=JSON.parse(fs.readFileSync('tools/replays/prompts.json','utf8'));
      const expected={...prompts,bom:prompts.bom.slice(0,2),assembly:prompts.bom.slice(2)};
      assert.deepEqual([...names].sort(),Object.keys(expected).sort());
      let chapters=0;
      for(const name of names){
        await page.evaluate(name=>location.hash=name,name);
        const film=page.locator('[data-player="'+name+'"]');
        await film.waitFor({state:'visible'});
        assert.equal(await page.locator('[data-player]:visible').count(),1);
        assert.equal(await page.locator('.playlist [aria-current=true]').getAttribute('data-film'),name);
        const filmLink=page.locator('.playlist [data-film="'+name+'"]');
        await filmLink.click();
        const v=film.locator('video');
        await v.evaluate(video => {video.muted=true; video.textTracks[0].mode='showing'});
        const src=await film.locator('track').getAttribute('src');
        const cueCount=fs.readFileSync('website'+src,'utf8').match(/ --> /g).length;
        await page.waitForFunction(count=>{
          const v=document.querySelector('article[data-player]:not([hidden]) video');
          return v && !v.paused && v.readyState>=2 && v.textTracks[0].cues?.length===count;
        },cueCount);
        const meta=await v.evaluate(v=>[v.videoWidth,v.videoHeight,v.duration,v.textTracks[0].cues.length]);
        assert.deepEqual(meta.slice(0,2),[1420,932]);
        const duration=Math.round(meta[2]);
        assert.equal((await filmLink.locator('small').innerText()).split(' ')[0],
                     Math.floor(duration/60)+':'+String(duration%60).padStart(2,'0'));
        assert.deepEqual(await film.locator('[data-prompt]').evaluateAll(nodes=>nodes.map(n=>n.dataset.prompt)),expected[name]);
        const jumps=await film.locator('[data-seek]').all();
        for(const button of jumps){
          const sec=Number(await button.getAttribute('data-seek'));
          await button.click();
          await page.waitForFunction(t=>{
            const v=document.querySelector('article[data-player]:not([hidden]) video');
            return !v.seeking && Math.abs(v.currentTime-t)<1.5 && v.readyState>=2;
          },sec);
          const prompt=await button.getAttribute('data-prompt');
          if(prompt){
            const sample=film.locator('.lesson .sample:visible');
            assert.equal(await sample.locator('p').innerText({timeout:2000}),prompt);
            assert(await sample.locator('button.copy').isVisible());
          }
          assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
          chapters++;
        }
        if(name==='fixture'){
          const pause=film.locator('input[type=checkbox]');
          await pause.check();
          const next=Number(await jumps[1].getAttribute('data-seek'));
          await v.evaluate((v,t)=>{v.currentTime=t-.7;v.play()},next);
          await film.locator('.resume').waitFor({state:'visible',timeout:5000});
          assert(await v.evaluate(v=>v.paused));
          await film.locator('.resume').click();
          await page.waitForFunction(()=>!document.querySelector('[data-player=fixture] video').paused);
          await pause.uncheck();
        }
        await v.evaluate(v=>v.pause());
      }
      await page.evaluate(()=>location.hash='daylight');
      await page.waitForSelector('[data-player=daylight]:visible');
      const kit=fs.readFileSync('website/assets/daylight-kit.zip');
      const save=async selector=>{
        const pending=page.waitForEvent('download');
        await page.locator(selector).click();
        assert.deepEqual(fs.readFileSync(await (await pending).path()),kit);
      };
      await save('[data-player=daylight] [download]');
      await page.goto(new URL('assets/daylight.html',origin).href);
      await page.waitForSelector('#model canvas');
      for(const [ambient,output] of [[5,'90%'],[48,'53%'],[95,'5%']]){
        await page.click('[data-light="'+ambient+'"]');
        assert.equal(await page.locator('#power').innerText(),output);
      }
      await page.click('#auto');
      assert.equal(await page.locator('#power').innerText(),'90%');
      await page.click('#ghost');
      assert.equal(await page.locator('#ghost').getAttribute('aria-pressed'),'false');
      await page.click('#ghost');
      await page.click('[data-tab=board]');
      await page.getByRole('button',{name:'LIGHT',exact:true}).click();
      assert.match(await page.locator('#route').innerText(),/U1\.2/);
      await page.click('[data-tab=build]');
      await page.waitForSelector('#physical canvas');
      assert.equal(await page.locator('#extent').innerText(),'0%');
      assert(await page.evaluate(()=>{
        const keys=Object.keys(wiringScene.items);
        return keys.length===11 && keys.every(id=>{
          const a=wiringScene.items[id],b=kitScene.items[id];
          return a.matrixWorld.equals(b.matrixWorld) &&
            ['position','index'].every(key=>{
              const data=m=>(key==='index'?m.geometry.index:m.geometry.attributes[key]).array;
              const left=data(a),right=data(b);
              return left.length===right.length && left.every((v,i)=>v===right[i]);
            });
        });
      }));
      await page.click('#explode');
      assert.equal(await page.locator('#extent').innerText(),'100%');
      await page.click('#assemble');
      assert.equal(await page.locator('#extent').innerText(),'0%');
      await save('#kit');
      assert.deepEqual(errors,[]);
      console.log(width,'px · 9 films, 18 prompts, captions, '+chapters+' chapters, pause/resume, simulation, layout, CAD and both kit downloads passed');
      await page.close();
    }
  } finally {await browser.close()}
}
check().catch(error=>{console.error(error);process.exitCode=1});
