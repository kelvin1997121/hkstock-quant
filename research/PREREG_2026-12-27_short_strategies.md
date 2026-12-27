# Pre-registered test: short-term rules for crypto and US stocks

Written 2026-12-27, committed and pushed **before** any result below was computed. The program
(`research/test_short_strategies.py`) is committed with it; until then it had only been run on made-up
prices. Nothing below changes after results are seen; a changed idea is a new test with a new file.

## Why
The 17 earlier tests looked for signals inside today's Hong Kong and US stock lists, and none survived.
This batch tries complete rules that a program could follow by itself, after costs: seven on crypto at
Binance spot prices and fees, four on US stocks. Spot only: no futures, no margin, no leveraged tokens,
no short selling.

## Already seen, so not counted
Earlier the same day, before this file:
- **S&P 500, 1990 to 2026:** 200-day average, 50 over 200-day average, 20/10-day breakout, RSI(2) dip
  buying, size by VIX. None beat holding over the whole period.
- **Bitcoin and Ether, March 2018 to December 2026:** the first four of those. The 200-day average and the
  breakout did better than holding, with most of the profit from a handful of trades.

So C1 to C6 leave Bitcoin and Ether out, and trend rules on those two can now only be judged by a forward
record. How the markets did in both periods is also known. The rules and their numbers are the published or
usual ones, named in the table; none was tuned on these prices.

## Data
- **Crypto:** Binance's public data store. Daily bars (UTC) of every pair quoted in USDT, delisted ones
  included, to 2026-11-30. Left out: stablecoins, currencies, gold, wrapped copies of another coin,
  leveraged tokens, and shares sold as tokens; about 600 coins are left. A break in trading ends a coin: it is
  sold at its last price, and what trades afterwards is a new coin (several came back with a different number
  of units).
- **Universe on any day:** the 20 coins with the largest median daily turnover over 30 days, among those with
  at least 60 days of prices. It uses only what was known that day.
- **Grid:** 15-minute bars of Bitcoin and Ether from the same store. Inside a rising bar the price goes open,
  low, high, close; inside a falling one open, high, low, close.
- **US stocks:** S&P 500 closes to 2026-12-24 and VIX closes; 20 large US stocks to 2022-12-28 (the set that
  ships with the skfolio package). Those 20 all survived to 2022, which flatters S4, so S4 is compared with
  the same 20 stocks.
- Holding the S&P 500 includes dividends of 1.3% a year (after 30% tax); S1 to S3 earn them only while
  invested. Idle cash earns nothing.

## Periods
| | development | locked |
|---|---|---|
| crypto | 2019-04-01 to 2022-12-31 | 2023-01-02 to 2026-11-30 |
| US stocks | 1990-10-16 to 2009-12-31 | 2010-01-01 to 2026-12-24 (S4: to 2022-12-28) |

Crypto starts on the first Monday with 20 coins to choose from.

## Rules
Crypto trades at 00:00 UTC on signals from the day that has just ended. C1 to C6 use the universe above.

| id | rule |
|---|---|
| C1 | Each Monday hold the 5 coins with the highest 28-day return, 20% each; a coin whose 28-day return is not positive is left as cash |
| C2 | Each Monday hold the 5 coins with the lowest 7-day return, 20% each |
| C3 | Buy a coin that closes above its highest close of the 20 days before; sell when it closes below its lowest close of the 10 days before. 5% each, at most 20 |
| C4 | Buy a coin above its 200-day average whose RSI(2) is under 10; sell when it closes above its 5-day average. 10% each, at most 10, lowest RSI first |
| C5 | Buy a coin that rises 5% or more in a day on at least 3 times its average turnover of the 20 days before; sell 5 days later. 10% each, at most 10, largest multiple first |
| C6 | Each Monday hold every coin with a positive 28-day return, 5% each, the rest cash |
| C7 | Grid bot, half in Bitcoin and half in Ether: 20 equal-ratio steps from the starting price / 1.2 to the starting price x 1.2, half bought at the start. Each step buys at its lower line and sells at its upper line. Sold and set up again on the first of each month |
| S1 | Turn of the month: hold the S&P 500 only from the close of the second-last trading day of a month to the close of the third trading day of the next |
| S2 | "Double 7s" (Connors): S&P 500 above its 200-day average, buy at the lowest close of 7 days, sell at the highest close of 7 days |
| S3 | "VIX stretch" (Connors): S&P 500 above its 200-day average and VIX at least 5% above its 10-day average for 3 days in a row, buy; sell when RSI(2) of the S&P 500 is over 65 |
| S4 | On the first close of each month hold the 5 of the 20 stocks with the highest 126-day return, measured at the last close of the month before, 20% each |

S2 and S3 trade at the close of the day after the signal. If a buy and a sell signal fall on the same day,
the sell counts. When C3 to C5 have less cash than the share asks for, they use what is left.

## Costs, each side
- Crypto 0.20% (0.10% Binance spot fee and 0.10% slippage); Bitcoin and Ether at market 0.15%; the grid's
  resting orders 0.10%.
- S&P 500 fund 0.05%; single US stocks 0.10%.

## Pass mark, the same in both periods
A rule passes only if both hold:
1. **Skill.** In a regression of the pot's weekly return on the weekly returns of the markets it trades in
   (Monday to Monday for crypto, every 5 trading days for stocks), the constant is above zero with t >= 2.0:
   something is left after counting how much of each market the pot held. The markets are Bitcoin and the
   universe in equal parts (set again each Monday, no costs) for C1 to C6; Bitcoin and Ether for C7; the
   S&P 500 for S1 to S3; the S&P 500 and the 20 stocks in equal parts for S4.
2. **Money.** The return a year after costs is above simply holding the S&P 500 over the same dates, and also
   above holding Bitcoin (C1 to C7) or the 20 stocks in equal parts (S4).

## Decision rules
1. All 11 rules run on the development period.
2. Only development passers run on the locked period, once. If none passes, it is not opened.
3. A rule that passes both is reported as passed and may get a forward simulated record if the owner agrees.
   It is not added to the page, the scores, the simulated account or any real account by this test.
   Everything else is reported as failed and not used.

With 11 rules, about 0.25 false development passes are expected by chance (one-sided 2.3% each); the single
locked run is what guards against that. On 48 sets of made-up random coin prices without costs, C1 to C6
reached t >= 2.0 in 1.7% of the runs, so the statistic itself is not biased.

Reported but not judged: worst fall, result at double cost, share of the pot invested, turnover, and for S2
and S3 the result when traded at the very close that gives the signal.

Not tested: holding the S&P 500 only overnight. Two trades a day at 0.05% each cost about 22% a year.

## Result (appended 2026-12-27 after both runs; rules above unchanged)
**No rule passed both periods. Nothing is added to the system.**

Development:

| rule | a year, after costs | worst fall | t | holding instead, a year | at double cost | |
|---|---|---|---|---|---|---|
| C1 | +8.1% | -80% | 0.86 | Bitcoin +45.2%, S&P 500 +9.8% | +0.2% | fail |
| C2 | -52.5% | -96% | -2.71 | Bitcoin +45.2%, S&P 500 +9.8% | -59.7% | fail |
| C3 | +65.2% | -50% | 2.86 | Bitcoin +45.2%, S&P 500 +9.8% | +60.5% | **pass** |
| C4 | -16.8% | -55% | -1.14 | Bitcoin +45.2%, S&P 500 +9.8% | -21.2% | fail |
| C5 | +30.1% | -41% | 1.92 | Bitcoin +45.2%, S&P 500 +9.8% | +26.0% | fail |
| C6 | +29.5% | -54% | 1.46 | Bitcoin +45.2%, S&P 500 +9.8% | +25.6% | fail |
| C7 | -1.5% | -64% | -2.17 | Bitcoin +45.2%, S&P 500 +9.8% | -9.1% | fail |
| S1 | +2.0% | -21% | 0.32 | S&P 500 +8.5% | +0.8% | fail |
| S2 | +9.1% | -16% | 4.67 | S&P 500 +8.5% | +8.0% | **pass** |
| S3 | +2.7% | -7% | 2.92 | S&P 500 +8.5% | +2.2% | fail |
| S4 | +22.0% | -61% | 1.04 | the 20 stocks +20.1%, S&P 500 +8.5% | +21.1% | fail |

Locked period, C3 and S2 only, run once:

| rule | a year, after costs | worst fall | t | holding instead, a year | at double cost | |
|---|---|---|---|---|---|---|
| C3 | +8.7% | -48% | 1.35 | Bitcoin +38.9%, S&P 500 +19.4% | +5.9% | **fail** |
| S2 | +4.6% | -18% | 0.00 | S&P 500 +13.2% | +3.5% | **fail** |

- **C3 (crypto breakout)** made 65% a year in 2019 to 2022 and 9% a year from 2023. By year since then: +55%,
  +7%, -15%, 0%. Holding Bitcoin or the S&P 500 made more, and the pot still fell by almost half.
- **S2 (double 7s)** had a clear edge up to 2009 and none since. The rule was published in 2008. Trading at the
  very close that gives the signal does not rescue it (5.3% a year against 13.2% for holding).
- **C7 (grid bot)** sold early in every rally and held everything on the way down: it lost money while
  Bitcoin made 45% a year.
- S3 met the skill mark in development (t 2.92) but is invested 6% of the time, so it earned less than holding
  and its locked period was not opened.

A second program, written separately, gave the same yearly return and worst fall for the crypto rules, the same
yearly return for the stock rules, and the same t for C3, S1, S3 and S4 (S2: 4.64 against 4.67, as it started a
day later). Numbers: `research/results_2026-12-27.json`.
