"""Read sealed scanner evidence. No execution, filesystem extraction or network."""
import gzip
import io
import re
import struct
import tarfile
import zlib

from image_scan import digest, evidence_json, require

# Reviewed bytes at quenchworks/images@772ab7e53ab1d30a591a963ef3526b327442b0d4.
# The collector must obtain identical recipes from the actual attested commit.
RECIPES = {
    "syft": "fe35cf6f7344446e6ecc672470b1f9eaf0fe6b2f12a42e9f24dfad5d7593875b",
    "grype": "4f01e99b24527766fef91197c874d8b165aadef06872714eaf49496964d01215",
}
AR = "809d4375e1fb5bb262c159fc3ec2e7a86a8bfd28"
ORIGINAL = "9bc596b4543bd7fc2bffc1e6504ef4a0ee2572f36425535bb53bbfea77d40c16"
PATCHED = "f7ce66e3279ce7979ad0352e968f21d45c4caa208b987c8d101b15760b58d497"
MARKER = b"ar: negative member size"
REPLACEMENT = "/home/build/ar-patched"
SOURCE = "https://raw.githubusercontent.com/"
MAX_LAYER = 128 << 20
MAX_EXPANDED = 384 << 20


def source_check(app, commit, read):
    require(app in RECIPES and re.fullmatch("[a-f0-9]{40}", commit), "invalid scanner recipe identity")
    recipe = read("melange.yaml", 65536, SOURCE + f"quenchworks/images/{commit}/apps/{app}/melange.yaml")
    require(digest(recipe) == RECIPES[app], "unreviewed scanner recipe at attested commit")
    reader = read("reader.go", 65536, SOURCE + f"blakesmith/ar/{AR}/reader.go")
    require(digest(reader) == ORIGINAL, "unreviewed archive reader")
    # Reproduce both reviewed edits as data, never run the downloaded recipe.
    assignment = b"\theader.Size = rd.numeric(s.next(10))\n"
    guard = b'\tif header.Size < 0 {\n\t\treturn nil, errors.New("' + MARKER + b'")\n\t}\n'
    patched = reader.replace(assignment, assignment + guard).replace(b'\t"io"\n', b'\t"errors"\n\t"io"\n')
    require(digest(patched) == PATCHED, "archive reader patch mismatch")


def go_module_data(section):
    # Go 1.18+ inline build info on 64-bit little-endian platforms. See
    # src/debug/buildinfo/buildinfo.go and src/cmd/go/internal/modload/build.go.
    require(section.startswith(b"\xff Go buildinf:\x08\x02"), "unsupported Go build header")
    pos = 32
    fields = []
    for _ in range(2):
        n = 0
        for shift in range(0, 35, 7):
            require(pos < len(section), "truncated Go build info")
            value = section[pos]
            pos += 1
            n |= (value & 127) << shift
            if value < 128:
                break
        else:
            raise ValueError("invalid Go build length")
        require(0 < n <= len(section)-pos, "invalid Go build field")
        fields.append(section[pos:pos+n])
        pos += n
    # Only the first length-prefixed field identifies the toolchain. Compare
    # its complete release version to the inventory after inspecting the ELF.
    compiler, module = fields
    require(re.fullmatch(rb"go(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", compiler),
            "invalid Go compiler version")
    require(module.startswith(bytes.fromhex("3077af0c9274080241e1c107e6d618e6"))
            and module.endswith(bytes.fromhex("f932433186182072008242104116d8f2")), "invalid Go module framing")
    return compiler[2:].decode("ascii"), module[16:-16].decode().splitlines()


def check_binary(binary, app, arch):
    # Read only the named ELF sections. A marker appended to the file or
    # present in another package's data is insufficient on its own.
    machine = {"amd64": 62, "arm64": 183}[arch]
    require(len(binary) >= 64 and binary.startswith(b"\x7fELF\x02\x01\x01")
            and struct.unpack_from("<H", binary, 18)[0] == machine, "scanner ELF architecture mismatch")
    offset, = struct.unpack_from("<Q", binary, 40)
    stride, count, strings = struct.unpack_from("<HHH", binary, 58)
    require(stride == 64 and 0 < strings < count and offset + count * stride <= len(binary),
            "invalid scanner ELF section table")

    def section(index):
        start, size = struct.unpack_from("<QQ", binary, offset + index * stride + 24)
        require(start + size <= len(binary), "truncated scanner ELF section")
        return binary[start:start+size]

    names = section(strings)
    sections = {}
    for i in range(count):
        start, = struct.unpack_from("<I", binary, offset + i * stride)
        end = names.find(b"\0", start, start+256)
        require(end >= start, "invalid ELF section name")
        name = names[start:end]
        if name in (b".rodata", b".go.buildinfo"):
            require(name not in sections, "duplicate scanner ELF section")
            sections[name] = section(i)
    require(MARKER in sections.get(b".rodata", b""), "missing archive patch diagnostic")
    compiler, lines = go_module_data(sections.get(b".go.buildinfo", b""))
    for prefix, value in (("path\t", f"github.com/anchore/{app}/cmd/{app}"),
                          ("build\tGOOS=", "linux"), ("build\tGOARCH=", arch)):
        require([s for s in lines if s.startswith(prefix)] == [prefix + value], "scanner Go target mismatch")
    original = "dep\tgithub.com/blakesmith/ar\t"
    dep = original + "v0.0.0-20190502131153-" + AR[:12]
    replace = "=>\t" + REPLACEMENT + "\t(devel)\t"
    require([s for s in lines if s.startswith(original)] == [dep] and
            lines[lines.index(dep)+1:lines.index(dep)+2] == [replace] and
            sum(s.startswith("=>\t" + REPLACEMENT + "\t") for s in lines) == 1,
            "missing or ambiguous Go archive replacement")
    return compiler


def layer_binary(raw, diff_id, path, budget):
    # Never materialize paths from a layer. Reject any ambiguity along the
    # executable path, including parent replacements and overlay whiteouts.
    try:
        if raw.startswith(b"\x1f\x8b"):
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as source:
                raw = source.read(budget + 1)
        require(len(raw) <= budget and "sha256:" + digest(raw) == diff_id, "invalid or oversized scanner layer")
        binary = None
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
            for member in archive:
                parts = member.name.split("/")
                require(not member.name.startswith("/") and ".." not in parts, "unsafe scanner layer path")
                name = "/".join(x for x in parts if x not in ("", "."))
                if name == path:
                    require(binary is None and member.isreg() and not member.issparse()
                            and member.mode & 0o111 and 0 < member.size <= len(raw), "ambiguous scanner executable")
                    with archive.extractfile(member) as src:
                        binary = src.read(member.size)
                elif name in ("usr", "usr/bin"):
                    require(member.isdir(), "ambiguous scanner executable parent")
                elif name.rpartition("/")[0] in ("", "usr", "usr/bin"):
                    require(name not in (".wh.usr", "usr/.wh.bin", "usr/bin/.wh." + path.split("/")[-1])
                            and not name.endswith(".wh..wh..opq"), "scanner layer whiteout")
        return binary, len(raw)
    except (tarfile.TarError, OSError, EOFError, zlib.error) as err:
        raise ValueError("malformed scanner layer") from err


def verify(app, commit, platforms, read):
    """Return compiler versions by architecture after validating the complete evidence."""
    source_check(app, commit, read)
    path = "usr/bin/" + app
    compilers = {}
    for arch in ("amd64", "arm64"):
        platform = platforms[arch]
        cfg = read(arch + "-config.json", 2 << 20, None)
        require("sha256:" + digest(cfg) == platform.image_id and
                evidence_json(cfg)["config"].get("Entrypoint") == ["/" + path], "wrong scanner entrypoint")
        binary, budget = None, MAX_EXPANDED
        for i, sha in enumerate(platform.layers):
            raw = read(f"{arch}-layer-{i}.blob", MAX_LAYER + 1, sha)
            require("sha256:" + digest(raw) == sha, "scanner layer digest mismatch")
            found, size = layer_binary(raw, platform.diff_ids[i], path, budget)
            budget -= size
            if found is not None:
                require(binary is None, "ambiguous scanner layers")
                binary = found
        require(binary is not None, "scanner executable absent")
        compilers[arch] = check_binary(binary, app, arch)
    return compilers
