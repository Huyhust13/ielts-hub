import datetime
import sqlite3

from hub import activity, db, streak, users
from hub.__main__ import import_from_hub
from hub.config import Config


def _build_legacy_db(path):
    """Create a realistic English Hub v3.1 source DB with a multi-day streak & freeze."""
    db.migrate(str(path))
    conn = db.connect(str(path))
    uid = users.create_user(conn, "huy", "Huy Nguyen", "secretpass99", "Asia/Ho_Chi_Minh", is_admin=True)
    today = datetime.date.today()
    # 8 consecutive perfect days ending yesterday (gives 1 freeze, streak=8)
    for ago in range(1, 9):
        d = (today - datetime.timedelta(days=ago)).isoformat()
        activity.add_sessions(conn, uid, [{
            "date": d,
            "loggedAt": f"{d}T12:00:00Z",
            "clipTitle": f"Clip {ago}",
            "clipUrl": "https://example.com",
            "reps": 2,
            "confidence": 2,
            "notes": f"Note {ago}",
        }])
        activity.set_practice(conn, uid, d, True, f"Practice {ago}")

    with conn:
        conn.execute(
            "INSERT INTO anki_accounts (user_id, username, hkey, endpoint) VALUES (?, ?, ?, ?)",
            (uid, "huy@example.com", "fake-hkey-123", ""),
        )
        conn.execute(
            "INSERT INTO telegram_links (user_id, chat_id, name) VALUES (?, ?, ?)",
            (uid, 123456789, "Huy"),
        )
    # Compute expected streak in legacy shape mapped to listening
    old_days = {
        "practice": set(activity.practice_days(conn, uid)),
        "listening": {d for d, r in activity.shadow_days(conn, uid).items() if r},
    }
    expected = streak.compute(old_days, today)
    orig_hash = conn.execute("SELECT password_hash FROM users WHERE id = ?", (uid,)).fetchone()[0]
    conn.close()
    return uid, expected, orig_hash


def test_import_from_hub_preserves_streak_and_credentials(tmp_path):
    src_dir = tmp_path / "old_data"
    src_dir.mkdir()
    src_db = src_dir / "hub.db"
    old_uid, expected_streak, orig_hash = _build_legacy_db(src_db)

    # Create fake Anki folder and keys
    anki_dir = src_dir / "users" / str(old_uid) / "anki"
    anki_dir.mkdir(parents=True)
    (anki_dir / "collection.anki2").write_bytes(b"sqlite-fake")
    (src_dir / "secret_key").write_text("old-secret-key")
    (src_dir / "vapid_private.pem").write_text("old-vapid-pem")

    dst_dir = tmp_path / "new_data"
    cfg = Config(DATA_DIR=str(dst_dir), SECRET_KEY="tmp", START_WORKERS=False, ANKI_ENABLED=False)
    result = import_from_hub(cfg, str(src_db), "huy", source_data_dir=str(src_dir), copy_keys=True)

    assert result["counts"]["sessions"] == 8
    assert result["counts"]["practice_days"] == 8
    assert result["counts"]["anki_accounts"] == 1
    assert result["counts"]["telegram_links"] == 1
    assert result["streak"]["current"] == expected_streak["current"] == 8
    assert result["streak"]["longest"] == expected_streak["longest"] == 8
    assert result["streak"]["freezes"] == expected_streak["freezes"] == 1
    assert result["streak"]["perfectCount"] == expected_streak["perfectCount"] == 8

    # Keys & Anki copied, source untouched
    assert (dst_dir / "users" / str(result["user_id"]) / "anki" / "collection.anki2").read_bytes() == b"sqlite-fake"
    assert (src_dir / "users" / str(old_uid) / "anki" / "collection.anki2").exists()
    assert (dst_dir / "secret_key").read_text() == "old-secret-key"
    assert (dst_dir / "vapid_private.pem").read_text() == "old-vapid-pem"

    # Password hash and telegram link preserved
    dst_conn = sqlite3.connect(cfg.DATABASE)
    dst_conn.row_factory = sqlite3.Row
    u = dst_conn.execute("SELECT * FROM users WHERE username = 'huy'").fetchone()
    assert u["password_hash"] == orig_hash
    tg = dst_conn.execute("SELECT * FROM telegram_links WHERE user_id = ?", (u["id"],)).fetchone()
    assert tg["chat_id"] == 123456789
    dst_conn.close()

    # Re-running is idempotent
    res2 = import_from_hub(cfg, str(src_db), "huy", source_data_dir=str(src_dir), copy_keys=False)
    assert res2["streak"]["current"] == 8
    assert res2["streak"]["perfectCount"] == 8
