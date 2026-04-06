import logging
import os
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

from app.agent.email_agent import RankedVideoDetail, EmailDigestResponse, EmailIntroduction
from app.config import YOUTUBE_CHANNELS
from app.database.repository import Repository
from app.services.email import send_email, digest_to_html

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

NO_SIGNAL_PATTERNS = [
    "Transcript was not available for this video.",
    "We could not extract enough spoken text to produce a transcript-based summary.",
    "Use the link below to watch the full video details directly on YouTube.",
]


def _is_no_signal_summary(summary: str) -> bool:
    text = (summary or "").strip()
    if not text:
        return True
    return any(pattern in text for pattern in NO_SIGNAL_PATTERNS)


def _get_digest_user_name() -> str:
    return os.getenv("DIGEST_USER_NAME", "").strip() or "User"


def _build_email_digest(digests: list[dict], hours: int) -> EmailDigestResponse:
    sorted_digests = sorted(digests, key=lambda d: d.get("created_at"), reverse=True)
    full_video_details = []
    manual_watch_details = []

    for idx, d in enumerate(sorted_digests, 1):
        detail = RankedVideoDetail(
            digest_id=d["id"],
            rank=idx,
            relevance_score=0.0,
            reasoning="Simple mode: newest-first, no ranking",
            title=d.get("title", "Untitled"),
            summary=d.get("summary", ""),
            url=d.get("url", ""),
            video_type=d.get("video_type", "youtube")
        )

        if _is_no_signal_summary(detail.summary):
            manual_watch_details.append(detail)
        else:
            full_video_details.append(detail)

    current_date = datetime.now().strftime('%B %d, %Y')
    intro = EmailIntroduction(
        greeting=f"Hey {_get_digest_user_name()}, here is your AI Powered Content Concierge update for {current_date}.",
        introduction=(
            f"Here are all updates from your preferred YouTube channels in the last {hours} hours, ordered newest first. "
            f"{len(manual_watch_details)} upload(s) with limited transcript data are tagged at the end."
            if manual_watch_details else
            f"Here are all updates from your preferred YouTube channels in the last {hours} hours, ordered newest first."
        )
    )

    return EmailDigestResponse(
        introduction=intro,
        videos=full_video_details,
        needs_manual_watch=manual_watch_details,
        total_ranked=len(sorted_digests),
        top_n=len(full_video_details)
    )


def generate_email_digest(hours: int = 24) -> EmailDigestResponse:
    repo = Repository()
    digests = repo.get_recent_digests(hours=hours, channel_ids=YOUTUBE_CHANNELS)
    total = len(digests)
    
    if total == 0:
        logger.warning(f"No digests found from the last {hours} hours")
        raise ValueError("No digests available")

    logger.info(
        "Simple mode enabled: including all %s digests from last %s hours, newest first, no ranking",
        total,
        hours,
    )
    email_digest = _build_email_digest(digests=digests, hours=hours)
    
    logger.info("Email digest generated successfully")
    logger.info(f"\n=== Email Introduction ===")
    logger.info(email_digest.introduction.greeting)
    logger.info(f"\n{email_digest.introduction.introduction}")
    
    return email_digest


def send_digest_email(hours: int = 24) -> dict:
    try:
        result = generate_email_digest(hours=hours)
        markdown_content = result.to_markdown()
        html_content = digest_to_html(result)
        
        subject = f"AI Powered Content Concierge: Your 24-Hour YouTube Update - {datetime.now().strftime('%B %d, %Y')}"
        
        send_email(
            subject=subject,
            body_text=markdown_content,
            body_html=html_content
        )
        
        logger.info("Email sent successfully!")
        return {
            "success": True,
            "subject": subject,
            "videos_count": len(result.videos)
        }
    except ValueError as e:
        logger.error(f"Error sending email: {e}")
        return {
            "success": False,
            "error": str(e)
        }


if __name__ == "__main__":
    result = send_digest_email(hours=24)
    if result["success"]:
        print("\n=== Email Digest Sent ===")
        print(f"Subject: {result['subject']}")
        print(f"Videos: {result['videos_count']}")
    else:
        print(f"Error: {result['error']}")

