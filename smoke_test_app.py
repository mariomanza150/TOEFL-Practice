from __future__ import annotations

import re

from app import create_app


def _must(resp, status: int) -> None:
    if resp.status_code != status:
        raise AssertionError(f"expected {status}, got {resp.status_code}")


def _text(resp) -> str:
    return resp.get_data(as_text=True)


def _parse_question_progress(html: str) -> tuple[int, int]:
    """
    Extracts "Question X of Y" from take page.
    Returns (x, y).
    """
    m = re.search(r"Question\s+(\d+)\s+of\s+(\d+)", html, flags=re.I)
    if not m:
        # take.html uses a <p class="meta"> line
        raise AssertionError("Could not find question progress text in take page")
    return int(m.group(1)), int(m.group(2))


def test_public_flow(client) -> None:
    r = client.get("/")
    _must(r, 200)

    # start page renders
    r = client.get("/start/sample_toefl_01")
    _must(r, 200)

    # start a session (macro=all, no category filters)
    r = client.post(
        "/start/sample_toefl_01",
        data={"macro_id": "all"},
        follow_redirects=False,
    )
    if r.status_code not in (302, 303):
        raise AssertionError(f"expected redirect, got {r.status_code}")

    # go to take page
    r = client.get(r.headers["Location"])
    _must(r, 200)
    html = _text(r)
    cur, total = _parse_question_progress(html)
    if total < 1:
        raise AssertionError("expected at least 1 question")

    # next/prev navigation and answering
    if total >= 2:
        # answer Q1 and go next
        r = client.post(
            "/take/sample_toefl_01",
            data={"action": "next", "choice": "0"},
            follow_redirects=False,
        )
        if r.status_code not in (302, 303):
            raise AssertionError(f"expected redirect, got {r.status_code}")
        r = client.get(r.headers["Location"])
        _must(r, 200)

        # go prev (no choice)
        r = client.post(
            "/take/sample_toefl_01",
            data={"action": "prev"},
            follow_redirects=False,
        )
        if r.status_code not in (302, 303):
            raise AssertionError(f"expected redirect, got {r.status_code}")
        r = client.get(r.headers["Location"])
        _must(r, 200)

    # answer through to the end
    for _ in range(max(0, total - 1)):
        r = client.post(
            "/take/sample_toefl_01",
            data={"action": "next", "choice": "0"},
            follow_redirects=False,
        )
        if r.status_code not in (302, 303):
            raise AssertionError(f"expected redirect, got {r.status_code}")
        client.get(r.headers["Location"])

    # submit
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
    # results page should show category breakdown and question review section
    if "Category breakdown" not in html:
        raise AssertionError("results page missing category breakdown section")
    if "Question review" not in html:
        raise AssertionError("results page missing question review section")


def test_admin_login(client) -> None:
    # login page renders
    r = client.get("/login")
    _must(r, 200)

    # default admin password is "admin" if ADMIN_PASSWORD isn't set
    r = client.post("/login", data={"password": "admin"}, follow_redirects=False)
    if r.status_code not in (302, 303):
        raise AssertionError(f"expected redirect, got {r.status_code}")

    # admin dashboard should render after login
    r = client.get("/admin")
    _must(r, 200)
    html = _text(r)
    if "Exams" not in html and "admin" not in html.lower():
        raise AssertionError("admin dashboard did not render expected content")

    # categories admin page should render and allow POST round-trip
    r = client.get("/admin/categories")
    _must(r, 200)
    r = client.post("/admin/categories", data={}, follow_redirects=False)
    if r.status_code not in (200, 302, 303):
        raise AssertionError("admin categories POST did not succeed")


def main() -> None:
    app = create_app()
    app.config.update(TESTING=True)
    with app.test_client() as client:
        test_public_flow(client)
        test_admin_login(client)
    print("OK: smoke tests passed")


if __name__ == "__main__":
    main()

