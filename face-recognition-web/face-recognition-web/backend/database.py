"""SQLite: người dùng, vector khuôn mặt, nhật ký điểm danh + so khớp cosine."""
import sqlite3, threading, time
from pathlib import Path
import numpy as np


class Database:
    def __init__(self, path="data/faces.db"):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.lock = threading.RLock()
        self._cache = None
        with self.lock, self.conn:
            self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS persons(
                id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
                code TEXT DEFAULT '', created_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS embeddings(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                person_id INTEGER NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
                vec BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS attendance(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                person_id INTEGER NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
                ts REAL NOT NULL, score REAL);
            CREATE INDEX IF NOT EXISTS idx_attendance_person_ts
                ON attendance(person_id, ts DESC);
            """)

    # ---------- ghi ----------
    def add_person(self, name, code, vectors):
        with self.lock, self.conn:
            pid = self.conn.execute(
                "INSERT INTO persons(name,code,created_at) VALUES(?,?,?)",
                (name, code, time.time())).lastrowid
            self.conn.executemany(
                "INSERT INTO embeddings(person_id,vec) VALUES(?,?)",
                [(pid, np.asarray(v, np.float32).tobytes()) for v in vectors])
            self._cache = None
        return pid

    def add_vectors(self, pid, vectors):
        with self.lock, self.conn:
            if not self.conn.execute("SELECT 1 FROM persons WHERE id=?", (pid,)).fetchone():
                return False
            self.conn.executemany(
                "INSERT INTO embeddings(person_id,vec) VALUES(?,?)",
                [(pid, np.asarray(v, np.float32).tobytes()) for v in vectors])
            self._cache = None
        return True

    def delete_person(self, pid):
        with self.lock, self.conn:
            n = self.conn.execute("DELETE FROM persons WHERE id=?", (pid,)).rowcount
            self._cache = None
        return n > 0

    def log_attendance(self, pid, score, cooldown=60):
        """Ghi điểm danh với cooldown bền vững qua lần khởi động lại."""
        now = time.time()
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                latest = self.conn.execute(
                    "SELECT MAX(ts) FROM attendance WHERE person_id=?", (pid,)
                ).fetchone()[0]
                if latest is not None and now - latest < cooldown:
                    self.conn.rollback()
                    return False
                self.conn.execute("INSERT INTO attendance(person_id,ts,score) VALUES(?,?,?)",
                                  (pid, now, score))
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise
        return True

    # ---------- đọc ----------
    def list_persons(self):
        with self.lock:
            rows = self.conn.execute("""
                SELECT p.id,p.name,p.code,p.created_at,COUNT(e.id) AS n_images
                FROM persons p LEFT JOIN embeddings e ON e.person_id=p.id
                GROUP BY p.id ORDER BY p.id DESC""").fetchall()
        return [dict(r) for r in rows]

    def recent_attendance(self, limit=100):
        with self.lock:
            rows = self.conn.execute("""
                SELECT a.id,a.ts,a.score,p.id AS person_id,p.name,p.code
                FROM attendance a JOIN persons p ON p.id=a.person_id
                ORDER BY a.ts DESC LIMIT ?""", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def _gallery(self):
        with self.lock:
            if self._cache is None:
                rows = self.conn.execute(
                    "SELECT e.person_id,e.vec,p.name FROM embeddings e "
                    "JOIN persons p ON p.id=e.person_id").fetchall()
                if not rows:
                    self._cache = (None, [], {})
                else:
                    G = np.stack([np.frombuffer(r["vec"], np.float32) for r in rows])
                    self._cache = (G, [r["person_id"] for r in rows],
                                   {r["person_id"]: r["name"] for r in rows})
            return self._cache

    def match(self, emb, threshold):
        """Cosine similarity (vector đã chuẩn hóa nên bằng tích vô hướng)."""
        emb = np.asarray(emb, dtype=np.float32).reshape(-1)
        if emb.size == 0 or not np.isfinite(emb).all():
            return None, None, 0.0
        G, pids, names = self._gallery()
        if G is None:
            return None, None, 0.0
        if G.shape[1] != emb.size:
            raise ValueError(f"Embedding dimension mismatch: gallery={G.shape[1]}, input={emb.size}")
        sims = G @ emb
        i = int(np.argmax(sims))
        s = float(sims[i])
        if s >= threshold:
            return pids[i], names[pids[i]], s
        return None, None, s
