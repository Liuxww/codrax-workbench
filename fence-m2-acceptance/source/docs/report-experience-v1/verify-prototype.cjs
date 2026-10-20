'use strict';
// Verify only this offline design artifact in a fresh, invisible browser profile.
const fs=require('node:fs'),path=require('node:path'),os=require('node:os'),assert=require('node:assert/strict');
const {spawn}=require('node:child_process'),{pathToFileURL}=require('node:url');
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const profile=fs.mkdtempSync(path.join(os.tmpdir(),'perfsage-report-design-'));
const browserPath=['C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe','C:/Program Files/Google/Chrome/Application/chrome.exe'].find(p=>fs.existsSync(p));
assert(browserPath,'No supported browser executable found');
const child=spawn(browserPath,['--headless=new','--disable-gpu','--no-first-run','--no-default-browser-check','--disable-background-networking','--disable-extensions','--remote-debugging-port=0',`--user-data-dir=${profile}`,'about:blank'],{windowsHide:true,stdio:'ignore'});
let ws,seq=0,pending=new Map(),errors=[];
async function connect(url){const socket=new WebSocket(url);await new Promise((resolve,reject)=>{socket.addEventListener('open',resolve,{once:true});socket.addEventListener('error',reject,{once:true});});socket.addEventListener('message',e=>{const m=JSON.parse(e.data);if(m.id){const p=pending.get(m.id);if(p){pending.delete(m.id);m.error?p.reject(new Error(JSON.stringify(m.error))):p.resolve(m.result);}}if(m.method==='Runtime.exceptionThrown')errors.push(m.params.exceptionDetails.text+': '+(m.params.exceptionDetails.exception?.description||''));});return socket;}
function send(method,params={}){return new Promise((resolve,reject)=>{const id=++seq;pending.set(id,{resolve,reject});ws.send(JSON.stringify({id,method,params}));});}
async function evaluate(expression){const result=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(result.exceptionDetails)throw Error(result.exceptionDetails.exception?.description||result.exceptionDetails.text);return result.result?.value;}
const click=selector=>evaluate(`{const el=document.querySelector(${JSON.stringify(selector)}); if(!el)throw Error('Missing element'); el.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true}));}`);
async function main(){
  let port;
  for(let i=0;i<150;i++){const f=path.join(profile,'DevToolsActivePort');if(fs.existsSync(f)){port=fs.readFileSync(f,'utf8').split(/\r?\n/)[0];break;}if(child.exitCode!=null)throw Error('Headless browser exited: '+child.exitCode);await sleep(100);}
  assert(port,'Headless browser did not start');
  const targets=await fetch(`http://127.0.0.1:${port}/json/list`).then(r=>r.json());
  ws=await connect(targets.find(t=>t.type==='page').webSocketDebuggerUrl);
  await send('Page.enable');await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
  await send('Page.navigate',{url:pathToFileURL(path.join(__dirname,'report-design.html')).href});
  for(let i=0;i<80;i++){if(await evaluate("document.readyState==='complete' && !!document.querySelector('#navigation button')"))break;await sleep(100);}
  assert.equal(await evaluate("document.querySelectorAll('#navigation button').length"),5);
  const standalone=fs.readFileSync(path.join(__dirname,'report-design.html'),'utf8');
  for(const asset of ['report.css','scope_comparison.css'])assert(standalone.includes(fs.readFileSync(path.resolve(__dirname,'../../static',asset),'utf8')),'Production stylesheet is not embedded verbatim: '+asset);
  assert.equal(await evaluate("getComputedStyle(document.querySelector('.brand-title')).fontSize"),'17px');
  assert.deepEqual(await evaluate("Array.from(document.querySelectorAll('#navigation button')).map(el=>el.textContent)"),['总览','根因分析','应用分析','用例分析','操作分析']);
  assert.deepEqual(await evaluate('stats(FRAMES)'),{target:48,baseline:22,delta:26,worse:28,better:2,persistent:20,supported:22,total:480});
  assert.equal(await evaluate("stats(selectFrames({op:'open'})).target"),16);
  fs.mkdirSync(path.join(__dirname,'screenshots'),{recursive:true});
  let originalMetricStyle;
  for(const page of ['overview','application','test-case','operation','root-cause']){
    await click(`#navigation button[data-page="${page}"]`);
    assert.equal(await evaluate('document.querySelectorAll("nav button[aria-current=page]").length'),1);
    assert(await evaluate('document.documentElement.scrollWidth<=innerWidth+1'),`${page} desktop overflow`);
    if(page==='overview'){
      for(let i=0;i<60;i++){if(await evaluate("document.querySelector('#original-overview')?.contentDocument?.querySelectorAll('.donut-chart').length===2"))break;await sleep(100);}
      assert.equal(await evaluate("document.querySelector('#original-overview').contentDocument.querySelectorAll('.donut-chart').length"),2);
      assert.equal(await evaluate("document.querySelector('#original-overview').contentDocument.querySelectorAll('.core-issue-item').length"),4);
      assert.equal(await evaluate("getComputedStyle(document.querySelector('.report-context')).display"),'none');
      originalMetricStyle=await evaluate("(()=>{const d=document.querySelector('#original-overview').contentDocument,s=d.defaultView.getComputedStyle(d.querySelector('.metric-card'));return {background:s.backgroundColor,border:s.borderColor,radius:s.borderRadius,shadow:s.boxShadow,value:d.defaultView.getComputedStyle(d.querySelector('.metric-value')).fontSize};})()");
    }
    if(page==='application'||page==='test-case'||page==='operation'){
      assert.equal(await evaluate("document.querySelectorAll('.scope-metrics').length"),0);
      assert.deepEqual(await evaluate("(()=>{const s=getComputedStyle(document.querySelector('.metric-card'));return {background:s.backgroundColor,border:s.borderColor,radius:s.borderRadius,shadow:s.boxShadow,value:getComputedStyle(document.querySelector('.metric-value')).fontSize};})()"),originalMetricStyle);
    }
    if(page==='operation'){
      assert(await evaluate("!!document.querySelector('.scope-directory')"));
      await click('[data-action="directory-toggle"]');assert(await evaluate("document.querySelector('.scope-shell').classList.contains('directory-hidden')"));
      await click('[data-action="directory-toggle"]');assert(await evaluate("!document.querySelector('.scope-shell').classList.contains('directory-hidden')"));
      assert.equal(await evaluate('document.querySelectorAll("#findings .finding").length'),3);
      await click('[data-action="find-page"][data-dir="1"]');
      assert.equal(await evaluate('document.querySelectorAll("#findings .finding").length'),1);
      await click('[data-action="find-page"][data-dir="-1"]');
      assert.deepEqual(await evaluate('Array.from(document.querySelectorAll("section.timeline")).map(x=>x.id)'),['timeline-0','timeline-1','timeline-3','timeline-2']);
      await click('[data-action="region"]');
      assert.equal(await evaluate('document.querySelectorAll(".anomaly.selected").length'),2);
      await click('[data-action="fold"]');assert.equal(await evaluate('state.fold'),false);
      await click('[data-action="fold"]');assert.equal(await evaluate('state.fold'),true);
      assert.equal(await evaluate('document.querySelectorAll(".timeline-overview").length'),4);
      await click('rect[data-action="frame"]');assert(await evaluate('document.querySelector("dialog").open'));await click('#close-dialog');
      await click('.trace-menu summary');assert(await evaluate('document.querySelector(".trace-menu").open'));await click('[data-action="demo-trace"]');assert(await evaluate('!document.querySelector("#toast").hidden'));await click('.trace-menu summary');
      await evaluate("document.querySelector('#toast').hidden=true");
    }
    if(page==='root-cause'){
      await click('[data-action="root-tab"][data-tab="scope"]');assert(await evaluate('document.body.textContent.includes("受影响场景与成员")'));
      await click('[data-action="root-tab"][data-tab="solution"]');assert(await evaluate('document.body.textContent.includes("风险与代价")'));
      await click('[data-action="root-tab"][data-tab="evidence"]');
    }
    await evaluate("scrollTo({top:0,left:0,behavior:'instant'})");await sleep(150);
    const layout=await send('Page.getLayoutMetrics');
    const shot=await send('Page.captureScreenshot',{format:'png',captureBeyondViewport:true,clip:{x:0,y:0,width:1440,height:Math.min(2600,layout.cssContentSize.height),scale:1}});
    fs.writeFileSync(path.join(__dirname,'screenshots',`${page}.png`),Buffer.from(shot.data,'base64'));
  }
  await click('#navigation button[data-page="application"]');await click('[data-action="case"]');assert.equal(await evaluate('state.page'),'test-case');
  await click('.step[data-action="op"]');assert.equal(await evaluate('state.page'),'operation');
  await click('#findings [data-action="issue"]');assert.equal(await evaluate('state.origin.op'),'open');
  const saved=await evaluate('location.href');await send('Page.navigate',{url:saved});await sleep(300);assert.equal(await evaluate('state.origin.op'),'open');
  await click('[data-action="root-tab"][data-tab="scope"]');await click('[data-action="op"]');assert.equal(await evaluate('state.op'),'open');
  await click('#coverage-button');assert(await evaluate('document.querySelector("dialog").textContent.includes("原始丢帧总量")'));await click('#close-dialog');
  await evaluate("document.querySelectorAll('details.disclosure').forEach(d=>d.open=true)");
  assert(await evaluate("document.body.textContent.includes('累计分布 ECDF')"));
  assert(await evaluate('document.documentElement.scrollWidth<=innerWidth+1'));
  for(const issue of ['decode','ipc','layout','resource']){
    await evaluate(`frameDialog(FRAMES.find(f=>f.t&&f.issue===${JSON.stringify(issue)}).id)`);
    assert(await evaluate("Array.from(document.querySelectorAll('dialog td')).every(td=>!/^-[0-9]/.test(td.textContent))"));
    await click('#close-dialog');
  }
  await click('#findings [data-action="issue"]');
  await evaluate("document.querySelector('#root-filter').value='pending';document.querySelector('#root-filter').dispatchEvent(new Event('change',{bubbles:true}))");
  assert(await evaluate("document.body.textContent.includes('当前范围没有符合筛选的机制')"));
  await click('[data-action="clear-origin"]');
  for(const width of [768,390]){
    await send('Emulation.setDeviceMetricsOverride',{width,height:1000,deviceScaleFactor:1,mobile:false});
    for(const page of ['overview','application','test-case','operation','root-cause']){await click(`#navigation button[data-page="${page}"]`);assert(await evaluate('document.documentElement.scrollWidth<=innerWidth+1'),`${page} overflow at ${width}`);}
  }
  assert.deepEqual(errors,[]);
  const report={status:'passed',pages:5,widths:[1440,768,390],checks:['production stylesheets embedded verbatim','existing brand typography','existing navigation order','operation directory toggle','synthetic ledger','scope totals','finding pagination','trial order','region selection','fold toggle','frame details','trace source menu','root tabs','application-case-operation drilldown','scoped root members','refresh restoration','coverage dialog','distribution details','nonnegative state measurements','empty scoped filter','outer overflow','browser errors'],screenshots:'screenshots/',production:'not modified',page_errors:errors};
  fs.writeFileSync(path.join(__dirname,'verification.json'),JSON.stringify(report,null,2)+'\n');console.log(JSON.stringify(report));
}
main().catch(e=>{console.error(e);process.exitCode=1;}).finally(async()=>{try{if(ws?.readyState===1)await send('Browser.close');}catch(_){}ws?.close();if(child.exitCode==null)child.kill();});
