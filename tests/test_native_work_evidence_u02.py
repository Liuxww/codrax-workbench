"""U02 raw inputs -> real native execute/checkpoint/reduce, no solver substitutes.

Requires an explicit freshly built candidate containing unit_work_evidence.cpp.
Synthetic traces only. Original causes/counters are checked separately from
the additive investigation-completeness envelope.
"""
from contextlib import nullcontext
import copy
import hashlib
import json
import os
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.configuration import load_configuration
from perfsage.vnext.native_execution import _request
from perfsage.vnext.native_checkpoints import _save_outcome, _load_outcome

ROOT=Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture(scope='module', autouse=True)
def candidate():
    selected=os.environ.get('PERFSAGE_NATIVE_LIBRARY')
    assert selected, 'U02 requires an explicit new candidate, never the default DLL'
    library=Path(selected).resolve()
    build=json.loads(library.with_suffix(library.suffix+'.build.json').read_text(encoding='utf-8'))
    assert digest(library)==build['artifact_sha256']
    assert 'unit_work_evidence.cpp' in {Path(name).name for name in build['sources']}
    assert all(digest(name)==sha for name,sha in build['sources'].items())
    assert native_unit.implementation_identity()==dict(abi=1,artifact_sha256=digest(library))
    yield library
    assert all(digest(name)==sha for name,sha in build['sources'].items())
    assert digest(library)==build['artifact_sha256']


def raw(*, unknown=False, many=0, short=False):
    end='1.009000000' if short else '1.044000000'
    rows=[
        'u02.app-100 (100) [000] .... 1.000000000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=u02.app next_pid=100 next_prio=120',
        'u02.app-100 (100) [000] .... 1.001000000: print: B|100|Choreographer#doFrame 71',
        'u02.app-100 (100) [000] .... 1.001000000: print: B|100|ShaderCompile',
    ]
    if many:
        rows.pop()
        for i in range(many):
            a=1_002_000_000+i*50_000
            rows.extend([
                'u02.app-100 (100) [000] .... %.9f: print: B|100|SameWork'%(a/1e9),
                'u02.app-100 (100) [000] .... %.9f: print: E'%((a+20_000)/1e9),
            ])
    else:
        rows.append('u02.app-100 (100) [000] .... %s: print: E'%end)
    rows.extend([
        'u02.app-100 (100) [000] .... %s: print: E'%end,
        'u02.app-100 (100) [000] .... 1.046000000: sched_switch: prev_comm=u02.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120',
        'idle-0 (0) [000] .... 1.080000000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=idle next_pid=0 next_prio=120',
    ])
    text='\n'.join(rows)+'\n'
    return text.replace('sched_switch:','not_a_scheduler_event:') if unknown else text


def configuration():
    config=load_configuration()
    config['frame_platform']='aosp'
    config['jank_detection']['mode']='frame_duration'
    for name in ('llm','codrax','trace_streamer','trace_conversion','io_conversion'):
        config[name]={'enabled':False}
    return config


def request(directory, *, unknown=False, many=0, short=False, execution=True):
    path=directory/'u02.ftrace'
    path.write_text(raw(unknown=unknown,many=many,short=short),encoding='utf-8')
    source=dict(source_id='u02-source',path=str(path),format='text_ftrace',
        sha256=digest(path),side='target',status='observed')
    if execution:
        source.update(test_case_name='u02-case',test_case_execution_id='execution-1')
    manifest=dict(run_id='u02-run',config=configuration(),sources=[source],metrics=[],local_scopes=[])
    value=_request(manifest,'u02-unit','u02-fingerprint',native_unit.implementation_identity())
    value['input_assets']=[dict(source,cache_directory=str(directory/'facts'))]
    return value


def envelope(outcome):
    analysis=outcome['analysis']
    depth=analysis['analysis_depth_summary']
    work=analysis['work_evidence_summary']
    assert depth['schema']=='analysis-depth-summary/1'
    assert work['schema']=='work-evidence-summary/1'
    assert depth==outcome['receipt']['payload']['analysis_depth_summary']
    assert work==outcome['receipt']['payload']['work_evidence_summary']
    assert depth['additional_queries']==work['additional_queries']==0
    assert work['derived_bytes']<=8*1024*1024
    return depth,work


def test_raw_work_has_source_calls_and_never_promotes_contains_to_dependency(tmp_path):
    outcome=native_unit.execute(request(tmp_path))
    depth,work=envelope(outcome)
    assert outcome['analysis']['findings']
    assert work['segments'] and all(len(row)==14 for row in work['segments'])
    assert any(row[6]>0 for row in work['segments'])
    assert all(row[4]<row[5] for row in work['segments'])
    assert all(edge[-2:]==['contains','not_a_dependency'] for edge in work['contains'])
    assert all(source['content_generation_ref'] is None for source in work['sources'])
    assert all(source['source_generation_ref'] is None for source in work['sources'])
    assert depth['counts']['eligible']==1
    assert depth['counts']['examined']==1
    assert depth['counts']['supported']+depth['counts']['partial']+depth['counts']['unexplained']==1
    original=outcome['analysis']['findings'][0]
    assert depth['scope_records'][0]['diagnosis_refs']==original['decision_ids']
    assert original['primary_conclusion']==original['hypotheses'][0]


@pytest.mark.parametrize('missing',['scheduler','execution'])
def test_missing_facts_or_execution_stay_partial_unknown(tmp_path,missing):
    outcome=native_unit.execute(request(tmp_path,unknown=missing=='scheduler',execution=missing!='execution'))
    depth,work=envelope(outcome)
    assert depth['complete'] is False
    assert depth['counts']['supported']==0
    assert depth['counts']['partial']+depth['counts']['unexplained']+depth['counts']['not_examined']>=1
    if missing=='execution':
        assert work['sources'][0]['physical_execution_ref'] is None
        assert 'physical_execution_identity_unknown' in depth['scope_records'][0]['missing_relations']
    else:
        assert any('scheduler_coverage_incomplete' in row['missing_facts'] for row in depth['scope_records'])


def test_capacity_is_partial_and_same_names_retain_distinct_work_instances(tmp_path):
    outcome=native_unit.execute(request(tmp_path,many=300))
    depth,work=envelope(outcome)
    assert depth['capacity_limited'] and work['capacity_limited']
    assert depth['complete'] is False
    assert len(work['segments'])<=256
    assert len({(row[0],row[1],row[2]) for row in work['segments']})>100
    assert any(row['omitted_work_segments']>0 for row in depth['scope_records'])
    assert len(outcome['analysis']['findings'])==1


def test_measured_normal_population_is_separate_from_explained_anomalies(tmp_path):
    outcome=native_unit.execute(request(tmp_path,short=True))
    depth,work=envelope(outcome)
    assert depth['normal_population']['eligible']==1
    assert depth['normal_population']['examined'] is None
    assert depth['counts']['eligible']==0
    assert not work['segments']


def test_save_readback_and_repeat_reduction_preserve_summary_without_new_analysis(tmp_path):
    value=request(tmp_path)
    outcome=native_unit.execute(value)
    depth,work=envelope(outcome)
    reference=_save_outcome(tmp_path/'receipts',value,outcome,nullcontext,lambda:False)
    saved=_load_outcome(reference)
    assert envelope(saved)==(depth,work)
    reduce_request=dict(schema='native-analysis-unit-reduce/1',receipts=[reference],
        frozen_input=dict(manifest=value['manifest'],kind='trace',analysis_fingerprint=value['analysis_fingerprint'],
            implementation=native_unit.implementation_identity()))
    before=digest(reference['path'])
    first=native_unit.reduce(reduce_request)
    again=native_unit.reduce(copy.deepcopy(reduce_request))
    assert first['analysis_depth_summary']==again['analysis_depth_summary']
    assert first['analysis_depth_summary']['counts']==depth['counts']
    assert first['work_evidence_summary']['storage']=='immutable_unit_receipts'
    assert digest(reference['path'])==before


def test_cancel_cannot_publish_a_complete_work_summary(tmp_path):
    value=request(tmp_path)
    with pytest.raises((native_unit.NativeUnitRejected,RuntimeError),match='cancel'):
        native_unit.execute(value,cancelled=lambda:True)


@pytest.mark.parametrize('mode',['fence-gap','startup'])
def test_console_modes_save_and_resume_native_summaries(tmp_path,mode):
    from perfsage.vnext import tasks
    config=configuration()
    path=tmp_path/'mode.ftrace'
    if mode=='startup':
        path.write_bytes((ROOT/'tests/fixtures/native_parallel/1/startup-aosp.ftrace').read_bytes())
        task=tasks.submit_startup_task(tmp_path/'workspace','u02-startup',[str(path)],configuration=config)
    else:
        path.write_text(raw(),encoding='utf-8')
        rows=[dict(row=1,trace=str(path),application_name='u02.app',platform='aosp',start_ms=1001,end_ms=1044)]
        task=tasks.submit_window_task(tmp_path/'workspace','u02-fence',rows,kind='fence-gap',configuration=config)
    status=tasks.execute_task(tmp_path/'workspace',task['run_id'],defer_retention=True)
    first=json.loads(Path(status['artifacts']['result.json']).read_text(encoding='utf-8'))
    assert first['analysis_depth_summary']['schema']=='analysis-depth-summary/1'
    assert first['work_evidence_summary']['schema']=='work-evidence-summary/1'
    tasks.execute_task(tmp_path/'workspace',task['run_id'],resume=True,defer_retention=True)
    again_status=tasks.task_status(tmp_path/'workspace',task['run_id'])
    again=json.loads(Path(again_status['artifacts']['result.json']).read_text(encoding='utf-8'))
    assert again['analysis_depth_summary']==first['analysis_depth_summary']
    assert again['work_evidence_summary']==first['work_evidence_summary']
    assert first['analysis_depth_summary']['additional_queries']==0
    if mode=='startup':
        assert first['startups'][0]['completion_evidence']=='not_observed'
    else:
        assert first['windows'][0]['frame_decision']['frame_search_status']=='found'
