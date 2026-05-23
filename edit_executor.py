"""
edit_executor.py
Takes an EditPlan and executes it via FFmpeg.

Strategy:
  1. Resolve all trim/cut_silences ranges into a final list of "keep" segments
  2. Apply per-segment filters (speed_ramp)
  3. Concat segments with xfade transitions
  4. Overlay captions (SRT burned in) and SFX
  5. Final encode to output path
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path
from typing import List, Tuple

from config import TEMP_DIR
from models import (
    AddCaptionsOperation,
    AddSfxOperation,
    CutSilencesOperation,
    EditPlan,
    ExportXmlOperation,
    SilenceRange,
    SpeedRampOperation,
    TransitionOperation,
    TrimOperation,
    VideoContext,
)

# Mapping from our transition names → xfade filter names
_XFADE_MAP = {
    "fade": "fade",
    "wipe": "wipeleft",
    "zoom": "zoominA",
    "slide": "slideleft",
    "dissolve": "fadeblack",
}


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def execute_plan(plan: EditPlan, input_path: str, output_path: str, context: VideoContext | None = None) -> str:
    """
    Execute an EditPlan against input_path and write the result to output_path.
    Returns the output path on success.
    """
    input_path = str(Path(input_path).resolve())
    output_path = str(Path(output_path).resolve())

    ops = plan.operations

    # ------------------------------------------------------------------ #
    # Step 1: Collect keep-segments from trim / cut_silences operations    #
    # ------------------------------------------------------------------ #
    trim_ops: List[TrimOperation] = [o for o in ops if o.type == "trim"]
    cut_silence_ops: List[CutSilencesOperation] = [o for o in ops if o.type == "cut_silences"]

    # Determine video duration from context or ffprobe
    duration = _get_duration(input_path)

    if trim_ops:
        # Use explicit trim ranges
        keep_segments: List[Tuple[float, float]] = [(op.start, op.end) for op in trim_ops]
    elif cut_silence_ops and context and context.silence_ranges:
        min_dur = cut_silence_ops[0].min_silence_duration
        keep_segments = _invert_silences(context.silence_ranges, duration, min_dur)
    else:
        # No trimming — treat the whole video as one segment
        keep_segments = [(0.0, duration)]

    # ------------------------------------------------------------------ #
    # Step 2: Collect per-segment speed ramps                              #
    # ------------------------------------------------------------------ #
    speed_ops: List[SpeedRampOperation] = [o for o in ops if o.type == "speed_ramp"]

    # ------------------------------------------------------------------ #
    # Step 3: Collect transitions                                           #
    # ------------------------------------------------------------------ #
    transition_ops: List[TransitionOperation] = [o for o in ops if o.type == "transition"]

    # ------------------------------------------------------------------ #
    # Step 4: Caption / SFX                                                #
    # ------------------------------------------------------------------ #
    caption_op: AddCaptionsOperation | None = next(
        (o for o in ops if o.type == "add_captions"), None
    )
    sfx_ops: List[AddSfxOperation] = [o for o in ops if o.type == "add_sfx"]

    # ------------------------------------------------------------------ #
    # Step 5: Build & run FFmpeg pipeline                                  #
    # ------------------------------------------------------------------ #
    if len(keep_segments) == 1 and not speed_ops and not transition_ops and not caption_op and not sfx_ops:
        # Simple case — single segment, no fancy filters
        s, e = keep_segments[0]
        _ffmpeg_trim_simple(input_path, output_path, s, e)
    else:
        # Complex case — split → per-segment filters → concat → overlay
        segment_files = _split_and_filter(input_path, keep_segments, speed_ops)
        concat_file = _concat_segments(segment_files, transition_ops)

        working = concat_file
        if caption_op and context:
            srt_path = _build_srt(context, working)
            if srt_path:
                captioned = str(TEMP_DIR / "captioned.mp4")
                _burn_captions(working, captioned, srt_path, caption_op.style)
                working = captioned

        if sfx_ops:
            for sfx_op in sfx_ops:
                sfx_out = str(TEMP_DIR / f"sfx_{int(sfx_op.at_time)}.mp4")
                _mix_sfx_stub(working, sfx_out, sfx_op)
                working = sfx_out

        _ffmpeg_reencode(working, output_path)
        _cleanup_temp_segments(segment_files)

    print(f"  ✓ Output written → {output_path}")
    return output_path


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_duration(path: str) -> float:
    import ffmpeg
    probe = ffmpeg.probe(path)
    return float(probe["format"].get("duration", 0))


def _invert_silences(
    silences: List[SilenceRange],
    duration: float,
    min_silence_dur: float,
) -> List[Tuple[float, float]]:
    """Convert silence ranges into keep-segments (the non-silent parts)."""
    # Filter out short silences below threshold
    long_silences = [s for s in silences if (s.end - s.start) >= min_silence_dur]
    long_silences.sort(key=lambda x: x.start)

    keeps = []
    cursor = 0.0
    for s in long_silences:
        if s.start > cursor + 0.1:
            keeps.append((cursor, s.start))
        cursor = s.end
    if cursor < duration - 0.1:
        keeps.append((cursor, duration))
    return keeps if keeps else [(0.0, duration)]


def _ffmpeg_trim_simple(input_path: str, output_path: str, start: float, end: float) -> None:
    cmd = [
        "ffmpeg", "-y",
        "-ss", str(start),
        "-to", str(end),
        "-i", input_path,
        "-c", "copy",
        output_path,
    ]
    _run(cmd)


def _split_and_filter(
    input_path: str,
    segments: List[Tuple[float, float]],
    speed_ops: List[SpeedRampOperation],
) -> List[str]:
    """Trim each keep-segment to a temp file, applying speed ramp if applicable."""
    files = []
    for i, (s, e) in enumerate(segments):
        out = str(TEMP_DIR / f"seg_{i:04d}.mp4")
        speed = _get_speed_for_segment(s, e, speed_ops)

        if speed != 1.0:
            # Need re-encode for speed change
            vf = f"setpts=PTS/{speed}"
            af = f"atempo={min(speed, 2.0)}"  # atempo max is 2.0; chain for higher
            cmd = [
                "ffmpeg", "-y",
                "-ss", str(s), "-to", str(e), "-i", input_path,
                "-vf", vf, "-af", af,
                "-c:v", "libx264", "-preset", "fast", "-crf", "22",
                "-c:a", "aac", "-b:a", "128k",
                out,
            ]
        else:
            cmd = [
                "ffmpeg", "-y",
                "-ss", str(s), "-to", str(e), "-i", input_path,
                "-c:v", "libx264", "-preset", "fast", "-crf", "22",
                "-c:a", "aac", "-b:a", "128k",
                out,
            ]
        _run(cmd)
        files.append(out)
    return files


def _get_speed_for_segment(
    seg_start: float, seg_end: float, speed_ops: List[SpeedRampOperation]
) -> float:
    for op in speed_ops:
        # Apply the speed if the ramp overlaps this segment by >50%
        overlap_start = max(seg_start, op.start)
        overlap_end = min(seg_end, op.end)
        if overlap_end > overlap_start:
            overlap_ratio = (overlap_end - overlap_start) / (seg_end - seg_start)
            if overlap_ratio > 0.5:
                return op.factor
    return 1.0


def _concat_segments(
    segment_files: List[str],
    transition_ops: List[TransitionOperation],
) -> str:
    """Concat segment files. Uses xfade between segments if transitions are specified."""
    out = str(TEMP_DIR / "concat.mp4")

    if len(segment_files) == 1:
        import shutil
        shutil.copy2(segment_files[0], out)
        return out

    if not transition_ops:
        # Simple concat via concat demuxer
        list_file = str(TEMP_DIR / "concat_list.txt")
        with open(list_file, "w") as f:
            for seg in segment_files:
                f.write(f"file '{seg}'\n")
        cmd = [
            "ffmpeg", "-y",
            "-f", "concat", "-safe", "0",
            "-i", list_file,
            "-c:v", "libx264", "-preset", "fast", "-crf", "22",
            "-c:a", "aac", "-b:a", "128k",
            out,
        ]
        _run(cmd)
    else:
        # xfade concat
        # Use the first transition's type/duration for all gaps (MVP simplification)
        first_t = transition_ops[0]
        xfade_type = _XFADE_MAP.get(first_t.transition_type, "fade")
        xfade_dur = first_t.duration

        # Build a filter_complex chain
        inputs = []
        for f in segment_files:
            inputs += ["-i", f]

        n = len(segment_files)
        # We need to know the duration of each segment for xfade offset calculation
        durations = [_get_duration(f) for f in segment_files]

        filter_parts = []
        # Label streams [v0][a0], [v1][a1] ...
        for i in range(n):
            filter_parts.append(f"[{i}:v]setpts=PTS-STARTPTS[v{i}]; [{i}:a]asetpts=PTS-STARTPTS[a{i}]")

        # Chain xfade between video streams
        current_v = "v0"
        current_a = "a0"
        offset = durations[0] - xfade_dur
        for i in range(1, n):
            next_v = f"xv{i}"
            next_a = f"xa{i}"
            filter_parts.append(
                f"[{current_v}][v{i}]xfade=transition={xfade_type}:duration={xfade_dur}:offset={max(offset, 0):.3f}[{next_v}]"
            )
            filter_parts.append(
                f"[{current_a}][a{i}]acrossfade=d={xfade_dur}[{next_a}]"
            )
            current_v = next_v
            current_a = next_a
            offset += durations[i] - xfade_dur

        filter_complex = "; ".join(filter_parts)
        cmd = (
            ["ffmpeg", "-y"]
            + inputs
            + [
                "-filter_complex", filter_complex,
                "-map", f"[{current_v}]", "-map", f"[{current_a}]",
                "-c:v", "libx264", "-preset", "fast", "-crf", "22",
                "-c:a", "aac", "-b:a", "128k",
                out,
            ]
        )
        _run(cmd)

    return out


def _build_srt(context: VideoContext, video_path: str) -> str | None:
    """Write a .srt file from transcript segments."""
    if not context.transcript:
        return None
    srt_path = str(TEMP_DIR / "captions.srt")
    with open(srt_path, "w") as f:
        for i, seg in enumerate(context.transcript, 1):
            f.write(f"{i}\n")
            f.write(f"{_fmt_srt_time(seg.start)} --> {_fmt_srt_time(seg.end)}\n")
            f.write(f"{seg.text}\n\n")
    return srt_path


def _fmt_srt_time(t: float) -> str:
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = int(t % 60)
    ms = int((t % 1) * 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _burn_captions(input_path: str, output_path: str, srt_path: str, style: str) -> None:
    force_style = {
        "default": "FontSize=20,PrimaryColour=&HFFFFFF",
        "bold": "FontSize=24,Bold=1,PrimaryColour=&HFFFFFF,OutlineColour=&H000000,Outline=2",
        "minimal": "FontSize=16,PrimaryColour=&HCCCCCC",
    }.get(style, "FontSize=20")

    cmd = [
        "ffmpeg", "-y",
        "-i", input_path,
        "-vf", f"subtitles={srt_path}:force_style='{force_style}'",
        "-c:v", "libx264", "-preset", "fast", "-crf", "22",
        "-c:a", "copy",
        output_path,
    ]
    _run(cmd)


def _mix_sfx_stub(input_path: str, output_path: str, sfx_op: AddSfxOperation) -> None:
    """Placeholder — sfx_handler.py resolves actual file; we just pass-through here."""
    print(f"  ℹ SFX mixing deferred to sfx_handler for query: '{sfx_op.sfx_query}'")
    import shutil
    shutil.copy2(input_path, output_path)


def _ffmpeg_reencode(input_path: str, output_path: str) -> None:
    cmd = [
        "ffmpeg", "-y",
        "-i", input_path,
        "-c:v", "libx264", "-preset", "fast", "-crf", "22",
        "-c:a", "aac", "-b:a", "128k",
        output_path,
    ]
    _run(cmd)


def _cleanup_temp_segments(files: List[str]) -> None:
    for f in files:
        try:
            os.remove(f)
        except OSError:
            pass


def _run(cmd: List[str]) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"FFmpeg error:\nCommand: {' '.join(cmd)}\nStderr: {result.stderr[-2000:]}"
        )
