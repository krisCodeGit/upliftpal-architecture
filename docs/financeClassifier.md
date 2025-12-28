# Finance Classifier (pal-ai-guru)
Date: 2025-12-26

This classifier is a rule-based filter that decides whether a Dashboard Pal chat message is finance-related.  
If a message is finance-related, pal-ai-guru routes to `CHAT_DEFAULT_PROVIDER` (Sonar).  
If clearly non-finance and no finance signal is present, pal-ai-guru routes to `CHAT_SECONDARY_PROVIDER`.  
If ambiguous or mixed, pal-ai-guru falls back to `CHAT_DEFAULT_PROVIDER`.

## Rules
1) If the message contains any finance keywords (below), treat as finance.
2) If the message contains a market-intent phrase (below), treat as finance.
3) If the message contains a ticker symbol:
   - `$TICKER` (e.g., `$NVDA`) OR
   - a standalone 2–5 letter ALL-CAPS token (e.g., `NVDA`, `SPY`)
   then treat as finance unless it matches a stopword.
4) If unclear or mixed, default to finance (route to Sonar).

## Finance keyword list
price, prices, quote, quotes  
after hours, premarket, pre-market  
market open, market close, market status  
market, markets  
stock, stocks  
equity, equities  
holding, holdings  
etf, etfs  
option, options  
futures  
forex, fx  
bond, bonds  
yield, yields  
treasury  
fed, fomc  
rate, rates  
cpi, ppi  
jobs, unemployment, payrolls  
earnings, guidance  
sec, 10-k, 10-q, 8-k  
ipo  
dividend, dividends  
split  
buyback  
volatility, vix  
crypto, bitcoin, ethereum, btc, eth  
spx, spy, qqq, ndx, dow, nasdaq, russell, s&p, sp 500

## Market-intent phrases (finance signal)
what's driving  
what is driving  
why is this moving  
why is it moving  
what happened today  
is this normal  
risk on  
risk off  
macro  
sentiment  
flows  
rotation

## Ticker stopwords (ignored even if 2–5 letters)
US, USA, NASA, FAQ, AI  
IS, ARE, AM, WAS, WERE, BE  
THE, THIS, THAT, WHAT, WHEN, WHERE, WHY, HOW, TODAY  
FOMO, YOLO, IMO, IDK, LOL, BTW, FYI, ASAP

## Non-finance keywords (route to secondary if no finance signal)
workout, exercise, training, fitness, mobility, yoga, stretch  
nutrition, meal, macros, calories, sleep, stress, mindfulness, meditation  
habit, routine, hydration, steps  
settings, account, login, logout, password, support, help, contact  
billing, subscription

## Notes
- This list is designed to be deterministic and fast.
- If you want more “intelligent” routing, we can add an LLM-based intent classifier,
  but that adds latency and extra cost per chat message.
