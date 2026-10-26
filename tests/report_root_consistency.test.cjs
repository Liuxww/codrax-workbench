const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const cases=Array.from({length:8},(_,index)=>({id:`root-${index}`,title:index<2?'同名不同对象':`根因${index}`,
  mechanism:'function_load',status:'supported',application_distribution:[{app_name:'app',observation_count:1}],operation_distribution:[]}));
const data={root_cause_evidence:{cases,frame_roots:{frame:cases.map(row=>row.id),empty:[]}}};
const context={REPORT_DATA:data,esc:String,causeTitle:String,mergedConclusionDetails:()=>'',
  sourceCodeGuidance:()=>'',compactCauseEvidence:()=>''};
vm.createContext(context);
for(const name of ['analysisResultList','reportFrameRoots','targetFrameAnalysis','getFrameRootCauses','applicationRootSummaries','applicationRootSummary','coreIssueCard']){
  const start=source.indexOf(`  function ${name}(`),end=source.indexOf('\n  function ',start+1);
  vm.runInContext(source.slice(start,end<0?undefined:end),context);
}
const item={frame_key:'frame',target:{analysis_results:[{root_cause:'原始阻塞首因',evidence:'本帧证据'}]}};
const before=JSON.stringify(item);
assert.equal(context.reportFrameRoots('frame').length,8);
assert.equal(context.getFrameRootCauses(item).length,8);
const html=context.targetFrameAnalysis(item.target,'单帧分析',[],'frame');
assert(html.includes('单帧分析'));
assert(html.includes('原始阻塞首因')&&html.includes('本帧证据'));
assert(!html.includes('根因7')&&!html.includes('<details'));
assert(!source.includes('查看原始帧结论与调查证据'));
assert.equal(JSON.stringify(item),before);
assert(!context.applicationRootSummary('app').includes('根因7'));
assert(context.applicationRootSummary('app').includes('其他已保存问题可在根因详情中查看'));
assert.equal(context.targetFrameAnalysis(item.target,'单帧分析',[],'empty'),html);
assert.equal(context.reportFrameRoots('unbound'),null);
const locationHtml=context.coreIssueCard({root_cause:'原问题',affected_frames:1,
  main_atom_operations:[{app_name:'app',test_scene_name:'未提供用例',atom_scene_operation:'scroll',affected_frames:1}]},0);
for(const text of ['主要集中','app','未提供用例','scroll'])assert(locationHtml.includes(text));
const legacy=Array.from({length:9},(_,index)=>({root_cause:`legacy-${index}`}));
assert(context.analysisResultList(legacy,'旧结果',[],false).includes('legacy-8'));
// Two objects share a label, but drilling by category must retain its count.
data.root_cause_evidence.frame_roots={one:['root-0'],two:['root-1']};
Object.assign(context,{items:[{frame_key:'one'},{frame_key:'two'}],framePage:1,FRAME_PAGE_SIZE:20,
  frlist:{},frcount:{},fra:{value:''},frc:{value:''},fro:{value:''},frr:{value:'同名不同对象',rootCategoryId:'root-0'},
  frm:{value:''},frb:{value:''},frs:{value:''},frsort:{value:''},frEvidence:{checked:false},
  getFrameSearchText:()=>'',compareReportFrames:()=>0,frameCard:item=>item.frame_key,
  causeClusterKey:String,bindTraceOpenButtons:()=>{},document:{getElementById:()=>null}});
const renderStart=source.indexOf('  function renderFrames(');
vm.runInContext(source.slice(renderStart,source.indexOf('\n  [fra,frc,fro,frr]',renderStart)),context);
context.renderFrames();assert.equal(context.frcount.textContent,1);assert.equal(context.frlist.innerHTML,'one');
delete context.frr.rootCategoryId;context.renderFrames();assert.equal(context.frcount.textContent,2);
console.log('Shared root identities, complete lists and preserved frame evidence passed');
