/* Phase 3 Practice Studio: Write-to-Speak, Writing 6.0-6.5, Anki Words, Reading 7.0, Mistake Log */
(function () {
  "use strict";

  var WEAK_TYPES = ["T/F/NG", "Y/N/NG", "Matching Headings", "Matching Info", "Summary", "MCQ"];
  var state = {
    tab: "writing",
    data: null,
    wTask: "task2",
    timerId: null,
    timerSec: 40 * 60,
    timerRunning: false,
    lastW2S: null,
    lastEssay: null,
    lastVocab: null,
    ankiWords: [],
    selectedWords: {},
    selectedWeak: {},
    mistakeSource: "all"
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

  function escapeHTML(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function appendNote(html, tickDone) {
    if (window.PracticeNotes && window.PracticeNotes.appendAndSave) {
      window.PracticeNotes.appendAndSave(html, tickDone);
    } else {
      toast("Note editor not ready.");
    }
  }

  function renderErrors(container, errors) {
    container.innerHTML = "";
    if (!errors || !errors.length) {
      var ok = document.createElement("div");
      ok.className = "muted small";
      ok.textContent = "No basic tense or grammar slips detected.";
      container.appendChild(ok);
      return;
    }
    errors.forEach(function (e) {
      var box = document.createElement("div");
      box.className = "ps-err-item";
      var line = document.createElement("div");
      var w = document.createElement("span");
      w.className = "ps-wrong";
      w.textContent = e.wrong;
      var f = document.createElement("span");
      f.className = "ps-fix";
      f.textContent = e.fix;
      line.appendChild(w);
      line.appendChild(document.createTextNode(" → "));
      line.appendChild(f);
      if (e.tense) {
        var t = document.createElement("span");
        t.className = "muted small";
        t.textContent = "  [" + e.tense + "]";
        line.appendChild(t);
      }
      box.appendChild(line);
      if (e.noteVi) {
        var n = document.createElement("div");
        n.className = "muted small";
        n.style.marginTop = "3px";
        n.textContent = e.noteVi;
        box.appendChild(n);
      }
      container.appendChild(box);
    });
  }

  function switchTab(tab) {
    state.tab = tab;
    document.querySelectorAll("[data-ps-tab]").forEach(function (b) {
      b.classList.toggle("active", b.getAttribute("data-ps-tab") === tab);
    });
    document.querySelectorAll(".ps-pane").forEach(function (p) {
      p.hidden = p.id !== "psPane-" + tab;
    });
    var isWriting = tab === "writing";
    if ($("wrTimerGroup")) $("wrTimerGroup").hidden = !isWriting;
    if ($("psWordCount")) $("psWordCount").hidden = !isWriting;
    if ($("psWritingRun")) $("psWritingRun").hidden = !isWriting;
    if (tab === "words") loadTodayWords();
    if (tab === "reading") loadReading();
    if (tab === "mistakes") loadMistakes();
  }

  // ---- Tab 1: Write-to-Speak ------------------------------------------------

  function populateW2S() {
    var sel = $("psW2SPicker");
    sel.innerHTML = "";
    var bank = (state.data && state.data.speaking) || {};
    function addOpt(group, label, value, tense) {
      var opt = document.createElement("option");
      opt.value = value;
      opt.textContent = "[" + group + "] " + label;
      if (tense) opt.setAttribute("data-tense", tense);
      sel.appendChild(opt);
    }
    (bank.mock || []).forEach(function (m) {
      addOpt("Part 2", m.part2.prompt, m.part2.prompt, "");
    });
    (bank.tense || []).forEach(function (d) {
      (d.prompts || []).slice(0, 2).forEach(function (p) {
        addOpt(p.targetTense, p.q, p.q, p.targetTense);
      });
    });
    (bank.warmup || []).forEach(function (w) {
      addOpt("Warm-up", w.starter, w.starter, "");
    });
    if (sel.options.length) $("psW2SQuestion").value = sel.options[0].value;
  }

  function runW2S() {
    var q = $("psW2SQuestion").value.trim();
    var draft = $("psW2SDraft").value.trim();
    if (!q || !draft) {
      toast("Enter a question and a short draft answer first.");
      return;
    }
    var btn = $("psW2SRun");
    btn.disabled = true;
    btn.textContent = "Checking…";
    var opt = $("psW2SPicker").selectedOptions[0];
    var tense = opt ? (opt.getAttribute("data-tense") || "") : "";
    api("POST", "/api/practice/write-to-speak", { question: q, draft: draft, targetTense: tense })
      .then(function (d) {
        state.lastW2S = { question: q, res: d };
        $("psW2SResult").hidden = false;
        renderErrors($("psW2SErrors"), d.tenseErrors);
        $("psW2SCorrected").textContent = d.correctedText || "";
        var ul = $("psW2SBullets");
        ul.innerHTML = "";
        (d.cueBullets || []).forEach(function (b) {
          var li = document.createElement("li");
          li.textContent = b;
          ul.appendChild(li);
        });
        $("psW2STip").textContent = d.speakingTipVi ? ("💡 " + d.speakingTipVi) : "";
        loadMistakes();
      })
      .catch(function (e) { toast(e.message, 4500); })
      .finally(function () {
        btn.disabled = false;
        btn.textContent = "Check Tenses & Make Cue Bullets";
      });
  }

  function jumpToSpeaking() {
    var q = $("psW2SQuestion").value.trim();
    var draft = $("psW2SDraft").value.trim();
    if (!q) {
      toast("Choose or enter a speaking question first.");
      return;
    }
    var bullets = state.lastW2S && state.lastW2S.res ? (state.lastW2S.res.cueBullets || []) : [];
    var simple = state.lastW2S && state.lastW2S.res ? (state.lastW2S.res.correctedText || "") : draft;
    try {
      sessionStorage.setItem("ielts-hub-speak-handoff", JSON.stringify({
        question: q,
        bullets: bullets,
        simpleRewrite: simple
      }));
    } catch (e) {}
    location.href = "/speaking";
  }

  // ---- Tab 2: Writing Task 1 & 2 --------------------------------------------

  function currentWritingList() {
    var w = (state.data && state.data.writing) || {};
    return state.wTask === "task1" ? (w.task1 || []) : (w.task2 || []);
  }

  function populateWriting() {
    document.querySelectorAll("[data-w-task]").forEach(function (b) {
      b.classList.toggle("active", b.getAttribute("data-w-task") === state.wTask);
    });
    var sel = $("psWritingPicker");
    sel.innerHTML = "";
    currentWritingList().forEach(function (p, i) {
      var opt = document.createElement("option");
      opt.value = String(i);
      opt.textContent = p.title + (p.camRef ? " (" + p.camRef + ")" : "");
      sel.appendChild(opt);
    });
    resetWritingTimer();
    renderWritingPrompt();
    updateWordCount();
  }

  function draftKey() {
    var idx = $("psWritingPicker") ? ($("psWritingPicker").value || "0") : "0";
    return "ielts-hub-writing-draft-" + state.wTask + "-" + idx;
  }

  function saveDraft() {
    try {
      var val = $("psEssay").value;
      if (val.trim()) localStorage.setItem(draftKey(), val);
      else localStorage.removeItem(draftKey());
      var ds = $("wrDraftState");
      if (ds) ds.textContent = val.trim() ? "Draft saved locally" : "Draft autosaves locally";
    } catch (e) {}
  }

  function restoreDraft() {
    try {
      var val = localStorage.getItem(draftKey()) || "";
      $("psEssay").value = val;
      var ds = $("wrDraftState");
      if (ds) ds.textContent = val.trim() ? "Restored saved draft" : "Draft autosaves locally";
    } catch (e) {}
    updateWordCount();
  }

  function renderWritingPrompt() {
    var list = currentWritingList();
    var idx = parseInt($("psWritingPicker").value, 10) || 0;
    var p = list[idx];
    if (!p) return;
    $("psWritingPrompt").textContent = p.prompt || "";
    var instr = $("wrInstruction");
    if (instr) {
      if (state.wTask === "task1") {
        instr.innerHTML = "<b>Academic Writing Task 1</b><br>You should spend about <b>20 minutes</b> on this task. Write at least <b>150 words</b>.";
      } else {
        instr.innerHTML = "<b>Academic Writing Task 2</b><br>You should spend about <b>40 minutes</b> on this task. Write at least <b>250 words</b>.";
      }
    }
    var img = $("psWritingChart");
    if (p.chartUrl) {
      img.src = p.chartUrl;
      img.classList.remove("expanded");
      img.hidden = false;
    } else {
      img.hidden = true;
      img.removeAttribute("src");
    }
    var ul = $("psWritingChecklist");
    ul.innerHTML = "";
    (p.checklist || []).forEach(function (c) {
      var li = document.createElement("li");
      li.textContent = c;
      ul.appendChild(li);
    });
    restoreDraft();
  }

  function updateWordCount() {
    var text = $("psEssay").value.trim();
    var wc = text ? text.split(/\s+/).filter(Boolean).length : 0;
    var target = state.wTask === "task1" ? 150 : 250;
    var el = $("psWordCount");
    el.textContent = wc + " / " + target + "+ words";
    el.className = "cd-wc-pill " + (wc >= target ? "ps-wc-ok ok" : "ps-wc-low");
    var m = $("wrWordMirror");
    if (m) m.textContent = "Words: " + wc + " (min " + target + ")";
  }

  function resetWritingTimer() {
    clearInterval(state.timerId);
    state.timerId = null;
    state.timerRunning = false;
    state.timerSec = state.wTask === "task1" ? 20 * 60 : 40 * 60;
    $("psTimerClock").textContent = fmtMMSS(state.timerSec);
    if (window.CD) CD.updateClockStyle($("psTimerClock"), state.timerSec);
    $("psTimerToggle").textContent = "Start timer";
  }

  function toggleWritingTimer() {
    if (state.timerRunning) {
      clearInterval(state.timerId);
      state.timerId = null;
      state.timerRunning = false;
      $("psTimerToggle").textContent = "Resume";
      return;
    }
    state.timerRunning = true;
    $("psTimerToggle").textContent = "Pause";
    state.timerId = setInterval(function () {
      state.timerSec -= 1;
      $("psTimerClock").textContent = fmtMMSS(state.timerSec);
      if (window.CD) CD.updateClockStyle($("psTimerClock"), state.timerSec);
      if (state.timerSec <= 0) {
        clearInterval(state.timerId);
        state.timerRunning = false;
        $("psTimerToggle").textContent = "Time up!";
        toast("Writing timer finished!");
      }
    }, 1000);
  }

  function runWritingEval() {
    var essay = $("psEssay").value.trim();
    var promptText = $("psWritingPrompt").textContent.trim();
    if (essay.split(/\s+/).filter(Boolean).length < 10) {
      toast("Write at least 10 words first.");
      return;
    }
    var btn = $("psWritingRun");
    btn.disabled = true;
    btn.textContent = "Evaluating…";
    api("POST", "/api/practice/writing-eval", { taskType: state.wTask, prompt: promptText, essay: essay })
      .then(function (d) {
        state.lastEssay = { task: state.wTask, prompt: promptText, essay: essay, res: d };
        $("psWritingResult").hidden = false;
        var b = d.bandEstimate || {};
        var pills = $("psWritingBands");
        pills.innerHTML = "";
        [["Overall", b.overall], ["TA/TR", b.taTr], ["CC", b.cc], ["LR", b.lr], ["GRA", b.gra]].forEach(function (pair) {
          if (pair[1] === null || pair[1] === undefined) return;
          var s = document.createElement("span");
          s.className = "ps-pill-stat";
          s.textContent = pair[0] + ": " + pair[1];
          pills.appendChild(s);
        });
        var wBox = $("psWritingWarnings");
        wBox.innerHTML = "";
        (d.warningsVi || []).forEach(function (msg) {
          var div = document.createElement("div");
          div.className = "ps-warn";
          div.textContent = "⚠ " + msg;
          wBox.appendChild(div);
        });
        var sList = $("psWritingStrengths");
        sList.innerHTML = "";
        (d.strengthsVi || []).forEach(function (msg) {
          var li = document.createElement("li");
          li.textContent = msg;
          sList.appendChild(li);
        });
        renderErrors($("psWritingErrors"), d.grammarErrors);
        $("psWritingUpgrade").textContent = d.upgradedParagraph || "—";
        $("psWritingNext").textContent = d.nextStepVi ? ("💡 " + d.nextStepVi) : "";
        loadMistakes();
      })
      .catch(function (e) { toast(e.message, 4500); })
      .finally(function () {
        btn.disabled = false;
        btn.textContent = "Evaluate (6.0–6.5)";
      });
  }

  // ---- Tab 3: Today's Anki Words --------------------------------------------

  function loadTodayWords() {
    api("GET", "/api/practice/today-words").then(function (d) {
      state.ankiWords = d.words || [];
      var host = $("psWordChips");
      host.innerHTML = "";
      if (!state.ankiWords.length) {
        $("psWordHint").textContent = "No Anki words found yet. Add custom words below or study a deck on /vocab.";
        return;
      }
      $("psWordHint").textContent = "Click words to include them in your sentence practice:";
      state.ankiWords.forEach(function (w, i) {
        var btn = document.createElement("button");
        btn.type = "button";
        var active = i < 3 || !!state.selectedWords[w.word];
        if (active) state.selectedWords[w.word] = true;
        btn.className = "ps-word-chip" + (state.selectedWords[w.word] ? " active" : "");
        btn.textContent = w.word + (w.source === "today" ? " ★" : "");
        btn.title = w.meaning || "";
        btn.addEventListener("click", function () {
          state.selectedWords[w.word] = !state.selectedWords[w.word];
          btn.classList.toggle("active", !!state.selectedWords[w.word]);
        });
        host.appendChild(btn);
      });
    }).catch(function () {});
  }

  function runVocabCheck() {
    var words = Object.keys(state.selectedWords).filter(function (k) { return state.selectedWords[k]; });
    var custom = $("psCustomWords").value.split(",").map(function (s) { return s.trim(); }).filter(Boolean);
    custom.forEach(function (w) { if (words.indexOf(w) < 0) words.push(w); });
    var text = $("psVocabText").value.trim();
    if (!text) {
      toast("Write at least one sentence first.");
      return;
    }
    var btn = $("psVocabRun");
    btn.disabled = true;
    btn.textContent = "Checking…";
    api("POST", "/api/practice/vocab-check", { words: words, text: text })
      .then(function (d) {
        state.lastVocab = { words: words, text: text, res: d };
        $("psVocabResult").hidden = false;
        var host = $("psVocabItems");
        host.innerHTML = "";
        (d.items || []).forEach(function (it) {
          var div = document.createElement("div");
          div.className = "ps-err-item";
          div.style.borderColor = it.ok ? "var(--success)" : "";
          var top = document.createElement("div");
          top.textContent = (it.ok ? "✓ " : "✕ ") + it.sentence;
          div.appendChild(top);
          if (it.fix && it.fix !== it.sentence) {
            var fx = document.createElement("div");
            fx.className = "ps-fix";
            fx.style.marginTop = "3px";
            fx.textContent = "→ " + it.fix;
            div.appendChild(fx);
          }
          if (it.noteVi) {
            var n = document.createElement("div");
            n.className = "muted small";
            n.textContent = it.noteVi;
            div.appendChild(n);
          }
          host.appendChild(div);
        });
        $("psVocabSummary").textContent = d.summaryVi || "";
        loadMistakes();
      })
      .catch(function (e) { toast(e.message, 4500); })
      .finally(function () {
        btn.disabled = false;
        btn.textContent = "Check Usage & Tenses";
      });
  }

  // ---- Tab 4: Reading 7.0 Tracker -------------------------------------------

  function previewBand() {
    var total = parseInt($("psReadPassage").selectedOptions[0].getAttribute("data-total"), 10) || 40;
    var correct = Math.max(0, Math.min(total, parseInt($("psReadCorrect").value, 10) || 0));
    var scaled = total === 40 ? correct : Math.round((correct / total) * 40);
    var band = scaled >= 39 ? 9.0 : scaled >= 37 ? 8.5 : scaled >= 35 ? 8.0 : scaled >= 33 ? 7.5
      : scaled >= 30 ? 7.0 : scaled >= 27 ? 6.5 : scaled >= 23 ? 6.0 : scaled >= 19 ? 5.5
      : scaled >= 15 ? 5.0 : scaled >= 13 ? 4.5 : scaled >= 10 ? 4.0 : scaled >= 6 ? 3.5 : 3.0;
    $("psReadPreview").textContent = "Est. Band " + band.toFixed(1) + (total !== 40 ? " (scaled " + scaled + "/40)" : "");
  }

  function renderWeakChips() {
    var host = $("psWeakChips");
    host.innerHTML = "";
    WEAK_TYPES.forEach(function (w) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "ps-weak-chip" + (state.selectedWeak[w] ? " active" : "");
      btn.textContent = w;
      btn.addEventListener("click", function () {
        state.selectedWeak[w] = !state.selectedWeak[w];
        btn.classList.toggle("active", !!state.selectedWeak[w]);
      });
      host.appendChild(btn);
    });
  }

  function loadReading() {
    api("GET", "/api/practice/reading").then(function (d) {
      var st = d.stats || {};
      $("psReadStats").textContent = "Target: Hold 7.0 · Logged: " + (st.totalLogs || 0) +
        (st.avgBand ? " · Avg Band: " + st.avgBand : "") +
        (st.topWeakTypes && st.topWeakTypes.length ? " · Weak: " + st.topWeakTypes.join(", ") : "");
      var host = $("psReadLogs");
      host.innerHTML = "";
      if (!d.logs || !d.logs.length) {
        host.innerHTML = '<p class="muted small">No Reading logs yet. Log 1 passage or full test 2–3×/week to hold 7.0.</p>';
        return;
      }
      d.logs.forEach(function (r) {
        var row = document.createElement("div");
        row.className = "ps-log-row";
        var left = document.createElement("div");
        var b = document.createElement("b");
        b.textContent = "Cam " + r.book + " · Test " + r.test_num + " (" + r.passage + ")";
        left.appendChild(b);
        var badge = document.createElement("span");
        badge.className = "ps-band-badge" + (r.est_band < 7.0 ? " low" : "");
        badge.textContent = "Band " + r.est_band;
        left.appendChild(badge);
        var meta = document.createElement("div");
        meta.className = "ps-log-meta";
        meta.textContent = Hub.dateLabel(r.date) + " · " + r.correct_count + "/" + r.total_count +
          (r.weak_types ? " · Weak: " + r.weak_types : "") +
          (r.notes ? " · " + r.notes : "");
        left.appendChild(meta);
        row.appendChild(left);
        var del = document.createElement("button");
        del.type = "button";
        del.className = "btn small danger";
        del.textContent = "Delete";
        Hub.armed(del, "Confirm?", function () {
          api("DELETE", "/api/practice/reading/" + r.id).then(loadReading).catch(function (e) { toast(e.message); });
        });
        row.appendChild(del);
        host.appendChild(row);
      });
    }).catch(function () {});
  }

  function submitReading() {
    var total = parseInt($("psReadPassage").selectedOptions[0].getAttribute("data-total"), 10) || 40;
    var passage = $("psReadPassage").value;
    var book = parseInt($("psReadBook").value, 10) || 19;
    var testNum = parseInt($("psReadTest").value, 10) || 1;
    var correctCount = parseInt($("psReadCorrect").value, 10) || 0;
    var weakTypes = Object.keys(state.selectedWeak).filter(function (k) { return state.selectedWeak[k]; }).join(", ");
    var notes = $("psReadNotes").value.trim();
    api("POST", "/api/practice/reading", {
      date: Hub.todayISO(),
      book: book,
      testNum: testNum,
      passage: passage,
      correctCount: correctCount,
      totalCount: total,
      weakTypes: weakTypes,
      notes: notes
    }).then(function (r) {
      toast("Reading logged! Estimated Band " + r.estBand);
      $("psReadNotes").value = "";
      state.selectedWeak = {};
      renderWeakChips();
      loadReading();
    }).catch(function (e) { toast(e.message, 4000); });
  }

  // ---- Tab 5: Unified Mistake Log -------------------------------------------

  function loadMistakes() {
    var q = state.mistakeSource === "all" ? "" : ("?source=" + state.mistakeSource);
    api("GET", "/api/speaking/mistakes" + q).then(function (rows) {
      var host = $("psMistakesList");
      host.innerHTML = "";
      if (!rows.length) {
        host.innerHTML = '<p class="muted small">No mistakes logged in this filter yet.</p>';
        return;
      }
      rows.forEach(function (m) {
        var row = document.createElement("div");
        row.className = "ps-log-row";
        var left = document.createElement("div");
        var line = document.createElement("div");
        var w = document.createElement("span");
        w.className = "ps-wrong";
        w.textContent = m.wrong;
        var fx = document.createElement("span");
        fx.className = "ps-fix";
        fx.textContent = m.fix;
        line.appendChild(w);
        line.appendChild(document.createTextNode(" → "));
        line.appendChild(fx);
        left.appendChild(line);
        var meta = document.createElement("div");
        meta.className = "ps-log-meta";
        meta.textContent = "[" + m.source + "] " + m.category + " · " + m.occurrences + "×" + (m.noteVi ? " · " + m.noteVi : "");
        left.appendChild(meta);
        row.appendChild(left);
        var del = document.createElement("button");
        del.type = "button";
        del.className = "btn small";
        del.textContent = "Dismiss";
        del.addEventListener("click", function () {
          api("DELETE", "/api/speaking/mistakes/" + m.id).then(loadMistakes).catch(function (e) { toast(e.message); });
        });
        row.appendChild(del);
        host.appendChild(row);
      });
    }).catch(function () {});
  }

  function bindEvents() {
    document.querySelectorAll("[data-ps-tab]").forEach(function (b) {
      b.addEventListener("click", function () { switchTab(b.getAttribute("data-ps-tab")); });
    });

    // Write-to-Speak
    $("psW2SPicker").addEventListener("change", function () {
      $("psW2SQuestion").value = $("psW2SPicker").value;
    });
    $("psW2SRun").addEventListener("click", runW2S);
    $("psW2SSpeakBtn").addEventListener("click", jumpToSpeaking);
    $("psW2SSaveNote").addEventListener("click", function () {
      if (!state.lastW2S) return;
      appendNote("<b>Write-to-Speak:</b> " + escapeHTML(state.lastW2S.question) + "<br>" +
        escapeHTML(state.lastW2S.res.correctedText), true);
    });

    // Writing
    document.querySelectorAll("[data-w-task]").forEach(function (b) {
      b.addEventListener("click", function () {
        state.wTask = b.getAttribute("data-w-task");
        populateWriting();
      });
    });
    $("psWritingPicker").addEventListener("change", renderWritingPrompt);
    $("psEssay").addEventListener("input", function () {
      updateWordCount();
      saveDraft();
    });
    if ($("psWritingChart")) {
      $("psWritingChart").addEventListener("click", function () {
        $("psWritingChart").classList.toggle("expanded");
      });
    }
    if ($("wrClearDraftBtn")) {
      Hub.armed($("wrClearDraftBtn"), "Clear?", function () {
        $("psEssay").value = "";
        saveDraft();
        updateWordCount();
        toast("Draft cleared.");
      });
    }
    $("psTimerToggle").addEventListener("click", toggleWritingTimer);
    $("psTimerReset").addEventListener("click", resetWritingTimer);
    $("psWritingRun").addEventListener("click", runWritingEval);
    $("psWritingSaveNote").addEventListener("click", function () {
      if (!state.lastEssay) return;
      var ov = state.lastEssay.res.bandEstimate ? state.lastEssay.res.bandEstimate.overall : "?";
      appendNote("<b>Writing " + escapeHTML(state.lastEssay.task.toUpperCase()) + " (Est. " + ov + "):</b> " +
        escapeHTML(state.lastEssay.essay.slice(0, 600)) + (state.lastEssay.essay.length > 600 ? "…" : ""), true);
    });

    // Anki words
    $("psVocabRun").addEventListener("click", runVocabCheck);
    $("psVocabSaveNote").addEventListener("click", function () {
      if (!state.lastVocab) return;
      appendNote("<b>Vocab sentences (" + escapeHTML(state.lastVocab.words.join(", ")) + "):</b><br>" +
        escapeHTML(state.lastVocab.text).replace(/\n/g, "<br>"), true);
    });

    // Reading tracker (present only on legacy practice.html; moved to /reading)
    if ($("psReadPassage")) {
      $("psReadPassage").addEventListener("change", function () {
        var total = parseInt($("psReadPassage").selectedOptions[0].getAttribute("data-total"), 10) || 40;
        $("psReadCorrect").max = String(total);
        if (parseInt($("psReadCorrect").value, 10) > total) $("psReadCorrect").value = String(total);
        previewBand();
      });
      $("psReadCorrect").addEventListener("input", previewBand);
      $("psReadSubmit").addEventListener("click", submitReading);
    }

    // Mistakes filter
    document.querySelectorAll("[data-m-src]").forEach(function (b) {
      b.addEventListener("click", function () {
        state.mistakeSource = b.getAttribute("data-m-src");
        document.querySelectorAll("[data-m-src]").forEach(function (x) {
          x.classList.toggle("active", x === b);
        });
        loadMistakes();
      });
    });
  }

  function init() {
    if ($("psReadBook")) {
      var bookSel = $("psReadBook");
      for (var b = 19; b >= 7; b--) {
        var opt = document.createElement("option");
        opt.value = String(b);
        opt.textContent = "Cam " + b;
        bookSel.appendChild(opt);
      }
      renderWeakChips();
      previewBand();
    }
    bindEvents();
    if (window.CD) {
      CD.initSplitter($("wrSplit"), $("wrDivider"), "ielts-hub-split-writing");
      CD.initFontScale($("wrFontDec"), $("wrFontInc"), $("wrFontReset"), $("wrRoot"), "ielts-hub-font-writing");
    }

    api("GET", "/api/practice/prompts").then(function (d) {
      state.data = d;
      if (d.ai && !d.ai.configured) {
        $("psAiHint").hidden = false;
      }
      populateW2S();
      populateWriting();
    }).catch(function (e) {
      toast("Failed to load Practice Studio: " + e.message, 4000);
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
