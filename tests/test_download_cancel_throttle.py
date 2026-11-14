"""Body polling is throttled; deadline and lifecycle fences remain immediate."""
import pytest

from perfsage.workbench import version_path_downloads as downloads
from perfsage.workbench.contracts import WorkbenchError
from test_version_body_idle import Sink
from test_workbench_inputs import environment


def response(monkeypatch,steps,header_delay=0):
    clock=[0.0];closed=[];reads=[];steps=iter(steps)
    class Response:
        headers={}
        def __enter__(self):return self
        def __exit__(self,*args):closed.append(True)
        def read1(self,size):
            reads.append(size)
            delay,block=next(steps);clock[0]+=delay;return block
    class Opener:
        def open(self,*args,**kwargs):clock[0]+=header_delay;return Response()
    monkeypatch.setattr(downloads.time,'monotonic',lambda:clock[0])
    monkeypatch.setattr(downloads,'build_opener',lambda *args:Opener())
    return clock,closed,reads


def test_loop_checks_at_most_once_per_second_and_always_checks_eof(monkeypatch):
    clock,closed,reads=response(monkeypatch,[(.25,b'x')]*10+[(0,b'')])
    checks=[]
    def cancelled():checks.append(clock[0]);return False
    sink=Sink()
    downloads.download_url('http://example.test/trace',sink,cancelled,10)
    assert checks==[0,1,2,2.5]  # Start, periodic body checks, forced completion.
    assert sink.data==b'x'*10 and closed==[True] and len(reads)==11


def test_cancelled_before_start_never_opens_response(monkeypatch):
    _,closed,reads=response(monkeypatch,[])
    with pytest.raises(WorkbenchError,match='cancelled'):
        downloads.download_url('http://example.test/trace',Sink(),lambda:True,10)
    assert closed==reads==[]


def test_periodic_cancel_rejects_current_block_and_closes_response(monkeypatch):
    clock,closed,reads=response(monkeypatch,[(.25,b'x')]*8)
    sink=Sink();checks=[]
    def cancelled():checks.append(clock[0]);return clock[0]>=.5
    with pytest.raises(WorkbenchError,match='cancelled'):
        downloads.download_url('http://example.test/trace',sink,cancelled,10)
    assert checks==[0,1] and sink.data==b'xxx' and len(reads)==4 and closed==[True]


def test_short_download_cannot_skip_cancel_after_response_closes(monkeypatch):
    _,closed,_=response(monkeypatch,[(.1,b'x'),(.1,b'')])
    with pytest.raises(WorkbenchError,match='cancelled'):
        downloads.download_url('http://example.test/trace',Sink(),lambda:bool(closed),10)
    assert closed==[True]


def test_header_wait_does_not_defer_first_body_cancel_check(monkeypatch):
    clock,closed,reads=response(monkeypatch,[],header_delay=2)
    with pytest.raises(WorkbenchError,match='cancelled'):
        downloads.download_url('http://example.test/trace',Sink(),lambda:clock[0]>=1,10)
    assert closed==[True] and reads==[]


def test_each_block_still_checks_deadline_inside_cancel_poll_interval(monkeypatch):
    clock,closed,reads=response(monkeypatch,[(.1,b'x')]*5)
    checks=[];sink=Sink()
    def cancelled():checks.append(clock[0]);return False
    with pytest.raises(WorkbenchError) as caught:
        downloads.download_url('http://example.test/trace',sink,cancelled,.25)
    assert caught.value.code=='timeout' and caught.value.retryable
    assert checks==[0] and sink.data==b'xx' and len(reads)==3 and closed==[True]


def test_many_partial_reads_do_not_amplify_cancel_queries(monkeypatch):
    clock,closed,_=response(monkeypatch,[(.00025,b'x')]*4096+[(0,b'')])
    checks=[]
    def cancelled():checks.append(clock[0]);return False
    downloads.download_url('http://example.test/trace',Sink(),cancelled,10)
    assert len(checks)==3  # Start, one periodic check, forced completion.
    assert checks[1]-checks[0]>=1 and closed==[True]


@pytest.mark.parametrize('edge',['eof','before_commit','timeout'])
def test_real_file_owner_rejects_cancel_timeout_and_cleans_partial(environment,monkeypatch,edge):
    from types import SimpleNamespace
    from perfsage.workbench import version_trace_files as files, version_transfer
    from test_version_trace_files import setup
    store,_=environment;job,entries=setup(store)
    entry=entries[0]
    entry['item'].update(file_path='capture/original.ftrace',path_prefix='capture/')
    files.admit(store,job,entries)
    _,closed,_=response(monkeypatch,[(11 if edge=='timeout' else .1,b'trace-0'),(.1,b'')])
    cancelled=[False];allocated=[];real_sink=files.TraceFileSink
    def sink(*args,**kwargs):
        result=real_sink(*args,**kwargs);allocated.append(result);return result
    monkeypatch.setattr(files,'TraceFileSink',sink)
    monkeypatch.setattr(version_transfer,'TRANSFER_ATTEMPTS',1)
    if edge=='before_commit':
        transfer=version_transfer.transfer_into
        def complete(*args,**kwargs):
            transfer(*args,**kwargs)
            cancelled[0]=True
        monkeypatch.setattr(version_transfer,'transfer_into',complete)
    provider=SimpleNamespace(settings=dict(download={'base_url':'http://example.test'},download_seconds=10))
    with pytest.raises(WorkbenchError) as caught:
        files.acquire(store,entry,provider,lambda:cancelled[0] or (edge=='eof' and bool(closed)))
    assert caught.value.code==('timeout' if edge=='timeout' else 'cancelled')
    assert closed==[True] and len(allocated)==1
    assert allocated[0].closed and allocated[0].stream.closed
    directory=files.object_directory(store,entry)
    assert files.completed_file(directory) is None and list(directory.iterdir())==[]
