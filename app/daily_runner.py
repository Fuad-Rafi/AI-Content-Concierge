import logging
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

from app.runner import run_scrapers
from app.services.process_youtube import process_youtube_transcripts
from app.services.process_whisper import process_whisper_transcripts
from app.services.process_digest import process_digests
from app.services.process_email import send_digest_email

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)


def run_daily_pipeline(hours: int = 24) -> dict:
    start_time = datetime.now()
    logger.info("=" * 60)
    logger.info("Starting AI Powered Content Concierge Pipeline")
    logger.info("=" * 60)
    
    results = {
        "start_time": start_time.isoformat(),
        "scraping": {},
        "processing": {},
        "digests": {},
        "email": {},
        "success": False
    }
    
    try:
        logger.info("\n[1/5] Scraping videos from your preferred YouTube channels...")
        scraping_results = run_scrapers(hours=hours)
        results["scraping"] = {
            "youtube": len(scraping_results.get("youtube", [])),
        }
        logger.info(f"✓ Scraped {results['scraping']['youtube']} YouTube videos")
        
        logger.info("\n[2/5] Processing YouTube transcripts (primary, free)...")
        youtube_result = process_youtube_transcripts()
        results["processing"]["youtube"] = youtube_result
        logger.info(f"✓ Processed {youtube_result['processed']} transcripts "
                    f"({youtube_result['unavailable']} unavailable)")

        logger.info("\n[3/5] Running Groq Whisper fallback only for unavailable videos...")
        if youtube_result.get("unavailable", 0) > 0:
            whisper_result = process_whisper_transcripts()
        else:
            whisper_result = {
                "total": 0,
                "transcribed": 0,
                "failed": 0,
                "partial": 0,
                "skipped_already_transcribed": 0,
            }
            logger.info("✓ Groq fallback skipped because all videos already had YouTube transcripts")
        results["processing"]["whisper"] = whisper_result
        logger.info(
            "✓ Groq fallback transcribed %s videos (%s partial first-10-min, %s failed, %s skipped)",
            whisper_result.get("transcribed", 0),
            whisper_result.get("partial", 0),
            whisper_result.get("failed", 0),
            whisper_result.get("skipped_already_transcribed", 0),
        )
        
        logger.info("\n[4/5] Creating concise updates for videos...")
        digest_result = process_digests(hours=hours)
        results["digests"] = digest_result
        logger.info(f"✓ Created {digest_result['processed']} digests "
                    f"({digest_result['failed']} failed out of {digest_result['total']} total)")
        
        logger.info("\n[5/5] Generating and sending email digest...")
        email_result = send_digest_email(hours=hours)
        results["email"] = email_result if isinstance(email_result, dict) else {"result": str(email_result)}

        email_success = bool(isinstance(email_result, dict) and email_result.get("success"))
        if email_success:
            logger.info(f"✓ Email sent successfully with {results['email'].get('videos_count', 0)} video updates")
            results["success"] = True
        else:
            logger.error(f"✗ Failed to send email: {results['email'].get('error', 'Unknown error')}")
        
    except Exception as e:
        logger.error(f"Pipeline failed with error: {e}", exc_info=True)
        results["error"] = str(e)
        results["success"] = False
    
    end_time = datetime.now()
    duration = (end_time - start_time).total_seconds()
    results["end_time"] = end_time.isoformat()
    results["duration_seconds"] = duration
    
    logger.info("\n" + "=" * 60)
    logger.info("Concierge Run Summary")
    logger.info("=" * 60)
    logger.info(f"Duration: {duration:.1f} seconds")
    logger.info(f"Scraped videos: {results['scraping']}")
    logger.info(f"Transcript processing: {results['processing']}")
    logger.info(f"Video digests: {results['digests']}")
    logger.info(f"Email: {'Sent' if results['success'] else 'Failed'}")
    logger.info("=" * 60)
    
    return results


if __name__ == "__main__":
    result = run_daily_pipeline(hours=24)
    raise SystemExit(0 if result["success"] else 1)

