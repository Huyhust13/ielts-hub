#!/usr/bin/env python3
"""Local CPU Cambridge IELTS Reading extractor (0 API quota).

Extracts Reading Passages 1-3 (rendered JPEG pages + native text when available)
and official Reading Answer Keys (key image + parsed Q1-40 dict) into:
  <out-dir>/reading/index.json
  <out-dir>/reading/camXX/tY.json
  <out-dir>/reading/camXX/tY_pZ_pgK.jpg
  <out-dir>/reading/camXX/tY_key.jpg

Speed optimization for scanned PDFs:
- Native text PDFs (e.g. Cam 18): reads full text directly (<0.01s/page).
- Scanned PDFs (Cam 15, 16, 17, 19): runs CPU RapidOCR ONLY on the top 24%
  header strip to locate Reading Passage 1-3, Writing Task 1, and Answer Keys,
  then runs full-page OCR only on the 4 Reading Answer Key pages!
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
    # PyMuPDF 1.24+/2.x supports jpg_quality directly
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


def _clean_passage_title(text: str, part: int) -> str:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    skip_pats = (
        r"^test\s*[1-4]$", r"^reading$", r"^reading\s*passage\s*[1-3]$",
        r"^you should spend", r"^questions?\s*\d+", r"^passage\s*[1-3]",
        r"^https?://", r"^\d+$",
    )
    for ln in lines[:12]:
        low = ln.lower()
        if any(re.search(p, low) for p in skip_pats):
            continue
        if 4 <= len(ln) <= 95:
            return ln
    return f"Reading Passage {part}"


def _clean_text_block(raw: str) -> str:
    s = raw.replace("\r", "\n")
    s = re.sub(r"https?://\S+", "", s)
    lines = [ln.strip() for ln in s.splitlines()]
    out = []
    for ln in lines:
        if not ln:
            if out and out[-1] != "":
                out.append("")
            continue
        if re.fullmatch(r"\d{1,3}", ln):
            continue
        out.append(ln)
    return "\n".join(out).strip()


def _parse_answer_key_text(text: str) -> dict[str, str]:
    """Parse numbered IELTS Reading answers (1..40) from Cambridge answer key pages."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    answers: dict[str, str] = {}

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
            "LISTENING AND READING", "IN EITHER ORDER", "WRITING",
        ))

    # Pass 1: inline "12 FALSE" or "1. lettuces"
    for ln in lines:
        m = re.match(r"^(\d{1,2})[\.\)\s]+([A-Za-z0-9(\"'£$].*)$", ln)
        if m:
            q = int(m.group(1))
            val = m.group(2).strip()
            if 1 <= q <= 40 and val and not _is_noise_ans(val) and len(val) <= 45:
                # Ignore score ranges like "18-26"
                if not re.fullmatch(r"\d+\s*[-–]\s*\d+", val):
                    answers[str(q)] = _clean_ans(val)

    # Pass 2: stacked pairs ("1\nlettuces") common in PyMuPDF extraction
    i = 0
    while i < len(lines) - 1:
        ln = lines[i]
        if re.fullmatch(r"\d{1,2}", ln):
            q = int(ln)
            nxt = lines[i + 1]
            if 1 <= q <= 40 and str(q) not in answers and not re.fullmatch(r"\d{1,2}", nxt):
                if not _is_noise_ans(nxt) and len(nxt) <= 45 and not re.fullmatch(r"\d+\s*[-–]\s*\d+", nxt):
                    answers[str(q)] = _clean_ans(nxt)
                    i += 2
                    continue
        i += 1

    # Return only valid range keys sorted
    return {str(q): answers[str(q)] for q in range(1, 41) if str(q) in answers}


def _scan_headers(doc: fitz.Document, scanned: bool) -> list[dict]:
    headers = []
    for i in range(len(doc)):
        page = doc[i]
        if scanned:
            rect = page.rect
            clip = fitz.Rect(0, 0, rect.width, rect.height * 0.25)
            txt = _ocr_page(page, dpi=125, clip=clip)
        else:
            txt = (page.get_text("text") or "")[:600]
        c = _compact(txt)
        headers.append({"page_idx": i, "text": txt, "compact": c})
    return headers


def extract_book(book: int, pdf_path: Path, out_root: Path) -> dict:
    doc = fitz.open(str(pdf_path))
    n = len(doc)
    scanned = _is_scanned_pdf(doc)
    print(f"Cam {book}: {n} pages | mode={'RapidOCR header-strip' if scanned else 'native text'}", flush=True)

    headers = _scan_headers(doc, scanned)

    # Locate Reading Passage 1, 2, 3 starts and Writing Task 1 starts
    rp_starts: list[tuple[int, int]] = []   # (page_idx, part_num)
    w1_starts: list[int] = []
    key_pages: list[tuple[int, int]] = []   # (page_idx, test_num)

    for h in headers:
        idx, c = h["page_idx"], h["compact"]
        # Skip TOC / introduction pages near front
        if idx < 5:
            continue
        if "ANSWERKEY" in c and "READING" in c and "LISTENING" not in c[:80].replace("LISTENINGANDREADING", ""):
            m_t = re.search(r"TEST([1-4])", c)
            if m_t:
                key_pages.append((idx, int(m_t.group(1))))
            continue
        if "READINGPASSAGE1" in c and "BASED" not in c[:120].replace("BASEDONREADINGPASSAGE", ""):
            if "QUESTIONS1-13" in c or "ABOUT20MINUTES" in c:
                if not rp_starts or idx - rp_starts[-1][0] >= 2:
                    rp_starts.append((idx, 1))
        elif "READINGPASSAGE2" in c:
            if "QUESTIONS14-26" in c or "ABOUT20MINUTES" in c:
                if not rp_starts or idx - rp_starts[-1][0] >= 2:
                    rp_starts.append((idx, 2))
        elif "READINGPASSAGE3" in c:
            if "QUESTIONS27-40" in c or "ABOUT20MINUTES" in c:
                if not rp_starts or idx - rp_starts[-1][0] >= 2:
                    rp_starts.append((idx, 3))
        elif "WRITINGTASK1" in c and "READINGPASSAGE" not in c:
            w1_starts.append(idx)

    # Group RP1 -> RP2 -> RP3 sequentially into tests 1..4
    tests_found: dict[int, dict[int, int]] = {}
    tnum = 0
    for pidx, part in rp_starts:
        if part == 1:
            tnum += 1
            if tnum > 4:
                break
            tests_found.setdefault(tnum, {})[1] = pidx
        elif tnum in (1, 2, 3, 4) and part not in tests_found.get(tnum, {}):
            tests_found.setdefault(tnum, {})[part] = pidx

    # Also catch Reading Answer Keys in scanned books where "READING" might be slightly lower
    if scanned and len(key_pages) < 4 and n > 100:
        for i in range(max(0, n - 35), n):
            if any(kp[0] == i for kp in key_pages):
                continue
            txt = headers[i]["text"]
            c = _compact(txt)
            if ("TEST1" in c or "TEST2" in c or "TEST3" in c or "TEST4" in c) and "READING" in c and "SAMPLEWRITING" not in c:
                m_t = re.search(r"TEST([1-4])", c)
                if m_t and "ANSWERKEY" in c:
                    tn = int(m_t.group(1))
                    if tn not in {kp[1] for kp in key_pages}:
                        # Ensure it's Reading key, not Listening key
                        if "LISTENING" not in c.replace("LISTENINGANDREADING", ""):
                            key_pages.append((i, tn))

    key_map = {}
    for pidx, tn in key_pages:
        key_map.setdefault(tn, pidx)

    print(f"  found tests={sorted(tests_found)} | answer keys={sorted(key_map)}", flush=True)

    book_dir = out_root / f"cam{book:02d}"
    book_dir.mkdir(parents=True, exist_ok=True)
    test_summaries = []

    for tn in sorted(tests_found):
        pmap = tests_found[tn]
        if 1 not in pmap or 2 not in pmap or 3 not in pmap:
            print(f"  WARN: Cam {book} Test {tn} incomplete passages: {pmap}")
            continue
        p1_start, p2_start, p3_start = pmap[1], pmap[2], pmap[3]
        # End of Passage 3 is the first Writing Task 1 page after p3_start (max +6 pages)
        p3_end = min(n, p3_start + 5)
        for widx in w1_starts:
            if p3_start < widx <= p3_start + 7:
                p3_end = widx
                break

        ranges = [
            (1, p1_start, p2_start, 1, 13),
            (2, p2_start, p3_start, 14, 26),
            (3, p3_start, p3_end, 27, 40),
        ]

        passages = []
        for part, s_idx, e_idx, qs, qe in ranges:
            page_files = []
            passage_chunks = []
            question_chunks = []
            in_questions = False
            title = f"Reading Passage {part}"
            for k, pg_i in enumerate(range(s_idx, e_idx), start=1):
                fname = f"t{tn}_p{part}_pg{k}.jpg"
                _save_jpeg(doc[pg_i], book_dir / fname, dpi=135, quality=82)
                page_files.append(fname)
                if not scanned:
                    raw = doc[pg_i].get_text("text") or ""
                    if k == 1:
                        title = _clean_passage_title(raw, part)
                    # Split passage text vs questions text once "Questions N-M" starts
                    if not in_questions:
                        m_q = re.search(r"\n\s*Questions?\s+" + str(qs) + r"\s*[-–]", raw, re.IGNORECASE)
                        if not m_q:
                            m_q = re.search(r"\bQuestions?\s+" + str(qs) + r"\s*[-–]\s*\d+", raw, re.IGNORECASE)
                        if m_q and (k >= 2 or m_q.start() > 500):
                            passage_chunks.append(_clean_text_block(raw[:m_q.start()]))
                            question_chunks.append(_clean_text_block(raw[m_q.start():]))
                            in_questions = True
                        else:
                            passage_chunks.append(_clean_text_block(raw))
                    else:
                        question_chunks.append(_clean_text_block(raw))

            p_text = "\n\n".join(c for c in passage_chunks if c)
            q_text = "\n\n".join(c for c in question_chunks if c)
            passages.append({
                "id": f"p{part}",
                "part": part,
                "title": title,
                "qStart": qs,
                "qEnd": qe,
                "hasText": bool(not scanned and len(p_text) > 300),
                "passageText": p_text if not scanned else "",
                "questionsText": q_text if not scanned else "",
                "pages": page_files,
            })

        # Answer Key extraction
        key_image = ""
        answers = {}
        if tn in key_map:
            kp_idx = key_map[tn]
            key_image = f"t{tn}_key.jpg"
            _save_jpeg(doc[kp_idx], book_dir / key_image, dpi=145, quality=85)
            key_txt = doc[kp_idx].get_text("text") if not scanned else _ocr_page(doc[kp_idx], dpi=165)
            answers = _parse_answer_key_text(key_txt or "")
            print(f"    Cam {book} T{tn}: key page {kp_idx + 1} -> {len(answers)}/40 answers parsed", flush=True)
        else:
            print(f"    Cam {book} T{tn}: no answer key page in this PDF", flush=True)

        test_id = f"cam{book:02d}_t{tn}"
        payload = {
            "id": test_id,
            "book": book,
            "test": tn,
            "title": f"Cam {book} · Test {tn}",
            "isScanned": scanned,
            "passages": passages,
            "hasAnswerKey": bool(key_image or answers),
            "answerCount": len(answers),
            "keyImage": key_image,
            "answers": answers,
        }
        (book_dir / f"t{tn}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        test_summaries.append({
            "id": test_id,
            "test": tn,
            "title": f"Test {tn}",
            "isScanned": scanned,
            "hasText": any(p["hasText"] for p in passages),
            "hasAnswerKey": payload["hasAnswerKey"],
            "answerCount": len(answers),
            "passages": [
                {"id": p["id"], "part": p["part"], "title": p["title"],
                 "qStart": p["qStart"], "qEnd": p["qEnd"], "pageCount": len(p["pages"])}
                for p in passages
            ],
        })

    doc.close()
    return {"book": book, "title": f"Cambridge IELTS {book}", "tests": test_summaries}


def rebuild_index(out_root: Path):
    books = []
    total_tests = 0
    for bdir in sorted(out_root.glob("cam[0-9][0-9]")):
        if not bdir.is_dir():
            continue
        bnum = int(bdir.name[3:])
        tests = []
        for tf in sorted(bdir.glob("t[1-4].json")):
            d = json.loads(tf.read_text(encoding="utf-8"))
            total_tests += 1
            tests.append({
                "id": d["id"],
                "test": d["test"],
                "title": f"Test {d['test']}",
                "isScanned": d.get("isScanned", True),
                "hasText": any(p.get("hasText") for p in d.get("passages", [])),
                "hasAnswerKey": bool(d.get("hasAnswerKey")),
                "answerCount": d.get("answerCount", 0),
                "passages": [
                    {"id": p["id"], "part": p["part"], "title": p["title"],
                     "qStart": p["qStart"], "qEnd": p["qEnd"], "pageCount": len(p.get("pages", []))}
                    for p in d.get("passages", [])
                ],
            })
        if tests:
            books.append({"book": bnum, "title": f"Cambridge IELTS {bnum}", "tests": tests})

    idx = {
        "version": 1,
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "totalTests": total_tests,
        "books": books,
    }
    tmp = out_root / "index.json.tmp"
    tmp.write_text(json.dumps(idx, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(out_root / "index.json")
    return idx


def main():
    ap = argparse.ArgumentParser(description="Extract Cambridge Reading passages & answer keys (0 quota)")
    ap.add_argument("--cam-dir", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--books", type=int, nargs="+", default=[15, 16, 17, 18, 19])
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    cam_dir = Path(args.cam_dir)
    out_root = Path(args.out_dir) / "reading"
    out_root.mkdir(parents=True, exist_ok=True)

    for b in args.books:
        bdir = out_root / f"cam{b:02d}"
        if not args.force and (bdir / "t1.json").is_file():
            print(f"Cam {b}: already extracted (use --force to redo).")
            continue
        pdf = _find_pdf(cam_dir, b)
        if not pdf:
            print(f"Cam {b}: PDF not found, skipping.")
            continue
        extract_book(b, pdf, out_root)
        idx = rebuild_index(out_root)
        print(f"  [reading index updated: {idx['totalTests']} tests total]", flush=True)

    idx = rebuild_index(out_root)
    print(f"READING INDEX SAVED: {idx['totalTests']} tests across {len(idx['books'])} books -> {out_root / 'index.json'}")


if __name__ == "__main__":
    main()
