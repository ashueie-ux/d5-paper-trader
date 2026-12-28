"""The paper ledger. One call to step() moves one book through one market session. There is no broker code here.

A book holds five separate groups (A to E), each with its own cash and positions. Orders decided at the previous
close fill at the official opening price, sales first.
"""
import math
from copy import deepcopy

GROUPS = "ABCDE"


def new_book(bid, rules, capital, start):
    return {"id": bid, "capital": capital, "start": start, "last_date": start, "peak": float(capital), "equity": float(capital), "applied": [],
            "groups": {g: {"cash": capital * rules["groups"][g]["weight"], "equity": capital * rules["groups"][g]["weight"], "positions": {}} for g in GROUPS}}


def positions(book):
    for g in GROUPS:
        for s, x in book["groups"][g]["positions"].items():
            yield g, s, x


def corporate_action(book, symbol, factor, last_is_new=False):
    """A split, bonus or demerger that multiplies the price by `factor`. Part shares are paid out in cash."""
    for g, s, x in positions(book):
        if s != symbol:
            continue
        price = x["last"] if last_is_new else x["last"] * factor
        shares = x["qty"] / factor
        x["qty"] = math.floor(shares + 1e-6)
        book["groups"][g]["cash"] += max(0.0, shares - x["qty"]) * price
        x["entry"] *= factor
        x["peak"] *= factor
        x["last"] = price


def execute_open(book, rules, day, bars, cands, cost, halt_buys=False):
    """Sales, then ranked buys, at the opening price. Returns (trades, skips)."""
    trades, skips = [], []
    for g in GROUPS:
        G, R = book["groups"][g], rules["groups"][g]
        pos, sold = G["positions"], set()
        note = lambda s, why: skips.append({"date": day, "book": book["id"], "group": g, "symbol": s, "reason": why})
        for s in sorted(k for k, x in pos.items() if x["exit"]):
            x, b = pos[s], bars.get(s)
            if b is None:
                note(s, "sale pending: did not trade")
                continue
            if b[1] == b[2] and b[0] < x["last"] * 0.981:
                note(s, "sale pending: locked at lower circuit")
                continue
            got = x["qty"] * b[0] * (1 - cost)
            G["cash"] += got
            trades.append({"date": day, "book": book["id"], "group": g, "side": "SELL", "symbol": s, "qty": x["qty"], "price": round(b[0], 2), "value": round(got, 2),
                           "reason": x["exit"], "entry_date": x["entry_date"], "pnl": round(got - x["paid"], 2), "pnl_pct": round(got / x["paid"] - 1, 5)})
            del pos[s]
            sold.add(s)
        for c in cands.get(g, []):
            s, b = c["symbol"], bars.get(c["symbol"])
            if s in pos:
                note(s, "already held in this group")
            elif s in sold:
                note(s, "sold in this group today")
            elif halt_buys:
                note(s, "buying is switched off")
            elif len(pos) >= R["slots"]:
                note(s, "no free slot")
            elif b is None:
                note(s, "did not trade")
            elif b[1] == b[2] and b[0] > c["close"] * 1.019:
                note(s, "locked at upper circuit")
            else:
                budget = min(G["cash"], G["equity"] * R["budget_numerator"] / R["budget_denominator"])
                qty = math.floor(budget / (b[0] * (1 + cost)))
                if qty < 1:
                    note(s, "budget below the price of one share")
                    continue
                paid = qty * b[0] * (1 + cost)
                G["cash"] -= paid
                pos[s] = {"qty": qty, "entry_date": day, "entry": b[0], "paid": paid, "peak": b[0], "last": b[0], "signal_date": c["date"], "exit": None, "idle": 0}
                trades.append({"date": day, "book": book["id"], "group": g, "side": "BUY", "symbol": s, "qty": qty, "price": round(b[0], 2), "value": round(paid, 2),
                               "reason": f"retest of {c['H']:.2f}, rank {c.get('rank', 1)}", "entry_date": day, "pnl": None, "pnl_pct": None})
    return trades, skips


def mark_close(book, rules, bars, above_trend, market_exit):
    """Update peaks, flag exits for the next open and value the book. above_trend(symbol) and market_exit[group] describe this close."""
    for g, s, x in positions(book):
        b = bars.get(s)
        x["idle"] = 0 if b else x["idle"] + 1
        if b:
            x["last"] = b[3]
            x["peak"] = max(x["peak"], b[3])
        if x["exit"]:
            continue  # a triggered sale stays pending until it fills
        if b and not above_trend(s):
            x["exit"] = "closed below 200-day EMA"
        elif b and x["last"] <= x["peak"] * (1 - rules["groups"][g]["trail"]):
            x["exit"] = f"{rules['groups'][g]['trail']:.1%} trailing exit"
        elif market_exit[g]:
            x["exit"] = "market exit"
    for G in book["groups"].values():
        G["equity"] = G["cash"] + sum(x["qty"] * x["last"] for x in G["positions"].values())
    book["equity"] = sum(G["equity"] for G in book["groups"].values())
    book["peak"] = max(book["peak"], book["equity"])


def step(book, rules, day, bars, cands, cost, above_trend, market_exit, halt_buys=False):
    if day <= book["last_date"]:
        raise ValueError(f"{book['id']} has already processed {day}")
    trades, skips = execute_open(book, rules, day, bars, cands, cost, halt_buys)
    mark_close(book, rules, bars, above_trend, market_exit)
    book["last_date"] = day
    return trades, skips


def plan(book, rules, day, cands, cost, halt_buys=False):
    """Orders expected at the open of `day`, sized on the last close. The opening price sets the real quantity."""
    b = deepcopy(book)
    bars = {s: (x["last"],) * 4 for _, s, x in positions(b)} | {c["symbol"]: (c["close"],) * 4 for v in cands.values() for c in v}
    trades, skips = execute_open(b, rules, day, bars, cands, cost, halt_buys)
    return trades, skips
