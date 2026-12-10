import asyncio
import hashlib
import logging
import math
import os
import threading
import time
import uuid
from collections import defaultdict, deque
from typing import Annotated, List, Literal

from fastapi import (BackgroundTasks, Depends, FastAPI, File, HTTPException, Query, Request, UploadFile,
                     WebSocket, WebSocketDisconnect)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator
from sqlalchemy import func, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database import Base, engine, get_db
from models import CatFlag, StrayCat

Base.metadata.create_all(bind=engine)

UPLOAD_DIR = "./uploads"
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".mp4", ".webm", ".mov", ".m4v"}
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
CHUNK_SIZE = 1024 * 1024

# Created at startup (import time) because StaticFiles checks the directory when it is mounted.
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = FastAPI(title="Stray Animal Rescue Local API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")

logger = logging.getLogger("strayrescue.live")


# ---------- Abuse protection ----------

def _parse_limit(env_name: str, default: str) -> tuple[int, float]:
    """Read a "<count>/<seconds>" limit such as "5/600" from the environment."""
    raw = os.getenv(env_name, default)
    try:
        count, seconds = raw.split("/", 1)
        count, seconds = int(count), float(seconds)
        if count < 1 or seconds <= 0:
            raise ValueError
    except ValueError:
        raise RuntimeError(f"{env_name} must look like '5/600' (count/seconds), got {raw!r}")
    return count, seconds


class RateLimiter:
    """In-memory sliding-window limiter keyed by client address.

    State lives in this process only: it resets on restart and is not shared between workers.
    """

    def __init__(self, name: str, limit: int, window_seconds: float):
        self.name = name
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, hits: deque, now: float):
        while hits and hits[0] <= now - self.window:
            hits.popleft()

    def retry_after(self, key: str) -> int:
        """Seconds until `key` may act again; 0 when it is under the limit."""
        now = time.monotonic()
        with self._lock:
            hits = self._hits.get(key)
            if not hits:
                return 0
            self._prune(hits, now)
            if len(hits) < self.limit:
                if not hits:
                    del self._hits[key]
                return 0
            return max(1, math.ceil(hits[0] + self.window - now))

    def hit(self, key: str):
        with self._lock:
            self._hits[key].append(time.monotonic())

    def reset(self):
        with self._lock:
            self._hits.clear()


REPORT_LIMIT = RateLimiter("reports", *_parse_limit("RATE_LIMIT_REPORTS", "5/600"))
UPLOAD_LIMIT = RateLimiter("uploads", *_parse_limit("RATE_LIMIT_UPLOADS", "40/600"))
FLAG_LIMIT = RateLimiter("flags", *_parse_limit("RATE_LIMIT_FLAGS", "20/600"))

FLAG_HIDE_THRESHOLD = max(1, int(os.getenv("FLAG_HIDE_THRESHOLD", "3")))
# Salt for hashing reporter addresses; set a stable secret in production so hashes survive restarts.
FLAG_SALT = os.getenv("FLAG_SALT") or uuid.uuid4().hex


def client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _wait_text(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} second{'s' if seconds != 1 else ''}"
    minutes = math.ceil(seconds / 60)
    return f"{minutes} minute{'s' if minutes != 1 else ''}"


def enforce(limiter: RateLimiter, what: str):
    """Dependency factory: rejects with 429 when the caller is over `limiter`'s limit.

    It only checks; endpoints call limiter.hit() once the action has succeeded, so rejected
    or invalid requests don't use up the allowance.
    """

    def dependency(request: Request) -> str:
        key = client_key(request)
        wait = limiter.retry_after(key)
        if wait:
            raise HTTPException(
                status_code=429,
                detail=f"Too many {what}. Please wait {_wait_text(wait)} and try again.",
                headers={"Retry-After": str(wait)},
            )
        return key

    return dependency


def reporter_hash(key: str) -> str:
    return hashlib.sha256(f"{FLAG_SALT}:{key}".encode()).hexdigest()[:32]


def flag_counts(db: Session, cat_ids=None) -> dict[str, int]:
    """Number of distinct reporters who flagged each cat."""
    query = db.query(CatFlag.cat_id, func.count(func.distinct(CatFlag.reporter))).group_by(CatFlag.cat_id)
    if cat_ids is not None:
        query = query.filter(CatFlag.cat_id.in_(list(cat_ids)))
    return {cat_id: count for cat_id, count in query.all()}


# ---------- Live updates (WebSocket) ----------

class ConnectionManager:
    """Tracks open /ws/live sockets and drops any that fail or stall on send."""

    SEND_TIMEOUT_SECONDS = 5

    def __init__(self):
        self.active: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active.add(websocket)

    def disconnect(self, websocket: WebSocket):
        self.active.discard(websocket)

    async def _send(self, websocket: WebSocket, message: dict) -> bool:
        try:
            await asyncio.wait_for(websocket.send_json(message), timeout=self.SEND_TIMEOUT_SECONDS)
            return True
        except Exception:
            return False

    async def broadcast(self, message: dict):
        sockets = list(self.active)
        if not sockets:
            return
        # Send concurrently so one slow client can't hold up the rest.
        results = await asyncio.gather(*(self._send(ws, message) for ws in sockets))
        dead = [ws for ws, ok in zip(sockets, results) if not ok]
        for ws in dead:
            self.disconnect(ws)
            try:
                await ws.close()
            except Exception:
                pass
        if dead:
            logger.info("Removed %d dead live connection(s); %d remaining", len(dead), len(self.active))


manager = ConnectionManager()


@app.websocket("/ws/live")
async def live_updates(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        # The feed is server -> client only; reading keeps the socket open and notices disconnects.
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(websocket)


@app.get("/")
def read_index():
    return FileResponse("index.html")


@app.get("/health")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse(status_code=503, content={"status": "error", "database": "unavailable"})
    return {"status": "ok", "database": "ok", "live_clients": len(manager.active)}


# ---------- Schemas ----------

Status = Literal["needs_help", "in_progress", "rescued"]
Urgency = Literal["low", "medium", "high"]
MediaUrl = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2048)]


class StrayCatCreate(BaseModel):
    condition_description: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)
    ]
    media_urls: List[MediaUrl] = Field(default_factory=list, max_length=10)
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    lon: float = Field(ge=-180, le=180, allow_inf_nan=False)
    status: Status = "needs_help"
    urgency: Urgency = "medium"

    @model_validator(mode="before")
    @classmethod
    def _flatten_location(cls, data):
        # Backward compatibility: older clients (the seed scripts) send {"location": {"lat", "lon"}}.
        if isinstance(data, dict) and isinstance(data.get("location"), dict):
            data = {**data}
            loc = data.pop("location")
            data.setdefault("lat", loc.get("lat"))
            data.setdefault("lon", loc.get("lon"))
        return data

    @field_validator("media_urls")
    @classmethod
    def _check_urls(cls, urls: List[str]) -> List[str]:
        for url in urls:
            if not url.lower().startswith(("http://", "https://")):
                raise ValueError(f"media URL must start with http:// or https://: {url!r}")
        return urls


class StatusUpdate(BaseModel):
    status: Status


class FlagCreate(BaseModel):
    reason: Literal["fake", "resolved"]


# ---------- Helpers ----------

def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2)
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c


# ---------- Cats ----------

@app.get("/cats/report/allowance")
def report_allowance(request: Request):
    """Lets the client check the report limit before uploading media for a report."""
    wait = REPORT_LIMIT.retry_after(client_key(request))
    return {"allowed": wait == 0, "retry_after": wait,
            "detail": f"Too many reports. Please wait {_wait_text(wait)} and try again." if wait else None}


@app.post("/cats/report", status_code=201)
def report_cat(cat: StrayCatCreate, background_tasks: BackgroundTasks, db: Session = Depends(get_db),
               client: str = Depends(enforce(REPORT_LIMIT, "reports"))):
    new_cat = StrayCat(
        id=str(uuid.uuid4()),
        condition_description=cat.condition_description,
        media_urls=cat.media_urls,
        lat=cat.lat,
        lon=cat.lon,
        status=cat.status,
        urgency=cat.urgency,
    )
    db.add(new_cat)
    db.commit()
    db.refresh(new_cat)
    REPORT_LIMIT.hit(client)
    data = new_cat.to_dict()
    # Runs on the event loop after the response is sent.
    background_tasks.add_task(manager.broadcast, {"type": "cat_created", "cat": data})
    return data


@app.patch("/cats/{cat_id}/status")
def update_cat_status(cat_id: str, update: StatusUpdate, background_tasks: BackgroundTasks,
                      db: Session = Depends(get_db)):
    cat = db.get(StrayCat, cat_id)
    if cat is None or flag_counts(db, [cat_id]).get(cat_id, 0) >= FLAG_HIDE_THRESHOLD:
        raise HTTPException(status_code=404, detail="Cat not found")
    cat.status = update.status
    db.commit()
    db.refresh(cat)
    data = cat.to_dict()
    background_tasks.add_task(manager.broadcast, {"type": "cat_updated", "cat": data})
    return data


@app.post("/cats/{cat_id}/flag", status_code=201)
def flag_cat(cat_id: str, flag: FlagCreate, background_tasks: BackgroundTasks, db: Session = Depends(get_db),
             client: str = Depends(enforce(FLAG_LIMIT, "flags"))):
    cat = db.get(StrayCat, cat_id)
    count = flag_counts(db, [cat_id]).get(cat_id, 0)
    if cat is None or count >= FLAG_HIDE_THRESHOLD:
        raise HTTPException(status_code=404, detail="Cat not found")

    db.add(CatFlag(cat_id=cat_id, reason=flag.reason, reporter=reporter_hash(client)))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="You have already reported this cat")
    FLAG_LIMIT.hit(client)

    count = flag_counts(db, [cat_id]).get(cat_id, 0)
    hidden = count >= FLAG_HIDE_THRESHOLD
    if hidden:
        logger.info("Cat %s hidden after %d flag(s)", cat_id, count)
        background_tasks.add_task(manager.broadcast, {"type": "cat_removed", "id": cat_id})
    return {"cat_id": cat_id, "reason": flag.reason, "flags": count, "threshold": FLAG_HIDE_THRESHOLD,
            "hidden": hidden}


@app.get("/cats/nearby")
def get_nearby_cats(
    lat: float = Query(ge=-90, le=90, allow_inf_nan=False),
    lon: float = Query(ge=-180, le=180, allow_inf_nan=False),
    radius_km: float = Query(gt=0, le=20100, allow_inf_nan=False),
    db: Session = Depends(get_db),
):
    flags = flag_counts(db)
    nearby = []
    for cat in db.query(StrayCat).all():
        if flags.get(cat.id, 0) >= FLAG_HIDE_THRESHOLD:
            continue
        distance = haversine(lat, lon, cat.lat, cat.lon)
        if distance <= radius_km:
            nearby.append((distance, cat))

    nearby.sort(key=lambda pair: pair[0])
    return [{**cat.to_dict(), "distance_km": round(distance, 3)} for distance, cat in nearby]


# ---------- Uploads ----------

@app.post("/upload")
def upload_media(request: Request, file: UploadFile = File(...),
                 client: str = Depends(enforce(UPLOAD_LIMIT, "uploads"))):
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported file type {ext or '(none)'}; allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )

    # Fast reject when the client declares an oversized body (allow some room for multipart overhead).
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_UPLOAD_BYTES + CHUNK_SIZE:
        raise HTTPException(status_code=413, detail="File too large (max 50 MB)")

    filename = f"{uuid.uuid4().hex}{ext}"
    dest = os.path.join(UPLOAD_DIR, filename)
    size = 0
    try:
        with open(dest, "wb") as out:
            while chunk := file.file.read(CHUNK_SIZE):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="File too large (max 50 MB)")
                out.write(chunk)
        if size == 0:
            raise HTTPException(status_code=400, detail="Empty file")
    except BaseException:
        if os.path.exists(dest):
            os.remove(dest)
        raise
    finally:
        file.file.close()

    UPLOAD_LIMIT.hit(client)
    return {"url": f"{str(request.base_url).rstrip('/')}/uploads/{filename}"}
