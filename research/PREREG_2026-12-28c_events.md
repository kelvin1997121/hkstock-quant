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
