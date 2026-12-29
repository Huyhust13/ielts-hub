#!/usr/bin/env python3
"""Local CPU Cambridge IELTS Reading extractor (0 API quota).

Extracts Academic Reading Passages 1-3 (rendered JPEG pages + native text when
available) and official Reading Answer Keys (key image + parsed Q1-40 dict) into:
  <out-dir>/reading/index.json
  <out-dir>/reading/camXX/tY.json
  <out-dir>/reading/camXX/tY_pZ_pgK.jpg
  <out-dir>/reading/camXX/tY_key.jpg

Supports:
- Loose PDFs for Cambridge 15-19
- Nested ZIP/RAR archive `BỘ ĐỀ CAMBRIDGE IELTS 7_14.zip` for Cambridge 7-14
- Native text PDFs (direct text extraction) and scanned PDFs (CPU RapidOCR on
  top 36% header strip + 2-column OCR on Reading Answer Key pages only).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
import time
import zipfile
from pathlib import Path

import fitz
import numpy as np

_OCR = None

ARCHIVE_NAME = "BỘ ĐỀ CAMBRIDGE IELTS 7_14.zip"

ARCHIVE_PDF_MAP = {
    7: ("CAMBRIDGE IELTS 7-13.rar", "CAMBRIDGE IELTS 7-13/Cam 7.rar", "Cambridge ielts 7/Cambridge ielts 7_.pdf"),
    8: ("CAMBRIDGE IELTS 7-13.rar", "CAMBRIDGE IELTS 7-13/Cam 8.rar", "Cambridge ielts 8/Cambridge ielts 8 self_.pdf"),
    9: ("CAMBRIDGE IELTS 7-13.rar", "CAMBRIDGE IELTS 7-13/Cam 9.rar", "Cambridge IELTS 9 Student's Book with Answers - 2013/Cambridge IELTS 9.pdf"),
    10: ("CAMBRIDGE IELTS 7-13.rar", "CAMBRIDGE IELTS 7-13/Cam 10.zip", "Cambridge-IELTS-10/Cambridge-IELTS-10-Ebook.pdf"),
    11: ("CAMBRIDGE IELTS 7-13.rar", "CAMBRIDGE IELTS 7-13/Cam 11.rar", "Cambridge IELTS 11.pdf"),
    12: ("CAMBRIDGE IELTS 7-13.rar", "CAMBRIDGE IELTS 7-13/Cam 12.rar", "Cambridge IELTS 12/Cambridge IELTS 12 PDF.pdf"),
    13: ("CAMBRIDGE IELTS 7-13.rar", "CAMBRIDGE IELTS 7-13/Cam 13.rar", "Cam 13/IELTS Cambridge 13.pdf"),
    14: ("Cambridge IELTS 14.rar", None, "Cambridge IELTS 14_Daisy/Cambridge IELTS 14.pdf"),
}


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


def _ocr_key_two_col(page: fitz.Page, dpi: int = 165) -> str:
    rect = page.rect
    left_clip = fitz.Rect(0, 0, rect.width * 0.52, rect.height * 0.90)
    right_clip = fitz.Rect(rect.width * 0.46, 0, rect.width, rect.height * 0.90)
    t_left = _ocr_page(page, dpi=dpi, clip=left_clip)
    t_right = _ocr_page(page, dpi=dpi, clip=right_clip)
    return (t_left + "\n" + t_right).strip()


def _is_scanned_pdf(doc: fitz.Document) -> bool:
    chars = 0
    for i in range(min(30, len(doc))):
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
    if p and p.is_file():
        return p
    # Fallback glob for loose PDFs
    if book >= 15:
        for cand in sorted(cam_dir.rglob("*.pdf")):
            low = cand.name.lower()
            if f"cam {book}" in low or f"cam{book}" in low or f"cambridge {book}" in low or f"cambridge ielts {book}" in low:
                return cand
    return None


def _open_book_pdf(cam_dir: Path, book: int, tmp_dir: Path) -> Path | None:
    loose = _find_pdf(cam_dir, book)
    if loose:
        return loose
    if book not in ARCHIVE_PDF_MAP:
        return None
    archive = cam_dir / ARCHIVE_NAME
    if not archive.is_file():
        return None

    from unrar.cffi import rarfile

    outer_rar, inner_arc, pdf_entry = ARCHIVE_PDF_MAP[book]
    outer_path = tmp_dir / os.path.basename(outer_rar)
    if not outer_path.is_file():
        with zipfile.ZipFile(archive) as z:
            match = next(
                (n for n in z.namelist() if n.endswith(outer_rar) or os.path.basename(n) == os.path.basename(outer_rar)),
                None,
            )
            if not match:
                return None
            extracted = Path(z.extract(match, str(tmp_dir)))
            if extracted != outer_path:
                extracted.replace(outer_path)

    rf_outer = rarfile.RarFile(str(outer_path))
    if inner_arc is None:
        out_pdf = tmp_dir / f"cam{book:02d}.pdf"
        entry = next(
            (n for n in rf_outer.namelist() if n == pdf_entry or n.endswith(os.path.basename(pdf_entry))),
            pdf_entry,
        )
        out_pdf.write_bytes(rf_outer.read(entry))
        return out_pdf

    # Extract nested .rar/.zip from CAMBRIDGE IELTS 7-13.rar to a filesystem path
    inner_path = tmp_dir / os.path.basename(inner_arc)
    if not inner_path.is_file():
        entry_arc = next(
            (n for n in rf_outer.namelist() if n == inner_arc or os.path.basename(n) == os.path.basename(inner_arc)),
            inner_arc,
        )
        inner_path.write_bytes(rf_outer.read(entry_arc))

    out_pdf = tmp_dir / f"cam{book:02d}.pdf"
    if inner_path.suffix.lower() == ".zip":
        with zipfile.ZipFile(inner_path) as iz:
            entry_pdf = next(
                (n for n in iz.namelist() if n == pdf_entry or os.path.basename(n) == os.path.basename(pdf_entry)),
                pdf_entry,
            )
            out_pdf.write_bytes(iz.read(entry_pdf))
    else:
        rf_inner = rarfile.RarFile(str(inner_path))
        entry_pdf = next(
            (n for n in rf_inner.namelist() if n == pdf_entry or os.path.basename(n) == os.path.basename(pdf_entry)),
            pdf_entry,
        )
        out_pdf.write_bytes(rf_inner.read(entry_pdf))
    return out_pdf


def _clean_passage_title(text: str, part: int) -> str:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    skip_pats = (
        r"^test\s*[1-8]$", r"^reading$", r"^reading\s*passage\s*[1-3]$",
        r"^you should spend", r"^questions?\s*\d+", r"^passage\s*[1-3]",
        r"^https?://", r"^\d+$",
    )
    for ln in lines[:14]:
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


def _is_single_opt(s: str) -> bool:
    return bool(re.fullmatch(r"[A-Ja-j]", s.strip()))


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
            "LISTENING AND READING", "IN EITHER ORDER", "WRITING", "SECTION ",
            "PART 1", "PART 2", "PART 3", "PART 4",
        ))

    # Pass 0: paired "IN EITHER ORDER" two-letter lines
    for i, ln in enumerate(lines):
        m_pair = re.match(r"^(\d{1,2})\s*(?:&|and|,|-|–)\s*(\d{1,2})\b(.*)$", ln, re.IGNORECASE)
        if not m_pair:
            continue
        q1, q2 = int(m_pair.group(1)), int(m_pair.group(2))
        if not (1 <= q1 <= 40 and 1 <= q2 <= 40 and abs(q2 - q1) == 1):
            continue
        rest = m_pair.group(3).strip()
        if rest and not re.search(r"EITHER|ORDER|\b[A-J]\s*[,/&]\s*[A-J]\b", rest, re.IGNORECASE):
            continue
        window = [rest] if rest else []
        for j in range(i + 1, min(len(lines), i + 6)):
            nxt = lines[j].strip()
            if re.match(r"^\d{1,2}(?:\s|$|\.|&)", nxt):
                break
            window.append(nxt)
        joined = " ".join(window).upper()
        m_let = re.search(r"\b([A-J])\s*(?:,|/|&|AND|\s+)\s*([A-J])\b", re.sub(r"IN\s+EITHER\s+ORDER", " ", joined))
        if m_let:
            pair_val = f"{m_let.group(1)} / {m_let.group(2)}"
            answers[str(q1)] = pair_val
            answers[str(q2)] = pair_val
        else:
            singles = [w.strip().upper() for w in window if _is_single_opt(w)]
            if len(singles) >= 2:
                pair_val = f"{singles[0]} / {singles[1]}"
                answers[str(q1)] = pair_val
                answers[str(q2)] = pair_val

    # Pass 1: inline "12 FALSE" or "1. lettuces"
    for ln in lines:
        if re.match(r"^\d{1,2}\s*(?:&|and|,)\s*\d{1,2}\b", ln, re.IGNORECASE):
            continue
        m = re.match(r"^(\d{1,2})[\.\)\s]+([A-Za-z0-9(\"'£$].*)$", ln)
        if m:
            q = int(m.group(1))
            val = m.group(2).strip()
            if 1 <= q <= 40 and str(q) not in answers and val and not _is_noise_ans(val) and len(val) <= 48:
                if not re.fullmatch(r"\d+\s*[-–]\s*\d+", val) and not re.match(r"^IN EITHER ORDER\b", val, re.IGNORECASE):
                    answers[str(q)] = _clean_ans(val)

    # Pass 2: stacked pairs ("1\nlettuces")
    i = 0
    while i < len(lines) - 1:
        ln = lines[i]
        if re.fullmatch(r"\d{1,2}", ln):
            q = int(ln)
            nxt = lines[i + 1]
            if 1 <= q <= 40 and str(q) not in answers and not re.fullmatch(r"\d{1,2}", nxt):
                if not _is_noise_ans(nxt) and len(nxt) <= 48 and not re.fullmatch(r"\d+\s*[-–]\s*\d+", nxt):
                    if not re.match(r"^IN EITHER ORDER\b", nxt, re.IGNORECASE):
                        answers[str(q)] = _clean_ans(nxt)
                        i += 2
                        continue
        i += 1

    # Pass 3: OCR block of sequential numbers followed by block of values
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
                    if str(qn) not in answers and len(val) <= 48:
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
            clip = fitz.Rect(0, 0, rect.width, rect.height * 0.36)
            txt = _ocr_page(page, dpi=100, clip=clip)
        else:
            txt = (page.get_text("text") or "")[:900]
        headers.append({"page_idx": i, "text": txt, "compact": _compact(txt)})
    return headers


def _explicit_test_num(compact: str) -> int | None:
    m = re.search(r"[LTFS]EST([1-8])", compact)
    return int(m.group(1)) if m else None


def _is_rp_start(c: str) -> int | None:
    """Detect Reading Passage 1, 2, or 3 start header (tolerates minor OCR noise)."""
    if "ANSWERKEY" in c[:220]:
        return None
    # Real passage start pages contain "READING PASSAGE X" + either "about 20 minutes"
    # or the full passage question range (1-13 / 14-26 / 27-40).
    # NEVER match question continuation pages like "Questions 1-6: Reading Passage 1 has seven paragraphs".
    has_full_p1 = bool(re.search(r"QUESTIONS1[-–]1[234](?!\d)", c))
    has_full_p2 = bool(re.search(r"QUESTIONS1[45][-–]2[567](?!\d)", c))
    has_full_p3 = bool(re.search(r"QUESTIONS2[678][-–]40(?!\d)", c))
    has_20m = "ABOUT20MINUTES" in c
    if re.search(r"READINGPASSAGE[1IL]", c) and (has_full_p1 or has_20m):
        return 1
    if "READINGPASSAGE2" in c and (has_full_p2 or has_20m):
        return 2
    if "READINGPASSAGE3" in c and (has_full_p3 or has_20m):
        return 3
    # OCR fallback when "READING PASSAGE" word itself is garbled/covered by watermark
    if has_20m and "READING" in c:
        if has_full_p1:
            return 1
        if has_full_p2:
            return 2
        if has_full_p3:
            return 3
    if re.search(r"PASSAGE2BELOW", c):
        return 2
    if re.search(r"PASSAGE3BELOW", c):
        return 3
    return None


def _is_toc_page(c: str, idx: int = 0) -> bool:
    if idx >= 18:
        return False
    if "QUESTIONS1-" in c or "QUESTIONS1–" in c or "ABOUT20MINUTES" in c:
        return False
    head = c[:120]
    return ("CONTENTS" in head or "TABLEOFCONTENTS" in head or "ACKNOWLEDGEMENTS" in head or "ACKNOWLEDGEMENT" in head or re.search(r"^INTRODUCTION", head) is not None)


def extract_book(book: int, pdf_path: Path, out_root: Path) -> dict:
    doc = fitz.open(str(pdf_path))
    n = len(doc)
    scanned = _is_scanned_pdf(doc)
    print(f"Cam {book}: {n} pages | mode={'RapidOCR top-36%' if scanned else 'native text'}", flush=True)

    headers = _scan_headers(doc, scanned)

    rp_starts: list[tuple[int, int, int | None]] = []   # (page_idx, part_num, explicit_test_num)
    w1_starts: list[int] = []
    key_pages: list[tuple[int, int]] = []               # (page_idx, raw_test_num)
    in_back_or_gt = False

    def _find_prev_test_num(idx: int) -> int | None:
        for back in range(idx, max(-1, idx - 16), -1):
            c_back = headers[back]["compact"]
            if _is_toc_page(c_back, back):
                continue
            tn = _explicit_test_num(c_back)
            if tn is not None:
                return tn
        return None

    for h in headers:
        idx, c = h["page_idx"], h["compact"]
        if _is_toc_page(c, idx):
            continue

        is_gt_marker = ("GENERALTRAINING" in c and "ACADEMIC" not in c) or "TESTA" in c and "READING" in c or "TESTB" in c and "READING" in c
        is_key_header = "ANSWERKEY" in c or ("LISTENINGANDREADINGANSWERKEYS" in c)
        is_script_header = "AUDIOSCRIPT" in c or "TAPESCRIPT" in c

        # Detect back-matter / General Training boundary (only after first half of book)
        if idx >= max(10, int(n * 0.40)):
            if is_script_header or is_key_header:
                in_back_or_gt = True
            elif is_gt_marker and len([x for x in rp_starts if x[1] == 1]) >= 3:
                in_back_or_gt = True

        # Collect Reading Answer Key pages (ignore General Training / Test A / Test B)
        if idx >= max(10, int(n * 0.45)) and not is_gt_marker and "SAMPLEWRITING" not in c:
            if "TESTA" not in c and "TESTB" not in c:
                has_reading = "READING" in c and (
                    "READINGPASSAGE" in c
                    or "LISTENING" not in c.replace("LISTENINGANDREADING", "")
                    or "PASSAGE1" in c
                )
                if is_key_header and has_reading:
                    m_t = re.search(r"[LTFS]EST([1-8])", c)
                    if m_t:
                        key_pages.append((idx, int(m_t.group(1))))
                    continue
                if in_back_or_gt and "READINGPASSAGE1" in c and ("QUESTIONS1-" in c or "PASSAGE2" in c or "ANSWER" in c):
                    m_t = re.search(r"[LTFS]EST([1-8])", c)
                    if m_t:
                        key_pages.append((idx, int(m_t.group(1))))
                    continue

        if in_back_or_gt:
            continue

        part = _is_rp_start(c)
        if part is not None:
            if not rp_starts or idx - rp_starts[-1][0] >= 2:
                # Ignore stray General Training passage starts if we already saw 4 complete tests
                exp_tn = _explicit_test_num(c) or (_find_prev_test_num(idx) if part == 1 else None)
                rp_starts.append((idx, part, exp_tn))
            continue

        if "WRITINGTASK1" in c and "READINGPASSAGE" not in c and "QUESTIONS" not in c:
            w1_starts.append(idx)

    # Check if book uses Test 5..8 numbering (e.g. Cambridge 12 Academic)
    raw_nums = {x[2] for x in rp_starts if x[2] is not None} | {kp[1] for kp in key_pages}
    offset = 4 if (raw_nums and min(raw_nums) >= 5 and max(raw_nums) <= 8) else 0
    if offset:
        print(f"  detected Test 5-8 numbering -> normalizing by -{offset}", flush=True)

    # Group RP1 -> RP2 -> RP3 into Academic tests 1..4 using explicit test numbers when present
    tests_found: dict[int, dict[int, int]] = {}
    cur_t = 0
    for pidx, part, exp_tn in rp_starts:
        norm_tn = (exp_tn - offset) if (exp_tn is not None and 1 <= exp_tn - offset <= 4) else None
        if part == 1:
            if norm_tn is not None:
                if norm_tn in tests_found and 2 not in tests_found[norm_tn] and 3 not in tests_found[norm_tn]:
                    # Duplicate scanned Passage 1 page (e.g. Cam 11 p.16 & p.18) -> keep latest, do NOT shift!
                    cur_t = norm_tn
                    tests_found[cur_t][1] = pidx
                    continue
                if norm_tn not in tests_found:
                    cur_t = norm_tn
                    tests_found.setdefault(cur_t, {})[1] = pidx
                    continue
            # Sequential next free test 1..4
            next_t = cur_t + 1
            while next_t in tests_found and next_t <= 4:
                next_t += 1
            if next_t > 4:
                continue
            cur_t = next_t
            tests_found.setdefault(cur_t, {})[1] = pidx
        elif 1 <= cur_t <= 4 and part not in tests_found.get(cur_t, {}):
            # Guard against huge jump (e.g. missing P1)
            prev_p = tests_found[cur_t].get(part - 1) or tests_found[cur_t].get(1)
            if prev_p is not None and pidx - prev_p <= 14:
                tests_found[cur_t][part] = pidx

    # Build key map with same offset normalization
    key_map: dict[int, int] = {}
    for pidx, raw_tn in key_pages:
        tn = raw_tn - offset
        if 1 <= tn <= 4:
            # Prefer a key page that explicitly mentions "READING" over combined header
            if tn not in key_map:
                key_map[tn] = pidx

    # Secondary scan of back half for scanned books missing any key page (full-width top 50% OCR)
    if scanned and len(key_map) < 4:
        for i in range(max(0, int(n * 0.65)), n):
            if i in key_map.values():
                continue
            c = headers[i]["compact"]
            if "SAMPLEWRITING" in c or "GENERALTRAINING" in c or "TESTA" in c or "TESTB" in c:
                continue
            if ("ANSWERKEY" in c or "READINGPASSAGE1" in c) and "LISTENING" not in c.replace("LISTENINGANDREADING", ""):
                m_t = re.search(r"[LTFS]EST([1-8])", c)
                if m_t:
                    tn = int(m_t.group(1)) - offset
                    if 1 <= tn <= 4 and tn not in key_map:
                        # Double check page isn't just a test paper
                        if "ABOUT20MINUTES" not in c:
                            key_map[tn] = i

    print(f"  found tests={ {t: sorted(v) for t, v in sorted(tests_found.items())} } | answer keys={sorted(key_map)}", flush=True)

    book_dir = out_root / f"cam{book:02d}"
    book_dir.mkdir(parents=True, exist_ok=True)
    test_summaries = []

    for tn in sorted(tests_found):
        pmap = tests_found[tn]
        if 1 not in pmap or 2 not in pmap or 3 not in pmap:
            print(f"  WARN: Cam {book} Test {tn} incomplete passages: {pmap}", flush=True)
            continue
        p1_start, p2_start, p3_start = pmap[1], pmap[2], pmap[3]
        if not (p1_start < p2_start < p3_start):
            print(f"  WARN: Cam {book} Test {tn} out-of-order passages: {pmap}", flush=True)
            continue

        # End of Passage 3 is the first Writing Task 1 page after p3_start (max +6 pages)
        p3_end = min(n, p3_start + 5)
        for widx in w1_starts:
            if p3_start < widx <= p3_start + 7:
                p3_end = widx
                break

        # Cap passage lengths against runaway ranges if a marker was missed
        p1_end = min(p2_start, p1_start + 7)
        p2_end = min(p3_start, p2_start + 7)
        p3_end = min(p3_end, p3_start + 7)

        ranges = [
            (1, p1_start, p1_end, 1, 13),
            (2, p2_start, p2_end, 14, 26),
            (3, p3_start, p3_end, 27, 40),
        ]

        # Clear any stale images for this test number before writing
        for old_f in book_dir.glob(f"t{tn}_p*_pg*.jpg"):
            old_f.unlink()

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

        # Answer Key extraction (2-column OCR for scanned books)
        key_image = ""
        answers = {}
        if tn in key_map:
            kp_idx = key_map[tn]
            key_image = f"t{tn}_key.jpg"
            _save_jpeg(doc[kp_idx], book_dir / key_image, dpi=145, quality=85)
            if scanned:
                key_txt = _ocr_key_two_col(doc[kp_idx], dpi=165)
                answers = _parse_answer_key_text(key_txt)
                # Merge full-page OCR to catch any line split across midpoint
                full_txt = _ocr_page(doc[kp_idx], dpi=150)
                extra = _parse_answer_key_text(full_txt)
                for k, v in extra.items():
                    answers.setdefault(k, v)
            else:
                key_txt = doc[kp_idx].get_text("text") or ""
                answers = _parse_answer_key_text(key_txt)
                if len(answers) < 35:
                    extra = _parse_answer_key_text(_ocr_key_two_col(doc[kp_idx], dpi=160))
                    for k, v in extra.items():
                        answers.setdefault(k, v)
            # Some older Cambridge books spill Passage 3 answers onto kp_idx + 1
            if len(answers) < 36 and kp_idx + 1 < n:
                nxt_c = headers[kp_idx + 1]["compact"]
                if "TEST" not in nxt_c and "WRITING" not in nxt_c and "LISTENING" not in nxt_c and "SAMPLE" not in nxt_c:
                    nxt_txt = _ocr_key_two_col(doc[kp_idx + 1], dpi=160) if scanned else (doc[kp_idx + 1].get_text("text") or "")
                    nxt_ans = _parse_answer_key_text(nxt_txt)
                    for k, v in nxt_ans.items():
                        answers.setdefault(k, v)
            answers = {str(q): answers[str(q)] for q in range(1, 41) if str(q) in answers}
            print(f"    Cam {book} T{tn}: pages [{p1_start+1}-{p1_end}, {p2_start+1}-{p2_end}, {p3_start+1}-{p3_end}] | key p.{kp_idx+1} -> {len(answers)}/40", flush=True)
        else:
            print(f"    Cam {book} T{tn}: pages [{p1_start+1}-{p1_end}, {p2_start+1}-{p2_end}, {p3_start+1}-{p3_end}] | no answer key page in PDF", flush=True)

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
            "aiKeys": [],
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
            "aiKeyCount": 0,
            "passages": [
                {"id": p["id"], "part": p["part"], "title": p["title"],
                 "qStart": p["qStart"], "qEnd": p["qEnd"], "hasText": bool(p["hasText"]),
                 "pageCount": len(p["pages"])}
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
        scanned = False
        for tf in sorted(bdir.glob("t[1-4].json")):
            d = json.loads(tf.read_text(encoding="utf-8"))
            scanned = bool(d.get("isScanned", True))
            total_tests += 1
            tests.append({
                "id": d["id"],
                "test": d["test"],
                "title": f"Test {d['test']}",
                "isScanned": scanned,
                "hasText": any(p.get("hasText") for p in d.get("passages", [])),
                "hasStructured": any(bool(p.get("structured")) for p in d.get("passages", [])),
                "hasAnswerKey": bool(d.get("hasAnswerKey")),
                "answerCount": d.get("answerCount", 0),
                "aiKeyCount": len(d.get("aiKeys") or []),
                "passages": [
                    {"id": p["id"], "part": p["part"], "title": p["title"],
                     "qStart": p["qStart"], "qEnd": p["qEnd"],
                     "hasText": bool(p.get("hasText")), "pageCount": len(p.get("pages", []))}
                    for p in d.get("passages", [])
                ],
            })
        if tests:
            books.append({"book": bnum, "title": f"Cambridge IELTS {bnum}", "isScanned": scanned, "tests": tests})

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
    ap.add_argument("--books", type=int, nargs="+", default=list(range(7, 20)))
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    cam_dir = Path(args.cam_dir)
    out_root = Path(args.out_dir) / "reading"
    out_root.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="cam_reading_") as td:
        tmp_dir = Path(td)
        for b in args.books:
            bdir = out_root / f"cam{b:02d}"
            if not args.force and (bdir / "t1.json").is_file():
                print(f"Cam {b}: already extracted (use --force to redo).")
                continue
            pdf = _open_book_pdf(cam_dir, b, tmp_dir)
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
