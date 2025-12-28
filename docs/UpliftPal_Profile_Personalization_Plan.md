# UpliftPal Profile Personalization Implementation Plan
_Last updated: 2025-12-27 (America/New_York)_

## Goal
Add **two user guidance profiles** that reshape UpliftPal’s Wealth experience while keeping the app fast, clean, and “best in class”:

- **Foundation Builder** (beginner / no finance background)
- **Market Operator** (intermediate → advanced)

Health remains broadly accessible today, but we’ll **personalize it lightly** using existing preference fields (goal + fitness level) so it feels “for me” without adding complexity.

This plan is written so Codex (and optionally Claude) can execute it in small PR-sized steps.

---

## Current codebase touchpoints (from uploaded repo)
Key locations identified:
- `app/models.py` → `Preference` model (stores watchlists + health settings)
- `app/blueprints/auth/routes.py` → creates `Preference(...)` on register
- `app/__init__.py` → `/dashboard/cards` endpoints call `daily_wealth_brief()` / `daily_health_brief()`
- `app/ai.py` → `daily_wealth_brief()` and `daily_health_brief()` generate dashboard card JSON (currently not user-specific)
- `app/templates/dashboard.html` + `app/static/js/main.js` → dashboard rendering + fetches

---

## Product decisions (make these defaults)
### Wealth profile naming
Use identity-based labels (safer than “Beginner/Advanced”):
- `foundation` → **Foundation Builder**
- `operator` → **Market Operator**

### Where users choose
1) **During onboarding** immediately after registration (best)
2) Also add **Settings** page control to change later (must-have)

### How it affects the app
**Foundation Builder**
- Dashboard Wealth card: calm “Wealth Snapshot” + plain English + next step
- Wealth page: hide Swing/Options desks; show beginner Investment desk + Foundations
- Home page (pre-login): beginner-friendly messaging, expandable “Advanced” sections

**Market Operator**
- Keep current experience (no regression)

---

## Phase 0 — Branch & safety rails (small, fast PR)
### Tasks
1. Create feature flag:
   - `UPLIFTPAL_WEALTH_PROFILE_ENABLED=true`
2. Add a lightweight audit log event for profile changes:
   - Action: `user.profile.updated`
   - Details: `{ "wealth_profile": "foundation" | "operator" }`

### Acceptance criteria
- Flag can disable the entire feature
- Profile changes recorded in `audit_events`

---

## Phase 1 — Data model changes (Preference)
### Schema change
Add field to `Preference`:
- `wealth_profile` (string, default `"operator"`)

**File:** `app/models.py`
```py
class Preference(db.Model):
    ...
    wealth_profile = db.Column(db.String(32), default="operator")
```

### Migration approach
If you use SQLite without migrations:
- Add column via manual `ALTER TABLE` on startup (simple fallback), OR
- Introduce Alembic (cleaner) if you’re ready

**Recommended (low friction):**
- If `instance/` already holds SQLite DB, implement a one-time `ALTER TABLE` check at app startup.

### Update register flow
**File:** `app/blueprints/auth/routes.py`
- When creating `Preference(user_id=u.id)` set `wealth_profile` from the onboarding form (in Phase 2)
- For now: keep default `"operator"`

### Acceptance criteria
- New users get `wealth_profile="operator"` by default
- Existing DBs upgrade safely (no crash)

---

## Phase 2 — Onboarding UI to choose profile (post-register)
### UX
After account creation + email verification (or immediately after register if you prefer):
- show `/onboarding/profile` page with two big cards:
  - Foundation Builder
  - Market Operator

### Routes
Create a small blueprint or simple routes (suggest: `app/blueprints/auth/routes.py`):
- `GET /onboarding/profile` → render template
- `POST /onboarding/profile` → persist to `current_user.preferences.wealth_profile`

### Templates
Add:
- `app/templates/onboarding/profile.html`

### Client behavior
After saving profile, redirect user to `/dashboard`

### Acceptance criteria
- Users must pick one (default can be pre-selected)
- Stored in DB and visible in `current_user.preferences.wealth_profile`

---

## Phase 3 — Personalize Dashboard Wealth card by profile
### Problem today
`daily_wealth_brief()` is **global** and not user-specific.
It is called from:
- `GET /dashboard/cards`
- `GET /dashboard/cards/wealth`

### Solution
Make wealth brief generation accept a *context object*:
- profile
- tickers (from preferences)
- a cache key suffix

#### Step A — plumb user context into dashboard route
**File:** `app/__init__.py`
In `/dashboard/cards`:
- read `prefs = current_user.preferences`
- pass `wealth_profile=prefs.wealth_profile`
- pass tickers/watchlists when needed

#### Step B — update AI function signatures
**File:** `app/ai.py`
- Update wealth generator to accept:
  - `wealth_profile: str`
  - `tickers: str`
  - `source: str | None`

Example:
```py
def daily_wealth_brief(wealth_profile: str, tickers: str, source: str | None=None) -> dict:
    ...
    cache_key = f"wealth_brief:{wealth_profile}:{tickers}"
```

**Important:** cache must be **per profile + tickers**, otherwise beginners might see operator content.

### Prompting (high-level)
Add 2 prompt styles:

**Foundation Builder prompt rules**
- Plain English only
- Define any unavoidable term in 1 line
- Format:
  - `headline`
  - `what_happened` (1–2 sentences)
  - `why_it_matters` (1 sentence)
  - `today_step` (1 action)
  - `learn` (1 micro concept)
- Avoid tickers unless user explicitly added them (even then: explain them)

**Market Operator prompt rules**
- Keep current schema/approach
- Continue tickers/levels

### Acceptance criteria
- Foundation profile produces beginner-safe content (no jargon, no options)
- Operator profile continues current experience unchanged
- Cache keys separated

---

## Phase 4 — Personalize Wealth page navigation (hide advanced desks for Foundation)
### Implementation approach
At render time:
- if `wealth_profile == "foundation"`:
  - hide Swing & Options sections in templates/nav
  - show beginner Investment/Foundations desk instead

### Files
- Wealth page templates under `app/templates/wealth/...` (exact files vary; search for “Options”, “Swings”, “desk”)
- Possibly `app/blueprints/wealth/routes.py` for routing/labels

### Acceptance criteria
- Foundation users cannot see Swing/Options UI
- Operator users see everything as today
- No broken links (if someone hits an old URL directly, redirect them to Investment desk with a friendly message)

---

## Phase 5 — Health personalization (lightweight, high ROI)
Health is already broadly accessible, but today it’s **generic**. You already store:
- `health_goal`
- `fitness_level`
- `target_weight`
- `projection_weeks`
- `gender`

### Changes
#### Step A — plumb health prefs into `daily_health_brief()`
**Files:** `app/__init__.py`, `app/ai.py`

Update signature:
```py
def daily_health_brief(health_goal: str, fitness_level: str, source: str | None=None) -> dict:
```

#### Step B — prompt tweaks
Inject 1–2 lines:
- “User goal: recomp / fat loss / strength”
- “Fitness level: beginner / intermediate / advanced”
Then:
- For beginners: simpler micro-actions, lower volume, safer defaults
- For advanced: more precise cues, higher intensity options, more nuanced recovery

### Caching
Cache key should include goal + level:
- `health_brief:{goal}:{level}`

### Acceptance criteria
- Health card feels tailored (goal-specific) without changing UI layout
- No increase in latency beyond +0.3–0.6s vs baseline (target)

---

## Phase 6 — Pre-login homepage: beginner-first with expandable advanced
### Goal
Convert more beginners by making them feel safe, while still signaling power for operators.

### Implementation
**Template:** `app/templates/index.html`

Add:
1. Hero copy: “Build Wealth. Build Health. One calm AI companion.”
2. Two expandable sections:
   - “New to investing?” (default expanded)
   - “Active in markets?” (collapsed by default)
3. Simple “How it works” steps (3 bullets)

### Acceptance criteria
- Page is scannable, minimal, and doesn’t look like a trading tool
- Advanced content still accessible (accordion/expand)

---

## Phase 7 — Settings page to switch profile
### Why
Users evolve. The product should evolve with them.

### Implementation
Add Settings route + template (minimal):
- `GET /settings` render
- `POST /settings/wealth-profile` update

Store to `Preference.wealth_profile` and create `AuditEvent`.

### Acceptance criteria
- Switch takes effect immediately
- Dashboard Wealth card updates accordingly
- Audit event stored

---

## Quality, testing, and observability
### Unit-ish tests (fast)
- Preference default includes `wealth_profile="operator"`
- Switching profile persists and is reflected on subsequent requests

### Integration tests (manual checklist)
1. New user registers → chooses Foundation → dashboard Wealth is beginner-friendly
2. Switch to Operator → dashboard Wealth flips to advanced
3. Foundation Wealth page hides Swing/Options
4. Operator Wealth page unchanged
5. Health card changes when `health_goal` or `fitness_level` changes

### Logging
Add AI logs tagged with:
- `wealth_profile`
- `tickers`
- cache hit/miss
- duration_ms

---

## Rollout plan (safe)
1. Deploy behind `UPLIFTPAL_WEALTH_PROFILE_ENABLED`
2. Enable for your test account first
3. Enable for 10% of new users
4. Enable for all users

---

## Suggested Codex / Claude work split
### Best for Codex
- Flask routes, templates, JS wiring, model changes, caching keys, feature flags

### Best for Claude (optional)
- Drafting the *exact prompt text* for:
  - Foundation Wealth brief schema + examples
  - Operator brief (keep current, but refine)
  - Health personalization prompt insertions
- Writing beginner-first homepage copy variants

(But you can also keep it all in Codex; this is optional.)

---

## Concrete task list (PR-sized)
**PR 1:** Add `wealth_profile` column + safe DB upgrade path  
**PR 2:** Onboarding profile picker UI + persistence + audit event  
**PR 3:** Dashboard wealth brief personalized + cache key changes  
**PR 4:** Wealth page hides advanced desks for Foundation  
**PR 5:** Health brief personalization (goal + level) + cache key changes  
**PR 6:** Homepage beginner-first + advanced accordion sections  
**PR 7:** Settings page toggle for profile + audit

---

## “Definition of Done” (what you should expect)
- Beginners see **calm, plain-English wealth guidance** with next steps
- Operators see **current best-in-class market intelligence**
- Health feels more personal using existing preference fields
- Profile can be changed anytime
- Caching remains safe and correct per profile
- No regressions in current operator experience
