#!/usr/bin/env python3
"""deterministic_tar.py <folder> <out.tar.gz>: same contents give same bytes."""
import gzip
import hashlib
import os
import sys
import tarfile


def normalise(info):
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    info.mtime = 0
    info.mode = 0o755 if info.isdir() or info.mode & 0o100 else 0o644
    return info


def main():
    folder, out = sys.argv[1:]
    with open(out, "wb") as raw, gzip.GzipFile("", "wb", mtime=0, fileobj=raw) as zipped:
        with tarfile.open(fileobj=zipped, mode="w", format=tarfile.PAX_FORMAT) as tar:
            for root, folders, names in os.walk(folder):
                folders.sort()
                for name in sorted(names):
                    path = os.path.join(root, name)
                    tar.add(path, os.path.relpath(path, folder), filter=normalise)
    with open(out, "rb") as handle:
        print("%s  %s" % (hashlib.sha256(handle.read()).hexdigest(), out))


if __name__ == "__main__":
    main()
