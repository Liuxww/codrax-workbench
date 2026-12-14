const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const script=fs.readFileSync(require('node:path').join(__dirname,'../static/report.js'),'utf8');
const start=script.indexOf('  const frameComparisonIndex=');
const end=script.indexOf('  initFrameComparison();',start)+'  initFrameComparison();'.length;
class Node{
  constructor(){this.children=[];this.listeners={};this.attributes={};this.style={};this.open=false;}
  replaceChildren(){this.children=[];}
  appendChild(node){this.children.push(node);}
  setAttribute(k,v){this.attributes[k]=v;}
  addEventListener(k,v){this.listeners[k]=v;}
  showModal(){this.open=true;}
  close(){this.open=false;this.listeners.close?.();}
}
const dialog=new Node(),body=new Node(),close=new Node();
const nodes={frameComparisonDialog:dialog,frameComparisonBody:body,frameComparisonClose:close};
const doc={getElementById:id=>nodes[id],createElement:()=>new Node(),listeners:{},addEventListener(k,v){this.listeners[k]=v;}};
const row={app_name:'app',test_scene_name:'case',atom_scene_operation:'open',agent_analysis:{frame_comparisons:[{
  status:'partial',answer_markdown:'原文 <script>unsafe()</script>\r\n',target_frame:{observation_id:'t'},baseline_frames:[{observation_id:'b'}]
}]}};
const context=vm.createContext({document:doc,ov:{operation_comparison:{rows:[row]}},esc:s=>String(s).replaceAll('&','&amp;').replaceAll('"','&quot;')});
const generationHelper=script.slice(script.indexOf('  const hostGeneration ='),script.indexOf('  const uniq ='));
const frameLookup=script.slice(script.indexOf('  function findReportFrame('),script.indexOf('  tabs.forEach(t => t.addEventListener('));
context.REPORT_DATA={};
vm.runInContext(generationHelper+frameLookup+script.slice(start,end),context);
const frame={frame_key:'t',app_name:'app',test_scene_name:'case',atom_scene_operation:'open'};
context.frame=frame;
assert.match(vm.runInContext('frameComparisonButton(frame)',context),/>分析详情<\/button>/);
context.frame={...frame,frame_key:'other'};
assert.equal(vm.runInContext('frameComparisonButton(frame)',context),'');
context.frame={...frame,atom_scene_operation:'close'};
assert.equal(vm.runInContext('frameComparisonButton(frame)',context),'');
context.frame={...frame,frame_key:'b'};
assert.match(vm.runInContext('frameComparisonButton(frame)',context),/>分析详情<\/button>/);
doc.listeners.click({target:{closest:()=>({dataset:{frameComparison:JSON.stringify(['t','app','case','open'])}})}});
assert(dialog.open);
assert.match(body.children[0].children[2].children[0].textContent,/报告未保存目标帧卡/);
assert.equal(body.children[0].children[3].textContent,row.agent_analysis.frame_comparisons[0].answer_markdown);
assert.equal(body.children[0].children[1].textContent,'部分完成');
close.listeners.click();assert(!dialog.open);assert.equal(body.children.length,0);
row.agent_analysis.frame_comparisons[0].answer_html='<p>原文</p><script>unsafe()</script>';
doc.listeners.click({target:{closest:()=>({dataset:{frameComparison:JSON.stringify(['t','app','case','open'])}})}});
const iframe=body.children[0].children[3];
assert.equal(iframe.attributes.sandbox,'');
assert.match(iframe.srcdoc,/default-src 'none'/);
assert(iframe.srcdoc.endsWith(row.agent_analysis.frame_comparisons[0].answer_html));
const original='<!doctype html><html lang="zh-CN"><head><title>完整报告</title></head><body><h1>问题</h1><h1>回答</h1><h2>引用</h2></body></html>';
const operationDrawer=script.slice(script.indexOf('    function operationWithInvestigation('),script.indexOf('    function withOperationEvidence('));
context.hasBaseline=false;
context.original=original;
context.originalReports=[];
context.row=row;
const embedded=vm.runInContext(operationDrawer+`
  operationWithInvestigation('<body></body>',{},[{status:'succeeded',target_frame:{observation_id:'t',vsync_id:1318977},
    answer_html:original}],true,originalReports,row)
`,context);
assert.match(embedded,/data-codrax-report-index="0"/);
assert.equal(context.originalReports.length,1);
const delivered=vm.runInContext('codraxReportDocument(originalReports[0].answer_html)',context);
assert.match(delivered,/<!doctype html><html lang="zh-CN"><head><meta/);
assert(delivered.includes(original.split('<head>')[1]));
const lazyFrame=script.slice(script.indexOf("if(event.data?.type==='codrax-operation-report-document')"),
  script.indexOf("if(event.data?.type!=='codrax-restore-frame-link')"));
let loaded;
doc.querySelector=selector=>selector==='[data-codrax-report-index="0"]'?{after:frame=>{loaded=frame;}}:null;
context.event={data:{type:'codrax-operation-report-document',index:0,html:delivered}};
vm.runInContext('(()=>{'+lazyFrame+'})()',context);
assert.equal(loaded.attributes.sandbox,'');
assert.equal(loaded.srcdoc,delivered);
dialog.close();assert.equal(body.children.length,0);
const single={method:'standard_request',status:'failed',error:'分析失败：重试后仍无结果',answer_markdown:'',
  target_frame:{observation_id:'single',vsync_id:0,start_ns:1000000000,end_ns:1050000000},baseline_frames:[],
  matching_review:{decision:'insufficient',reason:'匹配未确认 <script>unsafe()</script>'}};
vm.runInContext('frameComparisonIndex.set(JSON.stringify(["single","app","case","open"]),[])',context);
context.single=single;
vm.runInContext('frameComparisonIndex.get(JSON.stringify(["single","app","case","open"])).push(single)',context);
context.frame={...frame,frame_key:'single'};
assert.match(vm.runInContext('frameComparisonButton(frame)',context),/>Codrax 分析<\/button>/);
doc.listeners.click({target:{closest:()=>({dataset:{frameComparison:JSON.stringify(['single','app','case','open'])}})}});
assert(dialog.open);
assert.match(body.children[0].children[0].textContent,/单帧调查/);
assert.match(body.children[0].children[0].textContent,/目标 VSync 0/);
assert.equal(body.children[0].children[1].textContent,'分析失败');
assert.equal(body.children[0].children[3].textContent,'匹配复核：匹配未确认。匹配未确认 <script>unsafe()</script>');
assert.equal(body.children[0].children[4].textContent,single.error);
close.listeners.click();assert.equal(body.children.length,0);
assert.equal(vm.runInContext('frameHasCodraxAnalysis(frame)',context),false,'failed investigation without an answer is excluded');
single.answer_html='<table><tr><td>Codrax original answer</td></tr></table>';
assert.equal(vm.runInContext('frameHasCodraxAnalysis(frame)',context),true,'saved native HTML counts as a Codrax answer');
single.answer_html='';single.error='temporary diagnostic';single.status='pending';
doc.listeners.click({target:{closest:()=>({dataset:{frameComparison:JSON.stringify(['single','app','case','open'])}})}});
assert.equal(body.children[0].children[1].textContent,'结论生成中');
assert.equal(body.children[0].children[4].textContent,'结论生成中。');
single.status='partial';single.in_progress=true;single.answer_html='<p>partial original</p>';
doc.listeners.click({target:{closest:()=>({dataset:{frameComparison:JSON.stringify(['single','app','case','open'])}})}});
assert.equal(body.children[0].children[1].textContent,'部分结论已生成，其他结论生成中');
single.in_progress=false;
doc.listeners.click({target:{closest:()=>({dataset:{frameComparison:JSON.stringify(['single','app','case','open'])}})}});
assert.equal(body.children[0].children[1].textContent,'部分完成');
assert.equal(body.children[0].children[5].textContent,'temporary diagnostic');
console.log('Frame comparison exact binding, stored original display and close passed');
