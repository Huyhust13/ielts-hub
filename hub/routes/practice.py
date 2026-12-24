"""Phase 3 Practice Studio API under /api/practice/.

Covers:
  - Writing Task 1 & 2 prompt bank + OCR-extracted Cambridge charts
  - Write-to-Speak bridge (draft -> tense fixes + 3-4 cue bullets -> /speaking)
  - Writing Task 1/2 Band 6.0-6.5 evaluator
  - Today's Anki words pull & sentence check
  - Reading 7.0 maintenance tracker (reading_logs CRUD + band estimator)
"""
import collections
import zoneinfo

from flask import Blueprint, current_app, g, jsonify, request, send_file

from .. import ai_provider, ielts_pack, services, speaking_bank, speaking_service, writing_bank
from ..db import get_db
from ..security import login_required

bp = Blueprint("practice", __name__, url_prefix="/api/practice")


def _json():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


@bp.before_request
@login_required
def _guard():
    return None


@bp.get("/prompts")
def prompts():
    pack_dir = current_app.config.get("IELTS_PACK_DIR", "")
    return jsonify({
        "writing": writing_bank.load_prompts(pack_dir),
        "speaking": speaking_bank.get_bank(),
        "ai": ai_provider.provider_status(current_app.config),
    })


@bp.get("/chart/<filename>")
def chart(filename):
    path = writing_bank.chart_path(current_app.config.get("IELTS_PACK_DIR", ""), filename)
    if not path:
        return jsonify(error="Chart not found."), 404
    resp = send_file(path, mimetype="image/png", max_age=86400)
    resp.headers["Cache-Control"] = "private, max-age=86400"
    return resp


@bp.post("/write-to-speak")
def write_to_speak():
    data = _json()
    question = str(data.get("question") or "").strip()
    draft = str(data.get("draft") or "").strip()
    target_tense = str(data.get("targetTense") or "").strip()
    if not question:
        return jsonify(error="Speaking question is required."), 400
    if not draft:
        return jsonify(error="Please write a short draft answer first."), 400
    try:
        res = ai_provider.evaluate_write_to_speak(current_app.config, question, draft, target_tense)
    except ai_provider.AIConfigError as e:
        return jsonify(error=str(e), notConfigured=True), 503
    except ai_provider.AIProviderError as e:
        return jsonify(error=str(e)), 502
    if res.get("tenseErrors"):
        speaking_service.record_mistakes(get_db(), g.user["id"], res["tenseErrors"], source="writing")
    return jsonify(res)


@bp.post("/writing-eval")
def writing_eval():
    data = _json()
    task_type = str(data.get("taskType") or "task2").strip().lower()
    if task_type not in ("task1", "task2"):
        task_type = "task2"
    prompt_text = str(data.get("prompt") or "").strip()
    essay = str(data.get("essay") or "").strip()
    if not prompt_text:
        return jsonify(error="Writing prompt is required."), 400
    if len(essay.split()) < 10:
        return jsonify(error="Please write at least 10 words before evaluating."), 400
    try:
        res = ai_provider.evaluate_writing_essay(current_app.config, task_type, prompt_text, essay)
    except ai_provider.AIConfigError as e:
        return jsonify(error=str(e), notConfigured=True), 503
    except ai_provider.AIProviderError as e:
        return jsonify(error=str(e)), 502
    if res.get("grammarErrors"):
        speaking_service.record_mistakes(get_db(), g.user["id"], res["grammarErrors"], source="writing")
    return jsonify(res)


@bp.get("/today-words")
def today_words():
    pool = services().pool
    if not pool.available:
        return jsonify(available=False, words=[])
    uid = g.user["id"]
    if not pool.is_active_vocab(uid):
        return jsonify(available=False, words=[])
    try:
        tz = zoneinfo.ZoneInfo(g.user["timezone"])
        words = pool.get(uid).today_words(tz, limit=6)
    except Exception:
        return jsonify(available=False, words=[])
    return jsonify(available=True, words=words)


@bp.post("/vocab-check")
def vocab_check():
    data = _json()
    words = data.get("words") if isinstance(data.get("words"), list) else []
    text = str(data.get("text") or "").strip()
    if not text:
        return jsonify(error="Please write at least one sentence."), 400
    try:
        res = ai_provider.evaluate_vocab_sentences(current_app.config, words, text)
    except ai_provider.AIConfigError as e:
        return jsonify(error=str(e), notConfigured=True), 503
    except ai_provider.AIProviderError as e:
        return jsonify(error=str(e)), 502
    if res.get("grammarErrors"):
        speaking_service.record_mistakes(get_db(), g.user["id"], res["grammarErrors"], source="writing")
    return jsonify(res)


@bp.get("/reading")
def list_reading():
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


@bp.post("/reading")
def add_reading():
    data = _json()
    payload = dict(data)
    if payload.get("estBand") in (None, ""):
        payload["estBand"] = writing_bank.estimate_reading_band(
            payload.get("correctCount", 0),
            payload.get("totalCount", 40),
        )
    try:
        log_id = ielts_pack.add_reading_log(get_db(), g.user["id"], payload)
    except (ValueError, TypeError) as e:
        return jsonify(error=str(e)), 400
    return jsonify(ok=True, id=log_id, estBand=payload["estBand"]), 201


@bp.delete("/reading/<int:log_id>")
def delete_reading(log_id):
    if not ielts_pack.delete_reading_log(get_db(), g.user["id"], log_id):
        return jsonify(error="No such reading log."), 404
    return jsonify(ok=True)
