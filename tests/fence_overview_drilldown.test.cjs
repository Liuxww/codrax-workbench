const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require('node:path').join(__dirname,'../static/report.js'),'utf8');
function select(){return {value:'',options:[],listeners:{},
  set innerHTML(html){this.options=[...html.matchAll(/<option value="([^"]*)"/g)].map(match=>({value:match[1]}));this.value='';},
  addEventListener(type,callback){this.listeners[type]=callback;},dispatchEvent(event){this.listeners[event.type]?.(event);}};}
function exercise(kind,basis,expected){
  const label='main work',row=(key,roots)=>({frame_key:key,app_name:'app',test_scene_name:'case',atom_scene_operation:'op',
    target:{root_cause:roots[0],analysis_results:roots.map(root_cause=>({root_cause})),problem_causes:[{label}]}});
  const items=[row('first',['main work','other']),row('secondary',['other','main work']),
    row('legacy-only',['third']),{frame_key:'external-summary',app_name:'app',target:{
      root_cause:'old stale root',displayed_primary_problem:{label:'main work'}}}];
  items[0].frame_count=3;
  items.push({...row('difference',['different target']),baseline_match:{matched:true},
    conclusion_mode:'difference',difference_results:[{root_cause:label}],frame_count:2});
  const before=JSON.stringify(items),button={dataset:{rootCause:label},addEventListener(type,callback){this[type]=callback;}};
  const context=Object.fromEntries(['fra','frc','fro','frr','frm','frb','frs','frsort'].map(name=>[name,select()]));
  Object.assign(context,{items,framePage:1,FRAME_PAGE_SIZE:20,frlist:{innerHTML:''},frcount:{textContent:''},
    frEvidence:{checked:false},REPORT_DATA:{report_layout:{report_kind:kind},overview:{problem_aggregation_basis:basis}},
    frMechanism:null,frCodrax:null,focusedReportFrame:null,
    frDurationMin:null,frDurationMax:null,frDurationMetric:null,frDurationError:null,
    switchFrameSide:side=>{
      assert.equal(side,'target');
      for(const field of ['fra','frc','fro','frr','frm','frb','frs'])context[field].value='';
      context.cascadeFrame();
    },esc:String,uniq:values=>[...new Set(values.filter(Boolean))],compareReportFrames:()=>0,
    frameCard:item=>item.frame_key+';',frRadar:null,Event:class{constructor(type){this.type=type;}}});
  const elements={frFilterRootCause:context.frr,frSearch:context.frs};
  context.document={getElementById:id=>elements[id]||null,
    querySelector:selector=>selector==='[data-page-target="frame"]'?{click:()=>context.renderFrames()}:null,
    querySelectorAll:selector=>selector==='.core-drill-btn'?[button]:[]};
  vm.createContext(context);
  vm.runInContext(source.slice(source.indexOf('function frameAttributionRows('),source.indexOf('function frameInformation(')),context);
  vm.runInContext(source.slice(source.indexOf('  const setOptions ='),source.indexOf('  // Page navigation')),context);
  for(const name of ['getFrameFirstConclusion','getFrameRootCauses','causeClusterKey','getFrameSearchText','cascadeFrame','renderFrames','bindCoreIssueActions']){
    vm.runInContext(source.match(new RegExp('  function '+name+'\\([^]*?\\n  \\}'))[0],context);
  }
  // Use the real root-filter listener so changing it exits overview-only mode.
  vm.runInContext(source.match(/  \[fra,frc,fro,frr\][^\n]*/)[0],context);
  context.cascadeFrame();context.bindCoreIssueActions();button.click();
  assert.equal(context.frr.value,label);
  assert.equal(Number(context.frcount.textContent),expected);
  assert(context.frlist.innerHTML.includes('first;'));
  {
    assert(!context.frlist.innerHTML.includes('secondary;'));
    assert(!context.frlist.innerHTML.includes('legacy-only;'));
    assert(context.frlist.innerHTML.includes('external-summary;'));
    // Manual selection and overview navigation use the same exclusive head.
    assert(Array.from(context.getFrameRootCauses(items[1])).includes(label));
    context.frr.dispatchEvent(new context.Event('change'));
    assert(!context.frlist.innerHTML.includes('difference;'));
    assert.equal(Number(context.frcount.textContent),expected);
  }
  assert.equal(JSON.stringify(items),before);
}
exercise('fence_window','displayed_first_conclusion',4);
exercise('frame','displayed_first_conclusion',4);
exercise('fence_window','frame_primary_conclusion',4);
console.log('All overview and manual root filters use the visible first conclusion');
