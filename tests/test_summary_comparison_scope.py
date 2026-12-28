import base64
import json
import re
from pathlib import Path

import pytest

from perfsage.vnext.summary_comparison_scope import select_scope, MISSING
from perfsage.vnext import summary_codrax, summary_agent
from perfsage.vnext.importer import digest


def data(tmp_path):
    sources=[]
    for sid,side,execution in [('t','target','shared'),('b','baseline','shared'),('x','target','extra')]:
        path=tmp_path/(sid+'.ftrace');path.write_text('trace','utf8')
        sources.append(dict(source_id=sid,side=side,path=str(path),format='text_ftrace',sha256=sid,
            test_case_name='Case',test_case_execution_id=execution))
    op=dict(operation_id='op',app_name='App',test_scene_name='Case',atom_scene_operation='click',target_count=2,baseline_count=1,frame_count_delta=1)
    def row(sid,side,identity,index=1):
        return dict(observation_id=identity,source_id=sid,side=side,operation_id='op',operation='click',test_case='Case',
            thread_id=1,start_ns=index*100000+10000,end_ns=index*100000+20000,count=1,metric_kind='jank',conclusions=[],
            scope=dict(operation_index=index,operation_start_us=index*100,operation_end_us=index*100+90))
    return op,sources,[row('t','target','t1'),row('b','baseline','b1'),row('x','target','x1')],row


def test_partial_comparison_partitions_and_bounds_do_not_borrow_extra_execution(tmp_path):
    op,sources,rows,row=data(tmp_path)
    rows.append(row('t','target','t2',2))
    scope=select_scope([op],rows,sources,[],lambda:None)
    assert {r['observation_id'] for r in scope['rows']}=={'t1','b1'}
    assert {s['source_id'] for s in scope['sources']}=={'t','b'}
    assert scope['windows']['t']=={(100000,190000)}
    part=scope['public']['partitions'][0]
    assert part['matched']==dict(operation_executions=1,target_frames=1,baseline_frames=1,frame_delta=0)
    assert part['unmatched']['target_frames']==2
    assert {e['execution_id'] for e in part['unmatched']['executions']}=={'extra','shared'}


def test_trailing_whitespace_unifies_saved_keys_counts_and_catalog(tmp_path):
    from perfsage.vnext.operation_count_projection import operation_comparison
    from perfsage.vnext.finding_evidence import operation_key as evidence_key
    from perfsage.vnext.target_admission import operation_key

    op,sources,rows,_=data(tmp_path)
    for row,suffix in zip(rows, ['\n',' \t\r\n','']):
        row['scope'].update(application='App',test_case_name='Case',operation_name='click'+suffix)
    catalog=dict(source_id='b',test_case_name='Case',test_case_execution_id='shared',
                 operation_name='click\r',operation_index=1,time_domain='trace',start_us=100,end_us=190)
    assert operation_key(dict(catalog,operation_name=' \t\n')) is None
    assert evidence_key(op)==evidence_key(dict(op,atom_scene_operation='click\n'))
    for population,records in [(rows,[]),([rows[0],rows[2]],[catalog])]:
        result=select_scope([op],population,sources,records,lambda:None)
        assert result['allowed_keys']=={'op':{('Case','shared','1','click')}}
        assert set(result['windows'])=={'t','b'}
    group,=operation_comparison(rows,2,1)['rows']
    assert (group['atom_scene_operation'],group['target_count'],group['baseline_count'])==('click',2,1)


@pytest.mark.parametrize('change',['execution','operation','index','missing_file'])
def test_same_name_or_same_source_does_not_authorize_noncorresponding_operation(tmp_path,change):
    op,sources,rows,_=data(tmp_path);rows=rows[:2]
    if change=='execution':sources[1]['test_case_execution_id']='other'
    elif change=='operation':rows[1]['scope']['operation_name']='scroll'
    elif change=='index':rows[1]['scope']['operation_index']=2
    else:Path(sources[1]['path']).unlink()
    scope=select_scope([op],rows,sources,[],lambda:None)
    assert not scope['public']['has_corresponding_trace'] and not scope['sources']
    assert scope['public']['partitions'][0]['unmatched']['target_frames']==1


def test_zero_jank_baseline_is_available_via_exact_catalog_or_native_reference(tmp_path):
    op,sources,rows,_=data(tmp_path);rows=rows[:1]
    catalog=[dict(source_id='b',test_case_name='Case',test_case_execution_id='shared',operation_name='click',
        operation_index=1,time_domain='trace',start_us=100,end_us=190)]
    scope=select_scope([op],rows,sources,catalog,lambda:None)
    assert scope['public']['has_corresponding_trace']
    assert scope['public']['partitions'][0]['matched']['baseline_frames']==0
    rows[0].update(comparison=dict(matched=True),baseline=dict(source_id='b',start_ns=110000,end_ns=120000,count=0,frame_status='normal'))
    scope=select_scope([op],rows,sources,[],lambda:None)
    assert scope['public']['has_corresponding_trace'] and scope['windows']['b']=={(110000,120000)}
    rows[0]['baseline']['scope']=dict(operation_index=2,operation_name='click')
    assert not select_scope([op],rows,sources,[],lambda:None)['public']['has_corresponding_trace']


def owner(tmp_path,op,sources,rows):
    executable=tmp_path/'agent.exe';executable.write_bytes(b'fixture')
    facts=tmp_path/'facts.jsonl'
    facts.write_text('\n'.join(json.dumps(r) for r in [dict(record_kind='header'),*rows])+'\n','utf8')
    manifest=dict(config=dict(codrax=dict(semantic_version='test',executables=[dict(path=str(executable))])),sources=sources)
    return summary_codrax.CodraxSummaryInvestigations(tmp_path,manifest,facts,[op],sources,lambda:False),facts


def test_no_correspondence_renders_fixed_notice_without_export_or_any_llm(tmp_path,monkeypatch):
    op,sources,rows,_=data(tmp_path);sources[1]['test_case_execution_id']='other'
    investigation,facts=owner(tmp_path,op,sources,rows)
    def forbidden(*args,**kwargs):raise AssertionError('no export or LLM permitted')
    monkeypatch.setattr(investigation,'_text',forbidden)
    monkeypatch.setattr('perfsage.vnext.agent_report.invoke_report',forbidden)
    monkeypatch.setattr(summary_agent,'run_agent',forbidden)
    packet=dict(analysis_task='operation_degradation_comparison',operation=op,evidence_path=str(facts),
        input_sha256=digest(facts),input_bytes=facts.stat().st_size,input_record_count=4)
    try:
        report=summary_agent.invoke_summary(None,tmp_path,packet,30,lambda:False,task_name='missing',investigations=investigation)
        assert report['agent_status']=='not_applicable' and report['codrax_investigations']==[]
        assert report['synthesis_status']=='complete'
        assert MISSING in Path(report['html_path']).read_text('utf8') and MISSING in Path(report['markdown_path']).read_text('utf8')
        for kind in ('html_path','markdown_path'):
            text=Path(report[kind]).read_text('utf8')
            assert '未调用 LLM' not in text and '进入 agent' not in text
        result=investigation.investigate_version([], 'version',lambda:None,30)
        assert result['status']=='not_applicable'
    finally:investigation.close()


def test_mixed_handoff_excludes_unpaired_facts_paths_and_keeps_separate_report(tmp_path,monkeypatch):
    op,sources,rows,row=data(tmp_path);rows.append(row('t','target','t2',2))
    from perfsage.vnext.summary_statistics import cause_ref, root_group_ref
    for item in rows:
        cause=dict(root_cause='layout',root_cause_id='function_load',function='layout',impact_duration_ns=10)
        cause.update(root_cause_ref=cause_ref(cause),root_group_ref=root_group_ref(cause))
        item['conclusions']=[cause]
    investigation,facts=owner(tmp_path,op,sources,rows);calls=[];exports=[]
    def export(source,path,start,end,**kwargs):
        exports.append((source['source_id'],start,end));path.write_text('scoped text','utf8')
        return dict(start_ns=start,end_ns=end,complete=True)
    def invoke(endpoint,directory,packet,*args,**kwargs):
        calls.append(packet)
        assert {t['source_id'] for t in packet['traces']}=={'t','b'}
        assert not any('full_text_path' in t for t in packet['traces'])
        assert packet['operations'][0]['target_count']==1 and packet['operations'][0]['baseline_count']==1
        saved=[json.loads(line) for line in Path(packet['evidence_path']).read_text('utf8').splitlines()][1:]
        assert {r['observation_id'] for r in saved}=={'t1','b1'}
        roots=Path(packet['root_comparisons_path']).read_text('utf8')
        root=json.loads(roots)
        assert root['target']['affected_frames']==root['baseline']['affected_frames']==1
        evidence=[json.loads(line) for line in Path(packet['root_evidence_path']).read_text('utf8').splitlines()]
        assert {e['observation_id'] for e in evidence if e.get('record_kind')=='root_evidence'}=={'t1','b1'}
        assert '"t2"' not in roots and '"x1"' not in roots
        assert str(sources[2]['path']) not in json.dumps(packet)
        raw=directory/'report.html';raw.write_bytes(b'<p>paired scope original</p>')
        return dict(html_path=str(raw),html_sha256=digest(raw),markdown_path=None,markdown_sha256=None)
    monkeypatch.setattr(summary_codrax,'export_window',export)
    monkeypatch.setattr('perfsage.vnext.agent_report.invoke_report',invoke)
    packet=dict(analysis_task='operation_degradation_comparison',operation=op,evidence_path=str(facts),
        input_sha256=digest(facts),input_bytes=facts.stat().st_size,input_record_count=5)
    try:
        report=summary_agent.invoke_summary(None,tmp_path,packet,30,lambda:False,task_name='mixed',investigations=investigation)
        html=Path(report['html_path']).read_text('utf8')
        assert len(calls)==1 and len(exports)==2
        assert '有对应 Trace 的部分' in html and '无对应 Trace 的部分' in html and MISSING in html
        assert html.count('<p>paired scope original</p>')==1
        assert '<iframe' not in html
        assert report['display_answer']['totals']['target_frames']==2
        old=dict(status='succeeded',investigation_id='legacy',report=dict(html_path=str(tmp_path/'forbidden-old-full-report.html')))
        result=investigation.investigate_version([dict(codrax_investigations=[old,*report['codrax_investigations']])],
            'version',lambda:None,30)
        assert result['status']=='succeeded' and len(calls)==2 and len(exports)==2
        navigation=Path(calls[-1]['navigation_path']).read_text('utf8')
        assert 'forbidden-old-full-report' not in navigation and '"unmatched"' not in navigation
    finally:investigation.close()
