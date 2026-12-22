"""Đăng nhập quản trị bằng mật khẩu + cookie ký HMAC (không cần thư viện ngoài)."""
import base64, hashlib, hmac, os, secrets, time
from pathlib import Path


class Auth:
    def __init__(self, data_dir: Path, ttl_hours=8):
        data_dir.mkdir(parents=True, exist_ok=True)
        self.ttl = ttl_hours * 3600
        sf = data_dir / ".secret"
        if not sf.exists():
            sf.write_text(secrets.token_hex(32))
        self.secret = sf.read_text().strip().encode()
        pw = os.getenv("ADMIN_PASSWORD")
        pf = data_dir / "admin_password.txt"
        if not pw:
            if not pf.exists():
                pf.write_text(secrets.token_urlsafe(8))
            pw = pf.read_text().strip()
            self.source = f"file {pf}"
        else:
            self.source = "biến môi trường ADMIN_PASSWORD"
        self.password = pw

    def verify_password(self, pw: str) -> bool:
        return hmac.compare_digest(pw.encode(), self.password.encode())

    def _sig(self, payload: str) -> str:
        return hmac.new(self.secret, payload.encode(), hashlib.sha256).hexdigest()

    def make_token(self) -> str:
        payload = str(int(time.time()) + self.ttl)
        return base64.urlsafe_b64encode(f"{payload}.{self._sig(payload)}".encode()).decode()

    def check_token(self, token: str) -> bool:
        try:
            payload, sig = base64.urlsafe_b64decode(token.encode()).decode().split(".")
            return hmac.compare_digest(sig, self._sig(payload)) and int(payload) > time.time()
        except Exception:
            return False
