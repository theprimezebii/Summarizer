import os
import json
import asyncio
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from backend.extractor import extract_content
from backend.analyzer import analyze_content, is_youtube_url
from backend.exporter import build_docx, build_pdf
from backend.db import db_status, save_summary, find_by_url, list_summaries, delete_summary, toggle_pin

app = FastAPI(title="Digest — Universal Link & Media Summarizer")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

ROOT_DIR = os.path.dirname(os.path.dirname(__file__))
FRONTEND_FILE = os.path.join(ROOT_DIR, "frontend", "index.html")
CACHE_FILE = "/tmp/cache.json" if os.environ.get("VERCEL") else os.path.join(os.path.dirname(__file__), "cache.json")


def load_cache() -> dict:
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_cache(cache: dict):
    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


CACHE = load_cache()


class SummarizeRequest(BaseModel):
    url: str


@app.get("/")
def serve_home():
    if os.path.exists(FRONTEND_FILE):
        return FileResponse(FRONTEND_FILE, headers={"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"})
    return {"status": "ok", "message": "Backend running."}


@app.get("/api/health")
def health():
    return {"status": "ok", "mongodb": db_status()}


@app.get("/api/summaries")
def get_summaries(limit: int = 50):
    if not db_status():
        return {"source": "local", "items": []}
    return {"source": "mongodb", "items": list_summaries(limit=limit)}


@app.delete("/api/summaries/{doc_id}")
def remove_summary(doc_id: str):
    try:
        ok = delete_summary(doc_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Summary not found.")
        return {"success": True, "id": doc_id}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.patch("/api/summaries/{doc_id}/pin")
def pin_summary(doc_id: str):
    try:
        res = toggle_pin(doc_id)
        if not res:
            raise HTTPException(status_code=404, detail="Summary not found.")
        return {"success": True, **res}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


def sse_event(event_type: str, payload: dict) -> str:
    return f"data: {json.dumps({'type': event_type, **payload})}\n\n"


@app.get("/api/summarize-stream")
async def summarize_stream(url: str, refresh: bool = False, mode: str = "summary"):
    url = url.strip()

    async def event_generator():
        if not url.startswith(("http://", "https://")):
            yield sse_event("error", {"detail": "Please enter a valid URL starting with http:// or https://"})
            return

        if not refresh:
            doc = await asyncio.to_thread(find_by_url, url, mode)
            if doc:
                yield sse_event("step", {"step": 1, "total": 1, "message": "Loaded instantly from MongoDB (0 API tokens used)"})
                yield sse_event("done", {
                    "success": True,
                    "id": doc.get("id"),
                    "pinned": doc.get("pinned", False),
                    "thumbnail": doc.get("thumbnail"),
                    "author": doc.get("author"),
                    "duration_seconds": doc.get("duration_seconds"),
                    "cached": True,
                    "source": "mongodb",
                    "data": doc.get("data", {}),
                })
                return
            if url in CACHE:
                yield sse_event("step", {"step": 1, "total": 1, "message": "Loaded instantly from cache (0 API tokens used)"})
                yield sse_event("done", {**CACHE[url], "cached": True})
                return

        try:
            if is_youtube_url(url):
                yield sse_event("step", {"step": 1, "total": 3, "message": "Fast-fetching YouTube metadata & description (no download)..."})
                extracted = await asyncio.to_thread(extract_content, url)
                link_count = len(extracted.get("links_in_description", []))
                yield sse_event("step", {"step": 2, "total": 3, "message": f"Found {link_count} link(s). Pulling transcript & summarizing with Gemini Flash-Lite..."})
            else:
                yield sse_event("step", {"step": 1, "total": 3, "message": "Extracting content, caption & embedded links..."})
                extracted = await asyncio.to_thread(extract_content, url)
                link_count = len(extracted.get("links_in_description", []))
                yield sse_event("step", {"step": 2, "total": 3, "message": f"Extracted from {extracted.get('platform', 'web')} ({link_count} links). Analyzing with Gemini Flash-Lite..."})

            if mode == "roadmap":
                from backend.analyzer import analyze_roadmap, fetch_youtube_transcript
                combined_parts = [
                    f"Title: {extracted.get('title') or ''}",
                    f"Author: {extracted.get('author') or ''}",
                    f"Description:{chr(10)}{extracted.get('description') or ''}",
                    f"Links:{chr(10)}" + chr(10).join(extracted.get("links_in_description") or []),
                    f"Page Text:{chr(10)}{extracted.get('page_text') or ''}",
                ]
                if is_youtube_url(url):
                    tr = await asyncio.to_thread(fetch_youtube_transcript, url)
                    if tr:
                        combined_parts.append(f"Transcript:{chr(10)}{tr}")
                combined_text = (chr(10) + chr(10)).join(combined_parts)
                result = await asyncio.to_thread(analyze_roadmap, combined_text, url, extracted.get("platform") or "YouTube")
            else:
                result = await asyncio.to_thread(analyze_content, extracted)

            yield sse_event("step", {"step": 3, "total": 3, "message": "Saving permanently to MongoDB..."})
            final_payload = {
                "success": True,
                "thumbnail": extracted.get("thumbnail"),
                "author": extracted.get("author"),
                "duration_seconds": extracted.get("duration_seconds"),
                "cached": False,
                "data": result,
            }

            saved_doc = await asyncio.to_thread(save_summary, url, final_payload)
            if saved_doc:
                final_payload["id"] = saved_doc.get("id")
                final_payload["pinned"] = saved_doc.get("pinned", False)
                final_payload["source"] = "mongodb"
            else:
                CACHE[url] = final_payload
                save_cache(CACHE)

            yield sse_event("done", final_payload)
        except Exception as e:
            yield sse_event("error", {"detail": f"Failed to process link: {str(e)}"})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/api/summarize")
def summarize(req: SummarizeRequest):
    url = req.url.strip()
    if not url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Please enter a valid URL starting with http:// or https://")
    doc = find_by_url(url)
    if doc:
        return {
            "success": True,
            "id": doc.get("id"),
            "pinned": doc.get("pinned", False),
            "thumbnail": doc.get("thumbnail"),
            "author": doc.get("author"),
            "duration_seconds": doc.get("duration_seconds"),
            "cached": True,
            "source": "mongodb",
            "data": doc.get("data", {}),
        }
    try:
        extracted = extract_content(url)
        result = analyze_content(extracted)
        payload = {
            "success": True,
            "thumbnail": extracted.get("thumbnail"),
            "author": extracted.get("author"),
            "duration_seconds": extracted.get("duration_seconds"),
            "cached": False,
            "data": result,
        }
        saved_doc = save_summary(url, payload)
        if saved_doc:
            payload["id"] = saved_doc.get("id")
            payload["pinned"] = saved_doc.get("pinned", False)
        return payload
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to process link: {str(e)}")


@app.post("/api/export/docx")
def export_docx(payload: dict):
    buf = build_docx(payload)
    title = (payload.get("data", {}).get("title") or "digest-summary")
    safe = "".join(c if c.isalnum() or c in "-_ " else "" for c in title).strip().replace(" ", "-")[:50] or "digest-summary"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{safe}.docx"'},
    )


@app.post("/api/export/pdf")
def export_pdf(payload: dict):
    buf = build_pdf(payload)
    title = (payload.get("data", {}).get("title") or "digest-summary")
    safe = "".join(c if c.isalnum() or c in "-_ " else "" for c in title).strip().replace(" ", "-")[:50] or "digest-summary"
    return StreamingResponse(
        buf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe}.pdf"'},
    )


# === Document Upload & Roadmap Endpoints ===
from fastapi import UploadFile, File, Form
import io

def extract_uploaded_text(filename: str, content: bytes) -> str:
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if ext == "pdf":
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(content))
        return chr(10).join((page.extract_text() or "") for page in reader.pages).strip()
    if ext == "docx":
        from docx import Document
        doc = Document(io.BytesIO(content))
        return chr(10).join(p.text for p in doc.paragraphs if p.text.strip()).strip()
    return content.decode("utf-8", errors="replace").strip()


@app.post("/api/upload-document")
async def upload_document(
    file: UploadFile = File(...),
    mode: str = Form("summary"),
):
    from backend.analyzer import analyze_content, analyze_roadmap
    from backend.db import save_summary

    raw = await file.read()
    if not raw:
        return {"error": "Empty file uploaded."}
    try:
        text = extract_uploaded_text(file.filename or "document.txt", raw)
    except Exception as e:
        return {"error": f"Could not read file: {e}"}

    if len(text) < 20:
        return {"error": "Could not extract enough readable text from this file."}

    if mode == "roadmap":
        data = analyze_roadmap(text, source_url=f"doc://{file.filename}", platform="Document")
    else:
        # Fallback to analyze_roadmap if document is empty or analyze_content expects (text, url, platform)
        try:
            data = analyze_content(text, f"doc://{file.filename}", "Document")
        except TypeError:
            data = analyze_content(text)

    payload = {
        "thumbnail": "",
        "author": file.filename or "Uploaded File",
        "cached": False,
        "data": data,
    }
    try:
        save_summary(f"doc://{file.filename}", payload, mode)
    except Exception:
        pass
    return payload


@app.post("/api/analyze-text")
async def analyze_text_endpoint(
    text: str = Form(...),
    mode: str = Form("summary"),
    title: str = Form("Pasted Notes"),
):
    from backend.analyzer import analyze_content, analyze_roadmap
    from backend.db import save_summary

    cleaned = (text or "").strip()
    if len(cleaned) < 20:
        return {"error": "Please paste at least 20 characters of text."}

    if mode == "roadmap":
        data = analyze_roadmap(cleaned, source_url=f"text://{title}", platform="Text Notes")
    else:
        extracted = {
            "url": f"text://{title}",
            "platform": "Text Notes",
            "title": title,
            "author": "",
            "text": cleaned,
            "transcript": cleaned,
            "links": [],
            "thumbnail": "",
            "media_path": None,
            "mode": mode,
        }
        data = analyze_content(extracted)

    payload = {
        "thumbnail": "",
        "author": title,
        "cached": False,
        "data": data,
    }
    try:
        save_summary(f"text://{title}", payload, mode)
    except Exception:
        pass
    return payload


# === Shareable Clean Page Routes ===
from fastapi.responses import FileResponse, JSONResponse
from pathlib import Path

_INDEX_FILE = Path(__file__).resolve().parent.parent / "frontend" / "index.html"

@app.get("/roadmap")
@app.get("/upload")
@app.get("/text")
@app.get("/view/{doc_id}")
def serve_spa_routes(doc_id: str = ""):
    return FileResponse(_INDEX_FILE, headers={"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"})

@app.get("/api/summaries/{doc_id}")
def get_summary_by_id(doc_id: str):
    from bson import ObjectId
    from backend.db import get_collection
    col = get_collection()
    if col is None:
        return JSONResponse({"error": "Database offline"}, status_code=503)
    try:
        doc = col.find_one({"_id": ObjectId(doc_id)})
    except Exception:
        return JSONResponse({"error": "Invalid ID"}, status_code=400)
    if not doc:
        return JSONResponse({"error": "Not found"}, status_code=404)
    doc["id"] = str(doc.pop("_id"))
    return {
        "id": doc["id"],
        "url": doc.get("url", ""),
        "thumbnail": doc.get("thumbnail", ""),
        "author": doc.get("author", ""),
        "pinned": bool(doc.get("pinned", False)),
        "cached": True,
        "data": doc.get("data", {}),
    }


# === Clean Shareable Paths: /summary/view/{ref} & /roadmap/view/{ref} ===
@app.get("/summary/view/{ref}")
@app.get("/roadmap/view/{ref}")
def serve_typed_view(ref: str):
    from pathlib import Path
    from fastapi.responses import FileResponse
    return FileResponse(Path(__file__).resolve().parent.parent / "frontend" / "index.html", headers={"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"})
