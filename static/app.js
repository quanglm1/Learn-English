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
