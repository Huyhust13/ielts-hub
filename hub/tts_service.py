"""Cached British-English examiner TTS via edge-tts (zero API cost).

Saves MP3 files under `cache_dir` keyed by SHA-256 of voice+text and prunes
oldest files if the cache grows past MAX_CACHE_BYTES (100 MB on Pi microSD).
"""
import asyncio
import hashlib
import os
import threading

MAX_CACHE_BYTES = 100 * 1024 * 1024
MAX_TEXT_LEN = 1000
_lock = threading.Lock()


class TTSError(Exception):
    """Raised when edge-tts cannot synthesize audio (frontend falls back to SpeechSynthesis)."""


def _prune_cache(cache_dir, max_bytes=MAX_CACHE_BYTES):
    entries = []
    total = 0
    try:
        for name in os.listdir(cache_dir):
            if not name.endswith(".mp3"):
                continue
            path = os.path.join(cache_dir, name)
            try:
                st = os.stat(path)
                entries.append((st.st_mtime, st.st_size, path))
                total += st.st_size
            except OSError:
                continue
    except OSError:
        return
    if total <= max_bytes:
        return
    entries.sort()  # oldest first
    for _mtime, size, path in entries:
        if total <= max_bytes:
            break
        try:
            os.remove(path)
            total -= size
        except OSError:
            continue


async def _run_edge_tts(text, voice, out_path):
    import edge_tts
    comm = edge_tts.Communicate(text, voice)
    await comm.save(out_path)


def synthesize_cached(text, cache_dir, voice="en-GB-SoniaNeural"):
    clean = " ".join(str(text or "").split()).strip()
    if not clean:
        raise TTSError("Text is empty.")
    clean = clean[:MAX_TEXT_LEN]
    os.makedirs(cache_dir, exist_ok=True)
    key = hashlib.sha256(f"{voice}:{clean}".encode("utf-8")).hexdigest()[:24]
    target = os.path.join(cache_dir, f"{key}.mp3")
    if os.path.isfile(target) and os.path.getsize(target) > 512:
        try:
            os.utime(target, None)
        except OSError:
            pass
        return target

    tmp_path = target + ".tmp"
    with _lock:
        if os.path.isfile(target) and os.path.getsize(target) > 512:
            return target
        try:
            asyncio.run(_run_edge_tts(clean, voice, tmp_path))
            if not os.path.isfile(tmp_path) or os.path.getsize(tmp_path) < 256:
                raise TTSError("edge-tts returned empty audio.")
            os.replace(tmp_path, target)
            _prune_cache(cache_dir)
            return target
        except TTSError:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
            raise
        except Exception as e:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
            raise TTSError(f"TTS failed: {e}") from e
