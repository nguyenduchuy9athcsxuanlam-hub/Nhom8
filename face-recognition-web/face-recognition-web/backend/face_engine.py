"""YOLOv8-face (bước 1-5) + ArcFace (bước 6)."""
import threading
import cv2
import numpy as np
import onnxruntime as ort
from ultralytics import YOLO
from insightface.model_zoo import get_model
from insightface.utils import face_align


class FaceEngine:
    def __init__(self, det_weights, rec_weights, det_conf=0.5, nms_iou=0.5,
                 imgsz=320, min_face=32, device=None):
        self.det = YOLO(det_weights)
        self.det_conf, self.nms_iou = det_conf, nms_iou
        self.imgsz, self.min_face, self.device = imgsz, min_face, device

        use_cuda = "CUDAExecutionProvider" in ort.get_available_providers()
        providers = ["CUDAExecutionProvider", "CPUExecutionProvider"] if use_cuda else ["CPUExecutionProvider"]
        self.rec = get_model(rec_weights, providers=providers)
        self.rec.prepare(ctx_id=0 if use_cuda else -1)
        self.lock = threading.Lock()
        self.det.predict(np.zeros((imgsz, imgsz, 3), np.uint8), imgsz=imgsz,
                         verbose=False, device=device)
        self.rec.get_feat([np.zeros((112, 112, 3), np.uint8)])

    def detect(self, img):
        with self.lock:
            result = self.det.predict(img, conf=self.det_conf, iou=self.nms_iou,
                                      imgsz=self.imgsz, device=self.device, verbose=False)[0]
        if result.boxes is None or len(result.boxes) == 0:
            return []
        h, w = img.shape[:2]
        boxes = result.boxes.xyxy.cpu().numpy()
        confs = result.boxes.conf.cpu().numpy()
        keypoints = None
        if getattr(result, "keypoints", None) is not None and result.keypoints.xy.shape[1] >= 5:
            keypoints = result.keypoints.xy.cpu().numpy()[:, :5, :]
        faces = []
        for i, (box, confidence) in enumerate(zip(boxes, confs)):
            x1, y1, x2, y2 = np.clip(box, 0, [w, h, w, h])
            if min(x2 - x1, y2 - y1) < self.min_face:
                continue
            faces.append({"box": [float(x1), float(y1), float(x2), float(y2)],
                          "conf": float(confidence),
                          "kps": keypoints[i] if keypoints is not None else None})
        return faces

    def _align(self, img, face):
        if face["kps"] is not None:
            return face_align.norm_crop(img, face["kps"].astype(np.float32), image_size=112)
        x1, y1, x2, y2 = face["box"]
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        size = max(x2 - x1, y2 - y1) * 1.1 / 2
        x1, y1, x2, y2 = int(cx - size), int(cy - size), int(cx + size), int(cy + size)
        padding = max(0, -x1, -y1, x2 - img.shape[1], y2 - img.shape[0])
        if padding:
            img = cv2.copyMakeBorder(img, padding, padding, padding, padding, cv2.BORDER_REPLICATE)
            x1, y1, x2, y2 = x1 + padding, y1 + padding, x2 + padding, y2 + padding
        return cv2.resize(img[y1:y2, x1:x2], (112, 112))

    def embed(self, img, faces):
        if not faces:
            return np.zeros((0, 512), np.float32)
        aligned = [self._align(img, face) for face in faces]
        with self.lock:
            embeddings = np.asarray(self.rec.get_feat(aligned), dtype=np.float32).reshape(len(faces), -1)
        return embeddings / (np.linalg.norm(embeddings, axis=1, keepdims=True) + 1e-9)

    def process(self, img):
        faces = self.detect(img)
        for face, embedding in zip(faces, self.embed(img, faces)):
            face["emb"] = embedding
        return faces
