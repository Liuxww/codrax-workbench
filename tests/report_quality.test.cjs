const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const context={esc:v=>String(v).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;'),
  displayNumber:v=>Number(v).toFixed(2),causeTitle:String,frameDisplayName:()=> 'frame',items:[]};
vm.createContext(context);
vm.runInContext('const SHOW_FRAME_KEY_EVIDENCE=true;'+source.slice(
  source.indexOf('  function groupLockEvents('),source.indexOf('  function functionNameFromFrameKey(')),context);
const rows=Array.from({length:9},(_,i)=>({root_cause:'cause '+i,evidence:'summary'}));
rows[0].evidence_details='<script>full investigation</script>';
const markup=context.analysisResultList(rows,'分析结论',[],false);
assert.equal((markup.match(/class="analysis-result-item"/g)||[]).length,5);
assert(markup.includes('<summary>完整调查记录</summary>'));
assert(markup.includes('&lt;script&gt;')&&!markup.includes('<script>'));
assert(!markup.includes('cause 5'));
const io={io_detail:{file:null},state_hypothesis:{sleep_detail:{root_cause:{io_detail:{
  dev:'8:0',ino_text:'0xffffffffffffffff',count:2,impact_duration_ns:8e6}}}},
  merged_explanations:[{io_objects:[{file:'/data/config.db',count:1,thread_id:20,thread_name:'<worker>'}]}]};
const before=JSON.stringify(io),html=context.compactCauseEvidence(null,false,io);
assert(html.includes('dev 8:0 ino 0xffffffffffffffff'));
assert(html.includes('/data/config.db')&&html.includes('8.00 ms'));
assert(html.includes('&lt;worker&gt;（TID 20）')&&!html.includes('<worker>'));
assert.equal(JSON.stringify(io),before);
console.log('Five-item cap, folded evidence, nested IO identities and escaping: passed');
