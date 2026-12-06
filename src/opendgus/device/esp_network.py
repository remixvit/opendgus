"""Authenticated, block-streaming transport for a paired OpenDGUS ESP bridge."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import re
import socket
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

from .dwinload import BLOCK_SIZE, SLOT_SIZE

PORT = 8267
CHIPS = {"esp32c3": 5, "esp32s3": 9}
FLASH_SIZES = {8, 16, 32}
_LAN = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
_HEX32 = re.compile(r"[0-9a-fA-F]{32}")
_HEX64 = re.compile(r"[0-9a-fA-F]{64}")
_PAIRING_LOCK = threading.Lock()
_BRIDGE_ERRORS = {
    "Authentication failed", "Payload SHA256 mismatch", "DWIN unconfigured", "Invalid block manifest",
    "Display flash size mismatch", "Invalid DWIN block list", "Empty block list",
    "DWIN UART did not identify display", "DWIN pause not acknowledged", "Unexpected DWIN block",
    "DWIN block write failed; retry whole package", "DWIN blocks missing", "DWIN reset command failed",
    "OTA image does not fit", "Unexpected OTA block", "Wrong ESP image or chip", "OTA flash write failed",
    "OTA validation failed", "Unexpected operation", "unauthorized",
    "DWIN needs upload recovery", "Invalid RTC request", "DWIN RTC did not respond",
    "Invalid DWIN page", "DWIN page write failed", "DWIN page not confirmed",
}


class EspNetworkError(RuntimeError):
    pass

class EspPairingInputError(EspNetworkError, ValueError):
    pass


class EspPairingIOError(EspNetworkError, OSError):
    pass


def private_host(host: str) -> str:
    try:
        ip = ipaddress.IPv4Address(host)
    except (ValueError, TypeError) as e:
        raise EspPairingInputError("Enter the ESP's private IPv4 address, without a URL or port.") from e
    if str(ip) != host or not any(ip in net for net in _LAN):
        raise EspPairingInputError("Use a private LAN IPv4 address for the ESP.")
    return host


def _pairing_path() -> Path:
    return Path.home() / ".opendgus" / "esp-network.json"


def _pairings() -> dict[str, str]:
    try:
        values = json.loads(_pairing_path().read_text(encoding="utf-8"))
        if not isinstance(values, dict):
            raise ValueError
        return {host: key for host, key in values.items() if isinstance(key, str) and _HEX64.fullmatch(key)}
    except FileNotFoundError:
        return {}
    except (ValueError, OSError) as e:
        raise EspPairingIOError("Cannot read local ESP pairing settings.") from e


def list_paired_hosts() -> list[str]:
    with _PAIRING_LOCK:
        return sorted(_pairings())


def save_pairing(host: str, key: str) -> None:
    host = private_host(host)
    if not isinstance(key, str) or not _HEX64.fullmatch(key):
        raise EspPairingInputError("The ESP pairing key must contain 64 hexadecimal characters.")
    with _PAIRING_LOCK:
        path = _pairing_path()
        pairs = _pairings()
        previous = pairs.get(host)
        pairs[host] = key.lower()
        temp = None
        try:
            if previous and previous != pairs[host]:
                from .font_upload import invalidate, receipt_id
                invalidate(receipt_id(host, previous))
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                             delete=False) as out:
                temp = Path(out.name)
                if os.name != "nt":
                    os.fchmod(out.fileno(), 0o600)
                json.dump(pairs, out)
            temp.replace(path)
        except OSError as e:
            raise EspPairingIOError("Cannot save local ESP pairing settings.") from e
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)


def display_receipt_id(host: str) -> str:
    from .font_upload import receipt_id
    host = private_host(host)
    with _PAIRING_LOCK:
        key = _pairings().get(host)
    if not key:
        raise EspNetworkError("Pair this ESP before uploading to its display.")
    return receipt_id(host, key)


class EspBridge:
    """Use a separate TCP connection for each operation; no automatic retries of flash writes."""

    def __init__(self, host: str):
        self.host = private_host(host)
        with _PAIRING_LOCK:
            key = _pairings().get(host)
        if key is None:
            raise EspNetworkError("Pair this ESP in the desktop app first.")
        self._key = bytes.fromhex(key)
        self.challenge = ""
        self.chip = ""
        self.sock = None
        self.stream = None
        self._usable = False

    def __enter__(self) -> EspBridge:
        try:
            self.sock = socket.create_connection((self.host, PORT), timeout=5)
            self.sock.settimeout(60)  # A 32 KiB UART block at 9600 baud takes >34 seconds.
            self.stream = self.sock.makefile("rb")
            hello = self._line()
            if type(hello.get("protocol")) is not int or hello["protocol"] != 1:
                raise EspNetworkError("Unsupported ESP bridge protocol.")
            if not isinstance(hello.get("chip"), str) or hello["chip"] not in CHIPS:
                raise EspNetworkError("Unsupported ESP bridge chip.")
            self.chip = hello["chip"]
            self._next_challenge(hello)
            self._usable = True
            return self
        except OSError as e:
            self.__exit__()
            raise EspNetworkError("Could not connect to the ESP bridge.") from e
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *ignored) -> None:
        self._usable = False
        try:
            if self.stream is not None:
                self.stream.close()
        finally:
            if self.sock is not None:
                self.sock.close()

    def _line(self) -> dict:
        if self.stream is None:
            raise EspNetworkError("ESP bridge is not connected.")
        raw = self.stream.readline(4097)
        if not raw.endswith(b"\n") or len(raw) > 4096:
            raise EspNetworkError("Missing or oversized response from ESP bridge.")
        try:
            value = json.loads(raw.decode("ascii"))
        except (ValueError, UnicodeError) as e:
            raise EspNetworkError("Invalid response from ESP bridge.") from e
        if not isinstance(value, dict):
            raise EspNetworkError("Invalid response from ESP bridge.")
        return value

    def _next_challenge(self, response: dict) -> None:
        nonce = response.get("challenge")
        if not isinstance(nonce, str) or not _HEX32.fullmatch(nonce) or nonce == self.challenge:
            raise EspNetworkError("Invalid challenge from ESP bridge.")
        self.challenge = nonce

    def request(self, op: str, index: int = 0, payload: bytes = b"") -> dict:
        if not self._usable or self.sock is None or len(payload) > BLOCK_SIZE:
            raise EspNetworkError("ESP connection unavailable or block too large.")
        digest = hashlib.sha256(payload).hexdigest()
        auth = f"{self.challenge}\n{op}\n{index}\n{len(payload)}\n{digest}".encode("ascii")
        header = {"op": op, "index": index, "length": len(payload), "sha256": digest,
                  "mac": hmac.new(self._key, auth, hashlib.sha256).hexdigest()}
        try:
            self._usable = False
            self.sock.sendall(json.dumps(header, separators=(",", ":")).encode("ascii") + b"\n")
            if payload:
                self.sock.sendall(payload)
            ack = self._line()
            self._next_challenge(ack)
            if type(ack.get("ok")) is not bool:
                raise EspNetworkError(f"Invalid acknowledgment for {op}.")
            self._usable = True
        except OSError as e:
            raise EspNetworkError(f"ESP connection lost during {op}; no automatic retry.") from e
        if not ack["ok"]:
            code = ack.get("error")
            # Never echo arbitrary data from the peer into UI/tool logs.
            short = f" ({code})" if isinstance(code, str) and code in _BRIDGE_ERRORS else ""
            raise EspNetworkError(f"ESP rejected {op}{short}.")
        if op in {"dwin_block", "ota_block"} and (type(ack.get("index")) is not int or ack["index"] != index):
            raise EspNetworkError(f"ESP acknowledged the wrong {op} block.")
        return ack

    def info(self) -> dict:
        info = self.request("info")
        if info.get("chip") != self.chip or type(info.get("dwin_configured")) is not bool:
            raise EspNetworkError("Incomplete ESP bridge information.")
        result = {"chip": self.chip, "dwin_configured": info["dwin_configured"]}
        for field in ("flash_mb", "baud", "ota_max_bytes"):
            if type(info.get(field)) is not int:
                raise EspNetworkError("Incomplete ESP bridge information.")
            result[field] = info[field]
        for field in ("dwin_version", "dwin_page"):
            if type(info.get(field)) is int and 0 <= info[field] <= 65535:
                result[field] = info[field]
        if info.get("dwin_control") is True:
            result["dwin_control"] = True
        return result

    def set_page(self, page: int) -> int:
        if type(page) is not int or not 0 <= page <= 999:
            raise EspNetworkError("Choose a DWIN page between 0 and 999.")
        active = self.request("dwin_page", index=page).get("dwin_page")
        if type(active) is not int or active != page:
            raise EspNetworkError("ESP did not confirm the active DWIN page.")
        return active

    def read_rtc(self) -> list[int]:
        words = self.request("dwin_rtc").get("rtc_words")
        if not isinstance(words, list) or len(words) != 4 or any(
            type(word) is not int or not 0 <= word <= 0xffff for word in words
        ):
            raise EspNetworkError("Invalid RTC response from the display.")
        return words

    def abort(self) -> None:
        if self._usable:
            try:
                self.request("abort")
            except EspNetworkError:
                pass


@dataclass(frozen=True)
class SlotFile:
    name: str
    slot: int
    path: Path
    size: int
    blocks: range
    sha256: str | None = None


def display_plan(out_dir: Path, files: dict, flash_mb: int) -> list[SlotFile]:
    if flash_mb not in FLASH_SIZES:
        raise EspNetworkError("ESP display upload supports 8, 16 or 32 MiB of display flash.")
    occupied: set[int] = set()
    plan = []
    order = sorted(((name, rec["slot"]) for name, rec in files.items() if rec["slot"] is not None),
                   key=lambda item: -item[1])
    for name, slot in order:
        if Path(name).name != name:
            raise EspNetworkError("Invalid compiled display asset name.")
        path = out_dir / name
        size = path.stat().st_size
        span = range(slot * 8, slot * 8 + (size + BLOCK_SIZE - 1) // BLOCK_SIZE)
        if not span or slot < 13 or span.stop * BLOCK_SIZE > flash_mb * 1024 * 1024:
            raise EspNetworkError(f"Compiled asset {name} does not fit display flash.")
        reserved = set(range(slot, slot + (size + SLOT_SIZE - 1) // SLOT_SIZE))
        if occupied & reserved:
            raise EspNetworkError(f"Compiled asset {name} overlaps another display slot.")
        occupied.update(reserved)
        plan.append(SlotFile(name, slot, path, size, span, files[name].get("sha256")))
    if not plan:
        raise EspNetworkError("No uploadable display files from the build.")
    return plan


def upload_display(host: str, plan: list[SlotFile], flash_mb: int, progress) -> None:
    blocks = [block for asset in plan for block in asset.blocks]
    total = len(blocks) * BLOCK_SIZE
    with EspBridge(host) as bridge:
        info = bridge.info()
        if not info["dwin_configured"]:
            raise EspNetworkError("Display UART has not been configured on this ESP.")
        if info["flash_mb"] != flash_mb:
            raise EspNetworkError("The project's flash size does not match the ESP's display configuration.")
        try:
            progress("pause", total=total, file=None)
            bridge.request("dwin_begin", payload=json.dumps({"flash_mb": flash_mb, "blocks": blocks},
                                                              separators=(",", ":")).encode("ascii"))
            done = 0
            for asset in plan:
                progress("write", file=asset.name, done=done)
                digest = hashlib.sha256()
                with asset.path.open("rb") as src:
                    if os.fstat(src.fileno()).st_size != asset.size:
                        raise EspNetworkError("The compiled files changed during upload.")
                    for block in asset.blocks:
                        length = min(BLOCK_SIZE, asset.size - (block - asset.blocks.start) * BLOCK_SIZE)
                        chunk = src.read(length)
                        if len(chunk) != length:
                            raise EspNetworkError("The compiled files changed during upload.")
                        digest.update(chunk)
                        bridge.request("dwin_block", block, chunk.ljust(BLOCK_SIZE, b"\xFF"))
                        done += BLOCK_SIZE
                        progress("write", file=asset.name, done=done)
                if asset.sha256 is not None and digest.hexdigest() != asset.sha256:
                    raise EspNetworkError("The compiled files changed during upload.")
            progress("reset", file=None, done=total)
            bridge.request("dwin_finish")
        except BaseException:
            bridge.abort()
            raise


def validate_ota_header(header: bytes, chip: str) -> None:
    if chip not in CHIPS:
        raise EspNetworkError("Choose esp32c3 or esp32s3.")
    if len(header) < 36 or header[0] != 0xE9 or header[1] not in range(1, 17):
        raise EspNetworkError("Choose a compiled ESP application .bin, not a bootloader or full-flash image.")
    if int.from_bytes(header[12:14], "little") != CHIPS[chip]:
        raise EspNetworkError("The firmware image targets a different ESP chip.")
    if header[32:36] != bytes.fromhex("3254cdab"):
        raise EspNetworkError("The .bin file does not contain an ESP application descriptor.")


def upload_ota(host: str, chip: str, image: Path, progress) -> None:
    with image.open("rb") as src:
        validate_ota_header(src.read(36), chip)
        src.seek(0)
        size = os.fstat(src.fileno()).st_size
        with EspBridge(host) as bridge:
            info = bridge.info()
            if info["chip"] != chip:
                raise EspNetworkError("The paired ESP chip does not match the selected board.")
            if size > info["ota_max_bytes"]:
                raise EspNetworkError("Application image exceeds the available OTA partition.")
            try:
                bridge.request("ota_begin", size)
                offset = 0
                progress("write", total=size, file=image.name, done=0)
                while offset < size:
                    length = min(BLOCK_SIZE, size - offset)
                    chunk = src.read(length)
                    if len(chunk) != length:
                        raise EspNetworkError("The OTA image changed during upload.")
                    bridge.request("ota_block", offset, chunk)
                    offset += length
                    progress("write", done=offset)
                progress("reset", file=None)
                bridge.request("ota_finish")
            except BaseException:
                bridge.abort()
                raise
