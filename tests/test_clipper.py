"""Unit tests for the OpenShorts runner helpers (env, output collection)."""
import json

import pytest

from src import clipper


@pytest.fixture
def gemini_env(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    return None


CFG = {
    "defaults": {"max_source_minutes": 20},
    "pipeline": {"whisper_model": "small", "whisper_device": "cpu",
                 "whisper_compute": "int8"},
}


def test_build_env_pins_cpu_and_clip_count(gemini_env):
    env = clipper.build_env(CFG, limit=1)
    assert env["CLIP_TARGET_MIN"] == "1"
    assert env["CLIP_TARGET_MAX"] == "1"
    assert env["WHISPER_DEVICE"] == "cpu"
    assert env["FFMPEG_ENCODER"] == "x264"
    assert env["SOURCE_CAP_MINUTES"] == "20"
    assert env["GEMINI_API_KEY"] == "test-key"
    assert "PROXY_URL" not in env


def test_build_env_limit_maps_to_clip_targets(gemini_env):
    env = clipper.build_env(CFG, limit=3)
    assert env["CLIP_TARGET_MIN"] == "3"
    assert env["CLIP_TARGET_MAX"] == "3"


def test_build_env_requires_ai_provider(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    with pytest.raises(clipper.ClipError, match="GEMINI_API_KEY"):
        clipper.build_env(CFG, limit=1)


def test_build_env_passes_cookies_and_proxy(gemini_env, monkeypatch):
    monkeypatch.setenv("YOUTUBE_COOKIES", "# Netscape HTTP Cookie File\n...")
    monkeypatch.setenv("PROXY_URL", "http://user:pass@proxy:8000")
    env = clipper.build_env(CFG, limit=1)
    assert env["YOUTUBE_COOKIES"].startswith("# Netscape")
    assert env["PROXY_URL"].endswith(":8000")


def test_collect_clips_best_first(tmp_path):
    for name in ("video_clip_3.mp4", "video_clip_1.mp4", "video_clip_2.mp4", "temp.mp4"):
        (tmp_path / name).write_bytes(b"x")
    clips = clipper.collect_clips(tmp_path)
    assert [c.stem for c in clips] == [
        "video_clip_1", "video_clip_2", "video_clip_3"
    ]


def test_collect_clips_excludes_intermediates(tmp_path):
    for name in ("subtitled_1_hooked_2_v_clip_01.mp4", "temp_v_clip_2.mp4",
                 "wm_v_clip_1.mp4", "v_clip_1.mp4"):
        (tmp_path / name).write_bytes(b"x")
    clips = clipper.collect_clips(tmp_path)
    assert [c.name for c in clips] == ["v_clip_1.mp4"]


def test_collect_clips_prefers_clip_ready_announcements(tmp_path):
    # The captioned/hooked deliverable announced by main.py wins over the
    # clean reframe files, and ordering follows the clip index.
    deliverables = {0: "subtitled_11_hooked_12_a_clip_01.mp4",
                    1: "subtitled_21_hooked_22_b_clip_02.mp4"}
    for name in list(deliverables.values()) + ["a_clip_1.mp4", "b_clip_2.mp4"]:
        (tmp_path / name).write_bytes(b"x")
    clips = clipper.collect_clips(tmp_path, deliverables)
    assert [c.name for c in clips] == [
        "subtitled_11_hooked_12_a_clip_01.mp4",
        "subtitled_21_hooked_22_b_clip_02.mp4",
    ]


def test_collect_clips_falls_back_when_ready_missing(tmp_path):
    deliverables = {0: "gone.mp4"}
    (tmp_path / "v_clip_1.mp4").write_bytes(b"x")
    clips = clipper.collect_clips(tmp_path, deliverables)
    assert [c.name for c in clips] == ["v_clip_1.mp4"]


def test_clip_ready_regex():
    m = clipper.CLIP_READY_RE.match("CLIP_READY 0 subtitled_1_a_clip_01.mp4")
    assert m and m.group(1) == "0" and m.group(2) == "subtitled_1_a_clip_01.mp4"


def test_find_metadata_parses_json(tmp_path):
    (tmp_path / "some video_metadata.json").write_text(
        json.dumps({"shorts": [{"start": 1.0, "end": 30.0}]}), encoding="utf-8"
    )
    meta = clipper.find_metadata(tmp_path)
    assert meta["shorts"][0]["end"] == 30.0


def test_find_metadata_missing(tmp_path):
    assert clipper.find_metadata(tmp_path) is None
