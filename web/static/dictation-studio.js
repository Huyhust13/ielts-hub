/* IELTS Hub — Listening Dictation Studio (Cam 15-19).
 *
 * - Zero-build vanilla JS, safe DOM rendering via textContent (no raw HTML injection).
 * - Uses HTMLAudioElement with Range streaming from /api/listening/audio/<track_id>.
 * - 3 modes: Full Dictation (LCS diff + UK/US equivalence + -s/-ed hints),
 *   Cloze (fill-in-the-blank), and Shadow/Read-Aloud (karaoke + client-side MediaRecorder).
 * - Auto-saves progress per track and logs sessions into the Listening streak.
 */
(function () {
  "use strict";

  var SPEEDS = [0.75, 0.85, 1.0, 1.15];
  var ERROR_TAGS = [
    { key: "ending", label: "Ending -s/-ed" },
    { key: "linking", label: "Linking" },
    { key: "spelling", label: "Spelling" },
    { key: "vocab", label: "New word" },
    { key: "number", label: "Number/Trap" }
  ];
  var UK_US_GROUPS = [
    ["organise", "organize"], ["organised", "organized"], ["organising", "organizing"], ["organisation", "organization"],
    ["colour", "color"], ["colours", "colors"], ["coloured", "colored"],
    ["centre", "center"], ["centres", "centers"],
    ["programme", "program"], ["programmes", "programs"],
    ["analyse", "analyze"], ["analysed", "analyzed"], ["analysing", "analyzing"],
    ["behaviour", "behavior"], ["favour", "favor"], ["favourite", "favorite"],
    ["neighbour", "neighbor"], ["neighbourhood", "neighborhood"],
    ["travelling", "traveling"], ["travelled", "traveled"], ["traveller", "traveler"],
    ["practise", "practice"], ["recognise", "recognize"], ["recognised", "recognized"],
    ["metre", "meter"], ["metres", "meters"], ["litre", "liter"], ["litres", "liters"],
    ["catalogue", "catalog"], ["realise", "realize"], ["realised", "realized"],
    ["apologise", "apologize"], ["specialise", "specialize"], ["specialised", "specialized"],
    ["cancelled", "canceled"], ["defence", "defense"], ["licence", "license"],
    ["theatre", "theater"], ["enrol", "enroll"], ["enrolment", "enrollment"],
    ["fulfil", "fulfill"], ["grey", "gray"], ["plough", "plow"], ["tyre", "tire"],
    ["jewellery", "jewelry"], ["harbour", "harbor"], ["humour", "humor"], ["labour", "labor"]
  ];
  var CANON_MAP = {};
  UK_US_GROUPS.forEach(function (g) {
    g.forEach(function (w) { CANON_MAP[w] = g[0]; });
  });
  var STOPWORDS = {
    the: 1, a: 1, an: 1, is: 1, are: 1, was: 1, were: 1, be: 1, been: 1, being: 1,
    to: 1, of: 1, in: 1, on: 1, at: 1, for: 1, with: 1, by: 1, from: 1, as: 1,
    and: 1, or: 1, but: 1, so: 1, if: 1, i: 1, you: 1, we: 1, they: 1, he: 1, she: 1, it: 1,
    this: 1, that: 1, these: 1, those: 1, my: 1, your: 1, our: 1, their: 1,
    do: 1, does: 1, did: 1, have: 1, has: 1, had: 1, can: 1, will: 1, would: 1,
    just: 1, very: 1, well: 1, ok: 1, okay: 1, yes: 1, no: 1, right: 1, oh: 1, um: 1, uh: 1
  };
  var CLOZE_RATES = { easy: 0.2, exam: 0.35, hard: 0.5 };

  var state = {
    catalog: null,
    activeBook: 19,
    track: null,
    visibleSegs: [],
    pos: 0,
    mode: "dictation",        // dictation | cloze | shadow
    clozeLevel: "exam",       // easy | exam | hard
    skipMeta: true,
    loopOne: false,
    speed: 1.0,
    audio: null,
    audioReady: false,
    playing: false,
    stopAt: null,
    rafId: null,
    completed: {},            // { segId: true }
    scores: {},               // { segId: accuracyPct }
    errorTags: {},            // { key: count }
    sessionDone: 0,
    sessionScores: [],
    lastCheckPassed: false,
    revealed: false,
    hintCount: 0,
    clozeMasks: {},           // { segId + ':' + level: [wordIdx, ...] }
    clozeChecked: false,
    saveTimer: null,
    // Shadow recorder
    echoMode: true,
    recordings: {},           // { segId: { blob, url } }
    mediaRecorder: null,
    recChunks: [],
    recStream: null,
    compareAudio: null,
    // Dictionary popover
    popWord: "",
    popIpa: "",
    popMeaning: "",
    // Part Test (Step 1 before Dictation)
    partTestSet: {},
    partTestMap: {},
    ptAnswers: {},
    ptResult: null,
    ptLastMissed: [],
    ptActiveQ: null,
    activeTest: 1
  };

  var LAST_KEY = "ielts-hub-listening-last";

  function saveLastSelection() {
    try {
      var payload = {
        book: state.activeBook,
        trackId: state.track ? state.track.id : "",
        mode: state.mode
      };
      localStorage.setItem(LAST_KEY, JSON.stringify(payload));
    } catch (e) {}
  }

  function loadLastSelection() {
    try {
      var d = JSON.parse(localStorage.getItem(LAST_KEY) || "null");
      return (d && typeof d === "object") ? d : null;
    } catch (e) { return null; }
  }

  function findTrackMeta(trackId) {
    var books = (state.catalog && state.catalog.books) || [];
    for (var i = 0; i < books.length; i++) {
      var tests = books[i].tests || [];
      for (var j = 0; j < tests.length; j++) {
        var parts = tests[j].parts || [];
        for (var k = 0; k < parts.length; k++) {
          if (parts[k].id === trackId) {
            return { book: books[i].book, test: tests[j].test, part: parts[k], testObj: tests[j], bookObj: books[i] };
          }
        }
      }
    }
    return null;
  }

  function firstAvailablePart(bookObj, preferredTest) {
    if (!bookObj) return null;
    var tests = bookObj.tests || [];
    var tObj = preferredTest ? tests.find(function (t) { return t.test === preferredTest; }) : null;
    var order = tObj ? [tObj].concat(tests.filter(function (t) { return t !== tObj; })) : tests;
    for (var i = 0; i < order.length; i++) {
      var parts = order[i].parts || [];
      for (var j = 0; j < parts.length; j++) {
        if (!parts[j].missing) return parts[j];
      }
    }
    return null;
  }

  function $(id) { return document.getElementById(id); }
  function toast(msg, ms) { if (window.Hub && Hub.toast) Hub.toast(msg, ms); }
  function api(m, u, b) { return window.Hub.api(m, u, b); }

  function fmtTime(sec) {
    if (sec === null || sec === undefined || isNaN(sec)) return "—";
    var s = Math.max(0, Math.floor(sec));
    return Math.floor(s / 60) + ":" + (s % 60 < 10 ? "0" : "") + (s % 60);
  }

  function normWord(w) {
    var s = String(w || "")
      .toLowerCase()
      .replace(/[\u2018\u2019\u201B`]/g, "'")
      .replace(/^[^a-z0-9']+/, "")
      .replace(/[^a-z0-9']+$/, "");
    return CANON_MAP[s] || s;
  }

  function editDistance(a, b) {
    var m = a.length, n = b.length;
    if (!m) return n;
    if (!n) return m;
    var dp = [];
    for (var i = 0; i <= m; i++) {
      dp[i] = [i];
    }
    for (var j = 1; j <= n; j++) dp[0][j] = j;
    for (var r = 1; r <= m; r++) {
      for (var c = 1; c <= n; c++) {
        var cost = a[r - 1] === b[c - 1] ? 0 : 1;
        dp[r][c] = Math.min(dp[r - 1][c] + 1, dp[r][c - 1] + 1, dp[r - 1][c - 1] + cost);
      }
    }
    return dp[m][n];
  }

  function compareWord(typedRaw, targetRaw) {
    var t = normWord(targetRaw);
    var u = normWord(typedRaw);
    if (!u) return { status: "miss", note: "" };
    if (u === t) return { status: "ok", note: "" };
    // Missing/extra -s or -ed ending
    if (u + "s" === t || u + "es" === t || t + "s" === u || t + "es" === u) {
      return { status: "warn", note: "-s" };
    }
    if (u + "ed" === t || u + "d" === t || t + "ed" === u || t + "d" === u) {
      return { status: "warn", note: "-ed" };
    }
    if (t.length >= 4 && editDistance(u, t) === 1) {
      return { status: "warn", note: "typo" };
    }
    return { status: "miss", note: "" };
  }

  function alignDiff(typedText, targetText) {
    var targetTokens = targetText.trim().split(/\s+/).filter(Boolean);
    var typedTokens = typedText.trim().split(/\s+/).filter(Boolean);
    var m = typedTokens.length;
    var n = targetTokens.length;
    var dp = [];
    for (var i = 0; i <= m; i++) {
      dp[i] = new Array(n + 1).fill(0);
    }
    for (var r = m - 1; r >= 0; r--) {
      for (var c = n - 1; c >= 0; c--) {
        var cmp = compareWord(typedTokens[r], targetTokens[c]);
        if (cmp.status === "ok" || cmp.status === "warn") {
          dp[r][c] = 1 + dp[r + 1][c + 1];
        } else {
          dp[r][c] = Math.max(dp[r + 1][c], dp[r][c + 1]);
        }
      }
    }
    var result = [];
    var ti = 0, gi = 0;
    var okCount = 0, warnCount = 0;
    while (gi < n) {
      if (ti < m) {
        var cnow = compareWord(typedTokens[ti], targetTokens[gi]);
        if (cnow.status === "ok" || cnow.status === "warn") {
          result.push({ target: targetTokens[gi], typed: typedTokens[ti], status: cnow.status, note: cnow.note });
          if (cnow.status === "ok") okCount++;
          else warnCount++;
          ti++;
          gi++;
          continue;
        }
        if (dp[ti + 1][gi] >= dp[ti][gi + 1]) {
          // extra user word; skip it in alignment
          ti++;
          continue;
        }
      }
      result.push({ target: targetTokens[gi], typed: "", status: "miss", note: "" });
      gi++;
    }
    var accuracy = n ? Math.round(((okCount + warnCount * 0.6) / n) * 100) : 100;
    return { items: result, accuracy: accuracy, total: n, okCount: okCount, warnCount: warnCount };
  }

  function currentSeg() {
    return state.visibleSegs[state.pos] || null;
  }

  function rebuildVisibleSegs(keepSegId) {
    if (!state.track) {
      state.visibleSegs = [];
      state.pos = 0;
      return;
    }
    var filtered = state.skipMeta
      ? state.track.segments.filter(function (s) { return !s.isMeta; })
      : state.track.segments.slice();
    if (!filtered.length) filtered = state.track.segments.slice();
    state.visibleSegs = filtered;
    if (keepSegId !== undefined && keepSegId !== null) {
      var idx = filtered.findIndex(function (s) { return s.id === keepSegId; });
      state.pos = idx >= 0 ? idx : 0;
    } else if (state.pos >= filtered.length) {
      state.pos = 0;
    }
  }

  // ---- Audio playback engine ------------------------------------------------

  function ensureAudio() {
    if (state.audio) return state.audio;
    var a = new Audio();
    a.preload = "metadata";
    a.addEventListener("loadedmetadata", function () {
      state.audioReady = true;
    });
    a.addEventListener("ended", function () {
      stopPlayback(true);
    });
    state.audio = a;
    return a;
  }

  function stopPlayback(clearHighlight) {
    if (state.rafId) {
      cancelAnimationFrame(state.rafId);
      state.rafId = null;
    }
    state.playing = false;
    state.stopAt = null;
    if (state.audio && !state.audio.paused) {
      try { state.audio.pause(); } catch (e) {}
    }
    if (clearHighlight) {
      updateKaraoke(-1);
    }
    updatePlayBtn();
  }

  function updatePlayBtn() {
    var btn = $("dsPlayBtn");
    if (btn) btn.textContent = state.playing ? "⏸ Pause" : "▶ Play / Replay";
  }

  function updateKaraoke(curSec) {
    if (state.mode !== "shadow") return;
    var seg = currentSeg();
    var container = $("dsShadowWords");
    if (!seg || !container) return;
    var buttons = container.querySelectorAll(".ds-word");
    var words = seg.words || [];
    for (var i = 0; i < buttons.length; i++) {
      var w = words[i];
      var active = curSec >= 0 && w && curSec >= w.s - 0.05 && curSec <= w.e + 0.08;
      if (active) buttons[i].classList.add("karaoke");
      else buttons[i].classList.remove("karaoke");
    }
  }

  function tickAudio() {
    if (!state.playing || !state.audio) return;
    var cur = state.audio.currentTime;
    updateKaraoke(cur);
    if (state.stopAt !== null && cur >= state.stopAt) {
      if (state.loopOne) {
        var seg = currentSeg();
        if (seg) {
          state.audio.currentTime = seg.start;
          state.audio.play().catch(function () {});
        }
      } else {
        stopPlayback(true);
        if (state.mode === "shadow" && state.echoMode) {
          startRecording();
        }
        return;
      }
    }
    state.rafId = requestAnimationFrame(tickAudio);
  }

  function playCurrent(toggle) {
    var seg = currentSeg();
    if (!seg || !state.track) return;
    stopCompareAudio();
    if (toggle && state.playing) {
      stopPlayback(false);
      return;
    }
    var a = ensureAudio();
    a.playbackRate = state.speed;
    state.stopAt = seg.end;
    state.playing = true;
    updatePlayBtn();
    try {
      a.currentTime = seg.start;
    } catch (e) {}
    var p = a.play();
    if (p && p.catch) {
      p.catch(function (err) {
        toast("Click Play again to start audio (" + err.message + ")");
        stopPlayback(true);
      });
    }
    if (state.rafId) cancelAnimationFrame(state.rafId);
    state.rafId = requestAnimationFrame(tickAudio);
  }

  // ---- Shadow recording (100% client-side) ----------------------------------

  function stopRecording() {
    if (state.mediaRecorder && state.mediaRecorder.state !== "inactive") {
      try { state.mediaRecorder.stop(); } catch (e) {}
    }
    if (state.recStream) {
      state.recStream.getTracks().forEach(function (t) { t.stop(); });
      state.recStream = null;
    }
  }

  function stopCompareAudio() {
    if (state.compareAudio) {
      try { state.compareAudio.pause(); } catch (e) {}
      state.compareAudio = null;
    }
  }

  function startRecording() {
    var seg = currentSeg();
    if (!seg) return;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      toast("Microphone recording is not available in this browser.");
      return;
    }
    if (state.mediaRecorder && state.mediaRecorder.state === "recording") {
      stopRecording();
      return;
    }
    stopPlayback(true);
    var status = $("dsShadowStatus");
    if (status) status.textContent = "Requesting microphone…";
    navigator.mediaDevices.getUserMedia({ audio: true }).then(function (stream) {
      state.recStream = stream;
      state.recChunks = [];
      var mr = new MediaRecorder(stream);
      state.mediaRecorder = mr;
      mr.ondataavailable = function (ev) {
        if (ev.data && ev.data.size > 0) state.recChunks.push(ev.data);
      };
      mr.onstop = function () {
        if (state.recStream) {
          state.recStream.getTracks().forEach(function (t) { t.stop(); });
          state.recStream = null;
        }
        var blob = new Blob(state.recChunks, { type: mr.mimeType || "audio/webm" });
        if (state.recordings[seg.id] && state.recordings[seg.id].url) {
          URL.revokeObjectURL(state.recordings[seg.id].url);
        }
        state.recordings[seg.id] = { blob: blob, url: URL.createObjectURL(blob) };
        if ($("dsShadowStatus")) $("dsShadowStatus").textContent = "Recording saved in memory. Tap Compare to hear Native → Mine.";
        if ($("dsRecBtn")) $("dsRecBtn").textContent = "🎙 Record";
        if ($("dsCompareBtn")) $("dsCompareBtn").disabled = false;
      };
      mr.start();
      if ($("dsRecBtn")) $("dsRecBtn").textContent = "⏹ Stop";
      if (status) status.textContent = "Recording… speak clearly, then tap Stop.";
    }).catch(function (err) {
      if (status) status.textContent = "Mic error: " + err.message;
    });
  }

  function compareNativeAndMine() {
    var seg = currentSeg();
    if (!seg || !state.recordings[seg.id]) {
      toast("Record this sentence first.");
      return;
    }
    stopRecording();
    stopCompareAudio();
    var a = ensureAudio();
    a.playbackRate = state.speed;
    state.stopAt = seg.end;
    state.playing = true;
    updatePlayBtn();
    try { a.currentTime = seg.start; } catch (e) {}
    if ($("dsShadowStatus")) $("dsShadowStatus").textContent = "Playing native audio…";
    a.play().catch(function () {});

    function waitEnd() {
      if (!state.playing) return;
      if (a.currentTime >= seg.end) {
        stopPlayback(true);
        if ($("dsShadowStatus")) $("dsShadowStatus").textContent = "Playing your recording…";
        var mine = new Audio(state.recordings[seg.id].url);
        state.compareAudio = mine;
        mine.onended = function () {
          if ($("dsShadowStatus")) $("dsShadowStatus").textContent = "Done comparing.";
          state.compareAudio = null;
        };
        mine.play().catch(function () {});
        return;
      }
      state.rafId = requestAnimationFrame(waitEnd);
    }
    if (state.rafId) cancelAnimationFrame(state.rafId);
    state.rafId = requestAnimationFrame(waitEnd);
  }

  // ---- Dictionary popover + 1-tap Anki save ---------------------------------

  function closePopover() {
    var pop = $("dsPop");
    if (pop) pop.hidden = true;
  }

  function openWordPopover(rawWord, anchorEl) {
    var word = rawWord.replace(/^[^A-Za-z0-9'-]+|[^A-Za-z0-9'-]+$/g, "");
    if (!word) return;
    var pop = $("dsPop");
    state.popWord = word;
    state.popIpa = "";
    state.popMeaning = "";
    $("dsPopWord").textContent = word;
    $("dsPopIpa").textContent = "Loading…";
    $("dsPopDef").textContent = "";
    $("dsPopEx").textContent = "";
    var saveBtn = $("dsPopSave");
    saveBtn.disabled = false;
    saveBtn.textContent = "+ Save to Anki";

    var rect = anchorEl.getBoundingClientRect();
    var left = Math.min(window.innerWidth - 332, Math.max(12, rect.left));
    var top = rect.bottom + 8;
    if (top + 220 > window.innerHeight) top = Math.max(12, rect.top - 210);
    pop.style.left = left + "px";
    pop.style.top = top + "px";
    pop.hidden = false;

    api("GET", "/api/dict?word=" + encodeURIComponent(word)).then(function (d) {
      if (state.popWord !== word) return;
      state.popIpa = d.ipa || d.phonetic || "";
      var meaning = "";
      var ex = "";
      if (d.vi) {
        meaning = d.vi;
      } else if (Array.isArray(d.meanings) && d.meanings.length) {
        var m0 = d.meanings[0];
        var d0 = (m0.definitions && m0.definitions[0]) || {};
        meaning = (m0.partOfSpeech ? "(" + m0.partOfSpeech + ") " : "") + (d0.definition || "");
        ex = d0.example || "";
      } else if (d.definition) {
        meaning = d.definition;
      }
      state.popMeaning = meaning || "(No definition found — edit in Anki)";
      $("dsPopIpa").textContent = state.popIpa || "";
      $("dsPopDef").textContent = state.popMeaning;
      $("dsPopEx").textContent = ex || "";
    }).catch(function () {
      if (state.popWord !== word) return;
      $("dsPopIpa").textContent = "";
      $("dsPopDef").textContent = "Lookup unavailable — you can still save the word.";
      state.popMeaning = "";
    });
  }

  function savePopoverToAnki() {
    var seg = currentSeg();
    var btn = $("dsPopSave");
    btn.disabled = true;
    btn.textContent = "Saving…";
    api("POST", "/api/anki/quick-add", {
      word: state.popWord,
      ipa: state.popIpa,
      meaning: state.popMeaning || "(from IELTS Listening)",
      example: seg ? seg.text : "",
      notes: state.track ? ("From: " + state.track.title + (state.track.topic ? " (" + state.track.topic + ")" : "")) : "",
      deck: "From IELTS Listening",
      tags: ["ielts-listening"]
    }).then(function () {
      btn.textContent = "✓ Saved!";
      toast("Saved '" + state.popWord + "' to Anki (From IELTS Listening).");
      setTimeout(closePopover, 800);
    }).catch(function (e) {
      btn.disabled = false;
      btn.textContent = "+ Save to Anki";
      toast(e.message, 4000);
    });
  }

  // ---- Cloze mask selection -------------------------------------------------

  function getClozeMask(seg) {
    var key = seg.id + ":" + state.clozeLevel;
    if (state.clozeMasks[key]) return state.clozeMasks[key];
    var tokens = seg.text.trim().split(/\s+/).filter(Boolean);
    var rate = CLOZE_RATES[state.clozeLevel] || 0.35;
    var candidates = [];
    tokens.forEach(function (tok, idx) {
      var clean = normWord(tok);
      if (!clean || clean.length < 2) return;
      var score = 0;
      if (/\d/.test(tok)) score += 6;
      if (idx > 0 && /^[A-Z]/.test(tok)) score += 4;
      if (/(ed|ing|s)$/.test(clean) && clean.length >= 4 && !STOPWORDS[clean]) score += 3;
      if (!STOPWORDS[clean] && clean.length >= 4) score += 2;
      if (!STOPWORDS[clean]) score += 1;
      if (score > 0) candidates.push({ idx: idx, score: score + ((idx * 17 + seg.id * 31) % 7) * 0.1 });
    });
    candidates.sort(function (a, b) { return b.score - a.score; });
    var count = Math.max(1, Math.min(candidates.length, Math.round(tokens.length * rate)));
    var chosen = candidates.slice(0, count).map(function (c) { return c.idx; }).sort(function (a, b) { return a - b; });
    state.clozeMasks[key] = chosen;
    return chosen;
  }

  // ---- Persistence & session logging ----------------------------------------

  function avgAccuracy() {
    var vals = Object.keys(state.scores).map(function (k) { return state.scores[k]; });
    if (!vals.length) return 0;
    var sum = vals.reduce(function (a, b) { return a + b; }, 0);
    return Math.round((sum / vals.length) * 10) / 10;
  }

  function scheduleSaveProgress() {
    if (!state.track) return;
    clearTimeout(state.saveTimer);
    state.saveTimer = setTimeout(function () {
      var seg = currentSeg();
      var doneIds = Object.keys(state.completed).map(function (k) { return Number(k); }).sort(function (a, b) { return a - b; });
      api("PUT", "/api/listening/progress/" + encodeURIComponent(state.track.id), {
        mode: state.mode,
        lastSegIdx: seg ? seg.id : 0,
        completed: doneIds,
        totalSegments: state.track.practiceSegmentCount || state.track.segmentCount || state.visibleSegs.length,
        accuracyAvg: avgAccuracy(),
        errorTags: state.errorTags
      }).then(function (saved) {
        if (state.catalog) {
          state.catalog.progress = state.catalog.progress || {};
          state.catalog.progress[state.track.id] = {
            trackId: state.track.id,
            mode: saved.mode,
            lastSegIdx: saved.lastSegIdx,
            completedCount: saved.completed.length,
            totalSegments: saved.totalSegments,
            accuracyAvg: saved.accuracyAvg,
            errorTags: saved.errorTags,
            updatedAt: saved.updatedAt
          };
          renderLibrary();
        }
      }).catch(function () {});
    }, 350);
  }

  function markSegmentDone(seg, accuracy) {
    if (!seg) return;
    if (!state.completed[seg.id]) {
      state.completed[seg.id] = true;
      state.sessionDone += 1;
    }
    if (accuracy !== undefined && accuracy !== null) {
      state.scores[seg.id] = accuracy;
      state.sessionScores.push(accuracy);
    }
    scheduleSaveProgress();
    renderJumpStrip();
    renderTrackStats();
  }

  function partStatus(p, progressMap, ptMap) {
    if (!p || p.missing) return "none";
    var pt = ptMap && ptMap[p.id];
    var pr = progressMap && progressMap[p.id];
    var segTot = p.practiceSegmentCount || p.segmentCount || 0;
    var dictDone = pr ? pr.completedCount : 0;
    if (pt || (segTot > 0 && dictDone >= segTot)) return "done";
    if (dictDone > 0) return "wip";
    return "none";
  }

  function groupStatus(parts, progressMap, ptMap) {
    var avail = 0, doneCnt = 0, wipCnt = 0;
    (parts || []).forEach(function (p) {
      if (p.missing) return;
      avail++;
      var st = partStatus(p, progressMap, ptMap);
      if (st === "done") doneCnt++;
      else if (st === "wip") wipCnt++;
    });
    var s = "none";
    if (avail > 0 && doneCnt === avail) s = "done";
    else if (doneCnt > 0 || wipCnt > 0) s = "wip";
    return { state: s, done: doneCnt, total: avail };
  }

  function statusDot(st) {
    if (st === "done") return "🟢 ";
    if (st === "wip") return "🟡 ";
    return "⚪ ";
  }

  function applySelectStatus(sel, st) {
    if (!sel) return;
    sel.classList.remove("st-wip", "st-done");
    if (st === "done") sel.classList.add("st-done");
    else if (st === "wip") sel.classList.add("st-wip");
  }

  function formatPtScore(pt) {
    if (!pt) return "";
    var note = String(pt.latestNote || "");
    var m = note.match(/(\d+\s*\/\s*\d+)/);
    if (m) return m[1].replace(/\s+/g, "");
    return Math.round(pt.latestAccuracy || 0) + "%";
  }

  function logSession() {
    if (!state.track) return;
    if (state.mode === "part_test") {
      if (state.ptResult) {
        toast("Part Test này đã được tự động lưu khi chấm điểm rồi!");
      } else {
        toast("Bấm 'Check Part Answers' để chấm — hệ thống sẽ tự lưu kết quả Part Test!", 3500);
      }
      return;
    }
    var doneCount = Math.max(1, state.sessionDone || Object.keys(state.completed).length || 1);
    var acc = state.sessionScores.length
      ? Math.round((state.sessionScores.reduce(function (a, b) { return a + b; }, 0) / state.sessionScores.length) * 10) / 10
      : avgAccuracy();
    var btn = $("dsLogBtn");
    btn.disabled = true;
    btn.textContent = "Logging…";
    api("POST", "/api/listening/sessions", {
      date: Hub.todayISO(),
      loggedAt: new Date().toISOString(),
      trackId: state.track.id,
      title: state.track.title + (state.track.topic ? " · " + state.track.topic : ""),
      mode: state.mode,
      segmentsDone: doneCount,
      accuracy: acc,
      errorTags: state.errorTags,
      notes: ""
    }).then(function () {
      toast("Logged to Listening streak! (" + doneCount + " sentences, " + acc + "%)");
      btn.textContent = "✓ Logged!";
      loadSessions();
      setTimeout(function () {
        btn.disabled = false;
        btn.textContent = "Log session";
      }, 1500);
    }).catch(function (e) {
      btn.disabled = false;
      btn.textContent = "Log session";
      toast(e.message, 4000);
    });
  }

  // ---- Rendering ------------------------------------------------------------

  function renderResume() {
    var box = $("dsResume");
    var r = state.catalog && state.catalog.resumeTrack;
    if (!r || !r.trackId || (state.track && state.track.id === r.trackId)) {
      box.hidden = true;
      return;
    }
    box.hidden = false;
    var pct = r.totalSegments ? Math.round((r.completedCount / r.totalSegments) * 100) : 0;
    $("dsResumeTitle").textContent = "Continue " + r.trackId.toUpperCase().replace(/_/g, " · ") + " (" + r.completedCount + "/" + r.totalSegments + ", " + pct + "%)";
    $("dsResumeBtn").onclick = function () { loadTrack(r.trackId); };
  }

  function renderLibrary() {
    var books = (state.catalog && state.catalog.books) || [];
    var bookSel = $("dsBookSel");
    var testSel = $("dsTestSel");
    var partSel = $("dsPartSel");
    if (!bookSel || !testSel || !partSel) return;
    bookSel.innerHTML = "";
    testSel.innerHTML = "";
    partSel.innerHTML = "";
    if (!books.length) return;

    if (!books.some(function (b) { return b.book === state.activeBook; })) {
      state.activeBook = books[books.length - 1].book;
    }
    var progressMap = (state.catalog && state.catalog.progress) || {};
    var ptMap = state.partTestMap || {};

    // Books dropdown (newest first: Cam 19 .. Cam 7)
    var activeBookSt = "none";
    books.slice().sort(function (a, b) { return b.book - a.book; }).forEach(function (b) {
      var opt = document.createElement("option");
      opt.value = String(b.book);
      var allParts = [];
      (b.tests || []).forEach(function (t) {
        (t.parts || []).forEach(function (p) { allParts.push(p); });
      });
      var gs = groupStatus(allParts, progressMap, ptMap);
      opt.textContent = statusDot(gs.state) + "Cam " + b.book + " (" + gs.done + "/" + gs.total + ")";
      if (b.book === state.activeBook) {
        opt.selected = true;
        activeBookSt = gs.state;
      }
      bookSel.appendChild(opt);
    });
    applySelectStatus(bookSel, activeBookSt);

    var bookObj = books.find(function (b) { return b.book === state.activeBook; });
    var tests = (bookObj && bookObj.tests) || [];
    if (state.track && state.track.book === state.activeBook) {
      state.activeTest = state.track.test;
    } else if (!tests.some(function (t) { return t.test === state.activeTest; }) && tests.length) {
      state.activeTest = tests[0].test;
    }

    var activeTestSt = "none";
    tests.forEach(function (t) {
      var opt = document.createElement("option");
      opt.value = String(t.test);
      var gs = groupStatus(t.parts || [], progressMap, ptMap);
      var ptCount = (t.parts || []).filter(function (p) { return !p.missing && state.partTestSet[p.id]; }).length;
      var qLbl = ptCount === 4 ? " · 40Q" : (ptCount ? " · " + (ptCount * 10) + "Q" : "");
      opt.textContent = statusDot(gs.state) + t.title + " (" + gs.done + "/" + gs.total + ")" + qLbl;
      if (t.test === state.activeTest) {
        opt.selected = true;
        activeTestSt = gs.state;
      }
      testSel.appendChild(opt);
    });
    applySelectStatus(testSel, activeTestSt);

    var testObj = tests.find(function (t) { return t.test === state.activeTest; }) || tests[0];
    var activePartSt = "none";
    if (testObj) {
      (testObj.parts || []).forEach(function (p) {
        var opt = document.createElement("option");
        opt.value = p.id;
        opt.disabled = !!p.missing;
        var st = partStatus(p, progressMap, ptMap);
        var tags = [];
        if (!p.missing && state.partTestSet[p.id]) tags.push("10Q");
        if (!p.missing && p.aiAudio) tags.push("AI");
        var pr = progressMap[p.id];
        var pt = ptMap[p.id];
        var segTot = p.practiceSegmentCount || p.segmentCount || 0;
        var pct = (pr && segTot) ? Math.min(100, Math.round((pr.completedCount / segTot) * 100)) : 0;
        var suffix = "";
        if (p.missing) suffix = " · missing";
        else {
          var sParts = [];
          if (pt) sParts.push("✓ " + formatPtScore(pt));
          if (pct) sParts.push("Dict " + pct + "%");
          else if (!pt && p.duration) sParts.push(fmtTime(p.duration));
          if (sParts.length) suffix = " · " + sParts.join(" · ");
        }
        opt.textContent = statusDot(st) + "Part " + p.part + (tags.length ? " [" + tags.join("·") + "]" : "") +
          (p.topic ? " — " + p.topic : "") + suffix;
        if (state.track && state.track.id === p.id) {
          opt.selected = true;
          activePartSt = st;
        }
        partSel.appendChild(opt);
      });
    }
    applySelectStatus(partSel, activePartSt);
    renderBottomNav();
  }

  function renderBottomNav() {
    var partsHost = $("dsBottomParts");
    var qsHost = $("dsBottomQs");
    var flagBtn = $("dsFlagBtn");
    var prevBtn = $("dsBotPrev");
    var nextBtn = $("dsBotNext");
    if (!partsHost || !qsHost) return;
    partsHost.innerHTML = "";
    qsHost.innerHTML = "";

    var books = (state.catalog && state.catalog.books) || [];
    var bookObj = books.find(function (b) { return b.book === state.activeBook; });
    var testObj = bookObj && (bookObj.tests || []).find(function (t) { return t.test === state.activeTest; });

    if (testObj) {
      var progressMap = (state.catalog && state.catalog.progress) || {};
      var ptMap = state.partTestMap || {};
      (testObj.parts || []).forEach(function (p) {
        var st = partStatus(p, progressMap, ptMap);
        var pt = ptMap[p.id];
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "cd-part-tab" +
          (state.track && state.track.id === p.id ? " active" : "") +
          (st === "done" ? " st-done" : (st === "wip" ? " st-wip" : ""));
        btn.disabled = !!p.missing;
        var label = "Part " + p.part;
        if (pt) label += " ✓ " + formatPtScore(pt);
        else if (st === "done") label += " ✓";
        else if (st === "wip") label += " ·";
        else if (state.partTestSet[p.id]) label += " (10Q)";
        btn.textContent = label;
        btn.addEventListener("click", function () {
          loadTrack(p.id, state.mode);
        });
        partsHost.appendChild(btn);
      });
    }

    var isPT = state.mode === "part_test" && state.track && state.track.partTest;
    if (flagBtn) flagBtn.hidden = !isPT;

    if (isPT) {
      var pt = state.track.partTest;
      var flags = window.CD ? CD.getFlagSet(state.track.id) : {};
      var resMap = {};
      if (state.ptResult && Array.isArray(state.ptResult.results)) {
        state.ptResult.results.forEach(function (r) { resMap[String(r.q)] = r; });
      }
      if (state.ptActiveQ === null || state.ptActiveQ < pt.qStart || state.ptActiveQ > pt.qEnd) {
        state.ptActiveQ = pt.qStart;
      }
      for (var q = pt.qStart; q <= pt.qEnd; q++) {
        (function (qn) {
          var b = document.createElement("button");
          b.type = "button";
          var val = String(state.ptAnswers[String(qn)] || "").trim();
          var r = resMap[String(qn)];
          var cls = "cd-qbox";
          if (r && r.gradable) cls += r.ok ? " ok" : " miss";
          else if (val) cls += " answered";
          if (state.ptActiveQ === qn) cls += " current";
          if (flags[String(qn)]) cls += " flagged";
          b.className = cls;
          b.textContent = String(qn);
          b.title = "Question " + qn + (flags[String(qn)] ? " (flagged)" : "");
          b.addEventListener("click", function () { focusPtQuestion(qn); });
          b.addEventListener("contextmenu", function (e) {
            e.preventDefault();
            if (window.CD) CD.toggleFlag(state.track.id, qn);
            renderBottomNav();
          });
          qsHost.appendChild(b);
        })(q);
      }
      if (flagBtn) {
        var isFlagged = !!flags[String(state.ptActiveQ)];
        flagBtn.classList.toggle("active", isFlagged);
        flagBtn.textContent = isFlagged ? "★ Flagged" : "☆ Flag";
      }
      if (prevBtn) prevBtn.disabled = state.ptActiveQ <= pt.qStart;
      if (nextBtn) nextBtn.disabled = state.ptActiveQ >= pt.qEnd;
    } else {
      var info = document.createElement("span");
      info.className = "muted small mono";
      info.style.padding = "0 6px";
      info.textContent = state.visibleSegs.length
        ? ("Sentence " + (state.pos + 1) + " / " + state.visibleSegs.length)
        : "—";
      qsHost.appendChild(info);
      if (prevBtn) prevBtn.disabled = state.pos <= 0;
      if (nextBtn) nextBtn.disabled = state.pos >= state.visibleSegs.length - 1;
    }
  }

  function focusPtQuestion(qNum) {
    state.ptActiveQ = qNum;
    var inp = document.querySelector('.ds-pt-inp[data-q="' + qNum + '"]');
    if (inp) {
      inp.focus();
      inp.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
    document.querySelectorAll(".ds-pt-row").forEach(function (r) {
      r.classList.toggle("active", Number(r.getAttribute("data-q")) === qNum);
    });
    renderBottomNav();
  }

  function renderTrackStats() {
    if (!state.track) return;
    var total = state.visibleSegs.length;
    var doneInVis = state.visibleSegs.filter(function (s) { return !!state.completed[s.id]; }).length;
    $("dsTrackProgress").textContent = doneInVis + "/" + total + " done · avg " + avgAccuracy() + "%";
  }

  function renderJumpStrip() {
    var strip = $("dsJumpStrip");
    strip.innerHTML = "";
    state.visibleSegs.forEach(function (seg, idx) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "ds-dot" + (state.completed[seg.id] ? " done" : "") + (idx === state.pos ? " active" : "");
      b.textContent = String(idx + 1);
      b.title = "Sentence " + (idx + 1) + (seg.isMeta ? " (exam instruction)" : "");
      b.addEventListener("click", function () { goToPos(idx, true); });
      strip.appendChild(b);
    });
  }

  function renderErrorTags() {
    var box = $("dsErrorTags");
    box.innerHTML = "";
    var lbl = document.createElement("span");
    lbl.className = "ds-tag-lbl";
    lbl.textContent = "Tag mistake:";
    box.appendChild(lbl);
    ERROR_TAGS.forEach(function (t) {
      var cnt = state.errorTags[t.key] || 0;
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "ds-err-btn" + (cnt > 0 ? " has-count" : "");
      btn.textContent = cnt > 0 ? t.label + " (" + cnt + ")" : t.label;
      btn.addEventListener("click", function () {
        state.errorTags[t.key] = (state.errorTags[t.key] || 0) + 1;
        renderErrorTags();
        scheduleSaveProgress();
      });
      box.appendChild(btn);
    });
  }

  function renderWordChips(container, items) {
    container.innerHTML = "";
    items.forEach(function (it) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "ds-word " + (it.status || "");
      btn.appendChild(document.createTextNode(it.target));
      if (it.note) {
        var sm = document.createElement("small");
        sm.textContent = it.note;
        btn.appendChild(sm);
      }
      if (it.status === "warn" && it.typed) {
        var sp = document.createElement("span");
        sp.className = "ds-typed";
        sp.textContent = " (" + it.typed + ")";
        btn.appendChild(sp);
      }
      btn.addEventListener("click", function () { openWordPopover(it.target, btn); });
      container.appendChild(btn);
    });
  }

  function ptDraftKey(trackId) {
    return "ielts-hub-pt-" + trackId;
  }

  function savePtDraft() {
    if (!state.track) return;
    try { localStorage.setItem(ptDraftKey(state.track.id), JSON.stringify(state.ptAnswers)); } catch (e) {}
  }

  function loadPtDraft(trackId) {
    try {
      var d = JSON.parse(localStorage.getItem(ptDraftKey(trackId)) || "null");
      return (d && typeof d === "object") ? d : {};
    } catch (e) { return {}; }
  }

  function clearPtDraft(trackId) {
    try { localStorage.removeItem(ptDraftKey(trackId)); } catch (e) {}
  }

  function pausePtAudio() {
    var el = $("dsPtAudio");
    if (el && !el.paused) {
      try { el.pause(); } catch (e) {}
    }
  }

  function renderPartTestPages() {
    var pt = state.track && state.track.partTest;
    var host = $("dsPtPages");
    if (!host) return;
    host.innerHTML = "";
    if (!pt) return;
    var zoom = Number(($("dsPtZoom") && $("dsPtZoom").value) || 100);
    (pt.pages || []).forEach(function (url) {
      var img = document.createElement("img");
      img.src = url;
      img.alt = "Listening Part " + pt.part;
      img.style.width = zoom + "%";
      host.appendChild(img);
    });
  }

  function updatePtCount() {
    var pt = state.track && state.track.partTest;
    if (!pt) return;
    var done = 0;
    for (var q = pt.qStart; q <= pt.qEnd; q++) {
      if (String(state.ptAnswers[String(q)] || "").trim()) done++;
    }
    var total = pt.qEnd - pt.qStart + 1;
    $("dsPtCount").textContent = done + " / " + total;
  }

  function renderPartTestSheet() {
    var pt = state.track && state.track.partTest;
    var empty = $("dsPtEmpty");
    var body = $("dsPtBody");
    if (!pt) {
      empty.hidden = false;
      body.hidden = true;
      return;
    }
    empty.hidden = true;
    body.hidden = false;
    $("dsPtRangeLbl").textContent = "Questions " + pt.qStart + "–" + pt.qEnd;
    renderPartTestPages();

    var sheet = $("dsPtSheet");
    sheet.innerHTML = "";
    var inputs = [];
    var resMap = {};
    if (state.ptResult && Array.isArray(state.ptResult.results)) {
      state.ptResult.results.forEach(function (r) { resMap[String(r.q)] = r; });
    }
    for (var q = pt.qStart; q <= pt.qEnd; q++) {
      (function (qn, idx) {
        var row = document.createElement("div");
        var r = resMap[String(qn)];
        row.className = "ds-pt-row" +
          (state.ptActiveQ === qn ? " active" : "") +
          (r && r.gradable ? (r.ok ? " ok" : " miss") : "");
        row.setAttribute("data-q", String(qn));
        var num = document.createElement("span");
        num.className = "ds-pt-qnum";
        num.textContent = qn + ".";
        var inp = document.createElement("input");
        inp.type = "text";
        inp.className = "ds-pt-inp";
        inp.setAttribute("data-q", String(qn));
        inp.setAttribute("autocomplete", "off");
        inp.setAttribute("spellcheck", "false");
        inp.value = state.ptAnswers[String(qn)] || "";
        inp.addEventListener("focus", function () {
          state.ptActiveQ = qn;
          sheet.querySelectorAll(".ds-pt-row").forEach(function (rr) {
            rr.classList.toggle("active", rr === row);
          });
          renderBottomNav();
        });
        inp.addEventListener("input", function () {
          state.ptAnswers[String(qn)] = inp.value;
          updatePtCount();
          savePtDraft();
          renderBottomNav();
        });
        inp.addEventListener("keydown", function (e) {
          if (e.key === "Enter") {
            e.preventDefault();
            if (idx + 1 < inputs.length) inputs[idx + 1].focus();
            else checkPartAnswers();
          }
        });
        inputs.push(inp);
        row.appendChild(num);
        row.appendChild(inp);
        sheet.appendChild(row);
      })(q, q - pt.qStart);
    }
    updatePtCount();
    renderPartTestResult();
    renderBottomNav();
  }

  function renderPartTestResult() {
    var box = $("dsPtResult");
    var res = state.ptResult;
    if (!res) {
      box.hidden = true;
      return;
    }
    box.hidden = false;
    var gradable = (res.results || []).filter(function (r) { return r.gradable; });
    var okCnt = gradable.filter(function (r) { return r.ok; }).length;
    var totCnt = gradable.length;
    var pct = totCnt ? Math.round((okCnt / totCnt) * 100) : 0;
    $("dsPtScore").textContent = totCnt ? (okCnt + "/" + totCnt + " (" + pct + "%)") : "Manual check (use Key Image)";

    state.ptLastMissed = (res.results || []).filter(function (r) { return r.gradable && !r.ok; });

    var keyBtn = $("dsPtKeyBtn");
    var keyImg = $("dsPtKeyImg");
    if (res.keyImageUrl) {
      keyBtn.hidden = false;
      keyImg.src = res.keyImageUrl;
      keyImg.hidden = true;
      keyBtn.textContent = "Show Key Image";
    } else {
      keyBtn.hidden = true;
      keyImg.hidden = true;
    }

    var wrap = $("dsPtTableWrap");
    wrap.innerHTML = "";
    var tbl = document.createElement("table");
    tbl.className = "ds-pt-table";
    var thead = document.createElement("thead");
    var hr = document.createElement("tr");
    ["Q", "Yours", "Key", ""].forEach(function (h) {
      var th = document.createElement("th");
      th.textContent = h;
      hr.appendChild(th);
    });
    thead.appendChild(hr);
    tbl.appendChild(thead);

    var tb = document.createElement("tbody");
    (res.results || []).forEach(function (r) {
      var tr = document.createElement("tr");
      var tdQ = document.createElement("td");
      tdQ.className = "mono";
      tdQ.textContent = String(r.q);
      var tdU = document.createElement("td");
      tdU.textContent = r.user || "—";
      var tdE = document.createElement("td");
      tdE.textContent = r.expected || "(see key)";
      if (r.aiChecked) {
        var aiBadge = document.createElement("span");
        aiBadge.className = "ds-ai-tag";
        aiBadge.textContent = "AI";
        aiBadge.title = "Đáp án được bổ sung/kiểm tra bằng AI — bấm ✓/✗ để chỉnh tay nếu cần";
        tdE.appendChild(aiBadge);
      }
      var tdS = document.createElement("td");
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "ds-pt-toggle" + (r.gradable ? (r.ok ? " ok" : " bad") : "");
      btn.textContent = r.gradable ? (r.ok ? "✓" : "✗") : "Manual";
      btn.title = "Click to toggle Correct / Wrong";
      btn.addEventListener("click", function () {
        r.ok = r.gradable ? !r.ok : true;
        r.gradable = true;
        renderPartTestResult();
      });
      tdS.appendChild(btn);
      tr.appendChild(tdQ);
      tr.appendChild(tdU);
      tr.appendChild(tdE);
      tr.appendChild(tdS);
      tb.appendChild(tr);
    });
    tbl.appendChild(tb);
    wrap.appendChild(tbl);
  }

  function checkPartAnswers() {
    if (!state.track || !state.track.partTest) return;
    var btn = $("dsPtCheckBtn");
    btn.disabled = true;
    btn.textContent = "Checking…";
    api("POST", "/api/listening/tracks/" + encodeURIComponent(state.track.id) + "/grade-part", {
      answers: state.ptAnswers,
      logSession: true
    }).then(function (res) {
      state.ptResult = res;
      clearPtDraft(state.track.id);
      var prevPt = (state.partTestMap && state.partTestMap[state.track.id]) || null;
      state.partTestMap[state.track.id] = {
        attempts: prevPt ? (prevPt.attempts + 1) : 1,
        latestAccuracy: res.accuracy,
        bestAccuracy: prevPt ? Math.max(prevPt.bestAccuracy || 0, res.accuracy) : res.accuracy,
        latestNote: "Part " + res.part + ": " + res.correct + "/" + res.total,
        lastDate: Hub.todayISO()
      };
      renderPartTestResult();
      renderLibrary();
      loadSessions();
      toast("Part " + res.part + ": " + res.correct + "/" + res.total + " — đã lưu & đánh dấu hoàn thành!", 3500);
    }).catch(function (e) {
      toast(e.message, 4000);
    }).then(function () {
      btn.disabled = false;
      btn.textContent = "Check Part Answers";
    });
  }

  function renderMissedBanner() {
    var b = $("dsMissedBanner");
    if (!b) return;
    if (!state.ptLastMissed || !state.ptLastMissed.length) {
      b.hidden = true;
      return;
    }
    b.hidden = false;
    var parts = state.ptLastMissed.map(function (r) {
      return "Q" + r.q + " (" + (r.expected || "?") + ")";
    });
    b.textContent = "Missed in Part Test — listen closely for: " + parts.join(" · ");
  }

  function renderModeUI() {
    var isPT = state.mode === "part_test";
    var ptPane = $("dsPartTestPane");
    var practiceCard = $("dsPracticeCard");
    var sentCtrl = $("dsSentenceControls");
    var dictPane = $("dsDictationPane");
    var clozePane = $("dsClozePane");
    var shadowPane = $("dsShadowPane");

    if (isPT) {
      stopPlayback(true);
      stopRecording();
      ptPane.hidden = false;
      if (practiceCard) practiceCard.hidden = true;
      sentCtrl.hidden = true;
      dictPane.hidden = true;
      clozePane.hidden = true;
      shadowPane.hidden = true;
      $("dsFeedback").hidden = true;
      $("dsErrorTags").hidden = true;
      $("dsJumpStrip").hidden = true;
      document.querySelectorAll("[data-mode]").forEach(function (b) {
        b.classList.toggle("active", b.getAttribute("data-mode") === "part_test");
      });
      renderPartTestSheet();
      renderBottomNav();
      return;
    }

    pausePtAudio();
    ptPane.hidden = true;
    if (practiceCard) practiceCard.hidden = false;
    sentCtrl.hidden = false;
    $("dsErrorTags").hidden = false;
    $("dsJumpStrip").hidden = false;
    renderMissedBanner();

    var seg = currentSeg();
    dictPane.hidden = state.mode !== "dictation";
    clozePane.hidden = state.mode !== "cloze";
    shadowPane.hidden = state.mode !== "shadow";

    document.querySelectorAll("[data-mode]").forEach(function (b) {
      b.classList.toggle("active", b.getAttribute("data-mode") === state.mode);
    });
    if (!seg) return;

    $("dsSegCounter").textContent = "Sentence " + (state.pos + 1) + " of " + state.visibleSegs.length;
    $("dsSegTime").textContent = fmtTime(seg.start) + " – " + fmtTime(seg.end);
    $("dsMetaTag").hidden = !seg.isMeta;
    $("dsPrevBtn").disabled = state.pos === 0;
    $("dsNextBtn").disabled = state.pos >= state.visibleSegs.length - 1;
    $("dsFeedback").hidden = true;
    state.lastCheckPassed = false;
    state.revealed = false;
    state.hintCount = 0;
    state.clozeChecked = false;

    if (state.mode === "dictation") {
      $("dsInput").value = "";
      $("dsInput").focus();
    } else if (state.mode === "cloze") {
      renderCloze(seg);
    } else {
      renderShadow(seg);
    }
    renderErrorTags();
    renderJumpStrip();
    renderTrackStats();
    renderBottomNav();
  }

  function renderCloze(seg) {
    var box = $("dsClozeBox");
    box.innerHTML = "";
    var tokens = seg.text.trim().split(/\s+/).filter(Boolean);
    var maskSet = {};
    getClozeMask(seg).forEach(function (i) { maskSet[i] = true; });
    var firstInput = null;
    tokens.forEach(function (tok, idx) {
      if (maskSet[idx]) {
        var inp = document.createElement("input");
        inp.type = "text";
        inp.className = "ds-cloze-input";
        var cleanLen = Math.max(4, Math.min(18, tok.replace(/[^A-Za-z0-9]/g, "").length + 1));
        inp.style.width = cleanLen + "ch";
        inp.setAttribute("data-target", tok);
        inp.setAttribute("aria-label", "Missing word");
        inp.addEventListener("keydown", function (e) {
          if (e.key === "Enter") {
            e.preventDefault();
            if (state.clozeChecked && state.lastCheckPassed) goToPos(state.pos + 1, true);
            else checkCloze();
          } else if (e.ctrlKey && e.code === "Space") {
            e.preventDefault();
            playCurrent(false);
          }
        });
        box.appendChild(inp);
        if (!firstInput) firstInput = inp;
      } else {
        var sp = document.createElement("span");
        sp.className = "ds-cloze-word";
        sp.textContent = tok;
        sp.addEventListener("click", function () { openWordPopover(tok, sp); });
        box.appendChild(sp);
      }
    });
    if (firstInput) firstInput.focus();
  }

  function renderShadow(seg) {
    var box = $("dsShadowWords");
    box.innerHTML = "";
    var words = (seg.words && seg.words.length) ? seg.words : seg.text.trim().split(/\s+/).map(function (w) { return { w: w }; });
    words.forEach(function (w) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "ds-word";
      btn.textContent = w.w;
      btn.addEventListener("click", function () { openWordPopover(w.w, btn); });
      box.appendChild(btn);
    });
    var hasRec = !!state.recordings[seg.id];
    $("dsCompareBtn").disabled = !hasRec;
    $("dsRecBtn").textContent = "🎙 Record";
    $("dsShadowStatus").textContent = hasRec
      ? "Recording ready. Tap Compare to hear Native → Mine."
      : "Press Play to listen, then speak the sentence aloud (Echo Pause starts recording automatically).";
  }

  function checkDictation() {
    var seg = currentSeg();
    if (!seg) return;
    var typed = $("dsInput").value;
    if (!typed.trim()) {
      toast("Type what you hear first, or tap Hint / Reveal.");
      return;
    }
    var diff = alignDiff(typed, seg.text);
    $("dsFeedback").hidden = false;
    var scoreEl = $("dsFbScore");
    scoreEl.textContent = "Accuracy: " + diff.accuracy + "% (" + diff.okCount + "/" + diff.total + " exact)";
    scoreEl.className = diff.accuracy >= 90 ? "ds-score-ok" : (diff.accuracy >= 65 ? "ds-score-mid" : "ds-score-low");
    renderWordChips($("dsDiffChips"), diff.items);
    if (diff.accuracy >= 85) {
      state.lastCheckPassed = true;
      markSegmentDone(seg, diff.accuracy);
      $("dsFbHint").textContent = "Press Enter for next sentence →";
    } else {
      state.lastCheckPassed = false;
      $("dsFbHint").textContent = "Fix highlighted words and check again, or press Reveal.";
    }
  }

  function checkCloze() {
    var seg = currentSeg();
    if (!seg) return;
    var inputs = $("dsClozeBox").querySelectorAll(".ds-cloze-input");
    var ok = 0, warn = 0;
    inputs.forEach(function (inp) {
      var target = inp.getAttribute("data-target") || "";
      var res = compareWord(inp.value, target);
      inp.classList.remove("ok", "warn", "miss");
      inp.classList.add(res.status);
      if (res.status === "ok") ok++;
      else if (res.status === "warn") warn++;
      inp.title = res.status === "ok" ? "Correct!" : "Expected: " + target + (res.note ? " (" + res.note + ")" : "");
    });
    var total = inputs.length || 1;
    var acc = Math.round(((ok + warn * 0.6) / total) * 100);
    state.clozeChecked = true;
    $("dsFeedback").hidden = false;
    var scoreEl = $("dsFbScore");
    scoreEl.textContent = "Blanks: " + ok + "/" + total + " exact (" + acc + "%)";
    scoreEl.className = acc >= 90 ? "ds-score-ok" : (acc >= 65 ? "ds-score-mid" : "ds-score-low");
    renderWordChips($("dsDiffChips"), seg.text.trim().split(/\s+/).map(function (w) {
      return { target: w, status: "ok", note: "" };
    }));
    if (acc >= 80) {
      state.lastCheckPassed = true;
      markSegmentDone(seg, acc);
      $("dsFbHint").textContent = "Press Enter for next sentence →";
    } else {
      state.lastCheckPassed = false;
      $("dsFbHint").textContent = "Check the full transcript above, or retry blanks.";
    }
  }

  function giveHint() {
    var seg = currentSeg();
    if (!seg) return;
    var targetTokens = seg.text.trim().split(/\s+/).filter(Boolean);
    var typedTokens = $("dsInput").value.trim().split(/\s+/).filter(Boolean);
    var idx = 0;
    while (idx < targetTokens.length && idx < typedTokens.length) {
      if (compareWord(typedTokens[idx], targetTokens[idx]).status === "ok") idx++;
      else break;
    }
    if (idx >= targetTokens.length) {
      toast("Looks complete! Press Enter to check.");
      return;
    }
    var prefix = targetTokens.slice(0, idx + 1).join(" ");
    $("dsInput").value = prefix + " ";
    $("dsInput").focus();
    state.hintCount += 1;
  }

  function revealAnswer() {
    var seg = currentSeg();
    if (!seg) return;
    state.revealed = true;
    state.lastCheckPassed = true;
    $("dsFeedback").hidden = false;
    $("dsFbScore").textContent = "Answer revealed (click any word for dictionary + Anki)";
    $("dsFbScore").className = "muted";
    $("dsFbHint").textContent = "Press Enter for next sentence →";
    renderWordChips($("dsDiffChips"), seg.text.trim().split(/\s+/).map(function (w) {
      return { target: w, status: "ok", note: "" };
    }));
    markSegmentDone(seg, state.scores[seg.id] || 0);
  }

  function goToPos(nextPos, autoPlay) {
    if (!state.visibleSegs.length) return;
    stopPlayback(true);
    stopRecording();
    stopCompareAudio();
    closePopover();
    state.pos = Math.max(0, Math.min(nextPos, state.visibleSegs.length - 1));
    renderModeUI();
    scheduleSaveProgress();
    if (autoPlay) playCurrent(false);
  }

  function loadTrack(trackId, forcedMode) {
    stopPlayback(true);
    pausePtAudio();
    stopRecording();
    stopCompareAudio();
    closePopover();
    $("dsEmptyState").hidden = true;
    $("dsStage").hidden = false;
    $("dsStageTitle").textContent = "Loading…";
    api("GET", "/api/listening/tracks/" + encodeURIComponent(trackId)).then(function (data) {
      state.track = data;
      state.activeBook = data.book;
      state.activeTest = data.test;
      state.ptActiveQ = data.partTest ? data.partTest.qStart : null;
      state.completed = {};
      state.scores = {};
      state.errorTags = {};
      state.sessionDone = 0;
      state.sessionScores = [];
      state.recordings = {};
      state.ptResult = null;
      state.ptLastMissed = [];
      state.ptAnswers = loadPtDraft(trackId);
      var pr = data.progress;
      if (pr) {
        (pr.completed || []).forEach(function (id) { state.completed[id] = true; });
        state.errorTags = Object.assign({}, pr.errorTags || {});
      }
      var hasCompletedDict = !!(pr && pr.completed && pr.completed.length > 0);
      if (forcedMode) {
        state.mode = forcedMode;
      } else if (data.partTest && !hasCompletedDict) {
        state.mode = "part_test";
      } else if (pr && pr.mode) {
        state.mode = pr.mode;
      } else {
        state.mode = "dictation";
      }
      var ptAudio = $("dsPtAudio");
      if (ptAudio) {
        ptAudio.src = data.partTest ? data.audioUrl : "";
        if (data.partTest) ptAudio.load();
      }
      rebuildVisibleSegs(pr ? pr.lastSegIdx : undefined);
      var a = ensureAudio();
      state.audioReady = false;
      a.src = data.audioUrl;
      a.load();
      $("dsStageTitle").textContent = data.title;
      var ptDone = state.partTestMap && state.partTestMap[data.id];
      $("dsStageSub").textContent = (ptDone ? ("Part Test: ✓ " + formatPtScore(ptDone) + " · ") : "") +
        (data.topic ? data.topic + " · " : "") +
        fmtTime(data.duration) + " · " + data.practiceSegmentCount + " practice sentences" +
        (data.aiAudio ? " · AI-voiced from official script" : "");
      saveLastSelection();
      renderResume();
      renderLibrary();
      renderModeUI();
    }).catch(function (e) {
      toast("Could not load track: " + e.message, 4000);
    });
  }

  function loadCatalog() {
    return api("GET", "/api/listening/catalog").then(function (cat) {
      state.catalog = cat;
      state.partTestSet = {};
      state.partTestMap = cat.partTestMap || {};
      (cat.partTestTracks || []).forEach(function (tid) { state.partTestSet[tid] = true; });
      renderResume();
      renderLibrary();
      var params = new URLSearchParams(location.search);
      var reqTrack = params.get("track");
      var reqMode = params.get("mode");
      var validModes = ["part_test", "dictation", "cloze", "shadow"];
      if (reqTrack && /^cam\d{2}_t[1-4]_p[1-4]$/.test(reqTrack)) {
        loadTrack(reqTrack, validModes.indexOf(reqMode) >= 0 ? reqMode : null);
        return;
      }
      // Restore last-selected Cam/Test/Part/Mode from localStorage
      var saved = loadLastSelection();
      if (saved && saved.trackId) {
        var meta = findTrackMeta(saved.trackId);
        if (meta && !meta.part.missing) {
          var sm = validModes.indexOf(saved.mode) >= 0 ? saved.mode : null;
          loadTrack(saved.trackId, sm);
          return;
        }
      }
      // Fallback: server resumeTrack -> first available track of newest book
      if (cat.resumeTrack && cat.resumeTrack.trackId && findTrackMeta(cat.resumeTrack.trackId)) {
        loadTrack(cat.resumeTrack.trackId);
        return;
      }
      var books = (cat.books || []).slice().sort(function (a, b) { return b.book - a.book; });
      for (var i = 0; i < books.length; i++) {
        var first = firstAvailablePart(books[i]);
        if (first) {
          loadTrack(first.id);
          return;
        }
      }
    }).catch(function (e) {
      toast("Could not load catalog: " + e.message, 4000);
    });
  }

  function loadSessions() {
    return api("GET", "/api/listening/sessions").then(function (rows) {
      var host = $("dsHistory");
      var metaEl = $("dsHistoryMeta");
      host.innerHTML = "";
      if (metaEl) {
        metaEl.textContent = rows.length
          ? (rows.length + " logged · latest: " + (rows[0].title || rows[0].trackId) + " (" + rows[0].accuracy + "%)")
          : "0 logged";
      }
      if (!rows.length) {
        var p = document.createElement("p");
        p.className = "muted small";
        p.textContent = "No listening sessions logged yet.";
        host.appendChild(p);
        return;
      }
      rows.slice(0, 15).forEach(function (r) {
        var item = document.createElement("div");
        item.className = "ds-hist-item";
        var left = document.createElement("div");
        var b = document.createElement("b");
        b.textContent = r.title || r.trackId;
        left.appendChild(b);
        var meta = document.createElement("div");
        meta.className = "ds-hist-meta";
        var tagStr = Object.keys(r.errorTags || {}).map(function (k) { return k + ":" + r.errorTags[k]; }).join(", ");
        meta.textContent = Hub.dateLabel(r.date) + " · " + r.mode + " · " + r.segmentsDone + " sents · " +
          r.accuracy + "%" + (tagStr ? " · " + tagStr : "");
        left.appendChild(meta);
        item.appendChild(left);

        var del = document.createElement("button");
        del.type = "button";
        del.className = "btn small danger";
        del.textContent = "Delete";
        Hub.armed(del, "Confirm?", function () {
          api("DELETE", "/api/listening/sessions/" + r.id).then(loadSessions).catch(function (e) { toast(e.message); });
        });
        item.appendChild(del);
        host.appendChild(item);
      });
    }).catch(function () {});
  }

  function bindEvents() {
    $("dsPlayBtn").addEventListener("click", function () { playCurrent(true); });
    $("dsPrevBtn").addEventListener("click", function () { goToPos(state.pos - 1, true); });
    $("dsNextBtn").addEventListener("click", function () { goToPos(state.pos + 1, true); });
    $("dsSpeedSel").addEventListener("change", function (e) {
      state.speed = parseFloat(e.target.value) || 1.0;
      if (state.audio) state.audio.playbackRate = state.speed;
    });
    $("dsLoopChk").addEventListener("change", function (e) { state.loopOne = !!e.target.checked; });
    $("dsSkipMetaChk").addEventListener("change", function (e) {
      var seg = currentSeg();
      state.skipMeta = !!e.target.checked;
      rebuildVisibleSegs(seg ? seg.id : undefined);
      renderModeUI();
    });
    $("dsEchoChk").addEventListener("change", function (e) { state.echoMode = !!e.target.checked; });

    document.querySelectorAll("[data-mode]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        stopPlayback(true);
        stopRecording();
        state.mode = btn.getAttribute("data-mode");
        saveLastSelection();
        renderModeUI();
        scheduleSaveProgress();
      });
    });

    // Compact dropdown selectors (Cam / Test / Part)
    $("dsBookSel").addEventListener("change", function () {
      var bnum = parseInt($("dsBookSel").value, 10);
      if (isNaN(bnum)) return;
      state.activeBook = bnum;
      var books = (state.catalog && state.catalog.books) || [];
      var bObj = books.find(function (b) { return b.book === bnum; });
      var first = firstAvailablePart(bObj);
      if (first) {
        loadTrack(first.id, state.mode);
      } else {
        saveLastSelection();
        renderLibrary();
      }
    });
    $("dsTestSel").addEventListener("change", function () {
      var tnum = parseInt($("dsTestSel").value, 10);
      if (isNaN(tnum)) return;
      state.activeTest = tnum;
      var books = (state.catalog && state.catalog.books) || [];
      var bObj = books.find(function (b) { return b.book === state.activeBook; });
      var first = firstAvailablePart(bObj, tnum);
      if (first) {
        loadTrack(first.id, state.mode);
      } else {
        renderLibrary();
      }
    });
    $("dsPartSel").addEventListener("change", function () {
      var tid = $("dsPartSel").value;
      if (tid) loadTrack(tid, state.mode);
    });

    // CD-IELTS Bottom Navigator actions
    $("dsFlagBtn").addEventListener("click", function () {
      if (!state.track || !state.track.partTest || !state.ptActiveQ || !window.CD) return;
      CD.toggleFlag(state.track.id, state.ptActiveQ);
      renderBottomNav();
    });
    $("dsBotPrev").addEventListener("click", function () {
      if (state.mode === "part_test" && state.track && state.track.partTest) {
        var pt = state.track.partTest;
        if (state.ptActiveQ > pt.qStart) focusPtQuestion(state.ptActiveQ - 1);
      } else {
        goToPos(state.pos - 1, true);
      }
    });
    $("dsBotNext").addEventListener("click", function () {
      if (state.mode === "part_test" && state.track && state.track.partTest) {
        var pt = state.track.partTest;
        if (state.ptActiveQ < pt.qEnd) focusPtQuestion(state.ptActiveQ + 1);
      } else {
        goToPos(state.pos + 1, true);
      }
    });

    $("dsClozeLevel").addEventListener("change", function (e) {
      state.clozeLevel = e.target.value;
      var seg = currentSeg();
      if (seg) renderCloze(seg);
    });

    $("dsCheckBtn").addEventListener("click", checkDictation);
    $("dsHintBtn").addEventListener("click", giveHint);
    $("dsRevealBtn").addEventListener("click", revealAnswer);
    $("dsCheckClozeBtn").addEventListener("click", checkCloze);
    $("dsRevealClozeBtn").addEventListener("click", revealAnswer);
    $("dsRecBtn").addEventListener("click", startRecording);
    $("dsCompareBtn").addEventListener("click", compareNativeAndMine);
    $("dsShadowDoneBtn").addEventListener("click", function () {
      var seg = currentSeg();
      if (seg) {
        markSegmentDone(seg, 100);
        toast("Marked sentence done!");
        if (state.pos < state.visibleSegs.length - 1) goToPos(state.pos + 1, false);
      }
    });
    $("dsLogBtn").addEventListener("click", logSession);

    $("dsPtCheckBtn").addEventListener("click", checkPartAnswers);
    $("dsPtResetBtn").addEventListener("click", function () {
      if (!state.track) return;
      state.ptAnswers = {};
      state.ptResult = null;
      clearPtDraft(state.track.id);
      renderPartTestSheet();
    });
    $("dsPtSpeed").addEventListener("change", function (e) {
      var a = $("dsPtAudio");
      if (a) a.playbackRate = Number(e.target.value || 1);
    });
    $("dsPtZoom").addEventListener("change", renderPartTestPages);
    $("dsPtKeyBtn").addEventListener("click", function () {
      var img = $("dsPtKeyImg");
      img.hidden = !img.hidden;
      $("dsPtKeyBtn").textContent = img.hidden ? "Show Key Image" : "Hide Key Image";
    });
    $("dsPtJumpDictBtn").addEventListener("click", function () {
      state.mode = "dictation";
      state.pos = 0;
      renderModeUI();
    });
    $("dsPtToDictBtn").addEventListener("click", function () {
      pausePtAudio();
      state.mode = "dictation";
      state.pos = 0;
      renderModeUI();
      $("dsStage").scrollIntoView({ behavior: "smooth", block: "start" });
    });

    $("dsInput").addEventListener("keydown", function (e) {
      if (e.key === "Tab") {
        e.preventDefault();
        playCurrent(false);
      } else if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        if (state.lastCheckPassed) goToPos(state.pos + 1, true);
        else checkDictation();
      } else if (e.ctrlKey && e.key.toLowerCase() === "h") {
        e.preventDefault();
        giveHint();
      } else if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === "s") {
        e.preventDefault();
        revealAnswer();
      }
    });

    document.addEventListener("keydown", function (e) {
      if (!state.track) return;
      if (e.altKey && e.key === "ArrowLeft") {
        e.preventDefault();
        goToPos(state.pos - 1, true);
      } else if (e.altKey && e.key === "ArrowRight") {
        e.preventDefault();
        goToPos(state.pos + 1, true);
      }
    });

    $("dsPopClose").addEventListener("click", closePopover);
    $("dsPopSave").addEventListener("click", savePopoverToAnki);
    document.addEventListener("click", function (e) {
      var pop = $("dsPop");
      if (!pop.hidden && !pop.contains(e.target) && !e.target.closest(".ds-word, .ds-cloze-word")) {
        closePopover();
      }
    });
  }

  function init() {
    Hub.setupTheme();
    bindEvents();
    var speedSel = $("dsSpeedSel");
    SPEEDS.forEach(function (sp) {
      var opt = document.createElement("option");
      opt.value = String(sp);
      opt.textContent = sp + "×";
      if (sp === 1.0) opt.selected = true;
      speedSel.appendChild(opt);
    });
    if (window.CD) {
      CD.initSplitter($("dsPtSplit"), $("dsPtDivider"), "ielts-hub-split-listening");
      CD.initFontScale($("dsFontDec"), $("dsFontInc"), $("dsFontReset"), $("dsRoot"), "ielts-hub-font-listening");
    }
    loadCatalog();
    loadSessions();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
