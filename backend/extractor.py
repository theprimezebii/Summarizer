import os
import re
import uuid
import httpx
from bs4 import BeautifulSoup
import yt_dlp

DOWNLOAD_DIR = os.path.join(os.path.dirname(__file__), "downloads")
if os.environ.get("VERCEL"):
    DOWNLOAD_DIR = "/tmp/downloads"
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

URL_REGEX = re.compile(r'https?://[^\s<>"\')]+')


def is_youtube_url(url: str) -> bool:
    return any(d in url.lower() for d in ("youtube.com/", "youtu.be/"))


def extract_urls(text: str) -> list[str]:
    if not text:
        return []
    found = URL_REGEX.findall(text)
    cleaned = [u.rstrip('.,;:!?') for u in found]
    return list(dict.fromkeys(cleaned))


def extract_with_ytdlp(url: str) -> dict:
    yt_fast = is_youtube_url(url)
    job_id = str(uuid.uuid4())[:8]
    outtmpl = os.path.join(DOWNLOAD_DIR, f"{job_id}.%(ext)s")

    ydl_opts = {
        "outtmpl": outtmpl,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "cachedir": False,
        "skip_download": yt_fast,
    }
    if not yt_fast:
        ydl_opts["format"] = "bestaudio/best"

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=not yt_fast)
        downloaded_path = None if yt_fast else ydl.prepare_filename(info)

    description = info.get("description") or ""
    links = extract_urls(description)

    return {
        "source_type": "video" if yt_fast else "video_or_audio",
        "platform": info.get("extractor_key") or "unknown",
        "url": url,
        "title": info.get("title") or "",
        "author": info.get("uploader") or info.get("channel") or "",
        "description": description,
        "tags": info.get("tags") or [],
        "links_in_description": links,
        "thumbnail": info.get("thumbnail") or "",
        "duration_seconds": info.get("duration"),
        "media_path": downloaded_path if (downloaded_path and os.path.exists(downloaded_path)) else None,
        "page_text": "",
    }


def extract_webpage(url: str) -> dict:
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    resp = httpx.get(url, headers=headers, follow_redirects=True, timeout=15.0)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "nav", "footer"]):
        tag.decompose()

    title = soup.title.string.strip() if soup.title and soup.title.string else ""
    og_desc = soup.find("meta", attrs={"property": "og:description"})
    description = og_desc["content"].strip() if og_desc and og_desc.get("content") else ""
    og_img = soup.find("meta", attrs={"property": "og:image"})
    thumbnail = og_img["content"].strip() if og_img and og_img.get("content") else ""

    text = " ".join(soup.get_text(separator=" ").split())[:12000]
    links = list(dict.fromkeys(
        [a["href"] for a in soup.find_all("a", href=True) if a["href"].startswith("http")]
        + extract_urls(text)
    ))[:40]

    return {
        "source_type": "article",
        "platform": "web",
        "url": url,
        "title": title,
        "author": "",
        "description": description,
        "tags": [],
        "links_in_description": links,
        "thumbnail": thumbnail,
        "duration_seconds": None,
        "media_path": None,
        "page_text": text,
    }


def extract_content(url: str) -> dict:
    try:
        return extract_with_ytdlp(url)
    except Exception:
        return extract_webpage(url)
