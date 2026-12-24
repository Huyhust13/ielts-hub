"""CD-IELTS Mock Exam persistence & Band Readiness calculations."""
import datetime
import json
import math

from .activity import valid_date

VALID_SKILLS = ("listening", "reading", "writing", "speaking")
TARGETS = {
    "listening": 6.5,
    "reading": 7.0,
    "writing": 6.0,
    "speaking": 6.0,
    "overall": 6.5,
}


def round_ielts_band(val):
    """Official IELTS rounding: .25 -> .5, .75 -> next whole band, clamped 1.0..9.0."""
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    clamped = max(1.0, min(9.0, f))
    return math.floor(clamped * 2 + 0.5) / 2.0


def save_attempt(conn, user_id, payload):
    skill = str(payload.get("skill") or "").strip().lower()
    if skill not in VALID_SKILLS:
        raise ValueError("Invalid exam skill.")
    date = str(payload.get("date") or datetime.date.today().isoformat())
    if not valid_date(date):
        date = datetime.date.today().isoformat()
    test_id = str(payload.get("testId") or "custom")[:100]
    title = str(payload.get("title") or test_id)[:200]
    strict_mode = 1 if payload.get("strictMode", True) else 0
    raw_score = payload.get("rawScore")
    max_score = payload.get("maxScore")
    band_score = round_ielts_band(payload.get("bandScore")) if payload.get("bandScore") is not None else None
    subscores = payload.get("subscores") if isinstance(payload.get("subscores"), dict) else {}
    answers = payload.get("answers") if isinstance(payload.get("answers"), dict) else {}
    feedback = payload.get("feedback") if isinstance(payload.get("feedback"), dict) else {}
    try:
        duration_sec = max(0, min(int(payload.get("durationSec") or 0), 6 * 3600))
    except (TypeError, ValueError):
        duration_sec = 0

    with conn:
        cur = conn.execute(
            """INSERT INTO mock_attempts
               (user_id, date, skill, test_id, title, strict_mode, raw_score, max_score,
                band_score, subscores_json, answers_json, feedback_json, duration_sec)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                user_id, date, skill, test_id, title, strict_mode,
                float(raw_score) if raw_score is not None else None,
                float(max_score) if max_score is not None else None,
                band_score,
                json.dumps(subscores, ensure_ascii=False),
                json.dumps(answers, ensure_ascii=False),
                json.dumps(feedback, ensure_ascii=False),
                duration_sec,
            ),
        )
    return cur.lastrowid


def list_attempts(conn, user_id, skill=None, limit=40):
    lim = max(1, min(int(limit), 200))
    if skill and skill in VALID_SKILLS:
        rows = conn.execute(
            """SELECT id, date, skill, test_id, title, strict_mode, raw_score, max_score,
                      band_score, subscores_json, duration_sec, created_at
               FROM mock_attempts WHERE user_id = ? AND skill = ?
               ORDER BY created_at DESC, id DESC LIMIT ?""",
            (user_id, skill, lim),
        ).fetchall()
    else:
        rows = conn.execute(
            """SELECT id, date, skill, test_id, title, strict_mode, raw_score, max_score,
                      band_score, subscores_json, duration_sec, created_at
               FROM mock_attempts WHERE user_id = ?
               ORDER BY created_at DESC, id DESC LIMIT ?""",
            (user_id, lim),
        ).fetchall()
    out = []
    for r in rows:
        try:
            sub = json.loads(r["subscores_json"] or "{}")
        except json.JSONDecodeError:
            sub = {}
        out.append({
            "id": r["id"],
            "date": r["date"],
            "skill": r["skill"],
            "testId": r["test_id"],
            "title": r["title"],
            "strictMode": bool(r["strict_mode"]),
            "rawScore": r["raw_score"],
            "maxScore": r["max_score"],
            "bandScore": r["band_score"],
            "subscores": sub,
            "durationSec": r["duration_sec"],
            "createdAt": r["created_at"],
        })
    return out


def get_attempt(conn, user_id, attempt_id):
    r = conn.execute(
        """SELECT id, date, skill, test_id, title, strict_mode, raw_score, max_score,
                  band_score, subscores_json, answers_json, feedback_json, duration_sec, created_at
           FROM mock_attempts WHERE id = ? AND user_id = ?""",
        (attempt_id, user_id),
    ).fetchone()
    if not r:
        return None
    def _load(txt):
        try:
            return json.loads(txt or "{}")
        except json.JSONDecodeError:
            return {}
    return {
        "id": r["id"],
        "date": r["date"],
        "skill": r["skill"],
        "testId": r["test_id"],
        "title": r["title"],
        "strictMode": bool(r["strict_mode"]),
        "rawScore": r["raw_score"],
        "maxScore": r["max_score"],
        "bandScore": r["band_score"],
        "subscores": _load(r["subscores_json"]),
        "answers": _load(r["answers_json"]),
        "feedback": _load(r["feedback_json"]),
        "durationSec": r["duration_sec"],
        "createdAt": r["created_at"],
    }


def update_attempt_score(conn, user_id, attempt_id, raw_score, max_score, band_score, subscores, feedback):
    """Persist recalculated score/feedback after manual self-check overrides."""
    band = round_ielts_band(band_score) if band_score is not None else None
    with conn:
        cur = conn.execute(
            """UPDATE mock_attempts
               SET raw_score = ?, max_score = ?, band_score = ?,
                   subscores_json = ?, feedback_json = ?
               WHERE id = ? AND user_id = ?""",
            (
                float(raw_score) if raw_score is not None else None,
                float(max_score) if max_score is not None else None,
                band,
                json.dumps(subscores if isinstance(subscores, dict) else {}, ensure_ascii=False),
                json.dumps(feedback if isinstance(feedback, dict) else {}, ensure_ascii=False),
                attempt_id,
                user_id,
            ),
        )
    return cur.rowcount == 1


def delete_attempt(conn, user_id, attempt_id):
    with conn:
        cur = conn.execute(
            "DELETE FROM mock_attempts WHERE id = ? AND user_id = ?",
            (attempt_id, user_id),
        )
    return cur.rowcount == 1


def readiness_summary(conn, user_id):
    """Latest & best bands across all 4 skills vs user's Aim 6.5 targets."""
    skills = {}
    latest_bands = []
    for sk in VALID_SKILLS:
        rows = conn.execute(
            """SELECT band_score, date, raw_score, max_score FROM mock_attempts
               WHERE user_id = ? AND skill = ?
               ORDER BY created_at DESC, id DESC""",
            (user_id, sk),
        ).fetchall()
        scored = [r["band_score"] for r in rows if r["band_score"] is not None]
        latest = scored[0] if scored else None
        best = max(scored) if scored else None
        target = TARGETS[sk]
        delta = round(latest - target, 1) if latest is not None else None
        if latest is not None:
            latest_bands.append(latest)
        skills[sk] = {
            "latestBand": latest,
            "bestBand": best,
            "attemptCount": len(rows),
            "latestDate": rows[0]["date"] if rows else None,
            "target": target,
            "delta": delta,
            "ready": bool(latest is not None and latest >= target),
        }

    overall = round_ielts_band(sum(latest_bands) / len(latest_bands)) if latest_bands else None
    return {
        "targets": TARGETS,
        "skills": skills,
        "skillsCompleted": len(latest_bands),
        "estimatedOverall": overall,
        "overallReady": bool(len(latest_bands) == 4 and overall is not None and overall >= TARGETS["overall"]),
    }
