"""NSE daily prices: download, corporate actions and the price panel.

Raw prices are kept exactly as NSE published them. Split, bonus and demerger factors live in data/adjustments.csv
and are applied when the panel is loaded.
"""
import csv, io, re, time, urllib.error, urllib.request, zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DAILY = ROOT / "data" / "daily"
INDEX = ROOT / "data" / "index.csv"          # date, nifty500, source
ADJ = ROOT / "data" / "adjustments.csv"      # symbol, date, factor, kind, source
RENAMES = ROOT / "data" / "renames.csv"      # old, new, date
ETFS = ROOT / "data" / "etfs.txt"            # symbols that are funds, not equities
NSE = "https://nsearchives.nseindia.com"
FIRST = date(2024, 1, 1)                     # long enough for a settled 200-day EMA
FIELDS = ["open", "high", "low", "close", "volume"]


class DataError(Exception):
    """Data is missing or wrong. The run must stop without trading."""


def get(url, tries=4):
    """Bytes, or None for a 404. Anything else raises DataError after the retries."""
    err = None
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            err = e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            err = e
        time.sleep(2 ** k)
    raise DataError(f"Could not download {url}: {err}")


# ---------------------------------------------------------------- daily files

def parse_bars(raw, day):
    """One session of equity bars, or None when the file belongs to another date (NSE repeats Friday's file on weekends)."""
    if not raw or not raw.startswith(b"SYMBOL"):
        return None
    d = pd.read_csv(io.BytesIO(raw), skipinitialspace=True, low_memory=False, keep_default_na=False)
    d.columns = [c.strip() for c in d.columns]
    if pd.to_datetime(d.DATE1.iloc[0].strip(), format="%d-%b-%Y").date() != day:
        return None
    d = d[d.SERIES.str.strip().isin(["EQ", "BE", "BZ"])]
    out = pd.DataFrame({"symbol": d.SYMBOL.str.strip(), "open": d.OPEN_PRICE, "high": d.HIGH_PRICE, "low": d.LOW_PRICE,
                        "close": d.CLOSE_PRICE, "volume": d.TTL_TRD_QNTY})
    out[FIELDS] = out[FIELDS].apply(pd.to_numeric, errors="coerce")
    out = out[(out[FIELDS] > 0).all(axis=1) & ~out.symbol.str.contains(r"-RE\d*$")]
    if len(out) < 1000:
        raise DataError(f"NSE's file for {day} has only {len(out)} stocks")
    return out.sort_values("volume", ascending=False).drop_duplicates("symbol").sort_values("symbol")


def parse_index(raw, day):
    if not raw:
        return None
    ix = pd.read_csv(io.BytesIO(raw)).set_index("Index Name")
    if pd.to_datetime(ix["Index Date"].iloc[0], dayfirst=True).date() != day:
        return None
    return float(ix["Closing Index Value"]["Nifty 500"])


def read_index():
    return pd.read_csv(INDEX) if INDEX.exists() else pd.DataFrame(columns=["date", "nifty500", "source"])


def save_index(rows):
    pd.concat([read_index(), pd.DataFrame(rows, columns=["date", "nifty500", "source"])]).drop_duplicates("date", keep="first") \
        .sort_values("date").to_csv(INDEX, index=False)


def update(until, workers=12):
    """Download every session that is not on disk. Returns (sessions stored, sessions whose index close is missing)."""
    DAILY.mkdir(parents=True, exist_ok=True)
    known = [date.fromisoformat(d) for d in read_index().date]
    last = max(known, default=FIRST - timedelta(1))
    days = [d for d in known if d >= FIRST] + [last + timedelta(i) for i in range(1, (until - last).days + 1)]
    days = [d for d in days if not (DAILY / f"{d}.pkl").exists()]

    def one(d):
        bars = parse_bars(get(f"{NSE}/products/content/sec_bhavdata_full_{d:%d%m%Y}.csv"), d)
        if bars is None:
            if d in known:
                raise DataError(f"NSE's price file for {d} is missing, but {d} was a trading day")
            return None
        bars.to_pickle(DAILY / f"{d}.pkl")
        if d in known:
            return None
        v = parse_index(get(f"{NSE}/content/indices/ind_close_all_{d:%d%m%Y}.csv"), d)
        return (str(d), v, "NSE")
    ix = read_index()
    for r in ix[ix.source != "NSE"].tail(5).itertuples():  # swap a stand-in close for the official one once NSE publishes it
        d = date.fromisoformat(r.date)
        v = parse_index(get(f"{NSE}/content/indices/ind_close_all_{d:%d%m%Y}.csv"), d) if (until - d).days < 10 else None
        if v:
            ix.loc[r.Index, ["nifty500", "source"]] = [v, "NSE"]
            ix.to_csv(INDEX, index=False)
    with ThreadPoolExecutor(workers) as ex:
        new = [r for r in ex.map(one, days) if r]
    if any(v for _, v, _ in new):
        save_index([r for r in new if r[1]])
    return sessions(), [d for d in map(str, sessions()) if d not in set(read_index().date)]


def sessions():
    return [date.fromisoformat(p.stem) for p in sorted(DAILY.glob("*.pkl"))]


# ---------------------------------------------------------------- corporate actions

def purpose_factor(text):
    """Price factor of a split or bonus from NSE's wording, else None. 'BONUS 1:1' gives 0.5."""
    t, f = str(text).upper(), 1.0
    m = re.search(r"BON\w*\s*-?\s*(\d+)\s*:\s*(\d+)", t)
    if m:
        f *= int(m[2]) / (int(m[1]) + int(m[2]))
    m = re.search(r"(?:FV|SPL|SUB|CONS)[^:]*?R[SE]\.?\s?(\d+(?:\.\d+)?)[/\- ]*\s?TO\s?R[SE]\.?\s?(\d+(?:\.\d+)?)", t)
    if m:
        f *= float(m[2]) / float(m[1])
    return None if f == 1.0 else f


def parse_actions(raw):
    """{(symbol, ex-date): (factor, wording)} from one of NSE's daily corporate-action lists."""
    d = pd.read_csv(io.BytesIO(raw), dtype=str, encoding="latin-1", keep_default_na=False, on_bad_lines="skip")
    d.columns = [c.strip().upper() for c in d.columns]
    if not {"SYMBOL", "EX_DT", "PURPOSE"} <= set(d.columns):
        raise DataError("NSE's corporate-action list has changed its layout")
    found = {}
    for sym, ex, why in zip(d.SYMBOL.str.strip(), d.EX_DT.str.strip(), d.PURPOSE.str.strip()):
        f, when = purpose_factor(why), pd.to_datetime(ex, format="%d/%m/%Y" if "/" in ex else "%Y-%m-%d", errors="coerce")
        if f and not pd.isna(when):
            found.setdefault((sym, str(when.date())), {})[why] = f
    return {k: (float(np.prod(list(e.values()))), " and ".join(sorted(e))) for k, e in found.items()}


def nse_lists(day):
    """Corporate actions and the fund (ETF) symbols in NSE's daily report bundle for `day`."""
    raw = get(f"{NSE}/archives/equities/bhavcopy/pr/PR{day:%d%m%y}.zip")
    if not raw:
        return {}, set()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names = {n.lower().split("/")[-1][:3]: n for n in z.namelist()}
        bc = next((z.read(n) for k, n in names.items() if k.startswith("bc")), None)
        etf = z.read(names["etf"]) if "etf" in names else None
    return parse_actions(bc) if bc else {}, parse_etfs(etf)


def parse_etfs(raw):
    if not raw:
        return set()
    d = pd.read_csv(io.BytesIO(raw), dtype=str, encoding="latin-1", keep_default_na=False, on_bad_lines="skip")
    d.columns = [c.strip().upper() for c in d.columns]
    return {s.strip() for s in d.SYMBOL if s.strip()} if "SYMBOL" in d else set()


def read_adjustments():
    return pd.read_csv(ADJ, dtype={"date": str}) if ADJ.exists() else pd.DataFrame(columns=["symbol", "date", "factor", "kind", "source"])


def set_adjustments(rows):
    """rows: (symbol, date, factor, kind, source). A new row replaces the old one for the same symbol and date."""
    d = pd.concat([read_adjustments(), pd.DataFrame(rows, columns=["symbol", "date", "factor", "kind", "source"])])
    d.drop_duplicates(["symbol", "date"], keep="last").sort_values(["date", "symbol"]).to_csv(ADJ, index=False)


def read_etfs():
    return set(ETFS.read_text().split()) if ETFS.exists() else set()


def add_etfs(symbols):
    ETFS.write_text("\n".join(sorted(read_etfs() | set(symbols))) + "\n")


def refresh_renames():
    raw = get(f"{NSE}/content/equities/symbolchange.csv")
    rows = [r for r in csv.reader(io.StringIO(raw.decode("latin-1"))) if len(r) >= 4] if raw else []
    if rows:
        d = pd.DataFrame([(r[-3].strip(), r[-2].strip(), r[-1].strip()) for r in rows], columns=["old", "new", "date"])
        d["date"] = pd.to_datetime(d.date, format="%d-%b-%Y", errors="coerce")
        d[d.date >= "2020-01-01"].sort_values(["date", "old"]).to_csv(RENAMES, index=False, date_format="%Y-%m-%d")


def read_renames():
    return pd.read_csv(RENAMES, keep_default_na=False) if RENAMES.exists() else pd.DataFrame(columns=["old", "new", "date"])


def rename_map(when, renames):
    """Today's name for every symbol that has changed since `when`. Chains of changes are followed."""
    m = {}
    for r in renames[renames.date.astype(str) > str(when)].iloc[::-1].itertuples():  # latest first
        m[r.old] = m.get(r.new, r.new)
    return m


def renamed(symbol, when, renames):
    return rename_map(when, renames).get(symbol, symbol)


# ---------------------------------------------------------------- panel

class Panel:
    """Dates x symbols arrays. `raw[...]` are as traded; `adj[...]` are adjusted for splits, bonuses and demergers."""

    def __init__(self, dates, syms, raw, index, adjustments=None):
        self.dates = [str(pd.Timestamp(d).date()) for d in dates]
        self.syms, self.raw = list(syms), raw
        self.col = {s: j for j, s in enumerate(self.syms)}
        self.index = np.asarray(index, float)
        self.traded = ~np.isnan(raw["close"])
        f = np.ones_like(raw["close"])
        when = np.array(self.dates)
        for a in ([] if adjustments is None else adjustments.itertuples()):
            j = self.col.get(a.symbol)
            t = int(np.searchsorted(when, str(a.date)))
            if j is not None and a.factor != 1 and 0 < t < len(when):
                f[:t, j] *= a.factor
        self.adj = {k: v * f if k != "volume" else v / f for k, v in raw.items()}

    def bars(self, t):
        """symbol -> (open, high, low, close) as traded on session t."""
        o, h, l, c = (self.raw[k][t] for k in FIELDS[:4])
        return {self.syms[j]: (float(o[j]), float(h[j]), float(l[j]), float(c[j])) for j in np.flatnonzero(self.traded[t])}


def build_panel(frames, days, index, renames, etfs, adjustments):
    """frames: one bars table per day. Symbols are carried forward to today's names."""
    changes, seen, parts = sorted(renames.date.astype(str)), {}, []
    for d, x in zip(days, frames):
        n = sum(c > str(d) for c in changes)
        if n not in seen:
            seen[n] = rename_map(d, renames)
        x = x.assign(symbol=x.symbol.map(lambda s, m=seen[n]: m.get(s, s))).drop_duplicates("symbol") if n else x
        parts.append(x.assign(date=str(d)))
    long = pd.concat(parts)
    long = long[~long.symbol.isin(etfs)]
    di, dates = pd.factorize(long.date, sort=True)
    si, syms = pd.factorize(long.symbol, sort=True)
    raw = {}
    for k in FIELDS:
        a = np.full((len(dates), len(syms)), np.nan)
        a[di, si] = long[k].to_numpy(float)
        raw[k] = a
    return Panel(dates, syms, raw, index, adjustments)


def load():
    days = sessions()
    ix = read_index().set_index("date").nifty500.reindex([str(d) for d in days])
    if ix.isna().any():
        raise DataError(f"Nifty 500 close missing for {', '.join(ix.index[ix.isna()])}")
    return build_panel([pd.read_pickle(DAILY / f"{d}.pkl") for d in days], days, ix.values, read_renames(), read_etfs(), read_adjustments())


def gaps(p, first=0):
    """Overnight jumps beyond exchange price bands that no recorded action explains: (symbol, date, opening ratio)."""
    out = []
    for j, s in enumerate(p.syms):
        k = np.flatnonzero(p.traded[:, j])
        if len(k) < 7:
            continue
        g = p.adj["open"][k[1:], j] / p.adj["close"][k[:-1], j]
        hit = ((g < 0.785) | (g > 1.45)) & (np.arange(len(g)) > 5)
        out += [(s, p.dates[k[i + 1]], float(g[i])) for i in np.flatnonzero(hit) if k[i + 1] >= first]
    return out


def reconcile(p, actions):
    """Turn NSE's announced actions into adjustment rows, checked against the actual opening jump. Returns (rows, notes)."""
    ren, rows, notes = read_renames(), [], []
    have = {(r.symbol, r.date): r.factor for r in read_adjustments().itertuples()}
    for (sym, ex), (f, words) in sorted(actions.items()):
        sym = renamed(sym, ex, ren)
        j, t = p.col.get(sym), int(np.searchsorted(np.array(p.dates), ex))
        if j is None or not 0 < t < len(p.dates) or not p.traded[t:, j].any() or not p.traded[:t, j].any():
            continue
        if abs(have.get((sym, ex), 0) / f - 1) <= 0.001:
            continue
        first = t + int(np.argmax(p.traded[t:, j]))
        jump = p.raw["open"][first, j] / p.raw["close"][np.flatnonzero(p.traded[:t, j])[-1], j]
        if abs(np.log(jump / f)) < 0.35:
            rows.append((sym, ex, f, "split", f"NSE: {words}"))
        elif (sym, ex) not in have:
            notes.append(f"{sym} {ex}: NSE says {words} (factor {f:.4g}) but the price opened at {jump:.4g} of the last close. Not applied.")
    return rows, notes
