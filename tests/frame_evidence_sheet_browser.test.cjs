// Run with the same Playwright/Chrome environment as report_frame_multiselect.
const assert=require('node:assert/strict');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
const {readFile}=require('node:fs/promises');
const {chromium}=require('playwright');

function windowData(tid,duration){
  const track={thread_id:tid,thread_key:String(tid),thread_name:'UI',thread_role:'main'};
  return {duration_ms:duration,start_ns:1000000,source_id:String(tid),main_thread_key:String(tid),
    tracks:[
      {...track,kind:'state',events:[{id:'run',name:'Running',start_ms:0,end_ms:duration}]},
      {...track,kind:'slice',events:[
        {id:'frame',name:'traversal',start_ms:0,end_ms:duration,depth:0},
        {id:'first',name:'measure',start_ms:1,end_ms:5,depth:1},
        {id:'second',name:'measure',start_ms:7,end_ms:duration-1,depth:1,source_call_index:2}]}
    ],evidence_events:[{id:'second',rank:2,label:'测量高负载'}]};
}

async function main(){
  const executablePath=process.env.PERFSAGE_TEST_CHROME;
  const browser=await chromium.launch(executablePath?{executablePath}:{channel:'chrome'});
  try{
    const context=await browser.newContext({viewport:{width:1200,height:850},offline:true});
    const page=await context.newPage();
    await page.goto(pathToFileURL(__filename).href);
    await page.setContent('<!doctype html><html lang="zh-CN"><body></body></html>');
    await page.addStyleTag({path:path.resolve(__dirname,'../static/report.css')});
    for(const file of ['frame_trace_evidence.js','frame_evidence_sheet.js']){
      const content=await readFile(path.resolve(__dirname,'../static',file),'utf8');
      // The report publisher inserts its watermark before the closing body tag.
      assert.doesNotMatch(content,/<\/body>/i);
      await page.addScriptTag({content});
    }
    await page.evaluate(async evidence=>{
      const result={rank:2,root_cause:'测量高负载'};
      const fn={name:'measure',role:'main'};
      const sides=[11,22];
      const row={root_cause:'测量负载增加',impact_us:1125,traceBinding:{fn},comparison_tables:[{rows:[
        {metric:'等效负载',unit:'ms',target:5.125,baseline:4,delta:1.125}]}]};
      window.testInput={
        differences:[row],impactFor:()=>testInput.impact,
        item:{baseline_match:{matched:true},test_scene_name:'示例_容器重启后冷启动_DH',
          atom_scene_operation:'采集后段（构造）'},side:'target',links:['',''],
        rows:sides.map(thread_id=>[{...result,attribution_group:'load',traceBinding:{fn:{...fn,
          thread_id,execution_call_indices:[2],execution_windows_us:[[8000,11000]]}}}]),
        versions:{target_version_name:'R1',baseline_version_name:'baseline'},
        frames:[20,15].map((frame_duration_ms,i)=>({frame_duration_ms,analysis_results:[result],
          frame_attribution:{source_id:String(sides[i])},trace_version_label:'105 版'})),
        issue:{name:'测量负载增加',description:'影响时长 +1.125 ms',difference:true,row,rank:2,selected:0},
        impact:{line:'1 个操作 · 2 帧',apps:[{name:'示例',operations:['容器重启后冷启动（2 帧）'],count:2}]},
        load:async()=>evidence
      };
      await PerfSageEvidenceSheet.open(window.testInput);
    },{target:windowData(11,20),baseline:windowData(22,15)});
    assert.deepEqual(await page.locator('.scene strong').allTextContents(),['示例','容器重启后冷启动']);
    assert.equal(await page.locator('.sheet-browser .head strong[title]').innerText(),'测量负载增加');
    assert.equal(await page.locator('.detail').innerText(),'影响时长 +1.125 ms');
    assert.equal(await page.locator('.reach table').isVisible(),false);
    await page.locator('.reach summary').click();
    assert.deepEqual(await page.locator('.reach td').allTextContents(),['示例','容器重启后冷启动（2 帧）','2']);
    await page.locator('.reach summary').click();
    assert.equal(await page.locator('[data-together]').isChecked(),true);
    assert.match(await page.locator('.editions').textContent(),/目标版本　R1.*基线版本　105 版（Trace 文件名）/);
    assert.match(await page.locator('.side-caption strong').first().innerText(),/等效负载.*5.125 ms/);
    const geometry=await page.locator('.trace-pane>svg').evaluateAll(nodes=>nodes.map(el=>el.getBoundingClientRect().toJSON()));
    assert.equal(geometry[0].top,geometry[1].top);
    assert.ok(geometry[0].right<=geometry[1].left);
    assert.ok(geometry.every(r=>r.height>0&&r.bottom<=page.viewportSize().height));
    assert.match(await page.locator('[data-annotation="1"]').textContent(),/等效负载.*4.000 ms/);
    assert.doesNotMatch(await page.locator('.sheet-browser').innerText(),/采集阶段|采集后段/);
    assert.doesNotMatch(await page.locator('.sheet-browser').innerText(),/请协助|核查|反馈/);
    const panes=page.locator('.trace-pane');
    assert.equal(await panes.count(),2);
    const pointers=panes.locator('[data-difference-pointer]');
    assert.deepEqual(await pointers.evaluateAll(nodes=>nodes.map(n=>n.dataset.differencePointer)),['longer','peer']);
    const tail=await panes.first().locator('[data-frame-trace-evidence-range="second"]').boundingBox();
    const arrow=await pointers.first().locator('path').first().boundingBox();
    assert.ok(Math.abs((tail.x+tail.width/2)-(arrow.x+arrow.width/2))<1);
    assert.ok(arrow.y>=tail.y+tail.height-1);
    for(const pane of await panes.all()){
      assert.ok(await pane.isVisible());
      assert.equal(await pane.locator('[data-spot]').count(),4);
      assert.equal(await pane.locator('[data-frame-trace-evidence-range="second"]').count(),1);
      assert.equal(await pane.locator('[data-frame-trace-evidence-range="first"]').count(),0);
      assert.match(await pane.innerText(),/traversal/);
    }
    const x=side=>panes.nth(side).locator('[data-frame-trace-event="second"] rect').first().getAttribute('x');
    assert.equal(await x(0),await x(1));
    await panes.first().locator('[data-frame-trace-event="second"] rect').first().dispatchEvent('click');
    assert.equal(await page.locator('.trace-pane.zoomed:visible').count(),2);
    assert.equal(await page.locator('.trace-pane:not(.zoomed):visible').count(),0);
    await page.locator('[data-detail]').uncheck();
    assert.equal(await page.locator('.trace-pane:not(.zoomed):visible').count(),2);
    await page.locator('[data-clear]').click();
    await page.locator('[data-together]').check();
    await page.locator('[data-enlarge]').check();
    assert.ok(await page.locator('.trace-panes').evaluate(el=>el.scrollWidth>el.clientWidth));
    await page.locator('.trace-records summary').click();
    assert.match(await page.locator('.trace-events').innerText(),/目标帧 #1 · TID 11.*measure.*\n基线帧 #1 · TID 22.*measure/);
    await page.locator('[data-close]').click();
    await page.evaluate(()=>PerfSageEvidenceSheet.open({...testInput,restore:{peer:true},
      issue:{name:'测量高负载',description:'影响时长 5.125 ms',selected:0,row:testInput.rows[0][0]}}));
    assert.equal(await page.locator('.sheet-browser .head strong[title]').innerText(),'测量高负载');
    assert.equal(await page.locator('.detail').innerText(),'影响时长 5.125 ms');
    assert.equal(await page.locator('.editions').textContent(),'目标版本　R1');
    assert.equal(await panes.count(),1);
    assert.equal(await page.locator('[data-duration-diff]').count(),0);
    assert.equal(await pointers.count(),0);
    await page.locator('[data-close]').click();
    // Saved-only cards use the same navigation even if the peer has no ledger.
    await page.evaluate(()=>{
      const first={root_cause:'测量高负载',evidence:'影响时长 5.125 ms',rank:2};
      const second={root_cause:'绘制高负载',evidence:'影响时长 3 ms',rank:3};
      const baseline={root_cause:'布局高负载',evidence:'影响时长 4 ms'};
      window.savedInput={...testInput,rows:[[first,second],[baseline]],issue:null,differences:null};
      return PerfSageEvidenceSheet.open(savedInput);
    });
    const rows=page.locator('[data-issue-row]');
    assert.equal(await page.locator('.sheet-browser').count(),1);
    assert.equal(await page.locator('.handoff,.conclusions,[data-peer],footer').count(),0);
    assert.equal(await rows.count(),2);
    assert.match(await rows.first().innerText(),/测量高负载.*—/s);
    await rows.nth(1).click();
    assert.equal(await page.locator('.detail').innerText(),'影响时长 3 ms');
    await page.locator('.sheet-actions summary').click();
    await page.locator('[data-message]').click();
    const message=await page.locator('[data-url]').inputValue();
    assert.match(message,/绘制高负载.*3 ms/s);
    assert.doesNotMatch(message,/布局高负载|差异分析/);
    await page.locator('[data-view="1"]').click();
    assert.equal(await rows.count(),1);
    assert.match(await rows.first().innerText(),/布局高负载/);
    await page.locator('[data-view="0"]').click();
    await page.locator('[data-view="locate"]').click();
    assert.equal(await page.locator('.trace-pane').count(),1);
    assert.equal(await page.locator('[data-frame-trace-evidence-range="second"]').count(),1);
    await page.locator('[data-close]').click();
    await page.evaluate(()=>PerfSageEvidenceSheet.open({...savedInput,issue:{
      name:'手工标记',description:'记录的结论',rank:5,selected:0,row:null},
      restore:{peer:false,title:'旧链接'},load:async()=>{throw new Error('读取失败');}}));
    assert.equal(await page.locator('.sheet-browser .custom-title').innerText(),'旧链接');
    assert.equal(await page.locator('.detail').innerText(),'记录的结论');
    assert.match(await page.locator('[role=status]').innerText(),/读取失败/);
    await page.locator('[data-view="analysis"]').click();
    assert.equal(await page.locator('[data-issue-row][aria-pressed=true]').getAttribute('title'),'手工标记');
    await page.locator('[data-close]').click();
    await page.evaluate(()=>PerfSageEvidenceSheet.open({...savedInput,issue:null,
      frames:[testInput.frames[0],null],rows:[null,null],load:async()=>({})}));
    assert.match(await page.locator('.sheet-browser').innerText(),/没有可展示的单帧根因/);
    await page.locator('[data-view="trace"]').click();
    assert.match(await page.locator('.trace-pane').innerText(),/未保存 Trace 轨道/);
    await page.locator('[data-close]').click();
    await testHandoffFlow(page);
  }finally{
    await browser.close();
  }
}

async function testHandoffFlow(page){
  await page.evaluate(async()=>{
    const part='blocker_priority_inversion';
    const evidence=await testInput.load();
    const frames=structuredClone(testInput.frames);
    const members=[[11420,11720],[11857]].map((ids,i)=>{
      const w=evidence[i?'baseline':'target'],tid=Number(w.main_thread_key);
      w.tracks[1].events[2].parent_event_id='frame';
      const list=ids.map((thread_id,j)=>{
        const start=2000+3000*j,end=start+(i?1000:j?2000:3000);
        return {thread_id,thread_name:'Worker',waiting_thread_id:tid,incarnation:1,
          intervals_us:[[start,end]],impact_us:end-start,wake_paths:[[start,end,[tid,thread_id,thread_id,thread_id+1]]]};
      });
      const states=w.tracks[0];
      states.events=list.map(({thread_id,intervals_us:[[a,b]]})=>({id:'wait'+thread_id,name:'Sleep',
        start_ms:(a-w.start_ns/1000)/1000,end_ms:(b-w.start_ns/1000)/1000}));
      w.tracks.push(...list.map(({thread_id,thread_name})=>({kind:'state',thread_id,thread_name,thread_key:String(thread_id),
        events:[{id:'ready'+thread_id,name:'Runnable',start_ms:0,end_ms:7}]})));
      w.relations=list.map(({thread_id},j)=>({id:'wake'+thread_id,kind:'wakeup',source_id:w.source_id,
        source_thread:String(thread_id),target_thread:String(tid),source_lines:[thread_id,thread_id+1],
        source_event_id:'ready'+thread_id,target_event_id:'wait'+thread_id,
        source_ms:states.events[j].end_ms,target_ms:states.events[j].end_ms}));
      frames[i].vsync_id=i?3436:3556;
      Object.assign(frames[i].frame_attribution,{entry_blockers:{sleep:list},
        ready_ranges_us:list.map(m=>['sleep','priority_inversion',m.thread_id,...m.intervals_us[0]])});
      return list;
    });
    const pool={...members[0][0],part,worker_key:'Worker',role:'main',waiter:'UI',members:members[0],
      baseline_members:members[1],impact_us:4000,target_us:5000,baseline_us:1000};
    const wait={root_cause:'UI被Worker阻塞，优先级反转影响时长增加',attribution_group:'sleep',impact_us:4000,
      evidence:'影响时长 +4.000 ms',traceBinding:{worker:pool,part},
      comparison_tables:[{rows:[{metric:'优先级反转',unit:'ms',target:5,baseline:1,delta:4}]}]};
    const measure={...testInput.issue.row,attribution_group:'load',root_cause:'测量负载增加',impact_us:1125,
      evidence:'影响时长 +1.125 ms'};
    window.handoffInput={...testInput,frames,issue:null,comparison:{status:'measured',duration_us:5000},
      locator:{name:'测量高负载',button:0,candidate:0},route:{issue_index:0,issue_side:'target'},
      rows:testInput.rows.map(([r])=>[{...r,impact_us:4000,evidence:'影响时长 4.000 ms'}]),
      differences:[wait,measure,{...wait,root_cause:'已改善项',impact_us:-1000},{...wait,root_cause:'持平项',impact_us:0}],
      impactFor:()=>testInput.impact,load:async()=>evidence};
    await PerfSageEvidenceSheet.open(handoffInput);
  });
  const summary=page.locator('[data-summary-issue]');
  assert.equal(await summary.count(),2);
  const download=async action=>{
    await page.locator('.sheet-actions summary').click();
    const [file]=await Promise.all([page.waitForEvent('download'),page.locator(action).click()]);
    return readFile(await file.path());
  };
  await page.locator('.sheet-actions summary').click();
  await page.locator('[data-message]').click();
  const message=await page.locator('[data-url]').inputValue();
  assert.match(message,/整帧净差.*\+5\.000 ms.*优先级反转.*\+4\.000 ms.*测量负载增加.*\+1\.125 ms/s);
  assert.doesNotMatch(message,/已改善项|持平项|首因影响范围/);
  const html=(await download('[data-export]')).toString();
  assert.doesNotMatch(html,/<script|已改善项|持平项|class="handoff"/);
  const offline=await page.context().newPage();
  await offline.setContent(html);
  assert.deepEqual(await offline.locator('main>details>summary').allTextContents(),
    ['目标帧根因','差异分析','基线帧根因','整帧 Trace 证据']);
  await offline.getByText('差异分析',{exact:true}).click();
  await offline.locator('[data-tab="diff"] .issues details summary').first().click();
  assert.match(await offline.locator('.issues details[open] .members').first().innerText(),/11420.*11720/s);
  await offline.close();
  const image=await download('[data-save]');
  assert.equal(image.toString('ascii',1,4),'PNG');
  assert.equal(image.readUInt32BE(16),2280);
  assert.ok(image.readUInt32BE(20)>200);
  await summary.first().click();
  const problems=page.locator('[data-issue-row]');
  assert.equal(await problems.count(),2);
  assert.equal(await problems.first().getAttribute('aria-pressed'),'true');
  for(const side of [0,1]){
    await page.locator('[data-view="'+side+'"]').click();
    assert.equal(await problems.count(),1);
    assert.match(await problems.first().innerText(),/测量高负载/);
  }
  await page.locator('[data-view="diff"]').click();
  await page.locator('[data-member-side="0"][data-tid="11420"]').click();
  const visibleWorker=page.locator('[data-spot][data-frame-trace-thread="11420"]');
  assert.ok(await visibleWorker.count());
  assert.equal(await page.locator('[data-spot][data-frame-trace-thread="11720"]').count(),0);
  assert.ok(await page.locator('[data-spot][data-frame-trace-thread="11857"]').count());
  await page.locator('[data-link]').click();
  const url=new URL(await page.locator('[data-url]').inputValue());
  const restore=JSON.parse(new URLSearchParams(url.hash.slice(1)).get('sheet'));
  await page.locator('[data-close]').click();
  await page.evaluate(restore=>PerfSageEvidenceSheet.open({...handoffInput,restore}),restore);
  assert.ok(await visibleWorker.count());
  assert.equal(await page.locator('[data-spot][data-frame-trace-thread="11720"]').count(),0);
  await page.locator('[data-view="analysis"]').click();
  await problems.nth(1).click();
  assert.equal(await problems.nth(1).getAttribute('aria-pressed'),'true');
  await page.locator('[data-view="trace"]').first().click();
  assert.equal(await page.locator('path[marker-end]').count(),0);
  assert.ok(await page.locator('[data-frame-trace-evidence-range="second"]').count());
  await page.locator('[data-frame-trace-event="second"] rect').first().dispatchEvent('click');
  assert.match(await page.locator('.sheet-browser .path').innerText(),/traversal.*measure/);
  await page.locator('[data-view="summary"]').click();
  assert.equal(await summary.count(),2);
  await page.locator('[data-close]').click();
  await page.evaluate(()=>PerfSageEvidenceSheet.open({...handoffInput,candidate:true}));
  assert.equal(await page.locator('[data-view="diff"]').count(),0);
  assert.equal(await summary.filter({hasText:'优先级反转'}).count(),0);
  assert.equal(await page.locator('[data-member-side="1"]').count(),0);
}
main().catch(error=>{console.error(error);process.exitCode=1;});
