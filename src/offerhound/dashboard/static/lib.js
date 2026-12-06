// Small helpers shared by the app's screens. No third-party code.
// Anything that came from the internet or a file is untrusted, so the DOM is
// built with textContent only. Never innerHTML with data.

const hash = new URLSearchParams(location.hash.slice(1));
if (hash.get("t")) {
  sessionStorage.setItem("oh-token", hash.get("t"));
  history.replaceState(null, "", location.pathname); // keep the token out of screenshots
}
export const TOKEN = sessionStorage.getItem("oh-token") || "";
// The browser version (website/app) runs the Python in a worker and puts this in place of the server.
const WORKER = globalThis.ohTransport;
export const WEB = Boolean(WORKER);

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k === "value") node.value = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

// DOM's replaceChildren() would render null as the text "null"; drop empties first.
export const put = (node, ...kids) =>
  node.replaceChildren(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false));

export class ApiError extends Error {
  constructor(message, data) { super(message); this.data = data; }
}

export async function api(path, opts = {}) {
  if (WEB) {
    const r = await WORKER.request(path, opts);
    if (r.status >= 400) throw new ApiError(r.data.error || `Request failed (${r.status})`, r.data);
    return r.data;
  }
  const res = await fetch(path, {
    method: opts.method || "GET",
    headers: { "X-OH-Token": TOKEN, ...(opts.body ? { "Content-Type": "application/json" } : {}) },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  let data = {};
  try { data = await res.json(); } catch { /* empty body */ }
  if (!res.ok) throw new ApiError(data.error || `Request failed (${res.status})`, data);
  return data;
}

export function toast(msg, isErr = false) {
  const box = $("#toasts");
  // the same message again (a second click, say) restarts the one on screen
  let t = [...box.children].find((n) => n.textContent === msg);
  if (t) clearTimeout(t._timer);
  else box.append(t = el("div", { class: "toast" + (isErr ? " err" : ""), text: msg }));
  t._timer = setTimeout(() => t.remove(), isErr ? 9000 : 4500);
}

// Lines a task logs while it runs. The server version shows them by polling
// (waitTask); in the browser the task finishes before its id comes back, so
// they're streamed instead. Returns a function that stops listening.
export const onTaskLog = (fn) => (WEB ? WORKER.onLog(fn) : () => {});

export const erase = () => WORKER.erase();

// The browser version downloads what it needs to read a PDF; the desktop one has it already.
export async function pdfReader() {
  if (!WEB) return;
  const r = await WORKER.pdfReader();
  if (r.status >= 400) throw new Error(r.data.error);
}

const bytes = (b64) => Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));

export function download(name, b64, type = "application/octet-stream") {
  const url = URL.createObjectURL(new Blob([bytes(b64)], { type }));
  const a = el("a", { href: url, download: name, class: "hidden" });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

// A link to one of a job's files (resume, cover letter).
export function fileLink(jobId, file, label) {
  const path = `/files/${jobId}/${encodeURIComponent(file)}`;
  if (!WEB) return el("a", { href: `${path}?t=${encodeURIComponent(TOKEN)}`, target: "_blank", rel: "noopener", text: label });
  return el("a", {
    href: "#", text: label, onclick: async (e) => {
      e.preventDefault();
      const tab = window.open("", "_blank"); // now, while it still counts as a click
      try {
        const r = await WORKER.request(path);
        if (r.status >= 400) throw new Error(r.data.error || "Couldn't open that file");
        if (!r.file.inline || !tab) {
          if (tab) tab.close();
          return download(r.file.name, r.file.data, r.file.type);
        }
        const url = URL.createObjectURL(new Blob([bytes(r.file.data)], { type: r.file.type }));
        tab.location.href = url;
        setTimeout(() => URL.revokeObjectURL(url), 60000);
      } catch (err) {
        if (tab) tab.close();
        toast(err.message, true);
      }
    },
  });
}

export async function waitTask(id, onLog) {
  for (;;) {
    const t = await api(`/api/task/${id}`);
    if (onLog) onLog(t.log || []);
    if (t.status === "done") return t.result;
    if (t.status === "error") throw new Error(t.error || "Task failed");
    await new Promise((r) => setTimeout(r, 900));
  }
}

// Run a button's job while showing that it's busy; restores the label after.
export async function busy(btn, label, fn) {
  const old = btn.textContent;
  btn.disabled = true;
  btn.textContent = label;
  try { return await fn(); }
  finally { btn.disabled = false; btn.textContent = old; }
}

export const ago = (iso) => {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  const say = (n, unit) => `${n} ${unit}${n === 1 ? "" : "s"} ago`;
  if (s < 3600) return say(Math.max(1, Math.round(s / 60)), "minute");
  if (s < 86400) return say(Math.round(s / 3600), "hour");
  return say(Math.round(s / 86400), "day");
};
// for the job list, where there's only room for "3d"
export const age = (iso) => {
  const d = Math.round((Date.now() - new Date(iso).getTime()) / 86400000);
  return d < 1 ? "new" : `${d}d`;
};
export const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);
export const heat = (s) => (s >= 75 ? "high" : s >= 55 ? "mid" : "");
// "2026-10-20" -> "Oct 20" (parsed as a local date, not UTC midnight)
export const weekOf = (d) => {
  const [y, m, day] = String(d).split("-").map(Number);
  return day ? new Date(y, m - 1, day).toLocaleDateString([], { month: "short", day: "numeric" }) : String(d);
};

export function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(",", 2)[1] || "");
    r.onerror = () => reject(new Error("Couldn't read that file"));
    r.readAsDataURL(file);
  });
}

// Form helpers
export function field(label, input, hint) {
  return el("label", { class: "field" }, el("span", { class: "lbl", text: label }), input,
    hint ? el("span", { class: "hint", text: hint }) : null);
}
export const input = (attrs = {}) => el("input", { type: "text", ...attrs });
// Values that still say TODO come through empty, with the TODO text as the hint.
export function todoInput(value, attrs = {}) {
  const isTodo = /TODO/.test(value || "");
  // "TODO e.g. Pune" -> "e.g. Pune", "TODO company" -> "company"
  const hint = isTodo ? value.replace(/^TODO\s*/i, "") : "";
  return el("input", { type: "text", ...attrs, value: isTodo ? "" : value || "",
    placeholder: attrs.placeholder ?? hint });
}
export const lines = (text) => String(text || "").split("\n").map((s) => s.trim()).filter(Boolean);
