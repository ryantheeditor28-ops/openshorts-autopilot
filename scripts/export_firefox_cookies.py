#!/usr/bin/env python3
"""Export youtube.com cookies from the local Firefox profile to Netscape format.

Same source yt-dlp's --cookies-from-browser=firefox reads (grand6-loop's proven
download path), written as a cookies.txt so it can be stored as a CI secret.
The profile DB is copied first (Firefox may be running and locks it).
"""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

FIREFOX_PROFILES_INI = Path(os.environ.get("APPDATA", "")) / "Mozilla" / "Firefox" / "profiles.ini"


def find_profiles() -> list[Path]:
    if not FIREFOX_PROFILES_INI.exists():
        raise SystemExit("Firefox profiles.ini not found")
    parser = {}
    section = None
    for raw in FIREFOX_PROFILES_INI.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            parser[section] = {}
        elif section and "=" in line:
            key, _, value = line.partition("=")
            parser[section][key.strip()] = value.strip()
    candidates = []
    for name, props in parser.items():
        path = props.get("Path")
        if not path:
            continue
        is_rel = props.get("IsRelative", "1") == "1"
        base = FIREFOX_PROFILES_INI.parent
        full = base / path if is_rel else Path(path)
        if full.exists() and (full / "cookies.sqlite").exists():
            # Default + release profiles first.
            rank = (props.get("Default", "0") != "1", "release" not in name.lower())
            candidates.append((rank, name, full))
    if not candidates:
        raise SystemExit("no Firefox profile with a cookies.sqlite found")
    candidates.sort(key=lambda c: c[0])
    return [c[2] for c in candidates]


def main() -> int:
    profiles = find_profiles()
    db = None
    for profile in profiles:
        print("checking Firefox profile:", profile)
        db = profile / "cookies.sqlite"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_db = Path(tmp) / "cookies.sqlite"
            shutil.copy2(db, tmp_db)
            for extra in ("-wal", "-shm"):
                src = Path(str(db) + extra)
                if src.exists():
                    shutil.copy2(src, Path(str(tmp_db) + extra))
            conn = sqlite3.connect(str(tmp_db))
            count = conn.execute(
                "SELECT COUNT(*) FROM moz_cookies WHERE host LIKE '%youtube.com'"
            ).fetchone()[0]
            conn.close()
        if count:
            print(f"  -> {count} youtube.com cookies found")
            break
        db = None
    if db is None:
        raise SystemExit("no Firefox profile has youtube.com cookies (not logged in anywhere?)")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_db = Path(tmp) / "cookies.sqlite"
        shutil.copy2(db, tmp_db)
        # -wal may hold the newest rows; copy it too when present.
        for extra in ("-wal", "-shm"):
            src = Path(str(db) + extra)
            if src.exists():
                shutil.copy2(src, Path(str(tmp_db) + extra))
        conn = sqlite3.connect(str(tmp_db))
        rows = conn.execute(
            "SELECT name, value, host, path, expiry, isSecure, httpOnly, sameSite "
            "FROM moz_cookies WHERE host LIKE '%youtube.com' OR host LIKE '%youtube.com.'"
        ).fetchall()
        conn.close()

    now = int(__import__("time").time())
    lines = [
        "# Netscape HTTP Cookie File",
        "# Exported from the local Firefox profile by export_firefox_cookies.py",
        "",
    ]
    for name, value, host, path, expiry, secure, http_only, same_site in rows:
        include_sub = "TRUE" if host.startswith(".") else "FALSE"
        header = host if host.startswith(".") else "." + host.lstrip(".")
        secure_flag = "TRUE" if secure else "FALSE"
        expires = expiry if (expiry or 0) > now else 2147483647
        lines.append(f"{header}\t{include_sub}\t{path or '/'}\t{secure_flag}\t{expires}\t{name}\t{value}")
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("firefox_youtube_cookies.txt")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {len(rows)} youtube.com cookies -> {out.resolve()}")

    want = {"SID", "HSID", "SSID", "LOGIN_INFO", "__Secure-1PSID", "__Secure-3PSID"}
    have = {r[0] for r in rows}
    print("auth cookies present:", ", ".join(sorted(want & have)) or "NONE - not logged in!")
    return 0 if (want & have) else 1


if __name__ == "__main__":
    sys.exit(main())
