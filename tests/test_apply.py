"""Form copilot: the planner is pure and unit-tested; the browser part runs
against a local fixture form shaped like a real Greenhouse/Lever application."""

from pathlib import Path

import pytest

from offerhound.apply import copilot_apply, plan_fills


def f(idx, label, **kw):
    return {
        "idx": str(idx),
        "tag": kw.pop("tag", "input"),
        "type": kw.pop("type", "text"),
        "name": kw.pop("name", ""),
        "role": "",
        "label": label,
        "group": kw.pop("group", ""),
        "required": kw.pop("required", False),
        "value": kw.pop("value", ""),
        "checked": False,
        "options": kw.pop("options", []),
    }


def test_plan_fills_basics(profile):
    fields = {
        0: [
            f(0, "First Name *", required=True),
            f(1, "Last Name *", required=True),
            f(2, "Email *", required=True),
            f(3, "Phone"),
            f(4, "LinkedIn Profile"),
            f(5, "Website"),
            f(6, "Resume/CV", type="file", required=True),
            f(7, "Cover Letter", type="file"),
            f(8, "Gender", tag="select", options=["Select...", "Male", "Female"]),
            f(
                9,
                "Are you legally authorized to work in India?",
                tag="select",
                options=["Select...", "Yes", "No"],
                required=True,
            ),
            f(10, "Why do you want to work in gaming?", tag="textarea", required=True),
            f(11, "Something nobody saved an answer for", required=True),
            f(12, "I agree to the privacy policy", type="checkbox", required=True),
            f(13, "Pre-filled by site", value="already here"),
            f(14, "Yes", type="radio", name="sponsor", group="Do you require visa sponsorship?"),
            f(15, "No", type="radio", name="sponsor", group="Do you require visa sponsorship?"),
        ]
    }
    plan = plan_fills(fields, profile, [], {"resume": "/tmp/r.pdf"})
    acts = {a.idx: a for a in plan.actions}
    assert acts["0"].value == "Aarav" and acts["1"].value == "Test" and acts["2"].value == "aarav@example.com"
    assert acts["4"].value.startswith("https://linkedin.com") and acts["5"].value == "https://aarav.example"
    assert acts["6"].kind == "upload" and acts["6"].value == "/tmp/r.pdf"
    assert "7" not in acts  # no cover letter file -> leave it
    assert "8" not in acts  # gender: never
    assert acts["9"].kind == "select" and acts["9"].value == "Yes"
    assert acts["10"].value.startswith("I've spent months")
    assert "13" not in acts  # don't overwrite
    assert acts["15"].kind == "check" and acts["15"].value == "No"
    needs = {n["idx"]: n["why"] for n in plan.needs_you}
    assert "11" in needs and "consent" in needs["12"]
    assert "8" not in needs  # optional sensitive field: just skipped


def test_reviewed_answers_win(profile):
    fields = {0: [f(0, "Why do you want to work in gaming?", tag="textarea")]}
    answers = [{"label": "Why do you want to work in gaming?", "answer": "My edited answer"}]
    plan = plan_fills(fields, profile, answers, {})
    assert plan.actions[0].value == "My edited answer"


def test_blocked_sites(profile):
    with pytest.raises(RuntimeError, match="LinkedIn"):
        copilot_apply("https://www.linkedin.com/jobs/view/1", profile, resume_path=None)


FORM = """<!doctype html><html><body>
<h1>Apply: Community Intern</h1>
<form>
  <label for="fn">First Name *</label><input id="fn" name="first_name" required>
  <label for="ln">Last Name *</label><input id="ln" name="last_name" required>
  <label for="em">Email *</label><input id="em" type="email" required>
  <label for="ph">Phone</label><input id="ph" type="tel">
  <div><label>LinkedIn Profile</label><input name="urls[LinkedIn]"></div>
  <label for="cv">Resume/CV *</label><input id="cv" type="file" required>
  <label for="auth">Are you legally authorized to work in India? *</label>
  <select id="auth" required><option>Select...</option><option>Yes</option><option>No</option></select>
  <fieldset><legend>Do you require visa sponsorship?</legend>
    <label><input type="radio" name="sp" value="y"> Yes</label>
    <label><input type="radio" name="sp" value="n"> No</label>
  </fieldset>
  <label for="g">Gender</label><select id="g"><option>Select...</option><option>Female</option><option>Male</option></select>
  <label for="why">Why do you want to work in gaming? *</label><textarea id="why" required></textarea>
  <label for="odd">Favourite patch note? *</label><input id="odd" required>
  <label><input type="checkbox" id="consent" required> I agree to the privacy policy</label>
  <button type="submit" id="submit">Submit application</button>
</form></body></html>"""


def _browser_channel():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None
    for channel in ("chrome", None):
        try:
            with sync_playwright() as p:
                p.chromium.launch(channel=channel, headless=True).close()
            return channel or ""
        except Exception:
            continue
    return None


def test_copilot_fills_a_real_form(tmp_path: Path, profile):
    channel = _browser_channel()
    if channel is None:
        pytest.skip("no launchable Chromium in this environment")
    form = tmp_path / "form.html"
    form.write_text(FORM, encoding="utf-8")
    resume = tmp_path / "resume.pdf"
    resume.write_bytes(b"%PDF-1.4\n%fake\n")
    logs = []
    res = copilot_apply(
        form.as_uri(),
        profile,
        resume_path=str(resume),
        browser_channel=channel,
        headless=True,
        wait_for_submit=False,
        log=logs.append,
    )
    assert not res["errors"], res["errors"]
    assert res["filled"] >= 8
    needs = {n["label"] for n in res["needs_you"]}
    assert any("patch note" in n for n in needs)
    assert any("privacy" in n for n in needs)
    assert not res["submitted"]
    assert any("Review EVERYTHING" in line for line in logs)

    # Verify the DOM state in a fresh browser by re-running the plan and reading values back.
    from playwright.sync_api import sync_playwright

    from offerhound.apply import COLLECT_JS, plan_fills

    with sync_playwright() as p:
        b = p.chromium.launch(channel=channel or None, headless=True)
        page = b.new_page()
        page.goto(form.as_uri())
        plan = plan_fills({0: page.evaluate(COLLECT_JS)}, profile, [], {"resume": str(resume)})
        for a in plan.actions:
            loc = page.locator(f'[data-oh="{a.idx}"]')
            if a.kind == "fill":
                loc.fill(a.value)
            elif a.kind == "select":
                loc.select_option(label=a.value)
            elif a.kind == "check":
                loc.check()
            else:
                loc.set_input_files(a.value)
        assert page.input_value("#fn") == "Aarav"
        assert page.input_value("#em") == "aarav@example.com"
        assert page.eval_on_selector("#auth", "e => e.options[e.selectedIndex].text") == "Yes"
        assert page.is_checked("input[name=sp][value=n]")
        assert page.eval_on_selector("#g", "e => e.selectedIndex") == 0, "gender must stay untouched"
        assert not page.is_checked("#consent"), "consent must stay unticked"
        assert page.eval_on_selector("#cv", "e => e.files.length") == 1
        assert page.input_value("#why").startswith("I've spent months")
        b.close()
