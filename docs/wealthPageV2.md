# Wealth Page V2 – Trader-Grade, Beginner-Friendly Spec (Final)

> **Perspective used:** Written from the mindset of a top U.S. equities & ETF trader (options 0DTE, swings, long-term investing) who also knows how to teach beginners without overwhelming them. 
>
> **Audience:** Individuals wanting to build wealth (including beginners) **and** experienced traders.
>
> **Executor:** Claude Code (primary). Use this document as authoritative guidance, but apply engineering judgment for clean implementation.

---

## 0. North Star (What Success Feels Like)

When a user opens the Wealth page, it should feel like:
- A **calm, intelligent trading desk**
- A **coach** for beginners
- A **filter** for experienced traders

The user should think:
> “I know where I belong on this page, and I know what to do next.”

---

## 1. Core Product Philosophy (Trader Lens)

### 1.1 Fewer, Better Ideas
Professional traders **do not trade everything**.  
They focus on a **small number of high-quality opportunities**.

**Implication for UX**
- Curated ideas only
- Defaults are intentionally small
- Quality > quantity

1.2 Secondary Goal – Trader‑Grade Sophistication

Under the hood, the page should deliver value equivalent to a multi‑agent trading system:
	•	Director Agent → Strategy & prioritization (what matters today)
	•	Quant Agent → Market analysis (levels, trend, momentum, VWAP, volume)
	•	Risk Agent → Position sizing, exposure control, stop defaults
	•	Execution Agent → UI‑only in Phase 1 (real broker execution deferred)

Users should feel this sophistication without being overwhelmed.

---

### 1.2 Separate Time Horizons (Critical)
Most retail losses happen because users mix:
- Long-term investing
- Swing trading
- Intraday options

**This page enforces separation via desks.**

---

## 2. Phase 1 Scope (Locked)

### Exactly **3 desks**, always:
1. **Long-Term Allocations / Investing**
2. **Stocks & ETF Swings**
3. **Options Desk (0DTE)**

Future assets (Real Estate, Crypto) become **new desks**, not tabs or sub-features.

---

## 3. Desk Order (Beginner-Safe, Trader-Logical)

**Top → Bottom**
1. Investments  
2. Swings  
3. Options (0DTE)

**Why this matters**
- Beginners naturally start at the top
- Long-term investing is the safest on-ramp
- 0DTE options are advanced and time-sensitive

---

## 4. Onboarding & Guidance

### 4.1 Onboarding Banner (First Visit)
Show once (localStorage).

**Copy**
- **Title:** Choose your desk
- **Body:** Pick the desk that matches how long you plan to hold trades. 

---

### 4.3 “?” Help (Plain English)
Each desk has a visible **?** icon.

**Long-Term**
> Use this desk to build wealth over months and years. Review AI allocation guidance, make small changes over time, and focus on compounding.

**Swings**
> Use this desk for trades lasting several days. Control risk first, then returns.

**Options (0DTE)**
> This desk is for same-day option trades. Review today’s AI setups, confirm on your live chart, enter on pullbacks, and exit at PT or stop.

---

## 5. Key Market Data Insight (No Streaming Required)

### 5.1 Sonar as the Market Intelligence Engine
Perplexity Sonar can retrieve **fresh, near-real-time market context**, including:
- Price context
- Pre-market / after-hours moves
- VWAP
- Support / resistance
- **PH / PL**
- Market tone & sentiment

This allows a **professional desk snapshot** without a paid streaming feed.

---

### 5.2 Mandatory Sonar Market Rules (Paste into Prompts)

**Financial market / data rules**
- When the user asks for ANY ticker, price, level, volume, after-hours move, trade context, or market status, retrieve the freshest real-time data or closest-to-real-time as of today.
- Include extended-hours data when outside regular trading hours.
- Always include timestamp (user timezone if known; otherwise US/Eastern).
- Focus on major U.S. equities & ETFs unless specified otherwise.

---

## 6. Desk-by-Desk Specification (Trader-Grade)

---

## 6.1 Options Desk (0DTE) — A+ Setups Only

### Trader Intent
This desk behaves like an **experienced options scalper** filtering the market for:
- Clean structure
- Momentum + volume confirmation
- Favorable risk-to-reward

### What the User Sees
A **curated watchlist of 3–6 tickers** for today only.

Split by:
- **Calls / Long bias**
- **Puts / Short bias**

---

### Required Data Per Setup
Each recommendation should include (when available):

**Market Structure**
- Trend direction
- Support & resistance
- **PH / PL**
- **VWAP**
- 200 EMA context (above / below / crossing)

**Trade Quality**
- Momentum (accelerating / stalling)
- Volume confirmation
- Market sentiment / tape tone

**Risk Management**
- Entry guidance (pullback toward level)
- **Profit Target (PT)** – 1–2 levels
- **Stop Loss** – user-defined %, default **25%**
- **Risk-to-Reward ratio** (explicit)

**Explanation**
- 2–3 sentence rationale written like a professional trader’s note

---

### Mandatory Guidance Text
Always display:
> “Watch your brokerage live chart. Enter on pullbacks toward key levels and exit at PT or stop loss.”

---

### Bring Your Own Ticker
Do **not** add a custom ticker form here.

Instead:
> “Want to validate your own ticker? Ask Pal in the Dashboard chat.”

This keeps the desk fast and uncluttered.

---

### Real-Time Toolkit
Keep the **Real-Time Toolkit** download section available for advanced users.

---

### Execution (Phase 1)
- Show **Trade Ticket Builder** (IBKR-ready JSON)
- Copy-only
- Label clearly: “Execution not enabled yet”

---

## 6.2 Swings Desk — Structured Risk First

### Trader Intent
This desk mirrors how swing traders actually work:
- Small watchlist
- Clear invalidation
- Position sizing before entry

---

### Section A: User Watchlist
User inputs:
- Capital
- Risk % per trade

AI provides per ticker:
- Thesis (short)
- Entry zone
- Target
- Stop / stop %
- **Position sizing recommendation**
  - Example: “Risk $200; stop 4%; size ~$5,000”

---

### Section B: AI Recommended Swings
- **4–5 ideas max**
- Refreshable
- Each includes:
  - Why it’s interesting *now*
  - Entry / target / stop guidance
  - Risk note

User can selectively add to watchlist.

---

### Section C: Reference (Collapsed)
**Reference: Whales & Lawmakers**
- Informational only
- No urgency language
- Context for multi-day moves

---

## 6.3 Long-Term Allocations — Compounding Mindset

### Trader Intent
This desk behaves like a **calm CIO**, not a trader.

---

### Section A: User Holdings / Watchlist
- Allocation view (if available)
- AI guidance: Add / Hold / Trim

---

### Section B: AI Long-Term Ideas
- **5 ideas max**
- Each includes:
  - Plain-English rationale
  - Risk note
  - “What would change my view?” (optional)

---

### Section C: Reference (Collapsed)
**Reference: Whales & Lawmakers**
- Institutional context
- Long-term relevance only

---

## 7. Data Feeds & AI Models (Critical)

- **Sonar** → freshest market facts + timestamp
- **OpenAI (gpt-4o-mini)** → structure, ranking, sizing, explanations
- **Fallback (gpt-5-mini)** → only if primary fails

UI renders structured JSON only.

This section is included so Claude Code (and future engineers) understand which external capabilities are required for Wealth Page V2 to deliver real value.

7.1 Recommended Providers

A) Real-time / near-real-time market context (no streaming)

Perplexity Sonar (defined in .env file, WEALTH_PAGE_FEED_PROVIDER=sonar) 
	•	Best for: near-real-time retrieval of price context, market status, pre/after-hours moves, and “what’s happening today.”
	•	Use-case in V2: power the desk snapshots without requiring a paid streaming market data feed.
	•	Output should be structured (JSON) where possible so templates can render deterministically.

B) Reasoning + synthesis (strategy, ranking, sizing, clarity)

OpenAI (defined in .env file, OPENAI_MODEL=gpt-4o-mini OPENAI_FALLBACK_MODEL=gpt-5-mini)
	•	Best for: turning retrieved facts into trader-grade decisions (ranking setups, risk-to-reward, position sizing), and producing crisp explanations suitable for both beginners and traders.
	•	Use-case in V2: the “Director + Quant + Risk” intelligence layer that produces the final desk cards.

7.2 Sonar Financial Market / Data Rules (Must Include in Prompts)

When calling Sonar for any market retrieval used by the Wealth page, include these rules verbatim (or equivalent):

Financial market / data rules
	•	When the user asks for ANY ticker (e.g., “NVDA”), price, level, volume, after-hours move, trade context, or market status, you MUST retrieve the freshest real-time data or closest to real-time as of today.
	•	Include extended-hours data (pre-market or after-hours) when outside regular trading hours.
	•	Always state the timestamp. If the member’s timezone is known, state the timestamp in that timezone; otherwise use US/Eastern (EST).
	•	Focus on major U.S. equities/ETFs unless user specifies otherwise.

7.3 Production Notes
	•	Caching policy (recommended):
	•	Options Desk (0DTE): short TTL (more real-time sensitive)
	•	Swings: medium TTL
	•	Long-Term: longer TTL
	•	Ensure graceful fallbacks:
	•	If Sonar fails, show a clear “data unavailable” state and allow manual refresh.
	•	Do not break the page layout.

7.4 Separation of Responsibilities (Rule)
	•	Sonar = retrieval of freshest market facts.
	•	OpenAI = synthesis into structured desk outputs.
	•	UI = renders structured outputs only (no business logic in templates).

Ensure the UI cleanly renders the outputs.


---

## 8. Caching Strategy (Trader-Realistic)

- **Options (0DTE):** 1–5 min TTL + manual refresh
- **Swings:** 30–120 min TTL
- **Long-Term:** daily TTL

Always show:
> “As of: <timestamp> <timezone>”

---

## 9. Definition of Done

### Beginner Test
A non-trader can:
- Pick a desk
- Understand what to do
- Avoid mixing strategies

### Trader Test
A trader can:
- Act on options setups confidently
- See clear invalidation and sizing
- Trust that noise is filtered out

---

## 10. Final Note to Claude Code

Implement this as if you were:
- Building a desk for your own trading
- Teaching a smart friend with no market background
- Designing something you’d still use daily

Simplicity is a feature.

---

**End of document**
