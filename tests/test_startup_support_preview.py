from copy import deepcopy
import json,os,subprocess
from pathlib import Path
from perfsage.startup_native_report import project
from test_native_startup_report_contract import saved_result


def result_with_saved_calls():
    result=saved_result();finding=result['findings'][0]
    finding['primary_conclusion'].update(function='makeApplication',function_detail=dict(name='makeApplication',calls=1))
    finding['functions']=[dict(name='makeApplication',thread_id=7,source_call_ids=[55])]
    facts=finding['frame_trace_window'];origin=facts['start_ns']
    def event(identity,name,a,b,**extra):
        return dict(id=identity,name=name,start_ns=origin+a,end_ns=origin+b,duration_ns=b-a,**extra)
    facts['tracks']=[dict(thread_key='7',thread_id=7,thread_name='main',kind='state',events=[event('state:7','running',0,200_000_000)]),
        dict(thread_key='7',thread_id=7,thread_name='main',kind='slice',events=[event('function:54','ActivityThreadMain',0,200_000_000,depth=0),
            event('function:55','makeApplication',20_000_000,120_000_000,depth=1,parent_event_id='function:54')]),
        dict(thread_key='9',thread_id=9,thread_name='unrelated-service',kind='state',events=[event('state:9','running',0,200_000_000)])]
    facts['relations']=[dict(id='context-wake',kind='wakeup',source_thread='9',target_thread='7',source_ns=origin+120_000_000,target_ns=origin+120_000_000)]
    return result


def test_native_projection_adds_only_display_profile_and_keeps_saved_input(tmp_path):
    result=result_with_saved_calls();before=deepcopy(result)
    row=project(result)['startups'][0];view=row['trace_view']
    assert result==before
    assert view['source_kind']=='vnext_frame_facts'
    assert view['preview_profile']=='startup_support_evidence/1'
    assert view['evidence_events']==[dict(id='function:55',label='makeApplication 调用区间')]
    assert len(view['tracks'])==3 and len(view['relations'])==1
    assert view['start_ns']==1_000_000_000
    payload=tmp_path/'view.json';payload.write_text(json.dumps(view),encoding='utf8')
    module=Path(__file__).resolve().parents[1]/'static/frame_trace_evidence.js'
    script="const fs=require('fs');require(process.argv[1]);const v=JSON.parse(fs.readFileSync(process.argv[2]));const a=PerfSageFrameTraceEvidence;const f=a.conclusionFocus(v);const h=a.render({trace_evidence:{startup:true,target:v}});console.log(JSON.stringify({threads:[...new Set(f.tracks.map(t=>t.thread_key))],calls:f.tracks.filter(t=>t.kind==='slice').flatMap(t=>t.events.map(e=>[e.id,e.parent_event_id,e.start_ms])),arrows:(h.match(/marker-end=/g)||[]).length,call:h.includes('makeApplication'),other:h.includes('unrelated-service')}));"
    output=json.loads(subprocess.check_output([os.environ.get('PERFSAGE_TEST_NODE','node'),'-e',script,str(module),str(payload)],text=True))
    assert output['threads']==['7'] and output['call'] and not output['other'] and output['arrows']==0
    assert output['calls']==[['function:54',None,0],['function:55','function:54',20]]


def test_absent_supported_cost_does_not_promote_a_conclusion():
    result=result_with_saved_calls();result['findings'][0]['primary_conclusion']['status']='insufficient'
    row=project(result)['startups'][0]
    assert not row['startup_causes']
    assert row['analysis_diagnostics']['status']=='insufficient'
    assert row['trace_view']['preview_profile']=='startup_support_evidence/1'


def test_thread_high_load_marks_only_saved_running_overlap():
    result=result_with_saved_calls()
    finding=result['findings'][0]
    finding['frame_trace_window']['source_id']=finding['source_id']
    verdict=finding['primary_conclusion']
    verdict.update(mechanism='thread_high_load',function=None,function_detail=None,title='LZXXXX高负载',
                   evidence_kind='observed_thread_running_without_work_calls')
    origin=finding['start_ns']
    finding['native_frame_work_facts']=dict(resource_context=dict(target_running_intervals=[
        dict(thread_id=7,start_ns=origin+20_000_000,end_ns=origin+80_000_000),
        dict(thread_id=9,start_ns=origin+80_000_000,end_ns=origin+120_000_000)]))
    view=project(result)['startups'][0]['trace_view']
    marks=view['focus_regions'][0]['evidence_events']
    assert [(mark['id'],mark['ranges']) for mark in marks]==[
        ('state:7',[dict(start_ms=20,end_ms=80)])]
    assert view['evidence_causes']==[dict(rank=1,title='LZXXXX高负载')]
    module=Path(__file__).resolve().parents[1]/'static/frame_trace_evidence.js'
    script=("require(process.argv[1]);const target=JSON.parse(require('fs').readFileSync(0,'utf8'));"
            "process.stdout.write(PerfSageFrameTraceEvidence.render({trace_evidence:{startup:true,target}}));")
    html=subprocess.check_output([os.environ.get('PERFSAGE_TEST_NODE','node'),'-e',script,str(module)],
                                 input=json.dumps(view),encoding='utf-8')
    assert 'data-frame-trace-evidence-range="state:7"' in html
    assert 'data-frame-trace-evidence-range="state:9"' not in html

    finding['frame_trace_window']['tracks'].pop(0)
    view=project(result)['startups'][0]['trace_view']
    assert not view['focus_regions'][0]['evidence_events']
    assert view['evidence_causes'][0]['unlocated']
