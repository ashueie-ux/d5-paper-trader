"""Everything D5 knows at a session's close: indicators, breakouts, retests, breadth, index gates, ranked candidates.

Nothing here looks ahead. Session t uses data up to and including t's close; orders follow at the next open.
Rules come from config/d5-rules.json (or a copy with a challenger's change), never from this file.
"""
from collections import defaultdict

import numpy as np
import pandas as pd

GROUPS = "ABCDE"


def ema(a, n):
    """EMA down each column, seeded with the simple mean of the first n values. Columns must start at row 0."""
    out = np.full_like(a, np.nan)
    if len(a) < n:
        return out
    out[n - 1] = a[:n].mean(axis=0)  # NaN when a column is shorter than n
    k = 2 / (n + 1)
    for i in range(n, len(a)):
        out[i] = out[i - 1] + k * (a[i] - out[i - 1])
    return out


def sma(x, n):
    return pd.Series(x).rolling(n).mean().to_numpy()


def shift(a, n):
    out = np.full_like(a, np.nan)
    out[n:] = a[:-n] if n else a
    return out


class Signals:
    def __init__(self, panel, rules):
        self.p, self.rules = panel, rules
        T, N = panel.traded.shape
        # compact view: row k is each stock's own k-th session, so lookbacks count stock sessions, not calendar ones
        self.count = panel.traded.sum(axis=0)
        K = int(self.count.max())
        self.order = np.argsort(~panel.traded, axis=0, kind="stable")[:K]      # market session of each stock session
        blank = np.arange(K)[:, None] >= self.count
        pack = lambda a: np.where(blank, np.nan, np.take_along_axis(a, self.order, axis=0))
        c, h, l, v = (pack(panel.adj[k]) for k in ("close", "high", "low", "volume"))
        self.pos = np.cumsum(panel.traded, axis=0) - 1                          # stock session at or before each market session
        self.c, self.h, self.l = c, h, l

        e50, e200 = ema(c, 50), ema(c, 200)
        roll = lambda a, n: pd.DataFrame(a).rolling(n)
        self.e200 = e200
        with np.errstate(invalid="ignore", divide="ignore"):
            self.trend = (c > e200) & (e50 > e200) & (e200 > shift(e200, 20))
            self.H = shift(roll(h, 250).max().to_numpy(), 1)
            avg = shift(roll(v, 50).mean().to_numpy(), 1)
            self.volx = v / avg
            self.breakout = (c > self.H) & (v >= rules_volume(rules) * avg) & self.trend
            self.r63, self.r126 = c / shift(c, 63) - 1, c / shift(c, 126) - 1
            self.mean = (self.r63 + self.r126) / 2
            daily = c / shift(c, 1) - 1
            self.vol = np.fmax(0.005, roll(daily, 63).std(ddof=1).to_numpy())
            self.vol[np.isnan(self.r63)] = np.nan
            self.score = self.mean / self.vol
        self._gates()
        self._setups()
        self._pools = {}

    # ---------------------------------------------------------------- market

    def _gates(self):
        x = self.p.index
        self.sma = {g: tuple(sma(x, n) for n in self.rules["groups"][g]["index_sma"]) for g in GROUPS}
        with np.errstate(invalid="ignore"):
            self.gate = {g: (x > a) | (x > b) for g, (a, b) in self.sma.items()}
            self.market_exit = {g: (x <= a) & (x <= b) for g, (a, b) in self.sma.items()}

    def refresh_session(self, t):
        """The pool in force on session t was chosen at the first session of the latest January or July."""
        d = self.p.dates
        months = self.rules["universe"]["refresh_months"]
        for i in range(t, 0, -1):
            if int(d[i][5:7]) in months and d[i][:7] != d[i - 1][:7]:
                return i
        return None

    def rank_pool(self, i):
        """Top stocks by median traded value over the sessions before i. No trading counts as zero."""
        u = self.rules["universe"]
        n = u["previous_market_sessions"]
        if i < n:
            return []
        value = np.nan_to_num(self.p.raw["close"][i - n:i] * self.p.raw["volume"][i - n:i])
        med = np.median(value, axis=0)
        best = sorted(np.flatnonzero(med > 0), key=lambda j: (-med[j], self.p.syms[j]))[:u["top_n"]]
        return [self.p.syms[j] for j in best]

    def pool(self, t):
        i = self.refresh_session(t)
        if i is None:
            return set()
        key = self.p.dates[i][:7]
        if key not in self._pools:
            self._pools[key] = set(self.rank_pool(i))
        return self._pools[key]

    def freeze_pool(self, key, symbols):
        self._pools[key] = set(symbols)

    def breadth(self, t):
        """(above, counted) among pool members trading on t that have a valid 200-day EMA."""
        js = [self.p.col[s] for s in self.pool(t) if s in self.p.col]
        js = np.array([j for j in js if self.p.traded[t, j]], int)
        if not len(js):
            return 0, 0
        k = self.pos[t, js]
        e, c = self.e200[k, js], self.c[k, js]
        ok = ~np.isnan(e)
        return int((c[ok] > e[ok]).sum()), int(ok.sum())

    # ---------------------------------------------------------------- setups

    def _setups(self):
        r = self.rules["retest"]
        first, last = r["sessions_after_breakout"]
        cut, touch = r.get("cancel_ratio", 0.97), r.get("touch_ratio", 1.03)
        self.setups, self.retests = [], defaultdict(list)
        for b, j in zip(*np.nonzero(self.breakout)):
            H, n = self.H[b, j], self.count[j]
            s = {"symbol": self.p.syms[j], "H": H, "k": int(b), "broke": int(self.order[b, j]), "status": "WATCH", "end": None, "volx": float(self.volx[b, j])}
            for k in range(b + first, min(b + last, n - 1) + 1):
                if self.c[k, j] < cut * H:
                    s["status"] = "CANCELLED"
                elif self.l[k, j] <= touch * H and self.c[k, j] >= H:
                    s["status"] = "RETESTED"
                    self.retests[int(self.order[k, j])].append(s)
                elif k == b + last:
                    s["status"] = "EXPIRED"
                else:
                    continue
                s["end"] = int(self.order[k, j])
                break
            self.setups.append(s)

    def state_at(self, s, t):
        """Status of a setup as it stood at the close of session t."""
        if s["broke"] > t:
            return None
        return s["status"] if s["end"] is not None and s["end"] <= t else "WATCH"

    def watching(self, t):
        out = []
        for s in self.setups:
            if self.state_at(s, t) == "WATCH":
                j = self.p.col[s["symbol"]]
                k = self.pos[t, j]
                out.append({"symbol": s["symbol"], "H": s["H"], "broke": self.p.dates[s["broke"]], "age": int(k - s["k"]), "volx": s["volx"],
                            "close": self.c[k, j], "away": self.c[k, j] / s["H"] - 1})
        return sorted(out, key=lambda x: x["away"])

    # ---------------------------------------------------------------- decisions

    def metrics(self, sym, t):
        j = self.p.col[sym]
        k = self.pos[t, j]
        return {n: float(getattr(self, n)[k, j]) for n in ("r63", "r126", "mean", "vol", "score", "e200")} \
            | {"close": float(self.p.raw["close"][self.order[k, j], j])}

    def above_trend_exit(self, sym, t):
        """False when the stock closed below its 200-day EMA on its latest session."""
        j = self.p.col[sym]
        k = self.pos[t, j]
        return not self.c[k, j] < self.e200[k, j]

    def group_filter(self, g, m):
        f = self.rules["groups"][g]["filter"]
        x = m[{"mean_return": "mean", "volatility": "vol", "score": "score"}[f["metric"]]]
        return x > f["value"] if f["operator"] == ">" else x <= f["value"]

    def decide(self, t):
        """Decisions on every first retest completed at the close of t.

        Returns ({group: ranked candidates}, [decision records]).
        """
        up, counted = self.breadth(t)
        limit = self.rules["retest"].get("min_breadth", 0.50)
        broad = counted > 0 and up / counted > limit
        pool, cands, records = self.pool(t), {g: [] for g in GROUPS}, []
        for s in {x["symbol"]: x for x in self.retests.get(t, [])}.values():
            sym, j = s["symbol"], self.p.col[s["symbol"]]
            m = self.metrics(sym, t)
            H = s["H"] * m["close"] / self.c[self.pos[t, j], j]  # as quoted that day
            common = []
            if sym not in pool:
                common.append("not in the 500-stock pool")
            if not self.trend[self.pos[t, j], j]:
                common.append("trend check failed")
            if not broad:
                common.append(f"breadth {up}/{counted}, needs more than {limit:.0%}")
            missing = any(np.isnan(m[k]) for k in ("r63", "r126", "vol", "e200"))
            for g in GROUPS:
                why = list(common)
                if missing:
                    verdict, why = "DATA REQUIRED", ["not enough history"]
                else:
                    if not self.gate[g][t]:
                        why.append("Nifty 500 below both averages")
                    if not self.group_filter(g, m):
                        f = self.rules["groups"][g]["filter"]
                        why.append(f"{f['metric'].replace('_', ' ')} not {f['operator']} {f['value']}")
                    verdict = "SKIP" if why else "ENTRY CANDIDATE"
                rec = {"date": self.p.dates[t], "symbol": sym, "group": g, "decision": verdict, "H": H, "broke": self.p.dates[s["broke"]],
                       "why": "; ".join(why) or "first retest, all checks passed", **{k: m[k] for k in ("close", "r126", "mean", "vol", "score")}}
                records.append(rec)
                if verdict == "ENTRY CANDIDATE":
                    cands[g].append(rec)
        for g in GROUPS:
            key = {"score": "score", "R126": "r126"}[self.rules["groups"][g]["rank"]]
            cands[g].sort(key=lambda c: (-c[key], c["symbol"]))
            for i, c in enumerate(cands[g], 1):
                c["rank"] = i
        return cands, records


def rules_volume(rules):
    return rules["breakout"].get("volume_multiple", 2.0)
