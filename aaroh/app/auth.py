"""Single-user access control for the Aaroh API.

Credentials come from the environment (AAROH_USERNAME / AAROH_PASSWORD) and a
signing key (AAROH_SECRET) that signs short-lived bearer tokens. If the secret
or password are not configured we generate them once, persist them beside the
data, and print them to the logs once — so the API is never left open and never
locked out by a missing env var. Tokens are HMAC-signed and expire (default
12h). The login endpoint is public; every other /api/* route requires a token
except /api/health (used by the dashboard status dot and the Render health
check) and /api/auth/status (lets the UI tell whether auth is enforced).
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from pathlib import Path

TTL = int(os.getenv("AAROH_TOKEN_TTL", "43200"))  # seconds (12h)


def _data_dir() -> Path:
    try:
        from ..core.config import DATA_DIR
        return Path(DATA_DIR)
    except Exception:
        return Path(os.getenv("AAROH_DATA_DIR", "data"))


def _load_or_create(name: str, nbytes: int) -> str:
    path = _data_dir() / name
    try:
        if path.exists():
            return path.read_text().strip()
    except Exception:
        pass
    val = secrets.token_urlsafe(nbytes)
    try:
        _data_dir().mkdir(parents=True, exist_ok=True)
        path.write_text(val)
    except Exception:
        pass
    return val


def _credentials() -> tuple[str, str, str]:
    username = os.getenv("AAROH_USERNAME", "divya")
    password = os.getenv("AAROH_PASSWORD")
    secret = os.getenv("AAROH_SECRET")
    if not secret:
        secret = _load_or_create("aaroh_secret", 32)
    if not password:
        password = _load_or_create("aaroh_password", 18)
        print(
            f"\n[AAROH] Generated credentials — username: {username}  password: {password}\n"
            f"[AAROH] Set AAROH_PASSWORD / AAROH_SECRET in the environment to use your own.\n",
            flush=True,
        )
    return username, password, secret


def _sign(msg: str, secret: str) -> str:
    return hmac.new(secret.encode(), msg.encode(), hashlib.sha256).hexdigest()


def make_token(username: str) -> str:
    _, _, secret = _credentials()
    exp = int(time.time()) + TTL
    msg = f"{username}.{exp}"
    return f"{msg}.{_sign(msg, secret)}"


def decode_token(token: str) -> str | None:
    try:
        msg, sig = token.rsplit(".", 1)
        _, _, secret = _credentials()
        if not hmac.compare_digest(sig, _sign(msg, secret)):
            return None
        username, exp = msg.rsplit(".", 1)
        if int(exp) < time.time():
            return None
        return username
    except Exception:
        return None


def check_credentials(username: str, password: str) -> bool:
    u, p, _ = _credentials()
    return hmac.compare_digest(username or "", u) and hmac.compare_digest(password or "", p)