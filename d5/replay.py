"""Run the live engine over past prices. It checks the machinery and shows what normal behaviour looks like.

This is not a new backtest and never feeds the paper books. It uses the same Signals and step() as the evening run.
"""
import numpy as np

from . import book as B

GROUPS = B.GROUPS


def replay(sig, rules, capital, cost, first):
    """Trade every session after index `first`. Returns (book, trades, curve rows)."""
    p = sig.p
    b = B.new_book("replay", rules, capital, p.dates[first])
    f = p.raw["close"] / p.adj["close"]
    trades, curve = [], []
    cands, _ = sig.decide(first)
    for t in range(first + 1, len(p.dates)):
        for sym in {s for _, s, _ in B.positions(b)}:
            j = p.col[sym]
            if p.traded[t, j]:  # a change in the adjustment ratio since the last traded session is a corporate action
                k = sig.pos[t, j]
                r = f[t, j] / f[sig.order[k - 1, j], j]
                if abs(r - 1) > 1e-9:
                    B.corporate_action(b, sym, r)
        tr, _ = B.step(b, rules, p.dates[t], p.bars(t), cands, cost, lambda s, t=t: sig.above_trend_exit(s, t), {g: bool(sig.market_exit[g][t]) for g in GROUPS})
        trades += tr
        curve.append((p.dates[t], b["equity"], float(p.index[t]), sum(1 for _ in B.positions(b)), sum(G["cash"] for G in b["groups"].values())))
        cands, _ = sig.decide(t)
    return b, trades, curve


def summary(curve, trades, capital, index0):
    e = np.array([capital] + [c[1] for c in curve])
    x = np.array([index0] + [c[2] for c in curve])
    yrs = (np.datetime64(curve[-1][0]) - np.datetime64(curve[0][0])).astype(int) / 365.25
    dd = lambda a: float((1 - a / np.maximum.accumulate(a)).max())
    sells = [t for t in trades if t["side"] == "SELL"]
    win, loss = [t["pnl_pct"] for t in sells if t["pnl"] > 0], [t["pnl_pct"] for t in sells if t["pnl"] <= 0]
    gain, lost = sum(t["pnl"] for t in sells if t["pnl"] > 0), -sum(t["pnl"] for t in sells if t["pnl"] <= 0)
    return {"from": curve[0][0], "to": curve[-1][0], "years": round(yrs, 2), "total": e[-1] / e[0] - 1, "cagr": (e[-1] / e[0]) ** (1 / yrs) - 1, "max_drawdown": dd(e),
            "index_cagr": (x[-1] / x[0]) ** (1 / yrs) - 1, "index_drawdown": dd(x), "closed": len(sells), "win_rate": len(win) / max(1, len(sells)),
            "avg_win": float(np.mean(win)) if win else 0, "avg_loss": float(np.mean(loss)) if loss else 0, "profit_factor": gain / lost if lost else None,
            "avg_invested": float(np.mean([1 - c[4] / c[1] for c in curve]))}
