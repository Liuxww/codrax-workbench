"""Mutable learning metadata must survive immutable source generations."""
import os
from pathlib import Path
from unittest.mock import patch

import pytest

import update
from test_release_runtime import installation
from perfsage.frame_marker_statistics import FrameMarkerStatistics,default_statistics_path
from test_frame_marker_statistics import rows


@pytest.mark.parametrize('explicit',[False,True])
def test_serve_selects_writable_statistics_before_scheduler(tmp_path,monkeypatch,explicit):
    from perfsage.workbench.cli import main
    from perfsage.workbench import app,scheduler,default_codrax
    import uvicorn
    workspace=tmp_path/'data';expected=tmp_path/'custom.sqlite' if explicit else workspace/'frame-marker-statistics.sqlite'
    class Scheduler:
        def __init__(self,*args,**kwargs):pass
        def start(self):assert Path(default_statistics_path())==expected
        def stop(self):pass
    monkeypatch.setattr(scheduler,'Scheduler',Scheduler)
    monkeypatch.setattr(default_codrax,'connect_defaults',lambda *args,**kwargs:None)
    monkeypatch.setattr(app,'create_app',lambda *args,**kwargs:object())
    monkeypatch.setattr(uvicorn,'run',lambda *args,**kwargs:None)
    with patch.dict(os.environ,{},clear=False):
        os.environ.pop('PERFSAGE_FRAME_MARKER_STATS',None)
        if explicit:os.environ['PERFSAGE_FRAME_MARKER_STATS']=str(expected)
        main(['--workspace',str(workspace),'serve'])


def test_legacy_statistics_copy_preserves_counts_and_batch_deduplication(tmp_path):
    project,venv,workspace,unit=installation(tmp_path)
    legacy=project/'runtime/frame-marker-statistics.sqlite';source=FrameMarkerStatistics(legacy)
    frames=rows();source.observe(frames);before=source.snapshot(frames);raw=legacy.read_bytes();calls=[]
    update.migrate_marker_statistics(project,workspace,lambda args,env:calls.append(args),{})
    migrated=FrameMarkerStatistics(workspace/'frame-marker-statistics.sqlite')
    assert migrated.snapshot(frames)==before
    migrated.observe(frames)
    assert migrated.snapshot(frames)==before and legacy.read_bytes()==raw
    assert calls[0][:2]==['chown','perfsage:perfsage']


def test_existing_statistics_are_never_replaced(tmp_path):
    project,venv,workspace,unit=installation(tmp_path)
    (project/'runtime/frame-marker-statistics.sqlite').write_bytes(b'old')
    target=workspace/'frame-marker-statistics.sqlite';target.write_bytes(b'keep')
    update.migrate_marker_statistics(project,workspace,lambda *args:pytest.fail('existing data was touched'),{})
    assert target.read_bytes()==b'keep'


def test_failed_statistics_copy_keeps_source_and_removes_partial(tmp_path):
    project,venv,workspace,unit=installation(tmp_path)
    source=project/'runtime/frame-marker-statistics.sqlite';source.write_bytes(b'not a database')
    with pytest.raises(ValueError,match='marker statistics migration'):
        update.migrate_marker_statistics(project,workspace,lambda *args:None,{})
    assert source.read_bytes()==b'not a database'
    assert not (workspace/'frame-marker-statistics.sqlite').exists()
    assert not list(workspace.glob('*.part'))


def test_probe_statistics_are_isolated_and_environment_restored(tmp_path,monkeypatch):
    import release_probe,native_deployment,release_runtime
    from perfsage import native_unit
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS',str(tmp_path/'private.sqlite'))
    monkeypatch.setattr(release_runtime,'verify_release',lambda root:None)
    monkeypatch.setattr(native_deployment,'verify_runtime',lambda *args:None)
    class ReachedScenarios(Exception):pass
    scratch=tmp_path/'probe';scratch.mkdir()
    def inspect(*args):
        assert Path(default_statistics_path())==scratch/'frame-marker-statistics.sqlite'
        raise ReachedScenarios
    monkeypatch.setattr(release_probe,'probe_service_scenarios',inspect)
    with pytest.raises(ReachedScenarios):release_probe.probe(scratch)
    assert default_statistics_path()==str(tmp_path/'private.sqlite')
    assert not (tmp_path/'private.sqlite').exists()


def test_metadata_backup_restores_learned_statistics(tmp_path):
    from perfsage.workbench.storage import Store
    from perfsage.workbench.operations import backup,restore
    store=Store(tmp_path/'data').initialize();frames=rows()
    stats=FrameMarkerStatistics(store.root/'frame-marker-statistics.sqlite');stats.observe(frames)
    expected=stats.snapshot(frames)
    backup(store,tmp_path/'before.zip')
    restore(tmp_path/'before.zip',tmp_path/'restored')
    copied=FrameMarkerStatistics(tmp_path/'restored/frame-marker-statistics.sqlite')
    assert copied.snapshot(frames)==expected
    copied.observe(frames);assert copied.snapshot(frames)==expected


def test_late_existing_statistics_are_not_overwritten(tmp_path):
    project,venv,workspace,unit=installation(tmp_path)
    source=FrameMarkerStatistics(project/'runtime/frame-marker-statistics.sqlite');source.observe(rows())
    target=workspace/'frame-marker-statistics.sqlite'
    def late_owner(args,env):target.write_bytes(b'operator data')
    update.migrate_marker_statistics(project,workspace,late_owner,{})
    assert target.read_bytes()==b'operator data' and not list(workspace.glob('*.part'))


def test_legacy_statistics_are_preserved_before_update_backup(tmp_path):
    from test_release_runtime import commands
    project,venv,workspace,unit=installation(tmp_path);frames=rows()
    source=FrameMarkerStatistics(project/'runtime/frame-marker-statistics.sqlite');source.observe(frames)
    expected=source.snapshot(frames);calls=[];run=commands(calls);seen=[]
    def runner(args,env):
        if 'backup' in list(map(str,args)):
            assert FrameMarkerStatistics(workspace/'frame-marker-statistics.sqlite').snapshot(frames)==expected
            seen.append(True)
        run(args,env)
    update.perform(project,project/'runtime/build/with-statistics',venv,workspace,project/'runtime/backups',runner,
        check=lambda _:[],ready=lambda _:None,full=True)
    assert seen==[True]
