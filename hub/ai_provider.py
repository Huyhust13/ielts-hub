"""Zero-cost AI Speaking & Writing provider layer (stdlib HTTP only).

Supported free-tier / local providers with automatic fallback:
  1. Groq Whisper (`whisper-large-v3-turbo`) for fast STT + word-level timestamps
  2. Gemini Flash REST (`gemini-3.5-flash-lite`) for multimodal audio or text coaching
  3. Groq LLM (`openai/gpt-oss-20b`) automatic fallback when Gemini hits 429/5xx
  4. Local Ollama (`OLLAMA_URL`) optional fallback when PC is online over Tailscale

Prompting is strictly tuned to the learner's Band 5.5 -> 6.5 strategy:
"Simple & Fluent" — accurate basic tenses, everyday B1-B2 vocabulary, smooth delivery.
"""
import base64
import json
import re
import urllib.error
import urllib.request
import uuid

FILLER_WORDS = {"um", "uh", "er", "ah", "hmm", "erm", "uhh", "umm"}
TIMEOUT_SEC = 45


class AIConfigError(Exception):
    """Raised when no AI provider key/URL is configured yet."""


class AIProviderError(Exception):
    """Raised when upstream AI calls fail."""


def provider_status(config):
    gemini = bool(config.get("GEMINI_API_KEY"))
    groq = bool(config.get("GROQ_API_KEY"))
    ollama = bool(config.get("OLLAMA_URL"))
    return {
        "configured": gemini or groq or ollama,
        "providers": {
            "gemini": gemini,
            "groq": groq,
            "ollama": ollama,
        },
        "models": {
            "gemini": config.get("GEMINI_MODEL", "gemini-3.5-flash-lite") if gemini else "",
            "groqWhisper": config.get("GROQ_WHISPER_MODEL", "whisper-large-v3-turbo") if groq else "",
            "groqLlm": config.get("GROQ_LLM_MODEL", "openai/gpt-oss-20b") if groq else "",
            "ollama": config.get("OLLAMA_MODEL", "qwen2.5:7b") if ollama else "",
        },
    }


def compute_fluency_metrics(transcript, words=None, duration_sec=None):
    """Compute objective pace, pause, and filler metrics in pure Python."""
    text = str(transcript or "").strip()
    tokens = re.findall(r"[A-Za-z0-9']+", text)
    word_count = len(tokens)
    low_tokens = [t.lower() for t in tokens]

    filler_count = sum(1 for t in low_tokens if t in FILLER_WORDS)
    # Count "you know" phrases
    for i in range(len(low_tokens) - 1):
        if low_tokens[i] == "you" and low_tokens[i + 1] == "know":
            filler_count += 1

    pause_count = 0
    long_pause_count = 0
    longest_pause = 0.0
    span_sec = float(duration_sec) if duration_sec else 0.0

    if isinstance(words, list) and len(words) >= 2:
        first_s = float(words[0].get("start", 0.0) or 0.0)
        last_e = float(words[-1].get("end", 0.0) or 0.0)
        if last_e > first_s:
            span_sec = max(span_sec, last_e - first_s) if not duration_sec else float(duration_sec)
        prev_e = None
        for w in words:
            s = float(w.get("start", 0.0) or 0.0)
            e = float(w.get("end", s) or s)
            if prev_e is not None:
                gap = max(0.0, s - prev_e)
                if gap > longest_pause:
                    longest_pause = gap
                if gap >= 0.8:
                    pause_count += 1
                if gap >= 1.5:
                    long_pause_count += 1
            prev_e = e

    wpm = None
    if span_sec > 1.0 and word_count > 0:
        wpm = round(word_count / (span_sec / 60.0), 1)
    elif words and len(words) >= 2:
        active = float(words[-1].get("end", 0.0)) - float(words[0].get("start", 0.0))
        if active > 1.0:
            wpm = round(word_count / (active / 60.0), 1)

    if wpm is None:
        flow_label = "No timing"
    elif wpm < 100:
        flow_label = "A bit slow"
    elif wpm <= 160:
        flow_label = "Good pace"
    else:
        flow_label = "Fast"

    return {
        "wordCount": word_count,
        "durationSec": round(span_sec, 1) if span_sec else None,
        "wpm": wpm,
        "pauseCount": pause_count,
        "longPauseCount": long_pause_count,
        "longestPauseSec": round(longest_pause, 2),
        "fillerCount": filler_count,
        "flowLabel": flow_label,
    }


def _http_json(url, payload, headers=None, timeout=TIMEOUT_SEC):
    data = json.dumps(payload).encode("utf-8")
    req_headers = {"Content-Type": "application/json", "User-Agent": "IELTS-Hub/1.0"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")[:500]
        except Exception:
            pass
        raise AIProviderError(f"HTTP {e.code}: {body}") from e
    except Exception as e:
        raise AIProviderError(str(e)) from e


def _encode_multipart(fields, file_field, filename, content_bytes, content_type):
    boundary = "----IeltsHub" + uuid.uuid4().hex
    parts = []
    for k, v in fields:
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{k}"\r\n\r\n'
            f"{v}\r\n".encode("utf-8")
        )
    parts.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n".encode("utf-8")
        + content_bytes
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def groq_transcribe(audio_bytes, filename, mime_type, api_key, model="whisper-large-v3-turbo"):
    """Transcribe audio via Groq Whisper free tier with word-level timestamps."""
    fields = [
        ("model", model),
        ("language", "en"),
        ("response_format", "verbose_json"),
        ("timestamp_granularities[]", "word"),
    ]
    body, ctype = _encode_multipart(fields, "file", filename or "speech.webm", audio_bytes, mime_type or "audio/webm")
    req = urllib.request.Request(
        "https://api.groq.com/openai/v1/audio/transcriptions",
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": ctype,
            "User-Agent": "IELTS-Hub/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        msg = ""
        try:
            msg = e.read().decode("utf-8", errors="replace")[:400]
        except Exception:
            pass
        raise AIProviderError(f"Groq Whisper HTTP {e.code}: {msg}") from e
    except Exception as e:
        raise AIProviderError(f"Groq Whisper failed: {e}") from e

    transcript = str(data.get("text") or "").strip()
    words = data.get("words") if isinstance(data.get("words"), list) else []
    duration = data.get("duration")
    try:
        duration = float(duration) if duration is not None else None
    except (TypeError, ValueError):
        duration = None
    return transcript, words, duration


def build_speaking_prompt(mode, question, transcript=None, target_tense="", fluency=None, part=""):
    """Build strict Simple & Fluent Band 6.0-6.5 coaching prompt."""
    mode_label = {
        "warmup": "Warm-up Free Talk",
        "tense": "Tense Reflex Drill",
        "mock": f"IELTS Speaking Mock ({part or 'Part 1'})",
    }.get(mode, "Speaking Practice")

    tense_rule = ""
    if target_tense:
        tense_rule = (
            f"\n- IMPORTANT: This is a Tense Reflex Drill targeting **{target_tense}**. "
            f"Explicitly check whether the learner used **{target_tense}** accurately."
        )

    fluency_ctx = ""
    if fluency and fluency.get("wordCount"):
        fluency_ctx = (
            f"\nObjective fluency metrics from audio timestamps: "
            f"words={fluency.get('wordCount')}, duration={fluency.get('durationSec')}s, "
            f"wpm={fluency.get('wpm')}, pauses(>=0.8s)={fluency.get('pauseCount')}, "
            f"longPauses(>=1.5s)={fluency.get('longPauseCount')}, fillers={fluency.get('fillerCount')}."
        )

    answer_block = (
        f'\nLearner answer transcript: """{transcript}"""'
        if transcript is not None
        else "\nListen carefully to the attached audio recording and transcribe it accurately (keep obvious grammar/tense mistakes in the transcript so you can correct them)."
    )

    return f"""You are a friendly, practical IELTS Speaking examiner & coach for a Vietnamese learner.
Learner profile:
- Current Speaking score: 5.5. Goal: 6.0 - 6.5.
- Strategy: **SIMPLE & FLUENT** — use basic tenses correctly, everyday B1-B2 vocabulary, smooth delivery.

STRICT COACHING RULES (MUST OBEY):
1. Do NOT suggest fancy C1/C2 academic words, rare idioms, or complicated grammar structures.
2. Focus first on **basic tense errors** (past vs present vs present perfect vs future), subject-verb agreement, articles (a/an/the), and basic prepositions.
3. For `simpleRewrite`, keep the learner's own idea and simple vocabulary — only fix grammar/tense mistakes and add simple natural connectors (`actually`, `because of that`, `for example`, `also`, `so`). It must be easy to read aloud smoothly.
4. Keep explanations in concise, friendly **Vietnamese** (`noteVi`, `fluencyNoteVi`, `tipsVi`).
5. Give one natural, short follow-up question in `examinerReply` (English, max 2 sentences) so the learner can continue speaking.{tense_rule}

Practice mode: {mode_label}
Examiner question: "{question}"{fluency_ctx}{answer_block}

Return ONLY a valid JSON object matching this exact schema (no markdown fences, no extra text):
{{
  "transcript": "exact transcript of what the learner said",
  "examinerReply": "short natural follow-up question or response in English",
  "tenseErrors": [
    {{
      "wrong": "exact phrase the learner got wrong",
      "fix": "corrected simple phrase",
      "tense": "Tense or category e.g. Past Simple / S-V agreement / Article",
      "noteVi": "short 1-sentence explanation in Vietnamese"
    }}
  ],
  "fluencyNoteVi": "1-2 sentences in Vietnamese about pace, pauses, fillers, and smoothness",
  "simpleRewrite": "natural Simple Band 6.5 version keeping the learner's idea",
  "bandEstimate": {{
    "fluency": 6.0,
    "grammar": 5.5,
    "overall": 5.5
  }},
  "tipsVi": "1 concrete, actionable tip in Vietnamese for the next turn"
}}"""


def extract_json_object(raw_text):
    text = str(raw_text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if not m:
            raise AIProviderError("AI did not return valid JSON.")
        obj = json.loads(m.group(0))
    if not isinstance(obj, dict):
        raise AIProviderError("AI JSON root is not an object.")

    # Normalize safe defaults so UI never breaks on partial fields
    raw_errs = obj.get("tenseErrors")
    errs = []
    if isinstance(raw_errs, list):
        for e in raw_errs[:12]:
            if not isinstance(e, dict):
                continue
            wrong = str(e.get("wrong") or "").strip()
            fix = str(e.get("fix") or "").strip()
            if wrong and fix:
                errs.append({
                    "wrong": wrong[:300],
                    "fix": fix[:300],
                    "tense": str(e.get("tense") or "Grammar")[:60],
                    "noteVi": str(e.get("noteVi") or "")[:400],
                })
    band = obj.get("bandEstimate") if isinstance(obj.get("bandEstimate"), dict) else {}

    def _safe_band(val):
        try:
            f = float(val)
            return round(max(1.0, min(9.0, f)) * 2) / 2
        except (TypeError, ValueError):
            return None

    return {
        "transcript": str(obj.get("transcript") or "").strip(),
        "examinerReply": str(obj.get("examinerReply") or "").strip(),
        "tenseErrors": errs,
        "fluencyNoteVi": str(obj.get("fluencyNoteVi") or "").strip(),
        "simpleRewrite": str(obj.get("simpleRewrite") or "").strip(),
        "bandEstimate": {
            "fluency": _safe_band(band.get("fluency")),
            "grammar": _safe_band(band.get("grammar")),
            "overall": _safe_band(band.get("overall")),
        },
        "tipsVi": str(obj.get("tipsVi") or "").strip(),
    }


def _call_gemini(prompt, api_key, model="gemini-3.5-flash-lite", audio_bytes=None, mime_type="audio/webm"):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    parts = [{"text": prompt}]
    if audio_bytes is not None:
        parts.append({
            "inline_data": {
                "mime_type": mime_type or "audio/webm",
                "data": base64.b64encode(audio_bytes).decode("ascii"),
            }
        })
    payload = {
        "contents": [{"parts": parts}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.4,
        },
    }
    resp = _http_json(url, payload)
    try:
        raw = resp["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, TypeError) as e:
        raise AIProviderError(f"Unexpected Gemini response: {resp}") from e
    return extract_json_object(raw)


def _call_groq_llm(prompt, api_key, model="openai/gpt-oss-20b"):
    url = "https://api.groq.com/openai/v1/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "You are an IELTS Speaking coach. Return only valid JSON."},
            {"role": "user", "content": prompt},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.4,
    }
    resp = _http_json(url, payload, headers={"Authorization": f"Bearer {api_key}"})
    try:
        raw = resp["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as e:
        raise AIProviderError(f"Unexpected Groq response: {resp}") from e
    return extract_json_object(raw)


def _call_ollama(prompt, base_url, model="qwen2.5:7b"):
    url = f"{base_url.rstrip('/')}/api/chat"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "You are an IELTS Speaking coach. Return only valid JSON."},
            {"role": "user", "content": prompt},
        ],
        "format": "json",
        "stream": False,
    }
    resp = _http_json(url, payload, timeout=60)
    try:
        raw = resp["message"]["content"]
    except (KeyError, TypeError) as e:
        raise AIProviderError(f"Unexpected Ollama response: {resp}") from e
    return extract_json_object(raw)


def evaluate_turn(
    config,
    mode="warmup",
    question="",
    transcript=None,
    audio_bytes=None,
    filename="speech.webm",
    mime_type="audio/webm",
    duration_sec=None,
    target_tense="",
    part="",
):
    """Evaluate one speaking turn using the cheapest available free-tier/local pipeline."""
    status = provider_status(config)
    if not status["configured"]:
        raise AIConfigError(
            "No AI provider configured yet. Add GEMINI_API_KEY and/or GROQ_API_KEY (both have free tiers, no card needed) to hub.env."
        )

    gemini_key = config.get("GEMINI_API_KEY", "")
    groq_key = config.get("GROQ_API_KEY", "")
    ollama_url = config.get("OLLAMA_URL", "")

    stt_provider = ""
    words = []
    final_transcript = str(transcript).strip() if transcript is not None else None
    audio_duration = duration_sec

    # Step 1: If audio provided & Groq key exists, get fast Whisper STT + word timestamps first
    if audio_bytes and not final_transcript and groq_key:
        try:
            stt_text, words, stt_dur = groq_transcribe(
                audio_bytes, filename, mime_type, groq_key,
                model=config.get("GROQ_WHISPER_MODEL", "whisper-large-v3-turbo"),
            )
            if stt_text:
                final_transcript = stt_text
                stt_provider = "groq-whisper"
                if stt_dur:
                    audio_duration = stt_dur
        except AIProviderError:
            if not gemini_key:
                raise

    fluency = compute_fluency_metrics(final_transcript or "", words=words, duration_sec=audio_duration)
    prompt = build_speaking_prompt(
        mode=mode,
        question=question,
        transcript=final_transcript,
        target_tense=target_tense,
        fluency=fluency if final_transcript else None,
        part=part,
    )

    # Step 2: Evaluate via Gemini -> fallback Groq LLM -> fallback Ollama
    errors = []
    used_provider = ""
    result = None

    if gemini_key:
        try:
            send_audio = audio_bytes if (audio_bytes and final_transcript is None) else None
            result = _call_gemini(
                prompt,
                api_key=gemini_key,
                model=config.get("GEMINI_MODEL", "gemini-3.5-flash-lite"),
                audio_bytes=send_audio,
                mime_type=mime_type,
            )
            used_provider = "gemini-multimodal" if send_audio else "gemini"
        except AIProviderError as e:
            errors.append(f"Gemini: {e}")

    if result is None and groq_key and final_transcript:
        try:
            result = _call_groq_llm(
                prompt,
                api_key=groq_key,
                model=config.get("GROQ_LLM_MODEL", "openai/gpt-oss-20b"),
            )
            used_provider = "groq-llm"
        except AIProviderError as e:
            errors.append(f"Groq: {e}")

    if result is None and ollama_url and final_transcript:
        try:
            result = _call_ollama(
                prompt,
                base_url=ollama_url,
                model=config.get("OLLAMA_MODEL", "qwen2.5:7b"),
            )
            used_provider = "ollama"
        except AIProviderError as e:
            errors.append(f"Ollama: {e}")

    if result is None:
        if audio_bytes and final_transcript is None and not gemini_key:
            raise AIProviderError("Audio transcription failed and no Gemini key is set for multimodal fallback. " + "; ".join(errors))
        raise AIProviderError("All configured AI providers failed: " + "; ".join(errors))

    if final_transcript and not result.get("transcript"):
        result["transcript"] = final_transcript
    if not fluency["wordCount"] and result.get("transcript"):
        fluency = compute_fluency_metrics(result["transcript"], words=words, duration_sec=audio_duration)

    result["fluency"] = fluency
    result["provider"] = f"{stt_provider}+{used_provider}" if stt_provider else used_provider
    return result


# ---- Phase 3: Text evaluators (Write-to-Speak, Writing 6.0-6.5, Vocab) --------

def _extract_raw_json(raw_text):
    text = str(raw_text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if not m:
            raise AIProviderError("AI did not return valid JSON.")
        obj = json.loads(m.group(0))
    if not isinstance(obj, dict):
        raise AIProviderError("AI JSON root is not an object.")
    return obj


def _call_text_json(config, prompt, system_msg="You are a practical IELTS coach. Return only valid JSON."):
    """Call Gemini -> Groq LLM -> Ollama fallback for text-only JSON tasks."""
    status = provider_status(config)
    if not status["configured"]:
        raise AIConfigError(
            "No AI provider configured yet. Add GEMINI_API_KEY and/or GROQ_API_KEY (free tier) to hub.env."
        )
    gemini_key = config.get("GEMINI_API_KEY", "")
    groq_key = config.get("GROQ_API_KEY", "")
    ollama_url = config.get("OLLAMA_URL", "")
    errors = []

    if gemini_key:
        model = config.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
        payload = {
            "contents": [{"parts": [{"text": system_msg + "\n\n" + prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.35},
        }
        try:
            resp = _http_json(url, payload)
            raw = resp["candidates"][0]["content"]["parts"][0]["text"]
            return _extract_raw_json(raw), "gemini"
        except (AIProviderError, KeyError, IndexError, TypeError) as e:
            errors.append(f"Gemini: {e}")

    if groq_key:
        url = "https://api.groq.com/openai/v1/chat/completions"
        payload = {
            "model": config.get("GROQ_LLM_MODEL", "openai/gpt-oss-20b"),
            "messages": [{"role": "system", "content": system_msg}, {"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"},
            "temperature": 0.35,
        }
        try:
            resp = _http_json(url, payload, headers={"Authorization": f"Bearer {groq_key}"})
            raw = resp["choices"][0]["message"]["content"]
            return _extract_raw_json(raw), "groq-llm"
        except (AIProviderError, KeyError, IndexError, TypeError) as e:
            errors.append(f"Groq: {e}")

    if ollama_url:
        url = f"{ollama_url.rstrip('/')}/api/chat"
        payload = {
            "model": config.get("OLLAMA_MODEL", "qwen2.5:7b"),
            "messages": [{"role": "system", "content": system_msg}, {"role": "user", "content": prompt}],
            "format": "json",
            "stream": False,
        }
        try:
            resp = _http_json(url, payload, timeout=60)
            raw = resp["message"]["content"]
            return _extract_raw_json(raw), "ollama"
        except (AIProviderError, KeyError, TypeError) as e:
            errors.append(f"Ollama: {e}")

    raise AIProviderError("All configured AI providers failed: " + "; ".join(errors))


def _normalize_errors(raw_list):
    out = []
    if isinstance(raw_list, list):
        for e in raw_list[:15]:
            if not isinstance(e, dict):
                continue
            wrong = str(e.get("wrong") or "").strip()
            fix = str(e.get("fix") or "").strip()
            if wrong and fix:
                out.append({
                    "wrong": wrong[:300],
                    "fix": fix[:300],
                    "tense": str(e.get("tense") or e.get("category") or "Grammar")[:60],
                    "noteVi": str(e.get("noteVi") or "")[:400],
                })
    return out


def _safe_band(val):
    try:
        f = float(val)
        return round(max(1.0, min(9.0, f)) * 2) / 2
    except (TypeError, ValueError):
        return None


def evaluate_write_to_speak(config, question, draft, target_tense=""):
    """Correct a written speaking draft using Simple & Fluent 6.0-6.5 rules + extract 3-4 cue bullets."""
    tense_hint = f"\nTarget tense: {target_tense}" if target_tense else ""
    prompt = f"""Help a Vietnamese IELTS learner (current Speaking 5.5 -> target 6.0-6.5) turn a written draft into a smooth spoken answer.
STRICT RULES:
1. Keep the learner's own idea and everyday B1-B2 vocabulary. Do NOT use fancy C1/C2 words or rare idioms.
2. Focus on basic tense accuracy, subject-verb agreement, articles, and simple connectors (actually, because of that, for example, so).
3. Extract 3 to 4 SHORT keyword cue-card bullets (max 6 words each) so the learner can speak WITHOUT reading full sentences.
4. Write explanations in concise Vietnamese.

Speaking question: "{question}"{tense_hint}
Learner's written draft: \"\"\"{draft}\"\"\"

Return ONLY valid JSON:
{{
  "correctedText": "simple, natural spoken Band 6.5 version keeping the learner's idea",
  "tenseErrors": [
    {{"wrong": "...", "fix": "...", "tense": "Past Simple / Article / S-V...", "noteVi": "..."}}
  ],
  "cueBullets": ["keyword 1", "keyword 2", "keyword 3"],
  "speakingTipVi": "1 short delivery/tense tip in Vietnamese"
}}"""
    obj, provider = _call_text_json(config, prompt)
    raw_bullets = obj.get("cueBullets")
    bullets = [str(b).strip()[:80] for b in (raw_bullets or [])[:5] if str(b).strip()]
    return {
        "correctedText": str(obj.get("correctedText") or draft).strip(),
        "tenseErrors": _normalize_errors(obj.get("tenseErrors")),
        "cueBullets": bullets,
        "speakingTipVi": str(obj.get("speakingTipVi") or "").strip(),
        "provider": provider,
    }


def evaluate_writing_essay(config, task_type, prompt_text, essay_text):
    """Evaluate IELTS Writing Task 1 or Task 2 with focus on reliably holding Band 6.0-6.5."""
    clean_essay = str(essay_text or "").strip()
    word_count = len(re.findall(r"[A-Za-z0-9'-]+", clean_essay))
    is_t1 = str(task_type or "task2").lower() == "task1"
    min_words = 150 if is_t1 else 250
    label = "Task 1 (Report/Letter)" if is_t1 else "Task 2 (Essay)"

    prompt = f"""You are a practical IELTS Writing examiner helping a Vietnamese learner reliably hold Band 6.0-6.5 (avoid dropping below 6.0).
Task: {label} (minimum {min_words} words, actual word count: {word_count}).
Prompt: "{prompt_text}"
Learner essay: \"\"\"{clean_essay}\"\"\"

Focus specifically on risks that drop an essay below Band 6.0:
- Task 1: missing clear overview, under 150 words, copying prompt verbatim, inaccurate trend verbs/tenses.
- Task 2: answering only one part of the question, under 250 words, unclear position, messy paragraphing, frequent basic grammar/tense mistakes.
Keep `upgradedParagraph` clear, natural Band 6.5-7.0 (NOT overly pretentious C2 prose). Explanations in concise Vietnamese.

Return ONLY valid JSON:
{{
  "bandEstimate": {{"taTr": 6.0, "cc": 6.0, "lr": 6.0, "gra": 5.5, "overall": 6.0}},
  "warningsVi": ["specific Band <6.0 risks, or empty array if none"],
  "strengthsVi": ["1-2 things done well"],
  "grammarErrors": [
    {{"wrong": "...", "fix": "...", "tense": "Tense / S-V / Article / Preposition", "noteVi": "..."}}
  ],
  "upgradedParagraph": "improved rewrite of the weakest paragraph at clean Band 6.5",
  "nextStepVi": "1 concrete action for the next essay"
}}"""
    obj, provider = _call_text_json(config, prompt)
    b = obj.get("bandEstimate") if isinstance(obj.get("bandEstimate"), dict) else {}
    warnings = [str(w).strip()[:300] for w in (obj.get("warningsVi") or [])[:6] if str(w).strip()]
    if word_count < min_words:
        warnings.insert(0, f"Bài viết chỉ có {word_count} từ (dưới mức tối thiểu {min_words} từ — dễ bị trừ điểm TA/TR).")
    strengths = [str(s).strip()[:300] for s in (obj.get("strengthsVi") or [])[:5] if str(s).strip()]
    return {
        "wordCount": word_count,
        "minWords": min_words,
        "taskType": "task1" if is_t1 else "task2",
        "bandEstimate": {
            "taTr": _safe_band(b.get("taTr")),
            "cc": _safe_band(b.get("cc")),
            "lr": _safe_band(b.get("lr")),
            "gra": _safe_band(b.get("gra")),
            "overall": _safe_band(b.get("overall")),
        },
        "warningsVi": warnings,
        "strengthsVi": strengths,
        "grammarErrors": _normalize_errors(obj.get("grammarErrors")),
        "upgradedParagraph": str(obj.get("upgradedParagraph") or "").strip(),
        "nextStepVi": str(obj.get("nextStepVi") or "").strip(),
        "provider": provider,
    }


def evaluate_vocab_sentences(config, words, sentences_text):
    """Check learner sentences that use today's Anki vocabulary words."""
    word_list = [str(w).strip()[:60] for w in (words or []) if str(w).strip()][:10]
    prompt = f"""Check a Vietnamese IELTS learner's practice sentences using target vocabulary words.
Target words: {", ".join(word_list)}
Learner sentences:
\"\"\"{sentences_text}\"\"\"

Check: (1) correct collocation/meaning of each target word, (2) basic tense & grammar accuracy. Keep corrections simple (Band 6.0-6.5). Explanations in concise Vietnamese.

Return ONLY valid JSON:
{{
  "items": [
    {{"sentence": "original sentence", "ok": true, "fix": "corrected natural simple sentence", "noteVi": "short feedback in Vietnamese"}}
  ],
  "grammarErrors": [
    {{"wrong": "...", "fix": "...", "tense": "Tense / Collocation / Article", "noteVi": "..."}}
  ],
  "summaryVi": "1-2 sentence encouraging summary in Vietnamese"
}}"""
    obj, provider = _call_text_json(config, prompt)
    items = []
    for it in (obj.get("items") or [])[:12]:
        if not isinstance(it, dict):
            continue
        sent = str(it.get("sentence") or "").strip()
        if not sent:
            continue
        items.append({
            "sentence": sent[:400],
            "ok": bool(it.get("ok")),
            "fix": str(it.get("fix") or "").strip()[:400],
            "noteVi": str(it.get("noteVi") or "").strip()[:400],
        })
    return {
        "items": items,
        "grammarErrors": _normalize_errors(obj.get("grammarErrors")),
        "summaryVi": str(obj.get("summaryVi") or "").strip(),
        "provider": provider,
    }


def _round_band(val):
    import math
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    clamped = max(1.0, min(9.0, f))
    return math.floor(clamped * 2 + 0.5) / 2.0


def transcribe_audio_only(config, audio_bytes, filename="speech.webm", mime_type="audio/webm", duration_sec=None):
    """Fast transcription + objective fluency stats with NO mid-exam feedback."""
    groq_key = config.get("GROQ_API_KEY", "")
    gemini_key = config.get("GEMINI_API_KEY", "")
    if not groq_key and not gemini_key:
        raise AIConfigError("No STT provider configured (add GROQ_API_KEY or GEMINI_API_KEY).")

    errors = []
    if groq_key:
        try:
            text, words, stt_dur = groq_transcribe(
                audio_bytes, filename, mime_type, groq_key,
                model=config.get("GROQ_WHISPER_MODEL", "whisper-large-v3-turbo"),
            )
            dur = duration_sec or stt_dur
            return {
                "transcript": text.strip(),
                "fluency": compute_fluency_metrics(text, words, dur),
                "sttProvider": "groq-whisper",
            }
        except AIProviderError as e:
            errors.append(f"Groq Whisper: {e}")

    if gemini_key:
        model = config.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
        payload = {
            "contents": [{
                "parts": [
                    {"text": 'Transcribe this spoken English audio accurately word-for-word. Return ONLY JSON: {"transcript": "..."}'},
                    {"inline_data": {
                        "mime_type": mime_type or "audio/webm",
                        "data": base64.b64encode(audio_bytes).decode("ascii"),
                    }},
                ]
            }],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
        }
        try:
            resp = _http_json(url, payload, timeout=60)
            raw = resp["candidates"][0]["content"]["parts"][0]["text"]
            obj = _extract_raw_json(raw)
            text = str(obj.get("transcript") or "").strip()
            return {
                "transcript": text,
                "fluency": compute_fluency_metrics(text, [], duration_sec),
                "sttProvider": "gemini-audio",
            }
        except (AIProviderError, KeyError, IndexError, TypeError) as e:
            errors.append(f"Gemini audio: {e}")

    raise AIProviderError("Audio transcription failed: " + "; ".join(errors))


def evaluate_writing_mock(config, task1_prompt, task1_essay, task2_prompt, task2_essay):
    """Single-call evaluation of a full IELTS Writing Mock (Task 1 + Task 2).

    Computes official IELTS weighted overall deterministically in Python:
      round_to_half((task1_overall + 2 * task2_overall) / 3)
    """
    t1_clean = str(task1_essay or "").strip()
    t2_clean = str(task2_essay or "").strip()
    wc1 = len(re.findall(r"[A-Za-z0-9'-]+", t1_clean))
    wc2 = len(re.findall(r"[A-Za-z0-9'-]+", t2_clean))

    prompt = f"""You are an official-style IELTS Writing examiner grading a FULL timed Writing Mock Exam (Task 1 + Task 2).
Learner target: reliably hold Band 6.0-6.5 (avoid dropping below 6.0).
Keep `upgradedParagraph` clean, natural Band 6.5 (NO pretentious C2 prose). Write all feedback in concise Vietnamese.

=== TASK 1 (minimum 150 words, actual: {wc1} words) ===
Prompt: "{task1_prompt}"
Essay: \"\"\"{t1_clean or '[EMPTY - NOT ATTEMPTED]'}\"\"\"

=== TASK 2 (minimum 250 words, actual: {wc2} words) ===
Prompt: "{task2_prompt}"
Essay: \"\"\"{t2_clean or '[EMPTY - NOT ATTEMPTED]'}\"\"\"

Return ONLY valid JSON:
{{
  "task1": {{
    "bandEstimate": {{"taTr": 6.0, "cc": 6.0, "lr": 6.0, "gra": 5.5, "overall": 6.0}},
    "warningsVi": ["..."],
    "strengthsVi": ["..."],
    "grammarErrors": [{{"wrong": "...", "fix": "...", "tense": "...", "noteVi": "..."}}],
    "upgradedParagraph": "..."
  }},
  "task2": {{
    "bandEstimate": {{"taTr": 6.0, "cc": 6.0, "lr": 6.0, "gra": 5.5, "overall": 6.0}},
    "warningsVi": ["..."],
    "strengthsVi": ["..."],
    "grammarErrors": [{{"wrong": "...", "fix": "...", "tense": "...", "noteVi": "..."}}],
    "upgradedParagraph": "..."
  }},
  "overallNoteVi": "1-2 sentences overall exam feedback in Vietnamese",
  "nextStepVi": "1 concrete priority action for the next mock exam"
}}"""
    obj, provider = _call_text_json(config, prompt, system_msg="You are an IELTS Writing examiner. Return only valid JSON.")

    def _norm_task(key, wc, min_w):
        raw = obj.get(key) if isinstance(obj.get(key), dict) else {}
        b = raw.get("bandEstimate") if isinstance(raw.get("bandEstimate"), dict) else {}
        ta = _safe_band(b.get("taTr"))
        cc = _safe_band(b.get("cc"))
        lr = _safe_band(b.get("lr"))
        gra = _safe_band(b.get("gra"))
        ov = _safe_band(b.get("overall"))
        if ov is None:
            parts = [x for x in (ta, cc, lr, gra) if x is not None]
            ov = _round_band(sum(parts) / len(parts)) if parts else None
        warnings = [str(w).strip()[:300] for w in (raw.get("warningsVi") or [])[:6] if str(w).strip()]
        if wc < 20:
            ov = 1.0
            ta = cc = lr = gra = 1.0
            warnings.insert(0, f"Bạn chưa hoàn thành bài viết này ({wc} từ).")
        elif wc < min_w:
            warnings.insert(0, f"Bài viết chỉ có {wc} từ (dưới mức tối thiểu {min_w} từ — dễ bị trừ điểm TA/TR).")
        return {
            "wordCount": wc,
            "minWords": min_w,
            "bandEstimate": {"taTr": ta, "cc": cc, "lr": lr, "gra": gra, "overall": ov},
            "warningsVi": warnings,
            "strengthsVi": [str(s).strip()[:300] for s in (raw.get("strengthsVi") or [])[:5] if str(s).strip()],
            "grammarErrors": _normalize_errors(raw.get("grammarErrors")),
            "upgradedParagraph": str(raw.get("upgradedParagraph") or "").strip(),
        }

    t1 = _norm_task("task1", wc1, 150)
    t2 = _norm_task("task2", wc2, 250)
    o1 = t1["bandEstimate"]["overall"]
    o2 = t2["bandEstimate"]["overall"]
    weighted = _round_band((o1 + 2.0 * o2) / 3.0) if (o1 is not None and o2 is not None) else None

    return {
        "weightedOverall": weighted,
        "formula": "(Task 1 + 2 × Task 2) / 3",
        "task1": t1,
        "task2": t2,
        "overallNoteVi": str(obj.get("overallNoteVi") or "").strip(),
        "nextStepVi": str(obj.get("nextStepVi") or "").strip(),
        "provider": provider,
    }


def evaluate_speaking_mock(config, mock_title, turns):
    """Single-call evaluation of a complete IELTS Speaking Part 1-2-3 Mock Exam."""
    clean_turns = [t for t in (turns or []) if isinstance(t, dict)]
    total_words = 0
    total_fillers = 0
    total_long_pauses = 0
    wpm_vals = []
    part2_dur = None
    transcript_blocks = []

    for i, t in enumerate(clean_turns, start=1):
        part = str(t.get("part") or "part1")
        q = str(t.get("question") or "").strip()
        ans = str(t.get("transcript") or "").strip()
        fl = t.get("fluency") if isinstance(t.get("fluency"), dict) else {}
        wc = int(fl.get("wordCount") or len(re.findall(r"[A-Za-z0-9']+", ans)))
        total_words += wc
        total_fillers += int(fl.get("fillerCount") or 0)
        total_long_pauses += int(fl.get("longPauseCount") or 0)
        if fl.get("wpm"):
            wpm_vals.append(float(fl["wpm"]))
        if part == "part2" and fl.get("durationSec"):
            part2_dur = float(fl["durationSec"])
        meta = f"[{part.upper()} Q{i}]"
        if fl.get("wpm"):
            meta += f" (wpm={fl['wpm']}, dur={fl.get('durationSec')}s, fillers={fl.get('fillerCount', 0)})"
        transcript_blocks.append(f"{meta}\nExaminer: {q}\nCandidate: {ans or '[no answer]'}")

    avg_wpm = round(sum(wpm_vals) / len(wpm_vals), 1) if wpm_vals else None
    stats = {
        "turnCount": len(clean_turns),
        "totalWords": total_words,
        "avgWpm": avg_wpm,
        "totalFillers": total_fillers,
        "totalLongPauses": total_long_pauses,
        "part2DurationSec": part2_dur,
    }

    prompt = f"""You are an IELTS Speaking examiner grading a FULL Part 1-2-3 Mock Exam.
Mock test: "{mock_title}"
Candidate profile: Vietnamese learner, current Speaking 5.5 -> target 6.0-6.5.
Strategy: **SIMPLE & FLUENT** — reward clear basic tenses, everyday B1-B2 vocabulary, and smooth delivery.
DO NOT suggest fancy C1/C2 words or rare idioms. Keep all rewrites natural, simple Band 6.5.
Note: Pronunciation (`pr`) is estimated from transcript flow/fillers/clarity only (note that limitation briefly in Vietnamese).

Aggregate objective metrics:
- Avg WPM: {avg_wpm} (ideal 115-155)
- Total words: {total_words}
- Total fillers: {total_fillers}
- Long pauses (>=1.5s): {total_long_pauses}
- Part 2 duration: {part2_dur}s (target 90-120s)

FULL INTERVIEW TRANSCRIPT:
{chr(10).join(transcript_blocks)}

Return ONLY valid JSON:
{{
  "bandEstimate": {{"fc": 5.5, "lr": 6.0, "gra": 5.5, "pr": 5.5}},
  "partSummariesVi": {{
    "part1": "1-2 short sentences in Vietnamese",
    "part2": "1-2 short sentences in Vietnamese",
    "part3": "1-2 short sentences in Vietnamese"
  }},
  "tenseErrors": [
    {{"wrong": "...", "fix": "...", "tense": "Past Simple / Article / S-V...", "noteVi": "..."}}
  ],
  "weakestTurns": [
    {{"part": "part2", "question": "...", "original": "...", "simpleRewrite": "...", "noteVi": "..."}}
  ],
  "fluencyNoteVi": "2 concise sentences in Vietnamese about pace, hesitation, and fluency",
  "nextStepVi": "1 concrete priority action for the next mock exam"
}}"""
    obj, provider = _call_text_json(config, prompt, system_msg="You are an IELTS Speaking examiner. Return only valid JSON.")
    b = obj.get("bandEstimate") if isinstance(obj.get("bandEstimate"), dict) else {}
    fc = _safe_band(b.get("fc"))
    lr = _safe_band(b.get("lr"))
    gra = _safe_band(b.get("gra"))
    pr = _safe_band(b.get("pr"))
    parts = [x for x in (fc, lr, gra, pr) if x is not None]
    overall = _round_band(sum(parts) / len(parts)) if parts else None

    ps = obj.get("partSummariesVi") if isinstance(obj.get("partSummariesVi"), dict) else {}
    weakest = []
    for item in (obj.get("weakestTurns") or [])[:3]:
        if not isinstance(item, dict):
            continue
        rewrite = str(item.get("simpleRewrite") or "").strip()
        if not rewrite:
            continue
        weakest.append({
            "part": str(item.get("part") or "part1")[:20],
            "question": str(item.get("question") or "").strip()[:300],
            "original": str(item.get("original") or "").strip()[:600],
            "simpleRewrite": rewrite[:800],
            "noteVi": str(item.get("noteVi") or "").strip()[:400],
        })

    return {
        "bandEstimate": {"fc": fc, "lr": lr, "gra": gra, "pr": pr, "overall": overall},
        "stats": stats,
        "partSummariesVi": {
            "part1": str(ps.get("part1") or "").strip(),
            "part2": str(ps.get("part2") or "").strip(),
            "part3": str(ps.get("part3") or "").strip(),
        },
        "tenseErrors": _normalize_errors(obj.get("tenseErrors")),
        "weakestTurns": weakest,
        "fluencyNoteVi": str(obj.get("fluencyNoteVi") or "").strip(),
        "nextStepVi": str(obj.get("nextStepVi") or "").strip(),
        "provider": provider,
    }
