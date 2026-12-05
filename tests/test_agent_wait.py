from fastapi.testclient import TestClient
import threading
import time

from opendgus import ai, server


def test_stalled_provider_releases_chat_and_keeps_partial_progress(monkeypatch):
    monkeypatch.setattr(server, "MODEL_WAIT_LIMIT", 0.06)
    seen = []
    release = threading.Event()

    def fake_run(session, user_text, emit, **_):
        seen.append((session, list(session.history)))
        if user_text == "first":
            session.history.append({"role": "user", "content": "task"})
            emit({"type": "image", "png_b64": "AA", "caption": "render saved"})
            emit({"type": "model_wait"})
            release.wait(2)
            assert session.cancel.is_set()
            emit({"type": "text", "delta": "must not surface"})
        else:
            emit({"type": "text", "delta": "resumed"})
            emit({"type": "done", "stop_reason": "stop"})

    monkeypatch.setattr(ai, "run", fake_run)
    with TestClient(server.create_app("test-token")) as client:
        with client.websocket_connect("/ws/ai?token=test-token") as ws:
            ws.send_json({"type": "chat", "text": "first", "session": "proof"})
            assert [ws.receive_json()["type"] for _ in range(4)] == [
                "image", "model_wait", "error", "done"
            ]
            ws.send_json({"type": "chat", "text": "resume", "session": "proof"})
            assert ws.receive_json()["delta"] == "resumed"
            assert ws.receive_json()["stop_reason"] == "stop"
            assert seen[0][0] is not seen[1][0]
            assert seen[1][1] == [{"role": "user", "content": "task"}]
            release.set()


def test_local_tool_is_not_subject_to_the_provider_timeout(monkeypatch):
    monkeypatch.setattr(server, "MODEL_WAIT_LIMIT", 0.04)

    def fake_run(session, user_text, emit, **_):
        emit({"type": "model_wait"})
        emit({"type": "model_ready"})
        emit({"type": "tool_call", "name": "build", "id": "b1"})
        time.sleep(0.08)
        emit({"type": "tool_result", "name": "build", "id": "b1", "ok": True})
        emit({"type": "done", "stop_reason": "stop"})

    monkeypatch.setattr(ai, "run", fake_run)
    with TestClient(server.create_app("test-token")) as client:
        with client.websocket_connect("/ws/ai?token=test-token") as ws:
            ws.send_json({"type": "chat", "text": "build"})
            assert [ws.receive_json()["type"] for _ in range(5)] == [
                "model_wait", "model_ready", "tool_call", "tool_result", "done"
            ]
