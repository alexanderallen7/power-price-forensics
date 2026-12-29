# A short primer on wholesale electricity prices

This page explains the handful of ideas the rest of the project leans on. It assumes no background in electricity.

## The short version

Electricity is hard to store, so power plants have to produce exactly what people are using at every moment. In most of the United States, an independent grid operator runs auctions that decide which plants run and what they are paid. Those prices change by the hour and by location. Most of the time they sit in the tens of dollars. When supply gets tight they can jump into the hundreds or thousands for a few minutes. This project studies those jumps.

## Who runs the market

Seven grid operators run wholesale markets covering about two thirds of U.S. electricity demand: CAISO in California, ERCOT in Texas, SPP and MISO across the middle of the country, PJM from Chicago to the mid-Atlantic, NYISO in New York and ISO-NE in New England. They own no power plants. They run the auctions, direct the plants minute by minute and publish the prices.

## What is being sold

The product is a megawatt-hour: one megawatt of power delivered for one hour. That is roughly what a U.S. home uses in a month. Prices are quoted in dollars per megawatt-hour, written $/MWh.

"Load" is the industry's word for demand, the amount of power being used.

## How the price is set

Each plant offers its power at a price. The operator stacks the offers from cheapest to most expensive and accepts them until demand is met. The last plant needed sets the price, and every plant that runs is paid that price.

<div class="example" markdown="1">

**Example.** Demand is 1,000 megawatts. Wind offers 300 at $0, a nuclear plant offers 400 at $10 and a gas plant offers 300 at $40. All three run, and all three are paid $40.

Now demand rises to 1,050 and the only plant left is an old oil-fired unit that wants $300. The price for everyone becomes $300. A small change in demand moved the price more than sevenfold.

</div>

That is why prices spike. Near the limit of what is available, the next plant in line can cost many times more than the one before it. Grid operators also add a scarcity charge when spare capacity runs low, which pushes the price higher still.

Prices can also go below zero. When there is more power than anyone needs, often on a windy night, some plants would rather pay to keep running than shut down.

## Why the price depends on where you are

Power lines have limits. When the lines into an area are full, cheap power from elsewhere can't get in and the area has to run its own, more expensive plants. Its price rises above its neighbors'. This is called congestion.

A little power is also lost as heat along the way. That cost is called losses.

So the price at any place has three parts:

**price = energy + congestion + losses**

Energy is the same everywhere on the system at a given moment. Congestion and losses differ by place.

<div class="example" markdown="1">

**Example.** Power upstate costs $40. The cables into Long Island are full, and the next megawatt on the island has to come from a local oil-fired unit at $240. Long Island's price is $240: $40 of energy and $200 of congestion. Upstate still pays $40.

</div>

Splitting a spike into these parts tells you what kind of event it was. If energy carries it, power cost more everywhere at once. If congestion carries it, one area couldn't get at cheaper power. The page on why prices spiked does this for the biggest spikes in New York, SPP, California and Texas. It also names the full line where the evidence allows.

Operators publish prices for thousands of individual points and for larger areas called zones and hubs. This project uses zones and hubs. New York has eleven zones, lettered A through K, from Buffalo in the west to Long Island in the southeast.

## Two markets: <span class="nowrap">day-ahead</span> and real-time

Each morning the operator runs an auction for every hour of the next day. This is the **day-ahead** market. Most power is bought and sold here, and it gives plants time to plan.

Then the day arrives and things turn out a little differently. It is hotter than forecast, a plant breaks down, the wind drops. Every five minutes the operator runs a new, smaller auction to cover the difference. This is the **real-time** market.

<div class="example" markdown="1">

**Example.** A utility buys 100 megawatt-hours day-ahead for the 5 p.m. hour at $60. At 5 p.m. its customers use 110. The extra 10 are bought at the real-time price. If that price is $300, the surprise costs $3,000 for one hour.

</div>

The day-ahead price is the market's forecast of the real-time price. The gap between the two is the forecast error, and it is one of the main things this project measures.

## Why the gap matters

Traders are allowed to bet on the gap without owning a power plant. This is called virtual trading. If day-ahead prices were reliably too high, traders would sell day-ahead and buy back in real time until the gap closed. So in a healthy market the two prices should match on average. Checking whether they do is a standard test of how well a market works.

Matching on average is a low bar, though. The day-ahead price can be right on average and still miss badly in the hours that matter most.

This project also runs the test from the trader's side. It builds a forecasting model from public data, asks whether adding it to the day-ahead price gives a better forecast, and trades it on paper. The model and trading pages report what happened.

## What this is not

These are wholesale prices, what utilities and large buyers pay. Most households pay a retail rate that changes slowly, and utilities buy much of their power ahead of time. A spike to thousands of dollars for ten minutes does not show up on a home bill that month. Over time, though, wholesale costs are a large part of what everyone pays.

## Words used on this site

<dl markdown="1">
<dt>Zone</dt>
<dd>An area of the grid with one published price. New York has eleven.</dd>
<dt>Spike</dt>
<dd>A price far above its recent normal. This project uses one fixed rule for it, given on the methods page.</dd>
<dt>Energy, congestion, losses</dt>
<dd>The three parts of a price, described above.</dd>
<dt>Cost of a full line</dt>
<dd>What one more megawatt of room on a line at its limit would have saved the market. The industry calls it a shadow price, and operators publish it every five minutes. Once a line is over its limit, a rule can set the figure instead. It is not the amount the line added to any one place's price.</dd>
<dt>Reserves</dt>
<dd>Plants paid to stand by in case something breaks. When there are too few, prices rise everywhere.</dd>
<dt>System-wide spike</dt>
<dd>A spike carried by the energy part. Every zone feels it.</dd>
<dt>Local congestion spike</dt>
<dd>A spike that would not exist without the congestion part. It is confined to the area behind a full line.</dd>
<dt>Day-ahead and real-time</dt>
<dd>The auction held the morning before, and the auction run every five minutes on the day.</dd>
<dt>Spread</dt>
<dd>The day-ahead price minus the real-time price for the same hour and place.</dd>
<dt>Virtual trade</dt>
<dd>A position taken in the day-ahead market and closed at the real-time price, with no power plant or customer behind it. It makes or loses the gap between the two prices.</dd>
<dt>Walk-forward</dt>
<dd>Testing a model only on days after the ones it learned from, then moving forward and repeating.</dd>
<dt>Load forecast error</dt>
<dd>Actual demand minus the operator's forecast of it.</dd>
</dl>
