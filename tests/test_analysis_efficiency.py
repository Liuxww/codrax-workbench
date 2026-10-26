"""Keep root semantics while avoiding unrelated display and repeated work."""
from contextlib import nullcontext
from copy import deepcopy
import json

import pytest

from perfsage import native_unit
from perfsage.vnext.native_supplementary_projection import append_native_investigation_evidence
from perfsage.vnext.result_store import ResultReader, read_result, write_result


def test_rejected_frame_wait_does_not_explain_supported_measure():
    first = dict(root_cause='measure高负载', root_cause_id='function_load',
                 status='supported', evidence='measure Running 73.085 ms')
    rejected = dict(root_cause_id='bufferqueue_wait', blocking_status='dependency_observed',
                    evidence='unrelated render wait', impact_admission='below_threshold',
                    impact_duration_ns=2038000, impact_threshold_ns=28800000)
    finding = dict(native_frame_explanation_evidence=[rejected])
    before = deepcopy(finding)
    assert append_native_investigation_evidence([first], finding) == [first]
    assert finding == before


def test_repeated_dependency_storage_preserves_scopes_and_independent_mutation(tmp_path):
    worker = dict(thread_id=202, start_ns=10, end_ns=20,
                  evidence_refs=['trace'], result={'name': 'worker' * 1000})
    sleep = dict(blocker_ranking=[worker], segments=[dict(worker, kind='sleep')])
    finding = dict(observation_id='frame', sleep_investigation=deepcopy(sleep),
                   wait_chain=deepcopy(sleep), result={'sleep_investigation':deepcopy(sleep)})
    value = dict(findings=[finding])
    path = tmp_path / 'analysis.json'
    write_result(path, value)
    assert read_result(path) == value
    assert list(ResultReader(path).iter_findings()) == [finding]
    scopes = list(ResultReader(path).iter_scope_descriptors())
    assert sum(row.get('thread_id') == 202 for row in scopes) == 6
    assert path.stat().st_size < len(json.dumps(value).encode()) / 2
    restored = read_result(path)
    restored['findings'][0]['wait_chain']['blocker_ranking'][0]['result']['name'] = 'changed'
    assert restored['findings'][0]['sleep_investigation'] == sleep
    assert value['findings'][0] == finding


@pytest.mark.parametrize('baseline', [False, True])
@pytest.mark.parametrize('split_units', [False, True])
def test_deferred_native_trace_projection_matches_complete_local_projection(tmp_path, baseline, split_units):
    from test_native_window_direct import request, reduce_request
    from perfsage.vnext.native_checkpoints import _save_outcome
    from test_checkpoint_subtrees import without_computation_stopwatch
    data = request(tmp_path / 'input', baseline=baseline)
    data.update(kind='trace', rows=[])
    data['manifest'].pop('window_rows', None)
    requests = [data]
    if split_units:
        requests = []
        for source in data['manifest']['sources']:
            local = deepcopy(data)
            local['unit_identity'] = 'unit-'+source['source_id']
            local['manifest']['sources'] = [source]
            local['input_assets'] = [row for row in data['input_assets'] if row['source_id'] == source['source_id']]
            requests.append(local)
    results = []
    for deferred in (False, True):
        references = []
        for local in requests:
            req = dict(local, defer_frame_explanations=deferred)
            outcome = native_unit.execute(req)
            references.append(_save_outcome(tmp_path / str(int(deferred)), req, outcome, nullcontext, lambda:False))
        reduce = reduce_request(data, references)
        reduce['frozen_input']['kind'] = 'trace'
        results.append(without_computation_stopwatch(native_unit.reduce(reduce)))
    def differences(a, b, path=''):
        if type(a) is not type(b):return [(path, str(a)[:90], str(b)[:90])]
        if isinstance(a, dict):
            # Each variant deliberately commits a different checkpoint. The
            # native reducer has already verified its bytes and digest.
            ignored = {'path','sha256'} if a.get('schema') == b.get('schema') == 'native-analysis-unit-reference/1' else set()
            return [item for key in sorted(a.keys() | b.keys())
                    if key not in ignored
                    for item in differences(a.get(key), b.get(key), path+'/'+key)]
        if isinstance(a, list):
            if len(a) != len(b):return [(path+'/length',len(a),len(b))]
            return [item for i,(x,y) in enumerate(zip(a,b)) for item in differences(x,y,path+'/'+str(i))]
        return [] if a == b else [(path,a,b)]
    assert not (changed := differences(*results)), changed[:25]


@pytest.mark.parametrize('kind,value', [('startup', True), ('fence-gap', False), ('trace', 'yes')])
def test_deferred_projection_contract_rejects_wrong_modes_and_types(tmp_path, kind, value):
    from test_native_window_direct import request
    data = request(tmp_path)
    data.update(kind=kind, defer_frame_explanations=value)
    with pytest.raises(native_unit.NativeUnitRejected, match='deferred frame explanation'):
        native_unit.execute(data)


def test_trace_pipeline_categories_match_complete_local_causes(tmp_path, monkeypatch):
    from perfsage.vnext import tasks, native_execution
    from test_native_unit_sources_production import TRACE
    from test_native_window_direct import config
    trace = tmp_path / 'shader.ftrace'
    trace.write_text(TRACE.replace('ShaderCompile', 'glCompileShader'), encoding='utf-8')
    original = native_execution._execute_jobs
    references = []
    force_complete = False
    def execute_jobs(run, jobs, *args, **kwargs):
        if force_complete:
            for job in jobs:
                job['request']['defer_frame_explanations'] = False
        return original(run, jobs, *args, **kwargs)
    monkeypatch.setattr(native_execution, '_execute_jobs', execute_jobs)
    monkeypatch.delenv('CODRAX_DELIVERY_POLICY', raising=False)
    for variant in ('production', 'complete-local-control'):
        force_complete = variant == 'complete-local-control'
        monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / (variant+'.sqlite')))
        workspace = tmp_path / variant
        task = tasks.submit_trace_task(workspace, 'category-regression', [str(trace)], configuration=config())
        tasks.execute_task(workspace, task['run_id'], execution_workers=1)
        status = tasks.task_status(workspace, task['run_id'])
        assert status['status'] == 'completed'
        reader = ResultReader(status['artifacts']['analysis.json'])
        directory = reader.read(['root_cause_categories'])['root_cause_categories']
        assert directory['categories']
        assert any(row.get('native_frame_explanations') for row in reader.iter_findings())
        def normalize(value):
            if isinstance(value, dict):
                return {key:normalize(child) for key,child in value.items()
                        if key not in ('problem_id','problem_revision_id')}
            if isinstance(value, list):return [normalize(child) for child in value]
            return value
        references.append(normalize(directory))
    assert references[0] == references[1]
