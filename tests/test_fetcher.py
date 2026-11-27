"""Unit tests for source discovery and dedupe selection."""
import pytest

from src import fetcher
from src.state import State

ENTRIES = [
    {"id": "vid_a", "url": "https://www.youtube.com/watch?v=vid_a",
     "title": "Short one", "duration": 60},                # too short -> filtered
    {"id": "vid_b", "url": "https://www.youtube.com/watch?v=vid_b",
     "title": "Just right", "duration": 600},
    {"id": "vid_c", "title": "No url field", "duration": 900},  # url built from id
    {"id": "vid_d", "title": "Live now", "duration": 900,
     "live_status": "is_live"},                             # filtered
    {"id": "vid_e", "title": "Too long", "duration": 10_000},   # filtered
    {"id": "vid_f", "title": "Unknown duration", "duration": None},  # kept
]

CFG = {
    "defaults": {
        "min_video_duration": 120,
        "max_video_duration": 2700,
        "max_results_per_source": 30,
    },
    "sources": [{"name": "trend", "type": "trending", "query": "podcast clips",
                 "enabled": True}],
}


@pytest.fixture
def mock_extract(monkeypatch):
    calls = {}

    def fake(url, limit):
        calls["url"] = url
        calls["limit"] = limit
        return ENTRIES

    monkeypatch.setattr(fetcher, "_extract_flat", fake)
    return calls


def test_discover_filters_and_normalizes(mock_extract):
    candidates = fetcher.discover(CFG["sources"][0], CFG)
    ids = [c["video_id"] for c in candidates]
    assert "vid_a" not in ids and "vid_d" not in ids and "vid_e" not in ids
    assert ids == ["vid_b", "vid_c", "vid_f"]
    built = next(c for c in candidates if c["video_id"] == "vid_c")
    assert built["url"] == "https://www.youtube.com/watch?v=vid_c"


def test_trending_url_encodes_query_and_period(mock_extract):
    fetcher.discover(CFG["sources"][0], CFG)
    assert "search_query=" in mock_extract["url"]
    assert "CAMSAhAB" in mock_extract["url"]  # this-week + view-count filter
    assert mock_extract["limit"] == 30


def test_trending_requires_query():
    with pytest.raises(ValueError, match="needs a 'query'"):
        fetcher.discover({"name": "t", "type": "trending", "enabled": True}, CFG)


def test_month_period_uses_month_sp():
    url = fetcher._source_url({"type": "trending", "query": "x", "period": "month"},
                              CFG["defaults"])
    assert "CAMSAhABGgMQAw" in url


def test_exclude_keywords_filter_titles(monkeypatch):
    entries = [
        {"id": "m1", "title": "Song - Official Music Video", "duration": 300},
        {"id": "k1", "title": "Real Interview Episode", "duration": 600},
    ]
    cfg = {"defaults": {"exclude_keywords": ["official music video"]},
           "sources": [{"name": "t", "type": "trending", "query": "x"}]}
    monkeypatch.setattr(fetcher, "_extract_flat", lambda url, limit: entries)
    candidates = fetcher.discover(cfg["sources"][0], cfg)
    assert [c["video_id"] for c in candidates] == ["k1"]


def test_next_unprocessed_skips_seen(mock_extract, tmp_path):
    st = State(tmp_path / "state.json")
    st.mark_video("vid_b", status="published")
    video = fetcher.next_unprocessed(CFG, st)
    assert video["video_id"] == "vid_c"


def test_next_unprocessed_returns_none_when_all_seen(mock_extract, tmp_path):
    st = State(tmp_path / "state.json")
    for entry in ENTRIES:
        st.mark_video(entry["id"], status="published")
    assert fetcher.next_unprocessed(CFG, st) is None


def test_all_sources_failing_raises(tmp_path, monkeypatch):
    def boom(url, limit):
        raise RuntimeError("network down")

    monkeypatch.setattr(fetcher, "_extract_flat", boom)
    with pytest.raises(fetcher.FetchError, match="network down"):
        fetcher.next_unprocessed(CFG, State(tmp_path / "state.json"))


def test_disabled_source_is_skipped(tmp_path, monkeypatch):
    calls = []

    def fake(url, limit):
        calls.append(url)
        return []

    monkeypatch.setattr(fetcher, "_extract_flat", fake)
    cfg = {"defaults": CFG["defaults"],
           "sources": [{"name": "off", "type": "trending", "enabled": False}]}
    assert fetcher.next_unprocessed(cfg, State(tmp_path / "state.json")) is None
    assert calls == []
