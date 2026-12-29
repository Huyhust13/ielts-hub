#!/usr/bin/env python3
"""Extract authentic CD-IELTS structured Reading passages + interactive questions via Gemini Vision.

For each selected test (via `--tests cam19_t1` or `--books 19 18 17 16 15`), writes
`p["structured"]` containing:
  - `title`, `subtitle`, `paragraphs: [{label, text}]`  (LEFT pane: passage ONLY)
  - `questionGroups: [...]`                             (RIGHT pane: inline interactive inputs)

Saves progress after EVERY passage and rebuilds `index.json` after EVERY test so
interrupted or quota-limited runs resume cleanly without losing completed work.
Never prints API keys.
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extract_reading import rebuild_index
from fill_missing_keys import PACK_DIR, load_gemini_config


def call_gemini_large_json(
    api_key: str,
    model: str,
    prompt: str,
    images: list[Path],
    retries: int = 4,
) -> dict:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    parts: list[dict] = [{"text": prompt}]
    for img in images:
        mime = "image/png" if img.suffix.lower() == ".png" else "image/jpeg"
        parts.append({
            "inline_data": {
                "mime_type": mime,
                "data": base64.b64encode(img.read_bytes()).decode("ascii"),
            }
        })
    payload = {
        "contents": [{"parts": parts}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.05,
            "maxOutputTokens": 8192,
        },
    }
    data = json.dumps(payload).encode("utf-8")
    last_err = None
    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                obj = json.loads(resp.read().decode("utf-8"))
            cands = obj.get("candidates") or []
            if not cands:
                fb = obj.get("promptFeedback") or {}
                raise ValueError(f"No candidates returned (feedback={fb})")
            content = cands[0].get("content") or {}
            cparts = content.get("parts") or []
            if not cparts or not cparts[0].get("text"):
                fr = cands[0].get("finishReason", "UNKNOWN")
                raise ValueError(f"Empty content parts (finishReason={fr})")
            raw = cparts[0]["text"].strip()
            if raw.startswith("```"):
                raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
                raw = re.sub(r"\s*```$", "", raw)
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                raise ValueError("Gemini JSON root is not an object")
            return parsed
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", errors="replace")[:240]
            except Exception:
                pass
            last_err = f"HTTP {e.code}: {body}"
            if e.code in (429, 500, 502, 503, 504):
                wait = 5.0 * (attempt + 1)
                print(f"    Retry in {wait:.0f}s ({last_err[:90]})", flush=True)
                time.sleep(wait)
                continue
            raise RuntimeError(last_err) from e
        except Exception as e:
            last_err = str(e)
            print(f"    Retry in {3 * (attempt + 1)}s ({last_err[:100]})", flush=True)
            time.sleep(3.0 * (attempt + 1))
    raise RuntimeError(f"Gemini failed after {retries} retries: {last_err}")


def _collect_question_numbers(groups: list[dict]) -> set[int]:
    found: set[int] = set()
    for g in groups:
        if not isinstance(g, dict):
            continue
        for it in g.get("items") or []:
            if isinstance(it, dict) and str(it.get("q", "")).isdigit():
                found.add(int(it["q"]))
        for slot in g.get("multiSlots") or []:
            if str(slot).isdigit():
                found.add(int(slot))
        body = str(g.get("body") or "")
        for m in re.finditer(r"\{\{(\d+)\}\}", body):
            found.add(int(m.group(1)))
    return found


def extract_passage_text(api_key: str, model: str, part: int, images: list[Path]) -> dict:
    prompt = (
        f"Transcribe ONLY the IELTS Reading Passage {part} article text verbatim from the attached scanned page images.\n"
        "Return ONLY valid JSON with this exact schema:\n"
        "{\n"
        '  "title": "Exact title of the passage",\n'
        '  "subtitle": "Subtitle directly under the title, or empty string if none",\n'
        '  "paragraphs": [\n'
        '    {"label": "A", "text": "Full verbatim paragraph text with NO missing sentences."}\n'
        "  ]\n"
        "}\n"
        "Strict rules:\n"
        "- Include ONLY the reading passage article itself (title, subtitle, body paragraphs).\n"
        "- EXCLUDE ALL questions, question instructions, 'You should spend about 20 minutes', 'READING PASSAGE X', page numbers, headers/footers ('Test 1', 'Reading', 'p. 121'), and watermarks.\n"
        "- If paragraphs have section letters printed on the page (A, B, C, D, E, F, G...), set `label` to that exact single uppercase letter. Otherwise set `label` to empty string \"\".\n"
        "- Keep paragraph breaks faithful to the original page. Fix hyphenated line-break splits (e.g. 'play-\\ners' -> 'players').\n"
        "- Do NOT summarize or omit any sentence."
    )
    for attempt in range(3):
        res = call_gemini_large_json(api_key, model, prompt, images)
        paras = res.get("paragraphs") or []
        total_chars = sum(len(str(p.get("text", ""))) for p in paras if isinstance(p, dict))
        if len(paras) >= 3 and total_chars >= 1500:
            cleaned = []
            for p in paras:
                if not isinstance(p, dict):
                    continue
                txt = re.sub(r"\s+", " ", str(p.get("text") or "")).strip()
                if not txt:
                    continue
                lbl = str(p.get("label") or "").strip().upper()
                if not re.fullmatch(r"[A-Z]", lbl):
                    lbl = ""
                cleaned.append({"label": lbl, "text": txt})
            return {
                "title": str(res.get("title") or f"Reading Passage {part}").strip(),
                "subtitle": str(res.get("subtitle") or "").strip(),
                "paragraphs": cleaned,
            }
        print(f"    P{part} passage retry {attempt + 1} (paras={len(paras)}, chars={total_chars})", flush=True)
        time.sleep(2)
    raise RuntimeError(f"Passage {part} text extraction incomplete after retries")


def extract_question_groups(api_key: str, model: str, part: int, q_start: int, q_end: int, images: list[Path]) -> list[dict]:
    expected = set(range(q_start, q_end + 1))
    prompt = (
        f"Extract ALL IELTS Reading questions {q_start} to {q_end} for Passage {part} from the attached scanned page images "
        "into a structured interactive JSON format.\n"
        "Return ONLY valid JSON with this exact schema:\n"
        "{\n"
        '  "questionGroups": [\n'
        "    {\n"
        '      "qStart": 1,\n'
        '      "qEnd": 7,\n'
        '      "type": "tfng",\n'
        '      "heading": "Questions 1–7",\n'
        '      "instructions": "Exact printed instructions (e.g. Do the following statements agree... Choose TRUE/FALSE/NOT GIVEN).",\n'
        '      "boxTitle": "",\n'
        '      "prompt": "",\n'
        '      "options": [],\n'
        '      "body": "",\n'
        '      "multiSlots": [],\n'
        '      "items": [{"q": 1, "text": "Exact statement text"}]\n'
        "    }\n"
        "  ]\n"
        "}\n"
        "Supported `type` values (choose the exact best match for each printed question block):\n"
        '- "tfng": TRUE / FALSE / NOT GIVEN statements -> `items: [{"q": N, "text": "..."}]`\n'
        '- "ynng": YES / NO / NOT GIVEN statements -> `items: [{"q": N, "text": "..."}]`\n'
        '- "fill_blank": Note / Summary / Sentence / Table completion WITHOUT a word bank -> put the FULL text/notes inside `body` using `\\n` for line breaks and `• ` for bullet points, replacing every blank number with `{{N}}` (e.g. "types of {{8}} used on their racket frames."). Put box title in `boxTitle`. Leave `items: []`.\n'
        '- "summary_wordbank": Summary completion WITH a lettered list/box of words/phrases (A–J etc.) -> put the summary inside `body` with `{{N}}` placeholders, `boxTitle` = title, and `options: [{"key": "A", "text": "constant conflict"}, ...]`. Leave `items: []`.\n'
        '- "mcq_single": Multiple choice (one letter A/B/C/D per question) -> `items: [{"q": N, "text": "Question stem", "options": [{"key": "A", "text": "..."}, ...]}]`.\n'
        '- "mcq_multi": Choose TWO (or THREE) letters (e.g. Questions 20 and 21) -> `multiSlots: [20, 21]`, `prompt: "Which TWO of the following..."`, `options: [{"key": "A", "text": "..."}, ...]`. Leave `items: []`.\n'
        '- "matching": Matching information (which paragraph A–G), matching headings (i–x), matching features/people, or sentence endings -> `options: [{"key": "A", "text": "Paragraph A"}, ...]` (if options are just paragraph letters A–G with no list box, generate "Paragraph A".."Paragraph G"; if there is a printed list of headings/names/endings, copy exact key + text!), and `items: [{"q": N, "text": "..."}]`.\n'
        f"CRITICAL: Every single question number from {q_start} to {q_end} MUST appear EXACTLY once across items[].q, multiSlots[], or {{{{N}}}} inside body!\n"
        "Preserve all printed wording verbatim, including bold/word-limit instructions like 'ONE WORD ONLY'. Do NOT invent answers."
    )
    groups: list[dict] = []
    for attempt in range(3):
        res = call_gemini_large_json(api_key, model, prompt, images)
        groups = res.get("questionGroups") or []
        got = _collect_question_numbers(groups)
        missing = sorted(expected - got)
        if not missing:
            return groups
        print(f"    P{part} questions retry {attempt + 1} (missing={missing})", flush=True)
        time.sleep(2)
    raise RuntimeError(f"Passage {part} questions missing numbers after retries: {sorted(expected - _collect_question_numbers(groups))}")


def process_test(test_id: str, api_key: str, model: str, force: bool = False) -> str:
    m = re.fullmatch(r"cam(\d{2})_t([1-4])", test_id)
    if not m:
        raise ValueError(f"Invalid test id: {test_id}")
    book, tnum = int(m.group(1)), int(m.group(2))
    bdir = PACK_DIR / "reading" / f"cam{book:02d}"
    tpath = bdir / f"t{tnum}.json"
    if not tpath.is_file():
        raise FileNotFoundError(f"Missing test JSON: {tpath}")

    obj = json.loads(tpath.read_text(encoding="utf-8"))
    if not force and all(bool(p.get("structured")) for p in obj.get("passages", [])):
        print(f"  {test_id}: already structured (3/3) — skipping", flush=True)
        return "skipped"

    print(f"\n=== STRUCTURED EXTRACT: {test_id} ({obj['title']}) ===", flush=True)
    updated = False
    for p in obj["passages"]:
        if p.get("structured") and not force:
            print(f"  P{p['part']}: already structured (skipping)", flush=True)
            continue
        imgs = [bdir / fn for fn in p.get("pages", []) if (bdir / fn).is_file()]
        if not imgs:
            raise RuntimeError(f"{test_id} P{p['part']}: no page images found")
        print(f"  P{p['part']} (Q{p['qStart']}-{p['qEnd']}, {len(imgs)} pages): extracting passage text...", flush=True)
        text_data = extract_passage_text(api_key, model, p["part"], imgs)
        word_cnt = sum(len(x["text"].split()) for x in text_data["paragraphs"])
        print(f"    -> '{text_data['title']}' | {len(text_data['paragraphs'])} paras | {word_cnt} words", flush=True)

        time.sleep(1.0)
        print(f"  P{p['part']}: extracting interactive question groups...", flush=True)
        qgroups = extract_question_groups(api_key, model, p["part"], p["qStart"], p["qEnd"], imgs)
        g_summary = [(g.get("type"), g.get("qStart"), g.get("qEnd")) for g in qgroups]
        print(f"    -> {len(qgroups)} groups: {g_summary}", flush=True)

        p["structured"] = {
            "title": text_data["title"],
            "subtitle": text_data["subtitle"],
            "paragraphs": text_data["paragraphs"],
            "questionGroups": qgroups,
        }
        p["title"] = text_data["title"]
        p["hasText"] = True
        p["passageText"] = "\n\n".join(
            (f"{x['label']}. {x['text']}" if x["label"] else x["text"])
            for x in text_data["paragraphs"]
        )
        # Save after EVERY passage so progress survives mid-test interruptions
        tpath.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
        updated = True
        time.sleep(1.2)

    if updated:
        rebuild_index(PACK_DIR / "reading")
        print(f"  SAVED & INDEX UPDATED -> {tpath}", flush=True)
    return "succeeded"


def _expand_targets(tests_arg: list[str] | None, books_arg: list[int] | None) -> list[str]:
    targets: list[str] = []
    if tests_arg:
        for tid in tests_arg:
            if tid not in targets:
                targets.append(tid)
    if books_arg:
        rdir = PACK_DIR / "reading"
        for b in books_arg:
            bdir = rdir / f"cam{b:02d}"
            for tn in (1, 2, 3, 4):
                if (bdir / f"t{tn}.json").is_file():
                    tid = f"cam{b:02d}_t{tn}"
                    if tid not in targets:
                        targets.append(tid)
    return targets


def main():
    ap = argparse.ArgumentParser(description="Extract structured CD-IELTS Reading passages & interactive questions.")
    ap.add_argument("--tests", nargs="+", help="Explicit test IDs like cam19_t1 cam18_t2")
    ap.add_argument("--books", type=int, nargs="+", help="Book numbers like 19 18 17 16 15")
    ap.add_argument("--force", action="store_true", help="Re-extract even if already structured")
    args = ap.parse_args()

    targets = _expand_targets(args.tests, args.books)
    if not targets:
        raise SystemExit("Provide --tests and/or --books (no matching tests found).")

    api_key, model = load_gemini_config()
    print(f"Using Gemini model: {model} | targets ({len(targets)}): {targets}", flush=True)

    succeeded: list[str] = []
    skipped: list[str] = []
    failed: list[tuple[str, str]] = []

    for tid in targets:
        try:
            status = process_test(tid, api_key, model, force=args.force)
            if status == "skipped":
                skipped.append(tid)
            else:
                succeeded.append(tid)
        except Exception as e:
            err_msg = str(e)
            print(f"  ERROR on {tid}: {err_msg}", flush=True)
            failed.append((tid, err_msg))
            if "HTTP 429" in err_msg and ("quota" in err_msg.lower() or "limit" in err_msg.lower()):
                print("  Quota limit detected — stopping early so you can resume tomorrow.", flush=True)
                break

    idx = rebuild_index(PACK_DIR / "reading")
    struct_cnt = sum(
        1 for b in idx["books"] for t in b["tests"] if t.get("hasStructured")
    )
    print(
        f"\nSUMMARY: succeeded={len(succeeded)} skipped={len(skipped)} failed={len(failed)} "
        f"| structured_total={struct_cnt}/{idx['totalTests']}",
        flush=True,
    )
    if failed:
        print("FAILED:", failed, flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
