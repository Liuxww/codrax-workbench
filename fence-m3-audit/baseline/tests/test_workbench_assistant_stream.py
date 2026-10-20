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
    assert events and all(event['provisional'] for event in events)
    assert read_model_stream(sse('{"action":"cancel"}'),lambda event:pytest.fail('operation preview'))
    with pytest.raises(ValueError,match='incomplete'):
        read_model_stream([b'data: [DONE]\n'],events.append)


def test_stream_disconnect_propagates_without_becoming_an_action():
    import asyncio
    def stopped(event):raise asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):read_model_stream(sse('{"reply":"hello"}'),stopped,True)
