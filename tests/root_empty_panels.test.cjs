const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync('static/report.js','utf8');
const panel={hidden:true},list={innerHTML:'',closest:()=>panel},count={textContent:''},summary={textContent:''};
const context={SHOW_OPTIMIZATION_SOLUTIONS:false,REPORT_DATA:{overview:{}},document:{getElementById:id=>({rootCauseSolutionList:list,
  rootCauseSolutionCount:count,rootCauseSolutionSummary:summary}[id]||null)},
  solutionCardMarkup:row=>`<article>${row.title}</article>`};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('  function hasSolutionContent('),source.indexOf('  function operationMiningData(')),context);
for(const rows of [undefined,null,false,[],[null,{}, {title:'empty'}, {code_changes:[{}]}, {research_inspirations:[{}]}]]){
  context.REPORT_DATA.overview.optimization_solutions=rows;
  context.renderSolutions();
  assert.equal(panel.hidden,true);assert.equal(list.innerHTML,'');assert.equal(count.textContent,'');
}
const valid={title:'保持已保存建议',recommendation_mode:'verify',actions:[{change:'核对实际调用方'}]};
const input=[{},valid];const before=JSON.stringify(input);
context.REPORT_DATA.overview.optimization_solutions=input;
context.renderSolutions();
assert.equal(panel.hidden,true);assert.equal(list.innerHTML,'');
assert.equal(JSON.stringify(input),before);
// The dormant renderer still supports saved cards when explicitly enabled.
context.SHOW_OPTIMIZATION_SOLUTIONS=true;
context.renderSolutions();
assert.equal(panel.hidden,false);assert.equal(count.textContent,'1');assert(list.innerHTML.includes(valid.title));
assert.equal(JSON.stringify(input),before);
// Unknown measurements in a real solution card remain unknown, not zero.
Object.assign(context,{esc:String,stepCitations:()=>()=>'',matchScoreMarkup:()=>'',codeChangesMarkup:()=>'',
  recommendationPrefix:()=>'',researchInspirationMarkup:()=>'',gainRangeText:()=> '暂无法估算'});
vm.runInContext(source.slice(source.indexOf('  function solutionCardMarkup('),source.indexOf('  function recommendationPrefix(')),context);
const card=context.solutionCardMarkup(valid,0);
assert(card.includes('未记录')&&!card.includes('0～0 帧'));
assert(!card.includes('影响范围<strong>0'));
console.log('empty root panels: absent rows hidden, meaningful suggestions retained, unknown counts unchanged');
