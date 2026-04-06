from typing import Optional, Any
import logging
import sys
import re
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.agent.digest_agent import DigestAgent
from app.database.repository import Repository
from app.config import YOUTUBE_CHANNELS, YOUTUBE_CHANNEL_NAME_BY_ID

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)
TRANSCRIPT_UNAVAILABLE_MARKER = "__UNAVAILABLE__"
SRC_YOUTUBE_MARKER = "__SRC_YOUTUBE__"
SRC_GROQ_MARKER = "__SRC_GROQ__"
SRC_GROQ_10MIN_MARKER = "__SRC_GROQ_10MIN__"
SRC_GROQ_20MIN_MARKER = "__SRC_GROQ_20MIN__"
LLM_RETRY_ATTEMPTS = 3
LOW_SIGNAL_WORDS = {
    "hey", "hi", "hello", "yeah", "yo", "ok", "okay", "all", "good", "welcome",
    "back", "ciao", "guys", "bro", "hmm", "uh", "um", "huh", "ah", "oh",
}

NOISE_PATTERNS = [
    r"\bsubscribe\b",
    r"\blike and share\b",
    r"\bthanks for watching\b",
    r"\bsponsored\b",
    r"\bsponsor\b",
    r"\bdiscount code\b",
    r"\bfollow me\b",
    r"\blet's stop the yapping\b",
    r"\ball of that and so much more\b",
    r"\bbro\b",
    r"\bit's about to go crazy\b",
    r"\bokay,? we got to start\b",
]

INFORMAL_PATTERNS = [
    r"\bsubscribe\b",
    r"\blet'?s\b",
    r"\byapping\b",
    r"\bbro\b",
    r"\bgo crazy\b",
    r"\bapocalyptic scenes\b",
    r"\bneeds to be studied\b",
    r"\ball of that and so much more\b",
]


def _normalize_words(text: str) -> list[str]:
    return re.findall(r"[a-zA-Z']+", (text or "").lower())


def _is_low_signal_transcript(text: str) -> bool:
    words = _normalize_words(text)
    if len(words) < 35:
        return True

    unique_ratio = len(set(words)) / max(len(words), 1)
    low_signal_count = sum(1 for w in words if w in LOW_SIGNAL_WORDS)
    low_signal_ratio = low_signal_count / len(words)

    return unique_ratio < 0.28 or low_signal_ratio > 0.28


def _title_with_channel(title: str, channel_id: str) -> str:
    channel_name = YOUTUBE_CHANNEL_NAME_BY_ID.get(channel_id, "Unknown Channel")
    clean_title = (title or "YouTube update").strip()
    return f"{clean_title} ({channel_name})"


def _build_fallback_digest(title: str, content: str, video_type: str) -> Any:
    normalized = re.sub(r"\s+", " ", (content or "").strip())
    if not normalized:
        normalized = "No content was available for this item."

    normalized = normalized.replace("।", ". ").replace("؟", "? ")
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", normalized) if s.strip()]
    if not sentences:
        sentences = [normalized]

    summary_lines = []
    seen = set()

    for sentence in sentences[:12]:
        trimmed = sentence[:220].rstrip()
        if not trimmed:
            continue
        lower_trimmed = trimmed.lower()
        if any(re.search(pattern, lower_trimmed) for pattern in INFORMAL_PATTERNS):
            continue
        dedupe_key = re.sub(r"\s+", " ", trimmed.lower())
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        cleaned_trimmed = re.sub(r"\[[^\]]*\]", "", trimmed).strip(" -.,")
        cleaned_trimmed = re.sub(r"\s+", " ", cleaned_trimmed)
        if len(cleaned_trimmed) < 20:
            continue
        if cleaned_trimmed and cleaned_trimmed[-1] not in ".!?":
            cleaned_trimmed += "."
        summary_lines.append(f"- {cleaned_trimmed}")

    fallback_fillers = [
        "- This summary is generated from partial or noisy transcript content.",
        "- Some details may be missing due to transcript quality limits.",
        "- Key points above are extracted from available spoken segments.",
        "- Review the video directly for full context and exact wording.",
        "- Multilingual speech and rapid topic shifts may reduce precision.",
    ]

    filler_index = 0
    while len(summary_lines) < 5 and filler_index < len(fallback_fillers):
        summary_lines.append(fallback_fillers[filler_index])
        filler_index += 1

    summary_text = "\n".join(summary_lines[:12])

    digest_title = title.strip() or f"{video_type.title()} update"
    return type("FallbackDigest", (), {
        "title": digest_title[:70],
        "summary": summary_text
    })()


def _build_transcript_unavailable_digest(title: str) -> Any:
    digest_title = title.strip() or "YouTube update"
    summary_text = (
        "- Transcript was not available for this video.\n"
        "- We could not extract enough spoken text to produce a transcript-based summary.\n"
        "- Channel and title metadata were captured successfully for this upload.\n"
        "- This update is still included so you do not miss recent uploads.\n"
        "- Use the link below to watch the full video details directly on YouTube."
    )
    return type("FallbackDigest", (), {
        "title": digest_title[:70],
        "summary": summary_text
    })()


def _ensure_summary_line_count(summary: str, min_lines: int = 5, max_lines: int = 12) -> str:
    raw_lines = [line.strip() for line in (summary or "").splitlines() if line.strip()]
    bullet_lines = []

    for line in raw_lines:
        clean_line = re.sub(r"^[\-\*\d\.)\s]+", "", line).strip()
        if clean_line:
            bullet_lines.append(f"- {clean_line}")

    if not bullet_lines:
        bullet_lines.append("- Limited source details were available for this update.")

    if len(bullet_lines) > max_lines:
        bullet_lines = bullet_lines[:max_lines]

    while len(bullet_lines) < min_lines:
        bullet_lines.append("- Limited additional high-confidence details were available.")

    return "\n".join(bullet_lines)


def _has_usable_text(text: str) -> bool:
    words = _normalize_words(text)
    return len(words) >= 18 and not _is_low_signal_transcript(text)


def _clean_transcript_text(text: str) -> str:
    value = (text or "").replace("\u200b", " ").replace("\ufeff", " ")
    value = value.replace("।", ". ").replace("؟", "? ")
    value = re.sub(r"\[[^\]]*\]", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    if not value:
        return ""

    sentence_candidates = [s.strip() for s in re.split(r"(?<=[.!?])\s+", value) if s.strip()]
    if not sentence_candidates:
        return value

    deduped = []
    seen = set()
    for sentence in sentence_candidates:
        key = re.sub(r"[^\w\s]", "", sentence.lower())
        key = re.sub(r"\s+", " ", key).strip()
        if len(key) < 12 or key in seen:
            continue
        lower_sentence = sentence.lower()
        if any(re.search(pattern, lower_sentence) for pattern in NOISE_PATTERNS):
            continue
        if any(re.search(pattern, lower_sentence) for pattern in INFORMAL_PATTERNS):
            continue
        seen.add(key)
        deduped.append(sentence)

    if deduped:
        return " ".join(deduped)
    return value


def _generate_digest_with_retries(agent: DigestAgent, *, title: str, content: str, video_type: str) -> Optional[Any]:
    cleaned_content = _clean_transcript_text(content)
    if not cleaned_content:
        return None

    for attempt in range(1, LLM_RETRY_ATTEMPTS + 1):
        digest_result = agent.generate_digest(
            title=title,
            content=cleaned_content,
            video_type=video_type,
        )
        if digest_result is not None:
            return digest_result
        logger.warning(
            "Digest generation retry %s/%s for '%s'",
            attempt,
            LLM_RETRY_ATTEMPTS,
            title[:40],
        )
        # Mitigate transient provider throttling (HTTP 429) between attempts.
        time.sleep(min(1.5 * attempt, 6))

    return None


def _extract_transcript_source_and_text(transcript: str) -> tuple[str, str]:
    value = (transcript or "").strip()
    if not value or value == TRANSCRIPT_UNAVAILABLE_MARKER:
        return "unavailable", ""

    for marker, source in (
        (SRC_GROQ_10MIN_MARKER, "groq_10min"),
        (SRC_GROQ_20MIN_MARKER, "groq_20min"),
        (SRC_GROQ_MARKER, "groq"),
        (SRC_YOUTUBE_MARKER, "youtube"),
    ):
        if value.startswith(marker + "\n"):
            return source, value[len(marker) + 1:].strip()
        if value == marker:
            return source, ""

    # Backward compatibility for existing rows created before source markers.
    return "youtube", value


def _label_for_transcript_source(source: str) -> str:
    if source == "youtube":
        return "- transcribed from YouTube"
    if source == "groq":
        return "- transcribed by Groq"
    if source == "groq_10min":
        return "- transcribed the first 10 minutes"
    if source == "groq_20min":
        return "- transcribed the first 10 minutes"
    return "- transcription unavailable"


def _append_source_label(summary: str, source: str) -> str:
    base = (summary or "").strip()
    label = _label_for_transcript_source(source)
    if not base:
        return label
    return f"{base}\n{label}"


def process_digests(hours: int = 24, limit: Optional[int] = None) -> dict:
    agent = DigestAgent()
    repo = Repository()
    
    videos = repo.get_recent_youtube_videos_for_digest(
        hours=hours,
        limit=limit,
        channel_ids=YOUTUBE_CHANNELS,
    )
    total = len(videos)
    processed = 0
    failed = 0
    
    logger.info(f"Starting digest processing for {total} videos")
    
    for idx, video in enumerate(videos, 1):
        video_type = video["type"]
        video_id = video["id"]
        video_title = video["title"][:60] + "..." if len(video["title"]) > 60 else video["title"]
        
        logger.info(f"[{idx}/{total}] Processing YouTube video: {video_title} (ID: {video_id})")
        
        try:
            transcript_value = (video.get("transcript") or "").strip()
            description_text = (video.get("description") or "").strip()
            transcript_source, transcript_text = _extract_transcript_source_and_text(transcript_value)
            transcript_missing = not transcript_text or transcript_source == "unavailable"
            transcript_low_signal = bool(transcript_text) and _is_low_signal_transcript(transcript_text)
            selected_content = transcript_text if transcript_text else description_text

            if transcript_missing:
                if _has_usable_text(description_text):
                    digest_result = _generate_digest_with_retries(
                        agent,
                        title=video["title"],
                        content=description_text,
                        video_type=video_type,
                    )

                    if digest_result is None:
                        digest_result = _build_fallback_digest(
                            title=video["title"],
                            content=description_text,
                            video_type=video_type,
                        )
                else:
                    digest_result = _build_transcript_unavailable_digest(video["title"])
            elif transcript_low_signal:
                if _has_usable_text(description_text):
                    logger.info(
                        "Transcript quality too low for YouTube video %s; using description fallback",
                        video_id,
                    )
                    digest_result = _generate_digest_with_retries(
                        agent,
                        title=video["title"],
                        content=description_text,
                        video_type=video_type,
                    )

                    if digest_result is None:
                        digest_result = _build_fallback_digest(
                            title=video["title"],
                            content=description_text,
                            video_type=video_type,
                        )
                else:
                    digest_result = _build_transcript_unavailable_digest(video["title"])
            else:
                digest_result = _generate_digest_with_retries(
                    agent,
                    title=video["title"],
                    content=transcript_text,
                    video_type=video_type
                )

            if digest_result is None and _has_usable_text(description_text):
                logger.info(
                    "LLM transcript summary unavailable for YouTube video %s; retrying with description content",
                    video_id,
                )
                digest_result = _generate_digest_with_retries(
                    agent,
                    title=video["title"],
                    content=description_text,
                    video_type=video_type,
                )

            if digest_result is None:
                logger.warning(
                    "LLM did not return a valid digest for YouTube video %s; using deterministic fallback",
                    video_id,
                )
                fallback_content = description_text if _has_usable_text(description_text) else selected_content
                digest_result = _build_fallback_digest(
                    title=video["title"],
                    content=fallback_content,
                    video_type=video_type,
                )
            
            if digest_result:
                normalized_summary = _ensure_summary_line_count(digest_result.summary)
                labeled_summary = _append_source_label(normalized_summary, transcript_source)
                labeled_title = _title_with_channel(
                    title=digest_result.title,
                    channel_id=video.get("channel_id", ""),
                )
                repo.upsert_video_digest(
                    video_id=video_id,
                    url=video["url"],
                    title=labeled_title,
                    summary=labeled_summary,
                    published_at=video.get("published_at")
                )
                processed += 1
                logger.info(f"✓ Successfully created digest for YouTube video {video_id}")
            else:
                failed += 1
                logger.warning(f"✗ Failed to generate digest for YouTube video {video_id}")
        except Exception as e:
            logger.error(
                "✗ Error processing YouTube video %s with LLM: %s. Falling back to deterministic digest.",
                video_id,
                e,
            )
            try:
                digest_result = _build_fallback_digest(
                    title=video["title"],
                    content=(video.get("transcript") or video.get("description") or ""),
                    video_type=video_type,
                )
                transcript_source, _ = _extract_transcript_source_and_text(video.get("transcript") or "")
                labeled_title = _title_with_channel(
                    title=digest_result.title,
                    channel_id=video.get("channel_id", ""),
                )
                labeled_summary = _append_source_label(
                    _ensure_summary_line_count(digest_result.summary),
                    transcript_source,
                )
                repo.upsert_video_digest(
                    video_id=video_id,
                    url=video["url"],
                    title=labeled_title,
                    summary=labeled_summary,
                    published_at=video.get("published_at")
                )
                processed += 1
                logger.info(f"✓ Created fallback digest for YouTube video {video_id}")
            except Exception as fallback_error:
                failed += 1
                logger.error(
                    "✗ Fallback digest failed for YouTube video %s: %s",
                    video_id,
                    fallback_error,
                )
    
    logger.info(f"Processing complete: {processed} processed, {failed} failed out of {total} total")
    
    return {
        "total": total,
        "processed": processed,
        "failed": failed
    }


if __name__ == "__main__":
    result = process_digests(hours=24)
    print(f"Total videos: {result['total']}")
    print(f"Processed: {result['processed']}")
    print(f"Failed: {result['failed']}")

