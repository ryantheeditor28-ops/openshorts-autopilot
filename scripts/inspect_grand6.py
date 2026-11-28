#!/usr/bin/env python3
"""Inspect grand6-loop repost_state.json for evidence of YouTube downloads."""
import json
from collections import Counter

s = json.load(open(r"C:\Users\ryang\grand6-loop\repost_state.json", encoding="utf-8"))
items = s.get("items") or []
print("items:", len(items), "| first item type:", type(items[0]).__name__ if items else "-")

kinds = Counter()
yt_rows = []
for it in items:
    if isinstance(it, str):
        kinds["<string entry>"] += 1
        if "youtube" in it.lower():
            yt_rows.append((it[:80], "?", "?"))
        continue
    if not isinstance(it, dict):
        kinds[f"<{type(it).__name__}>"] += 1
        continue
    src = it.get("source")
    src = src if isinstance(src, dict) else {}
    kind = src.get("kind") or it.get("kind") or "?"
    kinds[kind] += 1
    url = src.get("url") or it.get("url") or ""
    if "youtube" in str(url).lower() or kind == "youtube":
        yt_rows.append((str(url)[:80], it.get("status"), it.get("posted_at") or it.get("grabbed_at") or it.get("added_at")))

print("by kind:", dict(kinds))
print("youtube rows:", len(yt_rows))
for row in yt_rows[:10]:
    print("  ", row)

cfg = json.load(open(r"C:\Users\ryang\grand6-loop\config.json", encoding="utf-8"))
print("configured sources:", json.dumps(cfg.get("sources"), ensure_ascii=False)[:600])
