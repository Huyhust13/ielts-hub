import json

from conftest import login
from hub import create_app, db, reading_pack, users
from hub.config import Config


def _make_reading_pack(pack_dir):
    rdir = pack_dir / "reading" / "cam18"
    rdir.mkdir(parents=True)
    (rdir / "t1_p1_pg1.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 32)
    (rdir / "t1_key.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 32)
    test = {
        "id": "cam18_t1",
        "book": 18,
        "test": 1,
        "title": "Cam 18 · Test 1",
        "isScanned": False,
        "hasAnswerKey": True,
        "answerCount": 4,
        "keyImage": "t1_key.jpg",
        "answers": {
            "1": "lettuces",
            "2": "1,000 kg",
            "3": "(food) consumption",
            "4": "flavour / flavor",
            "8": "TRUE",
            "9": "NOT GIVEN",
        },
        "passages": [
            {
                "id": "p1",
                "part": 1,
                "title": "Urban farming",
                "qStart": 1,
                "qEnd": 13,
                "hasText": True,
                "passageText": "Strawberries grow in vertical tubes.",
                "questionsText": "Questions 1-13: complete the sentences.",
                "pages": ["t1_p1_pg1.jpg"],
            }
        ],
    }
    (rdir / "t1.json").write_text(json.dumps(test), encoding="utf-8")
    index = {
        "version": 1,
        "totalTests": 1,
        "books": [{
            "book": 18,
            "title": "Cambridge IELTS 18",
            "tests": [{
                "id": "cam18_t1",
                "test": 1,
                "title": "Test 1",
                "isScanned": False,
                "hasText": True,
                "hasAnswerKey": True,
                "answerCount": 6,
                "passages": [{"id": "p1", "part": 1, "title": "Urban farming", "qStart": 1, "qEnd": 13, "pageCount": 1}],
            }],
        }],
    }
    (pack_dir / "reading" / "index.json").write_text(json.dumps(index), encoding="utf-8")


def _app_with_reading(tmp_path):
    pack = tmp_path / "pack"
    _make_reading_pack(pack)
    cfg = Config(
        DATA_DIR=str(tmp_path),
        IELTS_PACK_DIR=str(pack),
        SECRET_KEY="test",
        START_WORKERS=False,
        ANKI_ENABLED=False,
        PUBLIC_URL="https://hub.example",
        SESSION_COOKIE_SECURE=False,
    )
    return create_app(cfg)


def test_smart_answer_matching():
    official = {
        "1": "lettuces",
        "2": "1,000 kg",
        "3": "(food) consumption",
        "4": "flavour / flavor",
        "5": "string(s)",
        "8": "TRUE",
        "9": "NOT GIVEN",
    }
    user = {
        "1": "Lettuces",
        "2": "1000 kg",
        "3": "consumption",
        "4": "flavor",
        "5": "strings",
        "8": "t",
        "9": "ng",
    }
    res = reading_pack.grade_answers(official, user, 1, 9, ai_keys=["3", "9"])
    assert res["correctCount"] == 7 and res["totalGraded"] == 7
    assert res["estBand"] == 9.0
    ai_map = {it["q"]: it["aiChecked"] for it in res["items"]}
    assert ai_map[3] is True and ai_map[9] is True and ai_map[1] is False


def test_reading_api_hides_answers_grades_logs_and_isolates(tmp_path):
    app = _app_with_reading(tmp_path)
    conn = db.connect(app.config["DATABASE"])
    users.create_user(conn, "huy", "Huy", "password123", "Asia/Ho_Chi_Minh")
    users.create_user(conn, "lan", "Lan", "password123", "Asia/Ho_Chi_Minh")
    conn.close()

    a, b = app.test_client(), app.test_client()
    assert a.get("/api/reading/catalog").status_code == 401
    login(a, "huy"), login(b, "lan")

    cat = a.get("/api/reading/catalog").get_json()
    assert cat["totalTests"] == 1

    tr = a.get("/api/reading/tests/cam18_t1").get_json()
    assert tr["passages"][0]["title"] == "Urban farming"
    assert "answers" not in tr  # hidden before grading

    key = a.get("/api/reading/tests/cam18_t1/key").get_json()
    assert key["answers"]["1"] == "lettuces"

    # Page image + path traversal protection
    img = a.get("/api/reading/page/cam18/t1_p1_pg1.jpg")
    assert img.status_code == 200 and img.mimetype == "image/jpeg"
    assert a.get("/api/reading/page/cam18/..%2Ft1.json").status_code == 404
    assert a.get("/api/reading/page/bad/t1_p1_pg1.jpg").status_code == 404

    # Auto-grade + autoLog creates user-scoped reading_logs row
    gr = a.post("/api/reading/grade/cam18_t1", json={
        "passage": "p1",
        "answers": {"1": "lettuces", "2": "1000 kg", "3": "food consumption", "4": "flavour", "8": "t", "9": "wrong"},
        "autoLog": True,
        "date": "2026-12-24",
        "weakTypes": "T/F/NG",
    })
    assert gr.status_code == 200
    gbody = gr.get_json()
    assert gbody["correctCount"] == 5 and gbody["totalGraded"] == 6
    assert "loggedId" in gbody

    assert len(a.get("/api/reading/logs").get_json()["logs"]) == 1
    assert b.get("/api/reading/logs").get_json()["logs"] == []
    assert b.delete(f"/api/reading/logs/{gbody['loggedId']}").status_code == 404
    assert a.delete(f"/api/reading/logs/{gbody['loggedId']}").status_code == 200


def test_cd_ielts_static_and_studio_pages(tmp_path):
    app = _app_with_reading(tmp_path)
    conn = db.connect(app.config["DATABASE"])
    users.create_user(conn, "huy", "Huy", "password123", "Asia/Ho_Chi_Minh")
    conn.close()
    c = app.test_client()
    assert c.get("/static/cd-ielts.css").status_code == 200
    assert c.get("/static/cd-ielts.js").status_code == 200

    login(c, "huy")
    lp = c.get("/listening")
    assert lp.status_code == 200
    lhtml = lp.get_data(as_text=True)
    assert "cd-ielts.css" in lhtml and 'id="dsBookSel"' in lhtml and 'id="dsBottomBar"' in lhtml

    rp = c.get("/reading")
    assert rp.status_code == 200
    rhtml = rp.get_data(as_text=True)
    assert "cd-ielts.css" in rhtml and 'id="rdBookSel"' in rhtml and 'id="rdBottomBar"' in rhtml

    wp = c.get("/writing")
    assert wp.status_code == 200
    whtml = wp.get_data(as_text=True)
    assert "cd-ielts.css" in whtml and 'id="wrSplit"' in whtml and 'id="psWritingBottomBar"' in whtml
