"""docs/data.json for the dashboard, and the emails. Emails go to out/email.json; the job sends them."""
import json
from html import escape

import pandas as pd

from . import book as B, data as D
from .signals import GROUPS

ROOT = D.ROOT
STATE, OUT, DOCS = ROOT / "state", ROOT / "out", ROOT / "docs"


def rupees(x):
    """Indian digit grouping: 12,34,567."""
    n = f"{abs(round(x))}"
    head, tail = n[:-3], n[-3:]
    while len(head) > 2:
        tail, head = head[-2:] + "," + tail, head[:-2]
    return ("-" if x < 0 else "") + "₹" + (head + "," if head else "") + tail


def pct(x):
    return f"{x:+.1%}"


def rows(name, n=None):
    p = STATE / f"{name}.csv"
    if not p.exists():
        return []
    d = pd.read_csv(p, keep_default_na=False, na_values=[""])
    d = (d.tail(n) if n else d).astype(object)
    return d.where(d.notna(), None).to_dict("records")


def holdings(s, rules, sig, t):
    """Open positions with the two price levels that would trigger a sale."""
    out = []
    for g, sym, x in B.positions(s):
        trail = x["peak"] * (1 - rules["groups"][g]["trail"])
        e200 = sig.metrics(sym, t)["e200"]
        level = max(trail, e200)
        out.append({"group": g, "symbol": sym, "qty": x["qty"], "entry_date": x["entry_date"], "entry": x["entry"], "last": x["last"], "value": x["qty"] * x["last"],
                    "pnl": x["qty"] * x["last"] - x["paid"], "pnl_pct": x["qty"] * x["last"] / x["paid"] - 1, "peak": x["peak"], "trail": trail, "ema200": e200,
                    "room": x["last"] / level - 1, "nearest": "200-day EMA" if e200 >= trail else "trailing exit", "exit": x["exit"]})
    return sorted(out, key=lambda h: h["room"])


def clean(x):
    """JSON has no NaN, and the page does not need 15 digits."""
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    if isinstance(x, float) or hasattr(x, "dtype"):
        x = float(x)
        return None if x != x or abs(x) == float("inf") else round(x, 5)
    return x


def dashboard(sig, t, summaries, orders, nxt, watch, fresh, traded, alerts, cfg):
    from .run import rules_for
    p, (lead, s, _, records) = sig.p, summaries[0]
    rules = rules_for(lead)
    up, counted = sig.breadth(t)
    eq = pd.DataFrame(rows("equity"))
    curve = lambda bid: [[r.date, r.equity, r.nifty500, r.holdings] for r in eq[eq.book == bid].itertuples()] if len(eq) else []
    sells = [r for r in rows("trades") if r["side"] == "SELL" and r["book"] == lead["id"]]
    first = p.dates.index(max(d for d in p.dates if d <= s["start"]))
    replay = ROOT / "research" / "replay.json"
    span = range(max(0, t - 129), t + 1)
    data = {
        "as_of": p.dates[t], "next": nxt, "start": s["start"], "capital": cfg["capital"], "cost": cfg["cost_per_side"], "repo": cfg["repo"],
        "crew": json.loads((ROOT / "config" / "crew.json").read_text()), "alerts": alerts,
        "book": {"equity": s["equity"], "peak": s["peak"], "cash": sum(G["cash"] for G in s["groups"].values()), "index0": p.index[first], "index": p.index[t],
                 "closed": len(sells), "wins": sum(r["pnl"] > 0 for r in sells), "realised": sum(r["pnl"] for r in sells)},
        "groups": [{"id": g, "weight": rules["groups"][g]["weight"], "equity": s["groups"][g]["equity"], "cash": s["groups"][g]["cash"], "held": len(s["groups"][g]["positions"]),
                    "slots": rules["groups"][g]["slots"], "trail": rules["groups"][g]["trail"], "filter": rules["groups"][g]["filter"], "gate": bool(sig.gate[g][t]),
                    "sma": rules["groups"][g]["index_sma"], "sma_now": [float(a[t]) for a in sig.sma[g]]} for g in GROUPS],
        "market": {"up": up, "counted": counted, "index": [[p.dates[i], float(p.index[i])] for i in span]},
        "holdings": holdings(s, rules, sig, t), "orders": orders[lead["id"]][0], "traded": traded, "fresh": fresh,
        "watching": len(watch), "watch": sorted(watch, key=lambda w: abs(w["away"]))[:40], "decisions": records,
        "trades": [r for r in rows("trades") if r["book"] == lead["id"]][-60:][::-1], "curve": curve(lead["id"]),
        "tests": [{"id": b["id"], "label": b["label"], "why": b["why"], "set": b["set"], "start": k["start"], "equity": k["equity"], "curve": curve(b["id"])} for b, k, *_ in summaries[1:]],
        "improvements": rows("improvements", 20)[::-1], "replay": json.loads(replay.read_text()) if replay.exists() else None}
    DOCS.mkdir(exist_ok=True)
    (DOCS / "data.json").write_text(json.dumps(clean(data), ensure_ascii=False, separators=(",", ":")) + "\n")


# ---------------------------------------------------------------- email

CELL = "padding:7px 10px;border-bottom:1px solid #e6e8ec;text-align:left;font-size:14px"


def table(head, body):
    th = "".join(f'<th style="{CELL};color:#667085;font-weight:600">{escape(h)}</th>' for h in head)
    tr = "".join("<tr>" + "".join(f'<td style="{CELL}">{escape(str(c))}</td>' for c in r) + "</tr>" for r in body)
    return f'<table style="border-collapse:collapse;width:100%"><tr>{th}</tr>{tr}</table>'


def email(subject, title, parts, cfg):
    body = "".join(f'<h3 style="font-size:16px;margin:22px 0 8px">{escape(h)}</h3>{c}' if h else c for h, c in parts)
    html = (f'<div style="font-family:Segoe UI,Arial,sans-serif;color:#101828;max-width:640px"><h2 style="font-size:20px;margin:0 0 6px">{escape(title)}</h2>{body}'
            f'<p style="margin:24px 0 8px"><a href="{cfg["url"]}" style="color:#155eef">Open the dashboard</a></p>'
            f'<p style="color:#667085;font-size:12px">Paper trading with virtual money. No real orders are placed. Not investment advice.</p></div>')
    OUT.mkdir(exist_ok=True)
    (OUT / "email.json").write_text(json.dumps({"subject": subject, "htmlBody": html}, ensure_ascii=False))
    print("EMAIL READY")


def para(t):
    return f'<p style="margin:6px 0;font-size:15px;line-height:1.5">{escape(t)}</p>'


def evening_email(day, nxt, s, orders, traded, fresh, watching, share, gates, alerts, cfg):
    d = lambda x: f"{pd.Timestamp(x):%a %d %b}"
    buys, sells = [o for o in orders if o["side"] == "BUY"], [o for o in orders if o["side"] == "SELL"]
    subject = f"D5 paper trading, {d(day)}: " + (f"{len(buys)} to buy, {len(sells)} to sell" if orders else "no orders for the next open")
    held = sum(1 for _ in B.positions(s))
    shut = [g for g in GROUPS if not gates[g]]
    parts = [("", para(f"Paper value {rupees(s['equity'])} ({pct(s['equity'] / s['capital'] - 1)} since the start), {held} positions."))]
    if alerts:
        parts.append(("Needs attention", "<ul>" + "".join(f"<li>{escape(a)}</li>" for a in alerts[:12]) + "</ul>"))
    if orders:
        parts.append((f"Paper orders for the open on {d(nxt)}", table(["", "Stock", "Group", "Shares", "Last close", "About"],
                     [[o["side"].title(), o["symbol"], o["group"], o["qty"], f"{o['price']:,.2f}", rupees(o["value"])] for o in orders])))
    if traded:
        parts.append(("Booked today", table(["", "Stock", "Group", "Price", "Result", "Reason"],
                     [[o["side"].title(), o["symbol"], o["group"], f"{o['price']:,.2f}", "" if o["pnl_pct"] is None else pct(o["pnl_pct"]), o["reason"]] for o in traded])))
    gate = "The Nifty 500 gate is open for every group." if not shut else f"The Nifty 500 gate is shut for {', '.join(shut)}."
    parts.append(("Market", para(f"{share:.0%} of the pool is above its 200-day EMA. New buys need more than 50%. {gate}")))
    names = ", ".join(f["symbol"] for f in fresh[:15]) + (f" and {len(fresh) - 15} more" if len(fresh) > 15 else "")
    parts.append(("Breakouts", para((f"New today: {names}. " if fresh else "No new breakouts today. ") + f"{watching} are waiting for a retest.")))
    email(subject, f"D5 evening report, {d(day)}", parts, cfg)


def live_email(when, now, px, plan, s, rules, stale, bid, cfg):
    """Email after the open when orders were due, and at midday only when a holding is close to an exit. Returns the close ones."""
    saved = json.loads((DOCS / "data.json").read_text()) if (DOCS / "data.json").exists() else {"holdings": []}
    near = []
    for h in saved["holdings"]:
        v = px.get(h["symbol"])
        if v and v["ltp"] / max(h["trail"], h["ema200"]) - 1 < 0.02:
            near.append([h["symbol"], h["group"], f"{v['ltp']:,.2f}", f"{max(h['trail'], h['ema200']):,.2f}", h["nearest"]])
    parts = []
    due = plan["orders"].get(bid, []) if plan["for"] == str(now.date()) else []
    if when == "open" and due:
        body = []
        for o in due:
            v = px.get(o["symbol"])
            body.append([o["side"].title(), o["symbol"], o["group"], f"{v['open']:,.2f}" if v and v["open"] else "no price yet", pct(v["open"] / o["price"] - 1) if v and v["open"] else ""])
        parts.append(("", para("These paper orders were due at today's open. The evening run books them at NSE's official opening price.")))
        parts.append(("", table(["", "Stock", "Group", "Opened at", "Against last close"], body)))
    if near:
        parts.append(("Close to an exit", table(["Stock", "Group", "Now", "Exit level", "Which"], near) + para("Exits are decided on the closing price only.")))
    if parts and (due and when == "open" or near):
        if stale:
            parts.append(("", para(f"No live price for {', '.join(stale[:10])}.")))
        label = "opening check" if when == "open" else "midday watch"
        email(f"D5 paper trading, {label}: " + (f"{len(due)} orders at the open" if when == "open" and due else f"{len(near)} close to an exit"), f"D5 {label}, {now:%d %b}", parts, cfg)
    else:
        print("Nothing to report. No email.")
    return near
