"""Theo dõi khuôn mặt giữa các khung hình bằng IoU."""


def iou(a, b):
    ix1, iy1, ix2, iy2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    intersection = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    union = ((a[2] - a[0]) * (a[3] - a[1]) +
             (b[2] - b[0]) * (b[3] - b[1]) - intersection)
    return intersection / union if union > 0 else 0.0


class Track:
    _next = 1

    def __init__(self, face, now):
        self.id = Track._next
        Track._next += 1
        self.face, self.box, self.last_seen = face, face["box"], now
        self.pid = self.name = None
        self.score = 0.0
        self.last_embed = -999

    def needs_embed(self, frame):
        return frame - self.last_embed >= (2 if self.pid is None else 10)

    def set_identity(self, pid, name, score, frame):
        self.pid, self.name, self.score, self.last_embed = pid, name, score, frame


class Tracker:
    def __init__(self, iou_thr=0.25, max_age=1.0):
        self.tracks, self.iou_thr, self.max_age = [], iou_thr, max_age

    def update(self, faces, now):
        pairs = sorted(((iou(track.box, face["box"]), ti, fi)
                        for ti, track in enumerate(self.tracks) for fi, face in enumerate(faces)),
                       reverse=True)
        matched_tracks, matched_faces, visible = set(), set(), []
        for score, ti, fi in pairs:
            if score < self.iou_thr:
                break
            if ti in matched_tracks or fi in matched_faces:
                continue
            matched_tracks.add(ti)
            matched_faces.add(fi)
            track = self.tracks[ti]
            track.face, track.box, track.last_seen = faces[fi], faces[fi]["box"], now
            visible.append(track)
        for fi, face in enumerate(faces):
            if fi not in matched_faces:
                track = Track(face, now)
                self.tracks.append(track)
                visible.append(track)
        self.tracks = [track for track in self.tracks if now - track.last_seen <= self.max_age]
        return visible
