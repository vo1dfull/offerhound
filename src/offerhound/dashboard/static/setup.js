// Setup, profile and settings screens. Everything here writes the same plain files
// the terminal version uses (offerhound.toml, profile.toml, .env).
import { $, WEB, api, busy, download, el, erase, field, fileToBase64, input, lines, pdfReader, put, toast, todoInput, waitTask } from "./lib.js";

// Edits on the profile page that haven't been saved yet.
let unsaved = false;
export function okToLeave() {
  if (unsaved && !confirm("Leave without saving your profile?")) return false;
  unsaved = false;
  return true;
}
window.addEventListener("beforeunload", (e) => { if (unsaved) e.preventDefault(); });

let optionsCache = null;
export async function getOptions() {
  if (!optionsCache) optionsCache = await api("/api/options");
  return optionsCache;
}

// A labelled block for controls that aren't a single input (a <label> would
// forward clicks on its text to the first button inside).
const group = (label, node, hint) => el("div", { class: "field" }, el("span", { class: "lbl", text: label }), node,
  hint ? el("span", { class: "hint", text: hint }) : null);

// ------------------------------------------------------------ hunt choices
function huntForm(opt, choices) {
  const c = { ...choices, roles: [...(choices.roles || [])], cities: [...(choices.cities || [])] };
  const chips = el("div", { class: "chips", role: "group", "aria-label": "Roles" },
    opt.roles.map((r) => {
      const b = el("button", { type: "button", class: "chip", "aria-pressed": c.roles.includes(r.key) ? "true" : "false", text: r.name });
      b.addEventListener("click", () => {
        const on = b.getAttribute("aria-pressed") !== "true";
        b.setAttribute("aria-pressed", on ? "true" : "false");
        c.roles = on ? [...c.roles, r.key] : c.roles.filter((k) => k !== r.key);
      });
      return b;
    }));
  const select = (items, value, onChange, blank) => {
    const s = el("select", {}, blank ? el("option", { value: "", text: blank }) : null,
      items.map((i) => el("option", { value: i.key, text: i.name, selected: i.key === value })));
    s.addEventListener("change", () => onChange(s.value));
    return s;
  };
  const cities = input({ value: c.cities.join(", ") });
  const setCityHint = () => {
    const r = opt.regions.find((x) => x.key === c.region);
    cities.placeholder = r && r.examples.length ? `e.g. ${r.examples.join(", ")}` : "e.g. Berlin, Munich";
  };
  setCityHint();
  cities.addEventListener("input", () => { c.cities = cities.value.split(",").map((s) => s.trim()).filter(Boolean); });
  const box = (label, key) => {
    const cb = el("input", { type: "checkbox", checked: c[key] });
    cb.addEventListener("change", () => { c[key] = cb.checked; });
    return el("label", { class: "check" }, cb, label);
  };
  const node = el("div", { class: "form" },
    group("Roles you want (pick any)", chips),
    el("div", { class: "grid2" },
      field("Experience level", select(opt.levels, c.level, (v) => { c.level = v; })),
      field("Where you're based", select(opt.regions, c.region, (v) => { c.region = v; setCityHint(); }))),
    el("div", { class: "row-checks" }, box("Open to remote", "remote"), box("Open to hybrid", "hybrid")),
    field("Cities you could work from", cities, "Comma separated. Leave empty if you only want remote jobs."),
    field("Industry (optional)", select(opt.industries, c.industry, (v) => { c.industry = v; }, "Any industry")));
  return {
    node,
    read() {
      if (!c.roles.length) throw new Error("Pick at least one kind of role");
      if (!c.remote && !c.cities.length) throw new Error("With remote off, add at least one city");
      return c;
    },
  };
}

// ---------------------------------------------------------------------- AI
const SHARED_NOTE = "No key needed. Requests go through offerhound's relay to Google's Gemini on its free tier, where Google may use what's sent to improve its products and people there may read it. That's the job post plus your name, location and work history, never your email or phone (resume import stays in the browser with this option). Everyone gets a few requests a minute and about 60 a day, and hunts don't use it. If any of that matters to you, pick a provider and use your own key.";

function aiForm(opt, ai) {
  const provider = el("select", {}, opt.providers.map((p) => el("option", { value: p.key, text: p.name, selected: p.key === ai.provider })));
  const model = input({ value: ai.model || "", placeholder: "model name" });
  const baseUrl = input({ value: ai.base_url || "", placeholder: "https://.../v1" });
  const key = el("input", { type: "password", autocomplete: "off", spellcheck: "false" });
  const keyLink = el("a", { target: "_blank", rel: "noopener noreferrer" });
  const result = el("div", { class: "ai-result", role: "status" });
  const keyField = field("API key", key);
  const forget = el("button", { type: "button", class: "linkish", text: "Remove the saved key" });
  const urlField = field("Base URL", baseUrl);
  const modelField = field("Model", model, "The default works. Change it if you prefer another model.");
  const note = el("p", { class: "fine" });
  let lastProvider = ai.provider;

  const sync = () => {
    const p = opt.providers.find((x) => x.key === provider.value);
    if (provider.value !== lastProvider) { model.value = p.model; lastProvider = provider.value; }
    const off = provider.value === "none";
    modelField.classList.toggle("hidden", off || p.shared);
    urlField.classList.toggle("hidden", provider.value !== "custom");
    keyField.classList.toggle("hidden", off || p.no_key);
    key.placeholder = ai.has_key ? `Saved (${ai.key_hint}). Paste a new key to replace it.` : "Paste your key";
    forget.classList.toggle("hidden", !ai.has_key);
    keyLink.classList.toggle("hidden", !p.key_url);
    if (p.key_url) { keyLink.href = p.key_url; keyLink.textContent = `Get a ${p.name.split(" (")[0]} key`; }
    put(note, p.shared ? SHARED_NOTE : where);
  };
  const where = WEB
    ? "Your key is saved in this browser, for this site, and only sent to the provider you pick. Anyone using this browser profile could find it, so on a shared computer remove it when you're done. A key with a spending limit is a good idea either way."
    : "Your key is saved in the .env file in your offerhound folder and only sent to the provider you pick.";
  provider.addEventListener("change", sync);
  sync();

  const save = async () => {
    const body = { provider: provider.value, model: model.value.trim(), base_url: baseUrl.value.trim() };
    if (key.value.trim()) body.api_key = key.value.trim();
    const res = await api("/api/settings/ai", { method: "PUT", body });
    key.value = "";
    ai = res.ai;
    sync();
    return res;
  };
  const test = async () => {
    put(result, "Checking...");
    result.className = "ai-result";
    const r = await api("/api/settings/ai/test", { method: "POST", body: {} });
    result.className = "ai-result " + (r.ok ? "ok" : "bad");
    put(result, r.ok ? `Working. ${r.model} answered.` : r.error);
    return r.ok;
  };
  forget.addEventListener("click", () => busy(forget, "Removing...", async () => {
    try {
      const res = await api("/api/settings/ai", { method: "PUT", body: { provider: ai.provider, model: ai.model || "", base_url: ai.base_url || "", api_key: "" } });
      ai = res.ai;
      sync();
      put(result);
      toast("Key removed");
    } catch (e) { toast(e.message, true); }
  }));
  const node = el("div", { class: "form" },
    field("Provider", provider),
    keyField, el("div", { class: "keylink" }, keyLink, forget),
    modelField, urlField,
    note,
    result);
  return { node, save, test };
}

// ------------------------------------------------------------------ resume
// `last` is a result to show from the start: the profile page redraws itself after an upload.
// onBusy(true/false) wraps every read.
let lastResume = null; // kept for "Read it again with AI"
function resumeDrop(onDone, { last, main = true, onBusy = () => {} } = {}) {
  const status = el("div", { class: "drop-status", role: "status" });
  const show = (r) => put(status, el("b", { text: `Got it: ${r.roles} role${r.roles === 1 ? "" : "s"}, ${r.projects} project${r.projects === 1 ? "" : "s"}, ${r.bullets} bullet points, ${r.skills} skills.` }),
    r.used_llm ? " Read by AI, and every line checked against your file." : "",
    (r.notes || []).length ? el("ul", { class: "warn" }, r.notes.map((n) => el("li", { text: n }))) : null,
    r.can_ai && !r.used_llm && lastResume ? el("div", { class: "again" },
      el("button", { type: "button", class: "btn", text: "Read it again with AI", onclick: () => upload(lastResume, true) }),
      el("span", { class: "fine", text: "Better at telling job titles from company names. Sends the text of your resume to your AI provider." })) : null);
  const file = el("input", { type: "file", accept: ".pdf,.docx,.txt,.md,.json", class: "hidden" });
  const pick = el("button", { type: "button", class: main ? "btn primary" : "btn", text: "Choose a file" });
  const zone = el("div", { class: "drop" },
    el("b", { text: "Drop your resume here" }),
    el("span", { text: `PDF, Word, text or Markdown. It stays ${WEB ? "in this browser" : "on this computer"}.` }),
    pick, file, status);
  const upload = async (f, ai = false) => {
    if (!f) return;
    if (f.size > 12 * 1024 * 1024) { toast("That file is over 12 MB. Try a smaller export.", true); return; }
    pick.disabled = true;
    onBusy(true);
    zone.classList.add("working");
    const before = [...status.children].filter((n) => !n.classList.contains("bad"));
    const clock = el("span", { "aria-hidden": "true" });
    put(status, ai ? "The AI is reading your resume. This can take a minute." : `Reading ${f.name}...`, clock);
    const start = Date.now();
    const tick = setInterval(() => {
      const s = Math.round((Date.now() - start) / 1000);
      if (s >= 3) clock.textContent = ` ${s}s`;
    }, 1000);
    try {
      if (/\.pdf$/i.test(f.name)) {
        const slow = setTimeout(() => put(status, "Downloading the PDF reader. Your connection looks slow.", clock), 5000);
        await pdfReader().finally(() => clearTimeout(slow));
        if (!zone.isConnected) return; // they moved on
        put(status, ai ? "The AI is reading your resume. This can take a minute." : `Reading ${f.name}...`, clock);
      }
      const { task } = await api("/api/resume", { method: "POST", body: { name: f.name, data: await fileToBase64(f), ai } });
      const r = await waitTask(task);
      lastResume = f;
      show(r);
      pick.className = "btn"; // done here, so the next step is the one to press
      pick.textContent = "Use a different file";
      onDone(r);
    } catch (e) {
      // an AI that failed leaves the first reading in place
      put(status, el("p", { class: "bad", text: e.message }), ai ? before : null);
    } finally {
      clearInterval(tick);
      onBusy(false);
      pick.disabled = false;
      file.value = ""; // so picking the same file again counts as a change
      zone.classList.remove("working");
    }
  };
  if (last) show(last);
  pick.addEventListener("click", () => file.click());
  file.addEventListener("change", () => upload(file.files[0]));
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("over"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", (e) => { e.preventDefault(); zone.classList.remove("over"); upload(e.dataTransfer.files[0]); });
  return zone;
}

// ----------------------------------------------------------------- profile
const BASICS = [
  ["first_name", "First name", ""], ["last_name", "Last name", ""],
  ["email", "Email", "you@example.com"], ["phone", "Phone", "+1 555 0100"],
  ["location", "City, country", "Toronto, Canada"], ["headline", "Headline", "Backend developer, CS grad"],
  ["linkedin", "LinkedIn", "https://www.linkedin.com/in/..."], ["github", "GitHub", "https://github.com/..."],
  ["portfolio", "Website", ""], ["current_company", "Current company", ""],
];
const ANSWERS = [
  ["work_authorization", "Can you work there?", "Yes, I can work here without a visa"],
  ["sponsorship", "Need visa sponsorship?", "No"],
  ["start_date", "When can you start?", "Two weeks after an offer"],
  ["notice_period", "Notice period", "None"],
  ["relocation", "Relocation", "Open to relocating for the right role"],
  ["expected_compensation", "Expected pay (leave empty to answer it yourself)", ""],
];

function bind(obj, key, node, read = (n) => n.value) {
  node.addEventListener("input", () => { obj[key] = read(node); });
  return node;
}
const clean = (v) => (/TODO/.test(v || "") ? "" : v || "");

function basicsBlock(p, short = false) {
  const keys = short ? BASICS.filter(([k]) => !["portfolio", "current_company"].includes(k)) : BASICS;
  const summary = bind(p.basics, "summary", el("textarea", { rows: 3, placeholder: "Two plain sentences about what you do and what you've achieved." }));
  summary.value = clean(p.basics.summary);
  return el("div", { class: "grid2" },
    keys.map(([k, label, ph]) => field(label, bind(p.basics, k, todoInput(p.basics[k], { placeholder: ph })))),
    el("div", { class: "span2" }, field("Summary", summary)));
}

function answersBlock(p) {
  return el("div", { class: "grid2" },
    ANSWERS.map(([k, label, ph]) => field(label, bind(p.answers, k, todoInput(p.answers[k], { placeholder: ph })))));
}

// Blank out TODO placeholders before saving so they don't end up on a resume.
function scrub(p) {
  const walk = (o) => {
    if (Array.isArray(o)) return o.map(walk).filter((x) => x !== "");
    if (o && typeof o === "object") return Object.fromEntries(Object.entries(o).map(([k, v]) => [k, walk(v)]));
    return typeof o === "string" ? clean(o) : o;
  };
  return walk(p);
}

async function saveProfile(p) {
  const res = await api("/api/profile", { method: "PUT", body: { profile: scrub(p) } });
  return res;
}

function entryList(title, items, make, blank, addLabel) {
  const wrap = el("div", { class: "entries" });
  const change = (fn) => () => { fn(); draw(); wrap.dispatchEvent(new Event("input", { bubbles: true })); };
  const draw = () => put(wrap, items.map((it, i) => el("div", { class: "entry" },
    make(it),
    el("div", { class: "entry-foot" }, el("button", {
      type: "button", class: "btn quiet danger", text: "Remove", onclick: change(() => items.splice(i, 1)),
    })))),
  el("button", { type: "button", class: "btn", text: addLabel, onclick: change(() => items.push(blank())) }));
  draw();
  return el("section", { class: "ed-sec" }, el("h3", { text: title }), wrap);
}

function bulletsArea(obj, key, label, ph) {
  const ta = el("textarea", { rows: Math.max(3, (obj[key] || []).length + 1), placeholder: ph });
  ta.value = (obj[key] || []).map(clean).filter(Boolean).join("\n");
  ta.addEventListener("input", () => { obj[key] = lines(ta.value); });
  return field(label, ta, "One per line.");
}

export async function renderProfile(root, onSaved, imported) {
  const { profile: p, todos } = await api("/api/profile");
  const exp = entryList("Experience", p.experience, (e) => el("div", { class: "grid2" },
    field("Job title", bind(e, "title", todoInput(e.title))), field("Company", bind(e, "company", todoInput(e.company))),
    field("Start", bind(e, "start", todoInput(e.start, { placeholder: "Jun 2024" }))),
    field("End", bind(e, "end", todoInput(e.end, { placeholder: "empty = present" }))),
    el("div", { class: "span2" }, bulletsArea(e, "bullets", "What you did", "Built X that did Y, cutting Z by 30%"))),
  () => ({ company: "", title: "", start: "", end: "", location: "", url: "", bullets: [] }), "Add a role");
  const edu = entryList("Education", p.education, (e) => el("div", { class: "grid2" },
    field("School", bind(e, "school", todoInput(e.school))), field("Degree", bind(e, "degree", todoInput(e.degree))),
    field("Start", bind(e, "start", todoInput(e.start))), field("End", bind(e, "end", todoInput(e.end))),
    field("Grade (optional)", bind(e, "grade", todoInput(e.grade)))),
  () => ({ school: "", degree: "", start: "", end: "", location: "", grade: "", details: [] }), "Add education");
  const prj = entryList("Projects", p.projects, (e) => el("div", { class: "grid2" },
    field("Name", bind(e, "name", todoInput(e.name))), field("Link", bind(e, "url", todoInput(e.url))),
    el("div", { class: "span2" }, field("Built with", bind(e, "tech", todoInput((e.tech || []).join(", ")), (n) => n.value.split(",").map((s) => s.trim()).filter(Boolean)), "Comma separated.")),
    el("div", { class: "span2" }, bulletsArea(e, "bullets", "What it does / what you did", ""))),
  () => ({ name: "", url: "", tech: [], bullets: [] }), "Add a project");

  const skillsTa = el("textarea", { rows: 4 });
  skillsTa.value = Object.entries(p.skills || {}).map(([g, v]) => `${g}: ${v.map(clean).filter(Boolean).join(", ")}`).join("\n");
  skillsTa.addEventListener("input", () => {
    const out = {};
    for (const line of lines(skillsTa.value)) {
      const [g, rest] = line.includes(":") ? [line.slice(0, line.indexOf(":")), line.slice(line.indexOf(":") + 1)] : ["core", line];
      out[g.trim() || "core"] = [...(out[g.trim() || "core"] || []), ...rest.split(",").map((s) => s.trim()).filter(Boolean)];
    }
    p.skills = out;
  });

  const save = el("button", { class: "btn primary", text: "Save profile" });
  const state = el("span", { class: "fine", role: "status" });
  const mark = (on) => { unsaved = on; state.textContent = on ? "Unsaved changes" : ""; };
  mark(false);
  save.addEventListener("click", () => busy(save, "Saving...", async () => {
    try {
      const r = await saveProfile(p);
      mark(false);
      toast(r.todos.length ? `Saved. ${r.todos.length} field(s) still say TODO.` : "Profile saved");
      if (onSaved) onSaved();
    } catch (e) { toast(e.message, true); }
  }));

  put(root, el("div", { oninput: (e) => { if (e.target.type !== "file") mark(true); } },
    el("div", { class: "page-head" },
      el("h2", { text: "Your profile" }),
      el("p", { text: "The only thing the AI may use about you. It can pick and rephrase lines from here, never add new ones." }),
      todos.length ? el("p", { text: `${todos.length} field${todos.length > 1 ? "s are" : " is"} still empty. Fill in what applies and leave the rest blank.` }) : null),
    el("section", { class: "ed-sec" }, el("h3", { text: "Start from your resume" }),
      el("p", { class: "fine", text: "Uploading replaces what's below. The current profile is kept as a backup file." }),
      resumeDrop((r) => renderProfile(root, onSaved, r), { last: imported, main: false })),
    el("section", { class: "ed-sec" }, el("h3", { text: "About you" }), basicsBlock(p)),
    exp, prj, edu,
    el("section", { class: "ed-sec" }, el("h3", { text: "Skills" }),
      field("Group: skills", skillsTa, 'One group per line, like "languages: Python, SQL". Only list what you can talk about.')),
    el("section", { class: "ed-sec" }, el("h3", { text: "Certifications and awards" }), el("div", { class: "grid2" },
      bulletsArea(p, "certifications", "Certifications", ""), bulletsArea(p, "achievements", "Achievements", ""))),
    el("section", { class: "ed-sec" }, el("h3", { text: "Answers for application forms" }),
      el("p", { class: "fine", text: "Used to pre-fill forms. Questions about gender, religion, disability and the like are never filled in." }),
      answersBlock(p)),
    el("div", { class: "savebar" }, state, save)));
}

// ---------------------------------------------------------------- settings
export async function renderSettings(root, onSaved) {
  const [opt, s] = await Promise.all([getOptions(), api("/api/settings")]);
  const hunt = huntForm(opt, s.choices);
  const ai = aiForm(opt, s.ai);
  const saveHunt = el("button", { class: "btn primary", text: "Save and rebuild my search" });
  saveHunt.addEventListener("click", () => busy(saveHunt, "Saving...", async () => {
    try {
      await api("/api/settings/hunt", { method: "PUT", body: { choices: hunt.read() } });
      toast("Saved. Run a hunt to use the new search.");
      if (onSaved) onSaved();
    } catch (e) { toast(e.message, true); }
  }));
  const saveAi = el("button", { class: "btn primary", text: "Save and test" });
  saveAi.addEventListener("click", () => busy(saveAi, "Testing...", async () => {
    try { await ai.save(); toast("AI settings saved"); await ai.test(); if (onSaved) onSaved(); } catch (e) { toast(e.message, true); }
  }));
  const quit = el("button", { class: "btn danger", text: "Quit offerhound" });
  quit.addEventListener("click", async () => {
    await api("/api/quit", { method: "POST", body: {} }).catch(() => {});
    document.body.replaceChildren(el("div", { class: "empty" }, el("h3", { text: "offerhound has stopped" }), el("p", { text: "You can close this window." })));
    window.close();
  });
  put(root,
    el("div", { class: "page-head" }, el("h2", { text: "Settings" })),
    el("section", { class: "ed-sec" }, el("h3", { text: "What you're looking for" }),
      el("p", { class: "fine", text: "Saving rebuilds your search: the roles and keywords, the location rules and a fresh list of company job boards that fit." }),
      hunt.node, el("div", { class: "d-actions" }, saveHunt)),
    el("section", { class: "ed-sec" }, el("h3", { text: "AI" }),
      el("p", { class: "fine", text: "Optional. With AI on, offerhound checks each job's requirements against your profile, rewrites resume lines in the job's words and drafts answers. Everything it writes is fact-checked against your profile." }),
      ai.node, el("div", { class: "d-actions" }, saveAi)),
    WEB ? browserData() : el("section", { class: "ed-sec" }, el("h3", { text: "Your files" }),
      el("p", { class: "fine" }, "Everything lives in ", el("code", { text: s.home }), ". The folder is yours: plain text files plus a small database, nothing uploaded anywhere."),
      el("div", { class: "d-actions" }, quit)));
}

// A button that asks for a backup zip and puts it back. Returns [button, its hidden file input].
function restoreButton(cls, label) {
  const file = el("input", { type: "file", accept: ".zip", class: "hidden" });
  const btn = el("button", { type: "button", class: cls, text: label });
  btn.addEventListener("click", () => file.click());
  file.addEventListener("change", () => {
    const f = file.files[0];
    file.value = "";
    if (!f || !confirm(`Replace what's saved here with ${f.name}?`)) return;
    busy(btn, "Restoring...", async () => {
      try {
        const r = await api("/api/restore", { method: "POST", body: { data: await fileToBase64(f) } });
        toast(`Restored ${r.files} files`);
        setTimeout(() => location.reload(), 900);
      } catch (e) { toast(e.message, true); }
    });
  });
  return [btn, file];
}

// The browser version keeps everything in this browser's storage, so it needs a way out.
function browserData() {
  const save = el("button", { class: "btn", text: "Download a backup" });
  save.addEventListener("click", () => busy(save, "Packing...", async () => {
    try {
      const r = await api("/api/backup");
      download(r.name, r.data, "application/zip");
      toast("Backup downloaded. It has everything except your AI key.");
    } catch (e) { toast(e.message, true); }
  }));
  const restore = restoreButton("btn", "Restore a backup");
  const wipe = el("button", { class: "btn danger", text: "Erase everything" });
  wipe.addEventListener("click", () => {
    if (!confirm("Erase your profile, jobs, settings and AI key from this browser? This can't be undone, so download a backup first if you might want them back.")) return;
    busy(wipe, "Erasing...", async () => {
      await erase();
      location.reload();
    });
  });
  return el("section", { class: "ed-sec" }, el("h3", { text: "Your data" }),
    el("p", { class: "fine", text: "Everything is saved in this browser, for this site only. Nothing is kept on a server. Apart from loading Python from a public CDN, the only requests go to job boards and, if you turned it on, your AI provider." }),
    el("p", { class: "fine", text: "Clearing this site's data in your browser deletes it all, so download a backup now and then. A backup is the same folder the desktop app uses, so it also moves your data to another browser or to the app." }),
    el("div", { class: "d-actions" }, save, restore, wipe));
}

// ------------------------------------------------------------------ wizard
const STEPS = ["What you want", "AI", "Your resume", "Details", "Done"];

export async function openSetup(root, state, onFinish) {
  const opt = await getOptions();
  let step = !state.has_config ? 0 : 2;
  let settings = await api("/api/settings");
  let profile = null;

  const progress = () => el("ol", { class: "steps" }, STEPS.map((name, i) =>
    el("li", { class: i === step ? "now" : i < step ? "done" : "", "aria-current": i === step ? "step" : null, text: name })));
  const nav = (...buttons) => el("div", { class: "wiz-nav" }, step > 0 && step < 4 ? el("button", { class: "btn quiet", text: "Back", onclick: () => go(step - 1) }) : el("span"), el("div", { class: "wiz-right" }, buttons));
  const go = (n) => { step = n; draw().catch((e) => toast(e.message, true)); };

  async function draw() {
    let body;
    if (step === 0) {
      const hunt = huntForm(opt, settings.choices);
      const next = el("button", { class: "btn primary", text: "Next" });
      next.addEventListener("click", () => busy(next, "Setting up...", async () => {
        try {
          await api("/api/setup", { method: "POST", body: { choices: hunt.read() } });
          settings = await api("/api/settings");
          go(1);
        } catch (e) { toast(e.message, true); }
      }));
      body = [el("h2", { text: "What are you looking for?" }),
        el("p", { class: "lede", text: "This picks the job boards to watch and the rules for what counts as a match. You can change it any time." }),
        WEB && !state.has_config ? el("p", { class: "fine wiz-restore" }, "Used offerhound before? ", ...restoreButton("linkish", "Restore a backup")) : null,
        hunt.node, nav(next)];
    } else if (step === 1) {
      // no key yet: start on the shared AI where there is one (Groq otherwise), unless a no-key option is already picked
      const cur = opt.providers.find((p) => p.key === settings.ai.provider);
      const first = opt.providers.find((p) => p.shared) || opt.providers.find((p) => p.key === "groq");
      const fresh = !settings.ai.has_key && (!cur || cur.key === "none" || !cur.no_key);
      const ai = aiForm(opt, fresh ? { ...settings.ai, provider: first.key, model: first.model } : settings.ai);
      const next = el("button", { class: "btn primary", text: "Save and test" });
      next.addEventListener("click", () => busy(next, "Testing...", async () => {
        try {
          await ai.save();
          settings = await api("/api/settings");
          if (settings.ai.provider === "none" || await ai.test()) go(2);
        } catch (e) { toast(e.message, true); }
      }));
      body = [el("h2", { text: "Turn on AI (optional)" }),
        el("p", { class: "lede", text: "AI reads each job's requirements and checks them against your profile, rewrites resume lines in the job's words and drafts answers. It can only use facts from your resume, and every line it writes gets checked." }),
        ai.node, nav(el("button", { class: "btn quiet", text: "Skip for now", onclick: () => go(2) }), next)];
    } else if (step === 2) {
      const next = el("button", { class: "btn primary", text: "Next", disabled: state.profile_is_example });
      next.addEventListener("click", () => go(3));
      body = [el("h2", { text: "Add your resume" }),
        el("p", { class: "lede", text: "offerhound builds your profile from it. Anything it can't find stays blank for you to fill in, never guessed." }),
        resumeDrop(() => { state.profile_is_example = false; }, { onBusy: (on) => { next.disabled = on || state.profile_is_example; } }),
        nav(el("button", { class: "btn quiet", text: "I'll type it in", onclick: () => go(3) }), next)];
    } else if (step === 3) {
      profile = (await api("/api/profile")).profile;
      const next = el("button", { class: "btn primary", text: "Save" });
      next.addEventListener("click", () => busy(next, "Saving...", async () => {
        try {
          if (!clean(profile.basics.first_name).trim()) {
            const first = $("input", root);
            first.setAttribute("aria-invalid", "true");
            first.focus();
            throw new Error("Add your first name");
          }
          await saveProfile(profile);
          go(4);
        } catch (e) { toast(e.message, true); }
      }));
      body = [el("h2", { text: "Check the details" }),
        el("p", { class: "lede", text: "These go on your resume and into application forms. You can edit your experience and skills later under Profile." }),
        basicsBlock(profile, true), el("h3", { class: "sub", text: "Questions most applications ask" }), answersBlock(profile), nav(next)];
    } else {
      const go1 = el("button", { class: "btn primary big", text: "Run my first hunt" });
      go1.addEventListener("click", () => onFinish(true));
      body = [el("h2", { text: "You're set" }),
        el("p", { class: "lede", text: "The first hunt reads a few thousand postings from the boards picked for you and keeps the ones that fit. It takes a minute or two." }),
        el("div", { class: "wiz-done" }, go1, el("button", { class: "btn quiet", text: "Not now", onclick: () => onFinish(false) }))];
    }
    window.scrollTo(0, 0);
    put(root, el("div", { class: "wizard" }, el("div", { class: "wiz-brand" }, $(".brand .mark").cloneNode(true), el("b", { text: "offerhound" })), progress(), el("div", { class: "card" }, body)));
  }
  await draw();
}
