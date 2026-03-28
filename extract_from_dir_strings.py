from __future__ import annotations

import json
import re
from dataclasses import dataclass, asdict
from collections import deque
from pathlib import Path
from typing import Iterable, List, Optional, Tuple


BASE_DIR = Path(__file__).resolve().parent


@dataclass
class ExtractedQuestion:
    question_text: str
    choices: List[str]
    category: Optional[str] = None


def _iter_choice_blocks(flat: str) -> Iterable[Tuple[str, str, str, str, str]]:
    """
    Streaming parser that avoids catastrophic regex backtracking by scanning for
    the explicit markers in order: (A) (B) (C) (D).
    Returns tuples: (question_text, A, B, C, D)
    """

    def find(tok: str, start: int) -> int:
        return flat.find(tok, start)

    i = 0
    n = len(flat)
    while i < n:
        a_pos = find("(A)", i)
        if a_pos == -1:
            break
        b_pos = find("(B)", a_pos + 3)
        c_pos = find("(C)", b_pos + 3) if b_pos != -1 else -1
        d_pos = find("(D)", c_pos + 3) if c_pos != -1 else -1
        if b_pos == -1 or c_pos == -1 or d_pos == -1:
            break

        # Next (A) begins the next question block; if absent, consume to end.
        next_a = find("(A)", d_pos + 3)
        end = next_a if next_a != -1 else n

        q = flat[i:a_pos]
        a = flat[a_pos + 3 : b_pos]
        b = flat[b_pos + 3 : c_pos]
        c = flat[c_pos + 3 : d_pos]
        d = flat[d_pos + 3 : end]

        yield q, a, b, c, d
        i = end

_CONTROL_MARKERS = [
    "on mouseUp",
    "on enterFrame",
    "on exitFrame",
    "global ",
    "set the ",
    "put ",
    "go(",
    "member ",
    "sprite ",
    "field ",
]


def _clean_space(s: str) -> str:
    s = s.replace("\x00", " ")
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def _looks_like_code(s: str) -> bool:
    sl = s.strip().lower()
    return any(sl.startswith(m.lower()) for m in _CONTROL_MARKERS)


def _extract_category_prefix(q: str) -> Tuple[Optional[str], str]:
    """
    Many items appear as e.g. "SUBJ, NEGUnless proper posture..."
    We treat the initial all-caps run as 'category' if it's immediately
    followed by a capitalized sentence start with no delimiter besides
    whitespace or punctuation.
    """
    q = q.strip()
    m = re.match(r"^(?P<cat>[A-Z][A-Z0-9 ,\-&/]+)(?P<body>[A-Z][a-z].*)$", q)
    if m:
        cat = m.group("cat").strip(" ,")
        body = m.group("body").strip()
        if 2 <= len(cat) <= 80:
            return cat, body
    return None, q


def extract_questions(text: str) -> List[ExtractedQuestion]:
    """
    Parse the Sysinternals Strings output line-by-line.
    This avoids issues where the raw dump contains many other '(A)' patterns.
    """

    def strip_prefixes(s: str) -> str:
        s = s.strip()
        s = re.sub(r"^f(?=[A-Z])", "", s)
        return s.strip()

    q_lines = deque(maxlen=4)  # keep only the prompt-adjacent lines
    current: dict = {}
    questions: List[ExtractedQuestion] = []
    carry_prompt: Optional[str] = None

    choice_re = re.compile(r"^\((?P<label>[ABCD])\)\s*(?P<text>.*)$")
    split_re = re.compile(r"(?<=[a-z])(?=[A-Z]{2,}[A-Z0-9 ,\-&/]*[A-Z][a-z])")

    def is_noise_line(line: str) -> bool:
        if not line:
            return True
        if line.startswith("Strings v") or line.startswith("Copyright (C)"):
            return True
        if line.startswith(";") or line.startswith("Mac:") or line.startswith("Win:"):
            return True
        if re.fullmatch(r"[0-9 ]{40,}", line):
            return True
        if len(line) > 350 and "____" not in line:
            return True
        return False

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        m = choice_re.match(line)
        if m:
            label = m.group("label")
            raw_choice_text = _clean_space(m.group("text"))
            if raw_choice_text:
                # Some dumps concatenate the next prompt immediately after an option, e.g.:
                # "(D) NeverSUBJ, NEGUnless proper posture..."
                # Split at the first lower->UPPER transition that looks like a category+sentence start.
                remainder = None
                msplit = split_re.search(raw_choice_text)
                if msplit:
                    idx = msplit.start()
                    left = _clean_space(raw_choice_text[:idx])
                    right = _clean_space(raw_choice_text[idx:])
                    if left:
                        current[label] = left
                    if right:
                        remainder = right
                else:
                    current[label] = raw_choice_text

                if remainder:
                    carry_prompt = remainder

            # Once we have A-D, finalize a question.
            if all(k in current for k in ("A", "B", "C", "D")):
                q = _clean_space(" ".join(list(q_lines)))
                q = strip_prefixes(q)

                if q and not _looks_like_code(q) and len(q) >= 12:
                    cat, q_body = _extract_category_prefix(q)
                    questions.append(
                        ExtractedQuestion(
                            question_text=q_body,
                            choices=[current["A"], current["B"], current["C"], current["D"]],
                            category=cat,
                        )
                    )

                # Reset for next question
                q_lines.clear()
                if carry_prompt:
                    q_lines.append(carry_prompt)
                current = {}
                carry_prompt = None

            continue

        # If we are in the middle of collecting choices, ignore unrelated lines
        # until the block completes.
        if current:
            continue

        # Otherwise, accumulate prompt lines (questions can span multiple lines).
        if _looks_like_code(line) or is_noise_line(line):
            q_lines.clear()
            continue
        q_lines.append(line)

    # Deduplicate exact repeats (the DIR may contain multiple copies)
    seen = set()
    uniq: List[ExtractedQuestion] = []
    for q in questions:
        key = (q.category, q.question_text, tuple(q.choices))
        if key in seen:
            continue
        seen.add(key)
        uniq.append(q)

    return uniq


def build_exam_json(questions: Iterable[ExtractedQuestion]) -> dict:
    q_list = list(questions)
    return {
        "exam_title": "Extracted Director Exam (auto)",
        "exam_code": "director_extracted",
        "description": "Auto-extracted from director.dir via strings scan. Validate and correct as needed.",
        "total_duration_minutes": 60,
        "sections": [
            {
                "id": "extracted",
                "name": "Extracted Questions",
                "description": "Imported from legacy Director content.",
                "questions": [
                    {
                        "id": f"q_{i+1}",
                        "order": i + 1,
                        "question_text": q.question_text,
                        "choices": q.choices,
                        "correct_choice_index": None,
                        "explanation": q.category,
                        "points": 1,
                    }
                    for i, q in enumerate(q_list)
                ],
            }
        ],
        "passages": [],
    }


def main() -> None:
    src = BASE_DIR / "dir_strings.txt"
    if not src.exists():
        raise SystemExit("Missing dir_strings.txt. Run Strings on director.dir first.")

    raw = src.read_bytes()
    # Sysinternals Strings commonly emits UTF-16LE with BOM on Windows.
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        text = raw.decode("utf-16", errors="ignore")
    else:
        text = raw.decode("utf-8", errors="ignore")
    qs = extract_questions(text)

    out = BASE_DIR / "data" / "director_extracted.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(build_exam_json(qs), ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Extracted questions: {len(qs)}")
    print(f"Wrote: {out}")


if __name__ == "__main__":
    main()

