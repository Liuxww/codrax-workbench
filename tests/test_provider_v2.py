"""Synthetic boundary tests; these do not certify real-data provenance."""
from copy import deepcopy
import importlib.util
from pathlib import Path

import pandas as pd
import pytest


@pytest.fixture(autouse=True)
def capture_pipeline_logs(monkeypatch):
    # Other integration tests configure CLI logging with propagate=False.
    # Keep caplog assertions independent of suite execution order.
    import logging
    monkeypatch.setattr(logging.getLogger('perfsage.pipeline'), 'propagate', True)

from perfsage.provider_v2 import ProviderSession, ProviderContractError, priority_is_analyzable, validate_tree
from perfsage.trace_context import TraceQuery
from perfsage.progressive_facts import wakeup_tree_features


def function(name='work', start=1000):
    return dict(function_name=name,start_time_us=start,duration_us=500,children=[],running_time_ms=.4)


class Provider:
    def __init__(self):
        self.calls=[]
        self.opaque=object()
        self.operations=pd.DataFrame([dict(test_case_name='case',test_case_execution_id='one',operation_id='op',
            operation_name='open',operation_index=1,operation_type='click',operation_start_time_us=0,operation_duration_s=2)])
        self.frames=pd.DataFrame([dict(trace_id='t',frame_id=f'f{i}',application_name=app,test_case_name='case',
            test_case_execution_id='one',operation_id='op',process_name=app,thread_id=i+1,
            frame_start_time_us=i*40000,frame_duration_ms=120.0 if i==0 else 10.0,
            running_time_ms=5.0,is_display=True) for i,app in enumerate(['A','B'])])
        self.jank=self.frames.iloc[:1].copy()
        self.jank['oss_cause']='未知'
        self.jank['high_load_thread_data']=[self.opaque]
        self.events=pd.DataFrame([dict(test_case_name='case',test_case_execution_id='one',operation_id='op',
            thread_name='A',thread_id=1,event_type='click',event_start_time_us=0,event_end_time_us=None)])
        self.tree=dict(trace_id='t',frame_id='f0',
            main_thread=dict(thread_id=1,thread_name='A',function_trees=[function()]),
            render_thread=dict(thread_id=2,thread_name='RenderThread',function_trees=[]),
            wakeup_trees=[dict(thread_id=1,thread_name='A',start_time_us=1000,end_time_us=1500,
                sleep_time_ms=.5,children=[dict(thread_id=3,thread_name='worker',start_time_us=1000,
                blocked_duration_us=500,running_time_ms=.4,children=[])])])
    def list_applications(self): return [{'application_name':'A'}]  # B still must survive.
    def list_operations(self): return {'target':self.operations}
    def load_frames(self,**kwargs): self.calls.append(('frames',kwargs)); return self.frames
    def load_jank_frames(self,**kwargs): self.calls.append(('jank',kwargs)); return self.jank
    def load_events(self,**kwargs): self.calls.append(('events',kwargs)); return self.events
    def extract_frame_facts(self,**kwargs): self.calls.append(('extract',kwargs)); return deepcopy(self.tree)
    def extract_thread_interval_facts(self,**kwargs):
        self.calls.append(('thread',kwargs))
        return dict(**{k:v for k,v in kwargs.items() if k!='side'},function_trees=[function(start=kwargs['start_time_us'])])
    def convert_caller_data(self,raw_value):
        assert raw_value is self.opaque
        self.calls.append(('convert',None))
        return pd.DataFrame([dict(caller_name='lock',duration_us=250)])
    def convert_io_file_data(self,raw_value): return pd.DataFrame(columns=['file_name','access_count'])
    def convert_high_load_threads(self,raw_value):
        return pd.DataFrame([dict(process_name='worker',process_id=8,thread_name='worker',thread_id=9,
                                 cgroup='background',priority=101,cpu_load=500.0)])


def test_vnext_event_catalog_does_not_load_frame_tables():
    provider=Provider()
    rows=ProviderSession(provider).load_event_catalog()
    assert len(rows)==1
    assert rows[0]['side']=='target'
    assert rows[0]['event_type']=='click'
    assert rows[0]['operation_name']=='open'
    assert [name for name,_ in provider.calls]==['events']


def test_vnext_jank_catalog_loads_labels_without_full_frames_or_trace_facts():
    provider=Provider()
    rows=ProviderSession(provider).load_jank_frame_catalog(('target',))
    assert len(rows)==1
    assert rows[0]['side']=='target'
    assert rows[0]['frame_id']=='f0'
    assert rows[0]['operation_name']=='open'
    assert [name for name,_ in provider.calls]==['jank']


def test_normal_frame_number_identity_unchanged():
    p=Provider()
    case=ProviderSession(p).load_case('case',mode='optimization')
    assert [r['analysis_frame_id'] for r in case['target']['frames']]==['f0','f1']


def test_jank_different_timestamp_convention_keeps_normal_identity():
    p=Provider()
    p.jank['frame_start_time_us']=900000
    p.jank['thread_id']=987
    case=ProviderSession(p).load_case('case',mode='optimization')
    full=case['target']['frames'][0]; jank=case['target']['jank_frames'][0]
    assert full['analysis_frame_id']==jank['analysis_frame_id']=='f0'
    assert not full['frame_identity_requires_locator']
    assert full['frame_start_time_us']==0 and jank['frame_start_time_us']==900000


def test_report_operation_labels_strip_prefix_from_saved_input(tmp_path):
    import perfsage.scoped_preview as preview
    p=Provider()
    p.operations['operation_name']='source prefix&中间前缀& 浏览内容 '
    raw=dict(operations=p.operations,frames=p.frames,jank=p.jank,events=p.events)
    preview.generate_scope_previews(tmp_path,raw_tables={'target':raw},analysis_results=[])
    for name in ('application','test-case','operation'):
        html=(tmp_path/(name+'.html')).read_text(encoding='utf-8')
        assert 'source prefix' not in html and '中间前缀' not in html
    html=(tmp_path/'operation.html').read_text(encoding='utf-8')
    assert '<h2>浏览内容</h2>' in html and 'data-toc-tail="浏览内容"' in html
    assert '浏览内容' in (tmp_path/'test-case.html').read_text(encoding='utf-8')


def test_provider_arguments_logged_once_per_real_call(caplog):
    import json
    import logging
    from perfsage.diagnostics import ConsoleProgressFilter
    caplog.set_level(logging.INFO, logger='perfsage.pipeline')
    p=Provider(); s=ProviderSession(p)
    s.load_case('case',mode='optimization')
    s.load_case('case',mode='optimization')
    s.convert('caller',p.opaque)
    events=[(r,json.loads(r.getMessage())) for r in caplog.records
            if r.getMessage().startswith('{')]
    requests=[(r,e) for r,e in events if e.get('stage')=='provider_request']
    assert len(requests)==5  # catalog, three tables, one converter; cache is not a call
    frame=next(e for _,e in requests if e['method']=='load_frames')
    assert frame['arguments']==dict(side='target',test_case_name='case',test_case_execution_ids=['one'])
    conversion=next(e for _,e in requests if e['method']=='convert_caller_data')
    assert conversion['arguments']['raw_value']==dict(type='object',content='omitted')
    filter_=ConsoleProgressFilter()
    assert all(filter_.filter(r) for r,_ in requests)
    assert all(filter_.filter(r) for r,_ in requests)  # no throttling


def test_conversion_is_on_demand_cached_and_not_parsed():
    p=Provider(); s=ProviderSession(p)
    s.load_case('case',mode='optimization')
    assert not any(c[0]=='convert' for c in p.calls)
    first=s.convert('caller',p.opaque)
    first[0]['duration_us']=0
    assert s.convert('caller',p.opaque)[0]['duration_us']==250
    assert len([c for c in p.calls if c[0]=='convert'])==1
    assert s.convert('io_file',p.opaque)==[]
    high=s.convert('high_load_threads',p.opaque)[0]
    assert high['cpu_load']==500  # no frame-duration upper bound.
    assert not priority_is_analyzable(high['priority'])
    assert priority_is_analyzable(100)


def test_invalid_column_logs_actionable_location(caplog):
    p=Provider(); p.frames=p.frames.drop(columns=['operation_id'])
    with pytest.raises(ProviderContractError,match='operation_id'):
        ProviderSession(p).load_case('case',mode='optimization')
    assert 'target.frames' in caplog.text and 'missing columns: operation_id' in caplog.text


def test_identity_not_guessed_from_names():
    p=Provider(); p.jank.loc[0,'operation_id']='missing'
    with pytest.raises(ProviderContractError,match='no operation'):
        ProviderSession(p).load_case('case',mode='optimization')


def test_string_ids_keep_leading_zeros(caplog):
    p=Provider(); p.operations['operation_id']='00123'
    p.frames['operation_id']=123.0
    with pytest.raises(ProviderContractError,match='OPERATION_NOT_FOUND'):
        ProviderSession(p).load_case('case',mode='optimization')
    assert 'target.frames[0].operation_id' in caplog.text


def test_execution_mismatch_has_distinct_log(caplog):
    p=Provider()
    other=p.operations.copy()
    other['operation_id']='other'; other['test_case_execution_id']='two'
    p.operations=pd.concat([p.operations,other],ignore_index=True)
    p.frames['test_case_execution_id']='two'
    with pytest.raises(ProviderContractError,match='OPERATION_EXECUTION_MISMATCH'):
        ProviderSession(p).load_case('case',mode='optimization')
    assert 'target.frames[0].test_case_execution_id' in caplog.text
    assert 'stage=provider_association' in caplog.text
    assert '"candidate_count": 1' in caplog.text
    assert "'two'" in caplog.text and "'one'" in caplog.text


def test_missing_operation_logs_id_and_other_case_candidate_without_payload(caplog):
    p=Provider()
    other=p.operations.copy()
    other['test_case_name']='other-case'; other['operation_id']='missing-op'
    p.operations=pd.concat([p.operations,other],ignore_index=True)
    p.frames.loc[0,'operation_id']='missing-op'
    p.frames['caller_data']='SECRET_PAYLOAD'
    with pytest.raises(ProviderContractError):
        ProviderSession(p).load_case('case',mode='optimization')
    assert '"lookup_key": "missing-op"' in caplog.text
    assert "'other-case'" in caplog.text
    assert '"candidate_count": 1' in caplog.text
    assert '"source_row"' in caplog.text and '"implementation"' in caplog.text
    assert 'SECRET_PAYLOAD' not in caplog.text


@pytest.mark.parametrize('metric', [None, 0.5])
@pytest.mark.parametrize('mismatch', ['operation', 'execution'])
def test_association_error_after_valid_row_preserves_source_dataframe(caplog,metric,mismatch):
    p=Provider()
    p.frames['render_mean_cpu_supply']=metric
    if mismatch=='operation':
        p.frames.loc[1,'operation_id']='missing-second-row'
        code='OPERATION_NOT_FOUND'
    else:
        other=p.operations.copy()
        other['operation_id']='other'; other['test_case_execution_id']='two'
        p.operations=pd.concat([p.operations,other],ignore_index=True)
        p.frames.loc[1,'test_case_execution_id']='two'
        code='OPERATION_EXECUTION_MISMATCH'
    with pytest.raises(ProviderContractError,match=code):
        ProviderSession(p).load_case('case',mode='optimization')
    assert 'target.frames[1]' in caplog.text
    assert '"source_row"' in caplog.text
    assert "'f1'" in caplog.text


@pytest.mark.parametrize('value', [float(2**53),12.5,True])
def test_unsafe_numeric_operation_ids_rejected(value):
    p=Provider(); p.operations['operation_id']=value
    with pytest.raises(ProviderContractError,match='ID'):
        ProviderSession(p).list_operations()


def test_normalized_duplicate_operations_are_deduplicated():
    p=Provider()
    p.operations=pd.concat([p.operations,p.operations],ignore_index=True)
    p.operations['operation_id']=pd.Series([123,123.0],dtype=object)
    assert len(ProviderSession(p).list_operations()['target'])==1


def test_conflicting_operation_duplicates_log_and_continue(caplog):
    p=Provider()
    other=p.operations.copy(); other['operation_name']='conflict'
    p.operations=pd.concat([p.operations,other],ignore_index=True)
    result=ProviderSession(p).list_operations()['target']
    assert len(result)==1 and result[0]['operation_name']=='open'
    assert 'status=conflict' in caplog.text and 'operation_name' in caplog.text


def test_missing_baseline_is_not_zero():
    with pytest.raises(ProviderContractError,match='requested case missing'):
        ProviderSession(Provider()).load_case('case')


def test_no_target_jank_short_circuits_before_frames_events_and_baseline():
    p=Provider(); p.jank=p.jank.iloc[:0].copy()
    loaded=ProviderSession(p).load_case('case',skip_without_target_jank=True)
    assert loaded['skip_reason']=='target_no_jank'
    assert 'frames' not in loaded['target']
    assert [kind for kind,_ in p.calls]==['jank']


def test_jank_query_failure_is_not_treated_as_empty():
    p=Provider()
    def fail(**kwargs): raise OSError('database unavailable')
    p.load_jank_frames=fail
    with pytest.raises(OSError,match='database unavailable'):
        ProviderSession(p).load_case('case',skip_without_target_jank=True)


def test_duplicate_frames_degrade_keep_first(caplog):
    p=Provider(); p.frames=pd.concat([p.frames,p.frames.iloc[:1]],ignore_index=True)
    case=ProviderSession(p).load_case('case',mode='optimization')
    assert len(case['target']['frames'])==2
    assert 'reason=duplicate_frame' in caplog.text


def test_selected_blocker_uses_actual_id_and_interval():
    p=Provider(); s=ProviderSession(p)
    frame=s.extract_frame(side='target',trace_id='t',frame_id='f0')
    assert not any(k=='thread' for k,_ in p.calls)
    node=frame['wakeup_trees'][0]['children'][0]
    s.extract_thread(side='target',trace_id='t',thread_id=node['thread_id'],
        start_time_us=node['start_time_us'],end_time_us=node['start_time_us']+node['blocked_duration_us'])
    assert p.calls[-1][1]['thread_id']==3 and p.calls[-1][1]['end_time_us']==1500


def test_cycle_rejected():
    node=function(); node['children']=[node]
    with pytest.raises(ProviderContractError,match='cyclic'): validate_tree([node],'roots')


def wakeup_example():
    import json
    return json.loads((Path(__file__).resolve().parents[1]/'examples/provider_wakeup_forest_example.json').read_text(encoding='utf-8'))['wakeup_trees']


@pytest.mark.parametrize('mutation,location',[
    (lambda r:r[0].pop('end_time_us'),'end_time_us'),
    (lambda r:r[0].update(blocked_duration_us=30000),'blocked_duration_us'),
    (lambda r:r.append(deepcopy(r[0])),'thread_id'),
    (lambda r:r[0]['children'][0].update(start_time_us=999999),'children[0]'),
    (lambda r:r[0]['children'][0]['children'][0].update(blocked_duration_us=20000),'children[0].children[0]'),
])
def test_wakeup_contract_errors_report_exact_node(mutation,location,caplog):
    roots=wakeup_example(); mutation(roots)
    with pytest.raises(ProviderContractError) as error:
        validate_tree(roots,'wakeup_trees',wakeup=True)
    assert location in str(error.value)
    assert 'wakeup_trees' in caplog.text and location in caplog.text


def test_separate_thread_roots_and_unavailable_states_supported():
    roots=wakeup_example()
    roots.append(dict(thread_id=101,thread_name='RenderThread',start_time_us=1000000,end_time_us=1030000,children=[]))
    roots[0]['children'][1].pop('running_time_ms')
    validate_tree(roots,'wakeup_trees',wakeup=True)


def test_session_release_does_not_hold_prior_case_frames():
    s=ProviderSession(Provider()); s.load_case('case',mode='optimization'); s.release_case('case')
    assert set(s._cache)=={('operations',)}










def test_parallel_duplicate_requests_use_single_extraction():
    from concurrent.futures import ThreadPoolExecutor
    p=Provider(); s=ProviderSession(p)
    with ThreadPoolExecutor(max_workers=8) as pool:
        values=list(pool.map(lambda _:s.extract_frame(side='target',trace_id='t',frame_id='f0'),range(16)))
    assert len(p.calls)==1 and len(values)==16


def test_fork_catalogs_reuses_small_catalogs_but_isolates_heavy_case_state():
    p=Provider(); parent=ProviderSession(p)
    parent.list_applications(); parent.list_operations()
    child=parent.fork_catalogs()
    child.load_case('case',mode='optimization')
    assert ('operations',) in child._cache and ('operations',) in parent._cache
    assert not any(key and key[0]=='load_frames' for key in parent._cache)
    child.release_case('case')
    assert set(child._cache)=={('applications',),('operations',)}


def test_empty_target_frames_not_reported_as_success():
    p=Provider();p.frames=p.frames.iloc[:0];p.jank=p.jank.iloc[:0]
    result=ProviderSession(p).load_case('case',mode='optimization')
    assert result['target']['frames']==[]
    assert result['target']['jank_frames']==[]


def test_numeric_frame_identity_is_preserved_when_calling_source():
    p=Provider()
    p.frames['trace_id']=7
    p.jank['trace_id']=7
    p.tree['trace_id']=7
    s=ProviderSession(p);s.load_case('case',mode='optimization')
    s.extract_frame(side='target',trace_id='7',frame_id='f0')
    assert p.calls[-1][1]['trace_id']==7




