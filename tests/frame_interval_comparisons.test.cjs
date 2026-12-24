const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const script=fs.readFileSync(require('node:path').join(__dirname,'../static/report.js'),'utf8');
const start=script.indexOf('  const frameComparisonIndex=');
const end=script.indexOf('  initFrameComparison();',start)+'  initFrameComparison();'.length;
const generation=script.slice(script.indexOf('  const hostGeneration ='),script.indexOf('  const uniq ='))+
  'const REPORT_DATA={frame:{},report_layout:{has_baseline:true}};'+
  script.slice(script.indexOf('  function findReportFrame('),script.indexOf('  tabs.forEach',script.indexOf('  function findReportFrame(')));
class Node{
  constructor(){this.children=[];this.listeners={};this.attributes={};this.open=false;}
  replaceChildren(){this.children=[];}
  appendChild(value){this.children.push(value);}
  setAttribute(key,value){this.attributes[key]=value;}
  addEventListener(key,value){this.listeners[key]=value;}
  showModal(){this.open=true;}
  close(){this.open=false;this.listeners.close?.();}
}
const nodes=Object.fromEntries(['frameComparisonDialog','frameComparisonBody','frameComparisonClose','frameComparisonTitle'].map(id=>[id,new Node()]));
const document={getElementById:id=>nodes[id],createElement:()=>new Node(),listeners:{},addEventListener(key,value){this.listeners[key]=value;}};
const frame=(id,vsync,source,stamp)=>({observation_id:id,report_frame_keys:[id],vsync_id:vsync,source_id:source,
  trace_name:source==='s'?'target-original.ftrace':'baseline-original.ftrace',thread_id:10,start_ns:stamp,end_ns:stamp+20_000_000});
const windows=[{side:'target',source_id:'s',start_ns:1e9,end_ns:2e9,export_start_ns:.8e9,export_end_ns:2.2e9},
  {side:'baseline',source_id:'b',start_ns:3e9,end_ns:4e9,export_start_ns:2.8e9,export_end_ns:4.2e9}];
const records=[0,1].map(i=>({method:'standard_request',request_mode:'trace_difference',status:'succeeded',
  investigation_id:'interval',investigation_target_ids:['f0','f1'],context_basis:'paired_key_events',windows,
  target_frame:frame('f'+i,800+i,'s',1.1e9+i*.2e9),baseline_frames:[frame('b'+i,700+i,'b',3.1e9+i*.2e9)],
  answer_html:'<p>One shared Trace-vs-Trace answer</p>',matching_review:{decision:'reference_only',reason:'reference only'}}));
const scope={app_name:'app',test_scene_name:'case',atom_scene_operation:'scroll'};
const context=vm.createContext({document,ov:{operation_comparison:{rows:[{...scope,agent_analysis:{frame_comparisons:records}}]}},
  esc:value=>String(value).replaceAll('&','&amp;').replaceAll('"','&quot;')});
vm.runInContext(generation+script.slice(start,end),context);
const text=node=>[node.textContent||'',...node.children.map(text)].join('\n');
for(const [id,vsync] of [['f0',800],['f1',801],['b1',701]]){
  context.frame={...scope,frame_key:id};
  assert.match(vm.runInContext('frameComparisonButton(frame)',context),/>Codrax 区间分析<\/button>/);
  assert.equal(vm.runInContext('frameHasCodraxAnalysis(frame)',context),true);
  document.listeners.click({target:{closest:()=>({dataset:{frameComparison:JSON.stringify([id,'app','case','scroll'])}})}});
  assert(nodes.frameComparisonDialog.open);
  assert.equal(nodes.frameComparisonTitle.textContent,'Codrax 区间分析');
  const body=nodes.frameComparisonBody;
  assert.equal(body.children.length,1);
  const section=body.children[0];
  assert.match(section.children[0].textContent,new RegExp('当前帧 VSync '+vsync));
  assert.match(text(section),/区间调查 · 目标关联 VSync/);
  assert.doesNotMatch(text(section),/结论由该区间内的关联帧共用/);
  assert.match(text(section),/目标关联 VSync：800、801/);
  assert.match(text(section),/基线关联 VSync：700、701/);
  assert.match(text(section),/target-original\.ftrace/);
  assert.match(text(section),/baseline-original\.ftrace/);
  assert.match(text(section),/\[0\.800000000, 2\.200000000\)/);
  assert.match(text(section),/前后各最多 200ms/);
  assert.equal(section.children.filter(child=>child.attributes.sandbox==='').length,1);
  assert.doesNotMatch(text(section),/单帧调查|匹配复核/);
  nodes.frameComparisonClose.listeners.click();
}
context.items=['f0','f1'].map(frame_key=>({...scope,frame_key}));
assert.equal(vm.runInContext('items.filter(frameHasCodraxAnalysis).length',context),2,'one interval answer covers two frame records');
context.frame={...scope,frame_key:'unrelated'};
assert.equal(vm.runInContext('frameHasCodraxAnalysis(frame)',context),false);
for(const record of records)record.context_basis='original_traces';
document.listeners.click({target:{closest:()=>({dataset:{frameComparison:JSON.stringify(['f0','app','case','scroll'])}})}});
assert.match(text(nodes.frameComparisonBody),/整份 Trace 对照，未确认逐帧对应/);
assert.match(text(nodes.frameComparisonBody),/原始 Trace 整体范围/);
assert.doesNotMatch(text(nodes.frameComparisonBody),/对齐事件区间 \[/);
console.log('Trace interval dialog: shared report, exact per-frame focus, bounds, sources and frame-count filter passed');
records[0].baseline_frames=[];
records[0].codrax_frame_selection={status:'reference_only',baseline:frame('selected',720,'b',3.5e9)};
document.listeners.click({target:{closest:()=>({dataset:{frameComparison:JSON.stringify(['f0','app','case','scroll'])}})}});
assert.match(text(nodes.frameComparisonBody),/基线关联 VSync：720、701/);

const ordinaryScope={app_name:'app',test_scene_name:'',atom_scene_operation:''};
const ordinaryRecords=records.map(record=>({...record,report_scope:ordinaryScope}));
const ordinary=vm.createContext({document,ov:{trace_frame_analysis:{groups:[{...scope,agent_analysis:{frame_comparisons:ordinaryRecords}}]}},
  esc:value=>String(value).replaceAll('&','&amp;').replaceAll('"','&quot;')});
vm.runInContext(generation+script.slice(start,end),ordinary);
ordinary.frame={...ordinaryScope,frame_key:'f1'};
assert.equal(vm.runInContext('frameHasCodraxAnalysis(frame)',ordinary),true);
const ordinaryButton=vm.runInContext('frameComparisonButton(frame)',ordinary);
assert.match(ordinaryButton,/>Codrax 区间分析<\/button>/);
const frameComparison=ordinaryButton.match(/data-frame-comparison="([^"]+)"/)[1].replaceAll('&quot;','"');
document.listeners.click({target:{closest:()=>({dataset:{frameComparison}})}});
assert(nodes.frameComparisonDialog.open);
assert.match(text(nodes.frameComparisonBody),/当前帧 VSync 801/);
assert.equal(nodes.frameComparisonBody.children[0].children.filter(child=>child.attributes.sandbox==='').length,1);
console.log('Ordinary Trace: existing Codrax drawer opens the exact frame without operation analysis rows');
