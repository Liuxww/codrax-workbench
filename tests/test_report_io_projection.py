from copy import deepcopy

import pytest

from perfsage.vnext.report_io_projection import project_io_files


def finding(path='/data/target.db'):
    request=dict(dev='8:0',ino=42,conversion=dict(status='mapped',mapped=dict(path=path)))
    detail=dict(file='dev 8:0 ino 0x2a',file_identity_kind='dev_ino',count=3,
                impact_duration_ns=40000000,estimated=True)
    return dict(observation_id='one',source_id='target',side='target',metric_kind='jank',
        thread_id=10,start_ns=0,end_ns=50000000,scope={},comparison={},
        hypotheses=[dict(status='supported',mechanism='io_blocking',io_detail=detail)],
        kernel_wait_context=dict(io_requests=[request]),
        result=dict(states_ns={'io':40000000},kernel_wait_context=dict(io_requests=[request])))


def test_report_builds_each_trace_uri_once_per_projection(tmp_path,monkeypatch):
    from pathlib import Path
    from perfsage.vnext.legacy_report_adapter import _project_frames
    path=tmp_path/'trace.ftrace'
    rows=[dict(finding(),observation_id=str(i),evidence_refs=[str(path)]) for i in range(5)]
    by_id={r['observation_id']:r for r in rows}
    calls=[]
    as_uri=Path.as_uri
    def measured(self,*args,**kwargs):
        if self==path:calls.append(self)
        return as_uri(self,*args,**kwargs)
    monkeypatch.setattr(Path,'as_uri',measured)
    for _ in range(2):
        frames=_project_frames(rows,by_id,set(by_id),{'has_baseline':False},{},{},{})
        assert len(frames)==5
        assert all(frame['target']['trace_url']==as_uri(path) for frame in frames)
    assert calls==[path,path]


def test_report_frame_uses_saved_conversion_without_mutating_facts():
    from perfsage.vnext.legacy_report_adapter import _project_frames
    row=finding();before=deepcopy(row)
    frames=_project_frames([row],{'one':row},{'one'},{'has_baseline':False},{},{},{})
    cause=frames[0]['target']['analysis_results'][0]
    assert cause['io_detail']['file']=='/data/target.db'
    assert '/data/target.db' in cause['evidence']
    assert cause['io_detail']['count']==3
    assert cause['io_detail']['impact_duration_ns']==40000000
    assert row==before


def test_paired_worker_file_names_belong_to_each_capture():
    from perfsage.vnext.report_io_projection import project_io_display
    raw = 'dev 8:0 ino 42'
    pair = dict(target_io_objects=[dict(source_id='target', file=raw)],
                baseline_io_objects=[dict(source_id='baseline', file=raw)])
    eager = project_io_files(pair, finding())
    assert eager['target_io_objects'][0]['file'] == '/data/target.db'
    assert eager['baseline_io_objects'][0]['file'] == raw
    view = project_io_display(pair, lambda source, dev, ino: f'/{source}/{ino}',
                              source_id='target', deferred=True)
    assert view['target_io_objects'][0]['file'] == '/target/42'
    assert view['baseline_io_objects'][0]['file'] == '/baseline/42'


def test_nested_and_other_io_files_use_only_current_source_replies():
    target=finding();baseline=finding('/data/baseline.db')
    detail=target['hypotheses'][0]['io_detail']
    cause=dict(sleep_detail=dict(root_cause=dict(io_detail=detail),
        blocker_state_observation=dict(components=[dict(io_detail=detail)])),
        io_objects=[dict(dev='8:0',ino_text='42')],
        io_detail=dict(detail,other_files=[dict(file='dev 8:1 ino 42')]))
    before=deepcopy(cause)
    view=project_io_files(cause,target)
    assert view['sleep_detail']['root_cause']['io_detail']['file']=='/data/target.db'
    assert view['sleep_detail']['blocker_state_observation']['components'][0]['io_detail']['file']=='/data/target.db'
    assert view['io_objects'][0]['file']=='/data/target.db'
    assert view['io_detail']['other_files'][0]['file']=='dev 8:1 ino 42'
    assert project_io_files(cause,baseline)['io_detail']['file']=='/data/baseline.db'
    assert cause==before


@pytest.mark.parametrize('status',['unresolved','ambiguous','failed'])
def test_unmapped_replies_preserve_raw_identity(status):
    row=finding();row['kernel_wait_context']['io_requests'][0]['conversion']['status']=status
    assert project_io_files(row,row) is row


def test_existing_paths_and_raw_payloads_are_preserved():
    row=finding();row['hypotheses'][0]['io_detail']['file']='/trace/official.db'
    view=project_io_files(row,row)
    assert view['hypotheses'][0]['io_detail']['file']=='/trace/official.db'
    assert view['result'] is row['result']
    assert view['kernel_wait_context'] is row['kernel_wait_context']


def test_conflicting_saved_names_are_not_chosen():
    row=finding()
    row['kernel_wait_context']['io_requests'].append(dict(dev='8:0',ino_text='0x2a',
        conversion=dict(status='mapped',mapped=dict(path='/different.db'))))
    assert project_io_files(row,row) is row


def test_saved_report_reads_prepared_conversion_without_reopening_trace(tmp_path,monkeypatch):
    from test_report_adapter_contracts import input_cases
    from test_saved_report_projection import _forbid_analysis
    from perfsage.vnext.result_store import write_result
    from perfsage.vnext.frame_explanation_assets import prepare
    from perfsage.vnext.external_report import project_report
    value=deepcopy(input_cases()['chart/aosp'])
    row=value['findings'][0];io=finding()
    row.update(hypotheses=io['hypotheses'],kernel_wait_context=io['kernel_wait_context'])
    path=tmp_path/'analysis.json';write_result(path,value)
    before=path.read_bytes();_forbid_analysis(monkeypatch)
    # This fixture has no saved function measurements. Keep their optional
    # ijson loader outside this IO-name projection integration test.
    prepare(path)
    with project_report(path) as (report,summary):
        frames=list(report['frame']['items'])
        cause=next(frame for frame in frames if frame['frame_key']==row['observation_id'])['target']['analysis_results'][0]
        assert cause['io_detail']['file']=='/data/target.db'
        assert '/data/target.db' in cause['evidence']
        assert summary['findings'][0]['hypotheses'][0]['io_detail']['file']=='/data/target.db'
    assert path.read_bytes()==before
