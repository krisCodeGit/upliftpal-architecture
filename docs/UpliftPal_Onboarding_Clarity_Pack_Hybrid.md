# UpliftPal Onboarding Clarity Pack — Hybrid Model
_Guide‑First → Pal‑Secondary_
_Last updated: 2025-12-27_

This document **replaces** the previous onboarding assumptions.
It defines a **hybrid onboarding model** that balances:
- Structured orientation (guide)
- Open-ended exploration (Pal)

Goal:
Help new users feel **oriented, confident, and eager to return**, without forcing chat interaction or tutorials.

---

## Core onboarding principle (non-negotiable)

> **Orientation should be structured. Exploration should be optional.**

- Guides provide *orientation*
- Pal provides *depth, reassurance, and exploration*
- Pal is never removed — just not relied on alone during Day 0/1

---

# 1️⃣ Onboarding hierarchy (time-based)

### Day 0–1 (first impressions)
**Primary:** First Look guide  
**Secondary:** Pal (visible, optional)

### Day 2–3
**Primary:** Pal  
**Secondary:** Quick Guide (discoverable)

### Day 7+
**Primary:** Pal  
**Guide:** Rarely needed

---

# 2️⃣ “First Look” Guide (NEW)

### Naming (intentional)
Use one of:
- **First Look** (recommended)
- Quick Start

Avoid:
- Tutorial
- Setup
- Onboarding

---

## First Look trigger (initial experience)

On first successful login only:

- Show **one subtle overlay or card**
- Do NOT block the UI
- Do NOT darken the entire screen heavily
- Allow instant dismissal

---

## First Look overlay — exact copy (drop‑in)

**Title**
> Welcome to UpliftPal

**Body**
> Here’s a quick look around — or you can explore on your own.

**Primary CTA**
> Take a 60‑second tour

**Secondary CTA**
> Explore freely

Notes:
- No countdown
- No pressure language
- Secondary CTA must be equally visible

---

## 60‑second tour — structure & copy

This is **not** a walkthrough of every feature.

### Step 1 — Dashboard
**Copy**
> This is your daily snapshot — Wealth, Health, and Pal in one place.

---

### Step 2 — Wealth
**Copy**
> Wealth guidance adapts as you go — whether you’re just starting out or already active.

---

### Step 3 — Health
**Copy**
> Health insights are designed to fit real life, not disrupt it.

---

### Step 4 — Pal
**Copy**
> Pal is always available if you want to ask questions or explore further.

**Close CTA**
> Start exploring

No actions required. No data entry.

---

# 3️⃣ Empty states (UPDATED — hybrid model)

### Rule
- First-time users: Guide first
- Returning users: Pal first

---

## Dashboard — first visit

**Primary**
> Welcome. This is your daily snapshot.

**Secondary**
> A quick look can help you get oriented.

**Primary CTA**
> First Look

**Secondary**
> Ask Pal

---

## Dashboard — returning user

**Primary**
> Your daily snapshot

**Secondary**
> Ask Pal anytime for clarity or ideas.

**Primary CTA**
> Ask Pal

---

## Wealth page — first visit

**Primary**
> Wealth, without the noise.

**Secondary**
> Start with a quick overview, or explore freely.

**CTAs**
- First Look
- Ask Pal

---

## Health page — first visit

**Primary**
> Health that fits real life.

**Secondary**
> A short overview can help you get oriented.

**CTAs**
- First Look
- Ask Pal

---

## Fitness Socials — no events

**Primary**
> Nothing scheduled right now.

**Secondary**
> Check back soon, or explore how Socials work.

**CTAs**
- First Look
- Ask Pal

---

# 4️⃣ Navigation updates (refined)

### Logged‑in navigation

Add **Getting Started** (or **First Look**) under:
- Profile menu (preferred)
- Help icon menu

Do NOT:
- Make it a main tab
- Surface it before Dashboard

---

### Logged‑out navigation
- Keep **FAQ** only (reassurance, no how‑to)

---

# 5️⃣ Banner update (hybrid)

### First session banner
> New here? A quick first look can help you get oriented.

CTA:
- First Look

---

### Returning session banner
> Pal’s here whenever you want to explore or go deeper.

No banner after Day 3 unless triggered by inactivity.

---

# 6️⃣ Trigger logic (implementation guidance)

### First Look display conditions
Show First Look overlay when **all** are true:
- First successful login
- `user.has_seen_first_look == false`

Persist:
- `has_seen_first_look = true` once dismissed or completed

---

### Re-surface logic (gentle)
Re-offer First Look if:
- User has not visited Wealth or Health after 24 hours
- OR user has < 2 page interactions in first 48 hours

Trigger via:
- Soft banner
- Empty-state CTA
Never auto-launch again.

---

### Disable logic
Do NOT show First Look again if:
- User completes the tour
- User explicitly clicks “Explore freely”

Respect user intent.

---

# 7️⃣ Acceptance criteria (strict)

Before shipping:
- No onboarding step blocks exploration
- Users never have to type to proceed
- Pal is visible but optional on Day 1
- Guide feels premium, not instructional
- User can fully understand the app in under 60 seconds

---

## Final note to Codex

This hybrid model removes anxiety **and** preserves flexibility.

Guide first.
Pal second.
Confidence always.
