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
    const [target]=tracks('guest');
    target.page_evidence={routes:[[50000,'performResume','HomeActivity',30]],
      features:[[120000,'view_type','CoverImageView',62],[900000,'view_type','LateTitle',84]]};
    const peer={source_id:'b',thread_id:22,start_ns:0,end_ns:1e9};
    const baseline={...target,...peer,side:'baseline',
      page_evidence:{routes:[[100000,'performResume','HomeActivity',12]],features:[]},
      events:target.events.map(e=>e[0]===50000?[100000,...e.slice(1)]:e)};
    target.page_comparison={peer,status:'same_route',target_only:[0],baseline_only:[],target_outside:[1],
      progress:{index:0,target_us:50000,baseline_us:100000}};
    const dialog=page.locator('dialog.user-replay[open]');
    const evidence=dialog.locator('.replay-evidence');
    const reading=dialog.locator('.replay-reading');
    const reveal=evidence.locator(':scope > summary');
    const openPair=(aligned,a=target,b=baseline,at)=>page.evaluate(({target,baseline,aligned,at})=>{
      const lane={execution_id:4,operation_ordinal:1,target:{source_id:'s',thread_id:10},
        baseline:{source_id:'b',thread_id:22}};
      const report={frame:{user_operation_replays:[target,baseline]}};
      if(aligned)report.overview={operation_comparison:{rows:[{...target,operation_alignment:[lane]}]}};
      if(at==null)return PerfSageReplay.open(report,target,'operation');
      const card={test_scene_name:target.test_scene_name,atom_scene_operation:target.atom_scene_operation,
        operation_ordinal:1,target:{frame_duration_ms:50},
        replay_clock:{...lane.target,start_us:0,end_us:1000000,callback_us:at}};
      report.frame.items=[card];
      PerfSageReplay.open(report,card,'frame');
    },{target:a,baseline:b,aligned,at});
    await openPair(true);
    assert.equal(await reading.isVisible(),false);
    assert.equal(await evidence.evaluate(el=>el.open),false);
    assert.match(await reveal.innerText(),/组件加载可能不同/);
    assert.doesNotMatch(await reveal.innerText(),/HomeActivity|CoverImageView/);
    await reveal.click();
    assert.match(await evidence.innerText(),/目标 0.050 s .*基线 0.100 s/);
    assert.equal(await evidence.locator('button.solo').innerText(),'CoverImageView');
    assert.equal(await evidence.locator('button.outside').innerText(),'LateTitle');
    assert.equal(await evidence.locator('[aria-current]').count(),0);
    await evidence.locator('button.solo').click();
    assert.match(await evidence.innerText(),/Trace 行 62/);
    assert.match(await evidence.locator('[data-side="target"] [aria-current]').innerText(),/HomeActivity/);
    assert.equal(await dialog.locator('[data-side="target"] .replay-time').innerText(),'0.120 s');
    await dialog.locator('input').fill('0');
    assert.equal(await evidence.locator('[aria-current]').count(),0);
    await dialog.locator('select[aria-label="版本"]').selectOption('1');
    assert.equal(await evidence.locator('[data-side="target"] button.solo').count(),1);
    await reveal.click();
    await evidence.locator('[data-side="baseline"] button').click();
    assert.equal(await dialog.locator('[data-side="baseline"] .replay-time').innerText(),'0.100 s');
    await dialog.locator('.replay-mode').click();
    assert.equal(await evidence.locator('button.solo').count(),0);
    assert.doesNotMatch(await evidence.innerText(),/CoverImageView/);
    await dialog.evaluate(el=>el.close());
    const interpretation={
      target:'目标加载了封面相关内容。',baseline:'基线恢复了首页。',
      difference:'恢复首页后，只有目标记录了封面组件。',impact:'两侧工作量可能不同，不能据此判定版本回退。',
      target_refs:[['features',0],['routes',0],['media_tracks',1]],baseline_refs:[['routes',0]],
      first:{target:['features',0]}
    };
    target.media_tracks=[['audio_write',30,[[70000,50]]],['video_output',31,[[152000,71]]]];
    target.page_comparison.interpretation=interpretation;
    await openPair(true);
    assert.equal(await reading.isVisible(),true);
    assert.equal(await evidence.evaluate(el=>el.open),false);
    for(const field of ['target','baseline','difference','impact'])
      assert.ok((await reading.innerText()).includes(interpretation[field]));
    assert.equal(await reading.locator('.replay-reading-difference button').count(),1);
    await reading.getByRole('button',{name:/定位首次观测到的差异，目标 0.120 s/}).click();
    assert.equal(await dialog.locator('[data-side="target"] .replay-time').innerText(),'0.120 s');
    assert.equal(await evidence.evaluate(el=>el.open),false);
    await reading.getByRole('button',{name:'核对基线依据'}).click();
    assert.equal(await evidence.evaluate(el=>el.open),true);
    assert.equal(await evidence.locator('button.cited').count(),4);
    assert.match(await evidence.innerText(),/Trace 行 12/);
    assert.equal(await dialog.locator('[data-side="baseline"] .replay-time').innerText(),'0.100 s');
    await evidence.locator('button.cited',{hasText:'视频缓冲到达'}).click();
    assert.match(await evidence.innerText(),/TID 31 .*Trace 行 71/);
    assert.equal(await dialog.locator('[data-side="target"] .replay-time').innerText(),'0.152 s');
    await dialog.locator('select[aria-label="版本"]').selectOption('1');
    await reading.getByRole('button',{name:'核对目标依据'}).click();
    assert.match(await evidence.innerText(),/Trace 行 62/);
    await dialog.locator('.replay-mode').click();
    assert.equal(await reading.isVisible(),false);
    assert.equal(await reading.textContent(),'');
    await dialog.evaluate(el=>el.close());
    const rawPoints=Array.from({length:42},(_,i)=>[210000000+i,'component_type','ShelfLayout',400+i,
      'guest',23,10,33,'other',null,{}]);
    rawPoints[41]=[270000000,'class_descriptor','Loader$onPageSelected$1',441,'guest',23,10,10,'drawing',null,{}];
    await openPair(true,{...target,page_evidence:{...target.page_evidence,observations:rawPoints},
      analysis_frames:[[40,200000000,270000000,0],[41,270000000,290000000,1],[42,269999999,300000000,0]],
      page_comparison:{...target.page_comparison,interpretation:{...interpretation,
        target_refs:[['observations',41],['features',0]]}}});
    await reading.getByRole('button',{name:'核对目标依据'}).click();
    const extra=evidence.locator('details').filter({hasText:'页面与线程记录'});
    assert.match(await extra.innerText(),/类描述符（未确认调用）/);
    const location=evidence.locator('[data-side="target"] .replay-evidence-cap b');
    assert.match(await location.innerText(),/分析帧 41、42$/);
    assert.match(await location.getAttribute('title'),/分析帧 41 \[270000000, 290000000\) ns/);
    assert.equal(await dialog.locator('[data-side="target"] .replay-time').innerText(),'0.270 s');
    await extra.getByText('显示后续记录').click();
    assert.equal(await extra.locator('button').count(),42);
    assert.match(await extra.locator('button').last().getAttribute('title'),/marker PID 23.*TID 33.*记录 440/);
    await dialog.evaluate(el=>el.close());
    await openPair(false);
    assert.equal(await reading.isVisible(),false);
    assert.match(await dialog.locator('.replay-reference').innerText(),/仅作参考.*未确认两侧操作对应/);
    assert.match(await evidence.innerText(),/仅并排参考/);
    assert.equal(await evidence.locator('button.solo').count(),0);
    await dialog.evaluate(el=>el.close());
    target.page_comparison.peer={...peer,thread_id:999};
    await openPair(true);
    assert.equal(await reading.isVisible(),false);
    assert.match(await reveal.innerText(),/未绑定页面对照/);
    await dialog.evaluate(el=>el.close());
    await openPair(false,{...target,page_evidence:null},{...baseline,page_evidence:null});
    assert.equal(await evidence.isVisible(),false);
    assert.match(await dialog.locator('.replay-reference').innerText(),/仅作参考/);
    await dialog.evaluate(el=>el.close());
    for(const platform of ['guest','android','harmony']){
      const harmony=platform==='harmony';
      const kind=harmony?'nav_destination':'performResume';
      const from=harmony?'Feed':'FeedActivity',to=harmony?'Detail':'DetailActivity';
      const change=harmony?{basis:'explicit',from,from_key:'module-a'}:{basis:'pause',from,activation:'start'};
      const a=tracks(platform)[0];
      const current={...a,page_evidence:{
        routes:[[50000,kind,from,30],[80000,kind,from,31],[230000,kind,to,55]],features:[],
        transitions:[{kind:'first'},{kind:'repeat',from,basis:'previous'},
          {kind:'switch',...change,from_line:harmony?55:43,draw:4}],
        lifecycle:[[50000,kind,from,30],[80000,kind,from,31],
          [210000,harmony?'page_hide':'performPause',from,43],
          [230000,kind,to,55],[310000,'draw','',72]]},
        page_comparison:{peer,status:'different_route',divergence_index:2,baseline_divergence_index:1,
          divergence_kind:'origin',target_only:[],baseline_only:[],
          interpretation:{...interpretation,target:'目标记录了列表和详情。',baseline:'基线记录了搜索和详情。',
            target_refs:[['routes',2]],baseline_refs:[['routes',1]],
            first:{target:['routes',2],baseline:['routes',1]},difference:'详情的来源不同。'}}
      };
      const other={...a,...peer,side:'baseline',page_evidence:{
        routes:[[40000,kind,from,7],[180000,kind,to,21]],features:[],
        transitions:[{kind:'first'},{kind:'switch',...(harmony?{...change,from_key:'module-b'}:{from:'Search',basis:'pause'})}]}};
      await openPair(true,current,other);
      assert.equal(await evidence.evaluate(el=>el.open),false);
      assert.doesNotMatch(await reading.innerText(),/Feed|Detail|Search/);
      await reading.getByRole('button',{name:/定位首次观测到的差异，基线 0.180 s/}).click();
      assert.equal(await dialog.locator('[data-side="baseline"] .replay-time').innerText(),'0.180 s');
      await reading.getByRole('button',{name:'核对目标依据'}).click();
      const left=evidence.locator('[data-side="target"]');
      const right=evidence.locator('[data-side="baseline"]');
      const trigger=left.locator('button.divergence.cited');
      assert.match(await trigger.innerText(),/来源分歧.*Feed.*Detail.*0.230 s.*绘制 0.310 s/);
      assert.match(await trigger.getAttribute('title'),/Trace 行 55.*来源行 (43|55).*绘制行 72/);
      assert.match(await left.innerText(),/上次记录 Feed.*重复记录/);
      assert.match(await right.locator('button.divergence.cited').innerText(),
        harmony?/同名，路径不同.*Feed → Detail/:/Search.*切换.*Detail/);
      assert.doesNotMatch(await evidence.innerText(),/module-[ab]/);
      assert.doesNotMatch(await evidence.innerText(),/返回上页|已上屏/);
      const life=left.locator('.replay-evidence-lifecycle');
      assert.equal(await life.evaluate(el=>el.open),false);
      await life.locator('summary').click();
      await life.locator('button',{hasText:'窗口绘制'}).click();
      assert.equal(await dialog.locator('[data-side="target"] .replay-time').innerText(),'0.310 s');
      assert.match(await left.innerText(),/Trace 行 72/);
      await dialog.evaluate(el=>el.close());

      // The saved comparison can locate an earlier event than the model's
      // cited route. Use the original clocks even during phase alignment.
      current.frames='0,8000;100000,50000;200000,120000,1;400000,60000,1;550000,50000,1;950000,80000;';
      const verdict=current.page_comparison.comparability={
        level:'partial',reason:'origin',title:'仅共同前段可比',reference_only:false,
        difference:'进入详情前的来源页面不同。',scope:'只比较分歧前的首页恢复。',stages:['首页恢复'],
        first:{target:['lifecycle',2],baseline:['routes',1]},
        frames:{
          target:[{start_us:100000,end_us:150000,relation:'after',gap_us:60000},
            {start_us:200000,end_us:320000,relation:'inside',gap_us:0},
            {start_us:400000,end_us:460000,relation:'before',gap_us:190000},
            {start_us:950000,end_us:1030000,relation:'before',gap_us:740000,crosses_end:true}],
          baseline:[{start_us:210000,end_us:330000,relation:'before',gap_us:30000}]
        }
      };
      await openPair(true,current,other);
      const text=await reading.innerText();
      assert.ok(text.startsWith(verdict.title),text);
      assert.ok(text.includes(verdict.difference)&&text.includes(verdict.scope)&&text.includes('首页恢复'));
      assert.ok(text.includes(current.page_comparison.interpretation.difference));
      assert.ok(!text.includes(current.page_comparison.interpretation.impact));
      assert.doesNotMatch(text,/Feed|Detail|Search/);
      assert.equal(await evidence.evaluate(el=>el.open),false);
      const timing=side=>reading.locator('.replay-reading-timing[data-side="'+side+'"]');
      assert.match(await timing('target').innerText(),/差异在帧内.*最长卡顿帧.*200.*320/);
      assert.match(await timing('baseline').innerText(),/差异在帧开始前 30 ms/);
      await reading.getByRole('button',{name:/定位首次观测到的差异，目标 210 ms/}).click();
      assert.equal(await dialog.locator('[data-side="target"] .replay-time').innerText(),'0.210 s');
      assert.equal(await evidence.evaluate(el=>el.open),false);
      const janks=dialog.locator('.replay-lane[data-side="target"] .replay-janks');
      assert.equal(await janks.getByRole('button').count(),5);
      await janks.getByRole('button',{name:/0.100 s/}).click();
      assert.match(await timing('target').innerText(),/差异在帧结束后 60 ms.*所选卡顿帧/);
      await janks.getByRole('button',{name:/0.400 s/}).click();
      assert.match(await timing('target').innerText(),/差异在帧开始前 190 ms/);
      await janks.getByRole('button',{name:/0.950 s/}).click();
      assert.match(await timing('target').innerText(),/帧尾超出操作范围/);
      await janks.getByRole('button',{name:/0.550 s/}).click();
      assert.match(await timing('target').innerText(),/所选帧未匹配.*无法判断/);
      assert.match(await timing('baseline').innerText(),/差异在帧开始前 30 ms/);
      await timing('baseline').getByRole('button').click();
      assert.equal(await dialog.locator('[data-side="baseline"] .replay-time').innerText(),'0.210 s');
      await reading.getByRole('button',{name:'核对目标依据'}).click();
      assert.match(await left.innerText(),/Trace 行 55/);
      await dialog.evaluate(el=>el.close());
      await openPair(true,current,other,100000);
      assert.match(await timing('target').innerText(),/差异在帧结束后 60 ms.*所选卡顿帧/);
      await dialog.evaluate(el=>el.close());
      await openPair(true,current,other,-1000);
      assert.match(await timing('target').innerText(),/所选帧未匹配.*无法判断/);
      await dialog.evaluate(el=>el.close());

      // Registered operation evidence must be explicit. An aligned pair
      // of trace windows can still be useful for scene review only.
      current.page_comparison.comparability={...verdict,reference_only:true};
      current.page_comparison.interpretation.impact='允许直接比较耗时';
      current.page_comparison.interpretation.difference=verdict.difference;
      await openPair(true,current,other);
      const reference=await reading.innerText();
      assert.match(reference,/^仅作参考.*未确认两侧操作对应/);
      assert.match(reference,/仅可核对首页恢复.*不能跨版本对比/);
      assert.equal(reference.split(verdict.difference).length,2);
      assert.doesNotMatch(reference,/仅共同前段可比|允许直接比较耗时|只比较分歧前/);
      assert.match(reference,/目标记录了列表和详情/);
      assert.equal(await reading.locator('.replay-reading-difference button').count(),2);
      await dialog.evaluate(el=>el.close());

      // A lone baseline observation cannot locate a target event or turn a
      // long callback into a confirmed jank interval.
      delete current.page_comparison.interpretation;
      current.page_comparison.comparability={...verdict,reference_only:true,level:'incomparable',title:'页面路径不同，不能直接对比',
        difference:'只有基线有该记录。',first:{baseline:['routes',1]},stages:[],scope:'暂无可比阶段。',
        frames:{baseline:[{start_us:210000,end_us:330000,relation:'boundary',gap_us:0}]}};
      await openPair(true,current,other);
      assert.match(await reading.innerText(),/^页面路径不同，不能直接对比/);
      assert.match(await reading.innerText(),/两侧记录仅作参考/);
      assert.equal(await reading.locator('.replay-reading-difference button').count(),1);
      assert.match(await timing('target').innerText(),/未定位.*无法判断/);
      assert.match(await timing('baseline').innerText(),/边界.*无法判断/);
      assert.equal(await timing('target').getByRole('button').count(),0);
      await dialog.locator('.replay-mode').click();
      assert.equal(await reading.isVisible(),false);
      assert.equal(await reading.textContent(),'');
      await dialog.evaluate(el=>el.close());
      current.page_comparison.comparability.frames={};
      other.frames='210000,120000;';
      await openPair(true,current,other);
      assert.match(await timing('baseline').innerText(),/没有已确认的卡顿帧/);
      assert.equal(await dialog.locator('.replay-lane[data-side="baseline"] .replay-janks button').count(),0);
      await dialog.evaluate(el=>el.close());

      current.page_comparison={peer,status:'same_route',target_only:[],baseline_only:[],comparability:{
        level:'candidate',reason:'same',title:'页面路径一致，需核对负载',reference_only:false,
        first:{},frames:{},difference:'共同范围内未见路径差异。',scope:'只核对入口。',stages:['入口']
      }};
      await openPair(true,current,other);
      assert.match(await reading.innerText(),/^页面路径一致，需核对负载/);
      assert.match(await reading.innerText(),/没有定位到差异点/);
      assert.equal(await reading.getByRole('button').count(),0);
      await dialog.evaluate(el=>el.close());
      console.log(platform+' replay comparison, frame selection and missing evidence passed');
    }
    await page.setViewportSize({width:390,height:760});
    target.page_comparison={peer,status:'different_route',divergence_index:0,target_only:[],baseline_only:[],
      interpretation:{...interpretation,target:'登录页面。'.repeat(28),baseline:'首页。',target_refs:[['routes',0]],
        difference:'双方进入不同页面。',impact:'<script>throw 1</script>',
        first:{target:['routes',0],baseline:['routes',0]}}};
    target.page_evidence.routes[0][2]='org.example.'.repeat(9)+'LoginActivity';
    target.page_evidence.features=Array.from({length:20},(_,i)=>[100000+i*1000,'view_type','Item'+i,100+i]);
    await openPair(true);
    assert.equal(await reading.locator('script').count(),0);
    assert.ok(await reading.evaluate(el=>el.scrollWidth<=el.clientWidth&&el.clientHeight<=innerHeight*.35));
    await reading.getByRole('button',{name:/定位首次观测到的差异，基线 0.100 s/}).click();
    assert.equal(await dialog.locator('[data-side="baseline"] .replay-time').innerText(),'0.100 s');
    await reveal.click();
    assert.equal(await evidence.locator('button.divergence').count(),2);
    assert.ok(await evidence.evaluate(el=>el.scrollWidth<=el.clientWidth));
    await evidence.locator('[data-side="target"] button').last().click();
    assert.match(await evidence.innerText(),/Trace 行 119/);
    await dialog.evaluate(el=>el.close());
  }finally{
    await browser.close();
  }
}

main().catch(error=>{console.error(error);process.exitCode=1;});
