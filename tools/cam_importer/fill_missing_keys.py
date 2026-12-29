#!/usr/bin/env python3
"""Fill all missing Cambridge Listening & Reading answer keys using Gemini Vision + web-verified Cam 15 keys.

Every answer filled or verified by AI is recorded in `obj["aiKeys"]` so the UI
marks it clearly with an `AI` badge (and users can manually override ✓/✗).

Never prints API key values.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

PACK_DIR = Path("/home/huy/Code/04_Personal/ielts-hub/data/ielts-pack")
ENV_PATH = Path(os.path.expanduser("~/.config/ielts-hub/hub.env"))

# Web-verified official Cambridge IELTS 15 Listening answers (cross-checked with local audio/transcripts below)
CAM15_SEED = {
    1: {
        "1": "Jamieson", "2": "afternoon", "3": "communication", "4": "week", "5": "10 / ten",
        "6": "suit", "7": "passport", "8": "personality", "9": "feedback", "10": "time",
        "11": "A", "12": "B", "13": "A", "14": "C", "15": "river",
        "16": "1422", "17": "top", "18": "pass", "19": "steam", "20": "capital",
        "21": "G", "22": "F", "23": "A", "24": "E", "25": "B",
        "26": "C", "27": "C", "28": "A", "29": "B / D", "30": "B / D",
        "31": "shelter", "32": "oil", "33": "roads", "34": "insects", "35": "grass / grasses",
        "36": "water", "37": "soil", "38": "dry", "39": "simple", "40": "nest / nests",
    },
    2: {
        "1": "Eustatis", "2": "review", "3": "dance", "4": "Chat", "5": "healthy",
        "6": "posters", "7": "wood", "8": "lake", "9": "insects", "10": "blog",
        "11": "C", "12": "A", "13": "B", "14": "C", "15": "E",
        "16": "C", "17": "B", "18": "A", "19": "G", "20": "D",
        "21": "B / D", "22": "B / D", "23": "B / C", "24": "B / C", "25": "G",
        "26": "B", "27": "D", "28": "C", "29": "H", "30": "F",
        "31": "irrigation", "32": "women", "33": "wire / wires", "34": "seed / seeds", "35": "posts",
        "36": "transport", "37": "preservation", "38": "fish / fishes", "39": "bees", "40": "design",
    },
    3: {
        "1": "furniture", "2": "meetings", "3": "diary", "4": "detail / details", "5": "1 year / one year / a year",
        "6": "deliveries", "7": "tidy", "8": "team", "9": "heavy", "10": "customer",
        "11": "B", "12": "A", "13": "C", "14": "B", "15": "C",
        "16": "B", "17": "B / D", "18": "B / D", "19": "A / E", "20": "A / E",
        "21": "page", "22": "size", "23": "graphic / graphics", "24": "structure", "25": "purpose",
        "26": "assumption / assumptions", "27": "A", "28": "C", "29": "C", "30": "B",
        "31": "mud", "32": "clay", "33": "metal", "34": "hair", "35": "bath / baths",
        "36": "disease / diseases", "37": "perfume", "38": "salt", "39": "science", "40": "tax",
    },
    4: {
        "1": "journalist", "2": "shopping", "3": "Staunfirth", "4": "return", "5": "23.70",
        "6": "online", "7": "delay", "8": "information", "9": "platform(s)", "10": "parking",
        "11": "D", "12": "C", "13": "G", "14": "H", "15": "A",
        "16": "E", "17": "A / D", "18": "A / D", "19": "A / C", "20": "A / C",
        "21": "B", "22": "A", "23": "B", "24": "A", "25": "A",
        "26": "A", "27": "B", "28": "B", "29": "A", "30": "C",
        "31": "wealth", "32": "technology", "33": "power", "34": "textile(s)", "35": "machines",
        "36": "newspapers", "37": "local", "38": "lighting", "39": "windows", "40": "advertising",
    },
}


def load_gemini_config():
    cfg = {}
    if ENV_PATH.is_file():
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            k = k.strip()
            if k.startswith("export "):
                k = k[7:].strip()
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                v = v[1:-1]
            elif " #" in v:
                v = v.split(" #", 1)[0].rstrip()
            cfg[k] = v
    key = os.environ.get("GEMINI_API_KEY") or cfg.get("GEMINI_API_KEY", "")
    model = os.environ.get("GEMINI_MODEL") or cfg.get("GEMINI_MODEL", "gemini-3.5-flash-lite") or "gemini-3.5-flash-lite"
    if not key:
        raise SystemExit("GEMINI_API_KEY not found in env or ~/.config/ielts-hub/hub.env")
    return key, model


def call_gemini_json(api_key: str, model: str, prompt: str, images: list[Path] | None = None, retries: int = 4):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    parts = [{"text": prompt}]
    for img in (images or []):
        mime = "image/png" if img.suffix.lower() == ".png" else "image/jpeg"
        parts.append({
            "inline_data": {
                "mime_type": mime,
                "data": base64.b64encode(img.read_bytes()).decode("ascii"),
            }
        })
    payload = {
        "contents": [{"parts": parts}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
    }
    data = json.dumps(payload).encode("utf-8")
    last_err = None
    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                obj = json.loads(resp.read().decode("utf-8"))
            raw = obj["candidates"][0]["content"]["parts"][0]["text"].strip()
            if raw.startswith("```"):
                raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
                raw = re.sub(r"\s*```$", "", raw)
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                raise ValueError("Gemini JSON root is not object")
            return parsed
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", errors="replace")[:200]
            except Exception:
                pass
            last_err = f"HTTP {e.code}: {body}"
            if e.code in (429, 500, 502, 503, 504):
                wait = 3.0 * (attempt + 1)
                print(f"    Retry in {wait:.0f}s ({last_err[:80]})", flush=True)
                time.sleep(wait)
                continue
            raise RuntimeError(last_err) from e
        except Exception as e:
            last_err = str(e)
            time.sleep(2.0 * (attempt + 1))
    raise RuntimeError(f"Gemini failed after {retries} retries: {last_err}")


def clean_val(v) -> str:
    s = re.sub(r"\s+", " ", str(v or "")).strip()
    if len(s) > 60:
        return ""
    return s


def fill_from_key_image(section: str, books: tuple[int, ...], api_key: str, model: str):
    """Fill missing Q1..40 answers from each test's official printed tY_key.jpg using Gemini Vision."""
    print(f"\n=== FILLING {section.upper()} KEYS FROM OFFICIAL KEY IMAGES ===", flush=True)
    total_added = 0
    for b in books:
        bdir = PACK_DIR / section / f"cam{b:02d}"
        if not bdir.is_dir():
            continue
        for tj in sorted(bdir.glob("t[1-4].json")):
            obj = json.loads(tj.read_text(encoding="utf-8"))
            answers = dict(obj.get("answers") or {})
            missing = [q for q in range(1, 41) if str(q) not in answers or not str(answers[str(q)]).strip()]
            if not missing:
                print(f"  {obj['id']}: already 40/40", flush=True)
                continue
            key_fn = obj.get("keyImage", "")
            key_img = bdir / key_fn if key_fn else None
            if not key_img or not key_img.is_file():
                print(f"  {obj['id']}: missing {len(missing)} but no keyImage", flush=True)
                continue

            miss_str = ", ".join(str(q) for q in missing)
            prompt = (
                f"Read this official Cambridge IELTS {section.replace('_', ' ')} Answer Key image VERY carefully.\n"
                f"Return ONLY a JSON object with the exact printed official answers for these question numbers: [{miss_str}].\n"
                "Rules:\n"
                '- Keys MUST be question number strings like "19", "21".\n'
                '- If two questions are paired "IN EITHER ORDER" (e.g. "21 & 22 IN EITHER ORDER: B, E"), '
                'return "B / E" for BOTH keys ("21": "B / E", "22": "B / E").\n'
                "- Preserve optional words in parentheses like (the) or string(s), and alternatives with ' / '.\n"
                "- Uppercase single option letters (A-J) and TRUE/FALSE/NOT GIVEN/YES/NO.\n"
                "- Lowercase Roman numerals (i, ii, iii, iv, v, vi, vii, viii, ix, x, xi, xii).\n"
                "- Return ONLY the JSON object, no extra text."
            )
            res = call_gemini_json(api_key, model, prompt, images=[key_img])
            ai_keys = set(str(x) for x in (obj.get("aiKeys") or []))
            added_here = {}
            for q in missing:
                qs = str(q)
                val = clean_val(res.get(qs, ""))
                if val:
                    answers[qs] = val
                    ai_keys.add(qs)
                    added_here[qs] = val
                    total_added += 1

            # Sort answers 1..40 cleanly
            obj["answers"] = {str(q): answers[str(q)] for q in range(1, 41) if str(q) in answers}
            obj["answerCount"] = len(obj["answers"])
            obj["hasAnswerKey"] = obj["answerCount"] > 0
            obj["aiKeys"] = sorted(ai_keys, key=lambda x: int(x) if x.isdigit() else 999)
            tj.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
            still_miss = [q for q in range(1, 41) if str(q) not in obj["answers"]]
            print(f"  {obj['id']}: +{len(added_here)} -> {obj['answerCount']}/40 | added={added_here} | still={still_miss}", flush=True)
            time.sleep(1.0)
    print(f"Total added for {section}: {total_added}", flush=True)


def fill_cam15_listening(api_key: str, model: str):
    """Seed web-verified Cam 15 Listening keys & cross-check every part against local audio transcript + question pages."""
    print("\n=== FILLING & AI-VERIFYING CAM 15 LISTENING (160 keys) ===", flush=True)
    bdir = PACK_DIR / "listening_exam" / "cam15"
    for tnum in (1, 2, 3, 4):
        tj = bdir / f"t{tnum}.json"
        obj = json.loads(tj.read_text(encoding="utf-8"))
        answers = dict(CAM15_SEED[tnum])
        changes = {}

        for p_obj in obj["parts"]:
            part = int(p_obj["part"])
            qs_start, qs_end = int(p_obj["qStart"]), int(p_obj["qEnd"])
            part_seed = {str(q): answers[str(q)] for q in range(qs_start, qs_end + 1)}

            # Load local Whisper transcript for this part
            tr_path = PACK_DIR / "cam15" / f"t{tnum}_p{part}.json"
            tr_text = ""
            if tr_path.is_file():
                tr_data = json.loads(tr_path.read_text(encoding="utf-8"))
                tr_text = " ".join(
                    s["text"] for s in tr_data.get("segments", []) if not s.get("isMeta")
                )[:3800]

            pg_imgs = [bdir / fn for fn in p_obj.get("pages", []) if (bdir / fn).is_file()]
            prompt = (
                f"Verify the candidate answer key for Cambridge IELTS 15 Test {tnum} Listening Part {part} "
                f"(Questions {qs_start}-{qs_end}) against the attached question page image(s) and audio transcript.\n\n"
                f"CANDIDATE KEY:\n{json.dumps(part_seed, ensure_ascii=False)}\n\n"
                f"AUDIO TRANSCRIPT (Whisper):\n{tr_text}\n\n"
                "Rules:\n"
                "- Return ONLY a JSON object with keys for EVERY question "
                f'"{qs_start}" through "{qs_end}".\n'
                "- Only change an answer from the candidate key if the question page AND transcript clearly show "
                "a wrong letter/word/number/spelling (e.g. 'IN EITHER ORDER' pairs should be 'A / D' for both slots).\n"
                "- Keep simple official format (no explanations, <= 40 chars per value).\n"
            )
            try:
                res = call_gemini_json(api_key, model, prompt, images=pg_imgs[:2])
                for q in range(qs_start, qs_end + 1):
                    qs = str(q)
                    cand = clean_val(res.get(qs, ""))
                    if cand and cand.lower() != answers[qs].lower():
                        changes[qs] = (answers[qs], cand)
                        answers[qs] = cand
            except Exception as e:
                print(f"    cam15_t{tnum}_p{part} verify warning: {e}", flush=True)
            time.sleep(1.0)

        obj["answers"] = {str(q): answers[str(q)] for q in range(1, 41)}
        obj["answerCount"] = 40
        obj["hasAnswerKey"] = True
        obj["keySource"] = "web+ai"
        obj["aiKeys"] = [str(q) for q in range(1, 41)]
        tj.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  cam15_t{tnum}: 40/40 (all marked AI) | AI changes={changes}", flush=True)


def rebuild_indexes():
    # listening_exam/index.json
    l_base = PACK_DIR / "listening_exam"
    books_out = []
    total_tests = 0
    for bdir in sorted(l_base.glob("cam[0-9][0-9]")):
        book = int(bdir.name[3:])
        tests_meta = []
        scanned = False
        for tj in sorted(bdir.glob("t[1-4].json")):
            obj = json.loads(tj.read_text(encoding="utf-8"))
            scanned = bool(obj.get("isScanned"))
            tests_meta.append({
                "id": obj["id"],
                "book": obj["book"],
                "test": obj["test"],
                "title": obj["title"],
                "isScanned": scanned,
                "audioComplete": bool(obj.get("audioComplete")),
                "hasAnswerKey": bool(obj.get("hasAnswerKey")),
                "answerCount": int(obj.get("answerCount", 0)),
                "aiKeyCount": len(obj.get("aiKeys") or []),
                "aiAudioParts": list(obj.get("aiAudioParts") or []),
                "partCounts": [len(p.get("pages", [])) for p in obj.get("parts", [])],
            })
        if tests_meta:
            total_tests += len(tests_meta)
            books_out.append({"book": book, "title": f"Cambridge IELTS {book}", "isScanned": scanned, "tests": tests_meta})
    (l_base / "index.json").write_text(json.dumps({
        "version": 1, "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "totalTests": total_tests, "books": books_out,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nRebuilt listening_exam/index.json ({total_tests} tests).", flush=True)

    # reading/index.json
    r_base = PACK_DIR / "reading"
    r_books = []
    r_total = 0
    for bdir in sorted(r_base.glob("cam[0-9][0-9]")):
        book = int(bdir.name[3:])
        t_meta = []
        scanned = False
        for tj in sorted(bdir.glob("t[1-4].json")):
            obj = json.loads(tj.read_text(encoding="utf-8"))
            scanned = bool(obj.get("isScanned"))
            t_meta.append({
                "id": obj["id"],
                "book": obj["book"],
                "test": obj["test"],
                "title": obj["title"],
                "isScanned": scanned,
                "hasText": any(p.get("hasText") for p in obj.get("passages", [])),
                "hasStructured": any(bool(p.get("structured")) for p in obj.get("passages", [])),
                "hasAnswerKey": bool(obj.get("hasAnswerKey")),
                "answerCount": int(obj.get("answerCount", 0)),
                "aiKeyCount": len(obj.get("aiKeys") or []),
                "passages": [
                    {
                        "id": p["id"], "part": p["part"], "title": p.get("title", ""),
                        "qStart": p["qStart"], "qEnd": p["qEnd"],
                        "hasText": bool(p.get("hasText")), "pageCount": len(p.get("pages", [])),
                    }
                    for p in obj.get("passages", [])
                ],
            })
        if t_meta:
            r_total += len(t_meta)
            r_books.append({"book": book, "title": f"Cambridge IELTS {book}", "isScanned": scanned, "tests": t_meta})
    (r_base / "index.json").write_text(json.dumps({
        "version": 1, "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "totalTests": r_total, "books": r_books,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Rebuilt reading/index.json ({r_total} tests).", flush=True)


def fill_reading_from_pages(books: tuple[int, ...], api_key: str, model: str):
    """For Reading tests with NO official answer key image (e.g. Cam 15), solve Q1..40 from the actual passage+question pages using Gemini Vision and mark all AI-checked."""
    print("\n=== FILLING READING KEYS FROM QUESTION PAGES (NO KEY IMAGE) ===", flush=True)
    r_base = PACK_DIR / "reading"
    for b in books:
        bdir = r_base / f"cam{b:02d}"
        if not bdir.is_dir():
            continue
        for tj in sorted(bdir.glob("t[1-4].json")):
            obj = json.loads(tj.read_text(encoding="utf-8"))
            answers = dict(obj.get("answers") or {})
            missing = [q for q in range(1, 41) if str(q) not in answers or not str(answers[str(q)]).strip()]
            if not missing:
                continue
            key_fn = obj.get("keyImage", "")
            if key_fn and (bdir / key_fn).is_file():
                continue  # handled by fill_from_key_image

            ai_keys = set(str(x) for x in (obj.get("aiKeys") or []))
            added = 0
            for p_obj in obj.get("passages", []):
                qs, qe = int(p_obj["qStart"]), int(p_obj["qEnd"])
                p_miss = [q for q in range(qs, qe + 1) if str(q) not in answers or not str(answers[str(q)]).strip()]
                if not p_miss:
                    continue
                pg_imgs = [bdir / fn for fn in p_obj.get("pages", []) if (bdir / fn).is_file()]
                if not pg_imgs:
                    continue
                miss_str = ", ".join(str(q) for q in p_miss)
                prompt = (
                    f"You are an expert Cambridge IELTS Academic Reading examiner.\n"
                    f"Solve Questions {qs}-{qe} for {obj['title']} Passage {p_obj['part']} "
                    f"from the attached passage & question page images.\n"
                    f"Return ONLY a JSON object with exact answers for these question numbers: [{miss_str}].\n"
                    "Rules:\n"
                    '- Keys MUST be question number strings like "1", "14".\n'
                    "- Follow the word limit printed on the question sheet strictly.\n"
                    "- Use exact Cambridge formats: TRUE/FALSE/NOT GIVEN, YES/NO/NOT GIVEN, uppercase A-J for letters, lowercase Roman numerals (i, ii, iii, iv, v, vi, vii, viii, ix, x, xi, xii) for headings.\n"
                    '- If two questions are "IN EITHER ORDER" (e.g. choose TWO letters), give "B / E" for both slots.\n'
                    "- Return ONLY the JSON object, no explanations."
                )
                try:
                    res = call_gemini_json(api_key, model, prompt, images=pg_imgs[:7])
                    for q in p_miss:
                        val = clean_val(res.get(str(q), ""))
                        if val:
                            answers[str(q)] = val
                            ai_keys.add(str(q))
                            added += 1
                except Exception as e:
                    print(f"    {obj['id']} p{p_obj['part']} page-solve warning: {e}", flush=True)
                time.sleep(1.2)

            obj["answers"] = {str(q): answers[str(q)] for q in range(1, 41) if str(q) in answers}
            obj["answerCount"] = len(obj["answers"])
            obj["hasAnswerKey"] = obj["answerCount"] > 0
            if added:
                obj["keySource"] = obj.get("keySource") or "ai"
            obj["aiKeys"] = sorted(ai_keys, key=lambda x: int(x) if x.isdigit() else 999)
            tj.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
            still = [q for q in range(1, 41) if str(q) not in obj["answers"]]
            print(f"  {obj['id']} (page-solve): +{added} -> {obj['answerCount']}/40 | still={still}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--section", choices=("all", "listening", "reading"), default="reading")
    ap.add_argument("--books", type=int, nargs="+", default=list(range(7, 20)))
    args = ap.parse_args()

    api_key, model = load_gemini_config()
    print(f"Using Gemini model: {model} | section={args.section} | books={args.books}", flush=True)
    books_t = tuple(args.books)
    if args.section in ("all", "listening"):
        fill_from_key_image("listening_exam", books_t, api_key, model)
        if 15 in books_t:
            fill_cam15_listening(api_key, model)
    if args.section in ("all", "reading"):
        fill_from_key_image("reading", books_t, api_key, model)
        fill_reading_from_pages(books_t, api_key, model)
    rebuild_indexes()
    print("\nALL DONE!", flush=True)


if __name__ == "__main__":
    main()
