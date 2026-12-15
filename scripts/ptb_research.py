"""Research harness for the Pay the Bills strategies (custom_strategies/pay_the_bills.py).

Runs the registered target-weight strategies through the repo's own engine
(helpers.target_weight_portfolio.simulate_target_weights, settled_only mode,
the same call main.py makes) with parameter overrides, and scores each run
against the two task requirements:

  R1  CAGR - cash CAGR >= 2.0%/yr after costs, against BOTH cash series:
      BIL (the investable cash sleeve) and the 3-month T-bill yield (^IRX).
  R2  max drawdown < SPY buy-and-hold max drawdown over the same period.

Stages: baseline of every strategy, 4x cost stress, parameter grids,
sub-period / hold-out checks and the static-mix null model. Results go to
output/research/ (git-ignored).

    python scripts/ptb_research.py [--stage all|baseline|grid] [--start 2007-06-01] [--end 2026-12-11]
"""

import argparse
import itertools
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
import pandas as pd

from config import CONFIG
from helpers import target_weight_portfolio as twp
from helpers.registry import get_target_weight_strategies
from helpers.target_weight_runner import build_sessions, compute_targets, fetch_inputs
from services.services import get_data_service

OUT = os.path.join("output", "research")
HURDLE = 0.02
WINDOWS = {
    "2007-2012": ("2007-06-01", "2012-12-31"),
    "2013-2019": ("2013-01-01", "2019-12-31"),
    "2020-2026": ("2020-01-01", None),
    "IS 2007-2018": ("2007-06-01", "2018-12-31"),
    "OOS 2019-2026": ("2019-01-01", None),
}
CRISES = {"2008": ("2008-01-01", "2008-12-31"), "2020": ("2020-01-01", "2020-12-31"),
          "2022": ("2022-01-01", "2022-12-31"), "2025": ("2025-01-01", "2025-12-31")}


def _cagr(r: pd.Series) -> float:
    w = (1 + r).prod()
    return float(w ** (252.0 / len(r)) - 1)


def _mdd(r: pd.Series) -> float:
    w = (1 + r).cumprod()
    return float((w / w.cummax().clip(lower=1) - 1).min())


class Lab:
    def __init__(self, start, end, prefixes=("PTB",)):
        self.cfg = dict(CONFIG)
        self.cfg.update({"data_provider": "yahoo", "start_date": start, "end_date": end})
        self.start, self.end = start, end
        self.entries = get_target_weight_strategies()
        # get_data_service() reads the global CONFIG, not self.cfg; without this the
        # fetch goes to config.py's default provider (polygon) once the cache expires
        CONFIG["data_provider"] = "yahoo"
        self.fetcher = get_data_service()
        self.data = {}
        for name, e in self.entries.items():
            if not name.startswith(tuple(prefixes)):
                continue
            d, _ = fetch_inputs(e, self.cfg, self.fetcher)
            self.data.update(d)
        irx = self.fetcher("^IRX", "2006-01-01", end, self.cfg)
        irx.index = pd.DatetimeIndex(irx.index).tz_localize(None).normalize()
        self.irx = irx["Close"]

    def run(self, name, params=None, cost_mult=1.0, band=None, delay=0, start=None):
        e = dict(self.entries[name])
        e["params"] = {**e["params"], **(params or {})}
        products = list(e["symbols"]) + [e["cash_symbol"]]
        sessions = build_sessions(self.data, products, e["cash_symbol"], "SPY", start or self.start, self.end,
                                  signal_roles=list(e["signal_symbols"]))
        sig = compute_targets(e, self.data, sessions)
        if delay:  # act on a signal `delay` sessions older than the engine's default
            cols = list(e["symbols"])
            sig[cols] = sig[cols].shift(delay).fillna(0.0)
        opens = pd.DataFrame({s: self.data[s]["Open"].reindex(sessions) for s in products})
        closes = pd.DataFrame({s: self.data[s]["Close"].reindex(sessions) for s in products})
        costs = {k: v * cost_mult for k, v in e["cost_bps"].items()}
        res = twp.simulate_target_weights(opens, closes, sig[list(e["symbols"])].astype(float),
                                          e["symbols"], e["cash_symbol"], exposure=e["exposure"],
                                          band=e["band"] if band is None else band, cost_bps=costs,
                                          settlement=twp.SETTLED_ONLY, initial_capital=100000.0)
        zero = pd.DataFrame(0.0, index=sessions, columns=list(e["symbols"]))
        cash = twp.simulate_target_weights(opens, closes, zero, e["symbols"], e["cash_symbol"],
                                           exposure=e["exposure"], band=e["band"], cost_bps=costs,
                                           settlement=twp.SETTLED_ONLY, initial_capital=100000.0)
        spy = twp.buy_and_hold_returns(self.data["SPY"]["Open"].reindex(sessions),
                                       self.data["SPY"]["Close"].reindex(sessions), 5.0)
        y = self.irx.reindex(sessions).ffill().shift(1).bfill() / 100.0
        irx = (1 + y) ** (1 / 252.0) - 1
        daily = pd.DataFrame({"strat": res.returns, "bil": cash.returns, "irx": irx, "spy": spy})
        led = res.ledger
        risk_w = led[[f"{s}_weight" for s in e["symbols"]]].sum(axis=1)
        return daily, {"turnover_per_year": float(led["turnover"].sum() / (len(led) / 252.0)),
                       "cost_pct_total": float(led["cost"].sum() / 100000.0),
                       "avg_risk_weight": float(risk_w.mean()),
                       "rebalances": int(led["rebalanced"].sum())}

    @staticmethod
    def score(daily, extra=None, windows=True):
        s, b, i, p = (daily[c] for c in ("strat", "bil", "irx", "spy"))
        row = {"cagr": _cagr(s), "mdd": _mdd(s), "vol": float(s.std() * np.sqrt(252)),
               "bil_cagr": _cagr(b), "irx_cagr": _cagr(i), "spy_cagr": _cagr(p), "spy_mdd": _mdd(p)}
        row["ex_bil"] = row["cagr"] - row["bil_cagr"]
        row["ex_irx"] = row["cagr"] - row["irx_cagr"]
        row["excess_min"] = min(row["ex_bil"], row["ex_irx"])
        ex = s - b
        row["sharpe_vs_cash"] = float(ex.mean() / ex.std() * np.sqrt(252)) if ex.std() > 0 else np.nan
        row["calmar_excess"] = row["excess_min"] / abs(row["mdd"]) if row["mdd"] else np.nan
        row["R1"] = row["excess_min"] >= HURDLE
        row["R2"] = row["mdd"] > row["spy_mdd"]          # both negative: smaller drawdown
        row["PASS"] = bool(row["R1"] and row["R2"])
        if windows:
            for lab, (lo, hi) in {**WINDOWS, **CRISES}.items():
                d = daily.loc[lo:hi]
                if len(d) < 20:
                    continue
                row[f"{lab} ex"] = _cagr(d["strat"]) - max(_cagr(d["bil"]), _cagr(d["irx"]))
                row[f"{lab} mdd"] = _mdd(d["strat"])
                row[f"{lab} spy_mdd"] = _mdd(d["spy"])
        if extra:
            row.update(extra)
        return row


def null_frontier(lab):
    rows = []
    for w in np.arange(0.05, 0.85, 0.05):
        d, x = lab.run("PTB Null: Static 30/70 SPY/BIL", {"w": float(w)})
        rows.append({"w": round(float(w), 2), **lab.score(d, x, windows=False)})
    return pd.DataFrame(rows)


def null_excess_at(frontier, mdd):
    """Excess return of the static mix with the same max drawdown (linear interpolation)."""
    f = frontier.sort_values("mdd")
    return float(np.interp(mdd, f["mdd"], f["excess_min"]))


GRIDS = {
    "PTB A3: Trend x Vol Target (SPY/BIL)": {
        "n": [100, 150, 200, 250], "target": [0.08, 0.10, 0.12, 0.15],
        "lam": [0.94, 0.97], "h": [0.0, 0.01, 0.02]},
    "PTB A4: Trend Ensemble x Vol Target (SPY/BIL)": {
        "target": [0.08, 0.10, 0.12, 0.15], "lam": [0.94, 0.97]},
    "PTB B1: Trend x Vol Target + DD Budget (SPY/BIL)": {
        "budget": [0.10, 0.15, 0.20], "mult": [2.0, 4.0, 6.0], "peak_window": [126, 252, 504],
        "target": [0.10, 0.12]},
    "PTB C1: Multi-Asset Trend Risk Parity (SPY/IEF/GLD/BIL)": {
        "n": [150, 200, 250], "target": [0.06, 0.08, 0.10], "h": [0.0, 0.01]},
    "PTB C2: Multi-Asset Trend Risk Parity + Commodities (SPY/IEF/GLD/DBC/BIL)": {
        "n": [150, 200, 250], "target": [0.06, 0.08, 0.10], "h": [0.0, 0.01]},
    "PTB C3: Multi-Asset Trend Risk Parity, 6 assets (SPY/EFA/IEF/TLT/GLD/DBC/BIL)": {
        "n": [150, 200, 250], "target": [0.06, 0.08, 0.10], "h": [0.0, 0.01]},
    "PTB E1: Trend x Vol Target + VIX Term Structure (SPY/BIL)": {
        "backwardation_scale": [0.0, 0.5], "target": [0.08, 0.10, 0.12], "n": [150, 200]},
}


def fmt(df, cols):
    out = df[cols].copy()
    for c in cols:
        if out[c].dtype.kind == "f" and c not in ("sharpe_vs_cash", "calmar_excess", "turnover_per_year",
                                                  "avg_risk_weight", "cost_x", "n", "lam", "mult",
                                                  "peak_window", "backwardation_scale"):
            out[c] = (out[c] * 100).map(lambda v: f"{v:7.2f}")
        elif out[c].dtype.kind == "f":
            out[c] = out[c].map(lambda v: f"{v:6.2f}")
    return out.to_string(index=False)


def _hi_cash(daily):
    return "bil" if _cagr(daily["bil"]) >= _cagr(daily["irx"]) else "irx"


def block_bootstrap_excess(daily, n_boot=2000, block=21, seed=7):
    """Stationary-ish block bootstrap of daily (strategy - cash) pairs; CAGR excess distribution."""
    rng = np.random.default_rng(seed)
    s = daily["strat"].to_numpy()
    # the cash series with the higher CAGR (a per-day max of two noisy series would bias cash up)
    c = daily[_hi_cash(daily)].to_numpy()
    n = len(s)
    nb = int(np.ceil(n / block))
    out = np.empty(n_boot)
    for k in range(n_boot):
        starts = rng.integers(0, n - block, nb)
        idx = (starts[:, None] + np.arange(block)[None, :]).ravel()[:n]
        out[k] = (np.prod(1 + s[idx]) ** (252 / n) - 1) - (np.prod(1 + c[idx]) ** (252 / n) - 1)
    return out


def robustness(lab, name):
    print(f"\nROBUSTNESS: {name}")
    rows = []
    for st in ["2007-06-01", "2009-01-02", "2011-01-03", "2013-01-02", "2015-01-02", "2017-01-03",
               "2019-01-02", "2020-02-03", "2021-01-04", "2022-01-03"]:
        d, x = lab.run(name, start=st)
        r = lab.score(d, x, windows=False)
        rows.append({"start": st, **{k: r[k] for k in ("cagr", "mdd", "spy_mdd", "excess_min", "PASS")}})
    sd = pd.DataFrame(rows)
    print("start-date sweep (each window runs to the end date):")
    print(fmt(sd, ["start", "cagr", "mdd", "spy_mdd", "excess_min", "PASS"]))
    d, x = lab.run(name)
    # rolling 3-year windows, stepped quarterly
    rr = []
    idx = d.index
    for i in range(0, len(idx) - 756, 63):
        w = d.iloc[i:i + 756]
        rr.append({"start": idx[i].date(), "ex": _cagr(w.strat) - max(_cagr(w.bil), _cagr(w.irx)),
                   "mdd": _mdd(w.strat), "spy_mdd": _mdd(w.spy)})
    rr = pd.DataFrame(rr)
    print(f"rolling 3y windows: {len(rr)} | excess>0 {np.mean(rr.ex > 0):.0%} | excess>=2% {np.mean(rr.ex >= .02):.0%}"
          f" | mdd<spy {np.mean(rr.mdd > rr.spy_mdd):.0%} | worst 3y excess {rr.ex.min():.2%} "
          f"| worst 3y mdd {rr.mdd.min():.2%}")
    tag = name.split(":")[0].replace("PTB ", "")
    rr.to_csv(os.path.join(OUT, f"rolling3y_{tag}.csv"), index=False)
    sd.to_csv(os.path.join(OUT, f"start_sweep_{tag}.csv"), index=False)
    for dl in (1, 2):
        dd, xx = lab.run(name, delay=dl)
        r = lab.score(dd, xx, windows=False)
        print(f"execution delay +{dl} session: CAGR {r['cagr']:.2%} MDD {r['mdd']:.2%} excess {r['excess_min']:.2%} PASS {r['PASS']}")
    for cm in (2.0, 4.0, 10.0):
        dd, xx = lab.run(name, cost_mult=cm)
        r = lab.score(dd, xx, windows=False)
        print(f"costs x{cm:g}: CAGR {r['cagr']:.2%} MDD {r['mdd']:.2%} excess {r['excess_min']:.2%} PASS {r['PASS']}")
    for b in (0.02, 0.10):
        dd, xx = lab.run(name, band=b)
        r = lab.score(dd, xx, windows=False)
        print(f"band {b:.0%}: CAGR {r['cagr']:.2%} MDD {r['mdd']:.2%} excess {r['excess_min']:.2%} turnover/yr {xx['turnover_per_year']:.2f}")
    bs = block_bootstrap_excess(d)
    ex = d.strat - d[_hi_cash(d)]
    t = ex.mean() / ex.std() * np.sqrt(len(ex))
    print(f"daily excess t-stat {t:.2f} | bootstrap excess CAGR 5th/50th/95th pct "
          f"{np.percentile(bs, 5):.2%}/{np.percentile(bs, 50):.2%}/{np.percentile(bs, 95):.2%} "
          f"| P(excess < 2%) {np.mean(bs < .02):.1%} | P(excess < 0) {np.mean(bs < 0):.1%}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", default="all", choices=["all", "baseline", "grid", "robust"])
    ap.add_argument("--only", default="", help="substring filter on strategy names")
    ap.add_argument("--start", default="2007-06-01")
    ap.add_argument("--end", default="2026-12-11")
    args = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    t0 = time.time()
    lab = Lab(args.start, args.end)
    print(f"data loaded in {time.time() - t0:.1f}s")
    if args.stage == "robust":
        for n in [n for n in lab.entries if n.startswith("PTB") and args.only in n]:
            robustness(lab, n)
        return
    frontier = null_frontier(lab)
    frontier.to_csv(os.path.join(OUT, "null_frontier.csv"), index=False)
    print("\nNULL MODEL: static SPY/BIL mixes (after costs)")
    print(fmt(frontier, ["w", "cagr", "mdd", "excess_min", "calmar_excess", "PASS"]))

    names = [n for n in lab.entries if n.startswith("PTB") and args.only in n]
    if args.stage in ("all", "baseline"):
        rows = []
        for n in names:
            for cm in (1.0, 4.0):
                d, x = lab.run(n, cost_mult=cm)
                r = lab.score(d, x)
                r.update({"strategy": n, "cost_x": cm, "null_ex_same_dd": null_excess_at(frontier, r["mdd"])})
                r["beats_null"] = r["excess_min"] > r["null_ex_same_dd"]
                rows.append(r)
        base = pd.DataFrame(rows)
        base.to_csv(os.path.join(OUT, "baseline.csv"), index=False)
        print("\nBASELINE (default params) and 4x COST STRESS")
        print(fmt(base, ["strategy", "cost_x", "cagr", "mdd", "excess_min", "null_ex_same_dd",
                         "sharpe_vs_cash", "avg_risk_weight", "turnover_per_year", "PASS", "beats_null"]))
        print("\nSUB-PERIODS (excess vs max(BIL, IRX); strategy mdd vs SPY mdd), cost 1x")
        wcols = [c for c in base.columns if c.endswith(" ex") or c.endswith("mdd") and c[:4].isdigit()
                 or c.startswith(("IS", "OOS"))]
        print(fmt(base[base.cost_x == 1.0], ["strategy"] + wcols))

    if args.stage in ("all", "grid"):
        allg = []
        for n, grid in GRIDS.items():
            if args.only not in n:
                continue
            keys = list(grid)
            rows = []
            for combo in itertools.product(*grid.values()):
                p = dict(zip(keys, combo))
                d, x = lab.run(n, p)
                r = lab.score(d, x)
                r.update({"strategy": n, **p})
                r["null_ex_same_dd"] = null_excess_at(frontier, r["mdd"])
                r["beats_null"] = r["excess_min"] > r["null_ex_same_dd"]
                rows.append(r)
            g = pd.DataFrame(rows)
            allg.append(g)
            print(f"\nGRID {n}: {len(g)} combos | pass both {g.PASS.mean():.0%} | beats null "
                  f"{g.beats_null.mean():.0%} | excess min/med/max "
                  f"{g.excess_min.min():.2%}/{g.excess_min.median():.2%}/{g.excess_min.max():.2%} | "
                  f"mdd worst/med {g.mdd.min():.2%}/{g.mdd.median():.2%}")
            print(fmt(g.sort_values("calmar_excess", ascending=False).head(6),
                      keys + ["cagr", "mdd", "excess_min", "calmar_excess", "OOS 2019-2026 ex",
                              "OOS 2019-2026 mdd", "PASS"]))
        pd.concat(allg).to_csv(os.path.join(OUT, "grid.csv"), index=False)
    print(f"\ndone in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
