"""Synthetic, non-executable ELF and OCI specimens for the quarantine reader."""
import gzip
from io import BytesIO
import json
from pathlib import Path
import struct
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import review_images as review
import scanner_rebuild as rebuild


def sha(raw):
    return "sha256:" + review.digest(raw)


def specimen(app, arch, compiler=b"go1.27.5"):
    # Deliberately no loadable segments or executable code.
    module = (f"path\tgithub.com/anchore/{app}/cmd/{app}\n"
              "dep\tgithub.com/blakesmith/ar\tv0.0.0-20190502131153-809d4375e1fb\n"
              "=>\t/home/build/ar-patched\t(devel)\t\n\n"
              f"build\tGOOS=linux\nbuild\tGOARCH={arch}\n").encode()
    contents = bytes.fromhex("3077af0c9274080241e1c107e6d618e6") + module + bytes.fromhex(
        "f932433186182072008242104116d8f2")
    info = b"\xff Go buildinf:\x08\x02".ljust(32, b"\0") + bytes([len(compiler)]) + compiler
    info += bytes((128 | len(contents) % 128, len(contents) // 128)) + contents
    header = bytearray(64 * 5)
    header[:7] = b"\x7fELF\x02\x01\x01"
    struct.pack_into("<H", header, 18, 62 if arch == "amd64" else 183)
    struct.pack_into("<Q", header, 40, 64)
    struct.pack_into("<HHH", header, 58, 64, 4, 1)
    names = b"\0.shstrtab\0.rodata\0.go.buildinfo\0"
    for i, (name, data) in enumerate(((b".shstrtab", names), (b".rodata", b"ar: negative member size"),
                                      (b".go.buildinfo", info)), 2):
        struct.pack_into("<I", header, 64*i, names.index(name))
        struct.pack_into("<QQ", header, 64*i+24, len(header), len(data))
        header.extend(data)
    return bytes(header)


def layer(*files):
    out = BytesIO()
    with tarfile.open(fileobj=out, mode="w") as archive:
        for name, payload in files:
            item = tarfile.TarInfo(name)
            if payload is None:
                item.type, item.linkname = tarfile.SYMTYPE, "elsewhere"
                payload = b""
            item.mode, item.size = 0o755, len(payload)
            archive.addfile(item, BytesIO(payload))
    return out.getvalue()


class ScannerRebuild(unittest.TestCase):
    def setUp(self):
        self.commit = "d" * 40
        self.recipe = b"demonstration recipe"
        self.source = b'\t"io"\n\theader.Size = rd.numeric(s.next(10))\n'
        patched = (b'\t"errors"\n' + self.source +
                   b'\tif header.Size < 0 {\n\t\treturn nil, errors.New("ar: negative member size")\n\t}\n')
        for guard in (patch.object(rebuild, "ORIGINAL", review.digest(self.source)),
                      patch.object(rebuild, "PATCHED", review.digest(patched)),
                      patch.dict(rebuild.RECIPES, {k: review.digest(self.recipe) for k in ("syft", "grype")}),
                      patch.object(review.subprocess, "run", side_effect=AssertionError("execution forbidden"))):
            guard.start()
            self.addCleanup(guard.stop)

    def test_architecture_and_exact_replacement(self):
        binary = specimen("grype", "arm64")
        self.assertEqual(rebuild.check_binary(binary, "grype", "arm64"), "1.27.5")
        for before, after in ((b"GOARCH=arm64", b"GOARCH=amd64"), (b"linux", b"other"),
                              (b"809d4375", b"f09d4375"), (b"ar-patched", b"ar-altered"),
                              (b"negative", b"inactive"), (b"=>\t", b"==\t"), (b"\x08\x02", b"\x08\x00")):
            # A valid-looking trailer may never satisfy an in-section check.
            with self.subTest(marker=before), self.assertRaises(ValueError):
                rebuild.check_binary(binary.replace(before, after) + binary, "grype", "arm64")
        with self.assertRaisesRegex(ValueError, "architecture"):
            rebuild.check_binary(binary, "grype", "amd64")
        with self.assertRaisesRegex(ValueError, "target"):
            rebuild.check_binary(binary, "syft", "arm64")
        for size in (0, 60, 97, len(binary)-1):
            with self.subTest(size=size), self.assertRaises(ValueError):
                rebuild.check_binary(binary[:size], "grype", "arm64")

    def test_only_canonical_compiler_releases_from_the_first_field(self):
        # Parsing reports the actual version. The review policy decides whether
        # that version is acceptable, including when the build is obsolete.
        for version in ("1.24.13", "1.26.12", "1.27.0", "2.0.0"):
            binary = specimen("syft", "amd64", ("go" + version).encode())
            with self.subTest(version=version):
                self.assertEqual(rebuild.check_binary(binary, "syft", "amd64"), version)
        for compiler in (b"", b"go1.27", b"go1.27.", b"1.27.5", b"v1.27.5", b"go1.27.5.0",
                         b"go01.27.5", b"go1.027.5", b"go1.27.05", b"go1.27.00", b"go1x27x5",
                         b"go1.27rc1", b"go1.27.5-custom", b"go1.27.5+build", b"devel go1.27.5",
                         b"go1.27.5\n", b"go1.27.5\0", b"go1.27.\xff"):
            # A valid release elsewhere in the file cannot repair this field.
            binary = specimen("syft", "amd64", compiler) + b"go1.27.5"
            with self.subTest(compiler=compiler), self.assertRaises(ValueError):
                rebuild.check_binary(binary, "syft", "amd64")

    def test_no_links_overrides_or_unbounded_decompression(self):
        path = "usr/bin/syft"
        target = (path, specimen("syft", "amd64"))
        for extra in ((path, None), ("usr/bin", None), ("usr/bin/.wh.syft", b""),
                      ("usr/.wh..wh..opq", b""), ("usr/bin/../bin/syft", b""), target):
            raw = layer(target, extra)
            with self.subTest(extra=extra[0]), self.assertRaises(ValueError):
                rebuild.layer_binary(raw, sha(raw), path, len(raw))
        raw = layer(target)
        for packed, diff, budget in ((gzip.compress(raw), sha(raw), len(raw)-1),
                                     (gzip.compress(raw), sha(b"elsewhere"), len(raw)),
                                     (b"\x1f\x8b", sha(raw), len(raw))):
            with self.assertRaises(ValueError):
                rebuild.layer_binary(packed, diff, path, budget)

    def test_collector_binds_sources_and_layers_for_offline_reinspection(self):
        for app in ("syft", "grype"):
            with self.subTest(app=app), tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                platforms, blobs = {}, {}
                compilers = {"amd64": "1.27.5", "arm64": "1.26.12"}
                for arch, version in compilers.items():
                    cfg = json.dumps(dict(config=dict(Entrypoint=["/usr/bin/" + app]))).encode()
                    (folder / (arch + "-config.json")).write_bytes(cfg)
                    raw = layer(("./usr/bin/" + app, specimen(app, arch, ("go" + version).encode())))
                    packed = gzip.compress(raw)
                    platforms[arch] = review.Platform(sha(b"child"), sha(cfg), [sha(packed)], "1001", [sha(raw)])
                    blobs[sha(packed)] = packed

                def get(url, **kwargs):
                    if "/token?" in url:
                        return b'{"token":"synthetic"}'
                    self.assertEqual(kwargs["Authorization"], "Bearer synthetic")
                    return blobs[url.split("/")[-1]]

                urls = {f"https://raw.githubusercontent.com/quenchworks/images/{self.commit}/apps/{app}/melange.yaml":
                        self.recipe, f"https://raw.githubusercontent.com/blakesmith/ar/{rebuild.AR}/reader.go":
                        self.source}

                def fetch(req, timeout):
                    self.assertFalse(req.has_header("Authorization"))
                    response = BytesIO(urls[req.full_url])
                    response.status = 200
                    return response

                with patch.object(review, "get", get), patch.object(review, "build_opener") as opener:
                    opener.return_value.open.side_effect = fetch
                    self.assertEqual(review.collect_rebuild(app, self.commit, platforms, folder), compilers)

                def replay():
                    return rebuild.verify(app, self.commit, platforms,
                                          lambda name, limit, resource: folder.joinpath(name).read_bytes())

                self.assertEqual(replay(), compilers)
                for name in ("reader.go", "melange.yaml", "amd64-layer-0.blob", "arm64-layer-0.blob", "arm64-config.json"):
                    path = folder.joinpath(name)
                    original = path.read_bytes()
                    path.write_bytes(original + b" ")
                    with self.subTest(name=name), self.assertRaises(ValueError):
                        replay()
                    path.write_bytes(original)
                with patch.object(rebuild, "PATCHED", "0"*64), self.assertRaisesRegex(ValueError, "patch"):
                    replay()
