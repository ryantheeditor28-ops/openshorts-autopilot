# openshorts-autopilot 🎬

A fully autonomous, **cloud-hosted** video clipping + social posting pipeline
that runs 24/7 on GitHub Actions — your PC never needs to be on.

Every 3 hours it:

1. **Fetches** the next unseen source video (trending-in-niche search, your
   channels, playlists, or single URLs) — deduped forever via `data/state.json`.
2. **Clips** it into a vertical 9:16 short with
   [OpenShorts](https://github.com/mutonby/openshorts) (vendored, pinned, CPU-only):
   AI moment detection (Gemini), face-tracked reframing, burned captions + hook.
3. **Normalizes** the output with ffmpeg: 1080×1920, H.264/AAC, `+faststart`,
   15–59 s — accepted by all three platforms without re-encoding.
4. **Publishes** to YouTube Shorts, Instagram Reels and Facebook Page Reels
   (isolated publishers — one platform failing never blocks the others).
5. **Records** everything in `data/state.json` (committed back with `[skip ci]`,
   which also keeps the repo active so GitHub never disables the cron) and
   **deletes** all raw/rendered media before the job exits.

```
17 */3 * * *  →  cli.py --limit 1  →  fetch → clip → normalize → post ×3 → state → clean
```

## Quickstart

See **[SETUP.md](SETUP.md)** for the complete beginner walkthrough
(Gemini key, YouTube refresh-token helper script, long-lived Meta Page token,
secrets table, first dry run). The short version:

```bash
git remote add origin https://github.com/YOU/openshorts-autopilot.git && git push -u origin main
# add GEMINI_API_KEY + platform secrets (SETUP.md §2–5)
# Actions → "Auto clip & post" → Run workflow → dry_run: true   ← test
# Actions → "Auto clip & post" → Run workflow → dry_run: false  ← go live
```

## Highlights

- **CPU-only by design** — whisper `small/int8`, x264, YOLOv8n: fits
  `ubuntu-latest` (4 vCPU) comfortably; no GPU ever required.
- **Pinned sparse vendor** — OpenShorts fetched at a locked commit
  (`config/openshorts_pin.txt`), only 2.9 MB of pipeline code + fonts.
- **Never posts twice** — every video id, clip hash and per-platform post URL
  is persisted; failed runs are recorded and skipped on retry.
- **Platform compliance** — `#Shorts` in titles, 15–59 s validation, faststart,
  resumable uploads (YouTube resumable, IG `rupload` containers + polling,
  FB Page Reels START/UPLOAD/FINISH).
- **`--dry-run`** rehearses everything except posting; **`--limit N`** caps
  clips per run.
- **56 mock-based unit tests** (`pytest tests/`) covering state tracking,
  ffmpeg validation, captions, publishers and the dry-run flow — no network
  or ML stack needed. The full chain (fetch → download → CPU transcribe →
  Gemini pick → 9:16 render → normalize) was verified end-to-end on a live
  trending podcast in ~9 minutes on a 4-core CPU.

## Layout

```
cli.py                     entrypoint (--dry-run, --limit, --platforms)
src/fetcher.py             source discovery (trending/search/channel/playlist/video)
src/clipper.py             OpenShorts runner + ffprobe/ffmpeg normalization
src/captions.py            per-platform titles/captions/hashtags
src/publishers/            youtube.py / instagram.py / facebook.py (+ isolation)
src/state.py               data/state.json persistence (atomic, corruption-safe)
src/vendor.py              pinned sparse checkout of mutonby/openshorts
config/sources.yaml        YOUR sources + pipeline knobs
scripts/get_youtube_token.py   one-time OAuth2 refresh-token helper
scripts/bootstrap_openshorts.py
.github/workflows/auto-clip-and-post.yml   the 24/7 automation
tests/                     52 unit tests (mocked, fast)
```

> ⚠️ **Copyright:** you are responsible for what gets posted. Prefer your own
> channels or CC-licensed sources (`config/sources.yaml`); trending search
> results belong to their creators.
