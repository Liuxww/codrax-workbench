// Exercise the shipped Jinja template and report script in Chromium.
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const path=require('node:path');
const {chromium}=require('playwright');

const root=path.resolve(__dirname,'..');
const longRoot='CPU '+'VeryLongFunctionName'.repeat(12)+' missed render deadline';
const longCase='从首页进入设置并连续切换多个账号后返回首页'.repeat(3);
const longOperation='OpenSettingsAndSwitchAccount'.repeat(5);
const row=(name,app_name,test_scene_name,atom_scene_operation,cause,baseline_match,status,mechanism)=>({
  frame_key:name,app_name,test_scene_name,atom_scene_operation,baseline_match,
  target:{function_name:name,frame_duration_ms:40,analysis_results:[{root_cause:cause}],
    special_frame_tags:mechanism?[{id:mechanism}]:[]},
  baseline:status?{function_name:'baseline-'+name,frame_duration_ms:20,frame_status:status,analysis_results:[]}:null
});
const items=[
  row('alpha-start','Alpha 客户端','首页','启动',longRoot,{matched:true},'normal','first_frame'),
  row('beta-scroll','Beta 客户端','首页','滚动','IO wait',{reference_only:true},'jank','jit_compile'),
  row('alpha-switch','Alpha 客户端','设置','切换','Scheduler wait',{matched:true},'normal'),
  row('gamma-start','Gamma 客户端',longCase,longOperation,'CPU busy',{matched:false},null)
];
items[0].target.frame_duration_ms=30.3;
items[0].baseline.frame_duration_ms=40.4;
items[2].target.frame_duration_ms=18;
items[3].target.frame_duration_ms=null;
items[2].operation_frame_match={candidates:[{status:'normal'},{status:'jank'}]};
const baseline=[row('baseline-saved','Baseline 客户端','回归','启动','Baseline CPU',{not_applicable:true})];

function html(hasBaseline,rows=items,baselineRows=baseline){
  const payload={report_layout:{pages:['frame'],has_baseline:hasBaseline},overview:{version_comparison:{baseline_frame_count:17}},
    frame:{items:rows,baseline_items:baselineRows,baseline_items_available:true,
      overview:{observed_jank_count:26,target_frame_count:rows.length,matched_frame_count:2,reference_frame_count:1,comparison_enabled:hasBaseline}}};
  return execFileSync(process.env.PERFSAGE_TEST_PYTHON||'python',['-B','-c',[
    'import json,sys',
    'from perfsage.reporting import ReportRenderer',
    'sys.stdout.buffer.write(ReportRenderer().render(json.load(sys.stdin)).encode("utf-8"))'
  ].join('\n')],{cwd:root,env:{...process.env,PYTHONPATH:path.join(root,'src'),PYTHONUTF8:'1'},
    input:JSON.stringify(payload),encoding:'utf8'});
}

async function main(){
  const browser=await chromium.launch({headless:true,chromiumSandbox:true,
    ...(process.env.PERFSAGE_TEST_CHROME?{executablePath:process.env.PERFSAGE_TEST_CHROME}:{channel:'chrome'})});
  try{
    const page=await browser.newPage({viewport:{width:1180,height:850}});
    const count=async n=>assert.equal(await page.locator('#frameResultCount').textContent(),String(n));
    const matchMetrics=async expected=>{
      const cards=page.locator('#page-frame .metric-card:visible');
      assert.deepEqual((await cards.allInnerTexts()).slice(1).map(text=>text.trim().split(/\s+/)),expected);
    };
    const picker=id=>page.locator('.frame-filter-picker').filter({has:page.locator('#'+id)});
    const selection=id=>page.locator('#'+id+'Selection').textContent();
    const open=async id=>{
      const control=picker(id);
      await control.locator('summary').click();
      return control;
    };
    const check=(control,name)=>control.getByRole('checkbox',{name,exact:true}).check();
    const load=async (comparison,rows,baselineRows)=>{
      await page.goto('about:blank');
      await page.setContent(html(comparison,rows,baselineRows));
      await page.locator('[data-page-target="frame"]').click();
    };

    const traceWindow=(start_ns,duration_ms)=>({start_ns,duration_ms,tracks:[
      {thread_key:'1',kind:'state',events:[{id:'run',name:'Running',start_ms:0,end_ms:duration_ms}]}
    ]});
    const paired=row('target-long','Alpha','首页','启动','CPU',{matched:true},'normal');
    paired.target.frame_attribution_difference={status:'measured',duration_us:20000};
    paired.trace_evidence={target:traceWindow(1230000000,40),baseline:traceWindow(5670000000,20)};
    await load(true,[paired]);
    await page.locator('[data-frame-thumbnail]').click();
    const charts=page.locator('.frame-trace-side svg');
    await charts.last().waitFor();
    assert.deepEqual(await charts.evaluateAll(svgs=>svgs.map(svg=>{
      const ticks=svg.querySelectorAll('text[y="18"]');
      const run=svg.querySelector('[data-frame-trace-event="run"] rect');
      return [ticks[0].textContent,ticks[ticks.length-1].textContent,run.getAttribute('width')];
    })),[['1230.00 ms','1270.00 ms','920'],['5670.00 ms','5690.00 ms','920']]);
    assert.match(await page.locator('.frame-trace-evidence').innerText(),/目标帧多用 20\.000 ms/);
    assert.equal(await charts.first().locator('rect[y="21"]').getAttribute('width'),'460');

    const reversed=row('baseline-long','Alpha','首页','启动','Baseline CPU',{matched:true},'normal');
    reversed.comparison_direction='baseline_to_target';
    reversed.target.frame_attribution_difference={status:'measured',duration_us:20000};
    await load(true,items,[reversed]);
    await page.locator('#frViewSide').selectOption('baseline');
    await count(1);
    await matchMetrics([['已匹配目标','1','100.0%'],['未匹配','0','0.0%']]);
    assert.equal(await page.locator('#frameObservedCount').innerText(),'检测记录 17 帧');
    const panels=page.locator('#frameList .version-panel');
    assert.match(await panels.first().innerText(),/基线版本/);
    assert.match(await panels.last().innerText(),/目标版本[\s\S]*目标未丢帧/);
    assert.match(await page.locator('#frameList').innerText(),/基线 − 目标[\s\S]*\+20\.000 ms/);
    await page.locator('#frViewSide').selectOption('target');
    await matchMetrics([['已匹配基线','3','75.0%'],['未匹配','1','25.0%']]);
    assert.equal(await page.locator('#frameObservedCount').innerText(),'检测记录 26 帧');
    assert.doesNotMatch(await page.locator('#frameList').innerText(),/基线 − 目标/);

    const reference={...reversed,frame_key:'reference',baseline_match:{reference_only:true},
      baseline:{...reversed.baseline,frame_status:'jank'}};
    const unmatched={...reversed,frame_key:'unmatched',baseline:null,baseline_match:{matched:false},frame_count:4};
    await load(true,items,[reversed,reference,unmatched]);
    await page.locator('#frViewSide').selectOption('baseline');
    await count(6);
    await matchMetrics([['已匹配目标','2','33.3%'],['未匹配','4','66.7%']]);
    const targetMatch='frFilterTargetMatchStatus',targetStatus='frFilterTargetStatus';
    const labels=await page.locator('#page-frame .frame-filter-label:visible').allTextContents();
    assert.deepEqual(labels.slice(-2),['目标匹配状态','目标帧状态']);
    const reverseMatch=await open(targetMatch);
    await check(reverseMatch,'未匹配');
    await count(4);
    const reverseStatus=await open(targetStatus);
    await check(reverseStatus,'目标未丢帧');
    await count(0);
    await check(await open(targetMatch),'已匹配');
    await count(1);
    assert.match(await panels.last().textContent(),/目标未丢帧/);
    await check(await open(targetStatus),'目标丢帧');
    await count(2);
    await reverseStatus.getByRole('checkbox',{name:'目标未丢帧'}).uncheck();
    await count(1);
    assert.match(await panels.last().textContent(),/目标丢帧/);
    await page.locator('#frViewSide').selectOption('target');
    await count(4);
    assert.equal(await selection('frFilterMatchStatus'),'全部');
    assert.equal(await selection('frFilterBaselineStatus'),'全部');
    await page.locator('#frViewSide').selectOption('baseline');
    assert.equal(await selection(targetStatus),'目标丢帧');
    await count(1);
    await (await open(targetStatus)).getByRole('button',{name:'清空目标帧状态筛选'}).click();
    await count(6);
    await load(true,items,[]);
    await page.locator('#frViewSide').selectOption('baseline');
    await matchMetrics([['已匹配目标','0','0.0%'],['未匹配','0','0.0%']]);
    await load(true);
    await page.locator('#frViewSide').selectOption('baseline');
    await matchMetrics([['已匹配目标','不可用'],['未匹配','不可用']]);
    await check(await open(targetMatch),'未匹配');
    await count(0);
    await reverseMatch.getByRole('button',{name:'清空目标匹配状态筛选'}).click();
    await count(1);
    await page.locator('#frViewSide').selectOption('target');
    await count(4);
    assert.equal(await picker('frFilterRadarType').count(),0);
    await check(await open('frFilterAtomicOperation'),longOperation);
    await check(await open('frFilterApplication'),'Alpha 客户端');
    assert.equal(await selection('frFilterAtomicOperation'),longOperation);
    await count(0);
    await check(picker('frFilterApplication'),'Gamma 客户端');
    await count(1);
    await check(await open('frFilterTestCase'),longCase);
    await page.keyboard.press('Escape');
    for(const width of [1180,800,390]){
      await page.setViewportSize({width,height:850});
      for(const [id,name] of [['frFilterTestCase',longCase],['frFilterAtomicOperation',longOperation]]){
        const control=picker(id);
        assert.equal(await control.locator('.frame-filter-selection').getAttribute('title'),name);
        const bounds=await control.evaluate(el=>({
          field:el.parentElement.clientWidth,
          picker:el.offsetWidth
        }));
        assert(bounds.picker<=bounds.field,`${id} at ${width}px: ${bounds.picker}px exceeds ${bounds.field}px`);
        await open(id);
        assert(await control.getByRole('checkbox',{name,exact:true}).isChecked());
        await page.keyboard.press('Escape');
      }
    }
    await page.setViewportSize({width:1180,height:850});
    await (await open('frFilterApplication')).getByRole('checkbox',{name:'Gamma 客户端'}).uncheck();
    await count(0);
    assert.equal(await selection('frFilterTestCase'),longCase);
    assert.equal(await selection('frFilterAtomicOperation'),longOperation);
    await (await open('frFilterTestCase')).getByRole('button',{name:'清空测试用例筛选'}).click();
    await count(0);
    await (await open('frFilterAtomicOperation')).getByRole('button',{name:'清空原子操作筛选'}).click();
    await count(2);
    await load(true,[{...items[0],frame_application_label:'Alpha 客户端（推断）'},...items.slice(1)]);
    const apps=await open('frFilterApplication');
    const search=apps.getByRole('searchbox');
    await search.fill('  aLP 客户  ');
    await check(apps,'Alpha 客户端');
    await count(2);
    assert.equal(await page.locator('.context-line').filter({hasText:'Alpha 客户端（推断）'}).count(),1);
    assert.doesNotMatch(await apps.textContent(),/推断|应用未识别/);
    await search.fill('BET 客户');
    assert.equal(await apps.getByRole('checkbox',{name:'Alpha 客户端'}).count(),0);
    await count(2);
    await check(apps,'Beta 客户端');
    await count(3);
    assert.equal(await selection('frFilterApplication'),'已选 2 项');
    await search.fill('missing');
    assert.match(await apps.getByRole('status').textContent(),/没有匹配的选项/);
    await search.fill('');
    for(const name of ['Alpha 客户端','Beta 客户端'])assert(await apps.getByRole('checkbox',{name}).isChecked());
    await search.press('Escape');
    assert.equal(await apps.evaluate(el=>el.open),false);
    assert(await apps.locator('summary').evaluate(el=>document.activeElement===el));

    const cases=await open('frFilterTestCase');
    await check(cases,'首页');
    await count(2);
    const operations=await open('frFilterAtomicOperation');
    assert.equal(await cases.evaluate(el=>el.open),false);
    assert.equal(await operations.getByRole('checkbox',{name:'切换'}).count(),0);
    await check(operations,'启动');
    await count(1);

    const roots=await open('frFilterRootCause');
    await roots.getByRole('searchbox').fill('missed deadline CPU');
    await check(roots,longRoot);
    assert.equal(await selection('frFilterRootCause'),longRoot);
    const side=page.locator('#frViewSide');
    await side.selectOption('baseline');
    assert.equal(await selection('frFilterRootCause'),longRoot);
    await count(0);
    await side.selectOption('target');
    await count(1);
    await open('frFilterRootCause');
    assert(await roots.getByRole('checkbox',{name:longRoot,exact:true}).isChecked());
    await roots.getByRole('button',{name:'清空根因筛选'}).click();
    assert.equal(await selection('frFilterRootCause'),'全部');
    await count(1);

    await check(await open('frFilterMatchStatus'),'已匹配');
    await check(await open('frFilterBaselineStatus'),'基线未丢帧');
    await page.locator('#frSearch').fill('启动');
    await page.locator('#frameSort').selectOption('match_score_desc');
    await count(1);
    await side.selectOption('baseline');
    await count(0);
    assert.equal(await selection('frFilterApplication'),'已选 2 项');
    assert.equal(await selection('frFilterTestCase'),'首页');
    assert.equal(await selection('frFilterAtomicOperation'),'启动');
    assert.equal(await page.locator('#frSearch').inputValue(),'启动');
    assert.equal(await apps.locator('input[type=search]').inputValue(),'');
    assert.equal(await picker('frFilterMatchStatus').isVisible(),false);
    assert.equal(await selection(targetMatch),'全部');
    assert.equal(await selection(targetStatus),'全部');
    await open('frFilterApplication');
    for(const name of ['Alpha 客户端','Beta 客户端'])assert(await apps.getByRole('checkbox',{name}).isChecked());
    await apps.getByRole('button',{name:'清空应用筛选'}).click();
    await (await open('frFilterTestCase')).getByRole('button',{name:'清空测试用例筛选'}).click();
    await count(1);
    await side.selectOption('target');
    assert.equal(await selection('frFilterApplication'),'全部');
    assert.equal(await selection('frFilterMatchStatus'),'已匹配');
    assert.equal(await selection('frFilterBaselineStatus'),'基线未丢帧');
    assert.equal(await page.locator('#frameSort').inputValue(),'match_score_desc');
    await count(1);

    await load(true);
    const matching=await open('frFilterMatchStatus');
    await check(matching,'已匹配');
    await count(3);
    await check(matching,'未匹配');
    await count(4);
    const status=await open('frFilterBaselineStatus');
    await check(status,'基线丢帧');
    await count(1);
    await check(status,'基线未丢帧');
    await count(3);

    await load(true);
    const metric=page.locator('#frDurationMetric');
    const min=page.locator('#frDurationMin');
    const max=page.locator('#frDurationMax');
    await min.fill('30.3');
    await count(2);
    await max.fill('30.3');
    await count(1);
    await side.selectOption('baseline');
    assert.equal(await min.inputValue(),'30.3');
    assert.equal(await max.inputValue(),'30.3');
    await count(0);
    await side.selectOption('target');
    await count(1);
    const durationApps=await open('frFilterApplication');
    await check(durationApps,'Beta 客户端');
    await count(0);
    await durationApps.getByRole('button',{name:'清空应用筛选'}).click();
    await min.fill('31');
    assert.match(await page.locator('#frDurationError').textContent(),/下限不能大于上限/);
    await min.fill('');
    await count(2);
    await max.fill('');
    await count(4);
    await metric.selectOption('baseline');
    await min.fill('20');
    await max.fill('20');
    // beta-scroll has a selected reference baseline. alpha-switch still has two candidates.
    await count(1);
    assert.match(await page.locator('#frameList').textContent(),/Beta 客户端/);
    await max.fill('40.4');
    await min.fill('40.4');
    await count(1);
    await metric.selectOption('difference');
    await min.fill('-10.1');
    await max.fill('-10.1');
    await count(1);
    await page.locator('#frViewSide').selectOption('baseline');
    assert.equal(await metric.inputValue(),'current');
    assert.equal(await min.inputValue(),'');
    assert.equal(await max.inputValue(),'');
    assert(await metric.locator('[value=difference]').evaluate(option=>!option.hidden&&!option.disabled));
    await max.fill('39.9');
    await count(0);
    await max.fill('40');
    await count(1);
    await side.selectOption('target');
    assert.equal(await metric.inputValue(),'difference');
    assert.equal(await min.inputValue(),'-10.1');
    assert.equal(await max.inputValue(),'-10.1');
    await count(1);
    await side.selectOption('baseline');
    assert.equal(await max.inputValue(),'40');
    await count(1);

    await load(true,items,[reversed,unmatched]);
    await side.selectOption('baseline');
    assert.equal(await metric.locator('[value=baseline]').innerText(),'配对目标帧时长');
    assert.equal(await metric.locator('[value=difference]').innerText(),'帧时长差值（基线 − 目标）');
    await metric.selectOption('baseline');
    await min.fill('20');
    await max.fill('20');
    await count(1);
    await metric.selectOption('difference');
    await count(1);
    await page.locator('#frameSort').selectOption('match_score_desc');
    await side.selectOption('target');
    assert.equal(await metric.inputValue(),'current');
    assert.equal(await metric.locator('[value=difference]').innerText(),'帧时长差值（目标 − 基线）');
    await side.selectOption('baseline');
    assert.equal(await metric.inputValue(),'difference');
    assert.equal(await min.inputValue(),'20');
    assert.equal(await page.locator('#frameSort').inputValue(),'match_score_desc');
    await page.locator('#frameSort').selectOption('duration_diff_desc');
    await count(1);
    await page.setViewportSize({width:390,height:844});
    await load(false);
    await matchMetrics([]);
    assert.equal(await picker('frFilterMatchStatus').count(),0);
    assert.equal(await picker(targetMatch).count(),0);
    assert.equal(await picker(targetStatus).count(),0);
    assert.equal(await metric.locator('option').count(),1);
    assert(await max.evaluate(el=>el.getBoundingClientRect().right<=innerWidth));
    const mechanisms=await open('frFilterMechanism');
    await mechanisms.getByRole('searchbox').fill('首帧');
    await check(mechanisms,'首帧');
    await count(1);
    assert(await mechanisms.locator('.frame-filter-menu').evaluate(el=>{
      const rect=el.getBoundingClientRect();
      return rect.left>=0&&rect.right<=innerWidth;
    }));
    await max.fill('30');
    await count(0);
    await max.fill('30.3');
    await count(1);
    const radarRows=Array.from({length:21},(_,n)=>row('ui-'+n,'Alpha','首页','启动','CPU',{matched:false}));
    for(const item of radarRows)item.target.harmony_radar_hits=[{kind:'ui_stall',reported_ms:120}];
    radarRows[0].target.harmony_radar_hits.push({kind:'ui_animation',reported_ms:55});
    const rs=row('rs-only','Beta','首页','滚动','IO',{matched:true},'jank');
    rs.target.harmony_radar_hits=[{kind:'rs_animation',reported_ms:60}];
    rs.baseline.harmony_radar_hits=[{kind:'rs_stall',reported_ms:110}];
    const saved=structuredClone(baseline);
    saved[0].target.harmony_radar_hits=rs.baseline.harmony_radar_hits;
    await load(true,[...radarRows,rs,items[3]],saved);
    const radar=await open('frFilterRadarType');
    await check(radar,'UI 大卡顿');
    await count(21);
    await check(radar,'UI 动效丢帧');
    await count(21);
    await page.keyboard.press('Escape');
    await page.locator('[data-frame-page="next"]').click();
    assert.match(await page.locator('#framePager').textContent(),/2 \/ 2/);
    await check(await open('frFilterRadarType'),'RS 动效丢帧');
    await count(22);
    assert.match(await page.locator('#framePager').textContent(),/1 \/ 2/);
    await check(await open('frFilterApplication'),'Beta');
    await count(1);
    await picker('frFilterApplication').getByRole('button',{name:'清空应用筛选'}).click();
    await (await open('frFilterRadarType')).getByRole('button',{name:'清空雷达类型筛选'}).click();
    await count(23);
    await check(radar,'RS 大卡顿');
    await count(0);
    await side.selectOption('baseline');
    await count(1);
    assert.equal(await selection('frFilterRadarType'),'RS 大卡顿');
    await side.selectOption('target');
    await count(0);
    console.log('Frame filters passed in Chromium: radar types, pagination, multi-select, search, duration ranges, version switching and narrow viewport');
  }finally{
    await browser.close();
  }
}
main().catch(error=>{console.error(error);process.exitCode=1;});
