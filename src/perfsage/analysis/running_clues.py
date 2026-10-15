"""Project native low-coverage clues without promoting them to causal roots."""
import ctypes
import numpy as np
from .decision_kernel import _bound, supports

FAMILIES={1:('media_codec','音视频编解码'),2:('graphics_api','GPU／图形接口'),
          3:('graphics_buffer','图形缓冲区／分配'),4:('image_decode','图像解码'),
          5:('native_audio','音频处理'),6:('trace_marker','特殊点位')}


def observe(leaves,top,duration,explanatory,minimum):
    if not supports('perfsage_sparse_running_clue'):return None
    amounts=[row.get('running_ns',0) for row in leaves]
    if any(not isinstance(v,int) or not 0<=v<=2**53-1 for v in
           amounts+[duration,explanatory,minimum]):return None
    from perfsage.interval_ops import native_library
    packed=np.asarray(amounts,dtype=np.int64);name=str(top['name']).encode('utf8')
    output=np.empty(3,dtype=np.int64)
    function=_bound(native_library(),'perfsage_sparse_running_clue',(
        ctypes.POINTER(ctypes.c_int64),ctypes.c_size_t,ctypes.c_int64,ctypes.c_int64,
        ctypes.c_int64,ctypes.c_char_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_int64)))
    code=function(packed.ctypes.data_as(ctypes.POINTER(ctypes.c_int64)),len(packed),
                  duration,explanatory,minimum,name,len(name),
                  output.ctypes.data_as(ctypes.POINTER(ctypes.c_int64)))
    if code==2:return None
    if code:raise RuntimeError('invalid sparse Running clue: '+str(code))
    return project(top,duration,output)


def project(top,duration,output):
    """Restore a clue's labels and references after whole-frame computation."""
    if not output[0]:return None
    family,label=FAMILIES[int(output[0])]
    return dict(family=family,label=label,marker=top['name'],calls=top['calls'],
        source_ids=list(top.get('source_ids') or []),
        marker_running_ns=top['running_ns'],covered_running_ns=int(output[1]),
        observed_running_ns=duration,unexplained_running_ns=int(output[2]),
        coverage_ratio=int(output[1])/duration,status='candidate',causal_claim=False,
        impact_duration_ns=None,catalog_version=2,
        limitation='点位仅提供调用机制线索，不能确定未打点区间执行内容或区分用户态、内核态及GPU耗时')


def describe(clue):
    return ('Running %.2f ms，函数证据覆盖 %.2f%%，未解释 %.2f ms；%s 提供%s调用线索，'
            '点位 Running %.3f ms（%d 次），不能据此定量归因或认定内核／GPU执行耗时') % (
        clue['observed_running_ns']/1e6,clue['coverage_ratio']*100,
        clue['unexplained_running_ns']/1e6,clue['marker'],clue['label'],
        clue['marker_running_ns']/1e6,clue['calls'])
