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

const evidence={};
vm.runInNewContext(fs.readFileSync('static/frame_trace_evidence.js','utf8'),evidence);
const api=evidence.PerfSageFrameTraceEvidence;
const panel=ready=>({dataset:ready?{thumbnailReady:'1'}:{},querySelectorAll:()=>[],
  replaceChildren(){this.cleared=true;}});
const panels=Array.from({length:5},()=>panel(true));
for(const item of panels.slice(0,4))api.collapse(item);
assert.equal(api.reopen(panels[0]),true);
api.collapse(panels[0]);
api.collapse(panels[4]);
assert.equal(panels[1].cleared,true);
assert.equal(api.reopen(panels[1]),false);
assert.equal(api.reopen(panels[0]),true);
api.release(panels[2]);
assert.equal(api.reopen(panels[2]),false);
const incomplete=panel(false);
api.collapse(incomplete);
assert.equal(incomplete.cleared,true);
assert.equal(api.reopen(incomplete),false);
api.beginFramePage();
assert.equal(api.reopen(panels[3]),false);
console.log('Collapsed Trace panels reuse only completed renders on the same page and evict the oldest');

require('node:test')('online Trace retry discards the failed pair and reloads the same card',async()=>{
  const bridge=fs.readFileSync('src/perfsage/workbench/online_view.py','utf8').split('BRIDGE = """')[1].split('""".encode()')[0];
  const reader=fs.readFileSync('static/frame_trace_evidence.js','utf8');
  const listeners=new Set();
  let requests=0,retry;
  const parent={postMessage(data){
    assert.equal(data.key,'codrax-trace-window-8');
    assert.equal(data.extra,'codrax-trace-window-9');
    const reply={...data,type:'perfsage.report-part-result'};
    if(++requests===1)Object.assign(reply,{error:'HTTP 503',retryable:true});
    else reply.body=JSON.stringify({[data.key]:{label:'4559'},[data.extra]:{label:'4201'}});
    for(const fn of listeners)fn({source:parent,data:reply});
  }};
  const ctx={parent,location:{search:'?load_id=test'},URLSearchParams,setTimeout,clearTimeout,queueMicrotask,
    document:{getElementById:()=>null,createElement:()=>({addEventListener:(_,fn)=>{retry=fn;}})},
    window:{addEventListener:(_,fn)=>listeners.add(fn),removeEventListener:(_,fn)=>listeners.delete(fn)},
    frSide:{value:'target'},baselineOptions:()=>[],codraxBaseline:()=>null,candidateIndex:()=>0,drawingTimeline:()=>''};
  vm.createContext(ctx);
  vm.runInContext(reader.slice(reader.indexOf('const lazyEvidence='),reader.indexOf('function cropStartup('))
    .replace("if(!node)throw new Error('报告证据数据缺失');",bridge),ctx);
  ctx.PerfSageFrameTraceEvidence={resolveEvidence:ctx.resolveEvidence,renderEvidence:v=>v.target.label+'/'+v.baseline.label};
  vm.runInContext(source.slice(source.indexOf('  async function renderFrameThumbnail('),
    source.indexOf("  frlist?.addEventListener('click',async event=>",source.indexOf('  async function renderFrameThumbnail('))),ctx);
  const trace={isConnected:true,insertAdjacentHTML(){},append(){},removeAttribute(){}};
  const panel={dataset:{},firstElementChild:trace};
  await ctx.renderFrameThumbnail(panel,{trace_evidence:{target:{_codrax_lazy_window:'codrax-trace-window-8'},
    baseline:{_codrax_lazy_window:'codrax-trace-window-9'}}});
  assert.match(trace.textContent,/HTTP 503/);
  assert.equal(panel.dataset.thumbnailReady,undefined);
  await retry();
  assert.equal(trace.innerHTML,'4559/4201');
  assert.equal(panel.dataset.thumbnailReady,'1');
  assert.equal(requests,2);
  assert.equal(listeners.size,0);
});
