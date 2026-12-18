import os
from datetime import datetime, timezone
from pymongo import MongoClient, DESCENDING
from dotenv import load_dotenv

load_dotenv()

MONGODB_URI = os.getenv("MONGODB_URI", "").strip()
DB_NAME = os.getenv("MONGODB_DB", "digest_app")

_client = None
_collection = None


def get_collection():
    global _client, _collection
    if not MONGODB_URI or "PASTE_YOUR_MONGODB_URI_HERE" in MONGODB_URI:
        return None
    if _collection is None:
        try:
            _client = MongoClient(
                MONGODB_URI,
                serverSelectionTimeoutMS=5000,
                connectTimeoutMS=5000,
                socketTimeoutMS=5000,
            )
            _client.admin.command("ping")
            _collection = _client[DB_NAME]["summaries"]
            try:
                _collection.drop_index("url_1")
            except Exception:
                pass
            _collection.create_index("cache_key", unique=True, sparse=True)
            _collection.create_index([("pinned", DESCENDING), ("created_at", DESCENDING)])
        except Exception as e:
            print(f"[MongoDB] Connection failed: {e}")
            _client = None
            _collection = None
            return None
    return _collection


def db_status() -> bool:
    return get_collection() is not None


def save_summary(url: str, payload: dict, mode: str = None) -> dict | None:
    col = get_collection()
    if col is None:
        return None
    try:
        now = datetime.now(timezone.utc).isoformat()
        d = payload.get("data", {})
        if not mode:
            is_rm = bool(d.get("roadmap_phases")) or "roadmap" in str(d.get("source_type", "")).lower()
            mode = "roadmap" if is_rm else "summary"
        cache_key = f"{url}::{mode}"
        doc = {
            "url": url,
            "mode": mode,
            "cache_key": cache_key,
            "title": payload.get("data", {}).get("title", url),
            "platform": payload.get("data", {}).get("platform", "web"),
            "thumbnail": payload.get("thumbnail", ""),
            "author": payload.get("author", ""),
            "duration_seconds": payload.get("duration_seconds"),
            "data": payload.get("data", {}),
            "updated_at": now,
        }
        col.update_one(
            {"cache_key": cache_key},
            {"$set": doc, "$setOnInsert": {"created_at": now, "pinned": False}},
            upsert=True,
        )
        saved = col.find_one({"cache_key": cache_key})
        if saved:
            saved["id"] = str(saved.pop("_id"))
        return saved
    except Exception as e:
        print(f"[MongoDB] save_summary failed: {e}")
        return None


def find_by_url(url: str, mode: str = "summary") -> dict | None:
    col = get_collection()
    if col is None:
        return None
    try:
        doc = col.find_one({"cache_key": f"{url}::{mode}"})
        if not doc and mode == "summary":
            legacy = col.find_one({"url": url, "mode": {"$exists": False}})
            if legacy and not legacy.get("data", {}).get("roadmap_phases"):
                doc = legacy
        if doc:
            doc["id"] = str(doc.pop("_id"))
        return doc
    except Exception as e:
        print(f"[MongoDB] find_by_url failed: {e}")
        return None


def list_summaries(limit: int = 50) -> list[dict]:
    col = get_collection()
    if col is None:
        return []
    try:
        docs = list(
            col.find(
                {},
                {
                    "_id": 1, "url": 1, "mode": 1, "title": 1, "platform": 1,
                    "pinned": 1, "created_at": 1, "data": 1,
                    "thumbnail": 1, "author": 1,
                },
            )
            .sort([("pinned", DESCENDING), ("created_at", DESCENDING)])
            .limit(limit)
        )
        for d in docs:
            d["id"] = str(d.pop("_id"))
        return docs
    except Exception as e:
        print(f"[MongoDB] list_summaries failed: {e}")
        return []


def delete_summary(doc_id: str) -> bool:
    from bson import ObjectId
    col = get_collection()
    if col is None:
        return False
    try:
        res = col.delete_one({"_id": ObjectId(doc_id)})
        return res.deleted_count > 0
    except Exception as e:
        print(f"[MongoDB] delete_summary failed: {e}")
        return False


def toggle_pin(doc_id: str) -> dict | None:
    from bson import ObjectId
    col = get_collection()
    if col is None:
        return None
    try:
        doc = col.find_one({"_id": ObjectId(doc_id)})
        if not doc:
            return None
        new_val = not doc.get("pinned", False)
        col.update_one({"_id": ObjectId(doc_id)}, {"$set": {"pinned": new_val}})
        return {"id": doc_id, "pinned": new_val}
    except Exception as e:
        print(f"[MongoDB] toggle_pin failed: {e}")
        return None
