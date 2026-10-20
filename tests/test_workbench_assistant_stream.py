import json
import pytest
from perfsage.workbench.assistant_stream import read_model_stream, reply_preview


def sse(content, finish='stop'):
    for char in content:
        yield ('data: '+json.dumps({'choices':[{'delta':{'content':char}}]})+'\n').encode()
    yield ('data: '+json.dumps({'choices':[{'delta':{},'finish_reason':finish}]})+'\n').encode()
    yield b'data: [DONE]\n'


def test_preview_handles_partial_escapes_and_never_streams_operations():
    assert reply_preview('{"reply":"hello\\u4f',True)=='hello'
    assert reply_preview('{"reply":"hello\\nworld',True)=='hello\nworld'
    assert reply_preview('{"action":"cancel","reply":"wrong"}')==''
    assert reply_preview('{"action":"chat","reply":"hello')=='hello'


def test_model_stream_is_bounded_and_returns_complete_text():
    events=[];content='{"reply":"measure高负载。[1]"}'
    result=read_model_stream(sse(content),events.append,True)
    assert result['message']['content']==content and result['finish_reason']=='stop'
    assert events and all(event['provisional'] for event in events if event['type']=='text')
    assert events[0]['type']=='status' and events[0]['phase']=='generating_answer'
    assert read_model_stream(sse('{"action":"cancel"}'),lambda event:pytest.fail('operation preview'))
    with pytest.raises(ValueError,match='incomplete'):
        read_model_stream([b'data: [DONE]\n'],events.append)


def test_stream_disconnect_propagates_without_becoming_an_action():
    import asyncio
    def stopped(event):raise asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):read_model_stream(sse('{"reply":"hello"}'),stopped,True)


def test_slow_plain_report_stream_previews_multiple_chunks_before_done():
    import time
    observed=[];done=False
    def slow():
        nonlocal done
        for text in ['RV CreateView','高负载，','Running 23.34ms。','[1]']:
            time.sleep(.045)
            yield ('data: '+json.dumps({'choices':[{'delta':{'content':text}}]})+'\n').encode()
            assert any(row['type']=='text' for row in observed)
        yield ('data: '+json.dumps({'choices':[{'delta':{},'finish_reason':'stop'}]})+'\n').encode()
        done=True
        yield b'data: [DONE]\n'
    def emit(event):
        assert not done
        observed.append(event)
    result=read_model_stream(slow(),emit,True)
    previews=[row['text'] for row in observed if row['type']=='text']
    assert len(previews)>=3 and previews[-1]=='RV CreateView高负载，Running 23.34ms。[1]'
    assert result['message']['content']==previews[-1]
    assert sum(row['type']=='status' for row in observed)==1


@pytest.mark.parametrize('content',[
    '{"action":"cancel","job_id":"job-a"}',
    '{"action":"cancel","reply":"should never preview"}',
    '```json\n{"action":"cancel","job_id":"job-a"}\n```',
])
def test_operation_content_is_not_a_text_preview_even_for_read_only_report(content):
    assert reply_preview(content,True)==''
    assert reply_preview(content,False)==''
    events=[]
    read_model_stream(sse(content),events.append,True)
    assert events==[]


def test_plaintext_is_report_only_and_partial_unicode_escape_is_safe():
    assert reply_preview('正在执行取消',False)==''
    assert reply_preview('RV CreateView高负载',True)=='RV CreateView高负载'
    assert reply_preview('`RV CreateView` 高负载',True)=='`RV CreateView` 高负载'
    assert reply_preview('{"reply":"\\u4e2d\\u6587',True)=='中文'
    assert reply_preview('{"reply":"中文\\n尾部\\',True)=='中文\n尾部'


def test_stream_error_and_cancel_do_not_complete_or_emit_action():
    import asyncio
    events=[]
    def response():
        yield b'data: {"choices":[{"delta":{"content":"hello"}}]}\n'
        raise TimeoutError('synthetic timeout')
    with pytest.raises(TimeoutError):read_model_stream(response(),events.append,True)
    assert not any(row.get('action') for row in events)
    def cancel(event):raise asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):read_model_stream(sse('plain report'),cancel,True)


def test_reasoning_only_chunks_are_never_previewed_or_called_body_generation():
    events=[]
    def chunks():
        yield ('data: '+json.dumps({'choices':[{'delta':{'reasoning_content':'private reasoning'}}]})+'\n').encode()
        assert events==[]
        yield ('data: '+json.dumps({'choices':[{'delta':{'content':'公开报告结论[1]'},'finish_reason':'stop'}]})+'\n').encode()
        yield b'data: [DONE]\n'
    result=read_model_stream(chunks(),events.append,True)
    assert result['message']['content']=='公开报告结论[1]'
    assert all('private' not in str(event) for event in events)
