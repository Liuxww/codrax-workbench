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
const source=fs.readFileSync('src/perfsage/workbench/web/app.js','utf8');
const start=source.indexOf('async function loadVersionFiles(group)');
const end=source.indexOf("\nfor(const group of versionGroups) {\n  $(group.product+'-filter')",start);
assert(start>=0 && end>start);
const elements=new Map();
const $=id=>{if(!elements.has(id)) elements.set(id,{value:'',children:[],replaceChildren(){this.children=[]},append(...children){this.children.push(...children)}});return elements.get(id)};
const groups=[{id:'target-1',product:'p1',version:'v1',versionsProduct:'product1',versionsQuery:'versions1'},
 {id:'target-2',product:'p2',version:'v2'}];
$('p1').value='product1';$('v1').value='version1';$('version-side').value='target';
let result={query_id:'files1',status:'found',items:[{id:'trace1',kind:'trace',labels:{test_case:'case'}},{id:'trace2',kind:'trace',labels:{test_case:'case'}},{id:'scopes',kind:'operations',labels:{}}]};
const context={state:{generation:1},versionGroups:groups,$,node:(tag,text)=>({tag,text}),
 versionQueryPath:()=>'/version/',request:async()=>result};
vm.createContext(context);vm.runInContext(source.slice(start,end),context);
(async()=>{
 await context.loadVersionFiles(groups[0]);
 const summary=$('version-target-1-files').children;
 assert.strictEqual(summary.length,1);assert.strictEqual(summary[0].tag,'p');assert(summary[0].text.includes('全部 3 个文件'));
 let draft=JSON.parse(JSON.stringify(context.versionSelectionDraft()));
 assert.deepStrictEqual(draft[0].candidate_ids,['trace1','trace2','scopes']);
 assert.strictEqual(draft[0].query_id,'files1');assert.strictEqual(draft[0].side,'target');
 $('version-side').value='baseline';draft=context.versionSelectionDraft();assert.strictEqual(draft[0].side,'baseline');
 result={query_id:'empty',status:'found',items:[]};await context.loadVersionFiles(groups[0]);
 assert.throws(()=>context.versionSelectionDraft(),/没有文件/);
 context.request=async()=>{context.state.generation++;return {query_id:'stale',items:[{id:'wrong'}]}};
 await context.loadVersionFiles(groups[0]);assert.strictEqual(groups[0].files,null);
 assert.throws(()=>context.versionSelectionDraft(),/尚未完成/);
})().catch(error=>{console.error(error);process.exitCode=1});
"""
    subprocess.run([node,'-'],input=script,text=True,encoding='utf8',cwd=str(root),check=True,timeout=20)


def test_version_help_no_longer_requests_file_selection():
    root=Path(__file__).resolve().parents[1]
    html=(root/'src/perfsage/workbench/web/index.html').read_text(encoding='utf8')
    version=html.split('<section id="version-source"',1)[1].split('</section>',1)[0]
    assert '自动纳入该版本的全部文件' in version
    assert '选择产品、版本和文件' not in version
    assert 'id="upload-files" type="file" multiple required' in html
