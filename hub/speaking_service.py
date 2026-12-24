"""Per-user Speaking sessions and unified Mistake Log data access."""
import datetime
import json

from .activity import valid_date

VALID_MODES = ("warmup", "tense", "mock", "offline")


# ---- Speaking sessions ---------------------------------------------------------

def list_sessions(conn, user_id, limit=50):
    rows = conn.execute(
        "SELECT id, date, logged_at, mode, topic, wpm, tense_errors_json, summary_json"
        " FROM speaking_sessions WHERE user_id = ?"
        " ORDER BY date DESC, logged_at DESC LIMIT ?",
        (user_id, max(1, min(int(limit), 200))),
    ).fetchall()
    out = []
    for r in rows:
        try:
            errors = json.loads(r["tense_errors_json"] or "[]")
        except json.JSONDecodeError:
            errors = []
        try:
            summary = json.loads(r["summary_json"] or "{}")
        except json.JSONDecodeError:
            summary = {}
        out.append({
            "id": r["id"],
            "date": r["date"],
            "loggedAt": r["logged_at"],
            "mode": r["mode"],
            "topic": r["topic"],
            "wpm": round(float(r["wpm"]), 1) if r["wpm"] is not None else None,
            "tenseErrors": errors,
            "summary": summary,
        })
    return out


def add_session(conn, user_id, data):
    if not isinstance(data, dict):
        raise ValueError("Expected JSON object.")
    date = data.get("date")
    if not valid_date(date):
        raise ValueError("Invalid date.")
    logged_at = str(data.get("loggedAt") or datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds"))
    if not 0 < len(logged_at) <= 40:
        raise ValueError("Invalid loggedAt.")
    mode = str(data.get("mode") or "warmup")
    if mode not in VALID_MODES:
        mode = "warmup"
    topic = str(data.get("topic") or "Speaking Practice")[:200]
    wpm = data.get("wpm")
    if wpm is not None:
        try:
            wpm = max(0.0, min(float(wpm), 400.0))
        except (TypeError, ValueError):
            wpm = None
    raw_errors = data.get("tenseErrors")
    errors = raw_errors[:50] if isinstance(raw_errors, list) else []
    summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}

    with conn:
        cur = conn.execute(
            """INSERT OR IGNORE INTO speaking_sessions
               (user_id, date, logged_at, mode, topic, wpm, tense_errors_json, summary_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (user_id, date, logged_at, mode, topic, wpm, json.dumps(errors, ensure_ascii=False),
             json.dumps(summary, ensure_ascii=False)),
        )
    return cur.lastrowid


def delete_session(conn, user_id, session_id):
    with conn:
        cur = conn.execute("DELETE FROM speaking_sessions WHERE id = ? AND user_id = ?", (session_id, user_id))
    return cur.rowcount == 1


# ---- Unified mistake log (speaking + writing) ----------------------------------

def record_mistakes(conn, user_id, errors, source="speaking"):
    """Insert or bump occurrences for recurring grammar/tense mistakes."""
    if source not in ("speaking", "writing") or not isinstance(errors, list):
        return 0
    saved = 0
    with conn:
        for e in errors[:20]:
            if not isinstance(e, dict):
                continue
            wrong = str(e.get("wrong") or "").strip()[:300]
            fix = str(e.get("fix") or "").strip()[:300]
            if not wrong or not fix:
                continue
            category = str(e.get("tense") or e.get("category") or "Tense").strip()[:60]
            note_vi = str(e.get("noteVi") or "").strip()[:400]
            existing = conn.execute(
                "SELECT id FROM mistake_log"
                " WHERE user_id = ? AND source = ? AND lower(wrong_text) = lower(?) AND lower(fix_text) = lower(?)",
                (user_id, source, wrong, fix),
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE mistake_log SET occurrences = occurrences + 1, last_seen = datetime('now'),"
                    " note_vi = CASE WHEN ? != '' THEN ? ELSE note_vi END"
                    " WHERE id = ? AND user_id = ?",
                    (note_vi, note_vi, existing["id"], user_id),
                )
            else:
                conn.execute(
                    "INSERT INTO mistake_log (user_id, source, category, wrong_text, fix_text, note_vi)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (user_id, source, category, wrong, fix, note_vi),
                )
            saved += 1
    return saved


def list_mistakes(conn, user_id, source=None, limit=60):
    params = [user_id]
    where = "WHERE user_id = ?"
    if source in ("speaking", "writing"):
        where += " AND source = ?"
        params.append(source)
    params.append(max(1, min(int(limit), 200)))
    rows = conn.execute(
        f"SELECT id, source, category, wrong_text, fix_text, note_vi, occurrences, last_seen, created_at"
        f" FROM mistake_log {where} ORDER BY last_seen DESC, id DESC LIMIT ?",
        tuple(params),
    ).fetchall()
    return [
        {
            "id": r["id"],
            "source": r["source"],
            "category": r["category"],
            "wrong": r["wrong_text"],
            "fix": r["fix_text"],
            "noteVi": r["note_vi"],
            "occurrences": r["occurrences"],
            "lastSeen": r["last_seen"],
            "createdAt": r["created_at"],
        }
        for r in rows
    ]


def delete_mistake(conn, user_id, mistake_id):
    with conn:
        cur = conn.execute("DELETE FROM mistake_log WHERE id = ? AND user_id = ?", (mistake_id, user_id))
    return cur.rowcount == 1
