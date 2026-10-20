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
    found_operations:3,found_inode:5,found_sys:217,scanned_directories:42,scanned_files:9999,finished:7}}})`,context);
assert(result.children.some(item=>item.text.includes('已找到操作文件 3 个、inode 文件 5 个、.sys 文件 217 个')));
assert(!result.children.some(item=>/已扫描|9999|42 个目录/.test(item.text)));
assert(!result.children.some(item=>item.tag==='progress'));
assert(!result.children.some(item=>/约剩|估算中|即将完成/.test(item.text)));
assert.equal(vm.runInContext(`progressEta({elapsed_seconds:900},{step_index:2,step_total:3},
  {stage:'input_identity',finished:5,total:10},{})`,context).includes('约剩'),true);
const legacy=vm.runInContext(`progressNode({status:'running',progress:{execution_progress:{stage:'input_discovery',scanned_files:999}}})`,context);
assert(legacy.children.some(item=>item.text.includes('操作文件 0 个、inode 文件 0 个、.sys 文件 0 个')));
const hashing=vm.runInContext(`progressNode({status:'running',progress:{execution_progress:{stage:'input_hash',finished:2,total:5,unit:'files'}}})`,context);
assert(hashing.children.some(item=>item.text.includes('2/5 个文件')));
console.log('scan progress: three found counts, no traversal counts/false ratio, other stages retained');
