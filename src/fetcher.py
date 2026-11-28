"""Source video discovery.

Reads config/sources.yaml, lists candidate videos from trending searches,
Reddit subreddits, channels, playlists or single URLs via cheap (no
download) listings, and picks the next video that is not yet in
data/state.json.

About "trending": YouTube retired its Trending page in 2025, and since
2026 its player API hard-blocks every datacenter IP (GitHub Actions
included) -- so `type: trending` (YouTube search) only works behind a
residential proxy or a self-hosted runner. `type: reddit` is the
cloud-friendly default: Reddit's public JSON lists posts and its media CDN
serves downloads to datacenter IPs without a bot check.
"""
from __future__ import annotations

import logging
from typing import Any
from urllib.parse import quote

import requests
import yt_dlp

log = logging.getLogger("fetcher")

SEARCH_URL = "https://www.youtube.com/results"
OAUTH_TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
REDDIT_API = "https://oauth.reddit.com"
REDDIT_UA = "windows:openshorts-autopilot:v1.0 (personal clip pipeline; operator-authored)"
# Reddit 403-walls anonymous/scripted traffic from datacenter IPs; a free
# "script" app (client_id + secret, app-only client_credentials grant) goes
# through. Same pattern as grand6-loop's proven reddit_ingest.
_token_cache: dict[str, Any] = {"token": None, "expires": 0.0}

# `sp` filter encodings for /results (best-effort, verified against yt-dlp):
#   CAMSAhAB          -> uploaded this week, sorted by view count
#   CAMSAhABGgMQAw%3D%3D -> uploaded this month, sorted by view count
PERIOD_SP = {
    "week": "CAMSAhAB",
    "month": "CAMSAhABGgMQAw%3D%3D",
}


class FetchError(RuntimeError):
    """Every configured source failed to list candidates."""


def _source_url(source: dict, defaults: dict) -> str:
    url = (source.get("url") or "").strip()
    if url:
        return url
    stype = (source.get("type") or "").strip().lower()
    if stype in ("trending", "search"):
        query = (source.get("query") or "").strip()
        if not query:
            raise ValueError(
                f"Source '{source.get('name', '?')}' of type '{stype}' needs a 'query'."
            )
        period = (source.get("period") or "week").strip().lower()
        sp = PERIOD_SP.get(period, PERIOD_SP["week"])
        if stype == "search" or period == "any":
            return f"{SEARCH_URL}?search_query={quote(query)}"
        return f"{SEARCH_URL}?search_query={quote(query)}&sp={sp}"
    raise ValueError(
        f"Source '{source.get('name', '?')}' of type '{stype}' needs a 'url'."
    )


def _extract_flat(url: str, limit: int) -> list[dict]:
    """Cheap no-download listing of a feed/playlist/URL via yt-dlp."""
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": "in_playlist",
        "playlist_items": f"1:{max(1, limit)}",
        "noplaylist": False,
        "socket_timeout": 30,
        "retries": 2,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    if not info:
        return []
    entries = list(info.get("entries") or [])
    # A bare video URL returns the video itself as `info`.
    if not entries and info.get("id"):
        entries = [info]
    return [e for e in entries if isinstance(e, dict) and e.get("id")]


def _reddit_token() -> str:
    """App-only OAuth token from REDDIT_CLIENT_ID/REDDIT_CLIENT_SECRET."""
    import os
    import time

    if _token_cache["token"] and time.time() < _token_cache["expires"] - 60:
        return _token_cache["token"]
    cid = os.environ.get("REDDIT_CLIENT_ID", "")
    secret = os.environ.get("REDDIT_CLIENT_SECRET", "")
    if not (cid and secret):
        raise RuntimeError(
            "Reddit source needs free API credentials: create a 'script' app at "
            "reddit.com/prefs/apps and set REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET "
            "(see SETUP.md). Reddit 403-blocks anonymous requests from datacenter IPs."
        )
    response = requests.post(
        OAUTH_TOKEN_URL,
        auth=(cid, secret),
        data={"grant_type": "client_credentials"},
        headers={"User-Agent": REDDIT_UA},
        timeout=30,
    )
    if response.status_code != 200:
        raise RuntimeError(f"reddit token failed: HTTP {response.status_code}: {response.text[:120]}")
    payload = response.json()
    _token_cache["token"] = payload["access_token"]
    _token_cache["expires"] = time.time() + int(payload.get("expires_in", 3600))
    return _token_cache["token"]


def _list_reddit(source: dict, defaults: dict) -> list[dict]:
    """Candidate video posts from a subreddit via the OAuth JSON API.

    Only native video posts (v.redd.it, which yt-dlp downloads and merges
    into one mp4) are candidates; link posts to YouTube etc. are skipped.
    """
    import os
    import time

    sub = (source.get("subreddit") or "").strip().lstrip("/r/").lstrip("r/").strip()
    if not sub:
        raise ValueError(
            f"Source '{source.get('name', '?')}' of type 'reddit' needs a 'subreddit'."
        )
    limit = int(defaults.get("max_results_per_source", 30))
    url = f"{REDDIT_API}/r/{sub}/new?limit={min(max(limit, 1), 100)}"
    headers = {"User-Agent": REDDIT_UA, "Authorization": f"bearer {_reddit_token()}"}
    response = requests.get(url, headers=headers, timeout=30)
    if response.status_code == 429:
        raise RuntimeError("reddit rate-limited the listing request (HTTP 429)")
    response.raise_for_status()
    payload = response.json()
    children = (payload.get("data") or {}).get("children") or []

    min_dur = float(defaults.get("min_video_duration", 0))
    max_dur = float(defaults.get("max_video_duration", 10**9))
    excluded = [
        k.lower()
        for k in (source.get("exclude_keywords") or defaults.get("exclude_keywords") or [])
        if isinstance(k, str)
    ]

    candidates: list[dict] = []
    for child in children:
        post = child.get("data") or {}
        if post.get("stickied") or post.get("pinned"):
            continue
        video = (post.get("secure_media") or {}).get("reddit_video") \
            or (post.get("media") or {}).get("reddit_video")
        if not video and post.get("crosspost_parent_list"):
            parents = post["crosspost_parent_list"]
            if parents:
                video = ((parents[0].get("secure_media") or {}).get("reddit_video")
                         or (parents[0].get("media") or {}).get("reddit_video"))
                if video and not post.get("permalink"):
                    continue
        if not video:
            continue  # image/link/text post - not a downloadable native video
        title = (post.get("title") or "").strip()
        if any(k in title.lower() for k in excluded):
            continue
        duration = video.get("duration")
        try:
            duration = float(duration) if duration is not None else None
        except (TypeError, ValueError):
            duration = None
        if duration is not None and not (min_dur <= duration <= max_dur):
            continue
        vid = "t3_" + str(post.get("id") or "")
        candidates.append({
            "video_id": vid,
            "url": "https://www.reddit.com" + (post.get("permalink") or f"/comments/{post.get('id')}"),
            "title": title or vid,
            "duration": duration,
            "source": source.get("name") or "unnamed",
        })
    log.info("Source '%s': %d candidate(s) from r/%s",
             source.get("name"), len(candidates), sub)
    return candidates


def discover(source: dict, cfg: dict) -> list[dict]:
    """Candidate videos for one source, filtered and normalized."""
    defaults = cfg.get("defaults", {})
    stype = (source.get("type") or "").strip().lower()
    if stype == "reddit":
        return _list_reddit(source, defaults)
    url = _source_url(source, defaults)
    limit = int(defaults.get("max_results_per_source", 30))
    min_dur = float(defaults.get("min_video_duration", 0))
    max_dur = float(defaults.get("max_video_duration", 10**9))
    excluded = [
        k.lower()
        for k in (source.get("exclude_keywords") or defaults.get("exclude_keywords") or [])
        if isinstance(k, str)
    ]

    raw = _extract_flat(url, limit)
    candidates: list[dict] = []
    for entry in raw:
        vid = str(entry.get("id") or "")
        if not vid:
            continue
        if entry.get("live_status") in ("is_live", "is_upcoming") or entry.get("is_live"):
            continue
        title = (entry.get("title") or "").strip()
        title_lower = title.lower()
        if any(k in title_lower for k in excluded):
            log.debug("Skipping '%s' (matched exclude_keywords)", title[:60])
            continue
        duration = entry.get("duration")
        if duration is not None:
            try:
                duration = float(duration)
            except (TypeError, ValueError):
                duration = None
            else:
                if duration < min_dur or duration > max_dur:
                    continue
        candidates.append(
            {
                "video_id": vid,
                "url": entry.get("url") or f"https://www.youtube.com/watch?v={vid}",
                "title": title or vid,
                "duration": duration,
                "source": source.get("name") or "unnamed",
            }
        )
    log.info("Source '%s': %d candidate(s) from %s", source.get("name"), len(candidates), url)
    return candidates


def next_unprocessed(cfg: dict, state) -> dict | None:
    """First candidate video that state.json has never seen.

    Raises FetchError only if *every* enabled source failed (so the caller
    can surface a real problem); an empty but healthy feed returns None.
    """
    errors: list[str] = []
    for source in cfg.get("sources", []):
        if not source.get("enabled", True):
            continue
        try:
            candidates = discover(source, cfg)
        except Exception as exc:  # noqa: BLE001 - one bad source must not stop the rest
            msg = f"source '{source.get('name')}': {type(exc).__name__}: {exc}"
            log.warning("Discovery failed for %s", msg)
            errors.append(msg)
            continue
        for candidate in candidates:
            if not state.is_processed(candidate["video_id"]):
                return candidate
    if errors and len(errors) >= sum(1 for s in cfg.get("sources", []) if s.get("enabled", True)):
        raise FetchError("; ".join(errors))
    return None
