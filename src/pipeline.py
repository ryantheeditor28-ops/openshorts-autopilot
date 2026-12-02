"""End-to-end orchestration: fetch -> clip -> caption -> publish -> state.

One scheduled run processes ONE source video and up to ``--limit`` clips
from it, posts them to every configured platform (isolated failures), then
deletes all binaries. State is always persisted, even on partial failure,
so the next run never repeats work.
"""
from __future__ import annotations

import datetime as _dt
import logging
import shutil
import time
import uuid
from pathlib import Path

from src import captions, clipper, config, fetcher, state, vendor
from src.publishers import publish_all

log = logging.getLogger("pipeline")


def _setup_logging(verbose: bool) -> None:
    # OpenShorts prints emoji; on Windows consoles (cp1252) our echo of its
    # output would crash with UnicodeEncodeError. Force UTF-8 with fallbacks.
    import sys

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )


def run(cfg: dict | None = None, *, limit: int = 1, dry_run: bool = False,
        platforms: list[str] | None = None, verbose: bool = False) -> int:
    """Run one full pipeline cycle. Returns a process exit code."""
    _setup_logging(verbose)
    cfg = cfg or config.load_config()
    st = state.State(config.state_path(cfg))
    started = time.time()

    # ---- cadence gate -------------------------------------------------------
    # One upload every `defaults.min_post_gap_h` hours no matter how often the
    # workflow is dispatched (the external scheduler fires every ~3h, in
    # pairs). Dry runs bypass the gate so testing always works.
    if not dry_run:
        gap_h = float((cfg.get("defaults") or {}).get("min_post_gap_h", 0) or 0)
        last_posted = st.last_posted_at()
        if gap_h > 0 and last_posted:
            try:
                last_dt = _dt.datetime.fromisoformat(last_posted)
                if last_dt.tzinfo is None:
                    last_dt = last_dt.replace(tzinfo=_dt.timezone.utc)
                waited_h = (_dt.datetime.now(_dt.timezone.utc) - last_dt).total_seconds() / 3600.0
            except ValueError:
                log.warning("Unparseable last_posted_at %r - cadence gate skipped", last_posted)
            else:
                if waited_h < gap_h:
                    log.info("Cadence gate: last upload %.1fh ago, min gap %.0fh - "
                             "next upload in %.1fh. Nothing to do this run.",
                             waited_h, gap_h, gap_h - waited_h)
                    return 0

    # Preflight: catch configuration errors BEFORE consuming a video, so a
    # missing API key does not burn the best candidate in state.json.
    try:
        clipper.build_env(cfg, limit)
    except clipper.ClipError as exc:
        log.error("Configuration error: %s", exc)
        return 1

    # ---- 1. ingestion -----------------------------------------------------
    try:
        video = fetcher.next_unprocessed(cfg, st)
    except fetcher.FetchError as exc:
        log.error("All sources failed: %s", exc)
        return 1
    if video is None:
        log.info("No new videos in any configured source - nothing to do.")
        return 0

    log.info("Selected video: %s (%s) via source '%s'",
             video["title"], video["url"], video.get("source"))

    workdir = Path(config.workdir(cfg)) / f"job-{video['video_id']}-{uuid.uuid4().hex[:8]}"
    raw_dir = workdir / "raw"
    final_dir = workdir / "final"
    final_dir.mkdir(parents=True, exist_ok=True)

    limit = max(1, limit)
    status = "failed"
    error: str | None = None
    try:
        # ---- 2. clip generation -------------------------------------------
        vendor_dir = vendor.ensure_vendor()
        metadata, ready = clipper.run_openshorts(
            video, raw_dir, cfg, limit, vendor_dir,
            on_line=lambda line: print(f"  [openshorts] {line}", flush=True),
        )
        clip_files = clipper.collect_clips(raw_dir, ready)
        shorts = metadata.get("shorts") or []
        log.info("OpenShorts produced %d clip file(s), %d metadata entr(ies)",
                 len(clip_files), len(shorts))

        # ---- 3. normalize + publish ---------------------------------------
        published_any = False
        for idx, (clip_file, short) in enumerate(zip(clip_files, shorts), start=1):
            if idx > limit:
                log.info("Clip %d exceeds --limit %d; skipping render output", idx, limit)
                break
            normalized = clipper.normalize(
                clip_file, final_dir / f"clip_{idx:02d}.mp4", cfg,
                on_line=lambda line: print(f"  {line}", flush=True),
            )
            if normalized is None:
                log.warning("Clip %d dropped by validation (too short)", idx)
                continue
            caps = captions.build_captions(short, video, cfg)
            file_hash = clipper.sha256_of(normalized["path"])

            if dry_run:
                log.info("[dry-run] would post clip %d (%.1fs, %s) to: %s",
                         idx, normalized["duration"],
                         ", ".join(platforms or cfg["defaults"]["platforms"]),
                         caps["youtube_title"])
                results = {name: {"status": "dry_run"} for name in
                           (platforms or cfg["defaults"]["platforms"])}
            else:
                results = publish_all(normalized["path"], caps, cfg, platforms)
                published_any = published_any or any(
                    r.get("status") == "published" for r in results.values()
                )

            st.record_clip(video["video_id"], {
                "index": idx,
                "start": short.get("start"),
                "end": short.get("end"),
                "duration_seconds": round(normalized["duration"], 2),
                "width": normalized["width"],
                "height": normalized["height"],
                "file_hash": file_hash,
                "ai": {
                    "youtube_title": caps["youtube_title"],
                    "hook_text": caps["hook_text"],
                },
                "posts": {
                    name: {
                        "status": r.get("status"),
                        "id": r.get("id"),
                        "url": r.get("url"),
                        "error": r.get("error") or r.get("reason"),
                    }
                    for name, r in results.items()
                },
            })

        recorded_entry = st.get(video["video_id"]) or {}
        if not recorded_entry.get("clips"):
            status, error = "failed", "no clip survived validation"
        elif dry_run:
            status = "dry_run"
        elif published_any:
            status = "published"
        else:
            status, error = "post_failed", "every platform failed or was skipped"
        if status == "published":
            st.record_published()
    except clipper.ClipError as exc:
        status, error = "failed", str(exc)
        log.error("Clipping failed for %s: %s", video["video_id"], exc)
    except Exception as exc:  # noqa: BLE001 - record everything in state
        status, error = "failed", f"{type(exc).__name__}: {exc}"
        log.exception("Unexpected failure for %s", video["video_id"])
    finally:
        st.mark_video(
            video["video_id"],
            url=video["url"],
            title=video.get("title"),
            duration=video.get("duration"),
            source=video.get("source"),
            status=status,
            error=error,
            processed_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            run_seconds=round(time.time() - started, 1),
            dry_run=dry_run or None,
        )
        st.save()
        # ---- 4. disk cleanup: never leave (or commit) binaries -------------
        shutil.rmtree(workdir, ignore_errors=True)
        log.info("Cleaned up working directory %s", workdir)

    log.info("Run finished in %.1fs - status for %s: %s",
             time.time() - started, video["video_id"], status)
    if status in ("published", "dry_run"):
        return 0
    return 1
