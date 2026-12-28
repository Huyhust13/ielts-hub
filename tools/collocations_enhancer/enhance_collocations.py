#!/usr/bin/env python3
"""Enhance the Cambridge English Collocations in Use-Intermediate Anki deck.

Subcommands:
  export  Read Basic+ notes from an .anki2 SQLite file (read-only) to JSON.
  enrich  Generate Missing, highlighted Back, TTS, and bilingual VI+EN
          explanations via free-tier AI (Gemini -> Groq fallback) with a
          resumable JSONL checkpoint and strict post-validation.
  apply   Safely back up the .anki2 file, add Missing/Explanation/TTS fields,
          update template/CSS, and update note fields without touching cards or revlog.
"""
from __future__ import annotations

import argparse
import datetime
import difflib
import html
import json
import os
import re
import shutil
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from typing import Any

NOTETYPE_DEFAULT = "Basic+"

# Hand-verified fixes for the 10 zero-blank cards where Front == Back (or lacked blanks).
ZERO_BLANK_FIXES: dict[int, dict[str, str]] = {
    1462115012786: {
        "front_fixed": "She p... s... on the rope and helped him to safety. [pulled firmly and evenly]",
        "missing": "pulled steadily",
    },
    1462115013176: {
        "front_fixed": "If they don't like a book/film they g... it a b... r....",
        "missing": "give; bad review",
    },
    1462115013242: {
        "front_fixed": "Of course, a sportsperson's ultimate aim is to b... the w... r... in their sport.",
        "missing": "break; world record",
    },
    1462115013354: {
        "front_fixed": "She's g... a n... j... where she will be the boss and will have her own PA.",
        "missing": "got; new job",
    },
    1462115013458: {
        "front_fixed": "It is time the p... in p... did something.",
        "missing": "party; power",
    },
    1462115013584: {
        "front_fixed": "Loud music was b... o... of the radio in the kitchen.",
        "missing": "blaring out",
    },
    1462115013648: {
        "front_fixed": "Yes, I passed there the other day. It's a r... s.... The pollution is getting worse and worse.",
        "missing": "revolting stench",
    },
    1462115013713: {
        "front_fixed": "I'm sure George will b... successful one day. (NOT get)",
        "missing": "become",
    },
    1462115013917: {
        "front_fixed": (
            "She had a d... h... of politicians, especially corrupt ones.<br>"
            "The d...-r... h... between the two tribes led to a bloody civil war."
        ),
        "missing": "deep hatred; deep-rooted hatred",
    },
    1462115013946: {
        "front_fixed": "I s... d... of smoking.",
        "missing": "strongly disapprove",
    },
}

UNIT_SUBJECT_FIXES: dict[str, str] = {
    "Praising and criticisin": "Praising and criticising",
}

ENHANCED_FIELDS = ("Missing", "Explanation", "TTS")

ENHANCED_CSS = """\
.card {
  font-family: 'Plus Jakarta Sans', system-ui, -apple-system, 'Segoe UI', sans-serif;
  font-size: 18px;
  line-height: 1.55;
  text-align: left;
  color: #0F2438;
  background-color: #FFFFFF;
  padding: 14px 16px;
}
.nightMode.card, .night_mode.card {
  color: #E6EEF5;
  background-color: #12212F;
}
.col-meta {
  display: inline-block;
  font-size: 0.72em;
  font-weight: 700;
  letter-spacing: 0.02em;
  color: #1F6FD1;
  background: rgba(31, 111, 209, 0.09);
  padding: 3px 10px;
  border-radius: 999px;
  margin-bottom: 12px;
}
.nightMode .col-meta, .night_mode .col-meta {
  color: #6EB5FF;
  background: rgba(110, 181, 255, 0.14);
}
.col-front {
  font-size: 1.15em;
  font-weight: 600;
  line-height: 1.5;
  margin: 4px 0 12px;
}
.col-front-muted {
  font-size: 0.96em;
  font-weight: 500;
  color: #557086;
  margin-bottom: 10px;
}
.nightMode .col-front-muted, .night_mode .col-front-muted {
  color: #8BA3B8;
}
.col-type-hint {
  font-size: 0.76em;
  color: #557086;
  margin: 8px 0 6px;
}
.nightMode .col-type-hint, .night_mode .col-type-hint {
  color: #8BA3B8;
}
.col-type-box {
  text-align: center;
  margin: 4px 0 8px;
}
input#typeans {
  width: 100%;
  max-width: 560px;
  box-sizing: border-box;
  font-family: 'Plus Jakarta Sans', system-ui, -apple-system, 'Segoe UI', sans-serif;
  font-size: 1.05em;
  padding: 10px 14px;
  border-radius: 10px;
  border: 2px solid #1F6FD1;
  background: #FFFFFF;
  color: #0F2438;
  outline: none;
}
.nightMode input#typeans, .night_mode input#typeans {
  background: #0B1620;
  color: #E6EEF5;
  border-color: #5AA2F5;
}
hr#answer {
  border: 0;
  border-top: 1px solid rgba(15, 36, 56, 0.14);
  margin: 14px 0;
}
.nightMode hr#answer, .night_mode hr#answer {
  border-top-color: rgba(230, 238, 245, 0.16);
}
.col-type-result {
  text-align: center;
  margin: 6px 0 12px;
  padding: 8px 12px;
  border-radius: 10px;
  background: rgba(15, 36, 56, 0.04);
}
.nightMode .col-type-result, .night_mode .col-type-result {
  background: rgba(255, 255, 255, 0.05);
}
code#typeans {
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  font-size: 1em;
  white-space: pre-wrap;
}
.typeGood { background: #b8f2b8; color: #0b330b; border-radius: 3px; padding: 0 2px; }
.typeBad { background: #ffb8b8; color: #4d0909; border-radius: 3px; padding: 0 2px; }
.typeMissed { background: #dce3ea; color: #243545; border-radius: 3px; padding: 0 2px; }
.nightMode .typeGood, .night_mode .typeGood { background: #1e6b34; color: #eaffef; }
.nightMode .typeBad, .night_mode .typeBad { background: #8f2424; color: #ffecec; }
.nightMode .typeMissed, .night_mode .typeMissed { background: #3b4f63; color: #e6eef5; }
.col-back {
  font-size: 1.08em;
  line-height: 1.6;
  padding: 12px 14px;
  border-radius: 12px;
  border: 1px solid rgba(31, 111, 209, 0.18);
  background: rgba(31, 111, 209, 0.03);
}
.nightMode .col-back, .night_mode .col-back {
  border-color: rgba(110, 181, 255, 0.24);
  background: rgba(110, 181, 255, 0.06);
}
.col-hl {
  font-weight: 700;
  color: #1F6FD1;
  background: rgba(31, 111, 209, 0.11);
  padding: 0 4px;
  border-radius: 5px;
}
.nightMode .col-hl, .night_mode .col-hl {
  color: #6EB5FF;
  background: rgba(110, 181, 255, 0.18);
}
.col-audio {
  text-align: center;
  margin: 12px 0 8px;
}
.col-explain {
  margin-top: 12px;
  border-left: 3px solid #1F6FD1;
  background: rgba(31, 111, 209, 0.06);
  border-radius: 0 10px 10px 0;
  padding: 10px 14px;
  font-size: 0.92em;
}
.nightMode .col-explain, .night_mode .col-explain {
  border-left-color: #6EB5FF;
  background: rgba(90, 162, 245, 0.10);
}
.col-ex-item {
  margin: 0;
}
.col-ex-item + .col-ex-item {
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px solid rgba(15, 36, 56, 0.09);
}
.nightMode .col-ex-item + .col-ex-item, .night_mode .col-ex-item + .col-ex-item {
  border-top-color: rgba(230, 238, 245, 0.12);
}
.col-ex-head {
  line-height: 1.45;
}
.col-ex-phrase {
  font-weight: 700;
  color: #1F6FD1;
}
.nightMode .col-ex-phrase, .night_mode .col-ex-phrase {
  color: #6EB5FF;
}
.col-ex-vi {
  font-weight: 600;
  color: #0F2438;
}
.nightMode .col-ex-vi, .night_mode .col-ex-vi {
  color: #E6EEF5;
}
.col-ex-en {
  font-size: 0.88em;
  color: #466075;
  margin-top: 2px;
}
.nightMode .col-ex-en, .night_mode .col-ex-en {
  color: #A4BACD;
}
.col-ex-tip {
  font-size: 0.84em;
  color: #355066;
  margin-top: 4px;
  padding: 3px 8px;
  border-radius: 6px;
  background: rgba(245, 158, 11, 0.10);
}
.nightMode .col-ex-tip, .night_mode .col-ex-tip {
  color: #E9D39F;
  background: rgba(245, 158, 11, 0.15);
}
"""

ENHANCED_QFMT = """\
<div class="col-meta">Unit {{Unit Number}} · {{Unit Subject}}</div>
<div class="col-front">{{Front}}</div>
{{#Missing}}
<div class="col-type-hint">Gõ từ còn thiếu (các từ/cụm khác nhau cách nhau bằng dấu ; · Enter để kiểm tra)</div>
<div class="col-type-box">{{type:Missing}}</div>
{{/Missing}}"""

ENHANCED_AFMT = """\
<div class="col-meta">Unit {{Unit Number}} · {{Unit Subject}}</div>
<div class="col-front col-front-muted">{{Front}}</div>
<hr id="answer">
{{#Missing}}
<div class="col-type-result">{{type:Missing}}</div>
{{/Missing}}
<div class="col-back">{{Back}}</div>
{{#TTS}}
<div class="col-audio">{{tts en_GB:TTS}}</div>
{{/TTS}}
{{#Explanation}}
<div class="col-explain">{{Explanation}}</div>
{{/Explanation}}"""

# ---- Text & HTML helpers ----------------------------------------------------

_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")
_BLANK_CORE_RE = re.compile(r"(?:\.{2,}|…+\.?|_{2,})")
_TOKEN_RE = re.compile(r"[A-Za-z0-9'\-]+(?:\.{2,}|…+\.?|_{2,})|(?:\.{2,}|…+\.?|_{2,})|[A-Za-z0-9]+(?:'[A-Za-z]+)?")
_BLANK_TOK_STR = r"[A-Za-z0-9'\-]*(?:\.{2,}|…+\.?|_{2,})"
_GROUP_RE = re.compile(rf"(?:{_BLANK_TOK_STR})(?:[ \t\-]+(?:{_BLANK_TOK_STR}))*")
_SINGLE_BLANK_RE = re.compile(_BLANK_TOK_STR)
_PROPER_KEEP = {"I", "I'm", "I'll", "I've", "I'd"}
_SAFE_ACRONYMS = {
    "UK", "US", "USA", "TV", "PA", "CD", "DVD", "PC", "EU", "UN", "VIP", "DIY",
    "GPS", "CEO", "MP", "BBC", "DNA", "HIV", "AIDS", "PIN", "ATM", "ID", "CV",
    "PR", "HR", "DJ", "IQ", "PHD",
}
_COMMON_SHORT_WORDS = {
    "IT", "IN", "ON", "OR", "AS", "AT", "AM", "AN", "BE", "BY", "DO", "GO",
    "HE", "IF", "IS", "ME", "MY", "NO", "OF", "OK", "SO", "TO", "UP", "WE",
}


def strip_html_text(raw: str) -> str:
    """Convert HTML to clean single-spaced plain text (preserving <br> as space)."""
    s = _BR_RE.sub(" ", raw or "")
    s = _TAG_RE.sub("", s)
    s = html.unescape(s)
    return " ".join(s.split()).strip()


def _is_all_caps_text(raw: str) -> bool:
    letters = [ch for ch in strip_html_text(raw) if ch.isalpha()]
    if len(letters) < 6:
        return False
    return sum(1 for ch in letters if ch.isupper()) / len(letters) >= 0.85


def _is_blank_token(tok: str) -> bool:
    return bool(_BLANK_CORE_RE.search(tok))


def _blank_prefix(tok: str) -> str:
    m = _BLANK_CORE_RE.search(tok)
    if not m:
        return ""
    return tok[: m.start()].lower()


def _normalize_missing_token(word: str, all_caps_ctx: bool = False) -> str:
    w = html.unescape(str(word or "")).strip()
    w = re.sub(r"^[^A-Za-z0-9]+|[^A-Za-z0-9]+$", "", w)
    w = re.sub(r"^([A-Za-z][A-Za-z'\-]*)\d+$", r"\1", w)
    if not w:
        return ""
    for keep in _PROPER_KEEP:
        if w.lower() == keep.lower():
            return keep
    if not all_caps_ctx and w.isupper() and w.isalpha():
        if w in _SAFE_ACRONYMS and w not in _COMMON_SHORT_WORDS:
            return w
    return w.lower()


def normalize_missing_string(raw: str, all_caps_ctx: bool = False) -> str:
    """Normalize a '; '-separated Missing string (spaces inside each phrase, '; ' between groups)."""
    txt = strip_html_text(str(raw or ""))
    txt = re.sub(r"[,/\\|•·…]+", " ", txt)
    txt = re.sub(r"\.{2,}|_{2,}", " ", txt)
    groups: list[str] = []
    for raw_group in txt.split(";"):
        words = []
        for piece in raw_group.split():
            cleaned = _normalize_missing_token(piece, all_caps_ctx=all_caps_ctx)
            if cleaned:
                words.append(cleaned)
        if words:
            groups.append(" ".join(words))
    return "; ".join(groups)


def extract_missing_groups_deterministic(front_raw: str, back_raw: str) -> tuple[list[str], list[str]]:
    """Extract missing phrases grouped by contiguous blank slots in `front_raw`.

    Uses `¶` for `<br>` and `§GRP{i}§` for blank groups so markers never collide
    with the `_{2,}` blank regex. Returns `(groups_meta, extracted_groups)`.
    """
    all_caps_ctx = _is_all_caps_text(back_raw)
    f = _BR_RE.sub(" ¶ ", front_raw or "")
    f = html.unescape(_TAG_RE.sub("", f))
    b = _BR_RE.sub(" ¶ ", back_raw or "")
    b = html.unescape(_TAG_RE.sub("", b))

    groups_meta: list[str] = []

    def repl(m: re.Match[str]) -> str:
        idx = len(groups_meta)
        groups_meta.append(m.group(0))
        return f" §GRP{idx}§ "

    f_marked = _GROUP_RE.sub(repl, f)

    tok_re = re.compile(r"§GRP\d+§|¶|[A-Za-z0-9]+(?:['\-][A-Za-z0-9]+)*")
    ft = tok_re.findall(f_marked)
    bt = tok_re.findall(b)

    if ft.count("¶") != bt.count("¶"):
        ft = [t for t in ft if t != "¶"]
        bt = [t for t in bt if t != "¶"]

    fl = [t if t.startswith("§GRP") else t.lower() for t in ft]
    bl = [t.lower() for t in bt]

    sm = difflib.SequenceMatcher(a=fl, b=bl, autojunk=False)
    results: dict[int, str] = {}
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        seg_f = ft[i1:i2]
        seg_b = bt[j1:j2]
        grp_tokens = [t for t in seg_f if t.startswith("§GRP")]
        if not grp_tokens:
            continue
        b_clean = [w for w in seg_b if w != "¶"]
        if len(grp_tokens) == 1:
            gidx = int(grp_tokens[0][4:-1])
            words = [_normalize_missing_token(w, all_caps_ctx=all_caps_ctx) for w in b_clean]
            results[gidx] = " ".join(w for w in words if w)
        else:
            bi = 0
            for gt in grp_tokens:
                gidx = int(gt[4:-1])
                gtext = groups_meta[gidx]
                sub_blanks = _SINGLE_BLANK_RE.findall(gtext)
                picked: list[str] = []
                # For slash-separated hyphenated groups like e...-h... / e...-w...,
                # each group matches a single hyphenated word in b_clean.
                if "-" in gtext and len(sub_blanks) >= 2 and bi < len(b_clean) and "-" in b_clean[bi]:
                    pref = _blank_prefix(sub_blanks[0])
                    found = next(
                        (k for k in range(bi, len(b_clean)) if "-" in b_clean[k] and (not pref or b_clean[k].lower().startswith(pref))),
                        bi,
                    )
                    w = _normalize_missing_token(b_clean[found], all_caps_ctx=all_caps_ctx)
                    if w:
                        picked.append(w)
                    bi = found + 1
                else:
                    for sb in sub_blanks:
                        pref = _blank_prefix(sb)
                        if bi >= len(b_clean):
                            break
                        if pref:
                            found = next((k for k in range(bi, len(b_clean)) if b_clean[k].lower().startswith(pref)), None)
                            if found is not None:
                                w = _normalize_missing_token(b_clean[found], all_caps_ctx=all_caps_ctx)
                                if w:
                                    picked.append(w)
                                bi = found + 1
                                continue
                        w = _normalize_missing_token(b_clean[bi], all_caps_ctx=all_caps_ctx)
                        if w:
                            picked.append(w)
                        bi += 1
                results[gidx] = " ".join(picked)

    return groups_meta, [results.get(i, "") for i in range(len(groups_meta))]


def _tokenize_for_align(raw: str) -> list[str]:
    """Tokenize front/back text for deterministic blank alignment."""
    txt = strip_html_text(raw)
    # Pad separators so tokens like "b.../t..." or "d.../d..." split cleanly.
    txt = re.sub(r"[/\\+,;()\[\]\"]", " ", txt)
    return _TOKEN_RE.findall(txt)


def _strip_trailing_footnote_digit(tok: str) -> str:
    # Handle stray Cambridge footnote digits glued to words like "droopy2"
    m = re.match(r"^([A-Za-z][A-Za-z'\-]*)\d+$", tok)
    return m.group(1) if m else tok


def extract_missing_deterministic(front: str, back: str) -> list[str]:
    """Extract missing words from `back` corresponding to blanks in `front`."""
    f_toks = _tokenize_for_align(front)
    b_toks = [_strip_trailing_footnote_digit(t) for t in _tokenize_for_align(back)]
    if not f_toks or not b_toks:
        return []

    blank_indices = [i for i, t in enumerate(f_toks) if _is_blank_token(t)]
    if not blank_indices:
        return []

    f_lower = [t.lower() if not _is_blank_token(t) else f"__BLANK_{i}__" for i, t in enumerate(f_toks)]
    b_lower = [t.lower() for t in b_toks]

    sm = difflib.SequenceMatcher(a=f_lower, b=b_lower, autojunk=False)
    extracted: list[str] = []

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        seg_f = f_toks[i1:i2]
        seg_b = b_toks[j1:j2]
        seg_blanks = [t for t in seg_f if _is_blank_token(t)]
        if not seg_blanks or not seg_b:
            continue

        # If every token in seg_f is a blank (common case), try prefix-guided matching.
        if len(seg_blanks) == len(seg_b):
            for ft, bt in zip(seg_blanks, seg_b):
                cleaned = _normalize_missing_token(bt)
                if cleaned:
                    extracted.append(cleaned)
        elif len(seg_blanks) == 1:
            pref = _blank_prefix(seg_blanks[0])
            if pref:
                # Prefer the first matching word if prefix fits, otherwise all replacement words.
                match_idx = next((idx for idx, bt in enumerate(seg_b) if bt.lower().startswith(pref)), None)
                if match_idx is not None and len(seg_b) <= 3:
                    for bt in seg_b[match_idx:]:
                        cleaned = _normalize_missing_token(bt)
                        if cleaned:
                            extracted.append(cleaned)
                else:
                    for bt in seg_b:
                        cleaned = _normalize_missing_token(bt)
                        if cleaned:
                            extracted.append(cleaned)
            else:
                for bt in seg_b:
                    cleaned = _normalize_missing_token(bt)
                    if cleaned:
                        extracted.append(cleaned)
        else:
            # Multiple blanks vs different number of back words: align sequentially with prefix hints.
            bi = 0
            for ft in seg_blanks:
                pref = _blank_prefix(ft)
                if bi >= len(seg_b):
                    break
                if pref:
                    found = next((k for k in range(bi, len(seg_b)) if seg_b[k].lower().startswith(pref)), None)
                    if found is not None:
                        cleaned = _normalize_missing_token(seg_b[found])
                        if cleaned:
                            extracted.append(cleaned)
                        bi = found + 1
                        continue
                cleaned = _normalize_missing_token(seg_b[bi])
                if cleaned:
                    extracted.append(cleaned)
                bi += 1
            # If leftovers belong to the gap (e.g. a single blank represented multi-word phrase)
            if not seg_blanks or (len(seg_b) > len(seg_blanks) and all(not _blank_prefix(t) for t in seg_blanks)):
                for bt in seg_b[bi:]:
                    cleaned = _normalize_missing_token(bt)
                    if cleaned:
                        extracted.append(cleaned)

    return extracted


def highlight_back_fallback(original_back: str, missing_words: list[str]) -> str:
    """Wrap occurrences of `missing_words` in `original_back` without breaking HTML tags."""
    words = []
    seen = set()
    for w in missing_words:
        cw = w.strip()
        if not cw:
            continue
        lw = cw.lower()
        # Avoid highlighting ultra-common tiny articles/prepositions standalone unless it's the only word
        if len(missing_words) > 1 and lw in {"a", "an", "the", "to", "of", "in", "on", "at", "for", "and", "or", "is", "it"}:
            continue
        if lw not in seen:
            seen.add(lw)
            words.append(cw)
    if not words:
        words = [w.strip() for w in missing_words if w.strip()]
    if not words:
        return original_back

    # Longest words first so hyphenated words win over prefixes.
    words.sort(key=len, reverse=True)
    pattern = re.compile(
        r"(?<![A-Za-z0-9\-])(" + "|".join(re.escape(w) for w in words) + r")(?![A-Za-z0-9\-])",
        re.IGNORECASE,
    )
    parts = re.split(r"(<[^>]+>)", original_back or "")
    out: list[str] = []
    for part in parts:
        if not part:
            continue
        if part.startswith("<") and part.endswith(">"):
            out.append(part)
        else:
            out.append(pattern.sub(r'<b class="col-hl">\1</b>', part))
    return "".join(out)


def clean_tts_text(original_back: str) -> str:
    """Produce clean natural English text for British English TTS from `original_back`."""
    raw = str(original_back or "")
    # Split on <br> so we can drop standalone collocation-header lines ending with '+'
    segments = _BR_RE.split(raw)
    kept: list[str] = []
    for seg in segments:
        txt = html.unescape(_TAG_RE.sub("", seg)).strip()
        if not txt:
            continue
        if txt.endswith("+") or re.match(r"^[A-Za-z ,/]+\+\s*$", txt):
            continue
        # Remove bracketed editorial glosses [ ... ] (also tolerate mismatched ] or ))
        txt = re.sub(r"\[[^\]]*[\]\)]", " ", txt)
        # Remove (NOT ...) warnings
        txt = re.sub(r"\(\s*NOT\b[^)]*\)", " ", txt, flags=re.IGNORECASE)
        # Remove leftover Cambridge footnote digits stuck to words (e.g., droopy2)
        txt = re.sub(r"\b([A-Za-z][A-Za-z'\-]*)\d+\b", r"\1", txt)
        # Turn slashes inside alternatives into ", " for natural speech
        txt = re.sub(r"\s*/\s*", ", ", txt)
        txt = txt.replace("+", " ")
        txt = " ".join(txt.split()).strip(" -–—;,")
        if txt:
            kept.append(txt)
    result = ". ".join(kept)
    result = re.sub(r"\.\s*\.", ".", result)
    result = re.sub(r"([!?])\.", r"\1", result)
    return " ".join(result.split()).strip()


def render_explanation_html(items: list[dict[str, Any]]) -> str:
    """Render structured bilingual collocation items into safe, uniform HTML."""
    blocks: list[str] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        phrase = str(item.get("collocation") or "").strip()
        vi = str(item.get("vi") or "").strip()
        en = str(item.get("en") or "").strip()
        tip = str(item.get("tip") or "").strip()
        if not (phrase or vi or en):
            continue
        head_parts = []
        if phrase:
            head_parts.append(f'<span class="col-ex-phrase">{html.escape(phrase)}</span>')
        if vi:
            sep = " — " if phrase else ""
            head_parts.append(f'<span class="col-ex-vi">{sep}{html.escape(vi)}</span>')
        inner = [f'<div class="col-ex-head">{"".join(head_parts)}</div>']
        if en:
            inner.append(f'<div class="col-ex-en">{html.escape(en)}</div>')
        if tip:
            inner.append(f'<div class="col-ex-tip">💡 {html.escape(tip)}</div>')
        blocks.append(f'<div class="col-ex-item">{"".join(inner)}</div>')
    return "".join(blocks)


def _strip_code_fences(text: str) -> str:
    s = (text or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
    return s.strip()


def _parse_json_payload(text: str) -> dict[str, Any]:
    s = _strip_code_fences(text)
    try:
        data = json.loads(s)
    except json.JSONDecodeError:
        start = s.find("{")
        end = s.rfind("}")
        if start >= 0 and end > start:
            data = json.loads(s[start : end + 1])
        else:
            raise
    if isinstance(data, list):
        return {"cards": data}
    if not isinstance(data, dict):
        raise ValueError("Expected JSON object from AI provider")
    return data


# ---- Env & HTTP providers ---------------------------------------------------

def load_env_file(path: str) -> None:
    if not path or not os.path.isfile(path):
        return
    with open(path, "r", encoding="utf-8") as fh:
        for raw_line in fh:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            if key and key not in os.environ:
                os.environ[key] = val


def _http_post_json(url: str, payload: dict[str, Any], headers: dict[str, str] | None = None, timeout: int = 90) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    req_headers = {"Content-Type": "application/json", "User-Agent": "IELTS-Hub-Collocations/1.0"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=body, headers=req_headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _build_prompt(batch: list[dict[str, Any]]) -> str:
    payload = []
    for card in batch:
        nid = int(card["id"])
        fix = ZERO_BLANK_FIXES.get(nid, {})
        front = fix.get("front_fixed", card["front"])
        back = card["back"]
        subject = UNIT_SUBJECT_FIXES.get(card["unit_subject"], card["unit_subject"])
        hint = fix.get("missing")
        if not hint:
            _, grps = extract_missing_groups_deterministic(front, back)
            hint = "; ".join(g for g in grps if g)
        payload.append({
            "id": nid,
            "unit": f"{card['unit_number']} - {subject}",
            "front": front,
            "back": back,
            "missing_hint": hint,
        })

    return (
        "You are an expert IELTS & Cambridge English editor upgrading flashcards from "
        "'Cambridge English Collocations in Use - Intermediate' for a Vietnamese learner (target Band 6.5+).\n"
        "For EVERY input card below, return a JSON object {\"cards\": [...]} with the EXACT same `id` values.\n\n"
        "Schema for each card:\n"
        "{\n"
        '  "id": <integer>,\n'
        '  "missing": "<groups separated by \'; \', spaces inside each multi-word group>",\n'
        '  "back_html": "<original back with target collocations wrapped in <b class=\\"col-hl\\">...</b>>",\n'
        '  "tts": "<clean British English text to read aloud>",\n'
        '  "items": [\n'
        '    {"collocation": "<canonical English collocation>", "vi": "<concise natural Vietnamese meaning>", '
        '"en": "<short Cambridge-style English definition>", "tip": "<optional short Vietnamese usage/IELTS tip or empty string>"}\n'
        "  ]\n"
        "}\n\n"
        "STRICT RULES:\n"
        "1. `missing`: exact words that fill EVERY blank slot (`...` / `…`) in `front` in exact order, using `back` as ground truth. "
        "Separate DISTINCT words/phrases with `; ` (semicolon + space), while keeping normal spaces INSIDE a single multi-word blank/collocation "
        "(e.g. `crime rate; juvenile crime`, `the washing; the ironing`, `bitterly; pitch`, `quick`). "
        "NO commas, NO slashes, NO ellipses, NO HTML. "
        "For leading-letter hints like `a q…. meal`, write the FULL word `quick` (not `uick`). "
        "Use lowercase EXCEPT `I`, `I'm`, `I'll`, `I've`, `I'd`, proper nouns (e.g. `Britain`), and real acronyms (`UK`, `US`, `TV`, `PA`). "
        "Verify `missing_hint` carefully and fix it if it missed a word or included an extra word.\n"
        "2. `back_html`: keep the EXACT original wording and `<br>` tags of `back` (including notes like `[...]` or `(NOT ...)`), "
        "wrapping the target collocation(s) or filled blank words in `<b class=\"col-hl\">...</b>`. Never omit text from `back`.\n"
        "3. `tts`: clean, natural British English sentence(s) from `back` suitable for text-to-speech. "
        "Strip HTML tags, `[editorial notes]`, `(NOT ...)` warnings, stray footnote digits (e.g. `droopy2` -> `droopy`), "
        "and header lines ending with `+` (e.g. `strongly, thoroughly+`).\n"
        "4. `items`: 1 to 3 key collocations taught by this card (max 3 even for long list cards). "
        "`vi` must be natural, accurate Vietnamese (not word-for-word machine translation). "
        "`en` is one concise English phrase/sentence. "
        "`tip` is a brief Vietnamese note on preposition/register/common mistake/IELTS usage (or \"\" if none needed).\n"
        "5. Output ONLY valid JSON matching {\"cards\": [...]}.\n\n"
        "INPUT CARDS:\n"
        + json.dumps(payload, ensure_ascii=False)
    )


def _call_gemini(prompt: str, api_key: str, model: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
        },
    }
    resp = _http_post_json(url, payload, timeout=120)
    candidates = resp.get("candidates") or []
    if not candidates:
        raise RuntimeError(f"Gemini {model} returned no candidates")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    text = "".join(str(p.get("text") or "") for p in parts)
    if not text.strip():
        raise RuntimeError(f"Gemini {model} returned empty text")
    return text


def _call_groq(prompt: str, api_key: str, model: str) -> str:
    url = "https://api.groq.com/openai/v1/chat/completions"
    payload: dict[str, Any] = {
        "model": model,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": "You return only valid JSON matching the requested schema. No markdown fences."},
            {"role": "user", "content": prompt},
        ],
    }
    if "gpt-oss" not in model:
        payload["response_format"] = {"type": "json_object"}
    resp = _http_post_json(url, payload, headers={"Authorization": f"Bearer {api_key}"}, timeout=120)
    choices = resp.get("choices") or []
    if not choices:
        raise RuntimeError(f"Groq {model} returned no choices")
    content = (choices[0].get("message") or {}).get("content") or ""
    if not str(content).strip():
        raise RuntimeError(f"Groq {model} returned empty content")
    return str(content)


def _provider_candidates(env: dict[str, str]) -> list[tuple[str, str, str]]:
    """Return ordered list of (provider, model, api_key)."""
    out: list[tuple[str, str, str]] = []
    g_key = env.get("GEMINI_API_KEY", "").strip()
    if g_key:
        models = []
        configured = env.get("GEMINI_MODEL", "").strip()
        if configured:
            models.append(configured)
        for m in ("gemini-3.5-flash-lite", "gemini-2.5-flash-lite", "gemini-2.5-flash"):
            if m not in models:
                models.append(m)
        for m in models:
            out.append(("gemini", m, g_key))
    q_key = env.get("GROQ_API_KEY", "").strip()
    if q_key:
        for m in ("openai/gpt-oss-20b",):
            out.append(("groq", m, q_key))
    return out


class BatchExhaustedError(RuntimeError):
    """Raised when every configured provider fails on a batch."""


def call_ai_with_fallback(
    batch: list[dict[str, Any]],
    candidates: list[tuple[str, str, str]],
    cooldowns: dict[tuple[str, str], float],
) -> tuple[dict[str, Any], str]:
    """Call AI providers with fallback and cooldown tracking."""
    prompt = _build_prompt(batch)
    errors: list[str] = []
    backoffs = (8, 20, 40)

    for attempt in range(4):
        now = time.time()
        for provider, model, key in candidates:
            ck = (provider, model)
            if cooldowns.get(ck, 0.0) > now:
                continue
            try:
                raw_text = _call_gemini(prompt, key, model) if provider == "gemini" else _call_groq(prompt, key, model)
                parsed = _parse_json_payload(raw_text)
                return parsed, f"{provider}:{model}"
            except urllib.error.HTTPError as e:
                code = e.code
                try:
                    detail = e.read().decode("utf-8", errors="ignore")[:200]
                except Exception:
                    detail = ""
                errors.append(f"{provider}:{model} HTTP {code} {detail}".strip())
                if code == 404:
                    cooldowns[ck] = time.time() + 3600 * 12  # model unavailable
                elif code == 429:
                    cooldowns[ck] = time.time() + (25 if attempt == 0 else 60)
                elif code >= 500:
                    cooldowns[ck] = time.time() + 12
                else:
                    cooldowns[ck] = time.time() + 120
            except json.JSONDecodeError as e:
                errors.append(f"{provider}:{model} JSON error: {e}")
                raise  # let caller split batch in half
            except Exception as e:
                errors.append(f"{provider}:{model} error: {e}")
                cooldowns[ck] = time.time() + 10

        if attempt < len(backoffs):
            wait_s = backoffs[attempt]
            print(f"  transient failure (attempt {attempt + 1}/4), retrying in {wait_s}s...", flush=True)
            time.sleep(wait_s)
            # Clear short transient cooldowns on primary after sleeping so we re-try Gemini
            now2 = time.time()
            for provider, model, _ in candidates:
                ck = (provider, model)
                if cooldowns.get(ck, 0.0) - now2 < 300:
                    cooldowns.pop(ck, None)

    raise BatchExhaustedError("All AI providers failed: " + " | ".join(errors[-5:]))


def validate_and_build_record(card: dict[str, Any], ai_item: dict[str, Any] | None, provider_tag: str) -> dict[str, Any]:
    """Validate an AI response item against the raw card and build a final checkpoint record."""
    nid = int(card["id"])
    fix = ZERO_BLANK_FIXES.get(nid, {})
    front_effective = fix.get("front_fixed", card["front"])
    original_back = card["back"]
    unit_subject_fixed = UNIT_SUBJECT_FIXES.get(card["unit_subject"])
    det_missing = fix.get("missing") or " ".join(extract_missing_deterministic(front_effective, original_back))

    ai_item = ai_item if isinstance(ai_item, dict) else {}
    warnings: list[str] = []

    # 1. Missing
    if fix.get("missing"):
        missing = normalize_missing_string(fix["missing"])
    else:
        missing = normalize_missing_string(ai_item.get("missing", ""))
        if not missing:
            missing = normalize_missing_string(det_missing)
            warnings.append("missing_fallback")

    # 2. back_html
    back_html = str(ai_item.get("back_html") or "").strip()
    orig_plain = strip_html_text(original_back)
    cand_plain = strip_html_text(back_html)
    sim = difflib.SequenceMatcher(a=orig_plain.lower(), b=cand_plain.lower()).ratio() if orig_plain and cand_plain else 0.0
    if not back_html or sim < 0.85 or "col-hl" not in back_html:
        back_html = highlight_back_fallback(original_back, missing.split())
        if ai_item:
            warnings.append(f"back_fallback(sim={sim:.2f})")

    # 3. tts
    tts = strip_html_text(str(ai_item.get("tts") or ""))
    # Ensure no stray editorial brackets remain
    if "[" in tts or "]" in tts or re.search(r"\(\s*NOT\b", tts, re.IGNORECASE) or not tts:
        tts = clean_tts_text(original_back)
        if not tts:
            tts = orig_plain
        warnings.append("tts_cleaned")

    # 4. explanation_html
    items = ai_item.get("items") if isinstance(ai_item.get("items"), list) else []
    cleaned_items = []
    for it in items[:3]:
        if isinstance(it, dict) and (it.get("collocation") or it.get("vi") or it.get("en")):
            cleaned_items.append({
                "collocation": str(it.get("collocation") or "").strip(),
                "vi": str(it.get("vi") or "").strip(),
                "en": str(it.get("en") or "").strip(),
                "tip": str(it.get("tip") or "").strip(),
            })
    explanation_html = render_explanation_html(cleaned_items)

    rec: dict[str, Any] = {
        "id": nid,
        "unit_number": card["unit_number"],
        "unit_subject": unit_subject_fixed or card["unit_subject"],
        "front_orig": card["front"],
        "back_orig": original_back,
        "missing": missing,
        "back_html": back_html,
        "tts": tts,
        "items": cleaned_items,
        "explanation_html": explanation_html,
        "provider": provider_tag,
    }
    if fix.get("front_fixed"):
        rec["front_fixed"] = fix["front_fixed"]
    if unit_subject_fixed:
        rec["unit_subject_fixed"] = unit_subject_fixed
    if warnings:
        rec["warnings"] = warnings
    return rec


# ---- Subcommands ------------------------------------------------------------

def cmd_export(args: argparse.Namespace) -> None:
    col_path = os.path.abspath(args.col)
    if not os.path.isfile(col_path):
        sys.exit(f"Collection not found: {col_path}")
    conn = sqlite3.connect(f"file:{col_path}?mode=ro", uri=True)
    cur = conn.cursor()
    nt_id = None
    for cand_id, cand_name in cur.execute("SELECT id, name FROM notetypes").fetchall():
        if str(cand_name).casefold() == str(args.notetype).casefold():
            nt_id = cand_id
            break
    if nt_id is None:
        sys.exit(f"Note type not found: {args.notetype}")
    rows = cur.execute(
        "SELECT id, tags, flds FROM notes WHERE mid = ? ORDER BY id",
        (nt_id,),
    ).fetchall()
    conn.close()

    out = []
    for nid, tags, flds in rows:
        parts = flds.split("\x1f")
        out.append({
            "id": int(nid),
            "front": parts[0] if len(parts) > 0 else "",
            "back": parts[1] if len(parts) > 1 else "",
            "unit_number": parts[2] if len(parts) > 2 else "",
            "unit_subject": parts[3] if len(parts) > 3 else "",
            "tags": tags.strip().split() if tags and tags.strip() else [],
        })

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    print(f"Exported {len(out)} notes (notetype={args.notetype!r}) -> {args.out}")


def _load_checkpoint(path: str) -> dict[int, dict[str, Any]]:
    done: dict[int, dict[str, Any]] = {}
    if not os.path.isfile(path):
        return done
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                if "id" in rec and rec.get("explanation_html"):
                    done[int(rec["id"])] = rec
            except Exception:
                continue
    return done


def _process_batch(
    batch: list[dict[str, Any]],
    candidates: list[tuple[str, str, str]],
    cooldowns: dict[tuple[str, str], float],
) -> list[dict[str, Any]]:
    """Enrich a batch, splitting in half on JSON parse failure."""
    try:
        parsed, ptag = call_ai_with_fallback(batch, candidates, cooldowns)
    except json.JSONDecodeError:
        if len(batch) <= 1:
            raise
        mid = len(batch) // 2
        return (
            _process_batch(batch[:mid], candidates, cooldowns)
            + _process_batch(batch[mid:], candidates, cooldowns)
        )

    ai_cards = parsed.get("cards") if isinstance(parsed, dict) else []
    by_id: dict[int, dict[str, Any]] = {}
    for item in ai_cards or []:
        if isinstance(item, dict) and item.get("id") is not None:
            try:
                by_id[int(item["id"])] = item
            except (TypeError, ValueError):
                continue

    records: list[dict[str, Any]] = []
    missing_from_resp: list[dict[str, Any]] = []
    for card in batch:
        nid = int(card["id"])
        ai_item = by_id.get(nid)
        if ai_item is None:
            missing_from_resp.append(card)
        else:
            rec = validate_and_build_record(card, ai_item, ptag)
            if not rec["explanation_html"]:
                missing_from_resp.append(card)
            else:
                records.append(rec)

    # Retry any omitted cards individually (up to 1 split pass)
    if missing_from_resp and len(missing_from_resp) < len(batch):
        records.extend(_process_batch(missing_from_resp, candidates, cooldowns))
    elif missing_from_resp:
        if len(batch) > 1:
            mid = len(batch) // 2
            return (
                _process_batch(batch[:mid], candidates, cooldowns)
                + _process_batch(batch[mid:], candidates, cooldowns)
            )
        # Single card still missing explanation -> emit fallback record with warning
        c = missing_from_resp[0]
        rec = validate_and_build_record(c, None, ptag)
        rec.setdefault("warnings", []).append("ai_omitted")
        records.append(rec)

    return records


def cmd_enrich(args: argparse.Namespace) -> None:
    load_env_file(args.env_file)
    candidates = _provider_candidates(dict(os.environ))
    if not candidates:
        sys.exit("No GEMINI_API_KEY or GROQ_API_KEY found in environment or env file.")

    with open(args.input, "r", encoding="utf-8") as fh:
        raw_cards = json.load(fh)

    done = _load_checkpoint(args.out)
    pending = [c for c in raw_cards if int(c["id"]) not in done]
    if args.limit is not None:
        remaining_limit = max(0, args.limit - len(done)) if args.limit_total else args.limit
        pending = pending[:remaining_limit]

    print(
        f"Total raw: {len(raw_cards)} | Already done: {len(done)} | To process now: {len(pending)} "
        f"| Providers: {[f'{p}:{m}' for p, m, _ in candidates]}",
        flush=True,
    )
    if not pending:
        return

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    cooldowns: dict[tuple[str, str], float] = {}
    batch_size = max(1, int(args.batch_size))
    processed_now = 0
    started = time.time()

    with open(args.out, "a", encoding="utf-8") as out_fh:
        for i in range(0, len(pending), batch_size):
            batch = pending[i : i + batch_size]
            t0 = time.time()
            try:
                recs = _process_batch(batch, candidates, cooldowns)
            except BatchExhaustedError as e:
                print(f"STOPPING at offset {i}: {e}", flush=True)
                sys.exit(2)

            warn_cnt = 0
            providers_seen = set()
            for r in recs:
                if r.get("warnings"):
                    warn_cnt += 1
                providers_seen.add(r.get("provider", "?"))
                out_fh.write(json.dumps(r, ensure_ascii=False) + "\n")
                done[int(r["id"])] = r
            out_fh.flush()
            processed_now += len(recs)
            elapsed = time.time() - started
            print(
                f"[{len(done)}/{len(raw_cards)}] +{len(recs)} cards in {time.time() - t0:.1f}s "
                f"via {','.join(sorted(providers_seen))} | warnings={warn_cnt} | elapsed={elapsed:.0f}s",
                flush=True,
            )
            if i + batch_size < len(pending) and args.sleep > 0:
                time.sleep(args.sleep)

    print(f"Done enriching +{processed_now} cards (checkpoint total: {len(done)}/{len(raw_cards)}).", flush=True)


def apply_to_collection(
    col_path: str,
    enriched_records: list[dict[str, Any]],
    notetype_name: str = NOTETYPE_DEFAULT,
    backup_dir: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Apply enriched records to an Anki collection cleanly, preserving cards and revlog."""
    import anki.lang
    from anki.collection import Collection

    col_path = os.path.abspath(col_path)
    if not os.path.isfile(col_path):
        raise FileNotFoundError(f"Collection not found: {col_path}")

    backup_path = None
    if not dry_run and backup_dir:
        os.makedirs(backup_dir, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_path = os.path.join(backup_dir, f"pre-collocations-enhance-{stamp}.anki2")
        shutil.copy2(col_path, backup_path)

    anki.lang.set_lang("en")
    col = Collection(col_path)
    try:
        model = col.models.by_name(notetype_name)
        if not model:
            raise ValueError(f"Note type not found: {notetype_name}")

        existing_fields = [f["name"] for f in model["flds"]]
        added_fields = []
        for fname in ENHANCED_FIELDS:
            if fname not in existing_fields:
                col.models.add_field(model, col.models.new_field(fname))
                existing_fields.append(fname)
                added_fields.append(fname)

        model["css"] = ENHANCED_CSS
        model["tmpls"][0]["qfmt"] = ENHANCED_QFMT
        model["tmpls"][0]["afmt"] = ENHANCED_AFMT

        if not dry_run:
            col.models.save(model)

        revlog_before = col.db.scalar("SELECT count(*) FROM revlog") or 0
        cards_before = col.db.scalar("SELECT count(*) FROM cards") or 0

        updated = 0
        skipped = 0
        empty_missing = 0
        empty_explain = 0
        empty_tts = 0
        sample_card_info = None

        for rec in enriched_records:
            nid = int(rec["id"])
            try:
                note = col.get_note(nid)
            except Exception:
                skipped += 1
                continue

            if rec.get("front_fixed"):
                note["Front"] = rec["front_fixed"]
            if rec.get("unit_subject_fixed"):
                note["Unit Subject"] = rec["unit_subject_fixed"]
            note["Back"] = rec["back_html"]
            note["Missing"] = rec["missing"]
            note["Explanation"] = rec["explanation_html"]
            note["TTS"] = rec["tts"]

            if not note["Missing"].strip():
                empty_missing += 1
            if not note["Explanation"].strip():
                empty_explain += 1
            if not note["TTS"].strip():
                empty_tts += 1

            if not dry_run:
                col.update_note(note)
            updated += 1

            if sample_card_info is None and note.cards():
                c = note.cards()[0]
                if not dry_run:
                    c.load()
                sample_card_info = {
                    "note_id": nid,
                    "missing": note["Missing"],
                    "question": c.question(),
                    "answer": c.answer(),
                    "av_answer": [str(t) for t in c.answer_av_tags()],
                    "compare_exact": col.compare_answer(note["Missing"], note["Missing"], True),
                }

        revlog_after = col.db.scalar("SELECT count(*) FROM revlog") or 0
        cards_after = col.db.scalar("SELECT count(*) FROM cards") or 0

        return {
            "backup_path": backup_path,
            "dry_run": dry_run,
            "added_fields": added_fields,
            "updated": updated,
            "skipped": skipped,
            "empty_missing": empty_missing,
            "empty_explain": empty_explain,
            "empty_tts": empty_tts,
            "revlog_before": revlog_before,
            "revlog_after": revlog_after,
            "cards_before": cards_before,
            "cards_after": cards_after,
            "sample": sample_card_info,
        }
    finally:
        col.close()


def _build_reformat_prompt(edge_cases: list[dict[str, Any]]) -> str:
    payload = []
    for r in edge_cases:
        front = r.get("front_fixed") or r["front_orig"]
        payload.append({
            "id": int(r["id"]),
            "front": front,
            "back": r["back_orig"],
            "old_missing": r.get("missing", ""),
        })
    return (
        "Fix the `missing` field for each Cambridge Collocations flashcard below.\n"
        "Return ONLY valid JSON: {\"cards\": [{\"id\": <integer>, \"missing\": \"<formatted>\"}]}.\n\n"
        "RULES:\n"
        "- Fill every blank slot (`...` / `…`) in `front` in exact order using `back` as ground truth.\n"
        "- Separate DISTINCT blank slots / list items with `; ` (semicolon + space).\n"
        "- Keep normal single spaces INSIDE a single multi-word collocation/slot (e.g. `crime rate; juvenile crime`, `the washing; the ironing`, `make a point of noting it down`).\n"
        "- For leading-letter hints like `c... r...`, write the FULL words (`crime rate`).\n"
        "- Lowercase everything EXCEPT `I`, `I'm`, `I'll`, `I've`, `I'd`, and real acronyms (`UK`, `US`, `TV`, `PA`). Never capitalize normal words like `it` or `spending`.\n"
        "- Do NOT include literal literary ellipses `...` as a blank slot.\n"
        "- NO commas, NO slashes, NO ellipses, NO HTML in `missing`.\n\n"
        "CARDS:\n" + json.dumps(payload, ensure_ascii=False)
    )


def _call_reformat_ai(edge_cases: list[dict[str, Any]], env: dict[str, str]) -> dict[int, str]:
    candidates = _provider_candidates(env)
    if not candidates:
        return {}
    prompt = _build_reformat_prompt(edge_cases)
    cooldowns: dict[tuple[str, str], float] = {}
    backoffs = (8, 20, 40)
    for attempt in range(4):
        now = time.time()
        for provider, model, key in candidates:
            ck = (provider, model)
            if cooldowns.get(ck, 0.0) > now:
                continue
            try:
                raw_text = _call_gemini(prompt, key, model) if provider == "gemini" else _call_groq(prompt, key, model)
                parsed = _parse_json_payload(raw_text)
                out: dict[int, str] = {}
                for item in parsed.get("cards") or []:
                    if isinstance(item, dict) and item.get("id") is not None and item.get("missing"):
                        out[int(item["id"])] = str(item["missing"])
                print(f"AI resolved {len(out)}/{len(edge_cases)} edge cases via {provider}:{model}", flush=True)
                return out
            except urllib.error.HTTPError as e:
                code = e.code
                if code == 404:
                    cooldowns[ck] = time.time() + 3600 * 12
                else:
                    cooldowns[ck] = time.time() + 15
            except Exception as e:
                print(f"  reformat AI attempt failed ({provider}:{model}): {e}", flush=True)
                cooldowns[ck] = time.time() + 10
        if attempt < len(backoffs):
            time.sleep(backoffs[attempt])
            cooldowns = {k: v for k, v in cooldowns.items() if v - time.time() >= 300}
    return {}


def cmd_reformat_missing(args: argparse.Namespace) -> None:
    load_env_file(args.env_file)
    with open(args.input, "r", encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh if line.strip()]

    det_ok = 0
    zero_fixed = 0
    edge_cases: list[dict[str, Any]] = []
    new_missing: dict[int, str] = {}

    for r in rows:
        nid = int(r["id"])
        if nid in ZERO_BLANK_FIXES:
            new_missing[nid] = normalize_missing_string(ZERO_BLANK_FIXES[nid]["missing"])
            zero_fixed += 1
            continue
        front = r.get("front_fixed") or r["front_orig"]
        back = r["back_orig"]
        all_caps = _is_all_caps_text(back)
        gmeta, groups = extract_missing_groups_deterministic(front, back)
        non_empty = [g for g in groups if g]
        if len(gmeta) > 0 and len(non_empty) == len(gmeta) and all(len(g.split()) <= 6 for g in groups):
            cand = normalize_missing_string("; ".join(groups), all_caps_ctx=all_caps)
            if cand:
                new_missing[nid] = cand
                det_ok += 1
                continue
        edge_cases.append(r)

    ai_resolved: dict[int, str] = {}
    if edge_cases and not args.no_ai:
        for i in range(0, len(edge_cases), 15):
            chunk = edge_cases[i : i + 15]
            ai_resolved.update(_call_reformat_ai(chunk, dict(os.environ)))

    edge_ok = 0
    edge_fallback = 0
    ai_ids = []
    for r in edge_cases:
        nid = int(r["id"])
        all_caps = _is_all_caps_text(r["back_orig"])
        if nid in ai_resolved:
            cand = normalize_missing_string(ai_resolved[nid], all_caps_ctx=all_caps)
            if cand:
                new_missing[nid] = cand
                edge_ok += 1
                ai_ids.append(nid)
                continue
        # Deterministic partial fallback (keep non-empty groups), else old missing normalized
        front = r.get("front_fixed") or r["front_orig"]
        _, groups = extract_missing_groups_deterministic(front, r["back_orig"])
        non_empty = [g for g in groups if g]
        if non_empty:
            new_missing[nid] = normalize_missing_string("; ".join(non_empty), all_caps_ctx=all_caps)
        else:
            new_missing[nid] = normalize_missing_string(r.get("missing", ""), all_caps_ctx=all_caps)
        edge_fallback += 1

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    single_grp = 0
    multi_grp = 0
    empty_cnt = 0
    with open(args.out, "w", encoding="utf-8") as fh:
        for r in rows:
            nid = int(r["id"])
            old_m = r.get("missing", "")
            updated_m = new_missing[nid]
            r["missing_old_space"] = old_m
            r["missing"] = updated_m
            if not updated_m.strip():
                empty_cnt += 1
            elif "; " in updated_m:
                multi_grp += 1
            else:
                single_grp += 1
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    print(json.dumps({
        "total": len(rows),
        "zero_fixed": zero_fixed,
        "deterministic_ok": det_ok,
        "edge_cases": len(edge_cases),
        "ai_resolved": edge_ok,
        "edge_fallback": edge_fallback,
        "ai_resolved_ids": ai_ids,
        "single_group": single_grp,
        "multi_group": multi_grp,
        "empty_missing": empty_cnt,
    }, ensure_ascii=False, indent=2))


def cmd_apply(args: argparse.Namespace) -> None:
    records = []
    with open(args.enriched, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                records.append(json.loads(line))

    res = apply_to_collection(
        col_path=args.col,
        enriched_records=records,
        notetype_name=args.notetype,
        backup_dir=args.backup_dir,
        dry_run=args.dry_run,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="Enhance Cambridge Collocations Anki deck")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_exp = sub.add_parser("export", help="Export Basic+ notes read-only to JSON")
    p_exp.add_argument("--col", required=True)
    p_exp.add_argument("--out", required=True)
    p_exp.add_argument("--notetype", default=NOTETYPE_DEFAULT)
    p_exp.set_defaults(func=cmd_export)

    p_enr = sub.add_parser("enrich", help="Enrich exported notes with AI (resumable JSONL)")
    p_enr.add_argument("--input", required=True)
    p_enr.add_argument("--out", required=True)
    p_enr.add_argument("--env-file", default=os.path.expanduser("~/.config/ielts-hub/hub.env"))
    p_enr.add_argument("--batch-size", type=int, default=18)
    p_enr.add_argument("--limit", type=int, default=None)
    p_enr.add_argument("--limit-total", action="store_true", help="Treat --limit as total checkpoint target")
    p_enr.add_argument("--sleep", type=float, default=1.2)
    p_enr.set_defaults(func=cmd_enrich)

    p_ref = sub.add_parser("reformat-missing", help="Reformat Missing field to use '; ' between blank groups")
    p_ref.add_argument("--input", required=True)
    p_ref.add_argument("--out", required=True)
    p_ref.add_argument("--env-file", default=os.path.expanduser("~/.config/ielts-hub/hub.env"))
    p_ref.add_argument("--no-ai", action="store_true")
    p_ref.set_defaults(func=cmd_reformat_missing)

    p_app = sub.add_parser("apply", help="Apply enriched JSONL to an Anki collection")
    p_app.add_argument("--col", required=True)
    p_app.add_argument("--enriched", required=True)
    p_app.add_argument("--notetype", default=NOTETYPE_DEFAULT)
    p_app.add_argument("--backup-dir", default=None)
    p_app.add_argument("--dry-run", action="store_true")
    p_app.set_defaults(func=cmd_apply)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
