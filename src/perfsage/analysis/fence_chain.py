"""Prepare marker references; the native kernel owns reverse chain association.

This boundary never chooses root causes. Queries and the shared frame engine
consume the thread scopes returned for each composition.
"""
import ctypes
import re
import weakref
import numpy as np
from .decision_kernel import _bound

_MARKERS=re.compile(r'ReceiveVsync|CommitLayers|Render vsyncId|MarshRSTransactionData|RSMainThread::ProcessCommand|PresentFence_|doFrame|DrawFrames?|drawFrame|swapBuffers|presentAndGet(?:Frame|Release)Fences|setSfPresent|postComposition|onMessageRefresh|^commit$',re.I)
ASSOCIATION_VERSION='fence-association/3-bounded-producer-range'


def delivery_cycles(raw,frames,compositions,scope,submissions,period):
    """Encode linked stage readiness; native owns cadence and missed-cycle tests."""
    from ..interval_ops import native_library
    library=native_library();ip=ctypes.POINTER(ctypes.c_int64)
    if not hasattr(library,'perfsage_delivery_cycle_abi') or _bound(library,'perfsage_delivery_cycle_abi',())()!=1:
        raise RuntimeError('Delivery cycle ABI unavailable; rebuild the C++ analysis library')
    def key(row):return tuple(row.get(k) for k in ('thread_id','start_ns','end_ns'))
    submitted={key(row):row for row in submissions.get('frame_submissions') or []}
    rows=[];names=[]
    for index,(frame,linked) in enumerate(zip(frames,compositions)):
        current_scope=scope[index] if isinstance(scope,list) else scope
        endpoint=current_scope.get('composition_b') or {};application=current_scope.get('frame_b') or {}
        comp=linked[0] if len(linked)==1 else {}
        submission=submitted.get(key(frame)) or {}
        render=submission.get('render_frames') or []
        ready=max([frame['end_ns']]+[row['end_ns'] for row in render])
        exact=bool(current_scope.get('status')==0 and comp and key(comp)==key(endpoint) and key(frame)==key(application)
                   and submission.get('status')!='render_identity_ambiguous')
        rows.append((frame['start_ns'],frame['end_ns'],ready,comp.get('start_ns',-1),comp.get('end_ns',-1),
            current_scope.get('gap_start_ns',-1),current_scope.get('gap_end_ns',-1),period,int(exact),comp.get('process_id',-1)))
        names.append(str(comp.get('name') or '').encode())
    packed=np.asarray(rows,dtype=np.int64).reshape(-1,10);output=np.empty(1+len(rows)*6,dtype=np.int64)
    strings=(ctypes.c_char_p*len(names))(*names)
    catalogue_rows,markers=_encode_catalogue(raw)
    status=_bound(library,'perfsage_delivery_cycles',(ip,ctypes.POINTER(ctypes.c_char_p),ctypes.c_size_t,
        ctypes.POINTER(_Marker),ctypes.c_size_t,ip))(
        packed.ctypes.data_as(ip),strings,len(rows),markers,len(catalogue_rows),output.ctypes.data_as(ip))
    if status:raise ValueError('Invalid delivery cycle facts')
    return dict(selected_frame=int(output[0]),basis='harmony_observed_vsync',
        timestamp_semantics='wait_return_upper_bound_or_composition_proxy',
        frames=[dict(thread_id=frame['thread_id'],start_ns=frame['start_ns'],end_ns=frame['end_ns'],
            usable=bool(row[0]),clock_source={0:'unavailable',1:'rs_signal_timestamp',2:'rs_receive_callback'}[int(row[0])],
            missed_cycles=int(row[1]),stage_mask=int(row[2]),period_ns=int(row[3]),
            expected_present_ns=int(row[4]),ready_ns=int(row[5]))
            for frame,row in zip(frames,output[1:].reshape(-1,6))])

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

def application_window_indices(frames,start,end,threshold):
    """Encode the original marker finder; selection belongs to the kernel."""
    from ..interval_ops import native_library
    library=native_library()
    if library is None or not hasattr(library,'perfsage_select_application_window'):
        raise RuntimeError('Application window kernel unavailable; rebuild the C++ analysis library')
    rows=np.asarray([(r['thread_id'],r['start_ns'],r['end_ns'],r.get('relation')=='prior',
        r.get('marker_complete',True),r.get('overlap_ns',0)) for r in frames],dtype=np.int64).reshape((-1,6))
    output=np.full(4,-1,dtype=np.int64);pointer=ctypes.POINTER(ctypes.c_int64)
    call=_bound(library,'perfsage_select_application_window',
        (pointer,ctypes.c_size_t,ctypes.c_int64,ctypes.c_int64,ctypes.c_int64,pointer))
    if call(rows.ctypes.data_as(pointer),len(rows),start,end,threshold,output.ctypes.data_as(pointer)):
        raise ValueError('Invalid application window selection')
    return [int(value) for value in output]


def legacy_fence_indices(frames,endpoints,start,end,threshold):
    from ..interval_ops import native_library
    library=native_library();pointer=ctypes.POINTER(ctypes.c_int64)
    if not hasattr(library,'perfsage_select_legacy_fence'):
        raise RuntimeError('Legacy Fence scope kernel unavailable; rebuild the C++ library')
    encoded=np.asarray([(r['thread_id'],r['start_ns'],r['end_ns'],r.get('marker_complete',True))
        for r in frames],dtype=np.int64).reshape((-1,4))
    markers=np.asarray(endpoints,dtype=np.int64).reshape((-1,8));output=np.full(8,-1,dtype=np.int64)
    call=_bound(library,'perfsage_select_legacy_fence',(pointer,ctypes.c_size_t,pointer,ctypes.c_size_t,
        ctypes.c_int64,ctypes.c_int64,ctypes.c_int64,pointer))
    if call(encoded.ctypes.data_as(pointer),len(encoded),markers.ctypes.data_as(pointer),len(markers),
            start,end,threshold,output.ctypes.data_as(pointer)):
        raise ValueError('Invalid legacy Fence scope facts')
    return [int(value) for value in output]


def match_application_frames(frames,chains):
    """Optional association to the original selected frame, decided natively."""
    from ..interval_ops import native_library
    library=native_library();pointer=ctypes.POINTER(ctypes.c_int64)
    if library is None or not hasattr(library,'perfsage_match_application_frames'):
        raise RuntimeError('Application chain matcher unavailable; rebuild the C++ analysis library')
    def encode(rows):
        return np.asarray([(r['thread_id'],r['start_ns'],r['end_ns']) for r in rows],dtype=np.int64).reshape((-1,3))
    selected=encode(frames);apps=encode([c['application'] for c in chains]);output=np.full(len(chains),-1,dtype=np.int64)
    call=_bound(library,'perfsage_match_application_frames',(pointer,ctypes.c_size_t,pointer,ctypes.c_size_t,pointer))
    if call(selected.ctypes.data_as(pointer),len(selected),apps.ctypes.data_as(pointer),len(apps),output.ctypes.data_as(pointer)):
        raise ValueError('Invalid application chain association')
    return [(i,int(owner)) for i,owner in enumerate(output) if owner>=0]


def composition_scopes(raw,frames,platform):
    """Restore CompThread identities selected by the shared native chain rules."""
    from ..fact_query_index import FactQueryIndex
    index=raw.get('_fact_query_index')
    if index is None: index=raw['_fact_query_index']=FactQueryIndex()
    rows=catalogue(raw)
    return index.composition_index(rows,platform,lambda:_CompositionIndex(raw,platform)).query(frames)


class _CompositionIndex:
    """Immutable numeric associations, registered once per source generation."""
    def __init__(self,raw,platform):
        from ..interval_ops import native_library
        self.library=native_library();self.pointer=ctypes.POINTER(ctypes.c_int64)
        if self.library is None or not hasattr(self.library,'perfsage_frame_composition_abi') or _bound(
                self.library,'perfsage_frame_composition_abi',())()!=1:
            raise RuntimeError('Frame composition matcher unavailable; rebuild the C++ analysis library')
        self.rows,markers=_encode_catalogue(raw);handle=ctypes.c_void_p()
        create=_bound(self.library,'perfsage_frame_composition_create',(ctypes.POINTER(_Marker),ctypes.c_size_t,
            ctypes.c_int64,ctypes.POINTER(ctypes.c_void_p)))
        if create(markers,len(self.rows),{'harmony':0,'openharmony':0,'guest':3,'aosp':1,'android':1,'all':2}[platform],
                  ctypes.byref(handle)):
            raise ValueError('Invalid composition marker catalogue')
        self.handle=handle
        free=self.library.perfsage_frame_composition_free
        free.argtypes=(ctypes.c_void_p,);free.restype=None
        self._release=weakref.finalize(self,free,handle)

    def query(self,frames):
        pointer=self.pointer
        selected=np.asarray([(r['thread_id'],r['start_ns'],r['end_ns']) for r in frames],dtype=np.int64).reshape(-1,3)
        output=np.full((len(frames),3),-1,dtype=np.int64)
        call=_bound(self.library,'perfsage_frame_composition_query',(ctypes.c_void_p,pointer,ctypes.c_size_t,pointer))
        if call(self.handle,selected.ctypes.data_as(pointer),len(frames),output.ctypes.data_as(pointer)):
            raise ValueError('Invalid frame composition association')
        return [[dict(self.rows[int(position)],start_ns=int(a),end_ns=int(b),
            role='composition',association='exact_application_reverse_chain')]
            if position>=0 else [] for position,a,b in output]


def fence_application_range(raw,appframes,start_ns,end_ns,threshold):
    """Locate the application frame range an over-threshold fence gap points back to.

    Anchors are taken at fence start time, the composition behind each anchor is
    the reverse link, and each end of the range is the AOSP frame preceding that
    composition. Selection stays native; Python only assembles the catalogue.
    """
    from ..interval_ops import native_library
    library=native_library();pointer=ctypes.POINTER(ctypes.c_int64)
    if library is None or not hasattr(library,'perfsage_fence_application_range'):
        raise RuntimeError('Fence application range kernel unavailable; rebuild the C++ analysis library')
    if not hasattr(library,'perfsage_fence_application_range_abi') or _bound(library,'perfsage_fence_application_range_abi',())()!=2:
        raise RuntimeError('Fence application range ABI mismatch; rebuild the C++ analysis library')
    if _bound(library,'perfsage_fence_chain_abi',())()!=6:
        raise RuntimeError('Fence chain kernel unavailable; rebuild the C++ analysis library')
    rows=catalogue(raw);names=raw.get('thread_names') or {}
    ids={str(row['id']):i for i,row in enumerate(rows) if row.get('id') is not None}
    encoded=[]
    for row in rows:
        name=row['name'].encode('utf-8');thread=row['thread_name']
        owner=str(names.get(str(row['process_id']),names.get(row['process_id'],'')))
        if 'surfaceflinger' in owner.lower():thread='SurfaceFlinger:'+thread
        encoded.append(_Marker(int(row['start_ns']),int(row['end_ns']),row['thread_id'],row['process_id'],
            ids.get(str(row.get('id')),-1),ids.get(str(row.get('parent_id')),-1),name,thread.encode('utf-8')))
    markers=(_Marker*len(encoded))(*encoded) if encoded else None
    frames=np.asarray([(r['thread_id'],r['start_ns'],r['end_ns'],r.get('marker_complete',True))
        for r in appframes],dtype=np.int64).reshape((-1,4))
    output=np.full(12,-1,dtype=np.int64)
    call=_bound(library,'perfsage_fence_application_range',(ctypes.POINTER(_Marker),ctypes.c_size_t,
        pointer,ctypes.c_size_t,ctypes.c_int64,ctypes.c_int64,ctypes.c_int64,pointer,ctypes.c_size_t))
    if call(markers,len(encoded),frames.ctypes.data_as(pointer) if len(frames) else None,len(frames),
            int(start_ns),int(end_ns),int(threshold),output.ctypes.data_as(pointer),12):
        raise ValueError('Fence application range kernel rejected the marker catalogue')
    value=[int(item) for item in output]
    catalogue_row=lambda index:rows[index] if index>=0 else None
    frame=lambda index:appframes[index] if index>=0 else None
    return dict(status=value[0],frame_a=frame(value[1]),frame_b=frame(value[2]),
        range_start_ns=value[3],range_end_ns=value[4],
        anchor_a=catalogue_row(value[5]),anchor_b=catalogue_row(value[6]),
        composition_a=catalogue_row(value[7]),composition_b=catalogue_row(value[8]),
        gap_start_ns=value[9],gap_end_ns=value[10],lookback_fence=catalogue_row(value[11]))


def busy_frame_scope(frame,previous_end,threshold,already_long,lower_bound,fact):
    """Transport measured gap facts to the shared native admission rule."""
    from ..interval_ops import native_library
    library=native_library();pointer=ctypes.POINTER(ctypes.c_int64)
    bounds=np.asarray([previous_end,frame['start_ns'],frame['end_ns'],threshold,already_long,lower_bound],dtype=np.int64)
    states=np.asarray([value for key,value in (fact.get('states_ns') or {}).items()
        if key.lower() in ('running','runnable','d','io','uninterruptible','io_wait')],dtype=np.int64)
    rows=[_Marker(int(r.get('start_ns',previous_end)),int(r.get('end_ns',frame['start_ns'])),
        int(frame['thread_id']),-1,-1,-1,str(r.get('name') or r.get('function_name') or '').encode(),b'')
        for r in fact.get('functions') or []]
    functions=(_Marker*len(rows))(*rows);out=np.empty(4,dtype=np.int64)
    if not hasattr(library,'perfsage_busy_frame_scope'):
        raise RuntimeError('Busy frame scope kernel unavailable; rebuild the C++ analysis library')
    call=_bound(library,'perfsage_busy_frame_scope',(pointer,pointer,ctypes.c_size_t,ctypes.POINTER(_Marker),ctypes.c_size_t,pointer))
    if call(bounds.ctypes.data_as(pointer),states.ctypes.data_as(pointer),len(states),functions,len(rows),out.ctypes.data_as(pointer)):
        raise ValueError('Invalid busy frame scope facts')
    return dict(promote=bool(out[0]),start_ns=int(out[1]),active_ns=int(out[2]),blocking_evidence=bool(out[3]))


def window_submission_status(frames,swaps,*,long_frame=False):
    """Encode exact application-frame submission facts; native decides the case."""
    from ..interval_ops import native_library
    frames=sorted(frames,key=lambda row:(row['start_ns'],row['end_ns'],row['thread_id']))
    key=lambda row:(row['thread_id'],row['start_ns'],row['end_ns'])
    submissions={key(row):row for row in swaps.get('frame_submissions') or []}
    codes={'submitted':2,'render_frame_not_observed':1,'no_buffer_submission_observed':1,'render_identity_ambiguous':3}
    rows=np.asarray([codes.get((submissions.get(key(frame)) or {}).get('status'),0) for frame in frames],dtype=np.int64)
    out=ctypes.c_int64();pointer=ctypes.POINTER(ctypes.c_int64)
    call=_bound(native_library(),'perfsage_window_submissions',(pointer,ctypes.c_size_t,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,pointer))
    if call(rows.ctypes.data_as(pointer),len(rows),int(swaps.get('attribution')=='same_process'),
            int(swaps.get('status')=='no_matching_render_thread'),int(bool(swaps.get('markers'))),int(long_frame),ctypes.byref(out)):
        raise ValueError('Invalid frame submission facts')
    return {0:'unknown',1:'application_not_submitted',2:'preceding_not_submitted',3:'submitted'}[out.value]


def _encode_catalogue(raw):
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
    return rows,(_Marker*len(encoded))(*encoded)


def resolve(raw,start_ns,end_ns,platform):
    from ..interval_ops import native_library
    library=native_library()
    if library is None or not hasattr(library,'perfsage_reverse_fence_chains') or _bound(library,'perfsage_fence_chain_abi',())()!=6:
        raise RuntimeError('Fence chain kernel unavailable; rebuild the C++ analysis library')
    rows,markers=_encode_catalogue(raw)
    output=np.empty((len(rows),24),dtype=np.int64);amount=ctypes.c_size_t()
    ip=ctypes.POINTER(ctypes.c_int64)
    code=_bound(library,'perfsage_reverse_fence_chains',(ctypes.POINTER(_Marker),ctypes.c_size_t,
        ctypes.c_int64,ctypes.c_int64,ctypes.c_int64,ip,ctypes.c_size_t,ctypes.POINTER(ctypes.c_size_t)))(
        markers,len(rows),int(start_ns),int(end_ns),{'harmony':0,'guest':3,'aosp':1,'all':2}[platform],
        output.ctypes.data_as(ip),len(rows),ctypes.byref(amount))
    if code:raise ValueError('Fence chain kernel rejected marker catalogue: %s'%code)
    chains=[];diagnostics=[];ledger=[]
    for packed in output[:amount.value]:
        comp,render,rs,app,draw,sf,fence,left,right,status=map(int,packed[:10])
        gap=dict(start_ns=int(packed[22]),end_ns=int(packed[23]),timestamp_semantics='wait_return_upper_bound' if fence!=comp else 'composition_end')
        ledger.append(dict(chain_index=len(chains) if status in (0,5) else -1,composition=rows[comp],fence_gap=gap,
            observed_hops=[dict(rows[position],role=role) for position,role in [(app,'application'),(draw,'render_thread'),(sf,'aosp_composition'),(rs,'rs_main'),(render,'rs_render'),(comp,'rs_composition'),(fence,'present')] if position>=0 and (role!='present' or fence!=comp)]))
        if status not in (0,5):
            diagnostics.append(dict(composition=rows[comp],fence_gap=gap,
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
                start_ns=a,end_ns=b,endpoint_interval=status==5,marker_start_ns=row['start_ns'],marker_end_ns=row['end_ns'],
                do_frame_vsync_id=application['do_frame_vsync_id'],frame_id=identity,
                chain_start_ns=left,chain_end_ns=right))
        if draw>=0 and stages and not any(stage['role']=='render_thread' for stage in stages):
            stages[0]['joint_application_render']=True
        chains.append(dict(application=application,fence_gap=gap,stages=stages,start_ns=left,end_ns=right,
            hops=[rows[position] for position,role in path if position>=0],
            composition=rows[comp],fence=rows[fence],association=('transaction_flags' if draw<0 else
                'comp_aosp_presentation_order_exact_frame_id' if platform=='guest' else 'rs_vsync_aosp_presentation_order_exact_frame_id'),
            timestamp_semantics='wait_return_upper_bound' if fence!=comp else 'composition_end'))
    return dict(chains=chains,diagnostics=diagnostics,composition_inventory=ledger)

def impact_order(details,restrict_gaps=False):
    from ..interval_ops import native_library
    library=native_library();ip=ctypes.POINTER(ctypes.c_int64);rows=[]
    for item in details:
        frame=item['frame'];gap=frame.get('fence_gap') or {}
        values=(frame['start_ns'],frame['end_ns'])
        if restrict_gaps:values+=(gap.get('start_ns',-1),gap.get('end_ns',-1))
        values+=(int(round(item['impact_ms']*1e6)),int(item['evidence_status']=='supported'))
        if restrict_gaps:values+=(_participants(item),int(frame.get('endpoint_interval',False)))
        rows.append(values)
    packed=np.asarray(rows,dtype=np.int64).reshape(-1,8 if restrict_gaps else 4)
    clipped=np.empty(len(details),dtype=np.int64);order=np.empty(len(details),dtype=np.int64)
    name='perfsage_rank_window_fence_impacts' if restrict_gaps else 'perfsage_rank_fence_impacts'
    code=_bound(library,name,(ip,ctypes.c_size_t,ip,ip))(
        packed.ctypes.data_as(ip),len(details),clipped.ctypes.data_as(ip),order.ctypes.data_as(ip))
    if code:raise ValueError('Fence impact kernel rejected stage evidence')
    return clipped,order


def select_window(result,threshold,raw=None):
    """Encode the narrow selection request; native kernel selects the path."""
    from ..interval_ops import native_library
    chains=result['chains'];ledger=result['composition_inventory'];ip=ctypes.POINTER(ctypes.c_int64)
    rows=[]
    for position,item in enumerate(ledger):
        index=item['chain_index'];gap=item['fence_gap']
        frames=chains[index]['hops'] if index>=0 else [dict(start_ns=0,end_ns=0)]
        rows.extend((position,index,gap['start_ns'],gap['end_ns'],frame['start_ns'],frame['end_ns']) for frame in frames)
    packed=np.asarray(rows,dtype=np.int64).reshape(-1,6);output=np.empty(4+len(ledger),dtype=np.int64)
    code=_bound(native_library(),'perfsage_select_fence_window',(ip,ctypes.c_size_t,ctypes.c_int64,ip,ctypes.c_size_t))(
        packed.ctypes.data_as(ip),len(rows),int(threshold),output.ctypes.data_as(ip),len(ledger))
    if code:raise ValueError('Fence window kernel rejected selection')
    frames=[chain['application'] for chain in chains] if raw is not None else []
    scopes=[dict(status=0,frame_b=chain['application'],composition_b=chain['composition'],
        gap_start_ns=chain['fence_gap']['start_ns'],gap_end_ns=chain['fence_gap']['end_ns']) for chain in chains] if raw is not None else []
    delivery=delivery_cycles(raw if raw is not None else {},frames,[[chain['composition']] for chain in chains] if raw is not None else [],
        scopes,{},max(1,int(threshold)//2))
    chosen=delivery['selected_frame']
    selected=[item['chain_index'] for item,selected in zip(ledger,output[4:]) if selected and item['chain_index']>=0]
    if chosen>=0 and chosen not in selected:selected.append(chosen)
    return dict(representative_chain=chosen,anomalous_gap_count=int(output[1]),delivery_cycles=delivery,
        gap_duration_ns=int(output[2]),selection_mode='typical_long_frame' if chosen>=0 else {0:'unverified',2:'multi_frame'}[int(output[3])],
        selected_chains=selected)


def explanation_coverage(details,budget):
    from ..interval_ops import native_library
    rows=[]
    for item in details:
        frame=item['frame'];gap=frame.get('fence_gap') or {};a=gap.get('start_ns',-1)
        rows.append((frame['start_ns'],frame['end_ns'],a,gap.get('end_ns',-1),int(round(item.get('unclipped_impact_ms',item['impact_ms'])*1e6)),int(item['evidence_status']=='supported'),_participants(item),int(frame.get('endpoint_interval',False))))
    packed=np.asarray(rows,dtype=np.int64).reshape(-1,8);output=np.empty(2,dtype=np.int64)
    ip=ctypes.POINTER(ctypes.c_int64)
    code=_bound(native_library(),'perfsage_fence_explanation_coverage',(ip,ctypes.c_size_t,ctypes.c_int64,ip))(
        packed.ctypes.data_as(ip),len(rows),int(budget),output.ctypes.data_as(ip))
    if code:raise ValueError('Fence coverage kernel rejected contributions')
    return dict(basis='anomalous_fence_gap_union',total_ns=int(budget),explained_ns=int(output[0]),
        unexplained_ns=int(output[1]),ratio=float(output[0])/budget if budget else None,
        status='measured' if budget else 'insufficient')


def _participants(item):
    # Encode participating identities; native owns the outside-scope bound.
    return max(1,len({row.get('thread_id',item['frame'].get('thread_id'))
        for row in (item.get('result') or {}).get('functions') or []}))
