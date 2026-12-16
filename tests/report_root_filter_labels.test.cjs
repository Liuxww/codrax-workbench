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
  bindTraceOpenButtons:()=>{}};
vm.createContext(context);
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
console.log('Long root labels stay bounded while short roots and exact filtering remain available');
