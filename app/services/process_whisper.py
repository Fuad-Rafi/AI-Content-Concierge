import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

import requests

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.config import WHISPER_MODEL
from app.database.repository import Repository


TRANSCRIPT_UNAVAILABLE_MARKER = "__UNAVAILABLE__"
SRC_GROQ_MARKER = "__SRC_GROQ__"
SRC_GROQ_10MIN_MARKER = "__SRC_GROQ_10MIN__"
MAX_SECONDS = 10 * 60
GROQ_TRANSCRIBE_URL = os.getenv(
    "GROQ_WHISPER_API_URL",
    "https://api.groq.com/openai/v1/audio/transcriptions",
).strip()


def _require_api_key() -> str:
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        raise ValueError("GROQ_API_KEY environment variable is not set")
    return api_key


def _project_root() -> Path:
    return Path(__file__).resolve().parent.parent.parent


def _ensure_audio_dir() -> Path:
    audio_dir = _project_root() / "tmp" / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    return audio_dir


def _find_downloaded_audio(audio_dir: Path, video_id: str) -> Path:
    matches = sorted(audio_dir.glob(f"{video_id}.*"))
    if not matches:
        raise FileNotFoundError(f"No downloaded audio found for video {video_id}")
    return matches[0]


def _resolve_ffmpeg_location() -> Optional[str]:
    ffmpeg_path = shutil.which("ffmpeg")
    if ffmpeg_path:
        return ffmpeg_path

    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def get_video_duration(video_url: str) -> int:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "yt_dlp",
            "--dump-json",
            "--skip-download",
            "--no-playlist",
            "--socket-timeout",
            "15",
            "--retries",
            "2",
            video_url,
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )

    payload = json.loads(result.stdout or "{}")
    duration = payload.get("duration")
    if isinstance(duration, (int, float)) and duration > 0:
        return int(duration)
    return 0


def download_audio(video_id: str, video_url: str) -> tuple[Path, bool]:
    audio_dir = _ensure_audio_dir()
    output_template = str(audio_dir / f"{video_id}.%(ext)s")
    duration_seconds = get_video_duration(video_url)
    is_partial = duration_seconds > MAX_SECONDS
    ffmpeg_location = _resolve_ffmpeg_location()
    if not ffmpeg_location:
        raise RuntimeError(
            "Audio extraction requires ffmpeg. Install ffmpeg or add imageio-ffmpeg to the environment."
        )

    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--no-playlist",
        "--socket-timeout",
        "15",
        "--retries",
        "2",
        "-f",
        "bestaudio/best",
        "--extract-audio",
        "--audio-format",
        "mp3",
        "--audio-quality",
        "7",
        "--postprocessor-args",
        "ffmpeg:-ac 1 -ar 16000 -b:a 64k",
        "--ffmpeg-location",
        ffmpeg_location,
        "-o",
        output_template,
        video_url,
    ]

    if is_partial:
        cmd.extend(["--download-sections", f"*0-{MAX_SECONDS}"])

    subprocess.run(cmd, check=True, timeout=900)
    return _find_downloaded_audio(audio_dir, video_id), is_partial


def _infer_language_hint(title: str, description: str) -> Optional[str]:
    text = f"{title or ''} {description or ''}"

    if re.search(r"[\u0600-\u06FF]", text):
        return "ur"
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"
    return None


def transcribe_with_groq(audio_path: Path, *, language_hint: Optional[str] = None) -> str:
    api_key = _require_api_key()
    payload = {"model": WHISPER_MODEL, "temperature": "0"}
    if language_hint:
        payload["language"] = language_hint

    with audio_path.open("rb") as audio_file:
        response = requests.post(
            GROQ_TRANSCRIBE_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            data=payload,
            files={"file": (audio_path.name, audio_file, "application/octet-stream")},
            timeout=180,
        )

    response.raise_for_status()
    payload = response.json()
    return (payload.get("text") or "").strip()


def process_whisper_transcripts(limit: Optional[int] = None) -> dict:
    repo = Repository()
    videos = repo.get_youtube_videos_with_unavailable_transcript(limit=limit)

    transcribed = 0
    failed = 0
    partial = 0
    skipped_already_transcribed = 0

    for video in videos:
        audio_path: Optional[Path] = None
        try:
            # Defensive skip in case state changed between query and processing.
            if (video.transcript or "").strip() != TRANSCRIPT_UNAVAILABLE_MARKER:
                skipped_already_transcribed += 1
                continue

            audio_path, is_partial = download_audio(video.video_id, video.url)
            language_hint = _infer_language_hint(video.title, video.description)
            transcript_text = transcribe_with_groq(audio_path, language_hint=language_hint)

            if not transcript_text:
                raise ValueError("Groq transcription returned empty text")

            if is_partial:
                marked_transcript = f"{SRC_GROQ_10MIN_MARKER}\n{transcript_text}"
                partial += 1
            else:
                marked_transcript = f"{SRC_GROQ_MARKER}\n{transcript_text}"

            repo.update_youtube_video_transcript(video.video_id, marked_transcript)
            transcribed += 1
        except Exception as exc:
            failed += 1
            print(f"Error transcribing video {video.video_id} with Groq: {exc}")
        finally:
            if audio_path and audio_path.exists():
                try:
                    audio_path.unlink()
                except OSError:
                    pass

    return {
        "total": len(videos),
        "transcribed": transcribed,
        "failed": failed,
        "partial": partial,
        "skipped_already_transcribed": skipped_already_transcribed,
    }


if __name__ == "__main__":
    result = process_whisper_transcripts()
    print(f"Total videos: {result['total']}")
    print(f"Transcribed: {result['transcribed']}")
    print(f"Failed: {result['failed']}")
    print(f"Partial (first 10 min): {result['partial']}")
    print(f"Skipped already transcribed: {result['skipped_already_transcribed']}")
