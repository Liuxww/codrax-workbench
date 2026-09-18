import logging
from threading import Event, Thread

import pandas as pd
import pytest

from perfsage.provider_v2 import ProviderSession, records
from perfsage.provider_progress import ProviderProgress, CURRENT


def test_waiting_provider_heartbeat_and_cleanup(caplog):
    entered,release,heartbeat=Event(),Event(),Event()
    class Capture(logging.Handler):
        def emit(self,record):
            if 'event=heartbeat' in record.getMessage(): heartbeat.set()
    logger=logging.getLogger('perfsage.pipeline')
    logger.setLevel(logging.INFO)
    capture=Capture(); logger.addHandler(capture)
    class Source:
        def load_frames(self):
            entered.set();release.wait(3)
            return pd.DataFrame([{'a':1}])
    session=ProviderSession(Source(),heartbeat_seconds=.01)
    output=[]
    with caplog.at_level(logging.INFO,logger='perfsage.pipeline'):
        thread=Thread(target=lambda:output.append(session._get(('private-case',),'load_frames',lambda r:records(r,'frames',('a',)))))
        try:
            thread.start()
            assert entered.wait(2) and heartbeat.wait(2)
        finally:
            release.set();thread.join(3);logger.removeHandler(capture)
    assert output==[[{'a':1}]]
    messages='\n'.join(r.getMessage() for r in caplog.records)
    assert 'phase=provider_execution' in messages and 'waiting_at=' in messages
    assert 'phase=provider_returned' in messages and 'phase=dataframe_to_records' in messages
    assert 'rows_total=1' in messages and 'private-case' not in messages
    assert not thread.is_alive()


def test_conversion_progress_and_exception_location_without_payload(caplog):
    caplog.set_level(logging.INFO,logger='perfsage.pipeline')
    monitor=ProviderProgress('load_frames','safe',.01)
    with pytest.raises(ValueError):
        with monitor:
            records(pd.DataFrame({'a':range(10001)}),'frames',('a',))
            raise ValueError('secret-payload')
    messages='\n'.join(r.getMessage() for r in caplog.records)
    assert 'rows_processed=10000' in messages
    assert 'error_type=ValueError' in messages and 'failure_at=' in messages
    assert 'secret-payload' not in messages
    assert CURRENT.get() is None and not monitor.worker.is_alive()


def test_contract_error_retains_field_and_rule(caplog):
    caplog.set_level(logging.INFO,logger='perfsage.pipeline')
    class Source:
        def load_frames(self): return pd.DataFrame({'a':[None]})
    with pytest.raises(ValueError):
        ProviderSession(Source())._get(('test',),'load_frames',lambda r:records(r,'target.frames',('a',)))
    messages='\n'.join(r.getMessage() for r in caplog.records)
    assert 'target.frames[0].a' in messages and 'required value missing' in messages
    assert 'phase=required_field_validation' in messages and 'event=failed' in messages
