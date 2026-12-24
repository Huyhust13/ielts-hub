"""AI Speaking Coach API routes under /api/speaking/."""
import importlib.util

from flask import Blueprint, current_app, g, jsonify, request, send_file

from .. import ai_provider, speaking_bank, speaking_service as svc, tts_service
from ..db import get_db
from ..security import login_required

bp = Blueprint("speaking", __name__, url_prefix="/api/speaking")

MAX_AUDIO_BYTES = 10 * 1024 * 1024


def _json():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


@bp.before_request
@login_required
def _guard():
    return None


@bp.get("/status")
def status():
    st = ai_provider.provider_status(current_app.config)
    st["ttsAvailable"] = importlib.util.find_spec("edge_tts") is not None
    st["voice"] = current_app.config.get("TTS_VOICE", "en-GB-SoniaNeural")
    st["modes"] = ["warmup", "tense", "mock"]
    return jsonify(st)


@bp.get("/bank")
def bank():
    return jsonify(speaking_bank.get_bank())


@bp.post("/tts")
def tts():
    data = _json()
    text = str(data.get("text") or "").strip()
    if not text:
        return jsonify(error="Text is required."), 400
    try:
        path = tts_service.synthesize_cached(
            text,
            cache_dir=current_app.config["TTS_CACHE_DIR"],
            voice=current_app.config.get("TTS_VOICE", "en-GB-SoniaNeural"),
        )
    except tts_service.TTSError as e:
        return jsonify(error=str(e)), 503
    resp = send_file(path, mimetype="audio/mpeg", max_age=86400)
    resp.headers["Cache-Control"] = "private, max-age=86400"
    return resp


@bp.post("/turn")
def evaluate_turn():
    audio_bytes = None
    filename = "speech.webm"
    mime_type = "audio/webm"
    transcript = None
    duration_sec = None

    if request.content_type and "multipart/form-data" in request.content_type:
        form = request.form
        mode = str(form.get("mode") or "warmup").strip()
        question = str(form.get("question") or "").strip()
        target_tense = str(form.get("targetTense") or "").strip()
        part = str(form.get("part") or "").strip()
        raw_dur = form.get("durationSec")
        if raw_dur:
            try:
                duration_sec = float(raw_dur)
            except ValueError:
                duration_sec = None
        if form.get("transcript"):
            transcript = str(form.get("transcript")).strip()
        f = request.files.get("audio")
        if f:
            audio_bytes = f.read(MAX_AUDIO_BYTES + 1)
            if len(audio_bytes) > MAX_AUDIO_BYTES:
                return jsonify(error="Audio recording is too large (max 10 MB)."), 413
            filename = f.filename or "speech.webm"
            mime_type = (f.mimetype or "audio/webm").split(";")[0].strip()
    else:
        data = _json()
        mode = str(data.get("mode") or "warmup").strip()
        question = str(data.get("question") or "").strip()
        target_tense = str(data.get("targetTense") or "").strip()
        part = str(data.get("part") or "").strip()
        transcript = str(data.get("transcript") or "").strip() or None
        raw_dur = data.get("durationSec")
        if raw_dur is not None:
            try:
                duration_sec = float(raw_dur)
            except (TypeError, ValueError):
                duration_sec = None

    if not question:
        return jsonify(error="Question is required."), 400
    if not audio_bytes and not transcript:
        return jsonify(error="Please record audio or type your answer."), 400

    try:
        result = ai_provider.evaluate_turn(
            current_app.config,
            mode=mode,
            question=question,
            transcript=transcript,
            audio_bytes=audio_bytes,
            filename=filename,
            mime_type=mime_type,
            duration_sec=duration_sec,
            target_tense=target_tense,
            part=part,
        )
    except ai_provider.AIConfigError as e:
        return jsonify(error=str(e), notConfigured=True), 503
    except ai_provider.AIProviderError as e:
        return jsonify(error=str(e)), 502

    if result.get("tenseErrors"):
        svc.record_mistakes(get_db(), g.user["id"], result["tenseErrors"], source="speaking")
    return jsonify(result)


@bp.get("/sessions")
def list_sessions():
    return jsonify(svc.list_sessions(get_db(), g.user["id"]))


@bp.post("/sessions")
def add_session():
    try:
        sid = svc.add_session(get_db(), g.user["id"], _json())
    except (ValueError, TypeError) as e:
        return jsonify(error=str(e)), 400
    return jsonify(ok=True, id=sid), 201


@bp.delete("/sessions/<int:session_id>")
def delete_session(session_id):
    if not svc.delete_session(get_db(), g.user["id"], session_id):
        return jsonify(error="No such session."), 404
    return jsonify(ok=True)


@bp.get("/mistakes")
def list_mistakes():
    source = request.args.get("source")
    return jsonify(svc.list_mistakes(get_db(), g.user["id"], source=source))


@bp.delete("/mistakes/<int:mistake_id>")
def delete_mistake(mistake_id):
    if not svc.delete_mistake(get_db(), g.user["id"], mistake_id):
        return jsonify(error="No such mistake."), 404
    return jsonify(ok=True)
