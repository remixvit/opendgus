"""Send a file to the isolated ESP32 bench. No commands write to DWIN."""
import argparse
from getpass import getpass
import hashlib
import json
from pathlib import Path
import secrets
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

MAX_BYTES = 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def stage(payload: bytes, key: str, *, url="http://192.168.4.1/stage"):
    if not 0 < len(payload) <= MAX_BYTES:
        raise ValueError(f"Package must be 1..{MAX_BYTES} bytes")
    if len(key) != 32 or any(ch not in "0123456789abcdef" for ch in key):
        raise ValueError("Enter the 32-character key from the USB serial console")
    digest = hashlib.sha256(payload).hexdigest()
    boundary = secrets.token_hex(24)
    prefix = (f"--{boundary}\r\n"
              'Content-Disposition: form-data; name="package"; filename="package.bin"\r\n'
              "Content-Type: application/octet-stream\r\n\r\n").encode()
    body = prefix + payload + f"\r\n--{boundary}--\r\n".encode()
    request = Request(url, data=body, headers={
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "X-Package-SHA256": digest,
        "X-Bench-Key": key,
    })
    with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=60) as response:
        result = json.loads(response.read(4096))
    if (result.get("verified") is not True or result.get("display_written") is not False
            or result.get("sha256") != digest or result.get("bytes") != len(payload)):
        raise ValueError("ESP returned an unexpected verification result")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, help="Local test file or zip containing the built DWIN package")
    params = parser.parse_args()
    with params.file.open("rb") as f:
        payload = f.read(MAX_BYTES + 1)
    print(json.dumps(stage(payload, getpass("ESP bench key: ").strip()), indent=2))
