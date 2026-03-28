from __future__ import annotations

import hmac
import json
import math
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from flask import (
    Flask,
    Response,
    abort,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"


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

    for path in DATA_DIR.glob("*.json"):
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
    for p in data.get("passages", []):
        passage = Passage(
            id=p["id"],
            section_id=p["section_id"],
            title=p.get("title", ""),
            text=p.get("text", ""),
        )
        passages_map[passage.id] = passage

    sections: List[Section] = []
    for s in data.get("sections", []):
        questions: List[Question] = []
        for q in s.get("questions", []):
            question = Question(
                id=q["id"],
                order=int(q.get("order", 0)),
                question_text=q["question_text"],
                choices=list(q.get("choices", [])),
                correct_choice_index=q.get("correct_choice_index"),
                explanation=q.get("explanation"),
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

    # Deterministic-ish shuffle: stable by time but not cryptographic
    filtered.sort(key=lambda x: (x.order, x.id))
    # spread by stepping
    if len(filtered) <= n:
        return filtered
    step = max(1, len(filtered) // n)
    picked = [filtered[i] for i in range(0, len(filtered), step)][:n]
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


def create_app() -> Flask:
    app = Flask(__name__)
    app.secret_key = "dev-secret-key-change-me"
    app.jinja_env.globals["chr"] = chr
    app.jinja_env.globals["is_admin"] = lambda: bool(session.get("is_admin"))

    admin_password = os.environ.get("ADMIN_PASSWORD") or "admin"
    using_default_admin_password = admin_password == "admin"

    def require_admin():
        if not session.get("is_admin"):
            return redirect(url_for("login", next=request.path))
        return None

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

        # derive available categories from bank
        categories = sorted({normalize_category(q.category) for q in bank})

        if request.method == "POST":
            macro_id = request.form.get("macro_id") or "all"
            selected_categories = request.form.getlist("categories")

            picked = select_questions(
                bank=bank,
                macro_id=macro_id,
                selected_categories=selected_categories,
                macros=macros,
                n=20,
            )

            session_id = str(int(time.time() * 1000))
            session["test"] = {
                "id": session_id,
                "exam_code": exam.exam_code,
                "macro_id": macro_id,
                "selected_categories": selected_categories,
                "question_ids": [q.id for q in picked],
                "idx": 0,
                "answers": {},
                "started_at": time.time(),
            }

            return redirect(url_for("take_view", exam_code=exam.exam_code))

        return render_template(
            "start.html",
            exam=exam,
            macros=macros,
            categories=categories,
        )

    #@app.route("/start/<exam_code>", methods=["GET", "POST"], endpoint="start_exam")
    #def start_view(exam_code: str):
    #    try:
    #        exam = load_exam(exam_code)
    #        return render_template("exam.html", exam=exam)
    #    except KeyError:
    #        abort(404, "Exam not found")

    @app.route("/take/<exam_code>", methods=["GET", "POST"])
    def take_view(exam_code: str):
        exam = load_exam(exam_code)
        test = session.get("test")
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
            if choice is not None and choice != "":
                try:
                    test["answers"][q.id] = int(choice)
                except ValueError:
                    pass

            if action == "prev":
                idx = max(0, idx - 1)
            elif action == "next":
                idx = min(len(qids) - 1, idx + 1)
            elif action == "submit":
                session["test"] = test
                return redirect(url_for("results_session_view", exam_code=exam_code))

            test["idx"] = idx
            session["test"] = test
            return redirect(url_for("take_view", exam_code=exam_code))

        user_choice = test.get("answers", {}).get(q.id)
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
        exam = load_exam(exam_code)
        test = session.get("test")
        if not test or test.get("exam_code") != exam_code:
            return redirect(url_for("index"))

        bank = {q.id: q for q in build_question_bank_from_exam(exam)}
        qids: List[str] = test.get("question_ids", [])
        answers: Dict[str, int] = test.get("answers", {})

        detailed: List[Dict[str, Any]] = []
        total_points = 0
        earned_points = 0
        has_key = True

        cat_totals: Dict[str, int] = {}
        cat_earned: Dict[str, int] = {}

        for qid in qids:
            q = bank.get(qid)
            if not q:
                continue
            total_points += q.points
            user_choice = answers.get(q.id)
            if q.correct_choice_index is None:
                has_key = False
            is_correct = (
                q.correct_choice_index is not None
                and user_choice == q.correct_choice_index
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

        overall_percent = (
            (earned_points / total_points * 100) if total_points else 0.0
        )

        cat_rows = []
        for cat, tot in cat_totals.items():
            earn = cat_earned.get(cat, 0)
            acc = (earn / tot * 100) if tot else 0.0
            cat_rows.append({"category": cat, "earned": earn, "total": tot, "acc": acc})
        weakest = compute_study_suggestions(detailed) if has_key else []

        return render_template(
            "results_session.html",
            exam=exam,
            detailed=detailed,
            total_points=total_points,
            earned_points=earned_points,
            overall_percent=overall_percent,
            categories=sorted(cat_rows, key=lambda r: (-r["total"], r["category"])),
            weakest=weakest,
            has_key=has_key,
        )

    @app.route("/exam/<exam_code>", methods=["GET", "POST"])
    def exam_view(exam_code: str):
        exam = load_exam(exam_code)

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
        exam = load_exam(exam_code)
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

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(debug=True)

