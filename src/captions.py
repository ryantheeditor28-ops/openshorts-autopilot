"""Per-platform title/caption/hashtag building.

OpenShorts' AI already writes a YouTube title, TikTok and Instagram
descriptions and a hook line for every clip (in the run's metadata JSON).
This module shapes those into final platform payloads: length limits,
hashtags, #Shorts marker and optional source credit.
"""
from __future__ import annotations

import re

YOUTUBE_TITLE_MAX = 100          # hard API limit
INSTAGRAM_CAPTION_MAX = 2200
FACEBOOK_DESCRIPTION_MAX = 5000


def _clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def _truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _hashtag_block(cfg: dict) -> str:
    tags = [t for t in (cfg.get("defaults", {}).get("hashtags") or []) if isinstance(t, str)]
    return " ".join(tags)


def _credit(cfg: dict, video: dict) -> str:
    if not cfg.get("defaults", {}).get("credit_source", True):
        return ""
    url = video.get("url") or ""
    return f"\n\nSource: {url}" if url else ""


def build_captions(clip: dict, video: dict, cfg: dict) -> dict:
    """Return youtube_title / youtube_description / instagram_caption /
    facebook_description for one clip.

    ``clip`` is an OpenShorts `shorts` entry (or a normalized record that
    carries those fields under ``ai``), ``video`` is the fetcher's dict.
    """
    ai = clip.get("ai") or clip
    yt_title = _clean(ai.get("video_title_for_youtube_short")) or _clean(video.get("title")) or "Watch this"
    yt_title = _truncate(yt_title, YOUTUBE_TITLE_MAX - len(" #Shorts")) + " #Shorts"

    hashtags = _hashtag_block(cfg)
    credit = _credit(cfg, video)

    tiktok_desc = _clean(ai.get("video_description_for_tiktok"))
    ig_desc = _clean(ai.get("video_description_for_instagram")) or tiktok_desc or yt_title
    hook = _clean(ai.get("viral_hook_text"))

    ig_caption = " ".join(part for part in (hook, ig_desc) if part)
    ig_caption = _truncate(f"{ig_caption}\n\n{hashtags}".strip(), INSTAGRAM_CAPTION_MAX)

    fb_desc = ig_desc or yt_title
    fb = f"{fb_desc}\n\n{hashtags}{credit}".strip()
    fb = _truncate(fb, FACEBOOK_DESCRIPTION_MAX)

    yt_desc = " ".join(part for part in (hook, ig_desc) if part)
    yt_description = _truncate(f"{yt_desc}\n\n{hashtags}{credit}".strip(), 4900)

    return {
        "youtube_title": yt_title,
        "youtube_description": yt_description,
        "instagram_caption": ig_caption,
        "facebook_description": fb,
        "hook_text": hook,
    }
