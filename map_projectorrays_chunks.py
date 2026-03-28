from __future__ import annotations

import json
import re
from glob import glob
from pathlib import Path

CHUNKS = Path(__file__).resolve().parent / "director_dir_out" / "director" / "chunks"


def iter_key_entries() -> list[tuple[int, int, str]]:
    """
    KEY_-3.json isn't strict JSON (has \\xNN escapes), so we regex-scan the parts we need.
    Returns (sectionID, castID, fourCC).
    """

    txt = (CHUNKS / "KEY_-3.json").read_text("utf-8", errors="ignore")
    pat = re.compile(
        r'\{\s*"sectionID":\s*(\d+),\s*"castID":\s*(\d+),\s*"fourCC":\s*"([^"]+)"\s*\}'
    )
    out: list[tuple[int, int, str]] = []
    for sid, cast, cc in pat.findall(txt):
        if cc in {"STXT", "RTE0", "RTE1", "RTE2"}:
            out.append((int(sid), int(cast), cc))
    return out


def read_cast_names() -> dict[int, str]:
    names: dict[int, str] = {}
    for fp in glob(str(CHUNKS / "CASt-*.json")):
        try:
            d = json.loads(Path(fp).read_text("utf-8"))
            nm = d.get("info", {}).get("name")
            if nm:
                cast_id = int(Path(fp).stem.split("-")[1])
                names[cast_id] = nm
        except Exception:
            continue
    return names


def main() -> None:
    cast_to: dict[int, dict[str, int]] = {}
    for sid, cast, cc in iter_key_entries():
        cast_to.setdefault(cast, {})[cc] = sid

    names = read_cast_names()
    wanted_pat = re.compile(
        r"(sp\d+|t\d+|lvdx|qudx|ListNum|WrongCats|onstage|CorrectAnswer|UserAnswer|helpcat)\Z"
    )
    wanted: list[tuple[str, int]] = [
        (nm, cid) for cid, nm in names.items() if wanted_pat.match(nm)
    ]

    def keyfn(item: tuple[str, int]):
        nm, _ = item
        m = re.search(r"(\d+)\Z", nm)
        base = re.sub(r"\d+\Z", "", nm)
        return (base, int(m.group(1)) if m else -1, nm)

    wanted.sort(key=keyfn)

    print("Name\tCastID\tSTXT\tRTE2\tRTE1")
    for nm, cid in wanted:
        mm = cast_to.get(cid, {})
        print(f"{nm}\t{cid}\t{mm.get('STXT')}\t{mm.get('RTE2')}\t{mm.get('RTE1')}")


if __name__ == "__main__":
    main()

