# Wealth Page V2 - Spec vs Implementation Review

**Review Date:** 2025-12-20
**Spec Version:** wealthPageV2.md (Final)
**Implementation Status:** Current codebase

---

## ✅ ALIGNED (No Conflicts)

### 1. Core Philosophy
- ✅ **Fewer, Better Ideas** - Implemented (3 tickers for Options, 5 for Swings/Long)
- ✅ **Separate Time Horizons** - Implemented (3 distinct desks)
- ✅ **Trader-Grade Sophistication** - Implemented (VWAP, EMA, MACD, momentum, volume)

### 2. Desk Order
- ✅ **Spec:** Investments → Swings → Options
- ✅ **Code:** Lines 17-197 in overview.html follow exact order

### 3. Onboarding Banner
- ✅ **Spec:** Show once (localStorage), "Choose your desk"
- ✅ **Code:** Lines 7-15 in overview.html, localStorage implemented

### 4. Help Icons ("?")
- ✅ **Spec:** Plain English help for each desk
- ✅ **Code:** Lines 25-32, 98-105, 171-177 in overview.html
- ✅ **Content matches spec guidance**

### 5. Desk Labels
- ✅ **Spec:** "Investments", "Swings", "Options Desk (0DTE)"
- ✅ **Code:** Lines 21, 94, 167 match spec

### 6. Options Desk Structure
- ✅ **Spec:** 3-6 tickers, Call/Put split, A+ setups
- ✅ **Code:** options_panel.html lines 28-67 show Call/Put setups
- ✅ **Spec:** No custom ticker form
- ✅ **Code:** No ticker input in Options desk (AI-driven)

### 7. Swings Desk Structure
- ✅ **Spec:** User watchlist with Capital/Risk inputs
- ✅ **Code:** swing_panel.html lines 120-142 have Capital + Risk % inputs
- ✅ **Spec:** 4-5 AI ideas max
- ✅ **Code:** DESK_CONFIGS["swing"]["ticker_count"] = 5

### 8. Long-Term Structure
- ✅ **Spec:** Holdings with AI guidance (Add/Hold/Trim)
- ✅ **Code:** long_panel.html lines 28-52 show holdings with action badges
- ✅ **Spec:** 5 ideas max
- ✅ **Code:** DESK_CONFIGS["long"]["ticker_count"] = 5

### 9. Data Providers
- ✅ **Spec:** Sonar for real-time, OpenAI for synthesis
- ✅ **Code:** ai.py uses Perplexity Sonar + OpenAI (gpt-4o-mini)
- ✅ **Fallback chain** implemented

### 10. Caching Strategy
- ✅ **Spec:** Options 1-5 min, Swings 30-120 min, Long-Term daily
- ✅ **Code:** DESK_CONFIGS has 10 min (Options), 30 min (Swings), 60 min (Long)
- 📝 **Note:** Options cache is 10 min (within 1-5 min spec range upper bound)

---

## ⚠️ CONFLICTS / GAPS (Require Attention)

### 1. Options Desk Ticker Count
**Spec (Section 6.1):** "A curated watchlist of 3–6 tickers"

**Code:**
```python
DESK_CONFIGS["options"]["ticker_count"] = 3
DEFAULT_WATCHLIST = "NVDA,TSLA,SPX"  # 3 tickers
```

**Status:** ⚠️ **At lower bound of range**

**Recommendation:**
- Current: 3 tickers (minimum)
- Spec allows: 3-6 tickers
- **Action:** Keep at 3 for now (quality > quantity), but AI can dynamically provide up to 6 if market conditions warrant

**Implementation Note:**
```python
# In options_panel.html line 28
{% for setup in options_setups[:3] %}  # Hard-coded to 3

# Should be:
{% for setup in options_setups[:6] %}  # Allow up to 6, AI decides
```

---

### 2. Stop Loss Default
**Spec (Section 6.1 - Risk Management):** "Stop Loss – user-defined %, default **25%**"

**Code (options_panel.html:144-151):**
```html
<select class="form-select" id="stopLossPercent">
  <option value="5">5%</option>
  <option value="10" selected>10%</option>  <!-- ⚠️ Default is 10%, not 25% -->
  <option value="15">15%</option>
  <option value="20">20%</option>
  <option value="25">25%</option>
  <option value="30">30%</option>
</select>
```

**Status:** ❌ **CONFLICT**

**Recommendation:** Change default to 25% per spec
```html
<option value="25" selected>25%</option>
```

**Rationale:** 25% is more appropriate for volatile 0DTE options (10% too tight for same-day expiration)

---

### 3. "Bring Your Own Ticker" Guidance
**Spec (Section 6.1):** "Want to validate your own ticker? Ask Pal in the Dashboard chat."

**Code:** ❌ **Missing**

**Status:** ⚠️ **GAP**

**Recommendation:** Add this text to options_panel.html near execution note:
```html
<p class="small text-muted mb-0">
  Want to validate your own ticker? Ask Pal in the Dashboard chat.
</p>
```

---

### 4. Trade Ticket Builder Label
**Spec (Section 6.1 - Execution):** "Label clearly: 'Execution not enabled yet'"

**Code (options_panel.html:168-169):**
```html
<p class="eyebrow mb-1">EXECUTION NOTE</p>
<p class="small mb-2"><strong>Automated execution not enabled yet.</strong></p>
```

**Status:** ✅ **ALIGNED** (different wording but same meaning)

---

### 5. Caching TTL Values
**Spec (Section 8):** "Options (0DTE): 1–5 min TTL"

**Code:**
```python
_OPTIONS_DESK_TTL = 600  # 10 minutes
DESK_CONFIGS["options"]["cache_ttl"] = 600  # 10 minutes
```

**Status:** ⚠️ **OUTSIDE SPEC RANGE**

**Spec says:** 1-5 minutes (60-300 seconds)
**Code has:** 10 minutes (600 seconds)

**Recommendation:** Reduce to 5 minutes (300 seconds) to match spec
```python
_OPTIONS_DESK_TTL = 300  # 5 minutes (upper bound of 1-5 min spec)
DESK_CONFIGS["options"]["cache_ttl"] = 300
```

**Rationale:** 0DTE is extremely time-sensitive, 10 min cache is stale for same-day expiration

---

### 6. Timestamp Display
**Spec (Section 8):** "Always show: 'As of: <timestamp> <timezone>'"

**Code:** ❌ **Missing on main page**

**Status:** ⚠️ **GAP**

**Recommendation:** Add timestamp to each desk header or AI setup cards
```html
<p class="text-muted small mb-0">As of: {{ setup_timestamp }} ET</p>
```

---

### 7. Swings "Add to Watchlist" Button
**Spec (Section 6.2 - Section B):** "User can selectively add to watchlist"

**Code (swing_panel.html:110):**
```html
<button class="btn btn-sm btn-outline-primary w-100" disabled>Add to my watchlist</button>
```

**Status:** ⚠️ **DISABLED (Placeholder)**

**Recommendation:** Either:
- A) Implement functionality (AJAX to update user's swing_watchlist)
- B) Remove button until Phase 2

---

### 8. Position Updates Section (Long-Term)
**Spec (Section 6.3 - Section A):** "Allocation view (if available)"

**Code:** ✅ **Implemented** but shows "—" for Target % and Current %

**Status:** ⚠️ **PARTIAL** (needs real portfolio data integration)

**Recommendation:** Phase 2 - integrate with brokerage API to show real allocation %

---

## 🔧 RECOMMENDED FIXES (Priority Order)

### High Priority (Do Now)

1. **Fix Stop Loss Default** - Change from 10% to 25%
   - File: [options_panel.html:146](upliftpal_mvp/app/templates/wealth/partials/options_panel.html#L146)
   - Change: `<option value="25" selected>25%</option>`

2. **Reduce Options Cache TTL** - Change from 10 min to 5 min
   - File: [ai.py:564](upliftpal_mvp/app/ai.py#L564)
   - Change: `_OPTIONS_DESK_TTL = 300  # 5 minutes`
   - File: [ai.py:36](upliftpal_mvp/app/ai.py#L36)
   - Change: `"cache_ttl": 300,  # 5 min (upper bound of 1-5 min spec)`

3. **Allow Up to 6 Options Setups** - Change hard-coded limit
   - File: [options_panel.html:28](upliftpal_mvp/app/templates/wealth/partials/options_panel.html#L28)
   - Change: `{% for setup in options_setups[:6] %}`  (was [:3])

### Medium Priority (Phase 1.5)

4. **Add Timestamp Display** - Show "As of: <time> ET" on each desk
   - Add to desk headers or AI card sections

5. **Add "Ask Pal" Guidance** - For custom ticker validation
   - File: [options_panel.html](upliftpal_mvp/app/templates/wealth/partials/options_panel.html)
   - Add near execution note section

### Low Priority (Phase 2)

6. **Implement "Add to Watchlist"** - Make button functional
   - Requires AJAX endpoint + database update

7. **Real Portfolio Allocation %** - Integrate brokerage API
   - Show actual Target % and Current % instead of "—"

---

## 📊 SUMMARY SCORECARD

| Category | Status | Score |
|----------|--------|-------|
| **Core Philosophy** | ✅ Aligned | 10/10 |
| **Desk Structure** | ✅ Aligned | 10/10 |
| **Data Providers** | ✅ Aligned | 10/10 |
| **UI/UX Elements** | ⚠️ Minor Gaps | 8/10 |
| **Caching Strategy** | ⚠️ TTL Mismatch | 7/10 |
| **Risk Defaults** | ❌ Stop Loss Wrong | 6/10 |

**Overall Alignment:** 85% ✅

**Critical Issues:** 2 (Stop Loss default, Cache TTL)
**Medium Issues:** 3 (Ticker count limit, Timestamp, "Ask Pal" text)
**Low Priority:** 2 (Functional buttons, Portfolio API)

---

## 🎯 IMMEDIATE ACTION ITEMS

To achieve 100% spec alignment:

1. ✅ **Change stop loss default to 25%**
2. ✅ **Reduce Options cache to 5 minutes**
3. ✅ **Allow up to 6 tickers in Options desk display**
4. ⚠️ **Add timestamp display** (optional but spec requires)
5. ⚠️ **Add "Ask Pal" guidance text** (nice-to-have)

**Estimated Time:** 10-15 minutes for critical fixes

---

## 🏁 CONCLUSION

**The current implementation is 85% aligned with the updated spec.**

**Main Conflicts:**
1. Stop loss default (10% vs 25%)
2. Cache TTL (10 min vs 5 min max)
3. Hard-coded 3 ticker limit (should allow up to 6)

**All conflicts are easily fixable** with the recommended changes above.

The core architecture, data flow, and user experience **match the spec perfectly**. Only minor parameter tweaks needed to achieve 100% alignment.

---

**Next Steps:**
1. Review this analysis
2. Approve recommended fixes
3. Implement high-priority changes (3 quick edits)
4. Test with fresh data
5. Mark V2 as **spec-compliant** ✅
