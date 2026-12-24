#!/usr/bin/env python3
"""Local CPU OCR extractor for Cambridge IELTS PDFs -> Writing prompts + Task 1 charts PNG + Speaking cues.

Uses PyMuPDF (`fitz`) for native text PDFs (e.g., Cam 18) and falls back automatically
to `rapidocr-onnxruntime` on CPU for scanned PDFs (e.g., Cam 15-17, 19, 7-14).
Runs strictly on CPU so it never competes with GPU `faster-whisper` audio conversion.
0 API quota!

Outputs:
  <out-dir>/charts/camXX_tY_task1.png
  <out-dir>/prompts.json
"""
from __future__ import annotations

import argparse
import json
import re
import tempfile
import time
import zipfile
from pathlib import Path

import fitz
import numpy as np

_OCR_ENGINE = None


def get_ocr():
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR
        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def page_text_auto(page: fitz.Page, dpi: int = 150) -> tuple[str, bool]:
    """Return (text, used_ocr) for a PDF page."""
    native = page.get_text("text") or ""
    non_ws = len(re.sub(r"\s+", "", native))
    if non_ws >= 120:
        return native, False
    # Scanned image page -> render grayscale PNG/numpy and run CPU RapidOCR
    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csRGB)
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    ocr = get_ocr()
    res, _ = ocr(arr)
    if not res:
        return "", True
    lines = [item[1] for item in res if len(item) >= 2 and item[1]]
    return "\n".join(lines), True


def clean_prompt_text(raw: str) -> str:
    s = raw.replace("\r", "\n")
    s = re.sub(r"https?://\S+", "", s)
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    # Remove isolated page number lines
    lines = [ln.strip() for ln in s.splitlines() if ln.strip() and not re.fullmatch(r"\d{1,3}", ln.strip())]
    return "\n".join(lines).strip()[:2200]


def guess_task1_type(text: str) -> str:
    low = text.lower()
    if "line graph" in low or "graph below" in low:
        return "Line graph"
    if "bar chart" in low or "chart below" in low:
        return "Bar chart"
    if "pie chart" in low:
        return "Pie chart"
    if "table below" in low or "table shows" in low or "table gives" in low:
        return "Table"
    if "map" in low or "plan below" in low:
        return "Map"
    if "diagram" in low or "process" in low or "cycle" in low:
        return "Process"
    return "Task 1"


def guess_task2_type(text: str) -> str:
    low = text.lower()
    if "advantages" in low and "disadvantages" in low:
        return "Advantages / Disadvantages"
    if "discuss both" in low:
        return "Discussion"
    if "agree or disagree" in low or "positive or negative" in low:
        return "Opinion"
    if "causes" in low or "solutions" in low or "measures" in low:
        return "Problem / Solution"
    return "Task 2"


def find_book_pdf(cam_dir: Path, book: int, tmp: Path) -> Path | None:
    if book == 15:
        p = cam_dir / "Cam 15" / "Cam15_Group Pass Ielts.pdf"
        return p if p.is_file() else None
    if book == 16:
        p = cam_dir / "CAM 16" / "PDF_CAM 16.pdf"
        return p if p.is_file() else None
    if book == 17:
        p = cam_dir / "CAM 17" / "Cambridge 17.pdf"
        return p if p.is_file() else None
    if book == 18:
        p = cam_dir / "Cam 18" / "Cam 18.pdf"
        return p if p.is_file() else None
    if book == 19:
        p = cam_dir / "JOY ENGLISH 19" / "Cam 19 Academic JOY ENGLISH.pdf"
        return p if p.is_file() else None
    return None


def _save_chart_png(page: fitz.Page, out_path: Path, dpi: int = 135):
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csRGB)
    pix.save(str(out_path))


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", (text or "").upper())


def _is_writing_task1_header(text: str) -> bool:
    c = _compact(text[:450])
    if "READINGPASSAGE" in c:
        return False
    return "WRITINGTASK1" in c or ("ABOUT20MINUTESONTHISTASK" in c)


def _is_writing_task2_header(text: str) -> bool:
    c = _compact(text[:450])
    return "WRITINGTASK2" in c or "ABOUT40MINUTES" in c


def _is_speaking_header(text: str) -> bool:
    c = _compact(text[:450])
    return "SPEAKING" in c and ("PART1" in c or "PART2" in c)


def _is_audioscript_section(text: str) -> bool:
    c = _compact(text[:240])
    return "AUDIOSCRIPTS" in c or "SAMPLEWRITINGANSWERS" in c or "ANSWERKEYS" in c


def extract_book(book: int, pdf_path: Path, charts_dir: Path) -> dict:
    """Scan a Cambridge Academic PDF sequentially, extracting Writing T1/T2 + charts + Speaking cues."""
    doc = fitz.open(str(pdf_path))
    n_pages = len(doc)
    print(f"Cam {book}: scanning {n_pages} pages from {pdf_path.name}...", flush=True)

    # First check if native text exists globally (fast path vs scanned PDF)
    sample_chars = 0
    for i in range(min(25, n_pages)):
        sample_chars += len(re.sub(r"\s+", "", doc[i].get_text("text") or ""))
    is_scanned = sample_chars < 1500
    print(f"  mode: {'RapidOCR (CPU scanned PDF)' if is_scanned else 'native text'}", flush=True)

    task1_out = []
    task2_out = []
    speaking_out = []
    seen_t1 = set()
    seen_t2 = set()
    seen_sp = set()

    current_test = 0
    ocr_pages = 0

    for i in range(n_pages):
        page = doc[i]
        # Skip front-matter covers/TOC and back-matter beyond typical 4 tests
        if is_scanned and i < 6:
            continue
        txt, used_ocr = page_text_auto(page, dpi=150)
        if used_ocr:
            ocr_pages += 1
        if not txt:
            continue

        head_up = txt[:240].upper()
        if current_test >= 4 and _is_audioscript_section(txt):
            print(f"  reached end-matter at page {i + 1}; stopping scan.", flush=True)
            break

        # Detect explicit Test N header (e.g. "Test 1", "TEST 2")
        m_test = re.search(r"\bTEST\s*([1-4])\b", head_up)
        if m_test and ("LISTENING" in head_up or "READING" in head_up or "WRITING" in head_up or len(txt) < 120):
            tnum = int(m_test.group(1))
            if tnum > current_test:
                current_test = tnum
                print(f"  -> Test {current_test} (page {i + 1})", flush=True)

        # Infer Writing Task 1 page (also bumps test number if page header missed)
        tc = _compact(txt)
        if _is_writing_task1_header(txt) and ("SUMMARISE" in tc or "SUMMARIZE" in tc or "150WORDS" in tc or "REPORT" in tc):
            tnum = len(seen_t1) + 1 if current_test == 0 else current_test
            if tnum <= 4 and tnum not in seen_t1:
                seen_t1.add(tnum)
                if tnum > current_test:
                    current_test = tnum
                chart_file = f"cam{book:02d}_t{tnum}_task1.png"
                _save_chart_png(page, charts_dir / chart_file, dpi=135)
                cleaned = clean_prompt_text(txt)
                task1_out.append({
                    "id": f"cam{book:02d}_t{tnum}_t1",
                    "book": book,
                    "test": tnum,
                    "title": f"Cam {book} · Test {tnum} · Task 1",
                    "type": guess_task1_type(cleaned),
                    "camRef": f"Cambridge {book} · Test {tnum}",
                    "prompt": cleaned,
                    "chartFile": chart_file,
                })
                print(f"    [+] Writing Task 1: Cam {book} T{tnum} (page {i + 1}, chart={chart_file})", flush=True)
                continue

        # Writing Task 2
        if _is_writing_task2_header(txt) and ("250WORDS" in tc or "FOLLOWINGTOPIC" in tc):
            tnum = len(seen_t2) + 1 if current_test == 0 else current_test
            if tnum <= 4 and tnum not in seen_t2:
                seen_t2.add(tnum)
                cleaned = clean_prompt_text(txt)
                task2_out.append({
                    "id": f"cam{book:02d}_t{tnum}_t2",
                    "book": book,
                    "test": tnum,
                    "title": f"Cam {book} · Test {tnum} · Task 2",
                    "type": guess_task2_type(cleaned),
                    "camRef": f"Cambridge {book} · Test {tnum}",
                    "prompt": cleaned,
                })
                print(f"    [+] Writing Task 2: Cam {book} T{tnum} (page {i + 1})", flush=True)
                continue

        # Speaking cue page
        if _is_speaking_header(txt) and ("YOUSHOULDSAY" in tc or "EXAMINER" in tc):
            tnum = len(seen_sp) + 1 if current_test == 0 else current_test
            if tnum <= 4 and tnum not in seen_sp:
                seen_sp.add(tnum)
                speaking_out.append({
                    "id": f"cam{book:02d}_t{tnum}_sp",
                    "book": book,
                    "test": tnum,
                    "camRef": f"Cambridge {book} · Test {tnum}",
                    "raw": clean_prompt_text(txt),
                })
                print(f"    [+] Speaking: Cam {book} T{tnum} (page {i + 1})", flush=True)

    doc.close()
    print(f"Cam {book} done: T1={len(task1_out)}, T2={len(task2_out)}, Sp={len(speaking_out)} (ocr_pages={ocr_pages})", flush=True)
    return {"writingTask1": task1_out, "writingTask2": task2_out, "speaking": speaking_out}


def merge_prompts(out_path: Path, new_data: dict, books_replaced: set[int]):
    existing = {"version": 1, "generatedAt": "", "writingTask1": [], "writingTask2": [], "speaking": []}
    if out_path.is_file():
        try:
            existing = json.loads(out_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    for key in ("writingTask1", "writingTask2", "speaking"):
        kept = [x for x in existing.get(key, []) if int(x.get("book") or 0) not in books_replaced]
        kept.extend(new_data.get(key, []))
        kept.sort(key=lambda x: (int(x.get("book") or 0), int(x.get("test") or 0)))
        existing[key] = kept
    existing["version"] = 1
    existing["generatedAt"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    tmp = out_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(out_path)
    return existing


def main():
    ap = argparse.ArgumentParser(description="Extract Writing prompts/charts & Speaking cues from Cam PDFs (0 quota)")
    ap.add_argument("--cam-dir", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--books", type=int, nargs="+", default=[18, 19])
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    cam_dir = Path(args.cam_dir)
    out_dir = Path(args.out_dir)
    charts_dir = out_dir / "charts"
    charts_dir.mkdir(parents=True, exist_ok=True)
    prompts_path = out_dir / "prompts.json"

    already_books = set()
    if prompts_path.is_file() and not args.force:
        try:
            old = json.loads(prompts_path.read_text(encoding="utf-8"))
            already_books = {int(x.get("book") or 0) for x in old.get("writingTask1", [])}
        except Exception:
            pass

    collected = {"writingTask1": [], "writingTask2": [], "speaking": []}
    replaced = set()
    with tempfile.TemporaryDirectory(prefix="cam_pdf_") as tmp_str:
        tmp = Path(tmp_str)
        for b in args.books:
            if b in already_books and not args.force:
                print(f"Cam {b}: already extracted (use --force to redo).")
                continue
            pdf = find_book_pdf(cam_dir, b, tmp)
            if not pdf:
                print(f"Cam {b}: PDF not found, skipping.")
                continue
            res = extract_book(b, pdf, charts_dir)
            for k in ("writingTask1", "writingTask2", "speaking"):
                collected[k].extend(res[k])
            replaced.add(b)

    if replaced:
        merged = merge_prompts(prompts_path, collected, replaced)
        print(f"PROMPTS SAVED: T1={len(merged['writingTask1'])}, T2={len(merged['writingTask2'])}, Sp={len(merged['speaking'])} -> {prompts_path}")
    else:
        print("Nothing new to extract.")


if __name__ == "__main__":
    main()
