"""Cambridge IELTS Listening Dictation Studio API under /api/listening/."""
import datetime
import zoneinfo

from flask import Blueprint, current_app, g, jsonify, request, send_file

from .. import ielts_pack as pack, listening_exam_pack as lpack
from ..db import get_db
from ..security import login_required

bp = Blueprint("listening", __name__, url_prefix="/api/listening")


def _json():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


@bp.before_request
@login_required
def _guard():
    return None


@bp.get("/catalog")
def catalog():
    cat = pack.load_catalog(current_app.config["IELTS_PACK_DIR"])
    progress_map, resume = pack.get_progress_map(get_db(), g.user["id"])
    return jsonify({
        "version": cat.get("version", 1),
        "totalTracks": cat.get("totalTracks", 0),
        "totalPracticeSegments": cat.get("totalPracticeSegments", 0),
        "books": cat.get("books", []),
        "progress": progress_map,
        "partTestMap": pack.get_part_test_map(get_db(), g.user["id"]),
        "resumeTrack": resume,
        "partTestTracks": lpack.available_part_tracks(current_app.config["IELTS_PACK_DIR"]),
    })


@bp.get("/tracks/<track_id>")
def get_track(track_id):
    try:
        track = pack.load_track(current_app.config["IELTS_PACK_DIR"], track_id)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    if not track:
        return jsonify(error="Track not found."), 404
    progress = pack.get_progress(get_db(), g.user["id"], track_id)
    out = dict(track)
    out["audioUrl"] = f"/api/listening/audio/{track_id}"
    out["progress"] = progress
    out["partTest"] = lpack.load_part(current_app.config["IELTS_PACK_DIR"], track_id)
    return jsonify(out)


@bp.post("/tracks/<track_id>/grade-part")
def grade_part(track_id):
    data = _json()
    answers = data.get("answers") if isinstance(data.get("answers"), dict) else {}
    log_session = bool(data.get("logSession", True))
    pack_dir = current_app.config["IELTS_PACK_DIR"]
    try:
        res = lpack.grade_part(pack_dir, track_id, answers)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    if res is None:
        return jsonify(error="No question sheet found for this track."), 404

    if log_session:
        track = pack.load_track(pack_dir, track_id) or {}
        tz = zoneinfo.ZoneInfo(g.user["timezone"])
        today = datetime.datetime.now(tz).date().isoformat()
        title = track.get("title") or track_id.upper()
        try:
            pack.add_session(get_db(), g.user["id"], {
                "date": today,
                "trackId": track_id,
                "title": f"Part Test: {title}",
                "mode": "part_test",
                "segmentsDone": 10,
                "accuracy": res["accuracy"],
                "notes": f"Part {res['part']}: {res['correct']}/{res['total']}",
            })
        except ValueError:
            pass

    return jsonify(res)


@bp.get("/audio/<track_id>")
def get_audio(track_id):
    try:
        path = pack.audio_path(current_app.config["IELTS_PACK_DIR"], track_id)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    if not path:
        return jsonify(error="Audio not found."), 404
    resp = send_file(path, mimetype="audio/mpeg", conditional=True, max_age=86400)
    resp.headers["Cache-Control"] = "private, max-age=86400"
    return resp


@bp.put("/progress/<track_id>")
def save_progress(track_id):
    try:
        saved = pack.save_progress(get_db(), g.user["id"], track_id, _json())
    except ValueError as e:
        return jsonify(error=str(e)), 400
    return jsonify(saved)


@bp.get("/sessions")
def list_sessions():
    return jsonify(pack.list_sessions(get_db(), g.user["id"]))


@bp.post("/sessions")
def add_session():
    try:
        sid = pack.add_session(get_db(), g.user["id"], _json())
    except (ValueError, TypeError) as e:
        return jsonify(error=str(e)), 400
    return jsonify(ok=True, id=sid), 201


@bp.delete("/sessions/<int:session_id>")
def delete_session(session_id):
    if not pack.delete_session(get_db(), g.user["id"], session_id):
        return jsonify(error="No such session."), 404
    return jsonify(ok=True)
