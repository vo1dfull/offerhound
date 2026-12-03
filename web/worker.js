// Runs offerhound's own Python code in the browser (Pyodide), off the main thread.
// The page sends it the same requests it would send the local server; see boot.js.
// Files go in IndexedDB, mounted where the desktop version keeps its folder.

const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.29.5/full/";
const HOME = "/home/pyodide/offerhound";

importScripts(PYODIDE + "pyodide.js");

const say = (text) => postMessage({ type: "progress", text });
let py, web, files, pdf;

function sync(fromDisk) {
  return new Promise((resolve, reject) =>
    py.FS.syncfs(fromDisk, (err) => (err ? reject(err) : resolve())));
}

async function fetchBytes(url) {
  const res = await fetch(url, { cache: "no-cache" });
  if (!res.ok) throw new Error(`couldn't download ${url} (${res.status})`);
  return res.arrayBuffer();
}

async function boot() {
  say("Downloading Python");
  py = await loadPyodide({ indexURL: PYODIDE });
  say("Loading offerhound");
  files = await (await fetch("py/manifest.json", { cache: "no-cache" })).json();
  const [, code] = await Promise.all([py.loadPackage("sqlite3"), fetchBytes("py/" + files.offerhound)]);
  const site = py.runPython("import sysconfig; sysconfig.get_paths()['purelib']");
  py.unpackArchive(code, "zip", { extractDir: site });

  say("Opening your saved data");
  py.FS.mkdirTree(HOME);
  py.FS.mount(py.FS.filesystems.IDBFS, {}, HOME);
  try {
    await sync(true);
  } catch {
    postMessage({ type: "warn", text: "This browser won't let offerhound save anything (a private window, maybe). It works, but everything is gone when you close the tab." });
  }
  web = py.pyimport("offerhound.dashboard.web");
  web.start(HOME, (kind, line) => postMessage({ type: "log", kind, line }));
  postMessage({ type: "ready" });
}

// pypdf is only needed to read PDF resumes, so it loads the first time one comes in
function loadPdf() {
  pdf ||= fetchBytes("py/" + files.pypdf).then((whl) => {
    py.unpackArchive(whl, "wheel");
    py.runPython("import importlib; importlib.invalidate_caches()");
  });
  return pdf;
}

async function handle({ id, method, path, body, erase }) {
  try {
    await ready;
    if (erase) {
      web.erase();
      await sync(false);
      return postMessage({ id, status: 200, data: { ok: true } });
    }
    const [route, query = ""] = path.split("?", 2);
    if (route === "/api/resume" && /\.pdf$/i.test(JSON.parse(body || "{}").name || "")) await loadPdf();
    const reply = JSON.parse(web.call(method, route, query, body || ""));
    // reads that change nothing skip the save
    if (method !== "GET" || !/^\/api\/(task|state|options|backup)\b|^\/files\//.test(route)) await sync(false);
    postMessage({ id, ...reply });
  } catch (e) {
    postMessage({ id, status: 500, data: { error: String((e && e.message) || e) } });
  }
}

const ready = boot().catch((e) => {
  postMessage({ type: "fatal", text: String((e && e.message) || e) });
  throw e;
});
ready.catch(() => {});

// one request at a time: Python here has a single thread anyway
let queue = Promise.resolve();
onmessage = ({ data }) => {
  queue = queue.then(() => handle(data));
};
