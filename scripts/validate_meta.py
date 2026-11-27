#!/usr/bin/env python3
"""One-off validation of the chosen Meta Page token (reads only, no posting)."""
import json
import sys

import requests

V = "v21.0"


def main() -> int:
    setup = json.load(open(".meta_setup.json", encoding="utf-8"))
    page = next(p for p in setup["pages"] if p["page_name"] == "PaxiulClips")
    ptok = page["page_access_token"]

    checks = [
        ("FB Page", f"https://graph.facebook.com/{V}/{page['page_id']}",
         {"fields": "name,fan_count", "access_token": ptok}),
        ("IG account", f"https://graph.facebook.com/{V}/{page['ig_user_id']}",
         {"fields": "username,media_count", "access_token": ptok}),
    ]
    ok = True
    for label, url, params in checks:
        r = requests.get(url, params=params, timeout=30)
        j = r.json()
        if "error" in j:
            ok = False
            print(f"{label} -> ERROR: {str(j['error'])[:200]}")
        else:
            print(f"{label} -> OK: {j}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
