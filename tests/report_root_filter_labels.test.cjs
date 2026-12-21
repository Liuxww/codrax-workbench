const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require('node:path').join(__dirname,'../static/report.js'),'utf8');
function select(){return {value:'',innerHTML:'',title:''};}
const long='VeryLongFunctionName'.repeat(30),other=long+'Other';
const context={...Object.fromEntries(['fra','frc','fro','frr','frm','frb','frs','frsort'].map(key=>[key,select()])),
  items:[long,'IO wait',other].map((root,index)=>({frame_key:String(index),app_name:'app',
    target:{analysis_results:[{root_cause:root}]},baseline_match:{not_applicable:true}})),
  frMechanism:null,frCodrax:null,focusedReportFrame:null,REPORT_DATA:{},framePage:1,FRAME_PAGE_SIZE:20,frlist:{innerHTML:''},frcount:{},frEvidence:{checked:false},
  frDurationMin:null,frDurationMax:null,frDurationMetric:null,frDurationError:null,
  document:{getElementById:()=>null},compareReportFrames:()=>0,frameCard:item=>item.frame_key,
  frRadar:null};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('function frameAttributionRows('),source.indexOf('function frameInformation(')),context);
vm.runInContext(source.slice(source.indexOf('  const displayNumber'),source.indexOf('  function focusReportFrame')),context);
for(const name of ['getFrameFirstConclusion','getFrameSearchText','causeClusterKey','cascadeFrame','renderFrames']){
  vm.runInContext(source.match(new RegExp('  function '+name+'\\([^]*?\\n  \\}'))[0],context);
}
context.cascadeFrame();
const labels=[...context.frr.innerHTML.matchAll(/<option[^>]*>([^<]*)<\/option>/g)].map(match=>match[1]);
assert(labels.includes('IO wait'));
assert(labels.every(label=>Array.from(label).length<=41),'long root labels must not widen the native popup');
assert(context.frr.innerHTML.includes(`value="${long}"`),'full identity must survive display shortening');
assert(context.frr.innerHTML.includes(`title="${other}"`),'full text remains available on hover');
for(const root of ['IO wait',long,other]){
  context.frr.value=root;context.cascadeFrame();context.renderFrames();
  assert.equal(context.frcount.textContent,1,'selection uses full root identity');
  assert.equal(context.frr.title,root);
}
context.frr.value='';context.cascadeFrame();context.renderFrames();
assert.equal(context.frcount.textContent,3);
assert.equal(context.frr.title,'');
const operations=['首页-10、滑动2次','详情-2、等待10秒','首页-3、浏览，上下滑动5次','1、启动','未提供操作'];
context.items=[...operations,operations[1]].map(atom_scene_operation=>({atom_scene_operation,target:{analysis_results:[]}}));
context.cascadeFrame();
assert.deepEqual([...context.fro.innerHTML.matchAll(/<option value="([^"]+)"/g)].map(m=>m[1]),
  [operations[3],operations[1],operations[2],operations[0],operations[4]]);
context.fro.value=operations[1];
context.cascadeFrame();
context.renderFrames();
assert.equal(context.frcount.textContent,2);
console.log('Long root labels stay bounded while short roots and exact filtering remain available');
