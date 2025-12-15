UpliftPal – Wealth Page Redesign (Spec)

1. Purpose

The Wealth page is the core decision surface of UpliftPal. Its goal is to let any user—beginner or advanced—understand what to do, how to use AI insights, and how to act with confidence, all within seconds.

This redesign prioritizes:
	•	Extreme simplicity of use
	•	Clear mental models
	•	Desk-based separation of strategies
	•	Future extensibility (new desks without redesign)

⸻

2. Core Philosophy: The Desk Model

UpliftPal always presents exactly three desks on the Wealth page:
	1.	Options Desk (0DTE / Intraday)
	2.	Stocks & ETF Swings (multi-day)
	3.	Long-Term Allocations (weeks–years)

Each desk is:
	•	Self-contained
	•	Understandable in isolation
	•	Optimized for one trading horizon

Future asset classes (e.g., Real Estate, Crypto) are introduced as new desks, not sub-features.

⸻

3. Desk Focus Mode

Description

Users may optionally enable Desk Focus Mode on any desk.

Behavior
	•	When enabled, the selected desk expands and becomes the sole visible desk
	•	The other two desks are hidden
	•	A banner indicates: “You are in Focus Mode”
	•	User can exit Focus Mode at any time

Defaults
	•	First-time users see all three desks
	•	Returning users may resume their last focused desk

Rationale
	•	Reduces cognitive overload
	•	Matches how real traders operate (one strategy at a time)
	•	Scales cleanly when new desks are added

⸻

4. Desk-Level Help (”?”)

Each desk includes a small, always-visible ”?” help icon.

Rules
	•	Plain English only
	•	No jargon
	•	Explains how to use the desk to make money
	•	One tap opens a short modal or tooltip

Options Desk Help Copy

“This desk is for same-day option trades. Review today’s AI setups, confirm price action on your live chart, enter on pullbacks toward key levels, and exit at profit targets or stops. Signals already factor in momentum, volume, trend, VWAP, and market context.”

Swings Desk Help Copy

“This desk is for trades lasting several days. Set your capital and risk, review AI swing ideas, add the ones you want to your watchlist, and use AI position sizing to manage entries and exits.”

Long-Term Desk Help Copy

“This desk is for long-term investing. Review AI allocation insights, adjust positions gradually, and focus on compounding over time rather than frequent trading.”

⸻

5. Options Desk (0DTE)

Purpose

Fast, execution-first intraday decision making.

Key Characteristics
	•	No research panels
	•	No reference sections
	•	No hedge/lawmaker disclosures shown
	•	AI already incorporates all relevant context

Contents
	•	AI-generated 0DTE watchlist (3–6 tickers)
	•	Call / Put bias
	•	Trend direction
	•	VWAP context
	•	Support / resistance levels
	•	Profit target(s)
	•	Suggested stop loss (default %, user-adjustable)
	•	Risk-to-reward ratio
	•	Brief trader-style rationale (2–3 sentences)

User Guidance

A single line reminder:
“Confirm entries and exits on your brokerage live chart.”

Execution

Includes Trade Ticket Builder (IBKR-ready):
	•	Generates structured order payloads
	•	Copy-to-clipboard
	•	No live execution in MVP

⸻

6. Stocks & ETF Swings Desk

Structure

Two parallel sections:

A. User Watchlist
	•	User-defined tickers
	•	Capital amount
	•	Risk percentage
	•	AI-calculated position sizing

B. AI Recommended Swings
	•	Refreshable list
	•	Timestamped
	•	Each recommendation includes:
	•	Thesis (technical + contextual)
	•	Entry zone
	•	Target zone
	•	Risk notes

Users may selectively add AI picks to their watchlist.

Reference Subsection (Collapsed)

Reference: Whales, Hedge Funds & Lawmakers
	•	Default state: collapsed
	•	Context only, no trade instructions
	•	Includes:
	•	Hedge fund adds/trims
	•	Lawmaker disclosures
	•	Timestamp
	•	One-line “Why this matters”

⸻

7. Long-Term Allocations Desk

Structure

Mirrors Swings Desk, but with:
	•	Longer time horizon
	•	Sector and macro framing
	•	Allocation cues (add / hold / trim)

Reference Subsection (Collapsed)

Same structure as Swings, tailored to long-term relevance.

⸻

8. AI Architecture

Market Facts Layer

Perplexity Sonar
	•	Near-real-time price context
	•	VWAP
	•	PH / PL
	•	Support / resistance
	•	Market tone
	•	Recent relevant events

Intelligence Layer

OpenAI (GPT-4o / GPT-5-mini)
	•	Synthesizes facts into trade ideas
	•	Ranks setups
	•	Computes R:R
	•	Generates trader-style rationales
	•	Outputs deterministic JSON

Rule

UI never infers logic. It only renders AI outputs.

⸻

9. Execution Roadmap (Future)

Phase 1 (MVP)
	•	Trade Ticket Builder only
	•	No broker connection

Phase 2
	•	IBKR paper trading integration

Phase 3
	•	Live execution (opt-in)
	•	Confirm dialogs
	•	Kill switch
	•	Daily risk limits
	•	Audit logs

⸻

10. Extensibility Example: Real Estate Desk

Adding a new desk requires:
	•	New desk card
	•	New AI prompt
	•	Optional Focus Mode support

No redesign of existing desks required.

⸻

11. Success Criteria

The Wealth page is successful if:
	•	A new user understands how to use a desk in <30 seconds
	•	A focused trader can operate with minimal distraction
	•	New desks can be added without UX debt

⸻

Status: Approved-for-implementation baseline