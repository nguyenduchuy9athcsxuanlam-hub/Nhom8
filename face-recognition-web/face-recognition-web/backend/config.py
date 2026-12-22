"""Cấu hình qua biến môi trường."""
import os
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DATA_DIR", BASE / "data"))
EVIDENCE_DIR = DATA_DIR / "evidence"

DET_WEIGHTS = os.getenv("DET_WEIGHTS", str(BASE / "models/yolov8n-face.pt"))
REC_WEIGHTS = os.getenv("REC_WEIGHTS", str(BASE / "models/w600k_r50.onnx"))
DEVICE_WEIGHTS = os.getenv("DEVICE_WEIGHTS", str(BASE / "models/yolov8n.pt"))
SPOOF_CHECK = os.getenv("SPOOF_CHECK", "1") == "1"

DET_CONF = float(os.getenv("DET_CONF", "0.5"))
NMS_IOU = float(os.getenv("NMS_IOU", "0.5"))
DET_IMGSZ = int(os.getenv("DET_IMGSZ", "320"))
DEVICE = os.getenv("DEVICE") or None

THRESHOLD = float(os.getenv("THRESHOLD", "0.45"))
ATTENDANCE_COOLDOWN = int(os.getenv("ATTENDANCE_COOLDOWN", "60"))
