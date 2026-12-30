const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {gzipSync} = require('node:zlib');
const source = fs.readFileSync(path.join(__dirname,'../static/platform_payload.js'),'utf8');
const read = new Function('selectedSection',source+'\nreturn REPORT_DATA;');
const load = payload => read({content:{querySelector:()=>payload}});
const data = '{"frame":{"items":[{"id":1,"text":"卓易通 \\"🎬\\""},{"id":2}],"candidate_details":{"1":{"a":2},"10":{"z":"xx"},"2":{"b":[3,4]}}},"overview":{"\\u003c":{"k":true}}}';
const expected = JSON.parse(data);
function raw(text,n) {
  const childNodes=[];
  for(let i=0;i<text.length;i+=n){
    const s=text.slice(i,i+n);
    childNodes.push({length:s.length,substringData:(at,len)=>s.slice(at,at+len)});
  }
  return load({tagName:'SCRIPT',childNodes,firstChild:childNodes[0],get textContent(){throw Error('whole payload read')}});
}
for(let n=1;n<data.length;n++) assert.deepEqual(raw(data,n),expected);
assert.throws(()=>raw(data.slice(0,-1),7),SyntaxError);
async function compressed(){
  const bytes=Buffer.from(data);
  const children=[];
  for(let i=0;i<bytes.length;i+=5){
    children.push({textContent:gzipSync(bytes.subarray(i,i+5)).toString('base64')});
  }
  const payload={tagName:'TEMPLATE',dataset:{},content:{children}};
  assert.deepEqual(await load(payload),expected);
  children.pop();
  await assert.rejects(load(payload),SyntaxError);
}
compressed().catch(error=>{console.error(error);process.exitCode=1;});
