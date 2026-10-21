'use strict';
// Real production drilldown function and page templates in sandboxed Chrome.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
const root=path.resolve(__dirname,'..');
const source=fs.readFileSync(path.join(root,'static/report.js'),'utf8');
const start=source.indexOf('  function renderDrilldownWorkspaces(');
const end=source.indexOf('  function buildApplicationWorkspace(',start);
assert(start>=0&&end>start);
const implementation=source.slice(start,end);
const pair=(name,count)=>({target:{app_name:'app-A',test_scene_name:'case-A',
  operation_ordinal:1,operation_name:name,trial_id:name,jank_count:count,
  pipeline_overrun_count:0},baseline:{jank_count:1,pipeline_overrun_count:0}});
async function main(){
  const browser=await chromium.launch({headless:true,chromiumSandbox:true,
    ...(process.env.PERFSAGE_TEST_CHROME?{executablePath:process.env.PERFSAGE_TEST_CHROME}:{channel:'chrome'})});
  try{
    for(const kind of ['mixed','empty','legacy']){
      const page=await browser.newPage();
      await page.setContent(fs.readFileSync(path.join(root,'templates/pages/test_case.html'),'utf8')+
        fs.readFileSync(path.join(root,'templates/pages/operation.html'),'utf8'));
      const pairs=[pair('normal-target',0),pair('target-fault',1)];
      const data={frame:{items:[]},cross_scope_mining:{},
        ...(kind==='legacy'?{}:{unified_scope_previews:{pages:{operation:kind==='empty'?
          '<p class="empty-state">无目标丢帧操作</p>':'<article data-operation-capture="target-fault"></article>'}}})};
      await page.addScriptTag({content:`
        const REPORT_DATA=${JSON.stringify(data)};
        const esc=value=>String(value??'').replaceAll('<','&lt;');
        const scopeProblemMarkup=()=>'',qualityBadge=()=>'',trialJankTable=()=>'',
          lensTables=()=>'',organizeCapabilityCards=()=>{};
        globalThis.PerfSageOperationEvidence={renderTrials:()=>'',render:()=>''};
        ${implementation}
        window.callDrilldown=pairs=>renderDrilldownWorkspaces(
          document.getElementById('testCaseAnalysisList'),
          document.getElementById('operationAnalysisList'),pairs,()=>'');
      `});
      const before=JSON.stringify(pairs);
      await page.evaluate(pairs=>window.callDrilldown(pairs),pairs);
      const state=await page.evaluate(()=>{
        const testcase=document.getElementById('testCaseAnalysisList');
        const operation=document.getElementById('operationAnalysisList');
        return {testHidden:testcase.closest('.panel').hidden,
          testOptions:testcase.querySelectorAll('.drill-object option').length,
          operationHidden:operation.closest('.panel').hidden,
          operationOptions:operation.querySelectorAll('.drill-object option').length,
          operationText:operation.textContent};
      });
      assert.equal(state.testHidden,false,kind+' must retain case analysis');
      assert.equal(state.testOptions,1,kind+' case still uses complete paired input');
      assert.equal(state.operationHidden,kind!=='legacy');
      assert.equal(state.operationOptions,kind==='legacy'?2:0);
      if(kind!=='legacy')assert(!state.operationText.includes('normal-target'));
      assert.equal(JSON.stringify(pairs),before);
      await page.close();
    }
    console.log('PASS Chrome DOM: authoritative mixed/empty operation pages suppress generic fallback; case page and legacy fallback retained.');
  }finally{await browser.close();}
}
main().catch(error=>{console.error(error);process.exitCode=1;});
