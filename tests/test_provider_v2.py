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
from perfsage.provider_v2_bridge import ProviderV2Bridge, engine_contexts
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


@pytest.mark.parametrize('frame_id', [-1, 123])
def test_duplicate_frame_numbers_split_by_thread_and_timestamp(frame_id):
    p=Provider()
    p.frames['frame_id']=frame_id
    p.frames['application_name']='A'
    p.frames['process_name']='A'
    p.jank=p.frames.copy()
    session=ProviderSession(p)
    case=session.load_case('case',mode='optimization')
    frames=case['target']['frames']
    assert len({r['analysis_frame_id'] for r in frames})==2
    assert [r['analysis_frame_id'] for r in frames]==[r['analysis_frame_id'] for r in case['target']['jank_frames']]
    assert all(r['frame_id']==frame_id for r in frames)
    engine=engine_contexts(case)['A']['target']
    assert len({r['function_name'] for r in engine['frames']})==2
    with pytest.raises(ProviderContractError,match='FRAME_LOCATOR_REQUIRED'):
        session.extract_frame(side='target',trace_id='t',frame_id=frames[0]['analysis_frame_id'])
    assert not any(call[0]=='extract' for call in p.calls)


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


def test_fragment_merge_updates_frames_events_and_engine_operations():
    p=Provider()
    base=p.operations.iloc[0].to_dict()
    p.operations=pd.DataFrame([dict(base,operation_id=ident,operation_name=name,
        operation_index=index+10,operation_start_time_us=index*1000000)
        for index,(ident,name) in enumerate([('op','open'),('middle','xxx'),('end','open')])])
    p.frames.loc[0,'operation_id']='middle'
    p.frames['operation_name']='stale'
    p.jank=p.frames.iloc[:1].copy()
    p.events['operation_id']='end'
    session=ProviderSession(p)
    case=session.load_case('case',mode='optimization')
    for table in ('frames','jank_frames','events'):
        assert all(r['operation_name']=='open' and r['operation_index']==1 for r in case['target'][table])
    assert case['target']['frames'][0]['operation_id']=='middle'
    engine=engine_contexts(case)['A']['target']
    assert len(engine['operations'])==1
    assert engine['operations'][0]['source_operation_ids']==['op','middle','end']
    assert engine['frames'][0]['atom_scene_operate_id']=='middle'
    assert engine['frames'][0]['operation_ordinal']==1


def test_complete_catalog_canonicalizes_fragment_only_frames_and_events(tmp_path,monkeypatch):
    p=Provider()
    base=p.operations.iloc[0].to_dict()
    p.operations=pd.DataFrame([dict(base,operation_id=ident,operation_name=name,
        operation_index=0,operation_start_time_us=index*1000000,operation_duration_s=1)
        for index,(ident,name) in enumerate([
            ('start','first prefix&点击A'),('middle','unknown bad fragment'),
            ('end','different prefix& 点击A '),('transition','unmatched transition'),
            ('next','prefix&点击B'),('later','another prefix&点击A')])][::-1])
    # The only observed frame belongs to the middle fragment. Repair must use
    # the entire catalog, not only the operations containing returned frames.
    p.frames=p.frames.iloc[:1].copy()
    p.frames['operation_id']='middle'
    p.frames['operation_name']='wrong original value'
    p.frames['frame_start_time_us']=1100000
    p.jank=p.frames.copy()
    p.events['operation_id']='end'
    p.events['event_start_time_us']=2200000
    session=ProviderSession(p)
    case=session.load_case('case',mode='optimization')
    for table in ('frames','jank_frames','events'):
        item=case['target'][table][0]
        assert item['operation_name']=='点击A' and item['operation_index']==1
        assert item['operation_start_time_us']==0 and item['operation_end_time_us']==6000000
        assert item['operation_duration_s']==4
        assert item['operation_type']=='click'
    assert case['target']['frames'][0]['operation_id']=='middle'
    assert case['target']['events'][0]['operation_id']=='end'
    context=engine_contexts(case)['A']['target']
    for table in ('frames','jank_frames','events'):
        assert context[table][0]['atom_scene_operation']=='点击A'
        assert context[table][0]['operation_ordinal']==1
    operation=next(o for o in context['operations'] if o['atom_scene_operation']=='点击A')
    assert operation['source_operation_ids']==['start','middle','end','later']
    assert operation['operation_segments_us']==[[0,3000000],[5000000,6000000]]
    assert operation['atom_scene_duration']==4
    assert p.frames.iloc[0]['operation_name']=='wrong original value'
    assert 'operation_end_time_us' not in p.operations.columns
    import perfsage.scoped_preview as preview
    observed=[]
    render=preview.timeline
    def capture(sides,events,**kwargs):
        observed.append((sides,events))
        return render(sides,events,**kwargs)
    monkeypatch.setattr(preview,'timeline',capture)
    preview.generate_scope_previews(tmp_path,raw_tables={'target':dict(
        operations=case['target']['operations'],frames=case['target']['frames'],
        jank=case['target']['jank_frames'],events=case['target']['events'])},analysis_results=[])
    sides,events=observed[0]
    assert sides['target'][0]['_operation_start']==0
    assert [event['operation_id'] for event in events['target']]==['end']
    for name in ('application','test-case','operation'):
        html=(tmp_path/(name+'.html')).read_text(encoding='utf-8')
        assert 'first prefix' not in html and 'different prefix' not in html
    html=(tmp_path/'operation.html').read_text(encoding='utf-8')
    assert '<h2>点击A</h2>' in html and 'data-toc-tail="点击A"' in html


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


def test_missing_operation_type_inferred_after_merge():
    p=Provider()
    p.operations=p.operations.drop(columns=['operation_type'])
    p.operations['operation_name']='滑动列表'
    case=ProviderSession(p).load_case('case',mode='optimization')
    for table in ('operations','frames','jank_frames','events'):
        assert all(r['operation_type']=='swipe' for r in case['target'][table])
    assert engine_contexts(case)['A']['target']['frames'][0]['operation_type']=='swipe'


def test_catalog_overrides_all_operation_metadata_in_frames_and_events():
    p=Provider()
    p.operations['operation_index']=0
    p.operations['operation_name']='滑动列表'
    for field in ('operation_type','cur_page','next_page'):
        p.operations[field]=''
    for table in (p.frames,p.jank,p.events):
        for field in ('operation_name','operation_type','cur_page','next_page'):
            table[field]='stale'
        table['operation_index']=123
        table['operation_start_time_us']=999
        table['operation_duration_s']=999
    case=ProviderSession(p).load_case('case',mode='optimization')
    for table in ('frames','jank_frames','events'):
        for row in case['target'][table]:
            assert row['operation_name']=='滑动列表'
            assert row['operation_index']==1
            assert row['operation_type']=='swipe'
            assert row['cur_page'] is None and row['next_page'] is None
            assert row['operation_start_time_us']==0
            assert row['operation_duration_s']==2
            assert row['operation_id']=='op'
    assert case['target']['frames'][0]['frame_duration_ms']==120
    assert p.frames.iloc[0]['operation_name']=='stale'
    engine=engine_contexts(case)['A']['target']
    for table in ('frames','jank_frames','events','operations'):
        assert all(r['current_page'] is None and r['next_page'] is None for r in engine[table])


def test_case_read_is_lazy_cached_and_keeps_other_apps():
    p=Provider(); s=ProviderSession(p)
    s.list_applications(); s.list_operations()
    assert not p.calls
    case=s.load_case('case',mode='optimization')
    s.load_case('case',mode='optimization')
    assert len(p.calls)==3
    assert all('application_name' not in args for _,args in p.calls)
    contexts=engine_contexts(case)
    assert set(contexts)=={'A','B'}
    assert len(contexts['A']['target']['jank_frames'])==1
    assert not contexts['B']['target']['events']  # do not assign A's interaction to B.
    assert 'high_load_thread_data' not in contexts['A']['target']['jank_frames'][0]
    assert case['target']['jank_frames'][0]['high_load_thread_data'] is p.opaque
    assert contexts['A']['target']['jank_frames'][0]['oss_cause']=='未知'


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


@pytest.mark.parametrize('catalog_id,row_id', [(123,123.0),(123.0,123),('123',123.0)])
def test_numeric_operation_ids_join_across_dataframe_dtypes(catalog_id,row_id):
    p=Provider()
    p.operations['operation_id']=catalog_id
    for table in (p.frames,p.jank,p.events):
        table['operation_id']=row_id
    loaded=ProviderSession(p).load_case('case',mode='optimization')
    assert len(loaded['target']['frames'])==2
    assert str(loaded['target']['operations'][0]['operation_id'])=='123'
    assert str(loaded['target']['frames'][0]['operation_id'])=='123'
    assert engine_contexts(loaded)['A']['target']['jank_frames']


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


def test_operation_id_reused_across_executions():
    p=Provider()
    other=p.operations.copy()
    other['test_case_execution_id']='two'
    other['operation_name']='滑动列表'
    p.operations=pd.concat([p.operations,other],ignore_index=True)
    p.frames.loc[1,'test_case_execution_id']='two'
    case=ProviderSession(p).load_case('case',mode='optimization')
    assert len(case['target']['operations'])==2
    assert case['target']['frames'][1]['operation_name']=='滑动列表'
    contexts=engine_contexts(case)
    assert contexts['B']['target']['frames'][0]['atom_scene_operation']=='滑动列表'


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


def test_both_fact_queries_extract_frame_once_no_synthetic_slices():
    p=Provider(); b=ProviderV2Bridge(ProviderSession(p))
    queries=[TraceQuery(str(i),{'trace_path_id':'t','function_name':'f0'},kind,'traverse')
             for i,kind in enumerate(b.capabilities())]
    result=b.query_batch(queries)
    assert all(r.status=='available' for r in result)
    assert len(p.calls)==1
    wake=result[1].facts[0]
    assert wake['roots'][0]['scheduler_slices']==[]
    assert wake['roots'][0]['scheduler_totals_us']=={'sleep':500}
    features=wakeup_tree_features(wake)
    assert any(f['dependency_thread']=='worker' and f['scheduler_state_us']=={'running':400} for f in features)
    assert 'function_trees' not in wake['roots'][0]


def test_extract_failure_not_cached_or_changed_to_empty():
    p=Provider(); original=p.extract_frame_facts
    def fail(**kwargs): raise OSError('unavailable')
    p.extract_frame_facts=fail
    b=ProviderV2Bridge(ProviderSession(p))
    q=TraceQuery('q',{'trace_path_id':'t','function_name':'f0'},'frame_call_tree','traverse')
    assert b.query_batch([q])[0].status=='error'
    p.extract_frame_facts=original
    assert b.query_batch([q])[0].status=='available'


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


def test_trace_batch_groups_frames_reuses_cache_and_keeps_sides_separate():
    from perfsage.analysis_fact_access import PreferredFactProvider
    p=Provider(); calls=[]
    def batch(*,side,trace_id,frame_ids):
        calls.append((side,trace_id,list(frame_ids)))
        return [dict(deepcopy(p.tree),trace_id=trace_id,frame_id=fid) for fid in reversed(frame_ids)]
    p.extract_frame_facts_batch=batch
    session=ProviderSession(p)
    bridge=PreferredFactProvider(ProviderV2Bridge(session))
    queries=[TraceQuery(str(i),{'trace_path_id':trace,'function_name':fid},kind,'traverse',side=side)
             for i,(side,trace,fid,kind) in enumerate([
                 ('target','t','f0','frame_call_tree'),('target','t','f0','frame_wakeup_tree'),
                 ('target','t','f1','frame_call_tree'),('baseline','t','f0','frame_call_tree'),
                 ('target','other','f2','frame_call_tree')])]
    results=bridge.query_batch(queries)
    assert all(r.status=='available' for r in results)
    # Trace groups are intentionally independent and concurrent.  Verify the
    # grouping and side isolation, not the nondeterministic thread start order.
    assert sorted(calls,key=lambda row:(row[1]!='t',row[0]!='target',row[0],row[1]))==[
        ('target','t',['f0','f1']),('baseline','t',['f0']),('target','other',['f2'])]
    bridge.query_batch(queries)
    session.extract_frame(side='target',trace_id='t',frame_id='f1')
    assert len(calls)==3
    session.extract_frames(side='target',trace_id='t',frame_ids=['f1','f3'])
    assert calls[-1]==('target','t',['f3'])


def test_failed_trace_batch_not_cached_and_other_trace_still_available():
    p=Provider(); attempts=[]
    def batch(*,side,trace_id,frame_ids):
        attempts.append(trace_id)
        if trace_id=='bad': return []
        return [dict(deepcopy(p.tree),trace_id=trace_id,frame_id=fid) for fid in frame_ids]
    p.extract_frame_facts_batch=batch
    bridge=ProviderV2Bridge(ProviderSession(p))
    queries=[TraceQuery(t,{'trace_path_id':t,'function_name':'f0'},'frame_call_tree','traverse') for t in ('bad','good')]
    assert [r.status for r in bridge.query_batch(queries)]==['error','available']
    bridge.query_batch(queries)
    assert attempts==['bad','good','bad']


def wakeup_example():
    import json
    return json.loads((Path(__file__).resolve().parents[1]/'examples/provider_wakeup_forest_example.json').read_text(encoding='utf-8'))['wakeup_trees']


def test_scope_root_not_counted_and_repeated_blocking_events_preserved():
    roots=wakeup_example()
    validate_tree(roots,'wakeup_trees',wakeup=True)
    p=Provider(); p.tree['wakeup_trees']=roots
    b=ProviderV2Bridge(ProviderSession(p))
    q=TraceQuery('wake',{'trace_path_id':'t','function_name':'f0'},'frame_wakeup_tree','traverse')
    result=b.query_batch([q])[0]
    assert result.status=='available'
    wake=result.facts[0]
    root=wake['roots'][0]
    assert root['analysis_scope_root'] is True
    assert root['dependency_end_time_us']==1030000
    assert len(root['children'])==2
    assert root['scheduler_slices']==[]
    features=wakeup_tree_features(wake)
    assert len(features)==2
    assert all(f['blocked_thread']!='<frame_root>' for f in features)
    worker=next(f for f in features if f['dependency_thread']=='WorkerA')
    assert worker['blocked_thread']=='MainThread'
    assert worker['occurrences']==2
    assert worker['dependency_duration_us']==13000
    assert worker['scheduler_state_us']['running']==7000
    assert worker['scheduler_state_us']['sleep']==5000
    assert worker['scheduler_state_us']['runnable']==1000
    nested=next(f for f in features if f['dependency_thread']=='WorkerB')
    assert nested['blocked_thread']=='WorkerA'
    assert nested['dependency_duration_us']==5000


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


def test_new_entry_runs_analysis_and_generates_report(tmp_path):
    script=Path(__file__).resolve().parents[1]/'scripts/run_live_case_analysis.py'
    spec=importlib.util.spec_from_file_location('provider_entry',script)
    entry=importlib.util.module_from_spec(spec); spec.loader.exec_module(entry)
    p=Provider()
    result=entry.run(p,tmp_path)
    assert result['status']=='PASS',result
    assert Path(result['report_path']).is_file()
    page=Path(result['report_path']).read_text(encoding='utf-8')
    for name in ('overview','root-cause','application','test-case','operation','frame'):
        assert 'id="page-'+name+'"' in page
    assert Path(result['index_path']).name=='index.html'
    import json
    saved=json.loads(Path(result['results'][0]['report_inputs']).read_text(encoding='utf-8'))
    assert len(saved['raw']['target']['jank'])==1
    assert 'high_load_thread_data' not in saved['raw']['target']['jank'][0]
    assert any(a.get('frame_results') for a in saved['analyses'])
    assert (Path(result['report_path']).parent/'scope_fragments.json').is_file()
    assert result['results'][0]['completed_cases']==2  # includes B, absent from application directory.
    assert len([c for c in p.calls if c[0]=='frames'])==1


@pytest.mark.parametrize('stage', ['first', 'all'])
def test_new_entry_analyzes_jank_without_claiming_full_frames(tmp_path, stage, monkeypatch):
    import json
    script=Path(__file__).resolve().parents[1]/'scripts/run_live_case_analysis.py'
    spec=importlib.util.spec_from_file_location('provider_jank_only_entry',script)
    entry=importlib.util.module_from_spec(spec); spec.loader.exec_module(entry)
    p=Provider(); p.frames=p.frames.iloc[:0]
    inventories=[]
    original_inventory=entry.source_inventory
    def capture_inventory(context):
        observed=context['target']['frames']
        assert len(observed)==1 and observed[0]['frame_source']=='jank_only'
        inventory=original_inventory(context)
        inventories.append(inventory)
        return inventory
    monkeypatch.setattr(entry,'source_inventory',capture_inventory)

    result=entry.run(p,tmp_path,stage=stage,workers=1)

    assert result['status']=='PASS',result
    case=result['results'][0]
    assert case['status']=='PASS' and case['completed_cases']==1
    assert case['failed_cases']==0
    assert inventories[0]['frame_keys']==['t::f0'] and inventories[0]['count']==1
    saved_path=Path(case['report_inputs'])
    saved=json.loads(saved_path.read_text(encoding='utf-8'))
    assert saved['raw']['target']['frames']==[]
    assert len(saved['raw']['target']['jank'])==1
    assert saved['raw']['target']['jank'][0]['full_frame_association']=='unconfirmed'
    acceptance=json.loads((saved_path.parent/'acceptance.json').read_text(encoding='utf-8'))
    assert acceptance['expected_cases']==1 and acceptance['status']=='PASS'
    audit=acceptance['cases'][0]
    assert audit['input_jank_count']==1 and audit['issues']==[]
    assert audit['input_identity_digest']==inventories[0]['identity_digest']
    if stage=='all':
        assert sum(audit['frame_status_counts'].values())==1
        assert len(saved['analyses'][0]['frame_results'])==1
    else:
        assert [row['frame_key'] for row in saved['analyses'][0]['frame_plan']]==['t::f0']
    assert Path(result['report_path']).is_file()


def test_new_entry_still_skips_target_without_jank(tmp_path):
    script=Path(__file__).resolve().parents[1]/'scripts/run_live_case_analysis.py'
    spec=importlib.util.spec_from_file_location('provider_no_jank_entry',script)
    entry=importlib.util.module_from_spec(spec); spec.loader.exec_module(entry)
    p=Provider(); p.jank=p.jank.iloc[:0]
    result=entry.run(p,tmp_path,workers=1)
    assert result['status']=='PASS',result
    case=result['results'][0]
    assert case['status']=='SKIPPED' and case['reason']=='目标无丢帧'
    assert case['completed_cases']==case['failed_cases']==0
    assert [name for name,_ in p.calls]==['jank']
    assert 'report_inputs' not in case


def test_new_entry_loads_independent_cases_concurrently(tmp_path):
    from threading import Barrier
    script=Path(__file__).resolve().parents[1]/'scripts/run_live_case_analysis.py'
    spec=importlib.util.spec_from_file_location('provider_parallel_entry',script)
    entry=importlib.util.module_from_spec(spec); spec.loader.exec_module(entry)
    barrier=Barrier(2)
    class MultiCaseProvider(Provider):
        def __init__(self):
            super().__init__()
            second_ops=self.operations.copy()
            second_ops['test_case_name']='case-2'; second_ops['operation_id']='op-2'
            self.operations=pd.concat([self.operations,second_ops],ignore_index=True)
            second_frames=self.frames.copy()
            second_frames['test_case_name']='case-2'; second_frames['operation_id']='op-2'
            second_frames['trace_id']='t-2'
            self.frames=pd.concat([self.frames,second_frames],ignore_index=True)
            self.jank=self.frames.iloc[:0].copy(); self.jank['oss_cause']=pd.Series(dtype=object)
            second_events=self.events.copy()
            second_events['test_case_name']='case-2'; second_events['operation_id']='op-2'
            self.events=pd.concat([self.events,second_events],ignore_index=True)
        def load_frames(self,**kwargs):
            barrier.wait(timeout=5)
            return self.frames[self.frames.test_case_name==kwargs['test_case_name']].copy()
        def load_jank_frames(self,**kwargs): return self.jank.copy()
        def load_events(self,**kwargs):
            return self.events[self.events.test_case_name==kwargs['test_case_name']].copy()
    result=entry.run(MultiCaseProvider(),tmp_path,stage='first',workers=1,case_workers=2)
    assert result['status']=='PASS',result
    assert [item['test_case_name'] for item in result['results']]==['case','case-2']


@pytest.mark.parametrize('comparison', [False, True])
def test_first_stage_skips_frame_review_and_keeps_frame_inventory(tmp_path, comparison, monkeypatch):
    import json
    script=Path(__file__).resolve().parents[1]/'scripts/run_live_case_analysis.py'
    spec=importlib.util.spec_from_file_location('provider_first_entry',script)
    entry=importlib.util.module_from_spec(spec); spec.loader.exec_module(entry)
    p=Provider()
    if comparison:
        p.list_operations=lambda: {'target':p.operations,'baseline':p.operations.copy()}
    def forbidden(*args, **kwargs):
        pytest.fail('first stage must not execute the second-stage frame plan')
    monkeypatch.setattr('perfsage.case_analysis_batch.FramePlanExecutor.run', forbidden)
    result=entry.run(p,tmp_path,stage='first')
    assert result['status']=='PASS', result
    assert result['analysis_stage']=='first'
    assert Path(result['report_path']).is_file()
    assert {'frames','jank','events'} <= set(c[0] for c in p.calls)
    assert not list(tmp_path.rglob('feedback.json'))
    assert not list(tmp_path.rglob('frames.json'))
    analyses=[json.loads(path.read_text(encoding='utf-8')) for path in tmp_path.rglob('analysis.json')]
    assert len(analyses)==2
    assert {p['frame_key'] for a in analyses for p in a['frame_plan']}=={'t::f0'}
    assert all('investigations' in a and 'review' in a for a in analyses)
    from perfsage.live_case_audit import audit_live_result
    report=result['results'][0]['report_path']
    index=json.loads((Path(report).parent/'index.json').read_text(encoding='utf-8'))
    for case in index['cases']:
        a=json.loads(Path(case['stages']['analysis']).read_text(encoding='utf-8'))
        inventory={'frame_keys':[p['frame_key'] for p in a['frame_plan']],
                   'count':len(a['frame_plan']), 'identity_digest':'test'}
        single=dict(cases=[case],report_path=report)
        assert audit_live_result(single,inventory)['status']=='FAIL'  # full gate remains strict
        a['frame_plan'].append(dict(frame_key='invented'))
        Path(case['stages']['analysis']).write_text(json.dumps(a),encoding='utf-8')
        audit=audit_live_result(single,inventory,analysis_stage='first')
        assert any(i['code']=='FRAME_PLAN_COVERAGE_MISMATCH' for i in audit['issues'])


def test_comparison_reads_both_sides_without_merging_execution_timelines():
    p=Provider()
    p.list_operations=lambda: {'target':p.operations,'baseline':p.operations.copy()}
    s=ProviderSession(p)
    case=s.load_case('case')
    assert len(p.calls)==6
    assert {args['side'] for _,args in p.calls}=={'target','baseline'}
    assert engine_contexts(case)['A']['baseline']['frames'][0]['test_scene_trial_id']=='one'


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


def test_empty_full_frames_with_jank_retained_for_analysis(caplog):
    p=Provider();p.frames=p.frames.iloc[:0]
    case=ProviderSession(p).load_case('case',mode='optimization')
    assert case['target']['frames']==[]
    assert len(case['target']['jank_frames'])==1
    assert case['target']['jank_frames'][0]['full_frame_association']=='unconfirmed'
    context=engine_contexts(case)['A']['target']
    assert len(context['frames'])==len(context['jank_frames'])==1
    assert context['frames'][0]['frame_source']=='jank_only'
    assert 'action=retain_jank' in caplog.text


def test_unmatched_jank_does_not_overwrite_full_or_disappear():
    p=Provider(); p.jank['frame_start_time_us']=2_000_000
    case=ProviderSession(p).load_case('case',mode='optimization')
    assert len(case['target']['frames'])==2
    full=case['target']['frames'][0]; jank=case['target']['jank_frames'][0]
    assert full['analysis_frame_id']!=jank['analysis_frame_id']
    context=engine_contexts(case)['A']['target']
    assert len(context['frames'])==2
    assert len({r['function_name'] for r in context['frames']})==2


def test_numeric_frame_identity_is_preserved_when_calling_source():
    p=Provider()
    p.frames['trace_id']=7
    p.jank['trace_id']=7
    p.tree['trace_id']=7
    s=ProviderSession(p);s.load_case('case',mode='optimization')
    s.extract_frame(side='target',trace_id='7',frame_id='f0')
    assert p.calls[-1][1]['trace_id']==7


def test_single_formal_entry_uses_current_provider_contract():
    import subprocess
    import sys
    root=Path(__file__).resolve().parents[1]
    assert not (root/'scripts/run_provider_analysis.py').exists()
    result=subprocess.run([sys.executable,str(root/'scripts/run_live_case_analysis.py'),'--help'],
                          capture_output=True,text=True,timeout=30)
    assert result.returncode==0
    assert '--provider-root' in result.stdout and 'create_provider()' in result.stdout
    assert '--dataset-id' not in result.stdout and '--app-name' not in result.stdout


@pytest.mark.parametrize('current,next_page',[('首页','详情页'),('列表','列表'),(None,None),('unknown','待调整')])
def test_operation_pages_are_preserved_without_inference(current,next_page):
    p=Provider()
    p.operations['cur_page']=current
    p.operations['next_page']=next_page
    context=engine_contexts(ProviderSession(p).load_case('case',mode='optimization'))['A']['target']
    for table in ('operations','frames','jank_frames','events'):
        assert context[table][0]['current_page']==current
        assert context[table][0]['next_page']==next_page
    assert 'current_page' not in p.operations.columns


@pytest.mark.parametrize('render_supply',[0.0,0.8,None])
def test_render_supply_disabled_without_disabling_other_metrics(render_supply):
    p=Provider()
    for table in (p.frames,p.jank):
        table['mean_cpu_supply']=0.7
        table['render_mean_cpu_supply']=render_supply
        table['render_running_time_ms']=3.0
    context=engine_contexts(ProviderSession(p).load_case('case',mode='optimization'))['A']['target']
    for table in ('frames','jank_frames'):
        row=context[table][0]
        assert 'rt_mean_supply' not in row
        assert row['mean_supply']==0.7
        assert row['rt_running_time']==3.0
