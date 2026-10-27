"""H01: immutable summary IO and actual production native population projection."""
import copy
import hashlib
import json
from contextlib import nullcontext

import pytest

from perfsage import native_unit
from perfsage.vnext.contracts import stable_id
from perfsage.vnext.history_snapshots import freeze_history, frozen_history_summary


def saved_result(run_id='normal'):
    metric=dict(metric_id='normal-metric',record_id='normal-metric',source_id='old-source',
        metric_kind='jank',metric_definition_id='external',definition_revision='1',
        side='target',count=0,count_unit='source_count',scope={'operation':'open'},
        comparison_scope=dict(product='p',platform='OH',hardware='device-a',
            refresh_policy='60hz-fixed',scenario='open',collection_signature='complete-collection'))
    return dict(schema='perfsage-vnext-analysis/1',run_id=run_id,status='completed',metrics=[metric],
        sources=[],jank_detection=dict(mode='external',refresh_hz=60),operation_frame_inventory=dict(frame_count=10,normal_frames=10,
            anomaly_frames=0,unknown_frames=0),
        comparison_contract=dict(exposure={'target':dict(coverage_status='complete',execution_count=1)}),
        findings=[{'private_large_evidence':'must not be frozen'}])


def freeze(tmp_path, rows=None, selected=None):
    current=tmp_path/'current';current.mkdir(exist_ok=True)
    for name,result in (rows or {'normal':saved_result()}).items():
        directory=tmp_path/name;directory.mkdir(exist_ok=True)
        (directory/'analysis.json').write_text(json.dumps(result),encoding='utf8')
    freeze_history(current,'fp',selected or ['normal'],lambda ids:[],nullcontext)
    return current,frozen_history_summary(current)


def test_zero_problem_run_keeps_saved_normal_population(tmp_path):
    run,envelope=freeze(tmp_path)
    assert envelope['selected_revisions']==[]
    assert envelope['selected_runs']==['normal']
    result=envelope['results'][0]
    assert result['summary']['metrics'][0]['count']==0
    assert 'operation_frame_inventory' not in result['summary']
    assert 'findings' not in result['summary']
    assert result['result_revision']==stable_id('history-result-summary',result['summary'])


def test_resume_never_reselects_revisions_or_saved_result_after_deletion(tmp_path):
    run,first=freeze(tmp_path)
    (tmp_path/'normal'/'analysis.json').unlink()
    # Trace/raw evidence need not exist at all to read the frozen summary.
    def forbidden(ids):raise AssertionError('resume followed latest')
    assert freeze_history(run,'fp',['normal'],forbidden,nullcontext,require_existing=True)==[]
    assert frozen_history_summary(run)==first
    newer=saved_result('newer');directory=tmp_path/'newer';directory.mkdir()
    (directory/'analysis.json').write_text(json.dumps(newer),encoding='utf8')
    assert frozen_history_summary(run)==first
    with pytest.raises(native_unit.NativeUnitRejected,match='frozen analysis'):
        freeze_history(run,'fp',['normal','newer'],forbidden,nullcontext)


def test_missing_and_corrupt_results_are_local_to_selected_run(tmp_path):
    run,envelope=freeze(tmp_path,selected=['normal','absent'])
    assert [row['status'] for row in envelope['results']]==['saved','unavailable']
    assert envelope['results'][1]['reason']=='saved_result_missing'
    other=tmp_path/'other';other.mkdir()
    (tmp_path/'normal'/'analysis.json').write_text('{broken',encoding='utf8')
    freeze_history(other,'fp',['normal'],lambda ids:[],nullcontext)
    assert frozen_history_summary(other)['results'][0]['reason']=='saved_result_unreadable'


@pytest.mark.parametrize('streaming',[True,False],ids=['ijson','stdlib'])
@pytest.mark.parametrize('payload',[b'{broken',b'{"run_id":"broken","metrics":[',b'\xff'])
def test_corrupt_json_is_unavailable_without_losing_other_selected_runs(tmp_path,monkeypatch,streaming,payload):
    import sys
    from perfsage.vnext.result_store import ResultReader
    if streaming:
        from ijson.common import JSONError
        expected_error=JSONError
    else:
        monkeypatch.setitem(sys.modules,'ijson',None)
        expected_error=(ValueError,UnicodeError)
    for name in ('before','after'):
        directory=tmp_path/name;directory.mkdir()
        (directory/'analysis.json').write_text(json.dumps(saved_result(name)),encoding='utf8')
    broken=tmp_path/'broken';broken.mkdir();path=broken/'analysis.json';path.write_bytes(payload)
    with pytest.raises(expected_error):ResultReader(path).read(('run_id','metrics'))
    run=tmp_path/'current';run.mkdir();selected=['before','broken','absent','after']
    freeze_history(run,'fp',selected,lambda ids:[],nullcontext)
    envelope=frozen_history_summary(run)
    assert [row['run_id'] for row in envelope['results']]==selected
    assert [row['status'] for row in envelope['results']]==['saved','unavailable','unavailable','saved']
    assert envelope['results'][1]==dict(run_id='broken',status='unavailable',reason='saved_result_unreadable')
    assert envelope['results'][2]==dict(run_id='absent',status='unavailable',reason='saved_result_missing')
    for row in (envelope['results'][0],envelope['results'][3]):
        assert row['summary']['metrics'][0]['count']==0
        assert row['result_revision']==stable_id('history-result-summary',row['summary'])
    before=(run/'native-history-input.json').read_bytes()
    path.write_text(json.dumps(saved_result('broken')),encoding='utf8')
    freeze_history(run,'fp',selected,lambda ids:pytest.fail('resume reselected history'),nullcontext,require_existing=True)
    assert frozen_history_summary(run)==envelope
    assert (run/'native-history-input.json').read_bytes()==before


@pytest.mark.parametrize('error',[
    native_unit.NativeUnitCancelled('cancelled'),native_unit.NativeUnitRejected('rejected'),
    TimeoutError('budget expired'),RuntimeError('budget exhausted'),KeyboardInterrupt(),MemoryError(),
])
def test_history_reader_control_and_resource_exceptions_propagate(tmp_path,monkeypatch,error):
    from perfsage.vnext.result_store import ResultReader
    run=tmp_path/'current';run.mkdir()
    def stopped(self,keys):raise error
    monkeypatch.setattr(ResultReader,'read',stopped)
    old=tmp_path/'old';old.mkdir();(old/'analysis.json').write_text('{}',encoding='utf8')
    with pytest.raises(type(error)) as caught:
        freeze_history(run,'fp',['old'],lambda ids:[],nullcontext)
    assert caught.value is error
    assert not (run/'native-history-input.json').exists()


def test_history_cancel_at_commit_does_not_publish_partial_snapshot(tmp_path):
    from contextlib import contextmanager
    from perfsage.vnext.run_control import AnalysisCancelled
    old=tmp_path/'old';old.mkdir()
    (old/'analysis.json').write_text(json.dumps(saved_result('old')),encoding='utf8')
    run=tmp_path/'current';run.mkdir()
    @contextmanager
    def cancelled():
        raise AnalysisCancelled('cancel before commit')
        yield  # pragma: no cover
    with pytest.raises(AnalysisCancelled,match='cancel before commit'):
        freeze_history(run,'fp',['old'],lambda ids:[],cancelled)
    assert not (run/'native-history-input.json').exists()


def test_summary_tampering_is_rejected_by_both_read_paths(tmp_path):
    run,_=freeze(tmp_path)
    path=run/'native-history-input.json';saved=json.loads(path.read_text(encoding='utf8'))
    saved['result_summaries'][0]['summary']['metrics'][0]['count']=999
    path.write_text(json.dumps(saved),encoding='utf8')
    with pytest.raises(native_unit.NativeUnitRejected,match='summary integrity'):
        frozen_history_summary(run)
    with pytest.raises(native_unit.NativeUnitRejected,match='summary integrity'):
        freeze_history(run,'fp',['normal'],lambda ids:[],nullcontext)


@pytest.mark.parametrize('field',['result_summaries','summary_identity'])
def test_partially_removed_summary_extension_is_not_a_legacy_snapshot(tmp_path,field):
    run,_=freeze(tmp_path)
    path=run/'native-history-input.json';saved=json.loads(path.read_text(encoding='utf8'))
    del saved[field]
    path.write_text(json.dumps(saved),encoding='utf8')
    with pytest.raises(native_unit.NativeUnitRejected,match='summary integrity'):
        frozen_history_summary(run)
    with pytest.raises(native_unit.NativeUnitRejected,match='summary integrity'):
        freeze_history(run,'fp',['normal'],lambda ids:[],nullcontext)


def test_legacy_snapshot_is_not_backfilled_from_current_results(tmp_path):
    run=tmp_path/'current';run.mkdir()
    saved=dict(schema='native-history-input/1',selected_runs=['normal'],revisions=[],analysis_fingerprint='fp',
        identity=stable_id('native-history-input',['fp',['normal'],[]]))
    path=run/'native-history-input.json';path.write_text(json.dumps(saved),encoding='utf8');before=path.read_bytes()
    assert frozen_history_summary(run)['status']=='not_recorded'
    assert freeze_history(run,'fp',['normal'],lambda ids:pytest.fail('reselect'),nullcontext)==[]
    assert path.read_bytes()==before


def test_selected_revision_payload_and_deduplicated_selection_are_frozen(tmp_path):
    run=tmp_path/'current';run.mkdir();calls=[]
    revisions=[dict(run_id='old',revision_id='revision-1',problem_id='problem-1',group={'status':'supported'})]
    def reader(ids):calls.append(ids);return revisions
    assert freeze_history(run,'fp',['old','old'],reader,nullcontext)==revisions
    revisions[0]['revision_id']='revision-2'
    frozen=freeze_history(run,'fp',['old'],lambda ids:pytest.fail('followed latest'),nullcontext,require_existing=True)
    assert calls==[['old']]
    assert frozen[0]['revision_id']=='revision-1'


@pytest.mark.parametrize('identity',['..','../outside','x/y','x\\y','C:outside'])
def test_history_result_paths_stay_in_workspace(tmp_path,identity):
    with pytest.raises(native_unit.NativeUnitRejected,match='historical run'):
        freeze_history(tmp_path,'fp',[identity],lambda ids:[],nullcontext)


def native_analysis(tmp_path,envelope,*,metric_count=1,run_id='h01-native'):
    """No mock, fallback or report renderer: _request -> native_unit.execute."""
    from perfsage.vnext.native_execution import _request
    from perfsage.vnext.configuration import load_configuration
    from test_native_unit_sources_production import TRACE
    path=tmp_path/'current.ftrace'
    if not path.is_file() or path.read_text(encoding='utf8')!=TRACE:path.write_text(TRACE,encoding='utf8')
    source=dict(source_id='current',path=str(path),format='text_ftrace',
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),side='target',status='observed')
    config=load_configuration();config['jank_detection']['mode']='external'
    for key in ('llm','codrax','trace_streamer','io_conversion'):config[key]['enabled']=False
    metric=dict(source_id='current',metric_id='m',record_id='m',side='target',metric_kind='jank',
        metric_definition_id='external',definition_revision='1',count=metric_count,scope={},
        locations=[dict(trace_id=path.name,thread_id=10,unit='ns',start=1001000000,end=1121000000)])
    manifest=dict(run_id=run_id,config=config,sources=[source],metrics=[metric],local_scopes=[])
    if envelope is not None:manifest['history_summary_input']=envelope
    request=_request(manifest,'h01-unit','fp',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    outcome=native_unit.execute(request)
    return outcome['analysis']


def native_detail(tmp_path,envelope):
    return native_analysis(tmp_path,envelope)['comparison_contract']['history_comparison_detail']


def test_native_saved_normal_result_roundtrip_without_original_trace(tmp_path):
    from perfsage.vnext.result_store import write_result
    historical=tmp_path/'normal';historical.mkdir()
    empty=dict(schema='history-summary-input/1',snapshot_identity='empty',selected_runs=[],
        selected_revisions=[],results=[],status='frozen')
    result=native_analysis(historical,empty,metric_count=0,run_id='normal')
    assert result['metrics'][0]['count']==0
    write_result(historical/'analysis.json',result)
    (historical/'current.ftrace').unlink()
    current=tmp_path/'current';current.mkdir()
    freeze_history(current,'fp',['normal'],lambda ids:[],nullcontext)
    envelope=frozen_history_summary(current)
    assert envelope['results'][0]['status']=='saved'
    # Generated production metadata lacks environmental/sampling declarations:
    # the observed normal record survives but must remain partial.
    projected=native_detail(current,envelope)
    cohort=projected['cohorts'][0]
    assert cohort['sample_count']==cohort['normal_samples']==1
    assert cohort['status']=='partial' and 'hardware' in cohort['missing']
    assert projected['causal_claim'] is False


def test_native_optional_summary_keeps_original_analysis_contract_and_decisions(tmp_path):
    before=native_analysis(tmp_path,None)
    empty=dict(schema='history-summary-input/1',snapshot_identity='empty',selected_runs=[],
        selected_revisions=[],results=[],status='frozen')
    after=native_analysis(tmp_path,empty)
    contract=after['comparison_contract'].copy();contract.pop('history_comparison_detail')
    assert contract==before['comparison_contract']
    for field in ('metrics','ledgers','frame_comparisons','groups'):
        assert after[field]==before[field]
    assert [row.get('primary_conclusion') for row in after['findings']]==[
        row.get('primary_conclusion') for row in before['findings']]


def test_native_normal_denominator_and_unavailable_history_are_independent(tmp_path):
    _,envelope=freeze(tmp_path,selected=['normal','absent'])
    result=native_detail(tmp_path,envelope)
    cohort=result['cohorts'][0]
    assert cohort['sample_count']==cohort['measured_samples']==cohort['normal_samples']==1
    assert cohort['status']=='comparable' and cohort['unknown_samples']==0
    assert cohort['members'][0]['value']==0
    assert result['populations'][0]['frame_population'] is None  # Retired operation-page denominator is not restored.
    assert result['unavailable']==[dict(run_id='absent',reason='saved_result_missing')]
    assert result['causal_claim'] is False


@pytest.mark.parametrize('dimension',['hardware','refresh_policy','scenario','collection_signature'])
def test_native_different_dimensions_split_populations(tmp_path,dimension):
    left=saved_result('left');right=saved_result('right')
    right['metrics'][0]['comparison_scope'][dimension]='different'
    _,envelope=freeze(tmp_path,{'left':left,'right':right},['left','right'])
    result=native_detail(tmp_path,envelope)
    assert len(result['cohorts'])==2
    assert all(row['sample_count']==1 for row in result['cohorts'])


def test_native_missing_metadata_and_measurement_do_not_become_equal_or_zero(tmp_path):
    left=saved_result('left');right=saved_result('right')
    for result in (left,right):del result['metrics'][0]['comparison_scope']['hardware']
    del right['metrics'][0]['count']
    _,envelope=freeze(tmp_path,{'left':left,'right':right},['left','right'])
    result=native_detail(tmp_path,envelope)
    assert len(result['cohorts'])==2
    assert all(row['status']=='partial' and 'hardware' in row['missing'] for row in result['cohorts'])
    unknown=next(row for row in result['cohorts'] if row['unknown_samples'])
    assert unknown['measured_samples']==unknown['normal_samples']==0
    assert unknown['members'][0]['value'] is None


def test_native_definition_and_coverage_changes_are_local(tmp_path):
    left=saved_result('left');right=saved_result('right');third=saved_result('third')
    right['metrics'][0]['definition_revision']='2'
    third['comparison_contract']['exposure']['target']['coverage_status']='partial'
    _,envelope=freeze(tmp_path,{'left':left,'right':right,'third':third},['left','right','third'])
    result=native_detail(tmp_path,envelope)
    assert len(result['cohorts'])==3
    assert sum(row['status']=='comparable' for row in result['cohorts'])==2
    assert [row['missing'] for row in result['cohorts'] if row['status']=='partial']==[['coverage_complete']]


def test_native_refresh_rate_splits_equal_policy_and_missing_rate_stays_unknown(tmp_path):
    left=saved_result('left');right=saved_result('right');unknown=saved_result('unknown')
    right['jank_detection']['refresh_hz']=120
    del unknown['jank_detection']['refresh_hz']
    _,envelope=freeze(tmp_path,{'left':left,'right':right,'unknown':unknown},['left','right','unknown'])
    result=native_detail(tmp_path,envelope)
    assert len(result['cohorts'])==3
    assert sum(row['status']=='comparable' for row in result['cohorts'])==2
    assert [row['missing'] for row in result['cohorts'] if row['status']=='partial']==[['refresh_hz']]


def test_native_reordered_saved_runs_keep_cohort_ids_and_members(tmp_path):
    _,envelope=freeze(tmp_path,{'left':saved_result('left'),'right':saved_result('right')},['left','right'])
    first=native_detail(tmp_path,envelope)
    reversed_input=copy.deepcopy(envelope);reversed_input['results'].reverse()
    second=native_detail(tmp_path,reversed_input)
    assert first['cohorts']==second['cohorts']
    assert first['cohorts'][0]['sample_count']==2
