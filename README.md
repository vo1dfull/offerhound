<p align="center">
  <img src="website/assets/logo.svg" width="88" height="88" alt="offerhound logo">
</p>

<h1 align="center">offerhound</h1>

<p align="center">
  <b>Finds the jobs. Tailors the resume. Never makes stuff up.</b><br>
  A job hunting tool that runs in your browser or on your own computer.
</p>

<p align="center">
  <a href="https://github.com/vo1dfull/offerhound/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/vo1dfull/offerhound/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-14281d">
  <img alt="Zero dependencies" src="https://img.shields.io/badge/core%20dependencies-0-ff5a1f">
  <img alt="MIT" src="https://img.shields.io/badge/license-MIT-4e5f45">
</p>

<p align="center">
  <a href="https://vo1dfull.github.io/offerhound/app/"><b>Open it in your browser</b></a> ·
  <a href="https://vo1dfull.github.io/offerhound/">Website</a> ·
  <a href="https://vo1dfull.github.io/offerhound/docs.html">Guide</a> ·
  <a href="CHANGELOG.md">What's new</a>
</p>

<p align="center"><img src="website/assets/run.gif" width="640" alt="offerhound run in a terminal: 8188 postings fetched from 43 sources, then the top matches with scores"></p>

Most "auto apply" bots spray hundreds of generic applications through LinkedIn, get accounts banned, and let an AI pad your resume with numbers you never hit. Recruiters can tell.

offerhound goes the other way. It pulls jobs from official job board APIs, throws out the ones that don't fit you, ranks the rest, rewrites your resume from your real facts only, and pre-fills the application so all you do is read it over and click Submit.

On a real run (entry-level software and data, India or remote) it read **8,188 postings from 43 boards and kept 22**. Every one of the other 8,166 is still in the dashboard with the reason it was dropped.

Everything runs on your side. No account, no tracking, nothing kept on a server.

## In your browser

[Open offerhound](https://vo1dfull.github.io/offerhound/app/). Nothing to install: the first visit downloads Python for the page (about 12 MB, cached after that) and the same setup screens follow.

It's the same code as the installed version, running in the browser through [Pyodide](https://pyodide.org). Your profile, jobs and settings are saved in that browser for that site only, so download a backup from Settings now and then (a backup is the same folder the installed version uses). What only the installed version does: daily runs on a schedule, adding a job by link from sites that block other web pages (paste the description instead), PDF output (print the resume to PDF instead) and pre-filling application forms.

AI works there without a key: pick **Free shared AI** and requests go through a small relay ([`proxy/`](proxy/)) that holds a Gemini key. Everyone gets a few requests a minute and about 60 a day, which covers fit checks and tailoring; hunts don't use it, and resume import stays in the browser with it. It's Google's free tier, so Google may use what's sent to improve its products. If that matters to you, use your own key instead.

## Install

Python 3.11 or newer, on Windows, macOS or Linux.

```bash
pipx install git+https://github.com/vo1dfull/offerhound
pipx inject offerhound playwright pypdf     # optional: PDF resumes, form filling, PDF import
```

<details>
<summary>No pipx yet?</summary>

```bash
python3 -m pip install --user pipx       # on Windows: py -m pip install --user pipx
python3 -m pipx ensurepath
python3 -m pipx install git+https://github.com/vo1dfull/offerhound
```

`ensurepath` only reaches terminals you open after running it, so in the same window `pipx` on its own gives "not recognized". `python3 -m pipx` (or `py -m pipx` on Windows) works anywhere. If `offerhound` isn't recognized either once it's installed, open a new terminal.
</details>

<details>
<summary>uv or pip instead</summary>

```bash
uv tool install "offerhound[all] @ git+https://github.com/vo1dfull/offerhound"
# or, inside a virtualenv
pip install "offerhound[all] @ git+https://github.com/vo1dfull/offerhound"
```
</details>

PDF resumes and the form filler need a browser. offerhound uses Chrome or Edge if you have one; if not, run `playwright install chromium` once.

## First run

```bash
offerhound app
```

That opens offerhound in its own window and walks you through setup: what you're looking for, an AI key if you want one, your resume, a quick check of the details. After that everything happens in the window: hunts, matches, your profile, settings. Closing the window stops it.

The install also adds `offerhound-app`, which does the same without leaving a terminal open. On Windows you can start it from the Start menu's Run box (Win+R). The window is Edge or Chrome in app mode with its own profile inside your offerhound folder, so it doesn't touch your normal browsing. No Chromium browser? Then it opens in your default browser instead.

### In the terminal

```bash
offerhound init          # a few questions, then it builds everything from your resume
offerhound doctor        # checks your setup and says what's missing
offerhound run           # first hunt, takes a minute or two
offerhound dashboard     # review matches in your browser
```

`init` asks what roles you want (software, data, design, marketing and 10 more), your level, where you want to work and where your resume is. It picks up to 40 company boards that fit your answers from a built-in list of 127 that were checked to be live and to belong to the right company. Then it reads your resume (PDF, DOCX, TXT, Markdown or JSON Resume) into `profile.toml`.

Anything the resume doesn't say, like your city or work authorization, is left as `TODO` instead of guessed. `offerhound edit profile` opens the file so you can fill those in. Your profile is the only thing the AI is allowed to use.

Prefer flags? `offerhound init --roles software,data --level entry --region india --cities "Bengaluru, Pune" --resume cv.pdf --yes`

## How a hunt goes

| Step | What happens |
|---|---|
| **1. Fetch** | Pulls postings from the public job APIs of companies you pick (Greenhouse, Lever, Ashby, Workable, SmartRecruiters) plus remote boards (Himalayas, Remote OK, Remotive). Give it a company name and it finds their board. |
| **2. Filter** | Drops jobs that are too senior, too old, in the wrong place, or that say a deal-breaker ("US citizens only"). Every rejection has a reason you can see. |
| **3. Score** | Keyword fit against your role tracks and skills, explained line by line. Plug in any LLM (or a free local one) and it also reviews each job like a recruiter would. |
| **4. Tailor** | Picks and rephrases your real bullets for the role and renders an ATS-friendly PDF. The fact-check reverts anything with a number or tool that isn't in your profile. |
| **5. Pre-fill** | Opens the real application form in a browser, fills in your details, uploads the tailored resume, pastes your reviewed answers and outlines what's left. You submit. |
| **6. Track** | Applications, interviews, offers, a follow-up nudge after 7 days, and "ghosted" after 30 days of silence. All in a local dashboard. |

![The offerhound dashboard with ranked matches and a score breakdown](website/assets/dashboard.png)

<sub>Screenshot uses made-up companies. `python scripts/demo.py` builds the same demo on your machine.</sub>

## House rules

offerhound will never:

- **click Submit for you.** You read every application before it goes out.
- **invent experience.** Numbers and names are checked against your profile.
- **automate LinkedIn, Indeed, Naukri or Glassdoor.** Their terms ban it. Paste those links in and it still tailors your resume.
- **solve CAPTCHAs** or tick consent boxes.
- **answer sensitive questions** (gender, caste, religion, disability, veteran status...).
- **send your data anywhere** except the job APIs and, if you turn it on, the AI provider you chose (for the free shared AI, through a relay that doesn't log or store it).

## Everyday commands

| Command | What it does |
|---|---|
| `offerhound app` | The whole thing in a window. `--browser` opens it in your normal browser instead. |
| `offerhound run` | Fetch, filter, score, notify. Run it daily (`offerhound schedule` sets that up). |
| `offerhound dashboard` | The local web UI. Keyboard: `J`/`K` move, `S` shortlist, `X` skip, `/` search. |
| `offerhound list` / `show <id>` | Matches in the terminal. Ids can be shortened. |
| `offerhound add <url>` | Add a job you found yourself. `--text file.txt --title ... --company ...` for pasted descriptions. |
| `offerhound tailor <id> [--cover]` | Tailored resume (HTML + PDF), drafted application answers, optional cover letter. |
| `offerhound apply <id>` | Open and pre-fill the application. You submit. |
| `offerhound status <id> interviewing` | Update the pipeline. |
| `offerhound import-resume cv.pdf` | Rebuild your profile from a resume. The old one is backed up first. |
| `offerhound edit profile` | Open your profile (or `config`, `env`) in your editor. |
| `offerhound discover "Company"` | Find which job board a company uses. |
| `offerhound score --rescore` | Re-score after editing your config. |
| `offerhound export` | CSV of your applications. |

## AI is optional

Without AI you still get explained keyword scoring and resumes built by reordering your real bullets. With AI, offerhound also:

- **checks your fit** for a job. It pulls the posting's actual requirements and marks each one met, partial or missing, quoting the line from your profile that proves it. A requirement it can't find in the posting is dropped, and a "you have this" it can't back with a line from your profile counts as missing. The verdict (good fit, stretch, long shot) comes from counting must-haves, not from the model's opinion.
- **rephrases bullets** to match the job's wording, and shows you every change next to your original, including the ones the fact-check threw out and why.
- **reads each job like a recruiter** during a hunt and adds that to the score.

The easiest way to turn it on is Settings → AI in the app: pick a provider, paste a key, press Save and test. Groq and Gemini have free tiers. In the browser version you can pick Free shared AI and skip the key.

Separately, and without any AI, the Progress tab counts which skills your matches keep asking for and sorts them into: not in your profile at all, listed as a skill but never shown in a bullet, and shown. The middle group is usually the quickest fix.

Two wire formats cover almost every provider, so there are no SDKs to install:

| Provider | `offerhound.toml` |
|---|---|
| Groq (default, free tier) | `base_url = "https://api.groq.com/openai/v1"` |
| Gemini | `base_url = "https://generativelanguage.googleapis.com/v1beta/openai/"` |
| Ollama / LM Studio (local, free, private) | `base_url = "http://localhost:11434/v1"` (no key) |
| OpenAI, OpenRouter, DeepSeek, Mistral... | their OpenAI-compatible `/v1` URL |
| Claude | `provider = "anthropic"` |

From the terminal, put the key in `.env` as `OFFERHOUND_API_KEY=...` (or paste it when `init` asks) and AI turns on by itself. Only jobs that already look relevant get reviewed, it's capped per run, and results are cached until your profile changes.

## The fact-check

LLMs "improve" resumes by inventing things, and that's how candidates get caught out in interviews. Every line the AI writes goes through [`guard.py`](src/offerhound/guard.py), about 130 lines of plain Python:

- **Numbers** must appear in the specific fact being rewritten. "194,607 impressions" can't quietly become "300K+".
- **Names, tools and acronyms** must appear somewhere in your profile. "Built in HubSpot" gets caught if you never mentioned HubSpot.

A bullet that fails goes back to your original wording. Cover letters and answers that fail are shown to you with warnings before anything is used. Skills the AI adds that you don't list are removed. The same check runs when the AI reads your resume during `import-resume`: lines it can't find in the source get dropped, and you're told how many.

## Privacy and security

- All data lives in one folder (`~/offerhound` by default) with its own `.gitignore`, so it can't be committed by accident. `doctor` warns if it sits inside a git repo.
- The dashboard binds to `127.0.0.1` only, needs a per-session token, checks the `Host` header (DNS rebinding), only accepts JSON bodies (CSRF), and only serves files from each job's own output folder.
- Job text is treated as untrusted: the UI builds the page with `textContent` only, and the CSP blocks inline scripts.
- Secrets stay in `.env`, never in config, never in logs. The app shows a saved key as its last four characters and never sends it back to the page.
- No third-party runtime dependencies in the core. Playwright and pypdf are optional extras.
- CI actions are pinned to commit hashes, and releases publish to PyPI through trusted publishing, so there's no long-lived token to leak.

Found something? See [SECURITY.md](SECURITY.md).

## Being a good citizen

offerhound only uses public, documented job APIs and polls them gently: company boards at most every 2 hours, remote boards every 3 to 8 hours, with per-host rate limits and backoff. Boards that ask for credit (Remote OK, Remotive, Himalayas) get it: every job shows where it came from and links back.

## Project layout

```
src/offerhound/
  sources/          one module per job platform (+ JSON-LD import for any job page)
  presets.py        roles, levels and regions behind `init`
  companies.py      the built-in list of verified company boards
  resume_import.py  resume -> profile.toml, fact-checked
  discover.py       find a company's job board from its name
  filters.py        hard rules, every rejection explained
  scoring.py        keyword score + optional LLM review
  llm.py            OpenAI-compatible + Anthropic over plain HTTPS
  guard.py          the fact-check
  tailor.py         resume tailoring, cover letters, application answers
  render.py         ATS-friendly HTML/PDF resume
  browser.py        finds a browser: Playwright's Chromium, Edge or Chrome
  apply.py          form copilot (pre-fills, never submits)
  pipeline.py       fetch -> filter -> score -> notify -> tailor
  db.py             SQLite (WAL), dedup across sources, closed-posting detection
  dashboard/        stdlib HTTP server + vanilla JS app
  cli.py            the `offerhound` command
scripts/demo.py     seeds a fake hunt for screenshots and poking around
web/                the browser version's loader (Pyodide in a Web Worker)
proxy/              the free shared AI: a Cloudflare Worker in front of Gemini
website/            landing page + guide (GitHub Pages)
tests/              offline test suite, plus one real-browser form-fill test
```

## Roadmap

- More sources: Workday, Keka, Darwinbox, Wellfound (where public APIs or feeds exist)
- `pipx install offerhound` from PyPI (the release workflow is ready)
- Email inbox sync to spot rejections and interview invites
- Interview prep notes per company
- Bleh

## Contributing

PRs welcome, especially new job sources and more verified company boards. See [CONTRIBUTING.md](CONTRIBUTING.md).

```bash
pip install -e ".[dev]"
pytest
ruff check src tests
```

## License

MIT. See [LICENSE](LICENSE).

offerhound isn't affiliated with any job board or ATS. Use it to apply thoughtfully, not to spam, and respect each site's terms.
