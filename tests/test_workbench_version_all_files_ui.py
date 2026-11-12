"""Version selection includes the complete frozen inventory without checkboxes."""
from pathlib import Path
import shutil
import subprocess

import pytest


def test_version_ui_includes_all_files_and_rejects_empty_or_stale_query():
    node=shutil.which('node')
    if not node:pytest.skip('Node required for browser behavior test')
    root=Path(__file__).resolve().parents[1]
    script=r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const source=fs.readFileSync('src/perfsage/workbench/web/app.js','utf8').replace(/\r\n/g,'\n');
const start=source.indexOf('function loadingLine(text)');
const end=source.indexOf("\nfor(const group of versionGroups) {\n  $(group.product+'-filter')",start);
assert(start>=0 && end>start);
const elements=new Map();
const $=id=>{if(!elements.has(id)) elements.set(id,{value:'',children:[],attributes:{},replaceChildren(){this.children=[]},append(...children){this.children.push(...children)},setAttribute(key,value){this.attributes[key]=value},removeAttribute(key){delete this.attributes[key]}});return elements.get(id)};
const groups=[{id:'target-1',product:'p1',version:'v1',versionsProduct:'product1',versionsQuery:'versions1'},
 {id:'target-2',product:'p2',version:'v2'}];
$('p1').value='product1';$('v1').value='version1';$('version-jank-only').checked=true;
let result={query_id:'files1',status:'found',file_count:1202,trace_count:1201,test_case_count:1};
const context={state:{generation:1},versionGroups:groups,$,node:(tag,text,className)=>({tag,text,className}),
 versionQueryPath:()=>'/version/',request:async(path,options)=>{assert.strictEqual(path,'/version/summary');assert.strictEqual(options.body.jank_only,true);return result}};
vm.createContext(context);vm.runInContext(source.slice(start,end),context);
(async()=>{
 await context.loadVersionFiles(groups[0]);
 const summary=$('version-target-1-files').children;
 assert.strictEqual(summary.length,1);assert.strictEqual(summary[0].tag,'p');assert(summary[0].text.includes('全部 1202 个文件'));
 let draft=JSON.parse(JSON.stringify(context.versionSelectionDraft()));
 assert.strictEqual(draft[0].candidate_ids,undefined);
 assert.strictEqual(draft[0].version_id,'version1');
 assert.strictEqual(draft[0].query_id,'files1');assert.strictEqual(draft[0].side,'target');
 draft=context.versionSelectionDraft();assert.strictEqual(draft[0].side,'target');assert.strictEqual(draft[0].selection_id,'target-1');
 // Switching the checkbox reloads the selected versions and fences old responses.
 let oldRelease;context.request=async()=>await new Promise(resolve=>{oldRelease=resolve});
 const oldQuery=context.loadVersionFiles(groups[0]);
 await new Promise(resolve=>setImmediate(resolve));
 $('version-jank-only').checked=false;
 let change;const reloads=[];
 $('version-jank-only').addEventListener=(event,handler)=>{assert.strictEqual(event,'change');change=handler};
 context.guarded=fn=>{const pending=fn();reloads.push(pending);return pending};
 context.request=async(path,options)=>{assert.strictEqual(options.body.jank_only,false);return {...result,query_id:'all-files'}};
 const changeStart=source.indexOf("$('version-jank-only').addEventListener('change'");
 vm.runInContext(source.slice(changeStart,source.indexOf('async function submitVersionSelection',changeStart)),context);
 change();await Promise.all(reloads);
 oldRelease({...result,query_id:'old-filtered'});await oldQuery;
 assert.strictEqual(groups[0].files.query_id,'all-files');
 assert.strictEqual(context.versionSelectionDraft()[0].query_id,'all-files');
 let release;context.request=async()=>await new Promise(resolve=>{release=resolve});
 const pending=context.loadVersionFiles(groups[0]);
 await new Promise(resolve=>setImmediate(resolve));
 assert.strictEqual($('version-target-1-files').children[0].tag,'p');
 assert($('version-target-1-files').children[0].text.includes('正在加载版本数据'));
 assert.strictEqual($('version-target-1-files').children[0].className,'loading-line');
 assert.strictEqual($('version-target-1-files').attributes['aria-busy'],'true');
 assert.throws(()=>context.versionSelectionDraft(),/请等待数据加载完成后再创建/);
 assert.throws(()=>context.versionSelectionDraft(),error=>!error.message.includes('target-1'));
 release({query_id:'files2',status:'found',file_count:3,trace_count:3});await pending;
 assert($('version-target-1-files').children[0].text.includes('全部 3 个文件'));
 assert.strictEqual(groups[0].filesLoading,false);
 assert.strictEqual($('version-target-1-files').attributes['aria-busy'],undefined);
 context.request=async()=>result;
 result={query_id:'empty',status:'not_found',file_count:0};await context.loadVersionFiles(groups[0]);
 assert.throws(()=>context.versionSelectionDraft(),/暂无可用数据/);
 context.request=async()=>{throw new Error('读取失败')};
 await assert.rejects(()=>context.loadVersionFiles(groups[0]),/读取失败/);
 assert.strictEqual(groups[0].filesLoading,false);
 assert.strictEqual($('version-target-1-files').attributes['aria-busy'],undefined);
 assert.throws(()=>context.versionSelectionDraft(),/重新选择版本后重试/);
 context.request=async()=>{context.state.generation++;return {query_id:'stale',items:[{id:'wrong'}]}};
 await context.loadVersionFiles(groups[0]);assert.strictEqual(groups[0].files,null);
 assert.throws(()=>context.versionSelectionDraft(),/请等待数据加载完成后再创建/);
})().catch(error=>{console.error(error);process.exitCode=1});
"""
    subprocess.run([node,'-'],input=script,text=True,encoding='utf8',cwd=str(root),check=True,timeout=20)


def test_version_help_no_longer_requests_file_selection():
    root=Path(__file__).resolve().parents[1]
    html=(root/'src/perfsage/workbench/web/index.html').read_text(encoding='utf8')
    version=html.split('<section id="version-source"',1)[1].split('</section>',1)[0]
    assert 'id="version-jank-only" type="checkbox" checked' in version
    assert '选择产品、版本和文件' not in version
    assert 'type="file"' not in version  # No file picker: a version selection includes every file.
    assert 'id="upload-files" type="file" multiple required' in html
