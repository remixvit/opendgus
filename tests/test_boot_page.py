from fastapi.testclient import TestClient

from opendgus.ai.agent import system_prompt
from opendgus.mcp_server import INSTRUCTIONS
from opendgus.server import create_app
from opendgus.tools import core as T


def test_agents_are_told_to_start_on_page_zero():
    assert "DWIN starts on page 0" in INSTRUCTIONS
    assert "DWIN starts on page 0" in system_prompt()


def test_missing_boot_page_warns_but_only_blocks_hardware_upload(tmp_path, monkeypatch):
    folder = tmp_path / "boot"
    monkeypatch.setattr(T.SESSION, "folder", None)
    monkeypatch.setattr(T, "UPLOAD_PROGRESS", {"phase": "idle"})
    client = TestClient(create_app("test-token"), headers={"X-OpenDGUS-Token": "test-token"})

    def call(tool, **args):
        return client.post(f"/api/tools/{tool}", json=args)

    assert call("create_project", folder=str(folder), width=480, height=480).status_code == 200
    assert call("add_page", id=1, name="Home").status_code == 200
    assert call("delete_page", page=0).status_code == 200
    validate = call("validate").json()["result"]
    assert validate["ok"]
    assert any("DWIN starts on page 0" in issue and issue.startswith("warning:") for issue in validate["issues"])
    assert call("render_page", page=1, scale=0.25).status_code == 200
    assert call("build").json()["result"]["ok"]

    attempts = []

    def fake_device(*args):
        attempts.append(args)
        raise T.ToolError("fake serial port")

    monkeypatch.setattr(T, "_dev", fake_device)
    blocked = call("device_upload", port="TEST", confirm=True)
    assert blocked.status_code == 400 and "DWIN starts on page 0" in blocked.json()["error"]
    assert not attempts
    assert client.get("/api/device/progress").json()["phase"] == "error"

    assert call("duplicate_page", page=1, new_id=0, name="Home at boot").status_code == 200
    assert not any("DWIN starts on page 0" in issue for issue in call("validate").json()["result"]["issues"])
    checked = call("device_upload", port="TEST", confirm=True)
    assert checked.status_code == 400 and checked.json()["error"] == "fake serial port"
    assert attempts == [("TEST", 115200)]
