"""YouTube Shorts publisher: YouTube Data API v3 with headless OAuth2.

Uses a refresh token (see scripts/get_youtube_token.py) to mint short-lived
access tokens, then performs a resumable upload. Requires the secrets
YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN.
"""
from __future__ import annotations

import logging
import os
import time

import requests

from . import PublishSkip

log = logging.getLogger("publishers.youtube")

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_INIT_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
WATCH_BASE = "https://www.youtube.com/watch?v="
SHORTS_BASE = "https://www.youtube.com/shorts/"

_access_cache: dict = {"token": None, "expires": 0.0}


def _credentials(cfg_env: dict | None = None) -> tuple[str, str, str]:
    client_id = os.environ.get("YT_CLIENT_ID", "")
    client_secret = os.environ.get("YT_CLIENT_SECRET", "")
    refresh_token = os.environ.get("YT_REFRESH_TOKEN", "")
    if not (client_id and client_secret and refresh_token):
        raise PublishSkip("YouTube secrets missing (YT_CLIENT_ID / YT_CLIENT_SECRET / YT_REFRESH_TOKEN)")
    return client_id, client_secret, refresh_token


def access_token(cfg: dict | None = None) -> str:
    """Exchange the refresh token for an access token (cached until expiry)."""
    client_id, client_secret, refresh_token = _credentials()
    if _access_cache["token"] and time.time() < _access_cache["expires"] - 60:
        return _access_cache["token"]
    response = requests.post(
        TOKEN_URL,
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=60,
    )
    if response.status_code != 200:
        raise RuntimeError(f"YouTube token refresh failed ({response.status_code}): {response.text[:300]}")
    payload = response.json()
    _access_cache["token"] = payload["access_token"]
    _access_cache["expires"] = time.time() + int(payload.get("expires_in", 3600))
    return _access_cache["token"]


def publish(mp4_path, captions: dict, cfg: dict) -> dict:
    defaults = cfg.get("defaults", {})
    token = access_token(cfg)
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    body = {
        "snippet": {
            "title": captions["youtube_title"],
            "description": captions["youtube_description"],
            "categoryId": str(defaults.get("youtube_category_id", "22")),
        },
        "status": {
            "privacyStatus": defaults.get("youtube_privacy", "public"),
            "selfDeclaredMadeForKids": False,
        },
    }
    init = requests.post(
        UPLOAD_INIT_URL,
        params={"uploadType": "resumable", "part": "snippet,status"},
        headers=headers,
        json=body,
        timeout=60,
    )
    if init.status_code >= 400:
        raise RuntimeError(f"YouTube init failed ({init.status_code}): {init.text[:300]}")

    upload_url = init.headers.get("Location")
    if not upload_url:
        raise RuntimeError("YouTube init response had no Location header (resumable session)")

    size = mp4_path.stat().st_size
    with open(mp4_path, "rb") as fh:
        upload = requests.put(
            upload_url,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "video/mp4",
                "Content-Length": str(size),
            },
            data=fh,
            timeout=1800,
        )
    if upload.status_code not in (200, 201):
        raise RuntimeError(f"YouTube upload failed ({upload.status_code}): {upload.text[:300]}")

    video_id = upload.json().get("id", "")
    if not video_id:
        raise RuntimeError("YouTube upload response missing video id")
    return {
        "id": video_id,
        "url": f"{SHORTS_BASE}{video_id}",
        "title": captions["youtube_title"],
    }
