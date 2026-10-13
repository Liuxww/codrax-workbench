"""A pool role does not identify business; bounded recorded ownership does."""
import pytest
from perfsage.analysis.decision_kernel import supports
from perfsage.analysis.thread_business import infer,scope_context,merge_contexts,describe
from perfsage.analysis.pipeline import analyze_observation
from perfsage.analysis.results import _hypothesis_title,wait_evidence_text
from perfsage.trace_pipeline_vnext import query_snapshot


@pytest.fixture(autouse=True)
def require_kernel():
    if not supports('perfsage_thread_business'):pytest.skip('thread context kernel unavailable')


@pytest.mark.parametrize('name,role',[
    ('Binder:123_1','Binder 工作线程'),('HwBinder:123_1','HwBinder 工作线程'),
    ('VndBinder:123_1','Vendor Binder 工作线程'),('OS_IPC_0_3171','IPC 工作线程'),
    ('OS_RPC_2','RPC 工作线程'),('ffrt_worker_0','FFRT 工作线程'),
    ('FFRT','FFRT 工作线程'),('ffrt_poller','FFRT 工作线程'),
    ('uv-worker','libuv 工作线程'),('ThreadPoolForeg','通用线程池'),
    ('pool-1-thread-1','通用线程池'),('TaskExecutor','通用线程池'),
    ('kworker/0:1','内核工作线程')])
def test_roles_preserve_original_names(name,role):
    context=infer(name,'foundation',process_id=90)
    assert context['thread_name']==name and context['role']==role and not context['causal_claim']
    assert context['business_context']==('系统基础服务' if role!='内核工作线程' else None)


@pytest.mark.parametrize('owner,business',[
    ('/system/bin/audioserver','音频服务'),('media.codec','音视频编解码服务'),
    ('media.swcodec','音视频编解码服务'),('android.hardware.media.omx@1.0-service','音视频编解码服务'),
    ('render_service','图形合成／渲染服务'),('SurfaceFlinger','图形合成／渲染服务'),
    ('camera_service','相机服务'),('media_service','多媒体服务'),
    ('foundation','系统基础服务'),('system_server','Android 系统服务'),
    ('appspawn','进程启动服务'),('samgr','服务管理'),('accesstoken_ser','访问权限服务'),
    ('hdf_host','硬件驱动框架')])
def test_process_level_context_not_specific_request(owner,business):
    context=infer('Binder:123_1',owner,process_id=90)
    assert context['business_context']==business
    assert '具体请求' in describe(context) and not context['causal_claim']


def test_package_or_unknown_process_is_not_guessed():
    context=infer('ffrt_worker_0','com.example.myapp',process_id=90)
    assert context['process_name']=='com.example.myapp' and context['business_context'] is None
    assert 'com.example.myapp' in describe(context)
    assert infer('businessBinderWorker','foundation') is None
    assert infer('FFRTracking','foundation') is None
    assert infer('com.example.app','foundation') is None
    assert infer('Binder:123_1',None,status='unavailable')['business_context'] is None
    ambiguous=infer('OS_IPC_0_3171','foundation',status='ambiguous')
    assert ambiguous['process_name'] is None and ambiguous['business_context'] is None


def facts():
    return dict(states={'1':[(0,20_000_000,'running')]},
        functions={'1':[dict(id=1,parent_id=None,name='work',process_id=90,
                           start_ns=0,end_ns=20_000_000)]},
        thread_names={'1':'ffrt_worker_0','90':'audio_server'},thread_process_ids={'1':90},quality=[])


def test_scope_prefers_marker_identity_and_explicit_process_name():
    raw=facts();raw['process_names']={'90':'foundation'}
    raw['_thread_process_aliases']={'1':[90,91]};raw['thread_process_ids']['1']=91
    context=scope_context(raw,1,raw['functions']['1'],{})
    assert context['process_id']==90 and context['business_context']=='系统基础服务'
    assert context['evidence_source']=='recorded_process_name'
    assert scope_context(raw,1,[],{})['association_status']=='ambiguous'
    assert scope_context(raw,1,[dict(process_id=91,_process_identity_fallback=True)],{})['association_status']=='ambiguous'
    assert scope_context(raw,1,raw['functions']['1']+[dict(process_id=91)],{})['association_status']=='ambiguous'
    assert scope_context(raw,1,raw['functions']['1'],{'status':'multiple_incarnations'})['association_status']=='ambiguous'
    raw['process_names']={'90':''}  # ambiguous process names must not use last main comm
    assert scope_context(raw,1,raw['functions']['1'],{})['business_context'] is None


def test_shared_query_and_rules_expose_context_without_changing_root():
    raw=facts();query=dict(thread_id=1,start_time_us=0,end_time_us=20000,analysis_depth='deep')
    result=query_snapshot(raw,[query],'numpy')[0]
    context=result['thread_business_context']
    assert context['process_id']==90 and context['business_context']=='音频服务'
    observation=dict(observation_id='context',thread_id=1,start_ns=0,end_ns=20_000_000)
    left=analyze_observation(observation,result)[0][0]
    without=dict(result);without.pop('thread_business_context')
    right=analyze_observation(observation,without)[0][0]
    assert _hypothesis_title(left)==_hypothesis_title(right)
    assert left['candidate_impact_ns']==right['candidate_impact_ns']
    assert left['thread_business_context']==context and 'audio_server' in wait_evidence_text(left)
    assert 'audio_server' in left['reason'] and 'audio_server' not in right['reason']
    assert raw['thread_names']['1']=='ffrt_worker_0'


def test_selected_cpu_competitors_keep_load_and_gain_owner_context():
    raw=facts();raw['states']['2']=[(0,20_000_000,'running')]
    raw['thread_names'].update({'2':'Binder:90_1'})
    raw['thread_process_ids']['2']=90
    query=dict(thread_id=1,start_time_us=0,end_time_us=20000,analysis_depth='deep')
    result=query_snapshot(raw,[query],'numpy')[0]
    item=next(row for row in result['resource_context']['top_running_threads'] if row['thread_id']==2)
    assert item['running_ns']==20_000_000 and item['thread_name']=='Binder:90_1'
    assert item['thread_business_context']['business_context']=='音频服务'


def test_generation_reuses_classification_but_not_ownership_or_mutable_output(monkeypatch):
    from perfsage.fact_query_index import FactQueryIndex
    from perfsage.analysis import thread_business
    original=thread_business.infer;calls=[]
    def counted(*args,**kwargs):
        calls.append(True);return original(*args,**kwargs)
    monkeypatch.setattr(thread_business,'infer',counted)
    raw=facts();raw['_fact_query_index']=FactQueryIndex()
    first=scope_context(raw,1,raw['functions']['1'],{})
    first['process_name']='changed output'
    second=scope_context(raw,1,raw['functions']['1'],{})
    assert second['process_name']=='audio_server' and len(calls)==1
    ambiguous=scope_context(raw,1,raw['functions']['1'],{'status':'multiple_incarnations'})
    assert ambiguous['process_name'] is None and len(calls)==2
    raw['thread_names']['90']='foundation'
    assert scope_context(raw,1,raw['functions']['1'],{})['business_context']=='系统基础服务'
    assert len(calls)==3


def test_context_cache_is_bounded_concurrent_and_reset_after_transfer():
    from concurrent.futures import ThreadPoolExecutor
    import pickle
    from perfsage.fact_query_index import FactQueryIndex
    index=FactQueryIndex()
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows=list(pool.map(lambda _:index.thread_business_context('Binder:90_1','foundation',process_id=90),range(32)))
    assert all(row==rows[0] for row in rows) and len(index._thread_contexts)==1
    for pid in range(4097):index.thread_business_context('ordinary','unknown',process_id=pid)
    assert len(index._thread_contexts)==4096
    restored=pickle.loads(pickle.dumps(index))
    assert not restored._thread_contexts
    assert restored.thread_business_context('Binder:90_1','foundation',process_id=90)==rows[0]


def test_sleep_business_detail_and_interval_conflicts():
    context=infer('OS_IPC_0_3171','foundation',process_id=90)
    result=dict(states_ns={'sleep':20_000_000},sleep_investigation=dict(
        segments=[dict(start_ns=0,end_ns=20_000_000)],top_blocker=dict(thread_id=2,
        thread_name='OS_IPC_0_3171',contribution_ns=20_000_000,
        representative_segment=dict(blocked_function='draw'),
        result=dict(states_ns={'running':20_000_000},thread_business_context=context,
                    functions=[dict(name='work',complete=True,start_ns=0,end_ns=20_000_000,
                                    states_ns={'running':20_000_000})]))))
    observation=dict(observation_id='sleep',thread_id=1,start_ns=0,end_ns=20_000_000)
    primary=analyze_observation(observation,result)[0][0]
    assert 'foundation' in wait_evidence_text(primary)
    assert 'foundation' in primary['reason']
    assert wait_evidence_text(primary).count('属于进程')==1
    assert primary['sleep_detail']['analysis_diagnostic']['thread_business_context']==context
    assert 'foundation' not in _hypothesis_title(primary)
    other=infer('OS_IPC_0_3171','audio_server',process_id=91)
    merged=merge_contexts([dict(thread_business_context=context),dict(thread_business_context=other)])
    assert merged['association_status']=='ambiguous' and merged['business_context'] is None
