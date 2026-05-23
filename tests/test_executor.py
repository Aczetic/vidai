"""
tests/test_executor.py
Unit tests for edit_executor.py — mocks FFmpeg subprocess calls.
"""

import sys
import types
from pathlib import Path
from unittest.mock import MagicMock, patch, call

import pytest

# Stub ffmpeg-python
ffmpeg_stub = types.ModuleType("ffmpeg")
ffmpeg_stub.probe = MagicMock(return_value={"format": {"duration": "120.0"}, "streams": []})
ffmpeg_stub.Error = Exception
ffmpeg_stub.input = MagicMock()
sys.modules["ffmpeg"] = ffmpeg_stub

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from models import EditPlan, SilenceRange, VideoContext
from edit_executor import _invert_silences, _get_speed_for_segment, _fmt_srt_time


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_invert_silences_produces_correct_ranges():
    silences = [SilenceRange(start=10.0, end=15.0), SilenceRange(start=25.0, end=30.0)]
    keeps = _invert_silences(silences, duration=40.0, min_silence_dur=1.0)
    assert keeps[0] == (0.0, 10.0)
    assert keeps[1] == (15.0, 25.0)
    assert keeps[2] == (30.0, 40.0)


def test_get_speed_for_segment_applies_ramp():
    from models import SpeedRampOperation
    speed_op = SpeedRampOperation(type="speed_ramp", start=5.0, end=15.0, factor=1.5)
    # Segment mostly within ramp range
    speed = _get_speed_for_segment(6.0, 14.0, [speed_op])
    assert speed == 1.5


def test_get_speed_for_segment_no_ramp():
    from models import SpeedRampOperation
    speed_op = SpeedRampOperation(type="speed_ramp", start=50.0, end=60.0, factor=1.5)
    # Segment outside ramp range
    speed = _get_speed_for_segment(0.0, 10.0, [speed_op])
    assert speed == 1.0


def test_fmt_srt_time_zero():
    assert _fmt_srt_time(0.0) == "00:00:00,000"


def test_fmt_srt_time_complex():
    assert _fmt_srt_time(3725.5) == "01:02:05,500"


def test_execute_plan_simple_trim(tmp_path):
    """Test that a simple single-trim plan calls ffmpeg with correct -ss/-to flags."""
    from models import TrimOperation, EditPlan

    plan = EditPlan(
        operations=[TrimOperation(type="trim", start=5.0, end=30.0)],
        reasoning="Trim test",
    )

    with patch("edit_executor._ffmpeg_trim_simple") as mock_trim, \
         patch("edit_executor._get_duration", return_value=120.0):
        from edit_executor import execute_plan
        result = execute_plan(plan, "/fake/input.mp4", str(tmp_path / "output.mp4"))
        mock_trim.assert_called_once()
        args = mock_trim.call_args[0]
        assert args[2] == 5.0   # start
        assert args[3] == 30.0  # end
