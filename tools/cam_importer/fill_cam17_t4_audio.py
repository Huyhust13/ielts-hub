#!/usr/bin/env python3
"""Synthesize the 3 missing Cam 17 Test 4 audio tracks (Part 2, 3, 4) from the official
Audioscript pages in Cambridge 17.pdf (pages 107-111), using:
  1. Gemini Vision (`gemini-3.5-flash-lite`) to extract clean speaker turns
  2. `edge-tts` British voices (en-GB-SoniaNeural & en-GB-RyanNeural)
  3. PyAV (`av`) to encode mono 64kbps MP3 matching existing pack files
  4. `faster-whisper` (`medium.en` on GPU) to generate word-level Dictation JSONs

Every generated track is clearly flagged with `"aiAudio": true`!
Never prints API key values.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import fitz

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import fill_missing_keys as fmk  # reuse load_gemini_config + call_gemini_json

PACK_DIR = Path("/home/huy/Code/04_Personal/ielts-hub/data/ielts-pack")
PDF_PATH = Path("/home/huy/Documents/CAM/CAM 17/Cambridge 17.pdf")
APP_PYTHON = Path("/home/huy/Code/04_Personal/ielts-hub/.venv/bin/python")
GPU_PYTHON = Path("/home/huy/Code/04_Personal/ielts-hub/tools/cam_importer/.venv/bin/python")

VOICES = {
    "NARRATOR": "en-GB-SoniaNeural",
    "WOMAN": "en-GB-SoniaNeural",
    "SPEAKER": "en-GB-SoniaNeural",
    "JEANNE": "en-GB-SoniaNeural",
    "THOMAS": "en-GB-RyanNeural",
    "MAN": "en-GB-RyanNeural",
    "LECTURER": "en-GB-RyanNeural",
}


def render_script_pages(tmp: Path) -> list[Path]:
    doc = fitz.open(str(PDF_PATH))
    imgs = []
    # Pages 107..111 (1-based) -> 0-based indices 106..110
    for pno in range(106, 111):
        out = tmp / f"c17_p{pno+1}.jpg"
        pix = doc[pno].get_pixmap(dpi=155, colorspace=fitz.csRGB)
        pix.save(str(out), jpg_quality=85)
        imgs.append(out)
    doc.close()
    print(f"Rendered {len(imgs)} Cam 17 Test 4 audioscript pages.", flush=True)
    return imgs


def extract_turns(imgs: list[Path], api_key: str, model: str) -> dict:
    # Part 2 is on pages 107-108 (imgs 0..2), Part 3 on pages 108-110 (imgs 1..3), Part 4 on pages 110-111 (imgs 3..4)
    tasks = [
        (2, "Part 2 (Portland hotel staff retention monologue — starts with 'A year ago, The Portland recognised...' or right after PART 2)", imgs[0:3]),
        (3, "Part 3 (Dialogue between JEANNE and THOMAS about sporting/educational topics — starts right after PART 3)", imgs[1:4]),
        (4, "Part 4 (Lecture about maple syrup — starts right after PART 4)", imgs[3:5]),
    ]
    out = {}
    for part, desc, part_imgs in tasks:
        prompt = (
            f"Extract the FULL verbatim Cambridge IELTS 17 Test 4 Listening {desc} from these audioscript images.\n"
            "Ignore Chinese watermarks and Q11/Q21/Q31 margin markers (do NOT read 'Q11' aloud).\n"
            "Return ONLY a valid JSON object:\n"
            '{"topic": "short topic title", "turns": [{"speaker": "SPEAKER|JEANNE|THOMAS|LECTURER", "text": "..."}]}\n'
            "Keep each turn cleanly spaced in natural English sentences (1 to 4 sentences per turn for smooth TTS pacing)."
        )
        res = fmk.call_gemini_json(api_key, model, prompt, images=part_imgs)
        turns = []
        for t in (res.get("turns") or []):
            if not isinstance(t, dict):
                continue
            txt = re.sub(r"\s+", " ", str(t.get("text") or "")).strip()
            txt = re.sub(r"\bQ\d{1,2}\b", "", txt).strip()
            if txt:
                sp = str(t.get("speaker") or "SPEAKER").strip().upper()
                turns.append({"speaker": sp, "text": txt})
        out[part] = {"topic": str(res.get("topic") or f"Test 4 Part {part}").strip(), "turns": turns}
        total_w = sum(len(t["text"].split()) for t in turns)
        print(f"  Part {part}: {len(turns)} turns, {total_w} words | topic={out[part]['topic']}", flush=True)
        time.sleep(1.5)
    return out


def synth_and_encode(parts_data: dict, tmp: Path):
    """Synthesize each turn via app venv edge-tts, then stitch + encode mono 64kbps MP3 via PyAV."""
    turns_json = tmp / "turns.json"
    turns_json.write_text(json.dumps(parts_data, ensure_ascii=False), encoding="utf-8")

    # Subprocess using app venv (has edge-tts)
    tts_script = f"""
import asyncio, json, os
from pathlib import Path
import edge_tts

VOICES = {json.dumps(VOICES)}
data = json.loads(Path({str(turns_json)!r}).read_text())
out_root = Path({str(tmp / 'tts')!r})
out_root.mkdir(parents=True, exist_ok=True)

async def main():
    for part_str, info in data.items():
        pdir = out_root / f"p{{part_str}}"
        pdir.mkdir(exist_ok=True)
        for i, turn in enumerate(info["turns"]):
            sp = turn["speaker"].upper()
            voice = VOICES.get(sp, "en-GB-RyanNeural" if part_str == "4" else "en-GB-SoniaNeural")
            out_file = pdir / f"{{i:03d}}.mp3"
            comm = edge_tts.Communicate(turn["text"], voice=voice, rate="-4%")
            await comm.save(str(out_file))
        print(f"TTS done for Part {{part_str}}: {{len(info['turns'])}} clips", flush=True)

asyncio.run(main())
"""
    subprocess.run([str(APP_PYTHON), "-c", tts_script], check=True)

    # Concatenate into mono 16kHz PCM float32 & encode 64kbps MP3 using PyAV (inside cam_importer venv)
    import av
    import numpy as np

    sr = 24000
    gap = np.zeros(int(sr * 0.40), dtype=np.float32)

    def decode_mono(path: Path) -> np.ndarray:
        chunks = []
        with av.open(str(path)) as container:
            resampler = av.AudioResampler(format="fltp", layout="mono", rate=sr)
            for frame in container.decode(audio=0):
                for rf in resampler.resample(frame):
                    chunks.append(rf.to_ndarray()[0])
            for rf in resampler.resample(None):
                chunks.append(rf.to_ndarray()[0])
        return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)

    out_dir = PACK_DIR / "cam17"
    out_dir.mkdir(parents=True, exist_ok=True)
    durations = {}

    for part in (2, 3, 4):
        pdir = tmp / "tts" / f"p{part}"
        clips = sorted(pdir.glob("*.mp3"))
        if not clips:
            raise RuntimeError(f"No TTS clips generated for Part {part}")
        wavs = []
        for idx, cp in enumerate(clips):
            if idx > 0:
                wavs.append(gap)
            wavs.append(decode_mono(cp))
        full = np.concatenate(wavs)
        dur = len(full) / float(sr)
        durations[part] = dur
        out_mp3 = out_dir / f"t4_p{part}.mp3"

        with av.open(str(out_mp3), mode="w") as out_c:
            stream = out_c.add_stream("mp3", rate=sr)
            stream.bit_rate = 64000
            stream.layout = "mono"
            frame_size = 1152
            for start in range(0, len(full), frame_size):
                chunk = full[start:start + frame_size]
                if len(chunk) < frame_size:
                    chunk = np.pad(chunk, (0, frame_size - len(chunk)))
                af = av.AudioFrame.from_ndarray(chunk[np.newaxis, :], format="fltp", layout="mono")
                af.sample_rate = sr
                for pkt in stream.encode(af):
                    out_c.mux(pkt)
            for pkt in stream.encode():
                out_c.mux(pkt)
        print(f"Wrote {out_mp3.name}: {dur:.1f}s ({out_mp3.stat().st_size // 1024} KB)", flush=True)
    return durations


def transcribe_with_whisper(parts_data: dict, durations: dict):
    """Run GPU faster-whisper on the 3 new MP3s so Dictation Studio gets exact word timestamps."""
    import av
    import numpy as np
    from faster_whisper import WhisperModel, BatchedInferencePipeline

    def decode_16k(path: Path) -> np.ndarray:
        chunks = []
        with av.open(str(path)) as container:
            resampler = av.AudioResampler(format="fltp", layout="mono", rate=16000)
            for frame in container.decode(audio=0):
                for rf in resampler.resample(frame):
                    chunks.append(rf.to_ndarray()[0])
            for rf in resampler.resample(None):
                chunks.append(rf.to_ndarray()[0])
        return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)

    model = WhisperModel("medium.en", device="cuda", compute_type="int8_float16")
    pipeline = BatchedInferencePipeline(model=model)

    out_dir = PACK_DIR / "cam17"
    meta_updates = {}
    for part in (2, 3, 4):
        mp3 = out_dir / f"t4_p{part}.mp3"
        audio_arr = decode_16k(mp3)
        segs_raw, info = pipeline.transcribe(audio_arr, batch_size=8, word_timestamps=True, vad_filter=True)
        segs = []
        for idx, s in enumerate(segs_raw):
            txt = (s.text or "").strip()
            if not txt:
                continue
            words = [{"w": w.word.strip(), "s": round(w.start, 2), "e": round(w.end, 2)} for w in (s.words or []) if w.word.strip()]
            segs.append({
                "id": idx,
                "start": round(s.start, 2),
                "end": round(s.end, 2),
                "text": txt,
                "isMeta": False,
                "words": words,
            })
        track_id = f"cam17_t4_p{part}"
        track_obj = {
            "id": track_id,
            "book": 17,
            "test": 4,
            "part": part,
            "title": f"Cam 17 · Test 4 · Part {part}",
            "topic": parts_data[part]["topic"],
            "duration": round(durations[part], 2),
            "audioFile": f"cam17/t4_p{part}.mp3",
            "aiAudio": True,
            "segmentCount": len(segs),
            "practiceSegmentCount": len(segs),
            "segments": segs,
        }
        (out_dir / f"t4_p{part}.json").write_text(json.dumps(track_obj, ensure_ascii=False, indent=2), encoding="utf-8")
        meta_updates[part] = track_obj
        print(f"Transcribed {track_id}: {len(segs)} segments", flush=True)

    # Update main data/ielts-pack/index.json
    idx_path = PACK_DIR / "index.json"
    idx = json.loads(idx_path.read_text(encoding="utf-8"))
    for b in idx.get("books", []):
        if int(b["book"]) == 17:
            for t in b.get("tests", []):
                if int(t["test"]) == 4:
                    new_parts = []
                    for p in t.get("parts", []):
                        pn = int(p["part"])
                        if pn in meta_updates:
                            u = meta_updates[pn]
                            new_parts.append({
                                "id": u["id"],
                                "part": pn,
                                "title": u["title"],
                                "topic": u["topic"],
                                "duration": u["duration"],
                                "segmentCount": u["segmentCount"],
                                "practiceSegmentCount": u["practiceSegmentCount"],
                                "missing": False,
                                "aiAudio": True,
                            })
                        else:
                            new_parts.append(p)
                    t["parts"] = new_parts
    # Recompute totals cleanly
    total_tracks = 0
    total_practice = 0
    for b in idx.get("books", []):
        for t in b.get("tests", []):
            for p in t.get("parts", []):
                if not p.get("missing"):
                    total_tracks += 1
                    total_practice += int(p.get("practiceSegmentCount") or 0)
    idx["totalTracks"] = total_tracks
    idx["totalPracticeSegments"] = total_practice
    idx_path.write_text(json.dumps(idx, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Updated index.json: totalTracks={total_tracks}, totalPracticeSegments={total_practice}", flush=True)

    # Update listening_exam/cam17/t4.json and listening_exam/index.json
    ex_t4_path = PACK_DIR / "listening_exam" / "cam17" / "t4.json"
    ex_t4 = json.loads(ex_t4_path.read_text(encoding="utf-8"))
    for p in ex_t4.get("parts", []):
        if int(p["part"]) in (2, 3, 4):
            p["hasAudio"] = True
            p["aiAudio"] = True
    ex_t4["audioComplete"] = True
    ex_t4["aiAudioParts"] = [2, 3, 4]
    ex_t4_path.write_text(json.dumps(ex_t4, ensure_ascii=False, indent=2), encoding="utf-8")

    fmk.rebuild_indexes()


def main():
    api_key, model = fmk.load_gemini_config()
    print(f"Using Gemini model: {model}", flush=True)
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        imgs = render_script_pages(tmp)
        parts_data = extract_turns(imgs, api_key, model)
        durations = synth_and_encode(parts_data, tmp)
        transcribe_with_whisper(parts_data, durations)
    print("\nCAM 17 TEST 4 P2-4 AUDIO COMPLETE!", flush=True)


if __name__ == "__main__":
    main()
