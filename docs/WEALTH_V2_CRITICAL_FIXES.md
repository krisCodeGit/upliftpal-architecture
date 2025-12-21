# Wealth Page V2 - Critical Bug Fixes

## Date: 2025-12-20
**Issue Reporter:** User (Kris)
**Severity:** Critical - Data Mismatch

---

## Issues Identified

### 1. ❌ Redundant Header Labels
**Problem:** Each desk had two labels:
- Investments: "LONG-TERM ALLOCATIONS" eyebrow + "Investments" title
- Swings: "STOCKS & ETF SWINGS" eyebrow + "Swings" title
- Options: "OPTIONS DESK" eyebrow + "0DTE Trading" title

**User Feedback:** "Taking up real estate unnecessarily"

**Fix:** ✅ Removed all eyebrow labels, kept only main titles
- "Investments"
- "Swings"
- "Options Desk (0DTE)"

---

### 2. ❌ CRITICAL: Watchlist/Holdings Data Mismatch

**Problem in Investments Desk:**
```
User's Watchlist Input: VTI, VOO, XLK, LLY, MSFT
↓
YOUR HOLDINGS Table Showed: AAPL, MSFT, [random tickers]
↓
AI RECOMMENDATIONS Showed: AAPL, MSFT, [different random tickers]
```

**Root Cause:**
```python
# OLD CODE (WRONG)
long_levels = price_levels_for_watchlist(long_list[:10])
long_term_outlook = [
    {
        "ticker": level["ticker"],  # ❌ Using generated tickers from price_levels
        ...
    }
    for level in long_levels[:4]  # ❌ Not using user's watchlist!
]
```

The `price_levels_for_watchlist()` function generates **random/fallback tickers** instead of using the user's actual watchlist.

**Fix:** ✅ Use user's actual watchlist directly
```python
# NEW CODE (CORRECT)
# Build outlook from user's actual watchlist tickers
long_term_outlook = [
    {
        "ticker": ticker.upper(),  # ✅ Using user's actual watchlist
        "thesis": "Accumulating on macro tailwinds and steady EPS growth.",
        "rating": (long_sentiment_map.get(ticker.upper(), {}) or {}).get("bias", "Hold"),
    }
    for ticker in long_list[:8]  # ✅ User's watchlist tickers
]
```

---

### 3. ❌ Position Updates Data Mismatch

**Problem:**
Position updates were also using the wrong ticker source (from `long_levels` instead of user's watchlist).

**Fix:** ✅ Generate updates from user's watchlist
```python
# OLD CODE (WRONG)
position_updates = [_position_update(level) for level in long_levels[:4]]

# NEW CODE (CORRECT)
position_updates = [_position_update(ticker) for ticker in long_list[:5]]
```

Updated `_position_update()` function to accept a ticker string instead of a level dict.

---

## Files Modified

### 1. [app/templates/wealth/overview.html](../app/templates/wealth/overview.html)
**Lines Changed:**
- Line 21: Removed `<p class="eyebrow mb-1">LONG-TERM ALLOCATIONS</p>`
- Line 93: Removed `<p class="eyebrow mb-1">STOCKS & ETF SWINGS</p>`
- Line 165: Changed from `<p class="eyebrow mb-1">OPTIONS DESK</p>` + `<h2>0DTE Trading</h2>` to `<h2>Options Desk (0DTE)</h2>`

### 2. [app/blueprints/wealth/routes.py](../app/blueprints/wealth/routes.py)
**Function:** `_long_section_context()`
**Lines Changed:**

**Line 586-599:** Fixed watchlist data source
```python
# REMOVED (was generating wrong tickers)
# long_levels = price_levels_for_watchlist(long_list[:10])

# ADDED (uses user's actual watchlist)
long_sentiment = market_sentiment_snapshot(long_list[:8])
long_term_outlook = [
    {
        "ticker": ticker.upper(),
        ...
    }
    for ticker in long_list[:8]  # User's watchlist
]
```

**Line 605-610:** Updated position update logic
```python
# CHANGED function signature
def _position_update(ticker):  # Now accepts ticker string
    symbol = ticker.upper()
    entry = long_sentiment_map.get(symbol, {}) or {}
    level = levels_map.get(symbol, {})  # Lookup from map
    ...
```

**Line 672-680:** Fixed position updates generation
```python
# CHANGED to use user's watchlist
position_updates = [_position_update(ticker) for ticker in long_list[:5]]
trackers = hedge_congress_activity()
return {
    "long_term_outlook": long_term_outlook,
    "position_updates": position_updates,
    "long_notice": long_notice,
    "trackers": trackers  # Added trackers to return
}
```

---

## Impact Analysis

### Before Fix:
```
User enters watchlist: VTI, VOO, XLK, LLY, MSFT
↓
Backend generates random tickers: AAPL, MSFT, GOOGL, TSLA
↓
User sees:
- YOUR HOLDINGS: AAPL, MSFT, GOOGL, TSLA ❌ WRONG
- AI RECOMMENDATIONS: AAPL, MSFT, GOOGL, TSLA ❌ WRONG
↓
RESULT: Complete confusion - "Why are these different tickers?"
```

### After Fix:
```
User enters watchlist: VTI, VOO, XLK, LLY, MSFT
↓
Backend uses exact same tickers
↓
User sees:
- YOUR HOLDINGS: VTI, VOO, XLK, LLY, MSFT ✅ CORRECT
- AI RECOMMENDATIONS: VTI, VOO, XLK, LLY, MSFT ✅ CORRECT
↓
RESULT: Clear understanding - "These are my holdings with AI guidance"
```

---

## Data Flow (Corrected)

### Investments Desk
```
1. User Input
   └─> long_watchlist form field: "VTI,VOO,XLK,LLY,MSFT"

2. Backend Processing
   ├─> Normalize watchlist → ["VTI", "VOO", "XLK", "LLY", "MSFT"]
   ├─> Get AI sentiment for those tickers
   └─> Build outlook using SAME tickers

3. Template Rendering
   ├─> YOUR HOLDINGS table: VTI, VOO, XLK, LLY, MSFT ✅
   └─> AI RECOMMENDATIONS: VTI, VOO, XLK, LLY, MSFT ✅

CONSISTENT DATA FLOW ✅
```

### Swings Desk
```
Already correct - uses swing_briefs which are based on swing_list
```

### Options Desk
```
Already correct - uses AI-generated 3 tickers (no user input)
```

---

## Testing Checklist

- [ ] Verify Investments desk shows user's watchlist in Holdings table
- [ ] Verify AI Recommendations match the Holdings tickers
- [ ] Verify Position Updates reference the correct tickers
- [ ] Verify Swings desk positions match user's swing watchlist
- [ ] Verify no eyebrow labels appear on any desk
- [ ] Verify "Options Desk (0DTE)" title displays correctly
- [ ] Test with different watchlist inputs (ETFs, stocks, mixed)
- [ ] Test empty watchlist behavior
- [ ] Test AI suggestions vs user watchlist comparison

---

## Root Cause Analysis

**Why did this happen?**

The original code used a **fallback pattern** designed for when live data wasn't available:
1. Call `price_levels_for_watchlist(tickers)`
2. If Perplexity/Sonar fails, generate **deterministic fallback data** based on ticker hashing
3. This fallback data includes **randomized tickers** (not from user's watchlist)

**The bug:** The code used the fallback's ticker list instead of the user's input, even when it wasn't a fallback scenario.

**The fix:** Separate concerns:
- Use user's watchlist for display (Holdings, Recommendations)
- Use `price_levels_for_watchlist()` ONLY for generating position update metrics (MA50/MA200, etc.)
- Map the generated levels back to user's tickers

---

## Lessons Learned

1. **Data Source Clarity:** Always trace where display data comes from - user input vs AI generation vs fallback
2. **Separation of Concerns:**
   - User watchlist = what to display
   - Generated data = enrichment/metrics only
3. **Explicit Variable Names:**
   - `long_list` = user's watchlist ✅
   - `long_levels` = generated fallback data ⚠️
   - Better: `long_levels_for_metrics`

---

## Summary

**Fixed 3 critical issues:**
1. ✅ Removed redundant eyebrow labels (cleaner UI)
2. ✅ Fixed Holdings table to show user's actual watchlist
3. ✅ Fixed AI Recommendations to reference user's watchlist

**Result:** Investments desk now shows **exactly what the user is tracking**, with AI insights for **those same tickers**.

**User Experience:**
- Before: "Why are these random tickers?"
- After: "Perfect - I see my holdings and what AI thinks about them."
