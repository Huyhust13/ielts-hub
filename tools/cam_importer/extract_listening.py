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


def _parse_listening_answer_key(text: str) -> dict[str, str]:
    """Parse numbered IELTS Listening answers (1..40), including paired '11 & 12 ... A, E'."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    answers: dict[str, str] = {}

    # Pass 0: paired two-letter lines like "11 & 12 IN EITHER ORDER A, E" or "11, 12 A, E"
    for i, ln in enumerate(lines):
        m_pair = re.match(r"^(\d{1,2})\s*(?:&|and|,)\s*(\d{1,2})\b(.*)$", ln, re.IGNORECASE)
        if m_pair:
            q1, q2 = int(m_pair.group(1)), int(m_pair.group(2))
            rest = m_pair.group(3)
            if 1 <= q1 <= 40 and 1 <= q2 <= 40 and abs(q2 - q1) == 1:
                search_chunk = rest
                if not re.search(r"\b[A-J]\s*[,/&]\s*[A-J]\b", search_chunk, re.IGNORECASE):
                    if i + 1 < len(lines):
                        search_chunk += " " + lines[i + 1]
                letters = re.findall(r"\b([A-J])\b", search_chunk.upper())
                # Filter out stray single letters from "IN EITHER ORDER" (none match A-J except none, safe!)
                # Prefer explicit comma/slash/ampersand pair first
                m_let = re.search(r"\b([A-J])\s*(?:,|/|&|AND)\s*([A-J])\b", search_chunk.upper())
                if m_let:
                    pair_val = f"{m_let.group(1)} / {m_let.group(2)}"
                    answers[str(q1)] = pair_val
                    answers[str(q2)] = pair_val
                elif len(letters) == 2:
                    pair_val = f"{letters[0]} / {letters[1]}"
                    answers[str(q1)] = pair_val
                    answers[str(q2)] = pair_val

    # Pass 1: inline "12 FALSE" or "1. harbour" or "11 B"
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

    # Pass 2: stacked pairs ("1\nDwyer") common in PyMuPDF / OCR extraction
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

    # Also handle paired "A, E" written directly after "11 & 12" with stacked "IN EITHER ORDER"
    for i, ln in enumerate(lines):
        if "IN EITHER ORDER" in ln.upper() or "EITHER ORDER" in ln.upper():
            # look backward up to 3 lines for q numbers, forward up to 2 for letters
            ctx = " ".join(lines[max(0, i - 3):min(len(lines), i + 3)]).upper()
            m_q = re.search(r"\b(\d{1,2})\s*(?:&|AND|,|-|–)\s*(\d{1,2})\b", ctx)
            m_l = re.search(r"\b([A-J])\s*(?:,|/|&|AND)\s*([A-J])\b", ctx)
            if m_q and m_l:
                q1, q2 = int(m_q.group(1)), int(m_q.group(2))
                if 1 <= q1 <= 40 and 1 <= q2 <= 40 and abs(q2 - q1) == 1:
                    pair_val = f"{m_l.group(1)} / {m_l.group(2)}"
                    if str(q1) not in answers:
                        answers[str(q1)] = pair_val
                    if str(q2) not in answers:
                        answers[str(q2)] = pair_val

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

    part_starts: list[tuple[int, int]] = []    # (page_idx, part_num 1..4)
    rp1_starts: list[int] = []
    listening_keys: dict[int, int] = {}        # test_num -> page_idx
    reading_keys: dict[int, int] = {}          # test_num -> page_idx

    for h in headers:
        idx, c = h["page_idx"], h["compact"]
        if idx < 5:
            continue

        # Answer key pages (usually near back of book, after page 100)
        if idx >= max(80, n // 2) and ("ANSWERKEY" in c or ("TEST" in c and "PART1" in c and "QUESTIONS1-10" in c and "AUDIOSCRIPT" not in c)):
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
        if idx >= max(80, n // 2) and "READINGPASSAGE1" in c and ("QUESTIONS1-13" in c or "ANSWER" in c):
            m_t = re.search(r"TEST([1-4])", c)
            if m_t:
                reading_keys.setdefault(int(m_t.group(1)), idx)
            continue

        # Skip audioscript / answer key area for test question pages
        if idx >= int(n * 0.78):
            continue

        # Reading Passage 1 marks the end of Listening Part 4
        if "READINGPASSAGE1" in c and ("QUESTIONS1-13" in c or "ABOUT20MINUTES" in c):
            if not rp1_starts or idx - rp1_starts[-1] >= 10:
                rp1_starts.append(idx)
            continue

        # Detect Listening Part 1..4 / Section 1..4
        if (("PART1" in c or "SECTION1" in c) and ("QUESTIONS1-10" in c or "QUESTIONS1-" in c or "LISTENING" in c)):
            if not part_starts or idx - part_starts[-1][0] >= 1:
                if "PART1" in c or "SECTION1" in c:
                    if not ("PART2" in c or "PART3" in c or "PART4" in c):
                        part_starts.append((idx, 1))
                        continue
        if (("PART2" in c or "SECTION2" in c) and ("QUESTIONS11" in c or "LISTENING" in c)):
            if not part_starts or idx - part_starts[-1][0] >= 1:
                part_starts.append((idx, 2))
                continue
        if (("PART3" in c or "SECTION3" in c) and ("QUESTIONS21" in c or "LISTENING" in c)):
            if not part_starts or idx - part_starts[-1][0] >= 1:
                part_starts.append((idx, 3))
                continue
        if (("PART4" in c or "SECTION4" in c) and ("QUESTIONS31" in c or "LISTENING" in c)):
            if not part_starts or idx - part_starts[-1][0] >= 1:
                part_starts.append((idx, 4))
                continue

    # Fallback: if Reading key page exists for test t and Listening key missing, check p - 1
    for tnum, r_idx in sorted(reading_keys.items()):
        if tnum not in listening_keys and r_idx > 0:
            listening_keys[tnum] = r_idx - 1

    # Group sequential P1 -> P2 -> P3 -> P4 starts into Tests 1..4
    tests_found: dict[int, dict[int, int]] = {}
    cur_test = 0
    for p_idx, part_num in part_starts:
        if part_num == 1:
            if cur_test >= 4:
                continue
            # avoid duplicate P1 within 6 pages
            if cur_test >= 1 and 1 in tests_found.get(cur_test, {}) and p_idx - tests_found[cur_test][1] < 6:
                continue
            cur_test += 1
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
            key_txt = _ocr_page(doc[key_idx], dpi=165) if scanned else (doc[key_idx].get_text("text") or "")
            answers = _parse_listening_answer_key(key_txt)
            # If scanned PDF parsed very few answers, try higher DPI
            if scanned and len(answers) < 28:
                key_txt2 = _ocr_page(doc[key_idx], dpi=210)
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


def main():
    ap = argparse.ArgumentParser(description="Extract Cambridge IELTS Listening Exam pages & answer keys.")
    ap.add_argument("--cam-dir", default="/home/huy/Documents/CAM")
    ap.add_argument("--out-dir", default="/home/huy/Code/04_Personal/ielts-hub/data/ielts-pack")
    ap.add_argument("--books", nargs="+", type=int, default=[15, 16, 17, 18, 19])
    args = ap.parse_args()

    cam_dir = Path(args.cam_dir)
    out_root = Path(args.out_dir)
    t0 = time.time()
    for b in args.books:
        pdf = _find_pdf(cam_dir, b)
        if not pdf:
            print(f"Cam {b}: PDF not found, skipping.", flush=True)
            continue
        extract_book(b, pdf, out_root)
    rebuild_index(out_root)
    print(f"Done in {time.time() - t0:.1f}s.", flush=True)


if __name__ == "__main__":
    main()
