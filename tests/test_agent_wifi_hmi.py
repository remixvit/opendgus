from PIL import ImageChops

from opendgus.ai.agent import run_tool, tool_defs
from opendgus.emulator import Device
from opendgus.tools import core as T
import json


def test_in_app_tools_build_clock_keypad_and_bridge(tmp_path, monkeypatch):
    monkeypatch.setattr(T.SESSION, "folder", None)
    T.create_project(str(tmp_path / "proof"), width=480, height=480)
    tools = {tool.name: tool for tool in tool_defs()}
    assert not {"flash_controller", "esp_upload_display", "esp_ota_update"} & tools.keys()

    def call(tool, **kwargs):
        result = run_tool(tools[tool], kwargs)
        assert result.ok, result.text
        return json.loads(result.text)

    call("add_page", id=1, name="Saver")
    for i, layout in enumerate(("lower", "upper", "symbols"), 2):
        call("add_page", id=i, name=layout)
    call("add_variable", name="key", type="uint16")
    call("add_variable", name="ssid", type="text", init="Сеть", length=32, text_encoding="utf-16-be")
    call("add_control", page=0, type="live_text", x=12, y=10, w=456, h=24, var="ssid",
         props={"font_x": 6, "font_y": 12})
    call("add_control", page=1, type="analog_clock", x=70, y=70, w=340, h=340)
    for i, layout in enumerate(("lower", "upper", "symbols"), 2):
        call("add_control", page=i, type="ascii_keypad", x=12, y=95, w=456, h=360,
             var="key", props={"layout": layout})
    assert call("set_screensaver", page=1, timeout_s=60, wake_page=0)["page"] == 1
    b = call("build")
    assert b["ok"], b["issues"]
    d = Device.from_folder(b["out"])
    d.write_vp(0x0084, [0x5A01, 1])
    d.write_vp(0x009C, [0x5AA5, 0x1A0C, 0x0512, 0x2300])
    frame = d.render().convert("RGB")
    red, green, blue = frame.split()
    # The dark-blue project background is never black; no black hand rectangles are allowed.
    assert ImageChops.lighter(ImageChops.lighter(red, green), blue).getextrema()[0] >= 10
    before = frame.tobytes()
    d.tick(15000)
    assert before != d.render().tobytes()
    addr = int(b["variables"]["key"], 16)
    for page, x, y, expected in ((2, 30, 110, "1"), (3, 30, 190, "Q"), (4, 30, 110, "!")):
        d.write_vp(0x0084, [0x5A01, page])
        d.tap(x, y)
        assert d.read_vp(addr) == [ord(expected)]

    board = "esp32s3_zero"
    out = call("generate_esp_bridge_project", board=board)
    assert out["api_guide"] == "wifi/BRIDGE_API.md"
    assert "BridgeWifi::scan" in call("read_controller_file", board=board, path=out["api_guide"])["content"]
    assert "SCREENSAVER_PAGE             1" in call("read_controller_file", board=board, path="wifi/src/vars.h")["content"]
    assert "BridgePanel" in call("read_controller_file", board=board, path="wifi/src/controller.cpp")["content"]
    call("set_screensaver", remove=True)
    assert T.SESSION.load().page(1).name == "Saver"  # authored page is not deleted
