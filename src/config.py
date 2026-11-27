"""Configuration loading: config/sources.yaml merged over safe defaults.

Secrets never live here -- they come from environment variables (GitHub
Secrets on Actions, a local .env file when python-dotenv finds one).
"""
from __future__ import annotations

import copy
import os
import pathlib
from typing import Any

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = ROOT / "config" / "sources.yaml"

DEFAULTS: dict[str, Any] = {
    "defaults": {
        "min_video_duration": 120,
        # Generous ceiling: very long videos are fine -- OpenShorts cuts the
        # download to max_source_minutes before processing (disk/time guard).
        "max_video_duration": 14400,
        "max_source_minutes": 20,
        "max_results_per_source": 30,
        "region": "US",
        "credit_source": True,
        "hashtags": ["#shorts", "#viral", "#fyp"],
        "platforms": ["youtube", "instagram", "facebook"],
        "youtube_privacy": "public",
        "youtube_category_id": "22",
    },
    "pipeline": {
        "whisper_model": "small",
        "whisper_device": "cpu",
        "whisper_compute": "int8",
        "clip_min_seconds": 15,
        "clip_max_seconds": 59,
        "output_width": 1080,
        "output_height": 1920,
        "poll_timeout_seconds": 600,
        "poll_interval_seconds": 10,
    },
    "sources": [],
}


def _deep_merge(base: dict, override: dict) -> dict:
    """Return a new dict where keys from override replace/merge into base."""
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def load_config(path: str | os.PathLike | None = None) -> dict:
    """Load config, merging the YAML file over DEFAULTS. Never raises on a
    missing file (returns pure defaults) so the CLI can always start."""
    cfg_path = pathlib.Path(path) if path else DEFAULT_CONFIG_PATH
    data: dict = {}
    if cfg_path.exists():
        with open(cfg_path, "r", encoding="utf-8") as fh:
            loaded = yaml.safe_load(fh) or {}
        if not isinstance(loaded, dict):
            raise ValueError(f"{cfg_path} must contain a YAML mapping")
        data = loaded
    return _deep_merge(DEFAULTS, data)


def state_path(cfg: dict) -> pathlib.Path:
    return pathlib.Path(os.environ.get("OSAP_STATE") or (ROOT / "data" / "state.json"))


def workdir(cfg: dict) -> pathlib.Path:
    return pathlib.Path(os.environ.get("OSAP_WORKDIR") or (ROOT / "work"))


def enabled_sources(cfg: dict) -> list[dict]:
    return [s for s in cfg.get("sources", []) if s.get("enabled", True)]
