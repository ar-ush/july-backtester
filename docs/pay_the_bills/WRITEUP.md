# Pay the Bills: Multi-Asset Trend Risk Parity (SPY / IEF / GLD, idle cash in BIL)

**Result, 2007-06-01 to 2026-12-11, after costs**
- **CAGR 6.31%.** BIL earned 1.42% and the 3-month T-bill 1.48%, so the excess over cash is **+4.8%/yr**.
- **Max drawdown −8.3%.** SPY's was **−55.2%**.
- **Setup:** Yahoo total-return prices on the repo's target-weight engine. Signal at the close, trade at the next open, settled cash only. Costs are 5 bps per trade on SPY, IEF and GLD and 1 bp on BIL.
- **Files:** code in `custom_strategies/pay_the_bills.py` (`PTB C1`); evidence in `docs/pay_the_bills/RESEARCH_LOG.md`.

**Idea.** Hold three assets that behave differently in crises (US stocks, 7–10y Treasuries, gold), each only while it is in an uptrend. Each gets an equal risk budget, and the whole basket is capped at 8% forecast volatility. Every unused dollar sits in BIL, so the "off" position earns exactly the hurdle. The excess is therefore Σwᵢ(rᵢ − r_cash) − costs: we take risk only when the trend says it is being paid for.

**Rule** (inputs up to the decision close):
1. **Trend gate:** gᵢ turns on when Pᵢ > 1.01·SMA200, off when Pᵢ < 0.99·SMA200, and otherwise keeps its state.
2. **Inverse-vol slots:** wᵢ proportional to gᵢ/σ̂ᵢ, using EWMA volatility with λ=0.94. An off slot's weight moves to BIL.
3. **Volatility cap:** scale the book so √(w′Σ̂w·252) ≤ 8% and the total invested is ≤ 100%.

**Why it should work**
- **Time-series momentum.** Trends persist over 1–12 months across asset classes (Moskowitz–Ooi–Pedersen 2012; Hurst–Ooi–Pedersen 2017). In 2008 the gate held 0% SPY, and the strategy returned +12% while SPY lost −37%.
- **Diversification.** Treasuries and gold have tended to rally in equity crashes, and inverse-vol sizing stops one asset dominating.
- **Volatility clusters,** so the volatility cap cuts exposure as turbulence builds.
- **The excess is spread across sleeves:** SPY +2.2, GLD +1.8 and IEF +1.1 percentage points a year.

**Evidence**
- **Rules fixed first.** Excess ≥ 2% over the *higher* of BIL and ^IRX, and drawdown below SPY's.
- **Variants.** I tested 11 variants on the repo's own engine.
- **Null model.** A static SPY/BIL mix with the same −8% drawdown earns only +1.6% over cash.
- **Defaults are not tuned.** All 18 grid cells pass (lookback 150/200/250 × vol 6/8/10% × hysteresis 0/1%), with excess of 3.4–5.2%.
- **Start dates.** It passes for every start year from 2007 to 2022.
- **Rolling windows.** Its drawdown is below SPY's in all 67 rolling 3-year windows.
- **Stress tests.** Excess is +3.8% at 4× costs and +4.7% with a one-day execution delay.
- **Statistics.** Block bootstrap gives P(excess < 2%) = 1.8%; the t-statistic is 3.3.

**What didn't work**
- **SPY trend gate alone:** −25% drawdown in the 2020 gap crash, and −15% vs cash in 2022.
- **Vol targeting alone:** −14% vs cash in 2008.
- **Adding DBC, EFA and TLT:** drawdown rose to −12%.
- **Averaging five SMA lookbacks:** doubled turnover and failed at 4× costs.
- **Grossman–Zhou drawdown-budget controller:** it bounded drawdown but "cash lock" after losses cost about 1.4 pp/yr.
- **VIX term-structure filter:** 13× annual turnover.
- **No hysteresis:** turnover rose from 8.5× to 15×, and every grid cell got worse.

**Where it could fail**
- **Stocks and bonds falling together while gold stalls.** 2022 returned −4.4% against +1.4% for cash, and the worst drawdown was Mar–Jun 2022.
- **Choppy, trendless years,** such as 2015 (−4.7%).
- **High cash rates leave a thinner margin.** In 2023 it returned +6.6% against 4.9% for cash.
- **Overnight gaps,** which hit before the volatility estimate reacts.
- **Trend-premium decay** in a sample with few independent crises.
- **Trading costs above about 45 bps a trade.**
- **Selection bias.** I picked C1 after seeing 11 backtests, so only forward testing is truly out of sample.
