/* Cambridge IELTS Reading Studio (CD-IELTS Interactive Mode + Legacy PDF/Text Answer Sheet) */
(function () {
  "use strict";

  var WEAK_TYPES = ["T/F/NG", "Y/N/NG", "Matching Headings", "Matching Info", "Summary", "MCQ"];
  var QUICK_VALUES = ["TRUE", "FALSE", "NOT GIVEN", "YES", "NO"];
  var LAST_KEY = "ielts-hub-reading-last";

  var state = {
    catalog: null,
    activeBook: 19,
    test: null,
    passageId: "p1",     // p1 | p2 | p3 | full
    viewMode: "auto",    // auto | text | pdf
    zoomPct: 100,
    answers: {},         // { qNum: str }
    activeQ: 1,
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

  function saveLast() {
    try {
      localStorage.setItem(LAST_KEY, JSON.stringify({
        book: state.activeBook,
        testId: state.test ? state.test.id : "",
        passageId: state.passageId
      }));
    } catch (e) {}
  }

  function loadLast() {
    try {
      var d = JSON.parse(localStorage.getItem(LAST_KEY) || "null");
      return (d && typeof d === "object") ? d : null;
    } catch (e) { return null; }
  }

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

  function isInteractiveMode() {
    var ps = currentPassages();
    if (!ps.length) return false;
    var allStruct = ps.every(function (p) { return !!(p.structured && Array.isArray(p.structured.questionGroups)); });
    if (!allStruct) return false;
    return state.viewMode !== "pdf";
  }

  function buildGradeMap() {
    var map = {};
    if (state.gradeResult && Array.isArray(state.gradeResult.items)) {
      state.gradeResult.items.forEach(function (it) { map[String(it.q)] = it; });
    }
    return map;
  }

  // ---- Timer ----------------------------------------------------------------

  function syncExamDictLock() {
    var pane = $("rdPassagePane");
    if (pane) pane.classList.toggle("is-timed", !!state.timerRunning);
    if (state.timerRunning) closePop();
    var sub = $("rdBannerSub");
    if (!sub) return;
    if (state.timerRunning) {
      sub.textContent = "⏱ Đang bấm giờ thi thật: đã khóa tra từ điển (chỉ dùng Highlight). Dừng timer để tra từ & lưu Anki.";
    } else if (isInteractiveMode()) {
      sub.textContent = "Chế độ CD-IELTS tương tác · Trái: bài đọc (click từ tra từ điển / tô highlight vàng) · Phải: câu hỏi trực tiếp.";
    } else {
      sub.textContent = "Goal: Hold Band 7.0 · Click words in Text mode to look up & save to Anki.";
    }
  }

  function resetTimer() {
    clearInterval(state.timerId);
    state.timerId = null;
    state.timerRunning = false;
    state.timerSec = state.passageId === "full" ? 60 * 60 : 20 * 60;
    $("rdTimerClock").textContent = fmtMMSS(state.timerSec);
    if (window.CD) CD.updateClockStyle($("rdTimerClock"), state.timerSec);
    $("rdTimerToggle").textContent = "Start timer";
    syncExamDictLock();
  }

  function toggleTimer() {
    if (state.timerRunning) {
      clearInterval(state.timerId);
      state.timerId = null;
      state.timerRunning = false;
      $("rdTimerToggle").textContent = "Resume";
      syncExamDictLock();
      return;
    }
    state.timerRunning = true;
    $("rdTimerToggle").textContent = "Pause";
    syncExamDictLock();
    state.timerId = setInterval(function () {
      state.timerSec -= 1;
      $("rdTimerClock").textContent = fmtMMSS(state.timerSec);
      if (window.CD) CD.updateClockStyle($("rdTimerClock"), state.timerSec);
      if (state.timerSec <= 0) {
        clearInterval(state.timerId);
        state.timerRunning = false;
        $("rdTimerToggle").textContent = "Time up!";
        syncExamDictLock();
        toast("Reading timer finished!");
      }
    }, 1000);
  }

  // ---- Dictionary + Highlight -----------------------------------------------

  function closePop() { $("rdPop").hidden = true; }

  function openWordPop(rawWord, el) {
    if (state.timerRunning) return;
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

  function unwrapMark(mark) {
    var parent = mark.parentNode;
    if (!parent) return;
    while (mark.firstChild) parent.insertBefore(mark.firstChild, mark);
    parent.removeChild(mark);
    parent.normalize();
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
      mark.title = "Click to remove highlight";
      mark.addEventListener("click", function (ev) {
        ev.stopPropagation();
        unwrapMark(mark);
      });
      range.surroundContents(mark);
      sel.removeAllRanges();
    } catch (e) {
      toast("Select within a single paragraph to highlight.");
    }
  }

  function clearAllHighlights() {
    var marks = $("rdPassagePane").querySelectorAll("mark.rd-hl");
    if (!marks.length) {
      toast("No highlights to clear.");
      return;
    }
    marks.forEach(unwrapMark);
    toast("Cleared " + marks.length + " highlight(s).");
  }

  function appendClickableWords(parent, text) {
    String(text || "").split(/\s+/).forEach(function (w, idx) {
      if (!w) return;
      if (idx > 0) parent.appendChild(document.createTextNode(" "));
      var sp = document.createElement("span");
      sp.className = "rd-word";
      sp.textContent = w;
      sp.addEventListener("click", function () {
        if (state.timerRunning) return;
        var sel = window.getSelection();
        if (sel && !sel.isCollapsed) return;
        openWordPop(w, sp);
      });
      parent.appendChild(sp);
    });
  }

  // ---- Rendering: Catalog ---------------------------------------------------

  function renderCatalog() {
    var books = (state.catalog && state.catalog.books) || [];
    var bookSel = $("rdBookSel");
    var testSel = $("rdTestSel");
    bookSel.innerHTML = "";
    testSel.innerHTML = "";
    if (!books.length) {
      $("rdEmptyState").hidden = false;
      $("rdStage").hidden = true;
      return;
    }
    if (!books.some(function (b) { return b.book === state.activeBook; })) {
      state.activeBook = books[books.length - 1].book;
    }

    books.slice().sort(function (a, b) { return b.book - a.book; }).forEach(function (b) {
      var opt = document.createElement("option");
      opt.value = String(b.book);
      var cnt = (b.tests || []).length;
      var hasStruct = (b.tests || []).some(function (t) { return t.hasStructured; });
      var hasText = (b.tests || []).some(function (t) { return t.hasText; });
      opt.textContent = "Cam " + b.book + " (" + cnt + "t" + (hasStruct ? " · ★CD" : (hasText ? " · Text" : "")) + ")";
      if (b.book === state.activeBook) opt.selected = true;
      bookSel.appendChild(opt);
    });

    var bookObj = books.find(function (b) { return b.book === state.activeBook; });
    (bookObj.tests || []).forEach(function (t) {
      var opt = document.createElement("option");
      opt.value = t.id;
      var modeTag = t.hasStructured ? " ★ CD-IELTS" : (t.hasText ? " (Text+PDF)" : " (PDF)");
      var kInfo = t.answerCount ? (t.answerCount + "Q key") : (t.hasAnswerKey ? "key img" : "no key");
      var aiInfo = t.aiKeyCount ? (" · " + t.aiKeyCount + " AI") : "";
      opt.textContent = t.title + modeTag + " · " + kInfo + aiInfo;
      if (state.test && state.test.id === t.id) opt.selected = true;
      testSel.appendChild(opt);
    });
  }

  // ---- Rendering: Left Pane (Passage ONLY in CD-IELTS / Text mode) ---------

  function renderPassagePane() {
    var pane = $("rdPassagePane");
    var qTextBox = $("rdQuestionsText");
    pane.innerHTML = "";
    qTextBox.hidden = true;
    qTextBox.textContent = "";

    var passages = currentPassages();
    if (!passages.length) return;

    var allStruct = passages.every(function (p) { return !!(p.structured && Array.isArray(p.structured.paragraphs)); });
    var canText = allStruct || passages.every(function (p) { return p.hasText && p.passageText; });
    var mode = state.viewMode === "auto" ? (canText ? "text" : "pdf") : state.viewMode;
    if (mode === "text" && !canText) mode = "pdf";

    $("rdViewText").textContent = allStruct ? "CD-IELTS" : "Text";
    $("rdViewText").disabled = !canText;
    $("rdViewText").classList.toggle("active", mode === "text");
    $("rdViewPdf").classList.toggle("active", mode === "pdf");
    $("rdHlBtn").hidden = mode !== "text";
    if ($("rdClearHlBtn")) $("rdClearHlBtn").hidden = mode !== "text";
    $("rdZoomSel").hidden = mode !== "pdf";

    var qTextAll = [];
    passages.forEach(function (p) {
      if (mode === "text" && p.structured && Array.isArray(p.structured.paragraphs)) {
        var st = p.structured;
        var head = document.createElement("div");
        head.className = "rd-art-head";
        var kicker = document.createElement("div");
        kicker.className = "rd-art-kicker";
        kicker.textContent = "Reading Passage " + p.part + " · Questions " + p.qStart + "–" + p.qEnd;
        head.appendChild(kicker);
        var title = document.createElement("h2");
        title.className = "rd-art-title";
        title.textContent = st.title || p.title;
        head.appendChild(title);
        if (st.subtitle) {
          var sub = document.createElement("p");
          sub.className = "rd-art-sub";
          sub.textContent = st.subtitle;
          head.appendChild(sub);
        }
        pane.appendChild(head);

        var body = document.createElement("div");
        body.className = "rd-text-body";
        st.paragraphs.forEach(function (para) {
          var row = document.createElement("div");
          row.className = "rd-art-para";
          if (para.label) {
            var lbl = document.createElement("span");
            lbl.className = "rd-art-label";
            lbl.textContent = para.label;
            row.appendChild(lbl);
          }
          var txtEl = document.createElement("div");
          txtEl.className = "rd-art-text";
          appendClickableWords(txtEl, para.text);
          row.appendChild(txtEl);
          body.appendChild(row);
        });
        pane.appendChild(body);
      } else if (mode === "text") {
        var h = document.createElement("h3");
        h.className = "rd-passage-title";
        h.textContent = "Passage " + p.part + " · " + p.title + " (Q" + p.qStart + "–" + p.qEnd + ")";
        pane.appendChild(h);
        var wrap = document.createElement("div");
        wrap.className = "rd-text-body";
        p.passageText.split(/\n\s*\n/).forEach(function (para) {
          var clean = para.trim();
          if (!clean) return;
          var pel = document.createElement("p");
          pel.className = "rd-para";
          appendClickableWords(pel, clean);
          wrap.appendChild(pel);
        });
        pane.appendChild(wrap);
        if (p.questionsText) {
          qTextAll.push("--- Passage " + p.part + " Questions ---\n" + p.questionsText);
        }
      } else {
        var hp = document.createElement("h3");
        hp.className = "rd-passage-title";
        hp.textContent = "Passage " + p.part + " · " + p.title + " (Q" + p.qStart + "–" + p.qEnd + ")";
        pane.appendChild(hp);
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

    if (mode === "text" && !allStruct && qTextAll.length) {
      qTextBox.textContent = qTextAll.join("\n\n");
      qTextBox.hidden = false;
    }

    if (state.test) {
      $("rdBannerTitle").textContent = state.test.title + " · " +
        (state.passageId === "full" ? "Full Test (Q1–40)" : ("Passage " + state.passageId[1]));
      syncExamDictLock();
      if ($("rdKeyMeta")) {
        $("rdKeyMeta").textContent = state.test.answerCount
          ? ("Key: " + state.test.answerCount + "/40")
          : "No parsed key";
      }
    }
  }

  // ---- Rendering: Right Pane (CD-IELTS Interactive Questions) ---------------

  function makeAiBadge() {
    var b = document.createElement("span");
    b.className = "rd-ai-tag";
    b.textContent = "AI";
    b.title = "Đáp án được bổ sung/kiểm tra bằng AI — đối chiếu thêm với Key Image nếu cần";
    return b;
  }

  function makeFeedbackSpan(g, cls) {
    if (!g || g.ok === null || g.ok === undefined) return null;
    var sp = document.createElement("span");
    sp.className = cls + (g.ok ? " ok" : " miss");
    sp.textContent = g.ok ? "✓" : ("✗ Key: " + g.expected);
    if (g.aiChecked) sp.appendChild(makeAiBadge());
    return sp;
  }

  function setActiveHighlight(qNum) {
    state.activeQ = qNum;
    document.querySelectorAll("#rdInteractivePane .active-q").forEach(function (el) {
      el.classList.remove("active-q");
    });
    document.querySelectorAll('#rdInteractivePane [data-q="' + qNum + '"]').forEach(function (el) {
      if (el.classList.contains("rd-iq-item") || el.classList.contains("rd-blank-wrap")) {
        el.classList.add("active-q");
      }
    });
    renderBottomNav();
  }

  function renderWordBankBox(options) {
    var wb = document.createElement("div");
    wb.className = "rd-wordbank";
    (options || []).forEach(function (o) {
      var item = document.createElement("div");
      item.className = "rd-wb-item";
      var k = document.createElement("span");
      k.className = "rd-wb-key";
      k.textContent = String(o.key || "");
      var t = document.createElement("span");
      t.textContent = String(o.text || "");
      item.appendChild(k);
      item.appendChild(t);
      wb.appendChild(item);
    });
    return wb;
  }

  function renderBodyWithInlineControls(bodyText, gType, options, gradeMap, inlineInputs) {
    var box = document.createElement("div");
    box.className = "rd-cd-box";
    var lines = String(bodyText || "").split(/\n/);
    lines.forEach(function (rawLine) {
      var line = rawLine.trim();
      if (!line) return;
      var p = document.createElement("div");
      var isBullet = line.indexOf("•") === 0 || line.indexOf("- ") === 0;
      p.className = "rd-cd-line" + (isBullet ? " is-bullet" : "");
      if (isBullet) line = line.replace(/^[•\-]\s*/, "");

      // Split on {{qNum}} placeholders
      var re = /\{\{(\d+)\}\}/g;
      var lastIdx = 0;
      var m;
      while ((m = re.exec(line)) !== null) {
        if (m.index > lastIdx) {
          p.appendChild(document.createTextNode(line.slice(lastIdx, m.index)));
        }
        var qNum = parseInt(m[1], 10);
        var g = gradeMap[String(qNum)];
        var wrap = document.createElement("span");
        wrap.className = "rd-blank-wrap" +
          (state.activeQ === qNum ? " active-q" : "") +
          (g && g.ok === true ? " ok" : "") +
          (g && g.ok === false ? " miss" : "");
        wrap.setAttribute("data-q", String(qNum));

        var numBadge = document.createElement("span");
        numBadge.className = "rd-blank-num";
        numBadge.textContent = String(qNum);
        wrap.appendChild(numBadge);

        if (gType === "summary_wordbank") {
          var sel = document.createElement("select");
          sel.className = "rd-inline-sel";
          sel.setAttribute("data-q", String(qNum));
          sel.setAttribute("aria-label", "Question " + qNum);
          var emptyOpt = document.createElement("option");
          emptyOpt.value = "";
          emptyOpt.textContent = "—";
          sel.appendChild(emptyOpt);
          (options || []).forEach(function (o) {
            var opt = document.createElement("option");
            opt.value = String(o.key || "");
            opt.textContent = o.key + " · " + o.text;
            if (String(state.answers[qNum] || "").toUpperCase() === String(o.key || "").toUpperCase()) {
              opt.selected = true;
            }
            sel.appendChild(opt);
          });
          sel.addEventListener("focus", function () { setActiveHighlight(qNum); });
          sel.addEventListener("change", function () {
            state.answers[qNum] = sel.value;
            setActiveHighlight(qNum);
          });
          wrap.appendChild(sel);
        } else {
          var inp = document.createElement("input");
          inp.type = "text";
          inp.className = "rd-inline-inp";
          inp.setAttribute("data-q", String(qNum));
          inp.setAttribute("autocomplete", "off");
          inp.setAttribute("spellcheck", "false");
          inp.setAttribute("aria-label", "Question " + qNum);
          inp.value = state.answers[qNum] || "";
          inp.addEventListener("focus", function () { setActiveHighlight(qNum); });
          inp.addEventListener("input", function () {
            state.answers[qNum] = inp.value;
            renderBottomNav();
          });
          inp.addEventListener("keydown", function (e) {
            if (e.key === "Enter") {
              e.preventDefault();
              var pos = inlineInputs.indexOf(inp);
              if (pos >= 0 && pos + 1 < inlineInputs.length) inlineInputs[pos + 1].focus();
            }
          });
          inlineInputs.push(inp);
          wrap.appendChild(inp);
        }

        p.appendChild(wrap);
        var fb = makeFeedbackSpan(g, "rd-inline-fb");
        if (fb) p.appendChild(fb);
        lastIdx = m.index + m[0].length;
      }
      if (lastIdx < line.length) {
        p.appendChild(document.createTextNode(line.slice(lastIdx)));
      }
      box.appendChild(p);
    });
    return box;
  }

  function renderInteractivePane() {
    var host = $("rdInteractivePane");
    host.innerHTML = "";
    var gradeMap = buildGradeMap();
    var inlineInputs = [];

    currentPassages().forEach(function (p) {
      var st = p.structured;
      if (!st || !Array.isArray(st.questionGroups)) return;

      st.questionGroups.forEach(function (grp) {
        var card = document.createElement("div");
        card.className = "rd-qgroup";

        var head = document.createElement("h3");
        head.className = "rd-qgroup-head";
        head.textContent = grp.heading || ("Questions " + grp.qStart + "–" + grp.qEnd);
        card.appendChild(head);

        if (grp.instructions) {
          var instr = document.createElement("p");
          instr.className = "rd-qgroup-instr";
          instr.textContent = grp.instructions;
          card.appendChild(instr);
        }

        var gType = grp.type || "";

        if (gType === "tfng" || gType === "ynng") {
          var choices = gType === "tfng" ? ["TRUE", "FALSE", "NOT GIVEN"] : ["YES", "NO", "NOT GIVEN"];
          (grp.items || []).forEach(function (it) {
            var qNum = Number(it.q);
            var g = gradeMap[String(qNum)];
            var itemEl = document.createElement("div");
            itemEl.className = "rd-iq-item" +
              (state.activeQ === qNum ? " active-q" : "") +
              (g && g.ok === true ? " ok" : "") +
              (g && g.ok === false ? " miss" : "");
            itemEl.setAttribute("data-q", String(qNum));

            var stem = document.createElement("div");
            stem.className = "rd-iq-stem";
            var badge = document.createElement("span");
            badge.className = "rd-qnum-badge";
            badge.textContent = String(qNum);
            var txt = document.createElement("span");
            txt.className = "rd-iq-stem-txt";
            txt.textContent = String(it.text || "");
            stem.appendChild(badge);
            stem.appendChild(txt);
            itemEl.appendChild(stem);

            var row = document.createElement("div");
            row.className = "rd-tf-row";
            var cur = String(state.answers[qNum] || "").trim().toUpperCase();
            choices.forEach(function (choice) {
              var btn = document.createElement("button");
              btn.type = "button";
              btn.className = "rd-tf-btn" + (cur === choice ? " selected" : "");
              btn.textContent = choice;
              btn.addEventListener("click", function () {
                if (String(state.answers[qNum] || "").toUpperCase() === choice) {
                  delete state.answers[qNum];
                } else {
                  state.answers[qNum] = choice;
                }
                row.querySelectorAll(".rd-tf-btn").forEach(function (b) {
                  b.classList.toggle("selected", b.textContent === String(state.answers[qNum] || "").toUpperCase());
                });
                setActiveHighlight(qNum);
              });
              row.appendChild(btn);
            });
            itemEl.appendChild(row);

            var fb = makeFeedbackSpan(g, "rd-item-fb");
            if (fb) itemEl.appendChild(fb);
            card.appendChild(itemEl);
          });
        } else if (gType === "fill_blank" || gType === "summary_wordbank") {
          var box = renderBodyWithInlineControls(grp.body, gType, grp.options, gradeMap, inlineInputs);
          if (grp.boxTitle) {
            var bt = document.createElement("div");
            bt.className = "rd-cd-box-title";
            bt.textContent = grp.boxTitle;
            box.insertBefore(bt, box.firstChild);
          }
          card.appendChild(box);
          if (gType === "summary_wordbank" && Array.isArray(grp.options) && grp.options.length) {
            card.appendChild(renderWordBankBox(grp.options));
          }
        } else if (gType === "mcq_single") {
          (grp.items || []).forEach(function (it) {
            var qNum = Number(it.q);
            var g = gradeMap[String(qNum)];
            var itemEl = document.createElement("div");
            itemEl.className = "rd-iq-item" +
              (state.activeQ === qNum ? " active-q" : "") +
              (g && g.ok === true ? " ok" : "") +
              (g && g.ok === false ? " miss" : "");
            itemEl.setAttribute("data-q", String(qNum));

            var stem = document.createElement("div");
            stem.className = "rd-iq-stem";
            var badge = document.createElement("span");
            badge.className = "rd-qnum-badge";
            badge.textContent = String(qNum);
            var txt = document.createElement("span");
            txt.className = "rd-iq-stem-txt";
            txt.textContent = String(it.text || "");
            stem.appendChild(badge);
            stem.appendChild(txt);
            itemEl.appendChild(stem);

            var optsEl = document.createElement("div");
            optsEl.className = "rd-mcq-opts";
            var cur = String(state.answers[qNum] || "").toUpperCase();
            (it.options || []).forEach(function (o) {
              var optBtn = document.createElement("button");
              optBtn.type = "button";
              var okKey = String(o.key || "").toUpperCase();
              optBtn.className = "rd-mcq-opt" + (cur === okKey ? " selected" : "");
              var kEl = document.createElement("span");
              kEl.className = "rd-mcq-key";
              kEl.textContent = okKey;
              var tEl = document.createElement("span");
              tEl.textContent = String(o.text || "");
              optBtn.appendChild(kEl);
              optBtn.appendChild(tEl);
              optBtn.addEventListener("click", function () {
                if (String(state.answers[qNum] || "").toUpperCase() === okKey) {
                  delete state.answers[qNum];
                } else {
                  state.answers[qNum] = okKey;
                }
                optsEl.querySelectorAll(".rd-mcq-opt").forEach(function (b) {
                  var bk = b.querySelector(".rd-mcq-key").textContent;
                  b.classList.toggle("selected", bk === String(state.answers[qNum] || "").toUpperCase());
                });
                setActiveHighlight(qNum);
              });
              optsEl.appendChild(optBtn);
            });
            itemEl.appendChild(optsEl);

            var fb = makeFeedbackSpan(g, "rd-item-fb");
            if (fb) itemEl.appendChild(fb);
            card.appendChild(itemEl);
          });
        } else if (gType === "mcq_multi") {
          var slots = (grp.multiSlots || []).map(Number).filter(Boolean).sort(function (a, b) { return a - b; });
          var maxPick = slots.length || 2;
          var anyMiss = slots.some(function (sq) { return gradeMap[String(sq)] && gradeMap[String(sq)].ok === false; });
          var allOk = slots.length > 0 && slots.every(function (sq) { return gradeMap[String(sq)] && gradeMap[String(sq)].ok === true; });

          var wrapEl = document.createElement("div");
          wrapEl.className = "rd-iq-item" +
            (slots.indexOf(state.activeQ) >= 0 ? " active-q" : "") +
            (allOk ? " ok" : (anyMiss ? " miss" : ""));
          if (slots.length) wrapEl.setAttribute("data-q", String(slots[0]));

          if (grp.prompt) {
            var pr = document.createElement("div");
            pr.className = "rd-iq-stem";
            var badges = document.createElement("span");
            badges.className = "rd-qnum-badge";
            badges.textContent = slots.join("–");
            var prt = document.createElement("span");
            prt.className = "rd-iq-stem-txt";
            prt.style.fontWeight = "600";
            prt.textContent = grp.prompt;
            pr.appendChild(badges);
            pr.appendChild(prt);
            wrapEl.appendChild(pr);
          }

          var picked = [];
          slots.forEach(function (sq) {
            var v = String(state.answers[sq] || "").toUpperCase();
            if (v && picked.indexOf(v) < 0) picked.push(v);
          });

          var optsMulti = document.createElement("div");
          optsMulti.className = "rd-mcq-opts";
          (grp.options || []).forEach(function (o) {
            var okKey = String(o.key || "").toUpperCase();
            var optBtn = document.createElement("button");
            optBtn.type = "button";
            optBtn.className = "rd-mcq-opt" + (picked.indexOf(okKey) >= 0 ? " selected" : "");
            var kEl = document.createElement("span");
            kEl.className = "rd-mcq-key";
            kEl.textContent = okKey;
            var tEl = document.createElement("span");
            tEl.textContent = String(o.text || "");
            optBtn.appendChild(kEl);
            optBtn.appendChild(tEl);
            optBtn.addEventListener("click", function () {
              var curPicked = [];
              slots.forEach(function (sq) {
                var v = String(state.answers[sq] || "").toUpperCase();
                if (v && curPicked.indexOf(v) < 0) curPicked.push(v);
              });
              var idx = curPicked.indexOf(okKey);
              if (idx >= 0) {
                curPicked.splice(idx, 1);
              } else {
                if (curPicked.length >= maxPick) {
                  toast("Select only " + maxPick + " options (uncheck one first).");
                  return;
                }
                curPicked.push(okKey);
                curPicked.sort();
              }
              slots.forEach(function (sq, i) {
                if (curPicked[i]) state.answers[sq] = curPicked[i];
                else delete state.answers[sq];
              });
              optsMulti.querySelectorAll(".rd-mcq-opt").forEach(function (b) {
                var bk = b.querySelector(".rd-mcq-key").textContent;
                b.classList.toggle("selected", curPicked.indexOf(bk) >= 0);
              });
              setActiveHighlight(slots[0]);
            });
            optsMulti.appendChild(optBtn);
          });
          wrapEl.appendChild(optsMulti);

          slots.forEach(function (sq) {
            var g = gradeMap[String(sq)];
            var fb = makeFeedbackSpan(g, "rd-item-fb");
            if (fb) {
              fb.insertBefore(document.createTextNode("Q" + sq + ": "), fb.firstChild);
              wrapEl.appendChild(fb);
            }
          });
          card.appendChild(wrapEl);
        } else if (gType === "matching") {
          var opts = grp.options || [];
          var hasDescriptions = opts.some(function (o) {
            var tx = String(o.text || "").trim();
            return tx && !/^paragraph\s+[a-z]$/i.test(tx) && tx.toLowerCase() !== String(o.key || "").toLowerCase();
          });
          if (hasDescriptions && opts.length) {
            var wbBox = renderWordBankBox(opts);
            wbBox.style.marginTop = "0";
            wbBox.style.marginBottom = "10px";
            card.appendChild(wbBox);
          }

          (grp.items || []).forEach(function (it) {
            var qNum = Number(it.q);
            var g = gradeMap[String(qNum)];
            var itemEl = document.createElement("div");
            itemEl.className = "rd-iq-item" +
              (state.activeQ === qNum ? " active-q" : "") +
              (g && g.ok === true ? " ok" : "") +
              (g && g.ok === false ? " miss" : "");
            itemEl.setAttribute("data-q", String(qNum));

            var stem = document.createElement("div");
            stem.className = "rd-iq-stem";
            var badge = document.createElement("span");
            badge.className = "rd-qnum-badge";
            badge.textContent = String(qNum);
            var txt = document.createElement("span");
            txt.className = "rd-iq-stem-txt";
            txt.textContent = String(it.text || "");
            stem.appendChild(badge);
            stem.appendChild(txt);
            itemEl.appendChild(stem);

            var mRow = document.createElement("div");
            mRow.className = "rd-match-row";
            var sWrap = document.createElement("span");
            sWrap.className = "rd-match-sel-wrap";
            var sel = document.createElement("select");
            sel.className = "rd-match-sel";
            sel.setAttribute("data-q", String(qNum));
            sel.setAttribute("aria-label", "Question " + qNum);
            var emptyOpt = document.createElement("option");
            emptyOpt.value = "";
            emptyOpt.textContent = "Choose…";
            sel.appendChild(emptyOpt);
            opts.forEach(function (o) {
              var opt = document.createElement("option");
              opt.value = String(o.key || "");
              opt.textContent = hasDescriptions ? (o.key + " · " + o.text) : String(o.text || o.key);
              if (String(state.answers[qNum] || "").toLowerCase() === String(o.key || "").toLowerCase()) {
                opt.selected = true;
              }
              sel.appendChild(opt);
            });
            sel.addEventListener("focus", function () { setActiveHighlight(qNum); });
            sel.addEventListener("change", function () {
              if (sel.value) state.answers[qNum] = sel.value;
              else delete state.answers[qNum];
              setActiveHighlight(qNum);
            });
            sWrap.appendChild(sel);
            mRow.appendChild(sWrap);

            var fb = makeFeedbackSpan(g, "rd-inline-fb");
            if (fb) mRow.appendChild(fb);
            itemEl.appendChild(mRow);
            card.appendChild(itemEl);
          });
        }

        host.appendChild(card);
      });
    });
  }

  // ---- Rendering: Bottom Navigator ------------------------------------------

  function renderBottomNav() {
    var range = activeRange();
    var qsHost = $("rdBottomQs");
    var flagBtn = $("rdFlagBtn");
    var prevBtn = $("rdBotPrev");
    var nextBtn = $("rdBotNext");
    if (!qsHost) return;
    qsHost.innerHTML = "";

    var gradeMap = buildGradeMap();
    var flagKey = state.test ? state.test.id : "reading";
    var flags = window.CD ? CD.getFlagSet(flagKey) : {};

    if (!state.activeQ || state.activeQ < range[0] || state.activeQ > range[1]) {
      state.activeQ = range[0];
    }

    var answeredCnt = 0;
    for (var q = range[0]; q <= range[1]; q++) {
      (function (qn) {
        var val = String(state.answers[qn] || "").trim();
        if (val) answeredCnt++;
        var g = gradeMap[String(qn)];
        var cls = "cd-qbox";
        if (g && g.ok === true) cls += " ok";
        else if (g && g.ok === false) cls += " miss";
        else if (val) cls += " answered";
        if (state.activeQ === qn) cls += " current";
        if (flags[String(qn)]) cls += " flagged";

        var b = document.createElement("button");
        b.type = "button";
        b.className = cls;
        b.textContent = String(qn);
        b.title = "Question " + qn + (flags[String(qn)] ? " (flagged)" : "");
        b.addEventListener("click", function () { focusQuestion(qn); });
        b.addEventListener("contextmenu", function (e) {
          e.preventDefault();
          if (window.CD) CD.toggleFlag(flagKey, qn);
          renderBottomNav();
        });
        qsHost.appendChild(b);
      })(q);
    }

    var total = range[1] - range[0] + 1;
    var sumEl = $("rdAnsweredSummary");
    if (sumEl) sumEl.textContent = answeredCnt + " / " + total + " answered";

    if (flagBtn) {
      var isFlag = !!flags[String(state.activeQ)];
      flagBtn.classList.toggle("active", isFlag);
      flagBtn.textContent = isFlag ? "★ Flagged" : "☆ Flag";
    }
    if (prevBtn) prevBtn.disabled = state.activeQ <= range[0];
    if (nextBtn) nextBtn.disabled = state.activeQ >= range[1];
  }

  function focusQuestion(qNum) {
    state.activeQ = qNum;
    if (isInteractiveMode()) {
      var target = document.querySelector('#rdInteractivePane [data-q="' + qNum + '"]');
      if (target) {
        target.scrollIntoView({ block: "center", behavior: "smooth" });
        var focusable = target.querySelector("input, select, button");
        if (focusable && (focusable.tagName === "INPUT" || focusable.tagName === "SELECT")) {
          focusable.focus({ preventScroll: true });
        }
      }
      setActiveHighlight(qNum);
      return;
    }
    var inp = document.querySelector('.rd-ans-input[data-q="' + qNum + '"]');
    if (inp) {
      inp.focus();
      inp.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
    document.querySelectorAll(".rd-ans-cell").forEach(function (c) {
      c.classList.toggle("active", Number(c.getAttribute("data-q")) === qNum);
    });
    renderBottomNav();
  }

  // ---- Rendering: Right Pane (Legacy PDF/Text Answer Sheet OR Interactive) --

  function renderAnswerSheet() {
    var interactive = isInteractiveMode();
    var intPane = $("rdInteractivePane");
    var legPane = $("rdLegacySheetPane");
    if (intPane) intPane.hidden = !interactive;
    if (legPane) legPane.hidden = interactive;

    if (interactive) {
      renderInteractivePane();
    } else {
      var range = activeRange();
      var grid = $("rdAnsGrid");
      grid.innerHTML = "";
      var gradeMap = buildGradeMap();
      for (var q = range[0]; q <= range[1]; q++) {
        (function (qNum) {
          var cell = document.createElement("div");
          var g = gradeMap[String(qNum)];
          cell.className = "rd-ans-cell" +
            (state.activeQ === qNum ? " active" : "") +
            (g && g.ok === true ? " ok" : "") +
            (g && g.ok === false ? " miss" : "");
          cell.setAttribute("data-q", String(qNum));
          var lbl = document.createElement("span");
          lbl.className = "rd-qnum";
          lbl.textContent = String(qNum);
          var inp = document.createElement("input");
          inp.type = "text";
          inp.className = "rd-ans-input";
          inp.setAttribute("data-q", String(qNum));
          inp.value = state.answers[qNum] || "";
          inp.placeholder = g && g.expected ? g.expected : "…";
          inp.setAttribute("aria-label", "Question " + qNum);
          if (g && g.ok === false) inp.title = "Expected: " + g.expected + (g.aiChecked ? " (AI-checked)" : "");
          inp.addEventListener("focus", function () {
            state.activeQ = qNum;
            grid.querySelectorAll(".rd-ans-cell").forEach(function (c) { c.classList.remove("active"); });
            cell.classList.add("active");
            renderBottomNav();
          });
          inp.addEventListener("input", function () {
            state.answers[qNum] = inp.value;
            renderBottomNav();
          });
          inp.addEventListener("keydown", function (e) {
            if (e.key === "Enter") {
              e.preventDefault();
              if (qNum < range[1]) focusQuestion(qNum + 1);
            }
          });
          cell.appendChild(lbl);
          cell.appendChild(inp);
          if (g && g.aiChecked) cell.appendChild(makeAiBadge());
          grid.appendChild(cell);
        })(q);
      }
    }

    var canGrade = !!(state.test && state.test.hasAnswerKey && state.test.answerCount > 0);
    $("rdGradeBtn").disabled = !canGrade;
    $("rdTopSubmitBtn").disabled = !canGrade;
    $("rdGradeBtn").textContent = canGrade ? "Submit & Auto-Grade" : "No parsed key (use manual log)";
    $("rdShowKeyBtn").hidden = !(state.test && state.test.keyImageUrl);
    renderBottomNav();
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

  function loadTest(testId, keepPassage) {
    state.gradeResult = null;
    state.answers = {};
    if (!keepPassage) state.passageId = state.passageId || "p1";
    var range = activeRange();
    state.activeQ = range[0];
    $("rdGradeBox").hidden = true;
    $("rdKeyImg").hidden = true;
    $("rdEmptyState").hidden = true;
    $("rdStage").hidden = false;
    api("GET", "/api/reading/tests/" + encodeURIComponent(testId)).then(function (data) {
      state.test = data;
      state.activeBook = data.book;
      state.viewMode = "auto";
      saveLast();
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
    if (!state.test || !state.test.hasAnswerKey || !state.test.answerCount) return;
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
      $("rdGradeScore").textContent = res.correctCount + " / " + res.totalGraded + " correct";
      var bandEl = $("rdGradeBand");
      bandEl.textContent = res.estBand ? ("Est. Band " + res.estBand) : "—";
      bandEl.className = "rd-band-badge" + (res.estBand && res.estBand < 7.0 ? " low" : "");
      if (res.keyImageUrl) $("rdKeyImg").src = res.keyImageUrl;
      renderAnswerSheet();
      $("rdGradeBox").scrollIntoView({ behavior: "smooth", block: "nearest" });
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
    $("rdBookSel").addEventListener("change", function () {
      var bnum = parseInt($("rdBookSel").value, 10);
      if (isNaN(bnum)) return;
      state.activeBook = bnum;
      var books = (state.catalog && state.catalog.books) || [];
      var bo = books.find(function (x) { return x.book === bnum; });
      if (bo && bo.tests && bo.tests.length) loadTest(bo.tests[0].id, true);
      else renderCatalog();
    });
    $("rdTestSel").addEventListener("change", function () {
      if ($("rdTestSel").value) loadTest($("rdTestSel").value, true);
    });
    document.querySelectorAll("[data-rd-p]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.passageId = btn.getAttribute("data-rd-p");
        state.gradeResult = null;
        var range = activeRange();
        state.activeQ = range[0];
        $("rdGradeBox").hidden = true;
        document.querySelectorAll("[data-rd-p]").forEach(function (b) {
          b.classList.toggle("active", b === btn);
        });
        saveLast();
        resetTimer();
        renderPassagePane();
        renderAnswerSheet();
      });
    });

    $("rdTimerToggle").addEventListener("click", toggleTimer);
    $("rdTimerReset").addEventListener("click", resetTimer);
    $("rdViewText").addEventListener("click", function () {
      state.viewMode = "text";
      renderPassagePane();
      renderAnswerSheet();
    });
    $("rdViewPdf").addEventListener("click", function () {
      state.viewMode = "pdf";
      renderPassagePane();
      renderAnswerSheet();
    });
    $("rdHlBtn").addEventListener("click", highlightSelection);
    if ($("rdClearHlBtn")) $("rdClearHlBtn").addEventListener("click", clearAllHighlights);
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
    $("rdTopSubmitBtn").addEventListener("click", submitGrade);
    $("rdShowKeyBtn").addEventListener("click", function () {
      var img = $("rdKeyImg");
      if (!state.test || !state.test.keyImageUrl) return;
      img.src = state.test.keyImageUrl;
      img.hidden = !img.hidden;
    });
    $("rdFlagBtn").addEventListener("click", function () {
      if (!state.test || !state.activeQ || !window.CD) return;
      CD.toggleFlag(state.test.id, state.activeQ);
      renderBottomNav();
    });
    $("rdBotPrev").addEventListener("click", function () {
      var r = activeRange();
      if (state.activeQ > r[0]) focusQuestion(state.activeQ - 1);
    });
    $("rdBotNext").addEventListener("click", function () {
      var r = activeRange();
      if (state.activeQ < r[1]) focusQuestion(state.activeQ + 1);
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
    if (window.CD) {
      CD.initSplitter($("rdSplit"), $("rdDivider"), "ielts-hub-split-reading");
      CD.initFontScale($("rdFontDec"), $("rdFontInc"), $("rdFontReset"), $("rdRoot"), "ielts-hub-font-reading");
    }
    api("GET", "/api/reading/catalog").then(function (cat) {
      state.catalog = cat;
      var books = (cat.books || []).slice().sort(function (a, b) { return b.book - a.book; });
      if (!books.length) {
        renderCatalog();
        return;
      }
      var saved = loadLast();
      var chosenTestId = "";
      if (saved && saved.testId) {
        var found = books.some(function (bk) {
          return (bk.tests || []).some(function (t) { return t.id === saved.testId; });
        });
        if (found) {
          chosenTestId = saved.testId;
          state.activeBook = saved.book;
          if (["p1", "p2", "p3", "full"].indexOf(saved.passageId) >= 0) {
            state.passageId = saved.passageId;
          }
        }
      }
      if (!chosenTestId && books[0].tests && books[0].tests.length) {
        state.activeBook = books[0].book;
        chosenTestId = books[0].tests[0].id;
      }
      renderCatalog();
      if (chosenTestId) loadTest(chosenTestId, true);
    }).catch(function (e) {
      toast("Failed to load Reading catalog: " + e.message, 4000);
    });
    loadLogs();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
