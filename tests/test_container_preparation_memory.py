"""A batch must release each extracted input before acquiring the next one."""
from pathlib import Path
import pytest
from perfsage.vnext.source_preparation import prepare_sources


@pytest.mark.parametrize('write_failure',[False,True])
def test_previous_container_payload_is_released_before_next_extract(tmp_path,monkeypatch,write_failure):
    from perfsage import trace_adapters
    from perfsage.vnext import case_working_set
    alive=set();seen=[]
    class Payload(bytes):
        def __new__(cls):
            value=super().__new__(cls,b'controlled ftrace payload');alive.add(id(value));return value
        def __del__(self):alive.discard(id(self))
    rows=[dict(source_id=str(i),path=str(tmp_path/str(i)),format='zip_text_ftrace',status='observed') for i in range(3)]
    monkeypatch.setattr(case_working_set,'stage_sources',lambda *args:rows)
    def extract(*args):
        seen.append(len(alive))
        return Payload(),'zip_text_ftrace','trace'
    monkeypatch.setattr(trace_adapters,'extract_zip_trace',extract)
    original=Path.write_bytes
    def write(path,data):
        if write_failure and path.parent.name=='0':raise OSError('controlled disk failure')
        return original(path,data)
    monkeypatch.setattr(Path,'write_bytes',write)
    assets,_=prepare_sources(tmp_path/'run','unit',rows,max_trace_bytes=1024,event_names=[],
        trace_conversion={},trace_streamer={},cancelled=lambda:False)
    assert seen==[0,0,0] and not alive
    assert assets[0].get('status')==('failed' if write_failure else 'observed')
    assert all(row['format']=='text_ftrace' for row in assets[1:])
