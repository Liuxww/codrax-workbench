"""High intensity routes every discovered frame through the production native tool pipeline."""
import json
from pathlib import Path
import re
import sys

import pytest

from perfsage.vnext import tasks
from perfsage.vnext.result_store import read_result
from test_native_unit_sources_production import TRACE,execute
from test_native_tool_boundary import call
from test_workbench_execution import explicit_configuration


def frames(count):
    return ''.join(re.sub(r'(\d+\.\d+)(:)',lambda m:'%.9f:'%(float(m[1])+index*2),TRACE)
                   for index in range(count))


def test_high_native_admission_includes_already_explained_frames_and_replays(tmp_path):
    def configure(config):
        config['codrax']=dict(enabled=True,analysis_intensity='high',max_delegation_ratio=1)
    outcome=execute(tmp_path,frames(5),configure=configure)
    findings=outcome['analysis']['findings']
    assert len(findings)==5
    assert outcome['receipt']['payload']['candidate_facts']['policy_version']=='all-frames-delegation-eligibility/1'
    assert all(row['primary_conclusion']['function']=='ShaderCompile' for row in findings)
    oracle=tmp_path/'native-only';oracle.mkdir()
    deterministic=execute(oracle,frames(5))
    assert [row['primary_conclusion'] for row in findings]==[
        row['primary_conclusion'] for row in deterministic['analysis']['findings']]
    planned=call('plan',outcome,state={})
    assert {item['id'] for item in planned['plan']['codrax']}=={row['observation_id'] for row in findings}
    assert all(row['audit']['reason']=='high_intensity_all_frames' for row in outcome['receipt']['payload']['candidate_facts']['records'])
    assert call('plan',outcome,state=planned['state'])['state']==planned['state']


def test_high_frame_failure_does_not_skip_remaining_frames(tmp_path,monkeypatch):
    from perfsage.vnext.native_tools import ToolSession
    from perfsage.vnext import codrax_runner
    def configure(config):config['codrax']=dict(enabled=True,analysis_intensity='high',max_delegation_ratio=1)
    outcome=execute(tmp_path,frames(3),configure=configure)
    roots=[row['primary_conclusion'] for row in outcome['analysis']['findings']]
    calls=[]
    def invoke(endpoint,directory,request,*args):
        calls.append(request['observation_id'])
        if len(calls)==1:raise TimeoutError('fixture timeout')
        return dict(result=dict(status='unknown',conclusions=[]))
    monkeypatch.setattr(codrax_runner,'_execute',invoke)
    updated=ToolSession(tmp_path/'transport',codrax=dict(executables=[dict(id='fixture',path='unused')],timeout_seconds=1),
        io_conversion={},cancelled=lambda:False).run(0,outcome,[])
    assert len(calls)==3 and len(set(calls))==3
    assert updated['analysis']['codrax']['submitted']==3
    assert updated['analysis']['codrax']['failed']==1
    assert [row['primary_conclusion'] for row in updated['analysis']['findings']]==roots


def test_medium_native_admission_only_unresolved_frames_without_sampling(tmp_path):
    unknown=re.sub(r'(\d+\.\d+)(:)',lambda m:'%.9f:'%(float(m[1])+10),
        frames(3).replace('sched_switch:','unused_event:'))
    def configure(config):config['codrax']=dict(enabled=True,analysis_intensity='medium',max_delegation_ratio=1)
    outcome=execute(tmp_path,frames(3)+unknown,configure=configure)
    findings=outcome['analysis']['findings']
    assert len(findings)==6
    expected={row['observation_id'] for row in findings if row['start_ns']>=11_000_000_000}
    assert len(expected)==3
    planned=call('plan',outcome,state={})
    assert {item['id'] for item in planned['plan']['codrax']}==expected
    facts=outcome['receipt']['payload']['candidate_facts']
    assert facts['policy_version']=='unresolved-frames-delegation-eligibility/1'
    assert sum(row['audit']['reason']=='deterministic_root_confirmed' for row in facts['records'])==3


@pytest.mark.parametrize('level,unresolved,expected',[
    ('low',False,0),('low',True,0),('medium',False,None),('medium',True,6),('high',False,6),('high',True,6)])
@pytest.mark.parametrize('version',[False,True])
def test_task_facade_runs_cli_for_every_target_and_baseline_frame(tmp_path,monkeypatch,level,unresolved,expected,version):
    from perfsage.vnext import summary_llm
    summaries=[]
    async def summary(endpoint,*args):
        summaries.append(endpoint['model'])
        return dict(summary='VERSION_SUMMARY_RESULT',highlights=[],issues=[],other_issues='',limitations=''),{}
    monkeypatch.setattr(summary_llm,'_request',summary)
    text=frames(3)
    if unresolved:text=text.replace('sched_switch:','unused_event:')
    trace=tmp_path/'target.ftrace';trace.write_text(text,encoding='utf-8')
    baseline=tmp_path/'baseline.ftrace';baseline.write_bytes(trace.read_bytes())
    counter=tmp_path/'calls.jsonl';script=tmp_path/'agent.py'
    script.write_text('''import argparse,json
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--request-json');p.add_argument('--root-causes-out');p.add_argument('--htrace');p.add_argument('--counter');p.add_argument('--request');p.add_argument('--log');p.add_argument('--report-html');p.add_argument('--report-md');p.add_argument('--mode')
a=p.parse_args();request=json.loads(Path(a.request_json).read_text(encoding='utf-8'))
if a.report_html:
 assert request['analysis_task']=='version_jank_summary' and not a.log and a.mode=='code'
 assert Path(request['evidence_path']).is_file() and request['evidence_path'] in a.request
 assert not a.htrace and not a.root_causes_out
 c=Path(a.counter).with_suffix('.summary');c.write_text(str(int(c.read_text())+1) if c.exists() else '1')
 Path(a.report_html).write_text('<h1>问题</h1><pre>PRIVATE_REQUEST</pre><h1>回答</h1><p>VERSION_SUMMARY_RESULT</p>',encoding='utf-8')
 Path(a.report_md).write_text('# 问题\\nPRIVATE_REQUEST\\n# 回答\\nVERSION_SUMMARY_RESULT',encoding='utf-8')
 raise SystemExit(0)
assert Path(a.htrace).is_file()
assert request['frame']['start_time_us']<request['frame']['end_time_us']
with Path(a.counter).open('a',encoding='utf-8') as stream:stream.write(json.dumps(dict(id=request['observation_id'],side=request['trace']['side']))+'\\n')
cause=dict(rank=1,category='compute_supply_shortage',impact_seconds=.01,impact_caliber='window_projection',causal_qualifier='frame_unproven',summary='AGENT_HIGH_CANDIDATE',description='AGENT_HIGH_CANDIDATE',evidence=['fixture evidence'])
Path(a.root_causes_out).write_text(json.dumps(dict(artifact_schema_version=1,status='available',trace_root_causes=dict(schema_version=2,root_causes=[cause]))),encoding='utf-8')
''',encoding='utf-8')
    config=explicit_configuration();config.update(analysis_intensity=level,frame_platform='aosp',workers=1)
    if version:config['report_summary_scope']='version'
    config['codrax']=dict(enabled=False,semantic_version='fixture-high-frames/1',timeout_seconds=10,
        executables=[dict(id='fixture',path=sys.executable,args=[str(script),'--request-json','{request_json}',
            '--root-causes-out','{output_json}','--htrace','{trace_path}','--counter',str(counter)])])
    workspace=tmp_path/'engine'
    submitted=tasks.submit_trace_task(workspace,'all-frames', [str(trace)],baseline=[str(baseline)],configuration=config)
    completed=tasks.execute_task(workspace,submitted['run_id'],summary_model=dict(enabled=True,
        endpoints=[dict(id='console',url='https://model.invalid/chat/completions',model='console')]))
    assert completed['status']=='completed',completed
    calls=[json.loads(line) for line in counter.read_text('utf-8').splitlines()] if counter.exists() else []
    result=read_result(completed['artifacts']['analysis.json'])
    if version:
        assert summaries==[] and not counter.with_suffix('.summary').exists()
        assert result['overview']['agent_version_summary']['status']=='succeeded'
        assert result['overview']['agent_version_summary']['transport']=='operation_results'
        assert '暂无可拼接的操作总结' in Path(completed['artifacts']['report.html']).read_text(encoding='utf-8')
        assert 'PRIVATE_REQUEST' not in result['overview']['agent_version_summary']['html']
    else:
        assert not counter.with_suffix('.summary').exists()
        assert 'agent_version_summary' not in result['overview']
    if expected is None:
        unresolved_ids={row['observation_id'] for row in result['findings'] if
            row['frame_card']['target']['analysis_results'][0]['root_cause_id']=='unknown' or
            row['frame_card']['target']['analysis_results'][0].get('status')!='supported'}
        assert {row['id'] for row in calls}==unresolved_ids
        expected=len(unresolved_ids)
    assert len(calls)==expected
    if expected:
        assert len({row['id'] for row in calls})==expected
        assert {row['side'] for row in calls}==({'target'} if level=='medium' and not unresolved else {'target','baseline'})
        if level=='medium':
            for row in result['findings']:
                card=row['frame_card']['target'];primary=card['analysis_results'][0]
                assert bool(card.get('agent_investigation'))==(primary['root_cause_id']=='unknown' or primary.get('status')!='supported')
        investigated=[row for row in result['findings'] if row['frame_card']['target'].get('agent_investigation')]
        assert len(investigated)==(expected if level=='medium' and not unresolved else 3)
        assert all(row['frame_card']['target']['agent_investigation']['status']=='succeeded' for row in investigated)
        assert all(row['frame_card']['target']['llm_candidates'][0]['conclusion']=='AGENT_HIGH_CANDIDATE' for row in investigated)
        assert all(row['frame_card']['target']['analysis_results'][0]['root_cause']!='AGENT_HIGH_CANDIDATE' for row in result['findings'])
        html=Path(completed['artifacts']['report.html']).read_text(encoding='utf-8')
        assert 'agent_investigation' in html and 'codrax agent' in html
        tasks.execute_task(workspace,submitted['run_id'],resume=True)
        assert len(counter.read_text('utf-8').splitlines())==expected
        if version:assert summaries==[]
