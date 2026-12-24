import json

from conftest import login
from hub import ai_provider, create_app, db, users, writing_bank
from hub.config import Config


def _make_app(tmp_path, pack_dir=None, **overrides):
    cfg = Config(
        DATA_DIR=str(tmp_path),
        IELTS_PACK_DIR=str(pack_dir or (tmp_path / "pack")),
        SECRET_KEY="test",
        START_WORKERS=False,
        ANKI_ENABLED=False,
        PUBLIC_URL="https://hub.example",
        SESSION_COOKIE_SECURE=False,
        **overrides,
    )
    return create_app(cfg)


def test_estimate_reading_band():
    assert writing_bank.estimate_reading_band(40, 40) == 9.0
    assert writing_bank.estimate_reading_band(30, 40) == 7.0
    assert writing_bank.estimate_reading_band(26, 40) == 6.0
    assert writing_bank.estimate_reading_band(10, 13) == 7.0  # scaled 31/40
    assert writing_bank.estimate_reading_band(5, 40) == 3.0


def test_prompts_merge_and_chart_security(tmp_path):
    pack = tmp_path / "pack"
    charts = pack / "charts"
    charts.mkdir(parents=True)
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
    (charts / "cam18_t1_task1.png").write_bytes(png_bytes)
    prompts_json = {
        "writingTask1": [{
            "id": "cam18_t1_t1",
            "book": 18,
            "test": 1,
            "title": "Cam 18 · Test 1 · Task 1",
            "type": "Bar chart",
            "camRef": "Cambridge 18 · Test 1",
            "prompt": "The graph shows...",
            "chartFile": "cam18_t1_task1.png",
        }],
        "writingTask2": [{
            "id": "cam18_t1_t2",
            "book": 18,
            "test": 1,
            "title": "Cam 18 · Test 1 · Task 2",
            "type": "Opinion",
            "camRef": "Cambridge 18 · Test 1",
            "prompt": "Some people think...",
        }],
    }
    (pack / "prompts.json").write_text(json.dumps(prompts_json), encoding="utf-8")

    app = _make_app(tmp_path, pack_dir=pack)
    conn = db.connect(app.config["DATABASE"])
    users.create_user(conn, "huy", "Huy", "password123", "Asia/Ho_Chi_Minh")
    conn.close()

    c = app.test_client()
    assert c.get("/api/practice/prompts").status_code == 401
    login(c, "huy")

    data = c.get("/api/practice/prompts").get_json()
    assert data["writing"]["task1"][0]["id"] == "cam18_t1_t1"
    assert data["writing"]["task1"][0]["chartUrl"] == "/api/practice/chart/cam18_t1_task1.png"
    assert data["writing"]["task2"][0]["id"] == "cam18_t1_t2"

    r_ok = c.get("/api/practice/chart/cam18_t1_task1.png")
    assert r_ok.status_code == 200 and r_ok.mimetype == "image/png"
    assert c.get("/api/practice/chart/..%2Fhub.db").status_code == 404
    assert c.get("/api/practice/chart/bad.jpg").status_code == 404


def test_reading_logs_crud_and_isolation(tmp_path):
    app = _make_app(tmp_path)
    conn = db.connect(app.config["DATABASE"])
    users.create_user(conn, "huy", "Huy", "password123", "Asia/Ho_Chi_Minh")
    users.create_user(conn, "lan", "Lan", "password123", "Asia/Ho_Chi_Minh")
    conn.close()

    a, b = app.test_client(), app.test_client()
    login(a, "huy"), login(b, "lan")

    r = a.post("/api/practice/reading", json={
        "date": "2026-12-24",
        "book": 19,
        "testNum": 1,
        "passage": "full",
        "correctCount": 31,
        "totalCount": 40,
        "weakTypes": "T/F/NG, Matching Headings",
        "notes": "Steady pace",
    })
    assert r.status_code == 201
    body = r.get_json()
    assert body["estBand"] == 7.0
    lid = body["id"]

    logs_a = a.get("/api/practice/reading").get_json()
    assert logs_a["stats"]["totalLogs"] == 1
    assert logs_a["stats"]["avgBand"] == 7.0
    assert "T/F/NG" in logs_a["stats"]["topWeakTypes"]
    assert b.get("/api/practice/reading").get_json()["logs"] == []

    assert b.delete(f"/api/practice/reading/{lid}").status_code == 404
    assert a.delete(f"/api/practice/reading/{lid}").status_code == 200


def test_write_to_speak_writing_eval_and_vocab_check_log_mistakes(tmp_path, monkeypatch):
    app = _make_app(tmp_path, GEMINI_API_KEY="fake-gem")
    conn = db.connect(app.config["DATABASE"])
    users.create_user(conn, "huy", "Huy", "password123", "Asia/Ho_Chi_Minh")
    conn.close()

    def fake_text_json(config, prompt, system_msg=""):
        if "cueBullets" in prompt:
            return {
                "correctedText": "Yesterday I visited a quiet park near my house.",
                "tenseErrors": [{"wrong": "I visit", "fix": "I visited", "tense": "Past Simple", "noteVi": "Quá khứ đơn"}],
                "cueBullets": ["quiet park", "yesterday afternoon", "walked with friend"],
                "speakingTipVi": "Giữ âm -ed rõ khi kể chuyện.",
            }, "gemini"
        if "upgradedParagraph" in prompt:
            return {
                "bandEstimate": {"taTr": 6.0, "cc": 6.0, "lr": 6.0, "gra": 5.5, "overall": 6.0},
                "warningsVi": [],
                "strengthsVi": ["Clear position"],
                "grammarErrors": [{"wrong": "people is", "fix": "people are", "tense": "S-V agreement", "noteVi": "Số nhiều"}],
                "upgradedParagraph": "Overall, public transport can significantly ease traffic.",
                "nextStepVi": "Check subject-verb agreement before finishing.",
            }, "gemini"
        return {
            "items": [{"sentence": "I rely on public transport.", "ok": True, "fix": "I rely on public transport.", "noteVi": "Chính xác!"}],
            "grammarErrors": [],
            "summaryVi": "Tốt lắm!",
        }, "gemini"

    monkeypatch.setattr(ai_provider, "_call_text_json", fake_text_json)

    c = app.test_client()
    login(c, "huy")

    r_w2s = c.post("/api/practice/write-to-speak", json={
        "question": "Describe a park.",
        "draft": "Yesterday I visit a quiet park.",
    })
    assert r_w2s.status_code == 200
    assert len(r_w2s.get_json()["cueBullets"]) == 3

    r_we = c.post("/api/practice/writing-eval", json={
        "taskType": "task2",
        "prompt": "Should transport be free?",
        "essay": "Many people is using buses every day because traffic is getting worse in big cities.",
    })
    assert r_we.status_code == 200
    # Under 250 words warning auto-prepended!
    assert any("250" in w for w in r_we.get_json()["warningsVi"])

    r_vc = c.post("/api/practice/vocab-check", json={
        "words": ["rely on"],
        "text": "I rely on public transport.",
    })
    assert r_vc.status_code == 200
    assert r_vc.get_json()["items"][0]["ok"] is True

    # Both writing mistakes appear in unified mistake_log filtered by source=writing
    wr_mistakes = c.get("/api/speaking/mistakes?source=writing").get_json()
    assert len(wr_mistakes) == 2
    assert c.get("/api/speaking/mistakes?source=speaking").get_json() == []

    # Today words graceful when Anki disabled
    assert c.get("/api/practice/today-words").get_json() == {"available": False, "words": []}
