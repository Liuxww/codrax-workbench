from dataclasses import asdict,replace
from pathlib import Path
import time
import pytest
from perfsage.runtime.node_workspace import NodeWorkspaceStore,namespace,verify_workspace
from perfsage.runtime.contracts import ObjectRef,WorkUnit,WorkLease


def owned(tmp_path):
    ref=ObjectRef('sha256:'+'a'*64,'a'*64,'codrax-trace-unit/2','project')
    unit=WorkUnit('task',1,'case','plan/1','trace-analysis',(ref,))
    lease=WorkLease(unit.unit_id,'owner','node',1,time.time()+60,'grant')
    store=NodeWorkspaceStore(tmp_path/'engines')
    return store,unit,lease,store.reserve(unit,lease)


def test_owned_storage_release_is_repeatable_and_preserves_external_source(tmp_path):
    store,unit,lease,path=owned(tmp_path)
    external=tmp_path/'shared.ftrace';external.write_bytes(b'original')
    (path/'input.ftrace').write_bytes(external.read_bytes())
    (path/'tool.sqlite').write_bytes(b'db')
    verify_workspace(path,asdict(unit),namespace(lease.grant_ref))
    assert store.release(lease) is True
    assert store.release(lease) is True
    assert not path.exists() and external.read_bytes()==b'original'


def test_foreign_owner_and_modified_marker_cannot_delete_workspace(tmp_path):
    store,unit,lease,path=owned(tmp_path)
    with pytest.raises(ValueError,match='ownership'):store.release(replace(lease,owner_id='other'))
    (path/'node-owner.json').write_text('{}')
    with pytest.raises(ValueError,match='marker'):store.release(lease)
    assert path.exists()


def test_unknown_external_workspace_never_claims_release(tmp_path):
    store,unit,lease,path=owned(tmp_path)
    unknown=replace(lease,grant_ref='external')
    assert store.release(unknown) is False
    assert path.exists()


def test_repeat_reservation_cannot_adopt_directory(tmp_path):
    store,unit,lease,path=owned(tmp_path)
    with pytest.raises(FileExistsError):store.reserve(unit,lease)
    with pytest.raises(ValueError):verify_workspace(path,dict(asdict(unit),semantic_key='other'),namespace(lease.grant_ref))


def test_symlink_descendant_is_rejected_before_removal(tmp_path):
    store,unit,lease,path=owned(tmp_path)
    outside=tmp_path/'outside';outside.mkdir();(outside/'keep').write_bytes(b'keep')
    try:(path/'escape').symlink_to(outside,target_is_directory=True)
    except OSError:pytest.skip('host does not grant symlink creation')
    with pytest.raises(ValueError,match='link'):store.release(lease)
    assert (outside/'keep').read_bytes()==b'keep' and path.exists()
