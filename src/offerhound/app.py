"""offerhound as a desktop app: the local server plus a window of its own.

The window is your installed Edge or Chrome in "app mode" (no tabs, no address
bar) with its own profile folder, so it runs as a separate process. When you
close it, offerhound stops. With no Edge or Chrome around it falls back to a tab
in your default browser, and the Quit button in the app stops the server.

Started from the `offerhound-app` launcher there's no terminal at all; any errors
go to app.log in your offerhound folder.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.request
import webbrowser
from pathlib import Path

from offerhound.config import Paths, resolve_home

LOCK = "app.lock"


def find_browser() -> str:
    """Path to a Chromium-family browser that supports --app, or ""."""
    found: list[Path] = []
    if os.name == "nt":
        for base in (
            os.environ.get("PROGRAMFILES(X86)"),
            os.environ.get("PROGRAMFILES"),
            os.environ.get("LOCALAPPDATA"),
        ):
            if base:
                found += [
                    Path(base) / "Microsoft/Edge/Application/msedge.exe",
                    Path(base) / "Google/Chrome/Application/chrome.exe",
                    Path(base) / "BraveSoftware/Brave-Browser/Application/brave.exe",
                ]
    elif sys.platform == "darwin":
        for app in ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium"):
            found.append(Path(f"/Applications/{app}.app/Contents/MacOS/{app}"))
    else:
        for name in (
            "google-chrome",
            "google-chrome-stable",
            "chromium",
            "chromium-browser",
            "microsoft-edge",
            "brave-browser",
        ):
            w = shutil.which(name)
            if w:
                found.append(Path(w))
    return next((str(p) for p in found if p.is_file()), "")


def window_command(browser: str, url: str, profile_dir: Path) -> list[str]:
    return [
        browser,
        f"--app={url}",
        f"--user-data-dir={profile_dir}",
        "--window-size=1380,900",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-sync",
        "--disable-features=Translate,msEdgeSidebarV2",
    ]


def _running(paths: Paths) -> str:
    """URL of an offerhound app that's already open for this folder, or ""."""
    try:
        info = json.loads((paths.home / LOCK).read_text(encoding="utf-8"))
        req = urllib.request.Request(
            f"http://127.0.0.1:{int(info['port'])}/api/state", headers={"X-OH-Token": str(info["token"])}
        )
        with urllib.request.urlopen(req, timeout=1.5):  # noqa: S310
            return f"http://127.0.0.1:{int(info['port'])}/#t={info['token']}"
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def _open(url: str, paths: Paths, browser: str) -> subprocess.Popen[bytes] | None:
    if not browser:
        webbrowser.open(url)
        return None
    profile_dir = paths.home / "app-window"
    profile_dir.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(window_command(browser, url, profile_dir))  # noqa: S603


def run(paths: Paths, port: int = 0, use_window: bool = True) -> int:
    from offerhound.dashboard.server import App, make_server

    browser = find_browser() if use_window else ""
    existing = _running(paths)
    if existing:  # already open: show it again instead of starting a second copy
        _open(existing, paths, browser)
        return 0

    app = App(paths)
    httpd, token, port = make_server(app, port)
    url = f"http://127.0.0.1:{port}/#t={token}"
    threading.Thread(target=httpd.serve_forever, daemon=True, name="oh-server").start()
    paths.home.mkdir(parents=True, exist_ok=True)
    lock = paths.home / LOCK
    lock.write_text(json.dumps({"port": port, "token": token, "pid": os.getpid()}), encoding="utf-8")
    print(f"\n  offerhound is running at {url}\n  (close the window to quit)\n", flush=True)

    stopped = threading.Event()
    app.stop = stopped.set  # the app's Quit button
    try:
        proc = _open(url, paths, browser)
        if proc is not None:
            # closing the window ends the browser process, and offerhound with it
            threading.Thread(target=lambda: (proc.wait(), stopped.set()), daemon=True).start()
        while not stopped.wait(0.5):
            pass
        if proc is not None and proc.poll() is None:
            proc.terminate()
    except KeyboardInterrupt:
        pass
    finally:
        lock.unlink(missing_ok=True)
        httpd.shutdown()
        httpd.server_close()
        if app.hunter is not None:
            app.hunter.db.close()
    return 0


def _quiet_streams(paths: Paths) -> None:
    """pythonw (the no-terminal launcher) has no stdout/stderr; send them to a log."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    paths.home.mkdir(parents=True, exist_ok=True)
    log = open(paths.home / "app.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
    sys.stdout = sys.stdout or log
    sys.stderr = sys.stderr or log


def main() -> int:
    """Entry point for the `offerhound-app` launcher (no terminal window)."""
    paths = resolve_home(os.environ.get("OFFERHOUND_HOME"))
    _quiet_streams(paths)
    return run(paths)


if __name__ == "__main__":
    sys.exit(main())
