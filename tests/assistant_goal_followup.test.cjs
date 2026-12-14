const assert = require('node:assert/strict');
const {test} = require('node:test');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname,'../src/perfsage/workbench/web/app.js'),'utf8');

test('a goal follow-up requires confirmation, keeps both revision hashes and selects the new job', async () => {
  const jobs = [], messages = [];
  const session = {id:'active',selectedJob:'old'};
  let confirm;
  const view = {
    state:{generation:7,user:{},assistantConversation:'active',selectedJob:'old'},
    assistantConversations:[session], randomId:()=>'one-key',
    assistantMessage:text=>{messages.push(text);return {append(){}};},
    assistantConfirm:(_,label,generation,run)=>{assert.equal(label,'确认补查');confirm=run;},
    button:()=>({}), loadJobs:async()=>{},
    request:async(url,options)=>{
      if(url==='/jobs/old')return {id:'old',allowed_actions:['rerun']};
      assert.equal(url,'/jobs/old/rerun');
      jobs.push(options.body);
      return {id:'new'};
    }
  };
  vm.runInNewContext(source.slice(source.indexOf('async function applyAssistantPlan('),
                                 source.indexOf('function assistantAnalysisSummary(')),view);
  const followup={followup:'核对工作转移',analysis_sha256:'analysis',report_sha256:'report'};
  await view.applyAssistantPlan({action:'rerun',job_id:'old',execution:'confirm',...followup},7);
  assert.equal(jobs.length,0);
  assert.match(messages[0],/原报告保留/);
  await confirm();
  assert.deepEqual({...jobs[0]},{...followup,request_key:'one-key'});
  assert.equal(session.selectedJob,'new');
  assert.equal(view.state.selectedJob,'new');
});
