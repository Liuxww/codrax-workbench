"""Run artifact IO; indexed result persistence and telemetry, without execution or rendering."""
from pathlib import Path
from time import time
import json
import logging
import os
from . import ENGINE_VERSION
from time import time
from . import ENGINE_VERSION

def write_json(path,value):
    if Path(path).name=='analysis.json' and isinstance(value,dict):
        from .result_store import write_result
        return write_result(path,value)
    from .artifact_io import write_json as publish_json
    publish_json(path,value)

def write_text(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix(path.suffix+'.tmp')
    temporary.write_text(value,encoding='utf-8')
    os.replace(str(temporary),str(path))

def read_json(path):
    from .result_store import read_result
    return read_result(path)

def append_event(run, **payload):
    """Best-effort telemetry; never the task's checkpoint or control journal."""
    try:
        row=dict(timestamp=time(),engine=ENGINE_VERSION,**payload)
        text=json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n'
        with (Path(run)/'events.jsonl').open('a',encoding='utf-8',newline='\n') as stream:
            stream.write(text)
        return True
    except (OSError,TypeError,ValueError) as exc:
        # Analysis artifacts and task state use their own durable publication
        # APIs. A progress-event failure must not turn their success into a
        # failed unit. Do not serialize the payload again in the warning.
        try:
            logging.getLogger('perfsage.vnext').warning(
                'stage=event_log status=unavailable error_type=%s errno=%s',
                type(exc).__name__,getattr(exc,'errno',None))
        except Exception:
            # A failing logging handler is also non-authoritative telemetry.
            pass
        return False
