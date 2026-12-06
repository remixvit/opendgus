from __future__ import annotations

import hashlib
import hmac
import json
import socket
import threading

import pytest

from opendgus.device import esp_network as net
from opendgus.tools import core

HOST = "192.168.1.7"
KEY = "61" * 32


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    monkeypatch.setattr(net, "_pairing_path", lambda: tmp_path / "settings" / "esp-network.json")
    net.save_pairing(HOST, KEY)
    original = socket.create_connection
    servers = []

    def start(*, chip="esp32s3", capacity=999999, fail=None, wrong_ack=False,
              secret=KEY, flash_mb=16):
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(2)
        local_addr = listener.getsockname()
        observed = []
        errors = []

        def server():
            try:
                sock, _ = listener.accept()
                with sock, sock.makefile("rb") as stream:
                    sock.settimeout(3)
                    nonce = 1
                    sock.sendall((json.dumps({"protocol": 1, "chip": chip, "challenge": f"{nonce:032x}"})
                                  + "\n").encode())
                    while raw := stream.readline():
                        header = json.loads(raw)
                        op, index, length = (header[k] for k in ("op", "index", "length"))
                        data = stream.read(length)
                        digest = hashlib.sha256(data).hexdigest()
                        msg = f"{nonce:032x}\n{op}\n{index}\n{length}\n{digest}".encode()
                        signed = hmac.new(bytes.fromhex(secret), msg, hashlib.sha256).hexdigest()
                        assert digest == header["sha256"]
                        assert len(data) == length <= net.BLOCK_SIZE
                        nonce += 1
                        valid = hmac.compare_digest(signed, header["mac"])
                        observed.append((op, index, data))
                        response = {"ok": valid and op != fail, "challenge": f"{nonce:032x}"}
                        if not valid:
                            response["error"] = "unauthorized"
                        if op == "info":
                            response.update(chip=chip, dwin_configured=True, flash_mb=flash_mb, baud=115200,
                                            ota_max_bytes=capacity)
                        if op in {"dwin_block", "ota_block"}:
                            response["index"] = index + int(wrong_ack)
                        sock.sendall((json.dumps(response) + "\n").encode())
            except Exception as e:
                errors.append(e)

        def redirect(address, timeout):
            assert address == (HOST, net.PORT)
            return original(local_addr, timeout)

        worker = threading.Thread(target=server, daemon=True)
        worker.start()
        servers.append((listener, worker, errors))
        monkeypatch.setattr(net.socket, "create_connection", redirect)
        return observed

    yield start
    for listener, worker, errors in servers:
        worker.join(3)
        listener.close()
        assert not worker.is_alive()
        assert not errors


def _plan(tmp_path):
    (tmp_path / "13.bin").write_bytes(b"x")
    (tmp_path / "40.icl").write_bytes(b"ab" * (net.BLOCK_SIZE // 2) + b"q")
    return net.display_plan(tmp_path, {"13.bin": {"slot": 13}, "40.icl": {"slot": 40},
                                      "T5LCFG.CFG": {"slot": None}}, 16)


def test_display_stream_order_and_padding(bridge, tmp_path):
    observed = bridge()
    progress = []
    net.upload_display(HOST, _plan(tmp_path), 16, lambda phase, **kw: progress.append((phase, kw)))
    assert [row[0] for row in observed] == ["info", "dwin_begin", "dwin_block", "dwin_block",
                                            "dwin_block", "dwin_finish"]
    assert json.loads(observed[1][2]) == {"flash_mb": 16, "blocks": [320, 321, 104]}
    assert [row[1] for row in observed[2:5]] == [320, 321, 104]
    assert observed[3][2] == b"q" + b"\xff" * (net.BLOCK_SIZE - 1)
    assert progress[-1] == ("reset", {"file": None, "done": 3 * net.BLOCK_SIZE})


@pytest.mark.parametrize("fail,wrong_ack", [("dwin_block", False), (None, True)])
def test_ack_failure_aborts_without_retry(bridge, tmp_path, fail, wrong_ack):
    observed = bridge(fail=fail, wrong_ack=wrong_ack)
    with pytest.raises(net.EspNetworkError):
        net.upload_display(HOST, _plan(tmp_path), 16, lambda *_, **__: None)
    assert [row[0] for row in observed] == ["info", "dwin_begin", "dwin_block", "abort"]


def test_unauthorized_and_flash_preflight(tmp_path, bridge):
    def check(observed, error):
        with pytest.raises(net.EspNetworkError, match=error):
            net.upload_display(HOST, _plan(tmp_path), 16, lambda *_, **__: None)
        assert [row[0] for row in observed] == ["info"]

    check(bridge(secret="62" * 32), "unauthorized")
    check(bridge(flash_mb=8), "flash size")


def _image(tmp_path, chip="esp32s3"):
    image = tmp_path / "firmware.bin"
    data = bytearray(net.BLOCK_SIZE + 100)
    data[0:2] = b"\xe9\x01"
    data[12:14] = net.CHIPS[chip].to_bytes(2, "little")
    data[32:36] = bytes.fromhex("3254cdab")
    image.write_bytes(data)
    return image


def test_ota_bounded_chunks(bridge, tmp_path):
    observed = bridge()
    image = _image(tmp_path)
    net.upload_ota(HOST, "esp32s3", image, lambda *_, **__: None)
    assert [(op, index, len(data)) for op, index, data in observed] == [
        ("info", 0, 0), ("ota_begin", net.BLOCK_SIZE + 100, 0), ("ota_block", 0, net.BLOCK_SIZE),
        ("ota_block", net.BLOCK_SIZE, 100), ("ota_finish", 0, 0)]
    assert b"".join(data for _, _, data in observed) == image.read_bytes()


def test_ota_checks_chip_and_partition_before_write(bridge, tmp_path):
    image = _image(tmp_path)
    for observed, error in ((bridge(chip="esp32c3"), "paired ESP chip"),):
        with pytest.raises(net.EspNetworkError, match=error):
            net.upload_ota(HOST, "esp32s3", image, lambda *_, **__: None)
        assert [row[0] for row in observed] == ["info"]

    observed = bridge(capacity=net.BLOCK_SIZE)
    with pytest.raises(net.EspNetworkError, match="partition"):
        net.upload_ota(HOST, "esp32s3", image, lambda *_, **__: None)
    assert [row[0] for row in observed] == ["info"]
    with pytest.raises(net.EspNetworkError, match="image targets a different"):
        net.upload_ota(HOST, "esp32c3", image, lambda *_, **__: None)
    assert [row[0] for row in observed] == ["info"]


@pytest.mark.parametrize("host", ["127.0.0.1", "1.1.1.1", "localhost", "192.168.1.1:8267", "::1"])
def test_host_scope(host):
    with pytest.raises(net.EspNetworkError):
        net.private_host(host)


def test_tools_require_explicit_write_before_work():
    with pytest.raises(core.ToolError, match="confirm=True"):
        core.esp_upload_display(HOST)
    with pytest.raises(core.ToolError, match="confirm=True"):
        core.esp_ota_update(HOST, "esp32s3", "firmware.bin")




def test_compiled_plan_rejects_overlapping_slots_and_out_of_bounds(tmp_path):
    (tmp_path / "31.icl").write_bytes(b"x" * (net.SLOT_SIZE + 1))
    (tmp_path / "32.icl").write_bytes(b"x")
    with pytest.raises(net.EspNetworkError, match="overlaps"):
        net.display_plan(tmp_path, {"31.icl": {"slot": 31}, "32.icl": {"slot": 32}}, 16)
    with pytest.raises(net.EspNetworkError, match="fit display"):
        net.display_plan(tmp_path, {"31.icl": {"slot": 31}}, 8)


def test_ota_resolves_artifact_inside_project(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    outside = _image(tmp_path)
    monkeypatch.setattr(core.SESSION, "require", lambda: project)
    with pytest.raises(core.ToolError, match="inside the current project"):
        core.esp_ota_update(HOST, "esp32s3", "../" + outside.name, confirm=True)


def test_display_requires_boot_page(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(core.SESSION, "load", lambda: SimpleNamespace(pages=[SimpleNamespace(id=1)]))
    with pytest.raises(core.ToolError, match="page 0"):
        core.esp_upload_display(HOST, confirm=True)



def test_pairing_api_is_token_protected_and_does_not_return_key(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from opendgus.server import create_app

    settings = tmp_path / "not_the_project" / "esp-network.json"
    monkeypatch.setattr(net, "_pairing_path", lambda: settings)
    client = TestClient(create_app("editor-session"))
    post = {"host": HOST, "key": KEY}
    route = "/api/esp/pair"
    assert client.get(route).status_code == 401
    assert client.post(route, json=post, headers={"X-OpenDGUS-Token": "wrong"}).status_code == 401
    assert not settings.exists()
    auth = {"X-OpenDGUS-Token": "editor-session"}
    assert client.get(route, headers=auth).json() == {"hosts": []}
    assert client.post(route, headers=auth, json=post).json() == {"ok": True}
    assert client.get(route, headers=auth).json() == {"hosts": [HOST]}
    assert json.loads(settings.read_text()) == {HOST: KEY}
    bad = client.post(route, headers=auth, json={**post, "host": "1.1.1.1"})
    assert bad.status_code == 400 and KEY not in bad.text
    tools = client.get("/api/tools", headers=auth).json()
    assert "save_pairing" not in json.dumps(tools)
    assert KEY not in json.dumps(tools)
