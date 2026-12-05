"""Audio cleaner (T-04.04, SPEC-04 story 10): base64 audio -> 16 kHz mono WAV.

- Size `limits.audio_mb` is checked on the base64 text before decoding (413).
- ffmpeg (in the Docker image; on PATH locally) reads any common format (WAV,
  MP3, M4A, OGG/Opus, WebM, FLAC) and writes 16 kHz mono 16-bit WAV, the format
  Whisper expects. If ffmpeg cannot read it, it is not audio -> 422.
- Duration comes from the converted WAV; over `limits.audio_seconds` -> 413,
  before any speech-to-text call is paid for.
- ffmpeg reads from stdin and writes to stdout: no temp files on disk.
"""

import base64
import binascii
import io
import json
import re
import shutil
import subprocess
import wave
from dataclasses import dataclass

from neuroroute.config import Limits
from neuroroute.pipeline.errors import InputError
from neuroroute.providers.base import Transcript

RATE = 16_000
_DATA_URL = re.compile(r"^data:[\w/+.;=-]*;base64,", re.IGNORECASE)
FFMPEG_TIMEOUT_S = 30


@dataclass(frozen=True)
class CleanAudio:
    wav: bytes  # 16 kHz mono 16-bit PCM WAV
    duration_s: float
    source_format: str  # what ffmpeg detected, e.g. "wav", "mp3"


@dataclass(frozen=True)
class HeardAudio:
    """Cleaned audio + what speech-to-text heard (input to the normalizer)."""

    clip: CleanAudio
    transcript: Transcript


def clean_audio(data: str, *, limits: Limits) -> CleanAudio:
    raw = _decode(data, limits.audio_mb)
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise InputError("audio input is not available on this server (no ffmpeg)", 503)
    # Read at most limit + 1 s: enough to know it is too long, without decoding an hour.
    cap = str(limits.audio_seconds + 1)
    try:
        proc = subprocess.run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                "pipe:0",
                "-t",
                cap,
                "-vn",
                "-ac",
                "1",
                "-ar",
                str(RATE),
                "-sample_fmt",
                "s16",
                "-f",
                "wav",
                "pipe:1",
            ],
            input=raw,
            capture_output=True,
            timeout=FFMPEG_TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise InputError("audio could not be converted in time") from None
    wav = _fix_header(proc.stdout)
    if proc.returncode != 0 or wav is None:
        raise InputError("file is not readable audio")
    with wave.open(io.BytesIO(wav)) as w:
        duration = w.getnframes() / w.getframerate()
    if duration < 0.1:
        raise InputError("audio is empty")
    if duration > limits.audio_seconds:
        raise InputError(f"audio too long: over {limits.audio_seconds} seconds", status_code=413)
    return CleanAudio(wav=wav, duration_s=round(duration, 2), source_format=_format(ffmpeg, raw))


def _decode(data: str, max_mb: float) -> bytes:
    if not isinstance(data, str):
        raise InputError("audio must be a base64 string")
    data = _DATA_URL.sub("", data.strip(), count=1)
    max_bytes = int(max_mb * 1024 * 1024)
    if len(data) > max_bytes * 4 // 3 + 4:
        raise InputError(f"audio too large (max {max_mb:g} MB)", status_code=413)
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise InputError("audio is not valid base64") from None
    if not raw:
        raise InputError("audio is empty")
    if len(raw) > max_bytes:
        raise InputError(f"audio too large (max {max_mb:g} MB)", status_code=413)
    return raw


def _fix_header(out: bytes) -> bytes | None:
    """ffmpeg writing WAV to a pipe can't seek back to fill in the sizes; set them."""
    if len(out) < 44 or out[:4] != b"RIFF" or out[8:12] != b"WAVE":
        return None
    i = out.find(b"data", 12)
    if i < 0:
        return None
    body = len(out) - (i + 8)
    body -= body % 2
    fixed = bytearray(out[: i + 8 + body])
    fixed[4:8] = (len(fixed) - 8).to_bytes(4, "little")
    fixed[i + 4 : i + 8] = body.to_bytes(4, "little")
    return bytes(fixed)


def _format(ffmpeg: str, raw: bytes) -> str:
    """Container name ffprobe reports (trace only); 'unknown' if it can't say."""
    ffprobe = shutil.which("ffprobe") or ffmpeg.replace("ffmpeg", "ffprobe")
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=format_name", "-of", "json", "-"],
            input=raw,
            capture_output=True,
            timeout=10,
            check=False,
        )
        name = json.loads(proc.stdout or b"{}").get("format", {}).get("format_name", "")
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return "unknown"
    return name.split(",")[0] or "unknown"
