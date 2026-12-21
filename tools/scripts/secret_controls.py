"""Require live Gitleaks controls, including when Docker goes away mid-job."""
from pathlib import Path
import sys
import unittest


def require_complete(result):
    if (not result.wasSuccessful() or result.skipped or result.expectedFailures
            or result.testsRun < 14):
        raise ValueError(f"Gitleaks controls incomplete or failed ({result.testsRun} tests, "
                         f"{len(result.skipped)} skipped)")


if __name__ == "__main__":
    folder = Path(__file__).resolve().parent / "tests/docker"
    suite = unittest.defaultTestLoader.discover(str(folder))
    try:
        require_complete(unittest.TextTestRunner(verbosity=2).run(suite))
    except ValueError as err:
        sys.exit(str(err))
