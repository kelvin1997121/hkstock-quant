# Pre-registered test: trading systems found on GitHub, judged on data newer than the systems

Written 2026-12-28, committed and pushed **before** any result below was computed. The programs
(`research/github_coins.py`, `research/github_us.py`) are committed with it; until then they had only been run on made-up
prices. Nothing below changes after results are seen; a changed idea is a new test with a new file.

## Why
The owner asked to try new data and to look on GitHub for systems to learn from. Published systems come with splendid
results on the prices their authors tuned them on. So every system here is used with **its author's own rules and numbers,
nothing tuned**, and is judged on prices from **after** it was published. That is the one thing its author cannot have fitted.

## The systems: 55
| id | what | rules from | published |
|---|---|---|---|
| G (40) | Coin strategies of the official collection of the best-known open trading bot | [freqtrade-strategies](https://github.com/freqtrade/freqtrade-strategies), commit 0e5ccccd, run unchanged by the bot itself (freqtrade 2026.11) | 2018-01 to 2023-02 |
| F | "TQQQ For The Long Term": every day one of six leveraged funds | [Azqato/leverage](https://github.com/Azqato/leverage), commit f1646aa | 2022-10 |
| M | "Stocks on the Move" (Clenow 2015) | [teddykoker/blog](https://github.com/teddykoker/blog), notebook of 2019-05-19 | 2015 / 2019 |
| W (11) | Swing setups for US shares | [swing-trading-strategies](https://github.com/sofus-nl/swing-trading-strategies), commit 1b7cf1c | 2026-04 / 2026-05 |
| B1, B2 | Hold Bitcoin (B1) or Ether (B2) only above its 50-day average | [quant-research](https://github.com/BichengWang/quant-research), after Detzel et al. 2021 | spring 2021 |

**G.** 5 minutes: ASDTSRockwellTrading, BinHV27, ClucMay72018, CofiBitStrategy, CombinedBinHAndCluc, Diamond, EMASkipPump,
MACDStrategy, MACDStrategy_crossed, MultiRSI, PowerTower, Quickie, ReinforcedQuickie, Simple, SmoothOperator, Strategy001,
Strategy001_custom_exit, Strategy002 to 005, UniversalMACD. 15 minutes: Bandtastic, CMCWinner, SwingHighToSky. 1 hour:
ADXMomentum, AdxSmas, AwesomeMacd, BbandRsi, HourBasedStrategy, Supertrend, TDSequentialStrategy. 4 hours: AverageStrategy,
Heracles, MultiMa, ReinforcedAverageStrategy, hlhb, mabStra. 12 hours: GodStra. 1 day: PatternRecognition.
All were there before 2024. Since then only two changed in substance: Bandtastic's longest average went from 364 to 250 bars
(April 2025, the most the bot allows), and ReinforcedQuickie and Supertrend had a calculation repaired (2026).

**F.** Signals at the close (RSI over 10 days after Wilder), orders at the next open. S&P 500 fund above its 200-day average:
UVXY if RSI(TQQQ) > 79 or RSI(SPXL) > 80, otherwise TQQQ. Below it: TECL if RSI(TQQQ) < 31; else UPRO if RSI(SPY) < 30; else,
with TQQQ below its 20-day average, SQQQ or TLT, whichever has the higher RSI; else SQQQ if RSI(SQQQ) < 31; else TQQQ.

**M.** Once a week rank the S&P 500's members by (1 + slope)^252 x R² of a line through the logarithms of the last 90 closes.
Sell what is outside the top fifth or below its 100-day average. With the S&P 500 above its 200-day average, buy the top
fifth from the top down until the cash is gone, each with 0.1% of the pot divided by its 20-day average true range (ATR);
every other week set all sizes anew. The weekday is arbitrary, so ten pots start one day after the other and their
average counts.

**W.** Bought at the next open, only with the S&P 500 above its 200-day average (W22: always), the strongest first. Five
places, 1% of the pot lost at the stop, at most a fifth of the pot in one share, cash only: the author's table for accounts under
US$25,000. "ATR" is Wilder's over 14 days, "rising" means above the value of five sessions before, RS is the percentile of
strength among all shares one could pick (returns over 3, 6, 9 and 12 months weighted 40/20/20/20; the author gives no
formula). A stop may be hit from the first day; if a bar touches the stop and the target, the stop counts. The "swing low" is
the low of ten sessions. A trailing stop starts at the first target. Where two stops are named without saying which, the one in
ATRs is used.

| id | buy when | first target | the rest, and other exits | stop |
|---|---|---|---|---|
| W03 | EMA9 crosses above EMA21; above SMA50, which is not falling; volume above its 20-day average; ADX > 20; RSI 50 to 70 | half at 1.5 ATR | 3 ATR, or trail 1.5 ATR; EMA9 below EMA21 | EMA21 or 1.5 ATR, the closer |
| W12 | returns over 3, 6 and 12 months above zero and the S&P 500's; above rising SMA50 and SMA200; RS 80; touches EMA21 and closes above it, or first 20-day high in 5 sessions | half at 2.5 ATR | swing low; 3-month return below zero | 2 ATR |
| W13 | EMA10 > EMA21 > SMA50 > SMA200, all rising; within 5% of EMA10; volume; RS 70 | half at 2.5 ATR | EMA10 below EMA21, or close below SMA50 | EMA21 or 1.5 ATR |
| W14 | ADX > 25 and above that of 3 sessions ago; +DI above -DI and the gap widening; above SMA50; close in the upper half of the day; volume | half at 2 ATR | trail 1.5 ATR or ADX < 20; -DI above +DI | 1.5 ATR |
| W16 | Minervini's eight conditions met for the first time in 20 sessions, with at least two missing on one of them | a third at 2 ATR | swing low; close below SMA50 or a condition lost | SMA50 or 1.5 ATR |
| W17 | above the rising 21-day VWAP; volume of rising days over 1.5 times that of falling days; above SMA50; RS 70; within half an ATR of the VWAP, or a 20-day high | half at 2 ATR | trail 1.5 ATR; two closes below the VWAP | VWAP or 1.5 ATR |
| W18 | 20-day high; 21-day return above zero and that of 5 sessions ago; volume 1.4 times the 50-day average; above SMA50; RS 70 | half at 2 ATR | swing low; 21-day return below zero | 1.5 ATR |
| W19 | 20-day high; volume 1.3 times the 50-day average; above rising SMA50; RS 60 | none | close below the low of the ten sessions before | 2 ATR |
| W21 | high of the last 11 sessions 3 to 10 sessions ago, within 5% of the 52-week high; 3% to 10% below it since, on less volume, closing above a rising SMA50 or EMA21; close in the upper half of the day; volume | half at the old high | twice the depth, or trail 1.5 ATR | 1.5 ATR |
| W22 | above SMA200; RSI(2) < 10; no gap down in two sessions; 5% above the 52-week low | none | RSI(2) > 70, five sessions, or close below SMA200 | 2 ATR |
| W23 | above SMA50; EMA20 above SMA50, both rising; RS 96; low within one ATR of either; close in the upper half of the day; volume | half at 2 ATR | trail 1.5 ATR; two closes below SMA50 | EMA20 or 1.5 ATR |

**B.** Looked at daily at midnight UTC, bought or sold at the next open.

**Left out on purpose**
- Of the collection: strategies its own maintainers mark as looking into the future (4), those that borrow or sell short (7),
  those first published in 2026 (3), six that decide every minute, two that never buy, and six that are examples or placeholders or that
  the author says not to use.
- Of the swing library: W04 and W11. Counted before the test, without looking at any price after a signal, they give 0 and
  11 signals in three years as written. Also those that need a chart read by eye, minute bars, earnings dates or sectors, and
  "grade A only" in W23, whose grading is not published. The advice to stop trading after three losses and review is not a rule.
- NostalgiaForInfinity, the best-known strategy for the bot: over a megabyte of code that I have not read through, and my
  environment did not let me run it.
- Systems whose later results were already reported: 200-day rotation into leveraged funds, turtle rules, dual momentum and others
  in quant-research and [strategy-lab](https://github.com/AlgoStrategyLab/strategy-lab); 16 Hong Kong strategies in
  [futu_algo](https://github.com/billpwchan/futu_algo) (one ahead of holding the shares after costs, none ahead of the index fund).

## Data
- **Coins:** Binance's public store, five-minute bars, longer ones made from them, the first month six months before the period.
  Each period uses the 20 USDT pairs traded most (middle value of 30 days, at least 60 days old, no stablecoins or leveraged
  tokens) on the evening before it starts. First period: BTC, ETH, SOL, XRP, AVAX, BNB, ADA, DOGE, OP, TIA, MATIC, ARB, LINK, INJ,
  DOT, NEAR, RUNE, SEI, LUNC, DYDX, without a gap. A pair that disappears (MATIC in September 2024) stays in its place at the last price,
  as the bot does it. The bot cannot reach the exchange from here, so it is told the pairs by the program.
- **US shares:** [tos-market-data](https://github.com/debbyu-gif/tos-market-data), release "data", file of 2026-12-24 (SHA-256
  464092b9f356bf6a...), new to this project: every share and fund listed today, adjusted for splits, not for dividends. Compared
  with two other sources: 270,173 and 4.3 million daily changes, 0.15% and 0.28% of them more than a point apart; the only odd
  jump among the members (Moderna, +177% on 2026-08-19) is in all three. For dividends 1.3% a year is added on money that is invested,
  as for the S&P 500; none for UVXY.
- **Members of the S&P 500** day by day from [fja05680/sp500](https://github.com/fja05680/sp500), commit 6dbde3d. Nineteen that
  changed their ticker were matched by equal daily changes in 2020 in an older file. Companies bought or failed since are not in
  the price file: a year of prices exists for 459 of 505 members at the end of 2020, 468 of 505 a year later, then 476, 481, 486, 493
  and 500 of 503. That is why M and W start in 2021.
- W is also shown for the 2,000 most traded shares, the author's kind of list. Those that vanished are missing there, which
  flatters it. For information only.

## Periods
| | first | second, opened once |
|---|---|---|
| G | 2024-01-01 to 2025-06-30 | 2025-07-01 to 2026-11-30 |
| F | 2023-01-03 to 2024-12-31 | 2025-01-02 to 2026-12-24 |
| M, W | 2021-01-04 to 2023-12-29 | 2024-01-02 to 2026-12-24 |
| B1, B2 | 2021-04-01 to 2023-12-31 | 2024-01-01 to 2026-11-30 |

For G, F, M and B both periods are later than the publication. For W they are not: its author tuned some numbers on prices up to
spring 2026. W's result can only be too good. A failure is therefore convincing, a pass is not.

## Costs and money
- **G:** a pot of US$4,350 (HK$34,000), three places, a third each, the bot's usual setting; 0.2% a side (Binance's 0.1% and 0.1%
  slippage), as in all earlier coin tests. For information the same at 0.1%, as if nothing were ever lost on the spread.
- **F, M, W:** the same pot; every order US$1, at most 1% of it, and 0.05% slippage. For information without costs and with
  double costs, as M and W make many small orders.
- **B:** 0.15% a side.

## Pass mark, the same as in the training
1. **Skill.** The constant in a regression of the pot's weekly return on the weekly returns of its markets (Newey-West or plain,
   whichever is closer to zero): t of at least 2.0 to sit the second period, 2.5 to pass it. Markets: Bitcoin and the 20 coins in
   equal parts (G); S&P 500 and Nasdaq-100 (F); S&P 500 and all members in equal parts (M, W); the coin itself (B).
2. **Money.** More than simply holding each of these markets, and more than the S&P 500 with dividends, over the same dates.

## Decision rules
1. All 55 run on the first period. Only those that reach t 2.0 and the money mark run on the second, once.
2. A pass earns a simulated forward record if the owner agrees, nothing more: no change to the scores, the lists, the simulated account
   or any real account. Everything else is reported as failed and not used.
3. For G it is also reported how many of the 40 made money, how many beat holding Bitcoin, and the middle one.
4. A strategy of G that reaches the mark must also pass the bot's own check for looking ahead.

## What a failure means
The first periods are short. A system whose yearly edge is as large as its yearly swings, which is very good, reaches t 2.0 in
18 months only one time in five, in three years two times in five. So "failed" means "no evidence that it is better than
simply holding", not "proven useless". With 55 systems luck alone would bring about one to the second period, and in one test out of a
hundred one through both.

## What was known before
- The course of the S&P 500, the Nasdaq-100, Bitcoin and Ether from 2021 to 2026, and Bitcoin's and Ether's results with a 200-day average.
- **F is not blind.** Public pages claim 69% to 80% a year since September 2023 against 23% for the S&P 500, without costs and
  buying at the same close, with falls above 50%; one copy reports 57% with a day's delay. Whether that is more than the leveraged
  Nasdaq fund's own rise is the open question.
- **B is not blind.** quant-research found B2 better than holding for its risk from December 2017 to November 2026 (Sharpe ratio 0.96
  against 0.50; of the years since 2021 only 2022 was bad), the only one of its six newer rules to pass. This is a check with my costs and my mark, on the
  years after the study only.
- For G, M and W I have seen no result after the publication; only the authors' own, from before it (one file claims +4,112% in 100 days).
- RSI(2), 20-day breakouts, 200-day averages and strength rankings were part of earlier tests here, on other prices or lists.

## Checks before any result
- **US rules:** a second program, written separately, gives the same trades and the same line to 14 decimals for all rules (three made-up
  worlds). A changed future changes no earlier decision. In 60 made-up worlds without any edge the t values without costs average 0.1 with
  a spread of 0.9, and no rule reached the mark; an edge planted in the trend is found in 72% of cases. Costs alone take 1.5 off
  the t of an average rule at this pot size.
- **Coins:** all 40 run. The pot's value rebuilt from the orders equals the bot's own account, every purchase is made at the open of a bar, and
  no strategy changes a decision when all later prices change.

## Result (added 2026-12-28, after the runs; nothing above was changed)
**None of the 55 passes. None even reaches the second period, which stays closed; its five-minute coin prices were not downloaded.**

### The 40 coin strategies, 2024-01-01 to 2025-06-30
| | at 0.2% a side (decides) | at 0.1%, the exchange's fee alone |
|---|---|---|
| made money | 3 of 40 | 4 of 40 |
| made more than holding Bitcoin (+153%) | 0 | 1 |
| lost more than half of the pot | 31 | |
| lost more than nine tenths | 14 | |
| the middle one, over the 18 months | -81.5% | -68.6% |
| highest t (2.0 needed) | 0.40 | 1.96 |

- Holding the same 20 coins in equal parts lost 28%. 34 of the 40 did worse than that. The S&P 500 made 33%.
- Even before any cost the middle strategy's average trade moved -0.04%; it was above zero for 16 of 40, and above the 0.4% that buying and
  selling cost for 4.
- The best: PatternRecognition +11.8% a year (t 0.35), MultiMa +7.0% (0.20), UniversalMACD +1.1% (0.40).
- ADXMomentum shows what slippage does: 2,314 trades, 87% of them won. With the exchange's fee alone +124% a year and t 1.96, just short of
  the mark; with 0.1% slippage on top -35% a year. The best of 40 has a t of about 2 by luck alone.

What seven authors had written into their own files, from the time before publication, and what came after:
| | in the file | the 18 months here |
|---|---|---|
| HourBasedStrategy | +427% to +4,112% in 100 days | -94.8% |
| PatternRecognition | +542% | +18.2% |
| GodStra | +196% | -22.4% |
| Bandtastic | +120% | -99.5% |
| Diamond | up to +74% | -42.4% |
| MultiMa | +73% | +10.7% |
| Heracles | +49% | -9.6% |

### The others
| | after costs, a year | S&P 500 | other market | t | worst fall | before costs, a year |
|---|---|---|---|---|---|---|
| F TQQQ For The Long Term, 2023 and 2024 | +115.1% | +25.6% | Nasdaq-100 +39.4% | -0.95 | -40% | +118.5% |
| M Stocks on the Move, 2021 to 2023 | -0.1% | +9.7% | all members +9.6% | -0.60 | -23% | +6.2% |
| W03 | -3.9% | +9.7% | +9.6% | -1.25 | -22% | -0.4% |
| W12 | -5.4% | | | -1.26 | -29% | -1.4% |
| W13 | +1.3% | | | -0.09 | -24% | +5.3% |
| W14 | -7.1% | | | -1.31 | -33% | -0.3% |
| W16 | -9.4% | | | -1.93 | -31% | -2.3% |
| W17 | -4.1% | | | -0.78 | -24% | +4.8% |
| W18 | -2.2% | | | -0.63 | -26% | +2.3% |
| W19 | -4.8% | | | -0.95 | -27% | -1.6% |
| W21 | -7.3% | | | -1.62 | -34% | +0.4% |
| W22 | -15.9% | | | -2.90 | -47% | +9.4% |
| W23 | -4.9% | | | -0.96 | -28% | +2.6% |
| B1 Bitcoin above its 50-day average, 2021-04 to 2023 | +9.9% | +8.3% | Bitcoin -11.4% | 0.80 | -59% | +13.2% |
| B2 Ether above its 50-day average | +20.1% | +8.3% | Ether +6.7% | 0.68 | -55% | +23.9% |

- **F** held the threefold Nasdaq fund on 468 of 502 days. That fund itself made +118.1% a year with a worst fall of 42%: the other five funds
  added nothing. All of the gain is borrowed money in a rising market.
- **W and M**: before costs none beats the S&P 500 either. Among the 2,000 most traded shares, which flatters them, one of the 11 setups
  makes money after costs (W16 +2.1% a year).
- **B1 and B2** made more than the coin and the S&P 500 and fell less than the coins, but 33 months are not enough to tell that from
  luck. They point the same way as the source study.

### One repair after the first run
GodStra and Heracles stopped with an error. They delete bars with missing values, and this version of the bot adds columns of its
own to the prices, with gaps in them, so good bars were deleted. Both now look at the prices only (a few lines in `play`). The results of
the other 38 were known by then, those of the two were not. On the made-up prices their orders are the same as before the repair.

### Checks
- The 40 verdicts were computed again by a second program from the bot's orders and the raw five-minute prices: all the same.
- Two strategies were rebuilt completely by code of my own. AverageStrategy: all 696 orders have the same coin, side and time.
  MACDStrategy: 1,220 of 1,224; the bot rounds prices, so two sales at a target came 5 and 80 minutes earlier, and after one of them it
  bought another coin. The final value of the pot differs by less than 0.2%.
- F, M, B1, B2 and the 11 setups were computed again from the raw file by the second program. All are the same, after two differences were
  explained: the file holds an unrelated paper without any trading under the old ticker PARA, which the registered program leaves out
  and the second one did not; and for W16 the registered program counts Minervini's conditions as missing while a new company
  has no year of prices yet (3 of 964 signals).
- A pot of this size pays much for small orders. Without any costs the result is the same: no t above 0.6 in F, M and W.
