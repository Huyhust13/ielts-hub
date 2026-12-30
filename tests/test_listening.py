import json

from conftest import login
from hub import create_app
from hub.config import Config


def _make_pack(pack_dir):
    cam19 = pack_dir / "cam19"
    cam19.mkdir(parents=True)
    track = {
        "id": "cam19_t1_p1",
        "book": 19,
        "test": 1,
        "part": 1,
        "title": "Cam 19 · Test 1 · Part 1",
        "topic": "Hinchingbrooke Country Park",
        "duration": 12.5,
        "audioFile": "cam19/t1_p1.mp3",
        "segmentCount": 2,
        "practiceSegmentCount": 1,
        "segments": [
            {"id": 0, "start": 0.0, "end": 3.0, "text": "This is the IELTS listening test.",
             "isMeta": True, "words": [{"w": "This", "s": 0.0, "e": 0.3}]},
            {"id": 1, "start": 3.2, "end": 7.5, "text": "The park covers 170 acres.",
             "isMeta": False, "words": [{"w": "The", "s": 3.2, "e": 3.4}, {"w": "park", "s": 3.5, "e": 3.9}]},
        ],
    }
    (cam19 / "t1_p1.json").write_text(json.dumps(track), encoding="utf-8")
    # Fake MP3 bytes for Range request check
    (cam19 / "t1_p1.mp3").write_bytes(b"ID3" + b"\x00" * 128)
    index = {
        "version": 1,
        "totalTracks": 1,
        "totalPracticeSegments": 1,
        "books": [{
            "book": 19,
            "title": "Cambridge IELTS 19",
            "tests": [{
                "test": 1,
                "title": "Test 1",
                "parts": [
                    {"id": "cam19_t1_p1", "part": 1, "title": "Cam 19 · Test 1 · Part 1",
                     "topic": "Hinchingbrooke Country Park", "duration": 12.5,
                     "segmentCount": 2, "practiceSegmentCount": 1, "missing": False},
                    {"id": "cam19_t1_p2", "part": 2, "title": "Cam 19 · Test 1 · Part 2",
                     "topic": "", "duration": 0, "segmentCount": 0, "practiceSegmentCount": 0,
                     "missing": True, "reason": "Missing from source archive"},
                ],
            }],
        }],
    }
    (pack_dir / "index.json").write_text(json.dumps(index), encoding="utf-8")


def _app_with_pack(tmp_path):
    pack_dir = tmp_path / "ielts-pack"
    _make_pack(pack_dir)
    cfg = Config(
        DATA_DIR=str(tmp_path),
        IELTS_PACK_DIR=str(pack_dir),
        SECRET_KEY="test",
        START_WORKERS=False,
        ANKI_ENABLED=False,
        PUBLIC_URL="https://hub.example",
        SESSION_COOKIE_SECURE=False,
    )
    return create_app(cfg)


def test_catalog_track_audio_range_and_traversal_blocked(tmp_path):
    app = _app_with_pack(tmp_path)
    from hub import db, users
    conn = db.connect(app.config["DATABASE"])
    users.create_user(conn, "huy", "Huy", "password123", "Asia/Ho_Chi_Minh")
    conn.close()

    c = app.test_client()
    assert c.get("/api/listening/catalog").status_code == 401
    login(c, "huy")

    cat = c.get("/api/listening/catalog").get_json()
    assert cat["totalTracks"] == 1
    assert cat["books"][0]["tests"][0]["parts"][1]["missing"] is True

    tr = c.get("/api/listening/tracks/cam19_t1_p1").get_json()
    assert tr["topic"] == "Hinchingbrooke Country Park"
    assert tr["audioUrl"] == "/api/listening/audio/cam19_t1_p1"

    # Invalid / path traversal track IDs rejected
    assert c.get("/api/listening/tracks/bad_id").status_code == 400
    assert c.get("/api/listening/audio/..%2F..%2Fhub.db").status_code in (400, 404)
    assert c.get("/api/listening/tracks/cam19_t1_p2").status_code == 404

    # Audio supports Range requests
    r_full = c.get("/api/listening/audio/cam19_t1_p1")
    assert r_full.status_code == 200
    assert r_full.mimetype == "audio/mpeg"
    r_range = c.get("/api/listening/audio/cam19_t1_p1", headers={"Range": "bytes=0-10"})
    assert r_range.status_code == 206
    assert len(r_range.data) == 11


def test_progress_isolation_and_streak_update(tmp_path):
    app = _app_with_pack(tmp_path)
    from hub import db, users
    conn = db.connect(app.config["DATABASE"])
    users.create_user(conn, "huy", "Huy", "password123", "Asia/Ho_Chi_Minh")
    users.create_user(conn, "lan", "Lan", "password123", "Asia/Ho_Chi_Minh")
    conn.close()

    a, b = app.test_client(), app.test_client()
    login(a, "huy"), login(b, "lan")

    res = a.put("/api/listening/progress/cam19_t1_p1", json={
        "mode": "dictation",
        "lastSegIdx": 1,
        "completed": [1],
        "totalSegments": 1,
        "accuracyAvg": 92.5,
        "errorTags": {"ending": 2},
    })
    assert res.status_code == 200
    assert res.get_json()["completed"] == [1]

    # User B must not see User A's progress
    assert b.get("/api/listening/catalog").get_json()["progress"] == {}
    assert a.get("/api/listening/catalog").get_json()["resumeTrack"]["trackId"] == "cam19_t1_p1"

    # Logging a dictation session counts toward today's listening streak
    today = a.get("/api/summary").get_json()["today"]
    sres = a.post("/api/listening/sessions", json={
        "date": today,
        "loggedAt": today + "T10:00:00Z",
        "trackId": "cam19_t1_p1",
        "title": "Cam 19 · Test 1 · Part 1",
        "mode": "dictation",
        "segmentsDone": 5,
        "accuracy": 91.0,
        "errorTags": {"ending": 1},
    })
    assert sres.status_code == 201
    sid = sres.get_json()["id"]

    summ_a = a.get("/api/summary").get_json()
    summ_b = b.get("/api/summary").get_json()
    assert summ_a["listening"][today] == 5
    assert summ_a["streak"]["current"] == 1
    assert summ_a["streak"]["perHabit"]["listening"] == 1
    assert summ_b["listening"] == {}

    # User B cannot delete User A's session
    assert b.delete(f"/api/listening/sessions/{sid}").status_code == 404
    assert a.delete(f"/api/listening/sessions/{sid}").status_code == 200


def test_part_test_before_dictation(tmp_path):
    from pathlib import Path
    app = _app_with_pack(tmp_path)
    pack_dir = Path(app.config["IELTS_PACK_DIR"])
    l_dir = pack_dir / "listening_exam" / "cam19"
    l_dir.mkdir(parents=True)
    (l_dir / "t1_p1_pg1.jpg").write_bytes(b"\xff\xd8\xff\xe0pg")
    (l_dir / "t1_key.jpg").write_bytes(b"\xff\xd8\xff\xe0key")
    answers = {str(q): f"w{q}" for q in range(1, 11)}
    answers["2"] = "A / E"
    (l_dir / "t1.json").write_text(json.dumps({
        "id": "cam19_t1", "book": 19, "test": 1, "title": "Cambridge IELTS 19 — Test 1",
        "isScanned": True, "audioComplete": True, "hasAnswerKey": True, "answerCount": 10,
        "keyImage": "t1_key.jpg", "answers": answers, "aiKeys": ["2", "7"],
        "parts": [
            {"part": 1, "trackId": "cam19_t1_p1", "hasAudio": True, "qStart": 1, "qEnd": 10, "pages": ["t1_p1_pg1.jpg"]},
        ],
    }), encoding="utf-8")
    (pack_dir / "listening_exam" / "index.json").write_text(json.dumps({
        "version": 1, "totalTests": 1,
        "books": [{"book": 19, "title": "Cambridge IELTS 19", "tests": [{
            "id": "cam19_t1", "book": 19, "test": 1, "title": "Cambridge IELTS 19 — Test 1",
            "audioComplete": True, "hasAnswerKey": True, "answerCount": 10, "partCounts": [1, 0, 0, 0],
        }]}],
    }), encoding="utf-8")

    from hub import db, users
    conn = db.connect(app.config["DATABASE"])
    uid = users.create_user(conn, "huy", "Huy", "password123", "Asia/Ho_Chi_Minh")
    conn.close()

    c = app.test_client()
    login(c, "huy")

    cat = c.get("/api/listening/catalog").get_json()
    assert "cam19_t1_p1" in cat["partTestTracks"]

    # Track metadata exposes partTest pages ONLY (no answers or keyImage leaked)
    tr = c.get("/api/listening/tracks/cam19_t1_p1").get_json()
    pt = tr["partTest"]
    assert pt["qStart"] == 1 and pt["qEnd"] == 10
    assert pt["pages"] == ["/api/exam/listening/image/cam19/t1_p1_pg1.jpg"]
    assert "answers" not in pt and "keyImage" not in pt

    # Grade 10Q Part Test (paired E matches A / E)
    ans = {str(q): f"w{q}" for q in range(1, 9)}
    ans["2"] = "E"
    gr = c.post("/api/listening/tracks/cam19_t1_p1/grade-part", json={"answers": ans, "logSession": True})
    assert gr.status_code == 200
    gd = gr.get_json()
    assert gd["correct"] == 8 and gd["total"] == 10 and gd["accuracy"] == 80.0
    assert gd["keyImageUrl"].endswith("t1_key.jpg")
    ai_map = {r["q"]: r["aiChecked"] for r in gd["results"]}
    assert ai_map[2] is True and ai_map[7] is True and ai_map[1] is False

    conn = db.connect(app.config["DATABASE"])
    sess = conn.execute("SELECT mode, accuracy FROM dictation_sessions WHERE user_id = ?", (uid,)).fetchall()
    conn.close()
    assert len(sess) == 1 and sess[0]["mode"] == "part_test" and sess[0]["accuracy"] == 80.0

    # Bogus 1-segment row should be ignored by partTestMap
    c.post("/api/listening/sessions", json={
        "date": "2026-12-29", "loggedAt": "2026-12-29T10:00:00Z",
        "trackId": "cam19_t1_p1", "title": "dup", "mode": "part_test",
        "segmentsDone": 1, "accuracy": 0.0,
    })
    cat2 = c.get("/api/listening/catalog").get_json()
    ptm = cat2["partTestMap"]["cam19_t1_p1"]
    assert ptm["attempts"] == 1
    assert ptm["latestAccuracy"] == 80.0
    assert ptm["bestAccuracy"] == 80.0
    assert ptm["latestNote"] == "Part 1: 8/10"
