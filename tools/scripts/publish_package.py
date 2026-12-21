"""Install a newly checked archive and SBOM locally, retaining prior evidence."""
import fcntl
from pathlib import Path
import sys

import image_scan


def publish(work):
    root = image_scan.ROOT / "build"
    if work.parent != root or not work.name.startswith("package.") or work.is_symlink():
        raise ValueError("expected a private package directory under build")
    # Serialize writers. Readers independently verify the pair's binding.
    with (root / ".package.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for path in (work / "dist/onemarket.tar.gz", work / "sbom/onemarket.cdx.json"):
            if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
                raise ValueError("expected a local regular file for each artifact")
        image_scan.check_sbom(image_scan.targets(False, arm=True),
                              (work / "sbom/onemarket.cdx.json").read_bytes(),
                              archive=work / "dist/onemarket.tar.gz")
        backup = work / "previous"
        backup.mkdir()
        moved = []
        try:
            for name in ("dist", "sbom"):
                active = root.joinpath(name)
                if active.is_symlink() or work.joinpath(name).is_symlink():
                    raise ValueError("refusing to replace a symlink")
                if active.exists():
                    active.rename(backup.joinpath(name))
                    moved.append((backup.joinpath(name), active))
                work.joinpath(name).rename(active)
                moved.append((active, work.joinpath(name)))
        except BaseException:
            for source, dest in reversed(moved):
                source.rename(dest)
            raise
    print("Installed archive and SBOM. Earlier files retained under", backup)


if __name__ == "__main__":
    try:
        publish(Path(sys.argv[1]).absolute())
    except (KeyError, OSError, TypeError, ValueError) as err:
        sys.exit(f"package publication refused: {err}")
