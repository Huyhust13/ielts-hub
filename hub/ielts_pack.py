"""Cambridge IELTS Listening pack loader & per-user dictation/reading DB helpers.

Pack layout under `app.config["IELTS_PACK_DIR"]`:
  index.json
  cam15/t1_p1.json
  cam15/t1_p1.mp3
  ...
All DB queries are strictly scoped by `user_id`.
"""
import datetime
import json
import os
import re

from .activity import valid_date

TRACK_ID_RE = re.compile(r"^cam(\d{2})_t(\d)_p(\d)$")
VALID_MODES = ("dictation", "cloze", "shadow", "exam", "part_test")
ERROR_TAG_KEYS = ("ending", "linking", "spelling", "vocab", "number")


def parse_track_id(track_id):
    if not isinstance(track_id, str):
        return None
    m = TRACK_ID_RE.fullmatch(track_id)
    if not m:
        return None
    book, test_num, part = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= test_num <= 4 and 1 <= part <= 4):
        return None
    return book, test_num, part


def _empty_catalog():
    return {"version": 1, "totalTracks": 0, "totalPracticeSegments": 0, "books": []}


def load_catalog(pack_dir):
    if not pack_dir:
        return _empty_catalog()
    path = os.path.join(pack_dir, "index.json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return _empty_catalog()


def load_track(pack_dir, track_id):
    parsed = parse_track_id(track_id)
    if not parsed:
        raise ValueError("Invalid track id.")
    book, test_num, part = parsed
    path = os.path.join(pack_dir, f"cam{book:02d}", f"t{test_num}_p{part}.json")
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def audio_path(pack_dir, track_id):
    parsed = parse_track_id(track_id)
    if not parsed:
        raise ValueError("Invalid track id.")
    book, test_num, part = parsed
    base = os.path.realpath(pack_dir)
    target = os.path.realpath(os.path.join(base, f"cam{book:02d}", f"t{test_num}_p{part}.mp3"))
    if not target.startswith(base + os.sep) or not os.path.isfile(target):
        return None
    return target


def _safe_error_tags(raw):
    if not isinstance(raw, dict):
        return {}
    out = {}
    for k, v in raw.items():
        ks = str(k)[:32]
        if ks in ERROR_TAG_KEYS or re.fullmatch(r"[a-z0-9_-]{1,32}", ks):
            try:
                cnt = max(0, min(int(v), 10000))
            except (TypeError, ValueError):
                continue
            if cnt > 0:
                out[ks] = cnt
    return out


# ---- Per-user dictation progress -----------------------------------------------

def get_progress_map(conn, user_id):
    rows = conn.execute(
        "SELECT track_id, mode, last_seg_idx, completed_json, total_segments, accuracy_avg,"
        " error_tags_json, updated_at FROM dictation_progress WHERE user_id = ?"
        " ORDER BY updated_at DESC",
        (user_id,),
    ).fetchall()
    out = {}
    resume = None
    for r in rows:
        try:
            completed = json.loads(r["completed_json"] or "[]")
        except json.JSONDecodeError:
            completed = []
        try:
            error_tags = json.loads(r["error_tags_json"] or "{}")
        except json.JSONDecodeError:
            error_tags = {}
        entry = {
            "trackId": r["track_id"],
            "mode": r["mode"],
            "lastSegIdx": r["last_seg_idx"],
            "completedCount": len(completed),
            "totalSegments": r["total_segments"],
            "accuracyAvg": round(float(r["accuracy_avg"] or 0), 1),
            "errorTags": error_tags,
            "updatedAt": r["updated_at"],
        }
        out[r["track_id"]] = entry
        if resume is None:
            resume = entry
    return out, resume


def get_progress(conn, user_id, track_id):
    r = conn.execute(
        "SELECT track_id, mode, last_seg_idx, completed_json, total_segments, accuracy_avg,"
        " error_tags_json, updated_at FROM dictation_progress WHERE user_id = ? AND track_id = ?",
        (user_id, track_id),
    ).fetchone()
    if not r:
        return None
    try:
        completed = json.loads(r["completed_json"] or "[]")
    except json.JSONDecodeError:
        completed = []
    try:
        error_tags = json.loads(r["error_tags_json"] or "{}")
    except json.JSONDecodeError:
        error_tags = {}
    return {
        "trackId": r["track_id"],
        "mode": r["mode"],
        "lastSegIdx": r["last_seg_idx"],
        "completed": completed,
        "totalSegments": r["total_segments"],
        "accuracyAvg": round(float(r["accuracy_avg"] or 0), 1),
        "errorTags": error_tags,
        "updatedAt": r["updated_at"],
    }


def save_progress(conn, user_id, track_id, data):
    if not parse_track_id(track_id):
        raise ValueError("Invalid track id.")
    if not isinstance(data, dict):
        raise ValueError("Expected JSON object.")
    mode = str(data.get("mode") or "dictation")
    if mode not in VALID_MODES:
        mode = "dictation"
    try:
        last_seg_idx = max(0, min(int(data.get("lastSegIdx") or 0), 5000))
    except (TypeError, ValueError):
        last_seg_idx = 0
    try:
        total_segments = max(0, min(int(data.get("totalSegments") or 0), 5000))
    except (TypeError, ValueError):
        total_segments = 0
    try:
        accuracy_avg = max(0.0, min(float(data.get("accuracyAvg") or 0.0), 100.0))
    except (TypeError, ValueError):
        accuracy_avg = 0.0
    raw_completed = data.get("completed")
    completed = []
    if isinstance(raw_completed, list):
        seen = set()
        for x in raw_completed[:5000]:
            try:
                xi = int(x)
            except (TypeError, ValueError):
                continue
            if 0 <= xi <= 5000 and xi not in seen:
                seen.add(xi)
                completed.append(xi)
        completed.sort()
    error_tags = _safe_error_tags(data.get("errorTags"))

    with conn:
        conn.execute(
            """INSERT INTO dictation_progress
               (user_id, track_id, mode, last_seg_idx, completed_json, total_segments,
                accuracy_avg, error_tags_json, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
               ON CONFLICT(user_id, track_id) DO UPDATE SET
                 mode = excluded.mode,
                 last_seg_idx = excluded.last_seg_idx,
                 completed_json = excluded.completed_json,
                 total_segments = excluded.total_segments,
                 accuracy_avg = excluded.accuracy_avg,
                 error_tags_json = excluded.error_tags_json,
                 updated_at = datetime('now')""",
            (user_id, track_id, mode, last_seg_idx, json.dumps(completed),
             total_segments, accuracy_avg, json.dumps(error_tags)),
        )
    return get_progress(conn, user_id, track_id)


def get_part_test_map(conn, user_id):
    """Aggregate completed Part Test (10Q) sessions per track_id for status badges.

    Ignores bogus 1-segment rows accidentally created by manual `Log session` clicks.
    """
    rows = conn.execute(
        "SELECT track_id, date, accuracy, notes, logged_at FROM dictation_sessions"
        " WHERE user_id = ? AND mode = 'part_test' AND segments_done >= 5"
        " ORDER BY logged_at DESC, id DESC",
        (user_id,),
    ).fetchall()
    out = {}
    for r in rows:
        tid = r["track_id"]
        acc = round(float(r["accuracy"] or 0), 1)
        if tid not in out:
            out[tid] = {
                "attempts": 1,
                "latestAccuracy": acc,
                "bestAccuracy": acc,
                "latestNote": r["notes"] or "",
                "lastDate": r["date"],
            }
        else:
            out[tid]["attempts"] += 1
            if acc > out[tid]["bestAccuracy"]:
                out[tid]["bestAccuracy"] = acc
    return out


# ---- Per-user dictation sessions -----------------------------------------------

def list_sessions(conn, user_id, limit=50):
    rows = conn.execute(
        "SELECT id, date, logged_at, track_id, title, mode, segments_done, accuracy,"
        " error_tags_json, notes FROM dictation_sessions WHERE user_id = ?"
        " ORDER BY date DESC, logged_at DESC LIMIT ?",
        (user_id, max(1, min(int(limit), 200))),
    ).fetchall()
    out = []
    for r in rows:
        try:
            tags = json.loads(r["error_tags_json"] or "{}")
        except json.JSONDecodeError:
            tags = {}
        out.append({
            "id": r["id"],
            "date": r["date"],
            "loggedAt": r["logged_at"],
            "trackId": r["track_id"],
            "title": r["title"],
            "mode": r["mode"],
            "segmentsDone": r["segments_done"],
            "accuracy": round(float(r["accuracy"] or 0), 1),
            "errorTags": tags,
            "notes": r["notes"],
        })
    return out


def add_session(conn, user_id, data):
    if not isinstance(data, dict):
        raise ValueError("Expected JSON object.")
    track_id = str(data.get("trackId") or "")
    if not parse_track_id(track_id):
        raise ValueError("Invalid track id.")
    date = data.get("date")
    if not valid_date(date):
        raise ValueError("Invalid date.")
    logged_at = str(data.get("loggedAt") or datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds"))
    if not 0 < len(logged_at) <= 40:
        raise ValueError("Invalid loggedAt.")
    mode = str(data.get("mode") or "dictation")
    if mode not in VALID_MODES:
        mode = "dictation"
    title = str(data.get("title") or track_id)[:200]
    try:
        segments_done = max(1, min(int(data.get("segmentsDone") or 1), 5000))
    except (TypeError, ValueError):
        segments_done = 1
    try:
        accuracy = max(0.0, min(float(data.get("accuracy") or 0.0), 100.0))
    except (TypeError, ValueError):
        accuracy = 0.0
    error_tags = _safe_error_tags(data.get("errorTags"))
    notes = str(data.get("notes") or "")[:4000]

    with conn:
        cur = conn.execute(
            """INSERT OR IGNORE INTO dictation_sessions
               (user_id, date, logged_at, track_id, title, mode, segments_done, accuracy, error_tags_json, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (user_id, date, logged_at, track_id, title, mode, segments_done,
             accuracy, json.dumps(error_tags), notes),
        )
    return cur.lastrowid


def delete_session(conn, user_id, session_id):
    with conn:
        cur = conn.execute("DELETE FROM dictation_sessions WHERE id = ? AND user_id = ?", (session_id, user_id))
    return cur.rowcount == 1


# ---- Reading logs (lightweight maintenance tracker) ----------------------------

def list_reading_logs(conn, user_id, limit=50):
    rows = conn.execute(
        "SELECT id, date, book, test_num, passage, correct_count, total_count, est_band, weak_types, notes"
        " FROM reading_logs WHERE user_id = ? ORDER BY date DESC, id DESC LIMIT ?",
        (user_id, max(1, min(int(limit), 200))),
    ).fetchall()
    return [dict(r) for r in rows]


def add_reading_log(conn, user_id, data):
    if not isinstance(data, dict):
        raise ValueError("Expected JSON object.")
    date = data.get("date")
    if not valid_date(date):
        raise ValueError("Invalid date.")
    book = max(1, min(int(data.get("book") or 19), 30))
    test_num = max(1, min(int(data.get("testNum") or 1), 4))
    passage = str(data.get("passage") or "full")[:20]
    total_count = max(1, min(int(data.get("totalCount") or 40), 40))
    correct_count = max(0, min(int(data.get("correctCount") or 0), total_count))
    est_band = data.get("estBand")
    if est_band is not None:
        est_band = max(0.0, min(float(est_band), 9.0))
    weak_types = str(data.get("weakTypes") or "")[:300]
    notes = str(data.get("notes") or "")[:2000]
    with conn:
        cur = conn.execute(
            """INSERT INTO reading_logs
               (user_id, date, book, test_num, passage, correct_count, total_count, est_band, weak_types, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (user_id, date, book, test_num, passage, correct_count, total_count, est_band, weak_types, notes),
        )
    return cur.lastrowid


def delete_reading_log(conn, user_id, log_id):
    with conn:
        cur = conn.execute("DELETE FROM reading_logs WHERE id = ? AND user_id = ?", (log_id, user_id))
    return cur.rowcount == 1
