"""Authenticate a platform-specific Prometheus plugin before staging a review build."""
import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from urllib.request import Request, urlopen
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tools/scripts"))
import check_env
import review_images

# Grafana v13.4.0 pkg/plugins/manager/signature/statickey/static_retriever.go
KEY_HASH = "13454555e6e8234da5c6e6149de5e81b2c2fd3828fb296dfea827072cb6e3a72"
SIGNER = "F33B25B691074E84636570F37E4D0C6A708866E7"
CATALOG = "https://grafana.com/api/plugins/prometheus/versions"
PLUGIN = "13.4.0"
SERVER = "13.4.0"
# SDK v0.303.2 build/common.go appends the platform to the literal executable
# in plugin.json. The release workflow copies that filename into the ZIP.
EXECUTABLE = "gpx_grafana-prometheus-datasource"
BACKEND = EXECUTABLE + "_linux_"
MACHINE = {"amd64": 62, "arm64": 183}
LIMIT = 256 << 20
CATALOG_LIMIT = 4 << 20
REPORT_LIMIT = 64 << 20
RECEIPT = "onemarket.grafana-plugin.review.v1"
RECIPE = ("Dockerfile", ".dockerignore")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def document(data):
    def unique(pairs):
        values = dict(pairs)
        require(len(values) == len(pairs), "duplicate field in JSON")
        return values
    def reject_number(_):
        raise ValueError("non-finite number in plugin evidence")
    return json.loads(data, object_pairs_hook=unique, parse_constant=reject_number)


def environment():
    env = ROOT / ".env.local"
    errors, _ = check_env.check(os.getenv("ONEMARKET_ENV"), env if env.exists() else ROOT / ".env.example")
    require(not errors, "DEV or SIM required")


def archive_name(arch):
    return f"prometheus-{PLUGIN}-linux-{arch}.zip"


def read_file(path, limit, mode=None):
    """Read a bounded regular file, never a link, pipe or device from a bundle."""
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= limit,
            f"unsafe or oversized file: {path.name}")
    require(mode is None or stat.S_IMODE(info.st_mode) == mode, f"wrong mode: {path.name}")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        require(os.path.samestat(info, os.fstat(stream.fileno())), "file changed during review")
        raw = stream.read(info.st_size + 1)
        require(len(raw) == info.st_size, "file size changed during review")
        return raw


def public_key():
    lines = (HERE / "plugin-signing-key.asc").read_text().splitlines()
    raw = base64.b64decode("".join(lines[4:-2]), validate=True)
    require(digest(raw) == KEY_HASH, "unexpected Grafana public key")
    return raw


def authenticate(signed, folder):
    # Use only the pinned public key. Read the verified output from gpgv
    # itself so a second parser cannot select different unsigned bytes.
    require(signed.startswith(b"-----BEGIN PGP SIGNED MESSAGE-----") and
            signed.count(b"-----BEGIN PGP SIGNATURE-----") == 1 and
            signed.rstrip().endswith(b"-----END PGP SIGNATURE-----"), "expected one signed manifest")
    key, output = folder / "grafana.gpg", folder / "verified.json"
    key.write_bytes(public_key())
    path = shutil.which("gpgv")
    require(path, "independently verified gpgv is required")
    verifier = folder / "gpgv"
    shutil.copyfile(path, verifier)
    verifier.chmod(0o500)
    result = subprocess.run([verifier, "--homedir", folder, "--keyring", key, "--status-fd", "1",
                             "--output", output, "-"], input=signed, cwd=folder, check=True,
                            stdout=subprocess.PIPE, timeout=30, env={"HOME": str(folder), "LC_ALL": "C"})
    valid = [row.split() for row in result.stdout.decode().splitlines()
             if row.startswith("[GNUPG:] VALIDSIG ")]
    require(len(valid) == 1 and len(valid[0]) >= 11 and valid[0][2] == SIGNER
            and valid[0][9] in ("8", "9", "10") and valid[0][10] == "01",
            "expected one Grafana text signature with SHA-2")
    return document(output.read_bytes()), digest(verifier.read_bytes())


def fetch(arch, version, source):
    name = archive_name(arch) if version else "versions.json"
    limit = LIMIT if version else CATALOG_LIMIT
    if source:
        data = read_file(source / name, limit)
    else:
        url = CATALOG + (f"/{PLUGIN}/download" if version else "")
        headers = {"Grafana-Os": "linux", "Grafana-Arch": arch, "Grafana-Version": SERVER,
                   "User-Agent": "grafana-build" if version else "grafana " + SERVER}
        with urlopen(Request(url, headers=headers), timeout=60) as stream:
            require(stream.geturl().startswith("https://"), "insecure catalog redirect")
            data = stream.read(limit + 1)
    require(0 < len(data) <= limit, "empty or oversized " + name)
    return data


def expected_sha(catalog, arch):
    matches = [entry for entry in document(catalog)["items"] if entry["version"] == PLUGIN]
    require(len(matches) == 1 and matches[0].get("status") == "active" and
            (matches[0].get("isCompatible") is None or matches[0]["isCompatible"] is True), "expected one active compatible plugin release")
    sha = matches[0]["packages"]["linux-" + arch]["sha256"]
    require(re.fullmatch("[0-9a-f]{64}", sha), "invalid platform checksum")
    return sha


def inventory(archive):
    # Never call extractall. Only canonical, regular files in one plugin root.
    names, roots, files = set(), set(), {}
    total = 0
    require(len(archive.infolist()) <= 4096, "too many plugin archive members")
    for item in archive.infolist():
        path = item.filename.removesuffix("/")
        parts = path.split("/")
        require(item.orig_filename == item.filename and all(
            re.fullmatch("[A-Za-z0-9_.@+ -]+", part) and part not in (".", "..")
            for part in parts), "invalid archive path")
        require(path.lower() not in names, "duplicate plugin filename")
        names.add(path.lower())
        roots.add(parts[0])
        kind = stat.S_IFMT(item.external_attr >> 16)
        if item.is_dir():
            require(kind in (0, stat.S_IFDIR), "invalid plugin directory")
            continue
        require(len(parts) >= 2 and kind in (0, stat.S_IFREG) and not item.flag_bits & 1,
                "expected regular plugin file")
        total += item.file_size
        require(total <= LIMIT, "oversized expanded plugin")
        files["/".join(parts[1:])] = item
    require(len(roots) == 1 and "MANIFEST.txt" in files and files["MANIFEST.txt"].file_size <= 1 << 20,
            "expected a single plugin root and signed manifest")
    return files


def verify_plugin(archive, arch, folder):
    files = inventory(archive)
    signed = archive.read(files.pop("MANIFEST.txt"))
    manifest, verifier = authenticate(signed, folder)
    require(manifest["keyId"].upper() == SIGNER[-16:] and manifest["manifestVersion"].startswith("2.")
            and manifest["signatureType"] == "grafana" and manifest["signedByOrg"] == "grafana"
            and manifest["plugin"] == "prometheus" and manifest["version"] == PLUGIN
            and type(manifest["time"]) is int and manifest["time"] > 0,
            "wrong plugin identity, signer or release")
    require(set(manifest["files"]) == set(files), "unsigned or missing plugin files")
    binary = BACKEND + arch
    require({"plugin.json", "module.js", binary} <= set(files) and
            {name for name in files if Path(name).name.startswith("gpx_")} == {binary},
            "unexpected backend or missing plugin files")
    plugin = folder / "prometheus"
    plugin.mkdir()
    plugin.chmod(0o755)
    for name, item in files.items():
        raw = archive.read(item)
        require(digest(raw) == manifest["files"][name], "plugin checksum mismatch: " + name)
        if name == "plugin.json":
            entry = document(raw)
            require(entry["type"] == "datasource" and entry["id"] == "prometheus" and
                    entry["info"]["version"] == PLUGIN and entry["backend"] is True and
                    entry["executable"] == EXECUTABLE,
                    "wrong data source metadata")
        if name == binary:
            require(len(raw) >= 64 and raw[:7] == b"\x7fELF\x02\x01\x01" and
                    int.from_bytes(raw[16:18], "little") in (2, 3) and
                    int.from_bytes(raw[18:20], "little") == MACHINE[arch], "wrong backend architecture")
        dest = plugin.joinpath(name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as stream:
            stream.write(raw)
        dest.chmod(0o755 if name == binary else 0o644)
    (plugin / "MANIFEST.txt").write_bytes(signed)
    (plugin / "MANIFEST.txt").chmod(0o644)
    # The outer work directory remains private. The root-owned plugin in the
    # image must still be traversable by UID 1001 under a restrictive umask.
    for path in plugin.rglob("*"):
        if path.is_dir():
            path.chmod(0o755)
    return dict(manifest_sha256=digest(signed), gpgv_sha256=verifier, backend_sha256=manifest["files"][binary],
                signer=SIGNER, files=len(files))


def validate_scan(raw, metadata, target, arch):
    """Apply identical coverage, finding and time checks at both review sites."""
    require(len(raw) <= REPORT_LIMIT, "oversized plugin scan")
    report = document(raw)
    blocking = review_images.trivy_blockers(report)
    require(report["ArtifactType"] == "filesystem" and report["ArtifactName"] == target,
            "wrong plugin scan target")
    failures = review_images.go_blockers(report, BACKEND + arch, ("github.com/grafana/grafana-plugin-sdk-go",))
    require(not failures, "plugin Go coverage: " + ", ".join(failures))
    updated = review_images.database_date(metadata, report)
    require(not blocking, "blocking vulnerabilities in the plugin, see trivy.json")
    return dict(report_sha256=digest(raw), db_updated=updated, db_sha256=digest(metadata))


def scan_plugin(folder, arch, out):
    """Use rootfs analysis for Go binaries, with a private cache and no ignore list."""
    review_images.disk()
    path = shutil.which("trivy")
    require(path, "independently verified Trivy is required")
    tool = folder / "trivy"
    shutil.copyfile(path, tool)
    tool.chmod(0o500)
    target = folder / "prometheus"
    cmd = [tool, "--cache-dir", folder / "cache", "rootfs", *review_images.TRIVY_FLAGS, target]
    raw = subprocess.run(cmd, check=True, timeout=900, cwd=folder, stdout=subprocess.PIPE,
                         env=dict(HOME=str(folder), TMPDIR=str(folder), PATH=os.environ["PATH"])).stdout
    (out / "trivy.json").write_bytes(raw)
    metadata = review_images.read_database_metadata(folder / "cache/db/metadata.json")
    (out / "trivy-db.json").write_bytes(metadata)
    return dict(trivy_sha256=digest(tool.read_bytes()), **validate_scan(raw, metadata, str(target), arch))


def evidence_limits(arch):
    return {"versions.json": CATALOG_LIMIT, archive_name(arch): LIMIT, "signature.json": 1 << 20,
            "trivy.json": REPORT_LIMIT, "trivy-db.json": review_images.METADATA_LIMIT - 1,
            "evidence.json": 1 << 20}


def base_ref():
    return review_images.grafana_input((HERE / "Dockerfile").read_text())


def make_receipt(out, arch, target):
    files = {name: digest(read_file(out / name, limit)) for name, limit in evidence_limits(arch).items()}
    receipt = dict(schema=RECEIPT, arch=arch, base=base_ref(), scan_target=target,
                   release_authorized=False, files=files)
    return (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode()


def check_directory(folder, entries):
    require(review_images.directory_names(folder) == entries, "wrong context inventory")
    require(stat.S_IMODE(folder.stat().st_mode) == 0o755, "wrong context directory mode")


def compare_context(context, plugin):
    # Follow only the hierarchy derived from the authenticated ZIP. Never
    # execute the supplied recipe or trust a filename from the receipt.
    check_directory(context, {"prometheus", *RECIPE})
    for name in RECIPE:
        require(read_file(context / name, 1 << 20, 0o644) == (HERE / name).read_bytes(),
                f"changed build input: {name}")
    def fail(error):
        raise error

    for path, directories, files in os.walk(plugin, onerror=fail):
        source = Path(path)
        returned = context / "prometheus" / source.relative_to(plugin)
        check_directory(returned, set(directories) | set(files))
        for name in files:
            original = source / name
            info = original.stat()
            raw = read_file(returned / name, info.st_size, stat.S_IMODE(info.st_mode))
            require(raw == original.read_bytes(), f"changed plugin file: {name}")


def check_receipt(folder, arch, expected):
    """Recheck a returned build input using an independently supplied digest."""
    environment()
    require(arch in MACHINE, "unsupported Linux architecture")
    require(isinstance(expected, str) and re.fullmatch("[0-9a-f]{64}", expected), "expected a trusted SHA-256")
    try:
        folder = Path.cwd() / folder
        require(folder.resolve(strict=True) == folder, "unsafe receipt path")
        limits = evidence_limits(arch)
        require(review_images.directory_names(folder) == {*limits, "receipt.json", "context"},
                "missing or unexpected plugin evidence")
        raw = read_file(folder / "receipt.json", 1 << 20)
        require(digest(raw) == expected, "plugin receipt digest mismatch")
        receipt = document(raw)
        require(set(receipt) == {"schema", "arch", "base", "scan_target", "release_authorized", "files"}
                and receipt["schema"] == RECEIPT and receipt["arch"] == arch and receipt["base"] == base_ref()
                and receipt["release_authorized"] is False and set(receipt["files"]) == set(limits),
                "unexpected plugin receipt")
        # The original target was a temporary directory on a different host.
        # Treat it as an identifier and never use it for local file access.
        target = receipt["scan_target"]
        require(isinstance(target, str) and target.startswith("/") and target.endswith("/prometheus")
                and not any(p in ("", ".", "..") for p in target[1:].split("/")),
                "invalid original scan target")

        def read(name):
            data = read_file(folder / name, limits[name])
            require(digest(data) == receipt["files"][name], "changed plugin evidence: " + name)
            return data

        catalog = read("versions.json")
        archive_sha = expected_sha(catalog, arch)
        data = read(archive_name(arch))
        require(digest(data) == archive_sha, "wrong platform archive checksum")
        signature = document(read("signature.json"))
        evidence = document(read("evidence.json"))
        for value in (signature["gpgv_sha256"], evidence["trivy_sha256"]):
            require(re.fullmatch("[0-9a-f]{64}", value), "invalid collector tool hash")
        scan = validate_scan(read("trivy.json"), read("trivy-db.json"), target, arch)
        with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(io.BytesIO(data)) as archive:
            work = Path(tmp).resolve()
            verified = verify_plugin(archive, arch, work)
            # A separately trusted local gpgv may have a different build hash.
            # Keep the collector's recorded hash for the evidence comparison.
            verified.update(gpgv_sha256=signature["gpgv_sha256"], arch=arch, catalog=CATALOG,
                            version=PLUGIN, archive_sha256=archive_sha, catalog_sha256=digest(catalog),
                            release_authorized=False)
            require(signature == verified and signature["release_authorized"] is False,
                    "inconsistent plugin signature summary")
            verified.update(trivy_sha256=evidence["trivy_sha256"], **scan)
            require(evidence == verified and evidence["release_authorized"] is False,
                    "inconsistent plugin scan summary")
            compare_context(folder / "context", work / "prometheus")
        return expected
    except (OSError, KeyError, TypeError, IndexError, AttributeError, RuntimeError, zipfile.BadZipFile,
            subprocess.SubprocessError) as exc:
        raise ValueError(f"invalid plugin review evidence: {exc}") from exc


def prepare(arch, source=None):
    environment()
    require(arch in MACHINE, "unsupported Linux architecture")
    review_images.disk()
    catalog = fetch(arch, False, source)
    expected = expected_sha(catalog, arch)
    data = fetch(arch, True, source)
    require(digest(data) == expected, "wrong platform archive checksum")
    parent = ROOT / "build/remediation"
    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent) as tmp, zipfile.ZipFile(io.BytesIO(data)) as archive:
        folder = Path(tmp)
        evidence = verify_plugin(archive, arch, folder)
        out = Path(tempfile.mkdtemp(prefix=f"grafana-{arch}.", dir=parent))
        print("Plugin review evidence:", out, flush=True)
        (out / "versions.json").write_bytes(catalog)
        (out / archive_name(arch)).write_bytes(data)
        evidence.update(arch=arch, catalog=CATALOG, version=PLUGIN, archive_sha256=expected,
                        catalog_sha256=digest(catalog), release_authorized=False)
        (out / "signature.json").write_text(json.dumps(evidence, indent=2) + "\n")
        evidence.update(scan_plugin(folder, arch, out))
        context = folder / "context"
        context.mkdir()
        context.chmod(0o755)
        (folder / "prometheus").rename(context / "prometheus")
        for name in RECIPE:
            shutil.copyfile(HERE.joinpath(name), context.joinpath(name))
            context.joinpath(name).chmod(0o644)
        (out / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
        receipt = make_receipt(out, arch, str(folder / "prometheus"))
        context.rename(out / "context")
        with (out / "receipt.json").open("xb") as stream:
            stream.write(receipt)
        print("Grafana plugin receipt SHA-256:", digest(receipt))
        return out


def cli(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("arch", choices=sorted(MACHINE))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--source", type=Path, help="local catalog and ZIP directory")
    mode.add_argument("--check", type=Path, help="offline check of a returned review directory")
    parser.add_argument("--sha256", help="trusted receipt digest from the original collector")
    args = parser.parse_args(argv)
    if (args.check is None) != (args.sha256 is None):
        parser.error("--check and --sha256 are required together")
    if args.check is not None:
        result = check_receipt(args.check, args.arch, args.sha256)
        print(f"Verified Grafana plugin input for linux/{args.arch} ({result}). No release clearance.")
    else:
        print("Plugin review only. Scan the complete context before building:", prepare(args.arch, args.source))


if __name__ == "__main__":
    try:
        cli()
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, RuntimeError,
            zipfile.BadZipFile, subprocess.SubprocessError) as exc:
        sys.exit(f"Grafana preparation refused: {exc}")
