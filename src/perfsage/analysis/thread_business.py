"""Bounded ownership facts -> native role/context -> presentation, not causality."""
import ctypes
import numpy as np
from .decision_kernel import _bound,supports

ROLES={1:'Binder 工作线程',2:'HwBinder 工作线程',3:'Vendor Binder 工作线程',
       4:'IPC 工作线程',5:'FFRT 工作线程',6:'libuv 工作线程',7:'通用线程池',
       8:'内核工作线程',9:'RPC 工作线程'}
BUSINESSES={1:'音视频编解码服务',2:'图形合成／渲染服务',3:'音频服务',4:'相机服务',
            5:'多媒体服务',6:'系统基础服务',7:'Android 系统服务',8:'进程启动服务',
            9:'服务管理',10:'访问权限服务',11:'硬件驱动框架'}


def infer(thread_name,process_name,*,process_id=None,status='resolved',source=None):
    if not supports('perfsage_thread_business'):return None
    from perfsage.interval_ops import native_library
    name=str(thread_name or '').encode('utf8');owner=str(process_name or '').encode('utf8')
    trusted=status=='resolved' and bool(owner) and process_name!='<...>'
    output=np.empty(2,dtype=np.int64)
    function=_bound(native_library(),'perfsage_thread_business',(
        ctypes.c_char_p,ctypes.c_size_t,ctypes.c_char_p,ctypes.c_size_t,
        ctypes.c_int64,ctypes.POINTER(ctypes.c_int64)))
    code=function(name,len(name),owner,len(owner),int(trusted),
                  output.ctypes.data_as(ctypes.POINTER(ctypes.c_int64)))
    if code:raise RuntimeError('invalid thread business facts: '+str(code))
    if not output[0]:return None
    return dict(thread_name=thread_name,role=ROLES[int(output[0])],
        process_id=process_id if status=='resolved' else None,
        process_name=process_name if trusted else None,
        business_context=BUSINESSES.get(int(output[1])),association_status=status,
        evidence_source=source,causal_claim=False,
        limitation='进程名仅说明所属服务／业务范围，具体请求或任务需结合区间内调用栈和任务点位确认')


def scope_context(raw,tid,functions,identity):
    """Prefer bounded recorded ownership; never parse a PID out of a thread name."""
    key=str(tid);name=(raw.get('thread_names') or {}).get(key,'')
    index=raw.get('_fact_query_index')
    classify=(index.thread_business_context if index is not None and
              hasattr(index,'thread_business_context') else infer)
    pids={int(row['process_id']) for row in functions if row.get('process_id') is not None
          and int(row['process_id'])>0 and not row.get('_process_identity_fallback')}
    aliases={int(pid) for pid in (raw.get('_thread_process_aliases') or {}).get(key,[])}
    mapped=(raw.get('thread_process_ids') or {}).get(key)
    if identity.get('status')=='multiple_incarnations' or len(pids)>1:
        return classify(name,None,status='ambiguous')
    if not pids:
        if len(aliases)>1:return classify(name,None,status='ambiguous')
        if mapped is not None and int(mapped)>0:pids.add(int(mapped))
        elif len(aliases)==1:pids.update(aliases)
    if not pids:return classify(name,None,status='unavailable')
    pid=next(iter(pids));catalog=raw.get('process_names') or {}
    if str(pid) in catalog:
        owner=catalog[str(pid)];source='recorded_process_name'
    else:
        owner=(raw.get('thread_names') or {}).get(str(pid));source='process_main_thread_comm'
    return classify(name,owner,process_id=pid,status='resolved',source=source)


def merge_contexts(parts):
    rows=[part.get('thread_business_context') for part in parts]
    rows=[row for row in rows if row]
    if not rows:return None
    if len(rows)==len(parts) and all(row==rows[0] for row in rows):return rows[0]
    first=rows[0]
    return dict(first,process_id=None,process_name=None,business_context=None,
                association_status='ambiguous',evidence_source='conflicting_interval_ownership')


def describe(context):
    owner=context.get('process_name');role=context['role']
    if owner:
        text='%s 属于进程 %s'%(context['thread_name'],owner)
        return '%s（%s%s）；具体请求／任务需结合调用栈确认' % (
            text,role,'，'+context['business_context']+'上下文' if context.get('business_context') else '')
    return '%s 是%s；%s，不能推断具体业务' % (context['thread_name'],role,
        '进程归属存在歧义' if context['association_status']=='ambiguous' else '未获取到所属进程名')
