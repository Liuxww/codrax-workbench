const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../src/perfsage/workbench/web/app.js'),'utf8');
const labels=['ABC-AL00 6.0.0.1(ASB123)','ABC-AL00 6.0.0.2(ASB123)','ABC-AL00 50.0.1(ASB123)','ABC-AL00 5.0.0.2(ASB123)'];
const parameters={sources:labels.map((version_name,index)=>({source_kind:'version',product_name:'ABC-AL00',version_name,side:index<2?'target':'baseline'})),analysis_kind:'trace'};
const chunks=[source.slice(source.indexOf('async function submitVersionSelection('),source.indexOf("$('version-download').addEventListener")),
 source.slice(source.indexOf('async function resolveAssistantVersion('),source.indexOf('async function prepareAssistantSourceAnalysis('))].join('\n');
function setup(options={}) {
 const calls=[],imports=[],fills=[],runs=[],dialogs=[],waits=[],state={generation:1,assistantConversation:'c1',project:{id:'p1'},user:{}};
 let sequence=0,versionImportPending=null,failed=false,waitFailed=false,releaseWait;
 const nodes={};const context=vm.createContext({Error,Promise,Math,JSON,Object,Array,Set,state,versionImportPending,
  randomId:()=>`key-${++sequence}`,$:id=>nodes[id]||=( {} ),versionQueryPath:()=>'/versions/',
  assertAssistantContext:(generation,conversation)=>{if(state.generation!==generation||state.assistantConversation!==conversation)throw Error('context changed');},
  assistantMessage:()=>{},loadDatasets:async()=>{},loadJobs:async()=>{},loadVersionDatasets:async()=>{},
  uploadAssistantAttachments:async(generation,items,update,cancelled)=>{
   waits.push(items.map(item=>item.id));if(cancelled())throw Error('cancelled');
   if(options.pending&&!waitFailed){waitFailed=true;throw Error('still preparing');}
   if(options.hold)await new Promise(resolve=>releaseWait=resolve);
  },
  fillAssistantAnalysis:async value=>fills.push(value),runAssistantAnalysis:async()=>runs.push('job'),openAnalysisDialog:()=>dialogs.push('review'),
  request:async(url,{body})=>{
   calls.push({url,body:JSON.parse(JSON.stringify(body))});
   if(url.endsWith('products'))return {query_id:'pq',items:[{id:'abc',name:'ABC-AL00'},{id:'other',name:'Other'}]};
   if(url.endsWith('versions')){assert.equal(body.selected_id,'abc');return {query_id:'vq',items:labels.map((name,index)=>({id:'v'+index,name})).filter(row=>row.name!==options.missing)};}
   if(url.endsWith('summary')){if(options.cancel)state.assistantConversation='c2';return {query_id:'sq-'+body.selected_id,status:'found',file_count:1001,trace_count:1000};}
   assert(url.endsWith('version-import'));
   imports.push(JSON.parse(JSON.stringify(body)));const side=body.groups[0].side;
   if(options.failBaseline&&side==='baseline'&&!failed){failed=true;throw Error('temporary import failure');}
   const suffix=options.distinctIds?'-'+body.request_key:'';
   return {id:'dataset-'+side+suffix,job_id:'prepare-'+side+suffix};
  }});
 vm.runInContext(chunks,context);
 const run=(execute=true)=>context.prepareAssistantVersionComparison(parameters,1,'c1',execute);
 return {context,state,calls,imports,fills,runs,dialogs,waits,run,release:()=>releaseWait()};
}
async function tests() {
 let h=setup();await h.run();
 assert.equal(h.imports.length,2);assert.equal(h.runs.length,1);assert.equal(h.fills.length,1);
 assert.deepEqual(h.imports.map(body=>body.groups.map(row=>row.selection_id)),[['target-1','target-2'],['baseline-1','baseline-2']]);
 assert.deepEqual(h.imports.flatMap(body=>body.groups.map(row=>row.version_id)),['v0','v1','v2','v3']);
 assert.deepEqual(JSON.parse(JSON.stringify(h.fills[0].dataset_roles)),{'dataset-target':'target','dataset-baseline':'baseline'});
 assert(h.calls.slice(0,h.calls.findIndex(row=>row.url.endsWith('version-import'))).filter(row=>row.url.endsWith('summary')).length===4);
 await h.run();assert.equal(h.runs.length,1);assert.equal(h.imports.length,2);

 h=setup({missing:labels[3]});await assert.rejects(h.run(),error=>error.message.includes(labels[3]));assert.equal(h.imports.length,0);assert.equal(h.runs.length,0);
 h=setup({failBaseline:true});await assert.rejects(h.run(),/temporary/);assert.equal(h.runs.length,0);
 const firstKey=h.imports[1].request_key;await h.run();assert.equal(h.imports.length,3);assert.equal(h.imports[2].request_key,firstKey);
 assert.equal(h.imports.filter(body=>body.groups[0].side==='target').length,1);assert.equal(h.runs.length,1);
 h=setup({pending:true});await assert.rejects(h.run(),/preparing/);assert.equal(h.runs.length,0);assert.equal(h.imports.length,2);
 await h.run();assert.equal(h.imports.length,2);assert.equal(h.runs.length,1);
 h=setup({cancel:true});await assert.rejects(h.run(),/context/);assert.equal(h.imports.length,0);assert.equal(h.runs.length,0);
 h=setup({hold:true});const first=h.run(),second=h.run();
 while(!h.waits.length)await new Promise(resolve=>setImmediate(resolve));h.release();await Promise.all([first,second]);assert.equal(h.runs.length,1);assert.equal(h.imports.length,2);
 h=setup();await h.run(false);assert.equal(h.dialogs.length,1);assert.equal(h.runs.length,0);assert.equal(h.imports.length,2);
 await h.run(false);assert.equal(h.dialogs.length,2);assert.equal(h.imports.length,2);assert.equal(h.runs.length,0);

 h=setup({distinctIds:true});await h.run();
 const old=h.fills[0].dataset_ids;
 h.context.resetAssistantVersionDataset(old[1]);
 await h.run();
 assert.equal(h.imports.length,3);assert.equal(h.runs.length,2);
 assert.equal(h.imports[2].groups[0].side,'baseline');
 assert.notEqual(h.imports[2].request_key,h.imports[1].request_key);
 assert.equal(h.fills[1].dataset_ids[0],old[0]);
 assert.notEqual(h.fills[1].dataset_ids[1],old[1]);
 console.log('version lists: all metadata preflight, 2x2 groups, retained retry, readiness, cancellation and one submission passed');
}
tests().catch(error=>{console.error(error);process.exitCode=1;});
