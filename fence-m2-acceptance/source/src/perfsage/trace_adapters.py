"""Small, strict adapters that expose supported trace payloads as text ftrace.

Container adapters never extract files to disk.  They return one bounded,
unambiguous payload so the existing parser keeps the same evidence semantics.
"""
from pathlib import Path
import re
import zipfile


TRACE_ADAPTER_VERSION='trace-adapters/3'

FTRACE_TOKENS = (
    b"sched_switch:", b"sched_wakeup:", b"sched_wakeup_new:",
    b"sched_waking:", b"tracing_mark_write:", b"trace_marker:",
    b"print:", b"sched_pi_setprio:", b"sched_process_fork:",
    b"task_newtask:", b"sched_process_exit:", b"sched_process_free:",
    b"sched_blocked_reason:", b"cpu_frequency:", b"cpu_frequency_limits:",
    b"cpu_idle:", b"binder_transaction:", b"binder_transaction_received:",
    b"block_rq_issue:", b"block_rq_insert:", b"block_rq_complete:",
    b"irq_handler_entry:", b"irq_handler_exit:", b"softirq_entry:",
    b"softirq_exit:", b"ipi_entry:", b"ipi_exit:",
)
ZIP_SIGNATURES=(b'PK\x03\x04',b'PK\x05\x06',b'PK\x07\x08')
_SCRIPT_OPEN = re.compile(br"<script\b[^>]*>", re.IGNORECASE)
_TRACE_DATA_ATTR = re.compile(
    br"\b(?:class|id)\s*=\s*(['\"])(?P<value>.*?)\1", re.IGNORECASE | re.DOTALL
)
_FTRACE_RECORD = re.compile(
    br"(?m)^\s*[^\r\n]+-\d+\s+(?:\(\s*[^)]*\)\s+)?\[\d+\]\s+\S+\s+"
    br"\d+\.\d{1,9}:\s+[A-Za-z_]\w*:\s*"
)


class TraceAdapterError(ValueError):
    def __init__(self,message,code='adapter_invalid'):
        super().__init__(message);self.code=code


def _event_tokens(event_names=()):
    return FTRACE_TOKENS+tuple((str(name).strip()+':').encode('utf-8')
        for name in event_names if str(name).strip())


def has_ftrace_events(data,event_names=()):
    return any(token in data for token in _event_tokens(event_names))


def has_ftrace_records(data,event_names=()):
    """Reject viewer JavaScript which merely contains ftrace token literals."""
    return bool(_FTRACE_RECORD.search(data)) and has_ftrace_events(data,event_names)


def _is_trace_data_tag(tag):
    for match in _TRACE_DATA_ATTR.finditer(tag):
        values=re.split(br"\s+",match.group("value").strip().lower())
        if b"trace-data" in values:return True
    return False


def looks_like_systrace_html(data,event_names=()):
    """Recognize only an explicit trace-data script containing ftrace events."""
    lower=data.lower()
    for match in _SCRIPT_OPEN.finditer(data):
        if not _is_trace_data_tag(match.group(0)):continue
        close=lower.find(b"</script",match.end())
        body=data[match.end():] if close<0 else data[match.end():close]
        if has_ftrace_records(body,event_names):
            return True
    return False


def extract_systrace_html(data,max_bytes,event_names=()):
    """Extract trace-data script bodies without interpreting arbitrary HTML.

    Line numbers in downstream evidence refer to the extracted ftrace payload,
    not to physical lines in the HTML container.
    """
    if not isinstance(data,bytes):raise TypeError("data must be bytes")
    if len(data)>max_bytes:raise TraceAdapterError("trace input budget exceeded")
    bodies=[];position=0;lower=data.lower()
    while True:
        match=_SCRIPT_OPEN.search(data,position)
        if match is None:break
        position=match.end()
        if not _is_trace_data_tag(match.group(0)):continue
        close=lower.find(b"</script",position)
        if close<0:raise TraceAdapterError("unterminated systrace trace-data script")
        body=data[position:close].strip(b"\r\n")
        # Legacy AOSP systrace reports also mark parts of the bundled viewer as
        # ``trace-data``.  Those scripts contain strings such as
        # ``sched_switch:`` but no physical ftrace records.  Parsing them as a
        # trace creates giant lines and can trip the line budget before the
        # actual payload is reached.
        if has_ftrace_records(body,event_names):bodies.append(body)
        end=lower.find(b">",close)
        position=len(data) if end<0 else end+1
    if not bodies:raise TraceAdapterError("HTML does not contain an explicit trace-data script")
    payload=b"\n".join(body for body in bodies if body)
    if len(payload)>max_bytes:raise TraceAdapterError("extracted trace payload budget exceeded")
    if b"\x00" in payload:raise TraceAdapterError("embedded trace-data contains NUL bytes")
    try:payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise TraceAdapterError("embedded trace-data must be UTF-8 text") from exc
    if not has_ftrace_records(payload,event_names):
        raise TraceAdapterError("embedded trace-data contains no supported ftrace events")
    return payload


def extract_zip_trace(path,max_bytes,event_names=(),max_members=4096):
    """Return ``(ftrace_payload, source_format, member_name)`` from a ZIP.

    A ZIP is accepted only when it contains exactly one supported UTF-8 ftrace
    or systrace-HTML member.  Both the archive and the aggregate uncompressed
    size are bounded before a member is read.  No pathname is materialized, so
    traversal names cannot escape to the filesystem.
    """
    path=Path(path)
    if path.stat().st_size>max_bytes:
        raise TraceAdapterError('trace archive byte budget exceeded','zip_budget_exceeded')
    try:
        archive=zipfile.ZipFile(str(path),'r')
    except (OSError,zipfile.BadZipFile,zipfile.LargeZipFile) as exc:
        raise TraceAdapterError('invalid ZIP trace container','zip_invalid') from exc
    with archive:
        infos=archive.infolist()
        if len(infos)>max_members:
            raise TraceAdapterError('ZIP member count budget exceeded','zip_budget_exceeded')
        files=[item for item in infos if not item.is_dir()]
        total=sum(max(0,int(item.file_size)) for item in files)
        if total>max_bytes:
            raise TraceAdapterError('ZIP uncompressed byte budget exceeded','zip_budget_exceeded')
        candidates=[]
        for item in files:
            if item.flag_bits&0x1:
                raise TraceAdapterError('encrypted ZIP members are not supported','zip_unsupported_payload')
            if item.file_size>max_bytes:
                raise TraceAdapterError('ZIP member byte budget exceeded','zip_budget_exceeded')
            try:
                with archive.open(item,'r') as stream:data=stream.read(max_bytes+1)
            except (OSError,RuntimeError,NotImplementedError,zipfile.BadZipFile) as exc:
                raise TraceAdapterError('unable to read ZIP trace member','zip_invalid') from exc
            if len(data)>max_bytes:
                raise TraceAdapterError('ZIP member byte budget exceeded','zip_budget_exceeded')
            if looks_like_systrace_html(data,event_names):
                payload=extract_systrace_html(data,max_bytes,event_names)
                candidates.append((payload,'zip_html_systrace',item.filename));continue
            if b'\x00' in data:continue
            try:data.decode('utf-8')
            except UnicodeDecodeError:continue
            if has_ftrace_events(data,event_names):
                candidates.append((data,'zip_text_ftrace',item.filename))
        if not candidates:
            raise TraceAdapterError('ZIP contains no supported trace payload','zip_unsupported_payload')
        if len(candidates)>1:
            names=', '.join(row[2] for row in candidates[:5])
            raise TraceAdapterError('ZIP contains multiple supported trace payloads: '+names,'zip_ambiguous')
        return candidates[0]
