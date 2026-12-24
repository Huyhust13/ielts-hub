"""Command line: run the server and manage accounts.

  python -m hub                         run the server (waitress) on HOST:PORT
  python -m hub create-admin <username> [--link]
                                        create the first (admin) account; asks for a password,
                                        or with --link prints a link to set it in the browser
  python -m hub invite [note]           print a one-time invite link for a friend
  python -m hub reset-link <username>   print a password-reset link
  python -m hub import-from-hub --source-db PATH --username USERNAME
        [--source-data-dir PATH] [--copy-keys]
                                        copy a user, streak history, Anki, Telegram/push keys from English Hub
  python -m hub import-apkg --username USERNAME --apkg PATH [--new-per-day N]
                                        import an Anki .apkg deck directly into a user's collection
"""
import argparse
import getpass
import logging
import os
import secrets
import shutil
import signal
import sqlite3
import sys

from . import __version__, activity, create_app, db, users
from .config import Config


def serve(config):
    from waitress import serve as waitress_serve

    app = create_app(config)

    def stop(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)  # systemd stops us with SIGTERM; close collections cleanly
    logging.getLogger(__name__).info("English Hub %s on http://%s:%s (public: %s)",
                                     __version__, config.HOST, config.PORT, config.PUBLIC_URL)
    try:
        waitress_serve(app, host=config.HOST, port=config.PORT, threads=8, ident="english-hub")
    except KeyboardInterrupt:
        pass
    finally:
        app.extensions["hub"].pool.close_all()


def create_admin(config, username, by_link=False):
    db.migrate(config.DATABASE)
    if by_link:
        password = secrets.token_urlsafe(32)  # never shown; the person sets their own via the link
    else:
        password = getpass.getpass("Password (8+ characters): ")
        if password != getpass.getpass("Again: "):
            sys.exit("Passwords don't match.")
    conn = db.connect(config.DATABASE)
    try:
        uid = users.create_user(conn, username, username, password, config.DEFAULT_TIMEZONE, is_admin=True)
    except users.AccountError as e:
        sys.exit(str(e))
    print(f"Created admin account {username!r} (id {uid}).")
    if by_link:
        token = users.create_link(conn, "reset", None, user_id=uid)
        print(f"Set its password here (valid {users.RESET_DAYS} days): {config.PUBLIC_URL}/join/{token}")


def make_link(config, kind, username=None, note=""):
    db.migrate(config.DATABASE)
    conn = db.connect(config.DATABASE)
    user_id = None
    if kind == "reset":
        user = users.find_by_username(conn, username)
        if user is None:
            sys.exit(f"No user {username!r}.")
        user_id = user["id"]
    token = users.create_link(conn, kind, None, user_id=user_id, note=note)
    print(f"{config.PUBLIC_URL}/join/{token}")


def import_legacy(config, username, shadowing_db, anki_dir=None, ankiweb_json=None, telegram_env=None):
    """Copy the old single-user data into `username`'s account. Idempotent for sessions."""
    import json

    db.migrate(config.DATABASE)
    conn = db.connect(config.DATABASE)
    user = users.find_by_username(conn, username)
    if user is None:
        sys.exit(f"No user {username!r}; create it first.")
    uid = user["id"]

    old = sqlite3.connect(f"file:{shadowing_db}?mode=ro", uri=True)
    old.row_factory = sqlite3.Row
    sessions = [dict(r) for r in old.execute("SELECT * FROM sessions")]
    activity.add_sessions(conn, uid, sessions)
    practice = []
    if old.execute("SELECT 1 FROM sqlite_master WHERE name = 'practice_days'").fetchone():
        practice = [dict(r) for r in old.execute("SELECT * FROM practice_days")]
        with conn:
            conn.executemany(
                "INSERT OR IGNORE INTO practice_days (user_id, date, note, markedAt) VALUES (?, ?, ?, ?)",
                [(uid, p["date"], p["note"], p["markedAt"]) for p in practice])
    old.close()
    print(f"Imported {len(sessions)} shadowing sessions and {len(practice)} practice days.")

    if anki_dir:
        target = os.path.join(config.USERS_DIR, str(uid), "anki")
        if os.path.exists(os.path.join(target, "collection.anki2")):
            print(f"Skipped Anki: {target} already has a collection.")
        else:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            if os.path.exists(target):
                os.rmdir(target)  # an empty folder left by a first visit to Vocab
            shutil.move(anki_dir, target)
            print(f"Moved Anki collection {anki_dir} -> {target}")

    if ankiweb_json:
        with open(ankiweb_json) as f:
            auth = json.load(f)
        with conn:
            conn.execute(
                "INSERT INTO anki_accounts (user_id, username, hkey, endpoint) VALUES (?, ?, ?, ?)"
                " ON CONFLICT(user_id) DO UPDATE SET username = excluded.username, hkey = excluded.hkey,"
                " endpoint = excluded.endpoint",
                (uid, auth.get("username", ""), auth["hkey"], auth.get("endpoint", "")))
        print("Imported the AnkiWeb login.")

    if telegram_env:
        env = {}
        with open(telegram_env) as f:
            for line in f:
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.strip().split("=", 1)
                    env[k.strip()] = v.strip()
        if env.get("TELEGRAM_CHAT_ID"):
            with conn:
                conn.execute("INSERT OR REPLACE INTO telegram_links (user_id, chat_id, name) VALUES (?, ?, ?)",
                             (uid, int(env["TELEGRAM_CHAT_ID"]), user["display_name"]))
            print("Linked the existing Telegram chat.")
    conn.close()


def _table_exists(conn, name):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None


def import_from_hub(config, source_db, username, source_data_dir=None, copy_keys=False):
    """Copy a user and all streak/Anki/notification data from an English Hub DB (non-destructive)."""
    import datetime
    import zoneinfo
    from . import streak

    if not os.path.isfile(source_db):
        sys.exit(f"Source database not found: {source_db}")
    os.makedirs(config.DATA_DIR, exist_ok=True)
    db.migrate(config.DATABASE)
    src = sqlite3.connect(f"file:{source_db}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    dst = db.connect(config.DATABASE)
    try:
        src_user = src.execute("SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username,)).fetchone()
        if src_user is None:
            sys.exit(f"No user {username!r} in {source_db}.")
        src_user = dict(src_user)
        old_uid = src_user["id"]

        existing = dst.execute("SELECT id FROM users WHERE username = ? COLLATE NOCASE",
                               (src_user["username"],)).fetchone()
        if existing:
            new_uid = existing["id"]
            print(f"Found existing user {src_user['username']!r} (id {new_uid}); merging missing rows.")
        else:
            with dst:
                cur = dst.execute(
                    """INSERT INTO users
                       (username, display_name, password_hash, is_admin, is_active, session_version,
                        media_key, timezone, reminder_enabled, reminder_time, reminder_last_date, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (src_user["username"], src_user["display_name"], src_user["password_hash"],
                     src_user["is_admin"], src_user["is_active"], src_user["session_version"],
                     src_user["media_key"], src_user["timezone"], src_user["reminder_enabled"],
                     src_user["reminder_time"], src_user["reminder_last_date"], src_user["created_at"]),
                )
                new_uid = cur.lastrowid
            print(f"Copied user {src_user['username']!r} (old id {old_uid} -> new id {new_uid}).")

        counts = {}
        # sessions (legacy shadowing -> powers listening streak)
        rows = [dict(r) for r in src.execute("SELECT * FROM sessions WHERE user_id = ?", (old_uid,))]
        with dst:
            dst.executemany(
                "INSERT OR IGNORE INTO sessions (user_id, date, loggedAt, clipTitle, clipUrl, reps, confidence, notes)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(new_uid, r["date"], r["loggedAt"], r["clipTitle"], r["clipUrl"],
                  r["reps"], r["confidence"], r["notes"]) for r in rows],
            )
        counts["sessions"] = len(rows)

        # practice_days
        rows = [dict(r) for r in src.execute("SELECT * FROM practice_days WHERE user_id = ?", (old_uid,))]
        with dst:
            dst.executemany(
                "INSERT OR IGNORE INTO practice_days (user_id, date, note, markedAt) VALUES (?, ?, ?, ?)",
                [(new_uid, r["date"], r["note"], r["markedAt"]) for r in rows],
            )
        counts["practice_days"] = len(rows)

        # anki_accounts
        row = src.execute("SELECT * FROM anki_accounts WHERE user_id = ?", (old_uid,)).fetchone()
        if row:
            with dst:
                dst.execute(
                    "INSERT INTO anki_accounts (user_id, username, hkey, endpoint) VALUES (?, ?, ?, ?)"
                    " ON CONFLICT(user_id) DO UPDATE SET username=excluded.username,"
                    " hkey=excluded.hkey, endpoint=excluded.endpoint",
                    (new_uid, row["username"], row["hkey"], row["endpoint"]),
                )
            counts["anki_accounts"] = 1

        # telegram_links
        row = src.execute("SELECT * FROM telegram_links WHERE user_id = ?", (old_uid,)).fetchone()
        if row:
            with dst:
                dst.execute(
                    "INSERT INTO telegram_links (user_id, chat_id, name, linked_at) VALUES (?, ?, ?, ?)"
                    " ON CONFLICT(user_id) DO UPDATE SET chat_id=excluded.chat_id, name=excluded.name",
                    (new_uid, row["chat_id"], row["name"], row["linked_at"]),
                )
            counts["telegram_links"] = 1

        # push_subscriptions
        rows = [dict(r) for r in src.execute("SELECT * FROM push_subscriptions WHERE user_id = ?", (old_uid,))]
        with dst:
            dst.executemany(
                "INSERT OR IGNORE INTO push_subscriptions (user_id, endpoint, p256dh, auth, user_agent, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                [(new_uid, r["endpoint"], r["p256dh"], r["auth"], r["user_agent"], r["created_at"]) for r in rows],
            )
        counts["push_subscriptions"] = len(rows)

        # Optional tables from v3.1 (shadowing_clips, dict_cache)
        if _table_exists(src, "shadowing_clips"):
            rows = [dict(r) for r in src.execute("SELECT * FROM shadowing_clips WHERE user_id = ?", (old_uid,))]
            existing_keys = {
                (r["title"], r["youtube_id"], r["created_at"])
                for r in dst.execute("SELECT title, youtube_id, created_at FROM shadowing_clips WHERE user_id = ?",
                                     (new_uid,))
            }
            to_add = [r for r in rows if (r["title"], r["youtube_id"], r["created_at"]) not in existing_keys]
            if to_add:
                with dst:
                    dst.executemany(
                        """INSERT INTO shadowing_clips
                           (user_id, source_type, youtube_id, url, title, channel, level, accent, topic,
                            segments_json, has_vi, created_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        [(new_uid, r["source_type"], r["youtube_id"], r["url"], r["title"], r["channel"],
                          r["level"], r["accent"], r["topic"], r["segments_json"], r["has_vi"], r["created_at"])
                         for r in to_add],
                    )
            counts["shadowing_clips"] = len(to_add)

        if _table_exists(src, "dict_cache"):
            rows = [dict(r) for r in src.execute("SELECT * FROM dict_cache")]
            with dst:
                dst.executemany(
                    "INSERT OR IGNORE INTO dict_cache (word, payload_json, fetched_at) VALUES (?, ?, ?)",
                    [(r["word"], r["payload_json"], r["fetched_at"]) for r in rows],
                )
            counts["dict_cache"] = len(rows)

        if source_data_dir:
            src_anki = os.path.join(source_data_dir, "users", str(old_uid), "anki")
            dst_anki = os.path.join(config.USERS_DIR, str(new_uid), "anki")
            if os.path.isdir(src_anki) and not os.path.exists(os.path.join(dst_anki, "collection.anki2")):
                os.makedirs(os.path.dirname(dst_anki), exist_ok=True)
                shutil.copytree(src_anki, dst_anki, dirs_exist_ok=True)
                print(f"Copied Anki folder {src_anki} -> {dst_anki}")
            elif os.path.exists(os.path.join(dst_anki, "collection.anki2")):
                print(f"Skipped Anki copy: {dst_anki} already has collection.anki2")

            if copy_keys:
                os.makedirs(config.DATA_DIR, exist_ok=True)
                for key_name in ("secret_key", "vapid_private.pem"):
                    s_key = os.path.join(source_data_dir, key_name)
                    d_key = os.path.join(config.DATA_DIR, key_name)
                    if os.path.isfile(s_key) and (key_name == "secret_key" or not os.path.isfile(d_key)):
                        shutil.copy2(s_key, d_key)
                        os.chmod(d_key, 0o600)
                        print(f"Copied key {key_name} (mode 0600)")

        tz = zoneinfo.ZoneInfo(src_user["timezone"] or config.DEFAULT_TIMEZONE)
        today = datetime.datetime.now(tz).date()
        state = streak.compute(streak.habit_days(dst, new_uid), today)
        print("Imported counts:", ", ".join(f"{k}={v}" for k, v in counts.items()))
        print(f"Computed streak (non-Anki check): current={state['current']} longest={state['longest']} "
              f"freezes={state['freezes']} perfect={state['perfectCount']}")
        return {"user_id": new_uid, "counts": counts, "streak": state}
    finally:
        src.close()
        dst.close()


def import_apkg_cli(config, username, apkg_path, new_per_day=10):
    """Import an .apkg file directly into a user's Anki collection."""
    from .anki_pool import AccountStore
    from .anki_service import AnkiService

    if not os.path.isfile(apkg_path):
        sys.exit(f".apkg file not found: {apkg_path}")
    os.makedirs(config.DATA_DIR, exist_ok=True)
    db.migrate(config.DATABASE)
    conn = db.connect(config.DATABASE)
    try:
        user = users.find_by_username(conn, username)
        if user is None:
            sys.exit(f"No user {username!r}.")
        anki_dir = os.path.join(config.USERS_DIR, str(user["id"]), "anki")
        svc = AnkiService(anki_dir, AccountStore(config.DATABASE, user["id"]))
        try:
            res = svc.import_apkg(apkg_path, new_per_day=new_per_day)
        finally:
            svc.close()
    finally:
        conn.close()
    print(f"Imported into {username!r}: added={res['added']} updated={res['updated']} "
          f"duplicate={res['duplicate']} found={res['found']}")
    for d in res["decks"]:
        print(f"  Deck: {d['name']} ({d['cards']} cards, {max(0, min(int(new_per_day), 200))} new/day)")
    return res


def load_env_file(path=os.path.expanduser("~/.config/ielts-hub/hub.env")):
    """Read the service's settings file, so CLI commands use the same database and URL.

    Accepts both `KEY=value` (systemd EnvironmentFile style) and `export KEY="value"`.
    Variables already set in the environment win.
    """
    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                if key.startswith("export "):
                    key = key[7:].strip()
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                    value = value[1:-1]
                elif " #" in value:
                    value = value.split(" #", 1)[0].rstrip()
                if key:
                    os.environ.setdefault(key, value)
    except FileNotFoundError:
        pass


def main(argv=None):
    load_env_file(os.environ.get("HUB_ENV_FILE", os.path.expanduser("~/.config/ielts-hub/hub.env")))
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="python -m hub", description="IELTS Hub")
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("serve")
    p = sub.add_parser("create-admin")
    p.add_argument("username")
    p.add_argument("--link", action="store_true")
    p = sub.add_parser("invite")
    p.add_argument("note", nargs="?", default="")
    p = sub.add_parser("reset-link")
    p.add_argument("username")
    p = sub.add_parser("import-legacy")
    p.add_argument("username")
    p.add_argument("--shadowing-db", required=True)
    p.add_argument("--anki-dir")
    p.add_argument("--ankiweb-json")
    p.add_argument("--telegram-env")
    p = sub.add_parser("import-from-hub")
    p.add_argument("--source-db", required=True)
    p.add_argument("--username", required=True)
    p.add_argument("--source-data-dir")
    p.add_argument("--copy-keys", action="store_true")
    p = sub.add_parser("import-apkg")
    p.add_argument("--username", required=True)
    p.add_argument("--apkg", required=True)
    p.add_argument("--new-per-day", type=int, default=10)
    args = parser.parse_args(argv)

    if args.cmd in (None, "serve"):
        return serve(Config())
    config = Config(START_WORKERS=False)
    if args.cmd == "create-admin":
        create_admin(config, args.username, args.link)
    elif args.cmd == "invite":
        make_link(config, "invite", note=args.note)
    elif args.cmd == "reset-link":
        make_link(config, "reset", username=args.username)
    elif args.cmd == "import-legacy":
        import_legacy(config, args.username, args.shadowing_db, args.anki_dir, args.ankiweb_json, args.telegram_env)
    elif args.cmd == "import-from-hub":
        import_from_hub(config, args.source_db, args.username, args.source_data_dir, args.copy_keys)
    elif args.cmd == "import-apkg":
        import_apkg_cli(config, args.username, args.apkg, args.new_per_day)


if __name__ == "__main__":
    main()
