"""Sector rotation across the nine original Select Sector SPDR ETFs, funded in T-bills (BIL).

Rules of the base strategy (SR S1):

* Trend rule   a sector can be held only while it closes above its 200 day SMA.
* Momentum     at each month end, hold the 3 trend-eligible sectors with the best
               6 month (126 session) total return, in equal slots of 1/3.
* Size rule    scale the whole basket so its forecast volatility (EWMA covariance,
               lambda 0.94) is at most 10% a year, never above 100% invested.
               Everything not invested sits in BIL.
* Daily exit   a held sector that closes below its 200 day SMA is sold at the next
               open. Its slot stays in BIL until the next month end; it is not
               refilled mid-month.

Universe: XLB, XLE, XLF, XLI, XLK, XLP, XLU, XLV, XLY, all trading since December
1998. XLRE (October 2015) and XLC (June 2018) are left out because the engine refuses
a product that starts after the first session. That does not leave a hole in the
market: before those funds existed, real estate stocks sat in XLF and the
communication services names (GOOGL, META, NFLX, telecoms) sat in XLK, XLY and the
old telecom part of the index, so the nine funds cover the S&P 500 throughout.

Row ``t`` of the weight frame is decided from closes up to and including ``t``; the
engine executes it at the open of ``t+1``.
"""

import numpy as np
import pandas as pd

from helpers.registry import register_target_weight
from custom_strategies.pay_the_bills import multi_asset, trend_gate

CASH = "BIL"
SECTORS = ("XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY")
COSTS = {**{s: 5.0 for s in SECTORS}, CASH: 1.0}
PERIODS = {
    "2007-2012 (GFC, euro crisis)": ("2007-06-01", "2012-12-31"),
    "2013-2019 (ZIRP exit)": ("2013-01-01", "2019-12-31"),
    "2020 onward (COVID, 2022, 2025)": ("2020-01-01", None),
    "2022 (stock-bond selloff)": ("2022-01-01", "2022-12-31"),
    "Hold-out 2019 onward": ("2019-01-01", None),
}


def month_end_flags(index: pd.DatetimeIndex) -> np.ndarray:
    """True on the last session of each calendar month in ``index``.

    The final row is never flagged: whether it ends its month is not known from
    the data, and a target decided there would trade after the window anyway.
    """
    per = index.to_period("M")
    flags = np.zeros(len(index), dtype=bool)
    flags[:-1] = per[:-1] != per[1:]
    return flags


def sector_rotation(data, n=200, h=0.0, mom=126, skip=0, top=3, target=0.10, lam=0.94,
                    sectors=SECTORS, daily_exit=True, trend=True, rescale="daily"):
    """Month-end momentum selection among trend-eligible sectors, vol-targeted, rest in cash.

    Parameters
    ----------
    n, h        SMA length and hysteresis band of the trend gate (h=0: plain close vs SMA).
    mom, skip   momentum = close[t-skip] / close[t-mom] - 1 (skip=21, mom=252 gives 12-1).
    top         number of slots; each held sector gets 1/top before vol scaling, and a
                slot with no eligible sector stays in cash.
    target      basket volatility cap (annualised); None turns vol scaling off.
    daily_exit  sell a held sector the day after it closes below its SMA (else hold to month end).
    trend       False drops the trend rule (pure momentum ranking).
    rescale     "daily": the vol scale is updated every session (the engine's 5 point band
                limits trading); "monthly": the scale is set at month end and only changes
                when a sector exits.
    """
    sectors = list(sectors)
    closes = pd.DataFrame({s: data[s]["Close"] for s in sectors}).dropna()
    idx = closes.index
    rets = closes.pct_change(fill_method=None).fillna(0.0).to_numpy()
    if trend:
        gates = pd.DataFrame({s: trend_gate(closes[s], n, h) for s in sectors}).to_numpy()
    else:
        gates = np.ones(closes.shape)
    score = (closes.shift(skip) / closes.shift(mom) - 1.0).to_numpy()
    me = month_end_flags(idx)

    k_sec = len(sectors)
    S = np.cov(rets[:60].T) if len(rets) > 60 else np.eye(k_sec) * 1e-4
    W = np.zeros((len(idx), k_sec))
    pv_out = np.zeros(len(idx))
    held: list[int] = []
    scale = 0.0
    for i in range(len(idx)):
        S = lam * S + (1 - lam) * np.outer(rets[i], rets[i])
        new_month = me[i]
        if new_month:
            cand = [j for j in range(k_sec) if gates[i, j] > 0 and np.isfinite(score[i, j])]
            cand.sort(key=lambda j: score[i, j], reverse=True)
            held = cand[:top]
        elif daily_exit:
            held = [j for j in held if gates[i, j] > 0]
        raw = np.zeros(k_sec)
        raw[held] = 1.0 / top
        pv = float(np.sqrt(max(raw @ S @ raw, 0.0) * 252.0))
        pv_out[i] = pv
        if target is None:
            k = 1.0
        elif rescale == "monthly" and not new_month and i > 0:
            k = scale
        else:
            k = min(1.0, target / pv) if pv > 0 else 1.0
        scale = k
        w = raw * k
        tot = w.sum()
        if tot > 1.0 - 1e-9:  # never above 100% invested (float guard)
            w *= (1.0 - 1e-9) / tot
        W[i] = w
    weights = pd.DataFrame(W, index=idx, columns=sectors)
    out = weights.copy()
    out["n_held"] = (weights > 0).sum(axis=1)
    out["gross"] = weights.sum(axis=1)
    out["basket_vol_forecast"] = pv_out
    out["month_end"] = me
    out["held"] = [",".join(c for c, v in zip(sectors, row) if v > 0) for row in W]
    out["state"] = np.where(out["gross"] > 0, "risk_on", "cash")
    return out


# ---------------------------------------------------------------------------
# Registered strategies (run with --portfolio-strategy "<name>")
# ---------------------------------------------------------------------------

_COMMON = dict(symbols=list(SECTORS), cash_symbol=CASH, exposure=None, cost_bps=COSTS, band=0.05,
               portfolio_name="SPDR-Sectors-BIL", report_periods=PERIODS)


@register_target_weight(
    name="SR S1: Sector Momentum Top 3, Trend + 10% Vol (9 SPDR sectors/BIL)",
    params={"n": 200, "h": 0.0, "mom": 126, "skip": 0, "top": 3, "target": 0.10, "lam": 0.94,
            "daily_exit": True, "trend": True, "rescale": "daily"},
    description="Month end: the 3 sectors above their 200d SMA with the best 6 month return, equal "
                "slots, basket scaled to 10% EWMA vol (max 100%); a sector closing below its SMA is "
                "sold next open; rest BIL.",
    **_COMMON)
def sr_momentum(data, **p):
    return sector_rotation(data, **p)


@register_target_weight(
    name="SR S0: All Sectors, Trend + 10% Vol (9 SPDR sectors/BIL)",
    params={"n": 200, "h": 0.0, "mom": 126, "skip": 0, "top": 9, "target": 0.10, "lam": 0.94,
            "daily_exit": True, "trend": True, "rescale": "daily"},
    description="Control for S1 with no momentum ranking: every sector above its 200d SMA at month "
                "end gets a 1/9 slot; same vol scaling and daily exit; rest BIL.",
    **_COMMON)
def sr_all_sectors(data, **p):
    return sector_rotation(data, **p)


@register_target_weight(
    name="SR S2: Sector Trend Risk Parity, 10% Vol (9 SPDR sectors/BIL)",
    params={"n": 200, "h": 0.01, "target": 0.10, "lam": 0.94, "assets": SECTORS},
    description="The C1 design on sectors: each sector on above its 200d SMA (1% buffer), inverse-vol "
                "slots, basket scaled to 10% EWMA vol (max 100%); rest BIL. No momentum ranking.",
    **_COMMON)
def sr_risk_parity(data, **p):
    return multi_asset(data, **p)
