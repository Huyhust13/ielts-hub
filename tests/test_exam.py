import io
import json
from unittest.mock import patch

from conftest import login
from hub import ai_provider, create_app, db, exam_service, listening_exam_pack as lpack, users
from hub.config import Config


def _setup_mock_packs(pack_dir):
    # Minimal Listening exam pack (cam18_t1)
    l_dir = pack_dir / "listening_exam" / "cam18"
    l_dir.mkdir(parents=True)
    (l_dir / "t1_p1_pg1.jpg").write_bytes(b"\xff\xd8\xff\xe0testjpg")
    (l_dir / "t1_key.jpg").write_bytes(b"\xff\xd8\xff\xe0keyjpg")
    answers = {str(q): f"ans{q}" for q in range(1, 41)}
    answers["11"] = "A / E"
    answers["12"] = "A / E"
    answers["21"] = "TRUE"
    t1 = {
        "id": "cam18_t1",
        "book": 18,
        "test": 1,
        "title": "Cambridge IELTS 18 — Test 1",
        "isScanned": False,
        "audioComplete": True,
        "hasAnswerKey": True,
        "answerCount": 40,
        "keyImage": "t1_key.jpg",
        "answers": answers,
        "parts": [
            {"part": p, "trackId": f"cam18_t1_p{p}", "hasAudio": True,
             "qStart": (p - 1) * 10 + 1, "qEnd": p * 10, "pages": ["t1_p1_pg1.jpg"]}
            for p in (1, 2, 3, 4)
        ],
    }
    (l_dir / "t1.json").write_text(json.dumps(t1), encoding="utf-8")
    (pack_dir / "listening_exam" / "index.json").write_text(json.dumps({
        "version": 1, "totalTests": 1,
        "books": [{"book": 18, "title": "Cambridge IELTS 18", "tests": [{
            "id": "cam18_t1", "book": 18, "test": 1, "title": t1["title"],
            "audioComplete": True, "hasAnswerKey": True, "answerCount": 40,
        }]}],
    }), encoding="utf-8")

    # Minimal Reading pack (cam18_t1)
    r_dir = pack_dir / "reading" / "cam18"
    r_dir.mkdir(parents=True)
    (r_dir / "t1_p1_pg1.jpg").write_bytes(b"\xff\xd8\xff\xe0rjpg")
    (r_dir / "t1_key.jpg").write_bytes(b"\xff\xd8\xff\xe0rkey")
    rt1 = {
        "id": "cam18_t1", "book": 18, "test": 1, "title": "Cambridge IELTS 18 — Test 1",
        "isScanned": False, "hasAnswerKey": True, "answerCount": 40, "keyImage": "t1_key.jpg",
        "answers": {str(q): "TRUE" if q <= 13 else f"r{q}" for q in range(1, 41)},
        "passages": [
            {"id": f"cam18_t1_p{p}", "part": p, "title": f"Passage {p}",
             "qStart": (1, 14, 27)[p - 1], "qEnd": (13, 26, 40)[p - 1],
             "hasText": True, "passageText": "Sample reading text.", "questionsText": "Sample questions.",
             "pages": ["t1_p1_pg1.jpg"]}
            for p in (1, 2, 3)
        ],
    }
    (r_dir / "t1.json").write_text(json.dumps(rt1), encoding="utf-8")
    (pack_dir / "reading" / "index.json").write_text(json.dumps({
        "version": 1, "totalTests": 1,
        "books": [{"book": 18, "title": "Cambridge IELTS 18", "tests": [{
            "id": "cam18_t1", "book": 18, "test": 1, "title": rt1["title"],
            "hasAnswerKey": True, "answerCount": 40,
        }]}],
    }), encoding="utf-8")

    # Minimal Writing + Speaking prompts.json
    (pack_dir / "prompts.json").write_text(json.dumps({
        "version": 1,
        "writingTask1": [{"id": "cam18_t1_w1", "book": 18, "test": 1, "camRef": "Cam 18 Test 1",
                          "title": "Cam 18 T1 Task 1", "type": "Chart", "prompt": "Describe chart.", "chartFile": ""}],
        "writingTask2": [{"id": "cam18_t1_w2", "book": 18, "test": 1, "camRef": "Cam 18 Test 1",
                          "title": "Cam 18 T1 Task 2", "type": "Essay", "prompt": "Discuss both views."}],
        "speaking": [],
    }), encoding="utf-8")


def _make_exam_app(tmp_path):
    data_dir = tmp_path / "data"
    pack_dir = tmp_path / "pack"
    data_dir.mkdir()
    _setup_mock_packs(pack_dir)
    cfg = Config(
        DATA_DIR=str(data_dir),
        IELTS_PACK_DIR=str(pack_dir),
        SECRET_KEY="test",
        START_WORKERS=False,
        ANKI_ENABLED=False,
        PUBLIC_URL="https://hub.example",
        SESSION_COOKIE_SECURE=False,
        GEMINI_API_KEY="fake-gemini",
        GROQ_API_KEY="fake-groq",
    )
    app = create_app(cfg)
    with app.app_context():
        conn = db.connect(cfg.DATABASE)
        uid = users.create_user(conn, "huy", "Huy", "password123", "Asia/Ho_Chi_Minh")
        conn.close()
    return app, cfg, uid


def test_rounding_and_listening_band():
    assert exam_service.round_ielts_band(6.24) == 6.0
    assert exam_service.round_ielts_band(6.25) == 6.5
    assert exam_service.round_ielts_band(6.74) == 6.5
    assert exam_service.round_ielts_band(6.75) == 7.0
    assert lpack.estimate_listening_band(39, 40) == 9.0
    assert lpack.estimate_listening_band(30, 40) == 7.0
    assert lpack.estimate_listening_band(26, 40) == 6.5
    assert lpack.estimate_listening_band(23, 40) == 6.0
    assert lpack.estimate_listening_band(18, 40) == 5.5


def test_exam_routes_auth_and_full_flow(tmp_path):
    app, cfg, uid = _make_exam_app(tmp_path)
    c = app.test_client()

    # Unauthenticated blocked
    assert c.get("/api/exam/overview").status_code == 401
    assert c.get("/exam").status_code == 302

    login(c, "huy")
    assert c.get("/exam").status_code == 200

    # Listening test hides answer key & keyImage before submit
    lt = c.get("/api/exam/listening/test/cam18_t1")
    assert lt.status_code == 200
    lt_data = lt.get_json()
    assert "answers" not in lt_data
    assert "keyImage" not in lt_data
    assert len(lt_data["parts"]) == 4

    # Grade Listening (paired E/A accepted, t shorthand accepted)
    l_ans = {str(q): f"ans{q}" for q in range(1, 31)}
    l_ans["11"] = "E"
    l_ans["12"] = "A"
    l_ans["21"] = "t"
    lr = c.post("/api/exam/listening/grade", json={
        "testId": "cam18_t1", "answers": l_ans, "strictMode": True, "durationSec": 1850
    })
    assert lr.status_code == 200
    lg = lr.get_json()
    assert lg["correct"] == 30 and lg["total"] == 40 and lg["band"] == 7.0
    assert len(lg["partScores"]) == 4
    assert lg["keyImageUrl"].endswith("t1_key.jpg")

    # Verify Listening streak session recorded with mode='exam'
    conn = db.connect(cfg.DATABASE)
    ds = conn.execute("SELECT mode FROM dictation_sessions WHERE user_id = ?", (uid,)).fetchall()
    conn.close()
    assert len(ds) == 1 and ds[0]["mode"] == "exam"

    # Reading test hides answers before submit & grades + writes reading_logs
    rt = c.get("/api/exam/reading/test/cam18_t1").get_json()
    assert "answers" not in rt and "keyImageUrl" not in rt
    r_ans = {str(q): "t" if q <= 13 else f"r{q}" for q in range(1, 27)}
    rr = c.post("/api/exam/reading/grade", json={
        "testId": "cam18_t1", "answers": r_ans, "strictMode": True, "durationSec": 3500
    })
    assert rr.status_code == 200
    rg = rr.get_json()
    assert rg["correct"] == 26 and rg["total"] == 40
    assert len(rg["passageScores"]) == 3
    conn = db.connect(cfg.DATABASE)
    rlogs = conn.execute("SELECT passage, correct_count FROM reading_logs WHERE user_id = ?", (uid,)).fetchall()
    conn.close()
    assert len(rlogs) == 1 and rlogs[0]["passage"] == "full" and rlogs[0]["correct_count"] == 26

    # Writing Mock catalog + weighted (T1 + 2*T2)/3 grading
    wc = c.get("/api/exam/writing/catalog").get_json()
    assert any(t["id"] == "cam18_t1" for t in wc["tests"])
    fake_w_json = {
        "task1": {
            "bandEstimate": {"taTr": 5.5, "cc": 5.5, "lr": 5.5, "gra": 5.5, "overall": 5.5},
            "warningsVi": [], "strengthsVi": ["Good overview"],
            "grammarErrors": [{"wrong": "it increase", "fix": "it increased", "tense": "Past Simple", "noteVi": "Quá khứ"}],
            "upgradedParagraph": "Overall, sales rose sharply.",
        },
        "task2": {
            "bandEstimate": {"taTr": 6.5, "cc": 6.5, "lr": 6.5, "gra": 6.5, "overall": 6.5},
            "warningsVi": [], "strengthsVi": ["Clear position"],
            "grammarErrors": [], "upgradedParagraph": "In conclusion, balanced policies work best.",
        },
        "overallNoteVi": "Good balance.", "nextStepVi": "Watch past tense.",
    }
    essay1 = "word " * 160
    essay2 = "word " * 260
    with patch.object(ai_provider, "_call_text_json", return_value=(fake_w_json, "gemini")):
        wr = c.post("/api/exam/writing/grade", json={
            "testId": "cam18_t1", "title": "Cambridge IELTS 18 — Test 1",
            "task1Prompt": "Describe chart.", "task1Essay": essay1,
            "task2Prompt": "Discuss both views.", "task2Essay": essay2,
            "durationSec": 3400, "strictMode": True,
        })
    assert wr.status_code == 200
    wg = wr.get_json()
    # (5.5 + 2 * 6.5) / 3 = 6.166 -> rounded to nearest 0.5 = 6.0
    assert wg["weightedOverall"] == 6.0
    conn = db.connect(cfg.DATABASE)
    pdays = conn.execute("SELECT date FROM practice_days WHERE user_id = ?", (uid,)).fetchall()
    werrs = conn.execute("SELECT wrong_text FROM mistake_log WHERE user_id = ? AND source = 'writing'", (uid,)).fetchall()
    conn.close()
    assert len(pdays) == 1 and len(werrs) == 1

    # Speaking Mock catalog + transcribe + grade
    sc = c.get("/api/exam/speaking/catalog").get_json()
    assert len(sc["tests"]) >= 12
    st_resp = c.post("/api/exam/speaking/transcribe", json={
        "transcript": "Yesterday I go to the park and meet my friend.", "durationSec": 5
    })
    assert st_resp.status_code == 200
    assert st_resp.get_json()["fluency"]["wordCount"] == 10

    fake_s_json = {
        "bandEstimate": {"fc": 6.0, "lr": 6.0, "gra": 5.5, "pr": 6.0},
        "partSummariesVi": {"part1": "Good", "part2": "A bit short", "part3": "Clear"},
        "tenseErrors": [{"wrong": "Yesterday I go", "fix": "Yesterday I went", "tense": "Past Simple", "noteVi": "Dùng V2"}],
        "weakestTurns": [{"part": "part2", "question": "Describe a park", "original": "I go",
                          "simpleRewrite": "I went there last Sunday.", "noteVi": "Giữ thì quá khứ"}],
        "fluencyNoteVi": "Trôi chảy khá ổn.", "nextStepVi": "Luyện Past Simple.",
    }
    with patch.object(ai_provider, "_call_text_json", return_value=(fake_s_json, "gemini")):
        sr = c.post("/api/exam/speaking/grade", json={
            "testId": sc["tests"][0]["id"], "title": sc["tests"][0]["title"],
            "turns": [{"part": "part1", "question": "Do you like parks?",
                       "transcript": "Yesterday I go to the park.", "fluency": {"wordCount": 6, "wpm": 120, "durationSec": 3}}],
            "durationSec": 650, "strictMode": True,
        })
    assert sr.status_code == 200
    sg = sr.get_json()
    # (6.0 + 6.0 + 5.5 + 6.0) / 4 = 5.875 -> 6.0
    assert sg["bandEstimate"]["overall"] == 6.0

    # Overview Readiness combines all 4 skills
    ov = c.get("/api/exam/overview").get_json()
    assert ov["readiness"]["skillsCompleted"] == 4
    assert ov["readiness"]["estimatedOverall"] is not None
    assert len(ov["recentAttempts"]) == 4

    # Detail & delete CRUD
    aid = sg["attemptId"]
    assert c.get(f"/api/exam/attempts/{aid}").status_code == 200
    assert c.delete(f"/api/exam/attempts/{aid}").status_code == 200
    assert c.get(f"/api/exam/attempts/{aid}").status_code == 404

    # Manual override recalculates Listening band & persists
    l_aid = lg["attemptId"]
    ov_resp = c.patch(f"/api/exam/attempts/{l_aid}/override", json={"q": 31, "ok": True})
    assert ov_resp.status_code == 200
    ov_data = ov_resp.get_json()
    assert ov_data["rawScore"] == 31 and ov_data["bandScore"] == 7.0
    ov_row = [r for r in ov_data["feedback"]["results"] if r["q"] == 31][0]
    assert ov_row["ok"] is True and ov_row["manualOverride"] is True


def test_clean_prompt_and_cam_speaking_parser(tmp_path):
    from hub import writing_bank
    from hub.routes.exam import _build_speaking_mocks, _build_writing_mocks

    dirty = (
        "Test 1\nWRITING\nWRITING TASK 1\nYou should spend about 20 minutes on this task.\n\n"
        "The graph shows internet usage.\nWrite at least 150 words.\n90 n\n|80 -\n..O..\n"
    )
    cleaned = writing_bank._clean_cam_prompt(dirty, is_task1=True)
    assert cleaned.startswith("The graph shows internet usage.")
    assert cleaned.endswith("Write at least 150 words.")
    assert "90 n" not in cleaned

    pack_dir = tmp_path / "cam_pack"
    pack_dir.mkdir()
    (pack_dir / "prompts.json").write_text(json.dumps({
        "version": 1,
        "writingTask1": [{
            "id": "cam18_t1_t1", "book": 18, "test": 1, "camRef": "Cambridge 18 · Test 1",
            "title": "Cam 18 · Test 1 · Task 1", "type": "Line graph",
            "prompt": dirty, "chartFile": "cam18_t1_task1.png",
        }],
        "writingTask2": [{
            "id": "cam18_t1_t2", "book": 18, "test": 1, "camRef": "Cambridge 18 · Test 1",
            "title": "Cam 18 · Test 1 · Task 2", "type": "Opinion",
            "prompt": "Test 1\nWRITING TASK 2\nDiscuss both views.\nWrite at least 250 words.\n123",
        }],
        "speaking": [{
            "id": "cam18_t1_sp", "book": 18, "test": 1, "camRef": "Cambridge 18 · Test 1",
            "raw": (
                "SPEAKING\nPART 1\nEXAMPLE\nPaying bills\n"
                "• What kinds of bills do you have to pay?\n"
                "• Have you ever forgotten to pay a bill? [Why/Why not?]\n"
                "PART 2\nDescribe some food or drink that you learned to prepare.\n"
                "You should say:\nwhat food or drink you learned to prepare\n"
                "when and where you learned to prepare this\n"
                "and explain how you felt about learning to prepare this.\n"
                "PART 3\nDiscussion topics:\n"
                "• What kinds of things do young people learn to cook?\n"
            ),
        }],
    }), encoding="utf-8")

    w_mocks = _build_writing_mocks(str(pack_dir))
    assert any(m["id"] == "cam18_t1" and m["hasChart"] for m in w_mocks)
    cam_w = [m for m in w_mocks if m["id"] == "cam18_t1"][0]
    assert "90 n" not in cam_w["task1"]["prompt"]
    assert cam_w["task2"]["prompt"].endswith("Write at least 250 words.")

    s_mocks = _build_speaking_mocks(str(pack_dir))
    cam_s = [m for m in s_mocks if m["id"] == "cam18_t1"][0]
    assert len(cam_s["part1"]) == 2
    assert cam_s["part2"]["cue"].startswith("Describe some food or drink")
    assert len(cam_s["part2"]["bullets"]) >= 2
    assert len(cam_s["part3"]) == 1
