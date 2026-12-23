const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(process.argv[2] || path.join(__dirname,'../src/perfsage/workbench/web/app.js'),'utf8');
function setup(timeout) {
  let now=0,serial=0,stream,fetchSignal;
  const timers=new Map(),events=[];
  const context={Blob,AbortController,TextDecoder,JSON,Uint8Array,Error,
    API:'/api/workbench/v1',state:{csrf:'test'},pageRelease:'',releaseChanged:false,
    setTimeout:(fn,delay)=>{const id=++serial;timers.set(id,{fn,due:now+delay});return id;},
    clearTimeout:id=>timers.delete(id),
    serviceError:(code,message)=>Object.assign(new Error(message),{code}),
    fetch:async(url,options)=>{
      fetchSignal=options.signal;
      const body=new ReadableStream({start(controller){stream=controller;}});
      fetchSignal?.addEventListener('abort',()=>stream.error(Object.assign(new Error('aborted'),{name:'AbortError'})),{once:true});
      return {ok:true,status:200,headers:{get:()=>null},body};
    }};
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../src/perfsage/workbench/web/chat-text.js'),'utf8'),context);
  vm.runInContext(source.slice(source.indexOf('async function request('),source.indexOf('\nfunction serviceError(')),context);
  const owner=new AbortController();
  const result=context.request('/chat',{method:'POST',signal:owner.signal,timeout_ms:timeout,
    body:{message:'分析性能'},onEvent:event=>events.push(event)});
  function advance(ms){const until=now+ms;while(true){const next=[...timers].sort((a,b)=>a[1].due-b[1].due)[0];if(!next || next[1].due>until)break;now=next[1].due;timers.delete(next[0]);next[1].fn();}now=until;}
  return {owner,result,timers,events,advance,signal:()=>fetchSignal,
    send:event=>stream.enqueue(new TextEncoder().encode(JSON.stringify(event)+'\n')),
    end:()=>stream.close()};
}
const tick=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
  const waiting=setup(null);await tick();
  waiting.send({type:'status',message:'正在分析'});await tick();
  waiting.advance(2*60*60*1000);await tick();
  assert.equal(waiting.signal().aborted,false);assert.equal(waiting.timers.size,0);
  assert.equal(waiting.events.length,1);
  waiting.send({type:'result',result:{provider:'codrax',reply:'分析完成'}});waiting.end();
  assert.equal((await waiting.result).reply,'分析完成');

  const cancelled=setup(null);await tick();cancelled.advance(40*60*1000);cancelled.owner.abort();
  await assert.rejects(cancelled.result,error=>error.code==='assistant_cancelled');
  assert.equal(cancelled.signal().aborted,true);assert.equal(cancelled.timers.size,0);

  const bounded=setup(100);await tick();bounded.advance(100);
  await assert.rejects(bounded.result);assert.equal(bounded.signal().aborted,true);
  assert.equal(bounded.timers.size,0);
  console.log('PASS: actual request keeps a two-hour chat stream open, still cancels, and preserves explicit timeouts');
})().catch(error=>{console.error(error);process.exitCode=1;});
