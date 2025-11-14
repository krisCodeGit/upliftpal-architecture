# TradingView Indicator Design Notes

This document tracks the blueprint for UpliftPal’s TradingView indicators so we can iterate quickly while keeping their reasoning aligned with the in-app AI desks.

## Guiding Principles
- **AI + Trader Co-pilot**: Indicators surface the same thesis GPT agents provide, but distilled into actionable overlays so discretionary traders can react within milliseconds.
- **Session Awareness**: 0DTE scripts favor intraday context (VWAP, EMAs, volume thrust) while long-term scripts are on-demand and can rely on GPT reasoning combined with slow-moving averages (e.g., 50/200 day).
- **Risk First**: Every alert must bundle an entry, stop, and target so traders know how to size positions without leaving TradingView.
- **Extensible Hooks**: Each script exposes transparent inputs (lengths, multipliers) and alert conditions so we can A/B test thresholds or wire automation later.

## A+ Setup Live Indicator
File: `static/indicators/a_plus_setup_live.pine`

Purpose: Complement the in-app 0DTE desk by flagging “A+” momentum windows for calls and puts using only data TradingView offers (price + volume).

### Signal Ingredients
1. **Trend Regime**: Requires price above/below session VWAP with EMAs (9 > 21 > 55 for calls, inverted for puts) to ensure alignment before considering entries.
2. **Momentum Stack**: Combines RSI, rate-of-change, and the slope of OBV to confirm thrust vs. chop.
3. **Volume Thrust**: Demands current volume exceed a 34-period SMA by a configurable multiplier (default 1.1) to mimic L2 urgency without tape data.
4. **Compression Check**: Uses a Keltner-style band to ensure signals only appear after liquidity sweeps (lower-band test before a bullish reclaim, upper-band test for bearish reversals).
5. **Risk Plan**: ATR-based stops/targets auto-calculated per signal and displayed via a HUD table + alert payload.

### Outputs
- Chart overlays for VWAP plus EMA stack so the user sees the regime visually.
- Label markers for “A+ Call” or “A+ Put” entries when all filters align.
- A floating table summarizing the active regime and the latest plan (entry/stop/target).
- Alert conditions named “A+ Call Setup” and “A+ Put Setup” ready for TradingView notifications or webhook routing.

### Future Iterations
- **Session Mode Input**: Allow the user to tighten or relax filters during open, lunch, and power-hour segments.
- **Liquidity Proxy**: Blend cumulative delta approximations (e.g., price vs. VWAP distance) to better reflect L2 feel.
- **Shared JSON Export**: Emit the latest signal into a text label so the web app can ingest/replay the trade tape later.

## Upcoming Scripts
1. **Long-Term Position Pulse**: A slower overlay mirroring the GPT-powered MA50/200 and volatility checks—useful for swing/long allocations.
2. **Pump/Dump Heatmap**: Translating the “Flow focus” table into a multi-symbol dashboard indicator with color-coded relative strength.

As we add indicators, append new sections with the file location, signal recipe, alert schema, and open questions so Product + Trading teams can keep the roadmap synced.
