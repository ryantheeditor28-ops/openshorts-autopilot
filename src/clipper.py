"""Clip generation via the vendored OpenShorts pipeline + ffmpeg validation.

OpenShorts is driven exactly the way its own Docker image drives it: as a
child process running ``main.py`` with environment knobs (CPU whisper, x264,
clip-count pins, source caps). Its outputs are then probed with ffprobe and
normalized to a Shorts/Reels-safe mp4 (1080x1920, H.264, AAC stereo,
faststart, 15-59 s).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import pathlib
import re
import subprocess
import sys
from typing import Any, Callable

import yt_dlp

log = logging.getLogger("clipper")

MetaDict = dict


class ClipError(RuntimeError):
    """The OpenShorts run failed or produced nothing usable."""


# main.py announces each finished deliverable (reframe + hook + captions
# burned) as:  CLIP_READY <clip index> <filename in the output dir>
CLIP_READY_RE = re.compile(r"^CLIP_READY (\d+) (.+)$")


# ---------------------------------------------------------------------------
# OpenShorts subprocess
# ---------------------------------------------------------------------------

def build_env(cfg: dict, limit: int) -> dict:
    """Environment overlay for the vendored main.py (CPU-safe knobs)."""
    pipeline = cfg.get("pipeline", {})
    defaults = cfg.get("defaults", {})
    env = {
        # CPU-friendly pipeline
        "WHISPER_MODEL": str(pipeline.get("whisper_model", "small")),
        "WHISPER_DEVICE": str(pipeline.get("whisper_device", "cpu")),
        "WHISPER_COMPUTE": str(pipeline.get("whisper_compute", "int8")),
        "TRANSCRIBE_BACKEND": "whisper",
        "FFMPEG_ENCODER": "x264",
        # Burn the viral hook overlay like the OpenShorts dashboard default
        "AUTO_HOOK": "1",
        # Exact clip count == --limit (OpenShorts honors pinned counts)
        "CLIP_TARGET_MIN": str(max(1, limit)),
        "CLIP_TARGET_MAX": str(max(1, limit)),
        # Disk/time guard: cut very long sources before download completes
        "SOURCE_CAP_MINUTES": str(defaults.get("max_source_minutes", 20)),
        # CI logging
        "PYTHONUNBUFFERED": "1",
    }
    # AI provider: Gemini, or any OpenAI-compatible endpoint (Groq, Ollama...)
    for key in ("GEMINI_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY"):
        if os.environ.get(key):
            env[key] = os.environ[key]
    # Bot-detection workarounds pass straight through to the vendor
    for key in ("YOUTUBE_COOKIES", "YOUTUBE_COOKIES_2", "PROXY_URL"):
        if os.environ.get(key):
            env[key] = os.environ[key]
    if not env.get("GEMINI_API_KEY") and not env.get("LLM_BASE_URL"):
        raise ClipError(
            "No AI provider configured: set GEMINI_API_KEY (recommended) or "
            "LLM_BASE_URL/LLM_MODEL. See SETUP.md."
        )
    return env


def _is_youtube(url: str) -> bool:
    return "youtube.com/" in url or "youtu.be/" in url


def pre_download(video: dict, outdir: pathlib.Path) -> pathlib.Path:
    """Download a non-YouTube source (Reddit etc.) with yt-dlp.

    Reddit's media CDN serves datacenter IPs without a bot check, which is
    what makes cloud-only operation possible. Returns the local file path.
    """
    outdir.mkdir(parents=True, exist_ok=True)
    safe_title = re.sub(r"[^\w\- ]", "", (video.get("title") or "source"))[:60].strip() or "source"
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "outtmpl": str(outdir / (safe_title + ".%(ext)s")),
        "format": "bv*[height<=1080]+ba/b",
        "merge_output_format": "mp4",
        "socket_timeout": 30,
        "retries": 3,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.extract_info(video["url"], download=True)
    files = sorted(
        (p for p in outdir.iterdir() if p.suffix.lower() in (".mp4", ".mkv", ".webm", ".mov")),
        key=lambda p: p.stat().st_size,
        reverse=True,
    )
    if not files:
        raise ClipError(f"pre-download produced no media file for {video['url']}")
    return files[0]


def build_main_cmd(video: dict, outdir: pathlib.Path, input_file: pathlib.Path | None) -> list[str]:
    """The vendored pipeline command: -u for YouTube URLs, -i for local files
    pre-downloaded from other platforms (main.py refuses non-YouTube URLs)."""
    if input_file is not None:
        return [sys.executable, "main.py", "-i", str(input_file),
                "-o", str(outdir), "--format", "vertical"]
    return [sys.executable, "main.py", "-u", video["url"],
            "-o", str(outdir), "--format", "vertical"]


def run_openshorts(
    video: dict,
    outdir: pathlib.Path,
    cfg: dict,
    limit: int,
    vendor_dir: pathlib.Path,
    on_line: Callable[[str], None] | None = None,
) -> tuple[MetaDict, dict[int, str]]:
    """Run vendor main.py for one video.

    YouTube URLs go straight to main.py (its own download machinery).
    Other platforms (Reddit) are pre-downloaded here and passed as a local
    file. Returns (metadata, ready_map) where ready_map maps the 0-based
    clip index announced via ``CLIP_READY`` to the deliverable filename in
    ``outdir`` (the captioned/hooked render, not the clean reframe).
    """
    outdir.mkdir(parents=True, exist_ok=True)
    input_file = None
    if not _is_youtube(video["url"]):
        log.info("Non-YouTube source: pre-downloading via yt-dlp (%s)", video["url"])
        input_file = pre_download(video, outdir)
        log.info("Pre-downloaded to %s (%.1f MB)",
                 input_file.name, input_file.stat().st_size / 1e6)
    cmd = build_main_cmd(video, outdir, input_file)
    env = os.environ.copy()
    env.update(build_env(cfg, limit))

    log.info("Running OpenShorts for %s (%s)", video["video_id"], video.get("title", ""))
    print(f"$ {' '.join(cmd)}", flush=True)
    process = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
        cmd,
        cwd=str(vendor_dir),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    tail: list[str] = []
    ready: dict[int, str] = {}
    assert process.stdout is not None
    for line in process.stdout:
        line = line.rstrip("\n")
        tail.append(line)
        if len(tail) > 40:
            tail.pop(0)
        match = CLIP_READY_RE.match(line)
        if match:
            ready[int(match.group(1))] = match.group(2).strip()
        if on_line:
            on_line(line)
    code = process.wait()
    if code != 0:
        raise ClipError(
            f"OpenShorts exited with code {code}. Last output:\n" + "\n".join(tail[-25:])
        )

    metadata = find_metadata(outdir)
    if not metadata:
        raise ClipError("OpenShorts finished but wrote no *_metadata.json")
    shorts = metadata.get("shorts") or []
    if not shorts:
        raise ClipError("OpenShorts found no usable clips for this video")
    return metadata, ready


def find_metadata(outdir: pathlib.Path) -> MetaDict | None:
    files = sorted(outdir.glob("*_metadata.json"))
    if not files:
        return None
    try:
        with open(files[0], "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (json.JSONDecodeError, OSError) as exc:
        log.error("Could not read metadata %s: %s", files[0], exc)
        return None


def collect_clips(outdir: pathlib.Path, ready: dict[int, str] | None = None) -> list[pathlib.Path]:
    """Deliverable mp4s, best-first.

    Prefers the files main.py announced via CLIP_READY (reframe + hook +
    captions burned in). Falls back to the canonical ``*_clip_<n>.mp4``
    names, excluding intermediate ``temp_``/``wm_`` copies.
    """
    if ready:
        paths = [outdir / ready[i] for i in sorted(ready)]
        existing = [p for p in paths if p.exists()]
        missing = [p.name for p in paths if not p.exists()]
        if missing:
            log.warning("CLIP_READY file(s) missing on disk: %s", ", ".join(missing))
        if existing:
            return existing
        log.warning("No CLIP_READY files found - falling back to *_clip_*.mp4 glob")

    def index(path: pathlib.Path) -> int:
        match = re.search(r"_clip_(\d+)\.mp4$", path.name)
        return int(match.group(1)) if match else 10**6

    return sorted(
        (p for p in outdir.glob("*_clip_*.mp4")
         if not p.name.startswith(("temp_", "wm_", "subtitled_", "hooked_"))),
        key=index,
    )


# ---------------------------------------------------------------------------
# ffprobe / ffmpeg validation + normalization
# ---------------------------------------------------------------------------

def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        cmd, capture_output=True, text=True, timeout=1800
    )


def probe(path: pathlib.Path) -> dict:
    """ffprobe a media file into {duration, width, height, has_audio}."""
    cmd = [
        "ffprobe", "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(path),
    ]
    result = _run(cmd)
    if result.returncode != 0:
        raise ClipError(f"ffprobe failed for {path.name}: {result.stderr.strip()[:400]}")
    try:
        data = json.loads(result.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise ClipError(f"ffprobe returned invalid JSON for {path.name}: {exc}") from exc

    fmt = data.get("format", {})
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None:
        raise ClipError(f"{path.name} has no video stream")
    duration = float(fmt.get("duration") or video.get("duration") or 0.0)
    return {
        "duration": duration,
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "has_audio": audio is not None,
    }


def normalize(
    src: pathlib.Path,
    dst: pathlib.Path,
    cfg: dict,
    on_line: Callable[[str], None] | None = None,
) -> dict | None:
    """Validate + re-encode a rendered clip into a platform-safe mp4.

    Returns a dict describing the normalized file, or None when the clip
    must be dropped (too short). Clips longer than the max are trimmed to
    the max. Output: H.264 yuv420p, AAC 128k stereo 44.1kHz, +faststart,
    even dimensions scaled/padded to output_width x output_height.
    """
    pipeline = cfg.get("pipeline", {})
    min_s = float(pipeline.get("clip_min_seconds", 15))
    max_s = float(pipeline.get("clip_max_seconds", 59))
    width = int(pipeline.get("output_width", 1080))
    height = int(pipeline.get("output_height", 1920))

    info = probe(src)
    duration = info["duration"]
    if duration < min_s:
        log.warning("Dropping %s: %.1fs < %.0fs minimum", src.name, duration, min_s)
        return None
    trim_to = min(duration, max_s)

    dst.parent.mkdir(parents=True, exist_ok=True)
    vf = (
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,fps=30"
    )
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src),
        "-t", f"{trim_to:.3f}",
        "-map", "0:v:0",
        "-map", "0:a:0?" if info["has_audio"] else "0:a?",
        "-vf", vf,
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart",
        "-map_metadata", "-1",
        str(dst),
    ]
    if on_line:
        on_line(f"$ {' '.join(cmd[:2])} ... (ffmpeg normalize {src.name})")
    result = _run(cmd)
    if result.returncode != 0:
        raise ClipError(f"ffmpeg normalize failed for {src.name}: {result.stderr.strip()[:400]}")

    final = probe(dst)
    if final["duration"] < min_s or (width, height) != (final["width"], final["height"]):
        raise ClipError(
            f"Normalized clip failed validation: {final['width']}x{final['height']} "
            f"{final['duration']:.1f}s (expected {width}x{height}, >= {min_s:.0f}s)"
        )
    final["path"] = dst
    final["source_duration"] = duration
    final["trimmed"] = duration > max_s + 0.05
    return final


def sha256_of(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return f"sha256:{digest.hexdigest()}"
