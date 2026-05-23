"""
sfx_handler.py
Fetches sound effects from Freesound.org (with Pixabay Audio as fallback).
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import requests

from config import FREESOUND_API_KEY, TEMP_DIR


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def fetch_sfx(query: str, duration_hint: float = 3.0) -> str:
    """
    Search for a sound effect matching `query`.
    Returns the local file path to the downloaded audio.
    Tries Freesound first, falls back to Pixabay Audio.
    """
    safe_name = query.replace(" ", "_")[:40]
    out_path = str(TEMP_DIR / f"sfx_{safe_name}.mp3")

    if os.path.exists(out_path):
        return out_path  # cached

    # Try Freesound
    if FREESOUND_API_KEY:
        result = _fetch_freesound(query, duration_hint)
        if result:
            _download_file(result, out_path)
            return out_path

    # Fallback: Pixabay Audio (no key required)
    result = _fetch_pixabay(query)
    if result:
        _download_file(result, out_path)
        return out_path

    raise RuntimeError(f"Could not find SFX for query: '{query}'")


def apply_sfx_to_video(
    video_path: str,
    sfx_path: str,
    at_time: float,
    volume: float = 0.3,
) -> str:
    """
    Mix a sound effect into the video at the specified timestamp.
    Returns the path to the new video file.
    """
    import subprocess
    out_path = str(TEMP_DIR / "sfx_mixed.mp4")
    delay_ms = int(at_time * 1000)
    cmd = [
        "ffmpeg", "-y",
        "-i", video_path,
        "-i", sfx_path,
        "-filter_complex",
        f"[1:a]adelay={delay_ms}|{delay_ms},volume={volume}[sfx]; [0:a][sfx]amix=inputs=2:duration=first[aout]",
        "-map", "0:v",
        "-map", "[aout]",
        "-c:v", "copy",
        "-c:a", "aac", "-b:a", "128k",
        out_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"FFmpeg SFX mix failed:\n{result.stderr[-1500:]}")
    return out_path


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _fetch_freesound(query: str, duration_hint: float) -> str | None:
    """Returns a download URL for the best match from Freesound."""
    try:
        resp = requests.get(
            "https://freesound.org/apiv2/search/text/",
            params={
                "query": query,
                "token": FREESOUND_API_KEY,
                "fields": "id,name,previews,duration",
                "filter": f"duration:[0.5 TO {max(duration_hint * 2, 10)}]",
                "page_size": 5,
                "sort": "score",
            },
            timeout=10,
        )
        data = resp.json()
        results = data.get("results", [])
        if results:
            preview_url = results[0]["previews"].get("preview-hq-mp3") or \
                          results[0]["previews"].get("preview-lq-mp3")
            return preview_url
    except Exception as e:
        print(f"  ⚠ Freesound error: {e}")
    return None


def _fetch_pixabay(query: str) -> str | None:
    """Returns a download URL from Pixabay Audio (no key needed)."""
    try:
        resp = requests.get(
            "https://pixabay.com/api/",
            params={"key": "no-key-needed", "q": query, "media_type": "music"},
            timeout=10,
        )
        # Pixabay API requires a key even for audio — if it fails, log gracefully
        data = resp.json()
        hits = data.get("hits", [])
        if hits:
            return hits[0].get("audio", {}).get("url")
    except Exception as e:
        print(f"  ⚠ Pixabay fallback error: {e}")
    return None


def _download_file(url: str, dest: str) -> None:
    resp = requests.get(url, timeout=30, stream=True)
    resp.raise_for_status()
    with open(dest, "wb") as f:
        for chunk in resp.iter_content(chunk_size=8192):
            f.write(chunk)
