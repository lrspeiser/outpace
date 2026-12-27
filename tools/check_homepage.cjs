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
      for(const name of names){
        await page.evaluate(name=>location.hash=name,name);
        await page.waitForSelector('[data-player="'+name+'"]:visible');
        assert.equal(await page.locator('[data-player]:visible').count(),1);
        assert.equal(await page.locator('.playlist [aria-current=true]').getAttribute('data-film'),name);
        assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      }
      const film=page.locator('[data-player=daylight]');
      await page.locator('.playlist [data-film=daylight]').click();
      await page.waitForFunction(()=>!document.querySelector('[data-player=daylight] video').paused);
      await film.locator('video').evaluate(v=>{v.muted=true;v.textTracks[0].mode='showing'});
      await page.waitForFunction(()=>document.querySelector('[data-player=daylight] video').textTracks[0]?.cues?.length===33);
      assert.equal(await film.locator('[data-prompt]').count(),3);
      for(const button of await film.locator('[data-seek]').all()){
        const sec=Number(await button.getAttribute('data-seek'));
        await button.click();
        const prompt=await button.getAttribute('data-prompt');
        if(prompt){
          const sample=page.locator('.lesson .sample:visible');
          assert.equal(await sample.locator('p').innerText({timeout:2000}),prompt);
          assert(await sample.locator('button.copy').isVisible());
        }
        await page.waitForFunction(t=>{
          const v=document.querySelector('[data-player=daylight] video');
          return !v.seeking && Math.abs(v.currentTime-t)<1 && v.readyState>=2;
        },sec);
      }
      await film.locator('video').evaluate(v=>v.pause());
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
      console.log(width,'px · 9 films, captions, all Daylight chapters, simulation, layout, CAD and both kit downloads passed');
      await page.close();
    }
  } finally {await browser.close()}
}
check().catch(error=>{console.error(error);process.exitCode=1});
