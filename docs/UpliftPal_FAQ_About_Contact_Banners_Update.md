# UpliftPal FAQ, About & Contact, and Banner Updates (Codex-Ready)
_Last updated: 2025-12-27_

This document defines **exact copy and behavior updates** for:
- FAQ page
- About & Contact page (combined)
- Dashboard and global banners

Goal:  
Align all secondary surfaces with the **calm, confident, Apple-level homepage**, so new users feel supported without ever feeling lost, sold to, or overwhelmed.

This file is **prescriptive**. Codex should implement it verbatim unless a technical constraint prevents doing so.

---

## Global tone rules (non-negotiable)

1. Calm, human, confident — never urgent
2. No hype, no feature selling
3. Assume the user is capable
4. Help should feel **ambient**, not corrective
5. Nothing should sound more excited than the homepage

If copy feels like “support documentation,” simplify it.

---

## 1️⃣ FAQ PAGE (Beginner-first, universal)

### Purpose of FAQ
- Reduce anxiety
- Answer “Is this for me?”
- Remove intimidation
- NOT to explain every feature

### Structure rules
- Max **6 questions**
- No jargon
- No long paragraphs
- No screenshots or diagrams
- Plain text, generous spacing

---

### ✅ Final FAQ Copy (Drop-in)

**Q: Is UpliftPal only for traders or finance experts?**  
A: No. UpliftPal is designed to meet you where you are — whether you’re just starting out or already experienced. The guidance adapts to you.

---

**Q: Do I need a finance or fitness background?**  
A: No. Everything is explained in plain English and guided step by step. No prior knowledge required.

---

**Q: What does Pal actually do?**  
A: Pal helps you make clearer daily decisions — financially and physically — and keeps things simple when life gets busy.

---

**Q: How does personalization work?**  
A: UpliftPal adapts based on your goals and experience. You can update your preferences anytime.

---

**Q: What are Fitness Socials?**  
A: Fitness Socials are optional, structured events and accountability sessions — in person or virtual. They are events, not a social feed.

---

**Q: Can I change plans or stop anytime?**  
A: Yes. You’re always in control.

---

### Acceptance criteria (FAQ)
- A new user can read the full FAQ in under 2 minutes
- No question introduces new complexity
- Tone matches homepage (calm, confident)

---

## 2️⃣ ABOUT & CONTACT PAGE (Combined)

### Purpose
Explain **why UpliftPal exists** and make it easy to reach a human — without credential-dumping or marketing language.

---

### ✅ About Section (Final Copy)

**Header**
> About UpliftPal

**Body**
> UpliftPal is an adaptive AI companion designed to help people make better daily decisions — financially and physically.

> It was created by people who’ve lived in high-pressure markets and performance environments, and wanted something calmer, clearer, and more human.

> UpliftPal meets you where you are — and evolves as you do.

Notes:
- Do not list credentials here
- Do not mention engines, awards, or advanced systems
- Team/advisors remain on the dedicated Team page

---

### ✅ Contact Section (Final Copy)

**Header**
> Contact

**Body**
> Have a question or need help?  
> We read every message.

Optional secondary line (smaller text):
> Pal can answer most things instantly — and we’re here if you need a human.

Notes:
- No ticket numbers
- No SLAs
- No “support desk” language

---

## 3️⃣ DASHBOARD + GLOBAL BANNERS

### Banner philosophy
Banners should feel like a **gentle nudge**, not an alert.

Never assume confusion.

---

### ❌ Current banner (to remove)
> “Need Help? FAQ is top right, and Pal Chat is at the bottom”

---

### ✅ Replacement banner (Primary)

**Banner text**
> New here? Pal is always available — ask anything, anytime.

**Optional subtext (smaller)**
> FAQs are in the menu if you ever need them.

---

### Ultra-minimal alternative (if you want less UI)
> Pal’s here if you need anything.

---

### Standard banner rewrites (examples)

**Instead of**
> Upgrade to unlock features

**Use**
> Want deeper insights? You can upgrade anytime.

---

**Instead of**
> Complete your profile

**Use**
> Answer a few questions to personalize your experience.

---

**Instead of**
> Error processing request

**Use**
> Something didn’t load — try again in a moment.

---

### Acceptance criteria (banners)
- No banner sounds urgent
- No banner implies user confusion
- One sentence max (two only if necessary)
- Matches the calm tone of Pal itself

---

## 4️⃣ Consistency checklist (final)

Before shipping, verify:
- FAQ, About, Contact, and banners all feel quieter than the homepage
- No surface uses more hype than another
- “Help” never feels like “support escalation”
- Pal is positioned as a companion, not a help desk

If a line feels slightly salesy or instructional:
> **Remove it.**

---

## Final note to Codex

These updates are about **confidence by design**.

The product already works.  
The copy should make users feel like they belong here — immediately.

---

## FAQ strategy update — Keep guidance, change *where and how*

### Short answer (expert recommendation)
**Yes, keep the “How do I use this?” guidance — but remove it from the main FAQ.**

Here’s why:
- Your current FAQ is doing *two jobs*:
  1. Emotional reassurance (“Is this for me?”)
  2. Product onboarding (“How do I use Dashboard / Wealth / Health?”)
- Mixing these weakens both.
- Apple-level products **separate reassurance from instruction**.

The fix is not deletion — it’s **repositioning**.

---

## New structure (recommended)

### 1️⃣ Public FAQ (pre-login + general)
**Purpose:** Reduce anxiety, invite sign-up  
**Audience:** Prospective + brand-new users  
**Tone:** Calm, high-level, reassuring  

👉 This is the **6-question FAQ** already defined earlier in this document.  
It stays **short, human, and non-technical**.

This FAQ:
- Lives on the public site
- Is linked from header/footer
- Is what the “FAQ” link points to for logged-out users

---

### 2️⃣ In-app “How to use UpliftPal” (new section)
**Purpose:** Help users succeed once they’re inside  
**Audience:** Logged-in users  
**Tone:** Friendly, practical, confidence-building  

Rename this section to avoid “support” energy:
- ❌ “FAQ”
- ❌ “Help”
- ✅ **“Getting Started”**
- ✅ **“Using UpliftPal”**
- ✅ **“Quick Guide”**

This is where your **existing page-by-page explanations belong**.

---

## Updated in-app guidance copy (drop-in)

### Section header
> Getting started

Optional subtext:
> A quick guide to help you feel at home.

---

### What is the Dashboard?
> The Dashboard gives you a daily snapshot of what matters most — Wealth, Health, and Pal — all in one place.

> Start here each day for clarity and context.

---

### What is the Wealth page?
> The Wealth page adapts to your experience and goals.  
> If you’re starting out, it focuses on long-term foundations.  
> If you’re more active, it surfaces real-time market context.

> You can explore at your own pace — nothing is required.

---

### What is the Health page?
> The Health page supports your mind and body with personalized insights designed for busy schedules.

> You’ll find guidance, projections, and optional Fitness Socials to help you stay consistent.

---

### How do I use Pal?
> Pal is always available at the bottom of the screen.

> Ask questions, explore ideas, or get clarity anytime — there’s no right or wrong way to use it.

---

### Can I change things later?
> Yes. You can update your preferences and experience anytime as your goals evolve.

---

## Navigation changes (important)

### Header / Menu
- Rename “FAQ” (logged-in) → **“Getting Started”**
- Keep “FAQ” (logged-out) → reassurance FAQ

### Dashboard banner update (reconfirm)
Replace:
> “Need Help? FAQ is top right, and Pal Chat is at the bottom”

With:
> New here? Pal’s always available — ask anything, anytime.

Optional secondary link:
> Quick guide

(Quick guide opens the in-app “Getting Started” section.)

---

## Acceptance criteria (FAQ + guidance)

- Public FAQ can be read in under 2 minutes
- In-app guide feels welcoming, not instructional
- No surface feels like “support documentation”
- Users are never told they *should* do something
- Guidance is discoverable, not forced

---

## Final expert rationale

Removing usage guidance entirely would hurt beginners.  
Keeping it in the public FAQ hurts trust and elegance.

This split gives you:
- A **clean, Apple-like public face**
- A **helpful, human onboarding experience**
- Zero loss of functionality
- Better daily adoption

This is exactly how premium products scale clarity.

