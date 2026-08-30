from __future__ import annotations

import hmac
import json
import math
import os
import random
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from urllib.parse import quote

from flask import (
    Flask,
    Response,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.middleware.proxy_fix import ProxyFix

from api_security import (
    build_return_url,
    dumps_canonical,
    make_launch_token,
    sign_payload,
    verify_launch_token,
)
from session_store import SessionStore

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
SESSIONS_DIR = DATA_DIR / "sessions"


class _PrefixMiddleware:
    """Strip APPLICATION_ROOT from PATH_INFO and set SCRIPT_NAME for url_for."""

    def __init__(self, app, prefix: str):
        self.app = app
        self.prefix = prefix.rstrip("/") or ""

    def __call__(self, environ, start_response):
        if not self.prefix:
            return self.app(environ, start_response)
        path = environ.get("PATH_INFO") or ""
        if path == self.prefix or path.startswith(self.prefix + "/"):
            environ["SCRIPT_NAME"] = self.prefix
            remainder = path[len(self.prefix) :] or "/"
            environ["PATH_INFO"] = remainder
        return self.app(environ, start_response)


@dataclass
class Question:
    id: str
    order: int
    question_text: str
    choices: List[str]
    correct_choice_index: Optional[int] = None
    explanation: Optional[str] = None
    points: int = 1
    passage_id: Optional[str] = None
    category: Optional[str] = None


@dataclass
class Passage:
    id: str
    section_id: str
    title: str
    text: str


@dataclass
class Section:
    id: str
    name: str
    description: str
    questions: List[Question]


@dataclass
class Exam:
    exam_title: str
    exam_code: str
    description: str
    total_duration_minutes: int
    sections: List[Section]
    passages: Dict[str, Passage]


@dataclass
class Macro:
    id: str
    name: str
    categories: List[str]

def _write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = str(path.parent)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=tmp_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp_name, path)
    finally:
        try:
            if os.path.exists(tmp_name):
                os.remove(tmp_name)
        except Exception:
            pass


def _load_exam_raw(exam_code: str) -> Tuple[Path, Dict[str, Any]]:
    exam_files = load_exam_files()
    path = exam_files.get(exam_code)
    if not path:
        raise KeyError(f"Exam not found: {exam_code}")
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("Invalid exam JSON (expected object)")
    return path, data


def _iter_questions_with_section(exam_data: Dict[str, Any]):
    for s in exam_data.get("sections", []) or []:
        section_id = s.get("id")
        section_name = s.get("name") or section_id
        questions = s.get("questions", []) or []
        for idx, q in enumerate(questions):
            yield section_id, section_name, questions, idx, q


def _find_question_ref(exam_data: Dict[str, Any], question_id: str):
    for _sid, _sname, _qs, _idx, q in _iter_questions_with_section(exam_data):
        if isinstance(q, dict) and str(q.get("id")) == str(question_id):
            return q
    return None


def _find_question_location(exam_data: Dict[str, Any], question_id: str):
    for sid, sname, qs, idx, q in _iter_questions_with_section(exam_data):
        if isinstance(q, dict) and str(q.get("id")) == str(question_id):
            return sid, sname, qs, idx, q
    return None


def _coerce_int_or_none(value: str) -> Optional[int]:
    v = (value or "").strip()
    if v == "" or v.lower() in {"none", "null"}:
        return None
    return int(v)


def _update_question_from_form(q: Dict[str, Any], form: Dict[str, str]) -> None:
    q["id"] = (form.get("question_id") or "").strip()
    q["question_text"] = (form.get("question_text") or "").strip()
    q["category"] = (form.get("category") or "").strip() or None
    q["explanation"] = (form.get("explanation") or "").strip() or None
    q["passage_id"] = (form.get("passage_id") or "").strip() or None

    q["order"] = int((form.get("order") or "0").strip() or "0")
    q["points"] = int((form.get("points") or "1").strip() or "1")

    raw_choices = (form.get("choices_text") or "").replace("\r\n", "\n")
    choices = [c.strip() for c in raw_choices.split("\n")]
    choices = [c for c in choices if c != ""]
    q["choices"] = choices

    correct = _coerce_int_or_none(form.get("correct_choice_index") or "")
    if correct is not None:
        if correct < 0 or correct >= len(choices):
            raise ValueError("correct_choice_index out of range for choices")
    q["correct_choice_index"] = correct


def load_exam_files() -> Dict[str, Path]:
    exams: Dict[str, Path] = {}
    if not DATA_DIR.exists():
        return exams

    skip_names = {
        "category_map.json",
        "director_bank.json",
    }

    for path in DATA_DIR.glob("*.json"):
        if path.name in skip_names or path.name.startswith("."):
            continue
        try:
            with path.open("r", encoding="utf-8") as f:
                data = json.load(f)
            # Only treat JSON files with the expected schema as "exams".
            if not isinstance(data, dict):
                continue
            if "exam_code" not in data or "exam_title" not in data:
                continue
            sections = data.get("sections")
            if not isinstance(sections, list) or not sections:
                continue

            code = str(data.get("exam_code") or path.stem).strip()
            if not code:
                continue
            exams[code] = path
        except Exception:
            continue
    return exams


def load_exam(exam_code: str) -> Exam:
    exam_files = load_exam_files()
    path = exam_files.get(exam_code)
    if not path:
        raise KeyError(f"Exam not found: {exam_code}")

    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    passages_map: Dict[str, Passage] = {}
    raw_passages = data.get("passages", []) or []
    if isinstance(raw_passages, dict):
        raw_passages = list(raw_passages.values())
    for p in raw_passages:
        if not isinstance(p, dict) or not p.get("id"):
            continue
        passage = Passage(
            id=p["id"],
            section_id=p.get("section_id", ""),
            title=p.get("title", ""),
            text=p.get("text", ""),
        )
        passages_map[passage.id] = passage

    sections: List[Section] = []
    for s in data.get("sections", []):
        questions: List[Question] = []
        for q in s.get("questions", []):
            explanation = q.get("explanation")
            if not explanation:
                explanation = q.get("help_text")
            question = Question(
                id=q["id"],
                order=int(q.get("order", 0)),
                question_text=q["question_text"],
                choices=list(q.get("choices", [])),
                correct_choice_index=q.get("correct_choice_index"),
                explanation=explanation,
                points=int(q.get("points", 1)),
                passage_id=q.get("passage_id"),
                category=q.get("category"),
            )
            questions.append(question)

        questions.sort(key=lambda x: x.order)

        section = Section(
            id=s["id"],
            name=s.get("name", s["id"]),
            description=s.get("description", ""),
            questions=questions,
        )
        sections.append(section)

    exam = Exam(
        exam_title=data["exam_title"],
        exam_code=data["exam_code"],
        description=data.get("description", ""),
        total_duration_minutes=int(data.get("total_duration_minutes", 60)),
        sections=sections,
        passages=passages_map,
    )
    return exam


def load_category_map() -> List[Macro]:
    path = DATA_DIR / "category_map.json"
    if not path.exists():
        return []
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        macros = []
        for m in data.get("macros", []):
            macros.append(
                Macro(
                    id=m["id"],
                    name=m["name"],
                    categories=list(m.get("categories", [])),
                )
            )
        return macros
    except Exception:
        return []


def _load_category_map_raw() -> Dict[str, Any]:
    path = DATA_DIR / "category_map.json"
    if not path.exists():
        return {"macros": []}
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        return {"macros": []}
    if "macros" not in data or not isinstance(data.get("macros"), list):
        data["macros"] = []
    return data


def _list_sections(exam_data: Dict[str, Any]) -> List[Dict[str, str]]:
    sections = []
    for s in exam_data.get("sections", []) or []:
        sid = s.get("id")
        if not sid:
            continue
        sections.append(
            {
                "id": sid,
                "name": s.get("name") or sid,
            }
        )
    return sections



def build_question_bank_from_exam(exam: Exam) -> List[Question]:
    """
    Flatten sections into a bank and enforce basic validity:
    - has >= 2 choices
    - correct_choice_index is set and in range
    - if the question text references a passage, a real passage is present
    """
    out: List[Question] = []

    needs_passage_phrases = (
        "according to the passage",
        "in the passage",
        "from the passage",
    )

    for s in exam.sections:
        for q in s.questions:
            # choices must be present and non-trivial
            if not q.choices or len(q.choices) < 2:
                continue

            # correct index must be set and valid
            if q.correct_choice_index is None:
                continue
            if not (0 <= q.correct_choice_index < len(q.choices)):
                continue

            qt_lower = (q.question_text or "").lower()
            mentions_passage = any(p in qt_lower for p in needs_passage_phrases)

            if q.passage_id:
                passage = exam.passages.get(q.passage_id)
                if passage is None or not (passage.text or "").strip():
                    # Refers to a passage that is missing/empty: skip
                    continue
            else:
                # No passage attached: drop questions that explicitly rely on a passage
                if mentions_passage:
                    continue

            out.append(q)

    return out


def normalize_category(cat: Optional[str]) -> str:
    if not cat:
        return "Uncategorized"
    # Some extracted strings contain multiple tags separated by commas
    return cat.strip()


def select_questions(
    bank: List[Question],
    macro_id: Optional[str],
    selected_categories: List[str],
    macros: List[Macro],
    n: int,
) -> List[Question]:
    allowed: Optional[set] = None
    if macro_id and macro_id != "all":
        for m in macros:
            if m.id == macro_id:
                allowed = set(m.categories)
                break

    cats = [c for c in selected_categories if c]
    cats_set = set(cats) if cats else None

    filtered: List[Question] = []
    for q in bank:
        qcat = normalize_category(q.category)
        if allowed is not None and qcat not in allowed:
            continue
        if cats_set is not None and qcat not in cats_set:
            continue
        filtered.append(q)

    if len(filtered) <= n:
        random.shuffle(filtered)
        return filtered
    picked = random.sample(filtered, n)
    random.shuffle(picked)
    return picked


def compute_study_suggestions(
    detailed: List[Dict[str, Any]],
    min_questions: int = 2,
    max_items: int = 3,
) -> List[Dict[str, Any]]:
    """
    Returns suggestion rows with category + accuracy based on detailed rows.
    Only meaningful when correctness is known.
    """
    totals: Dict[str, int] = {}
    earned: Dict[str, int] = {}
    for row in detailed:
        cat = row.get("category") or "Uncategorized"
        totals[cat] = totals.get(cat, 0) + 1
        if row.get("is_correct"):
            earned[cat] = earned.get(cat, 0) + 1

    rows: List[Dict[str, Any]] = []
    for cat, tot in totals.items():
        if tot < min_questions:
            continue
        earn = earned.get(cat, 0)
        acc = (earn / tot * 100) if tot else 0.0
        rows.append({"category": cat, "earned": earn, "total": tot, "acc": acc})

    rows.sort(key=lambda r: (r["acc"], -r["total"], r["category"]))
    return rows[:max_items]


def question_public_dict(q: Question, include_key: bool = False) -> Dict[str, Any]:
    data: Dict[str, Any] = {
        "id": q.id,
        "question_text": q.question_text,
        "choices": q.choices,
        "category": q.category,
        "passage_id": q.passage_id,
        "points": q.points,
    }
    if include_key:
        data["correct_choice_index"] = q.correct_choice_index
        data["explanation"] = q.explanation
    return data


def score_session(
    *,
    exam: Exam,
    question_ids: List[str],
    answers: Dict[str, Any],
    session_id: str,
    client_ref: str = "",
    macro_id: str = "",
) -> Dict[str, Any]:
    bank = {q.id: q for q in build_question_bank_from_exam(exam)}
    # Also allow looking up from full exam (for full-exam mode)
    if not bank:
        bank = {q.id: q for s in exam.sections for q in s.questions}

    detailed: List[Dict[str, Any]] = []
    total_points = 0
    earned_points = 0
    has_key = True
    cat_totals: Dict[str, int] = {}
    cat_earned: Dict[str, int] = {}
    items: List[Dict[str, Any]] = []

    for qid in question_ids:
        q = bank.get(qid)
        if not q:
            # fallback: search all exam questions
            for s in exam.sections:
                for qq in s.questions:
                    if qq.id == qid:
                        q = qq
                        break
        if not q:
            continue
        total_points += q.points
        raw = answers.get(q.id)
        user_choice = int(raw) if raw is not None and raw != "" else None
        if q.correct_choice_index is None:
            has_key = False
        is_correct = (
            q.correct_choice_index is not None and user_choice == q.correct_choice_index
        )
        if is_correct:
            earned_points += q.points

        cat = normalize_category(q.category)
        cat_totals[cat] = cat_totals.get(cat, 0) + 1
        if is_correct:
            cat_earned[cat] = cat_earned.get(cat, 0) + 1

        detailed.append(
            {
                "question": q,
                "user_choice": user_choice,
                "is_correct": is_correct,
                "category": cat,
            }
        )
        items.append(
            {
                "id": q.id,
                "category": cat,
                "user_choice": user_choice,
                "correct_choice_index": q.correct_choice_index,
                "is_correct": is_correct,
                "explanation": q.explanation,
            }
        )

    overall_percent = (earned_points / total_points * 100) if total_points else 0.0
    cat_rows = []
    for cat, tot in cat_totals.items():
        earn = cat_earned.get(cat, 0)
        acc = (earn / tot * 100) if tot else 0.0
        cat_rows.append({"category": cat, "earned": earn, "total": tot, "acc": acc})
    cat_rows.sort(key=lambda r: (-r["total"], r["category"]))
    weakest = compute_study_suggestions(detailed) if has_key else []

    return {
        "session_id": session_id,
        "client_ref": client_ref or "",
        "exam_code": exam.exam_code,
        "macro_id": macro_id or "",
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "score": {
            "earned": earned_points,
            "total": total_points,
            "percent": round(overall_percent, 1),
        },
        "categories": cat_rows,
        "weakest": weakest,
        "items": items,
        "has_key": has_key,
        # UI helpers (not sent in API JSON by default)
        "_detailed": detailed,
        "_overall_percent": overall_percent,
        "_earned_points": earned_points,
        "_total_points": total_points,
    }


def post_signed_callback(
    callback_url: str, payload: Dict[str, Any], signing_secret: str
) -> Tuple[bool, str]:
    if not callback_url:
        return False, "no callback_url"
    public = {
        k: v for k, v in payload.items() if not str(k).startswith("_")
    }
    body = dumps_canonical(public)
    signature = sign_payload(body, signing_secret)
    req = urllib.request.Request(
        callback_url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Webhook-Signature": signature,
            "User-Agent": "TOEFL-Practice/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return True, f"HTTP {resp.status}"
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}"
    except Exception as e:
        return False, str(e)


def create_app() -> Flask:
    app = Flask(__name__)
    app.secret_key = os.environ.get("SECRET_KEY") or "dev-secret-key-change-me"
    app.jinja_env.globals["chr"] = chr
    app.jinja_env.globals["is_admin"] = lambda: bool(session.get("is_admin"))

    admin_password = os.environ.get("ADMIN_PASSWORD") or "admin"
    using_default_admin_password = admin_password == "admin"
    api_key = os.environ.get("API_KEY") or "dev-api-key-change-me"
    api_signing_secret = (
        os.environ.get("API_SIGNING_SECRET") or app.secret_key
    )
    public_base_url = (os.environ.get("PUBLIC_BASE_URL") or "").rstrip("/")
    application_root = (os.environ.get("APPLICATION_ROOT") or "").rstrip("/")
    if application_root:
        app.config["APPLICATION_ROOT"] = application_root
        app.config["SESSION_COOKIE_PATH"] = application_root
    cors_origins = [
        o.strip()
        for o in (os.environ.get("API_CORS_ORIGINS") or "*").split(",")
        if o.strip()
    ]

    store = SessionStore(SESSIONS_DIR)

    def build_public_launch_url(token: str) -> str:
        if public_base_url:
            return f"{public_base_url}/launch?token={quote(token, safe='')}"
        return url_for("launch_view", token=token, _external=True)

    def require_admin():
        if not session.get("is_admin"):
            return redirect(url_for("login", next=request.path))
        return None

    def require_api_key():
        provided = request.headers.get("X-API-Key") or ""
        if not hmac.compare_digest(provided, api_key):
            return jsonify({"error": "unauthorized"}), 401
        return None

    def _corsify(resp: Response) -> Response:
        origin = request.headers.get("Origin")
        if "*" in cors_origins:
            resp.headers["Access-Control-Allow-Origin"] = "*"
        elif origin and origin in cors_origins:
            resp.headers["Access-Control-Allow-Origin"] = origin
            resp.headers["Vary"] = "Origin"
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type, X-API-Key"
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        return resp

    @app.after_request
    def add_cors_headers(resp: Response):
        if request.path.startswith("/api/"):
            return _corsify(resp)
        return resp

    @app.get("/healthz")
    def healthz():
        return jsonify({"ok": True})

    def start_practice_session(
        *,
        exam: Exam,
        macro_id: str = "all",
        selected_categories: Optional[List[str]] = None,
        n: int = 20,
        client_ref: str = "",
        callback_url: str = "",
        return_url: str = "",
    ) -> Dict[str, Any]:
        macros = load_category_map()
        bank = build_question_bank_from_exam(exam)
        picked = select_questions(
            bank=bank,
            macro_id=macro_id or "all",
            selected_categories=selected_categories or [],
            macros=macros,
            n=max(1, min(int(n), 50)),
        )
        if not picked:
            raise ValueError("No questions match the selected filters")
        record = store.create(
            {
                "exam_code": exam.exam_code,
                "macro_id": macro_id or "all",
                "selected_categories": selected_categories or [],
                "question_ids": [q.id for q in picked],
                "idx": 0,
                "answers": {},
                "started_at": time.time(),
                "client_ref": client_ref or "",
                "callback_url": callback_url or "",
                "return_url": return_url or "",
                "status": "in_progress",
            }
        )
        return record

    def current_question_payload(test: Dict[str, Any], exam: Exam) -> Dict[str, Any]:
        bank = {q.id: q for q in build_question_bank_from_exam(exam)}
        qids: List[str] = test.get("question_ids", [])
        idx = int(test.get("idx", 0))
        idx = max(0, min(idx, len(qids) - 1)) if qids else 0
        q = bank.get(qids[idx]) if qids else None
        if not q:
            raise KeyError("question not found")
        return {
            "session_id": test["id"],
            "exam_code": exam.exam_code,
            "total": len(qids),
            "index": idx,
            "answered": len(test.get("answers") or {}),
            "status": test.get("status", "in_progress"),
            "question": question_public_dict(q, include_key=False),
            "user_choice": (test.get("answers") or {}).get(q.id),
        }

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            password = request.form.get("password") or ""
            if hmac.compare_digest(password, admin_password):
                session["is_admin"] = True
                nxt = request.args.get("next") or url_for("admin_dashboard")
                return redirect(nxt)
            return render_template(
                "admin/login.html",
                error="Invalid password.",
                using_default_admin_password=using_default_admin_password,
            )

        return render_template(
            "admin/login.html",
            error=None,
            using_default_admin_password=using_default_admin_password,
        )

    @app.post("/logout")
    def logout():
        session.pop("is_admin", None)
        return redirect(url_for("index"))

    @app.get("/admin")
    def admin_dashboard():
        guard = require_admin()
        if guard:
            return guard
        return render_template(
            "admin/dashboard.html",
            exams=load_exam_files(),
        )

    @app.get("/admin/exams")
    def admin_exams():
        guard = require_admin()
        if guard:
            return guard
        return render_template("admin/exams.html", exams=load_exam_files())

    @app.route("/admin/exams/new", methods=["GET", "POST"])
    def admin_exam_new():
        guard = require_admin()
        if guard:
            return guard

        error: Optional[str] = None
        if request.method == "POST":
            exam_code = (request.form.get("exam_code") or "").strip()
            title = (request.form.get("exam_title") or "").strip()
            description = (request.form.get("description") or "").strip()
            duration_raw = (request.form.get("total_duration_minutes") or "60").strip()
            try:
                duration = int(duration_raw or "60")
            except ValueError:
                duration = 60

            if not exam_code or not title:
                error = "Exam code and title are required."
            else:
                path = DATA_DIR / f"{exam_code}.json"
                if path.exists():
                    error = f"An exam file already exists for code '{exam_code}'."
                else:
                    data = {
                        "exam_title": title,
                        "exam_code": exam_code,
                        "description": description,
                        "total_duration_minutes": duration,
                        "sections": [
                            {
                                "id": "general",
                                "name": "General",
                                "description": "",
                                "questions": [],
                            }
                        ],
                        "passages": [],
                    }
                    _write_json_atomic(path, data)
                    return redirect(url_for("admin_exams"))

        return render_template("admin/exam_new.html", error=error)

    @app.post("/admin/exams/<exam_code>/delete")
    def admin_exam_delete(exam_code: str):
        guard = require_admin()
        if guard:
            return guard
        exam_files = load_exam_files()
        path = exam_files.get(exam_code)
        if path and path.exists():
            try:
                path.unlink()
            except OSError:
                pass
        return redirect(url_for("admin_exams"))

    @app.get("/admin/exams/<exam_code>/questions")
    def admin_question_list(exam_code: str):
        guard = require_admin()
        if guard:
            return guard
        path, data = _load_exam_raw(exam_code)

        q_search = (request.args.get("q") or "").strip().lower()
        category = (request.args.get("category") or "").strip()
        only_unkeyed = (request.args.get("only_unkeyed") or "").strip() == "1"

        rows = []
        categories = set()
        for section_id, section_name, _qs, _idx, q in _iter_questions_with_section(data):
            if not isinstance(q, dict):
                continue
            qid = str(q.get("id") or "")
            qtext = str(q.get("question_text") or "")
            qcat = normalize_category(q.get("category"))
            categories.add(qcat)

            if category and qcat != category:
                continue
            if only_unkeyed and q.get("correct_choice_index") is not None:
                continue
            if q_search and (q_search not in qid.lower() and q_search not in qtext.lower()):
                continue

            rows.append(
                {
                    "id": qid,
                    "order": q.get("order", 0),
                    "question_text": qtext,
                    "category": qcat,
                    "section_id": section_id,
                    "section_name": section_name,
                    "has_key": q.get("correct_choice_index") is not None,
                }
            )

        rows.sort(key=lambda r: (str(r["section_name"]), int(r.get("order") or 0), r["id"]))
        category_list = sorted(categories)

        return render_template(
            "admin/question_list.html",
            exam_code=exam_code,
            exam_path=str(path),
            sections=_list_sections(data),
            questions=rows,
            categories=category_list,
            q=q_search,
            selected_category=category,
            only_unkeyed=only_unkeyed,
        )

    @app.route("/admin/exams/<exam_code>/questions/new", methods=["GET", "POST"])
    def admin_question_new(exam_code: str):
        guard = require_admin()
        if guard:
            return guard
        path, data = _load_exam_raw(exam_code)
        sections = _list_sections(data)
        if not sections:
            abort(400)

        error: Optional[str] = None
        if request.method == "POST":
            section_id = (request.form.get("section_id") or "").strip()
            if not section_id:
                error = "Section is required."
            else:
                # Ensure unique id
                qid = (request.form.get("question_id") or "").strip()
                if not qid:
                    error = "Question id is required."
                elif _find_question_ref(data, qid):
                    error = f"A question with id '{qid}' already exists."
                else:
                    # Find section
                    target_section = None
                    for s in data.get("sections", []) or []:
                        if s.get("id") == section_id:
                            target_section = s
                            break
                    if not target_section:
                        error = "Selected section not found."
                    else:
                        qref: Dict[str, Any] = {}
                        try:
                            _update_question_from_form(qref, request.form)  # type: ignore[arg-type]
                        except Exception as e:
                            error = str(e)
                        else:
                            qs = target_section.setdefault("questions", []) or []
                            qs.append(qref)
                            target_section["questions"] = qs
                            _write_json_atomic(path, data)
                            return redirect(url_for("admin_question_list", exam_code=exam_code))

        # default empty question shell
        question = {
            "id": "",
            "order": 0,
            "question_text": "",
            "choices": [],
            "correct_choice_index": None,
            "explanation": None,
            "points": 1,
            "passage_id": None,
            "category": None,
        }

        return render_template(
            "admin/question_edit.html",
            exam_code=exam_code,
            exam_path=str(path),
            question=question,
            sections=sections,
            selected_section_id=sections[0]["id"],
            is_new=True,
            error=error,
        )

    @app.route("/admin/exams/<exam_code>/questions/<question_id>", methods=["GET", "POST"])
    def admin_question_edit(exam_code: str, question_id: str):
        guard = require_admin()
        if guard:
            return guard
        path, data = _load_exam_raw(exam_code)
        loc = _find_question_location(data, question_id)
        if not loc:
            abort(404)
        section_id, section_name, _qs, _idx, qref = loc
        sections = _list_sections(data)

        if request.method == "POST":
            try:
                _update_question_from_form(qref, request.form)  # type: ignore[arg-type]
            except Exception as e:
                return render_template(
                    "admin/question_edit.html",
                    exam_code=exam_code,
                    exam_path=str(path),
                    question=qref,
                    sections=sections,
                    selected_section_id=section_id,
                    is_new=False,
                    error=str(e),
                )
            _write_json_atomic(path, data)
            return redirect(url_for("admin_question_list", exam_code=exam_code))

        return render_template(
            "admin/question_edit.html",
            exam_code=exam_code,
            exam_path=str(path),
            question=qref,
            sections=sections,
            selected_section_id=section_id,
            is_new=False,
            error=None,
        )

    @app.post("/admin/exams/<exam_code>/questions/<question_id>/delete")
    def admin_question_delete(exam_code: str, question_id: str):
        guard = require_admin()
        if guard:
            return guard
        path, data = _load_exam_raw(exam_code)
        loc = _find_question_location(data, question_id)
        if loc:
            _sid, _sname, qs, idx, _q = loc
            try:
                qs.pop(idx)
            except IndexError:
                pass
            _write_json_atomic(path, data)
        return redirect(url_for("admin_question_list", exam_code=exam_code))

    @app.route("/admin/categories", methods=["GET", "POST"])
    def admin_categories():
        guard = require_admin()
        if guard:
            return guard

        path = DATA_DIR / "category_map.json"
        data = _load_category_map_raw()
        error = None

        if request.method == "POST":
            try:
                # expected fields: macro_id[], macro_name[], macro_categories[]
                ids = request.form.getlist("macro_id")
                names = request.form.getlist("macro_name")
                cats = request.form.getlist("macro_categories")
                # Empty POST (no macro fields) must not wipe the existing map.
                if not ids and not names and not cats:
                    return redirect(url_for("admin_categories"))
                macros = []
                for i in range(min(len(ids), len(names), len(cats))):
                    mid = (ids[i] or "").strip()
                    mname = (names[i] or "").strip()
                    raw = (cats[i] or "").replace("\r\n", "\n")
                    clist = [c.strip() for c in raw.split("\n") if c.strip()]
                    if not mid or not mname:
                        continue
                    macros.append({"id": mid, "name": mname, "categories": clist})
                data["macros"] = macros
                _write_json_atomic(path, data)
                return redirect(url_for("admin_categories"))
            except Exception as e:
                error = str(e)

        return render_template(
            "admin/categories.html",
            macros=data.get("macros", []),
            error=error,
        )

    @app.get("/favicon.ico")
    def favicon() -> Response:
        # Avoid noisy 404s in logs during local dev.
        return Response(status=204)

    @app.get("/robots.txt")
    def robots() -> Response:
        return Response("User-agent: *\nDisallow:\n", mimetype="text/plain")

    @app.get("/sitemap.xml")
    def sitemap() -> Response:
        # Minimal sitemap so crawlers don't error; extend if you add public URLs.
        return Response(
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            "</urlset>\n",
            mimetype="application/xml",
        )

    @app.context_processor
    def inject_globals() -> Dict[str, Any]:
        return {"all_exams": load_exam_files()}

    @app.route("/")
    def index() -> str:
        exams_meta: List[Dict[str, Any]] = []
        for code, path in load_exam_files().items():
            try:
                with path.open("r", encoding="utf-8") as f:
                    data = json.load(f)
                exams_meta.append(
                    {
                        "exam_code": code,
                        "exam_title": data.get("exam_title", code),
                        "description": data.get("description", ""),
                        "total_duration_minutes": data.get(
                            "total_duration_minutes", 60
                        ),
                    }
                )
            except Exception:
                continue

        return render_template("index.html", exams=exams_meta)

    @app.route("/start/<exam_code>", methods=["GET", "POST"])
    def start_view(exam_code: str):
        try:
            exam = load_exam(exam_code)
        except KeyError:
            abort(404)
        macros = load_category_map()
        bank = build_question_bank_from_exam(exam)

        categories = sorted({normalize_category(q.category) for q in bank})
        preselected = request.args.getlist("categories") or []
        error = None

        if request.method == "POST":
            macro_id = request.form.get("macro_id") or "all"
            selected_categories = request.form.getlist("categories")
            try:
                test = start_practice_session(
                    exam=exam,
                    macro_id=macro_id,
                    selected_categories=selected_categories,
                    n=20,
                )
            except ValueError as e:
                error = str(e)
            else:
                session["test_id"] = test["id"]
                return redirect(url_for("take_view", exam_code=exam.exam_code))

        return render_template(
            "start.html",
            exam=exam,
            macros=macros,
            categories=categories,
            preselected=preselected,
            error=error,
            bank_size=len(bank),
        )

    @app.route("/take/<exam_code>", methods=["GET", "POST"])
    def take_view(exam_code: str):
        try:
            exam = load_exam(exam_code)
        except KeyError:
            abort(404)

        test_id = session.get("test_id")
        test = store.get(test_id) if test_id else None
        if not test or test.get("exam_code") != exam_code:
            return redirect(url_for("start_view", exam_code=exam_code))

        bank = {q.id: q for q in build_question_bank_from_exam(exam)}
        qids: List[str] = test.get("question_ids", [])
        if not qids:
            return redirect(url_for("start_view", exam_code=exam_code))

        idx = int(test.get("idx", 0))
        idx = max(0, min(idx, len(qids) - 1))
        q = bank.get(qids[idx])
        if not q:
            abort(404)

        if request.method == "POST":
            action = request.form.get("action") or "next"
            choice = request.form.get("choice")
            answers = dict(test.get("answers") or {})
            if choice is not None and choice != "":
                try:
                    answers[q.id] = int(choice)
                except ValueError:
                    pass
            test["answers"] = answers

            if action == "prev":
                idx = max(0, idx - 1)
            elif action == "next":
                idx = min(len(qids) - 1, idx + 1)
            elif action == "submit":
                test["idx"] = idx
                test["status"] = "submitted"
                store.save(test)
                result = score_session(
                    exam=exam,
                    question_ids=qids,
                    answers=answers,
                    session_id=test["id"],
                    client_ref=test.get("client_ref") or "",
                    macro_id=test.get("macro_id") or "",
                )
                test["result"] = {
                    k: v for k, v in result.items() if not str(k).startswith("_")
                }
                store.save(test)

                if test.get("callback_url"):
                    post_signed_callback(
                        test["callback_url"], result, api_signing_secret
                    )

                if test.get("return_url"):
                    return redirect(
                        build_return_url(
                            test["return_url"],
                            test["id"],
                            test.get("client_ref") or "",
                        )
                    )
                return redirect(
                    url_for("results_session_view", exam_code=exam_code)
                )

            test["idx"] = idx
            store.save(test)
            return redirect(url_for("take_view", exam_code=exam_code))

        user_choice = (test.get("answers") or {}).get(q.id)
        return render_template(
            "take.html",
            exam=exam,
            question=q,
            index=idx,
            total=len(qids),
            user_choice=user_choice,
        )

    @app.route("/results_session/<exam_code>")
    def results_session_view(exam_code: str):
        try:
            exam = load_exam(exam_code)
        except KeyError:
            abort(404)

        test_id = session.get("test_id")
        test = store.get(test_id) if test_id else None
        if not test or test.get("exam_code") != exam_code:
            return redirect(url_for("index"))

        result = score_session(
            exam=exam,
            question_ids=test.get("question_ids", []),
            answers=test.get("answers") or {},
            session_id=test["id"],
            client_ref=test.get("client_ref") or "",
            macro_id=test.get("macro_id") or "",
        )

        return render_template(
            "results_session.html",
            exam=exam,
            detailed=result["_detailed"],
            total_points=result["_total_points"],
            earned_points=result["_earned_points"],
            overall_percent=result["_overall_percent"],
            categories=result["categories"],
            weakest=result["weakest"],
            has_key=result["has_key"],
        )

    @app.get("/launch")
    def launch_view():
        token = request.args.get("token") or ""
        payload = verify_launch_token(token, api_signing_secret)
        if not payload:
            abort(400, description="Invalid or expired launch token")
        exam_code = str(payload.get("exam_code") or "")
        try:
            exam = load_exam(exam_code)
        except KeyError:
            abort(404)
        try:
            test = start_practice_session(
                exam=exam,
                macro_id=str(payload.get("macro_id") or "all"),
                selected_categories=list(payload.get("categories") or []),
                n=int(payload.get("n") or 20),
                client_ref=str(payload.get("client_ref") or ""),
                callback_url=str(payload.get("callback_url") or ""),
                return_url=str(payload.get("return_url") or ""),
            )
        except ValueError as e:
            abort(400, description=str(e))
        session["test_id"] = test["id"]
        return redirect(url_for("take_view", exam_code=exam.exam_code))

    @app.route("/api/v1/exams", methods=["GET", "OPTIONS"])
    def api_list_exams():
        if request.method == "OPTIONS":
            return _corsify(Response(status=204))
        err = require_api_key()
        if err:
            return err
        macros = [
            {"id": m.id, "name": m.name, "categories": m.categories}
            for m in load_category_map()
        ]
        exams = []
        for code, path in load_exam_files().items():
            try:
                exam = load_exam(code)
            except Exception:
                continue
            bank = build_question_bank_from_exam(exam)
            exams.append(
                {
                    "exam_code": exam.exam_code,
                    "exam_title": exam.exam_title,
                    "description": exam.description,
                    "total_duration_minutes": exam.total_duration_minutes,
                    "bankable_questions": len(bank),
                    "categories": sorted(
                        {normalize_category(q.category) for q in bank}
                    ),
                }
            )
        return jsonify({"exams": exams, "macros": macros})

    @app.route("/api/v1/sessions", methods=["POST", "OPTIONS"])
    def api_create_session():
        if request.method == "OPTIONS":
            return _corsify(Response(status=204))
        err = require_api_key()
        if err:
            return err
        data = request.get_json(silent=True) or {}
        exam_code = str(data.get("exam_code") or "").strip()
        try:
            exam = load_exam(exam_code)
        except KeyError:
            return jsonify({"error": "exam not found"}), 404
        try:
            test = start_practice_session(
                exam=exam,
                macro_id=str(data.get("macro_id") or "all"),
                selected_categories=list(data.get("categories") or []),
                n=int(data.get("n") or 20),
                client_ref=str(data.get("client_ref") or ""),
                callback_url=str(data.get("callback_url") or ""),
                return_url="",
            )
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        return jsonify(current_question_payload(test, exam)), 201

    @app.route("/api/v1/sessions/<session_id>", methods=["GET", "OPTIONS"])
    def api_get_session(session_id: str):
        if request.method == "OPTIONS":
            return _corsify(Response(status=204))
        err = require_api_key()
        if err:
            return err
        test = store.get(session_id)
        if not test:
            return jsonify({"error": "session not found"}), 404
        try:
            exam = load_exam(test["exam_code"])
        except KeyError:
            return jsonify({"error": "exam not found"}), 404
        if test.get("status") == "submitted" and test.get("result"):
            return jsonify(test["result"])
        return jsonify(current_question_payload(test, exam))

    @app.route("/api/v1/sessions/<session_id>/answer", methods=["POST", "OPTIONS"])
    def api_answer(session_id: str):
        if request.method == "OPTIONS":
            return _corsify(Response(status=204))
        err = require_api_key()
        if err:
            return err
        test = store.get(session_id)
        if not test:
            return jsonify({"error": "session not found"}), 404
        if test.get("status") == "submitted":
            return jsonify({"error": "session already submitted"}), 409
        try:
            exam = load_exam(test["exam_code"])
        except KeyError:
            return jsonify({"error": "exam not found"}), 404

        bank = {q.id: q for q in build_question_bank_from_exam(exam)}
        qids: List[str] = test.get("question_ids", [])
        idx = int(test.get("idx", 0))
        idx = max(0, min(idx, len(qids) - 1))
        q = bank.get(qids[idx])
        if not q:
            return jsonify({"error": "question not found"}), 404

        data = request.get_json(silent=True) or {}
        action = str(data.get("action") or "next")
        choice = data.get("choice")
        answers = dict(test.get("answers") or {})
        if choice is not None and choice != "":
            try:
                answers[q.id] = int(choice)
            except (TypeError, ValueError):
                return jsonify({"error": "choice must be an integer index"}), 400
        test["answers"] = answers

        if action == "prev":
            idx = max(0, idx - 1)
        else:
            idx = min(len(qids) - 1, idx + 1)
        test["idx"] = idx
        store.save(test)
        return jsonify(current_question_payload(test, exam))

    @app.route("/api/v1/sessions/<session_id>/submit", methods=["POST", "OPTIONS"])
    def api_submit(session_id: str):
        if request.method == "OPTIONS":
            return _corsify(Response(status=204))
        err = require_api_key()
        if err:
            return err
        test = store.get(session_id)
        if not test:
            return jsonify({"error": "session not found"}), 404
        try:
            exam = load_exam(test["exam_code"])
        except KeyError:
            return jsonify({"error": "exam not found"}), 404

        data = request.get_json(silent=True) or {}
        # Allow final choice on current question
        if "choice" in data and data.get("choice") is not None:
            bank = {q.id: q for q in build_question_bank_from_exam(exam)}
            qids = test.get("question_ids", [])
            idx = int(test.get("idx", 0))
            if 0 <= idx < len(qids):
                q = bank.get(qids[idx])
                if q:
                    answers = dict(test.get("answers") or {})
                    try:
                        answers[q.id] = int(data["choice"])
                        test["answers"] = answers
                    except (TypeError, ValueError):
                        return jsonify({"error": "choice must be an integer index"}), 400

        result = score_session(
            exam=exam,
            question_ids=test.get("question_ids", []),
            answers=test.get("answers") or {},
            session_id=test["id"],
            client_ref=test.get("client_ref") or "",
            macro_id=test.get("macro_id") or "",
        )
        public = {k: v for k, v in result.items() if not str(k).startswith("_")}
        test["status"] = "submitted"
        test["result"] = public
        store.save(test)

        callback_url = test.get("callback_url") or ""
        if callback_url:
            ok, detail = post_signed_callback(
                callback_url, result, api_signing_secret
            )
            public["callback"] = {"ok": ok, "detail": detail}

        return jsonify(public)

    @app.route("/api/v1/launch-token", methods=["POST", "OPTIONS"])
    def api_launch_token():
        if request.method == "OPTIONS":
            return _corsify(Response(status=204))
        err = require_api_key()
        if err:
            return err
        data = request.get_json(silent=True) or {}
        exam_code = str(data.get("exam_code") or "").strip()
        try:
            load_exam(exam_code)
        except KeyError:
            return jsonify({"error": "exam not found"}), 404
        token = make_launch_token(
            secret=api_signing_secret,
            exam_code=exam_code,
            callback_url=str(data.get("callback_url") or ""),
            return_url=str(data.get("return_url") or ""),
            client_ref=str(data.get("client_ref") or ""),
            macro_id=str(data.get("macro_id") or "all"),
            categories=list(data.get("categories") or []),
            n=int(data.get("n") or 20),
        )
        return jsonify(
            {
                "token": token,
                "launch_url": build_public_launch_url(token),
            }
        )

    @app.route("/exam/<exam_code>", methods=["GET", "POST"])
    def exam_view(exam_code: str):
        try:
            exam = load_exam(exam_code)
        except KeyError:
            abort(404)

        if request.method == "POST":
            answers: Dict[str, int] = {}
            for section in exam.sections:
                for q in section.questions:
                    field_name = f"q_{q.id}"
                    raw = request.form.get(field_name)
                    if raw is not None and raw != "":
                        try:
                            answers[q.id] = int(raw)
                        except ValueError:
                            continue

            session["answers"] = answers
            session["exam_code"] = exam.exam_code
            return redirect(url_for("results_view", exam_code=exam.exam_code))

        return render_template("exam.html", exam=exam)

    @app.route("/results/<exam_code>")
    def results_view(exam_code: str):
        try:
            exam = load_exam(exam_code)
        except KeyError:
            abort(404)
        answers: Dict[str, int] = session.get("answers", {})

        total_points = 0
        earned_points = 0
        section_breakdown: Dict[str, Dict[str, Any]] = {}
        detailed: List[Dict[str, Any]] = []

        for section in exam.sections:
            sec_total = 0
            sec_earned = 0

            for q in section.questions:
                sec_total += q.points
                total_points += q.points
                user_choice = answers.get(q.id)
                is_correct = (
                    q.correct_choice_index is not None
                    and user_choice == q.correct_choice_index
                )
                if is_correct:
                    sec_earned += q.points
                    earned_points += q.points

                detailed.append(
                    {
                        "section_id": section.id,
                        "section_name": section.name,
                        "question": q,
                        "user_choice": user_choice,
                        "is_correct": is_correct,
                    }
                )

            section_breakdown[section.id] = {
                "name": section.name,
                "earned": sec_earned,
                "total": sec_total,
                "percent": (sec_earned / sec_total * 100) if sec_total else 0.0,
            }

        overall_percent = (earned_points / total_points * 100) if total_points else 0.0

        return render_template(
            "results.html",
            exam=exam,
            detailed=detailed,
            section_breakdown=section_breakdown,
            total_points=total_points,
            earned_points=earned_points,
            overall_percent=overall_percent,
        )

    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)
    if application_root:
        app.wsgi_app = _PrefixMiddleware(app.wsgi_app, application_root)

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(debug=True, host="0.0.0.0", port=int(os.environ.get("PORT") or 5000))

