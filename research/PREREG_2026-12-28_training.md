# Pre-registered training run: 329,127 settings, five exams

Written 2026-12-28 (Hong Kong), committed and pushed **before** any result below was computed. The program
(`research/train_system.py`) is committed with it; until then it had only been run on made-up prices.
Nothing below changes after results are seen; a changed idea is a new run with a new file.

## Why
The live records need real days and cannot be hurried. What can be hurried is learning from the past. The 28
earlier tests each tried one fixed rule. This run lets a program try every setting on a fixed menu, on prices
it may learn from, and then sends one finalist per family to a single exam on prices no setting was chosen on.

Searching hundreds of thousands of settings always finds something that looks good. On random prices without
any pattern the search below still "found" a crypto rule that made 17% a year after costs while the coins fell
28% a year; in its exam it lost 51% a year. So the training result counts for nothing. Only the exam counts.

## The five families
| | what is trained | settings |
|---|---|---|
| A | How to buy and sell the short-term candidates the system already picks: way of buying, stop, target | 350 |
| B | A ranking of US stocks learned from 33 price and volume traits | 24 |
| C | Twice as much S&P 500 while S3 of the last test ("VIX stretch") is on, the normal amount the rest of the time | 1 |
| D | Complete rules for US stocks: what to rank by, which stocks to leave out, when to stay in cash, how many, how long | 155,952 |
| E | The same for crypto | 172,800 |

## Data
- **US stocks:** the daily set that ships with Microsoft's Qlib (from Yahoo, adjusted for splits and dividends),
  2000 to 10 November 2020; a stock counts on a day only if it was in the S&P 500 that day (list of the
  `fja05680/sp500` project), has a year of prices and was traded. Seven stocks with wrong prices are left out
  around the fault (Chesapeake throughout).
- **Companies that died are mostly missing.** The set has prices for 50% of the members of 2000, 74% of 2010, 82% of
  2014 and all of 2020. Rules that buy falling or wild stocks look better than they were, most of all before 2010.
  So the exam starts in 2013, and every result must also beat the average of the same stocks.
- **Crypto, S&P 500 and VIX:** as in `PREREG_2026-12-27_short_strategies.md`: every USDT pair on Binance including
  delisted ones, stablecoins, wrapped and leveraged tokens left out, Bitcoin and Ether not picked.
- **Not covered:** Hong Kong stocks (no history of delisted companies could be had) and single US stocks after 2020.

## Periods
| | training | exam |
|---|---|---|
| A, D | 2001-01-02 to 2012-12-31 | 2013-01-02 to 2020-10-16 |
| B | 2004-01-05 to 2012-12-31, each year scored by a model that has seen earlier years only | 2013-01-03 to 2020-10-16, in the same way |
| C | 1990-10-16 to 2009-12-31 | 2010-01-01 to 2026-12-24 |
| E | 2019-04-01 to 2022-12-31 | 2023-01-02 to 2026-11-30 |

What is already known about the exam periods: how the markets did; that C3 and S2 of the last test failed in them;
and, from the crypto pot, that holding Bitcoin only above its 200-day average did well up to 2026. That state is on
the menu of E. S3's own exam period has never been opened.

## A: trading the candidates
Every day the ten best short scores (fixed weights of 2026-11-09, without the heat of the themes, which has no
history) among that day's stocks, each with the system's own buy zone, stop and target.
- **Buy:** at the next open; or a limit order, good for 3 sessions, at the top of the system's buy zone, at the close, or
  0.5 or 1 ATR below it.
- **Stop:** none; the system's; 1.5, 2, 3, 4 or 6 ATR below the price paid; or 3, 4 or 6 ATR below the highest close since.
- **Target:** none; the system's; or 1.5, 2, 3, 4 or 6 ATR above the price paid.
- Sold after 10 sessions at the latest. Daily bars: a limit has to be passed, not touched; if stop and target are both
  reached in one day the stop counts; an order filled during the day has no target that day.
- **Measured:** the return after costs less that of the S&P 500 from the first open after the signal to the close of
  the day it was over, whether or not the order filled. The ten candidates of a day count as one value.
- "Today's way" is the system's buy zone, stop and target.

## B: the learned ranking
Traits: returns over 1 to 120 days and 12 months without the last, distance from averages and from the year's high and
low, RSI, volatility, best and worst day, turnover, money flow, overnight and daytime returns, range, beta; each as a
rank among that day's stocks. Learners: a straight-line model, with or without every trait times the level of the VIX,
and two sizes of boosted trees that also see four numbers on the state of the market. They learn the rank of the return
from the next open over 5, 10 or 20 days. The pot holds the 5 or 10 best for as long.

## C: the S&P 500 while it is afraid
S3: the index above its 200-day average and the VIX at least 5% above its 10-day average for 3 days in a row, until
RSI(2) of the index is over 65; traded one close after the signal. The second helping costs 5% a year while held and
0.10% each time it is put on or taken off.

## D and E: the menu
- **Rank by** one trait, high or low, or two traits in equal parts: returns over several spans, distance from highs and
  averages, RSI(2), volatility, best day, jump in turnover, size; for stocks also 12-month momentum, overnight and
  daytime returns.
- **Leave out:** nobody; those not above their 50-day or 200-day average; for stocks those above the 200-day average;
  for coins those not up over 28 days; coins from the 20 or the 50 largest.
- **Stay in cash** never; unless the S&P 500 (for coins: Bitcoin) is above its 50-day or 200-day average; unless half of
  the stocks are above their 50-day average; for stocks also unless the VIX is at 20 or more, or 5% above its 10-day average.
- **Hold** 3, 5 or 10 for 5, 10 or 20 trading days (coins: 1, 3, 7 or 14 days).

Signals use the close, trades happen at the next open. Every result is the average over all days one could have started on.

## Costs, each side
- A: 0.10% fee, and 0.05% slippage for orders at market and stops.
- B and D: US$1 a trade on a pot of HK$34,000 (0.07% to 0.23%, by the number of stocks) and 0.05% slippage.
- E: 0.20%.
- Single stocks lose 0.5% a year to dividend tax; the S&P 500 earns 1.3% a year after it.

## Choosing the finalist
In each family every setting gets a t in training: for A that of its daily value (allowing for overlap), for the others
that of the constant in a regression of the pot's weekly return on its markets (the S&P 500 and the average of the same
stocks; for coins Bitcoin and the average of the same coins). A setting's grade is half its own t and half the average t
of its neighbours, the settings that differ in one part only, because a good setting among bad ones is luck. The
finalist is the best grade among the settings that made more money than all their markets, and it sits the exam only if
its own t is at least 2.0. For A the finalist is simply the best grade, and it sits the exam only if it beats today's way
with t at least 2.0, before and after costs.

## The exam
One finalist per family, one run, on settings frozen in `research/results_2026-12-28.json`. It passes only if
1. **skill:** t is at least 2.5 (not 2.0, because so much has been tried), and
2. **money:** after costs it made more than the S&P 500, than the average of the same stocks or coins, and for coins
   than Bitcoin.

For A: ahead of the index with t at least 2.5, a profit after costs, and better than today's way with t at least 2.5
before and after costs. If only the last part holds it is reported as "better than today's way, still not worth
money".

With five exams the chance that luck alone passes any of them is about 3% at most.

## Reported, not judged
The system's present short and long scores on the same stocks, worst falls, results without and at double cost, and
rank correlations. (On fair random prices the rank correlation of a learned ranking reached t 3.1 by itself, because
wild stocks have a lower median return. It is no evidence of profit.)

## Decision rules
A pass earns a simulated forward record beside the present ones, if the owner agrees, and nothing else. A fail is
reported as a fail and not used. The scores, the simulated account, the trade-plan record, the two small pots and any
real account stay as they are whatever comes out.

## Checks made before any real result
- **No look-ahead:** everything after a day in the middle of the training period was replaced by garbage; every trait,
  filter, market state, candidate and level up to that day stayed identical.
- **A fair game:** on 16 sets of fair random prices without costs, all 350 ways of trading earned zero within the margin
  of error.
- **The marks:** on 20 such sets luck reached t 2.5 in 0.5% (ahead of the index) and 0.8% (better than today's way) of the
  runs; 0.6% is what it should be.
- **The search:** on random prices no finalist passed its exam (13 crypto and 7 stock worlds with single traits, 2 and 1
  with the full menu, 2 of the learned ranking). With a weekly reversal planted in the prices the search found it both
  times and passed one exam of two.
- **The pots** agree with a separate slow program to 15 digits.

The fair game caught a real mistake. An order that fills during the day was first compared with the index from that
day's open. Such days are picked for having fallen, which flattered limit orders by about 0.1% a trade. This program now
counts the index from the first open after the signal. The live trade-plan record (`hkstock/plans.py`) counts the old
way; its rules stay as registered, and its lead over the index has to be read with that 0.1% in mind.
