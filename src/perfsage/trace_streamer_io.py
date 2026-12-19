"""Official SQLite file IO decoding; native code resolves descriptor lifetimes."""
from .trace_clock import microsecond_ns
import ctypes
import numpy as np
from .analysis.decision_kernel import _bound


def columns(index,table):
    if table not in index.tables:return set()
    return {row[1] for row in index.db.execute('PRAGMA table_info('+table+')')}


def capabilities(index):
    return {table:('available_when_recorded' if columns(index,table)>=required else 'unavailable')
        for table,required in (
            ('file_system_sample',{'id','start_ts','end_ts','ipid','itid','type','fd','file_id'}),
            ('bio_latency_sample',{'id','start_ts','end_ts','itid'}))}


def _descriptor_paths(rows):
    from .interval_ops import native_library
    library=native_library()
    if not hasattr(library,'perfsage_file_descriptor_paths'):
        raise RuntimeError('File descriptor path capability missing; rebuild the C++ analysis library')
    packed=np.asarray([(pid,kind,fd if fd is not None else -1,path_id if path else -1,int(success),start,end)
        for _,start,end,_,pid,kind,fd,path_id,path,success in rows],dtype=np.int64).reshape(-1,7)
    output=np.empty(len(rows),dtype=np.int64);ptr=ctypes.POINTER(ctypes.c_int64)
    fn=_bound(library,'perfsage_file_descriptor_paths',(ptr,ctypes.c_size_t,ptr))
    if fn(packed.ctypes.data_as(ptr),len(rows),output.ctypes.data_as(ptr)):
        raise ValueError('Invalid official file descriptor history')
    return output


def _filesystem(index):
    fields=columns(index,'file_system_sample')
    if not fields>={'id','start_ts','end_ts','ipid','itid','type','fd','file_id'}:return
    if 'data_dict' not in index.tables:return
    # Read only open/close history before the windows plus intersecting samples.
    # Descriptor state belongs to a process, including operations on other TIDs.
    clause,values=index._range('f.start_ts','f.end_ts-f.start_ts')
    condition=clause[5:]  # _range returns an AND-prefixed SQL expression.
    where=''
    if index.windows:
        end=max(b for _,b in index.windows)
        where=' AND (('+condition+') OR (f.type IN (0,1) AND f.start_ts < ?))'
        values=values+[end]
    error='f.error_code' if 'error_code' in fields else 'NULL'
    query=('SELECT f.id,f.start_ts,f.end_ts,t.tid,f.ipid,f.type,f.fd,f.file_id,d.data,'+error+
        ' FROM file_system_sample f JOIN thread t ON t.itid=f.itid '
        'LEFT JOIN data_dict d ON d.id=f.file_id WHERE f.end_ts>f.start_ts'+where+
        ' ORDER BY f.start_ts,f.id')
    rows=[]
    for row in index.db.execute(query,values):
        *data,error_code=row
        # Official error_code is an exported string, normally NULL on success.
        success=error_code is None or str(error_code).strip().lower() in ('','0','0x0')
        rows.append((*data,success))
    if not rows:return
    resolved=_descriptor_paths(rows)
    for position,row in enumerate(rows):
        identity,start,end,tid,pid,kind,fd,path_id,path,success=row
        if index.windows and not any(start<b and end>a for a,b in index.windows):continue
        source=int(resolved[position]);path=rows[source][8] if source>=0 else None
        start,end=microsecond_ns(start),microsecond_ns(end)
        if start==end:continue
        yield dict(timestamp_ns=start,end_ns=end,issuer_tid=tid,process_id=pid,
            event='file_system_sample',source_line=identity,fd=fd,operation=kind,
            file_path=path,file_identity_source='trace_streamer_path',
            operation_succeeded=success,
            path_resolution='direct' if row[8] else 'descriptor_lifecycle' if path else 'unresolved',
            path_source_row=rows[source][0] if source>=0 else None)


def _bio(index):
    fields=columns(index,'bio_latency_sample')
    if not fields>={'id','start_ts','end_ts','itid'} or 'data_dict' not in index.tables:return
    path_column=next((field for field in ('path','path_id') if field in fields),None)
    if path_column is None:return
    clause,values=index._range('f.start_ts','f.end_ts-f.start_ts')
    query=('SELECT f.id,f.start_ts,f.end_ts,t.tid,d.data FROM bio_latency_sample f '
        'JOIN thread t ON t.itid=f.itid LEFT JOIN data_dict d ON d.id=f.'+path_column+
        ' WHERE f.end_ts>f.start_ts'+clause+' ORDER BY f.start_ts,f.id')
    for identity,start,end,tid,path in index.db.execute(query,values):
        start,end=microsecond_ns(start),microsecond_ns(end)
        if start==end:continue
        yield dict(timestamp_ns=start,end_ns=end,issuer_tid=tid,event='bio_latency_sample',
            source_line=identity,file_path=path,file_identity_source='trace_streamer_path',
            path_resolution='direct' if path else 'unresolved')


def events(index):
    yield from _filesystem(index)
    yield from _bio(index)
