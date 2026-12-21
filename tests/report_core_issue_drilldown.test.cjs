const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');

function select(){
  return {
    value:'',options:[],listeners:{},
    set innerHTML(html){
      this.options=[...html.matchAll(/<option value="([^"]*)"/g)].map(match=>({value:match[1]}));
      this.value='';
    },
    addEventListener(type,listener){this.listeners[type]=listener;},
    dispatchEvent(event){this.listeners[event.type]?.(event);},
  };
}

function exercise(items,label,expected){
  const original=JSON.stringify(items),button={dataset:{rootCause:label},addEventListener(type,callback){this[type]=callback;}};
  const names=['fra','frc','fro','frr','frm','frb','frs','frsort'];
  const context=Object.fromEntries(names.map(name=>[name,select()]));
  Object.assign(context,{
    items,framePage:1,FRAME_PAGE_SIZE:20,frlist:{innerHTML:''},frcount:{textContent:''},
    frMechanism:null,frCodrax:null,focusedReportFrame:null,
    frDurationMin:null,frDurationMax:null,frDurationMetric:null,frDurationError:null,
    switchFrameSide:side=>{
      assert.equal(side,'target');
      for(const field of ['fra','frc','fro','frr','frm','frb','frs'])context[field].value='';
      context.cascadeFrame();
    },
    frEvidence:{checked:false},REPORT_DATA:{overview:{core_issues:[{root_cause:label}]}},
    esc:String,uniq:values=>[...new Set(values.filter(value=>value!=null&&String(value).trim()))],
    compareReportFrames:()=>0,frameCard:item=>item.frame_key,frRadar:null,
    Event:class{constructor(type){this.type=type;}},
  });
  const elements={frFilterRootCause:context.frr,frSearch:context.frs};
  context.document={
    getElementById:id=>elements[id]||null,
    querySelector:selector=>selector==='[data-page-target="frame"]'?{click:()=>context.renderFrames()}:null,
    querySelectorAll:selector=>selector==='.core-drill-btn'?[button]:[],
  };
  vm.createContext(context);
  vm.runInContext(source.slice(source.indexOf('function frameAttributionRows('),source.indexOf('function frameInformation(')),context);
  vm.runInContext(source.slice(source.indexOf('  const setOptions ='),source.indexOf('  // Page navigation')),context);
  for(const name of ['getFrameFirstConclusion','getFrameRootCauses','causeClusterKey','getFrameSearchText','cascadeFrame','renderFrames','bindCoreIssueActions']){
    const body=source.match(new RegExp('  function '+name+'\\([^]*?\\n  \\}'));
    assert(body,`${name} must remain available to the report`);
    vm.runInContext(body[0],context);
  }
  for(const name of ['fra','frc','fro','frr'])context[name].addEventListener('change',()=>{context.cascadeFrame();context.renderFrames();});
  context.frs.addEventListener('input',()=>context.renderFrames());

  context.cascadeFrame();
  assert(context.frr.options.some(option=>option.value===label),'the canonical supplementary mechanism must be selectable');
  assert(context.frr.options.some(option=>option.value===items[0].target.root_cause),'retain the original primary title');
  context.renderFrames();
  assert.equal(Number(context.frcount.textContent),items.length,'all saved frames remain visible without a filter');
  context.frr.value=label;
  context.renderFrames();
  assert.equal(Number(context.frcount.textContent),expected,'cause filtering must include the specifically named primary');
  context.frr.value='';context.frs.value=label;
  context.renderFrames();
  assert(Number(context.frcount.textContent)>=expected,'text search may also find secondary evidence');

  // Prior searches, hierarchy selections, baseline filters and evidence-only
  // display must not silently narrow a whole-report issue drill-down.
  for(const name of ['fra','frc','fro','frr','frm','frb','frs'])context[name].value='stale-filter';
  context.frEvidence.checked=true;
  context.bindCoreIssueActions();button.click();
  assert.equal(context.frr.value,label);
  assert.equal(Number(context.frcount.textContent),expected,'overview membership and the frame-page count must agree');
  for(const name of ['fra','frc','fro','frm','frb','frs'])assert.equal(context[name].value,'');
  assert.equal(context.frEvidence.checked,false);
  assert.equal(JSON.stringify(items),original,'filtering cannot change saved analysis or impact statistics');
}

const label='脏节点刷新及布局';
const specific='RootNode 等 2 个节点 脏节点刷新触发长时间布局';
const frame=(id,root,causes,problems)=>({frame_key:id,app_name:'app',test_scene_name:'case',atom_scene_operation:'op',
  target:{root_cause:root,analysis_results:causes.map(root_cause=>({root_cause})),problem_causes:problems.map(label=>({label}))}});
exercise([
  frame('specific',specific,[specific,'应用布局任务CPU执行'],[label]),
  frame('supplement-one','Callback高负载',[label,'Callback高负载'],[label]),
  frame('supplement-two','Rerender高负载',[label,'Rerender高负载'],[label]),
  frame('other','OtherWork高负载',['OtherWork高负载'],['OtherWork高负载']),
],label,2);
// Both a regression and an improvement retain the target's independent cause.
const single='供给不足·提频慢';
const pair=delta=>({
  ...frame(String(delta),single,[],[]),baseline_match:{matched:true},
  target:{root_cause:single,frame_attribution:{revision:5,duration_us:9000,
    totals_us:{supply:9000},breakdown_us:{supply:{frequency_ramp:9000}}},
    frame_attribution_difference:{status:'measured',totals_us:{supply:delta},
      breakdown_us:{supply:{frequency_ramp:delta}}}}
});
exercise([pair(2000),pair(-1000)],single,2);
if(process.argv.includes('--stdin')){
  const report=JSON.parse(fs.readFileSync(0,'utf8'));
  exercise(report.frames,report.issue.root_cause,report.issue.affected_frames);
  console.log(`Saved report: ${report.frames.length} frames retained; ${report.issue.affected_frames} issue frames shown`);
}
console.log('Overview drill-down, canonical cause search, filter reset and immutable frame data: passed');
