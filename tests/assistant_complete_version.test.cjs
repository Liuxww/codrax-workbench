const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../src/perfsage/workbench/web/app.js'),'utf8');
const begin=source.indexOf('async function resolveAssistantVersion(');
const end=source.indexOf('async function prepareAssistantSourceAnalysis(',begin);
assert(begin>=0&&end>begin);
const calls=[];let ambiguous=false;
const context=vm.createContext({Error,Promise,Math,versionQueryPath:()=>'/version/',
  request:async (url,options)=>{
    calls.push({url,body:options.body});
    if(url.endsWith('products'))return {query_id:'products',items:[{id:'abc',name:'ABC-AL00'},{id:'other',name:'Other'}]};
    if(url.endsWith('versions'))return {query_id:'versions-'+options.body.selected_id,items:[
      {id:'complete',name:'ABC-AL00 6.0.0.1(ASB123)'},{id:'short',name:'6.0.0.1'},
      ...(ambiguous?[{id:'duplicate',name:'ABC-AL00 6.0.0.1(ASB123)'}]:[])]};
    assert(url.endsWith('summary'));return {query_id:'summary',file_count:1001,trace_count:1000,status:'found'};
  }});
vm.runInContext(source.slice(begin,end),context);
(async()=>{
  const groups=await vm.runInContext("resolveAssistantVersion({product_name:'ABC-AL00',version_name:'ABC-AL00 6.0.0.1(ASB123)'},()=>{})",context);
  assert.equal(groups.length,1);assert.equal(groups[0].product_id,'abc');assert.equal(groups[0].version_id,'complete');
  assert.deepEqual(calls.filter(row=>row.url.endsWith('versions')).map(row=>row.body.selected_id),['abc']);
  ambiguous=true;calls.length=0;
  await assert.rejects(vm.runInContext("resolveAssistantVersion({product_name:'ABC-AL00',version_name:'ABC-AL00 6.0.0.1(ASB123)'},()=>{})",context),/多个产品/);
  assert.equal(calls.filter(row=>row.url.endsWith('summary')).length,0);
  console.log('exact product + complete version provider selection passed; duplicate does not prepare');
})().catch(error=>{console.error(error);process.exitCode=1;});
