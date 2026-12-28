# D5 paper trader

A crew of agents that paper trades [D5](D5-Strategy.md), a breakout and retest strategy for NSE stocks, in the cloud. **No real orders are placed.**

**[Open the dashboard](https://ashueie-ux.github.io/d5-paper-trader/)**

| When (IST) | Job |
|---|---|
| Weekdays 9:38 AM | [Opening check](agents/live.md): opening prices for the day's paper orders |
| Weekdays 1:04 PM | [Midday watch](agents/live.md): live prices, warns when a holding is close to an exit |
| Weekdays 7:08 PM | [Evening run](agents/evening.md): books trades, checks exits, finds breakouts and retests, plans the next orders |
| 4th of the month | [Improvement review](agents/improver.md): tests one new idea at a time on its own paper book |

| File | What it is |
|---|---|
| `config/d5-rules.json` | The owner's rules. Never changed by an agent |
| `d5/data.py`, `signals.py`, `book.py` | Prices, signals, and the paper ledger |
| `d5/run.py`, `crew.py`, `report.py` | Job commands, live agent status, dashboard data and emails |
| `state/` | The ledger: trades, decisions, daily value |
| `config/control.json` | Set `halt_buys` to `true` to stop new buys |

## Choices the strategy leaves open

- ₹10,00,000 of virtual money, and 0.30% on every buy and sale for taxes, fees and slippage (`config/settings.json`).
- A stock that traded at one single price all day, about 2% or more above the last close, counts as locked and cannot be bought. The same applies to sales on the way down.
- Splits and bonuses come from NSE's corporate-action lists. A jump beyond price bands that NSE does not explain is treated as a corporate action, except in a held stock, where an agent has to find the reason first.
- NSE's daily files supply price history. The NSE connector supplies live prices and a cross-check. Groww is the fallback.
- ETFs and rights entitlements are left out of the stock pool.

## Past-price replay

`research/replay.json` is this engine run over NSE prices from January 2021. It checks that the machinery works. It is not proof of an edge, because the rules were chosen with knowledge of those years. Tax is not included.

Run the tests with `python3 -m pytest -q`. This is a research tool, not investment advice.
