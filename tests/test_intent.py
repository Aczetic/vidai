"""
tests/test_intent.py
Unit tests for intent_engine.py — mocks the LLM call.
"""

import sys
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from models import VideoContext, EditPlan


# ---------------------------------------------------------------------------
# Mock LLM response
# ---------------------------------------------------------------------------

MOCK_PLAN_JSON = """{
  "operations": [
    {"type": "cut_silences", "min_silence_duration": 1.5},
    {"type": "transition", "at_time": 10.0, "transition_type": "fade", "duration": 0.5}
  ],
  "reasoning": "I removed silences and added a fade at 10s."
}"""


def _make_context() -> VideoContext:
    return VideoContext(
        duration_seconds=60.0,
        fps=30.0,
        resolution="1920x1080",
        has_audio=True,
        transcript=[],
        scenes=[],
        audio_levels=[],
        silence_ranges=[],
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_parse_instruction_openai(monkeypatch):
    """Test that openai path returns a validated EditPlan."""
    import os
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")

    mock_response = MagicMock()
    mock_response.choices[0].message.content = MOCK_PLAN_JSON

    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = mock_response

    with patch("intent_engine._call_openai", return_value={"operations": [
        {"type": "cut_silences", "min_silence_duration": 1.5},
        {"type": "transition", "at_time": 10.0, "transition_type": "fade", "duration": 0.5},
    ], "reasoning": "I removed silences and added a fade at 10s."}):
        from intent_engine import parse_instruction
        ctx = _make_context()
        plan = parse_instruction("tighten it up", ctx)

        assert isinstance(plan, EditPlan)
        assert len(plan.operations) == 2
        assert plan.operations[0].type == "cut_silences"
        assert plan.operations[1].type == "transition"
        assert "silences" in plan.reasoning.lower()


def test_edit_plan_validates_operations():
    """Test Pydantic model validates operations correctly."""
    plan = EditPlan.model_validate({
        "operations": [
            {"type": "trim", "start": 0.0, "end": 30.0},
            {"type": "speed_ramp", "start": 10.0, "end": 20.0, "factor": 1.5},
            {"type": "add_captions", "style": "bold"},
        ],
        "reasoning": "Test plan",
    })
    assert plan.operations[0].type == "trim"
    assert plan.operations[1].factor == 1.5
    assert plan.operations[2].style == "bold"


def test_edit_plan_rejects_invalid_transition():
    """Test that an invalid transition type is caught."""
    with pytest.raises(Exception):
        EditPlan.model_validate({
            "operations": [
                {"type": "transition", "at_time": 5.0, "transition_type": "invalid_type", "duration": 0.5}
            ],
            "reasoning": "test",
        })
