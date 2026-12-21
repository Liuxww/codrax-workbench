const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(process.env.CODRAX_REPORT_JS||'static/report.js','utf8');
const key='observation-9daab1d61653109d';
const context={items:[
  {frame_key:key,app_name:'tieba',target:{function_name:'doFrame 42'}},
  {frame_key:'observation-other',app_name:'other',target:{function_name:'doFrame 42'}}
],framePage:9,FRAME_PAGE_SIZE:20,frameUiReady:true,operationSummaryReturn:null,
frMechanism:null,focusedReportFrame:null,
frDurationMetric:null,frDurationMin:null,frDurationMax:null,frDurationError:null,
switchFrameSide:side=>{
  assert.equal(side,'target');
  for(const field of ['fra','frc','fro','frr','frm','frb','frs'])context[field].value='';
  delete context.frr.overviewFirstConclusionRoot;
},
frlist:{innerHTML:''},frcount:{textContent:''},frEvidence:{checked:true},frCodrax:{checked:true},
frameCard:item=>item.frame_key,compareReportFrames:()=>0,frRadar:null,
cascadeFrame:()=>{},getFrameRootCauses:()=>[],history:{replaceState:(_a,_b,hash)=>context.hash=hash},
document:{getElementById:()=>null},pages:[],tabs:[]};
for(const name of ['fra','frc','fro','frr','frm','frb','frs','frsort'])context[name]={value:'stale-filter'};
context.frr.overviewFirstConclusionRoot='stale-filter';
context.pages=[{id:'page-frame',classList:{toggle:(_name,active)=>context.frameActive=active}}];
context.tabs=[{dataset:{pageTarget:'frame'},classList:{toggle:()=>{}}}];
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('function frameAttributionRows('),source.indexOf('function frameInformation(')),context);
vm.runInContext(source.slice(source.indexOf('  const setOptions ='),source.indexOf('  // Page navigation')),context);
for(const name of ['showPage','causeClusterKey','getFrameFirstConclusion','getFrameSearchText','renderFrames']){
  const fn=source.match(new RegExp('  function '+name+'\\([^]*?\\n  \\}'));
  assert(fn,name);vm.runInContext(fn[0],context);
}
const button={dataset:{frameKey:key},addEventListener:(_event,callback)=>button.click=callback};
context.list={querySelectorAll:()=>[button]};
const start=source.indexOf('    list.querySelectorAll(".frame-chip")');
const end=source.indexOf('\n  }',start);
vm.runInContext(source.slice(start,end),context);
button.click();
assert.equal(context.frameActive,true);
assert.equal(context.hash,'#frame');
assert.equal(context.framePage,1);
assert.equal(context.frs.value,key);
assert.equal(context.frcount.textContent,1);
assert.equal(context.frlist.innerHTML,key);
assert.equal(context.frEvidence.checked,false);
assert.equal(context.frCodrax.checked,false);
for(const name of ['fra','frc','fro','frr','frm','frb'])assert.equal(context[name].value,'');
assert.equal(context.frr.overviewFirstConclusionRoot,undefined);
console.log('Issue frame click opens the frame page, resets stale filters and selects the exact frame');
