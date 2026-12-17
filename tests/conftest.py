"""Session-wide test safety guards.

The `benchmarks` package holds reserved held-out evaluation definitions. Tests
must never import it, directly or transitively, so imports are blocked for the
whole session and the test that is known to access it is not collected.
"""

import importlib.abc
import importlib.util
import sys

RESERVED_PACKAGES = ("benchmarks",)


class ReservedImportBlocker(importlib.abc.MetaPathFinder):
    def __init__(self, reserved: tuple[str, ...]) -> None:
        self.reserved = reserved

    def find_spec(self, fullname, path=None, target=None):
        if any(fullname == name or fullname.startswith(name + ".") for name in self.reserved):
            raise ImportError(f"{fullname} is reserved for final held-out comparison and blocked in tests.")
        return None


BLOCKER = ReservedImportBlocker(RESERVED_PACKAGES)
sys.meta_path.insert(0, BLOCKER)

# Known to import held-out definitions (see docs/implementation-status.md).
collect_ignore = ["test_benchmark.py"]
# Needs the separate training environment (transformers); never required for the app.
if importlib.util.find_spec("transformers") is None:
    collect_ignore.append("test_training_pilot.py")


def pytest_collection_finish(session):
    leaked = [name for name in sys.modules if any(
        name == reserved or name.startswith(reserved + ".") for reserved in RESERVED_PACKAGES)]
    if leaked:
        raise RuntimeError("Reserved benchmark modules were imported during collection: " + ", ".join(leaked))
