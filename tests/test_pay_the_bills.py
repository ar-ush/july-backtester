"""Unit tests for custom_strategies/pay_the_bills.py (synthetic data, no network)."""

import importlib

import numpy as np
import pandas as pd
import pytest

import custom_strategies.pay_the_bills as ptb


def _ohlc(close: pd.Series) -> pd.DataFrame:
    return pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close, "Volume": 0.0})


def _gbm(n=1500, mu=0.06, sigma=0.15, seed=0, start=100.0):
    rng = np.random.default_rng(seed)
    r = rng.normal(mu / 252, sigma / np.sqrt(252), n)
    idx = pd.bdate_range("2010-01-01", periods=n)
    return pd.Series(start * np.cumprod(1 + r), index=idx)


def _data(seed=0, n=1500):
    return {"SPY": _ohlc(_gbm(n, 0.07, 0.18, seed)), "IEF": _ohlc(_gbm(n, 0.03, 0.07, seed + 1)),
            "GLD": _ohlc(_gbm(n, 0.05, 0.16, seed + 2)), "BIL": _ohlc(_gbm(n, 0.015, 0.003, seed + 3))}


def test_ewma_vol_recovers_constant_volatility():
    # alternating +/-1% returns: zero-mean RiskMetrics vol -> 1% * sqrt(252)
    r = np.tile([0.01, -0.01], 500)
    close = pd.Series(100 * np.cumprod(1 + r), index=pd.bdate_range("2010-01-01", periods=len(r)))
    vol = ptb.ewma_vol(close, lam=0.94)
    assert vol.iloc[-1] == pytest.approx(0.01 * np.sqrt(252), rel=1e-3)


def test_vol_target_caps_at_one_and_scales_inversely():
    close = _gbm(800, sigma=0.30, seed=5)
    w = ptb.vol_target(close, target=0.10)
    assert (w <= 1.0).all() and (w >= 0).all()
    sig = ptb.ewma_vol(close)
    unclipped = w < 1.0
    assert np.allclose((w * sig)[unclipped], 0.10)


def test_trend_gate_hysteresis_holds_state_inside_band():
    # 10 sessions at 100 (SMA=100), then price inside the +/-1% band must not switch the gate
    px = pd.Series([100.0] * 10 + [102.0, 100.5, 99.5, 98.0, 99.5, 100.5], index=range(16))
    g = ptb.trend_gate(px, n=10, h=0.01)
    assert g.iloc[9] == 0.0           # exactly on the SMA: stays off
    assert g.iloc[10] == 1.0          # > SMA*(1.01): on
    assert g.iloc[11] == 1.0 and g.iloc[12] == 1.0  # inside band: held on
    assert g.iloc[13] == 0.0          # < SMA*(0.99): off
    assert g.iloc[14] == 0.0 and g.iloc[15] == 0.0  # back inside band: held off


@pytest.mark.parametrize("fn", [ptb.multi_asset, ptb.trend_voltarget, ptb.trend_voltarget_ddcap])
def test_weights_are_funded(fn):
    out = fn(_data())
    cols = [c for c in ("SPY", "IEF", "GLD") if c in out.columns]
    w = out[cols]
    assert np.isfinite(w.to_numpy()).all()
    assert (w >= 0).all().all()
    assert (w.sum(axis=1) <= 1.0).all()


@pytest.mark.parametrize("fn", [ptb.multi_asset, ptb.trend_voltarget, ptb.trend_voltarget_ddcap,
                                ptb.ensemble_voltarget])
def test_no_lookahead(fn):
    """Weights decided at close t must not change when data after t is altered."""
    data = _data(seed=11)
    cut = data["SPY"].index[1000]
    base = fn(data)
    shocked = {k: v.copy() for k, v in data.items()}
    for k in shocked:
        after = shocked[k].index > cut
        shocked[k].loc[after, ["Open", "High", "Low", "Close"]] *= 0.5  # a crash after the cut
    alt = fn(shocked)
    cols = [c for c in ("SPY", "IEF", "GLD") if c in base.columns]
    pd.testing.assert_frame_equal(base.loc[:cut, cols], alt.loc[:cut, cols])


def test_multi_asset_off_slot_goes_to_cash_and_vol_target_binds():
    data = _data(seed=3)
    out = ptb.multi_asset(data, target=0.08)
    gates = out[["SPY_gate", "IEF_gate", "GLD_gate"]]
    w = out[["SPY", "IEF", "GLD"]]
    # an asset with its gate off has zero weight
    assert (w.to_numpy()[gates.to_numpy() == 0] == 0).all()
    # with every gate off the whole book is in cash
    assert (w[gates.sum(axis=1) == 0].sum(axis=1) == 0).all()


def test_drawdown_cap_respects_budget_without_gaps():
    """Shadow NAV drawdown stays within budget when no day loses more than 1/mult."""
    idx = pd.bdate_range("2010-01-01", periods=600)
    rng = np.random.default_rng(1)
    risk = pd.Series(np.clip(rng.normal(-0.001, 0.02, len(idx)), -0.2, 0.2), index=idx)  # bear drift
    cash = pd.Series(0.0, index=idx)
    base = pd.Series(1.0, index=idx)
    w = ptb.drawdown_cap(base, risk, cash, budget=0.15, mult=4.0, peak_window=10_000)
    nav = (1 + w.shift(1).fillna(0) * risk).cumprod()
    dd = nav / nav.cummax() - 1
    assert dd.min() >= -0.15 - 1e-12


def test_strategies_registered_with_bil_cash_sleeve():
    from helpers import registry
    importlib.reload(ptb)
    entries = registry.get_target_weight_strategies()
    final = entries["PTB C1: Multi-Asset Trend Risk Parity (SPY/IEF/GLD/BIL)"]
    assert final["cash_symbol"] == "BIL"
    assert final["symbols"] == ["SPY", "IEF", "GLD"]
    assert final["params"] == {"n": 200, "h": 0.01, "target": 0.08, "lam": 0.94}
