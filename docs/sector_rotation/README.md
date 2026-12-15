# Sector rotation with US sector ETFs

Branch `sector-rotation`, built on top of `pay-the-bills`. Same engine, same costs, same test window and same pass rule as the Pay the Bills work, so every number here can be compared directly with C1.

Code: `custom_strategies/sector_rotation.py` (strategies), `scripts/sector_research.py` (study), `tests/test_sector_rotation.py` (11 tests). Reports: `SectorRotation_S1_tearsheet.pdf` and `SectorRotation_S0_tearsheet.pdf` in this folder, made with `main.py` and `report.py`.

## The rules tested (S1)

Universe: the nine original Select Sector SPDRs (XLB, XLE, XLF, XLI, XLK, XLP, XLU, XLV, XLY), all trading since 1998. XLRE (2015) and XLC (2018) are left out because the engine will not trade a fund that starts after the first session. Nothing is missing from the market because of that: real estate sat inside XLF and the communication names (GOOGL, META, NFLX, telecoms) sat inside XLK, XLY and the old telecom sector before those funds were created.

1. Trend rule: a sector can be held only while it closes above its 200 day moving average.
2. Momentum: at each month end, hold the 3 eligible sectors with the best 6 month return, one third of the basket each.
3. Size rule: scale the basket so its forecast volatility is about 10% a year (EWMA covariance, lambda 0.94), never above 100% invested. The rest sits in BIL.
4. Daily exit: a held sector that closes below its 200 day average is sold at the next open. Its slot stays in BIL until the next month end.

Everything else is the same as C1: signals at the close, trades at the next open, only settled cash can be spent, 5 bps per trade on the sector funds and 1 bp on BIL, a 5 point rebalance band, Yahoo total return prices, June 2007 to December 2026.

## Results

SPY over the window: 10.11% a year with a 55.19% max drawdown. Cash: BIL 1.42%, three month T-bills 1.48%. "Excess" below is return minus the higher of the two. "Null" is what a fixed SPY/BIL mix with the same max drawdown would have earned above cash.

| Strategy | CAGR | Max DD | Excess | Excess at 4x costs | Null at same DD | Passes |
|---|---|---|---|---|---|---|
| S1, the four rules as given | 3.47% | 15.7% | 1.98% | 0.76% | 2.64% | borderline |
| S0, same rules but hold every eligible sector (no ranking) | 4.26% | 10.9% | 2.78% | 2.15% | 2.07% | yes |
| S2, C1's design on sectors (equal risk, no ranking) | 5.21% | 17.8% | 3.73% | 2.52% | 2.83% | yes |
| A3, trend and 10% vol on SPY alone | 5.98% | 12.9% | 4.50% | 3.81% | 2.33% | yes |
| C1, the Pay the Bills submission | 6.31% | 8.3% | 4.83% | 3.83% | 1.63% | yes |

S1 does meet the task as written: it beats cash by about 2 points a year and its worst drawdown is 15.7% against 55.2% for SPY. It misses my stricter bar (at least 2 points above both cash series) by 0.02 points. The bigger problem is that a plain fixed mix of about a quarter SPY and three quarters BIL, with the same 15.7% drawdown, would have earned more (2.64 points over cash against 1.98), and at four times the costs S1 falls to 0.76. So as specified it does not earn its turnover, which is 10.7 times NAV a year.

## Why: the momentum ranking had no edge

At each month end I took the trend eligible sectors and measured the next month's return of the top 3, of all of them, and of the bottom 3 by momentum, with no vol scaling (196 months with at least 4 eligible sectors).

| Lookback | Top 3 | All eligible | Bottom 3 | t-stat of top minus bottom |
|---|---|---|---|---|
| 3 months | 8.95% | 8.39% | 8.72% | 0.13 |
| 6 months (S1) | 6.77% | 8.39% | 9.26% | -0.83 |
| 12 months | 9.09% | 8.39% | 8.41% | 0.23 |
| 12 minus 1 months | 8.83% | 8.39% | 8.63% | 0.08 |

With 6 months, the lookback in the spec, the bottom three beat the top three. With the other lookbacks the gap is half a point a year, nowhere near significant, and the top three are more volatile (14% against 12.7%). Industry momentum was a strong effect in older data (Moskowitz and Grinblatt 1999), but among nine large sector funds since 2007 it is not there. Picking 3 of 9 then just concentrates the book, which makes the drawdowns deeper and the trading heavier.

## One rule at a time

Each line changes one thing in S1 and keeps the rest.

| Change | CAGR | Max DD | Excess | Excess 2007 to 2018 | Excess 2019 to 2026 |
|---|---|---|---|---|---|
| none (S1) | 3.47% | 15.7% | 1.98% | 2.31% | 1.50% |
| drop the trend rule | 4.76% | 25.7% | 3.28% | 3.08% | 3.57% |
| drop the vol target | 4.79% | 31.0% | 3.30% | 3.33% | 3.27% |
| drop the daily exit | 4.31% | 15.0% | 2.82% | 3.14% | 2.36% |
| 1% buffer on the trend rule | 3.42% | 19.2% | 1.93% | 2.28% | 1.42% |
| set the vol scale monthly | 4.02% | 15.4% | 2.53% | 3.22% | 1.53% |
| 3 month momentum | 4.77% | 16.2% | 3.29% | 3.08% | 3.61% |
| 12 month momentum | 4.46% | 17.0% | 2.98% | 2.41% | 3.82% |
| 12 minus 1 month momentum | 4.32% | 15.5% | 2.84% | 2.39% | 3.51% |
| top 2 | 3.79% | 15.3% | 2.31% | 2.85% | 1.51% |
| top 4 | 3.93% | 16.7% | 2.45% | 2.43% | 2.46% |
| top 5 | 3.74% | 16.3% | 2.26% | 2.67% | 1.65% |
| top 9, no ranking (S0) | 4.26% | 10.9% | 2.78% | 3.24% | 2.10% |

What this says about the four rules:

* The trend rule and the vol target do the real work. Without either one the drawdown roughly doubles (26% and 31%).
* The daily exit hurts a little. Sectors dip under their 200 day average and come back within days, so it sells near the low and cannot buy back until month end.
* The 6 month lookback is the weakest choice of the four tried. Any other lookback adds about a point a year, but given the table above I read that as noise, not as a better signal.

Grid of 72 versions of S1 (lookback 3/6/12 months, 2 to 5 sectors, buffer 0 or 1%, vol target 8/10/12%): 86% pass both rules, median excess 2.76%, best 4.46%, median drawdown 16.4%. Not one of the 72 beats A3, the same trend and vol rules on SPY alone (4.50% with a 12.9% drawdown).

## Where it lost

Year by year, S1 against SPY: 2008 -8.2% (SPY -36.8%), 2014 -0.8% (+13.5%), 2015 -9.4% (+1.2%), 2021 +5.2% (+28.7%), 2022 -8.1% (-18.2%), 2025 -2.8% (+17.7%). The losing years are choppy markets where sectors cross their averages often (2015, 2022, April 2025), and rotation keeps buying last quarter's leaders just as they turn. In 2008 S1 lost 9.8 points against cash while A3 on SPY lost nothing. SPY was below its 200 day average from January 2008, so A3 was already in cash. S1 instead spent February to June about half invested in energy and materials (XLE, XLB), the leaders of the commodity boom, which were still above their averages, and they then fell hard when oil peaked in July. A sector can stay in an uptrend after the market has turned, and a momentum rule will pick exactly those sectors.

## Robustness

| Check | S1 (as given) | S0 (no ranking) | C1 (submission) |
|---|---|---|---|
| Start years that pass, of 10 (2007 to 2022) | 3 | 7 | 10 |
| Rolling 3 year windows that beat cash, of 67 | 84% | 91% | 96% |
| Worst 3 year excess over cash | -3.1 pts | -2.4 pts | -0.6 pts |
| Excess if every trade is a day late | 1.60% | 2.84% | 4.7% |
| Excess at 2x / 4x / 10x costs | 1.57 / 0.76 / -1.67% | 2.57 / 2.15 / 0.90% | 4.50 / 3.83 / 1.87% |
| Bootstrap excess, 5th / 50th / 95th percentile | -1.2 / 2.2 / 5.7% | 0.2 / 3.0 / 5.7% | 2.7 / 5.0 / 7.4% |
| Chance excess is below zero (bootstrap) | 14% | 4% | 0% |
| t-stat of daily excess over cash | 1.12 | 1.74 | 3.31 |

S1 stops passing for any start from 2015 on, and from 2020 on it trails cash. It is also sensitive to execution: one day of delay or double the costs takes it under 2 points. S0 holds up much better on every line.

## Conclusion

The four rules make a strategy that clears the task, but only just, and it does worse than a fixed SPY/BIL mix with the same drawdown. Everything that works in it comes from the trend rule and the vol target. The momentum ranking adds turnover and concentration and no return. If sectors are the universe, S0 (hold every sector above its average, scaled to 10% vol) is the better version: 2.78 points over cash, a 10.9% worst drawdown, and it still passes at four times the costs. But the same two rules applied to SPY alone do better again, and C1, which adds Treasuries and gold, beats all of them on both return and drawdown. Spreading risk across assets that behave differently (stocks, bonds, gold) helped far more than choosing between parts of the stock market, which mostly fall together in a crisis. C1 stays the submission.

## Reproduce

```
python scripts/sector_research.py --stage all
python scripts/sector_research.py --stage robust --only "SR S"
python main.py --provider yahoo --start 2007-06-01 --end 2026-12-11 --risk-free-rate 0.015 --portfolio-strategy "SR S1: Sector Momentum Top 3, Trend + 10% Vol (9 SPDR sectors/BIL)" --name sr-s1
python report.py --all output/runs/<run folder>
python -m pytest tests/test_sector_rotation.py
```

`study_log.txt` and `robustness_log.txt` are the printed output of the two research commands; the CSVs are the tables behind them.
