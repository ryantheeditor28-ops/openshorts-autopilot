"""Persistent run state (data/state.json).

Tracks every processed source video so the pipeline never re-downloads,
re-clips or re-posts the same video. Written atomically; safe to commit
from CI (the workflow pushes it back with [skip ci]).
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import pathlib
import tempfile
from typing import Any

# Statuses a video can carry once seen by the pipeline. Every video that has
# an entry here is skipped on later runs regardless of status (to retry a
# video, delete its entry from state.json first).
STATUS_SEEN = {"published", "dry_run", "clipped", "post_failed", "failed"}


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


class State:
    def __init__(self, path: str | os.PathLike):
        self.path = pathlib.Path(path)
        self.data: dict[str, Any] = {"version": 1, "updated_at": None, "videos": {}}
        self._load()

    # -- io -----------------------------------------------------------------
    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                loaded = json.load(fh)
        except (json.JSONDecodeError, OSError):
            # Corrupt state must not brick the pipeline: start fresh but keep
            # the broken file beside the state for inspection.
            backup = self.path.with_suffix(".corrupt.json")
            try:
                os.replace(self.path, backup)
            except OSError:
                pass
            return
        if isinstance(loaded, dict) and isinstance(loaded.get("videos"), dict):
            self.data = loaded
        self.data.setdefault("version", 1)
        self.data.setdefault("videos", {})

    def save(self) -> None:
        self.data["updated_at"] = _now()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(
            prefix=self.path.name + ".", suffix=".tmp", dir=str(self.path.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self.data, fh, indent=2, ensure_ascii=False)
                fh.write("\n")
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    # -- queries ------------------------------------------------------------
    def is_processed(self, video_id: str) -> bool:
        return video_id in self.data["videos"]

    def get(self, video_id: str) -> dict | None:
        return self.data["videos"].get(video_id)

    def last_posted_at(self) -> str | None:
        """ISO-8601 UTC timestamp of the last successful publish, if any."""
        return self.data.get("last_posted_at")

    # -- mutations ----------------------------------------------------------
    def mark_video(self, video_id: str, **fields: Any) -> dict:
        entry = self.data["videos"].setdefault(
            video_id, {"video_id": video_id, "first_seen": _now(), "clips": []}
        )
        entry.update({k: v for k, v in fields.items() if v is not None})
        entry.setdefault("clips", [])
        return entry

    def set_status(self, video_id: str, status: str, error: str | None = None) -> None:
        entry = self.mark_video(video_id, processed_at=_now())
        entry["status"] = status
        entry["error"] = error

    def record_clip(self, video_id: str, clip: dict) -> None:
        entry = self.mark_video(video_id)
        entry["clips"].append(clip)

    def record_published(self, when: str | None = None) -> None:
        """Note when an upload last went out (drives the cadence gate)."""
        self.data["last_posted_at"] = when or _now()
