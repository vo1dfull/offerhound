// Runs offerhound's own Python code in the browser (Pyodide), off the main thread.
// The page sends it the same requests it would send the local server; see boot.js.
// Files go in IndexedDB, mounted where the desktop version keeps its folder.

const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.29.5/full/";
const HOME = "/home/pyodide/offerhound";

importScripts(PYODIDE + "pyodide.js");

const say = (text) => postMessage({ type: "progress", text });
let py, web, files, wheel, pdf;

function sync(fromDisk) {
  return new Promise((resolve, reject) =>
    py.FS.syncfs(fromDisk, (err) => (err ? reject(err) : resolve())));
}

// A connection that goes quiet would otherwise hang forever, so: a time limit and a second try.
async function fetchBytes(url) {
  for (const seconds of [20, 45]) {
    try {
      const res = await fetch(url, { cache: "no-cache", signal: AbortSignal.timeout(seconds * 1000) });
      if (res.ok) return await res.arrayBuffer();
    } catch { /* offline, dropped or too slow */ }
  }
  throw new Error("Part of offerhound didn't download");
}

async function boot() {
  say("Downloading Python");
  py = await loadPyodide({ indexURL: PYODIDE });
  say("Loading offerhound");
  files = JSON.parse(new TextDecoder().decode(await fetchBytes("py/manifest.json")));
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
  getWheel().catch(() => {}); // so it's here by the time someone adds a resume
}

// pypdf reads PDF resumes. A failed download is forgotten, so trying again really tries again.
function getWheel() {
  wheel ||= fetchBytes("py/" + files.pypdf).catch((e) => { wheel = null; throw e; });
  return wheel;
}

async function loadPdf() {
  if (pdf) return;
  py.unpackArchive(await getWheel(), "wheel");
  py.runPython("import importlib; importlib.invalidate_caches()");
  pdf = true;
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

// The page asks for the PDF reader before it sends a PDF. That wait stays out of the
// queue, so a slow download doesn't hold up everything else.
async function fetchPdfReader(id) {
  try {
    await ready;
    await getWheel();
    postMessage({ id, status: 200, data: {} });
  } catch {
    postMessage({ id, status: 503, data: { error: "The PDF reader didn't download. Check your connection and try again, or use a Word or text file." } });
  }
}

// one request at a time: Python here has a single thread anyway
let queue = Promise.resolve();
onmessage = ({ data }) => {
  if (data.pdfReader) fetchPdfReader(data.id);
  else queue = queue.then(() => handle(data));
};
