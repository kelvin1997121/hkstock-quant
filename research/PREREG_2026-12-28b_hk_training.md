# Pre-registered training run for Hong Kong: 156,326 settings, up to three exams

Written 2026-12-28 (Hong Kong), committed and pushed **before** any result below was computed. The program
(`research/train_hk.py`) is committed with it; until then it had only been run on made-up prices, and the real ones
had only been checked for faults. Nothing below changes after results are seen; a changed idea is a new run with a new file.

## Why
`PREREG_2026-12-28_training.md` left Hong Kong out, because no price history with former index members could be found.
One has been found since. This run puts Hong Kong's prices, costs and periods into the same program and asks the same
questions. What that file says about searching, luck and exams holds here too, and is not repeated.

## The three families
| | what is trained | settings |
|---|---|---|
| A | How to buy and sell the short-term candidates: the same ways of buying, stops and targets | 350 |
| B | A ranking of the stocks learned from the same 33 traits, for the next 10, 20 or 60 days | 24 |
| D | Complete rules from the same menu, held for 10, 20 or 60 days | 155,952 |

Holding for 5 days is left out and 60 days added, because of the costs: changing five stocks every week would cost a small
pot 30% to 50% a year.

## Data
- **Stocks:** `Softpandaa/hsi-path-embeddings` on GitHub (MIT licence), commit `ecbf09e2`: Yahoo's daily prices of every
  stock that was in the Hang Seng Index at some time from 2005 to August 2026, with the dates each came and went from
  the index company's press releases. A stock counts on a day only if it was in the index that day, has a year of
  prices and was traded: 39 stocks a day in 2009, 48 in 2017, 90 in 2026.
- **Few are missing:** 93% of the members have prices in 2009, 91% in 2011, 96% in 2017 and 98% or more since. Not there: Hang Seng Bank, Li &
  Fung, Hutchison Whampoa and Belle, whose shares are gone or whose code now belongs to another company.
- **Checked:** Tencent's prices agree with Interactive Brokers' on 31 of 32 days in early 2026 (the other is a half-day);
  all daily moves of members over 20% were looked at, and those since 2009 fit news or the market.
- **Repairs, all made before any result:** three false highs and lows (Tencent 2009-07-07, Sinopec 2010-07-02, BOC Hong Kong
  2010-10-15) cut back to that day's open and close; highs and lows widened to hold the open and close; typhoon days
  taken out; missing volumes (12 half-days or days, and scattered ones) set to the median of the 20 days before; Wharf left
  out for a year from November 2017, as the set counts a spin-off as a rise.
- **Opening prices are poor before mid-2009.** In the third quarter of 2008 the moves by night and by day add up to 2.6 times
  the variance of whole days, where 1.0 to 1.3 is usual. So training starts in July 2009.
- **Suspensions:** a suspended stock can be neither picked nor bought, and one that is held keeps its last price. A pot may
  sell at that price, which is kinder than life; it concerns fewer than 1 day in 1,000.
- **The index:** the Hang Seng Index plus 3.4% a year, the average the Tracker Fund paid from 2013 to 2025. S&P 500 and VIX as in
  the other file; New York's close is known in Hong Kong only the day after.

## Periods
| | training | exam |
|---|---|---|
| A, D | 2009-07-02 to 2017-12-29 | 2018-01-02 to 2026-08-31 |
| B | 2010-01-04 to 2017-12-29, each year scored by a model that has seen earlier years only, from 2006 on | 2018-01-02 to 2026-08-31, in the same way |

What is already known about the exam period: how the market did; seven short-term indicators tested on 2021 to October
2024 and earnings surprises on 2014 to 2021 (all failed for Hong Kong); the live system's own backtests from 2022 on; and one
sentence in the description of the set, that a forecast "reflects momentum over the past year" and was right a little more
often than not from September 2021 to August 2026. Momentum was on the menu before, and the program chooses from
the training period alone.

## Costs, each side
- A: HK$20,000 a trade at Futu's charges (HK$15 platform fee, commission of at least HK$3, 0.1% stamp duty, levies), 0.22%
  in all, and 0.1% slippage for orders at market and stops: the figures of the live trade-plan record.
- B and D: the same charges on a pot of HK$34,000, and 0.1% slippage: 0.39%, 0.51% and 0.81% with 3, 5 and 10 stocks.
- 0.2% a year for the tax on dividends of mainland companies.
- **Board lots are ignored.** One lot of many of these stocks costs more than a third of such a pot, so a pass would still
  need a larger one.

## Choosing and exam
As in the other file: neighbours count half; a finalist sits the exam only with t of at least 2.0 in training, and passes only
with t of at least 2.5 against the Hang Seng Index and the average of the same stocks **and** more money after costs
than those two **and** the S&P 500, which is what the money would buy otherwise. A is judged against the Hang Seng Index
and today's way. Settings are frozen in `research/results_2026-12-28b.json`; the exam is run once.

With three more exams, the chance that luck alone passes any of the eight in both files is about 5% at most. A weak
edge would probably be missed: t of 2.5 over 8.7 years takes a yearly lead of 0.85 times its own yearly swing.

## Reported, not judged
The system's present short and long scores on the same stocks, for both periods; worst falls; results without and at
double cost; rank correlations.

## Decision rules
A pass earns a simulated forward record beside the present ones, if the owner agrees, and nothing else. A fail is
reported as a fail and not used. The scores, the simulated account, the trade-plan record, the two small pots and any
real account stay as they are whatever comes out.

## Checks made before any real result
- **The tables:** a second reader, written separately, gets the same 477,646 bars and 271,808 member days from the raw file.
- **No look-ahead:** everything after a day in the middle of the training period was replaced by garbage, and the VIX of
  that same day too; every trait, filter, market state, candidate and level up to that day stayed identical.
- **A fair game:** on 64 sets of fair random prices without costs, the 350 ways of trading earned -0.003% a trade ahead of the
  index (t -0.5), and none was beyond t 2.
- **The search:** on random prices no finalist passed its exam (12 worlds with single traits, 3 with the full menu, 2 of
  the learned ranking). With a weak one-month reversal planted in the prices, two of five did, the one with the full
  menu among them.
