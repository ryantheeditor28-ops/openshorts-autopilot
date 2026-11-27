"""Facebook Page Reels publisher via the Meta Graph API.

Flow (documented Page Reels flow):
  1. START  - POST /{page-id}/video_reels {upload_phase: START} -> video_id
  2. UPLOAD - POST rupload.facebook.com/video-upload/{page-id}/{video_id}
  3. FINISH - POST /{page-id}/video_reels {upload_phase: FINISH, ...}
Requires FB_PAGE_ID and META_ACCESS_TOKEN (or FB_PAGE_ACCESS_TOKEN) with
pages_manage_posts + pages_read_engagement.
"""
from __future__ import annotations

import logging
import os

import requests

from . import PublishSkip

log = logging.getLogger("publishers.facebook")

GRAPH_BASE = "https://graph.facebook.com"
RUPLOAD_BASE = "https://rupload.facebook.com/video-upload"


def _credentials() -> tuple[str, str, str]:
    page_id = os.environ.get("FB_PAGE_ID", "")
    token = os.environ.get("FB_PAGE_ACCESS_TOKEN") or os.environ.get("META_ACCESS_TOKEN", "")
    version = os.environ.get("META_GRAPH_VERSION", "v21.0").lstrip("v")
    if not (page_id and token):
        raise PublishSkip("Facebook secrets missing (FB_PAGE_ID / META_ACCESS_TOKEN or FB_PAGE_ACCESS_TOKEN)")
    return page_id, token, f"v{version}"


def _graph_url(version: str, path: str) -> str:
    return f"{GRAPH_BASE}/{version}/{path}"


def _start(page_id: str, token: str, version: str) -> str:
    response = requests.post(
        _graph_url(version, f"{page_id}/video_reels"),
        data={"upload_phase": "START", "access_token": token},
        timeout=120,
    )
    payload = response.json() if response.content else {}
    if response.status_code >= 400 or payload.get("error"):
        raise RuntimeError(f"FB Reels START failed: {str(payload)[:400]}")
    video_id = payload.get("video_id")
    if not video_id:
        raise RuntimeError(f"FB Reels START returned no video_id: {str(payload)[:400]}")
    return video_id


def _upload(page_id: str, token: str, video_id: str, mp4_path) -> None:
    size = mp4_path.stat().st_size
    with open(mp4_path, "rb") as fh:
        response = requests.post(
            f"{RUPLOAD_BASE}/{page_id}/{video_id}",
            headers={
                "Authorization": f"OAuth {token}",
                "offset": "0",
                "file_size": str(size),
                "Content-Type": "application/octet-stream",
            },
            data=fh,
            timeout=1800,
        )
    if response.status_code >= 400:
        raise RuntimeError(f"FB upload failed ({response.status_code}): {response.text[:400]}")


def _finish(page_id: str, token: str, version: str, video_id: str, captions: dict) -> None:
    response = requests.post(
        _graph_url(version, f"{page_id}/video_reels"),
        data={
            "upload_phase": "FINISH",
            "video_id": video_id,
            "video_state": "PUBLISHED",
            "description": captions["facebook_description"],
            "access_token": token,
        },
        timeout=120,
    )
    payload = response.json() if response.content else {}
    if response.status_code >= 400 or payload.get("error"):
        raise RuntimeError(f"FB Reels FINISH failed: {str(payload)[:400]}")


def _permalink(video_id: str, token: str, version: str) -> str | None:
    try:
        response = requests.get(
            _graph_url(version, video_id),
            params={"fields": "permalink_url", "access_token": token},
            timeout=60,
        )
        return (response.json() or {}).get("permalink_url")
    except Exception:  # noqa: BLE001 - cosmetic, never fail the post for it
        return None


def publish(mp4_path, captions: dict, cfg: dict) -> dict:
    page_id, token, version = _credentials()
    video_id = _start(page_id, token, version)
    _upload(page_id, token, video_id, mp4_path)
    _finish(page_id, token, version, video_id, captions)
    permalink = _permalink(video_id, token, version)
    return {
        "id": video_id,
        "url": (f"https://www.facebook.com{permalink}" if permalink else f"https://www.facebook.com/reel/{video_id}"),
    }
