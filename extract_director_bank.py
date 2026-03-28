from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple


BASE_DIR = Path(__file__).resolve().parent
CHUNKS_DIR = BASE_DIR / "director_dir_out" / "director" / "chunks"
OUT_BANK = BASE_DIR / "data" / "director_bank.json"

LVDX_SCALE = 100
QUDX_SCALE = 10

# sp* record fields appear stored as fixed-width digit strings
SP_FILENUM_SCALE = 10
SP_POS_SCALE = 10
SP_OFFSET_SCALE = 10
SP_SIZE_SCALE = 1

# A single question block in `t*` buffers.
# Question blocks in `t*` are concatenated with an all-caps category code
# immediately after the (D) line, then the next prompt begins right away.
# We must stop the (D) capture *before* that category code to avoid bleeding
# into the next question (e.g. "depictingINFHillary Clinton, ...").
_QBLOCK_RE = re.compile(
    r"(?P<prompt>.*?)\r\r"
    r"\(A\)\s*(?P<a>.*?)\r"
    r"\(B\)\s*(?P<b>.*?)\r"
    r"\(C\)\s*(?P<c>.*?)\r"
    r"\(D\)\s*(?P<d>.*?)(?=(?:[A-Z/ ]{2,})|$)",
    re.DOTALL,
)


@dataclass(frozen=True)
class SpRecord:
    qtype: int
    correct: int
    filenum: int
    num_answers: int
    prompt_start_1idx: int  # 1-indexed
    prompt_end_1idx: int  # 1-indexed
    cat_size: int
    help_size: int
    offsets_raw: str  # 10 * num_answers chars


def read_stxt_text(path: Path) -> str:
    """
    STXT chunk format (observed):
    - u32 unk0
    - u32 textLen
    - u32 extraLen
    - extraLen bytes of metadata
    - textLen bytes of text payload (latin1-ish, uses \\r newlines)
    """
    b = path.read_bytes()
    if len(b) < 12:
        return ""
    text_len = int.from_bytes(b[4:8], "big", signed=False)
    extra_len = int.from_bytes(b[8:12], "big", signed=False)
    off = 12 + extra_len
    payload = b[off : off + text_len]
    return payload.decode("latin1", errors="ignore")


def _find_stxt_for_cast_section(cast_section_id: int) -> Optional[int]:
    # In this movie, STXT sections tend to appear within the next few IDs.
    for delta in range(1, 7):
        sid = cast_section_id + delta
        if (CHUNKS_DIR / f"STXT-{sid}.bin").exists():
            return sid
    return None


def load_cast_name_to_stxt() -> Dict[str, Path]:
    """
    Builds mapping of cast member name (e.g. 't1', 'sp1', 'lvdx') -> STXT-*.bin path.
    Uses `KEY_-3.json` to map CASt castIDs to exact STXT sectionIDs.
    """
    # Read castID -> name from CASt JSON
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
            cast_id = int(m.group("cast"))
            cast_names[cast_id] = name
        except Exception:
            continue

    # Read castID -> STXT sectionID from KEY_-3.json (not strict JSON, regex scan).
    key_txt = (CHUNKS_DIR / "KEY_-3.json").read_text(encoding="utf-8", errors="ignore")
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


def parse_sp_records(sp_text: str) -> List[SpRecord]:
    raise RuntimeError("Not used; we parse via Lingo algorithm now.")


def lingo_value(s: str) -> int:
    # Director/Lingo's value() is very forgiving with whitespace inside numeric slices.
    s = re.sub(r"\s+", "", s)
    if not s:
        return 0
    # Lingo value() tolerates spaces; we do too.
    # If it ever contains non-digits, fall back to 0.
    if not re.fullmatch(r"[0-9]+", s):
        return 0
    return int(s, 10)


def char_range_1idx(s: str, start_1: int, end_1: int) -> str:
    # Inclusive 1-indexed range.
    if start_1 < 1:
        start_1 = 1
    if end_1 < start_1:
        return ""
    return s[start_1 - 1 : end_1]


def parse_fixed_width_ints(field_text: str, width: int) -> List[int]:
    """
    Parse fixed-width numeric tables as strict digit groups.

    Some STXT dumps contain stray digits outside the actual table; grouping by
    `width` after stripping can misalign the entire stream. Instead, we only
    accept exact `width`-digit tokens.
    """
    tokens = re.findall(rf"\d{{{width}}}", field_text)
    out: List[int] = []
    for t in tokens:
        out.append(int(t, 10))
    return out


def extract_from_lingo(
    lvdx: str,
    qudx: str,
    sp_fields: Dict[int, str],
    t_fields: Dict[int, str],
) -> List[dict]:
    questions: List[dict] = []

    def value5(field_text: str, entry_idx_1: int) -> int:
        n2 = entry_idx_1 * 5
        n1 = n2 - 4
        return lingo_value(char_range_1idx(field_text, n1, n2))

    num_levels = len(lvdx) // 5
    num_qudx = len(qudx) // 5

    for level_idx_1 in range(1, num_levels + 1):
        base_raw = value5(lvdx, level_idx_1)
        base = base_raw // LVDX_SCALE
        for gqnum in range(1, 21):
            ldx1 = base + gqnum
            if ldx1 <= 0 or ldx1 > num_qudx:
                continue
            ldx2_raw = value5(qudx, ldx1)
            ldx2 = ldx2_raw // QUDX_SCALE

            lsfilenum = 1 + (ldx2 // 2400)
            ldx2 = ldx2 % 2400
            sp = sp_fields.get(lsfilenum)
            if not sp:
                continue

            n1 = (ldx2 * 10) + 1

            gqtype = lingo_value(char_range_1idx(sp, n1, n1))
            n1 += 1
            gCorrectanswer = lingo_value(char_range_1idx(sp, n1, n1))
            n1 += 1
            gfilenum_raw = lingo_value(char_range_1idx(sp, n1, n1 + 1))
            gfilenum = gfilenum_raw // SP_FILENUM_SCALE
            n1 += 2
            gnumAnswers = lingo_value(char_range_1idx(sp, n1, n1))
            n1 += 1
            gpromptstart = 1 + (lingo_value(char_range_1idx(sp, n1, n1 + 4)) // SP_POS_SCALE)
            n1 += 5
            gpromptend = lingo_value(char_range_1idx(sp, n1, n1 + 4)) // SP_POS_SCALE
            n1 += 5
            lcatsize = lingo_value(char_range_1idx(sp, n1, n1 + 1)) // SP_SIZE_SCALE
            n1 += 2
            lchlpsize = lingo_value(char_range_1idx(sp, n1, n1 + 1)) // SP_SIZE_SCALE
            n1 += 2
            ganswloc = n1
            _guseranswer = lingo_value(char_range_1idx(sp, n1, n1))
            n1 += 1
            n2 = n1 + (gnumAnswers * 10) - 1
            goffsets = char_range_1idx(sp, n1, n2)

            tbuf = t_fields.get(gfilenum)
            if not tbuf:
                continue

            gqbuffer = char_range_1idx(tbuf, gpromptstart, gpromptend)

            # category/help are stored immediately after prompt in the t field
            cat_start = gpromptend + 1
            cat_end = gpromptend + lcatsize
            gcat = char_range_1idx(tbuf, cat_start, cat_end).strip() if lcatsize else ""
            help_start = cat_end + 1
            help_end = help_start - 1 + lchlpsize
            ghelp = (
                char_range_1idx(tbuf, help_start, help_end).strip() if lchlpsize else ""
            )

            # parse choices using offsets inside gqbuffer (Lingo's setUnderline)
            choices: List[str] = []
            ok = True
            off_n1 = 1
            for _ in range(gnumAnswers):
                ls = 1 + (
                    lingo_value(char_range_1idx(goffsets, off_n1, off_n1 + 4))
                    // SP_OFFSET_SCALE
                )
                off_n1 += 5
                le = (
                    lingo_value(char_range_1idx(goffsets, off_n1, off_n1 + 4))
                    // SP_OFFSET_SCALE
                )
                off_n1 += 5
                if le < ls:
                    ok = False
                    break
                choices.append(
                    char_range_1idx(gqbuffer, ls, le).replace("\r", "\n").strip()
                )

            if not ok or len(choices) < 2:
                continue

            # `gqbuffer` can include tail text from the previous question. Use the
            # decoded offsets to identify which (A)-(D) block we actually want.
            def norm(s: str) -> str:
                return " ".join(s.replace("\r", "\n").split()).strip()

            wanted = [norm(c) for c in choices]
            picked = None
            for m in _QBLOCK_RE.finditer(gqbuffer):
                parsed = [
                    norm(m.group("a")),
                    norm(m.group("b")),
                    norm(m.group("c")),
                    norm(m.group("d")),
                ]
                if parsed == wanted:
                    picked = m
                    break

            if picked is None:
                # fallback: first block
                picked = _QBLOCK_RE.search(gqbuffer)

            if not picked:
                continue

            prompt = picked.group("prompt").replace("\r", "\n").strip()

            # Category/help are not necessarily right after gpromptend if gqbuffer
            # contains more than one block. Use the picked block end.
            abs_end_0 = (gpromptstart - 1) + picked.end()
            cat_start = abs_end_0 + 1
            cat_end = abs_end_0 + lcatsize
            gcat = char_range_1idx(tbuf, cat_start, cat_end).strip() if lcatsize else ""
            help_start = cat_end + 1
            help_end = help_start - 1 + lchlpsize
            ghelp = (
                char_range_1idx(tbuf, help_start, help_end).strip() if lchlpsize else ""
            )

            questions.append(
                {
                    "id": f"lvl{level_idx_1}_q{gqnum}",
                    "order": len(questions) + 1,
                    "question_text": prompt,
                    "choices": choices,
                    "correct_choice_index": (gCorrectanswer - 1)
                    if 1 <= gCorrectanswer <= len(choices)
                    else None,
                    "category": gcat or None,
                    "help_text": ghelp or None,
                    "meta": {
                        "level": level_idx_1,
                        "gqnum": gqnum,
                        "qtype": gqtype,
                        "filenum": gfilenum,
                        "numAnswers": gnumAnswers,
                        "promptstart": gpromptstart,
                        "promptend": gpromptend,
                        "answloc": ganswloc,
                        "sp_index": lsfilenum,
                        "qudx_entry": ldx2_raw,
                        "ldx1": ldx1,
                        "raw": {
                            "size_scale": SP_SIZE_SCALE,
                            "lvdx_scale": LVDX_SCALE,
                            "qudx_scale": QUDX_SCALE,
                        },
                    },
                }
            )

    return questions


def extract_from_sp_enumeration(
    sp_fields: Dict[int, str],
    t_fields: Dict[int, str],
) -> List[dict]:
    """
    Enumerate every possible sp-record slot (ldx2=0..2399) across sp1..sp8 and
    keep only records that can be validated against the actual (A)-(D) text block.
    """
    out: List[dict] = []
    seen_key: set[tuple[int, int, int]] = set()  # (filenum, promptstart, promptend)

    for sp_index, sp in sorted(sp_fields.items()):
        for ldx2 in range(0, 2400):
            n1 = (ldx2 * 10) + 1
            if n1 + 80 > len(sp):
                break

            gqtype = lingo_value(char_range_1idx(sp, n1, n1))
            gCorrectanswer = lingo_value(char_range_1idx(sp, n1 + 1, n1 + 1))
            gfilenum_raw = lingo_value(char_range_1idx(sp, n1 + 2, n1 + 3))
            gfilenum = gfilenum_raw // SP_FILENUM_SCALE
            gnumAnswers = lingo_value(char_range_1idx(sp, n1 + 4, n1 + 4))
            if gfilenum not in t_fields:
                continue
            if gnumAnswers != 4:
                continue
            if gCorrectanswer not in (1, 2, 3, 4):
                continue

            gpromptstart = 1 + (
                lingo_value(char_range_1idx(sp, n1 + 5, n1 + 9)) // SP_POS_SCALE
            )
            gpromptend = (
                lingo_value(char_range_1idx(sp, n1 + 10, n1 + 14)) // SP_POS_SCALE
            )
            lcatsize = lingo_value(char_range_1idx(sp, n1 + 15, n1 + 16))
            lchlpsize = lingo_value(char_range_1idx(sp, n1 + 17, n1 + 18))
            ganswloc = n1 + 19

            # Offsets are fixed 4 answers => 40 chars starting at n1+20
            goffsets = char_range_1idx(sp, n1 + 20, n1 + 59)

            tbuf = t_fields[gfilenum]
            if not (1 <= gpromptstart < gpromptend <= len(tbuf)):
                continue

            key = (gfilenum, gpromptstart, gpromptend)
            if key in seen_key:
                continue

            gqbuffer = char_range_1idx(tbuf, gpromptstart, gpromptend)
            # Parse all blocks and select the one matching offsets-sliced choices.
            def norm(s: str) -> str:
                return " ".join(s.replace("\r", "\n").split()).strip()

            # Validate offset-sliced choices match parsed choices.
            choices: List[str] = []
            off_n1 = 1
            ok = True
            for _ in range(4):
                ls = 1 + (
                    lingo_value(char_range_1idx(goffsets, off_n1, off_n1 + 4))
                    // SP_OFFSET_SCALE
                )
                off_n1 += 5
                le = (
                    lingo_value(char_range_1idx(goffsets, off_n1, off_n1 + 4))
                    // SP_OFFSET_SCALE
                )
                off_n1 += 5
                if le < ls:
                    ok = False
                    break
                choices.append(
                    char_range_1idx(gqbuffer, ls, le).replace("\r", "\n").strip()
                )
            if not ok:
                continue
            wanted = [norm(c) for c in choices]
            picked = None
            for m in _QBLOCK_RE.finditer(gqbuffer):
                parsed = [norm(m.group("a")), norm(m.group("b")), norm(m.group("c")), norm(m.group("d"))]
                if parsed == wanted:
                    picked = m
                    break
            if not picked:
                continue

            prompt = picked.group("prompt").replace("\r", "\n").strip()

            # Category/help sit after promptend in t field
            abs_end_0 = (gpromptstart - 1) + picked.end()
            cat_start = abs_end_0 + 1
            cat_end = abs_end_0 + lcatsize
            gcat = char_range_1idx(tbuf, cat_start, cat_end).strip() if lcatsize else ""
            help_start = cat_end + 1
            help_end = help_start - 1 + lchlpsize
            ghelp = (
                char_range_1idx(tbuf, help_start, help_end).strip() if lchlpsize else ""
            )

            seen_key.add(key)
            out.append(
                {
                    "id": f"sp{sp_index}_ldx2{ldx2}_t{gfilenum}_{gpromptstart}_{gpromptend}",
                    "order": len(out) + 1,
                    "question_text": prompt,
                    "choices": choices,
                    "correct_choice_index": gCorrectanswer - 1,
                    "category": gcat or None,
                    "help_text": ghelp or None,
                    "meta": {
                        "sp_index": sp_index,
                        "ldx2": ldx2,
                        "qtype": gqtype,
                        "filenum_raw": gfilenum_raw,
                        "filenum": gfilenum,
                        "promptstart": gpromptstart,
                        "promptend": gpromptend,
                        "answloc": ganswloc,
                        "cat_size": lcatsize,
                        "help_size": lchlpsize,
                    },
                }
            )

    return out


def build_bank() -> dict:
    cast_to_stxt = load_cast_name_to_stxt()

    def norm_numeric_field(s: str) -> str:
        # Keep spaces (Director sometimes pads with spaces), but remove line breaks
        # introduced by STXT serialization.
        return s.replace("\r", "").replace("\n", "")

    def digits_only(s: str) -> str:
        return "".join(ch for ch in s if ch.isdigit())

    lvdx = (
        norm_numeric_field(read_stxt_text(cast_to_stxt["lvdx"]))
        if "lvdx" in cast_to_stxt
        else ""
    )
    qudx = (
        norm_numeric_field(read_stxt_text(cast_to_stxt["qudx"]))
        if "qudx" in cast_to_stxt
        else ""
    )

    # Load all t buffers (t1..tN)
    t_buffers: Dict[int, str] = {}
    for name, path in cast_to_stxt.items():
        mt = re.fullmatch(r"t(\d+)", name)
        if not mt:
            continue
        tnum = int(mt.group(1))
        t_buffers[tnum] = read_stxt_text(path)

    # Load all sp buffers (sp1..spN)
    sp_fields: Dict[int, str] = {}
    for name, path in cast_to_stxt.items():
        ms = re.fullmatch(r"sp(\d+)", name)
        if not ms:
            continue
        spnum = int(ms.group(1))
        # Keep alignment: record boundaries depend on exact character positions.
        # Lingo's value() ignores whitespace inside the slice, and our lingo_value()
        # does the same, so we keep spaces and only strip line breaks.
        sp_fields[spnum] = norm_numeric_field(read_stxt_text(path))

    questions = extract_from_sp_enumeration(sp_fields=sp_fields, t_fields=t_buffers)

    return {
        "meta": {
            "source": "director.dir via projectorRays STXT dump",
            "notes": {
                "lvdx_len": len(lvdx) if lvdx else 0,
                "qudx_len": len(qudx) if qudx else 0,
                "lvdx_scale": LVDX_SCALE,
                "qudx_scale": QUDX_SCALE,
                "sp_size_scale": SP_SIZE_SCALE,
                "sp_fields": sorted(sp_fields.keys()),
                "questions_built": len(questions),
                "t_buffers": sorted(t_buffers.keys()),
            },
        },
        "questions": questions,
    }


def main() -> None:
    bank = build_bank()
    OUT_BANK.parent.mkdir(parents=True, exist_ok=True)
    OUT_BANK.write_text(json.dumps(bank, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote bank: {OUT_BANK}")
    print(json.dumps(bank['meta']['notes'], indent=2))


if __name__ == "__main__":
    main()

