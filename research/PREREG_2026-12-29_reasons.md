# Pre-registered test: short trades that have a reason

Written 2026-12-29, committed and pushed **before** any result below was computed. The program (`research/flow_rules.py`) is
committed with it; until then it had only been run on made-up prices, and on real prices only to count what is there. Nothing
below changes after results are seen; a changed idea is a new test with a new file.

## Why
The owner asked to go on testing new ways to trade. Patterns in charts have been tried in the hundreds of thousands here and
none passed. So this batch only holds trades in which somebody is **known to buy or sell for another reason than price**, or in
which small holders are given something that large ones are not.

## The rules: 8
| id | what | who is on the other side |
|---|---|---|
| Q | US companies now and then offer their own holders shares of a subsidiary for their shares, at a discount (a split-off). Too many accept, so everyone's order is cut, **except that of a holder of fewer than 100 shares**. Take part each time with at most 99 shares | the company, which wants its shares back and spares small holders the cut |
| T1 | Long US government bonds (TLT) instead of the S&P 500 fund over the last three sessions of every month | bond funds that must buy when their index takes in new bonds at the month's end (Hartley and Schwarz 2019) |
| T2 | the same with the threefold fund (TMF) | the same |
| R | T1 only in months in which the S&P 500 is ahead of TLT until then | pension and balanced funds that set their shares back to 60/40 ([Harvey, Mazzoleni and Melone 2025](https://www.nber.org/papers/w33554)) |
| E | S&P 500 stocks that fell most in the week before their quarterly report, held over the report | dealers who do not want to hold them over the news and pay for it ([So and Wang 2014](https://econpapers.repec.org/RePEc:eee:jfinec:v:114:y:2014:i:1:p:20-35)) |
| V | The fund that earns when expected volatility falls (SVXY), only on days after which the VIX is below its three-month brother | those who pay for insurance against falls |
| J | The five S&P 500 stocks that lost most in the year, from its last session to the end of January | holders who sold them for the tax loss |
| O | The threefold Nasdaq-100 fund (TQQQ) held only overnight, every night | popular claim that shares rise at night; here mostly to see what it costs |

**Q in detail.** Known weeks ahead: which company, which subsidiary, the discount (mostly 7% to 10%) and the most shares one can
get for one. Buy at the open five sessions before the last session on which shares can be handed in (then every purchase has
settled, also under the old three-day rule), as many whole shares as the pot can pay for, 99 at most. Hand all in. Sell what is
received at the open eight sessions after that last session: the shares arrived three to six sessions after it, the rest is time for a
broker in Hong Kong. Fractions count as sold at the same price. The rest of the money stays in the S&P 500 fund, as it does
between offers.

**T1, T2, R.** Both changes at the close: into the bond fund at the close that leaves three sessions of the month, back at the
month's last close. **E.** Two sessions before the report: if the stock's return over four sessions is in the lowest tenth of the
index's members (those with report days), buy at the next open, a fifth of the pot each, five at most, the weakest first; sell at the open two sessions after
the report. That covers reports before the open and after the close. Money without a stock is cash. **V.** Looked at at the
close, bought or sold at the next open, otherwise cash. **J.** Ranked at the close before the year's last session, bought at the open of that session, sold at
the first open of February, in equal parts; the S&P 500 fund for the rest of the year. **O.** Bought at each close, sold at
the next open.

## The offers of Q: 30
Searched for by name and by phrase in company releases and filings, October 2006 to October 2026. I cannot prove that none is missing. All of them
exempt odd lots from the cut; the others got between 3.6% and 83% of what they had asked for.

| parent | received | last session | for one share | source |
|---|---|---|---|---|
| McDonald's | Chipotle B | 2006-10-05 | 0.8879 | [release](https://mcdonalds.mediaroom.com/2006-10-12-McDonalds-Announces-Final-Proration-Factor-of-7-01043-for-Chipotle-Split-Off-Exchange-Offer) |
| Weyerhaeuser | Domtar | 2007-03-06 | 11.1442 | [release](https://investor.weyerhaeuser.com/2007-03-07-Weyerhaeuser-Announces-Results-of-Exchange-Offer-Closes-Transaction-With-Domtar-Inc) |
| Halliburton | KBR | 2007-04-02 | 1.5905 | [release](https://ir.halliburton.com/node/11411) |
| Loews | Lorillard | 2008-06-09 | 0.70 | [release](https://www.sec.gov/Archives/edgar/data/0000060086/000119312508133266/dex99a9.htm) |
| Kraft Foods | Ralcorp | 2008-08-01 | 0.6606 | [release](https://ir.mondelezinternational.com/node/14671/html) |
| MetLife | Reinsurance Group B | 2008-09-11 | 1.2663 | [release](https://www.sec.gov/Archives/edgar/data/0001099219/000095012308011125/y71156aexv99w1.htm) |
| Procter & Gamble | J.M. Smucker | 2008-11-05 | 1.6342 | [release](https://www.sec.gov/Archives/edgar/data/0000080424/000119312508227073/dex991.htm) |
| Bristol-Myers Squibb | Mead Johnson | 2009-12-17 | 0.6313 | [release](https://news.bms.com/news/details/2009/Bristol-Myers-Squibb-and-Mead-Johnson-Announce-Final-Results-of-the-Exchange-Offer/default.aspx) |
| PPG | Axiall | 2013-01-25 | 3.2562 | [filing](https://www.sec.gov/Archives/edgar/data/0000079879/000119312513033181/d474218dsctoia.htm) |
| Pfizer | Zoetis | 2013-06-21 | 0.9898 | [release](https://pfizer.com/news/press-release/press-release-detail/pfizer_announces_final_results_of_zoetis_exchange_offer) |
| Weyerhaeuser | TRI Pointe | 2014-07-02 | 2.2053 | [release](https://investor.weyerhaeuser.com/2014-07-07-Weyerhaeuser-Closes-Transaction-to-Separate-its-Homebuilding-Business) |
| CBS | CBS Outdoor | 2014-07-09 | 2.1689 | [filing](https://www.sec.gov/Archives/edgar/data/0000813828/000119312514269138/d756876d425.htm) |
| Danaher | NetScout | 2015-07-13 | 2.4000 | [release](https://investors.danaher.com/2015-07-16-Danaher-Announces-Final-Proration-Factor-of-83-2431-percent-for-Shares-Tendered-in-Split-Off-Exchange-Offer-in-Connection-with-NetScout-Transaction) |
| Dow Chemical | Olin | 2015-10-02 | 2.5648 | [release](https://www.sec.gov/Archives/edgar/data/29915/000094787115000731/ss456175_ex9901.htm) |
| General Electric | Synchrony | 2015-11-16 | 1.0505 | [release](https://www.ge.com/news/press-releases/ge-announces-final-synchrony-financial-exchange-offer-results) |
| Baxter | Baxalta | 2016-05-18 | 1.1591 | [release](https://www.baxter.com/sites/g/files/ebysai746/files/2017-11/05-24-16-bxt-bxlt-final-results-share-exchange.pdf) |
| Lockheed Martin | Leidos | 2016-08-15 | 8.2136 | [release](https://news.lockheedmartin.com/2016-08-22-Lockheed-Martin-Announces-Final-Proration-Factor-of-Approximately-8-05-Percent-for-Shares-Tendered-in-Exchange-Offer-for-IT-and-Technical-Services-Businesses) |
| Procter & Gamble | Coty | 2016-09-29 | 3.9033 | [release](https://www.sec.gov/Archives/edgar/data/0000080424/000119312516731519/d244490dex991.htm) |
| CBS | Entercom | 2017-11-16 | 5.6796 | [release](https://www.sec.gov/Archives/edgar/data/0000813828/000119312517350719/d471182dex993.htm) |
| Fortive | Altra | 2018-09-25 | 2.2117 | [release](https://investors.fortive.com/news-events/press-releases/detail/164/fortive-announces-final-proration-factor-of-11-6114-percent-for-shares-tendered-in-split-off-exchange-offer-in-connection-with-altra-transaction-completes-merger) |
| Eli Lilly | Elanco | 2019-03-08 | 4.5121 | [release](https://investor.lilly.com/node/40986) |
| Danaher | Envista | 2019-12-13 | 5.5784 | [release](https://www.biospace.com/danaher-announces-final-results-of-envista-exchange-offer) |
| McKesson | Change Healthcare | 2020-03-09 | 11.4086 | [release](https://www.businesswire.com/news/home/20200312005351/en/McKesson-Announces-Final-Results-Exchange-Offer) |
| Ecolab | ChampionX (Apergy) | 2020-06-02 | 24.6667 | [filing](https://www.sec.gov/Archives/edgar/data/31462/000155837020007391/ecl-20200609x8k.htm) |
| DuPont | IFF | 2021-01-29 | 0.7180 | [release](https://www.dupont.com/news/dupont-announces-final-results-exchange-offer-iff.html) |
| 3M | Neogen | 2022-08-31 | 6.7713 | [release](https://news.3m.com/2022-09-06-3M-Announces-Final-Proration-Factor-of-7-346065-Percent-for-Shares-Tendered-in-Split-Off-Exchange-Offer) |
| Johnson & Johnson | Kenvue | 2023-08-18 | 8.0324 | [release](https://www.jnj.com/media-center/press-releases/johnson-johnson-announces-final-results-of-exchange-offer-and-finalizes-separation-of-kenvue-inc) |
| Cummins | Atmus | 2024-03-13 | 12.0298 | [release](https://investor.cummins.com/news/detail/644/cummins-announces-final-results-of-exchange-offer-and) |
| Lennar | Millrose | 2025-11-21 | 4.1367 | [release](https://investors.lennar.com/press-releases/2025/11-26-2025-130116812) |
| Medtronic | MiniMed | 2026-10-09 | 4.5939 | [release](https://news.medtronic.com/2026-10-14-Medtronic-Announces-Final-Results-of-MiniMed-Group,-Inc-Exchange-Offer) |

Where the subsidiary merged with another company, the shares are those of that company and the ratio is the product of both.

**Without a price: four, all in the first period** (Chipotle B 2006, Lorillard, Ralcorp and Reinsurance Group B 2008). They are left out. For Kenvue,
since taken over, I found one price only: its close of 23 August 2023, US$23.62
([source](https://www.myiclub.com/faq/article.aspx?id=771&category=7&parent=3)), five sessions before the planned day; it stands in for the sale
price. A holder [who sold on arrival](https://milesperday.com/2023/08/making-1700-10-in-3-weeks-with-that-jnj-deal/) got about the same. A harsh version counts each of the four as a loss of a tenth of the pot and takes a tenth off Kenvue's price.

## Data
- Funds, and the offers since 2021: [tos-market-data](https://github.com/debbyu-gif/tos-market-data) (all US shares and funds listed today). Older offers: the
  [US set of 2020](https://github.com/SunsetWolf/qlib_dataset), [pystock-data](https://github.com/eliangcs/pystock-data) (2009 to 2017, also shares since
  vanished) and [an S&P 500 table of 2018](https://github.com/plotly/datasets). Prices were turned back into those of the day where
  later splits and spin-offs had changed them (Domtar 1/6, Fortive 1.195, DuPont 2.39/3, 3M 1.196). Check: with the closes of the
  three pricing days before each expiry, the official ratio gives US$1.01 to US$1.13 of new shares for each dollar, as the releases say. (Leidos
  looks like 1.51: its price still held a special dividend of US$13.64 that these holders do not get; without it 1.08.)
- Stocks: the two files used before (to 16 October 2020, and since), S&P 500 members day by day. The older file lacks many
  companies that have vanished since: 273 of about 500 members are there at the end of 2001, 405 in 2013, 489 in 2019. That flatters J, whose losers of
  2001, 2002 and 2008 that later failed are missing.
- Report days: [stocks-earnings-dates](https://pypi.org/project/stocks-earnings-dates/) 0.1.9, days of the SEC form with the quarterly results, 2003 to November 2025, only for today's
  members (244 members of 2008, 309 of 2014, 480 of 2025). A second list agrees on the day in 99.1% of 19,458 cases. E assumes that the day is known two sessions
  ahead, which companies nearly always announce. Of E's two rivals, equal parts of the same stocks share the flaw of the missing companies, the index does not.
- VIX and its three-month brother: [market-data](https://github.com/jiaren19/market-data) (from Yahoo). SVXY from 1 March 2018 only, when it had been cut to half the exposure.

## Periods
| | first | second, opened once |
|---|---|---|
| Q | October 2006 to 2016: 14 offers with prices | 2017 to 24 December 2026: 12 |
| T1, R | 30 August 2002 to 2018 | 2019 to November 2026 |
| T2 | May 2009 to 2018 | 2019 to November 2026 |
| E | 2005 to 2013 | 2014 to 19 November 2025 |
| V | March 2018 to June 2022 | July 2022 to 24 December 2026 |
| J | Januaries 2002 to 2013 | Januaries 2014 to 2026 |
| O | 12 February 2010 to 2018 | 2019 to 24 December 2026 |

## The pot and its costs
US$4,350, simulated. Each order costs US$1 (at most 1% of it) and 0.05%. A change from the S&P 500 fund into something else
and back is four orders, 0.29% of the pot. Dividends: 1.3% a year on the S&P 500 fund and on stocks after tax; none counted for the other
funds. Q, T1, T2, R and J keep the pot in the S&P 500 fund whenever they are off, so for them "more money" asks whether the trade adds to
simply holding that fund. E, V and O hold cash when off, as they are on so often that changing back would cost too much.

## Pass mark, the same as before
1. After costs t of at least 2.0 to sit the second period, at least 2.5 to pass it.
2. After costs more money at the end than every rival: the S&P 500 with dividends; for T1, T2, R also the bond fund; for E and J also all
   stocks one could pick in equal parts; for V and O also the fund held all the time.

t is that of the weekly return that the rivals do not explain, as before. **For Q it is that of its trades**: gain after costs
less the S&P 500 fund's over the same sessions, turned into the value as rare under the normal curve, since few trades have wide tails. Reason, found on made-up
prices: Q earns its discount in one jump a year, which weekly returns count as noise, so that even a certain 7% a trade reaches a weekly t of only
2.6. The mark is no easier to reach by luck: of 500 worlds without an edge 1.6% reached 2.0 with more money, 0.2% reached 2.5. The
weekly t is shown beside it.

For information only, not judged: Q bought 3 or 8 sessions before and sold 6 or 10 after; Q with a broker's fee of US$40 an offer; every rule
without and with double costs.

## Real funds that already do it
Price of 28 funds whose **names** say that they follow a popular recipe (members of Congress, hedge funds, crowd mood, AI picks, new listings, spin-offs,
buybacks, strong shares, sector rotation, averages, breakouts, innovation), against the S&P 500 fund, both without dividends, over each half of the fund's life.
Chosen by name and at least three years of prices, before looking at any. Funds with high payouts are left out, as their price alone would be unfair.
Funds that were closed are missing, which flatters the picture. Information, no verdict.

## What I had already seen
- **T1, T2, R:** the paper's sample is 1990 to 2018, so the first period repeats it. While searching I read others' results for later years: five days a month in TLT 4.5% a year after
  costs against 3.3% held throughout; "strong since 2002".
- **Q:** the trade is known among bargain hunters. I have read what single people made on Johnson & Johnson (about 10%) and Cummins, and that prices were quoted for
  Medtronic. The second period is therefore not unseen for these, and I have seen from the pricing days what each offer was worth then, but no price after an expiry except Kenvue's and
  Domtar's first day.
- **E:** sample of the paper 1996 to 2011. **V, J, O:** well known; no figure of these rules in these periods seen.
- Dropped before the test for want of data: stocks thrown out of the S&P 500 (too many have vanished), copying members of Congress (175 trades), auctions
  of government bonds (no free history). Cash offers with the same favour for odd lots: 30% US tax is withheld from foreigners on the whole amount unless the
  broker sorts it out.

## What happens next
1. All eight run on the first period. Only those at the mark run on the second, once.
2. A pass earns a simulated forward record if the owner agrees, nothing more. The scores, lists, plans and the running accounts do not change. No order is placed.
3. Whatever the result, it is written under this text and in the README, the failures as well.

## Checks made before the test
- A second program, written from the rules apart from the first, gives the same lines on 12 made-up worlds, every rule and period: largest
  difference 4e-13.
- Prices after six chosen days changed at random: no line moved before those days.
- Worlds without an edge (120 each, 24 for E and J, 500 for Q): t before costs averages about 0 with a spread of about 1. O shows 0.6 there, as nights carry half the drift with a
  quarter of the movement in those worlds. With planted effects the average t rises in every rule: V 1.6, Q 3.4, the others 3.0 to 6.7.
