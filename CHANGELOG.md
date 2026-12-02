# Changelog

## 0.2.0

The "anyone can use it" release. 0.1 was tuned for one person's search; this one sets itself up for yours.

- `offerhound init` now asks a few questions (roles, level, where you live, industry) and writes a config for you. Flags (`--roles software,data --level entry --region europe ...`) skip the questions.
- 14 role presets, 5 experience levels (intern to senior), 8 regions, 5 optional industries.
- A list of company boards that were verified against each platform's API (live board, open jobs, right company) ships with the tool, so the first run finds real jobs without any `discover` work.
- `offerhound import-resume cv.pdf` builds `profile.toml` from the resume you already have (PDF, DOCX, TXT, Markdown, JSON Resume). With AI on, every imported line is fact-checked against the original; without AI a rule-based parser does the work.
- PDF resumes and form pre-fill use your installed Chrome or Edge when Playwright's Chromium isn't downloaded. On Windows that means no `playwright install` step at all.
- Senior and mid-level searches work properly: the seniority filter follows your level instead of assuming you're junior.
- City aliases ("Bengaluru" also matches "Bangalore", "Bay Area" matches Palo Alto and friends).
- `offerhound edit [profile|config|env]` opens the file in your editor.
- Quieter first run: companies that aren't on a supported board are listed once at the end instead of one line each.
- The dashboard nudges you when your profile still has TODO fields.
- Progress tab: reply and interview rates are whole percentages, and the weekly chart labels weeks by date ("Oct 20") instead of week number.
- `scripts/demo.py` seeds a fake hunt with made-up companies, for screenshots or just trying the dashboard.
- Install with `pipx` or `uv tool` straight from GitHub. A release workflow is ready for PyPI.
- CI actions are pinned to commit hashes; CodeQL and Dependabot are on.
- New website.
- Fixed: the dashboard link didn't print when output was piped or logged.

## 0.1.0

First version.

- Sources: Greenhouse, Lever (+EU), Ashby, SmartRecruiters, Workable, Himalayas, Remote OK, Remotive, JSON-LD import for any job page, pasted descriptions
- ATS auto-discovery from a company name
- Explainable hard filters (location, remote scope, seniority, years of experience, age, deal-breaker phrases)
- Keyword scoring with reasons + optional LLM review (OpenAI-compatible or Anthropic), budgeted and cached
- Resume tailoring with the anti-hallucination guard, ATS-friendly HTML/PDF output
- Cover letters and Greenhouse application answers (guard-checked, editable)
- Browser copilot that pre-fills forms and never submits
- Cross-source dedup, closed-posting detection, follow-up reminders, auto-ghosting
- Local dashboard (token-protected, localhost-only) and full CLI
- Discord/Telegram notifications, daily scheduling helper, CSV export
