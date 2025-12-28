# Codex Instructions — Implement pal-ai-guru + Gemini 3 Flash (UpliftPal)
Date: 2025-12-26  
Inputs you already have: the current codebase `.tar` + `pal-ai-guru-updated.md`  
Output requested: code updates implementing pal-ai-guru decision layer + Gemini 3 Flash integration, optimized for UX performance and data quality.

---

## 0) Scope (do not overreach)
**Implement pal-ai-guru routing ONLY for:**
1) **Dashboard Pal chat window** (smart routing: Perplexity for retrieval/live, Gemini for non-retrieval)
2) **Health desk** default provider = Gemini (with OpenAI fallback)
3) **Gemini 3 Flash provider integration**
4) **Live-data safety guardrail** (no hallucinated real-time prices)
5) Preserve **Wealth feed** behavior exactly (explicit sonar stays retrieval-first)

Do **NOT** rewrite unrelated code or change Wealth feed provider selection logic beyond wiring to the router.

---

## 1) Target .env semantics (authoritative)
Implement provider routing and precedence using the following env vars (already set by user):

### Dashboard Pal chat (smart routing)
- `PAL_ROUTE_FOR_CHAT=smart`  (`smart | perplexity_only | gemini_only`)
- `CHAT_DEFAULT_PROVIDER=perplexity`
- `CHAT_DEFAULT_MODEL=sonar`
- `CHAT_SECONDARY_PROVIDER=gemini`
- `CHAT_SECONDARY_MODEL=gemini-3-flash-preview`
- `CHAT_LIVE_DATA_MODE=require_retrieval`
- `PAL_AI_ROUTE_DEBUG=false`
- `CHAT_CONTEXT_MESSAGES=3`

### Legacy fallback
- Legacy chat fallbacks removed; use `CHAT_DEFAULT_*`.

### Dashboard cards
- `DASHBOARD_WEALTH_CARD_FEED_PROVIDER=perplexity`
- `DASHBOARD_HEALTH_CARD_FEED_PROVIDER=openai`

### Wealth feeds (explicit, bypass smart routing)
- `WEALTH_MODEL_PROVIDER=perplexity`
- `PERPLEXITY_API_KEY=...`

### Health defaults
- `HEALTH_MODEL_PROVIDER=gemini`

### Gemini
- `GEMINI_API_KEY=...`
- `GEMINI_MODEL=gemini-3-flash-preview`

### OpenAI (fallback + other tasks)
- `OPENAI_MODEL=gpt-4o-mini`
- `OPENAI_FALLBACK_MODEL=gpt-5-mini`
- `OPENAI_API_KEY=...`

### Image edits (existing)
Keep current KeyAI/OpenAI image edit configuration unchanged.

---

## 2) Precedence rules (must implement exactly)
**Provider selection precedence (highest → lowest):**
1) Wealth feed explicit provider settings (`WEALTH_MODEL_PROVIDER`) — **bypass** pal chat smart routing
2) Per-desk default overrides (`HEALTH_MODEL_PROVIDER`, `WEALTH_MODEL_PROVIDER`) — defaults, not locks
3) Dashboard Pal smart routing (`PAL_ROUTE_FOR_CHAT` + `CHAT_*`)
4) Legacy chat defaults removed

**Live data safety rule:**  
If `CHAT_LIVE_DATA_MODE=require_retrieval` and user asks for “current/latest price/news/after-hours/premarket”, **do not** allow Gemini or OpenAI to answer without retrieval. Route to Perplexity (or refuse if Perplexity not available).

---

## 3) Definition of Done (acceptance criteria)
1) **Dashboard Pal chat uses pal-ai-guru smart routing**
   - market/news/latest → Perplexity sonar
   - non-retrieval reasoning → Gemini 3 Flash
   - fallback → OpenAI if Gemini/Perplexity fails
2) **Health endpoints default to Gemini** when `HEALTH_MODEL_PROVIDER=gemini`, with OpenAI fallback on failure/timeout.
3) **Wealth feeds remain explicit**: `WEALTH_MODEL_PROVIDER=perplexity` must remain authoritative and not be routed to Gemini.
4) **Live-data guardrail enforced**: “NVDA price now” cannot produce guessed prices from Gemini/OpenAI; must route to Perplexity or refuse.
5) If routing vars are missing, Dashboard Pal behavior falls back to `CHAT_DEFAULT_*`.
6) Add unit tests for:
   - Gemini message conversion
   - pal-ai-guru routing selection
   - live-data guardrail
   - fallback behavior
7) Update `.env.example` to include PAL + Gemini vars and clear comments.

---

## 4) Implementation plan (execute as atomic prompts / PR-sized chunks)

### Prompt 01 — Add/extend provider abstraction + router (OpenAI + Perplexity)
**Goal:** Centralize provider calls behind a router without changing current behavior.  
**Do:**
- Create or extend:
  - `app/llm/router.py`
  - `app/llm/providers/base.py`
  - `app/llm/providers/openai.py`
  - `app/llm/providers/perplexity.py`
- Router function (example):
  - `router.chat(messages, provider, model, temperature=0.3, source=None, timeout=None, fallback=None)`
- Move provider-specific HTTP logic out of `app/ai.py` (or wrap it cleanly) so `ai.py` becomes thin.  
**Acceptance:**
- Existing `CHAT_DEFAULT_PROVIDER=perplexity` continues to work with no output regressions.  
**Tests:**
- Router chooses provider based on env and returns content.

---

### Prompt 02 — Implement Gemini 3 Flash provider (`gemini-3-flash-preview`)
**Goal:** Add Gemini provider support with message conversion + timeouts + retries.  
**Do:**
- Add `app/llm/providers/gemini.py`
- Implement `GeminiProvider.chat(messages, model, temperature, timeout)` using:
  - `GEMINI_API_KEY`
  - `GEMINI_MODEL` (default `gemini-3-flash-preview`)
- Convert OpenAI-style messages (`[{role, content}]`) to Gemini payload:
  - system → system instruction (or prefixed)
  - user/assistant → Gemini content turns
- Add:
  - timeout (e.g., 30s)
  - retries (2 attempts)
  - clear errors when key missing
- Register in router (`provider="gemini"`).  
**Acceptance:**
- With `GEMINI_API_KEY` set, a basic chat call returns a response.
- Without key, router can fallback to OpenAI.  
**Tests:**
- Unit test for message conversion payload structure.

---

### Prompt 03 — Implement pal-ai-guru orchestrator for Dashboard Pal chat
**Goal:** Dashboard Pal chat uses CHAT_* smart routing (Perplexity for retrieval; Gemini for non-retrieval).  
**Do:**
- Create:
  - `app/pal/agent.py`
  - `app/pal/__init__.py`
  - `app/pal/classifier.py`
  - `app/pal/mappings.py`
- Implement `pal_ai_guru_chat(messages, user_id=None, surface="dashboard_pal")`:
  - Use `classifier` to detect if request needs retrieval/live data.
  - If retrieval/live → `CHAT_DEFAULT_PROVIDER/MODEL`
  - Else → `CHAT_SECONDARY_PROVIDER/MODEL`
  - If routing vars missing → fallback to `CHAT_DEFAULT_*`
  - Call `app/llm/router.py` to execute
- Update ONLY the Dashboard Pal chat endpoint to call pal-ai-guru.  
**Acceptance:**
- Pal chat routes correctly based on intent.  
**Tests:**
- Unit test: “what’s NVDA price now” routes to Perplexity; “help me plan workouts” routes to Gemini.

---

### Prompt 04 — Live-data hallucination guardrail
**Goal:** Enforce `CHAT_LIVE_DATA_MODE=require_retrieval`.  
**Do:**
- Add `app/pal/guardrails.py`:
  - `is_live_data_request(text) -> bool` (keyword/regex)
  - `enforce_live_data_mode(text, chosen_provider) -> provider_override_or_refusal`
- Apply guardrail inside `pal_ai_guru_chat` before calling router.  
- If live-data request and chosen provider is `gemini` or `openai`:
  - override provider to Perplexity (if configured)
  - else return a safe refusal message indicating no live data source  
**Acceptance:**
- Gemini/OpenAI never emit guessed “current price” outputs under require_retrieval.  
**Tests:**
- Unit test covering override/refusal.

---

### Prompt 05 — Health desk defaults to Gemini (with OpenAI fallback)
**Goal:** Health endpoints use Gemini by default without breaking flows.  
**Do:**
- Identify the Health routes that call AI today (e.g., `app/blueprints/health/routes.py`).
- Implement provider selection:
  - if `HEALTH_MODEL_PROVIDER` is set → use it (gemini)
  - else default to OpenAI
- Add fallback:
  - on Gemini error/timeout/invalid output → fallback to OpenAI (`OPENAI_MODEL`)
- If any Health endpoint expects strict JSON:
  - add basic schema validation and “retry to fix JSON”
  - or force OpenAI for that specific task  
**Acceptance:**
- Health flows still work; provider becomes Gemini when env set.  
**Tests:**
- Basic test: provider resolves to Gemini when env set.
- Fallback test: simulated Gemini failure falls back to OpenAI.

---

### Prompt 06 — Preserve Wealth feed behavior (explicit sonar)
**Goal:** Ensure Wealth feed provider config remains authoritative and bypasses smart chat routing.  
**Do:**
- Keep usage of:
- `WEALTH_MODEL_PROVIDER=perplexity`
- Ensure those code paths call Perplexity provider via router (if refactoring) but **do not** route to Gemini based on chat heuristics.
- Add clear inline comment: “Wealth feeds are explicit retrieval-backed providers; do not smart-route.”  
**Acceptance:**
- Wealth feed outputs still come from sonar (Perplexity).  
**Tests:**
- Test or assertion in code ensuring feed provider resolves to Perplexity.

---

### Prompt 07 — Update `.env.example` with comments matching the user’s final .env block
**Goal:** Make configuration self-explanatory for future changes.  
**Do:**
- Add:
  - `GEMINI_API_KEY`, `GEMINI_MODEL`
- all `CHAT_*` vars with comments
  - `HEALTH_MODEL_PROVIDER` explanation
  - clarify legacy `CHAT_*` fallback  
**Acceptance:**
- `.env.example` matches real `.env` semantics described above.

---

## 5) Non-functional requirements (UX)
- Routing overhead must be negligible (milliseconds).
- Avoid multi-provider fan-out per request. Choose 1 provider, with fallback only on failure.
- Set reasonable provider timeouts (default ~30s) and retry max 2.
- When `PAL_AI_ROUTE_DEBUG=true`, log:
  - chosen provider/model
  - reason (“live-data”, “non-retrieval”, “fallback”)
  - latency ms
- Never output “current price” claims without retrieval under require_retrieval.

---

## 6) Deliverables
- New/updated code implementing:
  - Gemini provider
  - Router abstraction
  - pal-ai-guru orchestrator for Dashboard Pal
  - Live-data guardrail
  - Health default Gemini with fallback
  - Wealth feed preservation
- Unit tests as specified
- `.env.example` updates

End.
