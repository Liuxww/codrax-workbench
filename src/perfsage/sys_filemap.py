"""Narrow native SYS filemap extraction; no scheduler or root-cause policy.

The original file is mapped once. Only selected numeric facts cross the ABI;
results are time ordered by C++, with original byte offsets as references.
"""
from .trace_clock import microsecond_ns
import ctypes
import logging
import mmap
from pathlib import Path

from .native_sys import decoder_library, register_formats, Segment
from .sys_trace import _metadata, SysTraceError


VERSION='sys-filemap/1'


class FilemapRow(ctypes.Structure):
    _fields_=[(name,ctypes.c_uint64) for name in ('stamp','offset','ino','major','minor')]+[
        (name,ctypes.c_int64) for name in ('tid','cpu','order')]


def identity():
    library=decoder_library()
    available=bool(library is not None and hasattr(library,'perfsage_sys_filemap_abi') and
                   library.perfsage_sys_filemap_abi()==1)
    return [VERSION,available]


def extract(path,*,max_events=20_000_000,max_rows=1_000_000,max_segment_bytes=2*1024**3):
    """Return transport tuples and diagnostics; never silently use Python decoding."""
    if max_events<0 or max_rows<0:raise ValueError('filemap budgets must be nonnegative')
    library=decoder_library(required=True)
    if not hasattr(library,'perfsage_sys_filemap_abi') or library.perfsage_sys_filemap_abi()!=1:
        raise SysTraceError('native SYS filemap capability missing; rebuild C++ library')
    fn=library.perfsage_sys_filemap_scan
    fn.argtypes=[ctypes.c_void_p,ctypes.c_uint64,ctypes.POINTER(ctypes.POINTER(FilemapRow)),
                 ctypes.POINTER(ctypes.c_uint64),ctypes.POINTER(ctypes.c_uint64),ctypes.POINTER(ctypes.c_uint64)]
    fn.restype=ctypes.c_int
    path=Path(path)
    before=path.stat()
    with path.open('rb') as stream:
        formats,_,_,segments=_metadata(stream,max_segment_bytes)
        with mmap.mmap(stream.fileno(),0,access=mmap.ACCESS_COPY) as mapped:
            buffer=(ctypes.c_ubyte*len(mapped)).from_buffer(mapped)
            descriptors=(Segment*len(segments))(*(Segment(*item) for item in segments))
            handle=None
            try:
                handle=library.perfsage_sys_open(buffer,len(mapped),descriptors,len(segments),max_events)
                if not handle:raise SysTraceError('native filemap allocation failed')
                register_formats(library,handle,formats)
                rows=ctypes.POINTER(FilemapRow)();count=ctypes.c_uint64()
                scanned=ctypes.c_uint64();malformed=ctypes.c_uint64()
                if fn(handle,max_rows,ctypes.byref(rows),ctypes.byref(count),ctypes.byref(scanned),ctypes.byref(malformed)):
                    raise SysTraceError(library.perfsage_sys_error(handle).decode('utf-8','replace'))
                result=[]
                for i in range(count.value):
                    r=rows[i]
                    result.append((r.offset,r.stamp,r.tid,r.cpu,str(r.major)+':'+str(r.minor),
                                   '0x%x'%r.ino,r.order))
            finally:
                if handle:library.perfsage_sys_close(handle)
                del buffer
    after=path.stat()
    if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):
        raise SysTraceError('Trace changed during native filemap extraction')
    return result,dict(version=VERSION,scanned_events=scanned.value,selected_events=len(result),
                       malformed_events=malformed.value,source_reference='sys_byte_offset',
                       format_present=any(f.name=='mm_filemap_add_to_page_cache' for f in formats.values()))


def write_database(source,database):
    """Enrich a private, unpublished official export; one transaction, no shared DB writes."""
    rows,diagnostics=extract(source)
    database.execute('CREATE TABLE perfsage_filemap(source_offset INTEGER PRIMARY KEY,ts INTEGER,tid INTEGER,'
                     'cpu INTEGER,dev TEXT,ino TEXT,folio_order INTEGER)')
    database.executemany('INSERT INTO perfsage_filemap VALUES(?,?,?,?,?,?,?)',rows)
    database.execute('CREATE INDEX ps_filemap_time ON perfsage_filemap(ts)')
    database.execute('CREATE TABLE perfsage_filemap_meta(key TEXT PRIMARY KEY,value TEXT)')
    database.executemany('INSERT INTO perfsage_filemap_meta VALUES(?,?)',[(k,str(v)) for k,v in diagnostics.items()])
    return diagnostics


def supplement_database(source,database):
    """Keep optional identity extraction failures explicit and transaction local."""
    database.execute('SAVEPOINT filemap')
    try:
        diagnostics=write_database(source,database)
        database.execute('RELEASE filemap')
        return diagnostics
    except (SysTraceError,OSError) as exc:
        database.execute('ROLLBACK TO filemap');database.execute('RELEASE filemap')
        database.execute('CREATE TABLE perfsage_filemap_meta(key TEXT PRIMARY KEY,value TEXT)')
        database.execute('INSERT INTO perfsage_filemap_meta VALUES(?,?)',('unavailable_reason',str(exc)))
        logging.getLogger(__name__).warning('Native SYS filemap unavailable: %s',exc)
        return dict(status='unavailable',reason=str(exc))


def events(index):
    """Read only selected half-open windows; projection retains original byte identity."""
    if 'perfsage_filemap' not in index.tables:return
    clause,params=index._range('f.ts','1')
    query='SELECT source_offset,ts,tid,cpu,dev,ino,folio_order FROM perfsage_filemap f WHERE 1=1'+clause+' ORDER BY ts,source_offset'
    for offset,stamp,tid,cpu,dev,ino,order in index.db.execute(query,params):
        stamp=microsecond_ns(stamp)
        fact=dict(timestamp_ns=stamp,end_ns=stamp+1000,issuer_tid=tid,dev=dev,ino=int(ino,16),ino_text=ino,
                  event='mm_filemap_add_to_page_cache',source_line=offset,source_offset=offset,
                  source_reference='sys_byte_offset')
        if order>=0:fact.update(folio_order=order,page_count=1<<order)
        yield dict(source_line=offset,timestamp_ns=stamp,emitter_tid=tid,cpu=cpu,
                   event='__filemap',_file_io_row=fact)
