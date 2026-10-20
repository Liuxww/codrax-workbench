"""A pool role does not identify business; bounded recorded ownership does."""
import pytest
from perfsage.analysis.decision_kernel import supports
from perfsage.analysis.thread_business import infer,scope_context,merge_contexts,describe
from perfsage.analysis.results import _hypothesis_title,wait_evidence_text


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










