const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require('node:path').join(__dirname,'../src/perfsage/workbench/web/app.js'),'utf8');
function element(tag,text='',className='') {
  return {tag,textContent:text || '',className,dataset:{},children:[],hidden:false,
    append(...items){for(const item of items){item.parent=this;this.children.push(item);}},
    setAttribute(key,value){this[key]=value;},
    replaceWith(next){const i=this.parent.children.indexOf(this);this.parent.children[i]=next;next.parent=this.parent;}};
}
async function scenario(outcome) {
  const log=element('div'),conversation={id:'one',provider:'langchain',title:'test',history:[],attachments:[],transcript:[]};
  const state={generation:1,assistantConversation:'one'},observed=[];
  const start={id:1,kind:'mcp',server:'private_server',tool:'lookup<script>',status:'running',elapsed_seconds:0};
  const context={state,assistantConversations:[conversation],ReadableStream,TextDecoder,TextEncoder,AbortController,
    openAssistant(){},node:element,$:()=>log,renderConversationList(){},updateAssistantComposer(){},saveAssistantConversation(){},
    persistConversation(){},guarded:fn=>fn(),assistantActivity:()=>({update(){},finish(){}}),
    uploadAssistantAttachments:async()=>{},
    renderChatText(node,text){node.textContent=text;node.dataset.rawText=text;},
    conversationMessage(text,user=false){const answer=element('div','',user?'assistant-question':'assistant-answer');answer.append(element('div',text));return answer;},
    assistantMessage(text,user=false){const answer=context.conversationMessage(text,user);log.append(answer);conversation.transcript.push(answer);return answer;},
    async request(path,options) {
      const emit=options.onEvent;assert.equal(typeof emit,'function');
      emit({type:'status',phase:'received',message:'已收到'});
      emit({type:'tool_call',call:{...start}});
      emit({type:'text',text:'unverified partial',provisional:true});
      const preview=log.children.find(row=>row.className==='assistant-answer chat-inquiry-preview');
      assert.equal(preview.children[0].textContent,'unverified partial','text must render before the final result');
      assert.equal(preview.children.at(-1).textContent,'生成中，待校验');
      assert.ok(!JSON.stringify(context.conversationSnapshot({...conversation,input:''})).includes('unverified partial'));
      observed.push(preview);
      await new Promise(setImmediate);
      if(outcome==='cancel') {conversation.cancelled=true;conversation.controller.abort();throw new Error('aborted');}
      if(outcome==='background') state.assistantConversation='two';
      const end={...start,status:outcome==='failed'?'failed':'succeeded',elapsed_seconds:.7};
      emit({type:'tool_call',call:end});
      if(outcome==='failed') throw new Error('工具调用失败');
      emit({type:'text',text:'verified complete',provisional:true});
      emit({type:'status',phase:'validating',message:'校验中'});
      return {provider:'langchain',reply:'verified complete',tool_calls:[end]};
    }};
  vm.createContext(context);
  vm.runInContext(source.slice(source.indexOf('async function sendInquiry('),source.indexOf("$('assistant-close').addEventListener")),context);
  vm.runInContext(source.slice(source.indexOf('function appendInquirySources('),source.indexOf('function scheduleConversationSave(')),context);
  await context.sendInquiry('使用工具查询');
  const snapshot=context.conversationSnapshot({...conversation,input:''});
  assert.ok(!JSON.stringify(snapshot).includes('unverified partial'));
  const last=snapshot.messages.at(-1),call=last.tool_calls[0];
  assert.equal(call.server,'private_server');assert.equal(call.tool,'lookup<script>');
  if(outcome==='failed' || outcome==='cancel') {
    assert.equal(conversation.history.length,0,'failed partial output must not enter model history');
    assert.equal(observed[0].hidden,false,'partial stays visibly marked as unverified');
    assert.match(observed[0].children.at(-1).textContent,/未通过最终校验/);
    assert.equal(call.status,outcome==='failed'?'failed':'interrupted');
  } else {
    assert.equal(last.content,'verified complete','tool details must not pollute answer content');
    assert.equal(call.status,'succeeded');assert.equal(observed[0].hidden,true);
    if(outcome==='background') assert.equal(conversation.pendingResult.tool_calls[0].status,'succeeded');
  }
}
(async()=>{
  for(const outcome of ['success','failed','cancel','background']) await scenario(outcome);
  console.log('PASS: incremental text, unverified preview, persistent tool results, failure, cancel and conversation ownership');
})().catch(error=>{console.error(error);process.exitCode=1;});
