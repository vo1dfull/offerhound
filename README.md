<p align="center">
  <img src="website/assets/logo.svg" width="72" height="72" alt="offerhound logo">
</p>

<h1 align="center">offerhound</h1>

<p align="center">
  <b>Finds the jobs. Tailors the resume. Never makes stuff up.</b><br>
  An open-source, local-first job hunting copilot.
</p>

<p align="center">
  <a href="https://github.com/vo1dfull/offerhound/actions"><img alt="CI" src="https://github.com/vo1dfull/offerhound/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-14281d">
  <img alt="Zero dependencies" src="https://img.shields.io/badge/core%20dependencies-0-ff5a1f">
  <img alt="MIT" src="https://img.shields.io/badge/license-MIT-4e5f45">
</p>

![The offerhound dashboard with ranked matches and a score breakdown](website/assets/dashboard.png)

---

Most "auto apply" bots spray hundreds of generic applications through LinkedIn, get accounts banned, and let an AI pad your resume with numbers you never hit. Recruiters can tell.

offerhound goes the other way. It pulls jobs from **official job board APIs**, ranks them against **you**, rewrites your resume from **your real facts only** (with a fact-check that catches invented numbers and tools), and pre-fills the application so all you do is review and click Submit. Fewer applications, better ones, nobody gets banned.

Everything runs on your laptop. No account, no server, no tracking.

## How a hunt goes

| Step | What happens |
|---|---|
| **1. Fetch** | Pulls postings from the public job APIs of companies you pick (Greenhouse, Lever, Ashby, Workable, SmartRecruiters) plus remote boards (Himalayas, Remote OK, Remotive). Give it a company name and it finds their board. |
| **2. Filter** | Drops jobs that are too senior, too old, in the wrong place, or say a deal-breaker ("US citizens only"). Every rejection has a reason you can see. |
| **3. Score** | Keyword fit against your role "tracks" and skills, explained line by line. Plug in any LLM (or a free local one) and it also reviews each job like a recruiter. |
| **4. Tailor** | Picks and rephrases your real bullets for the role and renders an ATS-friendly PDF. The fact-check reverts anything with a number or tool that isn't in your profile. |
| **5. Pre-fill** | Opens the real application form in a browser, fills your details, uploads the tailored resume, pastes your reviewed answers, outlines what's left. **You** submit. |
| **6. Track** | Applications, interviews, offers, follow-up reminders after 7 days, auto-"ghosted" after 30. All in a local dashboard. |

## House rules

offerhound will never:

- **click Submit for you.** You read every application before it goes out.
- **invent experience.** Numbers and proper nouns are checked against your profile.
- **automate LinkedIn, Indeed, Naukri or Glassdoor.** Their terms ban it. Paste those links in and it still tailors your resume.
- **solve CAPTCHAs** or tick consent boxes.
- **answer sensitive questions** (gender, caste, religion, disability, veteran status...).
- **send your data anywhere** except the job APIs and, if you enable it, the AI provider you chose.

## Quickstart

Python 3.11+ on Windows, macOS or Linux.

```bash
git clone https://github.com/vo1dfull/offerhound
cd offerhound
pip install -e ".[apply]"
playwright install chromium      # PDF resumes + form pre-fill (or use browser_channel = "msedge")

offerhound init                  # creates ~/offerhound with your config + profile templates
offerhound doctor                # checks everything and tells you what's missing
offerhound run                   # first hunt
offerhound dashboard             # review matches at http://127.0.0.1:8765
```

Then fill in `~/offerhound/profile.toml` with your real experience. It is the **only** thing the AI is allowed to use.

Website and full guide: **https://vo1dfull.github.io/offerhound/**

## Everyday commands

| Command | What it does |
|---|---|
| `offerhound run` | Fetch, filter, score, notify. Run daily (`offerhound schedule` sets that up). |
| `offerhound dashboard` | The local web UI. Keyboard: `J`/`K` move, `S` shortlist, `X` skip, `/` search. |
| `offerhound list` / `show <id>` | Matches in the terminal. Ids can be shortened. |
| `offerhound add <url>` | Add a job you found yourself. `--text file.txt --title ... --company ...` for pasted descriptions. |
| `offerhound tailor <id> [--cover]` | Tailored resume (HTML + PDF), drafted application answers, optional cover letter. |
| `offerhound apply <id>` | Open and pre-fill the application. You submit. |
| `offerhound status <id> interviewing` | Update the pipeline. |
| `offerhound discover "Company"` | Find which ATS a company uses. |
| `offerhound score --rescore` | Re-score after editing your config. |
| `offerhound export` | CSV of your applications. |

## AI is optional (and cheap)

Without AI you still get explained keyword scoring and resumes built by reordering your real bullets. With AI, offerhound also reads each job like a recruiter and rephrases bullets to match the job's language.

Two wire formats cover almost everything, with no SDKs to install:

| Provider | `offerhound.toml` |
|---|---|
| Groq (default, free tier) | `base_url = "https://api.groq.com/openai/v1"` |
| Gemini | `base_url = "https://generativelanguage.googleapis.com/v1beta/openai/"` |
| Ollama / LM Studio (local, free, private) | `base_url = "http://localhost:11434/v1"` (no key) |
| OpenAI, OpenRouter, DeepSeek, Mistral... | their OpenAI-compatible `/v1` URL |
| Claude | `provider = "anthropic"` |

Put the key in `~/offerhound/.env` as `OFFERHOUND_API_KEY=...` and AI switches on by itself. Only jobs that already look relevant get reviewed, capped per run, cached until your profile changes.

## The fact-check, explained

LLMs "improve" resumes by inventing things. That's how candidates get caught in interviews. Every line the AI writes goes through [`guard.py`](src/offerhound/guard.py):

- **Numbers** must appear in the specific fact being rewritten. "194,607 impressions" can't quietly become "300K+".
- **Proper nouns, tools and acronyms** must appear somewhere in your profile. "Built in HubSpot" gets caught if you never mentioned HubSpot.

A resume bullet that fails is reverted to your original wording. Cover letters and answers that fail are shown to you with warnings before anything gets used. Skills the AI adds that you don't list are removed. Unfilled `TODO` placeholders never reach a resume or a form.

## Privacy and security

- All data lives in one folder (`~/offerhound` by default) with its own `.gitignore` so it can't be committed. `doctor` warns if it sits inside a git repo.
- The dashboard binds to `127.0.0.1` only, requires a per-session token, validates the `Host` header (DNS-rebinding protection), only accepts JSON bodies (CSRF protection), and jails file downloads to each job's output folder.
- All job text is treated as untrusted: the UI builds the DOM with `textContent` only, and the CSP blocks inline scripts.
- Secrets stay in `.env`, never in config, never logged.
- Zero third-party runtime dependencies in the core. Playwright is an optional extra.

Found something? See [SECURITY.md](SECURITY.md).

## Being a good citizen

offerhound only uses public, documented job APIs and polls them gently: company boards at most every 2 hours, remote boards every 3 to 8 hours, with per-host rate limiting and backoff. Boards that ask for attribution (Remote OK, Remotive, Himalayas) get it: every job shows its source and links back.

## Project layout

```
src/offerhound/
  sources/        one module per job platform (+ JSON-LD import for any job page)
  discover.py     find a company's ATS from its name
  filters.py      hard rules, every rejection explained
  scoring.py      keyword score + optional LLM review
  llm.py          OpenAI-compatible + Anthropic over plain HTTPS
  guard.py        the anti-hallucination fact-check
  tailor.py       resume tailoring, cover letters, application answers
  render.py       ATS-friendly HTML/PDF resume
  apply.py        browser copilot (pre-fills, never submits)
  pipeline.py     fetch -> filter -> score -> notify -> tailor
  db.py           SQLite (WAL), dedup across sources, closed-posting detection
  dashboard/      stdlib HTTP server + vanilla JS app
  cli.py          the `offerhound` command
website/          landing page + guide (deployed to GitHub Pages)
tests/            offline test suite incl. a real-browser form-fill test
```

## Roadmap

- More sources: Workday, Keka, Darwinbox, Wellfound (where public APIs or feeds exist)
- PyPI release (`pipx install offerhound`)
- Email inbox sync to auto-detect rejections and interview invites
- Interview prep notes per company
- A fast scoring/dedup core in Rust (good first big contribution if that's your thing)

## Contributing

PRs welcome, especially new job sources. See [CONTRIBUTING.md](CONTRIBUTING.md).

```bash
pip install -e ".[dev]"
pytest
ruff check src tests
```

## License

MIT. See [LICENSE](LICENSE).

offerhound is not affiliated with any job board or ATS. Use it to apply thoughtfully, not to spam. Respect each site's terms.
