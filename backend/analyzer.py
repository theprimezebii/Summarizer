import os
import re
import time
from typing import List
from pydantic import BaseModel, Field
from google import genai
from google.genai import types
from dotenv import load_dotenv
from youtube_transcript_api import YouTubeTranscriptApi

load_dotenv()

MIME_MAP = {
    ".mp3": "audio/mp3",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".flac": "audio/flac",
    ".aac": "audio/aac",
    ".m4a": "audio/mp4",
    ".mp4": "video/mp4",
    ".webm": "audio/webm",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
}


class LinkItem(BaseModel):
    url: str = Field(description="URL found in description, text, or transcript.")
    category: str = Field(description="Tool, Resource, Social, GitHub, Article, Product, Other")
    context: str = Field(description="Brief note on what this link is for.")


class CategoryGroup(BaseModel):
    category_name: str = Field(description="Short category heading.")
    items: List[str] = Field(description="Specific points under this category.")


class AnalysisResult(BaseModel):
    title: str
    platform: str
    source_type: str
    summary: str = Field(description="Concise 2-4 sentence overview.")
    key_points: List[str] = Field(description="Most important takeaways.")
    links_and_resources: List[LinkItem] = Field(description="All URLs found or mentioned.")
    categories: List[CategoryGroup] = Field(description="Extracted items by category.")


def is_youtube_url(url: str) -> bool:
    return any(domain in url.lower() for domain in ("youtube.com/", "youtu.be/"))


def get_youtube_id(url: str) -> str | None:
    match = re.search(r"(?:v=|youtu\.be/|shorts/)([A-Za-z0-9_-]{11})", url)
    return match.group(1) if match else None


def fetch_youtube_transcript(url: str) -> str:
    video_id = get_youtube_id(url)
    if not video_id:
        return ""
    try:
        ytt_api = YouTubeTranscriptApi()
        transcript = ytt_api.fetch(video_id)
        return " ".join(snippet.text for snippet in transcript)[:8000]
    except Exception:
        return ""


def generate_with_fallback(client: genai.Client, primary_model: str, contents: list):
    models_to_try = [primary_model]
    for fb in ("gemini-3.1-flash-lite",):
        if fb not in models_to_try:
            models_to_try.append(fb)

    last_error = None
    for model_name in models_to_try:
        try:
            return client.models.generate_content(
                model=model_name,
                contents=contents,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=AnalysisResult,
                ),
            )
        except Exception as e:
            last_error = e
            msg = str(e)
            if any(code in msg for code in ("503", "504", "429", "UNAVAILABLE", "DEADLINE_EXCEEDED")):
                time.sleep(1.5)
                continue
            raise
    raise last_error


def analyze_content(extracted: dict) -> dict:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY is missing in your .env file.")

    client = genai.Client(
        api_key=api_key,
        http_options={"timeout": 60_000},
    )
    model_name = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

    media_path = extracted.get("media_path")
    source_url = extracted.get("url", "")
    uploaded_file = None

    try:
        transcript_text = ""
        if is_youtube_url(source_url):
            transcript_text = fetch_youtube_transcript(source_url)

        metadata_block = f"""Analyze this content and return clean categorized JSON.

Title: {extracted.get('title')}
Platform: {extracted.get('platform')}
Source URL: {source_url}
Author: {extracted.get('author')}

Description:
{(extracted.get('description') or '')[:2500]}

URLs in Description:
{chr(10).join(extracted.get('links_in_description', [])) or 'None'}

Transcript:
{transcript_text or 'Not available'}

Page Text:
{(extracted.get('page_text') or '')[:4000]}

Tasks:
1. 2-4 sentence summary.
2. Key points (concise).
3. All URLs found + any tools/sites mentioned.
4. Group takeaways into clear categories."""

        contents = []

        if not is_youtube_url(source_url) and media_path and os.path.exists(media_path):
            ext = os.path.splitext(media_path)[1].lower()
            mime_type = MIME_MAP.get(ext, "audio/mp4")
            try:
                uploaded_file = client.files.upload(
                    file=media_path,
                    config=types.UploadFileConfig(mime_type=mime_type),
                )
                while uploaded_file.state.name == "PROCESSING":
                    time.sleep(2)
                    uploaded_file = client.files.get(name=uploaded_file.name)
                if uploaded_file.state.name == "ACTIVE":
                    contents.append(uploaded_file)
            except Exception:
                pass

        contents.append(metadata_block)
        response = generate_with_fallback(client, model_name, contents)
        return AnalysisResult.model_validate_json(response.text).model_dump()

    finally:
        if uploaded_file:
            try:
                client.files.delete(name=uploaded_file.name)
            except Exception:
                pass
        if media_path and os.path.exists(media_path):
            try:
                os.remove(media_path)
            except Exception:
                pass


def analyze_roadmap(text: str, source_url: str = "", platform: str = "Web") -> dict:
    """Force a structured phase-by-phase roadmap with ordered steps and resource links."""
    prompt = f"""You are an expert curriculum designer and technical writer.
Analyze the following content and convert it into a clear, actionable, step-by-step ROADMAP.

Source URL: {source_url}
Platform: {platform}

Return ONLY valid JSON with this exact structure (no markdown fences):
{{
  "title": "Clear title of the roadmap or topic",
  "platform": "{platform}",
  "source_type": "Roadmap",
  "summary": "2-3 sentence overview of who this roadmap is for and what they will achieve.",
  "key_points": [
    "Concise high-impact takeaway 1",
    "Concise high-impact takeaway 2"
  ],
  "categories": [
    {{
      "category_name": "Phase 1: Foundations (e.g. Week 1-2)",
      "items": [
        "Step 1: What to learn and practice",
        "Step 2: Hands-on task or mini-project"
      ]
    }}
  ],
  "roadmap_phases": [
    {{
      "phase": "Phase 1",
      "title": "Foundations",
      "duration": "1-2 weeks",
      "goal": "Short goal statement for this phase",
      "steps": [
        "Learn X concept",
        "Practice Y hands-on lab"
      ],
      "resources": [
        {{
          "title": "Resource name",
          "url": "https://example.com",
          "type": "Course / Tool / Docs"
        }}
      ]
    }}
  ],
  "links_and_resources": [
    {{
      "category": "Resource",
      "url": "https://example.com",
      "context": "How this resource is used in the roadmap"
    }}
  ]
}}

Rules:
- Put phases in strict logical learning order (beginner -> intermediate -> advanced / projects).
- Include every real URL mentioned in the content. For well-known tools/courses explicitly named (e.g. Wireshark, Professor Messer, PortSwigger), include their official homepage URL.
- Make every step concrete and actionable.

Content:
{text[:18000]}
"""
    import json
    from google import genai
    import os
    client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
    models_to_try = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite")
    last_err = None
    for model_name in models_to_try:
        try:
            resp = client.models.generate_content(model=model_name, contents=prompt)
            raw = (resp.text or "").strip()
            if raw.startswith("```"):
                raw = raw.split(chr(10), 1)[-1]
                if raw.endswith("```"):
                    raw = raw.rsplit("```", 1)[0]
            data = json.loads(raw.strip())
            if not isinstance(data.get("roadmap_phases"), list):
                data["roadmap_phases"] = []
            return data
        except Exception as e:
            last_err = e
    raise RuntimeError(f"Failed to generate roadmap: {last_err}")
