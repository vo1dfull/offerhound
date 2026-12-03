// The shared AI for offerhound's browser version: a relay to the Gemini API.
//
// The key is a Worker secret and never reaches a browser. The relay only takes
// chat requests from the sites in ALLOWED_ORIGINS, sets the model and caps the
// size itself, and gives each visitor a small allowance: PER_MINUTE requests a
// minute and PER_DAY a day. Visitors are told apart by an HMAC of their IP
// address (keyed with the secret), and the daily count is deleted after a day.
// Nothing is logged.

import { DurableObject } from "cloudflare:workers";

const GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions";
const MAX_BODY_BYTES = 1_000_000;
const MAX_INPUT_CHARS = 120_000;
const MAX_OUTPUT_TOKENS = 4096;
const ROLES = new Set(["system", "user", "assistant"]);

export default {
  async fetch(request, env) {
    const origin = request.headers.get("Origin") || "";
    const allowed = (env.ALLOWED_ORIGINS || "").split(",").map((s) => s.trim()).filter(Boolean);
    if (!allowed.includes(origin)) {
      return reply(403, "This relay only answers offerhound's own website.");
    }
    const cors = { "Access-Control-Allow-Origin": origin, Vary: "Origin" };
    const url = new URL(request.url);

    if (request.method === "OPTIONS") {
      return new Response(null, {
        status: 204,
        headers: {
          ...cors,
          "Access-Control-Allow-Methods": "POST",
          "Access-Control-Allow-Headers": "Content-Type",
          "Access-Control-Max-Age": "86400",
        },
      });
    }
    if (request.method !== "POST" || url.pathname !== "/v1/chat/completions") {
      return reply(404, "Not here.", cors);
    }
    if (!env.GEMINI_API_KEY) {
      return reply(503, "The free shared AI isn't switched on yet. Add your own key in Settings for now.", cors);
    }
    if (Number(request.headers.get("Content-Length") || 0) > MAX_BODY_BYTES) {
      return reply(413, "That request is too large for the shared AI.", cors);
    }

    let body;
    try {
      body = await request.json();
    } catch {
      return reply(400, "Send a JSON body.", cors);
    }
    const messages = Array.isArray(body && body.messages) ? body.messages : [];
    if (!messages.length || messages.length > 8) return reply(400, "Send between 1 and 8 messages.", cors);
    const clean = [];
    let chars = 0;
    for (const m of messages) {
      if (!m || !ROLES.has(m.role) || typeof m.content !== "string") {
        return reply(400, "Each message needs a role and text content.", cors);
      }
      chars += m.content.length;
      clean.push({ role: m.role, content: m.content });
    }
    if (chars > MAX_INPUT_CHARS) return reply(413, "That's more text than the shared AI takes in one go.", cors);

    const who = await visitor(request, env);
    const minute = await env.PER_MINUTE.limit({ key: who });
    if (!minute.success) {
      return reply(429, "Slow down a little: the shared AI takes a few requests a minute per person. Try again in a minute.", cors);
    }
    const day = new Date().toISOString().slice(0, 10);
    const allowance = env.ALLOWANCE.get(env.ALLOWANCE.idFromName(`${day}:${who}`));
    if (!(await allowance.take(Number(env.PER_DAY) || 60))) {
      return reply(
        429,
        "You've used today's share of the free AI. It resets tomorrow (UTC), or add your own free key in Settings to keep going.",
        cors,
      );
    }

    const payload = {
      model: env.MODEL,
      messages: clean,
      max_tokens: Math.min(Math.max(1, Math.floor(Number(body.max_tokens)) || 1500), MAX_OUTPUT_TOKENS),
      temperature: Math.min(Math.max(Number(body.temperature) || 0.2, 0), 1),
    };
    let upstream;
    try {
      upstream = await fetch(env.UPSTREAM || GEMINI, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${env.GEMINI_API_KEY}` },
        body: JSON.stringify(payload),
      });
    } catch {
      return reply(502, "Couldn't reach Gemini. Try again in a minute.", cors);
    }
    const data = await upstream.json().catch(() => null);
    if (upstream.status === 429) {
      return reply(
        429,
        "The shared AI has used up Google's free allowance for now. Try again later, or add your own free key in Settings.",
        cors,
      );
    }
    if (!upstream.ok) {
      const why = data && data.error && typeof data.error.message === "string" ? `: ${data.error.message.slice(0, 200)}` : "";
      return reply(502, `Gemini answered ${upstream.status}${why}`, cors);
    }
    const content = data && data.choices && data.choices[0] && data.choices[0].message
      ? data.choices[0].message.content || ""
      : "";
    // only what the app reads
    return json(200, { model: env.MODEL, choices: [{ message: { role: "assistant", content } }] }, cors);
  },
};

// Each visitor's daily count. One object per visitor per day; it deletes itself a day later.
export class Allowance extends DurableObject {
  async take(limit) {
    const used = (await this.ctx.storage.get("used")) || 0;
    if (used >= limit) return false;
    await this.ctx.storage.put("used", used + 1);
    if (!used) await this.ctx.storage.setAlarm(Date.now() + 26 * 3600 * 1000);
    return true;
  }

  async alarm() {
    await this.ctx.storage.deleteAll();
  }
}

async function visitor(request, env) {
  const ip = request.headers.get("CF-Connecting-IP") || "unknown";
  const key = await crypto.subtle.importKey(
    "raw", new TextEncoder().encode(env.GEMINI_API_KEY), { name: "HMAC", hash: "SHA-256" }, false, ["sign"],
  );
  const mac = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(ip));
  return [...new Uint8Array(mac).slice(0, 16)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function json(status, data, headers = {}) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store", ...headers },
  });
}

function reply(status, error, headers = {}) {
  return json(status, { error }, headers);
}
