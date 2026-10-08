"""Recover recorded scheduler names for abbreviated ftrace emitter headers."""
import mmap
from pathlib import Path


def display_thread_name(name, tid):
    name = str(name or '').strip()
    return name if name and name != '<...>' else '线程 %s' % tid


def recover_thread_names(path, tids, names):
    result = {tid: names.get(tid, names.get(str(tid))) for tid in tids}
    if path and Path(path).suffix.lower() != '.sys':
        try:
            with open(path, 'rb') as stream:
                with mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
                    for tid in tids:
                        candidates = []
                        for side in (b'prev', b'next'):
                            token = side + b'_pid=' + str(tid).encode('ascii')
                            end = len(data)
                            while end:
                                position = data.rfind(token, 0, end)
                                if position < 0:
                                    break
                                end = position
                                after = position + len(token)
                                if after < len(data) and data[after:after+1].isdigit():
                                    continue
                                line = data.rfind(b'\n', 0, position) + 1
                                marker = side + b'_comm='
                                start = data.rfind(marker, line, position)
                                if start < 0:
                                    continue
                                name = data[start+len(marker):position].strip().decode('utf-8', 'replace')
                                if name and name != '<...>':
                                    candidates.append((position, name))
                                    break
                        if candidates:
                            result[tid] = max(candidates)[1]
        except (OSError, ValueError):
            pass
    return {tid: display_thread_name(name, tid) for tid, name in result.items()}
