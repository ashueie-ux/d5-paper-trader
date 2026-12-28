# Evening run (weekdays, after NSE publishes the day's files)

1. `python3 -m d5.run fetch` (about 2 minutes in a fresh container, so allow 10).
   - If the newest price date is not today and today was a trading day, NSE is late. Use `send_later` to try once more after 45 minutes if you have it, else carry on; tomorrow's run catches up.
   - `INDEX MISSING`: get the Nifty 500 close from the NSE connector `cm_get_index_quote` ("NIFTY 500", check that `nseTimestamp` is after 15:30 on that date), or Groww `fetch_historical_candle_data` (INDEX, 1440 minutes). Record it with `index-close` and run `fetch` again. The official value replaces it the next day.
2. For each `DECIDE` line, find out why the held stock jumped, from an exchange filing or two news reports.
   - Demerger or similar: `python3 -m d5.run mark-gap SYMBOL DATE demerger`
   - Real price move: `python3 -m d5.run mark-gap SYMBOL DATE real`
   - If you cannot tell, use `real` and say so in the thread.
3. If there is a `VERIFY` line, ask the NSE connector `get_bulk_quote` for those symbols (Groww `get_ltp` if it fails). Save the closes whose date matches as `out/verify.json`, `{"SYMBOL": 123.45}`, then `python3 -m d5.run verify out/verify.json`. If both sources fail, skip this step.
4. `python3 -m d5.run close`
5. Commit and push, then send the email.
