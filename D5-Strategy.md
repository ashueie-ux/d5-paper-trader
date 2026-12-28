# D5 | Breakout and retest strategy

**Buy strength on a successful retest.** A stock must first close above its previous 250-session high on unusually high volume. Wait for it to return to the breakout level and close at or above it. Enter only when the market and group rules agree. Let the position run until an exit signal occurs.

**Timing:** Evaluate completed daily bars after the close. The normal execution reference is the next trading session’s open. The five-day delay in the name was a historical stress test. D5 has no mandatory five-day wait.

## Daily decision workflow

1. **Refresh the stock list when due.** At the first trading session of January and July, select the 500 equities with the highest median daily traded value in the available equity history over the preceding 126 market sessions. Daily traded value equals close × volume. Use zero turnover on missing sessions. Hold membership fixed until the next refresh. The Nifty 500 price index is a separate market indicator.
2. **Check exits first.** For every position, update its peak and check the three exit rules below. Keep pending sales ahead of new entries.
3. **Review existing breakouts.** Cancel invalid setups, expire old ones and evaluate the first qualifying retest. Apply the trend, breadth, index and group checks on that same close.
4. **Record fresh breakouts.** Save the symbol, date and broken high separately for each setup. The breakout session cannot count as its own retest.
5. **Rank eligible stocks within each group.** Use the table below. Resolve equal ranks alphabetically by symbol. Do not add to an existing position in the same group.
6. **At the next open**, process exits first. Then consider candidates in rank order while cash and slots remain. Skip a same-session repurchase in a group that just sold the stock. Skip unavailable buys and keep unavailable sales pending until a tradable open.

## Breakout and retest

All five breakout conditions must hold together.

- The close exceeds the highest intraday high of the previous 250 stock sessions. Record that prior high as **H**.
- Volume is at least twice the previous 50 stock sessions’ average. Exclude today from both lookbacks.
- The close exceeds the 200-day exponential moving average (EMA).
- The 50-day EMA exceeds the 200-day EMA.
- The 200-day EMA exceeds its value 20 stock sessions ago. Seed each EMA with a simple average over its initial period.

Watch sessions 1 through 30 after the breakout. Cancel on any close below **0.97 × H**. The first session with a low at or below **1.03 × H** and a close at or above **H** is the retest. Recheck the last three EMA conditions. A second volume spike is unnecessary.

The first retest consumes the setup even if another check prevents entry. Expire unused setups after session 30. A new breakout can create a separate setup.

## Market conditions

At the retest close the stock must belong to the current pool. **More than 50%** of pool members trading that day with a valid 200-day EMA must close above it. Exactly 50% blocks new entries. Weak breadth alone never forces a sale.

For each group, the Nifty 500 price index must close above **at least one** of its two simple moving averages (SMAs). Use the periods in the table.

## Stock selection and capital allocation

- **R63 and R126** are simple returns over the last 63 and 126 stock sessions. Divide the current close by the close that many sessions ago and subtract one.
- **Mean** equals (R63 + R126) ÷ 2.
- **Volatility** is the sample standard deviation of the latest 63 daily simple returns, floored at 0.5%. Keep it in daily units.
- **Score** equals Mean ÷ Volatility. Use the same units for both.

| Group | Starting weight | Entry filter | Highest first | Index SMAs | Slots | Budget per buy | Trail |
|---|---:|---|---|---|---:|---:|---:|
| A | 5% | Mean > 30% | Score | 15 and 175 | 8 | 10% | 25% |
| B | 20% | Score > 16 | Score | 15 and 175 | 8 | 12.5% | 22.5% |
| C | 15% | Score > 18 | R126 | 35 and 160 | 5 | 20% | 18% |
| D | 15% | Volatility ≤ 2.75% | Score | 60 and 135 | 6 | 15% | 25% |
| E | 45% | Volatility ≤ 2.5% | R126 | 60 and 90 | 14 | 1/14 | 27.5% |

Each group keeps its own cash and positions. Starting weights drift without rebalancing. A stock may qualify independently in multiple groups. Track the combined exposure across them. No borrowing, topping up or transferring unused cash.

**Order budget** equals the smaller of available group cash and the budget fraction times that group’s previous closing equity. Group equity includes cash and holdings. Include transaction charges within the budget. For whole shares, divide the budget by the all-in purchase cost per share and round down. Skip zero-share purchases.

## Exit rules

From the entry day onward, exit the entire group position at the next open when any trigger occurs.

1. **Trend exit.** The stock closes below its 200-day EMA.
2. **Trailing exit.** Initialize the peak at the entry open. Each evening raise it to the higher of the old peak and today’s close. Exit when the close is at or below peak × (1 − group trail). Ignore intraday highs.
3. **Market exit.** The Nifty 500 closes at or below both of the group’s SMAs. Exit every holding in that group. Wait for the market filter to recover and require fresh qualifying signals.

There is no fixed profit target. The trailing level is a closing signal. An opening gap can cause a larger loss.

## Worked example

ABC Ltd. closes at ₹515 above its prior high of ₹500. Volume is 25 lakh shares against a 10 lakh average. The stock passes all EMA checks. On the fourth day, its low is ₹503 and it closes at ₹508. This is the first retest because the low is at most ₹515 and the close is at least ₹500. A close below ₹485 before the retest would have cancelled the setup.

Assume 320 of 500 eligible stocks are above their 200-day EMA and all group index checks pass. ABC’s returns of 24% and 32% give a Mean of 28%. Daily volatility of 1.60% gives a Score of 17.5. **Groups B, D and E qualify**, subject to ranking, cash and slots.

For example, Group B with ₹2,00,000 in closing equity has a ₹25,000 budget if cash permits. At ₹500 per share with an illustrative 0.40% purchase charge, the all-in cost is ₹502. That buys 49 shares for ₹24,598. If the highest close subsequently reaches ₹800, the trailing levels are ₹620 for B, ₹600 for D and ₹580 for E. A close of ₹615 triggers B’s sale at the next open. D and E remain open if their other exit conditions are clear.

## Decision record for an agent

For each symbol and group, state the decision, signal date, evidence and next action. Use **WATCH** for a live breakout, **SKIP** for an ineligible setup, **ENTRY CANDIDATE** for a ranked retest, **HOLD** for an open position without an exit, and **EXIT** for a triggered sale. If essential inputs are missing, flag the affected decision as **DATA REQUIRED**. Never infer missing prices or report an unconfirmed fill.
