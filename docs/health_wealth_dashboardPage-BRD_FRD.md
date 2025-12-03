# UpliftPal – Health + Wealth Dashboard Page
## BRD + FRD Document

---

# 1. Overview
The UpliftPal Dashboard is the user’s primary post-login experience, designed to deliver fast, high-value insights across:

- **Wealth:** Real-time-feeling Market Pulse  
- **Health:** Trend-based Mind & Body Momentum  
- **Chat:** AI assistant for trading, health, and general coaching

This document defines the **Business Requirements (BRD)** and **Functional Requirements (FRD)** for the dashboard’s current and future design, including Perplexity Sonar + OpenAI GPT integration.

---

# 2. Goals

## Primary Goals
1. Deliver a **2-sentence**, high-value Wealth & Health snapshot.  
2. Provide a unified AI Chat that can answer **trading, health, and general life** questions.  
3. Use **fast, cost-optimized AI** (OpenAI gpt-4o-mini, gpt-5.1).  
4. Implement a **30-minute smart cache** for cost and speed efficiency.

## Secondary Goals
- Maintain UpliftPal tone: beginner-friendly, modern, motivating.  
- Prepare for upgrades with real market data feeds.  
- Support personalization in future versions.  

---

# 3. Business Requirements (BRD)

## 3.1 Wealth Card – Market Pulse
**Purpose:** Provide users a clear market snapshot that feels live.

**Requirements:**
1. Two-sentence Market Pulse updated every **30 mins**.  
2. Includes S&P 500 + Nasdaq tone and clear drivers.  
3. Beginner-friendly (no jargon).  
4. Delivered instantly via cache.  
5. No financial advice or trade recommendations.

---

## 3.2 Health Card – Mind & Body Momentum
**Purpose:** Provide relevant, trendy wellness insight with an action.

**Requirements:**
1. One 1–2 sentence insight.  
2. Must include **one actionable cue** (e.g., 1-min cold rinse, micro-workout).  
3. Updated every **30 minutes**.  
4. Tone: Gen Z / Millennial appealing.

---

## 3.3 AI Chat Box – UpliftPal Chat
**Purpose:** Become the user's AI Pal for markets, wellness, and daily support.

**Requirements:**
1. Conversational, helpful, motivating tone.  
2. Capable of answering:  
   - Market/trading concepts  
   - Health/wellness  
   - App support  
3. Should use real-time context **if user asks “today”, “now”, tickers, or market tone.”**  
4. Must respond quickly (<1.5s typical).  
5. Avoid medical or financial advice.  
6. Personal greeting (“Hi Kris…” when username known)

---

## 3.4 AI Pipeline Requirements
1. **Perplexity Sonar** → fetch grounded real-time-ish context.  
2. **OpenAI GPT-4o-mini** → rewrite Market Pulse and Health Pulse.  
3. **OpenAI GPT-5.1 or gpt-5.1-mini** → full conversational chat.  
4. Use in-memory or Redis caching for 30-min TTL.

---

# 4. Functional Requirements (FRD)

## 4.1 Dashboard Layout
Components:
- Header  
- Wealth Card  
- Health Card  
- AI Chat Box  
- Footer  

Must be mobile-first responsive.

---

## 4.2 Wealth Card – Functional Flow

### Trigger:
User visits Dashboard.

### Step 1 – Cache Check
Check `WEALTH_BRIEF_CACHE` (TTL 1800s).  
If hit → serve immediately.

### Step 2 – Data Fetch (Cache Miss)
1. **Perplexity Sonar Call**  
   - Model: `sonar`  
   - Query: U.S. equity indices, daily drivers, market tone  
   - Search Context: low  
   - Latency target: 0.5–1.2 seconds  

2. **OpenAI Rewrite**  
   - Model: `gpt-4o-mini`  
   - Convert raw Sonar text → concise UpliftPal Market Pulse  
   - Must stay factual without hallucinating numbers  

3. Cache result.

### Output Example:
“Tech stocks are giving the market a lift today as strong AI earnings spark fresh investor optimism. If you hold broad ETFs or long-term tech positions, you may see a bump from this shift in sentiment.”

---

## 4.3 Health Card – Functional Flow

### Trigger:
User visits Dashboard.

### Cache Check:
Check `HEALTH_BRIEF_CACHE` (30 min).

### If Cache Miss:
1. Direct OpenAI call  
   - Model: `gpt-4o-mini`  
   - Prompt for trending wellness insight + action step  

2. Cache output.

### Output Example:
“Cold-finish showers are trending for boosting energy and mood. End your next shower with a 20-second cold rinse to feel sharper during the day.”

---

## 4.4 Chat Box – Functional Flow

### Trigger:
User sends message.

### Step 1 – Intent Classification
Lightweight routing based on message text:

- Contains **“today”, “now”, premarket, after hours”, tickers (NVDA, SPY, QQQ)…** → Market Query  
- Contains **sleep, workout, magnesium, fasting…** → Health Query  
- Else → General Chat

### Step 2 – Handling Market Queries
1. Call **Perplexity Sonar** for real-time context  
2. Combine user message + Sonar context → feed into **OpenAI GPT-5.1**  
3. Respond conversationally, beginner-friendly, safe.

### Step 3 – Handling Health Queries
Direct GPT-5.1 response.

### Step 4 – General Chat
Direct GPT-5.1 response.

### Model Architecture
- **Primary Chat Model:** GPT-5.1  
- **Budget Mode:** GPT-5.1-mini  
- **Fallback:** GPT-4o-mini

---

# 5. Future Enhancements / Roadmap

## Phase 2 – Real Market Data
- Integrate **Polygon.io**, **Alpaca**, or **dxFeed**  
- Use actual:  
  - index % change  
  - sector performance  
  - top movers  
  - real-time news sentiment  
- Improve Market Pulse factual accuracy

## Phase 3 – Personalized Wealth & Health
- Tailor insights based on user portfolio (optional).  
- Tailor health insights to user’s goals (fat loss, muscle gain, sleep).  

## Phase 4 – Daily Briefing Mode
- Push notifications  
- Morning prep (market + wellness)  
- Evening reset (recovery tips)

## Phase 5 – Agent Mode
- Autonomous scanning of markets  
- Anomaly alerts  
- Health consistency coaching  
- Multi-agent framework

---

# 6. Acceptance Criteria
- Dashboard loads under 300ms with cached entries.  
- Market Pulse & Health Pulse update at most every 30 minutes.  
- Chat responds <1.5 seconds average.  
- All outputs beginner friendly.  
- No explicit prices unless market data vendors integrated.  
- No medical or financial advice.

---

# 7. Dependencies
- OpenAI API Keys  
- Perplexity API Key  
- Flask Backend + Cache  
- Future vendor API keys (Polygon/Alpaca/dxFeed)

---

# 8. Version
**v1.0 – Initial BRD + FRD for Dashboard Page**
