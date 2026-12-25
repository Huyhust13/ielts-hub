"""Cambridge IELTS Reading pack loader & smart answer grader.

Pack layout under `<IELTS_PACK_DIR>/reading/`:
  index.json
  cam18/t1.json
  cam18/t1_p1_pg1.jpg ...
  cam18/t1_key.jpg
"""
import json
import os
import re

from .writing_bank import estimate_reading_band

TEST_ID_RE = re.compile(r"^cam(\d{2})_t([1-4])$")
BOOK_DIR_RE = re.compile(r"^cam(\d{2})$")
IMG_NAME_RE = re.compile(r"^[a-z0-9_-]+\.(?:jpg|jpeg|png)$")

TF_SHORTHAND = {
    "t": "true",
    "f": "false",
    "ng": "not given",
    "y": "yes",
    "n": "no",
}


def parse_test_id(test_id):
    if not isinstance(test_id, str):
        return None
    m = TEST_ID_RE.fullmatch(test_id)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def load_catalog(pack_dir):
    if not pack_dir:
        return {"version": 1, "totalTests": 0, "books": []}
    path = os.path.join(pack_dir, "reading", "index.json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"version": 1, "totalTests": 0, "books": []}


def load_test(pack_dir, test_id):
    parsed = parse_test_id(test_id)
    if not parsed:
        raise ValueError("Invalid reading test id.")
    book, test_num = parsed
    path = os.path.join(pack_dir, "reading", f"cam{book:02d}", f"t{test_num}.json")
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def page_image_path(pack_dir, book_dir, filename):
    if not pack_dir or not isinstance(book_dir, str) or not isinstance(filename, str):
        return None
    if not BOOK_DIR_RE.fullmatch(book_dir) or not IMG_NAME_RE.fullmatch(filename):
        return None
    base = os.path.realpath(os.path.join(pack_dir, "reading"))
    target = os.path.realpath(os.path.join(base, book_dir, filename))
    if not target.startswith(base + os.sep) or not os.path.isfile(target):
        return None
    return target


def _norm(val):
    s = str(val or "").strip().lower()
    s = s.replace("\u2018", "'").replace("\u2019", "'")
    s = re.sub(r"[\.,;:!?]+$", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return TF_SHORTHAND.get(s, s)


def _expand_variants(expected):
    """Expand Cambridge alternative formats like 'flavour / flavor', '(food) consumption', 'string(s)'."""
    raw = str(expected or "").strip()
    variants = set()
    for alt in re.split(r"\s*/\s*", raw):
        alt = alt.strip()
        if not alt:
            continue
        variants.add(_norm(alt))
        # Variant without parenthetical text: "(food) consumption" -> "consumption", "string(s)" -> "string"
        no_paren = re.sub(r"\([^)]*\)", "", alt)
        variants.add(_norm(no_paren))
        # Variant keeping text inside parentheses: "(food) consumption" -> "food consumption", "string(s)" -> "strings"
        with_paren = alt.replace("(", "").replace(")", "")
        variants.add(_norm(with_paren))
        # Strip commas inside numbers: "1,000 kg" == "1000 kg"
        for v in list(variants):
            if "," in v:
                variants.add(v.replace(",", ""))
    variants.discard("")
    return variants


def grade_answers(official_answers, user_answers, q_start=1, q_end=40, ai_keys=None):
    """Grade user answers against official Cambridge Reading key."""
    official = official_answers if isinstance(official_answers, dict) else {}
    submitted = user_answers if isinstance(user_answers, dict) else {}
    ai_set = {str(x) for x in (ai_keys or [])}
    items = []
    correct = 0
    total_graded = 0

    for q in range(int(q_start), int(q_end) + 1):
        qs = str(q)
        exp = official.get(qs)
        usr = str(submitted.get(qs) or "").strip()
        if exp is None or not str(exp).strip():
            items.append({"q": q, "user": usr, "expected": "", "ok": None, "aiChecked": False})
            continue
        total_graded += 1
        u_norm = _norm(usr)
        u_nocomma = u_norm.replace(",", "")
        variants = _expand_variants(exp)
        ok = bool(u_norm and (u_norm in variants or u_nocomma in variants))
        if ok:
            correct += 1
        items.append({"q": q, "user": usr, "expected": str(exp), "ok": ok, "aiChecked": qs in ai_set})

    est_band = estimate_reading_band(correct, total_graded) if total_graded > 0 else None
    return {
        "correctCount": correct,
        "totalGraded": total_graded,
        "estBand": est_band,
        "items": items,
    }
