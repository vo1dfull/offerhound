"""Build the browser version into website/app/ (generated, not committed).

    python scripts/build_web.py
    python -m http.server -d website 8000    # then open http://localhost:8000/app/

Same UI files as the desktop app, plus web/boot.js and web/worker.js, the
offerhound package as a zip, and pypdf (for PDF resumes), checked against a
pinned hash. The Pages workflow runs this before publishing the site.
"""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "src" / "offerhound"
STATIC = PKG / "dashboard" / "static"
OUT = ROOT / "website" / "app"

PYPDF_VERSION = "7.2.0"
PYPDF_SHA256 = "5edb9b033dd55cecead9303370e6854c1a3b979669bde1c46024cde0228405b1"

# The page itself only talks to its own files; the worker does the network calls.
CSP = (
    "default-src 'self'; script-src 'self'; worker-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'"
)


def package_zip() -> bytes:
    """offerhound's code, laid out for site-packages. Same bytes for the same code."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(PKG.rglob("*")):
            rel = f.relative_to(PKG.parent)
            if not f.is_file() or "__pycache__" in rel.parts or f.suffix == ".pyc":
                continue
            if STATIC in f.parents:  # the page serves these itself
                continue
            info = zipfile.ZipInfo(rel.as_posix(), date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, f.read_bytes())
    return buf.getvalue()


def pypdf_wheel(dest: Path) -> str:
    name = f"pypdf-{PYPDF_VERSION}-py3-none-any.whl"
    cache = ROOT / "build" / name
    if not cache.exists():
        with urllib.request.urlopen(f"https://pypi.org/pypi/pypdf/{PYPDF_VERSION}/json", timeout=30) as r:
            urls = [u["url"] for u in json.load(r)["urls"] if u["filename"] == name]
        if not urls:
            sys.exit(f"pypdf {PYPDF_VERSION} has no {name} on PyPI")
        with urllib.request.urlopen(urls[0], timeout=60) as r:
            data = r.read()
        cache.parent.mkdir(exist_ok=True)
        cache.write_bytes(data)
    data = cache.read_bytes()
    if hashlib.sha256(data).hexdigest() != PYPDF_SHA256:
        cache.unlink()
        sys.exit(f"{name} doesn't match the pinned hash; refusing to ship it")
    (dest / name).write_bytes(data)
    return name


def index_html() -> str:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    swaps = [
        (
            '  <meta name="viewport"',
            f'  <meta http-equiv="Content-Security-Policy" content="{CSP}">\n'
            '  <meta name="referrer" content="no-referrer">\n'
            '  <meta name="description" content="offerhound in your browser: finds jobs that fit you and '
            'tailors your resume without inventing anything. Your data stays in this browser.">\n'
            '  <meta name="viewport"',
        ),
        (
            '  <script type="module" src="app.js"></script>',
            '  <script type="module" src="boot.js"></script>\n  <script type="module" src="app.js"></script>',
        ),
    ]
    for old, new in swaps:
        if html.count(old) != 1:
            sys.exit(f"index.html changed, update build_web.py: {old.strip()!r}")
        html = html.replace(old, new)
    return html


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    py = OUT / "py"
    py.mkdir(parents=True)
    for f in STATIC.iterdir():
        if f.is_file() and f.name != "index.html":
            shutil.copy2(f, OUT / f.name)
    for f in (ROOT / "web").glob("*.js"):
        shutil.copy2(f, OUT / f.name)
    (OUT / "index.html").write_text(index_html(), encoding="utf-8")

    code = package_zip()
    code_name = f"offerhound-{hashlib.sha256(code).hexdigest()[:12]}.zip"
    (py / code_name).write_bytes(code)
    manifest = {"offerhound": code_name, "pypdf": pypdf_wheel(py)}
    (py / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")

    size = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file())
    print(f"built {OUT.relative_to(ROOT)} ({size // 1024} KB): {', '.join(manifest.values())}")


if __name__ == "__main__":
    main()
