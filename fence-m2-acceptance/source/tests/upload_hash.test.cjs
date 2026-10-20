const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const crypto=require('node:crypto');
const source=fs.readFileSync('src/perfsage/workbench/web/upload-hash.js','utf8');
const context=vm.createContext({self:{},Uint32Array,Uint8Array,DataView,Date});
vm.runInContext(source+'\nself.UploadHash=UploadHash;',context);
for(const size of [0,1,3,55,56,63,64,65,127,128,1048593]) {
  const bytes=crypto.randomBytes(size);
  for(const chunk of [1,31,64,65537]) {
    const hash=new context.self.UploadHash();
    for(let offset=0;offset<bytes.length;offset+=chunk) hash.update(bytes.subarray(offset,offset+chunk));
    assert.equal(hash.finish(),crypto.createHash('sha256').update(bytes).digest('hex'));
  }
}
(async()=>{
  const bytes=crypto.randomBytes(2097169),messages=[];
  context.self.postMessage=value=>messages.push(value);
  await context.self.onmessage({data:{file:{size:bytes.length,slice:(a,b)=>({arrayBuffer:async()=>Uint8Array.from(bytes.subarray(a,b)).buffer})}}});
  assert.equal(messages.at(-1).sha256,crypto.createHash('sha256').update(bytes).digest('hex'));
  assert(messages.some(value=>value.loaded>0 && value.total===bytes.length));
  console.log('upload hash known vectors, chunk boundaries and worker PASS');
  const app=fs.readFileSync('src/perfsage/workbench/web/app.js','utf8');
  const start=app.indexOf('async function admitAttachment('),end=app.indexOf('async function uploadAssistantAttachments(',start);
  const calls=[],state={generation:1,project:{id:'project'}},file={name:'one.ftrace',size:400};
  let hit=true;
  const client=vm.createContext({state,hashAttachment:async()=> 'a'.repeat(64),encodeURIComponent,URLSearchParams,
    request:async(url,options)=>{calls.push({url,options});return url.endsWith('/reuse')?{reused:hit,id:'reuse'}:{id:'uploaded'};}});
  vm.runInContext(app.slice(start,end),client);
  assert.equal((await client.admitAttachment(file,'project','baseline','trace',1)).id,'reuse');
  assert.equal(calls.length,1);assert.equal(calls[0].options.body.side,'baseline');
  calls.length=0;hit=false;
  assert.equal((await client.admitAttachment(file,'project','target','trace',1)).id,'uploaded');
  assert.equal(calls.length,2);assert.equal(calls[1].options.body,file);
  calls.length=0;
  await assert.rejects(client.admitAttachment(file,'project','target','trace',2));
  assert.equal(calls.length,0);
  console.log('attachment reuse hit/miss and stale context PASS');
})();
