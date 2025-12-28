# pal-ai-guru (UpliftPal) — Intelligent AI Gateway & Decision Layer
Date: 2025-12-26  
---

## What pal-ai-guru is (and is not)

### pal-ai-guru *is*
An **internal orchestration and decision layer** that sits between:
- UpliftPal application surfaces (Wealth, Health, Dashboard Pal)
- External AI providers (Perplexity, Gemini, OpenAI)
- Image generation providers (KeyAI / kie.ai)
- Internal tools (market data, user context)
- Memory, logging, guardrails, and evaluation

pal-ai-guru is responsible for:
1. **Intent & task classification**
2. **Provider selection** (based on task + env + safety rules)
3. **Tool-first execution** when facts are required
4. **Fallback handling** on errors or invalid outputs
5. **Output validation** (JSON, timestamps, live-data rules)
6. **Observability & learning** (logs, feedback, evals)

### pal-ai-guru *is not*
- A foundation model
- A hardcoded provider switch
- A latency-heavy wrapper
- A replacement for Perplexity / Gemini / OpenAI

---

## Updated decision hierarchy (authoritative)

### 1️⃣ Surface-level explicit providers (highest priority)
- `WEALTH_MODEL_PROVIDER=perplexity`
- `DASHBOARD_WEALTH_CARD_FEED_PROVIDER=perplexity`
- `DASHBOARD_HEALTH_CARD_FEED_PROVIDER=openai`

Used for Wealth feeds, market tone, and news scraping. These bypass smart routing.

---

### 2️⃣ Per-desk override defaults
- `HEALTH_MODEL_PROVIDER=gemini`
- `WEALTH_MODEL_PROVIDER=` (unset)

Defaults only. pal-ai-guru may override for safety, schema, or fallback.

---

### 3️⃣ pal-ai-guru smart routing (Dashboard Pal)
- Market/news/latest → Perplexity
- Non-retrieval reasoning → Gemini
- Errors/invalid output → OpenAI fallback

Controlled by `PAL_ROUTE_FOR_CHAT` + `CHAT_*` env vars.

Key vars:
- `PAL_ROUTE_FOR_CHAT=smart`
- `CHAT_DEFAULT_PROVIDER=perplexity`
- `CHAT_DEFAULT_MODEL=sonar`
- `CHAT_SECONDARY_PROVIDER=gemini`
- `CHAT_SECONDARY_MODEL=gemini-3-flash-preview`
- `CHAT_LIVE_DATA_MODE=require_retrieval`
- `PAL_AI_ROUTE_DEBUG=false`

---

### 4️⃣ Legacy fallback
Legacy chat defaults removed; use `CHAT_DEFAULT_*`.

---

## Architecture diagram

```mermaid
flowchart TB
  U[User] --> API[UpliftPal Routes]
  API --> GURU[pal-ai-guru]

  GURU --> CLASS[Intent Classifier]
  CLASS --> FEEDCFG[Wealth Feed Provider: sonar]
  CLASS --> HEALTHCFG[Health Default: gemini]
  CLASS --> SMART[Smart Chat Routing]

  GURU --> TOOLS[Tools]
  TOOLS --> MKT[Market / News]
  TOOLS --> IMG[kie.ai Images]

  GURU --> ROUTER[LLM Router]
  ROUTER --> PPLX[Perplexity]
  ROUTER --> GEM[Gemini]
  ROUTER --> OAI[OpenAI]

  GURU --> GUARD[Guardrails]
  GURU --> RESP[Response Composer]
  RESP --> API --> U
```

---

## Task → Provider mapping (current)

### Wealth
- Feeds, tone, news: **Perplexity (sonar)**
- Analysis from provided data: **Gemini or OpenAI**
- Live prices: **Tools or Perplexity only**

### Health
- Plans, coaching, Q&A: **Gemini (default)**
- Strict schema tasks: **Gemini → validate → OpenAI fallback**

### Dashboard Pal
- Markets/news: **Perplexity**
- Reasoning/planning: **Gemini**
- Fallback: **OpenAI**

---

## Performance (confirmed)
- No negative impact expected
- Gemini improves cost/latency for Health
- Routing overhead is milliseconds
- Fallbacks protect correctness

---

## Final takeaway
- **pal-ai-guru remains the authority**
- Env vars guide intent; pal-ai-guru executes
- Health = Gemini is safe and reversible
- Wealth remains retrieval-first and protected

End.
