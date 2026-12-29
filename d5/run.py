"""Commands the scheduled jobs run. AGENTS.md says when each one is used.

  python3 -m d5.run fetch                       download prices; list what needs a decision or a cross-check
  python3 -m d5.run index-close DATE VALUE SRC  give a Nifty 500 close that NSE has not published yet
  python3 -m d5.run mark-gap SYMBOL DATE KIND   record a price jump in a held stock as "demerger" or "real"
  python3 -m d5.run verify FILE                 compare connector closes {"SYMBOL": close} with NSE's daily file
  python3 -m d5.run close                       process every new session, then write the dashboard and the email
  python3 -m d5.run symbols                     stocks the live jobs need prices for
  python3 -m d5.run live FILE open|midday       compare live prices with the plan and the holdings
  python3 -m d5.run review                      paper results of every book, and promotion checks
  python3 -m d5.run add-challenger ID --set groups.C.trail=0.2 --why TEXT
  python3 -m d5.run retire ID --why TEXT
"""
import argparse, copy, csv, json, sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

from . import book as B, data as D, report
from .crew import say
from .signals import GROUPS, Signals

ROOT = D.ROOT
STATE, OUT, CONFIG = ROOT / "state", ROOT / "out", ROOT / "config"
IST = ZoneInfo("Asia/Kolkata")


def read(path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def write(path, obj):
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False) + "\n")


def nice(d):
    return f"{date.fromisoformat(d):%-d %b %Y}"


def log(name, rows):
    """Append rows to state/<name>.csv. Ledger files only ever grow."""
    if rows:
        path = STATE / f"{name}.csv"
        new = not path.exists()
        with open(path, "a", newline="") as f:
            w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
            if new:
                w.writeheader()
            w.writerows(rows)


def settings():
    return read(CONFIG / "settings.json")


def books(live=True):
    return [b for b in read(CONFIG / "books.json")["books"] if not (live and b.get("retired"))]


def rules_for(b):
    """The D5 rules with this book's changes. The champion has none."""
    r = copy.deepcopy(read(CONFIG / "d5-rules.json"))
    for path, value in b["set"].items():
        *head, last = path.split(".")
        x = r
        for k in head:
            x = x[k]
        x[last] = value
    return r


def next_session(last):
    off = set(read(CONFIG / "holidays.json")["holidays"])
    now = datetime.now(IST)
    d = max(date.fromisoformat(last) + timedelta(1), now.date() + timedelta(now.hour >= 16))
    while d.weekday() > 4 or str(d) in off:
        d += timedelta(1)
    return str(d)


def load_book(b, cfg):
    s = read(STATE / f"book-{b['id']}.json")
    if s is None:
        s = B.new_book(b["id"], rules_for(b), cfg["capital"], b["created"])
        s["set"] = b["set"]
    if s["set"] != b["set"]:
        raise SystemExit(f"{b['id']}: its rules in config differ from the ones its ledger started with. Changed rules need a new ID.")
    return s


def held(cfg):
    out = {}
    for b in books():
        for _, s, x in B.positions(load_book(b, cfg)):
            out[s] = min(out.get(s, x["entry_date"]), x["entry_date"])
    return out


def signals(p, rules, pools):
    s = Signals(p, rules)
    ren = D.read_renames()
    for key, x in pools.items():
        m = D.rename_map(x["frozen"], ren)
        s.freeze_pool(key, [m.get(v, v) for v in x["symbols"]])
    return s


# ---------------------------------------------------------------- evening

def fetch():
    cfg, now = settings(), datetime.now(IST)
    say("collector", "working", "Downloading NSE daily files")
    D.refresh_renames()
    days, missing = D.update(now.date())
    new_lists = [d for d in days[-10:]]
    actions = {}
    for d in new_lists:
        a, etfs = D.nse_lists(d)
        actions.update(a)
        D.add_etfs(etfs)
    if missing:
        say("collector", "working", f"Prices are in, but the Nifty 500 close is not published yet for {', '.join(missing)}")
        for d in missing:
            print(f"INDEX MISSING: get the Nifty 500 close for {d} from the NSE connector (or Groww), run index-close {d} VALUE NSE-connector|Groww, then run fetch again")
        sys.exit(3)
    p = D.load()
    n = p.traded.sum(axis=1)
    say("collector", "done", f"{n[-1]:,} stocks for {nice(p.dates[-1])}, {len(p.dates)} sessions of history")

    say("auditor", "working", "Checking completeness, splits and price jumps")
    if n[-1] < 0.9 * np.median(n[-22:-1]):
        raise D.DataError(f"Only {n[-1]} stocks for {p.dates[-1]}, usually about {int(np.median(n[-22:-1]))}")
    rows, notes = D.reconcile(p, actions)
    booked = {tuple(k.split()) for b in books() for k in load_book(b, cfg)["applied"]}
    late = [r for r in rows if r[:2] in booked]
    notes += [f"{r[0]} {r[1]}: NSE now gives factor {r[2]:.4g}, but another factor is already booked. Not changed." for r in late]
    rows = [r for r in rows if r not in late]
    D.set_adjustments(rows)
    p, mine, ask, auto = D.load(), held(cfg), [], []
    known = {(r.symbol, r.date): r for r in D.read_adjustments().itertuples()}
    for s, d, f in D.gaps(p):
        k = known.get((s, d))
        if k is not None and k.kind == "real":
            continue
        if s in mine and d > mine[s] and k is None:
            ask.append((s, d, f))
        elif (s, d) not in booked:
            auto.append((s, d, f * (k.factor if k is not None else 1), "gap", "jump beyond price bands, cause not checked"))
    D.set_adjustments(auto)
    for s, d, f in ask:
        print(f"DECIDE: held stock {s} opened {f - 1:+.1%} on {d}. Find out why, then run mark-gap {s} {d} demerger|real")
    write(OUT / "notes.json", notes)
    say("auditor", "working", f"{len(rows)} corporate actions applied, {len(auto)} unexplained jumps adjusted, {len(ask)} waiting for a decision")
    sig = signals(D.load(), rules_for(books()[0]), read(STATE / "pools.json", {}))
    T = len(p.dates) - 1
    todo = list(dict.fromkeys([*mine, *(x["symbol"] for x in sig.retests.get(T, [])), *(x["symbol"] for x in sig.setups if x["broke"] == T)]))
    if todo:
        print(f"VERIFY closes for {p.dates[-1]}: {' '.join(todo[:50])}")


def index_close(day, value, source):
    if source not in ("NSE-connector", "Groww"):
        raise SystemExit("Source must be NSE-connector or Groww")
    last = float(D.read_index().nifty500.iloc[-1])
    if abs(float(value) / last - 1) > 0.15:
        raise SystemExit(f"{value} is too far from the last close {last}")
    D.save_index([(day, float(value), source)])


def mark_gap(symbol, day, kind):
    f = [g for s, d, g in D.gaps(D.load()) if (s, d) == (symbol, day)]
    if not f or kind not in ("demerger", "real"):
        raise SystemExit("No unexplained jump for that stock and date, or the kind is not demerger or real")
    D.set_adjustments([(symbol, day, f[0] if kind == "demerger" else 1.0, kind, "checked by the Data Auditor")])
    say("auditor", "working", f"{symbol}: the jump on {day} is a {'demerger' if kind == 'demerger' else 'real price move'}")


def verify(path):
    p, got = D.load(), read(Path(path), {})
    bad = [f"{s}: connector says {v}, NSE's file says {p.raw['close'][-1, p.col[s]]:.2f}" for s, v in got.items()
           if s in p.col and v and not abs(v / p.raw["close"][-1, p.col[s]] - 1) <= 0.005]
    write(OUT / "notes.json", read(OUT / "notes.json", []) + bad)
    say("auditor", "working", f"Cross-checked {len(got)} closes with the NSE connector, {len(bad)} differ")


def close():
    cfg, ctl = settings(), read(CONFIG / "control.json")
    p, adj = D.load(), D.read_adjustments()
    T = len(p.dates) - 1
    open_gaps = [g for g in D.gaps(p) if g[0] in held(cfg) and g[1] > held(cfg)[g[0]]]
    known = {(r.symbol, r.date) for r in adj.itertuples()}
    open_gaps = [g for g in open_gaps if (g[0], g[1]) not in known]
    if open_gaps:
        raise D.DataError(f"Unexplained jump in held stock {open_gaps[0][0]} on {open_gaps[0][1]}. Decide it with mark-gap first.")
    say("auditor", "done", f"Data for {nice(p.dates[T])} accepted")
    alerts = read(OUT / "notes.json", [])

    pools = read(STATE / "pools.json", {})
    lead = books()[0]
    sig = signals(p, rules_for(lead), pools)
    i = sig.refresh_session(T)
    key = p.dates[i][:7]
    if key not in pools:
        old = set(sig.pool(i - 1))
        pools[key] = {"frozen": p.dates[i], "symbols": sorted(sig.rank_pool(i))}
        write(STATE / "pools.json", pools)
        say("universe", "done", f"New pool of {len(pools[key]['symbols'])} stocks from {nice(p.dates[i])}, {len(set(pools[key]['symbols']) - old)} of them new")
    else:
        say("universe", "done", f"{len(sig.pool(T))} stocks, chosen on {nice(p.dates[i])}. Next refresh in {'July' if key.endswith('01') else 'January'}")

    up, counted = sig.breadth(T)
    gates = {g: bool(sig.gate[g][T]) for g in GROUPS}
    share = up / counted if counted else 0
    say("market", "done", f"{share:.0%} of the pool is above its 200-day EMA. Nifty 500 gate open for {', '.join(g for g in GROUPS if gates[g]) or 'no group'}")
    fresh = [s for s in sig.setups if s["broke"] == T]
    watch = sig.watching(T)
    say("scout", "done", f"{len(fresh)} new breakouts today, {len(watch)} being followed")

    plans, traded, summaries, processed = {}, [], [], 0
    saved = read(STATE / "plan.json", {})
    for b in books():
        rules, s = rules_for(b), load_book(b, cfg)
        x = sig if b["id"] == lead["id"] else signals(p, rules, pools)
        ren = D.rename_map(s["last_date"], D.read_renames())
        for G in s["groups"].values():
            G["positions"] = {ren.get(k, k): v for k, v in G["positions"].items()}
        todo = [t for t, d in enumerate(p.dates) if d > s["last_date"]]
        for t in todo:
            day = p.dates[t]
            for a in adj[adj.symbol.isin({q for _, q, _ in B.positions(s)}) & (adj.factor != 1) & (adj.date <= day)].itertuples():
                k = f"{a.symbol} {a.date}"
                entry = min(y["entry_date"] for _, q, y in B.positions(s) if q == a.symbol)
                if entry < a.date and k not in s["applied"]:
                    B.corporate_action(s, a.symbol, a.factor, last_is_new=a.date <= s["last_date"])
                    s["applied"].append(k)
                    alerts.append(f"{a.symbol}: {a.kind} on {a.date} applied to the holding, price factor {a.factor:.4g}")
            ready = saved.get("candidates", {}).get(b["id"]) if saved.get("as_of") == p.dates[t - 1] else None
            cands = ready if ready is not None else x.decide(t - 1)[0]  # as decided that evening; recomputed only after a missed run
            tr, sk = B.step(s, rules, day, p.bars(t), cands, cfg["cost_per_side"], lambda q, t=t: x.above_trend_exit(q, t),
                            {g: bool(x.market_exit[g][t]) for g in GROUPS}, ctl["halt_buys"])
            log("trades", tr)
            log("skips", sk)
            log("equity", [{"date": day, "book": b["id"], "equity": round(s["equity"], 2), "cash": round(sum(G["cash"] for G in s["groups"].values()), 2),
                            "holdings": sum(1 for _ in B.positions(s)), "nifty500": round(float(p.index[t]), 2), **{g: round(s["groups"][g]["equity"], 2) for g in GROUPS}}])
            if b["id"] == lead["id"]:
                traded += tr
        if b["id"] == lead["id"]:
            processed = len(todo)
        cands, records = x.decide(T)
        if not s.get("decided") or s["decided"] < p.dates[T]:
            log("decisions", [{"book": b["id"], **{k: (round(v, 5) if isinstance(v, float) else v) for k, v in r.items()}} for r in records])
            s["decided"] = p.dates[T]
        plans[b["id"]] = cands
        for _, q, y in B.positions(s):
            if y["idle"] in (10, 40, 100) and todo:
                alerts.append(f"{q} has not traded for {y['idle']} sessions")
        write(STATE / f"book-{b['id']}.json", s)
        summaries.append((b, s, x, records))
    b, s, x, records = summaries[0]
    retests = {r["symbol"] for r in records}
    say("hunter", "done", f"{len(retests)} first retests today, {len({r['symbol'] for r in records if r['decision'] == 'ENTRY CANDIDATE'})} qualify for at least one group")
    exits = [(g, q, y["exit"]) for g, q, y in B.positions(s) if y["exit"]]
    say("guard", "done", f"{sum(1 for _ in B.positions(s))} positions checked, {len(exits)} to sell at the next open")
    nxt = next_session(p.dates[T])
    orders = {c["id"]: B.plan(k, rules_for(c), nxt, plans[c["id"]], cfg["cost_per_side"], ctl["halt_buys"]) for c, k, *_ in summaries}
    write(STATE / "plan.json", {"as_of": p.dates[T], "for": nxt, "candidates": plans, "orders": {k: v[0] for k, v in orders.items()}})
    buys = [o for o in orders[b["id"]][0] if o["side"] == "BUY"]
    say("trader", "done", f"{len(traded)} paper trades booked, {len(buys)} buys and {len(exits)} sales planned for {nice(nxt)}")
    if ctl["halt_buys"]:
        alerts.append("Buying is switched off. " + ctl["note"])

    say("reporter", "working", "Writing the dashboard and the email")
    alerts = list(dict.fromkeys(alerts))
    fresh_rows = [{"symbol": q["symbol"], "H": q["H"], "volx": q["volx"], "close": x.metrics(q["symbol"], T)["close"]} for q in fresh]
    report.dashboard(x, T, summaries, orders, nxt, watch, fresh_rows, traded, alerts, cfg)
    if processed or not (STATE / "equity.csv").exists():
        report.evening_email(p.dates[T], nxt, s, orders[b["id"]][0], traded, fresh_rows, len(watch), share, gates, alerts, cfg)
    else:
        print("No new session. Dashboard refreshed, no email.")
    say("reporter", "done", f"Dashboard and report ready for {nice(p.dates[T])}")


# ---------------------------------------------------------------- live prices

def live_symbols():
    cfg, plan = settings(), read(STATE / "plan.json", {"orders": {}})
    return sorted(set(held(cfg)) | {o["symbol"] for v in plan["orders"].values() for o in v})


def live(path, when):
    """Marks only. Paper trades are booked in the evening at NSE's official opening price."""
    now, cfg = datetime.now(IST), settings()
    px, good, stale = read(Path(path), {}), {}, []
    for s, v in px.items():
        if v.get("source") not in ("NSE", "Groww"):
            raise SystemExit(f"{s}: source must be NSE or Groww")
        if not v.get("ltp") or (v["source"] == "NSE" and str(v.get("time", ""))[:10] != str(now.date())):
            stale.append(s)
        else:
            good[s] = {k: v.get(k) for k in ("open", "ltp", "prev_close", "source")}
    write(ROOT / "docs" / "live.json", {"at": now.isoformat(timespec="minutes"), "when": when, "prices": good})
    plan, b = read(STATE / "plan.json"), books()[0]
    s = load_book(b, cfg)
    near = report.live_email(when, now, good, plan, s, rules_for(b), stale, b["id"], cfg)
    src = " and ".join(sorted({v["source"] for v in good.values()})) or "no source"
    say("watcher", "done", f"{'After the open' if when == 'open' else 'Midday'}: {len(good)} live prices from {src}" + (f", {len(near)} close to an exit" if near else "") + (f", {len(stale)} missing" if stale else ""))


# ---------------------------------------------------------------- improvement

def review():
    import pandas as pd
    eq = pd.read_csv(STATE / "equity.csv") if (STATE / "equity.csv").exists() else None
    tr = pd.read_csv(STATE / "trades.csv") if (STATE / "trades.csv").exists() else None
    if eq is None:
        print("No paper sessions yet")
        return {}
    res, lead = {}, books()[0]["id"]
    for b in books(live=False):
        e = eq[eq.book == b["id"]]
        if e.empty:
            continue
        base = eq[(eq.book == lead) & (eq.date >= e.date.iloc[0])].equity
        cap = settings()["capital"]
        v = np.array([cap, *e.equity])
        t = tr[(tr.book == b["id"]) & (tr.side == "SELL")] if tr is not None else []
        res[b["id"]] = {"sessions": len(e), "return": e.equity.iloc[-1] / cap - 1, "max_fall": float((1 - v / np.maximum.accumulate(v)).max()), "closed": len(t),
                        "champion_same_period": base.iloc[-1] / (cap if len(base) == len(eq[eq.book == lead]) else eq[(eq.book == lead) & (eq.date < e.date.iloc[0])].equity.iloc[-1]) - 1}
    champ = res[lead]
    for k, r in res.items():
        if k != lead:
            r["ready_to_propose"] = bool(r["sessions"] >= 63 and r["closed"] >= 30 and r["return"] > r["champion_same_period"] and r["max_fall"] <= champ["max_fall"])
    print(json.dumps(res, indent=1))
    return res


def add_challenger(bid, pairs, why):
    cfg, all_ = settings(), read(CONFIG / "books.json")
    if any(b["id"] == bid for b in all_["books"]):
        raise SystemExit(f"{bid} already exists")
    if sum(b["role"] == "challenger" and not b.get("retired") for b in all_["books"]) >= cfg["max_challengers"]:
        raise SystemExit("Retire a challenger first")
    change = {}
    for x in pairs:
        k, v = x.split("=", 1)
        change[k] = json.loads(v)
    if len(change) > 2:
        raise SystemExit("Change one setting, or two that belong together")
    new = {"id": bid, "role": "challenger", "label": bid, "created": read(STATE / "plan.json")["as_of"], "set": change, "why": why}
    base = read(CONFIG / "d5-rules.json")
    optional = {"breakout.volume_multiple", "retest.cancel_ratio", "retest.touch_ratio", "retest.min_breadth"}
    for path in change:
        x = base
        for k in path.split("."):
            if path not in optional and (not isinstance(x, dict) or k not in x):
                raise SystemExit(f"{path} is not a D5 setting")
            x = x.get(k) if isinstance(x, dict) else None
    all_["books"].append(new)
    write(CONFIG / "books.json", all_)
    log("improvements", [{"date": new["created"], "id": bid, "event": "started", "change": json.dumps(change), "why": why}])
    say("improver", "done", f"Started test {bid}: {why}")


def retire(bid, why):
    all_ = read(CONFIG / "books.json")
    b = next((b for b in all_["books"] if b["id"] == bid and b["role"] == "challenger"), None)
    if not b:
        raise SystemExit("Only a challenger can be retired")
    b["retired"] = str(datetime.now(IST).date())
    write(CONFIG / "books.json", all_)
    log("improvements", [{"date": b["retired"], "id": bid, "event": "retired", "change": json.dumps(b["set"]), "why": why}])
    say("improver", "done", f"Retired test {bid}: {why}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    add = lambda name, *args: [c := sub.add_parser(name), [c.add_argument(x) for x in args]][0]
    for name in ("fetch", "close", "symbols", "review"):
        add(name)
    add("index-close", "day", "value", "source"), add("mark-gap", "symbol", "day", "kind"), add("verify", "file")
    v = add("live", "file")
    v.add_argument("when", choices=["open", "midday"])
    c = add("add-challenger", "id")
    c.add_argument("--set", action="append", required=True), c.add_argument("--why", required=True)
    add("retire", "id").add_argument("--why", required=True)
    a = ap.parse_args()
    try:
        {"fetch": fetch, "close": close, "review": review, "symbols": lambda: print(" ".join(live_symbols()) or "NONE"),
         "index-close": lambda: index_close(a.day, a.value, a.source), "mark-gap": lambda: mark_gap(a.symbol, a.day, a.kind), "verify": lambda: verify(a.file),
         "live": lambda: live(a.file, a.when), "add-challenger": lambda: add_challenger(a.id, a.set, a.why), "retire": lambda: retire(a.id, a.why)}[a.cmd]()
    except D.DataError as e:
        say("auditor" if a.cmd == "close" else "collector", "failed", f"Stopped, nothing was traded: {e}")
        sys.exit(2)


if __name__ == "__main__":
    main()
