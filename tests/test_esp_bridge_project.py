from pathlib import Path

from opendgus.codegen import esp_bridge
from opendgus.codegen.boards import find
from opendgus.templates import home_control


def test_wifi_controller_template_retains_user_logic(tmp_path):
    p = home_control.build(480, 480)
    first = esp_bridge.generate(tmp_path, p, "esp32s3_zero")
    folder = Path(first["folder"])
    assert "default_envs = s3_zero" in (folder / "platformio.ini").read_text()
    assert "readVp(0x000f" in (folder / "src/main.cpp").read_text()
    hook = folder / "src/controller.cpp"
    hook.write_text("// retained local logic\n", encoding="utf-8")
    esp_bridge.generate(tmp_path, p, "esp32s3_zero")
    assert hook.read_text(encoding="utf-8") == "// retained local logic\n"
    assert (folder / "src/vars.h").is_file()
    assert (folder / "src/wifi/WiFiConnect.cpp").is_file()
    assert (folder / "src/wifi/APPortal.cpp").is_file()
    assert find("ESP32-S3 Zero").id == "esp32s3_zero"
    assert find("ESP32-C3 Super Mini").id == "esp32c3_super_mini"


def test_wifi_controller_build_returns_only_project_relative_application_image(tmp_path, monkeypatch):
    p = home_control.build(480, 480)
    ghost = esp_bridge.generate(tmp_path, p, "esp32c3_super_mini")
    folder = Path(ghost["folder"])
    monkeypatch.setattr(esp_bridge.shutil, "which", lambda _: "pio")
    (tmp_path / "project.json").write_text('{"name":"Renamed station"}', encoding="utf-8")
    def fake_run(args, cwd, **kwargs):
        assert 'DGUS_PROJECT_HOST "renamed-station"' in (folder / "src/project_name.h").read_text()
        assert args == ["pio", "run", "-e", "c3_super_mini"]
        assert cwd == folder
        binary = folder / ".pio/build/c3_super_mini/firmware.bin"
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"synthetic")
        return type("Process", (), {"returncode": 0, "stdout": "OK", "stderr": ""})()
    monkeypatch.setattr(esp_bridge.subprocess, "run", fake_run)
    result = esp_bridge.compile_bridge(tmp_path, "esp32c3_super_mini")
    assert result["image"] == "controller/esp32c3_super_mini/wifi/.pio/build/c3_super_mini/firmware.bin"


def test_project_hostname_handles_russian_and_unsafe_names():
    assert esp_bridge._project_hostname("DemoPanel") == "demopanel"
    assert esp_bridge._project_hostname("Тест стенда") == "test-stenda"
    assert len(esp_bridge._project_hostname("a" * 50) + "-setup-dca0d8") == 32
    assert esp_bridge._project_hostname('A"\n#define B') == "a-define-b"
    assert esp_bridge._project_hostname("😀") != esp_bridge._project_hostname("😂")


def test_generated_hostname_follows_project_name(tmp_path):
    p = home_control.build(480, 480)
    p.name = "DemoPanel"
    result = esp_bridge.generate(tmp_path, p, "esp32s3_zero")
    assert (Path(result["folder"]) / "src/project_name.h").read_text().splitlines()[-1] == (
        '#define DGUS_PROJECT_HOST "demopanel"'
    )
