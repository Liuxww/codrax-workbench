"""Synthetic boundary tests; these do not certify real-data provenance."""
from copy import deepcopy
import importlib.util
from pathlib import Path

import pandas as pd
import pytest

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
            wakeup_trees=[dict(thread_id=1,thread_name='A',start_time_us=1000,blocked_duration_us=500,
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


def test_missing_baseline_is_not_zero():
    with pytest.raises(ProviderContractError,match='requested case missing'):
        ProviderSession(Provider()).load_case('case')


def test_duplicate_frames_rejected():
    p=Provider(); p.frames=pd.concat([p.frames,p.frames.iloc[:1]],ignore_index=True)
    with pytest.raises(ProviderContractError,match='duplicate'):
        ProviderSession(p).load_case('case',mode='optimization')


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
    assert result['results'][0]['completed_cases']==2  # includes B, absent from application directory.
    assert len([c for c in p.calls if c[0]=='frames'])==1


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


def test_empty_target_frames_not_reported_as_success():
    p=Provider();p.frames=p.frames.iloc[:0];p.jank=p.jank.iloc[:0]
    with pytest.raises(ProviderContractError,match='no frames'):
        ProviderSession(p).load_case('case',mode='optimization')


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
