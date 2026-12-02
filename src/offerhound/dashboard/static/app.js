// offerhound dashboard. Vanilla JS, no build step, no third-party code.
// All job text is untrusted (it comes from the internet), so the DOM is built
// with textContent only. Never innerHTML with data.
"use strict";

(() => {
  // ---------------------------------------------------------------- token
  const hash = new URLSearchParams(location.hash.slice(1));
  if (hash.get("t")) {
    sessionStorage.setItem("oh-token", hash.get("t"));
    history.replaceState(null, "", location.pathname); // keep the token out of screenshots
  }
  const TOKEN = sessionStorage.getItem("oh-token") || "";

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function el(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") node.className = v;
      else if (k === "text") node.textContent = v;
      else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v === true ? "" : v);
    }
    for (const c of children.flat()) {
      if (c === null || c === undefined || c === false) continue;
      node.append(c instanceof Node ? c : document.createTextNode(String(c)));
    }
    return node;
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      method: opts.method || "GET",
      headers: { "X-OH-Token": TOKEN, ...(opts.body ? { "Content-Type": "application/json" } : {}) },
      body: opts.body ? JSON.stringify(opts.body) : undefined,
    });
    let data = {};
    try { data = await res.json(); } catch { /* empty body */ }
    if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
    return data;
  }

  // DOM's replaceChildren() would render null as the text "null"; drop empties first.
  const put = (node, ...kids) => node.replaceChildren(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false));

  function toast(msg, isErr = false) {
    const t = el("div", { class: "toast" + (isErr ? " err" : ""), text: msg });
    $("#toasts").append(t);
    setTimeout(() => t.remove(), isErr ? 9000 : 4500);
  }

  async function waitTask(id, onLog) {
    for (;;) {
      const t = await api(`/api/task/${id}`);
      if (onLog) onLog(t.log || []);
      if (t.status === "done") return t.result;
      if (t.status === "error") throw new Error(t.error || "Task failed");
      await new Promise((r) => setTimeout(r, 1200));
    }
  }

  const ago = (iso) => {
    if (!iso) return "";
    const s = (Date.now() - new Date(iso).getTime()) / 1000;
    if (s < 3600) return `${Math.max(1, Math.round(s / 60))}m ago`;
    if (s < 86400) return `${Math.round(s / 3600)}h ago`;
    return `${Math.round(s / 86400)}d ago`;
  };
  const heat = (s) => (s >= 75 ? "hot" : s >= 55 ? "warm" : "");
  // "2026-10-20" -> "Oct 20" (parsed as a local date, not UTC midnight)
  const weekOf = (d) => {
    const [y, m, day] = String(d).split("-").map(Number);
    return day ? new Date(y, m - 1, day).toLocaleDateString([], { month: "short", day: "numeric" }) : String(d);
  };

  // ---------------------------------------------------------------- state
  // pipelineView: "board" shows columns; "detail" shows the two-pane view for one application.
  const state = { tab: "matches", jobs: [], selected: null, summary: null, q: "", min: "", pipelineView: "board" };
  const STATUS_LABEL = {
    new: "New", filtered: "Filtered out", matched: "Match", shortlisted: "Shortlisted", skipped: "Skipped",
    tailored: "Resume ready", applied: "Applied", interviewing: "Interviewing", offer: "Offer",
    rejected: "Rejected", ghosted: "Ghosted", closed: "Posting closed",
  };

  if (!TOKEN) {
    put($("#list"), el("div", { class: "empty" },
      el("h3", { text: "Open the link from your terminal" }),
      el("p", { text: "For your privacy the dashboard only works through the link offerhound printed when it started (it carries a one-time key)." })));
    return;
  }

  // -------------------------------------------------------------- summary
  async function loadSummary() {
    const s = await api("/api/summary");
    state.summary = s;
    const c = s.stats.counts;
    const counts = {
      matches: c.matched,
      shortlist: c.shortlisted + c.tailored,
      pipeline: c.applied + c.interviewing + c.offer + c.rejected + c.ghosted,
      filtered: c.filtered + c.skipped + c.closed,
    };
    for (const [k, v] of Object.entries(counts)) {
      const n = $(`[data-count="${k}"]`);
      if (n) n.textContent = v ? String(v) : "";
    }
    $("#meta").textContent = s.last_fetch ? `Last hunt ${ago(s.last_fetch)}` : "No hunt yet";
    if (state.min === "") $("#min").placeholder = String(s.min_score);
    const sb = $("#setup");
    const todos = s.profile_todos || [];
    if (todos.length) {
      put(sb,
        el("b", { text: `Your profile has ${todos.length} unfinished field${todos.length > 1 ? "s" : ""}` }),
        el("p", {}, "Tailored resumes leave TODO fields out. Fix them with ",
          el("code", { text: "offerhound edit profile" }), ` (${todos.slice(0, 3).join(", ")}${todos.length > 3 ? ", ..." : ""}).`));
      sb.classList.remove("hidden");
    } else sb.classList.add("hidden");
    const fb = $("#followups");
    if (s.follow_ups.length) {
      put(fb, 
        el("b", { text: `Time to follow up on ${s.follow_ups.length} application${s.follow_ups.length > 1 ? "s" : ""}` }),
        el("ul", {}, s.follow_ups.slice(0, 5).map((j) =>
          el("li", {}, el("a", { href: "#", onclick: (e) => { e.preventDefault(); openJob(j.id, "pipeline"); }, text: `${j.title} at ${j.company}` }),
            ` applied ${ago(j.applied_at)}`))));
      fb.classList.remove("hidden");
    } else fb.classList.add("hidden");
  }

  // ----------------------------------------------------------------- list
  async function loadJobs() {
    const params = new URLSearchParams({ tab: state.tab });
    if (state.q) params.set("q", state.q);
    if (state.min !== "") params.set("min", state.min);
    const data = await api(`/api/jobs?${params}`);
    state.jobs = data.jobs;
    render();
  }

  function scoreBlock(s) {
    const v = s ?? null;
    return el("div", { class: `score ${v !== null ? heat(v) : ""}`, "aria-label": v !== null ? `Score ${v}` : "Not scored" },
      v !== null ? String(v) : "--",
      el("span", { class: "bar" }, el("i", { style: `width:${v || 0}%` })));
  }

  function jobRow(j, compact = false) {
    const tags = [];
    if (!compact && j.track) tags.push(el("span", { class: "pill", text: j.track }));
    if (j.remote) tags.push(el("span", { class: "pill", text: "Remote" }));
    if (state.tab !== "matches") tags.push(el("span", { class: "pill status", text: STATUS_LABEL[j.status] || j.status }));
    if (j.status === "filtered" && j.filtered_reason) tags.push(el("span", { class: "pill flag", text: j.filtered_reason }));
    else if ((j.red_flags || []).length) tags.push(el("span", { class: "pill flag", text: j.red_flags[0] }));
    const body = el("div", {},
      el("div", { class: "t", text: j.title }),
      el("div", { class: "c", text: [j.company, j.location].filter(Boolean).join(", ") }),
      tags.length ? el("div", { class: "tags" }, tags) : null);
    return el("button", {
      class: "row", "data-id": j.id, "aria-current": state.selected === j.id ? "true" : null,
      onclick: () => openJob(j.id),
    }, compact ? [] : scoreBlock(j.score), body);
  }

  function emptyState() {
    const msgs = {
      matches: ["No matches yet", "Run a hunt to pull fresh postings. Nothing showing up after that? Lower the minimum score, add companies, or check the Filtered out tab to see why jobs were dropped."],
      shortlist: ["Your shortlist is empty", "Shortlist the matches you want, then tailor a resume for each one."],
      filtered: ["Nothing filtered out", "Jobs that miss your location, level or score rules land here, each with the reason."],
    };
    const [h, p] = msgs[state.tab] || ["Nothing here", ""];
    const box = el("div", { class: "empty" }, el("h3", { text: h }), el("p", { text: p }));
    if (state.tab === "matches") box.append(el("button", { class: "btn primary", onclick: runHunt, text: "Run hunt" }));
    return box;
  }

  function render() {
    const showBoard = state.tab === "pipeline" && state.pipelineView === "board";
    $("#view-split").classList.toggle("hidden", showBoard || state.tab === "stats");
    $("#view-board").classList.toggle("hidden", !showBoard);
    $("#view-stats").classList.toggle("hidden", state.tab !== "stats");
    $("#filters").classList.toggle("hidden", state.tab === "stats");

    if (showBoard) return renderBoard();
    if (state.tab === "stats") return renderStats();

    const list = $("#list");
    const rows = state.jobs.length ? state.jobs.map((j) => jobRow(j)) : [emptyState()];
    if (state.tab === "pipeline") {
      rows.unshift(el("div", { class: "d-actions", style: "margin:10px 14px" },
        el("button", { class: "btn quiet", text: "Back to board", onclick: () => { state.pipelineView = "board"; render(); } })));
    }
    put(list, ...rows);
    if (!state.selected || !state.jobs.some((j) => j.id === state.selected)) {
      if (state.jobs[0]) openJob(state.jobs[0].id);
      else put($("#detail"), el("div", { class: "empty" },
        el("h3", { text: "Pick a job" }),
        el("p", {}, "Keyboard: ", el("kbd", { text: "J" }), " ", el("kbd", { text: "K" }), " to move, ",
          el("kbd", { text: "S" }), " shortlist, ", el("kbd", { text: "X" }), " skip, ",
          el("kbd", { text: "/" }), " search.")));
    }
  }

  function renderBoard() {
    const cols = [["applied", "Applied"], ["interviewing", "Interviewing"], ["offer", "Offer"], ["rejected", "Rejected"], ["ghosted", "Ghosted"]];
    put($("#view-board"), ...cols.map(([key, label]) => {
      const jobs = state.jobs.filter((j) => j.status === key);
      return el("section", { class: "col", "aria-label": label },
        el("h3", {}, label, el("span", { text: String(jobs.length) })),
        jobs.map((j) => {
          const r = jobRow(j, true); // jobRow already opens the job on click
          if (j.applied_at) r.querySelector(".c").textContent += `, applied ${ago(j.applied_at)}`;
          return r;
        }));
    }));
    if (!state.jobs.length) $("#view-board").append(el("div", { class: "empty" },
      el("h3", { text: "No applications yet" }),
      el("p", { text: "When you apply to a job, it moves here so you can track replies, interviews and offers." })));
  }

  function renderStats() {
    const s = state.summary.stats;
    const c = s.counts;
    const fig = (n, label) => el("div", { class: "fig" }, el("b", { text: n ?? "--" }), el("span", { text: label }));
    const maxW = Math.max(1, ...s.weekly_applied.map((w) => w.n));
    const funnelRows = [["Matched", c.matched + c.shortlisted + c.tailored + s.applied_total], ["Applied", s.applied_total],
      ["Got a reply", c.interviewing + c.offer + c.rejected], ["Interviewing", c.interviewing + c.offer], ["Offer", c.offer]];
    const top = Math.max(1, funnelRows[0][1]);
    put($("#view-stats"), 
      el("div", { class: "figures" },
        fig(s.applied_total, "applications sent"),
        fig(s.response_rate !== null ? `${s.response_rate}%` : null, "got any reply"),
        fig(s.interview_rate !== null ? `${s.interview_rate}%` : null, "reached interviews"),
        fig(c.matched, "matches waiting")),
      el("div", {}, el("h3", { class: "section", text: "Applications per week" }),
        s.weekly_applied.length
          ? el("div", { class: "bars" }, s.weekly_applied.map((w) =>
            el("div", { title: `Week of ${weekOf(w.week)}: ${w.n}` }, String(w.n), el("i", { style: `height:${(w.n / maxW) * 100}%` }), weekOf(w.week))))
          : el("p", { class: "empty", text: "Nothing yet. Your weekly rhythm shows up here once you start applying." })),
      el("div", {}, el("h3", { text: "Where jobs drop off" }),
        el("ul", { class: "funnel" }, funnelRows.map(([label, n]) =>
          el("li", {}, el("span", { text: label }), el("span", { class: "track" }, el("i", { style: `width:${(n / top) * 100}%` })), el("b", { text: String(n) }))))));
  }

  // --------------------------------------------------------------- detail
  async function openJob(id, switchTab) {
    if (switchTab && state.tab !== switchTab) await setTab(switchTab);
    state.selected = id;
    if (state.tab === "pipeline" && state.pipelineView === "board") {
      state.pipelineView = "detail";
      render();
    }
    $$(".row").forEach((r) => r.setAttribute("aria-current", r.dataset.id === id ? "true" : "false"));
    const cur = $(`.row[data-id="${id}"]`);
    if (cur) cur.scrollIntoView({ block: "nearest" });
    try {
      const data = await api(`/api/job/${id}`);
      if (state.selected === id) renderDetail(data);
    } catch (e) { toast(e.message, true); }
  }

  function fileLink(jobId, art, label) {
    if (!art || !art.file) return null;
    return el("a", { href: `/files/${jobId}/${encodeURIComponent(art.file)}?t=${encodeURIComponent(TOKEN)}`, target: "_blank", rel: "noopener", text: label });
  }

  function renderDetail({ job: j, events, artifacts, busy }) {
    const d = $("#detail");
    const s = state.summary || {};
    const statusSel = el("select", { "aria-label": "Status", onchange: (e) => setStatus(j.id, e.target.value) },
      (s.statuses || Object.keys(STATUS_LABEL)).map((st) => el("option", { value: st, selected: st === j.status, text: STATUS_LABEL[st] || st })));

    const coverBox = el("input", { type: "checkbox", id: "cover-cb" });
    const actions = el("div", { class: "d-actions" });
    if (["matched", "filtered", "skipped", "new"].includes(j.status)) {
      actions.append(el("button", { class: "btn", onclick: () => setStatus(j.id, "shortlisted"), text: "Shortlist" }));
    }
    actions.append(el("button", { class: "btn", disabled: busy, onclick: (e) => tailor(j.id, e.target, coverBox.checked), text: artifacts.resume_html ? "Re-tailor resume" : "Tailor resume" }));
    if (s.llm) actions.append(el("label", { class: "check" }, coverBox, "with cover letter"));
    if (s.can_apply && (j.apply_url || j.url) && !["applied", "interviewing", "offer", "rejected", "ghosted"].includes(j.status)) {
      actions.append(el("button", { class: "btn primary", disabled: busy, onclick: (e) => copilot(j.id, e.target), text: "Pre-fill application" }));
    }
    if (j.status !== "applied") actions.append(el("button", { class: "btn", onclick: () => setStatus(j.id, "applied"), text: "Mark applied" }));
    if (j.status === "matched" || j.status === "shortlisted") actions.append(el("button", { class: "btn quiet", onclick: () => setStatus(j.id, "skipped"), text: "Skip" }));
    actions.append(statusSel);

    const why = el("ul", { class: "why" },
      (j.score_reasons || []).map((r) => el("li", { text: r })),
      (j.red_flags || []).map((r) => el("li", { class: "bad", text: r })),
      j.filtered_reason ? el("li", { class: "out", text: `Filtered out: ${j.filtered_reason}` }) : null);

    const files = el("div", { class: "files" },
      fileLink(j.id, artifacts.resume_pdf, "Resume (PDF)"),
      fileLink(j.id, artifacts.resume_html, "Resume (HTML)"),
      fileLink(j.id, artifacts.cover_letter, "Cover letter"));
    const warnings = [...((artifacts.resume_html || {}).warnings || []), ...((artifacts.cover_letter || {}).warnings || []).map((w) => `Cover letter: ${w}`)];

    const descBox = el("div", { class: "desc clamped", text: j.description || "No description." });
    const more = el("button", { class: "btn quiet", text: "Show full description", onclick: () => { descBox.classList.remove("clamped"); more.remove(); } });

    const noteArea = el("textarea", { rows: 2, placeholder: "Add a note: recruiter name, interview date, anything" });

    put(d, 
      el("div", { class: "d-head" },
        el("h2", { text: j.title }),
        el("div", { class: "d-sub" },
          el("span", { text: j.company }),
          j.location ? el("span", { text: j.location }) : null,
          j.posted_at ? el("span", { text: `Posted ${ago(j.posted_at)}` }) : null,
          j.salary ? el("span", { text: j.salary }) : null,
          j.url ? el("a", { href: j.url, target: "_blank", rel: "noopener noreferrer", text: "Open posting" }) : null,
          j.attribution ? el("span", { text: j.attribution }) : null)),
      el("div", { class: "d-score" },
        el("div", { class: `big ${j.score == null ? "none" : heat(j.score)}`, text: j.score ?? "--" }),
        el("div", { class: "parts" },
          el("div", {}, "Keyword fit ", el("b", { text: j.keyword_score ?? "--" })),
          el("div", {}, "AI review ", el("b", { text: j.llm_score ?? (s.llm ? "not reviewed yet" : "off") })),
          j.track ? el("div", {}, "Track ", el("b", { text: j.track })) : null)),
      why,
      actions,
      (files.children.length || warnings.length) ? el("div", { class: "section" },
        el("h3", { text: "Your application files" }), files,
        warnings.length ? el("ul", { class: "warn" }, warnings.map((w) => el("li", { text: w }))) : null) : null,
      artifacts.answers ? answersEditor(j.id, artifacts.answers) : null,
      el("div", { class: "section" }, el("h3", { text: "Job description" }), descBox, (j.description || "").length > 1400 ? more : null),
      el("div", { class: "section" }, el("h3", { text: "Notes" }),
        j.notes ? el("div", { class: "notes", text: j.notes }) : null,
        el("div", { class: "note" }, noteArea, el("button", {
          class: "btn", text: "Save note", onclick: async () => {
            if (!noteArea.value.trim()) return;
            await api(`/api/job/${j.id}/note`, { method: "POST", body: { note: noteArea.value } });
            toast("Note saved"); openJob(j.id);
          },
        }))),
      events.length ? el("div", { class: "section" }, el("h3", { text: "History" }),
        el("ul", { class: "timeline" }, events.slice(-12).reverse().map((e) =>
          el("li", {}, el("span", { text: new Date(e.at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) }), el("span", { text: `${e.kind}: ${e.detail}` }))))) : null,
    );
  }

  function answersEditor(jobId, art) {
    let answers = [];
    try { answers = JSON.parse(art.content || "[]"); } catch { answers = []; }
    if (!answers.length) return null;
    const fields = answers.map((a) => {
      const ta = el("textarea", { rows: Math.min(6, Math.max(2, Math.ceil((a.answer || "").length / 90))), text: a.answer || "" });
      ta.value = a.answer || "";
      ta.addEventListener("input", () => { a.edited = true; a.answer = ta.value; });
      return el("div", {},
        el("label", {}, a.label + (a.required ? " *" : ""), el("span", { class: "src", text: a.source ? `from ${a.source}` : "" })),
        ta,
        (a.warnings || []).length ? el("ul", { class: "warn" }, a.warnings.map((w) => el("li", { text: w }))) : null);
    });
    return el("div", { class: "section" },
      el("h3", { text: "Application questions" }),
      el("div", { class: "qa" }, fields),
      el("div", { class: "d-actions" }, el("button", {
        class: "btn", text: "Save answers", onclick: async () => {
          await api(`/api/job/${jobId}/answers`, { method: "PUT", body: { answers } });
          toast("Answers saved. The pre-fill will use them.");
        },
      })));
  }

  // -------------------------------------------------------------- actions
  async function setStatus(id, status) {
    try {
      await api(`/api/job/${id}/status`, { method: "POST", body: { status } });
      toast(`Marked as ${(STATUS_LABEL[status] || status).toLowerCase()}`);
      await refresh(true);
    } catch (e) { toast(e.message, true); }
  }

  async function tailor(id, btn, cover) {
    btn.disabled = true;
    const label = btn.textContent;
    btn.textContent = "Tailoring...";
    try {
      const { task } = await api(`/api/job/${id}/tailor`, { method: "POST", body: { cover } });
      const res = await waitTask(task);
      toast(res.warnings && res.warnings.length ? `Resume tailored, with ${res.warnings.length} note(s) to check` : "Resume tailored");
      await refresh(false);
      openJob(id);
    } catch (e) { toast(e.message, true); btn.disabled = false; btn.textContent = label; }
  }

  async function copilot(id, btn) {
    btn.disabled = true;
    btn.textContent = "Browser open...";
    toast("Opening the application in a new browser window. Review everything and submit it yourself.");
    try {
      const { task } = await api(`/api/job/${id}/apply`, { method: "POST", body: {} });
      const res = await waitTask(task);
      if (res.submitted) toast("Application submitted. Marked as applied.");
      else toast(`Application pre-filled (${res.filled} fields). Mark it applied once you submit.`);
      await refresh(false);
      openJob(id);
    } catch (e) { toast(e.message, true); btn.disabled = false; btn.textContent = "Pre-fill application"; }
  }

  async function runHunt() {
    const btn = $("#run-btn");
    const dlg = $("#run-dialog");
    btn.disabled = true;
    $("#run-title").textContent = "Running hunt";
    $("#run-sub").textContent = "Pulling postings from your companies and boards, then scoring them. First runs take a minute.";
    $("#run-log").textContent = "";
    dlg.showModal();
    try {
      const { task } = await api("/api/run", { method: "POST", body: {} });
      const rep = await waitTask(task, (log) => { $("#run-log").textContent = log.join("\n"); });
      const n = (rep.matched || []).length;
      $("#run-title").textContent = n ? `Hunt finished: ${n} new match${n > 1 ? "es" : ""}` : "Hunt finished";
      $("#run-sub").textContent = `${rep.new} new postings, ${rep.filtered} filtered out, ${rep.scored} scored.`
        + (rep.errors.length ? ` ${rep.errors.length} source(s) had problems:` : "");
      $("#run-log").textContent = [...rep.errors, ...($("#run-log").textContent ? [$("#run-log").textContent] : [])].join("\n");
      await refresh(true);
    } catch (e) {
      $("#run-title").textContent = "Hunt failed";
      $("#run-sub").textContent = e.message;
    } finally { btn.disabled = false; }
  }

  async function refresh(keepSelection) {
    await loadSummary();
    await loadJobs();
    if (keepSelection && state.selected && state.jobs.some((j) => j.id === state.selected)) openJob(state.selected);
  }

  async function setTab(tab) {
    state.pipelineView = "board";
    state.tab = tab;
    state.selected = null;
    $$(".tab").forEach((t) => t.setAttribute("aria-selected", t.dataset.tab === tab ? "true" : "false"));
    await loadJobs();
  }

  // --------------------------------------------------------------- wiring
  $$(".tab").forEach((t) => t.addEventListener("click", () => setTab(t.dataset.tab)));
  $("#home-link").addEventListener("click", (e) => { e.preventDefault(); setTab("matches"); });
  $("#run-btn").addEventListener("click", runHunt);
  $("#run-close").addEventListener("click", () => $("#run-dialog").close());
  let qTimer;
  $("#q").addEventListener("input", (e) => {
    clearTimeout(qTimer);
    qTimer = setTimeout(() => { state.q = e.target.value.trim(); loadJobs(); }, 250);
  });
  $("#min").addEventListener("change", (e) => { state.min = e.target.value; loadJobs(); });

  $("#add-btn").addEventListener("click", () => { $("#add-form").reset(); $("#add-dialog").showModal(); });
  $("#add-form").addEventListener("submit", async (e) => {
    if (e.submitter && e.submitter.value !== "add") return;
    e.preventDefault();
    const f = new FormData(e.target);
    const body = Object.fromEntries([...f.entries()].map(([k, v]) => [k, String(v).trim()]));
    if (!body.url && !body.description) { toast("Paste a link or a job description first", true); return; }
    if (body.description && (!body.title || !body.company)) { toast("Add the job title and company too", true); return; }
    const btn = $("#add-submit");
    btn.disabled = true; btn.textContent = "Adding...";
    try {
      const { id } = await api("/api/add", { method: "POST", body });
      $("#add-dialog").close();
      toast("Job added and scored");
      await setTab("matches");
      await loadSummary();
      openJob(id);
    } catch (err) { toast(err.message, true); }
    finally { btn.disabled = false; btn.textContent = "Add job"; }
  });

  document.addEventListener("keydown", (e) => {
    if (e.target.closest("input, textarea, select, dialog[open]") || e.metaKey || e.ctrlKey || e.altKey) return;
    const idx = state.jobs.findIndex((j) => j.id === state.selected);
    if (e.key === "j" || e.key === "ArrowDown") { const n = state.jobs[idx + 1]; if (n) { e.preventDefault(); openJob(n.id); } }
    else if (e.key === "k" || e.key === "ArrowUp") { const p = state.jobs[idx - 1]; if (p) { e.preventDefault(); openJob(p.id); } }
    else if (e.key === "s" && state.selected) setStatus(state.selected, "shortlisted");
    else if (e.key === "x" && state.selected) setStatus(state.selected, "skipped");
    else if (e.key === "/") { e.preventDefault(); $("#q").focus(); }
  });

  refresh(false).catch((e) => toast(e.message, true));
})();
