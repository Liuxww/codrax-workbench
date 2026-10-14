"""Prepare marker references; the native kernel owns reverse chain association.

This boundary never chooses root causes. Queries and the shared frame engine
consume the disjoint causal-stage scopes returned for each composition.
"""
import ctypes
import re
import numpy as np
from .decision_kernel import _bound

_MARKERS=re.compile(r'ReceiveVsync|CommitLayers|Render vsyncId|MarshRSTransactionData|RSMainThread::ProcessCommand|PresentFence_|doFrame|DrawFrames?|drawFrame|swapBuffers|presentAndGet(?:Frame|Release)Fences|setSfPresent|postComposition|onMessageRefresh|^commit$',re.I)

class _Marker(ctypes.Structure):
    _fields_=[(name,ctypes.c_int64) for name in ('start','end','tid','pid','id','parent')]+[
        ('name',ctypes.c_char_p),('thread',ctypes.c_char_p)]

def catalogue(raw):
    """Materialize only chain markers, once per trace, including compact indices."""
    saved=raw.get('_fence_chain_catalogue')
    if saved is not None:return saved
    names=raw.get('thread_names') or {};pids=raw.get('thread_process_ids') or {}
    if raw.get('_compact_index_path') and not raw.get('_compact_hydrated'):
        from ..trace_streamer import open_fact_index
        from ..native_trace import CompactTraceIndex
        with open_fact_index(raw,text_index_factory=CompactTraceIndex) as index:
            offsets=[row['name_offset'] for row in index.function_catalog() if _MARKERS.search(row['name'])]
            spans=index.select_functions(offsets) if offsets else []
        rows=[dict(row,name=row['function_name'],thread_id=int(row['owner_tid'])) for row in spans]
    else:
        rows=[dict(row,thread_id=int(tid)) for tid,spans in (raw.get('functions') or {}).items()
              for row in spans if _MARKERS.search(row.get('name') or '')]
    rows=[row for row in rows if row.get('marker_complete',True)]
    for row in rows:
        tid=row['thread_id'];pid=row.get('process_id',pids.get(str(tid),pids.get(tid,-1)))
        row['process_id']=int(pid) if pid is not None else -1
        row['thread_name']=str(names.get(str(tid),names.get(tid,'')))
    raw['_fence_chain_catalogue']=rows
    return rows

def resolve(raw,start_ns,end_ns,platform):
    from ..interval_ops import native_library
    library=native_library()
    if library is None or not hasattr(library,'perfsage_reverse_fence_chains') or _bound(library,'perfsage_fence_chain_abi',())()!=2:
        raise RuntimeError('Fence chain kernel unavailable; rebuild the C++ analysis library')
    rows=catalogue(raw);encoded=[]
    # Source IDs are opaque (some fact providers use textual IDs); intern them
    # only for ancestry. The native result references the original row positions.
    ids={str(row['id']):i for i,row in enumerate(rows) if row.get('id') is not None}
    names=raw.get('thread_names') or {}
    for i,row in enumerate(rows):
        name=row['name'].encode('utf-8');thread=row['thread_name']
        owner=str(names.get(str(row['process_id']),names.get(row['process_id'],'')))
        if 'surfaceflinger' in owner.lower():thread='SurfaceFlinger:'+thread
        encoded.append(_Marker(int(row['start_ns']),int(row['end_ns']),row['thread_id'],row['process_id'],
            ids.get(str(row.get('id')),-1),ids.get(str(row.get('parent_id')),-1),name,thread.encode('utf-8')))
    markers=(_Marker*len(encoded))(*encoded);output=np.empty((len(rows),22),dtype=np.int64);amount=ctypes.c_size_t()
    ip=ctypes.POINTER(ctypes.c_int64)
    code=_bound(library,'perfsage_reverse_fence_chains',(ctypes.POINTER(_Marker),ctypes.c_size_t,
        ctypes.c_int64,ctypes.c_int64,ctypes.c_int64,ip,ctypes.c_size_t,ctypes.POINTER(ctypes.c_size_t)))(
        markers,len(rows),int(start_ns),int(end_ns),{'harmony':0,'guest':1,'aosp':1,'all':2}[platform],
        output.ctypes.data_as(ip),len(rows),ctypes.byref(amount))
    if code:raise ValueError('Fence chain kernel rejected marker catalogue: %s'%code)
    chains=[];diagnostics=[]
    for packed in output[:amount.value]:
        comp,render,rs,app,draw,sf,fence,left,right,status=map(int,packed[:10])
        if status:
            diagnostics.append(dict(composition=rows[comp],
                rs_main=rows[rs] if rs>=0 else None,
                previous_application=rows[app] if app>=0 else None,
                status={1:'rs_chain_unresolved',2:'application_chain_unresolved',3:'chain_order_unresolved',4:'application_presentation_reused'}[status]))
            continue
        app_row=rows[app];match=re.search(r'doFrame\s+(\d+)',app_row['name'],re.I)
        vsync=re.search(r'vsyncId:(\d+)',app_row['name'])
        identity=int(match.group(1)) if match else (vsync.group(1) if vsync else None)
        application=dict(app_row,platform='android' if match else 'openharmony',
            do_frame_vsync_id=identity if match else None,frame_id=identity,relation='overlap',
            role='application',chain_index=len(chains))
        path=[(app,'application'),(draw,'render_thread'),(sf,'aosp_composition'),
            (rs,'rs_main'),(render,'rs_render'),(comp,'rs_composition')]
        stages=[]
        for j,(position,role) in enumerate(path):
            a,b=map(int,packed[10+j*2:12+j*2])
            if position<0 or b<=a:continue
            row=rows[position]
            stages.append(dict(row,role=role,platform=application['platform'],chain_index=len(chains),
                start_ns=a,end_ns=b,marker_start_ns=row['start_ns'],marker_end_ns=row['end_ns'],
                do_frame_vsync_id=application['do_frame_vsync_id'],frame_id=identity,
                chain_start_ns=left,chain_end_ns=right))
        if draw>=0 and stages:
            stages[0]['joint_application_render']=True
        chains.append(dict(application=application,stages=stages,start_ns=left,end_ns=right,
            hops=[rows[position] for position,role in path if position>=0],
            composition=rows[comp],fence=rows[fence],association='transaction_flags' if draw<0 else 'rs_vsync_aosp_presentation_order_exact_frame_id',
            timestamp_semantics='wait_return_upper_bound' if fence!=comp else 'composition_end'))
    return dict(chains=chains,diagnostics=diagnostics)

def impact_order(details):
    from ..interval_ops import native_library
    library=native_library();ip=ctypes.POINTER(ctypes.c_int64)
    rows=np.asarray([(item['frame']['start_ns'],item['frame']['end_ns'],int(round(item['impact_ms']*1e6)),
        int(item['evidence_status']=='supported')) for item in details],dtype=np.int64).reshape(-1,4)
    clipped=np.empty(len(details),dtype=np.int64);order=np.empty(len(details),dtype=np.int64)
    code=_bound(library,'perfsage_rank_fence_impacts',(ip,ctypes.c_size_t,ip,ip))(
        rows.ctypes.data_as(ip),len(rows),clipped.ctypes.data_as(ip),order.ctypes.data_as(ip))
    if code:raise ValueError('Fence impact kernel rejected stage evidence')
    return clipped,order
