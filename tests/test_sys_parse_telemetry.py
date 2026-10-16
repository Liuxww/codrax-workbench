"""Expose waiting phases without changing tool execution or cache ownership."""
import shutil

from test_trace_streamer import database


def test_official_tool_validation_and_index_have_distinct_progress(database,tmp_path,monkeypatch):
    import perfsage.trace_streamer as streamer
    import perfsage.vnext.phase_progress as telemetry
    phases=[];indexes=[];filemap=[]
    class Progress:
        def __init__(self,stage,**fields):
            self.stage=stage
            phases.append(stage)
            assert fields['current_file']==database.name and fields['worker_pid']>0
        def __enter__(self):return self
        def update(self,**fields):
            if self.stage=='official_index':indexes.append(fields['index'])
            elif self.stage=='native_filemap':filemap.append(fields)
            else:raise AssertionError('unexpected progress update: '+self.stage)
        def __exit__(self,*args):return False
    def export(command,**kwargs):
        assert phases[-1]=='official_execute'
        assert kwargs['timeout']==1800
        shutil.copyfile(database,command[command.index('-e')+1])
    monkeypatch.setattr(telemetry,'PhaseProgress',Progress)
    monkeypatch.setattr(streamer.subprocess,'run',export)
    tool=tmp_path/'tool';tool.write_bytes(b'fixture')
    output=streamer.prepare(database,'fixture',tmp_path/'output',{'executable':str(tool)})
    assert output.is_file()
    assert phases==['official_execute','official_validate','official_index','native_filemap']
    assert len(indexes)==8 and indexes[-1]=='ps_thread_itid'
    # This fixture is an already-exported SQLite DB, not a raw SYS file.
    # Optional filemap extraction reports its unavailable reason separately.
    assert len(filemap)==1 and filemap[0]['status']=='unavailable' and filemap[0]['reason']
    assert streamer.prepare(database,'fixture',tmp_path/'output',{'executable':str(tool)})==output
    assert len(phases)==4 and len(filemap)==1


def test_lease_wait_reports_owner_without_reclaiming_live_lease(tmp_path,monkeypatch,caplog):
    import perfsage.stage_cache_vnext as module
    cache=module.StageCache(tmp_path/'cache.sqlite')
    key='a'*64
    owned,token=cache._acquire(key)
    waiting=module.StageCache(tmp_path/'cache.sqlite')
    def release_after_observation(seconds):
        assert 'stage=stage_cache_lease status=waiting' in caplog.text
        assert 'owner_pid=' in caplog.text
        assert owned.is_file()
        cache._release(owned,token)
    monkeypatch.setattr(module,'sleep',release_after_observation)
    acquired,new_token=waiting._acquire(key)
    assert new_token!=token
    waiting._release(acquired,new_token)
    assert not acquired.exists()
