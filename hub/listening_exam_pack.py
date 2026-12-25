"""Cambridge IELTS Listening Exam pack loader & smart Q1-40 grader.

Pack layout under `<IELTS_PACK_DIR>/listening_exam/`:
  index.json
  cam18/t1.json
  cam18/t1_p1_pg1.jpg ...
  cam18/t1_key.jpg
"""
import json
import os
import re

from . import reading_pack as rpack

TEST_ID_RE = re.compile(r"^cam(\d{2})_t([1-4])$")
BOOK_DIR_RE = re.compile(r"^cam(\d{2})$")
IMG_NAME_RE = re.compile(r"^[a-z0-9_-]+\.(?:jpg|jpeg|png)$")


def estimate_listening_band(correct, total=40):
    """Official Cambridge Academic/General Listening raw-score to band conversion."""
    try:
        c = int(correct)
        t = int(total)
    except (TypeError, ValueError):
        return None
    if t <= 0:
        return None
    scaled = c if t == 40 else round(c * 40 / t)
    if scaled >= 39:
        return 9.0
    if scaled >= 37:
        return 8.5
    if scaled >= 35:
        return 8.0
    if scaled >= 32:
        return 7.5
    if scaled >= 30:
        return 7.0
    if scaled >= 26:
        return 6.5
    if scaled >= 23:
        return 6.0
    if scaled >= 18:
        return 5.5
    if scaled >= 16:
        return 5.0
    if scaled >= 13:
        return 4.5
    if scaled >= 10:
        return 4.0
    if scaled >= 6:
        return 3.5
    return 3.0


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
    path = os.path.join(pack_dir, "listening_exam", "index.json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"version": 1, "totalTests": 0, "books": []}


def load_test(pack_dir, test_id):
    parsed = parse_test_id(test_id)
    if not parsed:
        raise ValueError("Invalid listening exam test id.")
    book, test_num = parsed
    path = os.path.join(pack_dir, "listening_exam", f"cam{book:02d}", f"t{test_num}.json")
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def page_image_path(pack_dir, book_dir, filename):
    if not pack_dir or not isinstance(book_dir, str) or not isinstance(filename, str):
        return None
    if not BOOK_DIR_RE.fullmatch(book_dir) or not IMG_NAME_RE.fullmatch(filename):
        return None
    base = os.path.realpath(os.path.join(pack_dir, "listening_exam"))
    target = os.path.realpath(os.path.join(base, book_dir, filename))
    if not target.startswith(base + os.sep) or not os.path.isfile(target):
        return None
    return target


def public_test(test_data):
    """Return test JSON safe to send to client BEFORE exam submission (no answers, no keyImage)."""
    book_dir = f"cam{int(test_data['book']):02d}"
    parts = []
    for p in test_data.get("parts", []):
        part_num = int(p["part"])
        track_id = p.get("trackId") or f"{book_dir}_t{int(test_data['test'])}_p{part_num}"
        parts.append({
            "part": part_num,
            "trackId": track_id,
            "hasAudio": bool(p.get("hasAudio", True)),
            "audioUrl": f"/api/listening/audio/{track_id}",
            "qStart": int(p.get("qStart", (part_num - 1) * 10 + 1)),
            "qEnd": int(p.get("qEnd", part_num * 10)),
            "pages": [f"/api/exam/listening/image/{book_dir}/{fn}" for fn in p.get("pages", [])],
        })
    return {
        "id": test_data["id"],
        "book": test_data["book"],
        "test": test_data["test"],
        "title": test_data["title"],
        "isScanned": bool(test_data.get("isScanned")),
        "audioComplete": bool(test_data.get("audioComplete", True)),
        "aiAudioParts": list(test_data.get("aiAudioParts") or []),
        "aiKeyCount": len(test_data.get("aiKeys") or []),
        "hasAnswerKey": bool(test_data.get("hasAnswerKey")),
        "answerCount": int(test_data.get("answerCount", 0)),
        "parts": parts,
    }


def grade_test(test_data, user_answers):
    """Grade Q1-40 against parsed Listening key, returning per-part breakdown + band."""
    book_dir = f"cam{int(test_data['book']):02d}"
    tnum = int(test_data["test"])
    key_map = test_data.get("answers", {}) or {}
    ai_keys = {str(x) for x in (test_data.get("aiKeys") or [])}
    user_answers = user_answers if isinstance(user_answers, dict) else {}

    part_buckets = {p: {"part": p, "correct": 0, "total": 0, "trackId": f"{book_dir}_t{tnum}_p{p}"} for p in (1, 2, 3, 4)}
    results = []
    correct = 0
    total = 0

    for q in range(1, 41):
        qs = str(q)
        part = (q - 1) // 10 + 1
        user_raw = str(user_answers.get(qs) or "").strip()
        expected = str(key_map.get(qs) or "").strip()
        gradable = bool(expected)
        ok = False
        if gradable:
            total += 1
            part_buckets[part]["total"] += 1
            if user_raw:
                ok = rpack._norm(user_raw) in rpack._expand_variants(expected)
            if ok:
                correct += 1
                part_buckets[part]["correct"] += 1
        results.append({
            "q": q,
            "part": part,
            "user": user_raw,
            "expected": expected,
            "ok": ok,
            "gradable": gradable,
            "aiChecked": qs in ai_keys,
        })

    key_img = test_data.get("keyImage", "")
    return {
        "correct": correct,
        "total": total,
        "band": estimate_listening_band(correct, total) if total > 0 else None,
        "partScores": [part_buckets[p] for p in (1, 2, 3, 4)],
        "results": results,
        "keyImageUrl": f"/api/exam/listening/image/{book_dir}/{key_img}" if key_img else "",
    }


def available_part_tracks(pack_dir):
    """Sorted list of trackIds (e.g. 'cam18_t1_p2') that have extracted question pages."""
    cat = load_catalog(pack_dir)
    out = []
    for b in cat.get("books", []):
        book = int(b["book"])
        for t in b.get("tests", []):
            tnum = int(t["test"])
            counts = t.get("partCounts") or []
            for p_idx in range(1, 5):
                if not counts or (p_idx - 1 < len(counts) and counts[p_idx - 1] > 0):
                    out.append(f"cam{book:02d}_t{tnum}_p{p_idx}")
    return sorted(out)


def load_part(pack_dir, track_id):
    """Load public metadata for one Listening Part (NO answers or keyImage before grading)."""
    from . import ielts_pack as ipack
    parsed = ipack.parse_track_id(track_id)
    if not parsed:
        return None
    book, test_num, part = parsed
    test = load_test(pack_dir, f"cam{book:02d}_t{test_num}")
    if not test:
        return None
    p_obj = next((x for x in test.get("parts", []) if int(x.get("part", 0)) == part), None)
    if not p_obj or not p_obj.get("pages"):
        return None
    q_start = int(p_obj.get("qStart", (part - 1) * 10 + 1))
    q_end = int(p_obj.get("qEnd", part * 10))
    book_dir = f"cam{book:02d}"
    key_map = test.get("answers", {}) or {}
    return {
        "trackId": track_id,
        "testId": test["id"],
        "part": part,
        "qStart": q_start,
        "qEnd": q_end,
        "pages": [f"/api/exam/listening/image/{book_dir}/{fn}" for fn in p_obj.get("pages", [])],
        "hasAnswerKey": bool(test.get("hasAnswerKey")),
        "gradableCount": sum(1 for q in range(q_start, q_end + 1) if str(key_map.get(str(q)) or "").strip()),
    }


def grade_part(pack_dir, track_id, user_answers):
    """Grade the 10 questions belonging to one Listening Part."""
    from . import ielts_pack as ipack
    parsed = ipack.parse_track_id(track_id)
    if not parsed:
        raise ValueError("Invalid track id.")
    book, test_num, part = parsed
    test = load_test(pack_dir, f"cam{book:02d}_t{test_num}")
    if not test:
        return None
    p_obj = next((x for x in test.get("parts", []) if int(x.get("part", 0)) == part), None)
    if not p_obj:
        return None
    q_start = int(p_obj.get("qStart", (part - 1) * 10 + 1))
    q_end = int(p_obj.get("qEnd", part * 10))
    book_dir = f"cam{book:02d}"
    key_map = test.get("answers", {}) or {}
    ai_keys = {str(x) for x in (test.get("aiKeys") or [])}
    submitted = user_answers if isinstance(user_answers, dict) else {}

    results = []
    correct = 0
    total = 0
    for q in range(q_start, q_end + 1):
        qs = str(q)
        user_raw = str(submitted.get(qs) or "").strip()
        expected = str(key_map.get(qs) or "").strip()
        gradable = bool(expected)
        ok = False
        if gradable:
            total += 1
            if user_raw:
                ok = rpack._norm(user_raw) in rpack._expand_variants(expected)
            if ok:
                correct += 1
        results.append({
            "q": q,
            "user": user_raw,
            "expected": expected,
            "ok": ok,
            "gradable": gradable,
            "aiChecked": qs in ai_keys,
        })

    key_img = test.get("keyImage", "")
    return {
        "trackId": track_id,
        "testId": test["id"],
        "part": part,
        "qStart": q_start,
        "qEnd": q_end,
        "correct": correct,
        "total": total,
        "accuracy": round(correct * 100.0 / total, 1) if total > 0 else 0.0,
        "results": results,
        "keyImageUrl": f"/api/exam/listening/image/{book_dir}/{key_img}" if key_img else "",
    }
