"""Single native execution boundary; no intermediate analysis callbacks.

The session currently exposes a migration validation path, not a production
replacement. Activation requires complete case/Fence/startup/comparison parity.
Python only assembles a frozen work-unit request and receives the final document.
"""
import ctypes
import json
import os
import math

_U=ctypes.c_uint64
_I=ctypes.c_int64
_S=ctypes.c_size_t
_P=ctypes.c_void_p


class _Source(ctypes.Structure):
    _fields_=[(name,ctypes.c_char_p) for name in ('path','identity','dataset_identity','execution_identity')]+[
        ('side',_I),('max_bytes',_U),('max_events',_U),('max_record_bytes',_U),('platform',_I)]


class _Window(ctypes.Structure):
    _fields_=[('source',_S),('tid',_I),('start_ns',_I),('end_ns',_I)]


class _Policy(ctypes.Structure):
    _fields_=[('version',_U),('function_minimum_ms',ctypes.c_double),('function_minimum_ratio',ctypes.c_double),
              ('wake_depth',_U),('wake_nodes',_U),('wake_minimum_ns',_I),
              ('low_priority_known',_I*3),('low_priority_threshold',ctypes.c_double*3),
              ('low_priority_minimum_ms',ctypes.c_double),('low_priority_minimum_ratio',ctypes.c_double),
              ('network_minimum_ms',ctypes.c_double),('supply_threshold_known',_I),
              ('supply_threshold_ms',ctypes.c_double),('sleep_supply_ratio',ctypes.c_double),
              ('explanation_minimum_ms',ctypes.c_double),('mechanism_minimum_ms',ctypes.c_double),
              ('mechanism_minimum_ratio',ctypes.c_double)]


class _Request(ctypes.Structure):
    _fields_=[('abi_version',_U),('sources',ctypes.POINTER(_Source)),('source_count',_S),
              ('windows',ctypes.POINTER(_Window)),('window_count',_S),('policy',ctypes.POINTER(_Policy)),
              ('unit_identity',ctypes.c_char_p),('cancelled',ctypes.POINTER(ctypes.c_uint32))]


class _Result(ctypes.Structure):
    _fields_=[('data',_P),('size',_S),('owner',_P)]


def execute(sources,windows,*,policy=None,unit_identity='',cancelled=None):
    """One computation call; native-owned progress/recovery is not yet exposed."""
    from .interval_ops import native_library
    library=native_library()
    if not hasattr(library,'perfsage_analysis_session_abi') or library.perfsage_analysis_session_abi()!=2:
        raise RuntimeError('native analysis session ABI unavailable; rebuild the C++ library')
    keep=[]
    def text(value):
        data=str(value).encode('utf-8')
        if b'\0' in data:raise ValueError('native input text contains NUL')
        keep.append(data);return data
    def integer(value,label,minimum=0,maximum=2**53-1):
        if isinstance(value,bool) or not isinstance(value,int) or not minimum<=value<=maximum:
            raise ValueError('invalid native '+label)
        return value
    def number(value,label):
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or abs(value)>2**53-1:
            raise ValueError('invalid native '+label)
        return value
    platforms={'linux':0,'aosp':1,'harmony':2,'guest':3}
    def platform(row):
        value=row.get('platform','linux')
        if value not in platforms:raise ValueError('invalid native source platform')
        return platforms[value]
    source_rows=(_Source*len(sources))(*(_Source(text(os.fspath(row['path'])),text(row['identity']),
        text(row.get('dataset_identity','')),text(row.get('execution_identity','')),integer(row.get('side',0),'source role',maximum=1),
        *(integer(row.get(key,default),key,minimum=1,maximum=2**64-1) for key,default in
          (('max_bytes',256*1024**2),('max_events',1000000),('max_record_bytes',65536))),platform(row)) for row in sources))
    window_rows=(_Window*len(windows))(*(_Window(*(integer(row[key],'window '+key) for key in
                ('source','tid','start_ns','end_ns'))) for row in windows))
    policy=policy or {}
    thresholds=[policy.get('low_priority_threshold'),policy.get('aosp_low_priority_threshold',policy.get('low_priority_threshold')),
                policy.get('harmony_low_priority_threshold')]
    supplied=policy.get('supply_threshold_ms')
    values=_Policy(2,number(policy.get('function_load_min_duration_ms',1.0),'function minimum'),
        number(policy.get('function_load_min_running_ratio',.10),'function ratio'),
        integer(policy.get('max_wakeup_depth',8),'wake depth'),integer(policy.get('max_wakeup_nodes',256),'wake nodes'),
        integer(policy.get('wake_minimum_ns',100000),'wake minimum'),(_I*3)(*(int(v is not None) for v in thresholds)),
        (ctypes.c_double*3)(*(number(v,'priority threshold') if v is not None else 0 for v in thresholds)),
        number(policy.get('low_priority_min_duration_ms',1),'priority minimum'),
        number(policy.get('low_priority_min_runnable_ratio',.5),'priority ratio'),
        number(policy.get('network_min_duration_ms',1),'network minimum'),int(supplied is not None),
        number(supplied,'supply threshold') if supplied is not None else 0,
        number(policy.get('sleep_supply_ratio_threshold',.60),'supply ratio'),
        number(policy.get('explanation_min_duration_ms',1),'explanation minimum'),
        number(policy.get('mechanism_min_impact_ms',1),'mechanism minimum'),
        number(policy.get('mechanism_min_impact_ratio',.10),'mechanism ratio'))
    flag=cancelled if cancelled is not None else ctypes.c_uint32()
    request=_Request(2,source_rows,len(source_rows),window_rows,len(window_rows),ctypes.pointer(values),text(unit_identity),ctypes.pointer(flag))
    result=_Result()
    call=library.perfsage_execute_analysis
    call.argtypes=(ctypes.POINTER(_Request),ctypes.POINTER(_Result));call.restype=ctypes.c_int
    release=library.perfsage_analysis_result_free;release.argtypes=(_P,);release.restype=None
    try:
        code=call(ctypes.byref(request),ctypes.byref(result))
        document=json.loads(ctypes.string_at(result.data,result.size).decode('utf-8')) if result.data else {}
        if code:raise ValueError(document.get('error','native analysis failed: '+str(code)))
        return document
    finally:
        if result.owner:release(result.owner)
