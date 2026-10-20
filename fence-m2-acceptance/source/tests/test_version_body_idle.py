import pytest
from perfsage.workbench import version_path_downloads as downloads
from perfsage.workbench.contracts import WorkbenchError
from test_workbench_version_paths import download_server


class Sink:
    limits={'max_upload_bytes':1024}
    def __init__(self):self.size=0;self.data=bytearray()
    def write(self,block):self.data.extend(block);self.size+=len(block)


def transport(monkeypatch,steps,header_delay=0):
    clock=[0];closed=[];steps=iter(steps)
    class Response:
        headers={}
        def __enter__(self):return self
        def __exit__(self,*args):closed.append(True)
        def read1(self,size):
            delay,block=next(steps);clock[0]+=delay;return block
    class Opener:
        def open(self,*args,**kwargs):clock[0]+=header_delay;return Response()
    monkeypatch.setattr(downloads.time,'monotonic',lambda:clock[0])
    monkeypatch.setattr(downloads,'build_opener',lambda *args:Opener())
    return closed


def test_body_progress_resets_idle_clock_and_header_wait_is_separate(monkeypatch):
    closed=transport(monkeypatch,[(59,b'a'),(59,b'b'),(0,b'')],header_delay=30)
    sink=Sink();downloads.download_url('http://example.test',sink,lambda:False,3600)
    assert sink.data==b'ab' and closed==[True]


@pytest.mark.parametrize('steps,written',[
    ([(61,b'a')],b''),([(10,b'a'),(61,b'b')],b'a'),([(10,b'a'),(61,b'')],b'a')])
def test_body_stall_fails_without_accepting_late_bytes_or_eof(monkeypatch,steps,written):
    closed=transport(monkeypatch,steps);sink=Sink()
    with pytest.raises(WorkbenchError) as caught:
        downloads.download_url('http://example.test',sink,lambda:False,3600)
    assert caught.value.code=='timeout' and caught.value.status==504 and caught.value.retryable
    assert '空闲' in caught.value.message and sink.data==written and closed==[True]


def test_regular_body_progress_does_not_extend_total_download_budget(monkeypatch):
    closed=transport(monkeypatch,[(40,b'a'),(40,b'b'),(40,b'c')]);sink=Sink()
    with pytest.raises(WorkbenchError) as caught:
        downloads.download_url('http://example.test',sink,lambda:False,100)
    assert caught.value.code=='timeout' and sink.data==b'ab' and closed==[True]


def test_real_response_headers_succeed_but_stalled_body_times_out(monkeypatch,download_server):
    state,url=download_server;state['body_delay']=0.3
    monkeypatch.setattr(downloads,'BODY_IDLE_SECONDS',0.1)
    sink=Sink()
    with pytest.raises(WorkbenchError) as caught:
        downloads.download_path({'base_url':url},'capture/io-map.json',sink,lambda:False,10)
    assert caught.value.code=='timeout' and '空闲' in caught.value.message
    assert sink.size==0 and state['calls']==['/files/capture/io-map.json']


def test_real_map_generation_can_exceed_connect_and_body_idle_limits(monkeypatch,download_server):
    state,url=download_server
    state['header_delay']=0.3
    monkeypatch.setattr(downloads,'CONNECT_SECONDS',0.1)
    monkeypatch.setattr(downloads,'BODY_IDLE_SECONDS',0.1)
    sink=Sink()
    downloads.download_path({'base_url':url},'capture/io-map.json',sink,lambda:False,3)
    assert b'/data/music' in sink.data


def test_real_header_generation_still_obeys_total_budget(download_server):
    state,url=download_server
    state['header_delay']=0.3
    with pytest.raises(WorkbenchError) as caught:
        downloads.download_path({'base_url':url},'capture/io-map.json',Sink(),lambda:False,0.1)
    assert caught.value.code=='timeout' and caught.value.retryable


def test_gigabyte_stream_with_continuous_progress_can_exceed_a_minute(monkeypatch):
    block=b'x'*(1024*1024)
    transport(monkeypatch,[(.2,block)]*1024+[(0,b'')],header_delay=120)
    class CountingSink:
        limits={'max_upload_bytes':2*1024**3}
        size=0
        def write(self,data):self.size+=len(data)
    sink=CountingSink()
    downloads.download_url('http://example.test/io-map.json',sink,lambda:False,3600)
    assert sink.size==1024**3
