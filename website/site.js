// offerhound website. No framework and no tracking.
document.addEventListener("DOMContentLoaded", () => {
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const frame = () => new Promise((r) => requestAnimationFrame(r));
  const onceVisible = (node, threshold, fn) => {
    const io = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) { io.disconnect(); fn(); }
    }, { threshold });
    io.observe(node);
  };

  // ------------------------------------------------------------- copy button
  $$("[data-copy-pane]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      const pane = $$('[role="tabpanel"]', btn.closest(".term")).find((p) => !p.hidden);
      const cmds = pane.innerText.split("\n").filter((l) => l.startsWith("$ ")).map((l) => l.slice(2));
      try {
        await navigator.clipboard.writeText(cmds.join("\n"));
        btn.textContent = "Copied";
      } catch {
        btn.textContent = "Select and copy";
      }
      setTimeout(() => (btn.textContent = "Copy"), 1800);
    }),
  );

  // -------------------------------------------------------------------- tabs
  $$('[role="tablist"]').forEach((list) => {
    const tabs = $$('[role="tab"]', list);
    const select = (tab) => {
      tabs.forEach((t) => {
        const on = t === tab;
        t.setAttribute("aria-selected", on);
        t.tabIndex = on ? 0 : -1;
        document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
      });
      tab.focus();
    };
    tabs.forEach((t, i) => {
      t.addEventListener("click", () => select(t));
      t.addEventListener("keydown", (e) => {
        const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
        if (step) select(tabs[(i + step + tabs.length) % tabs.length]);
      });
    });
  });

  // ------------------------------- 8,188 postings boil down to 22, once, as it comes into view
  const funnel = $("#funnel");
  if (funnel && !reducedMotion) {
    const rows = $$(".sieve li", funnel);
    const segs = $$(".bar i", funnel);
    const count = $("#count");
    const label = $("#count-label");
    const left = [8188, 7652, 2640, 968, 234, 29, 22, 22]; // still in the running after each row

    const countTo = async (from, to, ms) => {
      const t0 = performance.now();
      for (let t = 0; t < 1;) {
        t = Math.min(1, (performance.now() - t0) / ms);
        count.textContent = Math.round(from + (to - from) * (1 - (1 - t) ** 3)).toLocaleString("en-US");
        await frame();
      }
    };

    funnel.classList.add("counting");
    count.textContent = "8,188";
    label.textContent = "postings";
    onceVisible($(".funnel-grid", funnel), 0.5, async () => {
      rows[0].classList.add("on");
      await sleep(500);
      label.textContent = "still in the running";
      for (let i = 1; i < rows.length; i++) {
        rows[i].classList.add("on");
        if (i < rows.length - 1) segs[i - 1].classList.add("gone");
        await countTo(left[i - 1], left[i], 380);
      }
      label.textContent = "left to read";
      funnel.classList.remove("counting");
    });
  }

  // ----------------------------------------- the fact-check catches the AI out
  const check = $("#check");
  if (check) {
    const ai = $("#ai");
    const replay = $("#replay");
    const finalHTML = ai.innerHTML;

    const play = async () => {
      check.classList.remove("flagged", "done");
      replay.hidden = true;
      const plain = ai.textContent;
      const caret = document.createElement("span");
      caret.className = "caret";
      ai.textContent = "";
      await sleep(400);
      for (let i = 0; i <= plain.length; i += 2) {
        ai.textContent = plain.slice(0, i);
        ai.append(caret);
        await sleep(24);
      }
      ai.innerHTML = finalHTML;
      await sleep(450);
      check.classList.add("flagged");
      await sleep(850);
      check.classList.add("done");
      replay.hidden = false;
    };

    replay.addEventListener("click", play);
    if (reducedMotion) check.classList.add("flagged", "done");
    else onceVisible(check, 0.45, play);
  }

  // ------------------------------------ guide: mark the section you're reading
  const toc = $(".docs nav");
  if (toc) {
    const links = new Map($$("a", toc).map((a) => [a.getAttribute("href").slice(1), a]));
    const spy = new IntersectionObserver((entries) => {
      entries.forEach((e) => {
        if (!e.isIntersecting) return;
        links.forEach((a) => a.classList.remove("here"));
        links.get(e.target.id)?.classList.add("here");
      });
    }, { rootMargin: "0px 0px -70% 0px" });
    $$(".doc h2[id]").forEach((h) => spy.observe(h));
  }
});
