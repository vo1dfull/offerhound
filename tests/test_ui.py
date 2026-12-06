"""The app's screens in a real browser: the bits that only break when someone clicks."""

import re

import pytest

from offerhound.dashboard.server import start_background
from offerhound.models import Job
from offerhound.pipeline import Hunter

PHONE = {"width": 390, "height": 844}
DESKTOP = {"width": 1280, "height": 800}
TITLES = ["Community Intern", "Growth Marketing Intern", "Social Media Intern"]


@pytest.fixture
def open_app(home, cfg, profile, db, channel):
    from playwright.sync_api import sync_playwright

    h = Hunter(home, cfg, profile, db, log=lambda m: None)
    db.upsert_jobs(
        [
            Job(
                source="greenhouse",
                source_id=str(i),
                company="KRAFTON India",
                title=title,
                location="Remote - India",
                remote=True,
                url=f"https://example.com/jobs/{i}",
                description="gaming community discord esports",
                board="kraftonindia",
            )
            for i, title in enumerate(TITLES)
        ]
    )
    h.score()
    httpd, token, port = start_background(h)
    with sync_playwright() as p:
        b = p.chromium.launch(channel=channel or None, headless=True)

        def go(size):
            page = b.new_page(viewport=size)
            page.set_default_timeout(8000)
            page.goto(f"http://127.0.0.1:{port}/#t={token}")
            page.wait_for_selector("#list .row")
            return page

        yield go
        b.close()
    httpd.shutdown()
    httpd.server_close()


def test_on_a_phone_a_job_takes_over_the_screen_and_back_returns(open_app):
    page = open_app(PHONE)
    detail, rows = page.locator("#detail"), page.locator("#list .row")
    assert rows.count() == len(TITLES)
    assert detail.is_hidden()

    title = rows.nth(1).locator(".t").inner_text()
    rows.nth(1).click()
    detail.get_by_role("heading", name=title).wait_for()
    assert page.locator("#list").is_hidden()

    page.go_back()  # the phone's own back button
    detail.wait_for(state="hidden")
    assert rows.nth(1).is_visible()

    rows.nth(0).click()
    detail.get_by_role("button", name="Back to the list").click()
    detail.wait_for(state="hidden")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_skipping_moves_on_to_the_job_below(open_app):
    page = open_app(DESKTOP)
    rows, heading = page.locator("#list .row"), page.locator("#detail h2")
    rows.nth(1).click()
    below = rows.nth(2).locator(".t").inner_text()
    page.locator("#detail").get_by_role("button", name="Skip").click()
    heading.filter(has_text=re.compile(f"^{re.escape(below)}$")).wait_for()
    assert rows.count() == 2


def test_the_orange_button_is_the_next_step(open_app):
    page = open_app(DESKTOP)
    primary = page.locator("#detail .btn.primary")
    assert primary.all_inner_texts() == ["Tailor resume"]
    primary.click()
    page.locator("#detail").get_by_role("button", name="Mark applied").wait_for(timeout=30000)
    assert primary.all_inner_texts() == ["Pre-fill application"]
    page.locator("#detail").get_by_role("button", name="Mark applied").click()
    page.locator("#toasts").get_by_text("Marked as applied").wait_for()


def test_leaving_an_edited_profile_asks_first(open_app):
    page = open_app(DESKTOP)
    asked = []
    page.on("dialog", lambda d: (asked.append(d.message), d.dismiss()))
    page.locator("#profile-btn").click()
    page.get_by_label("Headline").fill("Community and growth")
    page.get_by_role("button", name="Shortlist").click()
    assert asked and page.get_by_label("Headline").input_value() == "Community and growth"

    page.get_by_role("button", name="Save profile").click()
    page.get_by_text("Unsaved changes").wait_for(state="hidden")
    page.get_by_role("button", name="Matches").click()
    page.wait_for_selector("#list .row")
    assert len(asked) == 1
