/* AI Speaking Coach — Mode A (Push-to-Talk, Simple & Fluent Band 6.0-6.5)
 *
 * - Works smoothly even without API keys (Offline Self-Practice Mode).
 * - With GEMINI_API_KEY / GROQ_API_KEY configured, evaluates turns with
 *   objective WPM/pause metrics, basic tense fixes, and Simple Band 6.5 rewrites.
 * - Uses cached British edge-tts (/api/speaking/tts) with SpeechSynthesis fallback.
 * - All user/AI text is rendered safely via textContent.
 */
(function () {
  "use strict";

  var state = {
    status: null,
    bank: null,
    mode: "tense",            // warmup | tense | mock
    topicId: null,
    part: "part1",            // part1 | part2 | part3 (mock mode)
    promptIdx: 0,
    customQuestion: "",
    customBullets: null,
    respeakTarget: "",
    autoPlay: false,
    // Recording
    recording: false,
    mediaRecorder: null,
    recStream: null,
    recChunks: [],
    recStartedAt: 0,
    recTimerId: null,
    lastBlob: null,
    lastBlobUrl: null,
    lastDurationSec: 0,
    // Part 2 exam timer
    p2TimerId: null,
    p2Remaining: 0,
    // Session accumulation
    turnsDone: 0,
    wpms: [],
    sessionErrors: [],
    lastResult: null,
    // TTS audio
    ttsAudio: null,
    // Dictionary popover
    popWord: "",
    popIpa: "",
    popMeaning: ""
  };

  function $(id) { return document.getElementById(id); }
  function api(m, u, b) { return window.Hub.api(m, u, b); }
  function toast(msg, ms) { if (window.Hub && Hub.toast) Hub.toast(msg, ms); }

  function fmtSec(sec) {
    var s = Math.max(0, Math.floor(sec || 0));
    var m = Math.floor(s / 60);
    var r = s % 60;
    return m + ":" + (r < 10 ? "0" : "") + r;
  }

  function activeTopicList() {
    if (!state.bank) return [];
    return state.bank[state.mode] || [];
  }

  function activeTopic() {
    var list = activeTopicList();
    if (!list.length) return null;
    var found = list.find(function (t) { return t.id === state.topicId; });
    return found || list[0];
  }

  function currentPromptInfo() {
    if (state.customQuestion) {
      return {
        q: state.customQuestion,
        targetTense: "",
        hint: state.customBullets && state.customBullets.length
          ? "Speak from your bullet keywords below without reading your draft."
          : "Follow-up from examiner",
        bullets: state.customBullets && state.customBullets.length ? state.customBullets : null,
        partLabel: ""
      };
    }
    var t = activeTopic();
    if (!t) return { q: "Pick a topic on the left to start.", targetTense: "", hint: "", bullets: null, partLabel: "" };
    if (state.mode === "warmup") {
      var list = [t.starter].concat(t.followUps || []);
      var idx = state.promptIdx % list.length;
      return { q: list[idx], targetTense: "", hint: "Goal: speak smoothly for 20–40 seconds without long pauses.", bullets: null, partLabel: "" };
    }
    if (state.mode === "tense") {
      var plist = t.prompts || [];
      if (!plist.length) return { q: "", targetTense: "", hint: "", bullets: null, partLabel: "" };
      var p = plist[state.promptIdx % plist.length];
      return { q: p.q, targetTense: p.targetTense || "", hint: p.hint || "", bullets: null, partLabel: "" };
    }
    // mock mode
    if (state.part === "part2") {
      return {
        q: t.part2.prompt,
        targetTense: "",
        hint: "Prep for 1 minute (make short bullet notes), then speak for up to 2 minutes.",
        bullets: t.part2.bullets || [],
        partLabel: "Part 2"
      };
    }
    var qs = state.part === "part3" ? (t.part3 || []) : (t.part1 || []);
    return {
      q: qs[state.promptIdx % qs.length] || "",
      targetTense: "",
      hint: state.part === "part3" ? "Give a clear opinion + 1 simple reason + 1 short example." : "Keep it natural: 2–3 clear sentences.",
      bullets: null,
      partLabel: state.part === "part3" ? "Part 3" : "Part 1"
    };
  }

  // ---- Examiner TTS (edge-tts cached -> SpeechSynthesis fallback) -----------

  function stopTTS() {
    if (state.ttsAudio) {
      try { state.ttsAudio.pause(); } catch (e) {}
      state.ttsAudio = null;
    }
    if (window.speechSynthesis) {
      try { window.speechSynthesis.cancel(); } catch (e) {}
    }
  }

  function speakText(text) {
    var clean = String(text || "").trim();
    if (!clean) return;
    stopTTS();

    function browserFallback() {
      if (!window.speechSynthesis) {
        toast("Audio playback unavailable in this browser.");
        return;
      }
      var u = new SpeechSynthesisUtterance(clean);
      u.lang = "en-GB";
      u.rate = 0.96;
      window.speechSynthesis.speak(u);
    }

    if (!state.status || !state.status.ttsAvailable) {
      browserFallback();
      return;
    }
    fetch("/api/speaking/tts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: clean })
    }).then(function (res) {
      if (!res.ok) throw new Error("tts " + res.status);
      return res.blob();
    }).then(function (blob) {
      var url = URL.createObjectURL(blob);
      var a = new Audio(url);
      state.ttsAudio = a;
      a.onended = function () {
        URL.revokeObjectURL(url);
        state.ttsAudio = null;
      };
      a.play().catch(browserFallback);
    }).catch(browserFallback);
  }

  // ---- Part 2 exam timer ----------------------------------------------------

  function stopP2Timer() {
    if (state.p2TimerId) {
      clearInterval(state.p2TimerId);
      state.p2TimerId = null;
    }
  }

  function startP2Timer(totalSec, label) {
    stopP2Timer();
    state.p2Remaining = totalSec;
    var bar = $("spTimerBarFill");
    var clk = $("spTimerClock");
    var lbl = $("spTimerLabel");
    lbl.textContent = label;
    clk.textContent = fmtSec(state.p2Remaining);
    bar.style.width = "0%";
    state.p2TimerId = setInterval(function () {
      state.p2Remaining -= 1;
      var done = totalSec - state.p2Remaining;
      bar.style.width = Math.min(100, Math.round((done / totalSec) * 100)) + "%";
      clk.textContent = fmtSec(state.p2Remaining);
      if (state.p2Remaining <= 0) {
        stopP2Timer();
        toast(label + " finished!");
      }
    }, 1000);
  }

  // ---- Push-to-talk recording -----------------------------------------------

  function stopRecording(sendToAI) {
    if (!state.mediaRecorder || state.mediaRecorder.state === "inactive") return;
    state._sendAfterStop = !!sendToAI;
    try { state.mediaRecorder.stop(); } catch (e) {}
  }

  function cleanupMic() {
    clearInterval(state.recTimerId);
    state.recTimerId = null;
    if (state.recStream) {
      state.recStream.getTracks().forEach(function (t) { t.stop(); });
      state.recStream = null;
    }
    state.recording = false;
    var btn = $("spMicBtn");
    btn.classList.remove("recording");
    btn.textContent = "🎙 Tap to Speak";
  }

  function toggleRecording() {
    if (state.recording) {
      stopRecording(true);
      return;
    }
    stopTTS();
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      toast("Microphone not available. Use 'Type answer' below instead.");
      return;
    }
    navigator.mediaDevices.getUserMedia({ audio: true }).then(function (stream) {
      state.recStream = stream;
      state.recChunks = [];
      var mime = "";
      ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"].forEach(function (m) {
        if (!mime && window.MediaRecorder && MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(m)) {
          mime = m;
        }
      });
      var mr = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      state.mediaRecorder = mr;
      state.recStartedAt = Date.now();
      state.recording = true;
      var btn = $("spMicBtn");
      btn.classList.add("recording");
      btn.textContent = "⏹ Stop & Evaluate";
      $("spRecClock").textContent = "0:00";
      state.recTimerId = setInterval(function () {
        $("spRecClock").textContent = fmtSec((Date.now() - state.recStartedAt) / 1000);
      }, 250);

      mr.ondataavailable = function (ev) {
        if (ev.data && ev.data.size > 0) state.recChunks.push(ev.data);
      };
      mr.onstop = function () {
        var dur = Math.max(0.5, (Date.now() - state.recStartedAt) / 1000);
        state.lastDurationSec = Math.round(dur * 10) / 10;
        var blobType = (mr.mimeType || "audio/webm").split(";")[0];
        var blob = new Blob(state.recChunks, { type: blobType });
        if (state.lastBlobUrl) URL.revokeObjectURL(state.lastBlobUrl);
        state.lastBlob = blob;
        state.lastBlobUrl = URL.createObjectURL(blob);
        $("spReplayMineBtn").disabled = false;
        cleanupMic();

        if (state._sendAfterStop) {
          if (state.status && state.status.configured) {
            submitAudioTurn(blob, blobType, state.lastDurationSec);
          } else {
            state.turnsDone += 1;
            $("spMicHint").textContent = "Recorded " + fmtSec(state.lastDurationSec) + " (Offline Mode). Tap 'Play my voice' to self-check, or add AI keys for automatic feedback.";
            toast("Recording saved in memory (Offline Mode).");
          }
        }
      };
      mr.start();
      $("spMicHint").textContent = "Listening… speak naturally using simple, correct tenses.";
    }).catch(function (err) {
      cleanupMic();
      toast("Mic error: " + err.message, 4000);
    });
  }

  function submitAudioTurn(blob, blobType, durationSec) {
    var info = currentPromptInfo();
    var ext = blobType.indexOf("mp4") !== -1 ? "m4a" : "webm";
    var fd = new FormData();
    fd.append("audio", blob, "speech." + ext);
    fd.append("mode", state.mode);
    fd.append("question", state.respeakTarget ? ("Repeat this improved sentence naturally: " + state.respeakTarget) : info.q);
    fd.append("targetTense", info.targetTense || "");
    fd.append("part", info.partLabel || "");
    fd.append("durationSec", String(durationSec || 0));

    var btn = $("spMicBtn");
    btn.disabled = true;
    btn.textContent = "⏳ Evaluating…";
    $("spMicHint").textContent = "Checking basic tenses, pace, and building your Simple Band 6.5 rewrite…";

    fetch("/api/speaking/turn", { method: "POST", body: fd }).then(function (res) {
      return res.json().then(function (data) {
        if (!res.ok) throw new Error(data.error || ("HTTP " + res.status));
        return data;
      });
    }).then(function (data) {
      onTurnResult(data);
    }).catch(function (err) {
      toast(err.message, 5000);
      $("spMicHint").textContent = "Error: " + err.message;
    }).finally(function () {
      btn.disabled = false;
      btn.textContent = "🎙 Tap to Speak";
    });
  }

  function submitTextTurn() {
    var text = $("spTypeInput").value.trim();
    if (!text) {
      toast("Type your answer first.");
      return;
    }
    var info = currentPromptInfo();
    var subBtn = $("spTypeSubmit");
    subBtn.disabled = true;
    subBtn.textContent = "Evaluating…";
    api("POST", "/api/speaking/turn", {
      mode: state.mode,
      question: state.respeakTarget ? ("Repeat this improved sentence naturally: " + state.respeakTarget) : info.q,
      targetTense: info.targetTense || "",
      part: info.partLabel || "",
      transcript: text
    }).then(function (data) {
      onTurnResult(data);
      $("spTypeInput").value = "";
    }).catch(function (err) {
      toast(err.message, 5000);
    }).finally(function () {
      subBtn.disabled = false;
      subBtn.textContent = "Evaluate answer";
    });
  }

  function onTurnResult(data) {
    state.lastResult = data;
    state.turnsDone += 1;
    state.respeakTarget = "";
    $("spRespeakBanner").hidden = true;
    if (data.fluency && data.fluency.wpm) state.wpms.push(data.fluency.wpm);
    if (Array.isArray(data.tenseErrors)) {
      data.tenseErrors.forEach(function (e) { state.sessionErrors.push(e); });
    }
    $("spMicHint").textContent = "Evaluated via " + (data.provider || "AI") + ". Review below, then try Re-speak or Next prompt!";
    renderFeedback(data);
    loadMistakes();
  }

  // ---- Dictionary popover + 1-tap Anki save ---------------------------------

  function closePop() { $("spPop").hidden = true; }

  function openWordPop(rawWord, el) {
    var word = String(rawWord || "").replace(/^[^A-Za-z0-9'-]+|[^A-Za-z0-9'-]+$/g, "");
    if (!word) return;
    state.popWord = word;
    state.popIpa = "";
    state.popMeaning = "";
    $("spPopWord").textContent = word;
    $("spPopIpa").textContent = "Loading…";
    $("spPopDef").textContent = "";
    var btn = $("spPopSave");
    btn.disabled = false;
    btn.textContent = "+ Save to Anki";

    var rect = el.getBoundingClientRect();
    var pop = $("spPop");
    pop.style.left = Math.min(window.innerWidth - 332, Math.max(12, rect.left)) + "px";
    var top = rect.bottom + 8;
    if (top + 200 > window.innerHeight) top = Math.max(12, rect.top - 190);
    pop.style.top = top + "px";
    pop.hidden = false;

    api("GET", "/api/dict?word=" + encodeURIComponent(word)).then(function (d) {
      if (state.popWord !== word) return;
      state.popIpa = d.ipa || d.phonetic || "";
      var meaning = "";
      if (d.vi) meaning = d.vi;
      else if (Array.isArray(d.meanings) && d.meanings.length) {
        var m0 = d.meanings[0];
        var d0 = (m0.definitions && m0.definitions[0]) || {};
        meaning = (m0.partOfSpeech ? "(" + m0.partOfSpeech + ") " : "") + (d0.definition || "");
      } else if (d.definition) meaning = d.definition;
      state.popMeaning = meaning || "(no definition found)";
      $("spPopIpa").textContent = state.popIpa;
      $("spPopDef").textContent = state.popMeaning;
    }).catch(function () {
      if (state.popWord !== word) return;
      $("spPopIpa").textContent = "";
      $("spPopDef").textContent = "Lookup unavailable — you can still save the word.";
    });
  }

  function savePopToAnki() {
    var btn = $("spPopSave");
    btn.disabled = true;
    btn.textContent = "Saving…";
    api("POST", "/api/anki/quick-add", {
      word: state.popWord,
      ipa: state.popIpa,
      meaning: state.popMeaning || "(from IELTS Speaking)",
      example: state.lastResult ? (state.lastResult.simpleRewrite || state.lastResult.transcript || "") : "",
      notes: "From IELTS Speaking",
      deck: "From IELTS Speaking",
      tags: ["ielts-speaking"]
    }).then(function () {
      btn.textContent = "✓ Saved!";
      toast("Saved '" + state.popWord + "' to Anki (From IELTS Speaking).");
      setTimeout(closePop, 800);
    }).catch(function (e) {
      btn.disabled = false;
      btn.textContent = "+ Save to Anki";
      toast(e.message, 4000);
    });
  }

  // ---- Rendering ------------------------------------------------------------

  function renderStatus() {
    var st = state.status;
    var pill = $("spStatusPill");
    var setup = $("spSetupBox");
    if (!st) return;
    if (st.configured) {
      var names = [];
      if (st.providers.gemini) names.push("Gemini Flash");
      if (st.providers.groq) names.push("Groq Whisper/LLM");
      if (st.providers.ollama) names.push("Ollama");
      pill.className = "sp-status-pill ready";
      pill.textContent = "AI Ready · " + names.join(" + ");
      setup.hidden = true;
    } else {
      pill.className = "sp-status-pill offline";
      pill.textContent = "Offline Self-Practice Mode (no API key yet)";
      setup.hidden = false;
    }
  }

  function renderTopics() {
    document.querySelectorAll("[data-sp-mode]").forEach(function (b) {
      b.classList.toggle("active", b.getAttribute("data-sp-mode") === state.mode);
    });
    var listEl = $("spTopicList");
    listEl.innerHTML = "";
    var list = activeTopicList();
    if (!list.length) return;
    if (!list.some(function (t) { return t.id === state.topicId; })) {
      state.topicId = list[0].id;
    }
    list.forEach(function (t) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "sp-topic-btn" + (t.id === state.topicId ? " active" : "");
      var name = document.createElement("span");
      name.className = "t-name";
      name.textContent = t.title;
      btn.appendChild(name);
      var sub = document.createElement("span");
      sub.className = "t-sub";
      sub.textContent = t.camRef || t.level || t.desc || "";
      btn.appendChild(sub);
      btn.addEventListener("click", function () {
        state.topicId = t.id;
        state.promptIdx = 0;
        state.customQuestion = "";
        state.respeakTarget = "";
        stopP2Timer();
        renderTopics();
        renderPrompt();
      });
      listEl.appendChild(btn);
    });
  }

  function renderPrompt() {
    var t = activeTopic();
    var info = currentPromptInfo();
    $("spStageTitle").textContent = t ? t.title : "AI Speaking Coach";
    $("spStageSub").textContent = state.mode === "warmup"
      ? "Warm-up Free Talk · focus on continuous speaking"
      : state.mode === "tense"
      ? "Tense Reflex Drill · hit the target tense accurately"
      : "IELTS Speaking Mock · " + (t && t.camRef ? t.camRef : "Part 1–3");

    var partTabs = $("spPartTabs");
    partTabs.hidden = state.mode !== "mock";
    document.querySelectorAll("[data-sp-part]").forEach(function (b) {
      b.classList.toggle("active", b.getAttribute("data-sp-part") === state.part);
    });

    var tenseBadge = $("spTenseBadge");
    if (info.targetTense) {
      tenseBadge.hidden = false;
      tenseBadge.textContent = "Target tense: " + info.targetTense;
    } else {
      tenseBadge.hidden = true;
    }

    $("spQuestion").textContent = info.q;
    $("spHint").textContent = info.hint || "";

    var bulletsEl = $("spBullets");
    bulletsEl.innerHTML = "";
    if (info.bullets && info.bullets.length) {
      bulletsEl.hidden = false;
      info.bullets.forEach(function (b) {
        var li = document.createElement("li");
        li.textContent = b;
        bulletsEl.appendChild(li);
      });
    } else {
      bulletsEl.hidden = true;
    }

    $("spTimers").hidden = !(state.mode === "mock" && state.part === "part2");
    $("spRespeakBanner").hidden = !state.respeakTarget;
    if (state.respeakTarget) $("spRespeakText").textContent = state.respeakTarget;
    $("spSessionStats").textContent = state.turnsDone + " turn" + (state.turnsDone === 1 ? "" : "s") +
      (state.wpms.length ? " · avg " + Math.round(state.wpms.reduce(function (a, b) { return a + b; }, 0) / state.wpms.length) + " WPM" : "");

    if (state.autoPlay && info.q) {
      speakText(info.q);
    }
  }

  function renderClickableWords(container, text) {
    container.innerHTML = "";
    String(text || "").trim().split(/\s+/).filter(Boolean).forEach(function (w) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "sp-word-btn";
      btn.textContent = w;
      btn.addEventListener("click", function () { openWordPop(w, btn); });
      container.appendChild(btn);
    });
  }

  function renderFeedback(d) {
    $("spFeedback").hidden = false;
    var f = d.fluency || {};
    var mBox = $("spMetrics");
    mBox.innerHTML = "";
    var pills = [];
    if (f.wpm) pills.push(f.wpm + " WPM (" + (f.flowLabel || "") + ")");
    if (f.wordCount) pills.push(f.wordCount + " words");
    if (f.pauseCount !== undefined) pills.push(f.pauseCount + " pauses" + (f.longPauseCount ? " (" + f.longPauseCount + " long)" : ""));
    if (f.fillerCount) pills.push(f.fillerCount + " fillers");
    var be = d.bandEstimate || {};
    if (be.overall) pills.push("Est. Band " + be.overall + " (F " + (be.fluency || "–") + " · G " + (be.grammar || "–") + ")");
    pills.forEach(function (txt) {
      var s = document.createElement("span");
      s.className = "sp-metric";
      s.textContent = txt;
      mBox.appendChild(s);
    });
    $("spFluencyNote").textContent = d.fluencyNoteVi || "";
    renderClickableWords($("spTranscriptWords"), d.transcript || "");

    // Tense & grammar errors
    var errHost = $("spErrorsList");
    errHost.innerHTML = "";
    var errs = d.tenseErrors || [];
    if (!errs.length) {
      var ok = document.createElement("div");
      ok.className = "muted small";
      ok.textContent = "Nice! No obvious basic tense or grammar slips detected in this turn.";
      errHost.appendChild(ok);
    } else {
      errs.forEach(function (e) {
        var card = document.createElement("div");
        card.className = "sp-err-card";
        var line = document.createElement("div");
        var wSpan = document.createElement("span");
        wSpan.className = "sp-err-wrong";
        wSpan.textContent = e.wrong;
        var fSpan = document.createElement("span");
        fSpan.className = "sp-err-fix";
        fSpan.textContent = e.fix;
        var tag = document.createElement("span");
        tag.className = "sp-err-tag";
        tag.textContent = e.tense || "Grammar";
        line.appendChild(wSpan);
        line.appendChild(document.createTextNode(" → "));
        line.appendChild(fSpan);
        line.appendChild(tag);
        card.appendChild(line);
        if (e.noteVi) {
          var note = document.createElement("div");
          note.className = "muted small";
          note.style.marginTop = "4px";
          note.textContent = e.noteVi;
          card.appendChild(note);
        }
        errHost.appendChild(card);
      });
    }

    // Simple Band 6.5 rewrite
    $("spRewriteText").textContent = d.simpleRewrite || "—";
    $("spTipText").textContent = d.tipsVi ? ("💡 " + d.tipsVi) : "";
    $("spFollowUpBox").hidden = !d.examinerReply;
    $("spFollowUpText").textContent = d.examinerReply || "";
    $("spSessionStats").textContent = state.turnsDone + " turn" + (state.turnsDone === 1 ? "" : "s") +
      (state.wpms.length ? " · avg " + Math.round(state.wpms.reduce(function (a, b) { return a + b; }, 0) / state.wpms.length) + " WPM" : "");
  }

  function logSession() {
    var t = activeTopic();
    var avgWpm = state.wpms.length
      ? Math.round((state.wpms.reduce(function (a, b) { return a + b; }, 0) / state.wpms.length) * 10) / 10
      : null;
    var btn = $("spLogBtn");
    btn.disabled = true;
    btn.textContent = "Logging…";
    api("POST", "/api/speaking/sessions", {
      date: Hub.todayISO(),
      loggedAt: new Date().toISOString(),
      mode: state.status && state.status.configured ? state.mode : "offline",
      topic: t ? t.title : "Speaking Practice",
      wpm: avgWpm,
      tenseErrors: state.sessionErrors.slice(0, 30),
      summary: { turns: state.turnsDone }
    }).then(function () {
      toast("Logged to your Speaking streak!");
      btn.textContent = "✓ Logged!";
      state.turnsDone = 0;
      state.wpms = [];
      state.sessionErrors = [];
      renderPrompt();
      loadSessions();
      setTimeout(function () {
        btn.disabled = false;
        btn.textContent = "Finish & Log Session";
      }, 1400);
    }).catch(function (e) {
      btn.disabled = false;
      btn.textContent = "Finish & Log Session";
      toast(e.message, 4000);
    });
  }

  function loadSessions() {
    return api("GET", "/api/speaking/sessions").then(function (rows) {
      var host = $("spHistory");
      host.innerHTML = "";
      if (!rows.length) {
        var p = document.createElement("p");
        p.className = "muted small";
        p.textContent = "No speaking sessions logged yet.";
        host.appendChild(p);
        return;
      }
      rows.slice(0, 12).forEach(function (r) {
        var item = document.createElement("div");
        item.className = "sp-hist-item";
        var left = document.createElement("div");
        var b = document.createElement("b");
        b.textContent = r.topic;
        left.appendChild(b);
        var meta = document.createElement("div");
        meta.className = "sp-hist-meta";
        meta.textContent = Hub.dateLabel(r.date) + " · " + r.mode +
          (r.wpm ? " · " + r.wpm + " WPM" : "") +
          (r.tenseErrors && r.tenseErrors.length ? " · " + r.tenseErrors.length + " fixes" : "");
        left.appendChild(meta);
        item.appendChild(left);

        var del = document.createElement("button");
        del.type = "button";
        del.className = "btn small danger";
        del.textContent = "Delete";
        Hub.armed(del, "Confirm?", function () {
          api("DELETE", "/api/speaking/sessions/" + r.id).then(loadSessions).catch(function (e) { toast(e.message); });
        });
        item.appendChild(del);
        host.appendChild(item);
      });
    }).catch(function () {});
  }

  function loadMistakes() {
    return api("GET", "/api/speaking/mistakes").then(function (rows) {
      var host = $("spMistakes");
      host.innerHTML = "";
      if (!rows.length) {
        var p = document.createElement("p");
        p.className = "muted small";
        p.textContent = "Recurring tense & grammar errors will appear here automatically after AI evaluations.";
        host.appendChild(p);
        return;
      }
      rows.slice(0, 20).forEach(function (m) {
        var item = document.createElement("div");
        item.className = "sp-hist-item";
        var left = document.createElement("div");
        var line = document.createElement("div");
        var w = document.createElement("span");
        w.className = "sp-err-wrong";
        w.textContent = m.wrong;
        var fx = document.createElement("span");
        fx.className = "sp-err-fix";
        fx.textContent = m.fix;
        line.appendChild(w);
        line.appendChild(document.createTextNode(" → "));
        line.appendChild(fx);
        left.appendChild(line);
        var meta = document.createElement("div");
        meta.className = "sp-hist-meta";
        meta.textContent = m.category + " · " + m.occurrences + "×" + (m.noteVi ? " · " + m.noteVi : "");
        left.appendChild(meta);
        item.appendChild(left);

        var del = document.createElement("button");
        del.type = "button";
        del.className = "btn small";
        del.textContent = "Dismiss";
        del.addEventListener("click", function () {
          api("DELETE", "/api/speaking/mistakes/" + m.id).then(loadMistakes).catch(function (e) { toast(e.message); });
        });
        item.appendChild(del);
        host.appendChild(item);
      });
    }).catch(function () {});
  }

  function bindEvents() {
    document.querySelectorAll("[data-sp-mode]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.mode = btn.getAttribute("data-sp-mode");
        state.promptIdx = 0;
        state.customQuestion = "";
        state.respeakTarget = "";
        stopP2Timer();
        renderTopics();
        renderPrompt();
      });
    });

    document.querySelectorAll("[data-sp-part]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.part = btn.getAttribute("data-sp-part");
        state.promptIdx = 0;
        state.customQuestion = "";
        stopP2Timer();
        renderPrompt();
      });
    });

    $("spHearBtn").addEventListener("click", function () { speakText(currentPromptInfo().q); });
    $("spAutoPlay").addEventListener("change", function (e) { state.autoPlay = !!e.target.checked; });
    $("spNextPromptBtn").addEventListener("click", function () {
      state.customQuestion = "";
      state.customBullets = null;
      state.respeakTarget = "";
      state.promptIdx += 1;
      renderPrompt();
    });
    $("spPrepBtn").addEventListener("click", function () { startP2Timer(60, "Prep time (1:00)"); });
    $("spSpeakTimerBtn").addEventListener("click", function () { startP2Timer(120, "Speak time (2:00)"); });

    $("spMicBtn").addEventListener("click", toggleRecording);
    $("spReplayMineBtn").addEventListener("click", function () {
      if (!state.lastBlobUrl) return;
      var a = new Audio(state.lastBlobUrl);
      a.play().catch(function () {});
    });
    $("spToggleType").addEventListener("click", function () {
      var box = $("spTypeBox");
      box.hidden = !box.hidden;
      if (!box.hidden) $("spTypeInput").focus();
    });
    $("spTypeSubmit").addEventListener("click", submitTextTurn);

    $("spHearRewriteBtn").addEventListener("click", function () {
      if (state.lastResult && state.lastResult.simpleRewrite) speakText(state.lastResult.simpleRewrite);
    });
    $("spRespeakBtn").addEventListener("click", function () {
      if (!state.lastResult || !state.lastResult.simpleRewrite) return;
      state.respeakTarget = state.lastResult.simpleRewrite;
      renderPrompt();
      window.scrollTo({ top: 0, behavior: "smooth" });
      toast("Tap the mic and read the Simple Band 6.5 sentence aloud!");
    });
    $("spRespeakCancel").addEventListener("click", function () {
      state.respeakTarget = "";
      renderPrompt();
    });
    $("spUseFollowUpBtn").addEventListener("click", function () {
      if (!state.lastResult || !state.lastResult.examinerReply) return;
      state.customQuestion = state.lastResult.examinerReply;
      state.customBullets = null;
      renderPrompt();
      window.scrollTo({ top: 0, behavior: "smooth" });
    });

    $("spLogBtn").addEventListener("click", logSession);
    $("spPopClose").addEventListener("click", closePop);
    $("spPopSave").addEventListener("click", savePopToAnki);
    document.addEventListener("click", function (e) {
      var pop = $("spPop");
      if (!pop.hidden && !pop.contains(e.target) && !e.target.closest(".sp-word-btn")) {
        closePop();
      }
    });
  }

  function init() {
    Hub.setupTheme();
    bindEvents();
    var handoff = null;
    try {
      var raw = sessionStorage.getItem("ielts-hub-speak-handoff");
      if (raw) {
        handoff = JSON.parse(raw);
        sessionStorage.removeItem("ielts-hub-speak-handoff");
      }
    } catch (e) {}
    Promise.all([
      api("GET", "/api/speaking/status"),
      api("GET", "/api/speaking/bank")
    ]).then(function (res) {
      state.status = res[0];
      state.bank = res[1];
      renderStatus();
      renderTopics();
      if (handoff && handoff.question) {
        state.customQuestion = handoff.question;
        state.customBullets = Array.isArray(handoff.bullets) ? handoff.bullets : null;
        toast("Loaded from Write-to-Speak! Speak from the bullets.");
      }
      renderPrompt();
    }).catch(function (e) {
      toast("Failed to load Speaking Coach: " + e.message, 4000);
    });
    loadSessions();
    loadMistakes();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
