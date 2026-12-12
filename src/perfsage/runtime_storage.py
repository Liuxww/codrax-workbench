"""Operator-owned IO placement; analytical identities and evidence are untouched."""
import hashlib
import json
from pathlib import Path
from functools import lru_cache

ROOTS=('traces','shared_traces','checkpoints','results')
SHARDS={'case-inputs':'shared_traces_roots','completed-frames':'completed_frames_roots'}
TUNING=('queue_units','queue_bytes','copy_workers_per_server','summary_source_workers','window_input_mode')


def analysis_manifest(manifest):
    """Operational placement and source display labels are not native facts."""
    result={key:value for key,value in manifest.items() if key!='_runtime_storage'}
    display=('display_execution_id','execution_label','execution_display_name','execution_display_kind')
    if any(any(key in source for key in display) for source in manifest.get('sources') or []):
        result['sources']=[{key:value for key,value in source.items() if key not in display}
            for source in manifest['sources']]
    return result


def validate_storage(value, *, internal=False):
    if not isinstance(value,dict):raise ValueError('storage must be an object')
    allowed=set(ROOTS)|set(SHARDS.values())|set(TUNING)|{'writers_per_disk'}
    if internal:allowed.update(('control','unit_prepare_workers'))
    if set(value)-allowed:raise ValueError('unknown storage option')
    result=dict(value)
    for key in SHARDS.values():
        if key not in result:continue
        roots=result[key]
        if not isinstance(roots,list) or not roots or any(not isinstance(p,str) or not Path(p).is_absolute() for p in roots):
            raise ValueError('storage '+key+' requires a nonempty list of absolute paths')
        paths=[Path(p).resolve() for p in roots]
        if len(set(paths))!=len(paths):raise ValueError('duplicate storage root in '+key)
        result[key]=list(map(str,paths))
    for key in ('copy_workers_per_server','summary_source_workers'):
        if key in result and (type(result[key]) is not int or not 1<=result[key]<=64):
            raise ValueError('storage '+key+' must be between 1 and 64')
    if result.get('window_input_mode','buffered') not in ('buffered','mapped'):
        raise ValueError('invalid storage window_input_mode')
    for key in ROOTS+(('control',) if internal else ()):
        if key in result:
            path=result[key]
            if not isinstance(path,str) or not Path(path).is_absolute():
                raise ValueError('storage '+key+' must be an absolute path')
            result[key]=str(Path(path).resolve())
    for key in ('writers_per_disk','queue_units','queue_bytes'):
        if key in result and (type(result[key]) is not int or result[key]<1):
            raise ValueError('storage '+key+' must be a positive integer')
    if 'unit_prepare_workers' in result and (type(result['unit_prepare_workers']) is not int or
                                           not 1<=result['unit_prepare_workers']<=64):
        raise ValueError('unit_prepare_workers must be between 1 and 64')
    return result


def namespace(path):
    return hashlib.sha256(str(Path(path).resolve()).encode('utf8')).hexdigest()[:24]


def execution_directory(workspace,run_id,kind,storage=None):
    if Path(run_id).name!=run_id or run_id in ('.','..'):raise ValueError('invalid run identity')
    workspace=Path(workspace).resolve();storage=storage or {}
    if storage.get('results'):
        return Path(storage['results'])/namespace(workspace)/run_id
    return workspace/'e'/run_id if kind=='trace' else workspace/run_id


def run_storage(run):
    run=Path(run)
    for name in ('import.json','native-mode-import.json','native-startup-import/import.json','startup-agent-import/import.json'):
        path=run/name
        if path.is_file():
            stamp=path.stat()
            return {k:list(v) if k in SHARDS.values() else v for k,v in
                    _read_storage(str(path),stamp.st_mtime_ns,stamp.st_size)}
    return {}


@lru_cache(maxsize=64)
def _read_storage(path,mtime_ns,size):
    # Root lists are copied on read so callers cannot mutate a frozen layout.
    value=json.loads(Path(path).read_text(encoding='utf8'))
    return tuple(validate_storage(value.get('_runtime_storage',value.get('manifest',{}).get('_runtime_storage',{})),internal=True).items())


def artifact_directories(run,name,*,storage=None):
    run=Path(run);storage=run_storage(run) if storage is None else storage
    roles={'native-unit-checkpoints':'checkpoints','native-planning-results':'checkpoints',
           'case-inputs':'shared_traces','completed-frames':None}
    if name not in roles:raise ValueError('unsupported storage artifact')
    roots=storage.get(SHARDS.get(name))
    if roots:
        scope=namespace(run)
        return tuple(Path(root)/scope/name for root in roots)
    role=roles[name]
    root=storage.get(role) if role else None
    return (Path(root)/namespace(run)/name if root else run/name,)


def artifact_directory(run,name,*,storage=None,unit=None):
    directories=artifact_directories(run,name,storage=storage)
    if len(directories)==1:return directories[0]
    if unit is None:raise ValueError('sharded artifact requires unit identity')
    key=(Path(run).name+'\0'+unit).encode('utf8')
    return directories[int.from_bytes(hashlib.sha256(key).digest(),'big')%len(directories)]
