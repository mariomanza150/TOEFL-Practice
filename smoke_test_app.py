from __future__ import annotations

import hashlib
import hmac
import json
import re
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

from api_security import dumps_canonical, sign_payload, verify_signature
from app import create_app


def _must(resp, status: int) -> None:
    if resp.status_code != status:
        raise AssertionError(f"expected {status}, got {resp.status_code}")


def _text(resp) -> str:
    return resp.get_data(as_text=True)


def _parse_question_progress(html: str) -> tuple[int, int]:
    m = re.search(r"Question\s+(\d+)\s+of\s+(\d+)", html, flags=re.I)
    if not m:
        raise AssertionError("Could not find question progress text in take page")
    return int(m.group(1)), int(m.group(2))


def test_public_flow(client) -> None:
    r = client.get("/")
    _must(r, 200)

    r = client.get("/start/sample_toefl_01")
    _must(r, 200)

    r = client.post(
        "/start/sample_toefl_01",
        data={"macro_id": "all"},
        follow_redirects=False,
    )
    if r.status_code not in (302, 303):
        raise AssertionError(f"expected redirect, got {r.status_code}")

    r = client.get(r.headers["Location"])
    _must(r, 200)
    html = _text(r)
    cur, total = _parse_question_progress(html)
    if total < 1:
        raise AssertionError("expected at least 1 question")

    if total >= 2:
        r = client.post(
            "/take/sample_toefl_01",
            data={"action": "next", "choice": "0"},
            follow_redirects=False,
        )
        if r.status_code not in (302, 303):
            raise AssertionError(f"expected redirect, got {r.status_code}")
        r = client.get(r.headers["Location"])
        _must(r, 200)

        r = client.post(
            "/take/sample_toefl_01",
            data={"action": "prev"},
            follow_redirects=False,
        )
        if r.status_code not in (302, 303):
            raise AssertionError(f"expected redirect, got {r.status_code}")
        r = client.get(r.headers["Location"])
        _must(r, 200)

    for _ in range(max(0, total - 1)):
        r = client.post(
            "/take/sample_toefl_01",
            data={"action": "next", "choice": "0"},
            follow_redirects=False,
        )
        if r.status_code not in (302, 303):
            raise AssertionError(f"expected redirect, got {r.status_code}")
        client.get(r.headers["Location"])

    r = client.post(
        "/take/sample_toefl_01",
        data={"action": "submit", "choice": "0"},
        follow_redirects=False,
    )
    if r.status_code not in (302, 303):
        raise AssertionError(f"expected redirect, got {r.status_code}")
    r = client.get(r.headers["Location"])
    _must(r, 200)
    html = _text(r)
    if "Score" not in html:
        raise AssertionError("results page did not contain expected 'Score'")
    if "Category breakdown" not in html:
        raise AssertionError("results page missing category breakdown section")
    if "Question review" not in html:
        raise AssertionError("results page missing question review section")


def test_admin_login(client) -> None:
    r = client.get("/login")
    _must(r, 200)

    r = client.post("/login", data={"password": "admin"}, follow_redirects=False)
    if r.status_code not in (302, 303):
        raise AssertionError(f"expected redirect, got {r.status_code}")

    r = client.get("/admin")
    _must(r, 200)
    html = _text(r)
    if "Exams" not in html and "admin" not in html.lower():
        raise AssertionError("admin dashboard did not render expected content")

    r = client.get("/admin/categories")
    _must(r, 200)
    # Round-trip POST should preserve macros when form fields are present;
    # empty POST must not wipe the map.
    r = client.post("/admin/categories", data={}, follow_redirects=False)
    if r.status_code not in (200, 302, 303):
        raise AssertionError("admin categories POST did not succeed")
    from app import load_category_map

    if not load_category_map():
        raise AssertionError("empty admin categories POST wiped category_map.json")


def test_api_flow(client) -> None:
    # missing key rejected
    r = client.get("/api/v1/exams")
    _must(r, 401)

    headers = {
        "X-API-Key": "dev-api-key-change-me",
        "Content-Type": "application/json",
    }
    r = client.get("/api/v1/exams", headers=headers)
    _must(r, 200)
    data = r.get_json()
    if not data.get("exams"):
        raise AssertionError("expected exams list")

    r = client.post(
        "/api/v1/sessions",
        headers=headers,
        data=json.dumps(
            {
                "exam_code": "sample_toefl_01",
                "macro_id": "all",
                "n": 2,
                "client_ref": "smoke-ref",
            }
        ),
    )
    _must(r, 201)
    sess = r.get_json()
    sid = sess["session_id"]
    if "correct_choice_index" in (sess.get("question") or {}):
        raise AssertionError("API leaked answer key before submit")

    # answer through
    total = int(sess["total"])
    for i in range(total):
        action = "next" if i < total - 1 else "next"
        r = client.post(
            f"/api/v1/sessions/{sid}/answer",
            headers=headers,
            data=json.dumps({"choice": 0, "action": action}),
        )
        _must(r, 200)

    r = client.post(
        f"/api/v1/sessions/{sid}/submit",
        headers=headers,
        data=json.dumps({}),
    )
    _must(r, 200)
    result = r.get_json()
    if "score" not in result or "items" not in result:
        raise AssertionError("submit missing score/items")
    if result["items"] and "correct_choice_index" not in result["items"][0]:
        raise AssertionError("submit should include correct_choice_index")


def test_hmac_callback(client) -> None:
    received = {"body": None, "sig": None}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            received["body"] = self.rfile.read(length)
            received["sig"] = self.headers.get("X-Webhook-Signature")
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, format, *args):  # noqa: A003
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        headers = {
            "X-API-Key": "dev-api-key-change-me",
            "Content-Type": "application/json",
        }
        r = client.post(
            "/api/v1/sessions",
            headers=headers,
            data=json.dumps(
                {
                    "exam_code": "sample_toefl_01",
                    "n": 1,
                    "client_ref": "cb-test",
                    "callback_url": f"http://127.0.0.1:{port}/hook",
                }
            ),
        )
        _must(r, 201)
        sid = r.get_json()["session_id"]
        r = client.post(
            f"/api/v1/sessions/{sid}/submit",
            headers=headers,
            data=json.dumps({"choice": 0}),
        )
        _must(r, 200)
        if not received["body"]:
            raise AssertionError("callback was not received")
        secret = "dev-secret-key-change-me"  # default API_SIGNING_SECRET
        if not verify_signature(received["body"], received["sig"] or "", secret):
            # App defaults API_SIGNING_SECRET to SECRET_KEY
            raise AssertionError("HMAC signature did not verify")
        payload = json.loads(received["body"].decode("utf-8"))
        if payload.get("client_ref") != "cb-test":
            raise AssertionError("callback payload missing client_ref")
    finally:
        server.shutdown()


def test_launch_token(client) -> None:
    headers = {
        "X-API-Key": "dev-api-key-change-me",
        "Content-Type": "application/json",
    }
    r = client.post(
        "/api/v1/launch-token",
        headers=headers,
        data=json.dumps(
            {
                "exam_code": "sample_toefl_01",
                "n": 1,
                "client_ref": "launch-1",
                "return_url": "http://example.com/done",
            }
        ),
    )
    _must(r, 200)
    data = r.get_json()
    token = data.get("token")
    if not token:
        raise AssertionError("missing launch token")
    r = client.get(f"/launch?token={token}", follow_redirects=False)
    if r.status_code not in (302, 303):
        raise AssertionError(f"launch expected redirect, got {r.status_code}")
    if "/take/sample_toefl_01" not in (r.headers.get("Location") or ""):
        raise AssertionError("launch did not redirect into take flow")


def test_healthz(client) -> None:
    r = client.get("/healthz")
    _must(r, 200)
    if not r.get_json().get("ok"):
        raise AssertionError("healthz expected ok")


def main() -> None:
    app = create_app()
    app.config.update(TESTING=True)
    with app.test_client() as client:
        test_healthz(client)
        test_public_flow(client)
        test_admin_login(client)
        test_api_flow(client)
        test_hmac_callback(client)
        test_launch_token(client)
    print("OK: smoke tests passed")


if __name__ == "__main__":
    main()
