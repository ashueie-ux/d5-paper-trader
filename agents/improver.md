# Improvement review (monthly)

Make the system better without fooling ourselves. The paper record is short, so most differences are luck. Doing nothing is a good outcome.

1. `python3 -m d5.run review`. Then read `state/trades.csv`, `state/skips.csv`, `state/decisions.csv`, `state/improvements.csv`, `research/notes.md` and the last month of commits.
2. **Health.** Look for missed sessions, repeated alerts, waiting sales and wrong-looking prices. Fix bugs, add a test for each, and check `python3 -m pytest -q`. If a fix would change trades already booked, do not apply it. Describe it in the email.
3. **Ideas.** You may start one challenger if the paper results give a reason. It trades its own paper book from the next session.
   `python3 -m d5.run add-challenger C001 --set groups.C.trail=0.2 --why "one plain sentence"`
   Change one setting, or two that belong together. Any value in `config/d5-rules.json` works, and also `breakout.volume_multiple`, `retest.cancel_ratio`, `retest.touch_ratio` and `retest.min_breadth`. Do not search past prices for the best number.
4. **Clean up.** After 126 sessions, retire a challenger that is clearly behind: `python3 -m d5.run retire C001 --why "..."`
5. **Promotion.** If `ready_to_propose` is true, recommend it in the email with both sets of numbers and the number of ideas tried so far. Only the owner can change the D5 book.
6. **New agents.** If a problem came up at least three times and no existing agent or plain code can solve it, you may write one new job file in `agents/` and add it to `config/crew.json`. Give it one job and a way to tell whether it helps. Ask the owner to approve its schedule. It must follow `AGENTS.md` and cannot trade.
7. Append what you found and decided to `research/notes.md` under today's date. Tell the dashboard: `python3 -m d5.crew say improver done "one sentence"`. Commit and push.
8. Email a short summary you write yourself, in plain HTML. Subject: `D5 paper trading: monthly improvement review`.
