"""Run artifact IO; indexed result persistence and telemetry, without execution or rendering."""
from pathlib import Path
from time import time
import json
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
    row=dict(timestamp=time(),engine=ENGINE_VERSION,**payload)
    with (Path(run)/'events.jsonl').open('a',encoding='utf-8',newline='\n') as stream:
        stream.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')
