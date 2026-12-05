import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from opendgus.device import dwinload as dl
from opendgus.model import Project
from opendgus.server import create_app
from opendgus.tools import core as T


def test_flash_comparison_uses_slot_boundaries_and_real_padding():
    data = b"A" * dl.SLOT_SIZE + b"BCDEF"
    padded = data + b"\xff" * (dl.BLOCK_SIZE - 5)
    calls, seeds = [], []
    d = dl.Dgus(None)

    def read(slot, offset, size):
        calls.append((slot, offset, size))
        start = (slot - 24) * dl.SLOT_SIZE + offset
        return padded[start:start + size]

    d.flash_read = read
    d.write_words = lambda vp, words: seeds.append((vp, words))
    assert d.flash_matches(24, data)
    assert calls[15:18] == [(24, 245760, 16384), (25, 0, 16384), (25, 16384, 16384)]
    assert seeds[0] == (dl.RAM_VP, [int.from_bytes(b"AA", "big") ^ 0xFFFF])
    assert not d.flash_matches(14, data)
    calls.clear()
    assert not d.flash_matches(24, b"X" + data[1:])
    assert len(calls) == 1


def test_read_that_leaves_scratch_unchanged_does_not_match():
    d = dl.Dgus(None)
    scratch = {}
    def seed(vp, words):
        scratch[vp] = words[0].to_bytes(2, "big")
    d.write_words = seed
    d.flash_read = lambda slot, off, n: scratch[dl.RAM_VP] + b"\xff" * (n - 2)
    assert not d.flash_matches(24, b"\xff" * 17)


@pytest.mark.parametrize("compare, readback_failure", [(True, False), (True, True), (False, False), (None, False)])
def test_uart_skips_only_verified_assets_and_reports_them(tmp_path, monkeypatch, compare, readback_failure):
    ops = []
    directory = tmp_path / "DWIN_SET"
    directory.mkdir()
    files = {"27_font.HZK": 27, "24_icons.icl": 24, "23_pages.icl": 23, "14.bin": 14, "13.bin": 13}
    for name in files:
        (directory / name).write_bytes(name.encode())

    def matches(slot, data):
        assert T.UPLOAD_PROGRESS["phase"] == "check"
        ops.append(("check", slot))
        if readback_failure:
            raise dl.DgusError("read unsupported")
        return slot in {27, 24}

    d = SimpleNamespace(
        flash_matches=matches,
        write_words=lambda *_: ops.append("pause"),
        upload_slot=lambda data, slot, delay, log, progress: ops.append(("write", slot)),
        reset=lambda: ops.append("reset"),
        port=SimpleNamespace(close=lambda: ops.append("close"),
                             reset_input_buffer=lambda: ops.append("drain")),
    )
    project = Project.model_validate({"pages": [{"id": 0, "name": "Home"}]})
    project.display.standby.enabled = False
    monkeypatch.setattr(T.SESSION, "load", lambda: project)
    monkeypatch.setattr(T.SESSION, "require", lambda: tmp_path)
    monkeypatch.setattr(T, "compile_project", lambda *_: SimpleNamespace(
        ok=True, out_dir=directory, files={n: {"slot": s} for n, s in files.items()}))
    monkeypatch.setattr(T, "_dev", lambda *_: (dl, d))
    monkeypatch.setattr(T, "UPLOAD_PROGRESS", {"phase": "idle"})
    monkeypatch.setattr(time, "sleep", lambda _: None)

    client = TestClient(create_app("test-token"), headers={"X-OpenDGUS-Token": "test-token"})
    args = {"port": "TEST", "confirm": True}
    if compare is not None:
        args["compare_files"] = compare
    response = client.post("/api/tools/device_upload", json=args)
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    if not compare:
        assert result["skipped"] == []
        assert ops == ["pause", *[("write", s) for s in files.values()], "reset", "close"]
    elif readback_failure:
        assert result["skipped"] == []
        assert ops == [("check", 27), "drain", "pause", *[("write", s) for s in files.values()], "reset", "close"]
    else:
        assert result["skipped"] == ["27_font.HZK", "24_icons.icl"]
        assert ops == [("check", 27), ("check", 24), ("check", 23), "pause",
                       ("write", 23), ("write", 14), ("write", 13), "reset", "close"]
    assert T.UPLOAD_PROGRESS["phase"] == "done"
