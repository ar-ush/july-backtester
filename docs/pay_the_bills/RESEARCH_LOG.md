# Pay the Bills: research log

Final strategy: **PTB C1: Multi-Asset Trend Risk Parity (SPY/IEF/GLD/BIL)**, from `custom_strategies/pay_the_bills.py`.
The one-page write-up is `WRITEUP.md`, and the engine tearsheet is `PayTheBills_C1_tearsheet.pdf`.

## 1. Requirements as testable rules (set before any backtest)

| Requirement | Test |
|---|---|
| Beat cash by 1–2%/yr after costs | CAGR − max(CAGR of BIL, CAGR of compounded 3-month T-bill ^IRX) ≥ **2.0%** |
| Max drawdown smaller than SPY buy-and-hold | Strategy max drawdown is smaller than SPY's over the same sessions (SPY bought at the first open, 5 bps) |

- **Test period.** 2007-06-01 (first full month of BIL) to 2026-12-11. It covers 2008, 2011, 2015–16, Q4 2018, 2020, 2022 and 2025.
- **Engine.** The repo's target-weight engine (`--portfolio-strategy`; `docs/TARGET_WEIGHT_PORTFOLIOS.md`).
  - It is fully funded and parks idle cash in BIL.
  - It decides at the prior close and executes at the next open.
  - It runs settled cash only. That mode is stricter than Reg T and is the headline in the tearsheet.
- **Why not the per-symbol engine.** It earns 0% on idle cash, and it cannot hold fractional multi-asset weights.
- **Costs.** 5 bps of traded notional on SPY, IEF, GLD, DBC, EFA and TLT, and 1 bp on BIL. The stress test uses 4×.

## 2. Hypotheses tested (11 registered strategies)

| ID | Hypothesis | Rule |
|---|---|---|
| Null | Requirements can be met with no timing at all | Constant 30% SPY / 70% BIL |
| A1 | Bear markets persist, so a trend gate avoids them | 100% SPY above SMA200 (±1% hysteresis), else BIL |
| A2 | Volatility clusters, so scaling by forecast volatility cuts drawdowns | SPY weight = min(1, 10%/σ̂_EWMA) |
| A3 | A1 and A2 complement each other | Gate × volatility target |
| A4 | Averaging lookbacks removes the dependence on any single one | Share of SMA{50..250} above × volatility target |
| B1 | Writing the drawdown limit into the position rule (Grossman–Zhou 1993) guarantees it | A3 capped at m·(W − (1−D)·M)/W on a shadow NAV, D=15%, m=4, 252-day rolling peak |
| E1 | An inverted VIX curve (VIX > VIX3M) flags stress before price does | A3, flat when VIX > VIX3M |
| C1 | Assets that behave differently in crises, each trend-gated, give a better ratio of return to drawdown | SPY/IEF/GLD, per-asset gate × inverse-volatility slot, 8% portfolio volatility target |
| C2 | Commodities help in inflation shocks (2022) | C1 + DBC |
| C3 | More breadth helps | SPY/EFA/IEF/TLT/GLD/DBC |
| C4 | Averaging lookbacks per asset | C1 with an SMA{50..250} trend score |

## 3. Baseline: full period, default parameters, after costs

The "null @ same DD" column is the excess return of the static SPY/BIL mix that has the same max drawdown.

| ID | Costs | CAGR | Max DD | Excess over cash | Null @ same DD | Sharpe vs cash | Turnover/yr | Pass | Beats null |
|---|---|---|---|---|---|---|---|---|---|
| Null | 1x | 4.33% | -17.96% | 2.85% | 2.85% | 0.51 | 0.2 | yes | no |
| A1 | 1x | 8.04% | -25.00% | 6.56% | 4.09% | 0.59 | 6.3 | yes | yes |
| A2 | 1x | 6.93% | -21.09% | 5.45% | 3.29% | 0.58 | 5.7 | yes | yes |
| A3 | 1x | 5.98% | -12.92% | 4.50% | 2.33% | 0.56 | 8.1 | yes | yes |
| A4 | 1x | 5.05% | -13.90% | 3.57% | 2.45% | 0.49 | 12.0 | yes | yes |
| A4 | 4x | 3.94% | -16.76% | 2.46% | 2.74% | 0.35 | 12.0 | yes | **no** |
| B1 | 1x | 4.61% | -11.54% | 3.13% | 2.16% | 0.55 | 3.6 | yes | yes |
| E1 | 1x | 5.20% | -10.73% | 3.72% | 2.06% | 0.50 | 13.3 | yes | yes |
| **C1** | **1x** | **6.31%** | **-8.26%** | **4.83%** | **1.63%** | **0.76** | 8.8 | **yes** | **yes** |
| **C1** | **4x** | **5.31%** | **-9.02%** | **3.83%** | 1.76% | 0.61 | 8.8 | **yes** | **yes** |
| C2 | 1x | 6.01% | -11.71% | 4.53% | 2.18% | 0.70 | 9.6 | yes | yes |
| C3 | 1x | 5.06% | -12.53% | 3.58% | 2.28% | 0.55 | 10.1 | yes | yes |
| C4 | 1x | 5.41% | -11.66% | 3.93% | 2.17% | 0.65 | 17.7 | yes | yes |
| C4 | 4x | 3.14% | -16.23% | 1.66% | 2.69% | 0.30 | 17.8 | **no** | **no** |

For comparison over the same period: SPY CAGR 10.11% with max drawdown −55.19%; BIL 1.42%; ^IRX 1.48%. Full table (including 4x for every strategy): `baseline.csv`.

## 4. Excess over cash by sub-period and crisis year (1x costs)

| ID | 2007–12 | 2013–19 | 2020–26 | 2019+ (hold-out) | 2008 | 2020 | 2022 | 2025 |
|---|---|---|---|---|---|---|---|---|
| Null | 0.59% | 4.21% | 3.32% | 3.98% | -11.93% | 5.57% | -6.63% | 4.22% |
| A1 | 2.89% | 10.82% | 5.30% | 6.70% | 0.03% | -1.09% | -15.29% | 8.27% |
| A2 | 1.40% | 8.93% | 5.30% | 6.45% | -14.39% | 5.30% | -11.22% | 3.36% |
| A3 | 1.65% | 7.67% | 3.65% | 4.43% | 0.01% | 0.93% | -8.91% | 4.84% |
| B1 | 0.94% | 5.18% | 2.84% | 3.42% | 0.01% | -0.87% | -7.84% | 3.79% |
| E1 | 1.39% | 6.31% | 3.00% | 3.68% | 0.01% | 5.28% | -8.91% | 3.64% |
| **C1** | **8.51%** | **3.55%** | **3.17%** | **4.15%** | **10.34%** | **7.56%** | **-6.41%** | **14.17%** |
| C2 | 8.52% | 2.56% | 3.33% | 4.26% | 12.43% | 7.79% | -5.56% | 9.69% |
| C3 | 7.62% | 2.32% | 1.62% | 2.67% | 14.27% | 9.41% | -7.21% | 7.11% |

**C1 versus SPY drawdown by sub-period:** −6.5% vs −55.2% in 2007–12, −7.1% vs −19.4% in 2013–19, and −8.3% vs −33.7% in 2020–26.

## 5. Parameter grids (`grid.csv`, `grid_log.txt`)

| Strategy | Cells | Pass both | Beats null | Excess min / median / max | Worst max DD |
|---|---|---|---|---|---|
| A3 | 96 | 100% | 100% | 2.87 / 4.51 / 6.61% | -20.9% |
| A4 | 8 | 100% | 100% | 2.72 / 3.76 / 4.93% | -14.2% |
| B1 | 54 | **74%** | 89% | 1.15 / 2.52 / 5.20% | -14.8% |
| **C1** | 18 | **100%** | **100%** | **3.43 / 4.40 / 5.18%** | **-13.4%** |
| C2 | 18 | 100% | 100% | 3.25 / 4.10 / 4.96% | -15.5% |
| C3 | 18 | 100% | 100% | 2.70 / 3.25 / 4.07% | -16.3% |
| E1 | 12 | 100% | 100% | 2.71 / 3.86 / 4.99% | -16.0% |

C1 grid: lookback n ∈ {150, 200, 250} × volatility target ∈ {6, 8, 10}% × hysteresis h ∈ {0, 1}%.
- **Every cell passes.**
- **Hysteresis.** h = 1% beats h = 0 in every cell. Turnover falls from about 15× to about 8.5× a year, and both excess return and drawdown improve. This is the whipsaw-cost mechanism, not a lucky setting.
- **Choice of parameters.** The submitted defaults (200, 8%, 1%) were fixed before the grid ran. They are not the grid's best cell.

## 6. C1 robustness (`robust_C1.txt`, `start_sweep_C1.csv`, `rolling3y_C1.csv`)

| Check | Result |
|---|---|
| Start date 2007, 09, 11, 13, 15, 17, 19, Feb-2020, 21, 22 (to the end date) | All pass. Excess 2.3–4.8%. Max DD −8.3% vs SPY −24.5% to −55.2% |
| 67 rolling 3-year windows (quarterly steps) | DD below SPY's: 100%. Excess > 0: 96%. Excess ≥ 2%: 81%. Worst 3-year excess −0.6% |
| Execution delayed by +1 / +2 sessions | 6.17% / 6.16% CAGR, DD −9.3% / −10.3%, both pass |
| Costs 2x / 4x / 10x | Excess 4.50% / 3.83% / 1.87%. **10x (50 bps per trade) fails R1.** Break-even is about 45 bps per trade |
| Rebalance band 2% / 10% | Excess 4.73% / 4.76% (insensitive) |
| Settlement modes settled_only / gfv_aware / immediate | 6.31% / 6.23% / 6.28% CAGR, DD −8.3% / −9.1% / −9.1% |
| Daily excess return vs cash | t-statistic 3.31 |
| Block bootstrap (21-day blocks, 2,000 paths) | Excess CAGR 5th / 50th / 95th percentile = 2.71 / 5.02 / 7.40%. P(excess < 2%) = 1.8%. P(excess < 0) = 0.0% |
| Attribution (weight × (asset − BIL), arithmetic) | SPY +2.2, GLD +1.8, IEF +1.1 percentage points a year |

**Average weights:** SPY 28%, IEF 38%, GLD 16%, BIL 14%, unsettled cash 3%.

**Crisis positioning:**
- 2008: SPY 0%, IEF 64%, GLD 13%.
- 2022: SPY 5%, IEF 1%, GLD 21%.

## 7. Conclusions on what failed and why

- **A1, SPY trend gate only.** Highest CAGR, but the trend filter is too slow for a gap crash: −25% DD in 2020, and −15% versus cash in 2022.
- **A2, volatility target only.** No defence against a slow, grinding bear market: −14% versus cash in 2008.
- **B1, Grossman–Zhou drawdown controller.**
  - It works as the theory says: the shadow NAV stays within its budget unless a single day loses more than 1/m.
  - The cost is **cash lock**. After losses the cushion is small, so exposure stays low through the recovery, which costs about 1.4 percentage points a year against A3.
  - Only 74% of its grid passes.
- **E1, VIX term-structure filter.** It flips state often (13× turnover) and does not help 2022, where the losses came from rates rather than a volatility spike.
- **C2/C3, more assets.**
  - DBC improved 2022 slightly: excess −5.6% against −6.4% for C1.
  - But DBC's reversal in mid-2022 deepened the drawdown to −11.7%.
  - EFA is highly correlated with SPY, and TLT whipsawed more than IEF. Adding them diluted the diversifiers: C3 excess 3.6%, drawdown −12.5%.
  - Breadth only helps if each asset adds a distinct premium.
- **A4/C4, averaging lookbacks.** The 50-day member flips frequently, so turnover doubles. The robustness gained from averaging did not pay for the extra costs.

## 8. Reproduce

```sh
# headline run + tearsheet
python main.py --provider yahoo --start 2007-06-01 --end 2026-12-11 --risk-free-rate 0.015 \
  --portfolio-strategy "PTB C1: Multi-Asset Trend Risk Parity (SPY/IEF/GLD/BIL)" --name ptb-final
python report.py --all output/runs/ptb-final_<timestamp>

# research harness (same engine call; writes output/research/)
python scripts/ptb_research.py --stage baseline
python scripts/ptb_research.py --stage grid
python scripts/ptb_research.py --stage robust --only "PTB C1"

# unit tests (funding, causality / no look-ahead, hysteresis, EWMA, drawdown-cap bound)
python -m pytest tests/test_pay_the_bills.py -q

# independent check of the final run against a fresh Yahoo download (output: verification.txt)
python scripts/ptb_verify.py output/runs/ptb-final_<timestamp>
```

- **Independent verification (`verification.txt`).** The check:
  - Recomputes CAGR and max drawdown from the engine's daily NAV, and redownloads SPY, BIL, IEF, GLD and ^IRX from Yahoo.
  - Confirms that the strategy, SPY and BIL cover the same 4,915 sessions (2007-06-01 to 2026-12-11).
  - Confirms that every target is traded at the next open, and that fills match Yahoo's opens.
  - Confirms that the trend gate rebuilt from the fresh closes agrees with the engine on 100% of days.
  - Confirms that every fill was charged exactly 5 bps (1 bp for BIL), $11,965 in total.
  - ^IRX compounded per session gives 1.51%, against 1.48% in the research harness. The difference comes from the accrual convention. Excess over T-bills is about 4.8% under either.

- **`--risk-free-rate 0.015`.** This sets the tearsheet's rf Sharpe to the realised average T-bill rate over the period, about 1.5%, instead of the repo default of 5%. The main comparison, "Sharpe vs BIL", uses BIL's actual daily return.
- **Data caveat.** Yahoo data is re-fetched after the 24-hour cache expires, so small revisions are possible.
