"""One-time USB network setup, kept outside MCP and the project."""
import json
import re
import secrets
import time

import serial

from .esp_network import EspBridge, save_pairing, private_host

PORT = re.compile(r"COM[1-9][0-9]{0,3}|/dev/(?:ttyUSB|ttyACM)[0-9]+|/dev/cu\.[a-zA-Z0-9._-]{1,80}")
STATE = re.compile(rb"^(esp32(?:s3|c3)) Wi-Fi: (online|offline), IP: ([0-9.]+), DWIN: (configured|disabled)$")


def configure(port: str, ssid: str, password: str, flash_mb: int, baud: int) -> dict:
    if not PORT.fullmatch(port):
        raise ValueError("Choose the ESP32's USB serial port.")
    ssid_bytes, password_bytes = ssid.encode("utf-8"), password.encode("utf-8")
    if not ssid_bytes or len(ssid_bytes) > 32 or len(password_bytes) > 64 or "\0" in ssid + password:
        raise ValueError("Check the Wi-Fi name and password.")
    if flash_mb not in (8, 16, 32) or baud not in (9600, 57600, 115200, 921600):
        raise ValueError("Set the correct DWIN memory size and a supported UART speed in the project.")
    secret = secrets.token_hex(32)
    try:
        with serial.Serial(port, 115200, timeout=0.25, write_timeout=2) as link:
            link.reset_input_buffer()
            link.write(b"status\n")
            until = time.monotonic() + 4
            state = None
            while time.monotonic() < until and state is None:
                state = STATE.fullmatch(link.readline().strip())
            if state is None:
                raise ValueError("This port is not running the OpenDGUS ESP bridge. Install it over USB first.")
            chip = state.group(1).decode()
            rx, tx = (2, 1) if chip == "esp32s3" else (4, 5)
            body = json.dumps(dict(ssid=ssid, password=password, key=secret, rx=rx, tx=tx,
                                   baud=baud, flash_mb=flash_mb), ensure_ascii=False, separators=(",", ":"))
            link.write(body.encode("utf-8") + b"\n")
            until = time.monotonic() + 4
            while time.monotonic() < until:
                line = link.readline().strip()
                if line == b"Configuration saved; restarting":
                    break
                if line.startswith((b"Invalid USB", b"Cannot save", b"Busy")):
                    raise ValueError("The ESP rejected the setup; check the board, port, and Wi-Fi settings.")
            else:
                raise ValueError("The ESP did not confirm that settings were saved.")
    except (serial.SerialException, OSError) as exc:
        raise ValueError("Could not use the selected ESP USB port.") from exc

    until = time.monotonic() + 30
    while time.monotonic() < until:
        try:
            with serial.Serial(port, 115200, timeout=0.25, write_timeout=2) as link:
                link.write(b"status\n")
                state = STATE.fullmatch(link.readline().strip())
                if state and state.group(2) == b"online":
                    host = private_host(state.group(3).decode())
                    save_pairing(host, secret)
                    with EspBridge(host) as bridge:
                        return {"host": host, "info": bridge.info()}
        except serial.SerialException:
            pass
        time.sleep(0.5)
    raise ValueError("Settings were saved, but the ESP did not join Wi-Fi. Check the network name and password.")


USB_PAIR = re.compile(rb"^PAIR ([0-9.]{7,15}) ([0-9a-f]{64})$")


def pair_usb(port: str) -> dict:
    if not PORT.fullmatch(port):
        raise ValueError("Choose the ESP32's USB serial port.")
    match = None
    try:
        with serial.Serial(port, 115200, timeout=0.25, write_timeout=2) as link:
            link.reset_input_buffer()
            link.write(b"pair\n")
            until = time.monotonic() + 4
            while time.monotonic() < until:
                line = link.readline().strip()
                if line == b"Pairing requires Wi-Fi":
                    raise ValueError("Connect the ESP in its web setup and close the setup access point first.")
                match = USB_PAIR.fullmatch(line)
                if match:
                    break
    except (serial.SerialException, OSError) as exc:
        raise ValueError("Could not use the selected ESP USB port.") from exc
    if match is None:
        raise ValueError("The ESP did not respond. Install the firmware with web setup first.")
    host = private_host(match.group(1).decode("ascii"))
    try:
        save_pairing(host, match.group(2).decode("ascii"))
    except OSError as exc:
        raise ValueError("Could not save local ESP pairing.") from exc
    with EspBridge(host) as bridge:
        return {"host": host, "info": bridge.info()}
