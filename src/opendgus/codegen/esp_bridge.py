"""Generate and build ESP32 controller firmware that retains the OpenDGUS Wi-Fi bridge."""
from pathlib import Path
import shutil
import subprocess
import os

from .addresses import c_header

BOARD_ENV = {"esp32c3_super_mini": "c3_super_mini", "esp32s3_zero": "s3_zero"}
DATA = Path(__file__).resolve().parents[1] / "data" / "esp_bridge"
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
        "src/main.cpp": (DATA / "main.cpp").read_text(encoding="utf-8"),
        "src/vars.h": c_header(project, project.allocate_vps())
                      + "#define DGUS_FLASH_MB " + str(project.display.flash_mb) + "\n",
        "src/BridgeWifi.h": (DATA / "BridgeWifi.h").read_text(encoding="utf-8"),
        "src/BridgePanel.h": (DATA / "BridgePanel.h").read_text(encoding="utf-8"),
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
    env_name = BOARD_ENV[board]
    result = subprocess.run([pio, "run", "-e", env_name], cwd=root, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=600,
                            env={**os.environ, "PYTHONUTF8": "1", "PLATFORMIO_SETTING_ENABLE_TELEMETRY": "no"})
    binary = root / ".pio" / "build" / env_name / "firmware.bin"
    ok = result.returncode == 0 and binary.is_file()
    return {"ok": ok, "image": binary.relative_to(folder.resolve()).as_posix() if ok else None,
            "output": (result.stdout + "\n" + result.stderr)[-6000:]}
