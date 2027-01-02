# Pre-registration: trading costs, exposure-matched benchmarks, and a t that allows for overlap

Written 2027-01-02 HKT, committed and pushed **before** any code for it exists. Nothing below
changes after results are seen. A change needs a new file and a count that starts from zero.

This file changes how results are *measured*. Scores, weights, buy zones, stops, targets, the
simulated account's trading rules, the two small pots, every earlier registration and every frozen
verdict stay as they are. Earlier records are not re-scored, relabelled or moved into the new samples.

## What had been seen when this was written
All results up to 2026-12-31: the page's backtests, the live records, the Hong Kong plan verdict
(failed, 2026-12-30), the running US plan figures and the simulated account. So:
- the revised backtests (part 1) use prices already seen. They correct a calculation and are not
  new evidence; a pass there proves nothing by itself;
- the account figures (part 2) are descriptive and have no verdict;
- only the new plan samples (part 3) are a forward test.

## Why
1. The backtests charge a fixed round trip of 0.3% (HK) and 0.1% (US). The fees in
   `hkstock.paper.fee` plus `paper.SLIP` come to about 0.65% for HK$20,000 and 0.26% for US$2,500.
   The long-score and buy/sell-level backtests charge nothing, and a gap through a stop counts as -1R.
2. The account is compared with an index position that is always fully invested. That cannot separate
   when it was invested, how volatile its stocks were, and which stocks it chose.
3. The plan record takes t over signal days as if they were independent, while a trade lasts up to
   10 sessions. In 4,000 simulated records of pure noise (one signal a day, 10-session holds), the
   share reaching t >= 2 by luck was:

| signal days | present t | t / sqrt(10) | Newey-West | daily portfolio (part 3) |
|---|---|---|---|---|
| 30 | 30.3% | 6.2% | 16.4% | 2.2% |
| 60 | 27.3% | 4.3% | 10.0% | 2.1% |
| 120 | 25.9% | 2.4% | 6.2% | 1.8% |

   About 2.3% is fair. The registered verdict needs two such conditions at once, so its overall error
   rate is lower than the single-condition figure.

## Part 1. Costs and fills in the backtests
- **Size:** HK$20,000 a trade in Hong Kong, US$2,500 in the US. Fees from `paper.fee` on each side at
  the actual price, plus `paper.SLIP` on each side. Also shown, not judged: before costs, and at
  double costs.
- **Entry:** the open of the first session after the signal date, because the score uses that date's close.
- **Short score:** every 5th session, ten highest scores, held from that open to the open five
  sessions later. Costs are charged only on names that enter or leave; trades that merely restore
  equal weights are ignored. The comparison is the average of the same stocks, without costs.
- **Long score:** every 20th session, held 60 sessions, as three separate sleeves. Each sleeve pays
  for the names it changes against its own previous basket.
- **Buy/sell levels:** bought at the next open. No trade if that open is at or below the stop, or at
  or above target 1. Checked from the entry day for 10 sessions. A stop sells at min(open, stop) less
  slippage; a target sells at the open if the open is at or above it, otherwise at the target; both in
  one day counts as the stop; neither sells at the 10th close less slippage. R is the result after all
  costs divided by the planned risk, signal close less stop.
- **Thresholds unchanged:** t >= 2.0 and a positive figure after costs, with the present corrections
  for overlap (none for short, sqrt(3) for long, sqrt(2) for levels), which already fit their spacing.
- A date with a missing price is handled as now: the whole date is left out and counted.
- The present figures stay on the page beside the new ones, marked as the old version.

## Part 2. Two more benchmarks for the simulated account
The existing benchmark, half Hang Seng and half S&P 500 with dividends, and the verdict registered on
2026-11-15 are untouched. The figures below never enter that verdict.

- **Benchmark A, same time and same money.** Each buy puts shares x fill price into the index of that
  stock's market; each sale takes out the same fraction. The rest is cash, earning nothing, as in the
  account. Index dividends as in `paper.benchmark` (2800.HK and SPY, US less 30%). Costs of trading
  the index fund use `paper.fee` and `paper.SLIP`, without stamp duty for 2800.HK, which is exempt.
  Shown with and without those costs.
- **Benchmark B, adjusted for volatility.** As A, with each amount multiplied by the stock's beta to
  that index over the 120 sessions before the buy, from daily adjusted closes. With fewer than 60
  common sessions the beta is 1.
- **Fill day.** A buy filled at the open is matched from the index's open. A buy filled during the day
  is matched from that day's index close, since such days are picked for having fallen. The same
  figures with every buy matched from the index's open are shown beside them. "Ahead" may be said only
  if it holds both ways.
- **Exit day:** the index at that day's close.
- **Shown as three differences:** A less the existing benchmark (how much was invested, when and in
  which market); B less A (calm or volatile stocks); account less B (choice of stocks, entries and
  exits, after costs). The last one carries a 95% interval from daily differences, using Newey-West
  errors with 5 lags. With fewer than 10 closed trades it is marked 樣本唔夠.

A hand calculation before this file was written put benchmark A at about -HK$5,900 to -6,200 from
2026-11-10 to 2026-12-31, before costs and dividends, against -HK$1,316 for the account. Nearly all of
the gap came from five overlapping positions between 10 and 24 November. It is known, not predicted.

## Part 3. The plan record: new samples and a daily portfolio t
**Samples.** `hk_ct_v1` and `us_ct_v1` start with the first after-close plans recorded on or after the
day this code goes live. Both start from zero, with no backfill. The same plan may also continue in
an earlier sample under that sample's own rules. Hong Kong plans must pass the price-grid checks of
`PREREG_2027-01-01_hk_grid_plan_trades.md`.

**Plans, order, fill, exit, size, fees, slippage, dividends and splits** stay as registered on 2026-11-15.

**Daily portfolio.**
- Each signal day gets one unit of money, split equally over that day's valid plans. A plan that is
  waiting, unfilled or void leaves its share in cash. Invalid plans are left out and counted; a split
  inside the window drops the plan and its share stays in cash.
- Each session, each plan's profit or loss is marked at the close, as a fraction of its share. The
  buying fee falls on the fill day, the selling fee and slippage on the exit day, and net dividends on
  the ex-date.
- y(s) is the sum over all signal days of that session's result, in percent of one unit. x(s) is y(s)
  less the matching index result for the same money: index dividends included, no index costs, and the
  fill-day and exit-day rules of part 2.
- Every session from the first fill to the last exit counts once, including sessions with nothing held.
- t = mean / (standard deviation / sqrt(number of sessions)). The average for one signal day is the
  sum of y or x divided by the number of signal days.
- A session with no price for a held stock carries its last value. An isolated failed download defers
  scoring, as now.

**Verdict, per market, taken once:** at the first update when **120 signal days** are complete (every
plan of those days final) with at least 150 completed trades. Only the first 120 signal days count.
- **合格** only if the mean of y is above zero with t >= 2.0, **and** the mean of x is above zero with
  t >= 2.0 under both ways of matching the fill day.
- Otherwise **不合格**.

Until then the page shows running numbers marked 樣本唔夠. Also shown, not judged: Newey-West t with 5
lags, win rate, fill rate, results by type of exit, and the comparison with buying without the levels.

**How much it can see.** At the variation in the Hong Kong record so far, 120 signal days can detect
roughly 1.3% a trade. An edge of 0.5% would need about 770 signal days. A fail therefore does not
prove the levels useless.

### Samples already running
- **`hk_grid_v1`** (due to start 2027-01-04) keeps its rules and its own verdict. Its t is the present
  one, so from this registration on it is **for information only**, whatever it says. That holds from
  its first day, because the code for this file is not live yet.
- **US record of 2026-11-15** gets its one verdict as registered, shown with a note that its t is
  overstated by overlap.
- **Hong Kong verdict of 2026-12-30** stays 不合格.

## Part 4. The daily five-session pick records
The system's picks and Claude's picks also get the daily portfolio calculation, for calls recorded
from the day the code goes live. Each call buys its frozen basket in equal parts at the first open
after it was published and sells at the close of the fifth session, at the sizes and costs of part 1.
It is compared with the index and with the frozen stock list. These figures are descriptive, with no
verdict. Scoring of the 偏升 / 震盪 / 偏跌 calls does not change here.

## Checks the code must pass before it goes live
- Random prices without an edge: about zero before costs, and about minus the cost after.
- On simulated noise, with overlapping 10-session holds, the daily portfolio t reaches 2.0 in 1.5% to
  3.5% of runs.
- An account that holds only the index fund, bought at the open, matches benchmark A to rounding.
- Garbage prices after a date leave every score and level up to that date unchanged.
- Earlier plans, outcomes and verdicts stay byte for byte the same.
A calculation error found later may be fixed, listed below with its date and effect.

## Limits known in advance
- The noise simulation assumed independent days of equal variance. Real markets cluster, so the true
  error rate will differ.
- Today's stock list is used for past dates, which flatters the backtests. Nothing here cures that.
- Daily bars cannot show the order of events inside a day.
- A beta from 120 sessions is itself uncertain, and removes market risk only.
- Real orders smaller than the registered size cost more in percent.

## Amendments
- 2027-01-02 HKT (before any new daily plan path or verdict): correct Part 3 session evidence.
  Scheduled market dates between entry and exit must be complete with observed stock, index and
  benchmark-fund bars and corporate-action fields; an unexplained gap (including a possible suspension
  or extraordinary closure without an independent receipt) waits rather than being assumed absent or
  carried. Unexpected non-session prices/actions (including partial rows) park the path, and benchmark dividends use the verified previous held-session fund close. Unobserved scheduled
  days between completed paths also prevent a verdict. A late actual observation may complete a
  not-yet-recorded path only if it reconciles to the immutable trade outcome within its existing rounding
  precision and supports the original fill and exit rules with structurally valid OHLC, with local evaluation cutoff and post-download observation time and hashes recorded; these
  do not attest provider publication time. Final unfilled, void or split cash decisions require the complete scheduled prefix and native outcome replay before counting. An empty first-written candidate list is observed but remains unknown selection, not a verified zero-return or a skipped day, since no explicit source authority distinguishes missing feature inputs; resolution needs separate prospective authority and this leading cohort may remain parked indefinitely. Old paths, earlier cohorts, fills and frozen verdicts are not
  rewritten or relabelled. No new historical samples, cost rules, statistical rules or thresholds.
- 2027-01-02 HKT (before any daily plan result or verdict in `data/plan_daily.json`): calculation correction
  for the Part 3 samples only. The t of an exactly constant session series is undefined, rather than
  a large finite value caused by floating-point cancellation. Variance is centered at an actual sample
  before summing; a genuinely distinct series is still assessed under the same formula. The positive-mean
  condition uses the unrounded sum divided by signal days, not the five-decimal display value; the t
  condition already uses the unrounded t. All three conditions still apply, with the same 120-day /
  150-trade minimum and both matched benchmark paths. Earlier methods, records, calculations and frozen
  verdicts are untouched. No past daily result is reconstructed or relabelled.
- 2027-01-02, Part 4: correct the comparison of a publication receipt's calendar date
  to the recorded market-local launch day. A receipt expressed in Hong Kong time, UTC or
  an explicit offset must have the same sample membership for the same instant. The two
  US calls for 2026-12-31 were published on that exchange-local date, before the recorded
  US launch day (2027-01-01), despite their Hong Kong dates being 2027-01-01. They are
  excluded from this descriptive sample; no completed result for them has been published
  under Part 4. Missing legacy receipts remain excluded, and malformed publication
  timestamps with a recorded stock list are separately reported rather than guessed or
  counted as zero. The launch day, frozen records, next-open entry instant, five-session
  horizon, costs, benchmarks, and all verdict rules remain unchanged.
