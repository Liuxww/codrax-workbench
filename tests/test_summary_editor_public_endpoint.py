import json
from types import SimpleNamespace

import pytest

from perfsage.vnext.summary_editor import edit, fact_html, section_html


def test_private_frame_request_uses_local_clip_and_numeric_scheduler_evidence(monkeypatch):
    from perfsage.vnext.summary_framewise import _interval_question

    monkeypatch.setenv("CODRAX_OMIT_TRACE_ATTACHMENT_PREVIEW", "1")
    plan = SimpleNamespace(operation={"atom_scene_operation": "private-scene"})
    row = {"observation_id": "id", "start_ns": 100, "end_ns": 200, "thread_id": 1,
           "frame_metrics": {"scheduler_states": [{"name": "running", "duration_ms": 3.4}]}}
    clip = {"side": "target", "path": "G:/private-path/target.ftrace", "export_receipt": {}}
    question = _interval_question(plan, {}, [clip], "调查已选帧", [row],
                                  frame_scope={}, detail_path="G:/private-path/request.json")
    assert "../target.ftrace" in question
    assert '"running": 3.4' in question
    assert "private" not in question and "request.json" not in question


def test_deepseek_composes_references_without_private_frame_prose(monkeypatch):
    httpx = pytest.importorskip("httpx")
    pytest.importorskip("langchain_openai")
    captured = []

    def reply(request):
        captured.append(request.content)
        body = json.loads(request.content)
        payload = json.loads(body["messages"][-1]["content"])
        section = payload["sections"][0]
        composition = {"sections": [{"section": section["section"], "paragraphs": [{
            "topic": topic["topic"], "title": topic["titles"][0], "text": topic["draft"],
        } for topic in section["topics"]]}]}
        return httpx.Response(200, json={"id": "test", "model": "deepseek-flash",
            "object": "chat.completion", "created": 1, "choices": [{"index": 0,
            "finish_reason": "stop", "message": {"role": "assistant",
                                                "content": json.dumps(composition)}}]})

    class CapturingClient(httpx.AsyncClient):
        def __init__(self, **kwargs):
            super().__init__(**{**kwargs, "transport": httpx.MockTransport(reply)})

    monkeypatch.setattr(httpx, "AsyncClient", CapturingClient)
    settings = {"endpoints": [{"url": "https://api.deepseek.com/v1/chat/completions",
                                "model": "deepseek-flash", "api_key": "local-test"}]}
    fact = fact_html("<li>private.process.canary waited 3.4 ms</li>",
                     "codrax-investigation-conclusion-1", frames=1)
    private_topic = fact_html("<li>second private point</li>", "measured-private-component")
    result, receipt = edit(settings, section_html("frames", [fact, private_topic]),
                           lambda: None, guide="private guide", prompt_prefix="private prefix")
    assert len(captured) == 1
    assert b"private" not in json.loads(captured[0])["messages"][-1]["content"].encode()
    assert b"private guide" not in captured[0] and b"private prefix" not in captured[0]
    assert receipt["status"] == "langchain_verified"
    assert "private.process.canary waited 3.4 ms" in result
    assert "second private point" in result
