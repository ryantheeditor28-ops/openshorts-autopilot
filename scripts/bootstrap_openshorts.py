#!/usr/bin/env python3
"""Fetch the vendored OpenShorts tree (pinned sparse checkout).

Used by CI and by local setup:
    python scripts/bootstrap_openshorts.py            # ensure present
    python scripts/bootstrap_openshorts.py --force    # re-fetch
    python scripts/bootstrap_openshorts.py --pin <sha>  # override the pin
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import vendor  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="Re-fetch even if present.")
    parser.add_argument("--pin", default=None, help="Commit hash to vendor.")
    args = parser.parse_args()
    if args.pin:
        vendor.VENDOR_DIR.mkdir(parents=True, exist_ok=True)
        vendor.bootstrap(pin=args.pin, force=True)
    else:
        path = vendor.ensure_vendor(force=args.force)
    print(f"OpenShorts vendored at {vendor.VENDOR_DIR} (pin {vendor.pinned_commit()})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
