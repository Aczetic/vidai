"""
video_analyzer.py
Extracts everything the LLM needs to understand a video:
  - Duration, FPS, resolution, has_audio (ffprobe)
  - Transcript segments (Whisper)
  - Scene boundaries (PySceneDetect)
  - Per-second audio RMS levels (ffmpeg)
  - Silence ranges (ffmpeg silencedetect)
"""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import List

import ffmpeg
import whisper
from scenedetect import open_video, SceneManager
from scenedetect.detectors import ContentDetector

from config import WHISPER_MODEL, SILENCE_THRESHOLD_DB, SILENCE_MIN_DURATION, TEMP_DIR
from models import (
    AudioLevel,
    SceneSegment,
    SilenceRange,
    TranscriptSegment,
    VideoContext,
)


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def analyze_video(path: str) -> VideoContext:
    """Full analysis pipeline. Returns a VideoContext."""
    p = str(Path(path).resolve())
    print(f"  → ffprobe metadata")
    meta = _get_metadata(p)

    print(f"  → Whisper transcription ({WHISPER_MODEL})")
    transcript = get_transcript(p)

    print(f"  → PySceneDetect scene detection")
    scenes = detect_scenes(p)

    print(f"  → Audio RMS levels")
    audio_levels = get_audio_levels(p) if meta["has_audio"] else []

    print(f"  → Silence detection")
    silence_ranges = detect_silences(p, SILENCE_THRESHOLD_DB) if meta["has_audio"] else []

    return VideoContext(
        duration_seconds=meta["duration"],
        fps=meta["fps"],
        resolution=meta["resolution"],
        has_audio=meta["has_audio"],
        transcript=transcript,
        scenes=scenes,
        audio_levels=audio_levels,
        silence_ranges=silence_ranges,
    )


# ---------------------------------------------------------------------------
# ffprobe metadata
# ---------------------------------------------------------------------------

def _get_metadata(path: str) -> dict:
    probe = ffmpeg.probe(path)
    vs = next((s for s in probe["streams"] if s["codec_type"] == "video"), None)
    has_audio = any(s["codec_type"] == "audio" for s in probe["streams"])

    duration = float(probe["format"].get("duration", 0))
    fps = 25.0
    resolution = "unknown"

    if vs:
        # Parse FPS — stored as "30000/1001" fraction
        r_str = vs.get("avg_frame_rate", "25/1")
        num, den = (int(x) for x in r_str.split("/"))
        fps = round(num / den, 3) if den else 25.0
        w = vs.get("width", 0)
        h = vs.get("height", 0)
        resolution = f"{w}x{h}"

    return {"duration": duration, "fps": fps, "resolution": resolution, "has_audio": has_audio}


# ---------------------------------------------------------------------------
# Whisper transcription
# ---------------------------------------------------------------------------

def get_transcript(path: str) -> List[TranscriptSegment]:
    model = whisper.load_model(WHISPER_MODEL)
    result = model.transcribe(path, verbose=False)
    segments = []
    for seg in result.get("segments", []):
        segments.append(TranscriptSegment(
            start=float(seg["start"]),
            end=float(seg["end"]),
            text=seg["text"].strip(),
        ))
    return segments


# ---------------------------------------------------------------------------
# Scene detection
# ---------------------------------------------------------------------------

def detect_scenes(path: str) -> List[SceneSegment]:
    video = open_video(path)
    manager = SceneManager()
    manager.add_detector(ContentDetector(threshold=27.0))
    manager.detect_scenes(video, show_progress=False)
    raw = manager.get_scene_list()
    scenes = []
    for idx, (start_tc, end_tc) in enumerate(raw):
        scenes.append(SceneSegment(
            start=start_tc.get_seconds(),
            end=end_tc.get_seconds(),
            scene_index=idx,
        ))
    return scenes


# ---------------------------------------------------------------------------
# Audio RMS levels (per second)
# ---------------------------------------------------------------------------

def get_audio_levels(path: str) -> List[AudioLevel]:
    """Uses ffmpeg astats filter to compute RMS per second."""
    out_path = TEMP_DIR / "astats.json"
    try:
        (
            ffmpeg
            .input(path)
            .audio
            .filter("astats", metadata=1, reset=1, length=1)
            .filter("ametadata", mode="print", file=str(out_path))
            .output("pipe:", format="null")
            .run(capture_stdout=True, capture_stderr=True, quiet=True)
        )
    except ffmpeg.Error:
        pass

    levels: List[AudioLevel] = []
    if not out_path.exists():
        return levels

    t = 0.0
    with open(out_path) as f:
        for line in f:
            line = line.strip()
            # Lines look like: "lavfi.astats.Overall.RMS_level=-23.45"
            if "RMS_level" in line:
                try:
                    val = float(line.split("=")[1])
                    levels.append(AudioLevel(t=round(t, 2), rms=val))
                    t += 1.0
                except (ValueError, IndexError):
                    pass
    return levels


# ---------------------------------------------------------------------------
# Silence detection
# ---------------------------------------------------------------------------

def detect_silences(path: str, threshold_db: float = -30.0) -> List[SilenceRange]:
    """Uses ffmpeg silencedetect filter."""
    noise = f"{threshold_db}dB"
    duration = SILENCE_MIN_DURATION

    try:
        result = subprocess.run(
            [
                "ffmpeg", "-i", path,
                "-af", f"silencedetect=noise={noise}:duration={duration}",
                "-f", "null", "-",
            ],
            capture_output=True,
            text=True,
        )
        stderr = result.stderr
    except FileNotFoundError:
        print("  ⚠ ffmpeg not found — silence detection skipped")
        return []

    silences: List[SilenceRange] = []
    starts = re.findall(r"silence_start: ([\d.]+)", stderr)
    ends = re.findall(r"silence_end: ([\d.]+)", stderr)

    for s, e in zip(starts, ends):
        silences.append(SilenceRange(start=float(s), end=float(e)))

    return silences
