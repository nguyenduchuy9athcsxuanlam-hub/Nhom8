"""Bản chạy thử trên máy (không cần web): đăng ký bằng phím 'r', thoát bằng 'q'.
    python desktop_demo.py
"""
import cv2, os, time
from backend.database import Database
from backend.face_engine import FaceEngine

engine = FaceEngine("models/yolov8n-face.pt", "models/w600k_r50.onnx")
db = Database("data/faces.db")
THRESHOLD = 0.45
cap = cv2.VideoCapture(0)
cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640); cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

while True:
    ok, frame = cap.read()
    if not ok:
        break
    t0 = time.perf_counter()
    faces = engine.process(frame)
    for f in faces:
        pid, name, s = db.match(f["emb"], THRESHOLD)
        if pid is not None:
            db.log_attendance(pid, s)
        x1, y1, x2, y2 = map(int, f["box"])
        color = (0, 200, 0) if pid else (0, 0, 255)
        cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
        cv2.putText(frame, f"{name or 'Unknown'} {s:.2f}", (x1, max(y1 - 8, 15)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)
    cv2.putText(frame, f"{1/(time.perf_counter()-t0):.1f} FPS", (8, 22),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 0), 2)
    cv2.imshow("Face recognition (q: thoat, r: dang ky)", frame)
    k = cv2.waitKey(1) & 0xFF
    if k == ord("q"):
        break
    if k == ord("r") and faces:
        name = input("Nhập tên người cần đăng ký: ").strip()
        if name:
            big = max(faces, key=lambda f: (f["box"][2]-f["box"][0])*(f["box"][3]-f["box"][1]))
            db.add_person(name, "", [big["emb"]])
            print("Đã đăng ký:", name)
cap.release(); cv2.destroyAllWindows()
