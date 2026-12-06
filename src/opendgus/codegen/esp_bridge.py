"""Generate and build ESP32 controller firmware that retains the OpenDGUS Wi-Fi bridge."""
from pathlib import Path
import shutil
import subprocess
import os
import json
import hashlib
import re
import unicodedata

from .addresses import c_header
from ..formats.text_vp import compact_text_config

BOARD_ENV = {"esp32c3_super_mini": "c3_super_mini", "esp32s3_zero": "s3_zero"}
DATA = Path(__file__).resolve().parents[1] / "data" / "esp_bridge"
# SHA-256 of the previous generated BridgePanel.h (before the compact adapter).
_PREVIOUS_PANEL = "f760032e59c953d636f44aea266f7cdb09fcd9e79fefcae5e447d641a76fbb04"
CONTROLLER = """#include <Arduino.h>
#include "BridgeWifi.h"
#include "BridgePanel.h"
#include "vars.h"

// This file is yours: regenerating the project keeps it.
void dwinUserSetup() {
  // Initialize sensors, outputs, etc. here. Do not reconfigure UART1.
}

void dwinUserLoop(HardwareSerial *display) {
  // Called only while the ESP bridge has no active upload session.
  // display == nullptr until DWIN UART is configured.
  // Service sensors and write current values to the VP addresses in vars.h.
  (void)display;
}
"""


# The 19-character limit leaves room for "-setup-" and six MAC digits
# within the 32-byte Wi-Fi SSID limit.
_RU = str.maketrans(dict(zip(
    "абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
    "a b v g d e yo zh z i y k l m n o p r s t u f kh ts ch sh shch _ y _ e yu ya".split()
)))
_RU[ord("ъ")] = ""
_RU[ord("ь")] = ""


def _project_hostname(name: str) -> str:
    name = name.strip()
    simple = unicodedata.normalize("NFKD", name.lower().translate(_RU))
    simple = "".join(c for c in simple if not unicodedata.combining(c))
    label = re.sub(r"[^a-z0-9]+", "-", simple).strip("-")[:19].rstrip("-")
    if label:
        return label
    return "project-" + hashlib.sha256(name.encode("utf-8")).hexdigest()[:8]


def _name_header(name: str) -> str:
    return '#pragma once\n#define DGUS_PROJECT_HOST "' + _project_hostname(name) + '"\n'


def root_for(folder: Path, board: str) -> Path:
    if board not in BOARD_ENV:
        raise ValueError("Choose ESP32-C3 Super Mini or Waveshare ESP32-S3 Zero.")
    root = (folder / "controller" / board / "wifi").resolve()
    if folder.resolve() not in root.parents:
        raise ValueError("Controller project must stay inside the OpenDGUS project.")
    return root


def generate(folder: Path, project, board: str) -> dict:
    root = root_for(folder, board)
    src = root / "src"
    if src.exists() and src.resolve().parent != root:
        raise ValueError("Controller source directory must stay inside its project.")
    src.mkdir(parents=True, exist_ok=True)
    files = {
        "platformio.ini": "[platformio]\ndefault_envs = " + BOARD_ENV[board] + "\n\n"
                          + (DATA / "platformio.ini").read_text(encoding="utf-8"),
        ".gitignore": ".pio/\n",
        "src/project_name.h": _name_header(project.name or folder.name),
        "src/main.cpp": (DATA / "main.cpp").read_text(encoding="utf-8"),
        "src/vars.h": c_header(project, project.allocate_vps())
                      + "#define DGUS_FLASH_MB " + str(project.display.flash_mb) + "\n",
        "src/BridgeWifi.h": (DATA / "BridgeWifi.h").read_text(encoding="utf-8"),
        "src/BridgePanel.h": (DATA / "BridgePanel.h").read_text(encoding="utf-8"),
        "src/DgusTextConfig.h": compact_text_config(project.display.compact_cyrillic),
        "BRIDGE_API.md": (DATA / "BRIDGE_API.md").read_text(encoding="utf-8"),
        "src/controller.cpp": CONTROLLER,
    }
    files.update({"src/wifi/" + f.name: f.read_text(encoding="utf-8")
                  for f in (DATA / "wifi").iterdir() if f.is_file()})
    driver = DATA.parent / "controllers" / "arduino" / "OpenDGUS" / "src"
    files.update({"src/" + name: (driver / name).read_text(encoding="utf-8")
                  for name in ("OpenDGUS.h", "OpenDGUS.cpp")})
    for name, body in files.items():
        path = root / name
        if root not in path.resolve().parents:
            raise ValueError("Controller source must stay inside its project.")
        if name == "src/controller.cpp" and path.exists():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8", newline="\n")
    return {"folder": str(root), "main": "wifi/src/controller.cpp", "files": sorted(files), "api_guide": "wifi/BRIDGE_API.md"}


def _sync_text_adapter(root: Path, compact: bool) -> None:
    panel = root / "src" / "BridgePanel.h"
    config = root / "src" / "DgusTextConfig.h"
    for path in (panel, config):
        if root not in path.resolve().parents:
            raise ValueError("Controller text adapter must stay inside its project.")
    if not panel.is_file():
        if compact:
            raise ValueError("Compact Cyrillic needs a BridgePanel.h with DgusTextConfig.h support.")
        return
    old = panel.read_text(encoding="utf-8")
    if compact and hashlib.sha256(old.encode()).hexdigest() == _PREVIOUS_PANEL:
        old = (DATA / "BridgePanel.h").read_text(encoding="utf-8")
        panel.write_text(old, encoding="utf-8", newline="\n")
    if '#include "DgusTextConfig.h"' not in old:
        if compact:
            raise ValueError("Custom BridgePanel.h: add compact text support or turn off Compact Cyrillic.")
        return
    newest = compact_text_config(compact)
    if not config.is_file() or config.read_text(encoding="utf-8") != newest:
        config.write_text(newest, encoding="utf-8", newline="\n")


def compile_bridge(folder: Path, board: str) -> dict:
    root = root_for(folder, board)
    if not (root / "platformio.ini").is_file():
        raise ValueError("Generate the ESP Wi-Fi controller project first.")
    pio = shutil.which("pio") or shutil.which("platformio")
    if not pio:
        user_pio = Path.home() / ".platformio" / "penv" / ("Scripts/pio.exe" if os.name == "nt" else "bin/pio")
        if user_pio.is_file():
            pio = str(user_pio)
    if not pio:
        raise ValueError("PlatformIO is required to build the ESP Wi-Fi bridge.")
    # Refresh the label after a project rename without regenerating its sources.
    metadata = folder / "project.json"
    name_header = root / "src" / "project_name.h"
    obj = json.loads(metadata.read_text(encoding="utf-8-sig")) if metadata.is_file() else {}
    _sync_text_adapter(root, obj.get("display", {}).get("compact_cyrillic") is True)
    if metadata.is_file() and name_header.is_file():
        if root not in name_header.resolve().parents:
            raise ValueError("Controller name header must stay inside its project.")
        name = obj.get("name")
        label = _name_header(name if isinstance(name, str) and name.strip() else folder.name)
        if name_header.read_text(encoding="utf-8") != label:
            name_header.write_text(label, encoding="utf-8", newline="\n")
    env_name = BOARD_ENV[board]
    result = subprocess.run([pio, "run", "-e", env_name], cwd=root, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=600,
                            env={**os.environ, "PYTHONUTF8": "1", "PLATFORMIO_SETTING_ENABLE_TELEMETRY": "no"})
    binary = root / ".pio" / "build" / env_name / "firmware.bin"
    ok = result.returncode == 0 and binary.is_file()
    return {"ok": ok, "image": binary.relative_to(folder.resolve()).as_posix() if ok else None,
            "output": (result.stdout + "\n" + result.stderr)[-6000:]}
