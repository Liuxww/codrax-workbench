from threading import Event
import logging
import pytest
from perfsage.vnext.phase_progress import PhaseProgress


def test_slow_phase_logs_heartbeat_before_any_item_completes(caplog):
    heard=Event()
    class Handler(logging.Handler):
        def emit(self,record):
            if 'side=baseline' in record.getMessage():heard.set()
    handler=Handler();logger=logging.getLogger('perfsage.vnext');logger.addHandler(handler)
    try:
        with PhaseProgress('preflight',heartbeat_seconds=.01,checked_files=0) as progress:
            progress.update(side='baseline',current='trace-directory',baseline_files=2000)
            assert heard.wait(2)
        assert not progress.thread.is_alive()
        assert 'stage=preflight status=completed' in caplog.text
        assert 'checked_files=0' in caplog.text and 'baseline_files=2000' in caplog.text
    finally:logger.removeHandler(handler)


def test_failure_always_stops_heartbeat(caplog):
    with pytest.raises(ValueError):
        with PhaseProgress('input_enumeration') as progress:raise ValueError('failed')
    assert not progress.thread.is_alive()
    assert 'stage=input_enumeration status=failed' in caplog.text


def test_import_heartbeat_starts_before_workspace_or_configuration_work(tmp_path,monkeypatch,caplog):
    from perfsage.vnext import engine
    marker=object()
    def create(inputs,workspace,**options):
        assert 'stage=import_prepare status=running' in caplog.text
        assert inputs==['target'] and options['baseline']==['baseline']
        assert options['immutable_local'] is True
        return marker
    monkeypatch.setattr(engine,'_create_run',create)
    assert engine.create_run(['target'],tmp_path,baseline=['baseline'],immutable_local=True) is marker
    assert 'stage=import_prepare status=completed' in caplog.text
