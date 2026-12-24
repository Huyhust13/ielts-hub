import io
import os

from anki.collection import Collection, DeckIdLimit, ExportAnkiPackageOptions
from conftest import login
from hub import create_app, db, users
from hub.config import Config


def _build_sample_apkg(tmp_path, deck_name="Sample Collocations", notes=None):
    src_dir = tmp_path / "src_col"
    src_dir.mkdir(exist_ok=True)
    col = Collection(str(src_dir / "collection.anki2"))
    try:
        model = col.models.by_name("Basic")
        deck_id = col.decks.id(deck_name)
        for front, back in (notes or [
            ("a q... meal", "a quick meal"),
            ("f... food", "fast food"),
            ("h... traffic", "heavy traffic"),
        ]):
            note = col.new_note(model)
            note["Front"] = front
            note["Back"] = back
            col.add_note(note, deck_id)
        out_path = str(tmp_path / "sample.apkg")
        col.export_anki_package(
            out_path=out_path,
            options=ExportAnkiPackageOptions(with_scheduling=False, with_deck_configs=False, with_media=False),
            limit=DeckIdLimit(deck_id=deck_id),
        )
        return out_path
    finally:
        col.close()


def test_import_apkg_route_and_idempotency(tmp_path):
    apkg_path = _build_sample_apkg(tmp_path)
    data_dir = tmp_path / "app_data"
    data_dir.mkdir()
    config = Config(
        DATA_DIR=str(data_dir),
        SECRET_KEY="test",
        START_WORKERS=False,
        ANKI_ENABLED=True,
        PUBLIC_URL="https://hub.example",
        SESSION_COOKIE_SECURE=False,
    )
    app = create_app(config)
    with app.app_context():
        conn = db.connect(config.DATABASE)
        uid = users.create_user(conn, "huy", "Huy", "password123", "Asia/Ho_Chi_Minh")
        conn.close()

    c = app.test_client()
    login(c, "huy")

    # Missing file / wrong extension / invalid zip
    assert c.post("/api/anki/import-apkg").status_code == 400
    assert c.post(
        "/api/anki/import-apkg",
        data={"file": (io.BytesIO(b"hello"), "notes.txt")},
        content_type="multipart/form-data",
    ).status_code == 400
    assert c.post(
        "/api/anki/import-apkg",
        data={"file": (io.BytesIO(b"not a zip"), "bad.apkg")},
        content_type="multipart/form-data",
    ).status_code == 409

    # First import succeeds with 10 new/day limit
    with open(apkg_path, "rb") as f:
        r1 = c.post(
            "/api/anki/import-apkg",
            data={"file": (f, "sample.apkg"), "newPerDay": "10"},
            content_type="multipart/form-data",
        )
    assert r1.status_code == 201
    d1 = r1.get_json()
    assert d1["added"] == 3
    assert d1["duplicate"] == 0
    assert d1["found"] == 3
    assert d1["decks"][0]["name"] == "Sample Collocations"
    assert d1["decks"][0]["cards"] == 3

    decks = c.get("/api/anki/decks").get_json()
    assert any(d["fullName"] == "Sample Collocations" and d["total"] == 3 for d in decks)

    pool = app.extensions["hub"].pool
    svc = pool.get(uid)
    deck_id = svc.col.decks.id("Sample Collocations")
    cfg = svc.col.decks.config_dict_for_deck_id(deck_id)
    assert cfg["new"]["perDay"] == 10

    # Re-importing reports duplicates cleanly
    with open(apkg_path, "rb") as f:
        r2 = c.post(
            "/api/anki/import-apkg",
            data={"file": (f, "sample.apkg"), "newPerDay": "15"},
            content_type="multipart/form-data",
        )
    assert r2.status_code == 201
    d2 = r2.get_json()
    assert d2["added"] == 0
    assert d2["duplicate"] == 3

    pool.close_all()
