"""Independent check of the final C1 run against a fresh Yahoo download.

Recomputes headline numbers from the engine's own ledger, re-downloads
SPY/BIL/^IRX/IEF/GLD from Yahoo, and checks costs, dates and signal timing.
"""
import json, sys
import numpy as np
import pandas as pd
import yfinance as yf

RUN = sys.argv[1]
P = RUN + "/portfolio_runs/SPY-IEF-GLD-BIL/PTB_C1_Multi-Asset_Trend_Risk_Parity_SPY_IEF_GLD_BIL/"
led = pd.read_csv(P + "ledger.csv", parse_dates=["date"]).set_index("date")
fills = pd.read_csv(P + "fills.csv", parse_dates=["Date"])
sig = pd.read_csv(P + "signals.csv", parse_dates=["date"]).set_index("date")
dr = pd.read_csv(P + "daily_returns.csv", parse_dates=["date"]).set_index("date")
m = json.load(open(P + "metrics.json"))["periods"]["Full period"]
CAP = 100_000.0

def cagr_from_nav(nav, n_obs):
    return (nav.iloc[-1] / CAP) ** (252 / n_obs) - 1

def mdd(nav):
    return (nav / nav.cummax() - 1).min()

print("=" * 70)
print("1. DATES: are all series measured over the same sessions?")
print(f"   ledger   {led.index[0].date()} -> {led.index[-1].date()}  rows={len(led)}")
print(f"   returns  {dr.index[0].date()} -> {dr.index[-1].date()}  rows={len(dr)}")
print(f"   columns  {list(dr.columns)}")
print(f"   any NaN in daily returns? {dr.isna().any().any()}")
print(f"   ledger dates == returns dates? {led.index.equals(dr.index)}")

print("=" * 70)
print("2. RECOMPUTE HEADLINE FROM THE ENGINE'S OWN DAILY NAV")
n = len(led)
yrs_cal = (led.index[-1] - led.index[0]).days / 365.25
c = cagr_from_nav(led["nav"], n)
c_cal = (led["nav"].iloc[-1] / CAP) ** (1 / yrs_cal) - 1
print(f"   final NAV ${led['nav'].iloc[-1]:,.0f} from $100,000")
print(f"   CAGR (252-day years) {c:.4%}   engine says {m['Strategy']['cagr']:.4%}")
print(f"   CAGR (calendar yrs)  {c_cal:.4%}   ({yrs_cal:.2f} calendar years)")
print(f"   max drawdown         {mdd(led['nav']):.4%}   engine says {m['Strategy']['max_drawdown']:.4%}")
for col in ["BIL (cash sleeve)", "SPY"]:
    nav = (1 + dr[col]).cumprod()
    print(f"   {col:18s} CAGR {(nav.iloc[-1]) ** (252 / n) - 1:.4%}  MDD {mdd(nav):.4%}"
          f"   engine says {m[col]['cagr']:.4%} / {m[col]['max_drawdown']:.4%}")

print("=" * 70)
print("3. FRESH YAHOO DOWNLOAD (independent of the engine and its cache)")
raw = {}
for t in ["SPY", "BIL", "IEF", "GLD", "^IRX"]:
    d = yf.Ticker(t).history(start="2006-01-01", end="2026-12-12", auto_adjust=True)
    d.index = d.index.tz_localize(None).normalize()
    raw[t] = d
win = lambda d: d.loc["2007-06-01":"2026-12-11"]
spy = win(raw["SPY"])
print(f"   SPY sessions in window: {len(spy)}  (engine: {n})")
spy_bh = spy["Close"] / spy["Open"].iloc[0]          # buy at first open, hold
yrs = len(spy) / 252
print(f"   SPY buy&hold: CAGR {spy_bh.iloc[-1] ** (1 / yrs) - 1:.4%}  "
      f"MDD {mdd(spy_bh):.4%}  (peak-to-trough on daily closes)")
bil = win(raw["BIL"])
bil_bh = bil["Close"] / bil["Open"].iloc[0]
print(f"   BIL buy&hold: CAGR {bil_bh.iloc[-1] ** (1 / yrs) - 1:.4%}")
irx = win(raw["^IRX"])["Close"].reindex(spy.index).ffill()
irx_nav = (1 + irx / 100 / 252).cumprod()
print(f"   ^IRX 3m T-bill yield compounded daily: CAGR {irx_nav.iloc[-1] ** (1 / yrs) - 1:.4%}")
pk = spy_bh.cummax()
trough = (spy_bh / pk - 1).idxmin()
peak = spy_bh.loc[:trough].idxmax()
print(f"   SPY worst drawdown: peak {peak.date()} -> trough {trough.date()}")
navs = led["nav"]
trough_s = (navs / navs.cummax() - 1).idxmin()
peak_s = navs.loc[:trough_s].idxmax()
print(f"   C1  worst drawdown: peak {peak_s.date()} -> trough {trough_s.date()}")

print("=" * 70)
print("4. TRANSACTION COSTS (from fills.csv)")
fills["bps"] = fills["Cost"] / fills["Notional"] * 1e4
g = fills.groupby("Symbol").agg(fills=("Cost", "size"), notional=("Notional", "sum"),
                                cost=("Cost", "sum"), bps_min=("bps", "min"), bps_max=("bps", "max"))
print(g.to_string(float_format=lambda x: f"{x:,.2f}"))
tot = fills["Cost"].sum()
print(f"   total cost ${tot:,.0f} over {yrs:.1f} yrs; engine says ${m['Strategy']['cost_sum']:,.0f}")
avg_nav = led["nav"].mean()
print(f"   avg cost per year as % of avg NAV: {tot / yrs / avg_nav:.3%}")
risk = fills[fills.Symbol != "BIL"]
print(f"   risk-asset turnover (bought+sold) per year: {risk.Notional.sum() / avg_nav / yrs:.2f}x NAV")
print(f"   trading days with any fill: {fills.Date.nunique()} of {n}")
gross_ret = led["return"] + led["cost"] / led["nav"].shift(1).fillna(CAP)
gross_nav = (1 + gross_ret).cumprod()
print(f"   CAGR before costs (approx) {gross_nav.iloc[-1] ** (252 / n) - 1:.4%} vs after {c:.4%}")

print("=" * 70)
print("5. TIMING: is today's target traded at the NEXT open (no look-ahead)?")
tw = led[[f"{s}_target_weight" for s in ["SPY", "IEF", "GLD"]]]
tw.columns = ["SPY", "IEF", "GLD"]
prev_sig = sig[["SPY", "IEF", "GLD"]].shift(1).reindex(tw.index)
diff = (tw - prev_sig).abs().iloc[1:].max().max()
print(f"   max |target(t) - signal(t-1)| = {diff:.2e}  (0 means one-session lag)")
f2 = fills[(fills.Symbol != "BIL") & (fills.Side == "BUY")].head(3)
for _, r in f2.iterrows():
    yo = raw[r.Symbol].loc[r.Date, "Open"]
    print(f"   {r.Date.date()} {r.Symbol} BUY fill {r.Price:.4f} vs Yahoo open that day {yo:.4f}")

print("=" * 70)
print("6. TREND GATE re-derived from the fresh Yahoo closes (own code)")
for s in ["SPY", "IEF", "GLD"]:
    cl = raw[s]["Close"]
    sma = cl.rolling(200).mean()
    st, out = 0, []
    for p, a in zip(cl, sma):
        if np.isnan(a):
            out.append(np.nan); continue
        if p > 1.01 * a: st = 1
        elif p < 0.99 * a: st = 0
        out.append(st)
    gate = pd.Series(out, cl.index).reindex(sig.index)
    agree = (gate == sig[f"{s}_gate"]).mean()
    print(f"   {s}: gate agrees with engine on {agree:.2%} of {len(sig)} days")
    print(f"        2008-10-15 engine={sig.loc['2008-10-15', f'{s}_gate']} mine={gate.loc['2008-10-15']}")
