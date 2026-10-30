"""Native SYS -> ftrace text, selected by a union of Trace-nanosecond windows."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import tempfile
from threading import Event, Thread
import time

from .native import load_library


def _uint(value, name, maximum=2**64-1):
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= maximum:
        raise ValueError(name + ': expected positive integer within native limits')
    return value


def export_trace_text(trace_path, windows_ns, output_path, *, library_path=None, overwrite=False,
                      max_input_bytes=8*1024**3, max_events=100_000_000,
                      max_line_bytes=1024**2, max_output_bytes=8*1024**3, cancelled=None):
    """Convert native OpenHarmony SYS events inside windows into one UTF-8 file.

    windows_ns: nonempty iterable of integer (start_ns,end_ns), Trace clock,
    half-open. C++ merges/sorts the union, preserves original timestamps and
    event ordering, decodes selected events and streams output to disk. No
    synthetic begin/end markers are introduced at cut boundaries.
    """
    started = time.perf_counter()
    source = Path(trace_path).resolve(strict=True)
    output = Path(output_path).resolve()
    if source == output or (output.exists() and source.samefile(output)):
        raise ValueError('Trace source and text output must differ')
    if not overwrite and output.exists():
        raise FileExistsError('text output already exists: ' + str(output))
    if isinstance(windows_ns, (str, bytes)):
        raise ValueError('windows_ns must contain (start_ns,end_ns) pairs')
    rows = list(windows_ns)
    if not rows or len(rows) > 100000:
        raise ValueError('windows_ns must contain 1..100000 windows')
    values = []
    for row in rows:
        if not isinstance(row, (tuple, list)) or len(row) != 2:
            raise ValueError('each window must be (start_ns,end_ns)')
        start, end = row
        if any(isinstance(v, bool) or not isinstance(v, int) for v in row) or not 0 <= start < end <= 2**63-1:
            raise ValueError('window requires integer 0 <= start_ns < end_ns <= int64 max')
        values.extend((start, end))
    for name, value in [('max_input_bytes', max_input_bytes), ('max_events', max_events),
                         ('max_line_bytes', max_line_bytes), ('max_output_bytes', max_output_bytes)]:
        _uint(value, name)
    if cancelled and cancelled():
        raise InterruptedError('SYS text export cancelled')
    library, _ = load_library(library_path)
    if not hasattr(library, 'perfsage_sys_text_export_abi'):
        raise RuntimeError('native text export is unavailable; rebuild the supplied native sources')
    abi = library.perfsage_sys_text_export_abi
    abi.argtypes = (); abi.restype = ctypes.c_int
    if abi() != 1:
        raise RuntimeError('SYS text export ABI mismatch')
    call = library.perfsage_sys_export_text
    call.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_int64), ctypes.c_size_t,
                     ctypes.c_uint64, ctypes.c_uint64, ctypes.c_uint64, ctypes.c_uint64,
                     ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint64))
    call.restype = ctypes.c_int
    error = library.perfsage_sys_text_export_error
    error.argtypes = (); error.restype = ctypes.c_char_p
    packed = (ctypes.c_int64 * len(values))(*values)
    stats = (ctypes.c_uint64 * 6)()
    flag = ctypes.c_uint32()
    stop = Event()
    watcher_errors = []
    def watch():
        while not stop.wait(.05):
            try:
                if cancelled and cancelled():
                    flag.value = 1
                    return
            except Exception as exc:
                watcher_errors.append(exc)
                flag.value = 1
                return
    output.parent.mkdir(parents=True, exist_ok=True)
    descriptor, scratch_name = tempfile.mkstemp(prefix='.' + output.name + '-', suffix='.part', dir=output.parent)
    os.close(descriptor)
    scratch = Path(scratch_name)
    before = source.stat()
    thread = Thread(target=watch, daemon=True)
    thread.start()
    try:
        code = call(str(source).encode('utf-8'), str(scratch).encode('utf-8'), packed, len(rows),
                    max_input_bytes, max_events, max_line_bytes, max_output_bytes,
                    ctypes.byref(flag), stats)
        reason = (error() or b'native SYS export failed').decode('utf-8', errors='replace')
        if watcher_errors:
            raise RuntimeError('SYS export cancellation callback failed') from watcher_errors[0]
        if code == 5:
            raise InterruptedError(reason)
        if code:
            raise RuntimeError('native SYS text export failed (code %d, source=%s, output=%s): %s' %
                               (code, source, output, reason))
        after = source.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise RuntimeError('SYS source changed during text export')
        if cancelled and cancelled():
            raise InterruptedError('SYS text export cancelled before publication')
        if overwrite:
            os.replace(scratch, output)
        else:
            # Same-directory hard link gives atomic no-clobber publication.
            os.link(scratch, output)
        return dict(schema='codrax-native-trace-text-export/1', trace_path=str(source), output_path=str(output),
                    windows_ns=rows, scanned_records=stats[0], selected_known_events=stats[1],
                    written_events=stats[2], selected_unknown_event_ids=stats[3], output_bytes=stats[4],
                    escaped_events=stats[5], elapsed_s=time.perf_counter()-started,
                    complete=stats[3]==0 and stats[5]==0,
                    selection='strict-event-time-union/1')
    finally:
        stop.set(); thread.join()
        scratch.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path, dest='trace_path')
    parser.add_argument('--output', required=True, type=Path, dest='output_path')
    parser.add_argument('--window', nargs=2, type=int, action='append', required=True, dest='windows_ns',
                        metavar=('START_NS', 'END_NS'))
    parser.add_argument('--library-path', type=Path)
    parser.add_argument('--overwrite', action='store_true')
    for name, default in [('max_input_bytes', 8*1024**3), ('max_events', 100_000_000),
                          ('max_line_bytes', 1024**2), ('max_output_bytes', 8*1024**3)]:
        parser.add_argument('--' + name.replace('_', '-'), type=int, default=default)
    try:
        print(json.dumps(export_trace_text(**vars(parser.parse_args(argv))), ensure_ascii=False))
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(2, 'Trace text export failed: %s\n' % exc)


if __name__ == '__main__':
    main()
