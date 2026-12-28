"""D5's rules, checked against the worked example, hand-made cases and a slow second implementation."""
import copy, json, math
from pathlib import Path

import numpy as np
import pytest

from d5 import book as B, data as D
from d5.signals import GROUPS, Signals

RULES = json.loads((Path(__file__).parent.parent / "config" / "d5-rules.json").read_text())
NONE = {g: False for g in GROUPS}


def fake_panel(seed, T=520, N=30, holes=0.02, until=None):
    r = np.random.default_rng(seed)
    drift = r.normal(0.0008, 0.0008, N)
    c = 100 * np.exp(np.cumsum(r.normal(drift, 0.017, (T, N)), axis=0))
    o = c * np.exp(r.normal(0, 0.005, (T, N)))
    h, l = np.maximum(o, c) * (1 + r.uniform(0, 0.012, (T, N))), np.minimum(o, c) * (1 - r.uniform(0, 0.012, (T, N)))
    v = r.lognormal(10, 0.7, (T, N))
    gone = r.random((T, N)) < holes
    raw = {k: np.where(gone, np.nan, a)[:until] for k, a in zip(D.FIELDS, (o, h, l, c, v))}
    days = np.arange("2024-01-01", "2030-01-01", dtype="datetime64[D]")
    days = days[np.is_busday(days)][:T][:until]
    return D.Panel(days, [f"S{j:02d}" for j in range(N)], raw, (20000 * np.exp(np.cumsum(r.normal(0.0004, 0.008, T))))[:until])


def slow_ema(x, n):
    out = [None] * (n - 1) + [sum(x[:n]) / n] if len(x) >= n else [None] * len(x)
    for v in x[n:]:
        out.append(out[-1] + 2 / (n + 1) * (v - out[-1]))
    return out


def slow_retests(p, j):
    """One stock, straight from the strategy text. Returns {(breakout date, retest date)}."""
    t = [i for i in range(len(p.dates)) if p.traded[i, j]]
    c, h, l, v = ([float(p.adj[k][i, j]) for i in t] for k in ("close", "high", "low", "volume"))
    e50, e200 = slow_ema(c, 50), slow_ema(c, 200)
    trend = lambda k: k >= 219 and c[k] > e200[k] and e50[k] > e200[k] and e200[k] > e200[k - 20]
    found = set()
    for k in range(250, len(t)):
        H = max(h[k - 250:k])
        if c[k] > H and v[k] >= 2 * sum(v[k - 50:k]) / 50 and trend(k):
            for q in range(k + 1, min(k + 30, len(t) - 1) + 1):
                if c[q] < 0.97 * H:
                    break
                if l[q] <= 1.03 * H and c[q] >= H:
                    found.add((p.dates[t[k]], p.dates[t[q]]))
                    break
    return found


@pytest.mark.parametrize("seed", range(6))
def test_retests_match_a_slow_second_implementation(seed):
    p = fake_panel(seed)
    s = Signals(p, RULES)
    fast = {(x["symbol"], p.dates[x["broke"]], p.dates[x["end"]]) for x in s.setups if x["status"] == "RETESTED"}
    slow = {(p.syms[j], *r) for j in range(len(p.syms)) for r in slow_retests(p, j)}
    assert fast == slow and slow


def test_nothing_looks_ahead():
    full, cut = Signals(fake_panel(3), RULES), Signals(fake_panel(3, until=400), RULES)
    for t in range(260, 400):
        assert repr(full.decide(t)) == repr(cut.decide(t))
        assert [(w["symbol"], w["age"]) for w in full.watching(t)] == [(w["symbol"], w["age"]) for w in cut.watching(t)]


def test_metrics_match_the_definitions():
    p = fake_panel(1, holes=0)
    m, c = Signals(p, RULES).metrics("S04", 300), p.adj["close"][:301, 4]
    d = c[-63:] / c[-64:-1] - 1
    assert m["r63"] == pytest.approx(c[-1] / c[-64] - 1) and m["r126"] == pytest.approx(c[-1] / c[-127] - 1)
    assert m["vol"] == pytest.approx(math.sqrt(((d - d.mean()) ** 2).sum() / 62))
    assert m["score"] == pytest.approx((m["r63"] + m["r126"]) / 2 / m["vol"])


def test_worked_example_qualifies_for_b_d_and_e():
    s = Signals(fake_panel(0), RULES)
    m = {"mean": 0.28, "vol": 0.016, "score": 17.5}
    assert [g for g in GROUPS if s.group_filter(g, m)] == ["B", "D", "E"]


def test_exactly_half_blocks_entries():
    p = fake_panel(2)
    s = Signals(p, RULES)
    t = next(t for t in sorted(s.retests) if any(r["decision"] == "ENTRY CANDIDATE" for r in _decide(s, t, (51, 100))))
    assert not any(r["decision"] == "ENTRY CANDIDATE" for r in _decide(s, t, (50, 100)))


def _decide(s, t, breadth):
    s.breadth, s._pools = lambda _: breadth, {}
    s.pool = lambda _: set(s.p.syms)
    return s.decide(t)[1]


def test_pool_uses_only_earlier_sessions_and_counts_gaps_as_zero():
    p = fake_panel(5)
    r = copy.deepcopy(RULES)
    r["universe"]["top_n"] = 5
    s = Signals(p, r)
    i = s.refresh_session(400)
    assert p.dates[i][5:7] in ("01", "07") and p.dates[i - 1][:7] != p.dates[i][:7]
    value = [np.median(np.nan_to_num(p.raw["close"][i - 126:i, j] * p.raw["volume"][i - 126:i, j])) for j in range(30)]
    assert s.pool(400) == {p.syms[j] for j in np.argsort(value)[-5:]}


# ---------------------------------------------------------------- ledger

def cand(sym, close, **k):
    return {"symbol": sym, "close": close, "date": "2027-01-01", "H": close, **k}


def book(capital=1_000_000):
    return B.new_book("t", RULES, capital, "2027-01-01")


def go(b, day, bars, cands=None, trend=lambda s: True, market=NONE, cost=0.004):
    return B.step(b, RULES, day, {s: v if isinstance(v, tuple) else (v, v * 1.01, v * 0.99, v) for s, v in bars.items()}, cands or {}, cost, trend, market)


def test_worked_example_size_and_trailing_exits():
    b = book()
    tr, _ = go(b, "2027-01-04", {"ABC": 500}, {g: [cand("ABC", 508)] for g in "BDE"})
    first = next(t for t in tr if t["group"] == "B")
    assert (first["qty"], first["value"]) == (49, 24598)
    go(b, "2027-01-05", {"ABC": 800})
    go(b, "2027-01-06", {"ABC": 615})
    assert {g: bool(x["exit"]) for g, _, x in B.positions(b)} == {"B": True, "D": False, "E": False}
    tr, _ = go(b, "2027-01-07", {"ABC": (580, 640, 570, 630)})
    assert [(t["group"], t["side"], t["price"]) for t in tr] == [("B", "SELL", 580)]


def test_intraday_high_does_not_raise_the_peak():
    b = book()
    go(b, "2027-01-04", {"X": (100, 300, 99, 101)}, {"C": [cand("X", 100)]})
    assert b["groups"]["C"]["positions"]["X"]["peak"] == 101


def test_market_and_trend_exits_and_no_same_day_repurchase():
    b = book()
    go(b, "2027-01-04", {"X": 100, "Y": 50}, {"A": [cand("X", 100)], "C": [cand("X", 100), cand("Y", 50)]}, market={**NONE, "A": True}, trend=lambda s: s != "Y")
    assert b["groups"]["A"]["positions"]["X"]["exit"] == "market exit"
    assert [s for s, x in b["groups"]["C"]["positions"].items() if x["exit"]] == ["Y"]
    tr, sk = go(b, "2027-01-05", {"X": 100, "Y": 50}, {"C": [cand("Y", 50)]})
    assert [(t["group"], t["symbol"]) for t in tr] == [("A", "X"), ("C", "Y")] and sk[0]["reason"] == "sold in this group today"


def test_unavailable_sale_waits_and_unavailable_buy_is_skipped():
    b = book()
    go(b, "2027-01-04", {"X": 100}, {"C": [cand("X", 100)]}, trend=lambda s: False)
    assert go(b, "2027-01-05", {}, {"C": [cand("Z", 10)]})[0] == []                     # neither trades
    assert go(b, "2027-01-06", {"X": (95, 95, 95, 95), "Z": (12, 12, 12, 12)}, {"C": [cand("Z", 10)]})[0] == []  # locked at circuits
    assert [t["side"] for t in go(b, "2027-01-07", {"X": 90})[0]] == ["SELL"]


def test_slots_cash_and_separate_groups():
    b = book()
    names = [f"S{i}" for i in range(9)]
    tr, sk = go(b, "2027-01-04", {s: 10 for s in names}, {"C": [cand(s, 10) for s in names]})
    assert len(tr) == 5 and all(k["reason"] == "no free slot" for k in sk)
    C = b["groups"]["C"]
    assert C["cash"] >= 0 and b["groups"]["A"]["cash"] == 50_000
    assert max(t["value"] for t in tr) <= 150_000 / 5
    assert b["equity"] == pytest.approx(sum(G["cash"] for G in b["groups"].values()) + sum(x["qty"] * x["last"] for _, _, x in B.positions(b)))


def test_split_keeps_value_and_levels():
    b = book()
    go(b, "2027-01-04", {"X": 100}, {"C": [cand("X", 100)]})
    before = b["groups"]["C"]["positions"]["X"]["qty"]
    B.corporate_action(b, "X", 0.2)
    x = b["groups"]["C"]["positions"]["X"]
    assert (x["qty"], x["entry"], x["peak"], x["last"]) == (before * 5, 20, 20, 20)
    go(b, "2027-01-05", {"X": 20.2})
    assert not x["exit"]


def test_a_session_is_never_booked_twice():
    b = book()
    go(b, "2027-01-04", {})
    with pytest.raises(ValueError):
        go(b, "2027-01-04", {})


# ---------------------------------------------------------------- data

@pytest.mark.parametrize("text,factor", [("BONUS 1:1", 0.5), ("FVSPLT FRM RS 10 TO RS 2", 0.2), ("FVSPLT FRM RS 5 TO RE 1", 0.2), ("INTERIM DIVIDEND - RS 5", None),
                                         ("BONUS 2:1 / FVSPLT FRM RS 10 TO RS 5", 1 / 6)])
def test_split_and_bonus_wording(text, factor):
    assert D.purpose_factor(text) == (factor if factor is None else pytest.approx(factor))


def test_rename_chain():
    import pandas as pd
    r = pd.DataFrame([("A", "B", "2025-01-01"), ("B", "C", "2026-01-01")], columns=["old", "new", "date"])
    assert D.renamed("A", "2024-06-01", r) == "C" and D.renamed("A", "2025-06-01", r) == "A" and D.renamed("B", "2025-06-01", r) == "C"
