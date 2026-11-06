"""Frame agent public answers and ordinary saved conclusions."""
import json
import sys
from pathlib import Path

import pytest

from perfsage.vnext import codrax_runner
from perfsage.vnext.native_tools import _native
from test_native_tool_boundary import call, reply,FRAME_PREFIX
from test_native_unit_sources_production import execute,TRACE


def test_agent_root_is_an_ordinary_conclusion_and_survives_patch(tmp_path):
    from perfsage.analysis.model_candidates import llm_candidates
    from perfsage.vnext.legacy_report_adapter import _saved_frame_conclusions
    def configure(config):config['codrax']=dict(enabled=True,analysis_intensity='high',max_delegation_ratio=1)
    outcome=execute(tmp_path,FRAME_PREFIX+TRACE,configure=configure)
    original=outcome['analysis']['findings'][0]['primary_conclusion']
    plan=call('plan',outcome,state={})['plan']
    updated=_native('apply',outcome,lambda:False,plan=plan,replies=reply(plan))
    finding=updated['analysis']['findings'][0]
    assert finding['primary_conclusion']==original
    root=finding['hypotheses'][-1]
    assert root['status']=='supported' and root['causal_claim'] is True
    assert root['impact_duration_ns']==10_000_000
    assert root['causal_qualifier']=='proven'
    assert not llm_candidates(finding)
    causes=_saved_frame_conclusions(finding)
    assert any(row['root_cause']=='shader compile' and row['status']=='supported' for row in causes)
    assert updated['analysis']['codrax']['supported']==1
    again=_native('apply',updated,lambda:False,plan=plan,replies=reply(plan))
    assert again['analysis']['findings'][0]['hypotheses']==finding['hypotheses']


def test_unconfirmed_agent_reply_stays_unknown_without_model_candidates(tmp_path):
    from perfsage.analysis.model_candidates import llm_candidates
    def configure(config):config['codrax']=dict(enabled=True,analysis_intensity='high',max_delegation_ratio=1)
    outcome=execute(tmp_path,FRAME_PREFIX+TRACE,configure=configure)
    plan=call('plan',outcome,state={})['plan']
    response=reply(plan)
    response['codrax'][0]['result']['conclusions'][0]['causal_qualifier']='frame_unproven'
    updated=_native('apply',outcome,lambda:False,plan=plan,replies=response)
    root=updated['analysis']['findings'][0]['hypotheses'][-1]
    assert root['status']=='insufficient' and root['causal_claim'] is False
    assert not llm_candidates(updated['analysis']['findings'][0])
    assert updated['analysis']['codrax']['unknown']==1
    assert updated['analysis']['findings'][0]['codrax']['result']['status']=='unknown'
    from perfsage.vnext.legacy_report_adapter import _saved_frame_conclusions
    causes=_saved_frame_conclusions(updated['analysis']['findings'][0])
    assert 'codrax agent' in causes[0]['evidence_details']
    assert 'shader compile' in causes[0]['evidence_details']
    assert not any(row.get('source')=='codrax_agent' for row in causes)


def test_unconfirmed_wait_groups_survive_full_task_report(tmp_path):
    from perfsage.vnext import tasks
    from perfsage.vnext.configuration import load_configuration
    from perfsage.vnext.result_store import read_result
    from test_vnext_codrax import artifact
    source=tmp_path/'input.ftrace';source.write_text(FRAME_PREFIX+TRACE,encoding='utf-8')
    payload=artifact([dict(category='io_blocking',thread_name='main',description=group,
        causal_qualifier='frame_unproven',evidence=[group+' intervals']) for group in ('first wait','second wait')])
    response=tmp_path/'response.json';response.write_text(json.dumps(payload),encoding='utf-8')
    script=tmp_path/'agent.py'
    script.write_text('import argparse,shutil\nfrom pathlib import Path\n'
        'p=argparse.ArgumentParser();p.add_argument("payload")\n'
        'for name in ("request","htrace","root-causes-out","report-md","log"):p.add_argument("--"+name)\n'
        'a=p.parse_args();shutil.copyfile(a.payload,a.root_causes_out)\n'
        'Path(a.report_md).write_text("# 问题\\nprivate input\\n# 回答\\nagent public analysis <script>unsafe()</script>",encoding="utf-8")\n',encoding='utf-8')
    config=load_configuration();config.update(analysis_intensity='high',frame_platform='aosp',workers=1,history_runs=[])
    config['jank_detection']['mode']='frame_duration';config['trace_streamer']={'enabled':False}
    config['codrax']=dict(enabled=True,semantic_version='unconfirmed-wait-groups/1',timeout_seconds=10,
        executables=[dict(id='fixture',path=sys.executable,args=[str(script),str(response),
            '--request','{request_prompt}','--htrace','{trace_path}','--root-causes-out','{output_json}'])])
    workspace=tmp_path/'task'
    submitted=tasks.submit_trace_task(workspace,'unconfirmed-waits',[str(source)],configuration=config)
    completed=tasks.execute_task(workspace,submitted['run_id'])
    assert completed['status']=='completed'
    result=read_result(completed['artifacts']['analysis.json'])
    target=next(iter(result['findings']))['frame_card']['target']
    assert target['agent_investigation']['status']=='succeeded'
    assert target['agent_investigation']['result_status']=='unknown'
    assert 'agent public analysis <script>unsafe()</script>' in target['agent_investigation']['answer_markdown']
    assert 'private input' not in target['agent_investigation']['answer_markdown']
    assert not target.get('llm_candidates')
    details=target['analysis_results'][0]['evidence_details']
    assert 'first wait' in details and 'second wait' in details
    assert details.count('codrax agent 调查记录')==2


def test_official_cli_cannot_reuse_stale_public_answer(tmp_path):
    source=tmp_path/'input.ftrace'
    source.write_text('app-1 (1) [000] .... 1.000000000: print: C|1|value|1\n')
    directory=tmp_path/'run'/'frame';directory.mkdir(parents=True)
    answer=directory/'agent-answer.md';answer.write_text('stale answer')
    script=tmp_path/'agent.py'
    script.write_text('import argparse,json\nfrom pathlib import Path\n'
        'p=argparse.ArgumentParser()\n'
        'for name in ("request","htrace","root-causes-out","report-md"):p.add_argument("--"+name)\n'
        'a=p.parse_args()\n'
        'Path(a.root_causes_out).write_text(json.dumps({"artifact_schema_version":1,"status":"unavailable"}))\n')
    request=dict(observation_id='frame',trace=dict(path=str(source)),
        frame=dict(thread_id=1,start_time_us=1_000_000,end_time_us=1_100_000),metric={},preliminary={})
    endpoint=dict(id='test',path=sys.executable,args=[str(script),'--request','{request_prompt}',
        '--htrace','{trace_path}','--root-causes-out','{output_json}'])
    with pytest.raises(ValueError,match='public answer missing'):
        codrax_runner._execute(endpoint,tmp_path/'run',request,10)
    assert not answer.exists()
    assert (directory/'agent.stdout.log').is_file()
    assert (directory/'agent.stderr.log').is_file()
