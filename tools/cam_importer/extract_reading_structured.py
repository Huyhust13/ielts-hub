#!/usr/bin/env python3
"""Extract authentic CD-IELTS structured Reading passages + interactive questions.

Hybrid zero-cost pipeline (0 AGY quota, 0đ runtime):
  - Native text PDFs (e.g. Cam 18): structures existing `passageText`/`questionsText`
    via Groq (`openai/gpt-oss-20b`) first, falling back to Gemini Vision.
  - Scanned PDFs (Cam 15-17, 19, 7-14): calls Gemini Vision (`gemini-3.5-flash-lite`)
    first for best box/table layout fidelity; if Gemini hits `RECITATION` (copyright
    filter), `503`, `429`, or timeout, falls back immediately to local CPU RapidOCR
    + Groq (`openai/gpt-oss-20b`)!

Saves progress after EVERY passage and rebuilds `index.json` after EVERY test so
interrupted or quota-limited runs resume cleanly without losing completed work.
Never prints API keys.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import fitz
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extract_reading import get_ocr, rebuild_index
from fill_missing_keys import ENV_PATH, PACK_DIR


def load_ai_configs() -> dict[str, str]:
    cfg: dict[str, str] = {}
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
    return {
        "gemini_key": os.environ.get("GEMINI_API_KEY") or cfg.get("GEMINI_API_KEY", ""),
        "gemini_model": os.environ.get("GEMINI_MODEL") or cfg.get("GEMINI_MODEL", "gemini-3.5-flash-lite") or "gemini-3.5-flash-lite",
        "groq_key": os.environ.get("GROQ_API_KEY") or cfg.get("GROQ_API_KEY", ""),
        "groq_model": os.environ.get("GROQ_LLM_MODEL") or cfg.get("GROQ_LLM_MODEL", "openai/gpt-oss-20b") or "openai/gpt-oss-20b",
    }


def _strip_fences(raw: str) -> str:
    s = raw.strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.IGNORECASE)
        s = re.sub(r"\s*```$", "", s)
    return s.strip()


def _ocr_jpegs(images: list[Path]) -> str:
    ocr = get_ocr()
    chunks: list[str] = []
    for idx, img in enumerate(images, start=1):
        doc = fitz.open(str(img))
        try:
            pix = doc[0].get_pixmap(colorspace=fitz.csRGB)
            arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        finally:
            doc.close()
        res, _ = ocr(arr)
        lines = [x[1] for x in (res or []) if len(x) >= 2 and x[1]]
        chunks.append(f"--- PAGE {idx} ---\n" + "\n".join(lines))
    return "\n\n".join(chunks)


def call_gemini_large_json(
    api_key: str,
    model: str,
    prompt: str,
    images: list[Path],
    retries: int = 2,
) -> dict:
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not configured")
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
    last_err = ""
    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=65) as resp:
                obj = json.loads(resp.read().decode("utf-8"))
            cands = obj.get("candidates") or []
            if not cands:
                fb = obj.get("promptFeedback") or {}
                raise RuntimeError(f"No candidates returned (feedback={fb})")
            content = cands[0].get("content") or {}
            cparts = content.get("parts") or []
            if not cparts or not cparts[0].get("text"):
                fr = cands[0].get("finishReason", "UNKNOWN")
                if fr == "RECITATION":
                    # Deterministic copyright filter — fail fast to RapidOCR+Groq fallback
                    raise RuntimeError("RECITATION")
                raise ValueError(f"Empty content parts (finishReason={fr})")
            parsed = json.loads(_strip_fences(cparts[0]["text"]))
            if not isinstance(parsed, dict):
                raise ValueError("Gemini JSON root is not an object")
            return parsed
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", errors="replace")[:200]
            except Exception:
                pass
            last_err = f"HTTP {e.code}: {body}"
            if e.code in (429, 500, 502, 503, 504) and attempt + 1 < retries:
                time.sleep(4.0 * (attempt + 1))
                continue
            raise RuntimeError(last_err) from e
        except Exception as e:
            last_err = str(e)
            if "RECITATION" in last_err:
                raise RuntimeError(last_err) from e
            if attempt + 1 < retries:
                time.sleep(2.5 * (attempt + 1))
                continue
    raise RuntimeError(f"Gemini failed: {last_err}")


def _extract_json_obj(raw: str) -> dict:
    s = _strip_fences(raw)
    try:
        obj = json.loads(s)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    start = s.find("{")
    end = s.rfind("}")
    if start >= 0 and end > start:
        obj = json.loads(s[start : end + 1])
        if isinstance(obj, dict):
            return obj
    raise ValueError("Could not parse JSON object from response")


def call_groq_json(groq_key: str, groq_model: str, prompt: str, retries: int = 3) -> dict:
    if not groq_key:
        raise RuntimeError("GROQ_API_KEY not configured")
    url = "https://api.groq.com/openai/v1/chat/completions"
    last_err = ""
    for attempt in range(retries):
        use_rf = attempt == 0
        payload = {
            "model": groq_model,
            "temperature": 0.05,
            "max_tokens": 3500,
            "messages": [
                {"role": "system", "content": "You return ONLY strictly valid JSON matching the requested schema. No markdown or commentary."},
                {"role": "user", "content": prompt},
            ],
        }
        if use_rf:
            payload["response_format"] = {"type": "json_object"}
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {groq_key}",
                "User-Agent": "ielts-hub/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                obj = json.loads(resp.read().decode("utf-8"))
            raw = obj["choices"][0]["message"]["content"]
            return _extract_json_obj(raw)
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", errors="replace")[:200]
            except Exception:
                pass
            last_err = f"Groq HTTP {e.code}: {body}"
            if (e.code == 400 and "json_validate_failed" in body) or e.code in (429, 500, 502, 503, 504):
                if attempt + 1 < retries:
                    wait = 22.0 if e.code == 429 else (3.0 if e.code == 400 else 6.0 * (attempt + 1))
                    time.sleep(wait)
                    continue
            raise RuntimeError(last_err) from e
        except Exception as e:
            last_err = f"Groq error: {e}"
            if attempt + 1 < retries:
                time.sleep(3.0 * (attempt + 1))
                continue
    raise RuntimeError(last_err)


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


def _clean_passage_result(res: dict, part: int) -> dict | None:
    paras = res.get("paragraphs") or []
    total_chars = sum(len(str(p.get("text", ""))) for p in paras if isinstance(p, dict))
    if len(paras) < 3 or total_chars < 1500:
        return None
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
    if len(cleaned) < 3:
        return None
    return {
        "title": str(res.get("title") or f"Reading Passage {part}").strip(),
        "subtitle": str(res.get("subtitle") or "").strip(),
        "paragraphs": cleaned,
    }


def _passage_prompt(part: int, source_text: str | None = None) -> str:
    head = (
        f"Structure ONLY the IELTS Reading Passage {part} article text verbatim from the OCR/PDF text below.\n"
        if source_text is not None
        else f"Transcribe ONLY the IELTS Reading Passage {part} article text verbatim from the attached scanned page images.\n"
    )
    body = (
        head
        + "Return ONLY valid JSON with this exact schema:\n"
        "{\n"
        '  "title": "Exact title of the passage",\n'
        '  "subtitle": "Subtitle directly under the title, or empty string if none",\n'
        '  "paragraphs": [\n'
        '    {"label": "A", "text": "Full verbatim paragraph text with NO missing sentences."}\n'
        "  ]\n"
        "}\n"
        "Strict rules:\n"
        "- Include ONLY the reading passage article itself (title, subtitle, body paragraphs).\n"
        "- EXCLUDE ALL questions, question instructions, 'You should spend about 20 minutes', 'READING PASSAGE X', page numbers, headers/footers ('Test 1', 'Reading', 'p. 121'), and watermarks (e.g. URLs, Telegram/FB handles).\n"
        "- If paragraphs have section letters printed on the page (A, B, C, D, E, F, G...), set `label` to that exact single uppercase letter. Otherwise set `label` to empty string \"\".\n"
        "- Keep paragraph breaks faithful to the original page. Fix hyphenated line-break splits and obvious OCR spacing glitches.\n"
        "- Do NOT summarize or omit any sentence."
    )
    if source_text is not None:
        body += f"\n\nSOURCE TEXT:\n{source_text}"
    return body


def _questions_prompt(part: int, q_start: int, q_end: int, source_text: str | None = None) -> str:
    head = (
        f"Extract ALL IELTS Reading questions {q_start} to {q_end} for Passage {part} from the OCR/PDF text below "
        if source_text is not None
        else f"Extract ALL IELTS Reading questions {q_start} to {q_end} for Passage {part} from the attached scanned page images "
    )
    body = (
        head
        + "into a structured interactive JSON format.\n"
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
    if source_text is not None:
        body += f"\n\nSOURCE TEXT:\n{source_text}"
    return body


def _parse_passage_locally(raw_text: str, part: int) -> dict | None:
    """Zero-API fallback: split OCR or native passage text cleanly into {title, subtitle, paragraphs}."""
    # Stop at the first Questions block if OCR includes question pages (tolerates missing spaces)
    text = raw_text.replace("\r", "\n")
    m_q = re.search(
        r"(?:^|\n)\s*(?:---\s*PAGE\s+\d+\s*---\s*\n)?\s*(?:Test\s*\d\s*\n\s*)?Questions?\s*\d+\s*(?:[-–]|and)\s*\d+",
        text,
        re.IGNORECASE,
    )
    if m_q and m_q.start() > 1400:
        text = text[:m_q.start()]

    noise_re = re.compile(
        r"^(?:---\s*PAGE\s+\d+\s*---|test\s*[1-8]|reading|listening|writing|"
        r"reading\s*passage\s*[1-3].*|you\s*should\s*spend\s*about.*|"
        r"questions?\s*\d+.*|which\s*are\s*based\s*on.*|passage\s*[1-3]\s*below\.?|"
        r"passage\s*[1-3]\s*on\s*pages.*|\d{1,3}|p\.\s*\d+|https?://\S+|"
        r"fb\.com/\S+|t\.me/\S+|group\s*pass\s*ielts.*|joy\s*english.*|"
        r"ielts\s*breakup\s*master.*|www\.\S+|@\S+)$",
        re.IGNORECASE,
    )
    raw_lines = []
    for ln in text.splitlines():
        s = re.sub(r"\s+", " ", ln).strip()
        if not s:
            raw_lines.append("")
            continue
        # Strip lines with CJK watermarks, single stray symbols, or watermark domains
        if re.search(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]", s):
            continue
        if len(s) <= 1 and not re.fullmatch(r"[A-H]", s):
            continue
        if noise_re.match(s) or re.search(r"iyuce\.com|louisquangvo|telegram|grouppass|joyenglish", s, re.IGNORECASE):
            continue
        raw_lines.append(s)

    # Trim leading blanks
    while raw_lines and not raw_lines[0]:
        raw_lines.pop(0)
    if not raw_lines:
        return None

    # First clean short line is title; optional second short line is subtitle
    title = raw_lines.pop(0)
    subtitle = ""
    while raw_lines and not raw_lines[0]:
        raw_lines.pop(0)
    if raw_lines and len(raw_lines[0]) < 160 and not re.match(r"^[A-Z]\s+\S", raw_lines[0]):
        # Only treat as subtitle if followed by more content
        cand = raw_lines[0]
        if not re.match(r"^[A-Z]$", cand) and len(cand.split()) <= 28:
            subtitle = raw_lines.pop(0)

    # Group lines into paragraphs (split on blank lines, standalone A-H letters, or "A ..." labels)
    paras: list[dict] = []
    cur_label = ""
    cur_parts: list[str] = []

    def _flush():
        nonlocal cur_label, cur_parts
        joined = " ".join(cur_parts)
        joined = re.sub(r"-\s+([a-z])", r"\1", joined)
        joined = re.sub(r"\s+", " ", joined).strip()
        if len(joined) >= 25:
            paras.append({"label": cur_label, "text": joined})
        cur_label = ""
        cur_parts = []

    for ln in raw_lines:
        if not ln:
            if cur_parts:
                _flush()
            continue
        if re.fullmatch(r"[A-H]", ln):
            if cur_parts:
                _flush()
            cur_label = ln
            continue
        m_lbl = re.match(r"^([A-H])\s{1,4}([A-Z\"'].+)$", ln)
        if m_lbl and (not cur_parts or len(" ".join(cur_parts)) > 120):
            # Single-letter section heading A..H
            if m_lbl.group(1) != "A" or not paras:
                if cur_parts:
                    _flush()
                cur_label = m_lbl.group(1)
                cur_parts.append(m_lbl.group(2))
                continue
        cur_parts.append(ln)
    if cur_parts:
        _flush()

    # Merge tiny OCR-broken chunks back into neighbors if needed
    merged: list[dict] = []
    for p in paras:
        if merged and not p["label"] and len(merged[-1]["text"]) < 420 and not re.search(r"[.!?\"']$", merged[-1]["text"]):
            merged[-1]["text"] = (merged[-1]["text"] + " " + p["text"]).strip()
        else:
            merged.append(p)

    # If RapidOCR glued the whole article into 1-2 giant blocks, split cleanly every ~4 sentences
    if len(merged) < 3 and sum(len(x["text"]) for x in merged) >= 1200:
        big = " ".join(x["text"] for x in merged)
        sents = re.split(r"(?<=[.!?])\s+(?=[A-Z\"'])", big)
        rebuilt: list[dict] = []
        chunk: list[str] = []
        for s in sents:
            chunk.append(s)
            if len(chunk) >= 4 or sum(len(x) for x in chunk) >= 520:
                rebuilt.append({"label": "", "text": " ".join(chunk).strip()})
                chunk = []
        if chunk:
            rebuilt.append({"label": "", "text": " ".join(chunk).strip()})
        merged = [x for x in rebuilt if len(x["text"]) >= 25]

    total_chars = sum(len(x["text"]) for x in merged)
    if len(merged) < 2 or total_chars < 1200:
        return None
    return {"title": title, "subtitle": subtitle, "paragraphs": merged}


def extract_passage_text(
    cfg: dict[str, str],
    part: int,
    images: list[Path],
    is_scanned: bool,
    raw_passage_text: str,
    ocr_cache: dict[str, str],
) -> tuple[dict, str]:
    # Fast path: native PDF text -> Groq structuring (or instant local parser)
    if not is_scanned and len(raw_passage_text) >= 1500:
        if cfg["groq_key"]:
            try:
                res = call_groq_json(cfg["groq_key"], cfg["groq_model"], _passage_prompt(part, raw_passage_text))
                cleaned = _clean_passage_result(res, part)
                if cleaned:
                    return cleaned, "native+groq"
            except Exception as e:
                print(f"    P{part} native+groq fallback ({str(e)[:80]})", flush=True)
        local_nat = _parse_passage_locally(raw_passage_text, part)
        if local_nat:
            return local_nat, "native+local"

    # Scanned primary path: Gemini Vision
    gem_err = ""
    if cfg["gemini_key"]:
        try:
            res = call_gemini_large_json(cfg["gemini_key"], cfg["gemini_model"], _passage_prompt(part), images)
            cleaned = _clean_passage_result(res, part)
            if cleaned:
                return cleaned, "gemini"
            gem_err = "incomplete passage"
        except Exception as e:
            gem_err = str(e)
            print(f"    P{part} gemini passage failed ({gem_err[:80]}) -> RapidOCR+local", flush=True)

    # Zero-API, zero-RECITATION fallback: local CPU RapidOCR -> pure-Python paragraph splitter
    if "text" not in ocr_cache:
        print(f"    P{part} running local CPU RapidOCR on {len(images)} pages...", flush=True)
        ocr_cache["text"] = _ocr_jpegs(images)
    local_ocr = _parse_passage_locally(ocr_cache["text"], part)
    if local_ocr:
        return local_ocr, "ocr+local"

    # Last resort: Groq cleanup on OCR text (with safe max_tokens=3500)
    if cfg["groq_key"]:
        res = call_groq_json(cfg["groq_key"], cfg["groq_model"], _passage_prompt(part, ocr_cache["text"][:14000]))
        cleaned = _clean_passage_result(res, part)
        if cleaned:
            return cleaned, "ocr+groq"

    raise RuntimeError(f"Passage {part} failed (gemini={gem_err[:100]})")


def extract_question_groups(
    cfg: dict[str, str],
    part: int,
    q_start: int,
    q_end: int,
    images: list[Path],
    is_scanned: bool,
    raw_questions_text: str,
    ocr_cache: dict[str, str],
) -> tuple[list[dict], str]:
    expected = set(range(q_start, q_end + 1))

    # Fast path: native PDF questions -> Groq structuring
    if not is_scanned and len(raw_questions_text) >= 200 and cfg["groq_key"]:
        try:
            res = call_groq_json(cfg["groq_key"], cfg["groq_model"], _questions_prompt(part, q_start, q_end, raw_questions_text))
            groups = res.get("questionGroups") or []
            if not (expected - _collect_question_numbers(groups)):
                return groups, "native+groq"
            print(f"    P{part} native+groq missing={sorted(expected - _collect_question_numbers(groups))} -> Gemini", flush=True)
        except Exception as e:
            print(f"    P{part} native+groq questions fallback ({str(e)[:80]})", flush=True)

    # Primary scanned path: Gemini Vision (best visual layout fidelity)
    gem_err = ""
    if cfg["gemini_key"]:
        try:
            res = call_gemini_large_json(cfg["gemini_key"], cfg["gemini_model"], _questions_prompt(part, q_start, q_end), images)
            groups = res.get("questionGroups") or []
            missing = sorted(expected - _collect_question_numbers(groups))
            if not missing:
                return groups, "gemini"
            gem_err = f"missing={missing}"
            print(f"    P{part} gemini questions {gem_err} -> RapidOCR+Groq", flush=True)
        except Exception as e:
            gem_err = str(e)
            print(f"    P{part} gemini questions failed ({gem_err[:80]}) -> RapidOCR+Groq", flush=True)

    # Fallback: local CPU RapidOCR + Groq LLM
    if cfg["groq_key"]:
        if "text" not in ocr_cache:
            print(f"    P{part} running local CPU RapidOCR on {len(images)} pages...", flush=True)
            ocr_cache["text"] = _ocr_jpegs(images)
        for attempt in range(2):
            res = call_groq_json(cfg["groq_key"], cfg["groq_model"], _questions_prompt(part, q_start, q_end, ocr_cache["text"]))
            groups = res.get("questionGroups") or []
            missing = sorted(expected - _collect_question_numbers(groups))
            if not missing:
                return groups, "ocr+groq"
            print(f"    P{part} ocr+groq questions retry {attempt + 1} (missing={missing})", flush=True)
            time.sleep(2)
        raise RuntimeError(f"Passage {part} questions missing after ocr+groq (gemini={gem_err[:80]})")

    raise RuntimeError(f"Passage {part} questions failed (gemini={gem_err[:100]}, no GROQ_API_KEY)")


def process_test(test_id: str, cfg: dict[str, str], force: bool = False) -> str:
    m = re.fullmatch(r"cam(\d{2})_t([1-4])", test_id)
    if not m:
        raise ValueError(f"Invalid test id: {test_id}")
    book, tnum = int(m.group(1)), int(m.group(2))
    bdir = PACK_DIR / "reading" / f"cam{book:02d}"
    tpath = bdir / f"t{tnum}.json"
    if not tpath.is_file():
        raise FileNotFoundError(f"Missing test JSON: {tpath}")

    obj = json.loads(tpath.read_text(encoding="utf-8"))
    is_scanned = bool(obj.get("isScanned", True))
    if not force and all(bool(p.get("structured")) for p in obj.get("passages", [])):
        print(f"  {test_id}: already structured (3/3) — skipping", flush=True)
        return "skipped"

    print(f"\n=== STRUCTURED EXTRACT: {test_id} ({obj['title']}) [{'scan' if is_scanned else 'native'}] ===", flush=True)
    updated = False
    for p in obj["passages"]:
        if p.get("structured") and not force:
            print(f"  P{p['part']}: already structured (skipping)", flush=True)
            continue
        imgs = [bdir / fn for fn in p.get("pages", []) if (bdir / fn).is_file()]
        if not imgs:
            raise RuntimeError(f"{test_id} P{p['part']}: no page images found")
        ocr_cache: dict[str, str] = {}
        print(f"  P{p['part']} (Q{p['qStart']}-{p['qEnd']}, {len(imgs)} pages): extracting passage text...", flush=True)
        text_data, src_p = extract_passage_text(
            cfg, p["part"], imgs, is_scanned, str(p.get("passageText") or ""), ocr_cache
        )
        word_cnt = sum(len(x["text"].split()) for x in text_data["paragraphs"])
        print(f"    -> [{src_p}] '{text_data['title']}' | {len(text_data['paragraphs'])} paras | {word_cnt} words", flush=True)

        time.sleep(0.8)
        print(f"  P{p['part']}: extracting interactive question groups...", flush=True)
        qgroups, src_q = extract_question_groups(
            cfg, p["part"], p["qStart"], p["qEnd"], imgs, is_scanned, str(p.get("questionsText") or ""), ocr_cache
        )
        g_summary = [(g.get("type"), g.get("qStart"), g.get("qEnd")) for g in qgroups]
        print(f"    -> [{src_q}] {len(qgroups)} groups: {g_summary}", flush=True)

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
        time.sleep(0.8)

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

    cfg = load_ai_configs()
    print(
        f"Hybrid extractor | Gemini={cfg['gemini_model'] if cfg['gemini_key'] else 'OFF'} "
        f"| Groq={cfg['groq_model'] if cfg['groq_key'] else 'OFF'} "
        f"| targets ({len(targets)}): {targets}",
        flush=True,
    )

    succeeded: list[str] = []
    skipped: list[str] = []
    failed: list[tuple[str, str]] = []

    for tid in targets:
        try:
            status = process_test(tid, cfg, force=args.force)
            if status == "skipped":
                skipped.append(tid)
            else:
                succeeded.append(tid)
        except Exception as e:
            err_msg = str(e)
            print(f"  ERROR on {tid}: {err_msg}", flush=True)
            failed.append((tid, err_msg))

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
