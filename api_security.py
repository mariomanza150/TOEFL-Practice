from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any, Dict, Optional
from urllib.parse import urlencode


def sign_payload(body: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_signature(body: bytes, signature: str, secret: str) -> bool:
    expected = sign_payload(body, secret)
    return hmac.compare_digest(expected, signature or "")


def dumps_canonical(payload: Dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )


def make_launch_token(
    *,
    secret: str,
    exam_code: str,
    callback_url: str = "",
    return_url: str = "",
    client_ref: str = "",
    macro_id: str = "all",
    categories: Optional[list] = None,
    n: int = 20,
    ttl_seconds: int = 3600,
) -> str:
    payload = {
        "exam_code": exam_code,
        "callback_url": callback_url or "",
        "return_url": return_url or "",
        "client_ref": client_ref or "",
        "macro_id": macro_id or "all",
        "categories": categories or [],
        "n": int(n),
        "exp": int(time.time()) + int(ttl_seconds),
    }
    body = dumps_canonical(payload)
    sig = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).digest()
    token = base64.urlsafe_b64encode(body).decode("ascii").rstrip("=")
    sig_b64 = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
    return f"{token}.{sig_b64}"


def verify_launch_token(token: str, secret: str) -> Optional[Dict[str, Any]]:
    try:
        token_part, sig_part = token.split(".", 1)
    except ValueError:
        return None

    def pad(s: str) -> str:
        return s + ("=" * (-len(s) % 4))

    try:
        body = base64.urlsafe_b64decode(pad(token_part))
        sig = base64.urlsafe_b64decode(pad(sig_part))
    except Exception:
        return None

    expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).digest()
    if not hmac.compare_digest(expected, sig):
        return None
    try:
        payload = json.loads(body.decode("utf-8"))
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    exp = int(payload.get("exp") or 0)
    if exp and time.time() > exp:
        return None
    return payload


def build_return_url(return_url: str, session_id: str, client_ref: str = "") -> str:
    if not return_url:
        return ""
    sep = "&" if "?" in return_url else "?"
    qs = urlencode(
        {"session_id": session_id, "client_ref": client_ref or ""},
        doseq=True,
    )
    return f"{return_url}{sep}{qs}"
