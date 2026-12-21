// Run the actual report dropdown, filtering and overview navigation against
// a rendered payload supplied by the Python publication regression.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require('node:path').join(__dirname,'../static/report.js'),'utf8');
const report=JSON.parse(fs.readFileSync(0,'utf8'));
function select(){return {value:'',options:[],listeners:{},
  set innerHTML(html){this.options=[...html.matchAll(/<option value="([^"]*)"/g)].map(m=>({value:m[1]}));this.value='';},
  addEventListener(type,callback){this.listeners[type]=callback;},dispatchEvent(event){this.listeners[event.type]?.(event);}};}
const context=Object.fromEntries(['fra','frc','fro','frr','frm','frb','frs','frsort'].map(name=>[name,select()]));
let buttons=[];
Object.assign(context,{items:report.frame.items,REPORT_DATA:report,framePage:1,FRAME_PAGE_SIZE:20,
  frMechanism:null,frCodrax:null,focusedReportFrame:null,
  frDurationMin:null,frDurationMax:null,frDurationMetric:null,frDurationError:null,
    switchFrameSide:side=>{
      assert.equal(side,'target');
      for(const field of ['fra','frc','fro','frr','frm','frb','frs'])context[field].value='';
      context.cascadeFrame();
    },
  frlist:{innerHTML:''},frcount:{textContent:''},frEvidence:{checked:false},esc:String,
  uniq:values=>[...new Set(values.filter(Boolean))],compareReportFrames:()=>0,
  frameCard:item=>item.frame_key,frRadar:null,Event:class{constructor(type){this.type=type;}},
  document:{getElementById:id=>({frFilterRootCause:context.frr,frSearch:context.frs}[id]||null),
    querySelector:()=>({click:()=>context.renderFrames()}),querySelectorAll:selector=>selector==='.core-drill-btn'?buttons:[]}});
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('function frameAttributionRows('),source.indexOf('function frameInformation(')),context);
vm.runInContext(source.slice(source.indexOf('  const setOptions ='),source.indexOf('  // Page navigation')),context);
for(const name of ['getFrameFirstConclusion','getFrameRootCauses','causeClusterKey','frameIdentityLabel','getFrameSearchText','cascadeFrame','renderFrames','bindCoreIssueActions']){
  vm.runInContext(source.match(new RegExp('  function '+name+'\\([^]*?\\n  \\}'))[0],context);
}
vm.runInContext(source.match(/  \[fra,frc,fro,frr\][^\n]*/)[0],context);
for(const root of report.overview.root_cause_distribution){
  for(const [field,items] of [['affected_frames',report.frame.items],['baseline_count',report.frame.baseline_items]]){
    const matches=(items||[]).filter(({target})=>context.causeClusterKey(
      context.getFrameFirstConclusion({target}))===context.causeClusterKey(root.root_cause));
    assert.equal(matches.reduce((n,row)=>n+(row.frame_count??1),0),root[field],root.root_cause);
  }
}
for(const section of ['core_issues','issue_list']){
  for(const issue of report.overview[section]){
    context.cascadeFrame();
    assert(context.frr.options.some(o=>o.value===issue.root_cause));
    context.frr.value=issue.root_cause;
    context.frr.dispatchEvent(new context.Event('change'));
    assert.equal(Number(context.frcount.textContent),issue.affected_frames,`${section}: manual ${issue.root_cause}`);
    const button={dataset:{rootCause:issue.root_cause},addEventListener(type,callback){this[type]=callback;}};
    buttons=[button];context.bindCoreIssueActions();button.click();
    assert.equal(Number(context.frcount.textContent),issue.affected_frames,`${section}: drill-down ${issue.root_cause}`);
  }
}
console.log('Single-frame chart counts, issue filters and drill-down passed');
