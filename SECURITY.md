# Security

offerhound handles your resume, contact details and job history, so security bugs matter.

## Reporting

Please **don't** open a public issue for a vulnerability. Use GitHub's private
vulnerability reporting (Security tab > "Report a vulnerability") with steps to
reproduce. You'll get a reply within a few days.

## Threat model

offerhound is a single-user tool that runs on your own machine.

| Asset | Protection |
|---|---|
| Profile, resumes, history | Stored locally only. Home folder ships its own `.gitignore`; `doctor` warns if it's inside a repo. |
| Local dashboard | Binds `127.0.0.1`; per-session random token (constant-time compare); `Host` header allow-list against DNS rebinding; JSON-only POST/PUT against CSRF; strict CSP; `nosniff`; no-referrer. |
| File downloads | Only from `output/<job_id>/`, resolved paths checked against the folder (no traversal). |
| Untrusted job text | Rendered with `textContent` only; HTML descriptions are converted to text before storage. |
| API keys / webhooks | Read from `.env` / environment only; never written to config, logs or error messages. |
| Outbound requests | `http(s)` only, response size cap, per-host rate limit, timeouts. |
| Resume import | Parsed locally. DOCX is read with zip + regex, not an XML parser, so there's no entity expansion to abuse. AI-extracted fields are checked against the source text before they're saved. |
| Build and release | GitHub Actions pinned to commit hashes, `persist-credentials: false`, least-privilege tokens. PyPI releases use trusted publishing (no stored token). CodeQL and Dependabot run on the repo. |
| Form copilot | Never submits, never solves CAPTCHAs, never ticks consent boxes, never answers sensitive questions, refuses LinkedIn/Indeed/Naukri/Glassdoor. |

## Out of scope

- Someone with access to your user account (they can read your files anyway).
- What an AI provider you choose does with data you send it. Use a local model (Ollama) if that matters to you.
