// Run with the same Playwright/Chrome environment as report_frame_multiselect.
const assert=require('node:assert/strict');
const path=require('node:path');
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
    const page=await browser.newPage({viewport:{width:1200,height:850}});
    for(const file of ['frame_trace_evidence.js','frame_evidence_sheet.js'])
      await page.addScriptTag({path:path.resolve(__dirname,'../static',file)});
    await page.evaluate(async evidence=>{
      const result={rank:2,root_cause:'测量高负载'};
      const fn={name:'measure',role:'main'};
      const sides=[11,22];
      const row={traceBinding:{fn},comparison_tables:[{rows:[
        {metric:'等效负载',unit:'ms',target:5.125,baseline:4,delta:1.125}]}]};
      window.testInput={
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
    assert.equal(await page.locator('.handoff h2').innerText(),'测量负载增加');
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
    assert.doesNotMatch(await page.locator('.handoff').innerText(),/采集阶段|采集后段/);
    assert.doesNotMatch(await page.locator('.handoff').innerText(),/请协助|核查|反馈/);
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
    assert.equal(await page.locator('.handoff h2').innerText(),'测量高负载');
    assert.equal(await page.locator('.detail').innerText(),'影响时长 5.125 ms');
    assert.equal(await page.locator('.editions').textContent(),'目标版本　R1');
    assert.equal(await panes.count(),1);
    assert.equal(await page.locator('[data-duration-diff]').count(),0);
    assert.equal(await pointers.count(),0);
  }finally{
    await browser.close();
  }
}
main().catch(error=>{console.error(error);process.exitCode=1;});
