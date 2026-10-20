"""Node-local acquisition of immutable inputs; no analysis decisions live here."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path

from .contracts import ObjectRef


@dataclass(frozen=True)
class MaterializedInputs:
    targets: tuple
    baselines: tuple
    configuration: dict
    source_bindings: dict=None


def read_descriptor(objects,ref,*,access_domain,max_bytes=65536):
    digest=hashlib.sha256()
    with objects.open(ref,access_domain=access_domain) as stream:raw=stream.read(max_bytes+1)
    if len(raw)>max_bytes:raise ValueError('source descriptor exceeds its bounded size')
    digest.update(raw)
    if digest.hexdigest()!=ref.checksum:raise ValueError('source descriptor checksum mismatch')
    return json.loads(raw)


def materialize(objects,request,root,*,access_domain,require_bindings=False):
    """One sealed work unit, not an entire version. Root is owned by its grant."""
    if set(request)!={'configuration','inputs'} or not isinstance(request['configuration'],dict):
        raise ValueError('invalid trace unit descriptor')
    inputs=request['inputs']
    if not isinstance(inputs,list) or not inputs:raise ValueError('trace unit requires sources')
    validated=[];names=set()
    for item in inputs:
        fields={'side','name','ref'}|({'source_id'} if require_bindings else set())
        if not isinstance(item,dict) or set(item)!=fields:raise ValueError('invalid source member')
        name=item['name'];side=item['side']
        if (not isinstance(name,str) or not name or name in ('.','..') or any(c in name for c in '/\\:')
                or any(ord(c)<32 for c in name) or name.endswith((' ','.'))
                or name.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}
                or side not in ('target','baseline')):
            raise ValueError('source needs a safe filename and side')
        key=(side,name.casefold())
        if key in names:raise ValueError('duplicate source filename')
        names.add(key);ref=ObjectRef(**item['ref'])
        if ref.access_domain!=access_domain or ref.schema_version not in ('codrax-trace-source/1','codrax-trace-source/2'):
            raise PermissionError('source schema or access domain differs from work unit')
        validated.append((side,name,ref,item.get('source_id')))
    if not any(side=='target' for side,_,_,_ in validated):raise ValueError('trace unit needs target inputs')
    if require_bindings:
        from ..vnext.source_bindings import validate_bindings
        validate_bindings({str(index):dict(source_id=identity,sha256=ref.checksum,side=side)
            for index,(side,_,ref,identity) in enumerate(validated)},[str(index) for index in range(len(validated))])
    root=Path(root)
    validate_local_path(root)
    root.mkdir(parents=True,exist_ok=False) # never adopt another grant's inputs
    paths={'target':[],'baseline':[]}
    bindings={} if require_bindings else None
    for side,name,ref,identity in validated:
        directory=root/side;directory.mkdir(exist_ok=True)
        path=directory/name;digest=hashlib.sha256()
        with objects.open(ref,access_domain=access_domain) as source,path.open('xb') as destination:
            for block in iter(lambda:source.read(1024*1024),b''):
                digest.update(block);destination.write(block)
        if digest.hexdigest()!=ref.checksum:raise ValueError('source checksum mismatch')
        paths[side].append(str(path.resolve()))
        if bindings is not None:bindings[str(path.resolve())]=dict(source_id=identity,sha256=ref.checksum,side=side)
    return MaterializedInputs(tuple(paths['target']),tuple(paths['baseline']),request['configuration'],bindings)


def validate_local_path(path):
    def identity(value):
        value=str(value)
        if value.startswith('\\\\?\\UNC\\'):value='\\\\'+value[8:]
        elif value.startswith('\\\\?\\'):value=value[4:]
        return os.path.normcase(value)
    path=Path(path)
    if identity(path.resolve())!=identity(path.absolute()):raise ValueError('node source path contains a link')
