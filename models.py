"""
Pydantic models for VideoContext and EditPlan.
These are the shared data contracts between all modules.
"""

from __future__ import annotations
from typing import List, Literal, Optional, Union
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# VideoContext models
# ---------------------------------------------------------------------------

class TranscriptSegment(BaseModel):
    start: float
    end: float
    text: str


class SceneSegment(BaseModel):
    start: float
    end: float
    scene_index: int


class AudioLevel(BaseModel):
    t: float
    rms: float


class SilenceRange(BaseModel):
    start: float
    end: float


class VideoContext(BaseModel):
    duration_seconds: float
    fps: float
    resolution: str                        # e.g. "1920x1080"
    has_audio: bool
    transcript: List[TranscriptSegment] = Field(default_factory=list)
    scenes: List[SceneSegment] = Field(default_factory=list)
    audio_levels: List[AudioLevel] = Field(default_factory=list)
    silence_ranges: List[SilenceRange] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# EditPlan operation models
# ---------------------------------------------------------------------------

class TrimOperation(BaseModel):
    type: Literal["trim"]
    start: float
    end: float


class CutSilencesOperation(BaseModel):
    type: Literal["cut_silences"]
    min_silence_duration: float = 1.0


class TransitionOperation(BaseModel):
    type: Literal["transition"]
    at_time: float
    transition_type: Literal["fade", "wipe", "zoom", "slide", "dissolve"] = "fade"
    duration: float = 0.5


class SpeedRampOperation(BaseModel):
    type: Literal["speed_ramp"]
    start: float
    end: float
    factor: float = 1.3


class AddCaptionsOperation(BaseModel):
    type: Literal["add_captions"]
    style: Literal["default", "bold", "minimal"] = "default"


class AddSfxOperation(BaseModel):
    type: Literal["add_sfx"]
    at_time: float
    sfx_query: str


class ExportXmlOperation(BaseModel):
    type: Literal["export_xml"]
    format: Literal["premiere", "resolve"] = "premiere"


Operation = Union[
    TrimOperation,
    CutSilencesOperation,
    TransitionOperation,
    SpeedRampOperation,
    AddCaptionsOperation,
    AddSfxOperation,
    ExportXmlOperation,
]


class EditPlan(BaseModel):
    operations: List[Operation] = Field(default_factory=list)
    reasoning: str = ""
