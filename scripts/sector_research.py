"""Research harness for the sector rotation strategies (custom_strategies/sector_rotation.py).

Reuses the Pay the Bills harness (scripts/ptb_research.py): the same engine call
(settled_only, next-open execution, bps costs, 5 point band), the same scoring
(R1: CAGR beats both BIL and ^IRX by >= 2%/yr; R2: max drawdown smaller than SPY's)
and the same null model (static SPY/BIL mixes).

Stages
  baseline   S1 (the specified rules), the S0 and S2 controls, PTB A3 (the same trend and
             10% vol rules on SPY alone) and PTB C1 (the Pay the Bills submission), at 1x and
             4x costs, with sub-periods.
  ablation   S1 with one rule changed at a time.
  selection  does the momentum ranking carry information? Next-month return of the top 3,
             all trend-eligible and bottom 3 sectors at each month end (no vol scaling).
  grid       S1 family (lookback x slots x buffer x vol target) and S2 (SMA x target).
  robust     start-date sweep, rolling 3y windows, delay, cost and band stress, bootstrap.

    python scripts/sector_research.py --stage all
    python scripts/sector_research.py --stage robust --only "SR S1"
"""

import argparse
import itertools
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np
import pandas as pd

from helpers.registry import load_strategies

load_strategies(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "custom_strategies"))

import ptb_research as R  # noqa: E402
from custom_strategies.sector_rotation import SECTORS, month_end_flags  # noqa: E402

OUT = os.path.join("output", "research", "sector")
R.OUT = OUT
S1 = "SR S1: Sector Momentum Top 3, Trend + 10% Vol (9 SPDR sectors/BIL)"
S0 = "SR S0: All Sectors, Trend + 10% Vol (9 SPDR sectors/BIL)"
S2 = "SR S2: Sector Trend Risk Parity, 10% Vol (9 SPDR sectors/BIL)"
A3 = "PTB A3: Trend x Vol Target (SPY/BIL)"
C1 = "PTB C1: Multi-Asset Trend Risk Parity (SPY/IEF/GLD/BIL)"
NULL = "PTB Null: Static 30/70 SPY/BIL"

ABLATIONS = {
    "S1 (all four rules)": {},
    "no trend rule": {"trend": False},
    "no vol target (up to 100% in 3 sectors)": {"target": None},
    "no daily exit (trend checked at month end only)": {"daily_exit": False},
    "1% buffer on the trend rule": {"h": 0.01},
    "vol scale set monthly, not daily": {"rescale": "monthly"},
    "3 month momentum": {"mom": 63},
    "12 month momentum": {"mom": 252},
    "12-1 month momentum": {"mom": 252, "skip": 21},
    "top 2": {"top": 2},
    "top 4": {"top": 4},
    "top 5": {"top": 5},
    "top 9 (= S0, no ranking)": {"top": 9},
}
GRID_S1 = {"mom": [63, 126, 252], "top": [2, 3, 4, 5], "h": [0.0, 0.01], "target": [0.08, 0.10, 0.12]}
GRID_S2 = {"n": [150, 200, 250], "target": [0.08, 0.10, 0.12], "h": [0.0, 0.01]}
GRID_S0 = {"n": [150, 200, 250], "target": [0.08, 0.10, 0.12], "h": [0.0, 0.01], "daily_exit": [True, False]}
COLS = ["cagr", "mdd", "vol", "excess_min", "sharpe_vs_cash", "avg_risk_weight", "turnover_per_year",
        "cost_pct_total", "PASS"]


def selection_test(lab, start):
    """Next-month return (next open to next month-end close) of ranked sector groups."""
    cl = pd.DataFrame({s: lab.data[s]["Close"] for s in SECTORS}).dropna()
    op = pd.DataFrame({s: lab.data[s]["Open"] for s in SECTORS}).reindex(cl.index)
    sma = cl.rolling(200).mean()
    me = np.where(month_end_flags(cl.index))[0]
    rows = []
    for label, (lb, skip) in {"3m": (63, 0), "6m (S1)": (126, 0), "12m": (252, 0), "12-1m": (252, 21)}.items():
        score = cl.shift(skip) / cl.shift(lb) - 1
        out = []
        for a, b in zip(me[:-1], me[1:]):
            if cl.index[a] < pd.Timestamp(start):
                continue
            elig = [s for s in SECTORS if cl.iloc[a][s] > sma.iloc[a][s]]
            if len(elig) < 4:  # need a top 3 and a distinct bottom
                continue
            fwd = cl.iloc[b] / op.iloc[a + 1] - 1
            r = score.iloc[a][elig].sort_values(ascending=False)
            out.append({"top3": fwd[r.index[:3]].mean(), "elig": fwd[elig].mean(),
                        "bot3": fwd[r.index[-3:]].mean()})
        o = pd.DataFrame(out)
        ann = lambda s: (1 + s).prod() ** (12 / len(s)) - 1  # noqa: E731
        spread = o.top3 - o.bot3
        rows.append({"lookback": label, "months": len(o), "top3": ann(o.top3), "all_eligible": ann(o.elig),
                     "bottom3": ann(o.bot3), "top_minus_bottom_t": spread.mean() / spread.std() * np.sqrt(len(o)),
                     "top3_beats_eligible": float((o.top3 > o.elig).mean())})
    return pd.DataFrame(rows)


def show(df, cols):
    out = df[cols].copy()
    for c in cols:
        if c in ("sharpe_vs_cash", "avg_risk_weight", "turnover_per_year", "top_minus_bottom_t", "calmar_excess"):
            out[c] = out[c].map(lambda v: f"{v:6.2f}")
        elif out[c].dtype.kind == "f" and c not in ("h", "target", "cost_x"):
            out[c] = (out[c] * 100).map(lambda v: f"{v:7.2f}")
    return out.to_string(index=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", default="all", choices=["all", "baseline", "ablation", "selection", "grid", "robust"])
    ap.add_argument("--only", default="SR S1")
    ap.add_argument("--grids", default="S1,S2,S0", help="which grids the grid stage runs")
    ap.add_argument("--start", default="2007-06-01")
    ap.add_argument("--end", default="2026-12-11")
    args = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    t0 = time.time()
    lab = R.Lab(args.start, args.end, prefixes=("SR", A3, C1, NULL))
    print(f"data loaded in {time.time() - t0:.1f}s; cash BIL, test {args.start} to {args.end}")
    run_all = args.stage == "all"

    if args.stage == "robust":
        for n in [n for n in lab.entries if n.startswith(args.only)]:
            R.robustness(lab, n)
        return

    frontier = R.null_frontier(lab)

    if run_all or args.stage == "baseline":
        rows = []
        for n in (S1, S0, S2, A3, C1):
            for cm in (1.0, 4.0):
                d, x = lab.run(n, cost_mult=cm)
                r = lab.score(d, x)
                r.update({"strategy": n.split(" (")[0], "cost_x": cm,
                          "null_ex_same_dd": R.null_excess_at(frontier, r["mdd"])})
                rows.append(r)
        base = pd.DataFrame(rows)
        base.to_csv(os.path.join(OUT, "baseline.csv"), index=False)
        print(f"\nSPY over the window: CAGR {base.spy_cagr[0]:.2%}, max drawdown {base.spy_mdd[0]:.2%}; "
              f"BIL {base.bil_cagr[0]:.2%}, ^IRX {base.irx_cagr[0]:.2%}")
        print("\nBASELINE (excess = CAGR minus the higher of BIL and ^IRX; null = static SPY/BIL mix with the same drawdown)")
        print(show(base, ["strategy", "cost_x"] + COLS + ["null_ex_same_dd"]))
        wcols = [c for c in base.columns if c.endswith(" ex") or (c.endswith(" mdd") and not c.endswith("spy_mdd"))]
        print("\nSUB-PERIODS, cost 1x (ex = excess over cash, mdd = strategy max drawdown)")
        print(show(base[base.cost_x == 1.0], ["strategy"] + wcols))

    if run_all or args.stage == "ablation":
        rows = []
        for lab_name, p in ABLATIONS.items():
            d, x = lab.run(S1, p)
            r = lab.score(d, x)
            r.update({"variant": lab_name})
            rows.append(r)
        ab = pd.DataFrame(rows)
        ab.to_csv(os.path.join(OUT, "ablation.csv"), index=False)
        print("\nABLATION: S1 with one rule changed at a time (cost 1x)")
        print(show(ab, ["variant"] + COLS + ["IS 2007-2018 ex", "OOS 2019-2026 ex"]))

    if run_all or args.stage == "selection":
        sel = selection_test(lab, args.start)
        sel.to_csv(os.path.join(OUT, "selection.csv"), index=False)
        print("\nSELECTION: annualised next-month return of month-end groups among trend-eligible sectors")
        print(show(sel, ["lookback", "months", "top3", "all_eligible", "bottom3", "top_minus_bottom_t",
                         "top3_beats_eligible"]))

    if run_all or args.stage == "grid":
        grids = {"S1": (S1, GRID_S1), "S2": (S2, GRID_S2), "S0": (S0, GRID_S0)}
        for n, grid in (grids[g] for g in args.grids.split(",")):
            keys = list(grid)
            rows = []
            for combo in itertools.product(*grid.values()):
                p = dict(zip(keys, combo))
                d, x = lab.run(n, p)
                r = lab.score(d, x)
                r.update(p)
                rows.append(r)
            g = pd.DataFrame(rows)
            tag = n.split(":")[0].replace(" ", "_")
            g.to_csv(os.path.join(OUT, f"grid_{tag}.csv"), index=False)
            print(f"\nGRID {n}: {len(g)} combos | pass both {g.PASS.mean():.0%} | excess min/median/max "
                  f"{g.excess_min.min():.2%}/{g.excess_min.median():.2%}/{g.excess_min.max():.2%} | "
                  f"mdd worst/median {g.mdd.min():.2%}/{g.mdd.median():.2%} | "
                  f"OOS 2019-2026 excess median {g['OOS 2019-2026 ex'].median():.2%}")
            if "top" in g:
                print("median excess by slots:", {k: f"{v:.2%}" for k, v in g.groupby("top").excess_min.median().items()},
                      "| by lookback:", {k: f"{v:.2%}" for k, v in g.groupby("mom").excess_min.median().items()})
            if "daily_exit" in g:
                print(show(g.sort_values("excess_min"), keys + ["cagr", "mdd", "excess_min", "IS 2007-2018 ex",
                                                                "OOS 2019-2026 ex", "PASS"]))
    print(f"\ndone in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
