/* Cambridge IELTS Reading Studio (Split-screen Text/PDF + Answer Sheet + Auto-Grader + 7.0 Tracker) */
(function () {
  "use strict";

  var WEAK_TYPES = ["T/F/NG", "Y/N/NG", "Matching Headings", "Matching Info", "Summary", "MCQ"];
  var QUICK_VALUES = ["TRUE", "FALSE", "NOT GIVEN", "YES", "NO"];

  var state = {
    catalog: null,
    activeBook: 18,
    test: null,
    passageId: "p1",     // p1 | p2 | p3 | full
    viewMode: "auto",    // text | pdf
    zoomPct: 100,
    answers: {},         // { qNum: str }
    activeQ: null,
    gradeResult: null,
    selectedWeak: {},
    timerId: null,
    timerSec: 20 * 60,
    timerRunning: false,
    popWord: "",
    popIpa: "",
    popMeaning: ""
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

  function activeRange() {
    if (state.passageId === "p1") return [1, 13];
    if (state.passageId === "p2") return [14, 26];
    if (state.passageId === "p3") return [27, 40];
    return [1, 40];
  }

  function currentPassages() {
    if (!state.test) return [];
    if (state.passageId === "full") return state.test.passages || [];
    var found = (state.test.passages || []).find(function (p) { return p.id === state.passageId; });
    return found ? [found] : [];
  }

  // ---- Timer ----------------------------------------------------------------

  function resetTimer() {
    clearInterval(state.timerId);
    state.timerId = null;
    state.timerRunning = false;
    state.timerSec = state.passageId === "full" ? 60 * 60 : 20 * 60;
    $("rdTimerClock").textContent = fmtMMSS(state.timerSec);
    $("rdTimerToggle").textContent = "Start timer";
  }

  function toggleTimer() {
    if (state.timerRunning) {
      clearInterval(state.timerId);
      state.timerId = null;
      state.timerRunning = false;
      $("rdTimerToggle").textContent = "Resume";
      return;
    }
    state.timerRunning = true;
    $("rdTimerToggle").textContent = "Pause";
    state.timerId = setInterval(function () {
      state.timerSec -= 1;
      $("rdTimerClock").textContent = fmtMMSS(state.timerSec);
      if (state.timerSec <= 0) {
        clearInterval(state.timerId);
        state.timerRunning = false;
        $("rdTimerToggle").textContent = "Time up!";
        toast("Reading timer finished!");
      }
    }, 1000);
  }

  // ---- Dictionary + Highlight -----------------------------------------------

  function closePop() { $("rdPop").hidden = true; }

  function openWordPop(rawWord, el) {
    var word = String(rawWord || "").replace(/^[^A-Za-z0-9'-]+|[^A-Za-z0-9'-]+$/g, "");
    if (!word || word.length < 2) return;
    state.popWord = word;
    state.popIpa = "";
    state.popMeaning = "";
    $("rdPopWord").textContent = word;
    $("rdPopIpa").textContent = "Loading…";
    $("rdPopDef").textContent = "";
    var btn = $("rdPopSave");
    btn.disabled = false;
    btn.textContent = "+ Save to Anki";

    var rect = el.getBoundingClientRect();
    var pop = $("rdPop");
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
      $("rdPopIpa").textContent = state.popIpa;
      $("rdPopDef").textContent = state.popMeaning;
    }).catch(function () {
      if (state.popWord !== word) return;
      $("rdPopIpa").textContent = "";
      $("rdPopDef").textContent = "Lookup unavailable — you can still save the word.";
    });
  }

  function savePopToAnki() {
    var btn = $("rdPopSave");
    btn.disabled = true;
    btn.textContent = "Saving…";
    api("POST", "/api/anki/quick-add", {
      word: state.popWord,
      ipa: state.popIpa,
      meaning: state.popMeaning || "(from IELTS Reading)",
      example: "",
      notes: state.test ? ("From Reading: " + state.test.title) : "From IELTS Reading",
      deck: "From IELTS Reading",
      tags: ["ielts-reading"]
    }).then(function () {
      btn.textContent = "✓ Saved!";
      toast("Saved '" + state.popWord + "' to Anki (From IELTS Reading).");
      setTimeout(closePop, 800);
    }).catch(function (e) {
      btn.disabled = false;
      btn.textContent = "+ Save to Anki";
      toast(e.message, 4000);
    });
  }

  function highlightSelection() {
    var sel = window.getSelection();
    if (!sel || sel.isCollapsed || !sel.rangeCount) {
      toast("Select some text in the passage first.");
      return;
    }
    var range = sel.getRangeAt(0);
    var host = $("rdPassagePane");
    if (!host.contains(range.commonAncestorContainer)) {
      toast("Highlight works inside the passage text.");
      return;
    }
    try {
      var mark = document.createElement("mark");
      mark.className = "rd-hl";
      range.surroundContents(mark);
      sel.removeAllRanges();
    } catch (e) {
      toast("Select within a single paragraph to highlight.");
    }
  }

  // ---- Rendering ------------------------------------------------------------

  function renderCatalog() {
    var books = (state.catalog && state.catalog.books) || [];
    var tabs = $("rdBookTabs");
    var testSel = $("rdTestSel");
    tabs.innerHTML = "";
    testSel.innerHTML = "";
    if (!books.length) {
      $("rdEmptyState").hidden = false;
      $("rdStage").hidden = true;
      return;
    }
    if (!books.some(function (b) { return b.book === state.activeBook; })) {
      state.activeBook = books[books.length - 1].book;
    }
    books.forEach(function (b) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "rd-pill" + (b.book === state.activeBook ? " active" : "");
      btn.textContent = "Cam " + b.book;
      btn.addEventListener("click", function () {
        state.activeBook = b.book;
        renderCatalog();
        var bo = books.find(function (x) { return x.book === state.activeBook; });
        if (bo && bo.tests && bo.tests.length) loadTest(bo.tests[0].id);
      });
      tabs.appendChild(btn);
    });
    var bookObj = books.find(function (b) { return b.book === state.activeBook; });
    (bookObj.tests || []).forEach(function (t) {
      var opt = document.createElement("option");
      opt.value = t.id;
      opt.textContent = t.title + (t.hasText ? " (Text+PDF)" : " (PDF)") + (t.hasAnswerKey ? " · Key" : "");
      if (state.test && state.test.id === t.id) opt.selected = true;
      testSel.appendChild(opt);
    });
  }

  function renderPassagePane() {
    var pane = $("rdPassagePane");
    var qTextBox = $("rdQuestionsText");
    pane.innerHTML = "";
    qTextBox.hidden = true;
    qTextBox.textContent = "";

    var passages = currentPassages();
    if (!passages.length) return;

    var canText = passages.every(function (p) { return p.hasText && p.passageText; });
    var mode = state.viewMode === "auto" ? (canText ? "text" : "pdf") : state.viewMode;
    if (mode === "text" && !canText) mode = "pdf";

    $("rdViewText").disabled = !canText;
    $("rdViewText").classList.toggle("active", mode === "text");
    $("rdViewPdf").classList.toggle("active", mode === "pdf");
    $("rdHlBtn").hidden = mode !== "text";
    $("rdZoomSel").hidden = mode !== "pdf";

    var qTextAll = [];
    passages.forEach(function (p) {
      var h = document.createElement("h3");
      h.className = "rd-passage-title";
      h.textContent = "Passage " + p.part + " · " + p.title + " (Q" + p.qStart + "–" + p.qEnd + ")";
      pane.appendChild(h);

      if (mode === "text") {
        var wrap = document.createElement("div");
        wrap.className = "rd-text-body";
        p.passageText.split(/\n\s*\n/).forEach(function (para) {
          var clean = para.trim();
          if (!clean) return;
          var pel = document.createElement("p");
          pel.className = "rd-para";
          clean.split(/\s+/).forEach(function (w, idx) {
            if (idx > 0) pel.appendChild(document.createTextNode(" "));
            var sp = document.createElement("span");
            sp.className = "rd-word";
            sp.textContent = w;
            sp.addEventListener("click", function () {
              var sel = window.getSelection();
              if (sel && !sel.isCollapsed) return;
              openWordPop(w, sp);
            });
            pel.appendChild(sp);
          });
          wrap.appendChild(pel);
        });
        pane.appendChild(wrap);
        if (p.questionsText) {
          qTextAll.push("--- Passage " + p.part + " Questions ---\n" + p.questionsText);
        }
      } else {
        var pgWrap = document.createElement("div");
        pgWrap.className = "rd-pages";
        (p.pages || []).forEach(function (url, idx) {
          var img = document.createElement("img");
          img.className = "rd-page-img";
          img.src = url;
          img.alt = "Passage " + p.part + " page " + (idx + 1);
          img.style.width = state.zoomPct + "%";
          pgWrap.appendChild(img);
        });
        pane.appendChild(pgWrap);
      }
    });

    if (mode === "text" && qTextAll.length) {
      qTextBox.textContent = qTextAll.join("\n\n");
      qTextBox.hidden = false;
    }
  }

  function renderAnswerSheet() {
    var range = activeRange();
    var grid = $("rdAnsGrid");
    grid.innerHTML = "";
    var gradeMap = {};
    if (state.gradeResult && Array.isArray(state.gradeResult.items)) {
      state.gradeResult.items.forEach(function (it) { gradeMap[it.q] = it; });
    }
    for (var q = range[0]; q <= range[1]; q++) {
      (function (qNum) {
        var cell = document.createElement("div");
        var g = gradeMap[qNum];
        cell.className = "rd-ans-cell" +
          (state.activeQ === qNum ? " active" : "") +
          (g && g.ok === true ? " ok" : "") +
          (g && g.ok === false ? " miss" : "");
        var lbl = document.createElement("span");
        lbl.className = "rd-qnum";
        lbl.textContent = String(qNum);
        var inp = document.createElement("input");
        inp.type = "text";
        inp.className = "rd-ans-input";
        inp.value = state.answers[qNum] || "";
        inp.placeholder = g && g.expected ? g.expected : "…";
        inp.setAttribute("aria-label", "Question " + qNum);
        if (g && g.ok === false) inp.title = "Expected: " + g.expected + (g.aiChecked ? " (AI-checked)" : "");
        inp.addEventListener("focus", function () {
          state.activeQ = qNum;
          grid.querySelectorAll(".rd-ans-cell").forEach(function (c) { c.classList.remove("active"); });
          cell.classList.add("active");
        });
        inp.addEventListener("input", function () {
          state.answers[qNum] = inp.value;
        });
        cell.appendChild(lbl);
        cell.appendChild(inp);
        if (g && g.aiChecked) {
          var aiTag = document.createElement("span");
          aiTag.className = "rd-ai-tag";
          aiTag.textContent = "AI";
          aiTag.title = "Đáp án được bổ sung/kiểm tra bằng AI — đối chiếu thêm với Key Image nếu cần";
          cell.appendChild(aiTag);
        }
        grid.appendChild(cell);
      })(q);
    }

    var canGrade = !!(state.test && state.test.hasAnswerKey && state.test.answerCount > 0);
    $("rdGradeBtn").disabled = !canGrade;
    $("rdGradeBtn").textContent = canGrade ? "Submit & Auto-Grade" : "No parsed key (use manual log)";
    $("rdShowKeyBtn").hidden = !(state.test && state.test.keyImageUrl);
  }

  function renderWeakChips() {
    var host = $("rdWeakChips");
    host.innerHTML = "";
    WEAK_TYPES.forEach(function (w) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "rd-weak-chip" + (state.selectedWeak[w] ? " active" : "");
      btn.textContent = w;
      btn.addEventListener("click", function () {
        state.selectedWeak[w] = !state.selectedWeak[w];
        btn.classList.toggle("active", !!state.selectedWeak[w]);
      });
      host.appendChild(btn);
    });
  }

  function loadTest(testId) {
    state.gradeResult = null;
    state.answers = {};
    state.activeQ = null;
    $("rdGradeBox").hidden = true;
    $("rdKeyImg").hidden = true;
    $("rdEmptyState").hidden = true;
    $("rdStage").hidden = false;
    api("GET", "/api/reading/tests/" + encodeURIComponent(testId)).then(function (data) {
      state.test = data;
      state.activeBook = data.book;
      state.viewMode = "auto";
      renderCatalog();
      document.querySelectorAll("[data-rd-p]").forEach(function (b) {
        b.classList.toggle("active", b.getAttribute("data-rd-p") === state.passageId);
      });
      resetTimer();
      renderPassagePane();
      renderAnswerSheet();
    }).catch(function (e) {
      toast("Could not load Reading test: " + e.message, 4000);
    });
  }

  function submitGrade() {
    if (!state.test) return;
    var weakTypes = Object.keys(state.selectedWeak).filter(function (k) { return state.selectedWeak[k]; }).join(", ");
    api("POST", "/api/reading/grade/" + encodeURIComponent(state.test.id), {
      passage: state.passageId,
      answers: state.answers,
      autoLog: $("rdAutoLogChk").checked,
      date: Hub.todayISO(),
      weakTypes: weakTypes,
      notes: ""
    }).then(function (res) {
      state.gradeResult = res;
      $("rdGradeBox").hidden = false;
      var scoreEl = $("rdGradeScore");
      scoreEl.textContent = res.correctCount + " / " + res.totalGraded + " correct";
      var bandEl = $("rdGradeBand");
      bandEl.textContent = res.estBand ? ("Est. Band " + res.estBand) : "—";
      bandEl.className = "rd-band-badge" + (res.estBand && res.estBand < 7.0 ? " low" : "");
      if (res.keyImageUrl) {
        $("rdKeyImg").src = res.keyImageUrl;
      }
      renderAnswerSheet();
      if (res.loggedId) {
        toast("Graded & saved to Reading 7.0 log! (Band " + res.estBand + ")");
        loadLogs();
      } else {
        toast("Graded: " + res.correctCount + "/" + res.totalGraded);
      }
    }).catch(function (e) { toast(e.message, 4000); });
  }

  function loadLogs() {
    api("GET", "/api/reading/logs").then(function (d) {
      var st = d.stats || {};
      $("rdStats").textContent = "Target: Hold 7.0 · Logged: " + (st.totalLogs || 0) +
        (st.avgBand ? " · Avg Band: " + st.avgBand : "") +
        (st.topWeakTypes && st.topWeakTypes.length ? " · Weak: " + st.topWeakTypes.join(", ") : "");
      var host = $("rdLogsList");
      host.innerHTML = "";
      if (!d.logs || !d.logs.length) {
        host.innerHTML = '<p class="muted small">No Reading logs yet. Aim for 2–3 passages or 1 full test per week to hold 7.0.</p>';
        return;
      }
      d.logs.forEach(function (r) {
        var row = document.createElement("div");
        row.className = "rd-log-row";
        var left = document.createElement("div");
        var b = document.createElement("b");
        b.textContent = "Cam " + r.book + " · Test " + r.test_num + " (" + r.passage + ")";
        left.appendChild(b);
        var badge = document.createElement("span");
        badge.className = "rd-band-badge" + (r.est_band < 7.0 ? " low" : "");
        badge.style.marginLeft = "6px";
        badge.textContent = "Band " + r.est_band;
        left.appendChild(badge);
        var meta = document.createElement("div");
        meta.className = "rd-log-meta";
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
          api("DELETE", "/api/reading/logs/" + r.id).then(loadLogs).catch(function (e) { toast(e.message); });
        });
        row.appendChild(del);
        host.appendChild(row);
      });
    }).catch(function () {});
  }

  function submitManualLog() {
    var total = parseInt($("rdManPassage").selectedOptions[0].getAttribute("data-total"), 10) || 40;
    var book = parseInt($("rdManBook").value, 10) || 19;
    var testNum = parseInt($("rdManTest").value, 10) || 1;
    var passage = $("rdManPassage").value;
    var correct = parseInt($("rdManCorrect").value, 10) || 0;
    var weakTypes = Object.keys(state.selectedWeak).filter(function (k) { return state.selectedWeak[k]; }).join(", ");
    var notes = $("rdManNotes").value.trim();
    api("POST", "/api/reading/logs", {
      date: Hub.todayISO(),
      book: book,
      testNum: testNum,
      passage: passage,
      correctCount: correct,
      totalCount: total,
      weakTypes: weakTypes,
      notes: notes
    }).then(function (r) {
      toast("Reading logged! Est. Band " + r.estBand);
      $("rdManNotes").value = "";
      loadLogs();
    }).catch(function (e) { toast(e.message, 4000); });
  }

  function bindEvents() {
    $("rdTestSel").addEventListener("change", function () {
      if ($("rdTestSel").value) loadTest($("rdTestSel").value);
    });
    document.querySelectorAll("[data-rd-p]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.passageId = btn.getAttribute("data-rd-p");
        state.gradeResult = null;
        $("rdGradeBox").hidden = true;
        document.querySelectorAll("[data-rd-p]").forEach(function (b) {
          b.classList.toggle("active", b === btn);
        });
        resetTimer();
        renderPassagePane();
        renderAnswerSheet();
      });
    });

    $("rdTimerToggle").addEventListener("click", toggleTimer);
    $("rdTimerReset").addEventListener("click", resetTimer);
    $("rdViewText").addEventListener("click", function () { state.viewMode = "text"; renderPassagePane(); });
    $("rdViewPdf").addEventListener("click", function () { state.viewMode = "pdf"; renderPassagePane(); });
    $("rdHlBtn").addEventListener("click", highlightSelection);
    $("rdZoomSel").addEventListener("change", function (e) {
      state.zoomPct = parseInt(e.target.value, 10) || 100;
      renderPassagePane();
    });

    var qc = $("rdQuickChips");
    QUICK_VALUES.forEach(function (val) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "rd-qchip";
      b.textContent = val;
      b.addEventListener("click", function () {
        if (!state.activeQ) {
          toast("Click an answer box first.");
          return;
        }
        state.answers[state.activeQ] = val;
        renderAnswerSheet();
      });
      qc.appendChild(b);
    });

    $("rdGradeBtn").addEventListener("click", submitGrade);
    $("rdShowKeyBtn").addEventListener("click", function () {
      var img = $("rdKeyImg");
      if (!state.test || !state.test.keyImageUrl) return;
      img.src = state.test.keyImageUrl;
      img.hidden = !img.hidden;
    });
    $("rdManSubmit").addEventListener("click", submitManualLog);
    $("rdPopClose").addEventListener("click", closePop);
    $("rdPopSave").addEventListener("click", savePopToAnki);
    document.addEventListener("click", function (e) {
      var pop = $("rdPop");
      if (!pop.hidden && !pop.contains(e.target) && !e.target.closest(".rd-word")) closePop();
    });
  }

  function init() {
    Hub.setupTheme();
    var bookSel = $("rdManBook");
    for (var b = 19; b >= 7; b--) {
      var o = document.createElement("option");
      o.value = String(b);
      o.textContent = "Cam " + b;
      bookSel.appendChild(o);
    }
    renderWeakChips();
    bindEvents();
    api("GET", "/api/reading/catalog").then(function (cat) {
      state.catalog = cat;
      renderCatalog();
      var firstBook = (cat.books || []).find(function (x) { return x.book === 18; }) || (cat.books || [])[0];
      if (firstBook && firstBook.tests && firstBook.tests.length) {
        loadTest(firstBook.tests[0].id);
      }
    }).catch(function (e) {
      toast("Failed to load Reading catalog: " + e.message, 4000);
    });
    loadLogs();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
