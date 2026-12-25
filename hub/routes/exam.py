"""CD-IELTS Mock Exam Center API under /api/exam/."""
import datetime
import mimetypes
import re
import zoneinfo

from flask import Blueprint, current_app, g, jsonify, request, send_file

from .. import (
    activity,
    ai_provider,
    exam_service,
    ielts_pack,
    listening_exam_pack as lpack,
    reading_pack as rpack,
    speaking_bank,
    speaking_service,
    writing_bank,
)
from ..db import get_db
from ..security import login_required

bp = Blueprint("exam", __name__, url_prefix="/api/exam")


def _json():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _today_iso():
    tz = zoneinfo.ZoneInfo(g.user["timezone"])
    return datetime.datetime.now(tz).date().isoformat()


def _pack_dir():
    return current_app.config.get("IELTS_PACK_DIR", "")


def _build_writing_mocks(pack_dir):
    """Build paired (Task 1 + Task 2) mock tests from Cam OCR prompts + curated samples."""
    data = writing_bank.load_prompts(pack_dir)
    t1_list = data.get("task1", [])
    t2_list = data.get("task2", [])

    def _cam_key(item):
        if item.get("book") and item.get("test"):
            try:
                return (int(item["book"]), int(item["test"]))
            except (TypeError, ValueError):
                pass
        ref = str(item.get("camRef") or "")
        m = re.search(r"Cam(?:bridge)?\s*(\d+)\D+Test\s*(\d+)", ref, re.IGNORECASE)
        if m:
            return (int(m.group(1)), int(m.group(2)))
        return None

    t1_by_cam = {}
    t1_samples = []
    for it in t1_list:
        ck = _cam_key(it)
        if ck:
            t1_by_cam[ck] = it
        else:
            t1_samples.append(it)

    t2_by_cam = {}
    t2_samples = []
    for it in t2_list:
        ck = _cam_key(it)
        if ck:
            t2_by_cam[ck] = it
        else:
            t2_samples.append(it)

    mocks = []
    # Official paired Cam tests first (newest book/test first)
    for ck in sorted(set(t1_by_cam) & set(t2_by_cam), reverse=True):
        book, tnum = ck
        mocks.append({
            "id": f"cam{book:02d}_t{tnum}",
            "title": f"Cambridge IELTS {book} — Test {tnum}",
            "source": f"Cam {book} Test {tnum}",
            "hasChart": bool(t1_by_cam[ck].get("chartFile")),
            "task1": t1_by_cam[ck],
            "task2": t2_by_cam[ck],
        })

    # Curated sample pairs
    for i in range(min(len(t1_samples), len(t2_samples), 4)):
        t1, t2 = t1_samples[i], t2_samples[i]
        mocks.append({
            "id": f"sample_w{i + 1}",
            "title": f"Sample Mock {i + 1}: {t1.get('type', 'Task 1')} + {t2.get('type', 'Essay')}",
            "source": "Sample Practice",
            "hasChart": bool(t1.get("chartFile")),
            "task1": t1,
            "task2": t2,
        })
    return mocks


def _parse_cam_speaking_raw(raw_text, book, test_num):
    """Parse OCR/text Cambridge Speaking page (PART 1 / PART 2 / PART 3) into structured turns."""
    text = str(raw_text or "").replace("\r", "\n")
    m_p1 = re.search(r"\bPART\s*1\b", text, re.IGNORECASE)
    m_p2 = re.search(r"\bPART\s*2\b", text, re.IGNORECASE)
    m_p3 = re.search(r"\bPART\s*3\b", text, re.IGNORECASE)

    def _slice(start_m, end_m):
        if not start_m:
            return ""
        end = end_m.start() if end_m else len(text)
        return text[start_m.end():end].strip()

    def _extract_questions(block):
        qs = []
        # Split into lines, stitch wrapped lines ending without "?" onto next line
        cleaned = []
        for ln in block.splitlines():
            s = re.sub(r"^[•◦°·\-\*o]+\s*", "", ln.strip()).strip()
            s = re.sub(r"\[Why[^\]]*\]", "", s, flags=re.IGNORECASE).strip()
            if not s or re.match(
                r"^(?:EXAMPLE|Example\s*questions?:|Discussion\s*topics?:|The\s*examiner|You\s*will|familiar\s*topics\.?|https?://|\d+$)",
                s, re.IGNORECASE
            ):
                continue
            cleaned.append(s)
        buf = ""
        for s in cleaned:
            if not buf:
                buf = s
            elif "?" in buf or len(buf) > 120:
                qs.append(buf)
                buf = s
            else:
                buf = buf + " " + s
            if buf.endswith("?"):
                qs.append(buf)
                buf = ""
        if buf and "?" in buf:
            qs.append(buf)
        return [re.sub(r"\s+", " ", q).strip() for q in qs if "?" in q and len(q) >= 12][:5]

    p1_qs = _extract_questions(_slice(m_p1, m_p2))
    p2_raw = _slice(m_p2, m_p3)
    p3_qs = _extract_questions(_slice(m_p3, None))

    # Extract Part 2 cue sentence ("Describe ...") and bullet points after "You should say:"
    topic = f"Cambridge {book} · Test {test_num}"
    cue = ""
    bullets = []
    if p2_raw:
        m_desc = re.search(r"(Describe\b.*?)(?:You\s*should\s*say:?|$)", p2_raw, re.IGNORECASE | re.DOTALL)
        if m_desc:
            cue = re.sub(r"\s+", " ", m_desc.group(1)).strip(" .:") + "."
            topic = cue[:70].rstrip(".")
        m_say = re.search(r"You\s*should\s*say:?\s*(.*)", p2_raw, re.IGNORECASE | re.DOTALL)
        if m_say:
            b_lines = []
            for ln in m_say.group(1).splitlines():
                s = re.sub(r"^[•◦°·\-\*o]+\s*", "", ln.strip()).strip()
                if not s or re.match(r"^(?:https?://|\d+$)", s, re.IGNORECASE):
                    continue
                if re.match(r"^(?:and\s*explain|when|where|what|who|how|why)\b", s, re.IGNORECASE):
                    b_lines.append(s)
                elif b_lines:
                    b_lines[-1] = b_lines[-1] + " " + s
                else:
                    b_lines.append(s)
            bullets = [re.sub(r"\s+", " ", b).strip() for b in b_lines if len(b) >= 4][:5]
    return p1_qs, {"topic": topic, "cue": cue or f"Describe a topic from Cambridge IELTS {book} Test {test_num}.", "bullets": bullets}, p3_qs


def _build_speaking_mocks(pack_dir):
    """Return OCR-extracted Cam 18-19 Speaking sets (first!) + 12 curated Part 1-2-3 mocks."""
    bank = speaking_bank.get_bank()
    cam_mocks = []
    curated_mocks = []
    for m in bank.get("mock", []):
        curated_mocks.append({
            "id": m["id"],
            "title": m["title"],
            "source": "Cambridge-style Mock",
            "part1": m.get("part1", []),
            "part2": m.get("part2", {}),
            "part3": m.get("part3", []),
        })
    import json, os
    prompts_path = os.path.join(pack_dir, "prompts.json") if pack_dir else ""
    if prompts_path and os.path.isfile(prompts_path):
        try:
            with open(prompts_path, encoding="utf-8") as f:
                raw = json.load(f)
            warmups = bank.get("warmup", [])
            items = sorted(
                [x for x in raw.get("speaking", []) if isinstance(x, dict) and x.get("book") and x.get("test")],
                key=lambda x: (int(x["book"]), int(x["test"])),
                reverse=True,
            )
            for idx, item in enumerate(items):
                book = int(item["book"])
                test_num = int(item["test"])
                if item.get("raw"):
                    p1_qs, p2_obj, p3_qs = _parse_cam_speaking_raw(item["raw"], book, test_num)
                else:
                    p1_qs = item.get("part1") if isinstance(item.get("part1"), list) else []
                    p2_obj = {
                        "topic": str(item.get("topic") or f"Cam {book} Test {test_num} Part 2"),
                        "cue": str(item.get("part2Text") or item.get("cue") or "").strip(),
                        "bullets": item.get("bullets") or [],
                    }
                    p3_qs = item.get("part3") if isinstance(item.get("part3"), list) else []
                if not p1_qs and warmups:
                    w = warmups[idx % len(warmups)]
                    p1_qs = [w["starter"]] + list(w.get("followUps", [])[:3])
                if not p2_obj.get("cue"):
                    continue
                if not p3_qs:
                    p3_qs = [
                        "Why do you think this topic is important for many people today?",
                        "How has this changed compared to 20 years ago in your country?",
                        "Do you think the situation will change in the next ten years?",
                    ]
                cam_mocks.append({
                    "id": f"cam{book:02d}_t{test_num}",
                    "title": f"Cambridge IELTS {book} — Test {test_num}",
                    "source": f"Cam {book} Test {test_num}",
                    "part1": p1_qs[:5],
                    "part2": p2_obj,
                    "part3": p3_qs[:5],
                })
        except (OSError, json.JSONDecodeError, ValueError):
            pass
    return cam_mocks + curated_mocks


@bp.before_request
@login_required
def _guard():
    return None


@bp.get("/overview")
def overview():
    conn = get_db()
    pack_dir = _pack_dir()
    l_cat = lpack.load_catalog(pack_dir)
    r_cat = rpack.load_catalog(pack_dir)
    l_complete = sum(
        1 for b in l_cat.get("books", []) for t in b.get("tests", []) if t.get("audioComplete", True)
    )
    return jsonify({
        "readiness": exam_service.readiness_summary(conn, g.user["id"]),
        "recentAttempts": exam_service.list_attempts(conn, g.user["id"], limit=20),
        "ai": ai_provider.provider_status(current_app.config),
        "counts": {
            "listening": l_complete,
            "reading": int(r_cat.get("totalTests", 0)),
            "writing": len(_build_writing_mocks(pack_dir)),
            "speaking": len(_build_speaking_mocks(pack_dir)),
        },
    })


@bp.get("/attempts")
def list_attempts():
    skill = request.args.get("skill", "").strip().lower() or None
    return jsonify(exam_service.list_attempts(get_db(), g.user["id"], skill=skill, limit=60))


@bp.get("/attempts/<int:attempt_id>")
def get_attempt(attempt_id):
    att = exam_service.get_attempt(get_db(), g.user["id"], attempt_id)
    if not att:
        return jsonify(error="Exam attempt not found."), 404
    return jsonify(att)


@bp.delete("/attempts/<int:attempt_id>")
def delete_attempt(attempt_id):
    if not exam_service.delete_attempt(get_db(), g.user["id"], attempt_id):
        return jsonify(error="Exam attempt not found."), 404
    return jsonify(ok=True)


@bp.patch("/attempts/<int:attempt_id>/override")
def override_attempt(attempt_id):
    """Manually mark Listening/Reading questions correct/wrong & recalculate band."""
    conn = get_db()
    att = exam_service.get_attempt(conn, g.user["id"], attempt_id)
    if not att:
        return jsonify(error="Exam attempt not found."), 404
    if att["skill"] not in ("listening", "reading"):
        return jsonify(error="Manual override is only for Listening/Reading exams."), 400

    data = _json()
    overrides = {}
    if isinstance(data.get("overrides"), dict):
        for k, v in data["overrides"].items():
            try:
                overrides[int(k)] = bool(v)
            except (TypeError, ValueError):
                continue
    elif "q" in data and "ok" in data:
        try:
            overrides[int(data["q"])] = bool(data["ok"])
        except (TypeError, ValueError):
            return jsonify(error="Invalid question number."), 400
    if not overrides:
        return jsonify(error="No overrides provided."), 400

    fb = dict(att.get("feedback") or {})
    results = list(fb.get("results") or [])
    if not results:
        return jsonify(error="Attempt has no question results to override."), 400

    for r in results:
        qn = int(r.get("q", 0))
        if qn in overrides:
            r["ok"] = overrides[qn]
            r["gradable"] = True
            r["manualOverride"] = True

    gradable = [r for r in results if r.get("gradable")]
    correct = sum(1 for r in gradable if r.get("ok"))
    total = len(gradable)
    if att["skill"] == "listening":
        band = lpack.estimate_listening_band(correct, total) if total else None
        tid = att.get("testId", "")
        part_scores = []
        for p in (1, 2, 3, 4):
            items = [r for r in results if (p - 1) * 10 + 1 <= int(r["q"]) <= p * 10 and r.get("gradable")]
            part_scores.append({
                "part": p,
                "correct": sum(1 for r in items if r.get("ok")),
                "total": len(items),
                "trackId": f"{tid}_p{p}" if re.fullmatch(r"cam\d{2}_t[1-4]", tid) else "",
            })
        subscores = {"partScores": part_scores}
        fb["partScores"] = part_scores
    else:
        band = writing_bank.estimate_reading_band(correct, total) if total else None
        passage_scores = []
        for part, qs, qe in ((1, 1, 13), (2, 14, 26), (3, 27, 40)):
            items = [r for r in results if qs <= int(r["q"]) <= qe and r.get("gradable")]
            passage_scores.append({
                "part": part,
                "qStart": qs,
                "qEnd": qe,
                "correct": sum(1 for r in items if r.get("ok")),
                "total": len(items),
            })
        subscores = {"passageScores": passage_scores}
        fb["passageScores"] = passage_scores

    fb["results"] = results
    fb["correct"] = correct
    fb["total"] = total
    fb["band"] = band

    exam_service.update_attempt_score(conn, g.user["id"], attempt_id, correct, total, band, subscores, fb)
    updated = exam_service.get_attempt(conn, g.user["id"], attempt_id)
    return jsonify(updated)


# ---- Listening Mock Exam --------------------------------------------------------

@bp.get("/listening/catalog")
def listening_catalog():
    return jsonify(lpack.load_catalog(_pack_dir()))


@bp.get("/listening/test/<test_id>")
def listening_test(test_id):
    try:
        test = lpack.load_test(_pack_dir(), test_id)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    if not test:
        return jsonify(error="Listening exam test not found."), 404
    return jsonify(lpack.public_test(test))


@bp.get("/listening/image/<book_dir>/<filename>")
def listening_image(book_dir, filename):
    path = lpack.page_image_path(_pack_dir(), book_dir, filename)
    if not path:
        return jsonify(error="Image not found."), 404
    mime = mimetypes.guess_type(path)[0] or "image/jpeg"
    resp = send_file(path, mimetype=mime, max_age=86400)
    resp.headers["Cache-Control"] = "private, max-age=86400"
    return resp


@bp.post("/listening/grade")
def listening_grade():
    data = _json()
    test_id = str(data.get("testId") or "")
    try:
        test = lpack.load_test(_pack_dir(), test_id)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    if not test:
        return jsonify(error="Listening exam test not found."), 404

    user_answers = data.get("answers") if isinstance(data.get("answers"), dict) else {}
    duration_sec = int(data.get("durationSec") or 0) if str(data.get("durationSec", "")).isdigit() else 0
    strict_mode = bool(data.get("strictMode", True))
    graded = lpack.grade_test(test, user_answers)

    today = _today_iso()
    conn = get_db()
    attempt_id = exam_service.save_attempt(conn, g.user["id"], {
        "skill": "listening",
        "date": today,
        "testId": test_id,
        "title": test["title"],
        "strictMode": strict_mode,
        "rawScore": graded["correct"],
        "maxScore": graded["total"],
        "bandScore": graded["band"],
        "subscores": {"partScores": graded["partScores"]},
        "answers": user_answers,
        "feedback": {
            "results": graded["results"],
            "partScores": graded["partScores"],
            "keyImageUrl": graded["keyImageUrl"],
        },
        "durationSec": duration_sec,
    })

    # Tick Listening streak habit on /today
    acc = round(graded["correct"] * 100.0 / graded["total"], 1) if graded["total"] else 0.0
    try:
        ielts_pack.add_session(conn, g.user["id"], {
            "trackId": f"{test_id}_p1",
            "date": today,
            "mode": "exam",
            "title": f"Mock Exam: {test['title']}",
            "segmentsDone": 4,
            "accuracy": acc,
            "notes": f"Listening Mock {graded['correct']}/{graded['total']} (Band {graded['band']})",
        })
    except ValueError:
        pass

    graded["attemptId"] = attempt_id
    graded["skill"] = "listening"
    graded["title"] = test["title"]
    graded["testId"] = test_id
    return jsonify(graded)


# ---- Reading Mock Exam ----------------------------------------------------------

@bp.get("/reading/catalog")
def reading_catalog():
    return jsonify(rpack.load_catalog(_pack_dir()))


@bp.get("/reading/test/<test_id>")
def reading_test(test_id):
    try:
        test = rpack.load_test(_pack_dir(), test_id)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    if not test:
        return jsonify(error="Reading exam test not found."), 404
    book_dir = f"cam{int(test['book']):02d}"
    passages = []
    for p in test.get("passages", []):
        passages.append({
            "id": p["id"],
            "part": p["part"],
            "title": p.get("title", f"Reading Passage {p['part']}"),
            "qStart": p["qStart"],
            "qEnd": p["qEnd"],
            "hasText": bool(p.get("hasText")),
            "passageText": p.get("passageText", ""),
            "questionsText": p.get("questionsText", ""),
            "pages": [f"/api/reading/page/{book_dir}/{fn}" for fn in p.get("pages", [])],
        })
    # Deliberately omit answers & keyImageUrl until submission
    return jsonify({
        "id": test["id"],
        "book": test["book"],
        "test": test["test"],
        "title": test["title"],
        "isScanned": bool(test.get("isScanned")),
        "hasAnswerKey": bool(test.get("hasAnswerKey")),
        "answerCount": test.get("answerCount", 0),
        "passages": passages,
    })


@bp.post("/reading/grade")
def reading_grade():
    data = _json()
    test_id = str(data.get("testId") or "")
    try:
        test = rpack.load_test(_pack_dir(), test_id)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    if not test:
        return jsonify(error="Reading exam test not found."), 404

    user_answers = data.get("answers") if isinstance(data.get("answers"), dict) else {}
    duration_sec = int(data.get("durationSec") or 0) if str(data.get("durationSec", "")).isdigit() else 0
    strict_mode = bool(data.get("strictMode", True))
    graded = rpack.grade_answers(test.get("answers", {}), user_answers, q_start=1, q_end=40, ai_keys=test.get("aiKeys"))
    results = [
        {
            "q": it["q"],
            "part": 1 if it["q"] <= 13 else (2 if it["q"] <= 26 else 3),
            "user": it["user"],
            "expected": it["expected"],
            "ok": bool(it["ok"]) if it["ok"] is not None else False,
            "gradable": it["ok"] is not None,
            "aiChecked": bool(it.get("aiChecked")),
        }
        for it in graded["items"]
    ]
    correct_count = graded["correctCount"]
    total_graded = graded["totalGraded"]

    # Compute per-passage scores
    ranges = [(1, 1, 13), (2, 14, 26), (3, 27, 40)]
    passage_scores = []
    for part, qs, qe in ranges:
        items = [r for r in results if qs <= r["q"] <= qe and r["gradable"]]
        passage_scores.append({
            "part": part,
            "qStart": qs,
            "qEnd": qe,
            "correct": sum(1 for r in items if r["ok"]),
            "total": len(items),
        })

    book_dir = f"cam{int(test['book']):02d}"
    key_img = test.get("keyImage", "")
    key_url = f"/api/reading/page/{book_dir}/{key_img}" if key_img else ""
    today = _today_iso()
    conn = get_db()

    attempt_id = exam_service.save_attempt(conn, g.user["id"], {
        "skill": "reading",
        "date": today,
        "testId": test_id,
        "title": test["title"],
        "strictMode": strict_mode,
        "rawScore": correct_count,
        "maxScore": total_graded,
        "bandScore": graded["estBand"],
        "subscores": {"passageScores": passage_scores},
        "answers": user_answers,
        "feedback": {
            "results": results,
            "passageScores": passage_scores,
            "keyImageUrl": key_url,
        },
        "durationSec": duration_sec,
    })

    if total_graded > 0:
        ielts_pack.add_reading_log(conn, g.user["id"], {
            "date": today,
            "book": int(test["book"]),
            "testNum": int(test["test"]),
            "passage": "full",
            "correctCount": correct_count,
            "totalCount": total_graded,
            "weakTypes": "",
            "notes": f"Mock Exam (strict={int(strict_mode)})",
        })

    return jsonify({
        "attemptId": attempt_id,
        "skill": "reading",
        "testId": test_id,
        "title": test["title"],
        "correct": correct_count,
        "total": total_graded,
        "band": graded["estBand"],
        "passageScores": passage_scores,
        "results": results,
        "keyImageUrl": key_url,
    })


# ---- Writing Mock Exam ----------------------------------------------------------

@bp.get("/writing/catalog")
def writing_catalog():
    return jsonify({"tests": _build_writing_mocks(_pack_dir())})


@bp.post("/writing/grade")
def writing_grade():
    data = _json()
    test_id = str(data.get("testId") or "custom")
    title = str(data.get("title") or "Writing Mock Exam")[:200]
    t1_prompt = str(data.get("task1Prompt") or "").strip()
    t1_essay = str(data.get("task1Essay") or "").strip()
    t2_prompt = str(data.get("task2Prompt") or "").strip()
    t2_essay = str(data.get("task2Essay") or "").strip()
    duration_sec = int(data.get("durationSec") or 0) if str(data.get("durationSec", "")).isdigit() else 0
    strict_mode = bool(data.get("strictMode", True))

    wc1 = len(re.findall(r"[A-Za-z0-9'-]+", t1_essay))
    wc2 = len(re.findall(r"[A-Za-z0-9'-]+", t2_essay))

    ai_status = ai_provider.provider_status(current_app.config)
    feedback = None
    band = None
    offline_only = False

    if ai_status["configured"] and (wc1 >= 20 or wc2 >= 20):
        try:
            feedback = ai_provider.evaluate_writing_mock(
                current_app.config, t1_prompt, t1_essay, t2_prompt, t2_essay
            )
            band = feedback.get("weightedOverall")
        except ai_provider.AIConfigError:
            offline_only = True
        except ai_provider.AIProviderError as e:
            return jsonify(error=str(e)), 502
    else:
        offline_only = True

    if offline_only or feedback is None:
        warnings1 = [f"Chỉ có {wc1}/150 từ tối thiểu."] if wc1 < 150 else []
        warnings2 = [f"Chỉ có {wc2}/250 từ tối thiểu."] if wc2 < 250 else []
        feedback = {
            "offline": True,
            "weightedOverall": None,
            "formula": "(Task 1 + 2 × Task 2) / 3",
            "task1": {
                "wordCount": wc1, "minWords": 150,
                "bandEstimate": {}, "warningsVi": warnings1,
                "strengthsVi": [], "grammarErrors": [], "upgradedParagraph": "",
            },
            "task2": {
                "wordCount": wc2, "minWords": 250,
                "bandEstimate": {}, "warningsVi": warnings2,
                "strengthsVi": [], "grammarErrors": [], "upgradedParagraph": "",
            },
            "overallNoteVi": "Đã lưu bài thi ở chế độ offline (chưa cấu hình AI key hoặc bài quá ngắn để chấm).",
            "nextStepVi": "Thêm GEMINI_API_KEY / GROQ_API_KEY để nhận chấm điểm chi tiết.",
        }

    today = _today_iso()
    conn = get_db()
    all_errs = (feedback.get("task1", {}).get("grammarErrors", []) or []) + (
        feedback.get("task2", {}).get("grammarErrors", []) or []
    )
    if all_errs:
        speaking_service.record_mistakes(conn, g.user["id"], all_errs, source="writing")

    # Tick Writing habit for today
    activity.set_practice(conn, g.user["id"], today, True, f"Writing Mock: {title} ({wc1}+{wc2}w)")

    attempt_id = exam_service.save_attempt(conn, g.user["id"], {
        "skill": "writing",
        "date": today,
        "testId": test_id,
        "title": title,
        "strictMode": strict_mode,
        "rawScore": wc1 + wc2,
        "maxScore": 400,
        "bandScore": band,
        "subscores": {
            "task1Band": feedback.get("task1", {}).get("bandEstimate", {}).get("overall"),
            "task2Band": feedback.get("task2", {}).get("bandEstimate", {}).get("overall"),
            "task1Words": wc1,
            "task2Words": wc2,
        },
        "answers": {
            "task1Prompt": t1_prompt, "task1Essay": t1_essay,
            "task2Prompt": t2_prompt, "task2Essay": t2_essay,
        },
        "feedback": feedback,
        "durationSec": duration_sec,
    })

    feedback["attemptId"] = attempt_id
    feedback["skill"] = "writing"
    feedback["testId"] = test_id
    feedback["title"] = title
    feedback["band"] = band
    return jsonify(feedback)


# ---- Speaking Full Mock Exam (Part 1 -> 2 -> 3) ---------------------------------

@bp.get("/speaking/catalog")
def speaking_catalog():
    return jsonify({"tests": _build_speaking_mocks(_pack_dir())})


@bp.post("/speaking/transcribe")
def speaking_transcribe():
    """Transcribe one mock turn quietly (NO feedback returned mid-exam)."""
    if request.content_type and "multipart/form-data" in request.content_type:
        upload = request.files.get("audio")
        if upload is None:
            return jsonify(error="No audio file uploaded."), 400
        audio_bytes = upload.read()
        if not audio_bytes:
            return jsonify(error="Empty audio recording."), 400
        raw_dur = request.form.get("durationSec", "").strip()
        try:
            dur = float(raw_dur) if raw_dur else None
        except ValueError:
            dur = None
        fallback_text = request.form.get("transcript", "").strip()
        try:
            res = ai_provider.transcribe_audio_only(
                current_app.config,
                audio_bytes,
                filename=upload.filename or "speech.webm",
                mime_type=upload.mimetype or "audio/webm",
                duration_sec=dur,
            )
            return jsonify(res)
        except (ai_provider.AIConfigError, ai_provider.AIProviderError) as e:
            return jsonify({
                "transcript": fallback_text,
                "fluency": ai_provider.compute_fluency_metrics(fallback_text, [], dur),
                "sttProvider": "offline",
                "warning": str(e),
            })
    else:
        data = _json()
        text = str(data.get("transcript") or "").strip()
        dur = data.get("durationSec")
        try:
            dur = float(dur) if dur is not None else None
        except (TypeError, ValueError):
            dur = None
        return jsonify({
            "transcript": text,
            "fluency": ai_provider.compute_fluency_metrics(text, [], dur),
            "sttProvider": "manual",
        })


@bp.post("/speaking/grade")
def speaking_grade():
    data = _json()
    test_id = str(data.get("testId") or "custom")
    title = str(data.get("title") or "Speaking Full Mock")[:200]
    turns = data.get("turns") if isinstance(data.get("turns"), list) else []
    duration_sec = int(data.get("durationSec") or 0) if str(data.get("durationSec", "")).isdigit() else 0
    strict_mode = bool(data.get("strictMode", True))

    if not turns:
        return jsonify(error="No speaking turns submitted."), 400

    ai_status = ai_provider.provider_status(current_app.config)
    has_text = any(str(t.get("transcript") or "").strip() for t in turns if isinstance(t, dict))
    feedback = None
    offline_only = False

    if ai_status["configured"] and has_text:
        try:
            feedback = ai_provider.evaluate_speaking_mock(current_app.config, title, turns)
        except ai_provider.AIConfigError:
            offline_only = True
        except ai_provider.AIProviderError as e:
            return jsonify(error=str(e)), 502
    else:
        offline_only = True

    if offline_only or feedback is None:
        total_words = sum(len(re.findall(r"[A-Za-z0-9']+", str(t.get("transcript") or ""))) for t in turns if isinstance(t, dict))
        wpm_vals = [float(t["fluency"]["wpm"]) for t in turns if isinstance(t, dict) and isinstance(t.get("fluency"), dict) and t["fluency"].get("wpm")]
        avg_wpm = round(sum(wpm_vals) / len(wpm_vals), 1) if wpm_vals else None
        feedback = {
            "offline": True,
            "bandEstimate": {"fc": None, "lr": None, "gra": None, "pr": None, "overall": None},
            "stats": {
                "turnCount": len(turns),
                "totalWords": total_words,
                "avgWpm": avg_wpm,
                "totalFillers": sum(int(t.get("fluency", {}).get("fillerCount") or 0) for t in turns if isinstance(t, dict)),
                "totalLongPauses": sum(int(t.get("fluency", {}).get("longPauseCount") or 0) for t in turns if isinstance(t, dict)),
                "part2DurationSec": next((t.get("fluency", {}).get("durationSec") for t in turns if isinstance(t, dict) and t.get("part") == "part2"), None),
            },
            "partSummariesVi": {"part1": "", "part2": "", "part3": ""},
            "tenseErrors": [],
            "weakestTurns": [],
            "fluencyNoteVi": "Đã hoàn thành buổi thi thử offline (chưa có transcript/AI key để chấm chi tiết).",
            "nextStepVi": "Thêm GEMINI_API_KEY & GROQ_API_KEY để nhận điểm FC/LR/GRA/PR cuối buổi.",
        }

    band = (feedback.get("bandEstimate") or {}).get("overall")
    today = _today_iso()
    conn = get_db()

    if feedback.get("tenseErrors"):
        speaking_service.record_mistakes(conn, g.user["id"], feedback["tenseErrors"], source="speaking")

    # Log into speaking_sessions so today's Speaking streak ticks
    stats = feedback.get("stats") or {}
    speaking_service.add_session(conn, g.user["id"], {
        "date": today,
        "mode": "mock",
        "topic": f"Full Mock: {title}",
        "wpm": stats.get("avgWpm"),
        "tenseErrors": feedback.get("tenseErrors", []),
        "summary": {"band": band, "turnCount": len(turns)},
    })

    feedback_full = dict(feedback)
    feedback_full["turns"] = turns

    attempt_id = exam_service.save_attempt(conn, g.user["id"], {
        "skill": "speaking",
        "date": today,
        "testId": test_id,
        "title": title,
        "strictMode": strict_mode,
        "rawScore": stats.get("avgWpm"),
        "maxScore": None,
        "bandScore": band,
        "subscores": feedback.get("bandEstimate") or {},
        "answers": {"turns": turns},
        "feedback": feedback_full,
        "durationSec": duration_sec,
    })

    feedback_full["attemptId"] = attempt_id
    feedback_full["skill"] = "speaking"
    feedback_full["testId"] = test_id
    feedback_full["title"] = title
    feedback_full["band"] = band
    return jsonify(feedback_full)
