"""Verified company job boards that `offerhound init` picks from.

Every entry was checked against the platform's public API (live board, open
jobs, right company) on 2026-12-02. Boards come and go: a dead one shows up as
a clear error in `offerhound run`, and `offerhound discover "Name"` finds where
a company moved.

Tags decide who gets which companies:
  tech      general software/product companies (most roles)
  devtools  developer tools and infrastructure
  ai        AI labs and ML-heavy companies
  fintech   payments, banking, trading
  security  security vendors
  gaming    game studios and platforms
  design    design-led companies and design tools
  marketing companies with large marketing/content/creator teams
  in        headquartered in or hiring heavily in India

Want a company added? Open a PR that adds one line here.
"""

from __future__ import annotations


def _c(name: str, ats: str, slug: str, *tags: str) -> dict[str, object]:
    return {"name": name, "ats": ats, "slug": slug, "tags": tags}


COMPANIES: list[dict[str, object]] = [
    # --- General tech (big, hire across roles and levels) ---
    _c("Stripe", "greenhouse", "stripe", "tech", "fintech", "devtools"),
    _c("Databricks", "greenhouse", "databricks", "tech", "ai", "devtools"),
    _c("Cloudflare", "greenhouse", "cloudflare", "tech", "devtools", "security"),
    _c("MongoDB", "greenhouse", "mongodb", "tech", "devtools"),
    _c("Datadog", "greenhouse", "datadog", "tech", "devtools"),
    _c("GitLab", "greenhouse", "gitlab", "tech", "devtools"),
    _c("Elastic", "greenhouse", "elastic", "tech", "devtools", "security"),
    _c("Coinbase", "greenhouse", "coinbase", "tech", "fintech"),
    _c("Figma", "greenhouse", "figma", "tech", "design"),
    _c("Airbnb", "greenhouse", "airbnb", "tech", "design"),
    _c("Reddit", "greenhouse", "reddit", "tech", "marketing"),
    _c("Pinterest", "greenhouse", "pinterest", "tech", "marketing", "design"),
    _c("Duolingo", "greenhouse", "duolingo", "tech", "design", "marketing"),
    _c("Discord", "greenhouse", "discord", "tech", "gaming"),
    _c("Dropbox", "greenhouse", "dropbox", "tech"),
    _c("Robinhood", "greenhouse", "robinhood", "tech", "fintech"),
    _c("Okta", "greenhouse", "okta", "tech", "security"),
    _c("Samsara", "greenhouse", "samsara", "tech"),
    _c("Twilio", "greenhouse", "twilio", "tech", "devtools"),
    _c("Lyft", "greenhouse", "lyft", "tech"),
    _c("Instacart", "greenhouse", "instacart", "tech"),
    _c("DoorDash", "greenhouse", "doordashusa", "tech"),
    _c("Block", "greenhouse", "block", "tech", "fintech"),
    _c("Brex", "greenhouse", "brex", "tech", "fintech"),
    _c("Affirm", "greenhouse", "affirm", "tech", "fintech"),
    _c("Chime", "greenhouse", "chime", "tech", "fintech"),
    _c("Gusto", "greenhouse", "gusto", "tech", "fintech"),
    _c("Asana", "greenhouse", "asana", "tech", "design"),
    _c("Airtable", "greenhouse", "airtable", "tech"),
    _c("Celonis", "greenhouse", "celonis", "tech", "ai"),
    _c("Intercom", "greenhouse", "intercom", "tech", "ai", "marketing"),
    _c("Klaviyo", "greenhouse", "klaviyo", "tech", "marketing"),
    _c("Grafana Labs", "greenhouse", "grafanalabs", "tech", "devtools"),
    _c("Fivetran", "greenhouse", "fivetran", "tech", "devtools"),
    _c("Vercel", "greenhouse", "vercel", "tech", "devtools", "design"),
    _c("Monzo", "greenhouse", "monzo", "tech", "fintech"),
    _c("Wise", "smartrecruiters", "wise", "tech", "fintech"),
    _c("Canva", "smartrecruiters", "canva", "tech", "design", "marketing"),
    _c("Palantir", "smartrecruiters", "palantir", "tech", "ai"),
    _c("Spotify", "lever", "spotify", "tech", "marketing"),
    _c("Notion", "ashby", "notion", "tech", "design"),
    _c("Ramp", "ashby", "ramp", "tech", "fintech"),
    _c("Plaid", "ashby", "plaid", "tech", "fintech", "devtools"),
    _c("Linear", "ashby", "linear", "tech", "devtools", "design"),
    _c("Supabase", "ashby", "supabase", "tech", "devtools"),
    _c("PostHog", "ashby", "posthog", "tech", "devtools"),
    _c("Replit", "ashby", "replit", "tech", "devtools", "ai"),
    _c("Webflow", "ashby", "webflow", "tech", "design", "marketing"),
    _c("Zapier", "ashby", "zapier", "tech", "marketing"),
    _c("Miro", "ashby", "miro", "tech", "design"),
    _c("Kraken", "ashby", "kraken.com", "tech", "fintech"),
    _c("Sourcegraph", "greenhouse", "sourcegraph91", "tech", "devtools", "ai"),
    # --- India ---
    _c("Razorpay", "greenhouse", "razorpaysoftwareprivatelimited", "tech", "fintech", "in"),
    _c("Swiggy", "smartrecruiters", "swiggy", "tech", "in", "marketing"),
    _c("Freshworks", "smartrecruiters", "freshworks", "tech", "in", "marketing"),
    _c("InMobi", "greenhouse", "inmobi", "tech", "in", "marketing"),
    _c("Groww", "greenhouse", "groww", "tech", "fintech", "in"),
    _c("CRED", "lever", "cred", "tech", "fintech", "in", "design"),
    _c("Meesho", "lever", "meesho", "tech", "in"),
    _c("Zeta", "lever", "zeta", "tech", "fintech", "in"),
    _c("Atlan", "ashby", "atlan", "tech", "devtools", "in"),
    _c("Sarvam AI", "ashby", "sarvam", "tech", "ai", "in"),
    _c("CloudSEK", "greenhouse", "cloudsek", "security", "in"),
    _c("KRAFTON India", "greenhouse", "kraftonindia", "gaming", "in"),
    # --- AI ---
    _c("OpenAI", "ashby", "openai", "tech", "ai"),
    _c("Anthropic", "greenhouse", "anthropic", "tech", "ai"),
    _c("Scale AI", "greenhouse", "scaleai", "tech", "ai"),
    _c("Perplexity", "ashby", "perplexity", "tech", "ai"),
    _c("Cohere", "ashby", "cohere", "tech", "ai"),
    _c("ElevenLabs", "ashby", "elevenlabs", "tech", "ai"),
    _c("Together AI", "greenhouse", "togetherai", "tech", "ai", "devtools"),
    _c("Modal", "ashby", "modal", "tech", "ai", "devtools"),
    _c("Hex", "ashby", "hex", "tech", "ai", "devtools"),
    _c("Deepgram", "ashby", "deepgram", "tech", "ai"),
    _c("Anyscale", "ashby", "anyscale", "tech", "ai", "devtools"),
    _c("Labelbox", "greenhouse", "labelbox", "tech", "ai"),
    _c("Pinecone", "ashby", "pinecone", "tech", "ai", "devtools"),
    _c("Weaviate", "ashby", "weaviate", "tech", "ai", "devtools"),
    # --- Marketing, creators, design tools ---
    _c("Sprout Social", "greenhouse", "sproutsocial", "marketing"),
    _c("Substack", "ashby", "substack", "marketing", "tech"),
    _c("Patreon", "ashby", "patreon", "marketing", "design", "tech"),
    _c("Squarespace", "greenhouse", "squarespace", "marketing", "design", "tech"),
    _c("Typeform", "greenhouse", "typeform", "marketing", "design", "tech"),
    _c("Buffer", "ashby", "buffer", "marketing", "tech"),
    # --- Security ---
    _c("Wiz", "greenhouse", "wizinc", "security"),
    _c("SentinelOne", "greenhouse", "sentinellabs", "security"),
    _c("Zscaler", "greenhouse", "zscaler", "security"),
    _c("Netskope", "greenhouse", "netskope", "security"),
    _c("Abnormal Security", "greenhouse", "abnormalsecurity", "security", "ai"),
    _c("Chainguard", "greenhouse", "chainguard", "security", "devtools"),
    _c("Tailscale", "greenhouse", "tailscale", "security", "devtools"),
    _c("1Password", "ashby", "1password", "security"),
    _c("Vanta", "ashby", "vanta", "security"),
    _c("Recorded Future", "greenhouse", "recordedfuture", "security"),
    _c("Huntress", "greenhouse", "huntress", "security"),
    _c("Snyk", "ashby", "snyk", "security", "devtools"),
    _c("Semgrep", "ashby", "semgrep", "security", "devtools"),
    _c("Socket", "ashby", "socket", "security", "devtools"),
    _c("HackerOne", "ashby", "hackerone", "security"),
    _c("Bugcrowd", "greenhouse", "bugcrowd", "security"),
    _c("Bitwarden", "greenhouse", "bitwarden", "security"),
    _c("Proton", "greenhouse", "proton", "security"),
    _c("Coalition", "greenhouse", "coalition", "security", "fintech"),
    _c("Torq", "greenhouse", "torq", "security"),
    _c("Island", "greenhouse", "island", "security"),
    _c("Sumo Logic", "greenhouse", "sumologic", "security", "devtools"),
    _c("Drata", "ashby", "drata", "security"),
    _c("Material Security", "ashby", "materialsecurity", "security"),
    _c("Expel", "greenhouse", "expel", "security"),
    # --- Gaming ---
    _c("Roblox", "greenhouse", "roblox", "gaming", "tech"),
    _c("Riot Games", "greenhouse", "riotgames", "gaming"),
    _c("Epic Games", "greenhouse", "epicgames", "gaming"),
    _c("PlayStation (Sony Interactive)", "greenhouse", "sonyinteractiveentertainmentglobal", "gaming"),
    _c("Scopely", "greenhouse", "scopely", "gaming"),
    _c("Ubisoft", "smartrecruiters", "ubisoft2", "gaming"),
    _c("Voodoo", "ashby", "voodoo", "gaming", "marketing"),
    _c("CD PROJEKT RED", "smartrecruiters", "cdprojektred", "gaming"),
    _c("Twitch", "greenhouse", "twitch", "gaming", "marketing"),
    _c("Zynga", "greenhouse", "zyngacareers", "gaming"),
    _c("Supercell", "ashby", "supercell", "gaming"),
    _c("Moon Active", "ashby", "moonactive", "gaming"),
    _c("Crystal Dynamics", "greenhouse", "crystaldynamics", "gaming"),
    _c("Gram Games", "greenhouse", "gramgamescareers", "gaming"),
    _c("Kabam", "lever", "kabam", "gaming"),
    _c("Bungie", "greenhouse", "bungie", "gaming"),
    _c("Haven Studios", "greenhouse", "haven", "gaming"),
    _c("Dream Games", "greenhouse", "dreamgames", "gaming"),
]
