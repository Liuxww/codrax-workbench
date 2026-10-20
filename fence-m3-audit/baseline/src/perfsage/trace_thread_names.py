"""Recover recorded scheduler names for abbreviated ftrace emitter headers."""
import mmap
import re
from pathlib import Path

_NAME_SCAN_BYTES=8*1024*1024


def display_thread_name(name, tid):
    name = str(name or '').strip()
    return name if name and name != '<...>' else '线程 %s' % tid


def recover_thread_names(path, tids, names):
    tids=list(tids)
    result = {tid: names.get(tid, names.get(str(tid))) for tid in tids}
    if tids and path and Path(path).suffix.lower() != '.sys':
        try:
            remaining={}
            for tid in tids:remaining.setdefault(str(tid).encode('ascii'),[]).append(tid)
            pattern=re.compile(rb'(prev|next)_pid=('+b'|'.join(re.escape(tid) for tid in remaining)+rb')(?!\d)')
            with open(path, 'rb') as stream:
                with mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
                    end=len(data)
                    while end and remaining:
                        boundary=max(0,end-_NAME_SCAN_BYTES)
                        # Each block owns whole lines: no lost PID/comm token
                        # and no duplicate event across adjacent boundaries.
                        left=data.rfind(b'\n',0,boundary)+1 if boundary else 0
                        block=data[left:end]
                        from .thread_name_kernel import recorded_names
                        native_names=recorded_names(block,remaining)
                        if native_names is not None:
                            for token,name in native_names.items():
                                for tid in remaining.pop(token):result[tid]=name
                            end=left
                            continue
                        for match in reversed(list(pattern.finditer(block))):
                            token=match.group(2)
                            if token not in remaining:continue
                            position=match.start();line=block.rfind(b'\n',0,position)+1
                            marker=match.group(1)+b'_comm='
                            start=block.rfind(marker,line,position)
                            if start<0:continue
                            name=block[start+len(marker):position].strip().decode('utf-8','replace')
                            if name and name!='<...>':
                                for tid in remaining.pop(token):result[tid]=name
                        end=left
        except (OSError, ValueError):
            pass
    return {tid: display_thread_name(name, tid) for tid, name in result.items()}
