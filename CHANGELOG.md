# Changelog

## Unreleased

The "no terminal" release.

- offerhound runs in the browser: [vo1dfull.github.io/offerhound/app/](https://vo1dfull.github.io/offerhound/app/). Same code, run by Pyodide in the page, with your files in the browser's storage. Settings has backup, restore and erase. Hunts read one board at a time there, job pages that block other sites can't be added by link, and there's no PDF output or form pre-fill.
- `offerhound app` opens offerhound in its own window (Edge or Chrome in app mode, with a separate profile in your offerhound folder). First run is a setup screen: what you want, AI, your resume, a check of the details. Closing the window stops it. `offerhound-app` does the same without a console window.
- Profile and Settings screens. You can edit experience, projects, education, skills and form answers, re-import a resume, change your search and switch AI providers without opening a file. Saving reads the file back before keeping it; if it doesn't load, the previous one stays.
- The AI key can be set from Settings. It goes to `.env`, and the app only shows its last four characters.
- Fit check (needs AI): the posting's requirements, each marked met, partial or missing with the line from your profile that proves it. Claims the profile can't back count as missing, requirements that aren't in the posting are dropped, and the verdict comes from counting must-haves.
- "What the AI changed": every rewritten bullet and the summary next to your original, including rewrites the fact-check rejected and the reason.
- Progress tab: which skills your matches keep asking for, split into missing, listed but never shown in a bullet, and shown. Counting only, no AI.
- Resume import without AI understands Markdown resumes (headings, bold, links), finds the location on the contact line, picks up a project's tech line and handles "degree, school" in either order.
- `offerhound dashboard` works before setup and shows the setup screen.
- Drafted application answers have a Copy button. Settings can remove a saved AI key.
- The app got a clean-up. Each job has one orange button, which is whatever comes next for it: tailor, then apply. On a phone a job opens full screen and the back button returns to the list (it used to open below the list, out of sight). The list shows the score, company, place and age on two lines instead of a row of tags.
- Simpler website: it opens with the app itself, the 8,188 to 22 count plays once instead of holding the page while you scroll, and the install section has two choices, browser or computer.
- The profile page warns you before you leave with unsaved changes, and its Save button stays on screen.
- Fixed: the weekly chart left out weeks with no applications, so gaps didn't show. Settings guessed your search after a terminal `offerhound init` instead of showing what you picked.
- Fixed: adding a PDF resume could sit on "Reading..." for good in the browser version. If the download of the PDF reader stalled there was no time limit, and if it failed once it stayed broken until a reload. It's fetched ahead of time now, gives up after a while and can be retried.
- The parser that reads resumes without AI joins lines that the page cut in two. It used to turn the second half of a bullet into a new job. Projects listed as "Name - what it is" become separate projects with their links.
- A resume is read without AI first, which takes a second, and nothing is sent anywhere. With AI on there's a button to read it again with AI. Before, it went straight to the AI and you waited up to two minutes with nothing on screen.
- When an AI provider rejects the key or can't be reached, the message says what to check instead of showing the raw network error.
- A job link that can't be read now says so instead of reporting an internal error.
- Fixed: on Windows the app's server could reset the connection when it refused a request before reading it, so the page showed a network error instead of the reason.
- Re-importing a resume on the Profile page shows what it found; the summary used to vanish when the page redrew.
- Fixed: resumes whose PDF stores bullets as an invisible control character (common in Word exports) produced a `profile.toml` that didn't load. Those bullets are read as bullets now, and an import is checked before it replaces your profile.
- Fixed: `certifications` and `achievements` were written after `[skills]` in `profile.toml` (by the resume importer and in the example), which TOML reads as two skill groups. New files put them at the top, and older files are read correctly.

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
