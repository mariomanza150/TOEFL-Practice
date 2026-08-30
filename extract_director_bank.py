from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


BASE_DIR = Path(__file__).resolve().parent
CHUNKS_DIR = BASE_DIR / "director_dir_out" / "director" / "chunks"
OUT_BANK = BASE_DIR / "data" / "director_bank.json"
OUT_EXAM = BASE_DIR / "data" / "director_extracted.json"
OUT_CATEGORY_MAP = BASE_DIR / "data" / "category_map.json"

# Short Director category codes → display names (best-effort).
# Includes truncated / variant codes seen in STXT dumps.
CATEGORY_DISPLAY: Dict[str, str] = {
    "INF": "Infinitives",
    "APPOS": "Appositives",
    "APPO": "Appositives",
    "PREP PH": "Prepositional Phrases",
    "PREP PHR": "Prepositional Phrases",
    "PREP P": "Prepositional Phrases",
    "PREP": "Prepositions",
    "VERB": "Verb Forms",
    "VER": "Verb Forms",
    "VERB GRP": "Verb Forms",
    "ORDER": "Word Order",
    "ORDE": "Word Order",
    "ADJ CL": "Adjective Clauses",
    "ADJ C": "Adjective Clauses",
    "ADV CL": "Adverb Clauses",
    "ADV C": "Adverb Clauses",
    "N CL": "Noun Clauses",
    "SUBJ": "Subject-Verb Agreement",
    "SUBJ/VERB": "Subject-Verb Agreement",
    "SUBJ, VERB": "Subject-Verb Agreement",
    "SUB": "Subject-Verb Agreement",
    "SUBORD": "Subordinators",
    "SUBORD AJC": "Subordinators",
    "SUBORD AVC": "Subordinators",
    "CON": "Connectors",
    "CO": "Connectors",
    "CONNECT": "Connectors",
    "USAGE": "Usage",
    "ADV PH": "Adverb Phrases",
    "ADV PHR": "Adverb Phrases",
    "ADV P": "Adverb Phrases",
    "ADJ": "Adjectives",
    "AD": "Adjectives",
    "ADJ PH": "Adjective Phrases",
    "ADJ PHR": "Adjective Phrases",
    "ADJ P": "Adjective Phrases",
    "ADJ GRP": "Adjective Groups",
    "ADJ GR": "Adjective Groups",
    "NEG": "Negation",
    "N GRP": "Noun Groups",
    "GERUND": "Gerunds",
    "GERUND (PS)": "Gerunds",
    "GER": "Gerunds",
    "PASSIVE": "Passive Voice",
    "PARALLEL": "Parallel Structure",
    "INVERSION": "Inversion",
    "ARTICLE": "Articles",
    "ART": "Articles",
    "AR": "Articles",
    "PRONOUN": "Pronouns",
    "PRO": "Pronouns",
    "MODAL": "Modals",
    "COND": "Conditionals",
    "COMP": "Comparisons",
    "COUNT": "Countability",
}


def normalize_category_code(code: Optional[str]) -> Optional[str]:
    """Map raw/truncated codes to a display name; keep primary topic if compound."""
    if not code:
        return None
    code = code.strip().strip(",/")
    if not code:
        return None
    if code in CATEGORY_DISPLAY:
        return CATEGORY_DISPLAY[code]
    # Compound labels like "ADV CL, N CL" or "CON/VERB" — take first known token
    parts = re.split(r"[,/]+", code)
    for part in parts:
        part = part.strip()
        if part in CATEGORY_DISPLAY:
            return CATEGORY_DISPLAY[part]
    # Prefix fallbacks for truncated codes
    for prefix, display in (
        ("APPOS", "Appositives"),
        ("APPO", "Appositives"),
        ("ORDER", "Word Order"),
        ("ORDE", "Word Order"),
        ("VERB", "Verb Forms"),
        ("VER", "Verb Forms"),
        ("PREP", "Prepositional Phrases"),
        ("SUBJ", "Subject-Verb Agreement"),
        ("SUBORD", "Subordinators"),
        ("CONNECT", "Connectors"),
        ("CON", "Connectors"),
        ("ADJ CL", "Adjective Clauses"),
        ("ADV CL", "Adverb Clauses"),
        ("ADJ", "Adjectives"),
        ("ADV", "Adverb Phrases"),
        ("GER", "Gerunds"),
        ("INF", "Infinitives"),
        ("ART", "Articles"),
        ("PRO", "Pronouns"),
        ("USAGE", "Usage"),
        ("NEG", "Negation"),
    ):
        if code.startswith(prefix):
            return display
    return code


def read_stxt_text(path: Path) -> str:
    b = path.read_bytes()
    if len(b) < 12:
        return ""
    text_len = int.from_bytes(b[4:8], "big", signed=False)
    extra_len = int.from_bytes(b[8:12], "big", signed=False)
    off = 12 + extra_len
    payload = b[off : off + text_len]
    return payload.decode("latin1", errors="ignore")


def load_cast_name_to_stxt() -> Dict[str, Path]:
    cast_names: Dict[int, str] = {}
    for cast_json in CHUNKS_DIR.glob("CASt-*.json"):
        try:
            data = json.loads(cast_json.read_text(encoding="utf-8"))
            name = data.get("info", {}).get("name")
            if not isinstance(name, str) or not name:
                continue
            m = re.match(r"CASt-(?P<cast>\d+)\.json$", cast_json.name)
            if not m:
                continue
            cast_names[int(m.group("cast"))] = name
        except Exception:
            continue

    key_path = CHUNKS_DIR / "KEY_-3.json"
    if not key_path.exists():
        return {}
    key_txt = key_path.read_text(encoding="utf-8", errors="ignore")
    pat = re.compile(
        r'\{\s*"sectionID":\s*(\d+),\s*"castID":\s*(\d+),\s*"fourCC":\s*"([^"]+)"\s*\}'
    )
    cast_to_stxt: Dict[int, int] = {}
    for sid_s, cast_s, fourcc in pat.findall(key_txt):
        if fourcc != "STXT":
            continue
        cast_to_stxt[int(cast_s)] = int(sid_s)

    mapping: Dict[str, Path] = {}
    for cast_id, name in cast_names.items():
        stxt_sid = cast_to_stxt.get(cast_id)
        if not stxt_sid:
            continue
        fp = CHUNKS_DIR / f"STXT-{stxt_sid}.bin"
        if fp.exists():
            mapping[name] = fp
    return mapping


def _clean_text(s: str) -> str:
    s = s.replace("\r", "\n").replace("\x00", " ")
    s = re.sub(r"[ \t\f\v]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def _strip_leading_category(prompt: str) -> Tuple[Optional[str], str]:
    prompt = prompt.strip()
    m = re.match(
        r"^(?P<cat>[A-Z][A-Z0-9 /,&\-]{0,40})(?P<body>[A-Z\"''].*)$",
        prompt,
        re.S,
    )
    if m:
        cat = m.group("cat").strip(" ,")
        body = m.group("body").strip()
        if 2 <= len(cat) <= 40:
            return cat, body
    return None, prompt


def parse_t_questions(t_fields: Dict[int, str]) -> List[dict]:
    """Parse (A)-(D) question blocks from t* text buffers with absolute positions."""
    out: List[dict] = []
    for ti, t in sorted(t_fields.items()):
        idx = 0
        while True:
            a = t.find("(A)", idx)
            if a < 0:
                break
            b = t.find("(B)", a + 3)
            c = t.find("(C)", b + 3) if b >= 0 else -1
            d = t.find("(D)", c + 3) if c >= 0 else -1
            if min(b, c, d) < 0:
                break
            next_a = t.find("(A)", d + 3)
            end = next_a if next_a >= 0 else len(t)
            after = t[d + 3 : end]
            cm = re.match(
                r"\s*(.*?)([A-Z][A-Z0-9 /,&\-]{1,40})(?=[A-Z\"']|[A-Z][a-z])",
                after,
                re.S,
            )
            if cm:
                d_text = cm.group(1).strip()
                cat = cm.group(2).strip()
                q_end = d + 3 + cm.end(1)
                cat_end = d + 3 + cm.end(2)
            else:
                d_text = after.strip()
                cat = None
                q_end = end
                cat_end = end

            prompt_raw = t[idx:a].strip()
            lead_cat, prompt = _strip_leading_category(prompt_raw)
            if lead_cat and not cat:
                cat = lead_cat

            choices = [
                _clean_text(t[a + 3 : b]),
                _clean_text(t[b + 3 : c]),
                _clean_text(t[c + 3 : d]),
                _clean_text(d_text),
            ]
            prompt = _clean_text(prompt)
            if len(prompt) < 8 or any(len(ch) < 1 for ch in choices):
                idx = cat_end if cat else end
                continue

            out.append(
                {
                    "filenum": ti,
                    "prompt_start": idx + 1,
                    "prompt_end": q_end,
                    "a_pos": a + 1,
                    "cat_end": cat_end,
                    "question_text": prompt,
                    "choices": choices,
                    "category_code": cat,
                }
            )
            idx = cat_end if cat else end
    return out


def _iter_sp_records(sp_text: str) -> List[Tuple[int, str]]:
    """Yield (start_index, 60-char record) for plausible 4-choice records."""
    records: List[Tuple[int, str]] = []
    start0 = None
    for i in range(0, min(60, max(0, len(sp_text) - 60))):
        if (
            sp_text[i + 4] == "4"
            and sp_text[i + 1] in "1234"
            and sp_text[i + 2 : i + 4].isdigit()
        ):
            start0 = i
            break
    if start0 is None:
        start0 = 0
    for i in range(start0, len(sp_text) - 59, 60):
        rec = sp_text[i : i + 60]
        if rec[4] != "4" or rec[1] not in "1234":
            continue
        if not rec[2:15].replace(" ", "").isdigit():
            # allow space in user-answer slot (index 19) but header must be digits
            header = rec[:19].replace(" ", "0")
            if not header.isdigit():
                continue
        records.append((i, rec))
    return records


def parse_sp_answer_keys(sp_fields: Dict[int, str]) -> List[dict]:
    keys: List[dict] = []
    for sp_index, sp in sorted(sp_fields.items()):
        for start, rec in _iter_sp_records(sp):
            header = rec[:19].replace(" ", "0")
            if not header.isdigit():
                continue
            corr = int(rec[1])
            filenum = int(rec[2:4].replace(" ", "0") or "0")
            pstart = 1 + int(rec[5:10].replace(" ", "0") or "0")
            pend = int(rec[10:15].replace(" ", "0") or "0")
            cat_size = int(rec[15:17].replace(" ", "0") or "0")
            help_size = int(rec[17:19].replace(" ", "0") or "0")
            if filenum < 1 or filenum > 20:
                continue
            if pend < pstart:
                continue
            keys.append(
                {
                    "sp_index": sp_index,
                    "rec_start": start,
                    "correct": corr,  # 1-based
                    "filenum": filenum,
                    "pstart": pstart,
                    "pend": pend,
                    "cat_size": cat_size,
                    "help_size": help_size,
                }
            )
    return keys


def match_keys_to_questions(
    questions: List[dict], keys: List[dict], t_fields: Dict[int, str]
) -> Dict[str, int]:
    """Attach correct_choice_index and help_text; return skip counters."""
    by_f: Dict[int, List[dict]] = {}
    for q in questions:
        by_f.setdefault(q["filenum"], []).append(q)

    stats = {
        "keys_total": len(keys),
        "keys_matched": 0,
        "keys_unmatched": 0,
        "questions_keyed": 0,
    }

    for key in keys:
        candidates = by_f.get(key["filenum"], [])
        best = None
        for q in candidates:
            if q["prompt_start"] <= key["pend"] and q["prompt_end"] >= key["pstart"]:
                score = abs(q["a_pos"] - key["pstart"])
                if best is None or score < best[0]:
                    best = (score, q)
        if not best or best[0] >= 250:
            stats["keys_unmatched"] += 1
            continue
        stats["keys_matched"] += 1
        q = best[1]
        if q.get("correct_choice_index") is None:
            stats["questions_keyed"] += 1
        q["correct_choice_index"] = key["correct"] - 1

        # Help text sits after category code in the t buffer.
        tbuf = t_fields.get(key["filenum"], "")
        if key["help_size"] > 0 and q.get("cat_end"):
            help_start = q["cat_end"]  # 0-based index after category
            help_end = help_start + key["help_size"]
            if 0 <= help_start < len(tbuf):
                raw_help = tbuf[help_start : min(help_end, len(tbuf))]
                # Stop before next question text if help overruns.
                raw_help = re.split(r"(?=[A-Z][a-z])", raw_help, maxsplit=1)[0]
                help_text = _clean_text(raw_help)
                if help_text:
                    q["help_text"] = help_text
    return stats


def display_category(code: Optional[str]) -> Optional[str]:
    return normalize_category_code(code)


def build_macros(categories: List[str]) -> List[dict]:
    """Group fine categories into macro exam types."""
    buckets: List[Tuple[str, str, List[str]]] = [
        (
            "structure",
            "Sentence Structure",
            [
                "Word Order",
                "Inversion",
                "Parallel Structure",
                "Subject-Verb Agreement",
                "Negation",
            ],
        ),
        (
            "verbs",
            "Verb Forms & Voice",
            [
                "Verb Forms",
                "Passive Voice",
                "Gerunds",
                "Infinitives",
                "Modals",
                "Conditionals",
            ],
        ),
        (
            "modifiers",
            "Modifiers & Clauses",
            [
                "Adjective Clauses",
                "Adverb Clauses",
                "Noun Clauses",
                "Adjective Phrases",
                "Adverb Phrases",
                "Adjectives",
                "Adjective Groups",
                "Appositives",
            ],
        ),
        (
            "connectors",
            "Connectors & Subordinators",
            ["Connectors", "Subordinators"],
        ),
        (
            "prepositions",
            "Prepositions & Phrases",
            ["Prepositions", "Prepositional Phrases"],
        ),
        (
            "usage",
            "Usage, Articles & Pronouns",
            [
                "Usage",
                "Articles",
                "Pronouns",
                "Comparisons",
                "Countability",
                "Noun Groups",
            ],
        ),
    ]

    cat_set = set(categories)
    macros = []
    for mid, name, members in buckets:
        matched = sorted(c for c in members if c in cat_set)
        if matched:
            macros.append({"id": mid, "name": name, "categories": matched})

    covered = {c for m in macros for c in m["categories"]}
    leftover = sorted(c for c in categories if c not in covered)
    if leftover:
        macros.append(
            {"id": "other", "name": "Other Grammar Topics", "categories": leftover}
        )
    return macros


def build_bank() -> dict:
    cast_to_stxt = load_cast_name_to_stxt()

    def norm_sp(s: str) -> str:
        return s.replace("\r", "").replace("\n", "")

    t_fields: Dict[int, str] = {}
    sp_fields: Dict[int, str] = {}
    for name, path in cast_to_stxt.items():
        mt = re.fullmatch(r"t(\d+)", name)
        if mt:
            t_fields[int(mt.group(1))] = read_stxt_text(path)
            continue
        ms = re.fullmatch(r"sp(\d+)", name)
        if ms:
            sp_fields[int(ms.group(1))] = norm_sp(read_stxt_text(path))

    parsed = parse_t_questions(t_fields)
    keys = parse_sp_answer_keys(sp_fields)
    stats = match_keys_to_questions(parsed, keys, t_fields)

    questions: List[dict] = []
    seen_text: set[str] = set()
    for i, q in enumerate(parsed, start=1):
        if q.get("correct_choice_index") is None:
            continue
        if not (0 <= q["correct_choice_index"] < len(q["choices"])):
            continue
        # Drop severely truncated leading fragments from STXT cutoffs
        if len(q["question_text"]) < 20:
            continue
        dedupe = q["question_text"][:80] + "||" + "|".join(q["choices"])
        if dedupe in seen_text:
            continue
        seen_text.add(dedupe)

        code = q.get("category_code")
        display = display_category(code)
        help_text = q.get("help_text")
        questions.append(
            {
                "id": f"dir_t{q['filenum']}_{q['a_pos']}",
                "order": len(questions) + 1,
                "question_text": q["question_text"],
                "choices": q["choices"],
                "correct_choice_index": q["correct_choice_index"],
                "category": display,
                "category_code": code,
                "help_text": help_text,
                "explanation": help_text,
                "points": 1,
                "meta": {
                    "filenum": q["filenum"],
                    "prompt_start": q["prompt_start"],
                    "prompt_end": q["prompt_end"],
                },
            }
        )

    categories = sorted(
        {q["category"] for q in questions if q.get("category")}
        | {q["category_code"] for q in questions if q.get("category_code")}
    )

    return {
        "meta": {
            "source": "director.dir via projectorRays STXT dump",
            "notes": {
                "t_buffers": sorted(t_fields.keys()),
                "sp_fields": sorted(sp_fields.keys()),
                "questions_parsed": len(parsed),
                "questions_built": len(questions),
                **stats,
            },
        },
        "questions": questions,
        "macros": build_macros(
            sorted({q["category"] for q in questions if q.get("category")})
        ),
    }


def bank_to_exam(bank: dict) -> dict:
    questions = []
    for q in bank["questions"]:
        questions.append(
            {
                "id": q["id"],
                "order": q["order"],
                "question_text": q["question_text"],
                "choices": q["choices"],
                "correct_choice_index": q["correct_choice_index"],
                "category": q.get("category"),
                "explanation": q.get("explanation") or q.get("help_text"),
                "points": q.get("points", 1),
            }
        )
    return {
        "exam_title": "Director Grammar Practice",
        "exam_code": "director_extracted",
        "description": (
            "Structure and written-expression style grammar questions "
            "extracted from the legacy Director practice movie."
        ),
        "total_duration_minutes": 60,
        "sections": [
            {
                "id": "structure",
                "name": "Structure & Written Expression",
                "description": "Choose the best word or phrase to complete each sentence.",
                "questions": questions,
            }
        ],
        "passages": [],
    }


def main() -> None:
    bank = build_bank()
    OUT_BANK.parent.mkdir(parents=True, exist_ok=True)
    OUT_BANK.write_text(
        json.dumps(bank, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    exam = bank_to_exam(bank)
    OUT_EXAM.write_text(
        json.dumps(exam, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    macros = bank.get("macros") or []
    OUT_CATEGORY_MAP.write_text(
        json.dumps({"macros": macros}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # Isolate unkeyed org dump so it cannot shadow the keyed exam.
    raw_dir = BASE_DIR / "data" / "_raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    org = BASE_DIR / "data" / "director_extracted_org.json"
    if org.exists():
        dest = raw_dir / "director_extracted_org.json"
        org.replace(dest)
        print(f"Moved unkeyed org dump to {dest}")

    print(f"Wrote bank: {OUT_BANK}")
    print(f"Wrote exam: {OUT_EXAM}")
    print(f"Wrote category map: {OUT_CATEGORY_MAP}")
    print(json.dumps(bank["meta"]["notes"], indent=2))


if __name__ == "__main__":
    main()
