const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const body=source.match(/function renderFrames\(reset=true\)\{([\s\S]*?)\n  \}/)[1];
const pager={innerHTML:'',querySelector:()=>null};
const control=()=>({value:''});let painted=[];
const context={items:Array.from({length:51},(_,index)=>({index})),framePage:1,FRAME_PAGE_SIZE:20,
  fra:control(),frc:control(),fro:control(),frr:control(),frm:control(),frb:control(),frs:control(),frMechanism:control(),
  frDurationMin:null,frDurationMax:null,frDurationMetric:null,frDurationError:null,frCodrax:null,focusedReportFrame:null,
  frsort:control(),frEvidence:{checked:false},frlist:{innerHTML:''},frcount:{textContent:''},
  compareReportFrames:(a,b)=>a.index-b.index,frameCard:(item,index)=>{painted.push(index);return String(index);},
  getFrameSearchText:i=>String(i.index),getFrameRootCauses:()=>[],causeClusterKey:x=>x,
  frRadar:null,document:{getElementById:()=>pager},
  PerfSageFrameTraceEvidence:{beginFramePage:()=>{painted=[];}}};
const selection=source.slice(source.indexOf('  function selectedFrameValues('),source.indexOf('  function setFrameSelection('));
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('function frameAttributionRows('),source.indexOf('function frameInformation(')),context);
vm.runInContext(selection+'function renderFrames(reset=true){'+body+'}',context);
context.renderFrames();assert.equal(context.frcount.textContent,51);
assert.deepEqual(painted,Array.from({length:20},(_,i)=>i));assert(pager.innerHTML.includes('1 / 3'));
context.frlist.firstElementChild={dataset:{frameIndex:'0'}};
context.frlist.innerHTML='expanded trace';
context.renderFrames();assert.equal(context.frlist.innerHTML,'expanded trace');
context.frlist.firstElementChild=null;
context.framePage=3;context.renderFrames(false);assert.deepEqual(painted,Array.from({length:11},(_,i)=>40+i));
context.renderFrames();assert.equal(context.framePage,1);
context.frs.value='50';context.renderFrames();assert.deepEqual(painted,[0]);assert.equal(context.frcount.textContent,1);
assert(pager.innerHTML==='');
console.log('Frame pagination preserves full counts, order, filtering and bounded rendering');
