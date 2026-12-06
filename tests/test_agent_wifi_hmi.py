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


def test_clock_styling_and_timed_preview_are_available_in_agent_tools(tmp_path, monkeypatch):
    monkeypatch.setattr(T.SESSION, "folder", None)
    p = tmp_path / "clock"
    T.create_project(str(p), width=480, height=480)
    T.add_page(id=1, name="Clock")
    item = T.add_control(1, "analog_clock", 70, 60, 340, 340)
    T.add_variable("time_status", type="text", length=16)
    T.add_control(1, "live_text", 60, 418, 360, 30, "time_status")
    tools = {x.name: x for x in tool_defs()}
    style = run_tool(tools["get_widget_schema"], {"type": "analog_clock"})
    assert style.ok and "hand_weight" in style.text and "second_hand" in style.text
    edit = run_tool(tools["update_item"], {"id": item["id"], "changes": {"props": {
        "ticks": "hours", "rim": True, "hand_weight": "thin", "second_hand": False
    }}})
    assert edit.ok, edit.text
    snapshot = (p / "project.json").read_bytes()
    first = run_tool(tools["render_page"], {"page": 1, "clock_time": "10:08:30", "scale": 1})
    second = run_tool(tools["render_page"], {"page": 1, "clock_time": "18:42:05", "scale": 1})
    assert first.ok and second.ok, (first.text, second.text)
    assert first.png and second.png and first.png != second.png
    assert "literal 0: time_status" in first.text and "10:08:30" in first.text
    assert (p / "project.json").read_bytes() == snapshot and not (p / "build").exists()
    bad = run_tool(tools["render_page"], {"page": 1, "clock_time": "60:00:00"})
    assert not bad.ok


def test_controller_driven_clock_uses_vps_and_can_be_previewed(tmp_path, monkeypatch):
    monkeypatch.setattr(T.SESSION, "folder", None)
    T.create_project(str(tmp_path / "esp_clock"), width=480, height=480)
    for name in ("h", "m", "s"):
        T.add_variable(name, type="uint16")
    T.add_control(0, "analog_clock", 70, 70, 340, 340, props={
        "source": "controller", "hour_var": "h", "minute_var": "m", "second_var": "s"
    })
    t = {tool.name: tool for tool in tool_defs()}
    first = run_tool(t["render_page"], {"page": 0, "clock_time": "10:08:30", "scale": 1})
    second = run_tool(t["render_page"], {"page": 0, "clock_time": "18:42:05", "scale": 1})
    assert first.ok and second.ok, (first.text, second.text)
    assert first.png and second.png and first.png != second.png
    result = run_tool(t["build"], {})
    assert result.ok, result.text
    b = json.loads(result.text)
    assert b["ok"], b["issues"]
    d = Device.from_folder(b["out"])
    untouched = d.render().tobytes()
    d.tick(15000)
    assert d.render().tobytes() == untouched
    d.write_vp(int(b["variables"]["m"], 16), [180])
    assert d.render().tobytes() != untouched
