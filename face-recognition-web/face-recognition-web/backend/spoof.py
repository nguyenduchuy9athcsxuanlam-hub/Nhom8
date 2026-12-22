"""Phát hiện khuôn mặt nằm trên màn hình điện thoại, laptop hoặc TV."""
import logging
import threading
from pathlib import Path

DEVICE_CLASSES = [62, 63, 67]
logger = logging.getLogger(__name__)


class SpoofGuard:
    def __init__(self, weights, conf=0.15, imgsz=416, device=None):
        self.conf, self.imgsz, self.device = conf, imgsz, device
        self.lock = threading.Lock()
        self.model = None
        path = Path(weights)
        try:
            from ultralytics import YOLO
            self.model = YOLO(str(path) if path.is_file() else "yolov8n.pt")
        except Exception:
            logger.exception("Không thể tải model phát hiện thiết bị tại %s", path)

    @property
    def enabled(self):
        return self.model is not None

    def detect_devices(self, img):
        if not self.enabled:
            return []
        with self.lock:
            result = self.model.predict(img, classes=DEVICE_CLASSES, conf=self.conf,
                                        imgsz=self.imgsz, device=self.device, verbose=False)[0]
        return [box.tolist() for box in result.boxes.xyxy.cpu().numpy()] if result.boxes is not None else []

    @staticmethod
    def is_spoof(face_box, devices):
        fx1, fy1, fx2, fy2 = face_box
        face_area = max((fx2 - fx1) * (fy2 - fy1), 1e-6)
        for x1, y1, x2, y2 in devices:
            intersection = max(0, min(fx2, x2) - max(fx1, x1)) * max(0, min(fy2, y2) - max(fy1, y1))
            device_area = (x2 - x1) * (y2 - y1)
            if intersection / face_area >= 0.5 and device_area >= 0.6 * face_area:
                return True
        return False
