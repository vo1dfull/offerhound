// offerhound app. Vanilla JS modules, no build step, no third-party code.
// All job text is untrusted (it comes from the internet), so the DOM is built
// with textContent only. Never innerHTML with data.
import { $, $$, ApiError, TOKEN, WEB, ago, api, busy, el, fileLink, heat, onTaskLog, put, toast, waitTask, weekOf } from "./lib.js";
import { openSetup, renderProfile, renderSettings } from "./setup.js";

// pipelineView: "board" shows columns; "detail" shows the two-pane view for one application.
const state = { view: "jobs", tab: "matches", jobs: [], selected: null, summary: null, q: "", min: "", pipelineView: "board" };
const STATUS_LABEL = {
  new: "New", filtered: "Filtered out", matched: "Match", shortlisted: "Shortlisted", skipped: "Skipped",
  tailored: "Resume ready", applied: "Applied", interviewing: "Interviewing", offer: "Offer",
  rejected: "Rejected", ghosted: "Ghosted", closed: "Posting closed",
};
const VERDICT = { apply: "Good fit", stretch: "Stretch", skip: "Long shot" };
const MARK = { met: "✓", partial: "~", missing: "✗" };

// ------------------------------------------------------------------ views
const VIEWS = ["view-split", "view-board", "view-stats", "view-page", "view-setup"];
function show(...ids) {
  for (const v of VIEWS) $(`#${v}`).classList.toggle("hidden", !ids.includes(v));
}

async function setView(view) {
  state.view = view;
  const inJobs = view === "jobs";
  $(".top").classList.toggle("hidden", view === "setup");
  $("#filters").classList.toggle("hidden", !inJobs || state.tab === "stats");
  $("#setup").classList.toggle("hidden", !inJobs || !(state.summary?.profile_todos || []).length);
  $("#followups").classList.toggle("hidden", !inJobs || !(state.summary?.follow_ups || []).length);
  $$(".tab").forEach((t) => t.setAttribute("aria-selected", inJobs && t.dataset.tab === state.tab ? "true" : "false"));
  $("#profile-btn").setAttribute("aria-current", view === "profile" ? "page" : "false");
  $("#settings-btn").setAttribute("aria-current", view === "settings" ? "page" : "false");
  if (inJobs) return render();
  const page = $("#view-page");
  show("view-page");
  put(page, el("div", { class: "empty", text: "Loading..." }));
  try {
    if (view === "profile") await renderProfile(page, () => refresh(false));
    else if (view === "settings") await renderSettings(page, () => refresh(false));
  } catch (e) { handleError(e); }
}

function handleError(e) {
  if (e instanceof ApiError && e.data && e.data.setup) return boot();
  toast(e.message, true);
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
      el("p", {}, "Resumes leave them out until you fill them in. ",
        el("button", { class: "linkish", text: "Finish your profile", onclick: () => setView("profile") })));
  }
  sb.classList.toggle("hidden", !todos.length || state.view !== "jobs");
  const fb = $("#followups");
  if (s.follow_ups.length) {
    put(fb,
      el("b", { text: `Time to follow up on ${s.follow_ups.length} application${s.follow_ups.length > 1 ? "s" : ""}` }),
      el("ul", {}, s.follow_ups.slice(0, 5).map((j) =>
        el("li", {}, el("a", { href: "#", onclick: (e) => { e.preventDefault(); openJob(j.id, "pipeline"); }, text: `${j.title} at ${j.company}` }),
          ` applied ${ago(j.applied_at)}`))));
  }
  fb.classList.toggle("hidden", !s.follow_ups.length || state.view !== "jobs");
}

// ----------------------------------------------------------------- list
async function loadJobs() {
  const params = new URLSearchParams({ tab: state.tab });
  if (state.q) params.set("q", state.q);
  if (state.min !== "") params.set("min", state.min);
  const data = await api(`/api/jobs?${params}`);
  state.jobs = data.jobs;
  if (state.view === "jobs") render();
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
    matches: ["No matches yet", "Run a hunt to pull fresh postings. Nothing showing up after that? Lower the minimum score, widen your search in Settings, or check the Filtered out tab to see why jobs were dropped."],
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
  $("#filters").classList.toggle("hidden", state.tab === "stats");
  if (showBoard) { show("view-board"); return renderBoard(); }
  if (state.tab === "stats") { show("view-stats"); return renderStats(); }
  show("view-split");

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

function gapList(title, note, rows, total, cls) {
  return el("div", { class: `gap ${cls}` },
    el("h4", { text: title }), el("p", { class: "fine", text: note }),
    rows.length
      ? el("ul", {}, rows.map((r) => el("li", {},
        el("span", { class: "term", text: r.term }),
        el("span", { class: "track" }, el("i", { style: `width:${r.share}%` })),
        el("span", { class: "n", text: `${r.count} of ${total}` }))))
      : el("p", { class: "fine none", text: "Nothing here." }));
}

async function renderStats() {
  const s = state.summary.stats;
  const c = s.counts;
  const fig = (n, label) => el("div", { class: "fig" }, el("b", { text: n ?? "--" }), el("span", { text: label }));
  const maxW = Math.max(1, ...s.weekly_applied.map((w) => w.n));
  const funnelRows = [["Matched", c.matched + c.shortlisted + c.tailored + s.applied_total], ["Applied", s.applied_total],
    ["Got a reply", c.interviewing + c.offer + c.rejected], ["Interviewing", c.interviewing + c.offer], ["Offer", c.offer]];
  const top = Math.max(1, funnelRows[0][1]);
  const gaps = el("div", { class: "gaps-wrap" }, el("p", { class: "fine", text: "Counting skills across your matches..." }));
  put($("#view-stats"),
    el("div", { class: "figures" },
      fig(s.applied_total, "applications sent"),
      fig(s.response_rate !== null ? `${s.response_rate}%` : null, "got any reply"),
      fig(s.interview_rate !== null ? `${s.interview_rate}%` : null, "reached interviews"),
      fig(c.matched, "matches waiting")),
    el("div", {}, el("h3", { class: "section", text: "What your matches ask for" }), gaps),
    el("div", {}, el("h3", { class: "section", text: "Applications per week" }),
      s.weekly_applied.length
        ? el("div", { class: "bars" }, s.weekly_applied.map((w) =>
          el("div", { title: `Week of ${weekOf(w.week)}: ${w.n}` }, String(w.n), el("i", { style: `height:${(w.n / maxW) * 100}%` }), weekOf(w.week))))
        : el("p", { class: "empty", text: "Nothing yet. Your weekly rhythm shows up here once you start applying." })),
    el("div", {}, el("h3", { text: "Where jobs drop off" }),
      el("ul", { class: "funnel" }, funnelRows.map(([label, n]) =>
        el("li", {}, el("span", { text: label }), el("span", { class: "track" }, el("i", { style: `width:${(n / top) * 100}%` })), el("b", { text: String(n) }))))));
  try {
    const g = await api("/api/insights");
    if (g.jobs < 3) {
      put(gaps, el("p", { class: "fine", text: "Once you have a few matches, this shows which skills they keep asking for and whether your profile proves you have them." }));
      return;
    }
    put(gaps,
      el("p", { class: "fine", text: `Counted across your ${g.jobs} matched and active jobs. No AI involved, just counting.` }),
      el("div", { class: "gaps" },
        gapList("On your list, never shown", "You list these, but no bullet or project shows you using them. Quickest win: add a line that does.", g.unproven, g.jobs, "unproven"),
        gapList("Missing from your profile", "Asked for often and nowhere in your profile. Add them only if you really have them.", g.missing, g.jobs, "missing"),
        gapList("Your strongest overlap", "Wanted by these jobs and backed by your experience. Lead with them.", g.strong, g.jobs, "strong")));
  } catch (e) { put(gaps, el("p", { class: "fine", text: e.message })); }
}

// --------------------------------------------------------------- detail
async function openJob(id, switchTab) {
  if (state.view !== "jobs") await setView("jobs");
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
  } catch (e) { handleError(e); }
}

const fileOf = (jobId, art, label) => (art && art.file ? fileLink(jobId, art.file, label) : null);

function parse(art, fallback) {
  try { return art && art.content ? JSON.parse(art.content) : fallback; } catch { return fallback; }
}

function fitPanel(j, art, busyNow) {
  const s = state.summary || {};
  const fit = parse(art, null);
  const btn = el("button", { class: "btn", disabled: busyNow || !s.llm, text: fit ? "Check again" : "Check my fit" });
  btn.addEventListener("click", () => busy(btn, "Reading the posting...", async () => {
    try {
      const { task } = await api(`/api/job/${j.id}/fit`, { method: "POST", body: {} });
      await waitTask(task);
      openJob(j.id);
    } catch (e) { toast(e.message, true); }
  }));
  const head = el("div", { class: "fit-head" }, el("h3", { text: "Fit check" }), btn);
  if (!s.llm) {
    return el("div", { class: "section fit" }, head, el("p", { class: "fine" },
      "Turn on AI to see each requirement in this posting checked against your profile, with the line that proves it. ",
      el("button", { class: "linkish", text: "Open Settings", onclick: () => setView("settings") })));
  }
  if (!fit) {
    return el("div", { class: "section fit" }, head,
      el("p", { class: "fine", text: "Lists what this posting actually requires and shows, for each one, the line in your profile that covers it. Anything the AI can't back up with your own words counts as missing." }));
  }
  const stale = fit.profile_version && s.profile_version && fit.profile_version !== s.profile_version;
  const musts = fit.requirements.filter((r) => r.must);
  const nice = fit.requirements.filter((r) => !r.must);
  const reqList = (rows) => el("ul", { class: "reqs" }, rows.map((r) => el("li", { class: r.status },
    el("span", { class: "mark", "aria-label": r.status, text: MARK[r.status] || "?" }),
    el("div", {}, el("div", { class: "req", text: r.text }),
      r.evidence ? el("div", { class: "ev" }, el("span", { text: "Your profile: " }), el("q", { text: r.evidence })) : null))));
  const notes = [];
  if (fit.dropped) notes.push(fit.dropped > 1
    ? `${fit.dropped} items the AI listed weren't in the posting, so they were dropped.`
    : "1 item the AI listed wasn't in the posting, so it was dropped.");
  if (fit.unproven) notes.push(`${fit.unproven} "you have this" claim${fit.unproven > 1 ? "s" : ""} couldn't be found in your profile, so ${fit.unproven > 1 ? "they count" : "it counts"} as missing.`);
  return el("div", { class: "section fit" }, head,
    el("div", { class: "verdict" }, el("span", { class: `chip-v ${fit.verdict}`, text: VERDICT[fit.verdict] || fit.verdict }), el("span", { text: fit.summary })),
    stale ? el("p", { class: "warn", text: "Your profile changed since this check. Run it again to update." }) : null,
    musts.length ? el("div", {}, el("h4", { text: "Required" }), reqList(musts)) : null,
    nice.length ? el("div", {}, el("h4", { text: "Nice to have" }), reqList(nice)) : null,
    (fit.lead_with || []).length ? el("div", { class: "lead" }, el("h4", { text: "Lead with these" }),
      el("ul", {}, fit.lead_with.map((l) => el("li", { text: l })))) : null,
    notes.length ? el("p", { class: "fine", text: notes.join(" ") }) : null);
}

function changesPanel(art) {
  const data = parse(art, null);
  if (!data || !(data.changes || []).length) return null;
  const rows = data.changes.map((c) => el("li", { class: c.kept ? "kept" : "" },
    el("div", { class: "where", text: c.where }),
    el("div", { class: "before" }, el("span", { text: "Yours" }), el("p", { text: c.before || "(empty)" })),
    c.kept
      ? el("div", { class: "after" }, el("span", { text: "AI wanted" }), el("p", { text: c.after }),
        el("div", { class: "why-kept", text: `Not used: ${c.kept}. Your wording stayed.` }))
      : el("div", { class: "after" }, el("span", { text: "On the resume" }), el("p", { text: c.after }))));
  return el("details", { class: "changes" },
    el("summary", { text: `What the AI changed (${data.changes.length})` }),
    el("p", { class: "fine", text: "Every rewrite was checked: numbers must come from that same line, names and tools from your profile." }),
    el("ul", {}, rows));
}

function renderDetail({ job: j, events, artifacts, busy: busyNow }) {
  const d = $("#detail");
  const s = state.summary || {};
  const statusSel = el("select", { "aria-label": "Status", onchange: (e) => setStatus(j.id, e.target.value) },
    (s.statuses || Object.keys(STATUS_LABEL)).map((st) => el("option", { value: st, selected: st === j.status, text: STATUS_LABEL[st] || st })));

  const coverBox = el("input", { type: "checkbox", id: "cover-cb" });
  const actions = el("div", { class: "d-actions" });
  if (["matched", "filtered", "skipped", "new"].includes(j.status)) {
    actions.append(el("button", { class: "btn", onclick: () => setStatus(j.id, "shortlisted"), text: "Shortlist" }));
  }
  actions.append(el("button", { class: "btn", disabled: busyNow, onclick: (e) => tailor(j.id, e.target, coverBox.checked), text: artifacts.resume_html ? "Re-tailor resume" : "Tailor resume" }));
  if (s.llm) actions.append(el("label", { class: "check" }, coverBox, "with cover letter"));
  if (s.can_apply && (j.apply_url || j.url) && !["applied", "interviewing", "offer", "rejected", "ghosted"].includes(j.status)) {
    actions.append(el("button", { class: "btn primary", disabled: busyNow, onclick: (e) => copilot(j.id, e.target), text: "Pre-fill application" }));
  }
  if (j.status !== "applied") actions.append(el("button", { class: "btn", onclick: () => setStatus(j.id, "applied"), text: "Mark applied" }));
  if (j.status === "matched" || j.status === "shortlisted") actions.append(el("button", { class: "btn quiet", onclick: () => setStatus(j.id, "skipped"), text: "Skip" }));
  actions.append(statusSel);

  const why = el("ul", { class: "why" },
    (j.score_reasons || []).map((r) => el("li", { text: r })),
    (j.red_flags || []).map((r) => el("li", { class: "bad", text: r })),
    j.filtered_reason ? el("li", { class: "out", text: `Filtered out: ${j.filtered_reason}` }) : null);

  const files = el("div", { class: "files" },
    fileOf(j.id, artifacts.resume_pdf, "Resume (PDF)"),
    fileOf(j.id, artifacts.resume_html, "Resume (HTML)"),
    fileOf(j.id, artifacts.cover_letter, "Cover letter"));
  const noPdf = artifacts.resume_html && !artifacts.resume_pdf
    ? el("p", { class: "fine", text: "Open the resume and print it (Save as PDF) to get a PDF." }) : null;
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
        (() => {
          const fit = parse(artifacts.fit, null);
          if (j.llm_score == null && fit) return el("div", {}, "AI fit check ", el("b", { text: VERDICT[fit.verdict] || fit.verdict }));
          return el("div", {}, "AI review ", el("b", { text: j.llm_score ?? (s.llm ? "not reviewed yet" : "off") }));
        })(),
        j.track ? el("div", {}, "Track ", el("b", { text: j.track })) : null)),
    why,
    actions,
    fitPanel(j, artifacts.fit, busyNow),
    (files.children.length || warnings.length) ? el("div", { class: "section" },
      el("h3", { text: "Your application files" }), files, noPdf,
      warnings.length ? el("ul", { class: "warn" }, warnings.map((w) => el("li", { text: w }))) : null,
      changesPanel(artifacts.resume_html)) : null,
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
  const answers = parse(art, []);
  if (!answers.length) return null;
  const fields = answers.map((a) => {
    const ta = el("textarea", { rows: Math.min(6, Math.max(2, Math.ceil((a.answer || "").length / 90))) });
    ta.value = a.answer || "";
    ta.addEventListener("input", () => { a.edited = true; a.answer = ta.value; });
    const copy = el("button", { class: "linkish", type: "button", text: "Copy" });
    copy.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(ta.value); copy.textContent = "Copied"; setTimeout(() => { copy.textContent = "Copy"; }, 1500); }
      catch { toast("Your browser didn't allow copying. Select the text instead.", true); }
    });
    return el("div", {},
      el("label", {}, a.label + (a.required ? " *" : ""), el("span", { class: "src", text: a.source ? `from ${a.source}` : "" }), copy),
      ta,
      (a.warnings || []).length ? el("ul", { class: "warn" }, a.warnings.map((w) => el("li", { text: w }))) : null);
  });
  return el("div", { class: "section" },
    el("h3", { text: "Application questions" }),
    el("div", { class: "qa" }, fields),
    el("div", { class: "d-actions" }, el("button", {
      class: "btn", text: "Save answers", onclick: async () => {
        await api(`/api/job/${jobId}/answers`, { method: "PUT", body: { answers } });
        toast((state.summary || {}).can_apply ? "Answers saved. The pre-fill will use them." : "Answers saved");
      },
    })));
}

// -------------------------------------------------------------- actions
async function setStatus(id, status) {
  try {
    await api(`/api/job/${id}/status`, { method: "POST", body: { status } });
    toast(`Marked as ${(STATUS_LABEL[status] || status).toLowerCase()}`);
    await refresh(true);
  } catch (e) { handleError(e); }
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
    // a tailored match moves to the shortlist; follow it there instead of leaving an empty list
    openJob(id, state.jobs.some((j) => j.id === id) ? null : "shortlist");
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
  $("#run-sub").textContent = WEB
    ? "Reading each company's job board, one at a time in this tab, then scoring. The first run takes a few minutes, so keep the tab open."
    : "Pulling postings from your companies and boards, then scoring them. First runs take a minute or two.";
  $("#run-log").textContent = "";
  dlg.showModal();
  const streamed = [];
  const stopLog = onTaskLog((line) => { streamed.push(line); $("#run-log").textContent = streamed.slice(-60).join("\n"); });
  try {
    const { task } = await api("/api/run", { method: "POST", body: {} });
    const rep = await waitTask(task, (log) => { $("#run-log").textContent = log.slice(-60).join("\n"); });
    stopLog();
    const n = (rep.matched || []).length;
    $("#run-title").textContent = n ? `Hunt finished: ${n} new match${n > 1 ? "es" : ""}` : "Hunt finished";
    $("#run-sub").textContent = `${rep.new} new postings, ${rep.filtered} filtered out, ${rep.scored} scored.`
      + (rep.errors.length ? ` ${rep.errors.length} source(s) had problems:` : "");
    $("#run-log").textContent = rep.errors.join("\n");
    await setView("jobs");
    await refresh(true);
  } catch (e) {
    $("#run-title").textContent = "Hunt failed";
    $("#run-sub").textContent = e.message;
  } finally { stopLog(); btn.disabled = false; }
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
  if (state.view !== "jobs") { state.view = "jobs"; await setView("jobs"); }
  $$(".tab").forEach((t) => t.setAttribute("aria-selected", t.dataset.tab === tab ? "true" : "false"));
  $("#filters").classList.toggle("hidden", tab === "stats");
  await loadJobs();
}

// ------------------------------------------------------------------ boot
async function boot() {
  const st = await api("/api/state");
  // a file edited by hand that no longer loads: say so instead of quietly using the old copy
  if (st.error) toast(`One of your files didn't load, so offerhound is using the last good copy. ${st.error}`, true);
  if (!st.ready || st.profile_is_example) {
    state.view = "setup";
    $(".top").classList.add("hidden");
    ["filters", "setup", "followups"].forEach((id) => $(`#${id}`).classList.add("hidden"));
    show("view-setup");
    await openSetup($("#view-setup"), st, async (hunt) => {
      await setView("jobs");
      await refresh(false);
      if (hunt) runHunt();
    });
    return;
  }
  await setView("jobs");
  await refresh(false);
}

if (!TOKEN && !WEB) {
  show("view-split");
  put($("#list"), el("div", { class: "empty" },
    el("h3", { text: "Open offerhound from its window" }),
    el("p", { text: "For your privacy this page only works through the link offerhound opens for you (it carries a one-time key). Start it again with offerhound app." })));
} else {
  $$(".tab").forEach((t) => t.addEventListener("click", () => setTab(t.dataset.tab)));
  $("#home-link").addEventListener("click", (e) => { e.preventDefault(); setTab("matches"); });
  $("#run-btn").addEventListener("click", runHunt);
  $("#run-close").addEventListener("click", () => $("#run-dialog").close());
  $("#profile-btn").addEventListener("click", () => setView("profile"));
  $("#settings-btn").addEventListener("click", () => setView("settings"));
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
    if (state.view !== "jobs") return;
    if (e.target.closest("input, textarea, select, dialog[open]") || e.metaKey || e.ctrlKey || e.altKey) return;
    const idx = state.jobs.findIndex((j) => j.id === state.selected);
    if (e.key === "j" || e.key === "ArrowDown") { const n = state.jobs[idx + 1]; if (n) { e.preventDefault(); openJob(n.id); } }
    else if (e.key === "k" || e.key === "ArrowUp") { const p = state.jobs[idx - 1]; if (p) { e.preventDefault(); openJob(p.id); } }
    else if (e.key === "s" && state.selected) setStatus(state.selected, "shortlisted");
    else if (e.key === "x" && state.selected) setStatus(state.selected, "skipped");
    else if (e.key === "/") { e.preventDefault(); $("#q").focus(); }
  });

  boot().catch(handleError);
}
