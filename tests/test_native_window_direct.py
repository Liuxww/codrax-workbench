"""Excel windows bind their own source/labels, never automatic operation ownership."""
import copy
from contextlib import nullcontext
import hashlib
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.configuration import load_configuration
from perfsage.vnext.native_execution import _request
from perfsage.vnext.native_checkpoints import _save_outcome
from test_native_unit_sources_production import TRACE


POPULATION_FIELDS=('operation_frame_inventory','operation_frame_observations','operation_comparisons',
    'population_discovery','representative_plan','deep_investigation_plan','hypothesis_validation',
    'impact_attribution','pattern_impact_attribution','cross_frame_patterns','normal_control_matrix',
    'history_reviews','groups','formal_groups','scope_views','coverage','grouping_coverage',
    'cross_frame_opportunities')


def _comparable_windows(value):
    from test_native_window_oracle_parity import _semantic_result
    from test_checkpoint_subtrees import without_computation_stopwatch
    # Reuse acquisition normalization and exclude only the schema-tagged
    # computation stopwatch when comparing separate executions.
    return without_computation_stopwatch(_semantic_result(value))


def config():
    value=load_configuration()
    value['jank_detection']['mode']='frame_duration'
    value['trace_streamer']={'enabled':False}
    value['llm']={'enabled':False}
    value['codrax']={'enabled':False}
    return value


def window(number=2, *, source='target', name='Excel A', case='Case A', start=1050,end=1125, **extra):
    return dict(row=number,source_id=source,kind='fence-gap',application_name='com.demo.app',
        platform='aosp',start_ms=start,end_ms=end,test_case_name=case,operation_name=name,**extra)


def request(tmp_path, *, rows=None, source_id='target', baseline=False, catalog=False):
    tmp_path.mkdir(parents=True,exist_ok=True)
    sources=[]
    for identity,side in [(source_id,'target')]+([(source_id+'-baseline','baseline')] if baseline else []):
        path=tmp_path/(identity+'.ftrace');path.write_text(TRACE,encoding='utf-8')
        sources.append(dict(source_id=identity,path=str(path),format='text_ftrace',side=side,
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),status='observed',platform='aosp'))
    rows=rows if rows is not None else [window(source=source_id)]
    catalog_rows=[]
    if catalog:
        catalog_rows=[dict(source_id=source_id,test_case_name='WRONG CATALOG CASE',
            operation_name='WRONG CATALOG OPERATION',start_us=1_000_000,end_us=1_200_000,
            application_name='com.demo.app',test_case_execution_id='catalog-only')]
    manifest=dict(run_id='window-direct-test',sources=sources,config=config(),metrics=[],
        local_scopes=catalog_rows,window_rows=rows,comparison_context={})
    data=_request(manifest,'unit-'+source_id,'window-direct-fp',native_unit.implementation_identity(),kind='fence-gap',rows=rows)
    data['input_assets']=[dict(source,cache_directory=str(tmp_path/('facts-'+source['source_id']))) for source in sources]
    data['execution_slots']=4
    return data


@pytest.mark.parametrize('extra_ns',[0,45000])
def test_native_verdict_text_uses_ms_without_changing_numeric_ns(tmp_path,extra_ns):
    data=request(tmp_path)
    if extra_ns:
        path=Path(data['manifest']['sources'][0]['path'])
        path.write_text(path.read_text('utf8').replace('1.101000000','1.101045000'),encoding='utf8')
        digest=hashlib.sha256(path.read_bytes()).hexdigest()
        for source in data['manifest']['sources']+data['input_assets']:source['sha256']=digest
    result=native_unit.execute(data)
    primary=result['analysis']['window_calculations'][0]['native_window_conclusion']
    assert primary['mechanism']=='function_load'
    assert isinstance(primary['observed_ns'],int) and primary['observed_ns']>0
    assert isinstance(primary['impact_duration_ns'],int) and primary['impact_duration_ns']>0
    assert primary['impact_duration_ns']==99_000_000+extra_ns
    assert '状态时长 %.2f ms'%(primary['observed_ns']/1e6) in primary['reason']
    assert '候选影响 %.2f ms'%(primary['impact_duration_ns']/1e6) in primary['reason']
    assert ' ns' not in primary['reason']


def assert_independent(analysis):
    assert not any(field in analysis for field in POPULATION_FIELDS)
    assert analysis.get('comparison_contract',{})=={}
    assert 'analysis_depth_summary' not in analysis
    assert 'work_evidence_summary' not in analysis


@pytest.mark.parametrize('catalog,baseline',[(False,False),(True,False),(False,True),(True,True)])
def test_overlapping_windows_keep_exact_excel_labels_and_source(tmp_path,catalog,baseline):
    rows=[window(source_row=41),window(3,name='Excel B',case='Case B',start=1060,end=1110,source_row=42)]
    data=request(tmp_path,rows=rows,catalog=catalog,baseline=baseline)
    before=copy.deepcopy(data)
    result=native_unit.execute(data)
    assert data==before
    analysis=result['analysis'];assert_independent(analysis)
    calculations=analysis['window_calculations']
    assert [row['row'] for row in calculations]==[2,3]
    observations=[]
    for calculation,original in zip(calculations,rows):
        assert calculation['window']==original
        if original['row']==3:
            assert calculation['frame_count']==0
            assert calculation['details']==[]
            assert calculation['frame_decision']['candidate_frames']==[]
            continue
        assert calculation['frame_count']>0
        assert calculation['details']
        assert 'explanation_coverage' in calculation
        for finding in calculation['details']:
            assert finding['source_id']=='target'
            assert finding['scope']['source_id']=='target'
            assert finding['scope']['window_row']==original['row']
            assert finding['scope']['source_row']==original['source_row']
            assert finding['scope']['operation_name']==original['operation_name']
            assert finding['scope']['test_case_name']==original['test_case_name']
            assert finding['result']['scope']==finding['scope']
            assert 'operation_alignment' not in finding
            assert finding['primary_conclusion']['mechanism']=='function_load'
            observations.append(finding['observation_id'])
        assert {item['source_id'] for item in calculation['observations']}=={'target'}
    assert len(observations)==len(set(observations))
    assert calculations[0]['details'] and not calculations[1]['details']


def test_window_skips_comparison_policy_but_trace_still_validates_it(tmp_path):
    data=request(tmp_path,baseline=True,catalog=True)
    data['manifest']['config']['max_comparison_candidates']=-1
    result=native_unit.execute(data)
    assert result['analysis']['window_calculations'][0]['details']
    assert_independent(result['analysis'])
    ordinary=dict(data,kind='trace',rows=[])
    with pytest.raises(native_unit.NativeUnitRejected,match='max_comparison_candidates'):
        native_unit.execute(ordinary)


@pytest.mark.parametrize('end,expected_count',[(1100,1),(1001,0)])
def test_closed_frame_crossing_window_end_keeps_identity_with_half_open_admission(tmp_path,end,expected_count):
    row=window(start=1000,end=end,thread_id=10)
    calculation=native_unit.execute(request(tmp_path,rows=[row]))['analysis']['window_calculations'][0]
    assert calculation['window']==row
    assert calculation['frame_count']==expected_count
    if expected_count:
        frame=calculation['frame_decision']['representative']
        assert (frame['thread_id'],frame['start_ns'],frame['end_ns'])==(10,1_001_000_000,1_121_000_000)
        assert frame['end_ns']>end*1_000_000
        assert calculation['details']
    else:
        assert calculation['frame_decision']['candidate_frames']==[]


@pytest.mark.parametrize('labels',[{},dict(operation_name='',test_case_name='')])
def test_missing_or_empty_labels_are_not_inferred_from_catalog_or_source(tmp_path,labels):
    row=window();row.pop('operation_name');row.pop('test_case_name');row.update(labels)
    data=request(tmp_path,rows=[row],catalog=True)
    data['manifest']['sources'][0]['test_case_name']='WRONG SOURCE CASE'
    result=native_unit.execute(data)
    for finding in result['analysis']['window_calculations'][0]['details']:
        assert finding['scope'].get('operation_name','')==''
        assert finding['scope'].get('test_case_name','')==''


def saved_unit(tmp_path,**kwargs):
    data=request(tmp_path,**kwargs)
    outcome=native_unit.execute(data)
    reference=_save_outcome(tmp_path/'checkpoints',data,outcome,nullcontext,lambda:False)
    return data,outcome,reference


def reduce_request(data,receipts, *, manifest=None):
    return dict(schema='native-analysis-unit-reduce/1',receipts=receipts,execution_slots=4,
        frozen_input=dict(analysis_fingerprint=data['analysis_fingerprint'],implementation=data['implementation'],
            kind='fence-gap',manifest=manifest or data['manifest']))


def test_reduce_only_assembles_ordered_windows_and_preserves_own_conclusions(tmp_path):
    a,first,ref_a=saved_unit(tmp_path/'a',source_id='a',rows=[window(2,source='a')])
    b,second,ref_b=saved_unit(tmp_path/'b',source_id='b',rows=[window(3,source='b')])
    manifest=dict(a['manifest'],sources=a['manifest']['sources']+b['manifest']['sources'],
        window_rows=b['rows']+a['rows'])
    # Cross-window population knobs must not enter independent-window inference.
    manifest['config']=dict(manifest['config'],max_comparison_candidates=-1)
    data=reduce_request(a,[ref_a,ref_b],manifest=manifest)
    before=copy.deepcopy(data)
    events=[]
    result=native_unit.reduce(data,progress=events.append)
    assert data==before
    assert_independent(result)
    assert [row['row'] for row in result['window_calculations']]==[3,2]
    expected={2:first['analysis']['window_calculations'][0],3:second['analysis']['window_calculations'][0]}
    for calculation in result['window_calculations']:
        original=expected[calculation['row']]
        for field in ('window','conclusion','frame_count','findings','observations','explanation_coverage'):
            assert calculation[field]==original[field]
        assert [item['primary_conclusion'] for item in calculation['details']]==[item['primary_conclusion'] for item in original['details']]
        assert {item['source_id'] for item in calculation['details']}=={calculation['window']['source_id']}
    assert result['trace_count']==2
    assert result['unit_count']==2
    assert len(result['receipt_index'])==2
    phases={event['phase'] for event in events}
    assert 'comparison_measurements' not in phases
    assert 'global_reduction' not in phases


def test_recovery_reuses_facts_with_each_window_label_and_input_identity(tmp_path):
    data=request(tmp_path,rows=[window(),window(3,name='Excel B',case='Case B',start=1060,end=1110)])
    cold=native_unit.execute(data)
    recovered=dict(data,input_assets=cold['continuation']['assets'])
    warm=native_unit.execute(recovered)
    assert _comparable_windows(warm['analysis']['window_calculations'])==_comparable_windows(cold['analysis']['window_calculations'])
    changed=copy.deepcopy(recovered);changed['manifest']['sources'][0]['sha256']='foreign-source'
    failed=native_unit.execute(changed)
    assert all(not item['details'] for item in failed['analysis']['window_calculations'])


@pytest.mark.parametrize('case',['digest','duplicate_conflict','source_owner','frozen_row','foreign_row'])
def test_window_reduction_retains_integrity_and_identity_errors(tmp_path,case):
    data,outcome,reference=saved_unit(tmp_path/'a')
    references=[reference]
    frozen=copy.deepcopy(data['manifest'])
    if case=='digest':reference['sha256']='0'*64
    elif case in ('duplicate_conflict','source_owner'):
        duplicate=copy.deepcopy(outcome);other=copy.deepcopy(data)
        if case=='duplicate_conflict':duplicate['analysis']['scope_findings'][0]['scope']['operation_name']='changed'
        else:
            other['unit_identity']='other-unit';duplicate['unit_identity']='other-unit';duplicate['receipt']['unit_identity']='other-unit'
            duplicate['receipt']['analysis_unit_identity']=other.get('analysis_unit_identity','other-unit')
        references.append(_save_outcome(tmp_path/'other-checkpoints',other,duplicate,nullcontext,lambda:False))
    elif case=='frozen_row':frozen['window_rows'][0]['operation_name']='changed'
    else:frozen['window_rows']=[]
    with pytest.raises((native_unit.NativeUnitRejected,RuntimeError)):
        native_unit.reduce(reduce_request(data,references,manifest=frozen))


def test_production_run_rows_preserves_excel_labels_and_resume(tmp_path):
    from perfsage.vnext.mode_execution import run_rows
    path=tmp_path/'production.ftrace';path.write_text(TRACE,encoding='utf-8')
    rows=[dict(window(source_row=41),trace=str(path)),dict(window(3,name='Excel B',case='Case B',
        start=1060,end=1110,source_row=42),trace=str(path))]
    for row in rows:row.pop('source_id')
    before=copy.deepcopy(rows);directory=tmp_path/'production-run'
    result=run_rows(rows,directory,kind='fence-gap',configuration=config(),workers=2)
    assert rows==before
    assert [item['window']['row'] for item in result['windows']]==[2,3]
    for calculation,original in zip(result['windows'],rows):
        for key in ('operation_name','test_case_name','source_row'):
            assert calculation['window'][key]==original[key]
        if original['row']==3:
            assert calculation['details']==[]
            assert calculation['frame_decision']['candidate_frames']==[]
            continue
        assert calculation['details']
        for finding in calculation['details']:
            assert finding['scope']['operation_name']==original['operation_name']
            assert finding['scope']['test_case_name']==original['test_case_name']
            assert finding['scope']['source_row']==original['source_row']
    assert_independent(result)
    checkpoint=next((directory/'native-unit-checkpoints').glob('window-source-*.json'))
    first_size=checkpoint.stat().st_size
    resumed=run_rows(rows,directory,kind='fence-gap',configuration=config(),workers=2)
    assert _comparable_windows(resumed['windows'])==_comparable_windows(result['windows'])
    assert resumed['frame_inventory']==result['frame_inventory']
    assert resumed['trace_count']==result['trace_count']
    assert_independent(resumed)
    assert rows==before
    assert checkpoint.stat().st_size < first_size*2
    for item in resumed['windows']:
        for detail in item['details']:
            for field in ('analysis_policy','supplementary_policy'):
                assert detail[field]['_native_execution']['continuation']=={}
    third=run_rows(rows,directory,kind='fence-gap',configuration=config(),workers=2)
    assert _comparable_windows(third['windows'])==_comparable_windows(result['windows'])
    assert checkpoint.stat().st_size < first_size*2


def test_window_cancellation_is_not_a_completed_result(tmp_path):
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.execute(request(tmp_path),cancelled=lambda:True)


def test_budget_exhaustion_preserves_failed_window_and_frozen_row(tmp_path):
    data=request(tmp_path)
    data['manifest']['config']['budgets']['max_events_per_trace']=1
    result=native_unit.execute(data)
    calculation=result['analysis']['window_calculations'][0]
    assert calculation['window']==data['rows'][0]
    assert not calculation['details']
    assert result['analysis']['sources'][0]['status']=='budget_exhausted'


def test_trace_clock_evidence_is_preserved_without_shifting_excel_window(tmp_path):
    data=request(tmp_path)
    source=data['manifest']['sources'][0]
    path=Path(source['path'])
    payload=TRACE.replace('idle-0 ( 0) [000] .... 1.200000000:',
        'com.demo.app-10 ( 10) [000] .... 1.190000000: trace_event_clock_sync: realtime_ts=1790000000000\n'
        'idle-0 ( 0) [000] .... 1.200000000:')
    path.write_text(payload,encoding='utf-8')
    source['sha256']=data['input_assets'][0]['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    result=native_unit.execute(data)
    alignment=result['diagnostics']['source_diagnostics'][0]['diagnostics']['clock_alignment']
    assert alignment['status']=='aligned'
    assert alignment['origin']=='trace_event_clock_sync'
    calculation=result['analysis']['window_calculations'][0]
    assert calculation['window']['start_ms']==1050
    assert calculation['window']['end_ms']==1125
    # The observed 1 ms before doFrame belongs to the unified work scope;
    # the original frame identity and the user's Excel window do not move.
    frame=calculation['frame_decision']['representative']
    pre=calculation['frame_decision']['pre_frame_scope']
    assert frame['start_ns']==1_001_000_000
    assert pre['pre_frame_included_ns']==1_000_000
    assert calculation['details'][0]['start_ns']==pre['included_start_ns']==1_000_000_000
    assert calculation['details'][0]['end_ns']==1_121_000_000


def test_real_excel_decoder_to_native_run_rows_publishes_given_labels(tmp_path):
    from zipfile import ZipFile
    from test_vnext_window_inputs import _workbook
    from perfsage.vnext.window_inputs import read_windows
    from perfsage.vnext.mode_execution import run_rows
    trace=tmp_path/'excel-source.ftrace';trace.write_text(TRACE,encoding='utf-8')
    workbook=tmp_path/'windows.xlsx'
    _workbook(workbook,trace=str(trace),start=1050,end=1125,include_scope=True)
    with ZipFile(workbook) as archive:
        members={name:archive.read(name) for name in archive.namelist()}
    name='xl/worksheets/sheet1.xml'
    members[name]=members[name].replace('阅读器'.encode('utf-8'),b'com.demo.app')
    with ZipFile(workbook,'w') as archive:
        for name,payload in members.items():archive.writestr(name,payload)
    rows=read_windows(workbook)
    assert rows[0]['test_case_name']=='播放用例'
    assert rows[0]['operation_name']=='点击播放'
    result=run_rows(rows,tmp_path/'excel-run',kind='fence-gap',configuration=config(),workers=1)
    assert result['windows'][0]['details']
    for finding in result['windows'][0]['details']:
        assert finding['scope']['test_case_name']=='播放用例'
        assert finding['scope']['operation_name']=='点击播放'
        assert finding['scope']['source_row']==2
