"""Settings, read once from the environment at start-up.

Everything has a default that works for local development (`python -m hub`), so a
fresh checkout runs without any configuration. Production values come from the
systemd unit and ~/.config/english-hub/hub.env (see deploy/install-hub.sh).
"""
import os
import secrets

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _bool(name, default):
    value = os.environ.get(name)
    return default if value is None else value.strip().lower() in ("1", "true", "yes", "on")


def _secret_key(data_dir):
    """SECRET_KEY from the environment, else a random one kept in the data folder."""
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    path = os.path.join(data_dir, "secret_key")
    try:
        with open(path) as f:
            return f.read().strip()
    except FileNotFoundError:
        key = secrets.token_urlsafe(48)
        os.makedirs(data_dir, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(key)
        return key


class Config:
    def __init__(self, **overrides):
        data_dir = overrides.pop("DATA_DIR", None) or os.path.expanduser(
            os.environ.get("DATA_DIR", os.path.join(BASE_DIR, "data")))
        self.DATA_DIR = data_dir
        self.DATABASE = os.path.join(data_dir, "hub.db")
        self.USERS_DIR = os.path.join(data_dir, "users")          # per-user Anki collections
        self.IELTS_PACK_DIR = overrides.pop("IELTS_PACK_DIR", None) or os.path.expanduser(
            os.environ.get("IELTS_PACK_DIR", os.path.join(data_dir, "ielts-pack")))
        self.WEB_DIR = os.path.join(BASE_DIR, "web")
        self.ICONS_DIR = os.path.join(BASE_DIR, "icons")

        self.HOST = os.environ.get("HOST", "127.0.0.1")
        self.PORT = int(os.environ.get("PORT", "8090"))
        # The address people open; used in reminder links and as the allowed Origin.
        self.PUBLIC_URL = os.environ.get("PUBLIC_URL", f"http://localhost:{self.PORT}").rstrip("/")

        self.SECRET_KEY = None  # filled in below unless overridden (tests)
        self.SESSION_COOKIE_NAME = "hub_session"
        self.SESSION_COOKIE_HTTPONLY = True
        self.SESSION_COOKIE_SAMESITE = "Lax"
        self.SESSION_COOKIE_SECURE = self.PUBLIC_URL.startswith("https://")
        self.PERMANENT_SESSION_LIFETIME = 90 * 24 * 3600   # stay logged in for 90 days
        self.MAX_CONTENT_LENGTH = 50 * 1024 * 1024  # 50 MB for Part 2 audio and .apkg imports

        # Phase 2: AI Speaking Coach (optional free-tier keys; offline mode works without them)
        self.TTS_CACHE_DIR = os.path.join(data_dir, "tts-cache")
        self.TTS_VOICE = os.environ.get("TTS_VOICE", "en-GB-SoniaNeural").strip() or "en-GB-SoniaNeural"
        self.GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
        self.GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
        self.GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
        self.GROQ_WHISPER_MODEL = os.environ.get("GROQ_WHISPER_MODEL", "whisper-large-v3-turbo").strip() or "whisper-large-v3-turbo"
        self.GROQ_LLM_MODEL = os.environ.get("GROQ_LLM_MODEL", "openai/gpt-oss-20b").strip() or "openai/gpt-oss-20b"
        self.OLLAMA_URL = os.environ.get("OLLAMA_URL", "").strip().rstrip("/")
        self.OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:7b").strip() or "qwen2.5:7b"

        self.TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
        self.DEFAULT_TIMEZONE = os.environ.get("DEFAULT_TIMEZONE", "Asia/Ho_Chi_Minh")

        # Background threads: Anki sync, reminders, Telegram bot. Off in tests.
        self.START_WORKERS = _bool("START_WORKERS", True)
        self.ANKI_ENABLED = _bool("ANKI_ENABLED", True)

        for key, value in overrides.items():
            setattr(self, key, value)
        if not self.SECRET_KEY:
            self.SECRET_KEY = _secret_key(self.DATA_DIR)
