
from hashlib import sha256
from types import SimpleNamespace

import pytest

from opendgus.device import esp_network as net
from opendgus.device import font_upload
from opendgus.tools import core


HOST = "192.168.50.20"
KEY = "ab" * 32
FONT = "26_cyrillic.HZK"


def test_font_diff_checks_slot_content_and_removal():
    prev = {"same.HZK": {"slot": 26, "size": 1, "sha256": "a"},
            "move.hzk": {"slot": 28, "size": 1, "sha256": "b"},
            "edit.DZK": {"slot": 29, "size": 1, "sha256": "c"},
            "gone.GTF": {"slot": 30, "size": 1, "sha256": "d"}}
    current = {**prev, "move.hzk": {**prev["move.hzk"], "slot": 27},
               "edit.DZK": {**prev["edit.DZK"], "sha256": "e"},
               "new.hzk": prev["gone.GTF"], "23_pages.icl": {}}
    del current["gone.GTF"]
    assert font_upload.font_changes(prev, font_upload.font_manifest(current)) == {
        "status": "changed", "added": ["new.hzk"], "changed": ["edit.DZK", "move.hzk"], "removed": ["gone.GTF"]}
    assert font_upload.font_changes(prev, prev)["status"] == "unchanged"
    assert font_upload.font_changes(None, prev)["status"] == "first_build"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    project = SimpleNamespace(pages=[SimpleNamespace(id=0)], display=SimpleNamespace(flash_mb=8, uart_crc=False))
    monkeypatch.setattr(core.SESSION, "load", lambda: project)
    monkeypatch.setattr(core.SESSION, "require", lambda: tmp_path)
    monkeypatch.setattr(net, "_pairing_path", lambda: tmp_path / "pair.json")
    monkeypatch.setattr(font_upload, "receipt_path", lambda: tmp_path / "uploads.json")
    net.save_pairing(HOST, KEY)
    (tmp_path / "13.bin").write_bytes(b"x")
    (tmp_path / FONT).write_bytes(b"one")

    def compile_(*_):
        records = {}
        for name, slot in [("13.bin", 13), (FONT, 26)]:
            b = (tmp_path / name).read_bytes()
            records[name] = {"slot": slot, "size": len(b), "sha256": sha256(b).hexdigest()}
        return SimpleNamespace(ok=True, out_dir=tmp_path, files=records, fonts={})

    called = []
    monkeypatch.setattr(core, "compile_project", compile_)
    monkeypatch.setattr(net, "upload_display", lambda host, plan, *_: called.append([f.name for f in plan]))
    return tmp_path, called


def test_wifi_first_upload_omits_only_known_fonts_and_can_force(setup):
    folder, called = setup
    first = core.esp_upload_display(HOST, confirm=True)
    assert first["fonts_current"] and first["skipped"] == []
    second = core.esp_upload_display(HOST, confirm=True)
    assert second["skipped"] == [FONT]
    core.esp_upload_display(HOST, confirm=True, include_fonts=True)
    (folder / FONT).write_bytes(b"two")
    core.esp_upload_display(HOST, confirm=True)
    assert called == [[FONT, "13.bin"], ["13.bin"], [FONT, "13.bin"], [FONT, "13.bin"]]


def test_wifi_refresh_after_manual_skip_of_changed_fonts(setup):
    folder, called = setup
    core.esp_upload_display(HOST, confirm=True)
    (folder / FONT).write_bytes(b"two")
    skipped = core.esp_upload_display(HOST, confirm=True, include_fonts=False)
    assert skipped["skipped"] == [FONT] and not skipped["fonts_current"]
    assert core.esp_upload_display(HOST, confirm=True)["skipped"] == []


def test_wifi_receipt_does_not_follow_repairing_or_failed_upload(setup, monkeypatch):
    _, called = setup
    core.esp_upload_display(HOST, confirm=True)
    net.save_pairing(HOST, "ef" * 32)
    assert core.esp_upload_display(HOST, confirm=True)["skipped"] == []
    original = net.upload_display

    def fail(*_):
        raise net.EspNetworkError("test interrupted")

    monkeypatch.setattr(net, "upload_display", fail)
    with pytest.raises(core.ToolError, match="test interrupted"):
        core.esp_upload_display(HOST, confirm=True, include_fonts=True)
    monkeypatch.setattr(net, "upload_display", original)
    assert core.esp_upload_display(HOST, confirm=True)["skipped"] == []

def test_serial_skip_does_not_read_or_write_fonts(setup, monkeypatch):
    folder, _ = setup
    core.esp_upload_display(HOST, confirm=True)
    # Give the serial path a native project shape but no working hardware.
    core.SESSION.load().display.standby = SimpleNamespace(enabled=False)
    # load returns the same object from the fixture.
    log = []
    d = SimpleNamespace(port=SimpleNamespace(close=lambda: None),
                        flash_matches=lambda *_: pytest.fail("a skipped font must not be read"),
                        write_words=lambda *_: None,
                        upload_slot=lambda data, slot, *_a, **_kw: log.append((slot, data)),
                        reset=lambda: None)
    monkeypatch.setattr(core, "_dev", lambda *_: (net, d))
    monkeypatch.setattr("time.sleep", lambda _: None)
    result = core.device_upload("COM5", confirm=True, compare_files=True, include_fonts=False)
    assert result["skipped"] == [FONT]
    assert log == [(13, b"x")]
    assert not font_upload.matches(net.display_receipt_id(HOST), 8,
                                   {FONT: {"slot": 26, "size": 3, "sha256": sha256(b"one").hexdigest()}})


def test_compiler_reports_diff_from_local_manifest(tmp_path):
    import json
    from opendgus.compiler import compile_project
    from opendgus.templates import home_control

    project = home_control.build(480, 272)
    first = compile_project(project, tmp_path)
    assert first.ok and first.fonts["status"] == "first_build"
    manifest = first.out_dir.parent / "manifest.json"
    old = json.loads(manifest.read_text(encoding="utf-8"))
    old["files"][FONT] = {"slot": 26, "size": 3, "sha256": sha256(b"one").hexdigest()}
    manifest.write_text(json.dumps(old), encoding="utf-8")
    assert compile_project(project, tmp_path).fonts["removed"] == [FONT]
    assert compile_project(project, tmp_path).fonts["status"] == "unchanged"
