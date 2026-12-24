import io
import json

from conftest import login
from hub import ai_provider, create_app, db, users
from hub.config import Config


def _make_app(tmp_path, **overrides):
    cfg = Config(
        DATA_DIR=str(tmp_path),
        SECRET_KEY="test",
        START_WORKERS=False,
        ANKI_ENABLED=False,
        PUBLIC_URL="https://hub.example",
        SESSION_COOKIE_SECURE=False,
        **overrides,
    )
    return create_app(cfg)


def test_fluency_metrics_with_word_timestamps():
    words = [
        {"word": "Yesterday", "start": 0.0, "end": 0.5},
        {"word": "um", "start": 0.6, "end": 0.8},
        {"word": "I", "start": 2.5, "end": 2.6},       # 1.7s long pause
        {"word": "went", "start": 2.7, "end": 3.0},
        {"word": "to", "start": 4.0, "end": 4.1},      # 1.0s pause
        {"word": "school", "start": 4.2, "end": 4.8},
    ]
    m = ai_provider.compute_fluency_metrics("Yesterday um I went to school", words=words)
    assert m["wordCount"] == 6
    assert m["fillerCount"] == 1
    assert m["pauseCount"] == 2
    assert m["longPauseCount"] == 1
    assert m["longestPauseSec"] == 1.7
    assert m["wpm"] is not None and m["wpm"] > 0


def test_status_bank_and_unconfigured_turn(app, make_user):
    make_user("huy")
    c = app.test_client()
    assert c.get("/api/speaking/status").status_code == 401
    login(c, "huy")

    st = c.get("/api/speaking/status").get_json()
    assert st["configured"] is False
    assert set(st["modes"]) == {"warmup", "tense", "mock"}

    bank = c.get("/api/speaking/bank").get_json()
    assert len(bank["warmup"]) == 8
    assert len(bank["tense"]) == 6
    assert len(bank["mock"]) == 12

    res = c.post("/api/speaking/turn", json={"mode": "tense", "question": "What did you do?", "transcript": "I go home."})
    assert res.status_code == 503
    assert res.get_json()["notConfigured"] is True


def test_turn_evaluation_records_deduped_mistakes_and_isolates_users(tmp_path, monkeypatch):
    app = _make_app(tmp_path, GEMINI_API_KEY="fake-gemini")
    conn = db.connect(app.config["DATABASE"])
    users.create_user(conn, "huy", "Huy", "password123", "Asia/Ho_Chi_Minh")
    users.create_user(conn, "lan", "Lan", "password123", "Asia/Ho_Chi_Minh")
    conn.close()

    def fake_gemini(prompt, api_key, model="gemini-3.5-flash-lite", audio_bytes=None, mime_type="audio/webm"):
        assert "SIMPLE & FLUENT" in prompt
        assert "Past Simple" in prompt
        return {
            "transcript": "Yesterday I go to the park.",
            "examinerReply": "That sounds nice! Who did you go with?",
            "tenseErrors": [{
                "wrong": "I go",
                "fix": "I went",
                "tense": "Past Simple",
                "noteVi": "Hành động xảy ra hôm qua nên dùng quá khứ đơn.",
            }],
            "fluencyNoteVi": "Câu trả lời rõ ràng và dễ hiểu.",
            "simpleRewrite": "Yesterday I went to the park to relax.",
            "bandEstimate": {"fluency": 6.0, "grammar": 5.5, "overall": 6.0},
            "tipsVi": "Chú ý giữ động từ ở V2 khi kể chuyện quá khứ.",
        }

    monkeypatch.setattr(ai_provider, "_call_gemini", fake_gemini)

    a, b = app.test_client(), app.test_client()
    login(a, "huy"), login(b, "lan")

    r1 = a.post("/api/speaking/turn", json={
        "mode": "tense",
        "question": "What did you do yesterday?",
        "targetTense": "Past Simple",
        "transcript": "Yesterday I go to the park.",
    })
    assert r1.status_code == 200
    assert r1.get_json()["provider"] == "gemini"
    assert r1.get_json()["simpleRewrite"] == "Yesterday I went to the park to relax."

    # Same error again bumps occurrences to 2 instead of duplicating row
    r2 = a.post("/api/speaking/turn", json={
        "mode": "tense",
        "question": "What did you do last night?",
        "targetTense": "Past Simple",
        "transcript": "Last night I go home late.",
    })
    assert r2.status_code == 200

    mistakes_a = a.get("/api/speaking/mistakes").get_json()
    mistakes_b = b.get("/api/speaking/mistakes").get_json()
    assert len(mistakes_a) == 1
    assert mistakes_a[0]["occurrences"] == 2
    assert mistakes_b == []

    mid = mistakes_a[0]["id"]
    assert b.delete(f"/api/speaking/mistakes/{mid}").status_code == 404
    assert a.delete(f"/api/speaking/mistakes/{mid}").status_code == 200


def test_gemini_429_falls_back_to_groq_llm(tmp_path, monkeypatch):
    app = _make_app(tmp_path, GEMINI_API_KEY="fake-gem", GROQ_API_KEY="fake-groq")
    conn = db.connect(app.config["DATABASE"])
    users.create_user(conn, "huy", "Huy", "password123", "Asia/Ho_Chi_Minh")
    conn.close()

    monkeypatch.setattr(
        ai_provider,
        "groq_transcribe",
        lambda *a, **kw: ("I usually wake up at seven.", [{"word": "I", "start": 0.0, "end": 0.1}, {"word": "wake", "start": 0.2, "end": 0.5}], 2.5),
    )

    def fail_gemini(*a, **kw):
        raise ai_provider.AIProviderError("HTTP 429: quota exceeded")

    monkeypatch.setattr(ai_provider, "_call_gemini", fail_gemini)
    monkeypatch.setattr(
        ai_provider,
        "_call_groq_llm",
        lambda *a, **kw: {
            "transcript": "I usually wake up at seven.",
            "examinerReply": "Do you have breakfast right after?",
            "tenseErrors": [],
            "fluencyNoteVi": "Nhịp nói ổn định.",
            "simpleRewrite": "I usually wake up at seven every morning.",
            "bandEstimate": {"fluency": 6.0, "grammar": 6.0, "overall": 6.0},
            "tipsVi": "Thêm 1 lý do ngắn nữa nhé.",
        },
    )

    c = app.test_client()
    login(c, "huy")
    res = c.post(
        "/api/speaking/turn",
        data={
            "mode": "warmup",
            "question": "When do you wake up?",
            "durationSec": "2.5",
            "audio": (io.BytesIO(b"fake-audio-bytes"), "speech.webm"),
        },
        content_type="multipart/form-data",
    )
    assert res.status_code == 200
    body = res.get_json()
    assert body["provider"] == "groq-whisper+groq-llm"
    assert body["fluency"]["wpm"] is not None


def test_speaking_sessions_update_streak_without_breaking_past(tmp_path):
    app = _make_app(tmp_path)
    conn = db.connect(app.config["DATABASE"])
    uid = users.create_user(conn, "huy", "Huy", "password123", "Asia/Ho_Chi_Minh")
    from hub import activity
    import datetime
    today_date = datetime.date.today()
    yest = (today_date - datetime.timedelta(days=1)).isoformat()
    today = today_date.isoformat()
    activity.add_sessions(conn, uid, [{"date": yest, "loggedAt": yest + "T10:00:00Z", "clipTitle": "T", "reps": 1}])
    activity.set_practice(conn, uid, yest, True)
    conn.close()

    c = app.test_client()
    login(c, "huy")
    before = c.get("/api/summary").get_json()
    assert yest in before["streak"]["perfect"]

    sr = c.post("/api/speaking/sessions", json={
        "date": today,
        "loggedAt": today + "T11:00:00Z",
        "mode": "tense",
        "topic": "Past Simple vs Present Simple",
        "wpm": 118.5,
        "tenseErrors": [],
        "summary": {"turns": 4},
    })
    assert sr.status_code == 201
    after = c.get("/api/summary").get_json()
    # Yesterday remains a perfect day even after speaking started today!
    assert yest in after["streak"]["perfect"]
    assert after["speaking"][today] == 1
    assert after["streak"]["perHabit"]["speaking"] == 1
    assert after["streak"]["current"] == 2


def test_load_env_file_supports_export_and_quotes(tmp_path, monkeypatch):
    from hub.__main__ import load_env_file
    env_file = tmp_path / "hub.env"
    env_file.write_text(
        '# comment\n'
        'export TEST_GEM_KEY="abc-123"\n'
        "TEST_GROQ_KEY='xyz-456'\n"
        'TEST_PLAIN_KEY=plain-val # inline comment\n'
        'TEST_PRESET_KEY=should-not-win\n',
        encoding="utf-8",
    )
    monkeypatch.delenv("TEST_GEM_KEY", raising=False)
    monkeypatch.delenv("TEST_GROQ_KEY", raising=False)
    monkeypatch.delenv("TEST_PLAIN_KEY", raising=False)
    monkeypatch.setenv("TEST_PRESET_KEY", "already-set")
    load_env_file(str(env_file))
    import os
    assert os.environ["TEST_GEM_KEY"] == "abc-123"
    assert os.environ["TEST_GROQ_KEY"] == "xyz-456"
    assert os.environ["TEST_PLAIN_KEY"] == "plain-val"
    assert os.environ["TEST_PRESET_KEY"] == "already-set"
