const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const context={REPORT_DATA:{root_cause_evidence:{cases:[{id:'other',title:'目录根因'}],frame_roots:{frame:['other']}}},
  workerEvidence:()=>'',esc:String,causeTitle:String,mergedConclusionDetails:()=>'',sourceCodeGuidance:()=>'',compactCauseEvidence:()=>''};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('function frameAttributionRows('),source.indexOf('function frameInformation(')),context);
for(const name of ['analysisResultList','targetFrameAnalysis','getFrameRootCauses']){
  const start=source.indexOf(`  function ${name}(`),end=source.indexOf('\n  }',start)+4;
  vm.runInContext(source.slice(start,end),context);
}
const rows=Array.from({length:9},(_,index)=>({root_cause:`帧内根因${index}`,evidence:'原证据'}));
const item={frame_key:'frame',target:{analysis_results:rows}};
const before=JSON.stringify(item);
assert.deepEqual(Array.from(context.getFrameRootCauses(item)),rows.slice(0,3).map(row=>row.root_cause));
const html=context.targetFrameAnalysis(item.target,'单帧分析',[]);
assert(html.includes('帧内根因0')&&html.includes('原证据'));
assert(!html.includes('帧内根因5')&&!html.includes('目录根因'));
assert.equal(JSON.stringify(item),before);
assert(!source.includes('function reportFrameRoots('));
assert(!source.includes('data-root-category-id='));
console.log('Rollback preserves frame-local evidence, original filtering and display limits');
