# Pre-registered test: short-term rules that use events, not price patterns

Written 2026-12-28, committed and pushed **before** any result below was computed. The program
(`research/test_events.py`) is committed with it; until then it had only been run on made-up prices. Nothing
below changes after results are seen; a changed idea is a new test with a new file.

## Why
28 single rules and 485,453 settings built on past prices found nothing that survives costs. This batch asks
other questions: does something happen on a known date, does another market know more, or does a small account
have an advantage that a fund has not? Nine rules, none tuned, each with one set of numbers taken from the
study or the custom it comes from.

## Rules
| id | rule | where it comes from |
|---|---|---|
| N1 | Apply for one board lot of every Main Board new listing with a public offer, in cash; sell what is allotted at the first day's opening price | Hong Kong's allotment rules favour the smallest applications; new shares have opened above their offer price on average for decades |
| N2 | The same, sold at the first day's closing price | |
| N3 | N1, but only when the last ten listings before the day of the application opened above their offer prices on average | "Hot issue" markets (Ibbotson and Jaffe 1975; Ritter 1984) |
| N4 | Buy every Main Board new listing at its first day's closing price, sell a month later | What is left for those who were allotted nothing |
| D1 | Hold the S&P 500 all the time, twice as much of it in the week of the third Friday of a month | Large shares with many options rise more in that week (Stivers and Sun 2013; sample of their working paper: 1996 to 2008) |
| D2 | The same, twice as much on weekdays -1 to 3, 9 to 13, 19 to 23 and 29 to 33 from the Fed's last scheduled announcement (day 0) | Cieslak, Morse and Vissing-Jorgensen 2019, sample 1994 to 2016 |
| H1 | Every 20 sessions hold the 3 Hang Seng members whose mainland share stands furthest above the Hong Kong share, measured against its own average of 60 sessions; only those above zero | The two prices of one company drift apart and come back |
| K1 | Each Monday hold the 5 coins, of the 20 most traded, whose futures holders paid the least funding in the last 7 days, 20% each | Crowded, expensive futures come before falls (Schmeling, Schrimpf and Todorov, BIS 1087) |
| K2 | Half in Bitcoin, half in Ether, each held only while the last 7 days of funding came to no more than 0.01% every 8 hours, the exchange's neutral rate; checked daily | the same |

**Left out on purpose:** buying the day before Fed announcements (the effect vanished after 2015: Kurov, Wolfe
and Gilbert 2021); the day before holidays and the days before a dividend (the published size is no larger than
the costs of a small account); the turn of the month (already failed, S1).

## Data
- **New listings:** official allotment-results announcements of 2023-01 to 2026-11-13, collected by two student
  projects under MIT licences (Serenasnchen/hk-ipo-cornerstone, GZ-November/urop-hk-ipo): the chance of an
  application for one lot, as printed. For 279 listings the second project's checked tables are used, for 92 the
  program reads the first row of the printed table itself. Tried on the 279, it reads 275 the same within 0.1 point,
  two not at all and two wrongly (tables with a row of "0 shares"); its 92 were compared with a separate reading and
  agree on every one. Offer prices, first-day opening and closing prices as traded and the month after come from
  GZ-November's panel of all listings since 1994; the ten listings after 2026-09-30 from KTGH-3/hk-ipo-dashboard. GEM is
  left out (no odds), and so is one public offer by a company that was already listed. 371 listings in all. One was
  planned for a day a typhoon closed the exchange; it counts on the next session.
- Where that panel and Bloomberg's first-day figures differ, the panel's are used: Bloomberg's are lowered by later
  dividends, and for five listings belong to an older company with the same code.
- **N4** leaves out listings whose month after (20 sessions; a calendar month at Bloomberg) differs by more than 20 points
  between the two sources: 0 to 4 a year. Hardly any listing lacks a figure (3 in 2010, 1 in 2011, none from 2012 to
  2025), so shares that were later taken off the exchange are in.
- **Fed meetings:** scheduled dates 1994 to 2026; two lists agree on every date to mid-2018, two more from 2021 to
  2024. The meeting of 18 March 2020 counts on its planned day.
- **S&P 500, coins:** as in the test of 2026-12-27. **Hong Kong stocks:** as in 2026-12-28b.
- **Mainland shares:** chenditc/investment_data, release of 2026-12-25; 23 companies, adjusted for dividends; of all
  Hong Kong shares each moves most closely with its own twin. The exchange rate is ignored (it moves little in 60 sessions).
- **Funding:** Binance's public store, every USDT perpetual, 2020-01 to 2026-11. Payments stamped before 00:00 UTC
  of the day of the trade only.

## Periods
| | first | second, opened once |
|---|---|---|
| N1, N2, N3 | none: nothing to choose, and the official odds start in 2023 | 2023-01-03 to 2026-11-13 |
| N4 | listings of 2010 to 2022 | listings of 2023 to 2026-09 |
| D1 | 1990-10-16 to 2009-12-31 | 2010-01-01 to 2026-12-24 |
| D2 | 1994-02-03 to 2016-12-30 | 2017-01-03 to 2026-12-24 |
| H1 | 2009-07-02 to 2017-12-29 | 2018-01-02 to 2026-08-31 |
| K1, K2 | 2020-07-06 to 2022-12-31 | 2023-01-02 to 2026-11-30 |

The sample of the study behind D2 is its first period, and that of D1 lies mostly in it, so reaching the second proves
little for them; only the second is new evidence.

## Costs and money
- **N1 to N3.** A pot of HK$34,000. An application locks 1.2 times the price of the lot (one pays the top of the price
  range in advance) from four sessions before the listing, seven before December 2023, to two sessions after it. If
  that money is not free the application is not made. No fee for applying: brokers offer it, Interactive Brokers
  Hong Kong among them at present. Reported besides: the same at HK$50 and HK$100 an application. An allotted lot costs
  1.0085% on top of its price; selling costs Futu's charges with stamp duty and 0.3% slippage. Idle cash earns
  nothing.
- The pot is credited with the chance of the lot times what the lot makes or loses, so the ballot's luck plays no
  part in the verdict; how far luck can move a real account is reported from 10,000 draws.
- **N4, H1:** Futu's charges for a third of the pot, stamp duty and 0.1% slippage: 0.39% a side.
- **D1, D2:** the extra money costs 5% a year; 0.05% each time it is put on or taken off (an S&P 500 ETF, as in S1 to S3).
- **K1:** 0.20% a side. **K2:** 0.15%.

## Pass mark, the same as in the training
1. **Skill.** The constant in a regression of the pot's weekly return on the weekly returns of the markets it trades in
   (Newey-West or plain, whichever is closer to zero): t of at least 2.0 to sit the second period, 2.5 to pass it.
   Markets: the S&P 500 for D1 and D2; the Hang Seng Index and all pairs in equal parts for H1; Bitcoin and the 20 coins
   for K1; Bitcoin and Ether for K2. For N1 to N3 the lower of two: against the S&P 500 for the whole time, and against
   the S&P 500 and the Hang Seng Index to 2026-09-30, where that series ends. N4: the average of the monthly averages
   of (net return minus the Hang Seng Index over the same month).
2. **Money.** More than simply holding the S&P 500 over the same dates; also more than the Hang Seng Index and all pairs
   (H1), Bitcoin (K1), half Bitcoin and half Ether (K2). N4: the average trade makes more than the S&P 500 over the
   same months.
3. **N1 to N3 also:** the average application makes money among the listings of 2023 and 2024 (a cold market) and among
   those of 2025 and 2026 (a hot one).

## Decision rules
1. D1, D2, H1, K1, K2 and N4 run on the first period. Only those that reach t 2.0 and the money mark run on the
   second, once. N1 to N3 run once.
2. A pass earns a simulated forward record if the owner agrees, nothing more. It is not added to the scores, the lists, the
   simulated account or any real account by this test. Everything else is reported as failed and not used.
3. Nothing is chosen between N1, N2 and N3 afterwards: if several pass, N1 is the one to follow, being the plainest.

## What was known before
- **About new listings, from news found while looking for data:** the average first-day gain in the first half of 2026 was
  about 60% and 12% fell below the offer price; since the rules of August 2025 the middle chance of one lot is
  about 1% in listings without clawback; one newspaper counts HK$220,000 for the first five months of 2026 for somebody
  who had been allotted one lot of everything. So 2025 and 2026 are not unseen. What nobody had shown me is what is left
  after the odds, which are lowest for the best listings, and after costs. That is why N1 to N3 must also hold in
  2023 and 2024, and why a pass earns only a forward record.
- While checking formats: the odds, lot sizes and offer prices (summarised by year), the gaps between sources, and one row
  of an old listing. The findings section of the source project was not read.
- S&P 500 closes of 2010 to 2026 were used once before, for S2. Bitcoin's and Ether's prices are known; their funding was
  not looked at.

## Checks before any result
The program was run on made-up prices, returns and funding with the real calendars, lots and odds.
- 21 answers worked out by hand or by slow loops: all the same.
- Nothing decided on a day changes when everything after it does.
- Luck: in 135 worlds without any edge a batch brought a rule to the second period in 3% of cases and passed none.
  Without costs the t values average 0 with a spread of 1, as they should.
- Planted effects: found (t of 2 or more) in 14 of 14 worlds for N1 (new shares open 12% up on average) and H1, 11 for K1,
  7 for D1 (0.6% more in every expiry week), 8 for K2, 3 for N4 (2% ahead in a month) and 2 for D2 (0.5% more in every even
  week). An effect of the published size can therefore hide in D2: most of it would go to the interest and the four round
  trips a cycle.
- The results are to be computed again by a second program that shares no code with this one.

## Result (added 2026-12-28, after the runs; nothing above was changed)
**None of the nine passes. The second period of N4, D1, D2, H1, K1 and K2 stays closed.**

### First period
| | after costs, a year | S&P 500 | other markets | t | worst fall |
|---|---|---|---|---|---|
| D1 option-expiry weeks | +9.9% | +8.4% | | -0.00 | -65% |
| D2 even weeks of the Fed cycle | +12.7% | +8.3% | | 0.61 | -74% |
| H1 behind the mainland twin | -2.9% | +14.9% | Hang Seng Index +9.3%, all pairs +3.6% | -1.76 | -63% |
| K1 lowest funding | -7.3% | +10.0% | Bitcoin +27.6%, the 20 coins -6.1% | 0.58 | -95% |
| K2 Bitcoin and Ether while funding is low | -13.1% | +10.0% | half and half +66.5% | -1.71 | -70% |

N4, buying a new share at its first close and selling a month later: -1.1% a trade after costs (1,145 trades, 37% of them won,
the middle one -3.2%), while the Hang Seng Index made +0.5% and the S&P 500 +1.7%; t -1.80. With Bloomberg's calendar month
instead: -0.6%.

D1 and D2 made more than the S&P 500 only because they hold more of it, with borrowed money and deeper falls; the t says
that nothing is left once that is taken into account.

### N1 to N3, and an error in the data
The run as registered took the first-day prices from the wrong column. The registration says that where the panel and Bloomberg
differ the panel is right. **That was my mistake; it is the other way round.** Since 2023 the panel is off by more than a point for
28 of 361 listings and by more than 100 points for six.
- **How it was found:** five listings made three quarters of N1's profit, with gains nobody had seen on the day.
- **What shows it:** the first price at Interactive Brokers equals Bloomberg's figure for all six listings looked up there (300, 805,
  917, 999, 1111, 2228); share 805 opened at HK$0.98, 23% below its offer price, where the panel has +530%. The third collection
  agrees with Bloomberg on all 16 of the 28 it covers, and the source project uses Bloomberg's in its own results. The other six
  rest on Bloomberg alone; they move the profit by about HK$700.
- **The repair:** Bloomberg's figure for all listings, but for one of 2021. No rule, cost or mark was changed. Both runs are in the
  results file: "second" is the faulty one (program of commit c19131c8), "corrected" the repaired one.

| HK$34,000 from January 2023 to 13 November 2026 | faulty run | repaired | |
|---|---|---|---|
| N1 one lot, sold at the first open | +29.2% a year, t 1.67 | **+6.4% a year, t 0.87**, +HK$9,200 | S&P 500 +20.9% a year |
| N2 sold at the first close | +30.7% a year, t 1.71 | **+9.0% a year, t 1.04**, +HK$13,500 | |
| N3 only in warm markets | +25.2% a year, t 1.41 | **+6.1% a year, t 0.79**, +HK$8,700 | |

Neither run passes. In the repaired one all three also fail the money mark, and lost money on the listings of 2023 and 2024.

### What N1 shows (repaired)
| listings of | 2023 | 2024 | 2025 | 2026 to 13 November |
|---|---|---|---|---|
| number | 68 | 67 | 113 | 123 |
| middle chance of getting one lot | 50% | 40% | 8% | 4% |
| first open against the offer price, average of all | +5.1% | +10.0% | +37.2% | +47.7% |
| the same, weighted by the chance of getting a lot | -0.7% | -0.7% | +7.5% | +13.9% |
| HK$ an application, after costs, if there is always money | -10 | -33 | +94 | +64 |
| the pot of HK$34,000 | -6.9% | -9.3% | +29.5% | +16.2% |
| S&P 500 | +25.8% | +24.9% | +17.9% | +11.7% |
| losing years among 10,000 draws of the ballots | 70% | 87% | 8% | 11% |

- The headline gains are not what an applicant gets: the best listings are the hardest to be allotted.
- In the two hot years it made more than the S&P 500, in the two cold ones it lost. Without its five best listings the average
  application loses HK$18.
- A fee takes it all: at HK$50 an application the pot loses HK$3,500 over the whole time (and makes HK$5,300 in 2025 and 2026
  instead of HK$14,500), at HK$100 it loses HK$15,200.
- With estimated odds, 2010 to 2022 would have made HK$61 an application for lots of HK$4,000, with ten good years of thirteen. The
  odds of that time were only guessed from the demand, so this is a hint and no proof.

### Checks
- The second program, written from the text above, gives the same t to 0.01, the same yearly return to 0.1 point and the same
  HK$ for every rule. For K1 the text does not say what to do when several coins paid exactly the same (common at the neutral
  rate): in alphabetical order, as here, -7.3% a year, the most traded first -8.1%.
- The source project's own average for one lot sold at the first close, before costs: HK$78.58 for its 53 listings of 2023 (to November) and
  HK$91.77 for its 113 of 2026. The repaired table gives the same to the cent, every listing within HK$1. For 2025, 94 of 113 agree;
  for the others its file uses closing prices lowered by later dividends.
- For new listings 2023 to 2026 is now used up. A new idea about them needs listings that are still to come.

Numbers: `research/results_2026-12-28c.json`. The program is now called `research/event_rules.py`: under its first name,
`test_events.py`, the site's self-check took it for one of its tests and stopped, because the tools for training are not
installed there.
