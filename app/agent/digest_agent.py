import os
import re
from typing import Optional
from pydantic import BaseModel
from dotenv import load_dotenv
from app.agent.llm_client import chat_json

load_dotenv()


class DigestOutput(BaseModel):
    title: str
    summary: str

class ChunkPointsOutput(BaseModel):
    points: list[str]

CHUNK_PROMPT = """You are the AI Powered Content Concierge, an expert assistant that extracts detailed points from YouTube transcripts.

Your role is to capture every major topic discussed in a transcript chunk.

Guidelines:
- Extract detailed bullet points from this chunk.
- Keep only high-signal points: major events, key claims, decisions, impacts, and outcomes.
- Skip low-value chatter: greetings, sponsor reads, subscribe prompts, banter, and repeated filler.
- Each point should be concrete and specific, with enough detail to stand alone.
- Source text may be multilingual or code-switched (for example Hindi/Urdu/English mixed together).
- Output points in English only.
- Use a neutral, formal news-analysis tone; avoid slang, jokes, and hype language.
- Do not invent facts not present in the text.
- Return ONLY valid JSON with key: points (array of strings)."""

MERGE_PROMPT = """You are the AI Powered Content Concierge, an expert assistant that writes detailed final summaries.

You will receive a title and many extracted points from transcript chunks.

Requirements:
- Produce a concise title (5-10 words).
- Produce 8 to 12 markdown summary bullets.
- Prioritize only the most important events/topics in the input points.
- Merge related points instead of listing near-duplicates.
- Each bullet should be detailed but concise (maximum 2 sentences).
- Avoid duplicate bullets and vague filler.
- Source can be multilingual; final output must be English only.
- Tone must be formal and informative; no slang, memes, or conversational asides.
- Do not include calls-to-action or channel language (for example subscribe prompts).
- If uncertainty exists, state it explicitly instead of guessing.

Return ONLY valid JSON with keys: title, summary."""


class DigestAgent:
    def __init__(self):
        provider = os.getenv("SUMMARY_LLM_PROVIDER", "").strip().lower()
        if provider == "gemini" or (not provider and os.getenv("GEMINI_API_KEY", "").strip()):
            default_model = os.getenv("GEMINI_MODEL", "gemini-1.5-flash")
        else:
            default_model = os.getenv("GROQ_MODEL", "llama-3.1-8b-instant")

        self.model = os.getenv("SUMMARY_LLM_MODEL", default_model).strip() or default_model
        self.chunk_prompt = CHUNK_PROMPT
        self.merge_prompt = MERGE_PROMPT

    def _chunk_content(self, content: str, max_chars: int = 3200, overlap: int = 250) -> list[str]:
        text = re.sub(r"\s+", " ", (content or "").strip())
        if not text:
            return []

        chunks = []
        start = 0
        while start < len(text):
            end = min(start + max_chars, len(text))
            if end < len(text):
                split_candidates = [
                    text.rfind(". ", start, end),
                    text.rfind("? ", start, end),
                    text.rfind("! ", start, end),
                    text.rfind("; ", start, end),
                ]
                split_at = max(split_candidates)
                if split_at > start + int(max_chars * 0.6):
                    end = split_at + 1

            chunk = text[start:end].strip()
            if chunk:
                chunks.append(chunk)

            if end >= len(text):
                break
            start = max(end - overlap, start + 1)

        return chunks

    def _extract_chunk_points(self, title: str, chunk: str, video_type: str) -> list[str]:
        user_prompt = (
            f"Extract detailed points for this {video_type} transcript chunk.\n"
            f"Title: {title}\n"
            f"Chunk:\n{chunk}"
        )

        data = chat_json(
            model=self.model,
            temperature=0.2,
            system_prompt=self.chunk_prompt,
            user_prompt=user_prompt,
        )

        parsed = ChunkPointsOutput(**data)
        points = []
        seen = set()
        for p in parsed.points:
            line = str(p).strip()
            if not line:
                continue
            key = re.sub(r"\s+", " ", line.lower())
            if key in seen:
                continue
            seen.add(key)
            points.append(line)
        return points

    def _merge_points(self, title: str, points: list[str], video_type: str) -> DigestOutput:
        joined_points = "\n".join(f"- {p}" for p in points)
        user_prompt = (
            f"Create a final detailed digest for this {video_type}.\n"
            f"Original title: {title}\n"
            f"Extracted points:\n{joined_points}"
        )

        data = chat_json(
            model=self.model,
            temperature=0.3,
            system_prompt=self.merge_prompt,
            user_prompt=user_prompt,
        )

        if isinstance(data, dict) and isinstance(data.get("summary"), list):
            data["summary"] = "\n".join(str(item).strip() for item in data["summary"] if str(item).strip())

        return DigestOutput(**data)

    def generate_digest(self, title: str, content: str, video_type: str) -> Optional[DigestOutput]:
        try:
            chunks = self._chunk_content(content)
            if not chunks:
                return None

            all_points = []
            seen_points = set()

            for chunk in chunks:
                try:
                    points = self._extract_chunk_points(title, chunk, video_type)
                except Exception:
                    points = []

                for point in points:
                    key = re.sub(r"\s+", " ", point.lower())
                    if key in seen_points:
                        continue
                    seen_points.add(key)
                    all_points.append(point)

            if not all_points:
                return None

            return self._merge_points(title, all_points, video_type)
        except Exception as e:
            print(f"Error generating YouTube digest: {e}")
            return None

