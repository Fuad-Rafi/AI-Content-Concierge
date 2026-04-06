from typing import Optional

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.scrapers.youtube import YouTubeScraper
from app.database.repository import Repository


TRANSCRIPT_UNAVAILABLE_MARKER = "__UNAVAILABLE__"
SRC_YOUTUBE_MARKER = "__SRC_YOUTUBE__"


def process_youtube_transcripts(limit: Optional[int] = None) -> dict:
    scraper = YouTubeScraper()
    repo = Repository()
    
    videos = repo.get_youtube_videos_without_transcript(limit=limit)
    processed = 0
    unavailable = 0
    
    for video in videos:
        try:
            transcript_result = scraper.get_transcript(video.video_id)
            transcript_text = (getattr(transcript_result, "text", "") or "").strip() if transcript_result else ""
            if transcript_text:
                marked_transcript = f"{SRC_YOUTUBE_MARKER}\n{transcript_text}"
                repo.update_youtube_video_transcript(video.video_id, marked_transcript)
                processed += 1
            else:
                repo.update_youtube_video_transcript(video.video_id, TRANSCRIPT_UNAVAILABLE_MARKER)
                unavailable += 1
        except Exception as e:
            repo.update_youtube_video_transcript(video.video_id, TRANSCRIPT_UNAVAILABLE_MARKER)
            unavailable += 1
            print(f"Error processing video {video.video_id}: {e}")
    
    return {
        "total": len(videos),
        "processed": processed,
        "unavailable": unavailable
    }


if __name__ == "__main__":
    result = process_youtube_transcripts()
    print(f"Total videos: {result['total']}")
    print(f"Processed: {result['processed']}")
    print(f"Unavailable: {result['unavailable']}")

