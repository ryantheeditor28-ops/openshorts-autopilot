"""Unit tests for clipper.probe/normalize with mocked ffprobe/ffmpeg."""
import json
from types import SimpleNamespace

import pytest

from src import clipper


def _probe_payload(duration, width=1080, height=1920, audio=True):
    streams = [{
        "codec_type": "video", "codec_name": "h264",
        "width": width, "height": height, "duration": str(duration),
    }]
    if audio:
        streams.append({"codec_type": "audio", "codec_name": "aac",
                        "channels": 2, "sample_rate": "44100"})
    return {"format": {"duration": str(duration)}, "streams": streams}


class FakeRunner:
    """Stands in for clipper._run: answers ffprobe with canned JSON and
    records every ffmpeg invocation."""

    def __init__(self, probe_payload):
        self.probe_payload = probe_payload
        self.ffmpeg_cmds = []
        self.probe_calls = 0

    def __call__(self, cmd):
        if cmd[0] == "ffprobe":
            self.probe_calls += 1
            # After a successful normalize, report the same (normalized) file.
            return subprocess_result(0, json.dumps(self.probe_payload))
        self.ffmpeg_cmds.append(list(cmd))
        return subprocess_result(0, "")


def subprocess_result(code, stdout, stderr=""):
    return SimpleNamespace(returncode=code, stdout=stdout, stderr=stderr)


CFG = {
    "pipeline": {
        "clip_min_seconds": 15,
        "clip_max_seconds": 59,
        "output_width": 1080,
        "output_height": 1920,
    }
}


def test_normalize_passes_through_when_within_bounds(tmp_path, monkeypatch):
    src = tmp_path / "in.mp4"
    dst = tmp_path / "out.mp4"
    src.write_bytes(b"fake")
    fake = FakeRunner(_probe_payload(40.0))
    monkeypatch.setattr(clipper, "_run", fake)

    result = clipper.normalize(src, dst, CFG)

    assert result is not None
    assert result["trimmed"] is False
    assert len(fake.ffmpeg_cmds) == 1
    cmd = fake.ffmpeg_cmds[0]
    # duration passes through untrimmed
    assert "-t" in cmd and cmd[cmd.index("-t") + 1].startswith("40.0")


def test_normalize_trims_over_59s(tmp_path, monkeypatch):
    src = tmp_path / "in.mp4"
    dst = tmp_path / "out.mp4"
    src.write_bytes(b"fake")
    fake = FakeRunner(_probe_payload(70.0))
    monkeypatch.setattr(clipper, "_run", fake)

    result = clipper.normalize(src, dst, CFG)

    assert result["trimmed"] is True
    cmd = fake.ffmpeg_cmds[0]
    assert cmd[cmd.index("-t") + 1].startswith("59.0")


def test_normalize_drops_too_short(tmp_path, monkeypatch):
    src = tmp_path / "in.mp4"
    dst = tmp_path / "out.mp4"
    src.write_bytes(b"fake")
    fake = FakeRunner(_probe_payload(5.0))
    monkeypatch.setattr(clipper, "_run", fake)

    assert clipper.normalize(src, dst, CFG) is None
    assert fake.ffmpeg_cmds == []  # no encode wasted


def test_normalize_enforces_faststart_h264_aac(tmp_path, monkeypatch):
    src = tmp_path / "in.mp4"
    dst = tmp_path / "out.mp4"
    src.write_bytes(b"fake")
    fake = FakeRunner(_probe_payload(30.0))
    monkeypatch.setattr(clipper, "_run", fake)

    clipper.normalize(src, dst, CFG)
    cmd = " ".join(fake.ffmpeg_cmds[0])
    assert "+faststart" in cmd
    assert "libx264" in cmd
    assert "-pix_fmt" in cmd and "yuv420p" in cmd
    assert "aac" in cmd
    assert "-ac" in cmd and "2" in cmd  # stereo
    assert "1080:1920" in cmd  # vertical canvas


def test_normalize_raises_on_ffprobe_failure(tmp_path, monkeypatch):
    src = tmp_path / "in.mp4"
    src.write_bytes(b"fake")
    monkeypatch.setattr(
        clipper, "_run", lambda cmd: subprocess_result(1, "", "Invalid data")
    )
    with pytest.raises(clipper.ClipError):
        clipper.probe(src)


def test_normalize_raises_when_output_wrong_size(tmp_path, monkeypatch):
    src = tmp_path / "in.mp4"
    dst = tmp_path / "out.mp4"
    src.write_bytes(b"fake")
    # Second probe (post-encode) reports a wrong size.
    payloads = [_probe_payload(30.0), _probe_payload(30.0, width=640, height=360)]
    fake = FakeRunner(None)

    def runner(cmd):
        if cmd[0] == "ffprobe":
            return subprocess_result(0, json.dumps(payloads.pop(0)))
        fake.ffmpeg_cmds.append(list(cmd))
        return subprocess_result(0, "")

    monkeypatch.setattr(clipper, "_run", runner)
    with pytest.raises(clipper.ClipError, match="failed validation"):
        clipper.normalize(src, dst, CFG)
