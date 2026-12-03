# offerhound-ai

The "Free shared AI" option in the browser version talks to this: a small
Cloudflare Worker that passes chat requests to the Gemini API with a key kept
as a Worker secret. A static site can't hide a key (anything the page can read,
a visitor can read), so the key lives here instead and the page never sees it.

What it does to keep one key from being used up or abused:

- answers only the origins in `ALLOWED_ORIGINS` (the GitHub Pages site). A browser can't
  fake that header; a script can, which is what the limits below are for
- sets the model and caps the output itself, and refuses more than 8 messages
  or about 120k characters in one request
- `PER_MINUTE` requests a minute and `PER_DAY` a day per visitor, then a 429
  with a message the app shows as is
- no request logs; a visitor is an HMAC of their IP address keyed with the
  secret, and the daily count deletes itself a day later

The installed version doesn't use it: there you bring your own key (or run a
local model), same as before.

## Deploy

You need a free Cloudflare account and a Gemini API key from
[Google AI Studio](https://aistudio.google.com/apikey). Then, from the repo root:

```sh
npx wrangler@4 login
npx wrangler@4 deploy --config proxy/wrangler.toml
npx wrangler@4 secret put GEMINI_API_KEY --config proxy/wrangler.toml   # paste the key at the prompt, not on the command line
```

Always pass `--config`. Wrangler looks for a config in every parent folder and
takes a `wrangler.json` or `wrangler.jsonc` anywhere above this one over the
`wrangler.toml` here, and running `deploy` in a folder with no config makes one.
A stray one in your home folder can turn this deploy into an upload of whatever
folder it points at. `--dry-run` shows what would go up.

The first deploy on an account also registers its workers.dev subdomain (it
asks for a name; run by a coding agent, it takes the current folder's name).
The secret can also be added in the dashboard: the Worker's Settings, Variables
and Secrets, type Secret. Until it's set the relay answers 503.

`deploy` prints the address, something like
`https://offerhound-ai.<your-subdomain>.workers.dev`. Put that plus `/v1` in
`SHARED_AI_URL` in `src/offerhound/llm.py` and the site picks it up on the next
build.

To change the limits or the model, edit `[vars]` and the `[[ratelimits]]`
block in `wrangler.toml` and deploy again. The free Gemini tier has its own
limits per key; AI Studio shows them for the model you pick. On that tier
Google may use what's sent to improve its products, which the app tells people
before they choose this option.

To rotate the key, run the same `secret put` again with the new one and delete
the old key in AI Studio.

## Run it locally

```sh
cp proxy/.dev.vars.example proxy/.dev.vars
npx wrangler@4 dev --config proxy/wrangler.toml
```

`.dev.vars` is ignored by git. `UPSTREAM` in it points the relay at any
OpenAI-compatible server instead of Gemini, so you can try it without a key.
