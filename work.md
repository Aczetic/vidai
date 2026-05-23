# Agentic Video Editor — MVP Spec
> Build brief for agentic IDE (Antigravity / Cursor / similar)
> Goal: investor demo that proves the thesis — natural language → video edit → output file

---

## What We're Building

A CLI-first agentic video editor. The user describes what they want in plain English. An LLM parses the intent, analyzes the video, generates a structured edit plan, and executes it via FFmpeg. Output is a rendered video file.

**The thesis in one sentence:** Every action a human takes in Premiere Pro or DaVinci Resolve ultimately translates into a command against raw video bytes. An LLM already knows all those commands. The GUI is now optional.

**Current setup:** Electron UI already built (MVP only, will port to Rust later). This spec covers the CLI backend that the Electron UI shells out to.

---

## Constraints

- CLI first — Electron UI calls the CLI, not the other way around
- No timeline editor — editors finish in their NLE (Premiere/Resolve)
- No multi-cam, no motion graphics — out of scope for MVP
- Must run locally — no mandatory cloud dependency for core editing
- FFmpeg must be the execution engine — no proprietary video SDKs
- LLM: Claude Sonnet via Anthropic API (structured output / tool use)
- Language: Python 3.11+

---

## System Architecture

```
┌─────────────────────────────────────────────────────┐
│                  Electron UI (existing)              │
│         Upload video + type instruction              │
└───────────────────┬─────────────────────────────────┘
                    │ shells out to CLI
                    ▼
┌─────────────────────────────────────────────────────┐
│                  CLI Entry Point                     │
│              python main.py --input video.mp4        │
│                   --instruction "..."                │
└───────────────────┬─────────────────────────────────┘
                    │
          ┌─────────▼──────────┐
          │   Video Analyzer   │  ← Whisper + PySceneDetect + ffprobe
          │  (builds context)  │
          └─────────┬──────────┘
                    │ context JSON
          ┌─────────▼──────────┐
          │    Intent Engine   │  ← Claude Sonnet (structured output)
          │  (parses + plans)  │  → returns Edit Plan JSON
          └─────────┬──────────┘
                    │ edit plan JSON
          ┌─────────▼──────────┐
          │  Edit Executor     │  ← ffmpeg-python
          │  (runs commands)   │
          └─────────┬──────────┘
                    │
          ┌─────────▼──────────┐
          │   Output Handler   │  ← rendered MP4 + optional XML export
          └────────────────────┘
```

---

## Module Breakdown

### 1. `video_analyzer.py`
Extracts everything the LLM needs to understand the video before making edit decisions.

**Inputs:** video file path
**Outputs:** `VideoContext` JSON object

```python
VideoContext = {
  "duration_seconds": float,
  "fps": float,
  "resolution": str,          # e.g. "1920x1080"
  "has_audio": bool,
  "transcript": [             # from Whisper
    { "start": float, "end": float, "text": str }
  ],
  "scenes": [                 # from PySceneDetect
    { "start": float, "end": float, "scene_index": int }
  ],
  "audio_levels": [           # RMS per second
    { "t": float, "rms": float }
  ],
  "silence_ranges": [         # detected silences
    { "start": float, "end": float }
  ]
}
```

**Dependencies:**
```
openai-whisper
scenedetect[opencv]
ffmpeg-python
ffprobe (via ffmpeg)
```

**Key functions:**
```python
def analyze_video(path: str) -> VideoContext
def get_transcript(path: str) -> list[TranscriptSegment]
def detect_scenes(path: str) -> list[SceneSegment]
def get_audio_levels(path: str) -> list[AudioLevel]
def detect_silences(path: str, threshold_db=-30) -> list[SilenceRange]
```

---

### 2. `intent_engine.py`
Takes the user's natural language instruction + video context → returns a structured edit plan.

**Inputs:** instruction (str), VideoContext
**Outputs:** `EditPlan` JSON

```python
EditPlan = {
  "operations": [
    {
      "type": "trim",
      "start": float,
      "end": float
    },
    {
      "type": "cut_silences",
      "min_silence_duration": float
    },
    {
      "type": "transition",
      "at_time": float,
      "transition_type": str,   # fade | wipe | zoom | slide | dissolve
      "duration": float
    },
    {
      "type": "speed_ramp",
      "start": float,
      "end": float,
      "factor": float
    },
    {
      "type": "add_captions",
      "style": str              # default | bold | minimal
    },
    {
      "type": "add_sfx",
      "at_time": float,
      "sfx_query": str          # search term for sound effect
    },
    {
      "type": "export_xml",
      "format": str             # premiere | resolve
    }
  ],
  "reasoning": str              # LLM explains its decisions
}
```

**Claude system prompt:**
```
You are an expert video editor AI. You will receive:
1. A user's natural language editing instruction
2. A JSON object describing the video (duration, transcript, scenes, audio levels, silences)

Your job is to produce a structured edit plan as JSON.

Rules:
- Only use operations from the allowed list: trim, cut_silences, transition, speed_ramp, add_captions, add_sfx, export_xml
- All timestamps must be in seconds as floats
- For transitions, only use: fade, wipe, zoom, slide, dissolve
- If the instruction says "remove boring parts" or "tighten it up", use cut_silences and trim on low-energy sections based on audio_levels
- If the instruction says "make it snappy" or "fast cut", use speed_ramp with factor 1.3–1.8 on slower scenes
- Always include a "reasoning" field explaining your decisions
- Return ONLY valid JSON. No markdown, no preamble.
```

**Key function:**
```python
def parse_instruction(instruction: str, context: VideoContext) -> EditPlan
```

---

### 3. `edit_executor.py`
Takes an EditPlan and executes it via FFmpeg. This is the engine.

**Inputs:** EditPlan, input video path, output path
**Outputs:** rendered MP4 file

**Operation → FFmpeg mapping:**

| Operation | FFmpeg command pattern |
|-----------|----------------------|
| `trim` | `-ss {start} -to {end}` |
| `cut_silences` | Detect via `silencedetect` filter, split + concat |
| `transition` (fade) | `-vf fade=t=in:d={dur}` between segments via `xfade` |
| `transition` (wipe/zoom/slide/dissolve) | `xfade=transition={type}:duration={dur}:offset={t}` |
| `speed_ramp` | `-vf setpts=PTS/{factor} -af atempo={factor}` |
| `add_captions` | Whisper SRT → `-vf subtitles={srt_path}` |
| `add_sfx` | Download from Freesound → `-i sfx.mp3 -filter_complex amix` |

**xfade transition types available in FFmpeg:**
`fade, wipeleft, wiperight, wipeup, wipedown, slideleft, slideright, slideup, slidedown, circlecrop, rectcrop, distance, fadeblack, fadewhite, radial, smoothleft, smoothright, smoothup, smoothdown, zoominA, zoominB, zoomout, pixelize, diagtl, diagtr, diagbl, diagbr`

**Key function:**
```python
def execute_plan(plan: EditPlan, input_path: str, output_path: str) -> str
```

**Important:** For operations that require splitting and recombining (cut_silences, transitions between multiple cuts), use a concat approach:
1. Split video into segments via trim operations
2. Apply per-segment filters
3. Concat with xfade transitions between segments
4. Final encode to output

---

### 4. `sfx_handler.py`
Fetches sound effects from free APIs based on scene context.

**API:** Freesound.org (free API key, ~500k sounds)
**Fallback:** Pixabay Audio API (no key needed)

```python
def fetch_sfx(query: str, duration_hint: float) -> str  # returns local path to sfx file
def apply_sfx_to_video(video_path: str, sfx_path: str, at_time: float, volume: float = 0.3) -> str
```

---

### 5. `xml_exporter.py`
Exports the edit as a Premiere Pro or DaVinci Resolve compatible XML so editors can finish in their NLE.

**Format:** Final Cut Pro XML (FCPXML) — both Premiere and Resolve import this natively.

```python
def export_fcpxml(edit_plan: EditPlan, video_path: str, output_path: str) -> str
```

This is critical for adoption. Editors don't abandon their NLE. Give them a rough cut they can open in Premiere and they'll use this tool every day.

---

### 6. `main.py` — CLI Entry Point

```python
# Usage:
# python main.py --input video.mp4 --instruction "cut the boring parts and add fade transitions" --output edited.mp4
# python main.py --input video.mp4 --instruction "..." --export-xml premiere

import argparse
from video_analyzer import analyze_video
from intent_engine import parse_instruction
from edit_executor import execute_plan
from xml_exporter import export_fcpxml

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--instruction", required=True)
    parser.add_argument("--output", default="output.mp4")
    parser.add_argument("--export-xml", choices=["premiere", "resolve"], default=None)
    args = parser.parse_args()

    print("[1/4] Analyzing video...")
    context = analyze_video(args.input)

    print("[2/4] Parsing instruction...")
    plan = parse_instruction(args.instruction, context)
    print(f"Edit plan: {plan['reasoning']}")

    print("[3/4] Executing edits...")
    output = execute_plan(plan, args.input, args.output)

    if args.export_xml:
        print("[4/4] Exporting XML...")
        export_fcpxml(plan, args.input, args.output.replace(".mp4", ".xml"))

    print(f"Done → {output}")
```

---

## File Structure

```
agentic-video-editor/
├── main.py                  # CLI entry point
├── video_analyzer.py        # Whisper + PySceneDetect + ffprobe
├── intent_engine.py         # Claude Sonnet → EditPlan JSON
├── edit_executor.py         # FFmpeg execution engine
├── sfx_handler.py           # Freesound API integration
├── xml_exporter.py          # FCPXML export for Premiere/Resolve
├── models.py                # Pydantic models for VideoContext, EditPlan
├── config.py                # API keys, paths, defaults
├── requirements.txt
└── tests/
    ├── test_analyzer.py
    ├── test_intent.py
    └── test_executor.py
```

---

## Dependencies

```txt
# requirements.txt
anthropic>=0.25.0
openai-whisper
scenedetect[opencv]
ffmpeg-python
pydantic>=2.0
requests
python-dotenv
```

**System dependencies (must be installed separately):**
```bash
# macOS
brew install ffmpeg

# Ubuntu/Debian
apt install ffmpeg

# Windows
# Download from ffmpeg.org and add to PATH
```

---

## Environment Variables

```env
ANTHROPIC_API_KEY=your_key_here
FREESOUND_API_KEY=your_key_here   # free at freesound.org
```

---

## Example Flows

### Flow 1: Tighten a long video
```bash
python main.py \
  --input interview_raw.mp4 \
  --instruction "remove all silences longer than 2 seconds and speed up slow sections by 1.3x" \
  --output interview_tight.mp4
```

### Flow 2: Add transitions and captions
```bash
python main.py \
  --input vlog_raw.mp4 \
  --instruction "add fade transitions between every scene change and burn in captions" \
  --output vlog_final.mp4
```

### Flow 3: Full rough cut for Premiere
```bash
python main.py \
  --input footage_1hr.mp4 \
  --instruction "make a 10 minute highlight keeping the most energetic moments, add snappy transitions" \
  --output rough_cut.mp4 \
  --export-xml premiere
```

---

## What the Electron UI Does

The existing Electron UI is a thin shell that:
1. Provides a file picker for video upload
2. Provides a text input for the instruction
3. Shells out to `python main.py --input ... --instruction ...`
4. Streams stdout back to show progress
5. Renders the output video in a player

No backend logic lives in Electron. All intelligence is in the Python CLI. This makes the Rust port straightforward — just rebuild the shell, the CLI stays unchanged.

---

## MVP Demo Script (for investors)

1. Upload a 20-minute raw interview video
2. Type: *"Remove all the boring parts, keep only the interesting moments, add fade transitions, and export something I can open in Premiere"*
3. Show the agent reasoning out loud (print the EditPlan reasoning field)
4. Show the output video playing
5. Open the exported XML in Premiere Pro
6. Show the timeline with clips already arranged

**The money moment:** The agent explains *why* it made each cut — "I removed the section at 4:20–5:10 because audio levels dropped below -28db and the transcript shows filler words." That's not a filter. That's editorial judgment.

---

## What We Are NOT Building (MVP scope guard)

| Feature | Why excluded |
|---------|-------------|
| Timeline editor | Editors have Premiere/Resolve |
| Motion graphics | After Effects territory |
| Color grading | DaVinci Resolve does this better |
| Multi-cam sync | Too complex, wrong priority |
| Generative transitions (Pika/Luma) | Expensive, slow — stub with xfade, add in v2 |
| Real-time preview | Rendering takes time — show progress bar instead |
| Cloud storage | Local file system for MVP |

---

## V2 Additions (post-investor, post-validation)

- **Generative transitions** via Pika / Luma AI API — the real moat
- **Rust UI** replacing Electron
- **Multi-file projects** — A-roll + B-roll orchestration
- **Style presets** — "make it feel like a Netflix documentary" → applies pacing, transition, and audio profile
- **Feedback loop** — editor can say "that cut at 2:30 is wrong, try again" and agent re-plans
- **Cloud rendering** for large files

---

## The Thesis (for the README and investor deck)

> Professional video editors are knowledge workers who have learned to translate creative decisions into GUI interactions. Those GUI interactions translate into commands. Those commands operate on raw bytes. The GUI was always just a human-readable interface to a command execution layer.
>
> An LLM already has all the knowledge a professional editor has. It knows what a J-cut is, when to use a dissolve vs a smash cut, how to pace a narrative, and what makes a tight edit. It also knows every FFmpeg command.
>
> We removed the GUI from the middle. You describe the edit. The agent plans it. FFmpeg executes it. This is Cursor for video.