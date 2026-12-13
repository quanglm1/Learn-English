// Small progressive enhancements; every page works without JavaScript.
document.addEventListener("DOMContentLoaded", () => {
  // Live value next to score sliders
  document.querySelectorAll("input[type=range][data-out]").forEach((el) => {
    const out = document.getElementById(el.dataset.out);
    const sync = () => { if (out) out.textContent = Number(el.value).toFixed(1); };
    el.addEventListener("input", sync);
    sync();
  });

  // Copy buttons
  document.querySelectorAll("[data-copy]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const src = document.getElementById(btn.dataset.copy);
      if (!src) return;
      try {
        await navigator.clipboard.writeText(src.value || src.textContent);
      } catch (e) {
        src.select();
        document.execCommand("copy");
      }
      const old = btn.textContent;
      btn.textContent = "✔ Đã copy";
      setTimeout(() => { btn.textContent = old; }, 1500);
    });
  });

  // Links like /#morning open the folded section they point to
  const openHash = () => {
    const el = document.getElementById(location.hash.slice(1));
    if (el && el.tagName === "DETAILS") { el.open = true; el.scrollIntoView(); }
  };
  openHash();
  window.addEventListener("hashchange", openHash);

  // Pronunciation (browser text-to-speech; button hidden when unsupported)
  document.querySelectorAll("[data-speak]").forEach((btn) => {
    if (!("speechSynthesis" in window)) { btn.hidden = true; return; }
    btn.addEventListener("click", () => {
      const u = new SpeechSynthesisUtterance(btn.dataset.speak);
      u.lang = "en-US";
      window.speechSynthesis.cancel();
      window.speechSynthesis.speak(u);
    });
  });

  // "Show more" buttons
  document.querySelectorAll("[data-show-more]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(btn.dataset.showMore).forEach((el) => { el.hidden = false; });
      btn.remove();
    });
  });

  // Reader mode: font size / serif, select a word to capture it into the vocabulary
  const reader = document.getElementById("reader");
  if (reader) {
    const body = document.getElementById("reader-body");
    const store = (k, v) => { try { localStorage.setItem(k, v); } catch (e) {} };
    const load = (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } };
    let size = Number(load("reader-size")) || 1.15;
    const applySize = () => reader.style.setProperty("--rs", size + "rem");
    applySize();
    if (load("reader-serif") === "1") reader.classList.add("serif");
    document.querySelectorAll("[data-font]").forEach((b) => b.addEventListener("click", () => {
      size = Math.min(1.9, Math.max(.9, size + Number(b.dataset.font) * .1));
      store("reader-size", size.toFixed(2)); applySize();
    }));
    const serifBtn = document.querySelector("[data-serif]");
    if (serifBtn) serifBtn.addEventListener("click", () => {
      store("reader-serif", reader.classList.toggle("serif") ? "1" : "0");
    });

    const bar = document.getElementById("pick-bar"), pickText = document.getElementById("pick-text");
    const sheet = document.getElementById("sheet"), form = document.getElementById("sheet-form");
    const fPhrase = document.getElementById("sheet-phrase"), fCtx = document.getElementById("sheet-context");
    const fMeaning = document.getElementById("sheet-meaning"), toast = document.getElementById("toast");
    let picked = null;
    const say = (msg) => { toast.textContent = msg; toast.hidden = false; setTimeout(() => { toast.hidden = true; }, 2200); };

    const sentenceAround = (range, text) => {
      let el = range.startContainer.nodeType === 1 ? range.startContainer : range.startContainer.parentElement;
      el = el && el.closest("p, li, h2");
      const full = (el ? el.innerText : text).replace(/\s+/g, " ").trim();
      const idx = full.toLowerCase().indexOf(text.toLowerCase());
      if (idx < 0) return full;
      const before = full.slice(0, idx), after = full.slice(idx + text.length);
      const start = Math.max(before.lastIndexOf(". "), before.lastIndexOf("? "), before.lastIndexOf("! "), before.lastIndexOf(": "));
      const m = after.search(/[.!?](\s|$)/);
      return full.slice(start < 0 ? 0 : start + 2, idx + text.length + (m < 0 ? after.length : m + 1)).trim();
    };
    const checkSelection = () => {
      if (!sheet.hidden) return;
      const sel = window.getSelection();
      const text = sel ? sel.toString().replace(/\s+/g, " ").trim() : "";
      if (!body || !sel.rangeCount || !text || text.length > 60 || !body.contains(sel.anchorNode)) {
        bar.hidden = true; picked = null; return;
      }
      picked = { text, ctx: sentenceAround(sel.getRangeAt(0), text) };
      pickText.textContent = text; bar.hidden = false;
    };
    document.addEventListener("selectionchange", () => setTimeout(checkSelection, 120));
    document.getElementById("pick-btn").addEventListener("click", () => {
      if (!picked) return;
      fPhrase.value = picked.text.replace(/^[^\w]+|[^\w]+$/g, "");
      fCtx.value = picked.ctx; fMeaning.value = "";
      document.getElementById("sheet-lookup").href =
        "https://dictionary.cambridge.org/search/english-vietnamese/direct/?q=" + encodeURIComponent(fPhrase.value);
      bar.hidden = true; sheet.hidden = false; fMeaning.focus();
    });
    document.getElementById("sheet-close").addEventListener("click", () => { sheet.hidden = true; });
    document.getElementById("sheet-speak").addEventListener("click", () => {
      if (!("speechSynthesis" in window)) return;
      const u = new SpeechSynthesisUtterance(fPhrase.value); u.lang = "en-US";
      window.speechSynthesis.cancel(); window.speechSynthesis.speak(u);
    });
    const markWord = (word) => {
      const esc = word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const re = new RegExp("(^|[^\\w])(" + esc + ")(?![\\w])", "gi");
      const walker = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
      const nodes = []; while (walker.nextNode()) nodes.push(walker.currentNode);
      nodes.forEach((n) => {
        if (n.parentElement.closest("mark") || !re.test(n.nodeValue)) { re.lastIndex = 0; return; }
        re.lastIndex = 0;
        const span = document.createElement("span");
        span.innerHTML = n.nodeValue.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]))
          .replace(re, (m, pre, w) => pre + '<mark class="got">' + w + "</mark>");
        n.replaceWith(...span.childNodes);
      });
    };
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = document.getElementById("sheet-save"); btn.disabled = true;
      try {
        const res = await fetch(reader.dataset.captureUrl, { method: "POST", body: new FormData(form),
          headers: { "X-Requested-With": "fetch" } });
        const data = await res.json();
        if (!data.ok) { say(data.error || "Không lưu được"); return; }
        markWord(data.phrase);
        const li = document.createElement("li");
        li.innerHTML = '<span class="phrase"></span><span></span>';
        li.firstChild.textContent = data.phrase;
        li.lastChild.textContent = fMeaning.value ? " — " + fMeaning.value : "";
        document.getElementById("captured-list").prepend(li);
        const nw = document.getElementById("no-words"); if (nw) nw.remove();
        document.getElementById("word-count").textContent = document.querySelectorAll("#captured-list li").length;
        sheet.hidden = true; window.getSelection().removeAllRanges();
        say(data.created ? "✔ Đã thêm vào kho từ vựng" : "✔ Từ đã có — đã cập nhật");
      } catch (err) { say("Lỗi mạng, thử lại nhé"); } finally { btn.disabled = false; }
    });
  }

  // Quiz score
  const quiz = document.getElementById("quiz");
  if (quiz) {
    const total = Number(quiz.dataset.total) || 0;
    const score = document.getElementById("quiz-score");
    const update = () => {
      const ok = quiz.querySelectorAll(".quiz-ok:checked").length;
      const pct = total ? Math.round((ok * 100) / total) : 0;
      score.textContent = `${ok}/${total} (${pct}%)${pct >= 85 ? " ✔ Đạt" : ""}`;
    };
    quiz.addEventListener("change", update);
    update();
  }
});
