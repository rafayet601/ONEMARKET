"""Package the two generated, offline OneMarket pages and a local SDK example."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

if __package__:
    from . import build, developer_api, markets_page
else:
    import build
    import developer_api
    import markets_page


ROOT = Path(__file__).resolve().parents[1]
NAME = "OneMarket-SIM.zip"
# Archive names and sources are fixed. Never walk the build or SDK directories.
FILES = {
    "Developer.html": "build/dashboard/Developer.html",
    "Markets.html": "build/dashboard/Markets.html",
    "README.md": "dashboard/kit/README.md",
    "demo.py": "dashboard/kit/demo.py",
    "contracts/openapi/market-data.v1.yaml": "contracts/openapi/market-data.v1.yaml",
    "sdk/python/onemarket.py": "sdk/python/onemarket.py",
}


def _verify_pages(files):
    # Re-render from the pinned tape. An offline CSP alone would also match
    # altered pages, extra embedded data and obsolete builds.
    marker = b'<script id="markets-data" type="application/json">'
    raw = files["Markets.html"].partition(marker)[2].partition(b"</script>")[0]
    recording = json.loads(raw)
    if not isinstance(recording, dict) or recording.get("mode") != "offline":
        raise ValueError("Expected an offline Markets recording.")
    tape = recording.get("tape")
    if files["Markets.html"] != markets_page._render(tape):
        raise ValueError("Markets.html does not match the current SIM viewer.")
    if files["Developer.html"] != developer_api.explorer(developer_api.Replay(tape)):
        raise ValueError("Developer.html does not match the current SIM explorer.")


def bundle(root=ROOT):
    if os.environ.get("ONEMARKET_ENV") != "SIM":
        raise ValueError("The demo kit requires ONEMARKET_ENV=SIM.")
    payload = {}
    for name, source in FILES.items():
        path = root / source
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError(f"Expected a regular local file for {name}.")
        payload[name] = path.read_bytes()
    _verify_pages(payload)
    payload["SHA256SUMS"] = "".join(
        f"{sha256(data).hexdigest()}  {name}\n" for name, data in sorted(payload.items())
    ).encode()
    out = BytesIO()
    with ZipFile(out, "w") as archive:
        for name, data in sorted(payload.items()):
            entry = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    return out.getvalue()


def main():
    data = bundle()
    path = build.publish(NAME, data)
    print(sha256(data).hexdigest(), path.relative_to(ROOT))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        sys.exit(f"Cannot package the offline SIM kit. {exc}")
