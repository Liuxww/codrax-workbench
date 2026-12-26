// Uses the same Playwright / Chrome setup as frame_evidence_sheet_browser.test.cjs.
const assert=require('node:assert/strict');
const path=require('node:path');
const {chromium}=require('playwright');

function tracks(platform){
  const app='com.smile.gifmaker',peer='com.tencent.mm';
  const row={source_id:'s',test_scene_name:'回放',execution_id:4,side:'target',platform,
    start_ns:0,end_ns:1e9,operation_index:1,atom_scene_operation:'点击评论'};
  const focus=(at,pkg,tid)=>platform==='harmony'?
    [at,'surface_focus',platform,{scene:'AppWindow',node:String(tid),focus_line:34},'context']:
    [at,'input_focus',platform,{package:pkg,state:'true'},'context'];
  const route=(at,page,activity)=>platform==='harmony'?
    [at,'nav_destination',platform,{component:page},'owner']:
    [at,'performResume',platform,{component:activity},'owner'];
  const one={...row,thread_id:10,app_name:app,application_identity:{name:app,basis:'observed'},
    frames:'0,8000;100000,8000;210000,120000,1;400000,8000;900000,8000;',
    gestures:[['complete',platform,[[160000,50,180],[240000,50,110],[320000,50,40]]]],
    events:[[0,'bounds',platform,{width:100,height:200},'owner'],focus(1000,app,10),
      ...(platform==='guest'?[[8000,'router_main','host',{component:'HostPage'},'owner']]:[]),
      route(50000,'HomePage','com.smile.gifmaker.HomeActivity'),route(230000,'SearchPage','com.smile.gifmaker.SearchActivity'),
      ...(platform==='harmony'?[]:[focus(500000,peer,20)])]};
  const two={...row,thread_id:20,app_name:peer,application_identity:{name:peer,basis:'observed'},
    frames:'550000,8000;620000,8000;',gestures:[],events:[focus(500000,peer,20),route(510000,'ChatsPage','com.tencent.mm.LauncherUI')]};
  return [one,two];
}

async function main(){
  const executablePath=process.env.PERFSAGE_TEST_CHROME;
  const browser=await chromium.launch(executablePath?{executablePath}:{channel:'chrome'});
  try{
    const page=await browser.newPage({viewport:{width:1200,height:850}});
    await page.route('**/*',route=>route.abort());
    await page.clock.install({time:new Date('2026-01-01T00:00:00Z')});
    await page.clock.pauseAt(new Date('2026-01-01T01:00:00Z'));
    await page.addStyleTag({path:path.resolve(__dirname,'../static/report.css')});
    for(const file of ['replay_artwork.js','user_operation_replay.js'])
      await page.addScriptTag({path:path.resolve(__dirname,'../static',file)});
    const openSingle=row=>page.evaluate(row=>{
      PerfSageReplay.open({frame:{user_operation_replays:[row]}},row,'operation');
    },row);
    for(const platform of ['harmony','android','guest']){
      const states=await page.evaluate(rows=>{
        PerfSageReplay.open({frame:{user_operation_replays:rows}},rows[0],'operation');
        const dialog=document.querySelector('dialog.user-replay[open]');
        const slider=dialog.querySelector('input');
        const seek=us=>{
          slider.value=us;
          slider.dispatchEvent(new Event('input'));
          const identity=dialog.querySelector('.replay-page .replay-page-identity');
          const text=name=>identity.querySelector(name).innerText;
          return {
            app:text('.replay-app-name'),page:text('.replay-page-name'),
            white:getComputedStyle(identity).backgroundColor,
            visible:identity.checkVisibility({opacityProperty:true,visibilityProperty:true}),
            trail:!!dialog.querySelector('.replay-trail')?.getClientRects().length,
            contact:!!dialog.querySelector('.replay-touch:not([hidden])')
          };
        };
        // The touch moves during the long callback. The new page waits until it completes.
        const snapshots=[25000,120000,250000,380000,720000,250000].map(seek);
        dialog.querySelector('footer button').click();
        return snapshots;
      },tracks(platform));
      const [home,search,chats]=platform==='harmony'?['HomePage','SearchPage','ChatsPage']:
        ['HomeActivity','SearchActivity','LauncherUI'];
      assert.deepEqual(states.map(s=>[s.app,s.page]),[
        ['快手','页面未确认'],['快手',home],['快手',home],['快手',search],['微信',chats],['快手',home]
      ],platform);
      assert.ok(states.every(s=>s.visible&&s.white==='rgb(255, 255, 255)'),platform);
      assert.ok(states[2].contact&&states[2].trail,platform);
      assert.deepEqual(states[5],states[2],platform);
      await page.clock.runFor(80);
      const dialog=page.locator('dialog.user-replay[open]');
      assert.match(await dialog.locator('.replay-alert').innerText(),/8 倍慢放/);
      assert.equal(await dialog.locator('input').inputValue(),'260000');
      await dialog.evaluate(el=>el.close());
      // The operation title alone must not manufacture a comments page midway through a step.
      const [raw]=tracks(platform);
      await openSingle({...raw,events:[],gestures:[],frames:'0,5000;700000,5000;'});
      await dialog.locator('input').fill('800000');
      assert.equal(await dialog.locator('.replay-page-name').innerText(),'页面未确认');
      assert.equal(await dialog.locator('.replay-app-name').innerText(),'快手');
      await dialog.evaluate(el=>el.close());
      if(platform!=='harmony'){
        // A focus change without a producer must cover the outgoing page.
        await openSingle(raw);
        await dialog.locator('input').fill('720000');
        const missing=await dialog.locator('.replay-screen').evaluate(screen=>{
          const cover=getComputedStyle(screen,'::after');
          return [screen.dataset.missing,cover.backgroundColor,cover.content];
        });
        assert.deepEqual(missing.slice(0,2),['微信','rgb(255, 255, 255)'],platform);
        assert.match(missing[2],/页面未确认/);
        await dialog.evaluate(el=>el.close());
      }
      // One feed swipe moves the page by the finger displacement, only once.
      await openSingle({...raw,atom_scene_operation:'浏览',frames:'0,8000;240000,6000;390000,10000;520000,5000;',
        events:[raw.events[0],[50000,'router_page',platform,{component:'VideoFeedPage'},'owner'],
          [190000,'animation_start',platform,{scene:'APP_SWIPER_SCROLL'},'owner']]});
      await dialog.locator('input').fill('250000');
      const displacement=await dialog.locator('.replay-page-identity').evaluate(identity=>{
        const start=identity.parentElement.getBoundingClientRect();
        return (start.top-identity.getBoundingClientRect().top)/start.height;
      });
      assert.ok(Math.abs(displacement-.35)<.001,platform+' '+displacement);
      const cue=dialog.locator('.replay-action');
      assert.equal(await cue.isVisible(),false);
      assert.equal(await dialog.locator('.replay-info h3').innerText(),await cue.textContent());
      await dialog.evaluate(el=>el.close());
    }
  }finally{
    await browser.close();
  }
}

main().catch(error=>{console.error(error);process.exitCode=1;});
