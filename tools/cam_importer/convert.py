#!/usr/bin/env python3
"""Local GPU converter for Cambridge IELTS 15-19 Listening audio -> IELTS Hub pack.

Runs entirely locally on the user's NVIDIA GPU (zero API quota):
- Discovers audio tracks across Cam 15-19 (folders, .zip, .rar via 7z).
- Transcribes with faster-whisper (medium.en, int8_float16, VAD + no prev-text conditioning).
- Splits word-timestamped output into dictation-friendly sentences with audio padding.
- Tags IELTS boilerplate instructions (`isMeta: true`) and filters known silence hallucinations.
- Copies or transcodes audio as .mp3 (100% iOS Safari PWA compatible).
- Outputs `data/ielts-pack/camXX/tY_pZ.{mp3,json}` and `data/ielts-pack/index.json`.

Usage:
  tools/cam_importer/.venv/bin/python tools/cam_importer/convert.py \\
      --cam-dir /home/huy/Documents/CAM \\
      --out-dir /home/huy/Code/04_Personal/ielts-hub/data/ielts-pack \\
      --books 15 16 17 18 19
"""
from __future__ import annotations

import argparse
import ctypes
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path


def _bootstrap_cuda_libs():
    """Ensure pip-installed nvidia-cublas-cu12 / nvidia-cudnn-cu12 are discoverable."""
    site_pkgs = []
    for p in sys.path:
        if "site-packages" in p and os.path.isdir(p):
            site_pkgs.append(p)
    lib_dirs = []
    for sp in site_pkgs:
        for pattern in ("nvidia/cublas/lib", "nvidia/cudnn/lib", "nvidia/cuda_runtime/lib"):
            d = os.path.join(sp, pattern)
            if os.path.isdir(d):
                lib_dirs.append(d)
    if not lib_dirs:
        return
    # Preload shared libraries so ctranslate2 finds them even without re-exec.
    current = os.environ.get("LD_LIBRARY_PATH", "")
    missing = [d for d in lib_dirs if d not in current.split(":")]
    if missing:
        os.environ["LD_LIBRARY_PATH"] = ":".join(missing + ([current] if current else []))
    for d in lib_dirs:
        for so_pat in ("libcublasLt.so*", "libcublas.so*", "libcudnn*.so*"):
            for so in sorted(glob.glob(os.path.join(d, so_pat))):
                if so.endswith(".so") or re.search(r"\.so\.\d+$", so):
                    try:
                        ctypes.CDLL(so, mode=ctypes.RTLD_GLOBAL)
                    except OSError:
                        pass


_bootstrap_cuda_libs()

try:
    import av  # noqa: E402
    import ctranslate2  # noqa: E402
    import numpy as np  # noqa: E402
    from faster_whisper import BatchedInferencePipeline, WhisperModel  # noqa: E402
except ImportError:
    av = ctranslate2 = np = BatchedInferencePipeline = WhisperModel = None  # allow importing parsers without ML deps

ABBREVS = {
    "mr.", "mrs.", "ms.", "dr.", "prof.", "st.", "ave.", "rd.", "vs.",
    "e.g.", "i.e.", "etc.", "a.m.", "p.m.", "no.", "vol.", "approx.",
    "jan.", "feb.", "mar.", "apr.", "jun.", "jul.", "aug.", "sep.", "sept.", "oct.", "nov.", "dec.",
}
SPLIT_CONJ = {"and", "but", "so", "because", "which", "that", "while", "when", "although", "where", "however"}

META_PATTERNS = [
    re.compile(p, re.IGNORECASE) for p in [
        r"published by cambridge",
        r"this recording is copyright",
        r"cambridge university press",
        r"this is the ielts listening test",
        r"you will hear a number of different recordings",
        r"all the recordings will be played once only",
        r"there will be time for you to read the instructions",
        r"at the end of the test,? you will be given (?:10|ten) minutes to transfer",
        r"transfer your answers to an answer sheet",
        r"the test is in four parts",
        r"now turn to (?:part|section)\s*(?:\d|one|two|three|four)",
        r"^(?:part|section)\s*(?:\d|one|two|three|four)\.\s+you will hear",
        r"^(?:part|section)\s*(?:\d|one|two|three|four)\.?$",
        r"^test\s*(?:\d|one|two|three|four)[\.,\s]*(?:part|section)?\s*(?:\d|one|two|three|four)?\.?$",
        r"^first,? you have some time to look at questions",
        r"^now listen (?:carefully )?and answer questions",
        r"^before you hear the rest of (?:the|this)",
        r"you have some time to look at questions\s+\d+",
        r"end of (?:part|section)\s*(?:\d|one|two|three|four)",
        r"you now have (?:half a minute|one minute|30 seconds|two minutes) to check your answers",
        r"that is the end of the listening test",
        r"in the ielts test you would now have",
        r"to check your answers to (?:part|section)",
        r"you now have some time to check your answers",
    ]
]

HALLUCINATION_EXACT = {
    "thanks for watching",
    "thank you for watching",
    "please subscribe",
    "like and subscribe",
    "subtitles by the amara.org community",
    "transcribed by",
    "thanks for listening",
}


def clean_topic(raw: str) -> str:
    s = re.sub(r"\s+", " ", raw.replace("_", " ")).strip(" -_.")
    return s[:120]


def find_cam15(cam_dir: Path, _tmp: Path) -> list[dict]:
    folder = cam_dir / "Cam 15" / "cambridge_ielts_15_audio"
    items = []
    if not folder.is_dir():
        return items
    for mp3 in sorted(folder.glob("*.mp3")):
        m = re.search(r"Test\s*0*(\d+)\s*Part\s*0*(\d+)", mp3.stem, re.IGNORECASE)
        if m:
            items.append({"book": 15, "test": int(m.group(1)), "part": int(m.group(2)),
                          "src": mp3, "topic": ""})
    return items


def find_cam16(cam_dir: Path, tmp: Path) -> list[dict]:
    cam16_dir = cam_dir / "CAM 16"
    items = []
    # Check for any pre-extracted MP3 files first
    if cam16_dir.is_dir():
        for mp3 in sorted(cam16_dir.rglob("*.mp3")):
            m = re.search(r"Test\s*0*(\d+)\s*Part\s*0*(\d+)", mp3.stem, re.IGNORECASE)
            if m:
                items.append({"book": 16, "test": int(m.group(1)), "part": int(m.group(2)),
                              "src": mp3, "topic": ""})
        if items:
            return items

    rar = cam16_dir / "AUDIO_CAM 16.rar"
    if not rar.is_file():
        return []
    dest = tmp / "cam16"
    dest.mkdir(parents=True, exist_ok=True)
    extracted = False
    try:
        from unrar.cffi import rarfile
        print(f"Extracting {rar} via unrar-cffi...")
        rf = rarfile.RarFile(str(rar))
        for member in rf.namelist():
            if not member.lower().endswith(".mp3"):
                continue
            target = dest / Path(member.replace("\\", "/")).name
            target.write_bytes(rf.read(member))
        extracted = True
    except ImportError:
        print(f"unrar-cffi not installed; falling back to 7z for {rar}...")
    if not extracted:
        subprocess.run(["7z", "x", "-y", f"-o{dest}", str(rar)], check=True, stdout=subprocess.DEVNULL)
    for mp3 in sorted(dest.rglob("*.mp3")):
        m = re.search(r"Test\s*0*(\d+)\s*Part\s*0*(\d+)", mp3.stem, re.IGNORECASE)
        if m:
            items.append({"book": 16, "test": int(m.group(1)), "part": int(m.group(2)),
                          "src": mp3, "topic": ""})
    return items


def find_cam17(cam_dir: Path, tmp: Path) -> list[dict]:
    zpath = cam_dir / "CAM 17" / "Audio cambridge 17.zip"
    if not zpath.is_file():
        return []
    dest = tmp / "cam17"
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zpath) as zf:
        zf.extractall(dest)
    items = []
    for mp3 in sorted(dest.rglob("*.mp3")):
        m = re.search(r"t(\d+)_audio(\d+)", mp3.stem, re.IGNORECASE)
        if m:
            items.append({"book": 17, "test": int(m.group(1)), "part": int(m.group(2)),
                          "src": mp3, "topic": ""})
    return items


def find_cam18(cam_dir: Path, _tmp: Path) -> list[dict]:
    folder = cam_dir / "Cam 18" / "AUDIO"
    if not folder.is_dir():
        return []
    items = []
    for mp3 in sorted(folder.rglob("*.mp3")):
        # Note: in Cam 18 filenames, "section1..4" denotes Test 1..4
        m = re.search(r"section\s*(\d+)[\s\-]+part\s*(\d+)", mp3.stem, re.IGNORECASE)
        if m:
            items.append({"book": 18, "test": int(m.group(1)), "part": int(m.group(2)),
                          "src": mp3, "topic": ""})
    return items


def find_cam19(cam_dir: Path, tmp: Path) -> list[dict]:
    folder = cam_dir / "JOY ENGLISH 19"
    if not folder.is_dir():
        return []
    items = []
    for zpath in sorted(folder.glob("TEST *.zip")):
        tm = re.search(r"TEST\s*(\d+)", zpath.name, re.IGNORECASE)
        if not tm:
            continue
        test_num = int(tm.group(1))
        dest = tmp / f"cam19_t{test_num}"
        dest.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zpath) as zf:
            for member in zf.namelist():
                if not member.lower().endswith(".mp3"):
                    continue
                target = dest / Path(member).name
                with zf.open(member) as src_f, open(target, "wb") as out_f:
                    shutil.copyfileobj(src_f, out_f)
                pm = re.match(r"P(\d+)\s*[-_\s]*(.*)$", target.stem, re.IGNORECASE)
                if pm:
                    items.append({
                        "book": 19,
                        "test": test_num,
                        "part": int(pm.group(1)),
                        "src": target,
                        "topic": clean_topic(pm.group(2)),
                    })
    return items


def _is_junk_entry(name: str) -> bool:
    norm = name.replace("\\", "/")
    if "__MACOSX" in norm.split("/"):
        return True
    base = norm.rsplit("/", 1)[-1]
    return base.startswith("._")


def cd_track_to_test_part(cd: int, track: int) -> tuple[int, int] | None:
    """Map CD1/CD2 Track 1..8 -> (test 1..4, part 1..4)."""
    if cd not in (1, 2) or not (1 <= track <= 8):
        return None
    test_num = (cd - 1) * 2 + (1 if track <= 4 else 2)
    part_num = ((track - 1) % 4) + 1
    return test_num, part_num


def parse_cam_member(book: int, member_path: str) -> tuple[int, int] | None:
    """Return (test, part) for an archive entry path of Cam 7..14, or None to skip."""
    if _is_junk_entry(member_path):
        return None
    norm = member_path.replace("\\", "/")
    if not norm.lower().endswith(".mp3"):
        return None
    stem = Path(norm).stem

    if book == 7:
        m = re.search(r"CD\s*([12])/.*?(?:AudioTrack|Track)\s*0*([1-8])$", norm[:-4], re.IGNORECASE)
        return cd_track_to_test_part(int(m.group(1)), int(m.group(2))) if m else None
    if book == 8:
        m = re.search(r"CD\s*([12])/.*?Track\s*0*([1-8])$", norm[:-4], re.IGNORECASE)
        return cd_track_to_test_part(int(m.group(1)), int(m.group(2))) if m else None
    if book == 9:
        m = re.search(r"Test\s*0*([1-4])\s*[,_\-\s]+\s*Part\s*0*([1-4])", stem, re.IGNORECASE)
        return (int(m.group(1)), int(m.group(2))) if m else None
    if book == 10:
        m = re.search(r"Test\s*0*([1-4])\s*Section\s*0*([1-4])", stem, re.IGNORECASE)
        return (int(m.group(1)), int(m.group(2))) if m else None
    if book == 11:
        m = re.search(r"Test\s*0*([1-4])[_\s]+Section\s*0*([1-4])", stem, re.IGNORECASE)
        return (int(m.group(1)), int(m.group(2))) if m else None
    if book == 12:
        # In Cam 12 Academic archive, files are numbered Test 5..8 -> Test 1..4
        m = re.search(r"Test\s*0*([5-8])\s*Section\s*0*([1-4])", stem, re.IGNORECASE)
        if m:
            return (int(m.group(1)) - 4, int(m.group(2)))
        m = re.search(r"Test\s*0*([1-4])\s*Section\s*0*([1-4])", stem, re.IGNORECASE)
        return (int(m.group(1)), int(m.group(2))) if m else None
    if book == 13:
        m = re.search(r"CD\s*([12])\s*Track[_\s]*0*([1-8])", stem, re.IGNORECASE)
        return cd_track_to_test_part(int(m.group(1)), int(m.group(2))) if m else None
    if book == 14:
        m = re.search(r"C14\s*T\s*0*([1-4])\s*S\s*0*([1-4])", stem, re.IGNORECASE)
        return (int(m.group(1)), int(m.group(2))) if m else None
    return None


def _stream_zip_member(zf: zipfile.ZipFile, member: str, out_path: Path):
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zf.open(member) as src, open(out_path, "wb") as dst:
        while True:
            chunk = src.read(4 * 1024 * 1024)
            if not chunk:
                break
            dst.write(chunk)


def _extract_archive_mp3s(book: int, archive_path: Path, dest: Path) -> list[dict]:
    """Extract & deduplicate MP3s from a .zip or .rar for Cam 7..14."""
    seen: dict[tuple[int, int], dict] = {}
    dest.mkdir(parents=True, exist_ok=True)
    if archive_path.suffix.lower() == ".zip":
        with zipfile.ZipFile(archive_path) as zf:
            for member in sorted(zf.namelist()):
                tp = parse_cam_member(book, member)
                if not tp or tp in seen:
                    continue
                target = dest / f"t{tp[0]}_p{tp[1]}.mp3"
                _stream_zip_member(zf, member, target)
                seen[tp] = {"book": book, "test": tp[0], "part": tp[1], "src": target, "topic": ""}
        return [seen[k] for k in sorted(seen)]

    from unrar.cffi import rarfile
    rf = rarfile.RarFile(str(archive_path))
    # Prefer nested subdir entries over flat duplicates cleanly via sorted order
    for member in sorted(rf.namelist()):
        tp = parse_cam_member(book, member)
        if not tp or tp in seen:
            continue
        target = dest / f"t{tp[0]}_p{tp[1]}.mp3"
        target.write_bytes(rf.read(member))
        seen[tp] = {"book": book, "test": tp[0], "part": tp[1], "src": target, "topic": ""}
    return [seen[k] for k in sorted(seen)]


def find_cam7_14_books(cam_dir: Path, tmp: Path, books: list[int]) -> list[dict]:
    """Extract requested books from BỘ ĐỀ CAMBRIDGE IELTS 7_14.zip (nested RAR/ZIP)."""
    want = [b for b in sorted(set(books)) if 7 <= b <= 14]
    if not want:
        return []
    zip_path = cam_dir / "BỘ ĐỀ CAMBRIDGE IELTS 7_14.zip"
    if not zip_path.is_file():
        print(f"WARN: {zip_path} not found, skipping Cam 7-14.")
        return []

    from unrar.cffi import rarfile
    items: list[dict] = []
    bundle_tmp = tmp / "cam7_14"
    bundle_tmp.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zip_path) as zf:
        if 14 in want:
            m14 = [n for n in zf.namelist() if "14.rar" in n.lower()]
            if m14:
                rar14 = bundle_tmp / "cam14.rar"
                print(f"Unpacking {m14[0]}...")
                _stream_zip_member(zf, m14[0], rar14)
                found14 = _extract_archive_mp3s(14, rar14, bundle_tmp / "book14")
                print(f"Cam 14: found {len(found14)} audio tracks")
                items.extend(found14)
                rar14.unlink(missing_ok=True)

        want_7_13 = [b for b in want if 7 <= b <= 13]
        if want_7_13:
            m713 = [n for n in zf.namelist() if "7-13.rar" in n.lower()]
            if m713:
                rar713 = bundle_tmp / "cam7_13.rar"
                print(f"Unpacking {m713[0]}...")
                _stream_zip_member(zf, m713[0], rar713)
                rf_outer = rarfile.RarFile(str(rar713))
                outer_names = rf_outer.namelist()
                for b in want_7_13:
                    pat = re.compile(rf"Cam\s*{b}\.(?:rar|zip)$", re.IGNORECASE)
                    matches = [n for n in outer_names if pat.search(n.replace("\\", "/"))]
                    if not matches:
                        print(f"WARN: Cam {b} archive not found inside 7-13.rar")
                        continue
                    inner_name = matches[0]
                    inner_ext = Path(inner_name).suffix.lower()
                    inner_path = bundle_tmp / f"cam{b}{inner_ext}"
                    inner_path.write_bytes(rf_outer.read(inner_name))

                    # Cam 11 is triple-nested (Cam 11.rar -> Cambridge IELTS 11.rar)
                    if b == 11:
                        rf11 = rarfile.RarFile(str(inner_path))
                        sub_rars = [n for n in rf11.namelist() if n.lower().endswith(".rar")]
                        if sub_rars:
                            sub_path = bundle_tmp / "cam11_inner.rar"
                            sub_path.write_bytes(rf11.read(sub_rars[0]))
                            inner_path.unlink(missing_ok=True)
                            inner_path = sub_path

                    found_b = _extract_archive_mp3s(b, inner_path, bundle_tmp / f"book{b:02d}")
                    print(f"Cam {b}: found {len(found_b)} audio tracks")
                    items.extend(found_b)
                    inner_path.unlink(missing_ok=True)
                rar713.unlink(missing_ok=True)
    return items


FINDERS = {15: find_cam15, 16: find_cam16, 17: find_cam17, 18: find_cam18, 19: find_cam19}


def audio_duration(path: Path) -> float:
    with av.open(str(path)) as container:
        if container.duration is not None:
            return round(float(container.duration) / av.time_base, 2)
        stream = next((s for s in container.streams if s.type == "audio"), None)
        if stream and stream.duration and stream.time_base:
            return round(float(stream.duration * stream.time_base), 2)
    return 0.0


def _can_encode_mp3() -> bool:
    try:
        return "libmp3lame" in av.codecs_available or "mp3" in av.codec.Codec("mp3", "w").name
    except Exception:
        return False


CAN_ENCODE_MP3 = _can_encode_mp3()


def export_mp3(src: Path, dst: Path, compress: bool = True):
    """Copy or transcode to mono 64kbps MP3 for iOS Safari PWA compatibility."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if compress and CAN_ENCODE_MP3:
        tmp_out = dst.with_suffix(".tmp.mp3")
        try:
            in_c = av.open(str(src))
            in_s = in_c.streams.audio[0]
            out_c = av.open(str(tmp_out), mode="w", format="mp3")
            out_s = out_c.add_stream("libmp3lame", rate=24000)
            out_s.layout = "mono"
            out_s.bit_rate = 64000
            resampler = av.AudioResampler(format="s16p", layout="mono", rate=24000)
            for frame in in_c.decode(in_s):
                frame.pts = None
                for rframe in resampler.resample(frame):
                    for packet in out_s.encode(rframe):
                        out_c.mux(packet)
            for packet in out_s.encode(None):
                out_c.mux(packet)
            out_c.close()
            in_c.close()
            if tmp_out.stat().st_size > 10_000:
                tmp_out.replace(dst)
                return True
        except Exception as e:
            print(f"  WARN: mp3 transcode failed ({e}), falling back to copy")
        finally:
            if tmp_out.exists():
                tmp_out.unlink()
    shutil.copy2(src, dst)
    return False


def is_hallucination(text: str) -> bool:
    norm = re.sub(r"[^a-z0-9\s]", "", text.lower()).strip()
    if not norm:
        return True
    if norm in HALLUCINATION_EXACT:
        return True
    if norm == "thank you" or norm == "thanks":
        return False  # real dialogue often says "Thank you."
    return False


def is_meta_segment(text: str) -> bool:
    s = re.sub(r"\s+", " ", text).strip()
    return any(p.search(s) for p in META_PATTERNS)


def _ends_sentence(word: str) -> bool:
    w = word.strip()
    if not w:
        return False
    low = w.lower().rstrip('"\')]}')
    if low in ABBREVS:
        return False
    # Ignore initials like "A." or decimals like "4.95"
    if re.fullmatch(r"[a-z]\.", low):
        return False
    stripped = w.rstrip('"\')]}')
    return stripped.endswith((".", "?", "!"))


def _normalize_hyphen_words(ch: list[dict]) -> list[dict]:
    """Merge Whisper hyphen artifacts like ['right', '-hand'] -> ['right-hand']."""
    out: list[dict] = []
    for tok in ch:
        w = tok["w"]
        if out and w.startswith("-") and len(w) > 1 and re.search(r"[A-Za-z0-9]$", out[-1]["w"]):
            out[-1] = {"w": out[-1]["w"] + w, "s": out[-1]["s"], "e": tok["e"]}
        else:
            out.append(tok)
    return out


def build_dictation_segments(words: list[dict], duration: float) -> list[dict]:
    """Group word-timestamped tokens into clean, padded dictation sentences."""
    if not words:
        return []
    chunks: list[list[dict]] = []
    cur: list[dict] = []
    max_words = 22

    def flush():
        nonlocal cur
        if cur:
            chunks.append(cur)
            cur = []

    for i, tok in enumerate(words):
        if cur:
            gap = tok["s"] - cur[-1]["e"]
            prev_word = cur[-1]["w"]
            # Silence gap boundary
            if gap >= 0.85 and len(cur) >= 4:
                flush()
            # Terminal punctuation boundary
            elif _ends_sentence(prev_word) and len(cur) >= 3:
                flush()
            # Hard length cap: split cleanly at last comma/semicolon or conjunction
            elif len(cur) >= max_words:
                split_idx = None
                for j in range(len(cur) - 3, 7, -1):
                    w_prev = cur[j - 1]["w"].rstrip('"\')]}')
                    if w_prev.endswith((",", ";", ":", "—", "-")):
                        split_idx = j
                        break
                if split_idx is None:
                    for j in range(len(cur) - 3, 8, -1):
                        w_clean = re.sub(r"[^a-z]", "", cur[j]["w"].lower())
                        if w_clean in SPLIT_CONJ:
                            split_idx = j
                            break
                if split_idx is not None:
                    chunks.append(cur[:split_idx])
                    cur = cur[split_idx:]
                else:
                    flush()
        cur.append(tok)
    flush()

    # Merge tiny orphan fragments (1-2 words with no terminal meta meaning)
    merged: list[list[dict]] = []
    for ch in chunks:
        txt = " ".join(w["w"] for w in ch).strip()
        if is_hallucination(txt):
            continue
        if merged and len(ch) <= 2 and (ch[0]["s"] - merged[-1][-1]["e"]) < 0.7 and len(merged[-1]) <= 20:
            merged[-1].extend(ch)
        else:
            merged.append(ch)

    segments = []
    for idx, ch in enumerate(merged):
        ch = _normalize_hyphen_words(ch)
        text = re.sub(r"\s+", " ", " ".join(w["w"] for w in ch)).strip()
        text = re.sub(r"([A-Za-z])\s+-([A-Za-z])", r"\1-\2", text)
        if not text or is_hallucination(text):
            continue
        # Remove isolated whisper silence artifact "Thank you." if preceded & followed by >3s silence
        start = max(0.0, round(ch[0]["s"] - 0.12, 2))
        end = round(ch[-1]["e"] + 0.18, 2)
        if duration > 0:
            end = min(round(duration, 2), end)
        if end <= start:
            end = round(start + 0.4, 2)
        # Do not overlap too deeply with next segment's start
        if idx + 1 < len(merged):
            next_start = max(0.0, round(merged[idx + 1][0]["s"] - 0.08, 2))
            if end > next_start and next_start > start + 0.2:
                end = next_start
        segments.append({
            "id": len(segments),
            "start": start,
            "end": end,
            "text": text,
            "isMeta": is_meta_segment(text),
            "words": [{"w": w["w"], "s": round(w["s"], 2), "e": round(w["e"], 2)} for w in ch],
        })
    return segments


def decode_16k_mono(path: Path) -> np.ndarray:
    """Decode audio to 16kHz mono float32 numpy array via PyAV (avoids faster-whisper metadata_errors bug)."""
    resampler = av.AudioResampler(format="flt", layout="mono", rate=16000)
    chunks = []
    with av.open(str(path), mode="r") as container:
        audio_stream = next(s for s in container.streams if s.type == "audio")
        for frame in container.decode(audio_stream):
            for rframe in resampler.resample(frame):
                chunks.append(rframe.to_ndarray().reshape(-1))
        for rframe in resampler.resample(None):
            chunks.append(rframe.to_ndarray().reshape(-1))
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks).astype(np.float32, copy=False)


def transcribe_track(model: WhisperModel, pipeline: BatchedInferencePipeline | None,
                     src: Path, duration: float, batch_size: int = 8) -> list[dict]:
    audio_arr = decode_16k_mono(src)
    kwargs = dict(
        language="en",
        beam_size=5,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 500},
        word_timestamps=True,
        condition_on_previous_text=False,
    )
    segs_list = None
    if pipeline is not None and batch_size > 0:
        for bs in (batch_size, 4):
            if bs > batch_size:
                continue
            try:
                segs_iter, _info = pipeline.transcribe(audio_arr, batch_size=bs, **kwargs)
                segs_list = list(segs_iter)
                break
            except RuntimeError as e:
                if "out of memory" in str(e).lower() or "cuda" in str(e).lower():
                    print(f"    WARN: batched transcribe (bs={bs}) failed ({e}); retrying smaller/unbatched")
                    continue
                raise
    if segs_list is None:
        segs_iter, _info = model.transcribe(audio_arr, **kwargs)
        segs_list = list(segs_iter)
    words: list[dict] = []
    for seg in segs_list:
        if is_hallucination(seg.text):
            continue
        if seg.words:
            for w in seg.words:
                txt = (w.word or "").strip()
                if not txt:
                    continue
                words.append({"w": txt, "s": float(w.start), "e": float(w.end)})
        else:
            raw_words = seg.text.split()
            if not raw_words:
                continue
            step = max(0.05, (seg.end - seg.start) / len(raw_words))
            for k, txt in enumerate(raw_words):
                s = float(seg.start) + k * step
                words.append({"w": txt, "s": s, "e": s + step})
    return build_dictation_segments(words, duration)


def rebuild_index(out_dir: Path, books: list[int], missing_notes: dict[str, str]):
    # Merge requested books with any existing camXX folders in out_dir (and existing index notes)
    all_books = set(books)
    for d in out_dir.glob("cam[0-9][0-9]"):
        if d.is_dir():
            try:
                all_books.add(int(d.name[3:]))
            except ValueError:
                pass
    idx_path = out_dir / "index.json"
    existing_reasons: dict[str, str] = {}
    if idx_path.is_file():
        try:
            old_idx = json.loads(idx_path.read_text(encoding="utf-8"))
            for bobj in old_idx.get("books", []):
                all_books.add(int(bobj["book"]))
                for tobj in bobj.get("tests", []):
                    for pobj in tobj.get("parts", []):
                        if pobj.get("missing") and pobj.get("reason"):
                            existing_reasons[pobj["id"]] = pobj["reason"]
        except Exception:
            pass
    merged_reasons = {**existing_reasons, **missing_notes}

    book_entries = []
    total_tracks = 0
    total_segments = 0
    for b in sorted(all_books):
        bdir = out_dir / f"cam{b:02d}"
        tests_map: dict[int, list[dict]] = {}
        for t in range(1, 5):
            parts = []
            for p in range(1, 5):
                tid = f"cam{b:02d}_t{t}_p{p}"
                jp = bdir / f"t{t}_p{p}.json"
                mp = bdir / f"t{t}_p{p}.mp3"
                if jp.is_file() and mp.is_file():
                    data = json.loads(jp.read_text(encoding="utf-8"))
                    total_tracks += 1
                    total_segments += data.get("practiceSegmentCount", data.get("segmentCount", 0))
                    parts.append({
                        "id": tid,
                        "part": p,
                        "title": data["title"],
                        "topic": data.get("topic", ""),
                        "duration": data.get("duration", 0),
                        "segmentCount": data.get("segmentCount", 0),
                        "practiceSegmentCount": data.get("practiceSegmentCount", 0),
                        "missing": False,
                    })
                else:
                    parts.append({
                        "id": tid,
                        "part": p,
                        "title": f"Cam {b} · Test {t} · Part {p}",
                        "topic": "",
                        "duration": 0,
                        "segmentCount": 0,
                        "practiceSegmentCount": 0,
                        "missing": True,
                        "reason": merged_reasons.get(tid, "Audio file not found in source archive"),
                    })
            tests_map[t] = parts
        book_entries.append({
            "book": b,
            "title": f"Cambridge IELTS {b}",
            "tests": [{"test": t, "title": f"Test {t}", "parts": tests_map[t]} for t in range(1, 5)],
        })

    index = {
        "version": 1,
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "totalTracks": total_tracks,
        "totalPracticeSegments": total_segments,
        "books": book_entries,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_idx = out_dir / "index.json.tmp"
    tmp_idx.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_idx.replace(idx_path)
    return index


def main():
    ap = argparse.ArgumentParser(description="Convert Cambridge IELTS 7-19 audio to IELTS Hub pack")
    ap.add_argument("--cam-dir", required=True, help="Path to /home/huy/Documents/CAM")
    ap.add_argument("--out-dir", required=True, help="Output ielts-pack directory")
    ap.add_argument("--books", type=int, nargs="+", default=[15, 16, 17, 18, 19])
    ap.add_argument("--model", default="medium.en", help="Whisper model (medium.en or small.en)")
    ap.add_argument("--device", default="cuda", choices=["cuda", "cpu"])
    ap.add_argument("--compute-type", default="", help="Override compute type")
    ap.add_argument("--limit", type=int, default=0, help="Process at most N tracks (canary test)")
    ap.add_argument("--batch-size", type=int, default=8, help="BatchedInferencePipeline batch size (0 disables)")
    ap.add_argument("--no-compress", action="store_true", help="Copy original MP3 without re-encoding")
    ap.add_argument("--force", action="store_true", help="Re-process existing tracks")
    ap.add_argument("--dry-run", action="store_true", help="Discover tracks only without loading Whisper")
    args = ap.parse_args()

    cam_dir = Path(args.cam_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    device = args.device
    if not args.dry_run:
        if device == "cuda" and ctranslate2.get_cuda_device_count() == 0:
            print("WARN: CUDA device not detected, falling back to CPU.")
            device = "cpu"
        compute_type = args.compute_type or ("int8_float16" if device == "cuda" else "int8")
        print(f"Using Whisper model={args.model} device={device} compute_type={compute_type} mp3_encode={CAN_ENCODE_MP3}")
    else:
        compute_type = ""

    with tempfile.TemporaryDirectory(prefix="cam_import_") as tmp_str:
        tmp = Path(tmp_str)
        discovered: list[dict] = []
        if any(7 <= b <= 14 for b in args.books):
            discovered.extend(find_cam7_14_books(cam_dir, tmp, args.books))
        for b in args.books:
            if 7 <= b <= 14:
                continue
            finder = FINDERS.get(b)
            if not finder:
                print(f"WARN: No finder implemented for Cam {b}, skipping.")
                continue
            found = finder(cam_dir, tmp)
            print(f"Cam {b}: found {len(found)} audio tracks")
            discovered.extend(found)

        # Deduplicate cleanly by (book, test, part)
        deduped: dict[tuple[int, int, int], dict] = {}
        for item in discovered:
            key = (item["book"], item["test"], item["part"])
            if key not in deduped:
                deduped[key] = item
        discovered = [deduped[k] for k in sorted(deduped)]

        # Track missing expected slots
        present_ids = {f"cam{x['book']:02d}_t{x['test']}_p{x['part']}" for x in discovered}
        missing_notes = {}
        for b in args.books:
            for t in range(1, 5):
                for p in range(1, 5):
                    tid = f"cam{b:02d}_t{t}_p{p}"
                    if tid not in present_ids:
                        missing_notes[tid] = "Missing from source archive"
                        print(f"  MISSING: {tid}")

        if args.dry_run:
            counts: dict[int, int] = {}
            for item in discovered:
                counts[item["book"]] = counts.get(item["book"], 0) + 1
            print(f"DRY RUN SUMMARY: {len(discovered)} total tracks across {len(counts)} books:")
            for b in sorted(counts):
                print(f"  Cam {b}: {counts[b]}/16")
            return

        todo = []
        for item in discovered:
            b, t, p = item["book"], item["test"], item["part"]
            jp = out_dir / f"cam{b:02d}" / f"t{t}_p{p}.json"
            mp = out_dir / f"cam{b:02d}" / f"t{t}_p{p}.mp3"
            if not args.force and jp.is_file() and mp.is_file():
                continue
            todo.append(item)

        if args.limit > 0:
            todo = todo[:args.limit]

        print(f"Tracks to convert: {len(todo)} (already done: {len(discovered) - len(todo) if args.limit == 0 else 'partial'})")
        if todo:
            t0 = time.time()
            model = WhisperModel(args.model, device=device, compute_type=compute_type)
            pipeline = BatchedInferencePipeline(model=model) if args.batch_size > 0 else None
            print(f"Loaded model in {time.time() - t0:.1f}s (batch_size={args.batch_size})")

            prev_book = None
            for i, item in enumerate(todo, start=1):
                b, t, p = item["book"], item["test"], item["part"]
                if prev_book is not None and b != prev_book:
                    idx = rebuild_index(out_dir, args.books, missing_notes)
                    print(f"  [index refreshed after Cam {prev_book}: {idx['totalTracks']} total tracks]", flush=True)
                prev_book = b
                tid = f"cam{b:02d}_t{t}_p{p}"
                bdir = out_dir / f"cam{b:02d}"
                mp = bdir / f"t{t}_p{p}.mp3"
                jp = bdir / f"t{t}_p{p}.json"
                st = time.time()
                print(f"[{i}/{len(todo)}] {tid} ({item['topic'] or item['src'].name})...", flush=True)
                export_mp3(item["src"], mp, compress=not args.no_compress)
                dur = audio_duration(mp)
                segments = transcribe_track(model, pipeline, mp, dur, batch_size=args.batch_size)
                practice_count = sum(1 for s in segments if not s["isMeta"])
                payload = {
                    "id": tid,
                    "book": b,
                    "test": t,
                    "part": p,
                    "title": f"Cam {b} · Test {t} · Part {p}",
                    "topic": item["topic"],
                    "duration": dur,
                    "audioFile": f"cam{b:02d}/t{t}_p{p}.mp3",
                    "segmentCount": len(segments),
                    "practiceSegmentCount": practice_count,
                    "segments": segments,
                }
                jp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
                elapsed = time.time() - st
                sz_mb = mp.stat().st_size / (1024 * 1024)
                print(f"    done in {elapsed:.1f}s | dur={dur:.0f}s | segs={len(segments)} ({practice_count} practice) | {sz_mb:.2f} MB", flush=True)

        idx = rebuild_index(out_dir, args.books, missing_notes)
        print(f"INDEX UPDATED: {idx['totalTracks']} tracks, {idx['totalPracticeSegments']} practice segments -> {out_dir / 'index.json'}")


if __name__ == "__main__":
    main()
