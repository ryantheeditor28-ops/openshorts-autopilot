#!/usr/bin/env python3
"""Verify YouTube credentials: refresh token -> access token exchange.

Reads credentials from the environment or a local .env file -- never
hardcode them here (GitHub push protection blocks secret-looking literals).
"""
import os
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent


def _load_env() -> None:
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                os.environ.setdefault(key.strip(), value.strip())


def main() -> int:
    _load_env()
    client_id = os.environ.get("YT_CLIENT_ID", "")
    client_secret = os.environ.get("YT_CLIENT_SECRET", "")
    refresh_token = os.environ.get("YT_REFRESH_TOKEN", "")
    if not (client_id and client_secret and refresh_token):
        print("Missing YT_CLIENT_ID / YT_CLIENT_SECRET / YT_REFRESH_TOKEN (.env or env)")
        return 1

    r = requests.post(
        "https://oauth2.googleapis.com/token",
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=30,
    )
    if r.status_code == 200:
        payload = r.json()
        print("refresh -> access token: OK (expires_in", payload.get("expires_in"), "s)")
        print("token type:", payload.get("token_type"), "| scope:", payload.get("scope"))
        return 0
    print(f"FAILED ({r.status_code}): {r.text[:300]}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
