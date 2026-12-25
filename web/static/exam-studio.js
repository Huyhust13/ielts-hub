/* IELTS Hub — CD-IELTS Mock Exam Center
 * Zero-build vanilla JS, safe DOM rendering (no raw HTML injection of user/AI data).
 */
(function () {
  "use strict";

  var DRAFT_KEY_PREFIX = "ielts-hub-exam-draft-";
  var TARGETS = { listening: 6.5, reading: 7.0, writing: 6.0, speaking: 6.0 };

  var state = {
    overview: null,
    catalogs: { listening: [], reading: [], writing: [], speaking: [] },
    histFilter: "",
    // Active exam
    activeSkill: null,
    strictMode: true,
    testData: null,
    startedAt: 0,
    timerId: null,
    secondsLeft: 0,
    submitting: false,
    // Listening
    lAudio: null,
    lPartIdx: 0,
    lViewPart: 1,
    lInFinalCheck: false,
    lAnswers: {},
    // Reading
    rViewPart: 1,
    rMode: "text",
    rAnswers: {},
    rLastInput: null,
    // Writing
    wActiveTask: 1,
    wDraft1: "",
    wDraft2: "",
    // Speaking
    spHideText: false,
    spQueue: [],       // [{part, question, cue, bullets}]
    spIdx: 0,
    spPhase: "idle",   // part1 | part2_prep | part2_speak | part3 | grading
    spTurns: [],       // [{part, question, transcript, fluency}]
    spPendingPromises: [],
    spMediaRec: null,
    spRecStream: null,
    spRecChunks: [],
    spRecStartedAt: 0,
    spTurnTimerId: null,
    spTurnSec: 0,
    spPrepTimerId: null,
    spTtsAudio: null,
    spBusy: false
  };

  function $(id) { return document.getElementById(id); }
  function api(m, u, b) { return window.Hub.api(m, u, b); }
  function toast(msg, ms) { if (window.Hub && Hub.toast) Hub.toast(msg, ms); }

  function fmtMMSS(sec) {
    var s = Math.max(0, Math.floor(sec || 0));
    var m = Math.floor(s / 60);
    var r = s % 60;
    return (m < 10 ? "0" : "") + m + ":" + (r < 10 ? "0" : "") + r;
  }

  function countWords(txt) {
    var m = String(txt || "").trim().match(/[A-Za-z0-9'-]+/g);
    return m ? m.length : 0;
  }

  function makeEl(tag, cls, text) {
    var el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  function skillBadgeClass(sk) {
    if (sk === "listening") return "ex-badge ex-b-listen";
    if (sk === "reading") return "ex-badge ex-b-read";
    if (sk === "writing") return "ex-badge ex-b-write";
    if (sk === "speaking") return "ex-badge ex-b-speak";
    return "ex-badge";
  }

  function playBeep() {
    try {
      var Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      var ctx = new Ctx();
      var osc = ctx.createOscillator();
      var gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.value = 880;
      gain.gain.value = 0.2;
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      setTimeout(function () { osc.stop(); ctx.close(); }, 350);
    } catch (e) {}
  }

  function showScreen(name) {
    $("exLobby").hidden = name !== "lobby";
    $("exRunner").hidden = name !== "runner";
    $("exReview").hidden = name !== "review";
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  // ---- LOBBY & OVERVIEW --------------------------------------------------------

  function renderReadiness(r) {
    var ov = r && r.estimatedOverall !== null && r.estimatedOverall !== undefined ? r.estimatedOverall.toFixed(1) : "—";
    $("exOverallVal").textContent = ov;
    var done = (r && r.skillsCompleted) || 0;
    if (done === 4) {
      $("exOverallSub").textContent = r.overallReady ? "Target 6.5 reached!" : "Aim: 6.5 overall";
    } else {
      $("exOverallSub").textContent = done + "/4 skills tested";
    }
    var strip = $("exSkillStrip");
    strip.innerHTML = "";
    ["listening", "reading", "writing", "speaking"].forEach(function (sk) {
      var s = (r && r.skills && r.skills[sk]) || { latestBand: null, target: TARGETS[sk], attemptCount: 0 };
      var tile = makeEl("div", "ex-sk-tile" + (s.ready ? " ready" : ""));
      tile.appendChild(makeEl("div", "nm", sk));
      tile.appendChild(makeEl("div", "val", s.latestBand !== null && s.latestBand !== undefined ? s.latestBand.toFixed(1) : "—"));
      var meta = "Target " + Number(s.target).toFixed(1);
      if (s.delta !== null && s.delta !== undefined) {
        meta += " (" + (s.delta >= 0 ? "+" : "") + s.delta.toFixed(1) + ")";
      } else {
        meta += " · " + (s.attemptCount || 0) + " tries";
      }
      tile.appendChild(makeEl("div", "meta", meta));
      strip.appendChild(tile);
    });
  }

  function renderAttempts(rows) {
    var host = $("exHistWrap");
    host.innerHTML = "";
    if (!rows || !rows.length) {
      host.appendChild(makeEl("p", "muted small", "No mock exam attempts yet. Pick any skill above to start."));
      return;
    }
    var table = makeEl("table", "ex-table");
    var thead = document.createElement("thead");
    var hr = document.createElement("tr");
    ["Date", "Skill", "Test", "Score", "Band", "Time", ""].forEach(function (h) {
      hr.appendChild(makeEl("th", "", h));
    });
    thead.appendChild(hr);
    table.appendChild(thead);

    var tbody = document.createElement("tbody");
    rows.forEach(function (a) {
      var tr = document.createElement("tr");
      tr.appendChild(makeEl("td", "mono small", a.date));
      var tdSk = document.createElement("td");
      tdSk.appendChild(makeEl("span", skillBadgeClass(a.skill), a.skill));
      tr.appendChild(tdSk);
      tr.appendChild(makeEl("td", "", a.title));
      var rawTxt = "—";
      if (a.skill === "listening" || a.skill === "reading") {
        if (a.rawScore !== null && a.maxScore) rawTxt = Math.round(a.rawScore) + "/" + Math.round(a.maxScore);
      } else if (a.skill === "writing" && a.subscores) {
        rawTxt = (a.subscores.task1Words || 0) + "+" + (a.subscores.task2Words || 0) + "w";
      } else if (a.skill === "speaking" && a.rawScore) {
        rawTxt = Math.round(a.rawScore) + " wpm";
      }
      tr.appendChild(makeEl("td", "mono small", rawTxt));
      tr.appendChild(makeEl("td", "mono", a.bandScore !== null && a.bandScore !== undefined ? a.bandScore.toFixed(1) : "—"));
      tr.appendChild(makeEl("td", "mono small", fmtMMSS(a.durationSec || 0)));

      var tdAct = document.createElement("td");
      tdAct.style.whiteSpace = "nowrap";
      var btnView = makeEl("button", "btn small", "Report");
      btnView.type = "button";
      btnView.addEventListener("click", function () { openSavedAttempt(a.id); });
      var btnDel = makeEl("button", "btn small danger", "Del");
      btnDel.type = "button";
      btnDel.style.marginLeft = "6px";
      Hub.armed(btnDel, "Sure?", function () {
        api("DELETE", "/api/exam/attempts/" + a.id).then(loadOverview).catch(function (e) { toast(e.message); });
      });
      tdAct.appendChild(btnView);
      tdAct.appendChild(btnDel);
      tr.appendChild(tdAct);
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    host.appendChild(table);
  }

  function fillSelect(selId, items, emptyMsg) {
    var sel = $(selId);
    sel.innerHTML = "";
    if (!items.length) {
      var o = makeEl("option", "", emptyMsg);
      o.value = "";
      sel.appendChild(o);
      return;
    }
    items.forEach(function (it) {
      var o = document.createElement("option");
      o.value = it.id;
      o.textContent = it.label;
      if (it.disabled) o.disabled = true;
      sel.appendChild(o);
    });
  }

  function loadCatalogs() {
    var pL = api("GET", "/api/exam/listening/catalog").then(function (cat) {
      var withKeys = [];
      var noKeys = [];
      (cat.books || []).slice().reverse().forEach(function (b) {
        (b.tests || []).forEach(function (t) {
          var keyLabel = t.answerCount > 0 ? " (" + t.answerCount + "/40 keys" + (t.aiKeyCount > 0 ? ", " + t.aiKeyCount + " AI" : "") + ")" : " [No key — manual check]";
          var aiAud = (t.aiAudioParts && t.aiAudioParts.length) ? " [P" + t.aiAudioParts.join("/") + " AI voice]" : "";
          var label = t.title + (t.audioComplete ? "" : " [Audio missing]") + aiAud + keyLabel;
          var entry = { id: t.id, label: label, disabled: !t.audioComplete };
          if (t.answerCount > 0) withKeys.push(entry);
          else noKeys.push(entry);
        });
      });
      var items = withKeys.concat(noKeys);
      state.catalogs.listening = items;
      fillSelect("exListenSel", items, "No Listening exam packs extracted yet");
      $("exStartListenBtn").disabled = !items.some(function (x) { return !x.disabled; });
    }).catch(function () {});

    var pR = api("GET", "/api/exam/reading/catalog").then(function (cat) {
      var items = [];
      (cat.books || []).slice().reverse().forEach(function (b) {
        (b.tests || []).forEach(function (t) {
          items.push({ id: t.id, label: t.title + " (" + (t.answerCount || 0) + "/40 keys)" });
        });
      });
      state.catalogs.reading = items;
      fillSelect("exReadSel", items, "No Reading tests found");
      $("exStartReadBtn").disabled = !items.length;
    }).catch(function () {});

    var pW = api("GET", "/api/exam/writing/catalog").then(function (res) {
      var tests = res.tests || [];
      state.catalogs.writing = tests;
      fillSelect("exWriteSel", tests.map(function (t) {
        return { id: t.id, label: t.title + (t.hasChart ? " [Chart]" : "") };
      }), "No Writing mock pairs found");
      $("exStartWriteBtn").disabled = !tests.length;
    }).catch(function () {});

    var pS = api("GET", "/api/exam/speaking/catalog").then(function (res) {
      var tests = res.tests || [];
      state.catalogs.speaking = tests;
      fillSelect("exSpeakSel", tests.map(function (t) {
        return { id: t.id, label: t.title + " (" + t.source + ")" };
      }), "No Speaking mock sets found");
      $("exStartSpeakBtn").disabled = !tests.length;
    }).catch(function () {});

    return Promise.all([pL, pR, pW, pS]);
  }

  function loadAttemptsOnly() {
    var url = "/api/exam/attempts" + (state.histFilter ? "?skill=" + encodeURIComponent(state.histFilter) : "");
    return api("GET", url).then(renderAttempts).catch(function () {});
  }

  function loadOverview() {
    return api("GET", "/api/exam/overview").then(function (ov) {
      state.overview = ov;
      renderReadiness(ov.readiness);
      if (state.histFilter) return loadAttemptsOnly();
      renderAttempts(ov.recentAttempts || []);
    }).catch(function (e) { toast(e.message); });
  }

  // ---- SHARED RUNNER CLEANUP & TIMER -------------------------------------------

  function stopAllTimersAndMedia() {
    if (state.timerId) { clearInterval(state.timerId); state.timerId = null; }
    if (state.spTurnTimerId) { clearInterval(state.spTurnTimerId); state.spTurnTimerId = null; }
    if (state.spPrepTimerId) { clearInterval(state.spPrepTimerId); state.spPrepTimerId = null; }
    if (state.lAudio) { try { state.lAudio.pause(); state.lAudio.src = ""; } catch (e) {} }
    if (state.spTtsAudio) { try { state.spTtsAudio.pause(); } catch (e) {} }
    if (window.speechSynthesis) { try { speechSynthesis.cancel(); } catch (e) {} }
    stopSpeakingRecorderOnly();
  }

  function startCountdown(seconds, onExpire) {
    if (state.timerId) clearInterval(state.timerId);
    state.secondsLeft = Math.max(0, Math.floor(seconds));
    updateClockUI();
    state.timerId = setInterval(function () {
      state.secondsLeft -= 1;
      updateClockUI();
      if (state.secondsLeft <= 0) {
        clearInterval(state.timerId);
        state.timerId = null;
        if (onExpire) onExpire();
      }
    }, 1000);
  }

  function updateClockUI() {
    var el = $("exRunClock");
    el.textContent = fmtMMSS(state.secondsLeft);
    el.className = "ex-clock mono";
    if (state.secondsLeft > 0 && state.secondsLeft <= 300) el.classList.add("danger");
    else if (state.secondsLeft > 0 && state.secondsLeft <= 600) el.classList.add("warn");
  }

  function showRoom(skill, title) {
    state.activeSkill = skill;
    state.startedAt = Date.now();
    state.submitting = false;
    $("exRunSkill").className = skillBadgeClass(skill);
    $("exRunSkill").textContent = skill;
    $("exRunTitle").textContent = title;
    $("exRunStatus").textContent = state.strictMode ? "Strict Mode" : "Relaxed Mode";
    $("exRoomListen").hidden = skill !== "listening";
    $("exRoomRead").hidden = skill !== "reading";
    $("exRoomWrite").hidden = skill !== "writing";
    $("exRoomSpeak").hidden = skill !== "speaking";
    $("exSubmitBtn").hidden = skill === "speaking";
    $("exSubmitBtn").disabled = false;
    $("exSubmitBtn").textContent = "Submit Exam";
    showScreen("runner");
  }

  function elapsedSec() {
    return Math.max(0, Math.floor((Date.now() - state.startedAt) / 1000));
  }

  // ---- SHARED Q1-40 ANSWER SHEET -----------------------------------------------

  function lrDraftKey(skill, testId) {
    return DRAFT_KEY_PREFIX + skill + "-" + testId;
  }

  function saveLRDraft(skill, testId, obj) {
    try { localStorage.setItem(lrDraftKey(skill, testId), JSON.stringify(obj)); } catch (e) {}
  }

  function loadLRDraft(skill, testId) {
    try {
      var raw = JSON.parse(localStorage.getItem(lrDraftKey(skill, testId)) || "null");
      return (raw && typeof raw === "object") ? raw : {};
    } catch (e) { return {}; }
  }

  function clearLRDraft(skill, testId) {
    try { localStorage.removeItem(lrDraftKey(skill, testId)); } catch (e) {}
  }

  function buildAnswerSheet(sheetId, navId, countId, answersObj, showTF, onChange) {
    var sheet = $(sheetId);
    var nav = $(navId);
    sheet.innerHTML = "";
    nav.innerHTML = "";

    function refreshCount() {
      var done = 0;
      for (var q = 1; q <= 40; q++) {
        var val = String(answersObj[String(q)] || "").trim();
        var dot = nav.querySelector('[data-q="' + q + '"]');
        if (val) {
          done++;
          if (dot) dot.classList.add("done");
        } else if (dot) {
          dot.classList.remove("done");
        }
      }
      $(countId).textContent = done + " / 40 answered";
    }

    if (showTF) {
      var tfBar = makeEl("div", "ex-quick-tf");
      tfBar.style.gridColumn = "1 / -1";
      ["TRUE", "FALSE", "NOT GIVEN", "YES", "NO"].forEach(function (lbl) {
        var b = makeEl("button", "", lbl);
        b.type = "button";
        b.addEventListener("click", function () {
          if (!state.rLastInput) return;
          state.rLastInput.value = lbl;
          var qk = state.rLastInput.getAttribute("data-q");
          answersObj[qk] = lbl;
          refreshCount();
          if (onChange) onChange();
        });
        tfBar.appendChild(b);
      });
      sheet.appendChild(tfBar);
    }

    for (var q = 1; q <= 40; q++) {
      (function (qn) {
        var row = makeEl("div", "ex-qrow");
        row.setAttribute("data-qrow", String(qn));
        row.appendChild(makeEl("span", "ex-qnum", qn + "."));
        var inp = makeEl("input", "ex-qinp");
        inp.type = "text";
        inp.setAttribute("data-q", String(qn));
        inp.setAttribute("autocomplete", "off");
        inp.setAttribute("spellcheck", "false");
        inp.value = answersObj[String(qn)] || "";
        inp.addEventListener("focus", function () {
          if (showTF) state.rLastInput = inp;
        });
        inp.addEventListener("input", function () {
          answersObj[String(qn)] = inp.value;
          refreshCount();
          if (onChange) onChange();
        });
        row.appendChild(inp);
        sheet.appendChild(row);

        var dot = makeEl("button", "ex-qdot", String(qn));
        dot.type = "button";
        dot.setAttribute("data-q", String(qn));
        dot.addEventListener("click", function () {
          inp.focus();
          inp.scrollIntoView({ behavior: "smooth", block: "center" });
        });
        nav.appendChild(dot);
      })(q);
    }
    refreshCount();
  }

  // ---- LISTENING MOCK ROOM -----------------------------------------------------

  function startListeningMock() {
    var tid = $("exListenSel").value;
    if (!tid) return;
    state.strictMode = $("exListenStrict").checked;
    api("GET", "/api/exam/listening/test/" + encodeURIComponent(tid)).then(function (test) {
      if (!test.audioComplete) {
        toast("This test is missing audio files.", 4000);
        return;
      }
      state.testData = test;
      state.lAnswers = loadLRDraft("listening", test.id);
      state.lPartIdx = 0;
      state.lViewPart = 1;
      state.lInFinalCheck = false;
      showRoom("listening", test.title);
      $("exRunClock").textContent = "LIVE";
      $("exRunClock").className = "ex-clock mono";

      // Tabs for Part 1-4 question pages
      var tabs = $("exLPartTabs");
      tabs.innerHTML = "";
      test.parts.forEach(function (p) {
        var b = makeEl("button", "ex-pill" + (p.part === 1 ? " active" : ""), "Part " + p.part + " (Q" + p.qStart + "–" + p.qEnd + ")");
        b.type = "button";
        b.setAttribute("data-p", String(p.part));
        b.addEventListener("click", function () { renderListeningPartPages(p.part); });
        tabs.appendChild(b);
      });
      buildAnswerSheet("exLSheet", "exLQNav", "exLCount", state.lAnswers, false, function () {
        saveLRDraft("listening", test.id, state.lAnswers);
      });
      renderListeningPartPages(1);
      startListeningAudioPart(0);
    }).catch(function (e) { toast(e.message, 4000); });
  }

  function renderListeningPartPages(partNum) {
    state.lViewPart = partNum;
    document.querySelectorAll("#exLPartTabs .ex-pill").forEach(function (b) {
      b.classList.toggle("active", b.getAttribute("data-p") === String(partNum));
    });
    var host = $("exLPages");
    host.innerHTML = "";
    var p = (state.testData.parts || []).filter(function (x) { return x.part === partNum; })[0];
    if (!p) return;
    var zoom = Number($("exLZoom").value || 100);
    (p.pages || []).forEach(function (url) {
      var img = document.createElement("img");
      img.src = url;
      img.alt = "Listening Part " + partNum;
      img.style.width = zoom + "%";
      host.appendChild(img);
    });
    // Highlight & auto-scroll Q1-40 answer sheet to the active Part range
    var qStart = (partNum - 1) * 10 + 1;
    var qEnd = partNum * 10;
    var rows = document.querySelectorAll("#exLSheet [data-qrow]");
    rows.forEach(function (r) {
      var qn = Number(r.getAttribute("data-qrow"));
      r.classList.toggle("active-part", qn >= qStart && qn <= qEnd);
    });
    var firstRow = document.querySelector('#exLSheet [data-qrow="' + qStart + '"]');
    if (firstRow) firstRow.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function ensureListeningAudio() {
    if (!state.lAudio) {
      state.lAudio = new Audio();
      state.lAudio.preload = "auto";
      state.lAudio.addEventListener("timeupdate", function () {
        if (!state.lAudio.duration) return;
        var pct = Math.min(100, (state.lAudio.currentTime / state.lAudio.duration) * 100);
        $("exLAudioFill").style.width = pct.toFixed(1) + "%";
        $("exLAudioTime").textContent = fmtMMSS(state.lAudio.currentTime) + " / " + fmtMMSS(state.lAudio.duration);
      });
      state.lAudio.addEventListener("ended", function () {
        if (state.activeSkill !== "listening") return;
        if (state.lPartIdx < 3) {
          startListeningAudioPart(state.lPartIdx + 1);
        } else {
          // Enter 2-minute CD-IELTS final check countdown
          state.lInFinalCheck = true;
          $("exLPartLabel").textContent = "Final Check (2:00)";
          $("exLAudioFill").style.width = "100%";
          $("exLAudioBtn").hidden = true;
          $("exRunStatus").textContent = "Final Check";
          toast("Audio finished — 2 minutes to check your answers!", 4500);
          startCountdown(120, function () { submitListeningMock(true); });
        }
      });
    }
    state.lAudio.volume = Number($("exLVol").value || 1);
    return state.lAudio;
  }

  function startListeningAudioPart(idx) {
    state.lPartIdx = idx;
    var p = state.testData.parts[idx];
    if (!p) return;
    $("exLPartLabel").textContent = "Part " + p.part + " of 4";
    $("exLAudioFill").style.width = "0%";
    $("exLAudioTime").textContent = "0:00 / 0:00";
    renderListeningPartPages(p.part);
    var a = ensureListeningAudio();
    a.src = p.audioUrl;
    var playProm = a.play();
    if (playProm && playProm.then) {
      playProm.then(function () {
        $("exLAudioBtn").hidden = state.strictMode;
        if (!state.strictMode) $("exLAudioBtn").textContent = "⏸ Pause";
      }).catch(function () {
        $("exLAudioBtn").hidden = false;
        $("exLAudioBtn").textContent = "▶ Play Part " + p.part;
        toast("Click Play to start Part " + p.part + " audio.", 4000);
      });
    }
  }

  function submitListeningMock(auto) {
    if (state.submitting) return;
    if (!auto && !window.confirm("Submit your Listening Mock Exam now?")) return;
    state.submitting = true;
    stopAllTimersAndMedia();
    $("exSubmitBtn").disabled = true;
    $("exSubmitBtn").textContent = "Grading…";
    api("POST", "/api/exam/listening/grade", {
      testId: state.testData.id,
      answers: state.lAnswers,
      strictMode: state.strictMode,
      durationSec: elapsedSec()
    }).then(function (res) {
      clearLRDraft("listening", state.testData.id);
      renderReview(res, {
        id: res.attemptId, skill: "listening", title: res.title, bandScore: res.band,
        rawScore: res.correct, maxScore: res.total, durationSec: elapsedSec(),
        subscores: { partScores: res.partScores }, feedback: res
      });
      state.activeSkill = null;
      loadOverview();
    }).catch(function (e) {
      state.submitting = false;
      $("exSubmitBtn").disabled = false;
      $("exSubmitBtn").textContent = "Submit Exam";
      toast(e.message, 5000);
    });
  }

  // ---- READING MOCK ROOM -------------------------------------------------------

  function startReadingMock() {
    var tid = $("exReadSel").value;
    if (!tid) return;
    state.strictMode = $("exReadStrict").checked;
    api("GET", "/api/exam/reading/test/" + encodeURIComponent(tid)).then(function (test) {
      state.testData = test;
      state.rAnswers = loadLRDraft("reading", test.id);
      state.rLastInput = null;
      showRoom("reading", test.title);

      var tabs = $("exRPartTabs");
      tabs.innerHTML = "";
      test.passages.forEach(function (p) {
        var b = makeEl("button", "ex-pill" + (p.part === 1 ? " active" : ""), "P" + p.part + " (Q" + p.qStart + "–" + p.qEnd + ")");
        b.type = "button";
        b.setAttribute("data-p", String(p.part));
        b.addEventListener("click", function () { renderReadingPassage(p.part); });
        tabs.appendChild(b);
      });
      var first = test.passages[0];
      state.rMode = first && first.hasText ? "text" : "pdf";
      renderReadingPassage(1);
      buildAnswerSheet("exRSheet", "exRQNav", "exRCount", state.rAnswers, true, function () {
        saveLRDraft("reading", test.id, state.rAnswers);
      });
      startCountdown(60 * 60, function () { submitReadingMock(true); });
    }).catch(function (e) { toast(e.message, 4000); });
  }

  function renderReadingPassage(partNum) {
    state.rViewPart = partNum;
    document.querySelectorAll("#exRPartTabs .ex-pill").forEach(function (b) {
      b.classList.toggle("active", b.getAttribute("data-p") === String(partNum));
    });
    var p = (state.testData.passages || []).filter(function (x) { return x.part === partNum; })[0];
    if (!p) return;
    if (!p.hasText && state.rMode === "text") state.rMode = "pdf";
    $("exRModeText").classList.toggle("active", state.rMode === "text");
    $("exRModePdf").classList.toggle("active", state.rMode === "pdf");
    $("exRModeText").disabled = !p.hasText;
    $("exRHlBtn").hidden = state.rMode !== "text";
    $("exRZoom").hidden = state.rMode !== "pdf";
    $("exRText").hidden = state.rMode !== "text";
    $("exRPages").hidden = state.rMode !== "pdf";

    if (state.rMode === "text") {
      var box = $("exRText");
      box.innerHTML = "";
      box.appendChild(makeEl("h3", "", p.title));
      box.appendChild(makeEl("div", "", p.passageText || ""));
      if (p.questionsText) {
        var hr = document.createElement("hr");
        hr.style.margin = "16px 0";
        box.appendChild(hr);
        box.appendChild(makeEl("div", "", p.questionsText));
      }
    } else {
      var pages = $("exRPages");
      pages.innerHTML = "";
      var zoom = Number($("exRZoom").value || 100);
      (p.pages || []).forEach(function (url) {
        var img = document.createElement("img");
        img.src = url;
        img.alt = "Reading Passage " + partNum;
        img.style.width = zoom + "%";
        pages.appendChild(img);
      });
    }
  }

  function highlightReadingSelection() {
    var sel = window.getSelection();
    if (!sel || sel.isCollapsed || !sel.rangeCount) {
      toast("Select text in the passage first.", 2200);
      return;
    }
    var range = sel.getRangeAt(0);
    if (!$("exRText").contains(range.commonAncestorContainer)) return;
    try {
      var mark = document.createElement("mark");
      mark.className = "ex-hl";
      range.surroundContents(mark);
      sel.removeAllRanges();
    } catch (e) {
      toast("Select text within a single paragraph to highlight.", 2500);
    }
  }

  function submitReadingMock(auto) {
    if (state.submitting) return;
    if (!auto && !window.confirm("Submit your Reading Mock Exam now?")) return;
    state.submitting = true;
    stopAllTimersAndMedia();
    $("exSubmitBtn").disabled = true;
    $("exSubmitBtn").textContent = "Grading…";
    api("POST", "/api/exam/reading/grade", {
      testId: state.testData.id,
      answers: state.rAnswers,
      strictMode: state.strictMode,
      durationSec: elapsedSec()
    }).then(function (res) {
      clearLRDraft("reading", state.testData.id);
      renderReview(res, {
        id: res.attemptId, skill: "reading", title: res.title, bandScore: res.band,
        rawScore: res.correct, maxScore: res.total, durationSec: elapsedSec(),
        subscores: { passageScores: res.passageScores }, feedback: res
      });
      state.activeSkill = null;
      loadOverview();
    }).catch(function (e) {
      state.submitting = false;
      $("exSubmitBtn").disabled = false;
      $("exSubmitBtn").textContent = "Submit Exam";
      toast(e.message, 5000);
    });
  }

  // ---- WRITING MOCK ROOM -------------------------------------------------------

  function writingDraftKey() {
    return DRAFT_KEY_PREFIX + (state.testData ? state.testData.id : "tmp");
  }

  function saveWritingDraft() {
    try {
      localStorage.setItem(writingDraftKey(), JSON.stringify({ t1: state.wDraft1, t2: state.wDraft2 }));
    } catch (e) {}
  }

  function clearWritingDraft() {
    try { localStorage.removeItem(writingDraftKey()); } catch (e) {}
  }

  function updateWritingCounts() {
    var w1 = countWords(state.wDraft1);
    var w2 = countWords(state.wDraft2);
    $("exWWc1").textContent = w1 + "w";
    $("exWWc2").textContent = w2 + "w";
    var cur = state.wActiveTask === 1 ? w1 : w2;
    var minW = state.wActiveTask === 1 ? 150 : 250;
    $("exWLiveCount").textContent = cur + " / " + minW + " words";
    $("exWLiveCount").style.color = cur >= minW ? "var(--success)" : "var(--muted)";
  }

  function switchWritingTask(num) {
    if (state.wActiveTask === 1) state.wDraft1 = $("exWEditor").value;
    else state.wDraft2 = $("exWEditor").value;
    state.wActiveTask = num;
    $("exWTab1").classList.toggle("active", num === 1);
    $("exWTab2").classList.toggle("active", num === 2);
    var taskObj = num === 1 ? state.testData.task1 : state.testData.task2;
    $("exWPromptTitle").textContent = "Writing Task " + num + (taskObj.camRef ? " · " + taskObj.camRef : "");
    $("exWPromptText").textContent = taskObj.prompt || "";
    $("exWMinLabel").textContent = "Target: ≥ " + (num === 1 ? 150 : 250) + " words";
    var chartWrap = $("exWChartWrap");
    if (num === 1 && taskObj.chartFile) {
      $("exWChartImg").src = "/api/practice/chart/" + encodeURIComponent(taskObj.chartFile);
      chartWrap.hidden = false;
    } else {
      chartWrap.hidden = true;
    }
    $("exWEditor").value = num === 1 ? state.wDraft1 : state.wDraft2;
    updateWritingCounts();
  }

  function startWritingMock() {
    var tid = $("exWriteSel").value;
    var pair = state.catalogs.writing.filter(function (x) { return x.id === tid; })[0];
    if (!pair) return;
    state.strictMode = $("exWriteStrict").checked;
    state.testData = pair;
    state.wDraft1 = "";
    state.wDraft2 = "";
    try {
      var saved = JSON.parse(localStorage.getItem(writingDraftKey()) || "null");
      if (saved) { state.wDraft1 = saved.t1 || ""; state.wDraft2 = saved.t2 || ""; }
    } catch (e) {}
    state.wActiveTask = 1;
    showRoom("writing", pair.title);
    $("exWEditor").setAttribute("spellcheck", state.strictMode ? "false" : "true");
    switchWritingTask(1);
    startCountdown(60 * 60, function () { submitWritingMock(true); });
  }

  function submitWritingMock(auto) {
    if (state.wActiveTask === 1) state.wDraft1 = $("exWEditor").value;
    else state.wDraft2 = $("exWEditor").value;
    if (state.submitting) return;
    if (!auto && !window.confirm("Submit both Task 1 and Task 2 for grading?")) return;
    state.submitting = true;
    stopAllTimersAndMedia();
    $("exSubmitBtn").disabled = true;
    $("exSubmitBtn").textContent = "Grading both tasks…";
    api("POST", "/api/exam/writing/grade", {
      testId: state.testData.id,
      title: state.testData.title,
      task1Prompt: state.testData.task1.prompt,
      task1Essay: state.wDraft1,
      task2Prompt: state.testData.task2.prompt,
      task2Essay: state.wDraft2,
      strictMode: state.strictMode,
      durationSec: elapsedSec()
    }).then(function (res) {
      clearWritingDraft();
      renderReview(res, {
        id: res.attemptId, skill: "writing", title: res.title, bandScore: res.weightedOverall,
        rawScore: (res.task1.wordCount || 0) + (res.task2.wordCount || 0), maxScore: 400,
        durationSec: elapsedSec(), feedback: res
      });
      state.activeSkill = null;
      loadOverview();
    }).catch(function (e) {
      state.submitting = false;
      $("exSubmitBtn").disabled = false;
      $("exSubmitBtn").textContent = "Submit Exam";
      toast(e.message, 5000);
    });
  }

  // ---- SPEAKING FULL MOCK ROOM -------------------------------------------------

  function speakExaminerQuestion(text) {
    if (!text) return;
    if (state.spTtsAudio) { try { state.spTtsAudio.pause(); } catch (e) {} }
    if (window.speechSynthesis) { try { speechSynthesis.cancel(); } catch (e) {} }
    api("POST", "/api/speaking/tts", { text: text }).then(function (res) {
      if (res && res.audioUrl) {
        state.spTtsAudio = new Audio(res.audioUrl);
        state.spTtsAudio.play().catch(function () { fallbackWebSpeech(text); });
      } else {
        fallbackWebSpeech(text);
      }
    }).catch(function () { fallbackWebSpeech(text); });
  }

  function fallbackWebSpeech(text) {
    if (!window.speechSynthesis) return;
    try {
      var u = new SpeechSynthesisUtterance(text);
      u.lang = "en-GB";
      speechSynthesis.speak(u);
    } catch (e) {}
  }

  function stopSpeakingRecorderOnly() {
    if (state.spMediaRec && state.spMediaRec.state === "recording") {
      try { state.spMediaRec.stop(); } catch (e) {}
    }
    if (state.spRecStream) {
      state.spRecStream.getTracks().forEach(function (t) { t.stop(); });
      state.spRecStream = null;
    }
  }

  function startSpeakingMock() {
    var tid = $("exSpeakSel").value;
    var mock = state.catalogs.speaking.filter(function (x) { return x.id === tid; })[0];
    if (!mock) return;
    state.strictMode = $("exSpeakStrict").checked;
    state.spHideText = $("exSpeakHideText").checked;
    state.testData = mock;
    state.spQueue = [];
    (mock.part1 || []).forEach(function (q) {
      state.spQueue.push({ part: "part1", question: q });
    });
    var p2 = mock.part2 || {};
    state.spQueue.push({
      part: "part2",
      question: p2.cue || p2.topic || "Describe the topic on the cue card.",
      topic: p2.topic || "Part 2 Cue Card",
      cue: p2.cue || "",
      bullets: p2.bullets || []
    });
    (mock.part3 || []).forEach(function (q) {
      state.spQueue.push({ part: "part3", question: q });
    });

    state.spIdx = 0;
    state.spTurns = [];
    state.spPendingPromises = [];
    state.spBusy = false;
    $("exSpScratch").value = "";
    $("exSpTyped").value = "";
    $("exSpBgStatus").textContent = "";
    showRoom("speaking", mock.title);
    $("exRunClock").textContent = "PART 1";
    $("exRunClock").className = "ex-clock mono";
    renderCurrentSpeakingStep();
  }

  function renderCurrentSpeakingStep() {
    if (state.spTurnTimerId) { clearInterval(state.spTurnTimerId); state.spTurnTimerId = null; }
    if (state.spPrepTimerId) { clearInterval(state.spPrepTimerId); state.spPrepTimerId = null; }
    if (state.spIdx >= state.spQueue.length) {
      finishSpeakingMock();
      return;
    }
    var item = state.spQueue[state.spIdx];
    $("exSpProgress").textContent = "Turn " + (state.spIdx + 1) + " of " + state.spQueue.length;
    $("exSpTyped").value = "";
    $("exSpRecDot").hidden = true;
    $("exSpRecBtn").hidden = false;
    $("exSpStopNextBtn").hidden = true;
    $("exSpTurnTimer").textContent = "0:00";

    if (item.part === "part2") {
      state.spPhase = "part2_prep";
      $("exSpPhase").textContent = "Part 2 · Prep (1:00)";
      $("exRunClock").textContent = "01:00";
      $("exSpQuestion").textContent = "You have 1 minute to prepare notes on this cue card.";
      $("exSpCue").hidden = false;
      $("exSpRevealQBtn").hidden = true;
      $("exSpCueTopic").textContent = item.topic || "";
      $("exSpCueBody").textContent = item.cue || "";
      var ul = $("exSpCueBullets");
      ul.innerHTML = "";
      (item.bullets || []).forEach(function (b) { ul.appendChild(makeEl("li", "", b)); });
      $("exSpPrepWrap").hidden = false;
      $("exSpControls").hidden = true;
      $("exSpStartP2NowBtn").hidden = false;

      var left = 60;
      state.spPrepTimerId = setInterval(function () {
        left -= 1;
        $("exRunClock").textContent = fmtMMSS(left);
        if (left <= 0) {
          clearInterval(state.spPrepTimerId);
          state.spPrepTimerId = null;
          beginPart2Speaking();
        }
      }, 1000);
    } else {
      state.spPhase = item.part;
      $("exSpPhase").textContent = item.part === "part1" ? "Part 1" : "Part 3";
      $("exRunClock").textContent = item.part === "part1" ? "PART 1" : "PART 3";
      if (state.spHideText) {
        $("exSpQuestion").textContent = "🎧 Listen to the examiner’s question…";
        $("exSpRevealQBtn").hidden = false;
        $("exSpRevealQBtn").textContent = "👁 Show question text";
      } else {
        $("exSpQuestion").textContent = item.question;
        $("exSpRevealQBtn").hidden = true;
      }
      $("exSpCue").hidden = true;
      $("exSpPrepWrap").hidden = true;
      $("exSpControls").hidden = false;
      speakExaminerQuestion(item.question);
    }
  }

  function beginPart2Speaking() {
    if (state.spPrepTimerId) { clearInterval(state.spPrepTimerId); state.spPrepTimerId = null; }
    state.spPhase = "part2_speak";
    playBeep();
    $("exSpPhase").textContent = "Part 2 · Speak (2:00)";
    $("exSpQuestion").textContent = "Begin speaking now (up to 2 minutes).";
    $("exSpStartP2NowBtn").hidden = true;
    $("exSpControls").hidden = false;
    startSpeakingRecording(120);
  }

  function startSpeakingRecording(maxSec) {
    if (state.spBusy) return;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      toast("Microphone not available — use the text box below.", 4000);
      return;
    }
    var item = state.spQueue[state.spIdx];
    var cap = maxSec || (item.part === "part1" ? 45 : (item.part === "part2" ? 120 : 65));
    navigator.mediaDevices.getUserMedia({ audio: true }).then(function (stream) {
      state.spRecStream = stream;
      state.spRecChunks = [];
      var mime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus") ? "audio/webm;codecs=opus" : "audio/webm";
      var rec = new MediaRecorder(stream, { mimeType: mime });
      state.spMediaRec = rec;
      state.spRecStartedAt = Date.now();
      rec.ondataavailable = function (ev) { if (ev.data && ev.data.size > 0) state.spRecChunks.push(ev.data); };
      rec.start();

      $("exSpRecDot").hidden = false;
      $("exSpRecBtn").hidden = true;
      $("exSpStopNextBtn").hidden = false;
      state.spTurnSec = 0;
      if (state.spTurnTimerId) clearInterval(state.spTurnTimerId);
      state.spTurnTimerId = setInterval(function () {
        state.spTurnSec += 1;
        $("exSpTurnTimer").textContent = fmtMMSS(state.spTurnSec) + " / " + fmtMMSS(cap);
        if (item.part === "part2") $("exRunClock").textContent = fmtMMSS(Math.max(0, cap - state.spTurnSec));
        if (state.spTurnSec >= cap) {
          stopSpeakingAndAdvance();
        }
      }, 1000);
    }).catch(function () {
      toast("Mic permission denied — use the typed fallback box below.", 4000);
    });
  }

  function stopSpeakingAndAdvance() {
    if (state.spBusy) return;
    if (state.spTurnTimerId) { clearInterval(state.spTurnTimerId); state.spTurnTimerId = null; }
    var rec = state.spMediaRec;
    var item = state.spQueue[state.spIdx];
    var dur = Math.max(1, Math.round((Date.now() - state.spRecStartedAt) / 1000));
    var turnSlot = { part: item.part, question: item.question, transcript: "", fluency: {} };
    state.spTurns.push(turnSlot);

    if (rec && rec.state === "recording") {
      state.spBusy = true;
      rec.onstop = function () {
        var blob = new Blob(state.spRecChunks, { type: rec.mimeType || "audio/webm" });
        if (state.spRecStream) {
          state.spRecStream.getTracks().forEach(function (t) { t.stop(); });
          state.spRecStream = null;
        }
        state.spBusy = false;
        var fd = new FormData();
        fd.append("audio", blob, "turn_" + (state.spIdx + 1) + ".webm");
        fd.append("durationSec", String(dur));
        $("exSpBgStatus").textContent = "Transcribing previous answer in background…";
        var prom = fetch("/api/exam/speaking/transcribe", { method: "POST", body: fd, credentials: "same-origin" })
          .then(function (r) { return r.json(); })
          .then(function (res) {
            turnSlot.transcript = res.transcript || "";
            turnSlot.fluency = res.fluency || {};
            $("exSpBgStatus").textContent = "";
          }).catch(function () { $("exSpBgStatus").textContent = ""; });
        state.spPendingPromises.push(prom);
        state.spIdx += 1;
        renderCurrentSpeakingStep();
      };
      rec.stop();
    } else {
      state.spIdx += 1;
      renderCurrentSpeakingStep();
    }
  }

  function saveTypedSpeakingAndAdvance() {
    var txt = $("exSpTyped").value.trim();
    if (!txt) { toast("Type an answer first.", 2200); return; }
    var item = state.spQueue[state.spIdx];
    var turnSlot = { part: item.part, question: item.question, transcript: txt, fluency: {} };
    state.spTurns.push(turnSlot);
    var prom = api("POST", "/api/exam/speaking/transcribe", { transcript: txt, durationSec: Math.max(5, Math.round(countWords(txt) / 2.2)) })
      .then(function (res) { turnSlot.fluency = res.fluency || {}; })
      .catch(function () {});
    state.spPendingPromises.push(prom);
    state.spIdx += 1;
    renderCurrentSpeakingStep();
  }

  function finishSpeakingMock() {
    state.spPhase = "grading";
    stopAllTimersAndMedia();
    $("exSpPhase").textContent = "Grading…";
    $("exSpQuestion").textContent = "Finishing transcriptions & grading your full Part 1–2–3 interview…";
    $("exSpCue").hidden = true;
    $("exSpPrepWrap").hidden = true;
    $("exSpControls").hidden = true;
    state.submitting = true;
    Promise.all(state.spPendingPromises).then(function () {
      return api("POST", "/api/exam/speaking/grade", {
        testId: state.testData.id,
        title: state.testData.title,
        turns: state.spTurns,
        strictMode: state.strictMode,
        durationSec: elapsedSec()
      });
    }).then(function (res) {
      renderReview(res, {
        id: res.attemptId, skill: "speaking", title: res.title, bandScore: res.band,
        durationSec: elapsedSec(), subscores: res.bandEstimate, feedback: res
      });
      state.activeSkill = null;
      loadOverview();
    }).catch(function (e) {
      state.submitting = false;
      toast("Speaking grading failed: " + e.message, 5000);
      showScreen("lobby");
    });
  }

  // ---- REVIEW VIEW -------------------------------------------------------------

  function openSavedAttempt(attemptId) {
    api("GET", "/api/exam/attempts/" + attemptId).then(function (att) {
      renderReview(att.feedback || {}, att);
    }).catch(function (e) { toast(e.message, 4000); });
  }

  function renderReview(fb, att) {
    showScreen("review");
    $("exRevMeta").textContent = (att.date || "") + " · " + fmtMMSS(att.durationSec || 0) +
      (att.strictMode ? " · Strict" : " · Relaxed");

    var hero = $("exRevHero");
    hero.innerHTML = "";
    var left = makeEl("div", "");
    left.appendChild(makeEl("span", skillBadgeClass(att.skill), att.skill));
    var h2 = makeEl("h2", "", att.title || "Mock Exam Report");
    h2.style.margin = "8px 0 4px";
    left.appendChild(h2);
    var target = TARGETS[att.skill] || 6.5;
    var band = att.bandScore !== null && att.bandScore !== undefined ? Number(att.bandScore) : null;
    if (band !== null) {
      var diff = band - target;
      left.appendChild(makeEl("div", "small " + (diff >= 0 ? "ex-diff-ok" : "muted"),
        "Target " + target.toFixed(1) + " · " + (diff >= 0 ? "✓ Target met (+" + diff.toFixed(1) + ")" : diff.toFixed(1) + " to target")));
    } else if (fb && fb.offline) {
      left.appendChild(makeEl("div", "small muted", "Saved in offline mode (configure free AI keys for Band estimate)."));
    }
    hero.appendChild(left);
    hero.appendChild(makeEl("div", "ex-rev-band", band !== null ? band.toFixed(1) : "—"));

    var body = $("exRevBody");
    body.innerHTML = "";
    if (att.skill === "listening" || att.skill === "reading") renderLRReview(body, fb, att);
    else if (att.skill === "writing") renderWritingReview(body, fb);
    else if (att.skill === "speaking") renderSpeakingReview(body, fb);
  }

  function renderLRReview(body, fb, att) {
    var buckets = fb.partScores || fb.passageScores || [];
    if (buckets.length) {
      var grid = makeEl("div", "ex-sub-grid");
      buckets.forEach(function (b) {
        var box = makeEl("div", "ex-sub-box");
        box.appendChild(makeEl("div", "lbl", (att.skill === "listening" ? "Part " : "Passage ") + b.part));
        box.appendChild(makeEl("div", "val", b.correct + "/" + b.total));
        if (att.skill === "listening" && b.trackId) {
          var a = makeEl("a", "small", "Practice Dictation →");
          a.href = "/listening?track=" + encodeURIComponent(b.trackId) + "&mode=dictation";
          a.style.display = "inline-block";
          a.style.marginTop = "4px";
          box.appendChild(a);
        }
        grid.appendChild(box);
      });
      body.appendChild(grid);
    }

    if (fb.keyImageUrl) {
      var keyCard = makeEl("section", "card");
      var kBtn = makeEl("button", "btn small", "Show Official Answer Key Image");
      kBtn.type = "button";
      var kImg = document.createElement("img");
      kImg.src = fb.keyImageUrl;
      kImg.hidden = true;
      kImg.style.maxWidth = "100%";
      kImg.style.marginTop = "10px";
      kImg.style.borderRadius = "8px";
      kBtn.addEventListener("click", function () {
        kImg.hidden = !kImg.hidden;
        kBtn.textContent = kImg.hidden ? "Show Official Answer Key Image" : "Hide Official Answer Key Image";
      });
      keyCard.appendChild(kBtn);
      keyCard.appendChild(kImg);
      body.appendChild(keyCard);
    }

    var tblCard = makeEl("section", "card");
    tblCard.appendChild(makeEl("h3", "", "Answer Breakdown (Q1–40)"));
    var tbl = makeEl("table", "ex-table");
    var thead = document.createElement("thead");
    var hr = document.createElement("tr");
    ["Q", "Your Answer", "Official Key", "Status"].forEach(function (h) { hr.appendChild(makeEl("th", "", h)); });
    thead.appendChild(hr);
    tbl.appendChild(thead);
    var attemptId = att.id || fb.attemptId;
    var tb = document.createElement("tbody");
    (fb.results || []).forEach(function (r) {
      var tr = document.createElement("tr");
      tr.appendChild(makeEl("td", "mono", String(r.q)));
      tr.appendChild(makeEl("td", "", r.user || "—"));
      var tdExp = makeEl("td", "", r.expected || "(check key image)");
      if (r.aiChecked) {
        var aiBadge = makeEl("span", "ex-ai-tag", "AI");
        aiBadge.title = "Đáp án được bổ sung/kiểm tra bằng AI — bấm ✓/✗ để chỉnh tay nếu cần";
        tdExp.appendChild(aiBadge);
      }
      tr.appendChild(tdExp);
      var tdSt = document.createElement("td");
      if (attemptId) {
        var btn = makeEl("button", "ex-override-btn" + (r.gradable ? (r.ok ? " ok" : " bad") : ""),
          r.gradable ? (r.ok ? "✓" : "✗") + (r.manualOverride ? "*" : "") : "Manual");
        btn.type = "button";
        btn.title = "Click to manually toggle Correct / Wrong & recalculate Band";
        btn.addEventListener("click", function () {
          var nextOk = r.gradable ? !r.ok : true;
          btn.disabled = true;
          api("PATCH", "/api/exam/attempts/" + attemptId + "/override", { q: r.q, ok: nextOk })
            .then(function (updated) {
              renderReview(updated.feedback || {}, updated);
              loadOverview();
            })
            .catch(function (e) { btn.disabled = false; toast(e.message, 4000); });
        });
        tdSt.appendChild(btn);
      } else {
        tdSt.className = r.gradable ? (r.ok ? "ex-diff-ok" : "ex-diff-bad") : "muted small";
        tdSt.textContent = r.gradable ? (r.ok ? "✓" : "✗") : "Manual";
      }
      tr.appendChild(tdSt);
      tb.appendChild(tr);
    });
    tbl.appendChild(tb);
    tblCard.appendChild(tbl);
    body.appendChild(tblCard);
  }

  function renderWritingReview(body, fb) {
    if (fb.overallNoteVi) {
      var nc = makeEl("section", "card");
      nc.appendChild(makeEl("p", "", fb.overallNoteVi));
      if (fb.nextStepVi) nc.appendChild(makeEl("p", "small muted", "Next step: " + fb.nextStepVi));
      body.appendChild(nc);
    }
    [["Task 1 (weight 1/3)", fb.task1], ["Task 2 (weight 2/3)", fb.task2]].forEach(function (pair) {
      var label = pair[0], t = pair[1] || {};
      var c = makeEl("section", "card");
      var b = t.bandEstimate || {};
      c.appendChild(makeEl("h3", "", label + " · " + (t.wordCount || 0) + " words" + (b.overall ? " · Band " + Number(b.overall).toFixed(1) : "")));
      if (b.taTr) {
        var g = makeEl("div", "ex-sub-grid");
        [["TA/TR", b.taTr], ["CC", b.cc], ["LR", b.lr], ["GRA", b.gra]].forEach(function (x) {
          var box = makeEl("div", "ex-sub-box");
          box.appendChild(makeEl("div", "lbl", x[0]));
          box.appendChild(makeEl("div", "val", x[1] ? Number(x[1]).toFixed(1) : "—"));
          g.appendChild(box);
        });
        c.appendChild(g);
      }
      (t.warningsVi || []).forEach(function (w) {
        c.appendChild(makeEl("p", "small ex-diff-bad", "⚠ " + w));
      });
      (t.strengthsVi || []).forEach(function (s) {
        c.appendChild(makeEl("p", "small ex-diff-ok", "✓ " + s));
      });
      (t.grammarErrors || []).forEach(function (e) {
        var it = makeEl("div", "ex-err-item");
        it.appendChild(makeEl("div", "ex-err-wrong", e.wrong));
        it.appendChild(makeEl("div", "ex-err-fix", "→ " + e.fix + " (" + (e.tense || "Grammar") + ")"));
        if (e.noteVi) it.appendChild(makeEl("div", "small muted", e.noteVi));
        c.appendChild(it);
      });
      if (t.upgradedParagraph) {
        c.appendChild(makeEl("div", "small muted", "Clean Band 6.5 Upgraded Paragraph:"));
        var up = makeEl("p", "", t.upgradedParagraph);
        up.style.background = "var(--bg)";
        up.style.padding = "10px 12px";
        up.style.borderRadius = "8px";
        c.appendChild(up);
      }
      body.appendChild(c);
    });
  }

  function renderSpeakingReview(body, fb) {
    var b = fb.bandEstimate || {};
    var g = makeEl("div", "ex-sub-grid");
    [["Fluency (FC)", b.fc], ["Lexical (LR)", b.lr], ["Grammar (GRA)", b.gra], ["Pronun (PR*)", b.pr]].forEach(function (x) {
      var box = makeEl("div", "ex-sub-box");
      box.appendChild(makeEl("div", "lbl", x[0]));
      box.appendChild(makeEl("div", "val", x[1] ? Number(x[1]).toFixed(1) : "—"));
      g.appendChild(box);
    });
    body.appendChild(g);

    var st = fb.stats || {};
    var statCard = makeEl("section", "card");
    statCard.appendChild(makeEl("p", "small muted",
      "Avg WPM: " + (st.avgWpm || "—") + " · Total words: " + (st.totalWords || 0) +
      " · Fillers: " + (st.totalFillers || 0) + " · Long pauses: " + (st.totalLongPauses || 0) +
      " · Part 2 duration: " + (st.part2DurationSec ? st.part2DurationSec + "s" : "—")));
    if (fb.fluencyNoteVi) statCard.appendChild(makeEl("p", "", fb.fluencyNoteVi));
    if (fb.nextStepVi) statCard.appendChild(makeEl("p", "small muted", "Next step: " + fb.nextStepVi));
    body.appendChild(statCard);

    if (fb.weakestTurns && fb.weakestTurns.length) {
      var wc = makeEl("section", "card");
      wc.appendChild(makeEl("h3", "", "Top 3 Turns to Improve (Simple & Fluent 6.5)"));
      fb.weakestTurns.forEach(function (wt) {
        var box = makeEl("div", "ex-err-item");
        box.appendChild(makeEl("div", "small muted", (wt.part || "").toUpperCase() + " — " + (wt.question || "")));
        if (wt.original) box.appendChild(makeEl("div", "ex-err-wrong", wt.original));
        box.appendChild(makeEl("div", "ex-err-fix", wt.simpleRewrite));
        if (wt.noteVi) box.appendChild(makeEl("div", "small muted", wt.noteVi));
        var playBtn = makeEl("button", "btn small", "🔊 Listen & Repeat");
        playBtn.type = "button";
        playBtn.style.marginTop = "6px";
        playBtn.addEventListener("click", function () { speakExaminerQuestion(wt.simpleRewrite); });
        box.appendChild(playBtn);
        wc.appendChild(box);
      });
      body.appendChild(wc);
    }

    if (fb.tenseErrors && fb.tenseErrors.length) {
      var ec = makeEl("section", "card");
      ec.appendChild(makeEl("h3", "", "Tense & Grammar Fixes (added to Mistake Log)"));
      fb.tenseErrors.forEach(function (e) {
        var it = makeEl("div", "ex-err-item");
        it.appendChild(makeEl("div", "ex-err-wrong", e.wrong));
        it.appendChild(makeEl("div", "ex-err-fix", "→ " + e.fix + " (" + (e.tense || "Tense") + ")"));
        if (e.noteVi) it.appendChild(makeEl("div", "small muted", e.noteVi));
        ec.appendChild(it);
      });
      body.appendChild(ec);
    }

    if (fb.turns && fb.turns.length) {
      var det = document.createElement("details");
      det.className = "card";
      det.appendChild(makeEl("summary", "", "Full Part 1–2–3 Transcript (" + fb.turns.length + " turns)"));
      fb.turns.forEach(function (t, i) {
        var p = makeEl("div", "ex-err-item");
        p.style.marginTop = "8px";
        p.appendChild(makeEl("div", "small muted", (t.part || "").toUpperCase() + " Q" + (i + 1) + ": " + (t.question || "")));
        p.appendChild(makeEl("div", "", t.transcript || "[no answer]"));
        det.appendChild(p);
      });
      body.appendChild(det);
    }
  }

  // ---- BINDINGS & INIT ---------------------------------------------------------

  function bind() {
    $("exStartListenBtn").addEventListener("click", startListeningMock);
    $("exStartReadBtn").addEventListener("click", startReadingMock);
    $("exStartWriteBtn").addEventListener("click", startWritingMock);
    $("exStartSpeakBtn").addEventListener("click", startSpeakingMock);

    $("exAbortBtn").addEventListener("click", function () {
      if (!window.confirm("Abort this mock exam? Unsubmitted answers will be discarded.")) return;
      if (state.testData && (state.activeSkill === "listening" || state.activeSkill === "reading")) {
        clearLRDraft(state.activeSkill, state.testData.id);
      }
      state.activeSkill = null;
      stopAllTimersAndMedia();
      showScreen("lobby");
    });

    window.addEventListener("beforeunload", function (e) {
      if (state.activeSkill && !state.submitting) {
        e.preventDefault();
        e.returnValue = "";
      }
    });

    $("exSubmitBtn").addEventListener("click", function () {
      if (state.activeSkill === "listening") submitListeningMock(false);
      else if (state.activeSkill === "reading") submitReadingMock(false);
      else if (state.activeSkill === "writing") submitWritingMock(false);
    });

    $("exBackLobbyBtn").addEventListener("click", function () {
      showScreen("lobby");
      loadOverview();
    });

    $("exLAudioBtn").addEventListener("click", function () {
      var a = ensureListeningAudio();
      if (a.paused) {
        a.play().then(function () {
          $("exLAudioBtn").hidden = state.strictMode;
          if (!state.strictMode) $("exLAudioBtn").textContent = "⏸ Pause";
        }).catch(function () {});
      } else if (!state.strictMode) {
        a.pause();
        $("exLAudioBtn").textContent = "▶ Resume";
      }
    });
    $("exLVol").addEventListener("input", function () {
      if (state.lAudio) state.lAudio.volume = Number($("exLVol").value || 1);
    });
    $("exLZoom").addEventListener("change", function () { renderListeningPartPages(state.lViewPart); });

    $("exRModeText").addEventListener("click", function () { state.rMode = "text"; renderReadingPassage(state.rViewPart); });
    $("exRModePdf").addEventListener("click", function () { state.rMode = "pdf"; renderReadingPassage(state.rViewPart); });
    $("exRZoom").addEventListener("change", function () { renderReadingPassage(state.rViewPart); });
    $("exRHlBtn").addEventListener("click", highlightReadingSelection);

    $("exWTab1").addEventListener("click", function () { switchWritingTask(1); });
    $("exWTab2").addEventListener("click", function () { switchWritingTask(2); });
    $("exWEditor").addEventListener("input", function () {
      if (state.wActiveTask === 1) state.wDraft1 = $("exWEditor").value;
      else state.wDraft2 = $("exWEditor").value;
      updateWritingCounts();
      saveWritingDraft();
    });

    $("exSpReplayQBtn").addEventListener("click", function () {
      var it = state.spQueue[state.spIdx];
      if (it) speakExaminerQuestion(it.question);
    });
    $("exSpRevealQBtn").addEventListener("click", function () {
      var it = state.spQueue[state.spIdx];
      if (it) {
        $("exSpQuestion").textContent = it.question;
        $("exSpRevealQBtn").hidden = true;
      }
    });
    $("exSpStartP2NowBtn").addEventListener("click", beginPart2Speaking);
    $("exSpRecBtn").addEventListener("click", function () { startSpeakingRecording(); });
    $("exSpStopNextBtn").addEventListener("click", stopSpeakingAndAdvance);
    $("exSpTypedNextBtn").addEventListener("click", saveTypedSpeakingAndAdvance);

    document.querySelectorAll("#exHistFilters .ex-pill").forEach(function (b) {
      b.addEventListener("click", function () {
        document.querySelectorAll("#exHistFilters .ex-pill").forEach(function (x) { x.classList.remove("active"); });
        b.classList.add("active");
        state.histFilter = b.getAttribute("data-sk") || "";
        loadAttemptsOnly();
      });
    });
  }

  function init() {
    Hub.setupTheme();
    bind();
    loadOverview();
    loadCatalogs();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
