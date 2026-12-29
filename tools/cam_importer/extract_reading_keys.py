#!/usr/bin/env python3
"""Targeted extractor for official Cambridge 7-14 Reading Answer Key pages.

Older Cambridge books (Cam 7-14) combine Listening & Reading Answer Keys under
"Listening and Reading Answer Keys" near the end (pages ~80%-97% of the PDF),
often with 1 page per test (Test 1..4) or Reading keys directly after Listening.
This script ONLY inspects the final 35% of each book to locate and save
`t1_key.jpg..t4_key.jpg`, parses Q1..40 with 2-column OCR (or native text), and
updates `data/ielts-pack/reading/camXX/tY.json` + `index.json`.
"""
from __future__ import annotations

import argparse
import json
import re
import tempfile
from pathlib import Path

import fitz

from extract_reading import (
    _compact,
    _is_scanned_pdf,
    _ocr_key_two_col,
    _ocr_page,
    _open_book_pdf,
    _parse_answer_key_text,
    _save_jpeg,
    rebuild_index,
)


def extract_keys_for_book(book: int, pdf_path: Path, out_root: Path, force: bool = False) -> None:
    bdir = out_root / f"cam{book:02d}"
    if not bdir.is_dir():
        print(f"Cam {book}: no reading dir found, skipping.")
        return

    needed = []
    for tn in (1, 2, 3, 4):
        tj = bdir / f"t{tn}.json"
        if not tj.is_file():
            continue
        obj = json.loads(tj.read_text(encoding="utf-8"))
        if force or not (bdir / (obj.get("keyImage") or "_none_")).is_file() or obj.get("answerCount", 0) < 40:
            needed.append(tn)
    if not needed:
        print(f"Cam {book}: all tests already have key images + 40/40 answers.")
        return

    doc = fitz.open(str(pdf_path))
    n = len(doc)
    scanned = _is_scanned_pdf(doc)
    start_pg = max(0, int(n * 0.62))
    print(f"Cam {book}: scanning p.{start_pg+1}..{n} ({'scan' if scanned else 'native'}) for keys {needed}", flush=True)

    # Scan headers of back 38% (top 30% + check full text on native)
    candidates: list[tuple[int, str, str]] = []  # (idx, raw, compact)
    for i in range(start_pg, n):
        page = doc[i]
        if scanned:
            rect = page.rect
            clip = fitz.Rect(0, 0, rect.width, rect.height * 0.30)
            txt = _ocr_page(page, dpi=100, clip=clip)
        else:
            txt = (page.get_text("text") or "")[:1200]
        candidates.append((i, txt, _compact(txt)))

    # Locate the Listening/Reading Answer Key section (exclude General Training & Sample Writing)
    raw_keys: list[tuple[int, int, str]] = []  # (idx, test_num, compact)
    for idx, txt, c in candidates:
        if any(bad in c for bad in ("SAMPLEWRITING", "MODELANSWER", "CANDIDATEANSWER", "GENERALTRAINING")):
            continue
        if "TESTA" in c or "TESTB" in c:
            continue
        # Detect Reading Answer Key pages (either standalone "READING" + "ANSWERKEY" or "LISTENINGANDREADING" + "TESTN" + "READING")
        has_test = re.search(r"[LTFS]EST([1-8])", c)
        if not has_test:
            continue
        tn_raw = int(has_test.group(1))
        has_key_word = (
            "ANSWERKEY" in c
            or "READINGPASSAGE1" in c
            or ("READING" in c and "PASSAGE1" in c)
            or ("READING" in c and "LISTENING" not in c and "TAPESCRIPT" not in c and "AUDIOSCRIPT" not in c and "ABOUT20MINUTES" not in c)
        )
        # Skip pure listening key pages & tapescript pages
        if "TAPESCRIPT" in c or "AUDIOSCRIPT" in c:
            continue
        if "READINGPASSAGE1" in c or "READINGPASSAGE2" in c:
            is_listening_only = False
        else:
            is_listening_only = (
                ("SECTION1" in c or "PART1" in c)
                and "READING" not in c
            )
        if has_key_word and not is_listening_only and "ABOUT20MINUTES" not in c and "QUESTIONS1-13" not in c:
            raw_keys.append((idx, tn_raw, c))

    if not raw_keys:
        print(f"  Cam {book}: no Reading key headers matched! Sample last 20 headers:")
        for idx, txt, _ in candidates[-20:]:
            first = " | ".join(ln.strip() for ln in txt.splitlines() if ln.strip())[:100]
            print(f"    p.{idx+1}: {first}")
        doc.close()
        return

    raw_nums = {x[1] for x in raw_keys}
    offset = 4 if (raw_nums and min(raw_nums) >= 5 and max(raw_nums) <= 8) else 0

    key_map: dict[int, int] = {}
    for idx, tn_raw, c in raw_keys:
        tn = tn_raw - offset
        if 1 not in range(1, 5):
            continue
        if 1 <= tn <= 4:
            # Prefer explicit "READINGPASSAGE1" / "READING" over generic combined header
            if tn not in key_map:
                key_map[tn] = idx
            else:
                prev_c = _compact(next(t for i2, t, _ in candidates if i2 == key_map[tn]))
                if "READING" in c and "READING" not in prev_c:
                    key_map[tn] = idx

    print(f"  Cam {book}: matched key pages={ {k: v+1 for k, v in sorted(key_map.items())} } (offset={offset})", flush=True)

    for tn in needed:
        if tn not in key_map:
            print(f"    Cam {book} T{tn}: no key page matched", flush=True)
            continue
        kp_idx = key_map[tn]
        tj = bdir / f"t{tn}.json"
        obj = json.loads(tj.read_text(encoding="utf-8"))
        key_fn = f"t{tn}_key.jpg"
        _save_jpeg(doc[kp_idx], bdir / key_fn, dpi=150, quality=85)

        if scanned:
            txt_2col = _ocr_key_two_col(doc[kp_idx], dpi=170)
            answers = _parse_answer_key_text(txt_2col)
            txt_full = _ocr_page(doc[kp_idx], dpi=155)
            for k, v in _parse_answer_key_text(txt_full).items():
                answers.setdefault(k, v)
        else:
            txt_nat = doc[kp_idx].get_text("text") or ""
            answers = _parse_answer_key_text(txt_nat)
            if len(answers) < 35:
                for k, v in _parse_answer_key_text(_ocr_key_two_col(doc[kp_idx], dpi=165)).items():
                    answers.setdefault(k, v)

        # Older Cambridge books often put Reading Passage 1-2 on page kp_idx and Passage 3 on kp_idx + 1
        if len(answers) < 35 and kp_idx + 1 < n:
            nxt_txt = doc[kp_idx + 1].get_text("text") if not scanned else _ocr_page(doc[kp_idx + 1], dpi=100, clip=fitz.Rect(0, 0, doc[kp_idx + 1].rect.width, doc[kp_idx + 1].rect.height * 0.25))
            nxt_c = _compact(nxt_txt)
            if not any(b in nxt_c for b in ("TEST2", "TEST3", "TEST4", "TEST6", "TEST7", "TEST8", "WRITING", "SAMPLE")):
                nxt_full = _ocr_key_two_col(doc[kp_idx + 1], dpi=165) if scanned else (doc[kp_idx + 1].get_text("text") or "")
                for k, v in _parse_answer_key_text(nxt_full).items():
                    answers.setdefault(k, v)

        answers = {str(q): answers[str(q)] for q in range(1, 41) if str(q) in answers}
        obj["keyImage"] = key_fn
        obj["answers"] = answers
        obj["answerCount"] = len(answers)
        obj["hasAnswerKey"] = True
        obj["aiKeys"] = []
        tj.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"    Cam {book} T{tn}: key p.{kp_idx+1} -> {len(answers)}/40 parsed", flush=True)

    doc.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cam-dir", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--books", type=int, nargs="+", default=list(range(7, 15)))
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    cam_dir = Path(args.cam_dir)
    out_root = Path(args.out_dir) / "reading"
    with tempfile.TemporaryDirectory(prefix="cam_rkeys_") as td:
        tmp_dir = Path(td)
        for b in args.books:
            pdf = _open_book_pdf(cam_dir, b, tmp_dir)
            if not pdf:
                print(f"Cam {b}: PDF not found.")
                continue
            extract_keys_for_book(b, pdf, out_root, force=args.force)
    idx = rebuild_index(out_root)
    print(f"REBUILT READING INDEX: {idx['totalTests']} tests across {len(idx['books'])} books")


if __name__ == "__main__":
    main()
