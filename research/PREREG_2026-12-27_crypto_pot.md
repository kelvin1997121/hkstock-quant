# Pre-registered: the virtual crypto pot

Written 2026-12-27 and pushed before the first day that counts. Nothing below changes afterwards; a changed
rule is a new pot with a new file. Pretend money only: no orders, no exchange account, no keys.

## Rule
- HK$34,000 of pretend money from 2026-12-28 00:00 UTC (08:00 in Hong Kong), half for Bitcoin and half for
  Ether. The halves are separate and no money moves between them.
- A day ends at 00:00 UTC. If a coin's close is above the average of its last 200 closes, that day's included,
  its half is fully in the coin from the open of the next day. If not, it is fully in cash.
- Each buy and each sale costs 0.15% of its value: Binance's 0.10% spot fee and 0.05% slippage. Cash earns
  nothing. Spot only: no margin, no futures.
- Prices are the daily bars of BTCUSDT and ETHUSDT in Binance's public data store. The Hong Kong dollar is
  treated as fixed to the US dollar.
- The open of a day is within moments of the close before it, so the rule can be followed by a program. The
  store publishes a day two to three hours after it ends, so the page shows a trade hours after its price.

## Set against
1. The same money put half into each coin at the first open and left alone, one fee.
2. The same money put into VOO at its first open on 2026-12-28, as already worked out for 小倉.

## What was known when this was chosen
The rule is the textbook one, but it was picked after seeing how it did, so its past is no proof. Same rule,
same costs, Binance prices to 2026-12-26:

| from | rule, a year | worst fall | holding both, a year | worst fall |
|---|---|---|---|---|
| 2018-03-06 | +26.7% | -61% | +14.4% | -80% |
| 2022-01-01 | +18.3% | -31% | -6.2% | -69% |

- Traded a day later it made 26.4% and 11.1% a year.
- It gives about 13 orders a year for the two coins together, and has been fully in cash for 315 days on end.
- On 2026-12-26 both coins were below their averages (Bitcoin -27.9%, Ether -22.4%), so the pot starts in cash.

## The one look
On 2027-12-28, after a full year. **Pass = worth more than the VOO money, after costs.** Reported beside it but
not judged: holding both coins, worst fall, number of orders.

One year cannot tell skill from luck. Since 2018 the rule beat the S&P 500 in 62% of all one-year spans, and
the same pattern of ins and outs moved to random dates did so in 46%. So a pass only means the pot goes on as a
simulation, and a fail means the page says it failed. Neither puts real money into it.

Nothing here feeds the scores, the market condition, the candidate lists, the simulated account or 小倉.
