#!/usr/bin/env python3
"""Test free YouTube download routes: Invidious instances + Cobalt APIs.

These services proxy the video from THEIR servers, so a datacenter CI
runner fetching from them looks like a normal HTTPS client - no YouTube
bot check in the path. We test from here; if the instance serves bytes,
CI can use the same route.
"""
import concurrent.futures as cf
import json
import urllib.request

VIDEO_ID = "HAnw168huqA"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


def fetch(url, timeout=25, data=None, headers=None, method=None):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, **(headers or {})}, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read()


def invidious_instances():
    try:
        status, body = fetch("https://api.invidious.io/instances.json?sort_by=health", timeout=20)
        rows = json.loads(body)
        return [i[1]["uri"] for i in rows if i[1].get("type") == "https"][:12]
    except Exception as exc:
        print("instance list failed:", exc)
        return []


def try_invidious(base):
    """A working proxy route returns real mp4 bytes for itag 18 (360p)."""
    url = f"{base}/latest_version?id={VIDEO_ID}&itag=18&local=true"
    try:
        status, body = fetch(url, timeout=40)
        head = body[:12]
        ok = head.startswith(b"\x00\x00\x00") or b"ftyp" in body[:64]
        size = len(body)
        return (base, f"{status} {size/1e6:.1f}MB {'VIDEO' if size > 1e6 and (ok or b'ftyp' in body[:64]) else 'other'}")
    except Exception as exc:
        return (base, f"fail: {type(exc).__name__}: {str(exc)[:60]}")


def cobalt_instances():
    try:
        status, body = fetch("https://instances.cobalt.best/api/instances.json", timeout=20)
        rows = json.loads(body)
        out = []
        for r in rows:
            api = r.get("api") or ""
            services = str(r.get("services") or "")
            if api.startswith("https") and "youtube" in services.lower():
                out.append((api, r.get("score"), r.get("trust")))
        out.sort(key=lambda x: -(x[1] or 0))
        return out[:8]
    except Exception as exc:
        print("cobalt list failed:", exc)
        return []


def try_cobalt(entry):
    api, score, trust = entry
    payload = json.dumps({"url": f"https://www.youtube.com/watch?v={VIDEO_ID}", "videoQuality": "720", "downloadMode": "auto"}).encode()
    try:
        status, body = fetch(api.rstrip("/") + "/", timeout=40, data=payload,
                             headers={"Accept": "application/json", "Content-Type": "application/json"})
        j = json.loads(body)
        if j.get("status") in ("tunnel", "redirect", "stream") and j.get("url"):
            return (api, f"OK status={j['status']} -> {j['url'][:70]}")
        return (api, f"resp status={j.get('status')} text={str(j.get('text'))[:60]}")
    except Exception as exc:
        return (api, f"fail: {type(exc).__name__}: {str(exc)[:60]}")


if __name__ == "__main__":
    print("=== Invidious instances ===")
    inst = invidious_instances()
    print(f"{len(inst)} https instances found")
    with cf.ThreadPoolExecutor(8) as pool:
        for base, verdict in pool.map(try_invidious, inst):
            print(" ", base[:45].ljust(45), verdict)

    print("=== Cobalt community APIs ===")
    cob = cobalt_instances()
    print(f"{len(cob)} youtube-capable instances found")
    with cf.ThreadPoolExecutor(6) as pool:
        for api, verdict in pool.map(try_cobalt, cob):
            print(" ", api[:45].ljust(45), verdict)
