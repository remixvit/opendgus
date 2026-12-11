"""Yandex endpoints and tool calls, fully mocked (no account or network)."""
import json

from fastapi.testclient import TestClient
import httpx
import openai

from opendgus import ai
from opendgus.ai.agent import ChatSession
from opendgus.ai.yandex_provider import BASE_URL
from opendgus.server import create_app
from opendgus.tools import SESSION, core as T

FOLDER = "b1gtestfolder"
KEY = "test-key-not-a-secret"


def _completion(model, content=None, tool=None):
    message = {"role": "assistant", "content": content}
    if tool:
        message["tool_calls"] = [tool]
    return {"id": "demo", "object": "chat.completion", "created": 1, "model": model,
            "choices": [{"index": 0, "finish_reason": "tool_calls" if tool else "stop", "message": message}]}


def _mock_chat(monkeypatch, handler):
    monkeypatch.setattr(openai, "DefaultHttpxClient", lambda **opts: httpx.Client(
        transport=httpx.MockTransport(handler), trust_env=False, **opts))


def _tool(call_id, name, kwargs):
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(kwargs)}}


def _request(ws, text, **kwargs):
    ws.send_json({"type": "chat", "session": "s1", "text": text, "provider": "yandex",
                  "api_key": KEY, "folder_id": FOLDER, "base_url": "https://not-yandex.example", **kwargs})
    events = []
    while not events or events[-1]["type"] != "done":
        events.append(ws.receive_json())
    return events


def test_websocket_yandex_tool_round_trip_without_uploading_a_render(tmp_path, monkeypatch):
    monkeypatch.setattr(SESSION, "folder", None)
    T.create_project(str(tmp_path / "synthetic"), width=800, height=480)
    received = []

    def handler(request):
        assert str(request.url) == BASE_URL + "/chat/completions"
        assert request.headers["authorization"] == f"Bearer {KEY}"
        assert request.headers["openai-project"] == FOLDER
        body = json.loads(request.content)
        assert body["stream"] is False and body["tool_choice"] == "auto"
        assert body["model"] == f"gpt://{FOLDER}/aliceai-llm-flash"
        received.append(body)
        assert all(isinstance(m["content"], (str, type(None))) for m in body["messages"])
        if len(received) == 1:
            assert "visible to the user, not to you" in body["messages"][0]["content"]
            assert any(t["function"]["name"] == "add_page" for t in body["tools"])
            result = _completion(body["model"], tool=_tool("page1", "add_page", {"name": "Проверка"}))
        elif len(received) == 2:
            assert body["messages"][-1]["tool_call_id"] == "page1"
            result = _completion(body["model"], tool=_tool("render1", "render_page", {"page": 0, "scale": 0.25}))
        else:
            assert body["messages"][-1]["tool_call_id"] == "render1"
            result = _completion(body["model"], "Страница добавлена.")
        return httpx.Response(200, json=result)

    _mock_chat(monkeypatch, handler)
    client = TestClient(create_app("t"), headers={"X-OpenDGUS-Token": "t"})
    menu = client.get("/api/ai/providers").json()
    assert any(p["id"] == "yandex" and p["needs_key"] for p in menu)
    with client.websocket_connect("/ws/ai?token=t") as ws:
        events = _request(ws, "Добавь страницу")
    assert len(received) == 3
    assert events[-1]["stop_reason"] == "stop"
    assert not any(e["type"] == "error" for e in events)
    assert any(e["type"] == "image" for e in events)
    assert any(e.get("delta") == "Страница добавлена." for e in events)
    assert "Проверка" in [p["name"] for p in T.get_project()["pages"]]


def test_catalog_filters_by_folder_and_type_without_using_custom_base_url(monkeypatch):
    args = []

    def fake_get(url, **opts):
        args.append((url, opts))
        return httpx.Response(200, request=httpx.Request("GET", url), json={"data": [
            {"id": f"gpt://{FOLDER}/aliceai-llm-flash"},
            {"id": f"emb://{FOLDER}/embedding"},
            {"id": "gpt://different/other"},
        ]})

    monkeypatch.setattr(httpx, "get", fake_get)
    client = TestClient(create_app("t"), headers={"X-OpenDGUS-Token": "t"})
    response = client.post("/api/ai/models", json={"provider": "yandex", "api_key": KEY,
                           "folder_id": FOLDER, "base_url": "https://not-yandex.example"})
    assert response.status_code == 200
    assert response.json()["models"] == [{"id": f"gpt://{FOLDER}/aliceai-llm-flash", "name": "aliceai-llm-flash",
                                          "input": None, "output": None, "context": None}]
    url, opts = args[0]
    assert url == BASE_URL + "/models" and opts["follow_redirects"] is False
    assert opts["headers"] == {"Authorization": f"Api-Key {KEY}", "x-project": FOLDER}


def test_yandex_invalid_model_or_folder_fails_without_network(monkeypatch):
    def unexpected_network(*args, **kwargs):
        raise AssertionError("network called before validation")

    monkeypatch.setattr(openai, "OpenAI", unexpected_network)
    for folder, model in [(None, None), ("x/y", None), (FOLDER, "gpt://another/llm"),
                          (FOLDER, "https://example.com/model")]:
        events = []
        ai.run(ChatSession(), "test", events.append, provider="yandex", api_key=KEY,
               folder_id=folder, model=model)
        assert [e["type"] for e in events] == ["error", "done"]
        assert "folder" in events[0]["message"] or "model" in events[0]["message"]


def test_status_error_is_clean_and_composer_can_retry(monkeypatch):
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        if len(calls) == 1:
            return httpx.Response(400, json={"error": {"message": "DO-NOT-EXPOSE synthetic project details"}})
        return httpx.Response(200, json=_completion(body["model"], "ok"))

    _mock_chat(monkeypatch, handler)
    client = TestClient(create_app("t"))
    with client.websocket_connect("/ws/ai?token=t") as ws:
        first = _request(ws, "first")
        assert first[-1]["stop_reason"] == "error"
        assert "function calling" in next(event["message"] for event in first if event["type"] == "error")
        assert "DO-NOT-EXPOSE" not in str(first)
        second = _request(ws, "retry")
        assert second[-1]["stop_reason"] == "stop"
    assert [m["role"] for m in calls[1]["messages"]] == ["system", "user"]


def test_history_is_not_shared_between_yandex_model_folders(monkeypatch):
    sent = []

    def handler(request):
        body = json.loads(request.content)
        sent.append(body)
        return httpx.Response(200, json=_completion(body["model"], "ok"))

    _mock_chat(monkeypatch, handler)
    s = ChatSession()
    for folder, text in [(FOLDER, "one"), ("another", "two")]:
        ai.run(s, text, lambda event: None, provider="yandex", api_key=KEY, folder_id=folder,
               model=f"gpt://{folder}/custom/final@test")
    assert len(sent) == 2
    assert sent[1]["model"] == "gpt://another/custom/final@test"
    assert [m["role"] for m in sent[1]["messages"]] == ["system", "user"]
    assert sent[1]["messages"][-1]["content"].endswith("two")
