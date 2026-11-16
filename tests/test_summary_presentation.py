import copy
import re
import subprocess

from perfsage.vnext.summary_llm import render_saved_summary


def test_original_dark_document_is_isolated_and_root_projection_is_preserved(tmp_path):
    original='<!doctype html>\r\n<style>body{background:black}:root{--bg:black}</style><main><h1>问题</h1><p>问题原文</p><h1>回答</h1><p>原文 & <b>结论</b></p><p><strong>引用</strong>：</p><ul><li>证据附件</li></ul></main><script>window.answer=1</script>'
    roots=[dict(title=name,statistics=dict(target_frames=count,target_ns=count*1000000,
        baseline_comparison=dict(target_frames=1,target_ns=1000000,frame_delta=count-1)))
        for name,count in [('第一原生根因',2),('第二原生根因',5),('第三原生根因',3),('第四原生根因',4)]]
    display=dict(presentation='compact/1',has_baseline=True,agent_status='succeeded',
        agent_answer_html=original,agent_answer_markdown='原文',summary='',highlights=[],
        totals=dict(target_frames=8,baseline_frames=1,frame_delta=7),
        issues=[dict(title='原生统计',priority='',detail='',recommendation='',root_statistics=roots)],
        other_issues='',limitations='')
    before=copy.deepcopy(display)
    report=render_saved_summary(tmp_path,display,{})
    text=tmp_path.joinpath('report.html').read_text('utf8')
    assert text.count('<p>原文 & <b>结论</b></p>')==1
    assert '问题原文' not in text and '证据附件' not in text
    assert 'body{background:black}' not in text and 'window.answer=1' not in text
    assert 'agent-original' not in text and '<iframe' not in text
    assert 'class="agent-answer section"' in text
    assert text.count('class="native-root-table"')==1 and '当前主要原生问题' not in text
    full=text.split('<tbody>',1)[1].split('</tbody>',1)[0]
    assert full.index('第一原生根因')<full.index('第二原生根因')<full.index('第三原生根因')<full.index('第四原生根因')
    rows=re.findall(r'<tr([^>]*)>(.*?)</tr>',full,re.S)
    assert len(rows)==4 and 'hidden' in rows[0][0]
    assert all('hidden' not in attributes for attributes,_ in rows[1:])
    assert all(text.count(root['title'])==1 for root in roots)
    assert '展开其余 1 项' in text
    assert display==before
    assert tmp_path.joinpath('report.md').read_text('utf8').endswith('原文')


def test_agent_failure_keeps_numbers_and_primary_problems_visible(tmp_path):
    display=dict(presentation='compact/1',has_baseline=True,agent_status='failed',agent_answer_html='',
        summary='',highlights=[],totals=dict(target_frames=29,baseline_frames=5,frame_delta=24),
        issues=[],other_issues='',limitations='',agent_failure='TimeoutError: 1200 seconds')
    render_saved_summary(tmp_path,display,{})
    text=tmp_path.joinpath('report.html').read_text('utf8')
    assert '整体数量差' in text and '+24' in text and 'agent 未完成' in text
    assert 'TimeoutError: 1200 seconds' in text and '<iframe' not in text


def test_root_table_expansion_preserves_rows():
    import json
    from perfsage.vnext.compact_summary import AGENT_REPORT
    html=AGENT_REPORT.render(answer=dict(has_baseline=True,agent_status='failed',issues=[]),
        root_rows=[],primary_root_indices=set(),agent_answer_body_html='')
    script=html.rsplit('</main><script>',1)[1].split('</script>',1)[0]
    check=r'''
const assert=require('node:assert/strict'),vm=require('node:vm');
let rootClick;
const extraRows=[{hidden:true},{hidden:true}];
const rootToggle={dataset:{extraCount:'2'},expanded:'false',addEventListener(_,fn){rootClick=fn;},getAttribute(){return this.expanded;},setAttribute(_,value){this.expanded=value;}};
const document={querySelector(){return rootToggle;},querySelectorAll(){return extraRows;}};
vm.runInNewContext(SCRIPT,{document});
rootClick();assert.ok(extraRows.every(row=>!row.hidden));assert.equal(rootToggle.expanded,'true');assert.equal(rootToggle.textContent,'收起其余 2 项');
rootClick();assert.ok(extraRows.every(row=>row.hidden));assert.equal(rootToggle.expanded,'false');assert.equal(rootToggle.textContent,'展开其余 2 项');
'''.replace('SCRIPT',json.dumps(script,ensure_ascii=False))
    subprocess.run(['node','-e',check],check=True,capture_output=True,text=True,encoding='utf8')
