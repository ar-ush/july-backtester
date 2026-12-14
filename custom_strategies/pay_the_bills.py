"""Pay the Bills strategies: beat T-bills by 1-2%/yr with a smaller max drawdown than SPY.

All strategies run on the fully funded target-weight engine (issue #487,
docs/TARGET_WEIGHT_PORTFOLIOS.md): every dollar not in a risk product sits in
the T-bill ETF BIL (the cash sleeve), so idle cash earns the T-bill rate. BIL
is used instead of SGOV because it has history from 2007-05-30, which lets the
test include the 2008 crisis.

Row ``t`` of every weight frame is decided from data up to and including the
close of session ``t``; the engine executes it at the open of ``t+1``.

Signal building blocks (all causal):

* ``ewma_vol``      RiskMetrics EWMA volatility, sigma^2_t = lam*sigma^2_{t-1} + (1-lam)*r_t^2,
                    annualised with sqrt(252).
* ``vol_target``    w = min(cap, sigma* / sigma_hat): scale exposure so the
                    position's forecast volatility is at most sigma*.
* ``trend_gate``    1 when price > SMA_n*(1+h), 0 when price < SMA_n*(1-h),
                    otherwise yesterday's state (hysteresis band against whipsaw).
* ``trend_score``   fraction of lookbacks n in a set for which price > SMA_n
                    (an ensemble, so there is no single-lookback cliff).
* ``drawdown_cap``  Grossman-Zhou / CPPI cap  w <= m * (W - (1-D)*M) / W on a
                    shadow NAV, where M is the rolling peak of the NAV.
"""

import numpy as np
import pandas as pd

from helpers.registry import register_target_weight

CASH = "BIL"
COSTS = {"SPY": 5.0, "IEF": 5.0, "GLD": 5.0, "BIL": 1.0}
PERIODS = {
    "2007-2012 (GFC, euro crisis)": ("2007-06-01", "2012-12-31"),
    "2013-2019 (ZIRP exit)": ("2013-01-01", "2019-12-31"),
    "2020 onward (COVID, 2022, 2025)": ("2020-01-01", None),
    "2022 (stock-bond selloff)": ("2022-01-01", "2022-12-31"),
    "Hold-out 2019 onward": ("2019-01-01", None),
}


# ---------------------------------------------------------------------------
# Building blocks
# ---------------------------------------------------------------------------

def ewma_vol(close: pd.Series, lam: float = 0.94) -> pd.Series:
    """Annualised RiskMetrics EWMA volatility of simple daily returns (zero-mean)."""
    r = close.pct_change(fill_method=None).fillna(0.0)
    var = r.pow(2).ewm(alpha=1.0 - lam, adjust=False).mean()
    return np.sqrt(var * 252.0)


def vol_target(close: pd.Series, target: float, lam: float = 0.94, cap: float = 1.0) -> pd.Series:
    """Exposure that caps forecast volatility at ``target``: min(cap, target / sigma_hat)."""
    sig = ewma_vol(close, lam).clip(lower=1e-4)
    return (target / sig).clip(upper=cap)


def trend_gate(close: pd.Series, n: int = 200, h: float = 0.01) -> pd.Series:
    """Hysteresis trend gate: on above SMA_n*(1+h), off below SMA_n*(1-h), else hold state."""
    sma = close.rolling(n, min_periods=n).mean().to_numpy()
    px = close.to_numpy()
    out = np.zeros(len(px))
    state = 0.0
    for i in range(len(px)):
        if np.isfinite(sma[i]):
            if px[i] > sma[i] * (1 + h):
                state = 1.0
            elif px[i] < sma[i] * (1 - h):
                state = 0.0
        out[i] = state
    return pd.Series(out, index=close.index)


def trend_score(close: pd.Series, lookbacks=(50, 100, 150, 200, 250)) -> pd.Series:
    """Fraction of lookbacks for which close > SMA_n (0, 1/k, ..., 1)."""
    votes = [(close > close.rolling(n, min_periods=n).mean()).astype(float) for n in lookbacks]
    return sum(votes) / len(votes)


def drawdown_cap(base_w: pd.Series, risk_ret: pd.Series, cash_ret: pd.Series,
                 budget: float = 0.15, mult: float = 4.0, peak_window: int = 252) -> pd.Series:
    """Grossman-Zhou drawdown controller applied on top of ``base_w``.

    Runs a causal shadow NAV of ``w*risk + (1-w)*cash`` (close-to-close) and caps
    the weight at ``mult * cushion`` with ``cushion = 1 - (1-budget)*M/W``. ``M`` is
    the peak of the shadow NAV over the last ``peak_window`` sessions (a rolling
    peak, so the controller cannot lock into cash forever after a loss).
    """
    bw = base_w.to_numpy(dtype=float)
    rr = risk_ret.reindex(base_w.index).fillna(0.0).to_numpy()
    cr = cash_ret.reindex(base_w.index).fillna(0.0).to_numpy()
    n = len(bw)
    out = np.zeros(n)
    nav = np.ones(n)
    w_prev = 0.0
    for i in range(n):
        if i > 0:
            nav[i] = nav[i - 1] * (1 + w_prev * rr[i] + (1 - w_prev) * cr[i])
        lo = max(0, i - peak_window + 1)
        peak = nav[lo:i + 1].max()
        cushion = max(0.0, 1.0 - (1.0 - budget) * peak / nav[i])
        w = min(bw[i], mult * cushion)
        out[i] = max(0.0, w)
        w_prev = out[i]
    return pd.Series(out, index=base_w.index)


def _ret(df: pd.DataFrame) -> pd.Series:
    return df["Close"].pct_change(fill_method=None).fillna(0.0)


def _frame(weights: dict, **diag) -> pd.DataFrame:
    out = pd.DataFrame(weights)
    for k, v in diag.items():
        out[k] = v
    return out


# ---------------------------------------------------------------------------
# Signal functions (pure; the research script calls these with other params)
# ---------------------------------------------------------------------------

def static_mix(data, w=0.3):
    spy = data["SPY"]["Close"]
    return _frame({"SPY": pd.Series(w, index=spy.index)}, state="static")


def trend_only(data, n=200, h=0.01):
    spy = data["SPY"]["Close"]
    g = trend_gate(spy, n, h)
    return _frame({"SPY": g}, trend_on=g, state=np.where(g > 0, "risk_on", "cash"))


def voltarget_only(data, target=0.10, lam=0.94):
    spy = data["SPY"]["Close"]
    v = vol_target(spy, target, lam)
    return _frame({"SPY": v}, vol_scale=v, spy_vol=ewma_vol(spy, lam), state="vol_target")


def trend_voltarget(data, n=200, h=0.01, target=0.10, lam=0.94):
    spy = data["SPY"]["Close"]
    g = trend_gate(spy, n, h)
    v = vol_target(spy, target, lam)
    w = g * v
    return _frame({"SPY": w}, trend_on=g, vol_scale=v, spy_vol=ewma_vol(spy, lam),
                  state=np.where(g > 0, "risk_on", "cash"))


def ensemble_voltarget(data, target=0.10, lam=0.94, lookbacks=(50, 100, 150, 200, 250)):
    spy = data["SPY"]["Close"]
    s = trend_score(spy, lookbacks)
    v = vol_target(spy, target, lam)
    w = s * v
    return _frame({"SPY": w}, trend_score=s, vol_scale=v, spy_vol=ewma_vol(spy, lam),
                  state=np.where(s > 0, "risk_on", "cash"))


def trend_voltarget_ddcap(data, n=200, h=0.01, target=0.10, lam=0.94,
                          budget=0.15, mult=4.0, peak_window=252):
    base = trend_voltarget(data, n=n, h=h, target=target, lam=lam)
    w = drawdown_cap(base["SPY"], _ret(data["SPY"]), _ret(data[CASH]), budget, mult, peak_window)
    base["SPY"] = w
    base["dd_capped"] = (w < base["trend_on"] * base["vol_scale"] - 1e-12).astype(float)
    return base


def trend_voltarget_vix(data, n=200, h=0.01, target=0.10, lam=0.94, backwardation_scale=0.0):
    """Trend x vol target, cut to ``backwardation_scale`` when VIX > VIX3M (stress)."""
    base = trend_voltarget(data, n=n, h=h, target=target, lam=lam)
    vix = data["vix"]["Close"].reindex(base.index).ffill()
    vix3m = data["vix3m"]["Close"].reindex(base.index).ffill()
    stress = (vix > vix3m).astype(float)
    base["SPY"] = base["SPY"] * (1 - stress * (1 - backwardation_scale))
    base["vix_term_ratio"] = vix / vix3m
    return base


def multi_asset(data, n=200, h=0.01, target=0.08, lam=0.94, assets=("SPY", "IEF", "GLD"),
                lookbacks=None):
    """Per-asset trend gate x inverse-vol risk budget, scaled to a portfolio vol target.

    Each asset owns a fixed inverse-volatility slot; a slot whose trend gate is
    off goes to cash (not re-spread). The basket is then scaled so its EWMA
    covariance forecast volatility is at most ``target``, never above 100%.
    With ``lookbacks`` set, each asset's gate is the ensemble ``trend_score``
    (share of SMA lookbacks it is above) instead of the single-SMA gate.
    """
    closes = pd.DataFrame({a: data[a]["Close"] for a in assets}).dropna()
    rets = closes.pct_change(fill_method=None).fillna(0.0)
    if lookbacks:
        gates = pd.DataFrame({a: trend_score(closes[a], lookbacks) for a in assets})
    else:
        gates = pd.DataFrame({a: trend_gate(closes[a], n, h) for a in assets})
    vols = pd.DataFrame({a: ewma_vol(closes[a], lam) for a in assets}).clip(lower=1e-4)
    inv = 1.0 / vols
    slot = inv.div(inv.sum(axis=1), axis=0)           # inverse-vol weights summing to 1
    raw = slot * gates                                # off slots -> cash
    # EWMA covariance recursion S_t = lam*S_{t-1} + (1-lam) r_t r_t'
    R = rets.to_numpy()
    W = raw.to_numpy()
    S = np.cov(R[:60].T) if len(R) > 60 else np.eye(len(assets)) * 1e-4
    scale = np.zeros(len(R))
    for i in range(len(R)):
        S = lam * S + (1 - lam) * np.outer(R[i], R[i])
        pv = float(np.sqrt(max(W[i] @ S @ W[i], 0.0) * 252.0))
        tot = W[i].sum()
        if tot <= 0:
            scale[i] = 0.0
            continue
        k = target / pv if pv > 0 else 1.0 / tot
        # no leverage: sum of weights <= 1 (the 1e-9 keeps float rounding off 100%)
        scale[i] = min(k, (1.0 - 1e-9) / tot)
    weights = raw.mul(scale, axis=0)
    diag = {f"{a}_gate": gates[a] for a in assets}
    diag["gross"] = weights.sum(axis=1)
    diag["state"] = np.where(weights.sum(axis=1) > 0, "risk_on", "cash")
    return _frame({a: weights[a] for a in assets}, **diag)


# ---------------------------------------------------------------------------
# Registered strategies (run with --portfolio-strategy "<name>")
# ---------------------------------------------------------------------------

_COMMON = dict(cash_symbol=CASH, report_periods=PERIODS)


@register_target_weight(
    name="PTB Null: Static 30/70 SPY/BIL", symbols=["SPY"], exposure={"SPY": 1.0},
    cost_bps={"SPY": COSTS["SPY"], "BIL": COSTS["BIL"]}, band=0.05, params={"w": 0.3},
    portfolio_name="SPY-BIL", description="Null model: constant 30% SPY, 70% BIL, 5pp band.", **_COMMON)
def ptb_static(data, **p):
    return static_mix(data, **p)


@register_target_weight(
    name="PTB A1: Trend Gate (SPY/BIL)", symbols=["SPY"], exposure={"SPY": 1.0},
    cost_bps={"SPY": COSTS["SPY"], "BIL": COSTS["BIL"]}, band=0.05, params={"n": 200, "h": 0.01},
    portfolio_name="SPY-BIL", description="100% SPY above its 200d SMA (1% hysteresis), else BIL.", **_COMMON)
def ptb_trend(data, **p):
    return trend_only(data, **p)


@register_target_weight(
    name="PTB A2: Vol Target (SPY/BIL)", symbols=["SPY"], exposure={"SPY": 1.0},
    cost_bps={"SPY": COSTS["SPY"], "BIL": COSTS["BIL"]}, band=0.05,
    params={"target": 0.10, "lam": 0.94},
    portfolio_name="SPY-BIL", description="SPY scaled to 10% EWMA vol, rest BIL.", **_COMMON)
def ptb_voltarget(data, **p):
    return voltarget_only(data, **p)


@register_target_weight(
    name="PTB A3: Trend x Vol Target (SPY/BIL)", symbols=["SPY"], exposure={"SPY": 1.0},
    cost_bps={"SPY": COSTS["SPY"], "BIL": COSTS["BIL"]}, band=0.05,
    params={"n": 200, "h": 0.01, "target": 0.10, "lam": 0.94},
    portfolio_name="SPY-BIL",
    description="SPY above 200d SMA (1% hysteresis), sized to 10% EWMA vol; rest in BIL.", **_COMMON)
def ptb_trend_voltarget(data, **p):
    return trend_voltarget(data, **p)


@register_target_weight(
    name="PTB A4: Trend Ensemble x Vol Target (SPY/BIL)", symbols=["SPY"], exposure={"SPY": 1.0},
    cost_bps={"SPY": COSTS["SPY"], "BIL": COSTS["BIL"]}, band=0.05,
    params={"target": 0.10, "lam": 0.94, "lookbacks": (50, 100, 150, 200, 250)},
    portfolio_name="SPY-BIL",
    description="Share of 5 SMA lookbacks SPY is above, times 10% EWMA vol target; rest BIL.", **_COMMON)
def ptb_ensemble(data, **p):
    return ensemble_voltarget(data, **p)


@register_target_weight(
    name="PTB B1: Trend x Vol Target + DD Budget (SPY/BIL)", symbols=["SPY"], exposure={"SPY": 1.0},
    cost_bps={"SPY": COSTS["SPY"], "BIL": COSTS["BIL"]}, band=0.05,
    params={"n": 200, "h": 0.01, "target": 0.10, "lam": 0.94,
            "budget": 0.15, "mult": 4.0, "peak_window": 252},
    portfolio_name="SPY-BIL",
    description="A3 capped by a Grossman-Zhou drawdown controller (15% budget, m=4).", **_COMMON)
def ptb_ddcap(data, **p):
    return trend_voltarget_ddcap(data, **p)


@register_target_weight(
    name="PTB E1: Trend x Vol Target + VIX Term Structure (SPY/BIL)", symbols=["SPY"],
    exposure={"SPY": 1.0}, signal_symbols={"vix": "I:VIX", "vix3m": "^VIX3M"},
    cost_bps={"SPY": COSTS["SPY"], "BIL": COSTS["BIL"]}, band=0.05,
    params={"n": 200, "h": 0.01, "target": 0.10, "lam": 0.94, "backwardation_scale": 0.0},
    portfolio_name="SPY-BIL",
    description="A3, flat when VIX > VIX3M (inverted volatility curve = stress).", **_COMMON)
def ptb_vix(data, **p):
    return trend_voltarget_vix(data, **p)


@register_target_weight(
    name="PTB C1: Multi-Asset Trend Risk Parity (SPY/IEF/GLD/BIL)", symbols=["SPY", "IEF", "GLD"],
    exposure=None, cost_bps={"SPY": 5.0, "IEF": 5.0, "GLD": 5.0, "BIL": 1.0}, band=0.05,
    params={"n": 200, "h": 0.01, "target": 0.08, "lam": 0.94},
    portfolio_name="SPY-IEF-GLD-BIL",
    description="Each of SPY/IEF/GLD on above its 200d SMA, inverse-vol slots, 8% portfolio vol target; rest BIL.",
    **_COMMON)
def ptb_multi(data, **p):
    return multi_asset(data, **p)


@register_target_weight(
    name="PTB C2: Multi-Asset Trend Risk Parity + Commodities (SPY/IEF/GLD/DBC/BIL)",
    symbols=["SPY", "IEF", "GLD", "DBC"], exposure=None,
    cost_bps={"SPY": 5.0, "IEF": 5.0, "GLD": 5.0, "DBC": 5.0, "BIL": 1.0}, band=0.05,
    params={"n": 200, "h": 0.01, "target": 0.08, "lam": 0.94, "assets": ("SPY", "IEF", "GLD", "DBC")},
    portfolio_name="SPY-IEF-GLD-DBC-BIL",
    description="C1 plus a commodity sleeve (DBC) for inflation regimes such as 2022.", **_COMMON)
def ptb_multi_dbc(data, **p):
    return multi_asset(data, **p)


@register_target_weight(
    name="PTB C3: Multi-Asset Trend Risk Parity, 6 assets (SPY/EFA/IEF/TLT/GLD/DBC/BIL)",
    symbols=["SPY", "EFA", "IEF", "TLT", "GLD", "DBC"], exposure=None,
    cost_bps={"SPY": 5.0, "EFA": 5.0, "IEF": 5.0, "TLT": 5.0, "GLD": 5.0, "DBC": 5.0, "BIL": 1.0},
    band=0.05,
    params={"n": 200, "h": 0.01, "target": 0.08, "lam": 0.94,
            "assets": ("SPY", "EFA", "IEF", "TLT", "GLD", "DBC")},
    portfolio_name="SPY-EFA-IEF-TLT-GLD-DBC-BIL",
    description="Broader trend risk parity: US/intl equity, 7-10y and 20y Treasuries, gold, commodities.",
    **_COMMON)
def ptb_multi_6(data, **p):
    return multi_asset(data, **p)


@register_target_weight(
    name="PTB C4: Multi-Asset Trend Ensemble Risk Parity (SPY/IEF/GLD/BIL)", symbols=["SPY", "IEF", "GLD"],
    exposure=None, cost_bps={"SPY": 5.0, "IEF": 5.0, "GLD": 5.0, "BIL": 1.0}, band=0.05,
    params={"target": 0.08, "lam": 0.94, "lookbacks": (50, 100, 150, 200, 250)},
    portfolio_name="SPY-IEF-GLD-BIL",
    description="C1 with each asset's gate = share of 5 SMA lookbacks it is above (no single-lookback cliff).",
    **_COMMON)
def ptb_multi_ens(data, **p):
    return multi_asset(data, **p)
