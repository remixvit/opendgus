from pathlib import Path
import struct

import pytest

from opendgus.ai import run
from opendgus.ai.agent import ChatSession, tool_defs
from opendgus.ai import esp_commands as c


def test_commands_are_local_not_model_tools():
    names = {t.name for t in tool_defs()}
    assert not {"flash_controller", "esp_ota_update", "esp_upload_display", "run_command"} & names
    for s in ("Can you flash?", "не прошей плату", "прошей?", "не прошей", "если прошей", '"прошей"', "собери и прошей", "прошeй плату через USB", "Do not run /esp-usb esp32s3_zero COM5", '"/esp-ota esp32s3_zero 192.168.50.20"'):
        assert not c.run_command(s, ChatSession(), lambda _: None)


@pytest.mark.parametrize("transport,target", [("usb", "COM5"), ("ota", "192.168.50.20")])
@pytest.mark.parametrize("repeat_command", ["Прошей плату!", "прошей", "прошёЙ!", "Прошей ЕСП32", "Прошей ESP", "/esp-flash"])
def test_direct_command_selects_only_current_project_and_requested_target(tmp_path, monkeypatch, transport, target, repeat_command):
    monkeypatch.setattr(c.SESSION, "folder", tmp_path)
    monkeypatch.setattr(c, "_target_path", lambda p: p / "esp-target.json")
    monkeypatch.setattr(c, "_usb_identity", lambda p: "303a:1001:bench")
    board = "esp32s3_zero"
    binfile = c.esp_bridge.root_for(tmp_path,board)/".pio/build/s3_zero/firmware.bin"
    binfile.parent.mkdir(parents=True)
    data = bytearray(36)
    data[0:2] = b"\xE9\x01"
    data[12:14] = b"\x09\x00"
    data[32:36] = bytes.fromhex("3254cdab")
    binfile.write_bytes(data)
    monkeypatch.setattr(c.net, "list_paired_hosts", lambda: [target])
    monkeypatch.setattr(c.esp_bridge,"compile_bridge",
                        lambda path,b: {"ok": True,"image": str(binfile.relative_to(path))})
    calls = []
    def flash(chip, dest, image, _):
        assert image != binfile and image.read_bytes() == data
        calls.append((chip,dest))
        return "mocked success"
    monkeypatch.setattr(c,"flash_"+transport,flash)
    events = []
    run(ChatSession(), f"/esp-{transport} {board} {target}", events.append)
    assert calls == [("esp32s3",target)] and events[-1]["stop_reason"] == "stop"
    run(ChatSession(), repeat_command, events.append)
    assert calls == [("esp32s3",target)] * 2 and events[-1]["stop_reason"] == "stop"
    if transport == "usb":
        monkeypatch.setattr(c, "_usb_identity", lambda p: "303a:1001:another")
    else:
        monkeypatch.setattr(c.net, "list_paired_hosts", lambda: [])
    run(ChatSession(), "прошей плату", events.append)
    assert len(calls) == 2 and events[-1]["stop_reason"] == "error"
    monkeypatch.setattr(c.SESSION, "folder", tmp_path / "other")
    run(ChatSession(), "/esp-flash", events.append)
    assert len(calls) == 2 and events[-1]["stop_reason"] == "error"
    assert "не запомнена" in events[-2]["message"]


def test_bad_command_and_unpaired_host_do_not_compile(monkeypatch):
    monkeypatch.setattr(c.net,"list_paired_hosts",lambda:[])
    monkeypatch.setattr(c.esp_bridge,"compile_bridge",lambda *a: pytest.fail("must not compile"))
    for cmd in ("/esp-usb esp32s3_zero COM5 extra", "/esp-usb esp32s3_zero ether", "/esp-ota esp32s3_zero 192.168.50.20"):
        events = []
        run(ChatSession(),cmd,events.append)
        assert events[-1]["stop_reason"] == "error"


def test_usb_refuses_an_unexpected_flash_layout():
    def row(t,s,a,n):
        return struct.pack("<HBBII16sI",0x50AA,t,s,a,n,b"label",0)
    good = b"".join(row(*r) for r in [(1,2,0x9000,0x5000),(1,0,0xe000,0x2000),
                                      (0,0x10,0x10000,0x140000),(0,0x11,0x150000,0x140000)])
    c.validate_layout(good)
    with pytest.raises(ValueError):
        c.validate_layout(good[:-32])
