# vidai — Agentic Video Editor

> *"Cursor for video. Describe the edit. The agent plans it. FFmpeg executes it."*

---

## What it does

A CLI-first agentic video editor. Type what you want in plain English. An LLM parses your intent, analyzes the video (transcript, scenes, audio levels, silences), generates a structured edit plan, and executes it via FFmpeg. Output is a rendered `.mp4` — or an FCPXML file you can open directly in Premiere Pro or DaVinci Resolve.

## Quick start

```bash
# 1. Install system deps (macOS)
brew install ffmpeg

# 2. Set up Python env
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 3. Configure keys
cp .env.example .env
# Edit .env — add your OPENAI_API_KEY (get one at platform.openai.com)

# 4. Run
python main.py \
  --input raw_interview.mp4 \
  --instruction "remove all silences longer than 2 seconds and add fade transitions" \
  --output clean.mp4
```

## LLM — GPT-4o-mini (default)

The spec suggested Claude Sonnet — **we use GPT-4o-mini instead**. It's ~20× cheaper:

| Model | Input cost per 1M tokens |
|---|---|
| Claude Sonnet 3.5 | ~$3.00 |
| **GPT-4o-mini** ✅ | **~$0.15** |
| Gemini 2.0 Flash | ~$0.10 |

To switch to Gemini Flash, set `LLM_PROVIDER=gemini` and `GEMINI_API_KEY=...` in `.env`.

## Usage

```
python main.py --input VIDEO --instruction "..." [--output OUT] [--export-xml premiere] [--dry-run]
```

| Flag | Description |
|---|---|
| `--input` | Path to input video |
| `--instruction` | Natural language editing instruction |
| `--output` | Output path (default: `output.mp4`) |
| `--export-xml premiere\|resolve` | Also write an FCPXML for NLE import |
| `--dry-run` | Print the edit plan without rendering |
| `--save-context PATH` | Save VideoContext JSON (skip re-analysis next time) |
| `--load-context PATH` | Load pre-computed VideoContext JSON |

## Example flows

```bash
# Tighten a long interview
python main.py --input interview.mp4 \
  --instruction "remove all silences longer than 2 seconds and speed up slow sections by 1.3x"

# Add transitions and burn in captions
python main.py --input vlog.mp4 \
  --instruction "add fade transitions between every scene change and burn in captions"

# Full rough cut → open in Premiere
python main.py --input footage.mp4 \
  --instruction "make a highlight reel of the most energetic moments, add snappy transitions" \
  --output rough_cut.mp4 --export-xml premiere
```

## Architecture

```
main.py
  ├── video_analyzer.py   — ffprobe + Whisper + PySceneDetect + silencedetect
  ├── intent_engine.py    — GPT-4o-mini (or Gemini Flash) → EditPlan JSON
  ├── edit_executor.py    — FFmpeg: trim, cut_silences, xfade transitions, speed_ramp, captions
  ├── sfx_handler.py      — Freesound API + Pixabay fallback
  ├── xml_exporter.py     — FCPXML v1.9 export (Premiere + Resolve compatible)
  └── models.py           — Pydantic models: VideoContext, EditPlan, all operations
```

## Supported operations

| Operation | What it does |
|---|---|
| `trim` | Keep a specific time range |
| `cut_silences` | Remove silences above a duration threshold |
| `transition` | xfade between segments (fade / wipe / zoom / slide / dissolve) |
| `speed_ramp` | Speed up a segment by a factor (1.3–2.0×) |
| `add_captions` | Burn in Whisper subtitles (default / bold / minimal) |
| `add_sfx` | Mix in a sound effect from Freesound |
| `export_xml` | Export FCPXML for Premiere/Resolve |

## Tests

```bash
pip install pytest
pytest tests/ -v
```

## File structure

```
vidai/
├── main.py
├── video_analyzer.py
├── intent_engine.py
├── edit_executor.py
├── sfx_handler.py
├── xml_exporter.py
├── models.py
├── config.py
├── requirements.txt
├── .env.example
└── tests/
    ├── test_analyzer.py
    ├── test_intent.py
    └── test_executor.py
```
# vidai
