"""Publisher tests: fully mocked HTTP, plus failure isolation in publish_all."""
import sys
import types

import pytest

from src.publishers import PublishSkip, publish_all


class FakeResponse:
    def __init__(self, status_code=200, payload=None, headers=None, text=""):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.headers = headers or {}
        self.text = text or str(self._payload)
        self.content = b"x" if (payload is not None or text) else b""

    def json(self):
        return self._payload


# ---------------------------------------------------------------------------
# YouTube
# ---------------------------------------------------------------------------

def test_youtube_publish_happy_path(monkeypatch, tmp_path):
    import src.publishers.youtube as yt

    yt._access_cache.update({"token": None, "expires": 0.0})
    calls = []

    def fake_post(url, **kw):
        calls.append(("POST", url, kw))
        if "oauth2.googleapis.com/token" in url:
            return FakeResponse(200, {"access_token": "at-1", "expires_in": 3600})
        return FakeResponse(201, {}, headers={"Location": "https://upload.session/1"})

    def fake_put(url, **kw):
        calls.append(("PUT", url, kw))
        return FakeResponse(200, {"id": "vid123"})

    monkeypatch.setattr(yt.requests, "post", fake_post)
    monkeypatch.setattr(yt.requests, "put", fake_put)
    monkeypatch.setattr(yt, "_credentials", lambda: ("cid", "csecret", "rtok"))

    mp4 = tmp_path / "clip.mp4"
    mp4.write_bytes(b"video")
    caps = {"youtube_title": "Hi #Shorts", "youtube_description": "desc #shorts"}

    result = yt.publish(mp4, caps, {"defaults": {}})

    assert result["id"] == "vid123"
    assert result["url"] == "https://www.youtube.com/shorts/vid123"
    kinds = [c[0] for c in calls]
    assert kinds == ["POST", "POST", "PUT"]  # token, init, upload
    init_kw = calls[1][2]
    assert init_kw["params"]["uploadType"] == "resumable"
    assert "Location" in init_kw["headers"] or calls[2][1] == "https://upload.session/1"


def test_youtube_init_error_raises(monkeypatch, tmp_path):
    import src.publishers.youtube as yt

    # Pretend a valid access token is already cached so the init call itself fails.
    yt._access_cache.update({"token": "preset-token", "expires": float("inf")})
    monkeypatch.setattr(yt.requests, "post",
                        lambda *a, **k: FakeResponse(403, {"error": "quota"}))
    monkeypatch.setattr(yt, "_credentials", lambda: ("cid", "csecret", "rtok"))
    mp4 = tmp_path / "clip.mp4"
    mp4.write_bytes(b"v")
    with pytest.raises(RuntimeError, match="init failed"):
        yt.publish(mp4, {"youtube_title": "t", "youtube_description": "d"},
                   {"defaults": {}})


def test_youtube_skip_without_secrets(monkeypatch, tmp_path):
    import src.publishers.youtube as yt

    for name in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(PublishSkip):
        yt.publish(tmp_path / "c.mp4", {}, {})


# ---------------------------------------------------------------------------
# Instagram
# ---------------------------------------------------------------------------

class FakeTime:
    def __init__(self):
        self.t = 1000.0

    def time(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


def test_instagram_publish_happy_path(monkeypatch, tmp_path):
    import src.publishers.instagram as ig

    fake_time = FakeTime()
    monkeypatch.setattr(ig, "time", fake_time)

    statuses = iter(["IN_PROGRESS", "IN_PROGRESS", "FINISHED"])
    posts = []

    def fake_post(url, **kw):
        posts.append(url)
        if url.endswith("/media"):
            return FakeResponse(200, {"id": "cont1", "uri": "https://rupload/cont1"})
        if "rupload" in url:
            return FakeResponse(200, {"success": True})
        if url.endswith("/media_publish"):
            return FakeResponse(200, {"id": "media1"})
        return FakeResponse(400, {"error": "unexpected"})

    def fake_get(url, **kw):
        return FakeResponse(200, {"status_code": next(statuses), "status": "ok"})

    monkeypatch.setattr(ig.requests, "post", fake_post)
    monkeypatch.setattr(ig.requests, "get", fake_get)
    monkeypatch.setattr(ig, "_permalink", lambda *a, **k: "/reel/abc/")
    monkeypatch.setattr(ig, "_credentials",
                        lambda: ("ig123", "token", "v21.0"))

    mp4 = tmp_path / "clip.mp4"
    mp4.write_bytes(b"v")
    result = ig.publish(mp4, {"instagram_caption": "cap"}, {"pipeline": {}})

    assert result["id"] == "media1"
    assert result["url"].endswith("/reel/abc/")
    assert posts[0].endswith("ig123/media")          # container
    assert "rupload" in posts[1]                      # resumable upload
    assert posts[2].endswith("ig123/media_publish")   # publish


def test_instagram_container_error_raises(monkeypatch, tmp_path):
    import src.publishers.instagram as ig

    monkeypatch.setattr(ig.requests, "post",
                        lambda *a, **k: FakeResponse(400, {"error": {"message": "bad"}}))
    monkeypatch.setattr(ig, "_credentials", lambda: ("ig", "tok", "v21.0"))
    with pytest.raises(RuntimeError, match="container creation failed"):
        ig._create_container("ig", "tok", "v21.0", {"instagram_caption": "x"})


def test_instagram_skip_without_secrets(monkeypatch, tmp_path):
    import src.publishers.instagram as ig

    monkeypatch.delenv("IG_USER_ID", raising=False)
    monkeypatch.delenv("META_ACCESS_TOKEN", raising=False)
    with pytest.raises(PublishSkip):
        ig.publish(tmp_path / "c.mp4", {}, {})


# ---------------------------------------------------------------------------
# Facebook
# ---------------------------------------------------------------------------

def test_facebook_publish_happy_path(monkeypatch, tmp_path):
    import src.publishers.facebook as fb

    posts = []

    def fake_post(url, **kw):
        posts.append((url, kw.get("data") or {}))
        if url.endswith("/video_reels") and kw["data"].get("upload_phase") == "START":
            return FakeResponse(200, {"video_id": "fbvid1"})
        if "rupload" in url:
            return FakeResponse(200, {"success": True})
        if url.endswith("/video_reels") and kw["data"].get("upload_phase") == "FINISH":
            return FakeResponse(200, {"success": True})
        return FakeResponse(400, {"error": "unexpected"})

    monkeypatch.setattr(fb.requests, "post", fake_post)
    monkeypatch.setattr(fb, "_permalink", lambda *a, **k: "/reel/xyz_123")
    monkeypatch.setattr(fb, "_credentials", lambda: ("page1", "tok", "v21.0"))

    mp4 = tmp_path / "clip.mp4"
    mp4.write_bytes(b"v")
    result = fb.publish(mp4, {"facebook_description": "d"}, {})

    assert result["id"] == "fbvid1"
    assert result["url"] == "https://www.facebook.com/reel/xyz_123"
    phases = [data.get("upload_phase") for url, data in posts if url.endswith("video_reels")]
    assert phases == ["START", "FINISH"]
    assert any("rupload" in url for url, _ in posts)


def test_facebook_skip_without_secrets(monkeypatch, tmp_path):
    import src.publishers.facebook as fb

    monkeypatch.delenv("FB_PAGE_ID", raising=False)
    monkeypatch.delenv("FB_PAGE_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("META_ACCESS_TOKEN", raising=False)
    with pytest.raises(PublishSkip):
        fb.publish(tmp_path / "c.mp4", {}, {})


# ---------------------------------------------------------------------------
# Isolation in publish_all
# ---------------------------------------------------------------------------

def _install_fake_module(monkeypatch, name, publish):
    module = types.ModuleType(f"src.publishers.{name}")
    module.publish = publish
    monkeypatch.setitem(sys.modules, f"src.publishers.{name}", module)


def test_publish_all_isolates_failures(monkeypatch, tmp_path):
    def ok_publish(mp4, caps, cfg):
        return {"id": "1", "url": "https://ok"}

    def broken_publish(mp4, caps, cfg):
        raise RuntimeError("boom")

    def skip_publish(mp4, caps, cfg):
        raise PublishSkip("not configured")

    _install_fake_module(monkeypatch, "youtube", ok_publish)
    _install_fake_module(monkeypatch, "instagram", broken_publish)
    _install_fake_module(monkeypatch, "facebook", skip_publish)

    results = publish_all(tmp_path / "c.mp4", {}, {"defaults": {"platforms":
                          ["youtube", "instagram", "facebook"]}})

    assert results["youtube"]["status"] == "published"
    assert results["instagram"]["status"] == "failed"
    assert "boom" in results["instagram"]["error"]
    assert results["facebook"]["status"] == "skipped"


def test_publish_all_unknown_platform_skipped(monkeypatch, tmp_path):
    results = publish_all(tmp_path / "c.mp4", {},
                          {"defaults": {"platforms": ["twitter"]}})
    assert results["twitter"]["status"] == "skipped"


def test_publish_all_respects_env_disable(monkeypatch, tmp_path):
    monkeypatch.setenv("OSAP_ENABLE_YOUTUBE", "0")
    _install_fake_module(monkeypatch, "youtube", lambda *a: {"id": "1"})
    results = publish_all(tmp_path / "c.mp4", {},
                          {"defaults": {"platforms": ["youtube"]}})
    assert results["youtube"]["status"] == "skipped"
