"""Unit tests for per-platform caption/title building."""
from src.captions import build_captions


def make_cfg(**overrides):
    defaults = {
        "hashtags": ["#shorts", "#viral"],
        "credit_source": True,
        **overrides,
    }
    return {"defaults": defaults}


CLIP = {
    "video_title_for_youtube_short": "This one trick changes everything",
    "video_description_for_tiktok": "TikTok oriented description",
    "video_description_for_instagram": "Instagram oriented description",
    "viral_hook_text": "POV: you found it 😳",
}
VIDEO = {"url": "https://www.youtube.com/watch?v=abc123", "title": "Original long title"}


def test_basic_structure():
    caps = build_captions(CLIP, VIDEO, make_cfg())
    assert caps["youtube_title"].endswith("#Shorts")
    assert "This one trick changes everything" in caps["youtube_title"]
    assert "#shorts" in caps["instagram_caption"]
    assert "#viral" in caps["instagram_caption"]
    assert caps["instagram_caption"].startswith("POV: you found it 😳")
    assert "Instagram oriented description" in caps["instagram_caption"]
    assert "Source: https://www.youtube.com/watch?v=abc123" in caps["facebook_description"]


def test_youtube_title_never_exceeds_100():
    clip = dict(CLIP, video_title_for_youtube_short="x" * 200)
    caps = build_captions(clip, VIDEO, make_cfg())
    assert len(caps["youtube_title"]) <= 100
    assert caps["youtube_title"].endswith(" #Shorts")


def test_fallbacks_when_ai_fields_missing():
    caps = build_captions({}, VIDEO, make_cfg())
    assert caps["youtube_title"]  # falls back to the video title
    assert caps["instagram_caption"]  # never empty
    assert caps["facebook_description"]


def test_credit_can_be_disabled():
    caps = build_captions(CLIP, VIDEO, make_cfg(credit_source=False))
    assert "Source:" not in caps["facebook_description"]
    assert "Source:" not in caps["youtube_description"]


def test_instagram_caption_truncated_to_2200():
    clip = dict(CLIP, video_description_for_instagram="y" * 5000)
    caps = build_captions(clip, VIDEO, make_cfg())
    assert len(caps["instagram_caption"]) <= 2200


def test_hook_precedes_description():
    caps = build_captions(CLIP, VIDEO, make_cfg())
    hook_pos = caps["instagram_caption"].find("POV")
    desc_pos = caps["instagram_caption"].find("Instagram oriented")
    assert -1 < hook_pos < desc_pos
