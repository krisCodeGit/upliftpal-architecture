# UpliftPal Health “Socials” via Events — Product + Implementation Plan (SQLite-friendly)
_Last updated: 2025-12-27 (America/New_York)_

## Executive summary
Yes — you can absolutely market this as **Fitness Socials** while building it as **structured Events** under the hood.

That gives you the upside:
- community + belonging + retention
- “something to do this week” utility
- shareable moments (without becoming a social network)

…without the downside:
- spam/abuse
- moderation-heavy feeds
- “empty timeline” syndrome
- bloated database

**Key principle:** UpliftPal is not Instagram/TikTok/X.  
UpliftPal is the place that helps you **show up** (and stay consistent).

---

## Product framing
### Naming (user-facing)
Use “Socials” language to attract participation:
- **Fitness Socials**
- **Community Socials**
- **Meetups & Social Runs**
- **Lift + Coffee**
- **Walk & Talk**
- **Yoga in the Park**
- **Virtual Accountability Session**

### What it really is (system)
A **calendar-like Events system** with:
- structured event fields
- RSVP
- “Official” vs “Member-hosted”
- light discovery (near you, this week)
- simple safety controls

No comments. No DMs. No follower graphs (v1).

---

## V1 scope (what you ship)
### Must-haves
- Create event (Admin + gated paid users)
- Browse events (near me / this week)
- RSVP (Going / Interested / Cancel)
- Share event (copy link)
- Report event
- Admin moderation (approve/reject, cancel, delete)

### Nice-to-haves (still low-risk)
- Event “attendee count”
- Basic “who’s going” list (optional privacy: show first name + initial)
- Calendar add (ICS download)
- Reminders (email/push later)

### Explicitly out of scope (v1)
- Posts/feed
- comments/threads
- user-to-user DMs
- photo uploads by attendees
- likes/reactions beyond RSVP

This keeps moderation and platform risk very low.

---

## UX: make it feel like Socials (without a feed)
### Dashboard (Health card)
Rotate 1 lightweight module:
- “**Social this week:** Saturday Run + Coffee (NYC)”
- “**2 Fitness Socials near you**”
- “**Virtual accountability** today at 7:30 PM”

CTA:
- “See Socials”
- “RSVP”

### Health page
Add a tab:
- **Guidance**
- **Socials**

Default filters:
- “This week”
- “Near me”
- “Beginner-friendly” toggle

The experience is “community calendar,” not “scrolling.”

### Event detail page
- Title, time, place/map, description
- Host badge: Official / Member-hosted
- Safety note (brief)
- RSVP buttons
- Share link

---

## Roles & permissions
### Event creation
- **Admins:** can publish immediately as “Official”
- **Paid users:** can create “Member-hosted” events, but gated:
  - First event → `pending` approval
  - After 1–2 approved events → auto-publish
  - Rate limit (e.g., 2/week)
  - Account age threshold (e.g., 7 days) optional

### Moderation
- Admin can:
  - approve / reject
  - cancel
  - edit
  - soft-delete
- Users can:
  - report event (reason)

---

## Data model (SQLite-friendly)
### Table: `events`
Fields (suggested):
- `id` (pk)
- `creator_user_id` (fk → users)
- `is_official` (bool)
- `status` (enum: `published`, `pending`, `rejected`, `cancelled`)
- `title` (text)
- `starts_at` (datetime)
- `ends_at` (datetime, nullable)
- `type` (enum: `in_person`, `virtual`)
- `city` (text)
- `venue` (text, nullable)
- `lat`/`lng` (float, nullable)
- `category` (enum: `run`, `walk`, `lift`, `yoga`, `sports`, `recovery`, `other`)
- `level` (enum: `any`, `beginner`, `intermediate`, `advanced`)
- `capacity` (int, nullable)
- `description` (text, nullable)
- `external_url` (text, nullable)
- `cover_image_url` (text, nullable)
- `created_at`, `updated_at` (datetime)

**Indexes**
- `events(starts_at)`
- `events(city, starts_at)`
- `events(status, starts_at)`

### Table: `event_rsvps`
- `id` (pk)
- `event_id` (fk)
- `user_id` (fk)
- `status` (enum: `going`, `interested`, `cancelled`)
- `created_at`

**Indexes**
- `event_rsvps(event_id)`
- `event_rsvps(user_id)`
- Unique constraint: `(event_id, user_id)` to prevent duplicates

### Table: `event_reports` (optional but recommended)
- `id` (pk)
- `event_id`
- `reporter_user_id`
- `reason` (enum or text)
- `notes` (text, nullable)
- `created_at`
- `resolved_at` (nullable)
- `status` (`open`, `closed`)

---

## Media storage (don’t bloat SQLite)
**Rule:** do not store images/blobs in SQLite.

Options:
- Cloudflare R2 (best if you’re already on Cloudflare)
- S3
- Even local filesystem for MVP (then migrate)

Store only `cover_image_url`.

---

## Retention policy (keep DB small)
SQLite won’t “overload” if you prune.
Recommended:
- Keep all future events
- Keep past events **60 days**
- Delete RSVPs for deleted events

### Prune job (daily)
Pseudo:
- `DELETE FROM event_rsvps WHERE event_id IN (SELECT id FROM events WHERE starts_at < cutoff)`
- `DELETE FROM events WHERE starts_at < cutoff`

Optional:
- Keep “Official” event history longer (e.g., 180 days) for credibility

---

## Implementation plan (PR-sized)
### PR 1 — Models + migrations
- Add `Event`, `EventRSVP` (+ optional `EventReport`)
- Add indexes
- Add a safe DB migration path (Alembic or one-time ALTERs)

### PR 2 — Public browsing + event detail
- `GET /health/socials` (list)
- `GET /health/socials/<id>` (detail)
- Filters: city, week range, category, level

### PR 3 — RSVP
- `POST /api/events/<id>/rsvp` (going/interested/cancelled)
- Update counts + show state

### PR 4 — Creation flow + gating
- `GET/POST /health/socials/create`
- Paid user gating + first-event moderation
- Admin publish immediately

### PR 5 — Admin moderation
- Admin list: pending events
- Approve/reject/cancel/delete
- Audit log entry: `event.created`, `event.approved`, `event.rejected`, `event.cancelled`

### PR 6 — Dashboard integration
- Health card shows “Socials” module when there are events upcoming in user’s city

### PR 7 — Retention/prune job
- A daily job invoked via cron/systemd timer (EC2) or app startup guard
- Logs results

---

## Safety + trust copy (short and clean)
Add 2–3 lines on event detail:
- “Meet in public spaces. Trust your instincts.”
- “UpliftPal does not verify hosts. Report anything suspicious.”
- “For virtual events, never share sensitive personal info.”

This is lightweight but important.

---

## Metrics to validate value
Track:
- Events created (official vs member)
- RSVPs per event
- % of weekly active users who view Socials
- Retention lift for users who RSVP at least once

---

## Future upgrade path (only if needed)
If adoption is strong, you can later add:
- recurring events
- waitlists
- small group “circles”
- verified hosts
- Postgres migration (only when SQLite becomes a real bottleneck)

Until then, the structured-events approach is the most efficient way to get “social benefits” without becoming a social network.
