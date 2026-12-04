import json

from fastapi.testclient import TestClient

import app as app_module
from agent import build_graph
from helpers import FakeLLM, make_fake_tools
from test_agent import happy_responder


def events_from(response):
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


def test_stream_sends_steps_then_report(monkeypatch):
    graph = build_graph(FakeLLM(happy_responder()), make_fake_tools())
    monkeypatch.setattr(app_module, "get_graph", lambda: graph)

    res = TestClient(app_module.app).get("/api/research", params={"question": "compare A and B"})
    events = events_from(res)

    assert res.headers["content-type"].startswith("text/event-stream")
    assert [e["node"] for e in events if e["type"] == "step"] == [
        "planner", "researcher", "researcher", "writer", "critic",
    ]
    assert events[-1]["type"] == "report"
    assert "## Sources" in events[-1]["text"]


def test_errors_are_generic_not_leaked(monkeypatch):
    def boom():
        raise RuntimeError("secret internal detail with sk-12345")

    monkeypatch.setattr(app_module, "get_graph", boom)
    res = TestClient(app_module.app).get("/api/research", params={"question": "anything long enough"})
    events = events_from(res)
    assert events[-1]["type"] == "error"
    assert "sk-12345" not in res.text


def test_question_length_is_validated():
    client = TestClient(app_module.app)
    assert client.get("/api/research", params={"question": "hi"}).status_code == 422
    assert client.get("/api/research", params={"question": "x" * 501}).status_code == 422
    assert client.get("/api/research").status_code == 422


def test_root_and_health():
    client = TestClient(app_module.app)
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/").json()["docs"] == "/docs"


def test_cors_allows_the_frontend_origin_only():
    client = TestClient(app_module.app)
    ok = client.get("/health", headers={"Origin": "http://localhost:3000"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3000"

    evil = client.get("/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in evil.headers


def test_stream_response_carries_cors_header(monkeypatch):
    graph = build_graph(FakeLLM(happy_responder()), make_fake_tools())
    monkeypatch.setattr(app_module, "get_graph", lambda: graph)
    res = TestClient(app_module.app).get(
        "/api/research", params={"question": "compare A and B"}, headers={"Origin": "http://localhost:3000"}
    )
    assert res.headers.get("access-control-allow-origin") == "http://localhost:3000"


def test_steps_carry_structured_data_and_timing(monkeypatch):
    graph = build_graph(FakeLLM(happy_responder()), make_fake_tools())
    monkeypatch.setattr(app_module, "get_graph", lambda: graph)

    res = TestClient(app_module.app).get("/api/research", params={"question": "compare A and B"})
    steps = [e for e in events_from(res) if e["type"] == "step"]

    assert steps[0]["data"]["sub_questions"] == ["What is A?", "What is B?"]
    assert steps[1]["data"]["question"] == "What is A?"
    assert steps[1]["data"]["tools"][0]["name"] == "web_search"
    assert steps[3]["data"]["draft"] == 1 and steps[3]["data"]["words"] > 0
    assert steps[4]["data"]["verdict"] == "pass"
    assert all(isinstance(s["t"], float) for s in steps)