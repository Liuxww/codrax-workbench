"""Shared auxiliary inputs scale with map sources, not Trace directories."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from perfsage.vnext import io_converter
from test_workbench_inputs import environment
from test_prepared_metadata import install_tools


@pytest.mark.parametrize('workers',[1,4])
def test_preparation_deduplicates_sources_and_attaches_every_directory(environment,monkeypatch,workers):
    from perfsage.workbench import prepared_metadata
    from perfsage.vnext import local_tools
    store,root=environment
    install_tools(store,root.parent/'tools')
    files=[str(root/'one.txt'),str(root/'two.txt')]
    for path in files:Path(path).write_text('{}')
    contexts=[dict(data_directory=str(root/str(i)),operation_files=[],
                   io_map_files=list(reversed(files)) if i%2 else files) for i in range(180)]
    contexts.extend([dict(data_directory=str(root/'different'),operation_files=[],io_map_files=files[:1]),
                     dict(data_directory=str(root/'empty'),operation_files=[],io_map_files=[])])
    entries=[dict(kind='trace',root_id='root',side='target',asset_id=str(i),
                  path=str(root/str(i)/'trace'),prepared_context=context) for i,context in enumerate(contexts)]
    monkeypatch.setattr(local_tools,'collect',lambda *a,**k:dict(scopes=[],status='ready'))
    calls=[]
    def execute(run,request,config,**kwargs):
        calls.append(request)
        return dict(records={'8:0':{'42':dict(path='/data/file')}},elapsed_ms=0)
    monkeypatch.setattr(io_converter,'_execute',execute)
    manifest=prepared_metadata.prepare(store,dict(id='dataset',project_id='project'),{},
        dict(entries=entries),lambda:False,workers=workers)
    maps=manifest['prepared_metadata']['maps']
    assert not calls
    assert len(maps)==361 and len({row['path'] for row in maps})==2
    assert all(row['deferred'] for row in maps)
    assert all(row['prepared_context'].get('io_map_deferred') for row in entries)
    assert not entries[-1]['prepared_context'].get('io_map_file')


@pytest.mark.parametrize('compatibility',[False,True])
def test_distinct_directories_read_validate_once_and_share_object(tmp_path,monkeypatch,compatibility):
    path=tmp_path/'inode.json'
    path.write_text(json.dumps({'8:0':{'0x2a':'/data/file'}}))
    sources=[dict(path='trace',data_directory=str(tmp_path/str(i)),io_map_file=str(path),
                  io_map_prepared=True,conversion_id=str(i),raw_identity=dict(dev='8:0',ino='42')) for i in range(180)]
    calls=[];validate=io_converter._validate_directory_map
    def checked(*args):
        calls.append(1);return validate(*args)
    monkeypatch.setattr(io_converter,'_validate_directory_map',checked)
    reads=[];read=Path.read_text
    def counted(self,*args,**kwargs):
        reads.append(self);return read(self,*args,**kwargs)
    monkeypatch.setattr(Path,'read_text',counted)
    config=dict(semantic_version='prepared-directory-map/1')
    if compatibility:
        maps,errors,_=io_converter._load_directory_maps(tmp_path,dict(records=sources),config)
    else:
        loaded=io_converter.DirectoryMaps(tmp_path,sources,config,cancelled=lambda:False)
        maps,errors=loaded.maps,loaded.errors
    assert not errors and calls==[1] and reads==[path]
    assert len({id(value) for value in maps.values()})==1
    assert next(iter(maps.values()))=={'8:0':{'42':dict(path='/data/file')}}
    before=deepcopy(maps)
    replies=io_converter._resolve_directory_records(dict(records=sources),maps,errors)
    assert all(row['status']=='mapped' for row in replies.values()) and maps==before


@pytest.mark.parametrize('reuse_sample',[False,True])
def test_wait_repeats_each_minute_with_memory_and_resident_bytes(monkeypatch,caplog,reuse_sample):
    from perfsage.vnext import case_scheduler
    ticks=[0];samples=[];checks=[0]
    monkeypatch.setattr(case_scheduler,'monotonic',lambda:ticks[0])
    def can_admit():
        checks[0]+=1;ticks[0]+=30
        allowed=checks[0]>6
        return (allowed,dict(uss_bytes=123,budget_bytes=456)) if reuse_sample else allowed
    def status():
        samples.append(ticks[0]);return dict(uss_bytes=123,budget_bytes=456)
    jobs=[dict(id=0,batch=dict(sources=[{}]))]
    with case_scheduler.prepared_batches(jobs,2,lambda *a:None,lambda *a:None,lambda:None,
            can_admit=can_admit,memory_status=status) as batches:
        assert len(list(batches))==1
    repeated=[row.message for row in caplog.records if 'status=waiting' in row.message and 'uss_bytes=' in row.message]
    assert len(repeated)==2 and len(samples)==(0 if reuse_sample else 2)
    assert all('reason=memory_headroom' in row and 'uss_bytes=123 budget_bytes=456 resident_bytes=0' in row for row in repeated)
