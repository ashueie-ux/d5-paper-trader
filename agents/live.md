# Live runs (weekdays: `open` just after the open, `midday` around 1 PM)

Your task prompt says which one you are. Both read prices only. Trades are booked by the evening run at NSE's official opening price.

1. If today is in `config/holidays.json`, go to the last step in `AGENTS.md`.
2. `python3 -m d5.run symbols`. If it prints `NONE`, save `{}` in step 4 and go on.
3. Get a price for every symbol, from the first source that works:
   1. **NSE connector** `mcp__Nseindia_MCP__cm_get_stock_quote`, one call per symbol. Use `openPrice`, `lastTradedPrice`, `preClosePrice` and `latestTimestamp`.
   2. **Groww** `get_ltp` (CASH, Stocks, up to 10 symbols per call) for anything NSE did not give. Use only results on NSE whose symbol matches exactly.
   An expired sign-in is not a failure. Use the other source and finish.
4. Save `out/live.json`: `{"SYMBOL": {"open": 0, "ltp": 0, "prev_close": 0, "source": "NSE", "time": "2026-12-29 09:40:00"}}`. `source` is `NSE` or `Groww`. Leave out what you could not match.
5. `python3 -m d5.run live out/live.json open` (or `midday`)
6. Commit and push. Send the email only if one is ready.
