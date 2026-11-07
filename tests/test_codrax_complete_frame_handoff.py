"""Complete frame facts reach both native tool admission and the agent process."""
import json
import sys

import pytest

from perfsage import native_unit
from perfsage.vnext import codrax_runner, native_tools
from perfsage.vnext.codrax_context import FRAME_INPUT_GUIDE, SCHEMA
from test_native_frame_joint_analysis import execute, joint_supply_trace, selected


@pytest.mark.parametrize('json_only', [False, True])
def test_complete_joint_frame_reaches_process_without_clipping(tmp_path, json_only):
    path=joint_supply_trace(tmp_path/'joint.ftrace',short_wait=True)
    analysis,manifest,_=execute(tmp_path,path)
    finding=selected(analysis)
    # Transport probes intentionally exceed every former nesting/text/list cap.
    deep={'text':'完整证据'*2000,'values':list(range(40))}
    for _ in range(9):deep={'nested':deep}
    finding['transport_probe']={str(i):deep for i in range(25)}
    finding['hypotheses'][0]['reason']='完整原因'*10000
    expected=tmp_path/'expected.json'
    expected.write_text(json.dumps(finding,ensure_ascii=False),encoding='utf-8')
    before=expected.read_bytes()
    agent=tmp_path/'agent.py'
    agent.write_text('''import argparse,json
from pathlib import Path
p=argparse.ArgumentParser()
for name in ('expected','request','request-json','htrace','root-causes-out','log','report-md'):
    p.add_argument('--'+name)
a=p.parse_args()
saved=json.loads(Path(a.log or a.request_json).read_text(encoding='utf-8'))
expected=json.loads(Path(a.expected).read_text(encoding='utf-8'))
assert saved['preanalysis']['schema']=='perfsage-preanalysis/2'
assert saved['preanalysis']['finding']==expected
f=saved['preanalysis']['finding']
assert {r['thread_id'] for r in f['frame_analysis']['participants']}=={100,101}
assert f['frame_components'] and f['frame_analysis']['candidate_audit']
assert f['frame_analysis']['supply']['wall_clock_benefit_ns'] is None
assert saved['preliminary']['reason']==expected['hypotheses'][0]['reason']
for text in ('[start,end)','_ns/_us/_ms/_seconds','cumulative_cpu_work','delegated_sleep_ranges'):
    assert text in saved['input_guide']
if a.request:
    assert len(a.request)<8000 and 'log_query' in a.request
    assert '完整原因'*10000 not in a.request
    assert saved['input_delivery']=='attached_request_log'
if a.report_md:Path(a.report_md).write_text('# 回答\\nfixture reviewed complete frame',encoding='utf-8')
Path(a.root_causes_out).write_text(json.dumps({'artifact_schema_version':1,'status':'unavailable'}))
''',encoding='utf-8')
    args=[str(agent),'--expected',str(expected),'--htrace','{trace_path}',
          '--root-causes-out','{output_json}']
    args+=['--request-json','{request_json}'] if json_only else ['--request','{request_prompt}']
    request=codrax_runner._request(finding,manifest['sources'][0])
    result=codrax_runner._execute(dict(id='fixture',path=sys.executable,args=args),
        tmp_path/'run',request,20)
    assert result['result']['status']=='unknown'
    saved=json.loads((tmp_path/'run'/finding['observation_id']/'request.json').read_text(encoding='utf-8'))
    assert saved['preanalysis']['finding']==finding
    assert saved['input_guide']==FRAME_INPUT_GUIDE
    assert expected.read_bytes()==before
    assert json.loads(before)==finding


def test_owned_and_dictionary_tool_plans_keep_complete_joint_frame(tmp_path):
    from test_native_result_stream import without_probe_timings
    path=joint_supply_trace(tmp_path/'owned.ftrace',short_wait=True)
    _,_,request=execute(tmp_path,path)
    config=request['manifest']['config']
    config['analysis_intensity']='high'
    config['codrax'].update(enabled=True,analysis_intensity='high')
    original=native_unit.execute(request)
    with native_unit.execute_owned(request) as owned:
        findings={f['observation_id']:f for f in original['analysis']['findings']}
        actual=native_tools._native('plan',owned,lambda:False,state={})
        dictionary=native_tools._native('plan',original,lambda:False,state={})
        assert actual['state']==dictionary['state']
        assert actual['plan']['plan_identity']==dictionary['plan']['plan_identity']
        linked=[]
        for plan in (actual['plan'],dictionary['plan']):
            for item in plan['codrax']:
                context=item['request']['preanalysis']
                assert context['schema']==SCHEMA
                assert without_probe_timings(context['finding'])==without_probe_timings(findings[item['id']])
                if context['finding'].get('frame_analysis'):
                    linked.append(item['id'])
                    assert context['finding']['frame_components']
                    assert len(context['finding']['frame_analysis']['participants'])==2
        assert linked


def test_old_owned_result_only_payload_is_rejected(monkeypatch):
    from perfsage.vnext.tool_transport import restore_preanalysis
    class OldOwned:
        pass
    monkeypatch.setattr(native_unit,'NativeOwnedOutcome',OldOwned)
    planned=dict(plan=dict(codrax=[dict(id='frame',request=dict(preanalysis=dict(states_ns={})))]))
    with pytest.raises(native_unit.NativeUnitRejected,match='rebuild the paired native library'):
        restore_preanalysis(OldOwned(),planned)
