#!/usr/bin/env python3
"""Local CPU Cambridge IELTS Listening Question & Answer Key extractor (0 API quota).

Extracts Listening Part 1-4 question pages (rendered JPEG images) and official
Listening Answer Keys (key image + parsed Q1-40 dict) into:
  <out-dir>/listening_exam/index.json
  <out-dir>/listening_exam/camXX/tY.json
  <out-dir>/listening_exam/camXX/tY_pZ_pgK.jpg
  <out-dir>/listening_exam/camXX/tY_key.jpg

Speed optimization:
- Native text PDFs (Cam 18): reads top 700 chars directly (<0.01s/page).
- Scanned PDFs (Cam 15, 16, 17, 19): runs RapidOCR ONLY on the top 35% strip
  (so watermarks don't hide PART 1..4 / SECTION 1..4 headers), then runs
  full-page OCR only on the 4 Listening Answer Key pages!
"""
from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

import fitz
import numpy as np

_OCR = None


def get_ocr():
    global _OCR
    if _OCR is None:
        from rapidocr_onnxruntime import RapidOCR
        _OCR = RapidOCR()
    return _OCR


def _compact(s: str) -> str:
    return re.sub(r"\s+", "", (s or "").upper())


def _ocr_page(page: fitz.Page, dpi: int = 135, clip: fitz.Rect | None = None) -> str:
    pix = page.get_pixmap(dpi=dpi, clip=clip, colorspace=fitz.csRGB)
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    res, _ = get_ocr()(arr)
    if not res:
        return ""
    return "\n".join(x[1] for x in res if len(x) >= 2 and x[1])


def _is_scanned_pdf(doc: fitz.Document) -> bool:
    chars = 0
    for i in range(min(25, len(doc))):
        chars += len(re.sub(r"\s+", "", doc[i].get_text("text") or ""))
    return chars < 1500


def _save_jpeg(page: fitz.Page, out_path: Path, dpi: int = 135, quality: int = 82):
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csRGB)
    try:
        pix.save(str(out_path), jpg_quality=quality)
    except TypeError:
        pix.save(str(out_path))


def _find_pdf(cam_dir: Path, book: int) -> Path | None:
    paths = {
        15: cam_dir / "Cam 15" / "Cam15_Group Pass Ielts.pdf",
        16: cam_dir / "CAM 16" / "PDF_CAM 16.pdf",
        17: cam_dir / "CAM 17" / "Cambridge 17.pdf",
        18: cam_dir / "Cam 18" / "Cam 18.pdf",
        19: cam_dir / "JOY ENGLISH 19" / "Cam 19 Academic JOY ENGLISH.pdf",
    }
    p = paths.get(book)
    return p if p and p.is_file() else None


def _clean_ans(val: str) -> str:
    v = re.sub(r"\s+", " ", val).strip(" .,:;")
    low = v.lower()
    if low in ("true", "false", "not given", "yes", "no"):
        return v.upper()
    if re.fullmatch(r"[a-j](?:\s*/\s*[a-j])?", low):
        return v.upper()
    if re.fullmatch(r"i{1,3}|iv|vi{0,3}|ix|x|xi|xii", low):
        return low
    return v


def _is_noise_ans(val: str) -> bool:
    up = val.upper()
    return any(k in up for k in (
        "READING PASSAGE", "QUESTIONS", "ANSWER KEY", "RESOURCE BANK",
        "IF YOU SCORE", "ACCEPTABLE SCORE", "HTTP", "EXPLANATIONS",
        "LISTENING AND READING", "WRITING", "SPEAKING", "PART 1", "PART 2",
        "PART 3", "PART 4", "SECTION 1", "SECTION 2", "SECTION 3", "SECTION 4",
        "EXTRA EXPLANATIONS", "BAND SCORE", "AUDIOSCRIPT",
    ))


def _extract_key_text_two_column(page: fitz.Page, scanned: bool, dpi: int = 175) -> str:
    """Extract a 2-column Cambridge Answer Key page cleanly (left col -> right col, excluding footer)."""
    rect = page.rect
    left_clip = fitz.Rect(0, 0, rect.width * 0.50, rect.height * 0.86)
    right_clip = fitz.Rect(rect.width * 0.48, 0, rect.width, rect.height * 0.86)
    if scanned:
        left_txt = _ocr_page(page, dpi=dpi, clip=left_clip)
        right_txt = _ocr_page(page, dpi=dpi, clip=right_clip)
    else:
        left_txt = page.get_text("text", clip=left_clip, sort=True) or ""
        right_txt = page.get_text("text", clip=right_clip, sort=True) or ""
    return left_txt + "\n" + right_txt


def _extract_key_text_from_image(img_path: Path, dpi_scale: float = 1.0) -> str:
    """Extract 2-column text directly from an already-saved key JPEG image (fast --keys-only)."""
    doc = fitz.open(str(img_path))
    try:
        page = doc[0]
        rect = page.rect
        left_clip = fitz.Rect(0, 0, rect.width * 0.50, rect.height * 0.86)
        right_clip = fitz.Rect(rect.width * 0.48, 0, rect.width, rect.height * 0.86)
        base_dpi = int(120 * dpi_scale)
        left_txt = _ocr_page(page, dpi=base_dpi, clip=left_clip)
        right_txt = _ocr_page(page, dpi=base_dpi, clip=right_clip)
        return left_txt + "\n" + right_txt
    finally:
        doc.close()


def _parse_listening_answer_key(text: str) -> dict[str, str]:
    """Parse numbered IELTS Listening answers (1..40), including 2-column & 'IN EITHER ORDER' pairs."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    answers: dict[str, str] = {}

    def _is_single_opt(s: str) -> bool:
        return bool(re.fullmatch(r"[A-Ja-j]", s.strip()))

    # Pass 0: paired two-letter lines like:
    #   "27&28 IN EITHER ORDER" followed by "B" / "E" (or "B, E")
    #   "29&30" / "IN EITHER ORDER" / "A" / "C"
    #   "11 & 12 IN EITHER ORDER A, E"
    for i, ln in enumerate(lines):
        m_pair = re.match(r"^(\d{1,2})\s*(?:&|and|,|-|–)\s*(\d{1,2})\b(.*)$", ln, re.IGNORECASE)
        if not m_pair:
            continue
        q1, q2 = int(m_pair.group(1)), int(m_pair.group(2))
        if not (1 <= q1 <= 40 and 1 <= q2 <= 40 and abs(q2 - q1) == 1):
            continue
        # Only treat as pair if rest mentions "EITHER", is empty, or has two letters
        rest = m_pair.group(3).strip()
        if rest and not re.search(r"EITHER|ORDER|\b[A-J]\s*[,/&]\s*[A-J]\b", rest, re.IGNORECASE):
            continue
        # Collect candidate option letters from `rest` and next few lines (stopping at next question number)
        window = [rest] if rest else []
        for j in range(i + 1, min(len(lines), i + 6)):
            nxt = lines[j].strip()
            if re.match(r"^\d{1,2}(?:\s|$|\.|&)", nxt):
                break
            window.append(nxt)
        joined = " ".join(window).upper()
        m_let = re.search(r"\b([A-J])\s*(?:,|/|&|AND|\s+)\s*([A-J])\b", re.sub(r"IN\s+EITHER\s+ORDER", " ", joined))
        if not m_let:
            # Handle stacked single-letter tokens
            singles = [w.strip().upper() for w in window if _is_single_opt(w)]
            if len(singles) >= 2:
                pair_val = f"{singles[0]} / {singles[1]}"
                answers[str(q1)] = pair_val
                answers[str(q2)] = pair_val
        else:
            pair_val = f"{m_let.group(1)} / {m_let.group(2)}"
            answers[str(q1)] = pair_val
            answers[str(q2)] = pair_val

    # Pass 1: inline "12 FALSE", "1. harbour", "11 B", "24 c"
    for ln in lines:
        if re.match(r"^\d{1,2}\s*(?:&|and|,)\s*\d{1,2}\b", ln, re.IGNORECASE):
            continue
        m = re.match(r"^(\d{1,2})[\.\)\s]+([A-Za-z0-9(\"'£$].*)$", ln)
        if m:
            q = int(m.group(1))
            val = m.group(2).strip()
            if 1 <= q <= 40 and str(q) not in answers and val and not _is_noise_ans(val) and len(val) <= 50:
                if not re.fullmatch(r"\d+\s*[-–]\s*\d+", val) and not re.match(r"^IN EITHER ORDER\b", val, re.IGNORECASE):
                    answers[str(q)] = _clean_ans(val)

    # Pass 2: stacked pairs ("1\nDwyer", "11\nc")
    i = 0
    while i < len(lines) - 1:
        ln = lines[i]
        if re.fullmatch(r"\d{1,2}", ln):
            q = int(ln)
            nxt = lines[i + 1]
            if 1 <= q <= 40 and str(q) not in answers and not re.fullmatch(r"\d{1,2}", nxt):
                if not _is_noise_ans(nxt) and len(nxt) <= 50 and not re.fullmatch(r"\d+\s*[-–]\s*\d+", nxt):
                    if not re.match(r"^IN EITHER ORDER\b", nxt, re.IGNORECASE):
                        answers[str(q)] = _clean_ans(nxt)
                        i += 2
                        continue
        i += 1

    # Pass 3: OCR sometimes groups numbers then answers in a column block (e.g. 38\n39\n40\nemployment\nweapons\ntourism)
    i = 0
    while i < len(lines):
        nums = []
        j = i
        while j < len(lines) and re.fullmatch(r"\d{1,2}", lines[j]):
            qn = int(lines[j])
            if 1 <= qn <= 40 and (not nums or qn == nums[-1] + 1):
                nums.append(qn)
                j += 1
            else:
                break
        if len(nums) >= 2:
            vals = []
            k = j
            while k < len(lines) and len(vals) < len(nums):
                cand = lines[k].strip()
                if re.fullmatch(r"\d{1,2}", cand) or _is_noise_ans(cand) or "EITHER ORDER" in cand.upper():
                    break
                vals.append(cand)
                k += 1
            if len(vals) == len(nums):
                for qn, val in zip(nums, vals):
                    if str(qn) not in answers and len(val) <= 50:
                        answers[str(qn)] = _clean_ans(val)
                i = k
                continue
        i += 1

    return {str(q): answers[str(q)] for q in range(1, 41) if str(q) in answers}


def _scan_headers(doc: fitz.Document, scanned: bool) -> list[dict]:
    headers = []
    for i in range(len(doc)):
        page = doc[i]
        if scanned:
            rect = page.rect
            clip = fitz.Rect(0, 0, rect.width, rect.height * 0.35)
            txt = _ocr_page(page, dpi=125, clip=clip)
        else:
            txt = (page.get_text("text") or "")[:700]
        headers.append({"page_idx": i, "text": txt, "compact": _compact(txt)})
    return headers


def extract_book(book: int, pdf_path: Path, out_root: Path) -> dict:
    doc = fitz.open(str(pdf_path))
    n = len(doc)
    scanned = _is_scanned_pdf(doc)
    print(f"Cam {book}: {n} pages | mode={'RapidOCR top-35%' if scanned else 'native text'}", flush=True)

    headers = _scan_headers(doc, scanned)

    part_starts: list[tuple[int, int, int | None]] = []  # (page_idx, part_num 1..4, explicit_test_num)
    rp1_starts: list[int] = []
    listening_keys: dict[int, int] = {}        # test_num -> page_idx
    reading_keys: dict[int, int] = {}          # test_num -> page_idx
    in_back_matter = False

    def _explicit_test_num(compact: str) -> int | None:
        m = re.search(r"[LTFS]EST([1-4])", compact)
        return int(m.group(1)) if m else None

    for h in headers:
        idx, c = h["page_idx"], h["compact"]

        # Skip TOC / cover / introduction pages (even if idx == 0..4, do NOT skip real Test 1 pages!)
        if ("CONTENTS" in c or "INTRODUCTION" in c) and "QUESTIONS1-10" not in c and "QUESTIONS1-" not in c:
            continue

        # Detect back-matter (Audioscripts / Answer Keys) instead of hard-cutting at 78%
        if idx >= n // 2 and (
            "AUDIOSCRIPT" in c
            or "LISTENINGANDREADINGANSWERKEYS" in c
            or ("ANSWERKEY" in c and "READINGPASSAGE" not in c)
        ):
            in_back_matter = True

        # Answer key pages (usually near back of book)
        if idx >= n // 2 and (
            "ANSWERKEY" in c
            or (in_back_matter and "TEST" in c and "PART1" in c and "QUESTIONS1-10" in c and "AUDIOSCRIPT" not in c)
        ):
            m_t = re.search(r"TEST([1-4])", c)
            if m_t:
                tnum = int(m_t.group(1))
                is_reading_key = "READINGPASSAGE1" in c or (
                    "READING" in c and "PART1" not in c and "PART2" not in c and "PART3" not in c
                    and "SECTION1" not in c and "LISTENINGANDREADING" not in c
                )
                is_listening_key = (
                    ("PART1" in c or "PART2" in c or "PART3" in c or "SECTION1" in c or "SECTION2" in c)
                    or ("LISTENING" in c and "LISTENINGANDREADING" not in c and "READINGPASSAGE" not in c)
                )
                if is_reading_key and tnum not in reading_keys:
                    reading_keys[tnum] = idx
                elif is_listening_key and tnum not in listening_keys:
                    listening_keys[tnum] = idx
            continue

        # Also catch Reading Answer Key pages cleanly so we can use p - 1 fallback
        if idx >= n // 2 and "READINGPASSAGE1" in c and ("QUESTIONS1-13" in c or "ANSWER" in c) and in_back_matter:
            m_t = re.search(r"TEST([1-4])", c)
            if m_t:
                reading_keys.setdefault(int(m_t.group(1)), idx)
            continue

        if in_back_matter:
            continue

        # Reading Passage 1 marks the end of Listening Part 4
        if "READINGPASSAGE1" in c and ("QUESTIONS1-13" in c or "ABOUT20MINUTES" in c):
            if not rp1_starts or idx - rp1_starts[-1] >= 10:
                rp1_starts.append(idx)
            continue

        # Skip Speaking pages so Speaking PART 1 never matches
        if "SPEAKING" in c and "QUESTIONS1-" not in c and "QUESTIONS11" not in c:
            continue

        # Detect Listening Part 1..4 / Section 1..4
        if (("PART1" in c or "SECTION1" in c) and ("QUESTIONS1-10" in c or "QUESTIONS1-" in c or "LISTENING" in c)):
            if not part_starts or idx - part_starts[-1][0] >= 1:
                if not ("PART2" in c or "PART3" in c or "PART4" in c):
                    part_starts.append((idx, 1, _explicit_test_num(c)))
                    continue
        if (("PART2" in c or "SECTION2" in c) and ("QUESTIONS11" in c or "LISTENING" in c)):
            if not part_starts or idx - part_starts[-1][0] >= 1:
                part_starts.append((idx, 2, _explicit_test_num(c)))
                continue
        if (("PART3" in c or "SECTION3" in c) and ("QUESTIONS21" in c or "LISTENING" in c)):
            if not part_starts or idx - part_starts[-1][0] >= 1:
                part_starts.append((idx, 3, _explicit_test_num(c)))
                continue
        if (("PART4" in c or "SECTION4" in c) and ("QUESTIONS31" in c or "LISTENING" in c)):
            if not part_starts or idx - part_starts[-1][0] >= 1:
                part_starts.append((idx, 4, _explicit_test_num(c)))
                continue

    # Fallback: if Reading key page exists for test t and Listening key missing, check p - 1
    for tnum, r_idx in sorted(reading_keys.items()):
        if tnum not in listening_keys and r_idx > 0:
            listening_keys[tnum] = r_idx - 1

    # Group P1 -> P2 -> P3 -> P4 using EXPLICIT printed Test 1..4 number whenever available
    tests_found: dict[int, dict[int, int]] = {}
    cur_test = 0
    for p_idx, part_num, exp_t in part_starts:
        if part_num == 1:
            t_slot = exp_t if exp_t is not None else (cur_test + 1)
            if not (1 <= t_slot <= 4):
                continue
            # avoid duplicate P1 within 6 pages for same test slot
            if t_slot in tests_found and 1 in tests_found[t_slot] and p_idx - tests_found[t_slot][1] < 6:
                continue
            cur_test = t_slot
            tests_found[cur_test] = {1: p_idx}
        elif cur_test >= 1:
            tests_found[cur_test].setdefault(part_num, p_idx)

    # Fallback if a P1 header wasn't caught: infer each missing test by looking backwards from RP1
    print(f"  Detected tests: { {t: sorted(v.keys()) for t, v in tests_found.items()} }", flush=True)
    print(f"  Listening keys (1-based pages): { {t: p + 1 for t, p in sorted(listening_keys.items())} }", flush=True)

    book_dir = out_root / "listening_exam" / f"cam{book:02d}"
    book_dir.mkdir(parents=True, exist_ok=True)
    tests_meta = []

    q_ranges = {1: (1, 10), 2: (11, 20), 3: (21, 30), 4: (31, 40)}

    for tnum in sorted(tests_found.keys()):
        pmap = tests_found[tnum]
        if not all(k in pmap for k in (1, 2, 3, 4)):
            print(f"  SKIP Test {tnum}: missing part(s) {sorted(set((1,2,3,4)) - set(pmap.keys()))}", flush=True)
            continue

        # End of Part 4 is the first RP1 page after pmap[4]
        p4_start = pmap[4]
        rp1_after = [r for r in rp1_starts if r > p4_start and r - p4_start <= 4]
        end_p4 = rp1_after[0] if rp1_after else min(p4_start + 1, n)

        parts_out = []
        audio_complete = True
        for part in (1, 2, 3, 4):
            start_idx = pmap[part]
            end_idx = pmap[part + 1] if part < 4 else end_p4
            if end_idx <= start_idx:
                end_idx = start_idx + 1
            # Safety cap: no Listening Part exceeds 3 pages
            end_idx = min(end_idx, start_idx + 3, n)
            page_files = []
            for k, pg_idx in enumerate(range(start_idx, end_idx), start=1):
                fn = f"t{tnum}_p{part}_pg{k}.jpg"
                _save_jpeg(doc[pg_idx], book_dir / fn, dpi=135, quality=82)
                page_files.append(fn)

            track_id = f"cam{book:02d}_t{tnum}_p{part}"
            mp3_path = out_root / f"cam{book:02d}" / f"t{tnum}_p{part}.mp3"
            has_audio = mp3_path.is_file()
            if not has_audio:
                audio_complete = False
            q_start, q_end = q_ranges[part]
            parts_out.append({
                "part": part,
                "trackId": track_id,
                "hasAudio": has_audio,
                "qStart": q_start,
                "qEnd": q_end,
                "pages": page_files,
            })

        # Extract Answer Key page (image + parsed Q1-40)
        key_fn = ""
        answers: dict[str, str] = {}
        key_idx = listening_keys.get(tnum)
        if key_idx is not None and 0 <= key_idx < n:
            key_fn = f"t{tnum}_key.jpg"
            _save_jpeg(doc[key_idx], book_dir / key_fn, dpi=150, quality=85)
            key_txt = _extract_key_text_two_column(doc[key_idx], scanned=scanned, dpi=175)
            answers = _parse_listening_answer_key(key_txt)
            # If scanned PDF parsed very few answers, try higher DPI
            if scanned and len(answers) < 36:
                key_txt2 = _extract_key_text_two_column(doc[key_idx], scanned=True, dpi=220)
                ans2 = _parse_listening_answer_key(key_txt2)
                if len(ans2) > len(answers):
                    answers = ans2

        test_id = f"cam{book:02d}_t{tnum}"
        test_obj = {
            "id": test_id,
            "book": book,
            "test": tnum,
            "title": f"Cambridge IELTS {book} — Test {tnum}",
            "isScanned": scanned,
            "audioComplete": audio_complete,
            "hasAnswerKey": bool(key_fn or answers),
            "answerCount": len(answers),
            "keyImage": key_fn,
            "answers": answers,
            "parts": parts_out,
        }
        (book_dir / f"t{tnum}.json").write_text(
            json.dumps(test_obj, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(
            f"  OK {test_id}: audioComplete={audio_complete} answers={len(answers)}/40 "
            f"pages={[len(p['pages']) for p in parts_out]}",
            flush=True,
        )
        tests_meta.append({
            "id": test_id,
            "book": book,
            "test": tnum,
            "title": test_obj["title"],
            "isScanned": scanned,
            "audioComplete": audio_complete,
            "hasAnswerKey": test_obj["hasAnswerKey"],
            "answerCount": len(answers),
            "partCounts": [len(p["pages"]) for p in parts_out],
        })

    doc.close()
    return {"book": book, "title": f"Cambridge IELTS {book}", "isScanned": scanned, "tests": tests_meta}


def rebuild_index(out_root: Path):
    base = out_root / "listening_exam"
    base.mkdir(parents=True, exist_ok=True)
    books_out = []
    total_tests = 0
    for bdir in sorted(base.glob("cam[0-9][0-9]")):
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
                "partCounts": [len(p.get("pages", [])) for p in obj.get("parts", [])],
            })
        if tests_meta:
            total_tests += len(tests_meta)
            books_out.append({
                "book": book,
                "title": f"Cambridge IELTS {book}",
                "isScanned": scanned,
                "tests": tests_meta,
            })
    idx = {
        "version": 1,
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "totalTests": total_tests,
        "books": books_out,
    }
    (base / "index.json").write_text(json.dumps(idx, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote index.json: {total_tests} tests across {len(books_out)} books.", flush=True)


def reparse_keys_only(book: int, pdf_path: Path | None, out_root: Path):
    """Fast 2-column re-parse of existing key pages without re-rendering question pages."""
    book_dir = out_root / "listening_exam" / f"cam{book:02d}"
    if not book_dir.is_dir():
        return
    native_doc = None
    scanned = True
    if pdf_path and pdf_path.is_file():
        native_doc = fitz.open(str(pdf_path))
        scanned = _is_scanned_pdf(native_doc)
    try:
        # For native text PDFs, locate key page numbers quickly
        native_key_pages: dict[int, int] = {}
        if native_doc is not None and not scanned:
            for i in range(max(80, len(native_doc) // 2), len(native_doc)):
                c = _compact((native_doc[i].get_text("text") or "")[:500])
                if "ANSWERKEY" in c and "LISTENING" in c and "READINGPASSAGE1" not in c:
                    m_t = re.search(r"TEST([1-4])", c)
                    if m_t:
                        native_key_pages.setdefault(int(m_t.group(1)), i)

        for tj in sorted(book_dir.glob("t[1-4].json")):
            obj = json.loads(tj.read_text(encoding="utf-8"))
            tnum = int(obj["test"])
            old_ans = obj.get("answers", {}) or {}
            key_fn = obj.get("keyImage", "")
            key_img = book_dir / key_fn if key_fn else None

            if key_img and key_img.is_file():
                txt = _extract_key_text_from_image(key_img, dpi_scale=1.2)
                new_ans = _parse_listening_answer_key(txt)
                if len(new_ans) < 38:
                    txt2 = _extract_key_text_from_image(key_img, dpi_scale=1.45)
                    ans2 = _parse_listening_answer_key(txt2)
                    if len(ans2) > len(new_ans):
                        new_ans = ans2
            elif native_doc is not None and not scanned and tnum in native_key_pages:
                txt = _extract_key_text_two_column(native_doc[native_key_pages[tnum]], scanned=False)
                new_ans = _parse_listening_answer_key(txt)
            else:
                continue

            # Regression guard: only overwrite if new_ans >= old_ans
            if len(new_ans) >= len(old_ans):
                obj["answers"] = new_ans
                obj["answerCount"] = len(new_ans)
                tj.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
                print(f"  {obj['id']}: {len(old_ans)} -> {len(new_ans)}/40", flush=True)
            else:
                print(f"  {obj['id']}: kept {len(old_ans)}/40 (new had {len(new_ans)})", flush=True)
    finally:
        if native_doc is not None:
            native_doc.close()


def main():
    ap = argparse.ArgumentParser(description="Extract Cambridge IELTS Listening Exam pages & answer keys.")
    ap.add_argument("--cam-dir", default="/home/huy/Documents/CAM")
    ap.add_argument("--out-dir", default="/home/huy/Code/04_Personal/ielts-hub/data/ielts-pack")
    ap.add_argument("--books", nargs="+", type=int, default=[15, 16, 17, 18, 19])
    ap.add_argument("--keys-only", action="store_true", help="Re-parse existing answer key images/pages only.")
    args = ap.parse_args()

    cam_dir = Path(args.cam_dir)
    out_root = Path(args.out_dir)
    t0 = time.time()
    for b in args.books:
        pdf = _find_pdf(cam_dir, b)
        if args.keys_only:
            print(f"Cam {b}: re-parsing answer keys (2-column)...", flush=True)
            reparse_keys_only(b, pdf, out_root)
            continue
        if not pdf:
            print(f"Cam {b}: PDF not found, skipping.", flush=True)
            continue
        extract_book(b, pdf, out_root)
    rebuild_index(out_root)
    print(f"Done in {time.time() - t0:.1f}s.", flush=True)


if __name__ == "__main__":
    main()
