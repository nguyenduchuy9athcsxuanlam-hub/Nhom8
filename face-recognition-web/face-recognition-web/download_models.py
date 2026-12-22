"""Tải model ArcFace (w600k_r50, 512 chiều) về thư mục models/.
Model YOLOv8-face: tải thủ công (xem README) rồi đặt vào models/yolov8n-face.pt"""
import os, shutil
from insightface.utils.storage import ensure_available

d = ensure_available("models", "buffalo_l", root="~/.insightface")
os.makedirs("models", exist_ok=True)
shutil.copy(os.path.join(d, "w600k_r50.onnx"), "models/w600k_r50.onnx")
print("Đã lưu models/w600k_r50.onnx")
