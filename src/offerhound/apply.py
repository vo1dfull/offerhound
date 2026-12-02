"""Copilot apply: opens the real application form in a visible browser, pre-fills
everything it can from your profile, and stops. YOU review and click Submit.

Hard rules, by design:
* never clicks Submit
* never solves or bypasses CAPTCHAs
* never ticks consent / terms / privacy checkboxes for you
* never answers demographic or other sensitive questions
* never touches LinkedIn / Indeed (their terms ban automation)
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from offerhound.answers import bank_answer, best_option, is_sensitive
from offerhound.config import Profile
from offerhound.text import fold

BLOCKED_HOSTS = ("linkedin.com", "indeed.com", "naukri.com", "glassdoor.")
CONFIRM_RE = re.compile(
    r"(thank(s| you) for (applying|your application|your interest)|application (has been )?(submitted|received)"
    r"|we('ve| have) received your application|successfully (submitted|applied))",
    re.I,
)
CONSENT_RE = re.compile(r"\b(agree|consent|terms|privacy|policy|acknowledge|certify|gdpr|accept)\b", re.I)

COLLECT_JS = r"""
() => {
  const textOf = (el) => (el ? (el.innerText || el.textContent || '').trim().replace(/\s+/g, ' ') : '');
  const out = [];
  const els = Array.from(document.querySelectorAll('input, textarea, select'));
  els.forEach((el, i) => {
    const type = (el.getAttribute('type') || el.tagName).toLowerCase();
    if (['hidden', 'submit', 'button', 'image', 'reset', 'search', 'password'].includes(type)) return;
    const st = window.getComputedStyle(el);
    const hidden = st.display === 'none' || st.visibility === 'hidden';
    if (hidden && type !== 'file' && type !== 'radio' && type !== 'checkbox') return;
    let label = '';
    if (el.id) {
      const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
      if (l) label = textOf(l);
    }
    if (!label) { const l = el.closest('label'); if (l) label = textOf(l); }
    if (!label && el.getAttribute('aria-labelledby')) {
      label = el.getAttribute('aria-labelledby').split(/\s+/).map(id => textOf(document.getElementById(id))).join(' ');
    }
    if (!label) label = el.getAttribute('aria-label') || '';
    let group = '';
    const fs = el.closest('fieldset');
    if (fs && fs.querySelector('legend')) group = textOf(fs.querySelector('legend'));
    if (!group && (type === 'radio' || type === 'checkbox')) {
      // The question is the nearest text block *before* this option that isn't another field.
      let node = el.closest('label') || el;
      for (let k = 0; k < 4 && node && !group; k++) {
        let sib = node.previousElementSibling;
        while (sib && !group) {
          const isField = ['INPUT', 'SELECT', 'TEXTAREA'].includes(sib.tagName) || sib.querySelector('input, select, textarea');
          if (isField) break;
          const t = textOf(sib);
          if (t && t !== label && t.length < 300) group = t;
          sib = sib.previousElementSibling;
        }
        node = node.parentElement;
      }
    }
    if (!label) {
      let p = el.parentElement;
      for (let k = 0; k < 3 && p && !label; k++, p = p.parentElement) {
        const l = p.querySelector('label, .label, [class*="label"]');
        if (l && !l.contains(el)) label = textOf(l);
      }
    }
    if (!label) label = el.getAttribute('placeholder') || el.getAttribute('name') || el.id || '';
    el.setAttribute('data-oh', String(i));
    out.push({
      idx: String(i),
      tag: el.tagName.toLowerCase(),
      type: type,
      name: el.getAttribute('name') || '',
      role: el.getAttribute('role') || '',
      label: label.slice(0, 300),
      group: group.slice(0, 300),
      required: !!(el.required || el.getAttribute('aria-required') === 'true' || /\*\s*$/.test(label)),
      // A <select> resting on its first option ("Select...") counts as empty.
      value: el.tagName === 'SELECT' ? (el.selectedIndex > 0 ? el.options[el.selectedIndex].text : '')
        : (type === 'file' || type === 'radio' || type === 'checkbox') ? '' : (el.value || ''),
      checked: !!el.checked,
      options: el.tagName === 'SELECT' ? Array.from(el.options).map(o => o.text.trim()) : [],
    });
  });
  return out;
}
"""

BANNER_JS = r"""
([msg, needIdx]) => {
  needIdx.forEach(i => {
    const el = document.querySelector('[data-oh="' + i + '"]');
    if (el) { el.style.outline = '3px solid #ff3b5c'; el.style.outlineOffset = '2px'; }
  });
  if (window.top !== window) return;
  let b = document.getElementById('offerhound-banner');
  if (!b) {
    b = document.createElement('div');
    b.id = 'offerhound-banner';
    b.style.cssText = 'position:fixed;z-index:2147483647;left:16px;right:16px;bottom:16px;padding:14px 18px;' +
      'background:#111;color:#fff;font:14px/1.45 system-ui,sans-serif;border-radius:12px;' +
      'box-shadow:0 8px 30px rgba(0,0,0,.35);border:1px solid #ff7a1a;white-space:pre-line';
    b.onclick = () => b.remove();
    document.body.appendChild(b);
  }
  b.textContent = msg + '\n(click to dismiss)';
}
"""


@dataclass
class Action:
    frame: int
    idx: str
    kind: str  # fill | select | check | upload
    value: str
    label: str
    source: str


@dataclass
class Plan:
    actions: list[Action] = field(default_factory=list)
    needs_you: list[dict[str, Any]] = field(default_factory=list)


def plan_fills(
    fields_by_frame: dict[int, list[dict[str, Any]]],
    profile: Profile,
    answers: list[dict[str, Any]] | None,
    files: dict[str, str],
) -> Plan:
    """Pure function: decide what to put in each field. Fully unit-tested."""
    plan = Plan()
    ans_map = {fold(a.get("label", "")): a for a in answers or [] if a.get("answer")}
    resume_done = False

    def desired_for(question: str) -> tuple[str, str] | None:
        q = fold(question)
        if q in ans_map:
            return ans_map[q]["answer"], "your reviewed answers"
        for k, a in ans_map.items():
            if len(k) > 10 and (k in q or q in k):
                return a["answer"], "your reviewed answers"
        return bank_answer(question, profile)

    for frame, fields in fields_by_frame.items():
        radios: dict[str, list[dict[str, Any]]] = {}
        for f in fields:
            label = f.get("label") or f.get("name") or ""
            question = f.get("group") or label
            ftype = f.get("type", "")

            if ftype == "radio":
                radios.setdefault(f"{frame}:{f.get('name') or question}", []).append(f)
                continue
            if ftype == "checkbox":
                if f.get("required") and not f.get("checked"):
                    why = "consent box: tick it yourself" if CONSENT_RE.search(label) else "checkbox"
                    plan.needs_you.append({"frame": frame, "idx": f["idx"], "label": label, "why": why})
                continue
            if ftype == "file":
                lab = fold(label + " " + f.get("name", ""))
                if "cover" in lab:
                    if files.get("cover_letter"):
                        plan.actions.append(
                            Action(frame, f["idx"], "upload", files["cover_letter"], label, "cover letter")
                        )
                    elif f.get("required"):
                        plan.needs_you.append(
                            {"frame": frame, "idx": f["idx"], "label": label, "why": "upload a cover letter"}
                        )
                elif ("resume" in lab or "cv" in lab.split() or not resume_done) and files.get("resume"):
                    if not resume_done:
                        plan.actions.append(
                            Action(frame, f["idx"], "upload", files["resume"], label, "tailored resume")
                        )
                        resume_done = True
                elif f.get("required"):
                    plan.needs_you.append(
                        {"frame": frame, "idx": f["idx"], "label": label, "why": "file upload"}
                    )
                continue
            if f.get("value"):
                continue  # already filled (by the site or you): don't overwrite
            if is_sensitive(question):
                if f.get("required"):
                    plan.needs_you.append(
                        {
                            "frame": frame,
                            "idx": f["idx"],
                            "label": question,
                            "why": "sensitive question: your call",
                        }
                    )
                continue

            if (
                f.get("tag") == "textarea"
                and "cover letter" in fold(question)
                and files.get("cover_letter_text")
            ):
                plan.actions.append(
                    Action(frame, f["idx"], "fill", files["cover_letter_text"], question, "cover letter")
                )
                continue

            hit = desired_for(question)
            if not hit or not hit[0]:
                if f.get("required"):
                    plan.needs_you.append(
                        {"frame": frame, "idx": f["idx"], "label": question, "why": "no saved answer"}
                    )
                continue
            value, source = hit
            if f.get("tag") == "select":
                opt = best_option(f.get("options") or [], value)
                if opt:
                    plan.actions.append(Action(frame, f["idx"], "select", opt, question, source))
                elif f.get("required"):
                    plan.needs_you.append(
                        {
                            "frame": frame,
                            "idx": f["idx"],
                            "label": question,
                            "why": f"pick the option closest to: {value[:80]}",
                        }
                    )
                continue
            if f.get("role") == "combobox":
                plan.needs_you.append(
                    {
                        "frame": frame,
                        "idx": f["idx"],
                        "label": question,
                        "why": f"dropdown, choose: {value[:80]}",
                    }
                )
                continue
            plan.actions.append(Action(frame, f["idx"], "fill", value, question, source))

        for _key, group in radios.items():
            question = group[0].get("group") or group[0].get("name") or ""
            if any(r.get("checked") for r in group):
                continue
            if is_sensitive(question) or CONSENT_RE.search(question):
                if any(r.get("required") for r in group):
                    plan.needs_you.append(
                        {"frame": frame, "idx": group[0]["idx"], "label": question, "why": "your call"}
                    )
                continue
            hit = desired_for(question)
            opt = best_option([r.get("label", "") for r in group], hit[0]) if hit else None
            if opt:
                target = next(r for r in group if r.get("label") == opt)
                plan.actions.append(
                    Action(frame, target["idx"], "check", opt, question, hit[1] if hit else "")
                )
            elif any(r.get("required") for r in group):
                plan.needs_you.append(
                    {"frame": frame, "idx": group[0]["idx"], "label": question, "why": "choose one"}
                )
    return plan


def _load_answers(path: str | None) -> list[dict[str, Any]]:
    if not path:
        return []
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def copilot_apply(
    url: str,
    profile: Profile,
    *,
    resume_path: str | None,
    cover_letter_path: str | None = None,
    answers_path: str | None = None,
    browser_profile: Path | None = None,
    browser_channel: str = "",
    headless: bool = False,
    wait_for_submit: bool = True,
    timeout_minutes: int = 45,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    """Open, pre-fill, then wait for you. Returns a summary dict."""
    if any(h in url.lower() for h in BLOCKED_HOSTS):
        raise RuntimeError(
            "offerhound doesn't automate LinkedIn/Indeed/Naukri/Glassdoor (their terms ban it). "
            "Open the link and apply yourself; your tailored resume is ready."
        )
    try:
        from playwright.sync_api import Error as PWError
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise RuntimeError(
            'Browser copilot needs Playwright: pip install "offerhound[apply]". '
            "It uses your installed Chrome or Edge, or run `playwright install chromium`."
        ) from None

    cover_text = Path(cover_letter_path).read_text(encoding="utf-8") if cover_letter_path else ""
    files = {
        k: v
        for k, v in {
            "resume": resume_path or "",
            "cover_letter": cover_letter_path or "",
            "cover_letter_text": cover_text,
        }.items()
        if v
    }
    answers = _load_answers(answers_path)
    result: dict[str, Any] = {
        "filled": 0,
        "needs_you": [],
        "captcha": False,
        "submitted": False,
        "errors": [],
    }

    from offerhound import browser as browsers

    with sync_playwright() as p:
        viewport = {"width": 1280, "height": 900}
        if browser_profile:
            browser_profile.mkdir(parents=True, exist_ok=True)
            ctx, channel = browsers.launch_persistent(
                p, str(browser_profile), browser_channel, headless=headless, viewport=viewport
            )
        else:
            browser, channel = browsers.launch(p, browser_channel, headless=headless)
            ctx = browser.new_context(viewport=viewport)
        if channel != browser_channel:
            log(f"Using {browsers.describe(channel)} (the configured browser isn't installed).")
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=60_000)
        try:
            page.wait_for_load_state("networkidle", timeout=10_000)
        except PWError:
            pass

        def collect() -> dict[int, list[dict[str, Any]]]:
            out: dict[int, list[dict[str, Any]]] = {}
            for i, frame in enumerate(page.frames):
                try:
                    fields = frame.evaluate(COLLECT_JS)
                except PWError:
                    continue
                if fields:
                    out[i] = fields
            return out

        fields = collect()
        if sum(len(v) for v in fields.values()) < 3:
            # Probably a job description page: click its Apply button.
            btn = page.get_by_role("link", name=re.compile(r"^\s*apply", re.I)).or_(
                page.get_by_role("button", name=re.compile(r"^\s*apply", re.I))
            )
            try:
                if btn.count():
                    btn.first.click(timeout=5_000)
                    page.wait_for_load_state("domcontentloaded")
                    page.wait_for_timeout(1500)
                    fields = collect()
            except PWError as e:
                result["errors"].append(f"couldn't open the application form: {e}")

        plan = plan_fills(fields, profile, answers, files)
        frames = page.frames
        for a in plan.actions:
            try:
                loc = frames[a.frame].locator(f'[data-oh="{a.idx}"]')
                if a.kind == "fill":
                    loc.fill(a.value, timeout=5_000)
                elif a.kind == "select":
                    loc.select_option(label=a.value, timeout=5_000)
                elif a.kind == "check":
                    loc.check(timeout=5_000, force=True)
                elif a.kind == "upload":
                    loc.set_input_files(a.value, timeout=10_000)
                result["filled"] += 1
            except (PWError, IndexError) as e:
                result["errors"].append(f"{a.label[:60]}: {str(e).splitlines()[0]}")
                plan.needs_you.append(
                    {"frame": a.frame, "idx": a.idx, "label": a.label, "why": "auto-fill failed"}
                )

        captcha = page.locator(
            "iframe[src*='recaptcha'], iframe[src*='hcaptcha'], iframe[src*='turnstile'], .g-recaptcha, .h-captcha"
        )
        result["captcha"] = captcha.count() > 0
        result["needs_you"] = [{"label": n["label"], "why": n["why"]} for n in plan.needs_you]

        msg = [f"offerhound pre-filled {result['filled']} field(s). Review EVERYTHING before you submit."]
        if plan.needs_you:
            msg.append(f"{len(plan.needs_you)} field(s) need you (outlined in red).")
        if result["captcha"]:
            msg.append("This form has a CAPTCHA: solve it yourself.")
        msg.append("When it looks right, click Submit yourself.")
        by_frame: dict[int, list[str]] = {}
        for n in plan.needs_you:
            by_frame.setdefault(n["frame"], []).append(n["idx"])
        for i, frame in enumerate(frames):
            try:
                frame.evaluate(BANNER_JS, ["\n".join(msg), by_frame.get(i, [])])
            except PWError:
                pass

        log("\n".join(msg))
        for n in plan.needs_you:
            log(f"  - {n['label'][:90]}: {n['why']}")

        if wait_for_submit and not headless:
            deadline = time.monotonic() + timeout_minutes * 60
            while time.monotonic() < deadline:
                try:
                    if page.is_closed():
                        break
                    body = page.inner_text("body", timeout=2_000)
                    if CONFIRM_RE.search(body[:5000]):
                        result["submitted"] = True
                        log("Looks submitted. Nice. Marking it as applied.")
                        page.wait_for_timeout(2500)
                        break
                    page.wait_for_timeout(1500)
                except PWError:
                    if page.is_closed():
                        break
                    page.wait_for_timeout(1000)
        try:
            ctx.close()
        except PWError:
            pass
    return result
