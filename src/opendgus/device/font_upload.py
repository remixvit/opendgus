"""DWIN font manifests and local receipts for successful paired Wi-Fi uploads."""
import hashlib
import hmac
import json
import os
import tempfile
from pathlib import Path

FONT_EXTENSIONS = (".hzk", ".dzk", ".gtf")


def is_font(name: str) -> bool:
    return name.lower().endswith(FONT_EXTENSIONS)


def font_manifest(files: dict) -> dict:
    return {name: {k: f[k] for k in ("slot", "size", "sha256")}
            for name, f in files.items() if is_font(name) and f["slot"] is not None}


def prior_fonts(path: Path) -> dict | None:
    try:
        return font_manifest(json.loads(path.read_text(encoding="utf-8"))["files"])
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return None


def font_changes(previous: dict | None, current: dict) -> dict:
    if previous is None:
        return {"status": "first_build", "added": sorted(current), "changed": [], "removed": []}
    added = sorted(current.keys() - previous.keys())
    removed = sorted(previous.keys() - current.keys())
    changed = sorted(n for n in previous.keys() & current.keys() if previous[n] != current[n])
    return {"status": "changed" if added or removed or changed else "unchanged",
            "added": added, "changed": changed, "removed": removed}


def receipt_id(host: str, key: str) -> str:
    return hmac.new(bytes.fromhex(key), ("opendgus:font-receipt:" + host).encode(), hashlib.sha256).hexdigest()


def receipt_path() -> Path:
    return Path.home() / ".opendgus" / "dwin-font-uploads.json"


def _load() -> dict:
    try:
        data = json.loads(receipt_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def _save(data: dict) -> None:
    path = receipt_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
            temp = Path(out.name)
            json.dump(data, out)
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def matches(target: str, flash_mb: int, fonts: dict) -> bool:
    try:
        return _load().get(target) == {"flash_mb": flash_mb, "fonts": fonts}
    except OSError:
        return False


def invalidate(target: str | None = None) -> None:
    if target is None:
        receipt_path().unlink(missing_ok=True)
        return
    data = _load()
    if target in data:
        del data[target]
        _save(data)


def remember(target: str, flash_mb: int, fonts: dict) -> None:
    _save({**_load(), target: {"flash_mb": flash_mb, "fonts": fonts}})
