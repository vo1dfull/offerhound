// offerhound website. No framework, no tracking, nothing loaded from anywhere else.
// Loaded in <head> so the classes below are set before the first paint.
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
document.documentElement.classList.add("js");
if (!reducedMotion) document.documentElement.classList.add("motion");

document.addEventListener("DOMContentLoaded", () => {
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const frame = () => new Promise((r) => requestAnimationFrame(r));

  // ------------------------------------------------------------ copy buttons
  async function copy(btn, text) {
    try {
      await navigator.clipboard.writeText(text);
      btn.textContent = "Copied";
    } catch {
      btn.textContent = "Select and copy";
    }
    setTimeout(() => (btn.textContent = "Copy"), 1800);
  }
  $$("[data-copy-text]").forEach((btn) =>
    btn.addEventListener("click", () => copy(btn, $("#" + btn.dataset.copyText).textContent.trim())),
  );
  $$("[data-copy-pane]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const pane = $$('[role="tabpanel"]', btn.closest(".term")).find((p) => !p.hidden);
      const cmds = pane.innerText.split("\n").filter((l) => l.startsWith("$ ")).map((l) => l.slice(2));
      copy(btn, cmds.join("\n"));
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

  // ------------------------------------------------- hero: the terminal plays
  const live = $("#live");
  if (live) {
    const lines = $$(".ln", live);
    const original = lines.map((l) => l.innerHTML);
    const replay = $(".replay", live);
    let run = 0;

    const countUp = async (span, ms, id) => {
      const end = Number(span.dataset.count);
      const t0 = performance.now();
      for (;;) {
        const t = Math.min(1, (performance.now() - t0) / ms);
        span.textContent = Math.round(end * (1 - (1 - t) ** 3));
        if (t >= 1 || id !== run) return;
        await frame();
      }
    };

    const play = async () => {
      const id = ++run;
      replay.hidden = true;
      lines.forEach((l, i) => { l.innerHTML = original[i]; l.hidden = true; });
      await sleep(350);
      for (const [i, line] of lines.entries()) {
        if (id !== run) return;
        line.hidden = false;
        if (line.hasAttribute("data-type")) {
          const text = line.textContent.replace(/^\$ /, "");
          const caret = document.createElement("span");
          caret.className = "caret";
          for (let n = 0; n <= text.length; n++) {
            line.textContent = "$ " + text.slice(0, n);
            line.append(caret);
            await sleep(n === 0 ? 300 : 45 + Math.random() * 40);
            if (id !== run) return;
          }
          await sleep(250);
          line.textContent = "$ " + text;
          continue;
        }
        const counters = $$("[data-count]", line);
        if (counters.length) {
          counters.forEach((c) => (c.textContent = "0"));
          await Promise.all(counters.map((c) => countUp(c, Number(c.dataset.count) > 1000 ? 1100 : 600, id)));
        }
        const next = lines[i + 1];
        if (line.textContent.includes("hunting")) await sleep(900);
        else if (!line.textContent.trim()) await sleep(80);
        else await sleep(next && next.textContent.includes("@") ? 140 : 260);
      }
      replay.hidden = false;
    };

    replay.addEventListener("click", play);
    if (!reducedMotion) play();
    else replay.hidden = true;
  }

  // ----------------------------------------- the fact-check catches the AI out
  const check = $("#check");
  if (check) {
    const ai = $("#ai");
    const replay = $("#replay");
    const finalHTML = ai.innerHTML;
    let run = 0;

    const showFinal = () => {
      ai.innerHTML = finalHTML;
      check.classList.add("flagged", "done");
      replay.hidden = false;
    };
    const play = async () => {
      const id = ++run;
      check.classList.remove("flagged", "done");
      replay.hidden = true;
      const tmp = document.createElement("div");
      tmp.innerHTML = finalHTML;
      const plain = tmp.textContent;
      const caret = document.createElement("span");
      caret.className = "caret";
      ai.textContent = "";
      await sleep(500);
      for (let i = 0; i <= plain.length; i += 2) {
        if (id !== run) return;
        ai.textContent = plain.slice(0, i);
        ai.append(caret);
        await sleep(28);
      }
      ai.innerHTML = finalHTML;
      await sleep(450);
      if (id !== run) return;
      check.classList.add("flagged");
      await sleep(850);
      if (id !== run) return;
      check.classList.add("done");
      replay.hidden = false;
    };

    replay.addEventListener("click", play);
    if (reducedMotion) showFinal();
    else {
      const io = new IntersectionObserver((entries) => {
        if (entries.some((e) => e.isIntersecting)) { io.disconnect(); play(); }
      }, { threshold: 0.45 });
      io.observe(check);
    }
  }

  // ------------------------------------------- reveal bits as they scroll in
  const reveal = new IntersectionObserver((entries) => {
    entries.forEach((e) => {
      if (e.isIntersecting) { e.target.classList.add("seen"); reveal.unobserve(e.target); }
    });
  }, { threshold: 0.3 });
  $$("[data-reveal]").forEach((el) => (reducedMotion ? el.classList.add("seen") : reveal.observe(el)));

  // ------------------------------- the funnel: 8,188 postings boil down to 22
  const funnel = $("#funnel");
  if (funnel && !reducedMotion) {
    const rows = $$(".sieve li", funnel);
    const segs = $$(".bar i", funnel);
    const count = $("#count");
    const label = $("#count-label");
    const left = [8188, 7652, 2640, 968, 234, 29, 22, 22]; // still in the running after each step
    const fmt = (n) => n.toLocaleString("en-US");
    let shown = 8188;
    let step = -1;
    let tween = 0;

    const tweenTo = async (target) => {
      const id = ++tween;
      const from = shown;
      const t0 = performance.now();
      for (;;) {
        const t = Math.min(1, (performance.now() - t0) / 480);
        shown = Math.round(from + (target - from) * (1 - (1 - t) ** 3));
        count.textContent = fmt(shown);
        if (t >= 1 || id !== tween) return;
        await frame();
      }
    };

    const show = (s) => {
      if (s === step) return;
      step = s;
      rows.forEach((r, i) => {
        r.classList.toggle("on", i <= s);
        r.classList.toggle("now", i === s && s > 0 && s < 7);
      });
      segs.forEach((seg, i) => seg.classList.toggle("gone", i < 6 && i < s));
      segs[6].classList.toggle("kept", s >= 7);
      funnel.classList.toggle("done", s >= 7);
      label.textContent = s === 0 ? "postings fetched" : s >= 7 ? "left to read" : "still in the running";
      tweenTo(left[s]);
    };

    funnel.classList.add("anim");
    count.textContent = fmt(shown);
    show(0);

    const roomy = window.matchMedia("(min-width: 1041px) and (min-height: 760px)");
    let auto = null;

    const onScroll = () => {
      const r = funnel.getBoundingClientRect();
      const p = Math.min(1, Math.max(0, -r.top / (r.height - window.innerHeight)));
      show(Math.min(7, Math.floor(p * 8.6)));
    };
    let ticking = false;
    const scrollHandler = () => {
      if (ticking) return;
      ticking = true;
      requestAnimationFrame(() => { ticking = false; onScroll(); });
    };

    const setMode = () => {
      window.removeEventListener("scroll", scrollHandler);
      if (auto) auto.disconnect();
      if (roomy.matches) {
        // pinned: scrolling drives each step
        funnel.classList.add("sticky");
        window.addEventListener("scroll", scrollHandler, { passive: true });
        onScroll();
      } else {
        // small screens: play it through once it comes into view
        funnel.classList.remove("sticky");
        auto = new IntersectionObserver(async (entries) => {
          if (!entries.some((e) => e.isIntersecting)) return;
          auto.disconnect();
          for (let s = Math.max(step, 0); s <= 7; s++) { show(s); await sleep(650); }
        }, { threshold: 0.35 });
        auto.observe($(".sieve", funnel));
      }
    };
    roomy.addEventListener("change", setMode);
    setMode();
  }

  // ------------------------------------ docs: mark the section you're reading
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
