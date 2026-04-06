from typing import List, Optional
from pydantic import BaseModel


class EmailIntroduction(BaseModel):
    greeting: str
    introduction: str


class RankedVideoDetail(BaseModel):
    digest_id: str
    rank: int
    relevance_score: float
    title: str
    summary: str
    url: str
    video_type: str
    reasoning: Optional[str] = None


class EmailDigestResponse(BaseModel):
    introduction: EmailIntroduction
    videos: List[RankedVideoDetail]
    needs_manual_watch: List[RankedVideoDetail] = []
    total_ranked: int
    top_n: int

    @property
    def articles(self) -> List[RankedVideoDetail]:
        # Backward-compatible alias for older call sites.
        return self.videos
    
    def to_markdown(self) -> str:
        markdown = f"{self.introduction.greeting}\n\n"
        markdown += f"{self.introduction.introduction}\n\n"
        markdown += "---\n\n"
        
        for video in self.videos:
            markdown += f"## {video.title}\n\n"
            markdown += f"{video.summary}\n\n"
            markdown += f"[Watch on YouTube →]({video.url})\n\n"
            markdown += "---\n\n"

        if self.needs_manual_watch:
            markdown += "## Needs Manual Watch\n\n"
            markdown += "These uploads did not have enough reliable text for a full summary.\n\n"
            for video in self.needs_manual_watch:
                markdown += f"- [{video.title}]({video.url})\n"
            markdown += "\n"
        
        return markdown

