"""Observed main/render frame identity and compact drawing behavior."""
from collections import defaultdict
import re

from .frame_behavior_context import enrich_frames
from .aosp_frame_identity import DRAW_FRAME as DRAW




def attach_render_context(frames, raw, *, function_index=None):
    functions=raw.get('functions') or {}
    pids=raw.get('thread_process_ids') or {}
    if function_index is None:
        from .frame_function_index import FrameFunctionIndex
        function_index=FrameFunctionIndex(functions)
    draws=function_index.draws()
    associations=[];thread_votes=defaultdict(set)
    for f in frames:
        if f.get('_frame_platform')=='harmony':continue
        pid=pids.get(str(f['thread_id']),pids.get(f['thread_id']))
        candidates=[]
        for tid,r in draws.get(f.get('_vnext_vsync_id'),[]):
            other=pids.get(str(tid),pids.get(tid))
            if pid is not None and other is not None and pid!=other: continue
            if r['end_ns']>f['_vnext_start_ns'] and r['start_ns']<f['_vnext_end_ns']+50_000_000:
                candidates.append((tid,r))
        if len(candidates)==1:
            tid,r=candidates[0];associations.append((f,tid,r))
            thread_votes[(f['thread_id'],tid)].add(f.get('_vnext_vsync_id'))
    render_frames=[];linked=[]
    for f,tid,r in associations:
        pid=pids.get(str(f['thread_id']),pids.get(f['thread_id']))
        other=pids.get(str(tid),pids.get(tid))
        proven=pid is not None and other==pid
        if not proven and len(thread_votes[(f['thread_id'],tid)])<2: continue
        rf=dict(thread_id=tid,function_name=r['name'],kernel_time=r['start_ns']/1000,
            function_cost=(r['end_ns']-r['start_ns'])/1e6,_vnext_start_ns=r['start_ns'],
            _vnext_end_ns=r['end_ns'],_vnext_row_id=r.get('id'))
        render_frames.append(rf);linked.append((f,rf,proven))
    enrich_frames(render_frames,functions,function_index=function_index)
    for f,r,proven in linked:
        f['render_frame']=dict(thread_id=r['thread_id'],name=r['function_name'],
            start_ns=r['_vnext_start_ns'],end_ns=r['_vnext_end_ns'])
        f['_render_behavior_profile']=r['_behavior_profile']
        f['_render_behavior_anchors']=r['_behavior_anchors']
        f['_render_behavior_anchor_evidence']=r['_behavior_anchor_evidence']
        f['_render_association_basis']='same_process_vsync' if proven else 'unique_repeated_vsync'
    return frames
