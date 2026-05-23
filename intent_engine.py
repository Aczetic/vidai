"""
intent_engine.py
Takes a natural language instruction + VideoContext → returns a structured EditPlan.

LLM: GPT-4o-mini (default, ~$0.15/1M input tokens — 20× cheaper than Claude Sonnet)
     Gemini 2.0 Flash supported as alternative via LLM_PROVIDER env var.
"""

from __future__ import annotations

import json
from typing import Any

from config import (
    LLM_PROVIDER,
    OPENAI_API_KEY,
    OPENAI_MODEL,
    GEMINI_API_KEY,
    GEMINI_MODEL,
)
from models import EditPlan, VideoContext

# ---------------------------------------------------------------------------
# System prompt (provider-agnostic)
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """You are an expert video editor AI. You will receive:
1. A user's natural language editing instruction
2. A JSON object describing the video (duration, transcript, scenes, audio levels, silences)

Your job is to produce a structured edit plan as JSON.

Rules:
- Only use operations from the allowed list: trim, cut_silences, transition, speed_ramp, add_captions, add_sfx, export_xml
- All timestamps must be in seconds as floats
- For transitions, only use: fade, wipe, zoom, slide, dissolve
- If the instruction says "remove boring parts" or "tighten it up", use cut_silences and trim on low-energy sections based on audio_levels
- If the instruction says "make it snappy" or "fast cut", use speed_ramp with factor 1.3-1.8 on slower scenes
- For cut_silences, set min_silence_duration to a sensible value (default 1.5 seconds)
- Always include a "reasoning" field explaining your decisions in detail — this is shown to the user
- Return ONLY valid JSON matching the schema below. No markdown fences, no preamble, no trailing text.

Schema:
{
  "operations": [
    // trim: keep a specific range
    {"type": "trim", "start": <float>, "end": <float>},
    // cut_silences: remove silences above threshold duration
    {"type": "cut_silences", "min_silence_duration": <float>},
    // transition: add a transition at a timestamp
    {"type": "transition", "at_time": <float>, "transition_type": "fade|wipe|zoom|slide|dissolve", "duration": <float>},
    // speed_ramp: speed up a segment
    {"type": "speed_ramp", "start": <float>, "end": <float>, "factor": <float>},
    // add_captions: burn in subtitles
    {"type": "add_captions", "style": "default|bold|minimal"},
    // add_sfx: add a sound effect
    {"type": "add_sfx", "at_time": <float>, "sfx_query": "<search term>"},
    // export_xml: export NLE-compatible XML
    {"type": "export_xml", "format": "premiere|resolve"}
  ],
  "reasoning": "<detailed explanation of every decision>"
}"""


def _build_user_message(instruction: str, context: VideoContext) -> str:
    ctx_dict = context.model_dump()
    # Truncate audio_levels to avoid huge prompts (sample every 5 seconds)
    if ctx_dict["audio_levels"] and len(ctx_dict["audio_levels"]) > 60:
        ctx_dict["audio_levels"] = ctx_dict["audio_levels"][::5]
    return (
        f"Instruction: {instruction}\n\n"
        f"Video context:\n{json.dumps(ctx_dict, indent=2)}"
    )


# ---------------------------------------------------------------------------
# Provider implementations
# ---------------------------------------------------------------------------

def _call_openai(instruction: str, context: VideoContext) -> dict[str, Any]:
    from openai import OpenAI  # lazy import so Gemini-only users don't need it
    client = OpenAI(api_key=OPENAI_API_KEY)
    response = client.chat.completions.create(
        model=OPENAI_MODEL,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": _build_user_message(instruction, context)},
        ],
        temperature=0.2,
    )
    return json.loads(response.choices[0].message.content)


def _call_gemini(instruction: str, context: VideoContext) -> dict[str, Any]:
    import google.generativeai as genai  # lazy import
    genai.configure(api_key=GEMINI_API_KEY)
    model = genai.GenerativeModel(
        model_name=GEMINI_MODEL,
        generation_config={"response_mime_type": "application/json"},
    )
    full_prompt = f"{SYSTEM_PROMPT}\n\n{_build_user_message(instruction, context)}"
    response = model.generate_content(full_prompt)
    return json.loads(response.text)


# ---------------------------------------------------------------------------
# Public interface
# ---------------------------------------------------------------------------

def parse_instruction(instruction: str, context: VideoContext) -> EditPlan:
    """
    Calls the configured LLM and returns a validated EditPlan.
    Set LLM_PROVIDER=openai (default) or LLM_PROVIDER=gemini in .env.
    """
    if LLM_PROVIDER == "gemini":
        raw = _call_gemini(instruction, context)
    else:
        raw = _call_openai(instruction, context)

    # Validate & coerce through Pydantic
    plan = EditPlan.model_validate(raw)
    return plan
