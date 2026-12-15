"""Independent check of a sector rotation run (SR S1 or SR S0) against a fresh Yahoo download.

Nothing here imports custom_strategies/: the rules are re-implemented from their
plain-English description, on prices downloaded again from Yahoo (not the cache).

    python scripts/sr_verify.py output/runs/<sr-s1 run> 3     # S1: top 3
    python scripts/sr_verify.py output/runs/<sr-s0 run> 9     # S0: every eligible sector

Checks
  1. dates: ledger, returns and benchmarks cover the same sessions
  2. headline CAGR / max drawdown recomputed from the engine's own NAV
  3. SPY, BIL and ^IRX recomputed from a fresh download
  4. costs: every fill charged exactly 5 bps (sectors) or 1 bp (BIL)
  5. timing: target(t) == signal(t-1), and fills happen at that day's Yahoo open
  6. the rules re-implemented: same sectors held, same basket size, every session
  7. a separate simple backtest (no band, no settlement) lands close to the engine
  8. the task's two conditions
"""
import glob
import json
import sys

import numpy as np
import pandas as pd
import yfinance as yf

RUN, TOP = sys.argv[1], int(sys.argv[2])
P = glob.glob(RUN + "/portfolio_runs/*/*/")[0]
SECT = ["XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY"]
LO, HI = "2007-06-01", "2026-12-11"
CAP = 100_000.0

led = pd.read_csv(P + "ledger.csv", parse_dates=["date"]).set_index("date")
fills = pd.read_csv(P + "fills.csv", parse_dates=["Date"])
sig = pd.read_csv(P + "signals.csv", parse_dates=["date"]).set_index("date")
dr = pd.read_csv(P + "daily_returns.csv", parse_dates=["date"]).set_index("date")
m = json.load(open(P + "metrics.json"))["periods"]["Full period"]
n = len(led)


def mdd(nav):
    return float((nav / nav.cummax() - 1).min())


def cagr(nav, obs):
    return float((nav.iloc[-1] / nav.iloc[0]) ** (252 / obs) - 1)


print(f"run: {P}")
print("=" * 78)
print("1. DATES")
print(f"   ledger  {led.index[0].date()} -> {led.index[-1].date()}  rows {len(led)}")
print(f"   returns {dr.index[0].date()} -> {dr.index[-1].date()}  rows {len(dr)}  columns {list(dr.columns)}")
print(f"   same sessions: {led.index.equals(dr.index)}   any NaN: {dr.isna().any().any()}")

print("=" * 78)
print("2. HEADLINE FROM THE ENGINE'S OWN NAV")
c = float((led["nav"].iloc[-1] / CAP) ** (252 / n) - 1)
print(f"   final NAV ${led['nav'].iloc[-1]:,.0f} from ${CAP:,.0f}")
print(f"   CAGR {c:.4%}  (engine {m['Strategy']['cagr']:.4%})   max DD {mdd(led['nav']):.4%}  "
      f"(engine {m['Strategy']['max_drawdown']:.4%})")
for col in ["BIL (cash sleeve)", "SPY"]:
    nav = (1 + dr[col]).cumprod()
    print(f"   {col:18s} CAGR {nav.iloc[-1] ** (252 / n) - 1:.4%}  max DD {mdd(nav):.4%}  "
          f"(engine {m[col]['cagr']:.4%} / {m[col]['max_drawdown']:.4%})")

print("=" * 78)
print("3. FRESH YAHOO DOWNLOAD")
raw = {}
for t in SECT + ["SPY", "BIL", "^IRX"]:
    d = yf.Ticker(t).history(start="2005-06-01", end="2026-12-12", auto_adjust=True)
    d.index = d.index.tz_localize(None).normalize()
    raw[t] = d
    if t != "^IRX":
        print(f"   {t:4s} first bar {d.index[0].date()}  sessions in window {len(d.loc[LO:HI])}")
win = lambda d: d.loc[LO:HI]  # noqa: E731
spy = win(raw["SPY"])
yrs = len(spy) / 252
spy_bh = spy["Close"] / spy["Open"].iloc[0]
bil_bh = win(raw["BIL"])["Close"] / win(raw["BIL"])["Open"].iloc[0]
irx = win(raw["^IRX"])["Close"].reindex(spy.index).ffill()
irx_nav = (1 + irx / 100 / 252).cumprod()
spy_c, spy_dd = spy_bh.iloc[-1] ** (1 / yrs) - 1, mdd(spy_bh)
bil_c, irx_c = bil_bh.iloc[-1] ** (1 / yrs) - 1, irx_nav.iloc[-1] ** (1 / yrs) - 1
print(f"   SPY buy and hold: CAGR {spy_c:.4%}  max DD {spy_dd:.4%}")
print(f"   BIL buy and hold: CAGR {bil_c:.4%}   ^IRX 3 month T-bill compounded: CAGR {irx_c:.4%}")
navs = led["nav"]
tr = (navs / navs.cummax() - 1).idxmin()
print(f"   strategy worst drawdown: peak {navs.loc[:tr].idxmax().date()} -> trough {tr.date()}")

print("=" * 78)
print("4. COSTS (fills.csv)")
fills["bps"] = fills["Cost"] / fills["Notional"] * 1e4
g = fills.groupby("Symbol").agg(fills=("Cost", "size"), notional=("Notional", "sum"), cost=("Cost", "sum"),
                                bps_min=("bps", "min"), bps_max=("bps", "max"))
print(g.to_string(float_format=lambda x: f"{x:,.2f}"))
tot = fills["Cost"].sum()
print(f"   total ${tot:,.0f} (engine ${m['Strategy']['cost_sum']:,.0f}); "
      f"{tot / yrs / led['nav'].mean():.3%} of average NAV a year")

print("=" * 78)
print("5. TIMING")
tw = led[[f"{s}_target_weight" for s in SECT]]
tw.columns = SECT
lag = (tw - sig[SECT].shift(1).reindex(tw.index)).abs().iloc[1:].max().max()
print(f"   max |target(t) - signal(t-1)| = {lag:.2e}   (0 = decided at the close, traded next open)")
buys = fills[(fills.Symbol != "BIL") & (fills.Side == "BUY")]
dev = [abs(r.Price / raw[r.Symbol].loc[r.Date, "Open"] - 1) for r in buys.itertuples()]
print(f"   {len(buys)} sector buys: fill price vs fresh Yahoo open, max relative gap {max(dev):.2e}")

print("=" * 78)
print("6. RULES RE-IMPLEMENTED FROM SCRATCH ON THE FRESH PRICES")
cl = pd.DataFrame({s: raw[s]["Close"] for s in SECT}).dropna()
sma = cl.rolling(200).mean()
above = (cl > sma).to_numpy()
mom = (cl / cl.shift(126) - 1).to_numpy()
per = cl.index.to_period("M")
last_of_month = np.r_[per[:-1] != per[1:], False]
r = cl.pct_change().fillna(0).to_numpy()
S = np.cov(r[:60].T)
held, rows = [], []
for i in range(len(cl)):
    S = 0.94 * S + 0.06 * np.outer(r[i], r[i])
    if last_of_month[i]:
        elig = [j for j in range(9) if above[i, j] and np.isfinite(mom[i, j])]
        held = sorted(elig, key=lambda j: -mom[i, j])[:TOP]
    else:
        held = [j for j in held if above[i, j]]          # daily exit
    w = np.zeros(9)
    w[held] = 1 / TOP
    vol = np.sqrt(w @ S @ w * 252)
    w = w * (min(1.0, 0.10 / vol) if vol > 0 else 1.0)
    rows.append(w)
mine = pd.DataFrame(rows, index=cl.index, columns=SECT).reindex(sig.index)
same_set = ((mine > 0) == (sig[SECT] > 0)).all(axis=1)
gross_gap = (mine.sum(axis=1) - sig[SECT].sum(axis=1)).abs()
print(f"   same sectors held on {same_set.mean():.2%} of {len(sig)} sessions "
      f"({(~same_set).sum()} sessions differ)")
if (~same_set).any():
    print("   first differences:", [str(d.date()) for d in sig.index[~same_set][:6]])
print(f"   basket size (sum of weights): median gap {gross_gap.median():.2e}, "
      f"95th pct {gross_gap.quantile(.95):.2e}, max {gross_gap.max():.3f}")

print("=" * 78)
print("7. SEPARATE SIMPLE BACKTEST (fresh prices, my weights, no band, no settlement)")
op = pd.DataFrame({s: raw[s]["Open"] for s in SECT + ["BIL"]}).reindex(spy.index)
oo = op.shift(-1) / op - 1                     # open t -> open t+1
w_held = mine.reindex(spy.index).shift(1)      # decided at close t-1, held from open t
w_held.iloc[0] = 0.0
cash_w = 1 - w_held.sum(axis=1)
port = (w_held * oo[SECT]).sum(axis=1) + cash_w * oo["BIL"]
trade = w_held.diff().abs().sum(axis=1).fillna(0)
port = (port - trade * 5e-4 - trade * 1e-4).iloc[:-1]   # sector 5 bps, BIL leg 1 bp
nav = (1 + port).cumprod()
print(f"   simple backtest: CAGR {nav.iloc[-1] ** (252 / len(port)) - 1:.2%}  max DD {mdd(nav):.2%}")
print(f"   engine (settled cash, 5 pt band): CAGR {m['Strategy']['cagr']:.2%}  max DD {m['Strategy']['max_drawdown']:.2%}")
alt = {k: v for k, v in m.items() if "immediate" in k}
for k, v in alt.items():
    print(f"   engine ({k}): CAGR {v['cagr']:.2%}  max DD {v['max_drawdown']:.2%}")

print("=" * 78)
print("8. TASK CONDITIONS (fresh-download benchmarks)")
ex_bil, ex_irx = c - bil_c, c - irx_c
print(f"   return: CAGR {c:.2%} vs BIL {bil_c:.2%} (+{ex_bil:.2%}) and T-bills {irx_c:.2%} (+{ex_irx:.2%})")
print(f"           beats cash by >= 1 pt: {min(ex_bil, ex_irx) >= 0.01}   by >= 2 pts: {min(ex_bil, ex_irx) >= 0.02}")
print(f"   risk:   max DD {mdd(led['nav']):.2%} vs SPY {spy_dd:.2%}   smaller: {mdd(led['nav']) > spy_dd}")
