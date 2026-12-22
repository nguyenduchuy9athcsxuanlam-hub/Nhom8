"""Máy chủ FastAPI: WebSocket nhận diện thời gian thực + REST quản lý người dùng.
Chạy:  uvicorn backend.app:app --host 0.0.0.0 --port 8000
"""
import os, time, json, logging, secrets
from contextlib import asynccontextmanager
import cv2, numpy as np
from fastapi import (FastAPI, WebSocket, WebSocketDisconnect, UploadFile, File, Form,
                     HTTPException, Depends, Header)
from fastapi.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles

from .database import Database
from .face_engine import FaceEngine
from . import config
from .spoof import SpoofGuard
from .tracking import Tracker

logger = logging.getLogger(__name__)
BASE = config.BASE
DET_WEIGHTS = config.DET_WEIGHTS
REC_WEIGHTS = config.REC_WEIGHTS
DB_PATH = os.getenv("DB_PATH", str(config.DATA_DIR / "faces.db"))
THRESHOLD = config.THRESHOLD
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "").strip()
COOLDOWN = config.ATTENDANCE_COOLDOWN
MAX_UPLOAD_FILES = 8
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_PIXELS = 20_000_000

state = {}


@asynccontextmanager
async def lifespan(app):
    admin_token = ADMIN_TOKEN
    if not admin_token:
        token_path = config.DATA_DIR / ".admin_token"
        token_path.parent.mkdir(parents=True, exist_ok=True)
        if token_path.exists():
            admin_token = token_path.read_text(encoding="utf-8").strip()
        if not admin_token:
            admin_token = secrets.token_urlsafe(32)
            token_path.write_text(admin_token, encoding="utf-8")
            try:
                token_path.chmod(0o600)
            except OSError:
                logger.warning("Không thể giới hạn quyền truy cập tệp token %s", token_path)
        logger.warning("ADMIN_TOKEN chưa được đặt; token quản trị được tạo tại %s", token_path)
    state["admin_token"] = admin_token
    state["db"] = Database(DB_PATH)
    state["engine"] = FaceEngine(DET_WEIGHTS, REC_WEIGHTS,
                                 det_conf=config.DET_CONF, nms_iou=config.NMS_IOU,
                                 imgsz=config.DET_IMGSZ, device=config.DEVICE)
    state["spoof_guard"] = (
        SpoofGuard(config.DEVICE_WEIGHTS, device=config.DEVICE) if config.SPOOF_CHECK else None
    )
    yield
    state.clear()


app = FastAPI(title="Nhận diện khuôn mặt YOLOv8 + ArcFace", lifespan=lifespan)


def require_admin(x_admin_token: str = Header(default="")):
    expected = state.get("admin_token", ADMIN_TOKEN)
    if not expected or not secrets.compare_digest(x_admin_token, expected):
        raise HTTPException(401, "Sai hoặc thiếu mã quản trị")


def decode(data: bytes):
    if not data or len(data) > MAX_IMAGE_BYTES:
        return None
    try:
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    except cv2.error:
        return None
    if img is None or img.size == 0 or img.shape[0] * img.shape[1] > MAX_IMAGE_PIXELS:
        return None
    return img


async def read_uploads(files: list[UploadFile]) -> list[bytes]:
    if not files or len(files) > MAX_UPLOAD_FILES:
        raise HTTPException(400, f"Chỉ nhận từ 1 đến {MAX_UPLOAD_FILES} ảnh mỗi lần")
    raw = []
    for file in files:
        data = await file.read(MAX_IMAGE_BYTES + 1)
        if len(data) > MAX_IMAGE_BYTES:
            raise HTTPException(413, "Mỗi ảnh không được vượt quá 5 MB")
        raw.append(data)
    return raw


def recognize(img, threshold, tracker, frame):
    db, engine = state["db"], state["engine"]
    detections = engine.detect(img)
    guard = state["spoof_guard"]
    devices = guard.detect_devices(img) if guard and guard.enabled else []
    tracks = tracker.update(detections, time.monotonic())
    embed_tracks = [track for track in tracks
                    if not SpoofGuard.is_spoof(track.box, devices) and track.needs_embed(frame)]
    embeddings = engine.embed(img, [track.face for track in embed_tracks])
    for track, embedding in zip(embed_tracks, embeddings):
        pid, name, score = db.match(embedding, threshold)
        track.set_identity(pid, name, score, frame)

    out = []
    for track in tracks:
        spoofed = SpoofGuard.is_spoof(track.box, devices)
        pid, name, score = (None, "Nghi giả mạo", 0.0) if spoofed else (
            track.pid, track.name, track.score)
        if pid is not None:
            db.log_attendance(pid, score, COOLDOWN)
        out.append({"box": [round(v, 1) for v in track.box],
                    "conf": round(track.face["conf"], 3), "person_id": pid,
                    "name": name, "score": round(score, 3), "spoof": spoofed})
    return out


# ------------------------- WebSocket thời gian thực -------------------------
@app.websocket("/ws/recognize")
async def ws_recognize(ws: WebSocket):
    await ws.accept()
    threshold = THRESHOLD
    tracker = Tracker()
    frame = 0
    try:
        auth_message = await ws.receive_json()
    except WebSocketDisconnect:
        return
    except ValueError:
        await ws.close(code=4400, reason="Thông điệp xác thực không hợp lệ")
        return
    if not isinstance(auth_message, dict):
        await ws.close(code=4401, reason="Yêu cầu xác thực")
        return
    expected = state.get("admin_token", ADMIN_TOKEN)
    supplied = str(auth_message.get("token", ""))
    if not expected or not secrets.compare_digest(supplied, expected):
        await ws.close(code=4401, reason="Sai hoặc thiếu mã quản trị")
        return
    try:
        threshold = min(max(float(auth_message.get("threshold", THRESHOLD)), 0.1), 0.95)
    except (TypeError, ValueError):
        threshold = THRESHOLD
    await ws.send_json({"type": "ready"})
    while True:
        msg = await ws.receive()
        if msg["type"] == "websocket.disconnect":
            break
        if msg.get("text"):                       # client chỉnh ngưỡng
            try:
                threshold = min(max(float(json.loads(msg["text"])["threshold"]), 0.1), 0.95)
            except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                await ws.send_json({"error": "Ngưỡng nhận diện không hợp lệ"})
            continue
        if len(msg.get("bytes") or b"") > MAX_IMAGE_BYTES:
            await ws.send_json({"error": "Ảnh vượt quá giới hạn 5 MB"})
            continue
        img = decode(msg["bytes"]) if msg.get("bytes") else None
        if img is None:
            await ws.send_json({"faces": [], "w": 0, "h": 0, "ms": 0,
                                "error": "Ảnh không hợp lệ hoặc vượt giới hạn kích thước"})
            continue
        t0 = time.perf_counter()
        frame += 1
        faces = await run_in_threadpool(recognize, img, threshold, tracker, frame)
        await ws.send_json({"faces": faces, "w": img.shape[1], "h": img.shape[0],
                            "ms": round((time.perf_counter() - t0) * 1000)})


# ------------------------------- REST API -------------------------------
@app.get("/api/health")
def health():
    return {"ok": bool(state.get("db") and state.get("engine")),
            "admin_required": bool(state.get("admin_token", ADMIN_TOKEN)),
            "spoof_check_enabled": bool(state.get("spoof_guard") and
                                        state["spoof_guard"].enabled),
            "threshold": THRESHOLD}


@app.get("/api/persons", dependencies=[Depends(require_admin)])
def persons():
    return state["db"].list_persons()


def _embed_uploads(raw_files):
    """Mỗi ảnh lấy khuôn mặt lớn nhất; trả về (danh sách vector, số ảnh bị bỏ)."""
    vecs, skipped = [], 0
    for data in raw_files:
        img = decode(data)
        if img is None:
            skipped += 1
            continue
        faces = state["engine"].process(img)
        if not faces:
            skipped += 1
            continue
        best = max(faces, key=lambda f: (f["box"][2] - f["box"][0]) * (f["box"][3] - f["box"][1]))
        vecs.append(best["emb"])
    return vecs, skipped


@app.post("/api/persons", dependencies=[Depends(require_admin)])
async def create_person(name: str = Form(...), code: str = Form(""),
                        consent: bool = Form(...), files: list[UploadFile] = File(...)):
    name = name.strip()
    if not name:
        raise HTTPException(400, "Thiếu tên")
    if not consent:
        raise HTTPException(400, "Cần xác nhận đã có sự đồng ý của người được đăng ký")
    raw = await read_uploads(files)
    vecs, skipped = await run_in_threadpool(_embed_uploads, raw)
    if not vecs:
        raise HTTPException(400, "Không tìm thấy khuôn mặt nào trong ảnh. Hãy chụp rõ mặt, đủ sáng.")
    pid = state["db"].add_person(name, code.strip(), vecs)
    return {"id": pid, "saved": len(vecs), "skipped": skipped}


@app.post("/api/persons/{pid}/images", dependencies=[Depends(require_admin)])
async def add_images(pid: int, consent: bool = Form(...), files: list[UploadFile] = File(...)):
    if not consent:
        raise HTTPException(400, "Cần xác nhận đã có sự đồng ý của người được đăng ký")
    if not any(person["id"] == pid for person in state["db"].list_persons()):
        raise HTTPException(404, "Không tồn tại")
    raw = await read_uploads(files)
    vecs, skipped = await run_in_threadpool(_embed_uploads, raw)
    if not vecs:
        raise HTTPException(400, "Không tìm thấy khuôn mặt nào trong ảnh")
    if not state["db"].add_vectors(pid, vecs):
        raise HTTPException(404, "Không tồn tại")
    return {"saved": len(vecs), "skipped": skipped}


@app.delete("/api/persons/{pid}", dependencies=[Depends(require_admin)])
def delete_person(pid: int):
    if not state["db"].delete_person(pid):
        raise HTTPException(404, "Không tồn tại")
    return {"deleted": pid}


@app.get("/api/attendance", dependencies=[Depends(require_admin)])
def attendance(limit: int = 100):
    return state["db"].recent_attendance(min(limit, 1000))


app.mount("/", StaticFiles(directory=BASE / "frontend", html=True), name="frontend")
