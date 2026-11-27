"""Pinned, sparse vendoring of mutonby/openshorts.

The upstream repo carries ~150 MB of screenshots/demo media we never need.
Instead of a full submodule we fetch a single pinned commit with a blob
filter and a sparse checkout of just the pipeline code (root ``*.py``),
its requirement files and ``fonts/`` (required for caption/hook rendering).
Both CI and local runs go through :func:`ensure_vendor`, which is idempotent.

On Windows only, bootstrap also drops a tiny ``fcntl`` shim into the vendor
root (stdlib fcntl does not exist there; the vendored code uses it only for
advisory cross-process locks, which a single local run never contends on).
On Linux/CI the real stdlib ``fcntl`` is used untouched.
"""
from __future__ import annotations

import os
import pathlib
import shutil
import subprocess

ROOT = pathlib.Path(__file__).resolve().parent.parent
PIN_FILE = ROOT / "config" / "openshorts_pin.txt"
REPO_URL = "https://github.com/mutonby/openshorts.git"
SPARSE_PATTERNS = ["/*.py", "/*.txt", "/*.lock", "/fonts/*"]
VENDOR_DIR = ROOT / "vendor" / "openshorts"

# Windows shim for the stdlib fcntl module (advisory file locks). The vendored
# code only uses fcntl.flock() to serialize concurrent jobs across processes;
# a no-op is correct for single-process local runs.
FCNTL_SHIM = '''"""Windows stand-in for the Unix-only stdlib fcntl (added by openshorts-autopilot).

The vendored code uses fcntl.flock only for advisory cross-process locks;
single-process local runs on Windows need no actual locking. This shim is
only created on Windows (see src/vendor.py) because it would shadow the real
stdlib module elsewhere.
"""

LOCK_EX = 2
LOCK_NB = 4
LOCK_SH = 1
LOCK_UN = 8


def flock(fd, operation):  # noqa: ARG001 - deliberate no-op
    return None
'''


def pinned_commit() -> str:
    return PIN_FILE.read_text(encoding="utf-8").strip()


def is_ready() -> bool:
    """True when the vendor tree is present at exactly the pinned commit."""
    marker = VENDOR_DIR / ".vendor_pin"
    if not (VENDOR_DIR / "main.py").exists() or not (VENDOR_DIR / "fonts").is_dir():
        return False
    try:
        return marker.read_text(encoding="utf-8").strip() == pinned_commit()
    except OSError:
        return False


def _git(args: list[str], cwd: pathlib.Path | None = None) -> None:
    subprocess.run(
        ["git"] + args,
        cwd=str(cwd) if cwd else None,
        check=True,
        capture_output=True,
        text=True,
    )


def bootstrap(pin: str | None = None, force: bool = False) -> pathlib.Path:
    """Fetch the pinned commit sparsely into vendor/openshorts."""
    pin = (pin or pinned_commit()).strip()
    if force and VENDOR_DIR.exists():
        shutil.rmtree(VENDOR_DIR, ignore_errors=True)
    VENDOR_DIR.mkdir(parents=True, exist_ok=True)

    _git(["init"], cwd=VENDOR_DIR)
    _git(["remote", "add", "origin", REPO_URL], cwd=VENDOR_DIR)
    _git(["sparse-checkout", "init", "--no-cone"], cwd=VENDOR_DIR)
    _git(["sparse-checkout", "set", *SPARSE_PATTERNS], cwd=VENDOR_DIR)
    _git(
        ["fetch", "--depth", "1", "--filter=blob:none", "origin", pin],
        cwd=VENDOR_DIR,
    )
    _git(["checkout", "FETCH_HEAD"], cwd=VENDOR_DIR)

    if not (VENDOR_DIR / "main.py").exists():
        raise RuntimeError(
            f"Vendor bootstrap did not produce main.py (pin {pin}). "
            "The upstream repo may have moved; update config/openshorts_pin.txt."
        )
    if os.name == "nt":
        # stdlib fcntl is Unix-only; vendored yt_account imports it at module
        # level. A no-op shim in the vendor root keeps Windows local runs (and
        # dry-run rehearsals) working. Never created on Linux.
        (VENDOR_DIR / "fcntl.py").write_text(FCNTL_SHIM, encoding="utf-8")
    (VENDOR_DIR / ".vendor_pin").write_text(pin + "\n", encoding="utf-8")
    return VENDOR_DIR


def ensure_vendor(force: bool = False) -> pathlib.Path:
    if force or not is_ready():
        bootstrap(force=force)
    return VENDOR_DIR
