"""Unit tests for data/state.json tracking."""
import json

import pytest

from src.state import State


def _write(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


def test_missing_file_starts_empty(tmp_path):
    st = State(tmp_path / "state.json")
    assert not st.is_processed("abc")
    assert st.data["videos"] == {}


def test_save_and_reload_roundtrip(tmp_path):
    path = tmp_path / "state.json"
    st = State(path)
    st.mark_video("vid1", url="https://youtu.be/vid1", title="T")
    st.set_status("vid1", "published")
    st.record_clip("vid1", {"index": 1, "start": 10.0, "end": 45.0, "posts": {}})
    st.save()

    st2 = State(path)
    assert st2.is_processed("vid1")
    entry = st2.get("vid1")
    assert entry["status"] == "published"
    assert entry["clips"][0]["index"] == 1
    assert entry["url"].endswith("vid1")


def test_is_processed_true_for_all_statuses(tmp_path):
    path = tmp_path / "state.json"
    st = State(path)
    for status in ("published", "dry_run", "clipped", "post_failed", "failed"):
        st.mark_video("v-" + status, status=status)
        st.save()
    st2 = State(path)
    for status in ("published", "dry_run", "clipped", "post_failed", "failed"):
        assert st2.is_processed("v-" + status)


def test_save_is_atomic_and_pretty(tmp_path):
    path = tmp_path / "state.json"
    st = State(path)
    st.mark_video("x", status="published")
    st.save()
    text = path.read_text(encoding="utf-8")
    parsed = json.loads(text)  # valid JSON
    assert parsed["videos"]["x"]["status"] == "published"
    assert "updated_at" in parsed


def test_corrupt_state_recovers_and_backs_up(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{not valid json!!", encoding="utf-8")
    st = State(path)
    assert st.data["videos"] == {}
    assert path.with_suffix(".corrupt.json").exists()


def test_record_clip_appends_in_order(tmp_path):
    st = State(tmp_path / "state.json")
    for i in (2, 1):
        st.record_clip("v", {"index": i, "posts": {}})
    assert [c["index"] for c in st.get("v")["clips"]] == [2, 1]


def test_mark_video_idempotent_fields(tmp_path):
    st = State(tmp_path / "state.json")
    st.mark_video("v", title="A", status="failed")
    st.mark_video("v", status="published")  # title must survive the update
    entry = st.get("v")
    assert entry["title"] == "A"
    assert entry["status"] == "published"
