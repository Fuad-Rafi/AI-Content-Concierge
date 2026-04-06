from datetime import datetime, timedelta, timezone
from typing import List, Optional, Dict, Any
from sqlalchemy import or_
from sqlalchemy.orm import Session
from .models import YouTubeVideo, Digest
from .connection import get_session


class Repository:
    def __init__(self, session: Optional[Session] = None):
        self.session = session or get_session()
    
    def bulk_create_youtube_videos(self, videos: List[dict]) -> int:
        new_videos = []
        for v in videos:
            existing = self.session.query(YouTubeVideo).filter_by(video_id=v["video_id"]).first()
            if not existing:
                new_videos.append(YouTubeVideo(
                    video_id=v["video_id"],
                    title=v["title"],
                    url=v["url"],
                    channel_id=v.get("channel_id", ""),
                    published_at=v["published_at"],
                    description=v.get("description", ""),
                    transcript=v.get("transcript")
                ))
        if new_videos:
            self.session.add_all(new_videos)
            self.session.commit()
        return len(new_videos)

    def cleanup_untracked_youtube_data(self, tracked_channel_ids: List[str]) -> Dict[str, int]:
        if not tracked_channel_ids:
            return {"deleted_videos": 0, "deleted_digests": 0}

        untracked_video_ids = [
            row.video_id
            for row in self.session.query(YouTubeVideo.video_id).filter(
                ~YouTubeVideo.channel_id.in_(tracked_channel_ids)
            ).all()
        ]

        if not untracked_video_ids:
            return {"deleted_videos": 0, "deleted_digests": 0}

        deleted_digests = self.session.query(Digest).filter(
            Digest.video_type == "youtube",
            Digest.video_id.in_(untracked_video_ids),
        ).delete(synchronize_session=False)

        deleted_videos = self.session.query(YouTubeVideo).filter(
            YouTubeVideo.video_id.in_(untracked_video_ids)
        ).delete(synchronize_session=False)

        self.session.commit()
        return {"deleted_videos": deleted_videos, "deleted_digests": deleted_digests}
    
    def get_youtube_videos_without_transcript(self, limit: Optional[int] = None) -> List[YouTubeVideo]:
        query = self.session.query(YouTubeVideo).filter(YouTubeVideo.transcript.is_(None))
        if limit:
            query = query.limit(limit)
        return query.all()

    def get_youtube_videos_with_unavailable_transcript(self, limit: Optional[int] = None) -> List[YouTubeVideo]:
        query = self.session.query(YouTubeVideo).filter(YouTubeVideo.transcript == "__UNAVAILABLE__")
        if limit:
            query = query.limit(limit)
        return query.all()
    
    def update_youtube_video_transcript(self, video_id: str, transcript: str) -> bool:
        video = self.session.query(YouTubeVideo).filter_by(video_id=video_id).first()
        if video:
            video.transcript = transcript
            self.session.commit()
            return True
        return False

    def get_recent_youtube_videos_for_digest(
        self,
        hours: int = 24,
        limit: Optional[int] = None,
        channel_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        cutoff_time = datetime.now(timezone.utc) - timedelta(hours=hours)
        query = self.session.query(YouTubeVideo).filter(
            YouTubeVideo.published_at >= cutoff_time
        )

        if channel_ids:
            query = query.filter(YouTubeVideo.channel_id.in_(channel_ids))

        youtube_videos = query.order_by(YouTubeVideo.published_at.desc()).all()

        videos = [
            {
                "type": "youtube",
                "id": video.video_id,
                "channel_id": video.channel_id,
                "title": video.title,
                "url": video.url,
                "content": (
                    video.transcript
                    if video.transcript and video.transcript != "__UNAVAILABLE__"
                    else (video.description or "")
                ),
                "description": video.description or "",
                "transcript": video.transcript,
                "published_at": video.published_at
            }
            for video in youtube_videos
        ]

        if limit:
            videos = videos[:limit]

        return videos

    def get_recent_youtube_articles_for_digest(
        self,
        hours: int = 24,
        limit: Optional[int] = None,
        channel_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        # Deprecated alias retained for backward compatibility.
        return self.get_recent_youtube_videos_for_digest(hours=hours, limit=limit, channel_ids=channel_ids)
    
    def upsert_video_digest(self, video_id: str, url: str, title: str, summary: str, published_at: Optional[datetime] = None) -> Digest:
        video_type = "youtube"
        digest_video_id = video_id
        digest_id = f"{video_type}:{digest_video_id}"
        existing = self.session.query(Digest).filter_by(id=digest_id).first()

        if published_at:
            if published_at.tzinfo is None:
                published_at = published_at.replace(tzinfo=timezone.utc)
            created_at = published_at
        else:
            created_at = datetime.now(timezone.utc)

        if existing:
            existing.url = url
            existing.title = title
            existing.summary = summary
            existing.created_at = created_at
            self.session.commit()
            return existing

        digest = Digest(
            id=digest_id,
            video_type=video_type,
            video_id=digest_video_id,
            url=url,
            title=title,
            summary=summary,
            created_at=created_at
        )
        self.session.add(digest)
        self.session.commit()
        return digest

    def upsert_digest(self, article_type: str, article_id: str, url: str, title: str, summary: str, published_at: Optional[datetime] = None) -> Digest:
        # Deprecated method retained for backward compatibility.
        return self.upsert_video_digest(
            video_id=article_id,
            url=url,
            title=title,
            summary=summary,
            published_at=published_at,
        )
    
    def get_recent_digests(self, hours: int = 24, channel_ids: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        cutoff_time = datetime.now(timezone.utc) - timedelta(hours=hours)
        query = self.session.query(Digest).filter(
            Digest.created_at >= cutoff_time
        )

        if channel_ids:
            allowed_youtube_ids = self.session.query(YouTubeVideo.video_id).filter(
                YouTubeVideo.channel_id.in_(channel_ids)
            )
            query = query.filter(
                or_(
                    Digest.video_type != "youtube",
                    Digest.video_id.in_(allowed_youtube_ids),
                )
            )

        digests = query.order_by(Digest.created_at.desc()).all()
        
        return [
            {
                "id": d.id,
                "video_type": d.video_type,
                "video_id": d.video_id,
                "url": d.url,
                "title": d.title,
                "summary": d.summary,
                "created_at": d.created_at
            }
            for d in digests
        ]

