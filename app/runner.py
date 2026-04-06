import logging

from .config import YOUTUBE_CHANNELS
from .scrapers.youtube import YouTubeScraper
from .database.repository import Repository


logger = logging.getLogger(__name__)


def run_scrapers(hours: int = 24) -> dict:
    youtube_scraper = YouTubeScraper()
    repo = Repository()

    cleanup_result = repo.cleanup_untracked_youtube_data(YOUTUBE_CHANNELS)
    if cleanup_result["deleted_videos"] or cleanup_result["deleted_digests"]:
        logger.info(
            "Cleaned stale untracked channel data: %s videos, %s digests",
            cleanup_result["deleted_videos"],
            cleanup_result["deleted_digests"],
        )
    
    youtube_videos = []
    video_dicts = []
    for channel_id in YOUTUBE_CHANNELS:
        videos = youtube_scraper.get_latest_videos(channel_id, hours=hours)
        youtube_videos.extend(videos)
        video_dicts.extend([
            {
                "video_id": v.video_id,
                "title": v.title,
                "url": v.url,
                "channel_id": channel_id,
                "published_at": v.published_at,
                "description": v.description,
                "transcript": v.transcript
            }
            for v in videos
        ])
    
    if video_dicts:
        repo.bulk_create_youtube_videos(video_dicts)

    return {
        "youtube": youtube_videos,
    }


if __name__ == "__main__":
    results = run_scrapers(hours=24)
    print(f"YouTube videos: {len(results['youtube'])}")

