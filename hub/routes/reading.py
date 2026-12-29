"""Cambridge IELTS Reading Studio API under /api/reading/."""
import collections
import mimetypes

from flask import Blueprint, current_app, g, jsonify, request, send_file

from .. import ielts_pack, reading_pack as rpack, writing_bank
from ..db import get_db
from ..security import login_required

bp = Blueprint("reading", __name__, url_prefix="/api/reading")

PASSAGE_RANGES = {"p1": (1, 13), "p2": (14, 26), "p3": (27, 40), "full": (1, 40)}


def _json():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


@bp.before_request
@login_required
def _guard():
    return None


@bp.get("/catalog")
def catalog():
    cat = rpack.load_catalog(current_app.config.get("IELTS_PACK_DIR", ""))
    logs = ielts_pack.list_reading_logs(get_db(), g.user["id"], limit=100)
    by_test = {}
    for r in logs:
        tid = f"cam{int(r['book']):02d}_t{int(r['test_num'])}"
        by_test.setdefault(tid, []).append({
            "passage": r["passage"],
            "estBand": r["est_band"],
            "correctCount": r["correct_count"],
            "totalCount": r["total_count"],
            "date": r["date"],
        })
    bands = [r["est_band"] for r in logs if r.get("est_band") is not None]
    avg_band = round(sum(bands) / len(bands), 1) if bands else None
    weak_counter = collections.Counter()
    for r in logs:
        for part in str(r.get("weak_types") or "").split(","):
            p = part.strip()
            if p:
                weak_counter[p] += 1
    return jsonify({
        "version": cat.get("version", 1),
        "totalTests": cat.get("totalTests", 0),
        "books": cat.get("books", []),
        "stats": {
            "totalLogs": len(logs),
            "avgBand": avg_band,
            "topWeakTypes": [k for k, _ in weak_counter.most_common(3)],
        },
        "byTest": by_test,
    })


@bp.get("/tests/<test_id>")
def get_test(test_id):
    try:
        test = rpack.load_test(current_app.config.get("IELTS_PACK_DIR", ""), test_id)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    if not test:
        return jsonify(error="Reading test not found."), 404
    book_dir = f"cam{int(test['book']):02d}"
    passages = []
    for p in test.get("passages", []):
        passages.append({
            "id": p["id"],
            "part": p["part"],
            "title": p.get("title", f"Reading Passage {p['part']}"),
            "qStart": p["qStart"],
            "qEnd": p["qEnd"],
            "hasText": bool(p.get("hasText")),
            "passageText": p.get("passageText", ""),
            "questionsText": p.get("questionsText", ""),
            "structured": p.get("structured"),
            "pages": [f"/api/reading/page/{book_dir}/{fn}" for fn in p.get("pages", [])],
        })
    key_img = test.get("keyImage", "")
    return jsonify({
        "id": test["id"],
        "book": test["book"],
        "test": test["test"],
        "title": test["title"],
        "isScanned": bool(test.get("isScanned")),
        "hasAnswerKey": bool(test.get("hasAnswerKey")),
        "answerCount": test.get("answerCount", 0),
        "keyImageUrl": f"/api/reading/page/{book_dir}/{key_img}" if key_img else "",
        "passages": passages,
    })


@bp.get("/tests/<test_id>/key")
def get_key(test_id):
    try:
        test = rpack.load_test(current_app.config.get("IELTS_PACK_DIR", ""), test_id)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    if not test:
        return jsonify(error="Reading test not found."), 404
    book_dir = f"cam{int(test['book']):02d}"
    key_img = test.get("keyImage", "")
    return jsonify({
        "answers": test.get("answers", {}),
        "keyImageUrl": f"/api/reading/page/{book_dir}/{key_img}" if key_img else "",
    })


@bp.get("/page/<book_dir>/<filename>")
def get_page(book_dir, filename):
    path = rpack.page_image_path(current_app.config.get("IELTS_PACK_DIR", ""), book_dir, filename)
    if not path:
        return jsonify(error="Page image not found."), 404
    mime = mimetypes.guess_type(path)[0] or "image/jpeg"
    resp = send_file(path, mimetype=mime, max_age=86400)
    resp.headers["Cache-Control"] = "private, max-age=86400"
    return resp


@bp.post("/grade/<test_id>")
def grade(test_id):
    try:
        test = rpack.load_test(current_app.config.get("IELTS_PACK_DIR", ""), test_id)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    if not test:
        return jsonify(error="Reading test not found."), 400
    data = _json()
    passage = str(data.get("passage") or "full").strip().lower()
    if passage not in PASSAGE_RANGES:
        passage = "full"
    qs, qe = PASSAGE_RANGES[passage]
    result = rpack.grade_answers(test.get("answers", {}), data.get("answers", {}), qs, qe, ai_keys=test.get("aiKeys"))
    book_dir = f"cam{int(test['book']):02d}"
    key_img = test.get("keyImage", "")
    result["keyImageUrl"] = f"/api/reading/page/{book_dir}/{key_img}" if key_img else ""

    if data.get("autoLog") and result["totalGraded"] > 0 and data.get("date"):
        try:
            lid = ielts_pack.add_reading_log(get_db(), g.user["id"], {
                "date": data["date"],
                "book": test["book"],
                "testNum": test["test"],
                "passage": passage,
                "correctCount": result["correctCount"],
                "totalCount": result["totalGraded"],
                "estBand": result["estBand"],
                "weakTypes": data.get("weakTypes", ""),
                "notes": data.get("notes", ""),
            })
            result["loggedId"] = lid
        except (ValueError, TypeError):
            pass
    return jsonify(result)


@bp.get("/logs")
def list_logs():
    logs = ielts_pack.list_reading_logs(get_db(), g.user["id"], limit=50)
    bands = [r["est_band"] for r in logs if r.get("est_band") is not None]
    avg_band = round(sum(bands) / len(bands), 1) if bands else None
    weak_counter = collections.Counter()
    for r in logs:
        for part in str(r.get("weak_types") or "").split(","):
            p = part.strip()
            if p:
                weak_counter[p] += 1
    return jsonify({
        "logs": logs,
        "stats": {
            "totalLogs": len(logs),
            "avgBand": avg_band,
            "topWeakTypes": [k for k, _ in weak_counter.most_common(3)],
        },
    })


@bp.post("/logs")
def add_log():
    data = _json()
    payload = dict(data)
    if payload.get("estBand") in (None, ""):
        payload["estBand"] = writing_bank.estimate_reading_band(
            payload.get("correctCount", 0),
            payload.get("totalCount", 40),
        )
    try:
        lid = ielts_pack.add_reading_log(get_db(), g.user["id"], payload)
    except (ValueError, TypeError) as e:
        return jsonify(error=str(e)), 400
    return jsonify(ok=True, id=lid, estBand=payload["estBand"]), 201


@bp.delete("/logs/<int:log_id>")
def delete_log(log_id):
    if not ielts_pack.delete_reading_log(get_db(), g.user["id"], log_id):
        return jsonify(error="No such reading log."), 404
    return jsonify(ok=True)
