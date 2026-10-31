const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const code=fs.readFileSync(path.join(__dirname,'../static/report.js'),'utf8');
const helpers=code.slice(code.indexOf('const displayNumber'),code.indexOf('  const uniq'));
const start=code.indexOf('  function initOperationComparison()');
const functionCode=code.slice(start,code.indexOf('  initOperationComparison();',start));
function fixture(rows,available=true){
 const body={innerHTML:''},buttons={};
 const pager={innerHTML:'',querySelector(selector){return {addEventListener(event,fn){buttons[selector]=fn;}}}};
 const context={ov:{operation_comparison:{rows,count_comparison_available:available}},
   document:{getElementById(id){return id==='operationComparisonRows'?body:id==='operationComparisonPager'?pager:null;}}};
 vm.createContext(context);vm.runInContext(helpers+functionCode+'initOperationComparison();',context);
 return {body,pager,click(action){buttons['[data-operation-page="'+action+'"]']();}};
}
const rows=Array.from({length:12},(_,i)=>({app_name:'App',test_scene_name:'Case',atom_scene_operation:i===0?'<img src=x>':'Op'+i,target_count:20-i,baseline_count:8,frame_count_delta:12-i}));
const f=fixture(rows);
assert(f.body.innerHTML.includes('&lt;img src=x&gt;')&&!f.body.innerHTML.includes('<img src=x>'));
assert(f.body.innerHTML.includes('+12')&&!f.body.innerHTML.includes('Op5'));
assert(f.pager.innerHTML.includes('1 / 3'));
f.click('prev');assert(f.pager.innerHTML.includes('1 / 3'));
f.click('next');assert(f.pager.innerHTML.includes('2 / 3')&&f.body.innerHTML.includes('Op5'));
f.click('next');assert(f.pager.innerHTML.includes('3 / 3')&&f.body.innerHTML.includes('Op11'));
f.click('next');assert(f.pager.innerHTML.includes('3 / 3'));
f.click('prev');assert(f.pager.innerHTML.includes('2 / 3'));
const partial=fixture(rows,false);assert(partial.body.innerHTML.includes('+12'));
const empty=fixture([]);assert(empty.pager.innerHTML.includes('0 项')&&empty.body.innerHTML.includes('暂无操作记录'));
console.log('operation comparison pagination, escaping, bounds and unavailable deltas passed');

const analyzed=fixture([{...rows[0],agent_analysis:{status:'succeeded',rank:1,title:'<title>',conclusion:'<script>evil()</script>'}},{...rows[1],agent_analysis:{status:'failed',rank:2,error:'/srv/private/report.html'}}]);
assert(analyzed.body.innerHTML.includes('劣化 TOP1'));
assert(analyzed.body.innerHTML.includes('&lt;script&gt;evil()&lt;/script&gt;')&&!analyzed.body.innerHTML.includes('<script>'));
assert(analyzed.body.innerHTML.includes('分析未生成')&&!analyzed.body.innerHTML.includes('/srv/private'));

const mixed=[
 {atom_scene_operation:'tie-high',frame_count_delta:3,baseline_count:9},
 {atom_scene_operation:'negative',frame_count_delta:-2,baseline_count:0},
 {atom_scene_operation:'tie-low',frame_count_delta:3,baseline_count:1},
 {atom_scene_operation:'largest',frame_count_delta:8,baseline_count:20},
 {atom_scene_operation:'zero',frame_count_delta:0,baseline_count:2},
 {atom_scene_operation:'tie-mid',frame_count_delta:3,baseline_count:5}
];
const ordered=fixture(mixed);
const names=ordered.body.innerHTML.split('<tr>').slice(1).map(x=>x.split('</td>')[2].replace('<td>',''));
assert.deepEqual(names,['largest','tie-low','tie-mid','tie-high','zero']);
ordered.click('next');assert(ordered.body.innerHTML.includes('negative'));
assert.equal(mixed[0].atom_scene_operation,'tie-high');
const incomplete=fixture(mixed,false);
assert(incomplete.body.innerHTML.indexOf('tie-low')<incomplete.body.innerHTML.indexOf('tie-high'));
const unknown=fixture([{...rows[0],frame_count_delta:null}],false);
assert(unknown.body.innerHTML.includes('—')&&!unknown.body.innerHTML.includes('>null<'));
console.log('delta ordering, baseline tie-break and pagination boundary passed');
