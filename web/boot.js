// Browser version. offerhound's Python runs in worker.js; this gives app.js a
// way to reach it in place of the local server, and shows a loading screen
// while Python starts. Must run before app.js, and must not import lib.js
// (lib.js checks for the transport when it loads).

const worker = new Worker("worker.js");
const waiting = new Map();
const listeners = new Set();
let lastId = 0;
let dead = "";

const node = (tag, cls, text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text) n.textContent = text;
  return n;
};

const step = node("p", "boot-step", "Starting");
const cover = node("div", "boot");
cover.setAttribute("role", "status");
const card = node("div", "boot-card");
const mark = document.querySelector(".brand .mark");
card.append(
  mark ? mark.cloneNode(true) : "",
  node("h1", "", "offerhound"),
  step,
  node("div", "boot-bar"),
  node("p", "fine", "Runs entirely in this tab. The first visit downloads about 12 MB; after that it opens in seconds."),
);
cover.append(card);
document.body.append(cover);

function note(text) {
  const t = node("div", "toast err", text);
  document.getElementById("toasts").append(t);
  setTimeout(() => t.remove(), 15000);
}

function fail(text) {
  if (dead) return;
  dead = text;
  step.textContent = "offerhound couldn't start.";
  const why = node("p", "boot-err", text);
  const again = node("button", "btn primary", "Try again");
  again.addEventListener("click", () => location.reload());
  card.querySelector(".boot-bar").replaceWith(why, again);
  for (const resolve of waiting.values()) resolve({ status: 503, data: { error: text } });
  waiting.clear();
}

worker.onmessage = ({ data: m }) => {
  if (m.type === "progress") step.textContent = m.text;
  else if (m.type === "log") listeners.forEach((fn) => fn(m.line));
  else if (m.type === "warn") note(m.text);
  else if (m.type === "fatal") fail(`${m.text}. Check your connection and that nothing blocks cdn.jsdelivr.net.`);
  else if (m.type === "ready") {
    cover.classList.add("gone");
    setTimeout(() => cover.remove(), 400);
    // once there's something worth keeping, ask the browser not to clear it under storage pressure
    transport.request("/api/state").then((r) => {
      if (r.data && r.data.ready && navigator.storage && navigator.storage.persist) navigator.storage.persist();
    });
  } else if (waiting.has(m.id)) {
    waiting.get(m.id)(m);
    waiting.delete(m.id);
  }
};
worker.onerror = (e) => fail(`Python didn't load (${e.message || "the worker stopped"})`);

function send(msg) {
  if (dead) return Promise.resolve({ status: 503, data: { error: dead } });
  return new Promise((resolve) => {
    const id = ++lastId;
    waiting.set(id, resolve);
    worker.postMessage({ id, ...msg });
  });
}

const transport = {
  // -> {status, data} or, for /files/..., {status, file: {name, type, inline, data(base64)}}
  request(path, { method = "GET", body } = {}) {
    return send({ method, path, body: body === undefined ? "" : JSON.stringify(body) });
  },
  erase: () => send({ erase: true }),
  pdfReader: () => send({ pdfReader: true }),
  onLog(fn) {
    listeners.add(fn);
    return () => listeners.delete(fn);
  },
};
globalThis.ohTransport = transport;
