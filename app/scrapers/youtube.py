from datetime import datetime, timedelta, timezone
from typing import List, Optional
import os
import json
import re
import logging

import feedparser
import requests
from pydantic import BaseModel
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import TranscriptsDisabled, NoTranscriptFound
from youtube_transcript_api.proxies import WebshareProxyConfig


logger = logging.getLogger(__name__)


class Transcript(BaseModel):
    text: str


class ChannelVideo(BaseModel):
    title: str
    url: str
    video_id: str
    published_at: datetime
    description: str
    transcript: Optional[str] = None


class YouTubeScraper:
    def __init__(self):
        proxy_config = None
        proxy_username = os.getenv("PROXY_USERNAME")
        proxy_password = os.getenv("PROXY_PASSWORD")
        
        if proxy_username and proxy_password:
            proxy_config = WebshareProxyConfig(
                proxy_username=proxy_username,
                proxy_password=proxy_password
            )
        
        self.transcript_api = YouTubeTranscriptApi(proxy_config=proxy_config)

    def _get_rss_url(self, channel_id: str) -> str:
        return f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"

    def _get_channel_videos_url(self, channel_id: str) -> str:
        return f"https://www.youtube.com/channel/{channel_id}/videos?hl=en&gl=US&persist_hl=1"

    def _extract_video_id(self, video_url: str) -> str:
        if "youtube.com/watch?v=" in video_url:
            return video_url.split("v=")[1].split("&")[0]
        if "youtube.com/shorts/" in video_url:
            return video_url.split("shorts/")[1].split("?")[0]
        if "youtu.be/" in video_url:
            return video_url.split("youtu.be/")[1].split("?")[0]
        return video_url

    def get_transcript(self, video_id: str) -> Optional[Transcript]:
        try:
            transcript = self.transcript_api.fetch(video_id)
            text = " ".join([snippet.text for snippet in transcript.snippets])
            return Transcript(text=text)
        except (TranscriptsDisabled, NoTranscriptFound):
            return None
        except Exception:
            return None

    def _parse_relative_published_time(self, text: str, now: datetime) -> Optional[datetime]:
        if not text:
            return None

        normalized = text.strip().lower()
        normalized = normalized.replace("streamed ", "")

        match = re.search(r"(\d+)\s+(minute|minutes|hour|hours|day|days|week|weeks|month|months)\s+ago", normalized)
        if not match:
            return None

        value = int(match.group(1))
        unit = match.group(2)

        if unit.startswith("minute"):
            return now - timedelta(minutes=value)
        if unit.startswith("hour"):
            return now - timedelta(hours=value)
        if unit.startswith("day"):
            return now - timedelta(days=value)
        if unit.startswith("week"):
            return now - timedelta(weeks=value)
        if unit.startswith("month"):
            return now - timedelta(days=value * 30)
        return None

    def _iter_video_renderers(self, obj):
        if isinstance(obj, dict):
            if "videoRenderer" in obj and isinstance(obj["videoRenderer"], dict):
                yield obj["videoRenderer"]
            for value in obj.values():
                yield from self._iter_video_renderers(value)
        elif isinstance(obj, list):
            for item in obj:
                yield from self._iter_video_renderers(item)

    def _extract_renderer_description(self, renderer: dict) -> str:
        snippet_runs = ((renderer.get("descriptionSnippet") or {}).get("runs") or [])
        if snippet_runs:
            return "".join(run.get("text", "") for run in snippet_runs).strip()

        detailed_snippets = renderer.get("detailedMetadataSnippets") or []
        for snippet in detailed_snippets:
            snippet_text_runs = (((snippet.get("snippetText") or {}).get("runs")) or [])
            if snippet_text_runs:
                text = "".join(run.get("text", "") for run in snippet_text_runs).strip()
                if text:
                    return text

        return ""

    def _fetch_videos_from_channel_page(self, channel_id: str, hours: int) -> list[ChannelVideo]:
        now = datetime.now(timezone.utc)
        cutoff_time = now - timedelta(hours=hours)

        response = requests.get(
            self._get_channel_videos_url(channel_id),
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=30,
        )
        response.raise_for_status()
        html = response.text

        match = re.search(r"var ytInitialData = (\{.*?\});</script>", html, re.DOTALL)
        if not match:
            return []

        try:
            initial_data = json.loads(match.group(1))
        except json.JSONDecodeError:
            return []

        videos: list[ChannelVideo] = []
        seen_ids = set()

        for renderer in self._iter_video_renderers(initial_data):
            video_id = renderer.get("videoId")
            if not video_id or video_id in seen_ids:
                continue

            navigation = (((renderer.get("navigationEndpoint") or {}).get("commandMetadata") or {}).get("webCommandMetadata") or {})
            url_path = navigation.get("url", "")
            if "/shorts/" in url_path:
                continue

            published_text = ((renderer.get("publishedTimeText") or {}).get("simpleText") or "")
            published_time = self._parse_relative_published_time(published_text, now)
            if not published_time or published_time < cutoff_time:
                continue

            title_runs = ((renderer.get("title") or {}).get("runs") or [])
            title = title_runs[0].get("text", "") if title_runs else ""
            if not title:
                continue

            url = f"https://www.youtube.com/watch?v={video_id}"
            description = self._extract_renderer_description(renderer)
            videos.append(ChannelVideo(
                title=title,
                url=url,
                video_id=video_id,
                published_at=published_time,
                description=description
            ))
            seen_ids.add(video_id)

        return videos

    def get_latest_videos(self, channel_id: str, hours: int = 24) -> list[ChannelVideo]:
        feed = feedparser.parse(self._get_rss_url(channel_id))
        cutoff_time = datetime.now(timezone.utc) - timedelta(hours=hours)
        videos = []

        if feed.entries:
            for entry in feed.entries:
                if "/shorts/" in entry.link:
                    continue
                published_time = datetime(*entry.published_parsed[:6], tzinfo=timezone.utc)
                if published_time >= cutoff_time:
                    video_id = self._extract_video_id(entry.link)
                    videos.append(ChannelVideo(
                        title=entry.title,
                        url=entry.link,
                        video_id=video_id,
                        published_at=published_time,
                        description=entry.get("summary", "")
                    ))
            return videos

        status_code = getattr(feed, "status", None)
        if status_code == 404:
            logger.debug(
                "RSS feed unavailable for channel %s (status=%s). Falling back to channel page parsing.",
                channel_id,
                status_code,
            )
        else:
            logger.warning(
                "RSS feed unavailable for channel %s (status=%s). Falling back to channel page parsing.",
                channel_id,
                status_code,
            )
        try:
            return self._fetch_videos_from_channel_page(channel_id=channel_id, hours=hours)
        except Exception as exc:
            logger.error("Fallback channel page parsing failed for %s: %s", channel_id, exc)
            return []

    def scrape_channel(self, channel_id: str, hours: int = 150) -> list[ChannelVideo]:
        videos = self.get_latest_videos(channel_id, hours)
        result = []
        for video in videos:
            transcript = self.get_transcript(video.video_id)
            result.append(video.model_copy(update={"transcript": transcript.text if transcript else None}))
        return result
    

