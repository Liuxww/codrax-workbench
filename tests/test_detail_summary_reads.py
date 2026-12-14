"""Detailed summary reads retain the same facts as full frame cards."""
from contextlib import nullcontext

import pytest

from perfsage.vnext import completed_frames, operation_agent_summary, version_summary
from perfsage.vnext.completed_reports import CompletedReportSource
from perfsage.vnext.frame_card_report import CardRecords, PlatformFindings, compose
from perfsage.vnext.inode_paths import InodePaths
from test_completed_compact_summary import sample


@pytest.mark.parametrize('mapped',[True,False])
def test_detail_projection_preserves_measurements_and_blocker_paths(tmp_path,monkeypatch,mapped):
    req,out=sample(tmp_path,True)
    rows=out['analysis']['findings']
    card=rows[0]['frame_card']
    card['baseline']=dict(source_id='b',analysis_results=[])
    for side in ('target','baseline'):
        card[side]['frame_analysis']=dict(participants=[dict(thread_id=9)],work_states_ns=dict(Running=25),
            supply=dict(running_ns=25),candidate_audit=[dict(thread_id=9,impact_duration_ns=25,
                function_detail=dict(name='layout',exclusive_running_ns=25))])
        card[side]['analysis_results'].append(dict(status='supported',root_cause='worker',
            blocking_chain=[dict(thread_id=42,thread_name='worker',root_cause=dict(status='supported',
                io_detail=dict(dev='8:1',ino=23,file='dev 8:1 ino 23')))]))
    ref=completed_frames.save(tmp_path,req,out,nullcontext,lambda:False)
    paths=InodePaths(req['manifest']['sources'],lambda:False)
    if mapped:
        paths.names={'s':{('8:1','23'):'/data/target'},'b':{('8:1','23'):'/data/baseline'}}
    else:
        paths.names={'s':{},'b':{}}
    expected=paths.project(rows[0])
    if not mapped:
        original=paths.project
        def project(row):
            assert all('frame_analysis' not in (row['frame_card'].get(side) or {}) for side in ('target','baseline'))
            return original(row)
        monkeypatch.setattr(paths,'project',project)
    with CompletedReportSource([ref],lambda:False) as source:
        source.io_paths=paths
        actual=list(CardRecords(source).summary_records())[0]
    assert 'trace_evidence' not in actual['frame_card']
    assert version_summary._frame(actual)==version_summary._frame(expected)
    for side in ('target','baseline'):
        frame=actual['frame_card'][side]
        assert frame==expected['frame_card'][side]
        obj,=frame['analysis_results'][-1]['io_objects']
        assert obj['thread_id']==42
        if mapped:assert obj['file']=='/data/'+side


def test_summary_reads_only_own_units_and_filters_mixed_rows(tmp_path,monkeypatch):
    from perfsage.vnext.frame_card_records import SCHEMA
    from test_operation_count_projection import row
    from test_report_baseline_view import card

    sources=[dict(source_id='s'+str(i),side='target',status='observed') for i in range(2)]
    manifest=dict(run_id='mixed',sources=sources,config={})
    refs=[]
    for index,platforms in enumerate([('guest','aosp'),('aosp',)]):
        source=sources[index]
        unit='u'+str(index)
        rows=[]
        for platform in platforms:
            identity=unit+platform
            finding=dict(row(identity,'target','Open',1),source_id=source['source_id'],
                         frame_card=card(identity),frame_result_complete=True)
            finding['scope']['report_platform']=platform
            rows.append(finding)
        request=dict(unit_identity=unit,analysis_fingerprint='fp',implementation={},
                     manifest=dict(manifest,sources=[source]))
        result=dict(unit_identity=unit,analysis_fingerprint='fp',analysis=dict(status='succeeded',
            frame_result_schema='completed-frame-results/1',frame_card_schema=SCHEMA,
            sources=[source],findings=rows),receipt=dict(source_identities=[source]))
        refs.append(completed_frames.save(tmp_path,request,result,nullcontext,lambda:False))
    cards=compose(manifest,refs,'fp',{},cancelled=lambda:False,workers=2)['findings']
    try:
        indexes=[]
        read=cards.source.iter_records
        def track(index,**kwargs):
            indexes.append(index)
            return read(index,**kwargs)
        monkeypatch.setattr(cards.source,'iter_records',track)
        for platform,expected,units in [('harmony',[],[]),('guest',['u0guest'],[0]),('aosp',['u0aosp','u1aosp'],[0,1])]:
            indexes.clear()
            assert [r['observation_id'] for r in PlatformFindings(cards,platform).summary_records()]==expected
            assert indexes==units
    finally:
        cards.close()


def test_single_version_summary_and_statistics_share_one_read(tmp_path,monkeypatch):
    from test_workbench_main_agent import task
    context,result,_=task(tmp_path,monkeypatch,single=True)
    context.manifest['config']['analysis_intensity']='low'
    records=result['findings']
    seen=[]
    def read():
        for row in records.rows:
            seen.append(row['observation_id'])
            yield row
    monkeypatch.setattr(records,'summary_records',read)
    overview=operation_agent_summary.add_summaries(context,result)['overview']
    assert seen==[row['observation_id'] for row in records.rows]
    assert overview['agent_version_summary']['html']
    assert all(row['operation_statistics'] for row in overview['operation_comparison']['rows'])


def test_optional_staging_failure_does_not_publish_partial_single_version(tmp_path,monkeypatch):
    from test_workbench_main_agent import task
    from perfsage.vnext import single_version_summary
    context,result,_=task(tmp_path,monkeypatch,single=True)
    context.manifest['config']['analysis_intensity']='low'
    expected=single_version_summary.add_summary(context,result,lambda:None)['overview']
    def fail(row):
        raise OSError('cannot stage optional operation inputs')
    monkeypatch.setattr(version_summary,'_frame',fail)
    overview=operation_agent_summary.add_summaries(context,result)['overview']
    assert overview['agent_version_summary']['html']==expected['agent_version_summary']['html']
    assert all('operation_statistics' not in row for row in overview['operation_comparison']['rows'])


def test_single_version_read_cancellation_stops_staging(tmp_path,monkeypatch):
    from test_workbench_main_agent import task
    from perfsage.native_unit import NativeUnitCancelled
    context,result,_=task(tmp_path,monkeypatch,single=True)
    context.manifest['config']['analysis_intensity']='low'
    reads=[]
    def read():
        reads.append(1)
        yield result['findings'].rows[0]
        raise NativeUnitCancelled('stop')
    monkeypatch.setattr(result['findings'],'summary_records',read)
    with pytest.raises(NativeUnitCancelled):
        operation_agent_summary.add_summaries(context,result)
    assert reads==[1]
    assert not list(tmp_path.rglob('input-*.jsonl'))
