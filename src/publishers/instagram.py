"""Instagram Reels publisher via the Meta Graph API.

Flow: create a REELS media container (resumable) -> upload bytes to
rupload.facebook.com -> poll the container until FINISHED -> media_publish.
Requires the secrets IG_USER_ID and META_ACCESS_TOKEN with the
instagram_basic + instagram_content_publish permissions.
"""
from __future__ import annotations

import logging
import os
import time

import requests

from . import PublishSkip

log = logging.getLogger("publishers.instagram")

GRAPH_BASE = "https://graph.facebook.com"
RUPLOAD_BASE = "https://rupload.facebook.com/ig-upload"


def _credentials() -> tuple[str, str, str]:
    ig_user_id = os.environ.get("IG_USER_ID", "")
    token = os.environ.get("META_ACCESS_TOKEN", "")
    version = os.environ.get("META_GRAPH_VERSION", "v21.0").lstrip("v")
    if not (ig_user_id and token):
        raise PublishSkip("Instagram secrets missing (IG_USER_ID / META_ACCESS_TOKEN)")
    return ig_user_id, token, f"v{version}"


def _graph_url(version: str, path: str, **params: str) -> str:
    return f"{GRAPH_BASE}/{version}/{path}" + ("?" + "&".join(f"{k}={requests.utils.quote(str(v))}" for k, v in params.items()) if params else "")


def _create_container(ig_user_id: str, token: str, version: str, captions: dict) -> tuple[str, str]:
    response = requests.post(
        _graph_url(version, f"{ig_user_id}/media"),
        data={
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": captions["instagram_caption"],
            "access_token": token,
        },
        timeout=120,
    )
    payload = response.json() if response.content else {}
    if response.status_code >= 400 or payload.get("error"):
        raise RuntimeError(f"IG container creation failed: {str(payload)[:400]}")
    container_id = payload.get("id")
    if not container_id:
        raise RuntimeError(f"IG container creation returned no id: {str(payload)[:400]}")
    upload_uri = payload.get("uri") or f"{RUPLOAD_BASE}/{container_id}"
    return container_id, upload_uri


def _upload_video(upload_uri: str, token: str, mp4_path) -> None:
    size = mp4_path.stat().st_size
    with open(mp4_path, "rb") as fh:
        response = requests.post(
            upload_uri,
            headers={
                "Authorization": f"OAuth {token}",
                "offset": "0",
                "Content-Type": "application/octet-stream",
            },
            data=fh,
            timeout=1800,
        )
    if response.status_code >= 400:
        raise RuntimeError(f"IG upload failed ({response.status_code}): {response.text[:400]}")


def _wait_for_container(container_id: str, token: str, version: str, cfg: dict) -> None:
    pipeline = cfg.get("pipeline", {})
    timeout = int(pipeline.get("poll_timeout_seconds", 600))
    interval = int(pipeline.get("poll_interval_seconds", 10))
    deadline = time.time() + timeout
    while time.time() < deadline:
        response = requests.get(
            _graph_url(version, container_id, fields="status_code,status"),
            params={"access_token": token},
            timeout=60,
        )
        payload = response.json() if response.content else {}
        status = payload.get("status_code")
        if status == "FINISHED":
            return
        if status in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"IG container {container_id} reached {status}: {str(payload)[:300]}")
        log.debug("IG container %s status=%s; waiting %ss", container_id, status, interval)
        time.sleep(interval)
    raise TimeoutError(f"IG container {container_id} not FINISHED after {timeout}s")


def _publish(ig_user_id: str, token: str, version: str, container_id: str) -> str:
    response = requests.post(
        _graph_url(version, f"{ig_user_id}/media_publish"),
        data={"creation_id": container_id, "access_token": token},
        timeout=120,
    )
    payload = response.json() if response.content else {}
    if response.status_code >= 400 or payload.get("error"):
        raise RuntimeError(f"IG media_publish failed: {str(payload)[:400]}")
    return payload.get("id", "")


def _permalink(media_id: str, token: str, version: str) -> str | None:
    try:
        response = requests.get(
            _graph_url(version, media_id, fields="permalink"),
            params={"access_token": token},
            timeout=60,
        )
        return (response.json() or {}).get("permalink")
    except Exception:  # noqa: BLE001 - cosmetic, never fail the post for it
        return None


def publish(mp4_path, captions: dict, cfg: dict) -> dict:
    ig_user_id, token, version = _credentials()
    container_id, upload_uri = _create_container(ig_user_id, token, version, captions)
    _upload_video(upload_uri, token, mp4_path)
    _wait_for_container(container_id, token, version, cfg)
    media_id = _publish(ig_user_id, token, version, container_id)
    if not media_id:
        raise RuntimeError("IG media_publish returned no media id")
    permalink = _permalink(media_id, token, version)
    return {
        "id": media_id,
        "url": permalink or f"https://www.instagram.com/reel/{media_id}/",
    }
