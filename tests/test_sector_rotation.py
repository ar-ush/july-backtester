"""Unit tests for custom_strategies/sector_rotation.py (synthetic data, no network)."""

import importlib

import numpy as np
import pandas as pd
import pytest

import custom_strategies.sector_rotation as sr

SECTORS = list(sr.SECTORS)


def _ohlc(close: pd.Series) -> pd.DataFrame:
    return pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close, "Volume": 0.0})


def _data(seed=0, n=1200, drifts=None):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2010-01-01", periods=n)
    out = {}
    for k, s in enumerate(SECTORS):
        mu = drifts[k] if drifts is not None else rng.uniform(-0.05, 0.15)
        r = rng.normal(mu / 252, 0.20 / np.sqrt(252), n)
        out[s] = _ohlc(pd.Series(100 * np.cumprod(1 + r), index=idx))
    out["BIL"] = _ohlc(pd.Series(100 * np.cumprod(np.full(n, 1 + 0.01 / 252)), index=idx))
    return out


def test_month_end_flags_last_session_of_each_month():
    idx = pd.DatetimeIndex(["2024-01-30", "2024-01-31", "2024-02-01", "2024-02-29", "2024-03-01"])
    assert list(sr.month_end_flags(idx)) == [False, True, False, True, False]


def test_weights_funded_and_at_most_top_names():
    out = sr.sector_rotation(_data())
    w = out[SECTORS]
    assert np.isfinite(w.to_numpy()).all()
    assert (w >= 0).all().all()
    assert (w.sum(axis=1) <= 1.0).all()
    assert ((w > 0).sum(axis=1) <= 3).all()
    # each slot is at most 1/3 of the book (scale never above 1)
    assert (w.max(axis=1) <= 1 / 3 + 1e-12).all()


def test_vol_target_binds_on_forecast():
    out = sr.sector_rotation(_data(seed=4), target=0.10)
    on = out[out.gross > 0]
    raw_full = on.n_held / 3.0
    scaled = on.gross < raw_full - 1e-9          # days the vol cap bound
    assert scaled.any()
    # forecast vol of the scaled basket = gross/raw * forecast of the unscaled basket = target
    np.testing.assert_allclose((on.gross / raw_full * on.basket_vol_forecast)[scaled], 0.10, rtol=1e-9)


def test_new_names_only_enter_at_month_end():
    out = sr.sector_rotation(_data(seed=2))
    held = out[SECTORS] > 0
    entered = held & ~held.shift(1, fill_value=False)
    # a name can only appear on a month-end row (the engine buys it at the next open)
    assert entered.to_numpy().any()
    assert (~entered.any(axis=1) | out["month_end"]).all()


def test_daily_exit_sells_when_below_sma_and_slot_stays_cash():
    data = _data(seed=7, drifts=[0.30] * len(SECTORS))
    out = sr.sector_rotation(data, n=50, h=0.0)
    closes = pd.DataFrame({s: data[s]["Close"] for s in SECTORS})
    below = closes < closes.rolling(50).mean()
    w = out[SECTORS]
    # never held on a close where it is below its SMA
    assert not (w.gt(0) & below).any().any()
    # with daily_exit off a held name can sit below its SMA mid-month
    out2 = sr.sector_rotation(data, n=50, h=0.0, daily_exit=False)
    assert (out2[SECTORS].gt(0) & below).any().any()


def test_picks_are_the_highest_momentum_eligible_names():
    drifts = np.linspace(-0.10, 0.40, len(SECTORS))  # XLY strongest by construction
    data = _data(seed=1, n=1500, drifts=drifts)
    out = sr.sector_rotation(data, target=None)
    closes = pd.DataFrame({s: data[s]["Close"] for s in SECTORS})
    mom = closes / closes.shift(126) - 1
    sma = closes.rolling(200).mean()
    for t in out.index[out.month_end][-12:]:
        elig = [s for s in SECTORS if closes.at[t, s] > sma.at[t, s]]
        want = set(mom.loc[t, elig].sort_values(ascending=False).index[:3])
        assert set(out.loc[t, "held"].split(",")) - {""} == want


@pytest.mark.parametrize("params", [{}, {"top": 9}, {"daily_exit": False}, {"rescale": "monthly"}])
def test_no_lookahead(params):
    """Weights decided at close t must not change when data after t is altered."""
    data = _data(seed=11)
    cut = data["XLK"].index[900]
    base = sr.sector_rotation(data, **params)
    shocked = {k: v.copy() for k, v in data.items()}
    for k in shocked:
        after = shocked[k].index > cut
        shocked[k].loc[after, ["Open", "High", "Low", "Close"]] *= 0.5
    alt = sr.sector_rotation(shocked, **params)
    pd.testing.assert_frame_equal(base.loc[:cut, SECTORS], alt.loc[:cut, SECTORS])


def test_strategies_registered():
    from helpers import registry
    importlib.reload(sr)
    entries = registry.get_target_weight_strategies()
    s1 = entries["SR S1: Sector Momentum Top 3, Trend + 10% Vol (9 SPDR sectors/BIL)"]
    assert s1["cash_symbol"] == "BIL"
    assert s1["symbols"] == SECTORS
    assert s1["params"]["top"] == 3 and s1["params"]["mom"] == 126 and s1["params"]["target"] == 0.10
