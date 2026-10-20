const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('src/perfsage/workbench/web/app.js','utf8');
const start=source.indexOf('function progressEta(');
const end=source.indexOf('\nfunction ',source.indexOf('function progressNode(')+1);
const context=vm.createContext({Number,stageLabel:stage=>stage,durationText:value=>`${value}s`,
  node:(tag,text='')=>({tag,text,children:[],setAttribute(){},append(...items){this.children.push(...items);}})});
vm.runInContext(source.slice(start,end),context);
const result=vm.runInContext(`progressNode({status:'running',elapsed_seconds:900,progress:{
  execution_progress:{stage:'input_discovery',step_index:2,step_total:3,
    scanned_directories:42,scanned_files:217,finished:7}}})`,context);
assert(result.children.some(item=>item.text.includes('已扫描 42 个目录、217 个文件')));
assert(!result.children.some(item=>/约剩|估算中|即将完成/.test(item.text)));
assert.equal(vm.runInContext(`progressEta({elapsed_seconds:900},{step_index:2,step_total:3},
  {stage:'input_identity',finished:5,total:10},{})`,context).includes('约剩'),true);
console.log('scan progress: counts visible, discovery ETA absent, other estimates retained');
