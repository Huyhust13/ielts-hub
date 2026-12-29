/* Shared CD-IELTS UI utilities: resizable splitter, font-size scaler, question flags, timer coloring. */
(function () {
  "use strict";

  var SCALES = [0.9, 1.0, 1.12, 1.25];

  function safeGet(store, key) {
    try { return store.getItem(key); } catch (e) { return null; }
  }
  function safeSet(store, key, val) {
    try { store.setItem(key, val); } catch (e) {}
  }

  function initSplitter(splitEl, dividerEl, storageKey) {
    if (!splitEl || !dividerEl) return;
    var saved = parseFloat(safeGet(localStorage, storageKey) || "");
    if (!isNaN(saved) && saved >= 30 && saved <= 72) {
      splitEl.style.setProperty("--cd-left", saved + "%");
    }

    var dragging = false;

    function updatePct(clientX) {
      var rect = splitEl.getBoundingClientRect();
      if (!rect.width) return;
      var pct = ((clientX - rect.left) / rect.width) * 100;
      pct = Math.max(30, Math.min(72, Math.round(pct * 10) / 10));
      splitEl.style.setProperty("--cd-left", pct + "%");
      safeSet(localStorage, storageKey, String(pct));
    }

    function onMove(e) {
      if (!dragging) return;
      var cx = e.touches && e.touches[0] ? e.touches[0].clientX : e.clientX;
      updatePct(cx);
    }

    function onUp() {
      if (!dragging) return;
      dragging = false;
      dividerEl.classList.remove("dragging");
      document.body.style.cursor = "";
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
      document.removeEventListener("touchmove", onMove);
      document.removeEventListener("touchend", onUp);
    }

    function start(e) {
      dragging = true;
      dividerEl.classList.add("dragging");
      document.body.style.cursor = "col-resize";
      e.preventDefault();
      document.addEventListener("mousemove", onMove);
      document.addEventListener("mouseup", onUp);
      document.addEventListener("touchmove", onMove, { passive: false });
      document.addEventListener("touchend", onUp);
    }

    dividerEl.addEventListener("mousedown", start);
    dividerEl.addEventListener("touchstart", start, { passive: false });
    dividerEl.addEventListener("dblclick", function () {
      splitEl.style.setProperty("--cd-left", "50%");
      safeSet(localStorage, storageKey, "50");
    });
  }

  function initFontScale(decBtn, incBtn, resetBtn, targetEl, storageKey) {
    if (!targetEl) return;
    var idx = parseInt(safeGet(localStorage, storageKey) || "1", 10);
    if (isNaN(idx) || idx < 0 || idx >= SCALES.length) idx = 1;

    function apply() {
      targetEl.style.setProperty("--cd-font-scale", String(SCALES[idx]));
      safeSet(localStorage, storageKey, String(idx));
      if (resetBtn) resetBtn.textContent = Math.round(SCALES[idx] * 100) + "%";
    }
    apply();

    if (decBtn) decBtn.addEventListener("click", function () {
      idx = Math.max(0, idx - 1);
      apply();
    });
    if (incBtn) incBtn.addEventListener("click", function () {
      idx = Math.min(SCALES.length - 1, idx + 1);
      apply();
    });
    if (resetBtn) resetBtn.addEventListener("click", function () {
      idx = 1;
      apply();
    });
  }

  function getFlagSet(key) {
    try {
      var arr = JSON.parse(safeGet(sessionStorage, "cd-flags-" + key) || "[]");
      var map = {};
      if (Array.isArray(arr)) arr.forEach(function (q) { map[String(q)] = true; });
      return map;
    } catch (e) {
      return {};
    }
  }

  function toggleFlag(key, qNum) {
    var map = getFlagSet(key);
    var qs = String(qNum);
    if (map[qs]) delete map[qs];
    else map[qs] = true;
    safeSet(sessionStorage, "cd-flags-" + key, JSON.stringify(Object.keys(map)));
    return !!map[qs];
  }

  function updateClockStyle(clockEl, secRemaining) {
    if (!clockEl) return;
    clockEl.classList.remove("warn", "danger");
    if (secRemaining <= 60) clockEl.classList.add("danger");
    else if (secRemaining <= 300) clockEl.classList.add("warn");
  }

  window.CD = {
    initSplitter: initSplitter,
    initFontScale: initFontScale,
    getFlagSet: getFlagSet,
    toggleFlag: toggleFlag,
    updateClockStyle: updateClockStyle
  };
})();
