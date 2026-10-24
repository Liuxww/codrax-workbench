"""Short writes must not replace an existing checkpoint or its reference."""
from contextlib import contextmanager,nullcontext
import json

import pytest

from perfsage.vnext import native_checkpoints


@pytest.mark.parametrize('kind',['native','spool'])
def test_short_checkpoint_write_preserves_previous_publication(tmp_path,monkeypatch,kind):
    destination=tmp_path/'unit.json';destination.write_bytes(b'previous checkpoint')
    reference=destination.with_suffix('.reference.json');reference.write_bytes(b'previous reference')
    original=native_checkpoints.staged_binary
    @contextmanager
    def partial(path):
        with original(path) as (stream,commit):
            class ShortWriter:
                def write(self,chunk):return stream.write(chunk[:-1])
            yield ShortWriter(),commit
    monkeypatch.setattr(native_checkpoints,'staged_binary',partial)
    request=dict(unit_identity='unit',analysis_fingerprint='fp',attempt=1,kind='fence-gap',
                 implementation={},manifest=dict(run_id='run',config={},sources=[]))
    outcome=dict(schema='native-analysis-unit-result/1',unit_identity='unit',
                 analysis_fingerprint='fp',attempt=1,analysis=dict(execution_status='completed'),
                 receipt=dict(schema='native-analysis-unit-receipt/1',unit_identity='unit',
                              analysis_fingerprint='fp',source_identities=[],kind='fence-gap',
                              run_id='run',configuration={}),continuation={})
    raw=json.dumps(outcome).encode();outcome['streamed_bytes']=len(raw)
    def producer(write,**kwargs):
        write(raw)
        return outcome
    with pytest.raises(OSError,match='short write'):
        if kind=='native':
            native_checkpoints._save_native_checkpoint(tmp_path,request,nullcontext,lambda:False,producer=producer)
        else:
            with native_checkpoints._spooled(outcome,lambda:False,destination) as (commit,_,__):commit()
    assert destination.read_bytes()==b'previous checkpoint'
    assert reference.read_bytes()==b'previous reference'
    assert not list(tmp_path.glob('*.tmp'))
