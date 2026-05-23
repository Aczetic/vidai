"""
tests/test_analyzer.py
Unit tests for video_analyzer.py — mocks ffmpeg/Whisper/PySceneDetect.
"""

import sys
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Stub heavy dependencies so tests run without GPU/ffmpeg installed
# ---------------------------------------------------------------------------

# Stub ffmpeg-python
ffmpeg_stub = types.ModuleType("ffmpeg")
ffmpeg_stub.probe = MagicMock(return_value={
    "format": {"duration": "120.5"},
    "streams": [
        {"codec_type": "video", "avg_frame_rate": "30000/1001", "width": 1920, "height": 1080},
        {"codec_type": "audio"},
    ],
})
ffmpeg_stub.Error = Exception
ffmpeg_stub.input = MagicMock()
sys.modules["ffmpeg"] = ffmpeg_stub

# Stub whisper
whisper_stub = types.ModuleType("whisper")
whisper_stub.load_model = MagicMock(return_value=MagicMock(
    transcribe=MagicMock(return_value={
        "segments": [
            {"start": 0.0, "end": 5.0, "text": "Hello world"},
            {"start": 5.0, "end": 10.0, "text": "This is a test"},
        ]
    })
))
sys.modules["whisper"] = whisper_stub

# Stub scenedetect
sd_stub = types.ModuleType("scenedetect")
sd_stub.open_video = MagicMock(return_value=MagicMock())
sd_stub.SceneManager = MagicMock()
sys.modules["scenedetect"] = sd_stub
sys.modules["scenedetect.detectors"] = types.ModuleType("scenedetect.detectors")
sys.modules["scenedetect.detectors"].ContentDetector = MagicMock()

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

from video_analyzer import _get_metadata
from edit_executor import _invert_silences, _fmt_srt_time
from models import SilenceRange


def test_get_metadata_parses_fps():
    meta = _get_metadata("/fake/video.mp4")
    assert abs(meta["fps"] - 29.97) < 0.01
    assert meta["resolution"] == "1920x1080"
    assert meta["has_audio"] is True
    assert abs(meta["duration"] - 120.5) < 0.01


def test_invert_silences_basic():
    silences = [SilenceRange(start=5.0, end=8.0), SilenceRange(start=15.0, end=20.0)]
    keeps = _invert_silences(silences, duration=30.0, min_silence_dur=1.0)
    assert keeps[0] == (0.0, 5.0)
    assert keeps[1] == (8.0, 15.0)
    assert keeps[2] == (20.0, 30.0)


def test_invert_silences_filters_short():
    silences = [
        SilenceRange(start=5.0, end=5.5),   # 0.5s — below 1.0s threshold, should be kept
        SilenceRange(start=15.0, end=18.0),  # 3.0s — removed
    ]
    keeps = _invert_silences(silences, duration=30.0, min_silence_dur=1.0)
    # 5.0-5.5 is below threshold, not removed
    assert any(s == 0.0 for s, _ in keeps)
    assert any(e == 15.0 or e == 18.0 for _, e in keeps)


def test_invert_silences_no_silences():
    keeps = _invert_silences([], duration=60.0, min_silence_dur=1.0)
    assert keeps == [(0.0, 60.0)]


def test_fmt_srt_time():
    assert _fmt_srt_time(0.0) == "00:00:00,000"
    assert _fmt_srt_time(61.5) == "00:01:01,500"
    assert _fmt_srt_time(3661.25) == "01:01:01,250"
