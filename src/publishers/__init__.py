"""Multi-platform publishing with per-platform isolation.

One platform failing (bad token, rate limit, outage) never prevents the
others from posting: every publisher runs inside its own try/except and the
result is recorded per platform in state.json.
"""
from __future__ import annotations

import importlib
import logging
import os

log = logging.getLogger("publishers")

KNOWN_PLATFORMS = ("youtube", "instagram", "facebook")


class PublishSkip(Exception):
    """Raised when a platform is not configured / intentionally skipped."""


def _configured_platforms() -> list[str]:
    return [p for p in KNOWN_PLATFORMS if os.environ.get(f"OSAP_ENABLE_{p.upper()}", "1") != "0"]


def publish_all(mp4_path, captions: dict, cfg: dict, platforms: list[str] | None = None) -> dict:
    """Post one clip to every requested platform. Returns {name: result} with
    result.status in {"published", "skipped", "failed"}."""
    wanted = platforms or cfg.get("defaults", {}).get("platforms") or list(KNOWN_PLATFORMS)
    enabled = set(_configured_platforms())
    results: dict[str, dict] = {}
    for name in wanted:
        if name not in KNOWN_PLATFORMS:
            results[name] = {"status": "skipped", "reason": f"unknown platform '{name}'"}
            continue
        if name not in enabled:
            results[name] = {"status": "skipped", "reason": "disabled via OSAP_ENABLE_" + name.upper()}
            continue
        try:
            module = importlib.import_module(f".{name}", __name__)
            info = module.publish(mp4_path, captions, cfg)
            results[name] = {"status": "published", **info}
            log.info("[%s] published: %s", name, info.get("url", info.get("id")))
        except PublishSkip as exc:
            log.warning("[%s] skipped: %s", name, exc)
            results[name] = {"status": "skipped", "reason": str(exc)}
        except Exception as exc:  # noqa: BLE001 - isolation is the whole point
            log.error("[%s] FAILED: %s: %s", name, type(exc).__name__, exc)
            results[name] = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}
    return results
