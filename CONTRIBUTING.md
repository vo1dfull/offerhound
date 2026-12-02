# Contributing

Thanks for helping people get hired without the spam. A few ground rules keep offerhound trustworthy:

1. **Official APIs and feeds only.** No scraping sites whose terms forbid it, no login automation, no CAPTCHA tricks.
2. **The human submits.** Features that remove the final human review won't be merged.
3. **Never invent facts.** Anything that writes text about the user must go through `guard.check()`.
4. **Zero core dependencies.** Stdlib only in `src/offerhound` (Playwright stays an optional extra).

## Setup

```bash
git clone https://github.com/vo1dfull/offerhound
cd offerhound
pip install -e ".[dev]"
playwright install chromium   # only needed for the real-browser test
pytest
ruff check src tests
```

The test suite runs fully offline. API responses live in `tests/fixtures/` with relative dates (`@@ISO:-3@@` = three days ago) so tests never go stale.

## Adding a job source

1. Create `src/offerhound/sources/<name>.py` with:
   - `NAME`, `URL_RE` (for importing single job links)
   - `parse(payload, slug, company) -> list[Job]`: pure, tolerant of missing fields
   - `fetch(slug, company)`, `probe(slug) -> int | None`, `fetch_one(slug, job_id)`
   - optional `hydrate(job)` if descriptions need a second request
2. Register it in `sources/__init__.py` (`ATS`) and add a priority in `models.SOURCE_PRIORITY`.
3. Add a fixture and tests in `tests/test_sources.py`.
4. Document the source's terms (rate limits, attribution) in the module docstring and respect them.

## Style

- Every rejection, warning and error should tell the user what happened and what to do.
- Keep functions small and pure where you can; side effects live in `pipeline.py`, `db.py` and `cli.py`.
