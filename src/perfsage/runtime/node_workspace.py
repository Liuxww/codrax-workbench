"""Grant-owned node residency and conservative storage-release proof."""
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import shutil
from threading import Lock

from .artifacts import _filesystem_path
from .contracts import content_digest,encode
from .source_materialization import validate_local_path


def namespace(grant_ref):
    return hashlib.sha256(grant_ref.encode()).hexdigest()[:24]


def _owner(lease):
    return {key:asdict(lease)[key] for key in ('unit_id','owner_id','node_id','fence_epoch','grant_ref')}


def verify_workspace(path,unit,execution_namespace):
    path=Path(path);validate_local_path(path)
    with (path/'node-owner.json').open('rb') as stream:raw=stream.read(4097)
    if len(raw)>4096:raise ValueError('node owner marker exceeds its limit')
    marker=json.loads(raw)
    identity='unit-'+content_digest([unit['task_id'],unit['request_revision'],unit['semantic_key'],unit['plan_revision']])
    if (marker.get('schema')!='codrax-node-workspace/1' or marker.get('namespace')!=execution_namespace
            or marker.get('owner',{}).get('unit_id')!=identity):
        raise ValueError('node workspace belongs to another execution')


class NodeWorkspaceStore:
    def __init__(self,engine_root):
        self.root=Path(engine_root).resolve()/'node-units'
        self.records=Path(engine_root).resolve()/'node-owners'
        validate_local_path(self.root);validate_local_path(self.records)
        self.root.mkdir(parents=True,exist_ok=True);self.records.mkdir(parents=True,exist_ok=True)
        self.guard=Lock();self.guards={}

    def _guard(self,key):
        with self.guard:return self.guards.setdefault(key,Lock())

    def reserve(self,unit,lease):
        if unit.unit_id!=lease.unit_id or unit.stage not in ('trace-analysis','result-assembly','frame-deepening'):raise ValueError('invalid node residency owner')
        key=namespace(lease.grant_ref)
        with self._guard(key):
            directory=self.root/key;record=self.records/(key+'.json')
            validate_local_path(directory);validate_local_path(record)
            if record.exists() or directory.exists():raise FileExistsError('node residency already registered')
            value=dict(schema='codrax-node-workspace/1',namespace=key,owner=_owner(lease),state='allocated')
            # Register ownership before creating any potentially large files.
            with record.open('x',encoding='utf8') as stream:stream.write(encode(value))
            directory.mkdir()
            with (directory/'node-owner.json').open('x',encoding='utf8') as stream:stream.write(encode(value))
            return directory

    def release(self,lease):
        key=namespace(lease.grant_ref)
        with self._guard(key):
            directory=self.root/key;record=self.records/(key+'.json')
            validate_local_path(directory);validate_local_path(record)
            if not record.is_file():return False # no proof for external engines
            with record.open('rb') as stream:raw=stream.read(4097)
            if len(raw)>4096:raise ValueError('node owner record exceeds its limit')
            value=json.loads(raw)
            if (value.get('schema')!='codrax-node-workspace/1' or value.get('namespace')!=key
                    or value.get('owner')!=_owner(lease)):
                raise ValueError('node residency ownership changed; not removed')
            if value.get('state')=='released':return not directory.exists()
            if value.get('state')!='allocated':raise ValueError('invalid node residency state')
            if directory.exists():
                with (directory/'node-owner.json').open('rb') as stream:marker=json.loads(stream.read(4097))
                if marker!=value:raise ValueError('node workspace marker changed; not removed')
                target=_filesystem_path(directory)
                # All descendants must remain under this exact owner. Junctions
                # and links are rejected before recursive removal begins.
                for candidate in target.rglob('*'):validate_local_path(candidate)
                shutil.rmtree(target)
            if directory.exists():return False
            value['state']='released'
            from ..report_recovery import atomic_text
            atomic_text(record,encode(value))
            return True


class NodeAnalysisCommand:
    """Composition adapter: explicit executable, roots and local residency."""
    def __init__(self,python,objects,engine_root,*,repository=None):
        self.python=str(python);self.objects=objects;self.engine_root=Path(engine_root).resolve()
        self.workspaces=NodeWorkspaceStore(self.engine_root)
        self.repository=repository

    def __call__(self,unit,lease,descriptor,token):
        if unit.stage in ('trace-analysis','result-assembly'):self.workspaces.reserve(unit,lease)
        elif unit.stage!='engine-analysis':raise ValueError('unsupported native analysis work stage')
        if unit.stage=='result-assembly':
            if self.repository is None:raise ValueError('result assembly needs the commit repository')
            from io import BytesIO
            parents=self.repository.dependency_results(unit.unit_id)
            packet=encode(dict(dependency_ids=unit.dependencies,commits=[asdict(commit) for commit in parents])).encode()
            if len(packet)>8*1024*1024:raise ValueError('assembly input reference set exceeds its limit')
            ref=self.objects.put(BytesIO(packet),schema_version='codrax-case-commits/1',access_domain=unit.input_refs[0].access_domain)
            from ..report_recovery import atomic_text
            envelope=json.loads(Path(descriptor).read_text(encoding='utf8'))
            envelope['assembly_ref']=asdict(ref)
            atomic_text(descriptor,encode(envelope))
        return [self.python,'-m','perfsage.runtime.analysis_child',str(self.objects.root),
            str(self.engine_root),str(descriptor),token]

    def release_storage(self,lease):
        # ProcessWorkExecutor calls only after proving the owned tree stopped.
        return self.workspaces.release(lease)
