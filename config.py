"""
Configuration — loads from .env or environment variables.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# LLM settings
# ---------------------------------------------------------------------------
# Provider: "openai" (default, cheapest) or "gemini"
LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "openai")

# OpenAI / GPT-4o-mini (recommended — very cheap, great JSON output)
OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

# Google Gemini Flash (alternative — even cheaper)
GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")

# ---------------------------------------------------------------------------
# Audio / video analysis
# ---------------------------------------------------------------------------
WHISPER_MODEL: str = os.getenv("WHISPER_MODEL", "base")   # base is fast + cheap
SILENCE_THRESHOLD_DB: float = float(os.getenv("SILENCE_THRESHOLD_DB", "-30"))
SILENCE_MIN_DURATION: float = float(os.getenv("SILENCE_MIN_DURATION", "1.0"))

# ---------------------------------------------------------------------------
# Sound effects
# ---------------------------------------------------------------------------
FREESOUND_API_KEY: str = os.getenv("FREESOUND_API_KEY", "")

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
TEMP_DIR: Path = Path(os.getenv("TEMP_DIR", "/tmp/vidai"))
TEMP_DIR.mkdir(parents=True, exist_ok=True)
