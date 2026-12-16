'use strict';
// Executes production form functions against the real production HTML in a
// fresh sandboxed Chrome DOM. It never opens a user's saved report/profile.
const fs=require('fs'),path=require('path'),assert=require('assert');
const {chromium}=require('playwright');
const root=path.resolve(__dirname,'../src/perfsage/workbench/web');
const source=fs.readFileSync(path.join(root,'app.js'),'utf8');
const defaultJankMode=source.match(/^const DEFAULT_JANK_MODE = .*;$/m)[0];
function production(name){
  const start=source.search(new RegExp('^(?:async )?function '+name+'\\(','m'));
  assert(start>=0,name+' must exist');
  const lineEnd=source.indexOf('\n',start);
  if(source.slice(start,lineEnd).trimEnd().endsWith('}'))return source.slice(start,lineEnd);
  const end=source.indexOf('\n}',start);assert(end>=0,'function closing line: '+name);
  return source.slice(start,end+2);
}
async function main(){
  const browser=await chromium.launch({headless:true,chromiumSandbox:true,
    ...(process.env.PERFSAGE_TEST_CHROME ? {executablePath:process.env.PERFSAGE_TEST_CHROME} : {channel:'chrome'})});
  try{
    const page=await browser.newPage();
    await page.setContent(fs.readFileSync(path.join(root,'index.html'),'utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,''));
    await page.addScriptTag({content:`
      const $=id=>document.getElementById(id);
      const state={datasets:[{id:'data',assets:[{id:'asset',kind:'trace',name:'controlled.ftrace'}]}],
        profiles:[{id:'profile',radar_frames_gt_default:6}],datasetRoles:{data:'target'},historySelected:new Map(),generation:1,user:{id:'operator'},jobs:[]};
      const capability=()=>true,submissionProject=()=>'project',notice=()=>{},tab=()=>{},randomId=()=>'request-key',requiresTestCaseSelection=()=>false;
      const loadJobs=async()=>{},loadAssistantDatasets=async()=>{},updateProfiles=()=>{},updateTestCases=()=>{},availableTestCases=()=>['music'];
      const requests=[];const request=async(path,options)=>{requests.push({path,...options});return {id:'job',status:'queued'};};
      ${production('node')}
      ${production('options')}
      ${production('busy')}
      ${source.match(/^const harmonyRadarHelp=.*;$/m)[0]}
      ${production('updateRadarThresholdHelp')}
      ${production('datasetHasExcelWindows')}
      ${production('updateAnalysisRanges')}
      ${production('traceTimeBasisLabel')}
      ${production('analysisInstructions')}
      ${production('analysisDraft')}
      ${production('submitAnalysis')}
      let analysisDialogContext=null;
      ${defaultJankMode}
      const THRESHOLD_FIELDS={'frame-interval-threshold-number':16.7,'fence-gap-threshold-number':33.3};
      ${production('setDurationThreshold')}
      ${production('fillAssistantAnalysis')}
      ${production('assistantAnalysisSummary')}
      $('dataset-selection').replaceChildren(Object.assign(document.createElement('input'),{type:'checkbox',value:'data',checked:true}));
      $('profile-select').replaceChildren(Object.assign(document.createElement('option'),{value:'profile',textContent:'Profile'}));
      $('analysis-test-case').replaceChildren();$('analysis-intent').value='';
      $('analysis-intensity').value='medium';$('platform-select').value='aosp';
      $('kind-select').value='trace';updateAnalysisRanges();
      window.radarTest={state,requests,$,updateAnalysisRanges,analysisDraft,submitAnalysis,fillAssistantAnalysis,assistantAnalysisSummary};
    `});
    const call=code=>page.evaluate(code);
    assert.equal(await page.locator('#analysis-application,#analysis-scheduled-at,#history-review').count(),0);
    assert.equal(await page.locator('#analysis-intent-field').getAttribute('hidden'),null);
    await call("radarTest.$('analysis-test-case').add(new Option('music','music',true,true))");
    await call("radarTest.$('analysis-intent').value='应用：微信\\n查首滑调度延迟';radarTest.submitAnalysis()");
    const focused=await call('radarTest.requests.at(-1).body');
    assert.strictEqual(focused.application_name,'微信');
    assert.strictEqual(focused.analysis_intent,'查首滑调度延迟');
    assert.deepStrictEqual(focused.test_case_names,['music']);
    assert(!focused.scheduled_at && !focused.history_ids.length);
    await call("radarTest.$('analysis-test-case').replaceChildren();radarTest.$('analysis-intent').value=''");
    assert.match(await page.locator('#radar-threshold-help').textContent(),/安卓和卓易通/);
    assert.deepStrictEqual(await call(`({hidden:radarTest.$('radar-threshold-field').hidden,disabled:radarTest.$('radar-frames-threshold-number').disabled,value:radarTest.$('radar-frames-threshold-number').value})`),{hidden:false,disabled:false,value:''});
    await call('radarTest.submitAnalysis()');
    assert(!('radar_frames_gt' in (await call('radarTest.requests.at(-1).body'))));
    await call(`radarTest.$('platform-select').value='auto';radarTest.$('radar-frames-threshold-number').value='6';radarTest.submitAnalysis()`);
    const auto=await call('radarTest.requests.at(-1).body');
    assert.strictEqual(auto.frame_platform,'auto');
    assert.strictEqual(auto.radar_frames_gt,6);
    assert.match(await call('radarTest.assistantAnalysisSummary(radarTest.analysisDraft())'),/鸿蒙.*100 ms/);
    await call(`radarTest.$('platform-select').value='harmony';radarTest.updateAnalysisRanges();radarTest.submitAnalysis()`);
    assert.strictEqual(await call("radarTest.$('radar-frames-threshold-number').disabled"),true);
    assert.match(await page.locator('#radar-threshold-help').textContent(),/100 ms.*33 ms.*显式.*隐式/);
    assert(!('radar_frames_gt' in (await call('radarTest.requests.at(-1).body'))));
    await call(`radarTest.$('platform-select').value='aosp';radarTest.updateAnalysisRanges()`);
    await call(`radarTest.$('radar-frames-threshold-number').value='0';radarTest.submitAnalysis()`);
    assert.strictEqual(await call('radarTest.requests.at(-1).body.radar_frames_gt'),0);
    assert.match(await call('radarTest.assistantAnalysisSummary(radarTest.analysisDraft())'),/0/);
    for(const value of ['-1','2.5','9007199254740992']){
      await page.evaluate(value=>document.getElementById('radar-frames-threshold-number').value=value,value);
      assert(await call(`(()=>{try{radarTest.analysisDraft();return false;}catch(error){return true;}})()`),value+' rejected');
    }
    for(const mode of ['frame_duration','present_fence','frame_interval']){
      await call(`radarTest.$('radar-frames-threshold-number').value='2';radarTest.$('mode-select').value='${mode}';radarTest.updateAnalysisRanges()`);
      assert.strictEqual(await call(`radarTest.$('radar-threshold-field').hidden`),true);
      assert.strictEqual(await call(`radarTest.$('radar-frames-threshold-number').disabled`),true);
      await call('radarTest.submitAnalysis()');
      assert(!('radar_frames_gt' in (await call('radarTest.requests.at(-1).body'))));
    }
    for(const kind of ['startup','excel','range']){
      await call(`radarTest.$('kind-select').value='${kind==='startup'?'startup':'trace'}';radarTest.$('mode-select').value='jank_event_sync';
        radarTest.state.datasets[0].has_excel_windows=${kind==='excel'};
        radarTest.state.analysisTimeRange=${kind==='range'?"{dataset_ids:['data'],start_ms:1,end_ms:2}":'null'};radarTest.updateAnalysisRanges()`);
      assert.strictEqual(await call(`radarTest.$('radar-threshold-field').hidden`),true);
      await call('radarTest.submitAnalysis()');
      assert(!('radar_frames_gt' in (await call('radarTest.requests.at(-1).body'))));
    }
    await call(`radarTest.state.datasets[0].has_excel_windows=false;radarTest.state.analysisTimeRange=null;
      radarTest.$('kind-select').value='trace';radarTest.$('mode-select').value='jank_event_sync';
      radarTest.fillAssistantAnalysis({dataset_ids:['data'],mode:'jank_event_sync',radar_frames_gt:0},1)`);
    assert.strictEqual(await page.locator('#radar-frames-threshold-number').inputValue(),'0');
    await call(`radarTest.fillAssistantAnalysis({dataset_ids:['data']})`);
    assert.strictEqual(await page.locator('#mode-select').inputValue(),'jank_event_sync');
    assert.strictEqual(await page.locator('#radar-frames-threshold-number').inputValue(),'');
    await call(`radarTest.state.profiles[0].radar_frames_gt_default=9;updateRadarThresholdHelp()`);
    assert.strictEqual(await page.locator('#radar-frames-threshold-number').getAttribute('placeholder'),'9');
    assert.strictEqual(await page.locator('#radar-frames-threshold-number').inputValue(),'');
    await call('radarTest.submitAnalysis()');
    assert(!('radar_frames_gt' in (await call('radarTest.requests.at(-1).body'))));
    assert.match(await call('radarTest.assistantAnalysisSummary(radarTest.analysisDraft())'),/9/);
    console.log('PASS real Chrome DOM: radar-only, empty omitted, zero, integer validation, detector/window/startup isolation, actual POST and NL form reset');
  }finally{await browser.close();}
}
main().catch(error=>{console.error(error);process.exitCode=1;});
