"""End-to-end pipeline tests with every external effect mocked.

Covers: the --dry-run flow (no publisher touched), the real posting flow
with isolated per-platform results, and the failure path.
"""
import json
from pathlib import Path

import pytest

from src import pipeline
from src.state import State

VIDEO = {
    "video_id": "vid_e2e",
    "url": "https://www.youtube.com/watch?v=vid_e2e",
    "title": "E2E test video",
    "duration": 600.0,
    "source": "test",
}

METADATA = {
    "shorts": [
        {"start": 10.0, "end": 45.0,
         "video_title_for_youtube_short": "Title one",
         "video_description_for_tiktok": "desc one",
         "video_description_for_instagram": "desc one",
         "viral_hook_text": "Hook one"},
        {"start": 100.0, "end": 140.0,
         "video_title_for_youtube_short": "Title two",
         "video_description_for_tiktok": "desc two",
         "video_description_for_instagram": "desc two",
         "viral_hook_text": "Hook two"},
    ],
    "transcript": {"language": "en", "segments": []},
}


@pytest.fixture
def e2e(tmp_path, monkeypatch):
    """Wire the pipeline to tmp paths and mock every external effect."""
    state_file = tmp_path / "data" / "state.json"
    work_root = tmp_path / "work"
    state_file.parent.mkdir(parents=True)
    monkeypatch.setenv("OSAP_STATE", str(state_file))
    monkeypatch.setenv("OSAP_WORKDIR", str(work_root))

    recorded = {"publisher_calls": [], "openshorts_calls": [], "normalized": []}

    # fetcher: always return our test video
    from src import fetcher
    monkeypatch.setattr(fetcher, "next_unprocessed", lambda cfg, st: dict(VIDEO))

    # vendor: no network
    from src import vendor
    monkeypatch.setattr(vendor, "ensure_vendor", lambda: tmp_path / "fake-vendor")

    # clipper.run_openshorts: fabricate OpenShorts output on disk
    def fake_run_openshorts(video, outdir, cfg, limit, vendor_dir, on_line=None):
        recorded["openshorts_calls"].append((video["video_id"], limit))
        outdir.mkdir(parents=True, exist_ok=True)
        (outdir / "e2e_video_metadata.json").write_text(
            json.dumps(METADATA), encoding="utf-8")
        ready = {}
        for i in (1, 2):
            name = f"subtitled_1_hooked_2_e2e_video_clip_{i}.mp4"
            (outdir / name).write_bytes(b"captioned-clip-%d" % i)
            ready[i - 1] = name
        return dict(METADATA), ready

    from src import clipper
    monkeypatch.setattr(clipper, "run_openshorts", fake_run_openshorts)

    # clipper.normalize: pretend ffmpeg worked
    def fake_normalize(src, dst, cfg, on_line=None):
        recorded["normalized"].append(src.name)
        Path(dst).write_bytes(b"normalized")
        return {"duration": 30.0, "width": 1080, "height": 1920,
                "path": Path(dst), "source_duration": 35.0, "trimmed": False}

    monkeypatch.setattr(clipper, "normalize", fake_normalize)

    # publishers: record calls, never touch the network
    def fake_publish_all(mp4, caps, cfg, platforms=None):
        recorded["publisher_calls"].append({"mp4": str(mp4), "caps": caps})
        return {
            "youtube": {"status": "published", "id": "yt-1",
                        "url": "https://youtube.com/shorts/yt-1"},
            "instagram": {"status": "failed", "error": "boom"},
        }

    monkeypatch.setattr(pipeline, "publish_all", fake_publish_all)
    return {"state_file": state_file, "work_root": work_root, "recorded": recorded}


def test_dry_run_never_publishes_and_consumes_video(e2e):
    rc = pipeline.run({"defaults": {"platforms": ["youtube", "instagram"],
                                    "hashtags": ["#shorts"]}},
                      limit=2, dry_run=True)
    assert rc == 0

    recorded = e2e["recorded"]
    assert recorded["publisher_calls"] == []          # <-- the core guarantee
    assert len(recorded["openshorts_calls"]) == 1
    assert recorded["openshorts_calls"][0][1] == 2    # clip target == limit
    assert len(recorded["normalized"]) == 2

    st = State(e2e["state_file"])
    entry = st.get("vid_e2e")
    assert entry["status"] == "dry_run"
    assert len(entry["clips"]) == 2
    clip = entry["clips"][0]
    assert clip["posts"]["youtube"]["status"] == "dry_run"
    assert clip["file_hash"].startswith("sha256:")
    assert clip["ai"]["youtube_title"].endswith("#Shorts")

    # working directory cleaned up
    assert not e2e["work_root"].exists() or not list(e2e["work_root"].iterdir())


def test_real_run_records_per_platform_results(e2e):
    rc = pipeline.run({"defaults": {"platforms": ["youtube", "instagram"]}},
                      limit=1, dry_run=False)
    assert rc == 0  # one platform published -> success even though IG failed

    st = State(e2e["state_file"])
    entry = st.get("vid_e2e")
    assert entry["status"] == "published"
    posts = entry["clips"][0]["posts"]
    assert posts["youtube"]["status"] == "published"
    assert posts["youtube"]["url"] == "https://youtube.com/shorts/yt-1"
    assert posts["instagram"]["status"] == "failed"
    assert "boom" in posts["instagram"]["error"]


def test_all_platforms_failing_marks_post_failed(e2e, monkeypatch):
    from src import pipeline as pl

    def all_fail(mp4, caps, cfg, platforms=None):
        return {"youtube": {"status": "failed", "error": "x"},
                "instagram": {"status": "failed", "error": "y"}}

    monkeypatch.setattr(pl, "publish_all", all_fail)
    rc = pipeline.run({"defaults": {"platforms": ["youtube", "instagram"]}},
                      limit=1, dry_run=False)
    assert rc == 1
    st = State(e2e["state_file"])
    assert st.get("vid_e2e")["status"] == "post_failed"


def test_clip_failure_marks_failed_and_returns_1(e2e, monkeypatch):
    from src import clipper

    def failing_run(*a, **k):
        raise clipper.ClipError("OpenShorts exited with code 1")

    monkeypatch.setattr(clipper, "run_openshorts", failing_run)
    rc = pipeline.run({"defaults": {"platforms": ["youtube"]}}, limit=1, dry_run=False)
    assert rc == 1
    st = State(e2e["state_file"])
    entry = st.get("vid_e2e")
    assert entry["status"] == "failed"
    assert "OpenShorts" in entry["error"]
    assert entry["clips"] == []


def test_no_new_video_is_exit_zero(e2e, monkeypatch):
    from src import fetcher
    monkeypatch.setattr(fetcher, "next_unprocessed", lambda cfg, st: None)
    rc = pipeline.run({"defaults": {}}, limit=1, dry_run=False)
    assert rc == 0
    assert not State(e2e["state_file"]).data["videos"]


def test_config_error_does_not_consume_a_video(e2e, monkeypatch):
    """Missing AI provider must fail BEFORE any video is marked in state."""
    from src import clipper

    def cfg_error(cfg, limit):
        raise clipper.ClipError("No AI provider configured")

    monkeypatch.setattr(clipper, "build_env", cfg_error)
    rc = pipeline.run({"defaults": {"platforms": ["youtube"]}}, limit=1, dry_run=False)
    assert rc == 1
    st = State(e2e["state_file"])
    assert not st.data["videos"]  # the video was never consumed
