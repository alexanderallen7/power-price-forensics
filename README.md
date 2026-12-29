# Power Price Forensics

A study of U.S. wholesale electricity prices in seven markets, built from 51.2 million rows of free public data, with a site that a scheduled job rebuilds every day.

- **Texas prices spike about three times as often as California's.** From January 2021 to November 2026, the average ERCOT location spent 16.2 of every 1,000 hours at spike level and the average CAISO location spent 5.6.
- **Where New York prices rose the most, full power lines usually had a part.** Measured there, 41 of the 50 largest spikes from January 2021 to November 2026 came at least partly from lines at their limit, and the line could be named in 29. At the typical zone that spiked, 27 of the 50 were market-wide. The line named most often is one of the two cables from Westchester to Long Island (Dunwoodie to Shore Road). In SPP, 28 of the 50 largest were market-wide, in Texas 28 and in California 25.
- **In New York the day-ahead price is right on average and misses most spikes.** From 2021 to 2025 its average gap to the real-time price can't be told apart from zero, and it was below spike level in 74% of the hours when the real-time price spiked. From January 2021 to November 2026 the gap can't be told apart from zero in 3 of 4 markets.
- **A forecasting model built from public data made the day-ahead price less accurate.** From January 2022 to November 2026, adding its forecast raised the average error in all 4 markets, by 6.9% to 48.5%. Trading on that forecast lost money, as those scores predicted.

**Live site:** [power-price-forensics on GitHub Pages](https://alexanderallen7.github.io/power-price-forensics/)

![The highest 5-minute price in any New York zone, each day, 2021 to 2025](docs/figures/hero.png)

If power markets are new to you, [docs/primer.md](docs/primer.md) explains the terms in one page.

## Which dates a number covers

Every number here comes from one of three sets of dates, and each section says which one.

| | Markets | Dates |
|---|---|---|
| Main window | NYISO, ERCOT, SPP and CAISO | January 1, 2021 to November 30, 2026 |
| Why prices spiked | NYISO, SPP, CAISO and ERCOT | The main window |
| Second window | Those four plus PJM, MISO and ISO-NE | January 1, 2021 to June 22, 2025 |
| New York study | NYISO's 5-minute prices | 2021 through 2025 |

**PJM, MISO and ISO-NE data ends June 22, 2025.** Their prices come from a copy EIA published and stopped updating that day. PJM's terms bar non-members from redistributing its data, MISO's bar reproducing its site's content and reading it by script, and ISO-NE grants no permission to reuse its content. This project does not read those three operators' files, so the main window is the four markets whose own files it does read. The seven-market numbers are the ones first computed and have not been rerun.

The main window was added after the seven-market results were known. It uses the same rules, and the plan's amendment log records it as an extension made after seeing results.

## How it's built

- **51.2 million rows** of prices, line costs, load, forecasts and fuel mix from NYISO, ERCOT, SPP, CAISO and EIA, stored as Parquet and queried with DuckDB. The study also reads Open-Meteo's temperatures, which makes 6 public sources of data. A seventh, Potomac Economics, gives facts from its reports as the market monitor of New York and of Texas. Each source's terms of use are listed under [Sources](#sources).
- **1,597 automated tests**, run by GitHub Actions on every push. They cover file layouts, the 23-hour and 25-hour days at the clock changes, and a guard that refuses any model input published after a market's bidding deadline.
- **A registry of 11,038 numbers.** The analysis code writes every number on the site and in this README to [RESULTS.md](RESULTS.md), or a file it links to, with the function that produced it. The build fails if a page shows a number that is not in the registry.
- **A plan written first.** [docs/plan.md](docs/plan.md) fixed the questions, thresholds and trading rules before the data was examined. Its log lists all 95 changes since, and the 66 made after seeing a result are labeled that way.
- **A daily refresh.** A scheduled GitHub Actions job reads the newest price files for four markets, works out what was behind each one's highest hour of the day, stores a forecast that uses only data public before the day-ahead bidding deadline, and rebuilds the site on GitHub Pages.
- **Stack:** Python, DuckDB, Parquet, LightGBM, statsmodels and D3.

## Findings: four markets, January 2021 to November 2026

The main comparison covers 29 hubs and zones in NYISO, ERCOT, SPP and CAISO from January 1, 2021 to November 30, 2026, 1,500,606 location-hours in all. A spike is an hourly real-time price at or above the larger of $200 and 3 times that location's median price over the prior 30 days. The rule is the same in every market and was written in [docs/plan.md](docs/plan.md) before the data was examined.

### Texas prices spike most often, and California's least

ERCOT's locations averaged 16.2 spike hours per 1,000 hours, about 142 hours a year. CAISO's averaged 5.6, about 49 hours a year. NYISO at 12.5 and SPP at 11.8 sit between them. The order is the same on the 2,072 days that all four markets cover.

One year carries much of each market's total. 2022 holds 58% of CAISO's spike hours and 38% of NYISO's. In ERCOT, February 2021 alone holds 22%. Winter is the heaviest season in all four markets.

![Spike hours per 1,000 hours by market and by year, four markets](docs/figures/markets_spike_rate.png)

### Only California shows an average gap that holds up

Day-ahead prices averaged $3.89 above real-time in CAISO, with a p-value below 0.001. In the other 3 markets the average gap cannot be told apart from zero. Of 8 tests, two per market, 2 pass after correcting for the number of tests, and both are CAISO's.

SPP has the largest average gap, $6.95 by the daily test, and its p-value is 0.081. Most of it is one month. SPP's hourly average is $6.95, and with February 2021 left out it is $2.50.

In the median hour the day-ahead price is above real-time in all four markets, by $1.76 in NYISO and by as much as $5.16 in SPP. Most hours the day-ahead buyer pays a little extra, and a small number of real-time spikes take it back.

### Gaps closed, and gaps still open

SPP and CAISO come from EIA's copy through June 22, 2025 and from each operator's own files after it. Where EIA's copy lacks hours the operator still publishes, the operator's file fills them, 12,735 location-hours in all. SPP has no missing hours left. CAISO is still missing 2.2% of day-ahead and 3.5% of real-time location-hours, on older days its archive no longer serves. NYISO and ERCOT come from their own files throughout and have no missing hours.

On hours both sources hold, SPP's own day-ahead prices agree with EIA's copy within a cent in 100.00% of 8,400 location-hours, and its real-time prices in 97.18% of 61,512.

## Findings: why prices spiked in New York, SPP, California and Texas

*NYISO, SPP, CAISO and ERCOT, January 1, 2021 to November 30, 2026.*

Every price has a part that all locations share and a part that belongs to the location, called congestion. Congestion is the charge for getting power past lines that are full. This part of the study takes the 50 biggest spikes in each market and splits them that way. A spike is local when congestion is 75% or more of its rise, market-wide when it is 25% or less, and both in between.

The operators also publish what each full line's limit cost. They do not publish how much each line counts at each location, so that is estimated from the 45 days on either side, with the day itself hidden. A line is named only when the estimate meets four conditions set in advance. Otherwise the site says "Not explained by public data."

### In New York the answer depends on where you measure

At the zone where prices rose the most, 23 of the 50 were local, 18 were both and 9 were market-wide. Of the 41 with a local part, the line could be named in 29. The Dunwoodie cable carried the most in 9 of them.

That zone is usually the most congested one too, so a second count was added after seeing the first. It works out congestion's share of the rise at every zone that spiked, each over its own spike hours, and goes by the middle one. That gives 17 local, 6 both and 27 market-wide, and 18 of the 41 change to market-wide. For California and Texas the second count was set in advance. SPP is studied at two hubs, too few to have a typical one, so it has none.

On June 24, 2025 at 5:49 p.m., power on Long Island cost $7,337.77 per megawatt-hour, the highest 5-minute price in any New York zone since 2021. Congestion was $5,147.04 of it, and the Dunwoodie cable added $3,893. The site replays the evening five minutes at a time.

### Outside New York, more of the biggest spikes were market-wide

In SPP 28 of 50 were market-wide. The other 22 had a local part, and 15 of those have a named line. The same 2 pieces of equipment are behind all of them: a transformer just west of Oklahoma City and the line from Nebraska City toward Omaha. Of the transformer's 9, 8 came in one stretch, August 18 to October 24, 2024.

In California 25 of 50 were market-wide where prices rose the most, and 30 at the typical hub. December 2022 alone holds 9 of them, a month when the ISO's monitor says natural gas prices in the West were extraordinarily high. The other 25 had a local part, and the line could be named in 12. The limit on the lines that bring power in from Oregon carried the most in 6 of those. The biggest event was the heat wave of September 2022. At the hub for Northern California it cost $12,635 more than usual to buy one megawatt through 10 spike hours, and that limit added $4,066.

In Texas 28 of 50 were market-wide where prices rose the most, and 40 at the typical location. The biggest was Winter Storm Uri in February 2021. One megawatt in LCRA's zone, around central Texas, cost $1,028,606 more than usual over 168 spike hours. More than half of that, $560,705, was a reliability adder that the state's utility commission had told ERCOT to raise for the customers it had cut off. Nearly half of the adder came after the last of those cuts had been called off. The second biggest event came to $28,194.

Of the 22 Texas events with a local part, 13 have a named line. In 5 of those it carries power toward Houston, and in 3 it's on the edge of Austin.

Those counts lean toward market-wide, so they can't be set against New York's. Each operator measures congestion from a reference point of its own, and in these three markets the shared part of a price behaves like an average over the whole market. When one big area spikes alone, some of its own rise gets counted as shared. The count to compare markets with leaves the operator's split out. It asks how much of the rise one other location was spared, with the same cutoffs, and averages over every other location in the market. An average of 13.2 of New York's 50 are market-wide that way, 19.0 of SPP's, 26.0 of California's and 28.6 of Texas's. It was added after the results.

The months from June 10 to November 30, 2023 hold 17 of Texas's 50. ERCOT's monitor says most of the price spikes that June, August and September did not reflect true shortages, and that a new kind of reserve was holding plants back from the real-time market. ERCOT's charge for scarce reserves came to 3% of the rise in the shared part of the price in those 17. That fits, though the charge was small in most other periods too. It was large only in 2022, at 23%. February and July hold 74% of it in that year's events, and the monitor puts those two months mainly down to shortages. It puts the rest of that year's charge largely down to a change in January, which had the charge reach its top while more power is still in reserve.

### The official monitors often put it differently

Each market has an independent monitor that explains some of the same events in its reports. Their answers were written down before any of the events they cover was explained here, apart from the June 2025 heat wave, which is not scored. In New York the two give the same kind of cause for 6 of 23 events, or 26%, with a 95% interval of 13% to 46%. Calling every event market-wide would have matched 11, so this is a weak result.

A second comparison was added after seeing that. In 10 of the 23 New York's monitor is writing about the whole state, so those are taken at the typical zone. Then 7 of the 10 agree, up from 2, and the total is 11 of 23. That is what calling every event market-wide gets, so the match is still weak.

In SPP they agree on 4 of 7, where calling every one market-wide would have matched 6. In California only 5 can be compared. They agree on 2, or 3 at the typical hub, and calling every one market-wide would have matched 3. In Texas 8 can be compared. They agree on 4, or 6 at the typical location, and calling every one market-wide would have matched 6.

On lines the match is better and rests on few cases. New York's monitor names a line or a path for 6 events, and the line with the most dollars here is on it in 5. Texas's monitor names lines for only one of these events. Two kinds of report were looked up after the results to see if they name the same lines. For 8 of the 13 Texas events with a named line, the monitor's yearly report names the same one in a passage about that month or that year. For 9 of them, so does ERCOT's own report on that month. Both work from the same line costs, so they support an answer and can't test it.

### How much of the congestion the lines explain

From 2022 on, line costs account for 87% of the congestion dollars in New York, 74% in SPP, 76% in California and 82% in Texas. With only the 90 days before each day to learn from, the way the daily page has to work, it is 82%, 65%, 68% and 74%.

The line whose limit cost the most is not a safe one to blame. In New York, when congestion at a zone was at least $200, a different line moved the price more 19% of the time. When lines tie for the highest cost, any of them counts as the costliest. In California it was 41% of 1,424 intervals, in Texas 22% of 11,959, and in SPP 55% of 53 hours. Some of the highest costs come from a rule. New York's tariff sets what a line over its limit costs, up to $4,000. Lines that SPP marks as over their limit hold 53% of its line-cost dollars, and costs at ERCOT's cap hold 31% of Texas's. In California, costs of exactly $1,000 or $2,000, the ISO's two caps on offers, hold 12%.

The four conditions leave 12 of New York's events, 13 of California's and 9 of Texas's without a line. A more direct reading of the same files settles on one for 5, 5 and 4 of them. It was added after the results for New York and California and set in advance for Texas. The site marks those events, and the counts above leave them out.

Each named line was also left out of the fit, after the results, to see if the other lines could stand in for it. They couldn't in 25 of the 29 named events in New York, 11 of the 15 in SPP, 10 of the 12 in California and 9 of the 13 in Texas. In the rest they come within 20% of the charge without it, and the site says which events those are.

## Findings: all seven markets, January 2021 to June 22, 2025

This is the comparison as first run, on 79 hubs and zones from January 1, 2021 to June 22, 2025. PJM, MISO and ISO-NE data ends June 22, 2025, so every market stops there in this window.

| Market | Spike hours per 1,000 hours | Day-ahead minus real-time, daily average | p-value |
|---|---|---|---|
| ERCOT | 19.0 | $1.82 | 0.346 |
| SPP | 11.6 | $8.96 | 0.109 |
| ISO-NE | 10.9 | $1.28 | 0.004 |
| NYISO | 9.9 | $0.06 | 0.913 |
| CAISO | 7.4 | $4.94 | below 0.001 |
| PJM | 6.6 | -$0.15 | 0.853 |
| MISO | 6.4 | $0.59 | 0.165 |

ERCOT spikes most in this window too, and MISO least. The average gap can be told apart from zero in 2 of the 7 markets, CAISO and ISO-NE. Of 14 tests, two per market, 4 pass after correcting for the number of tests.

![Spike hours per 1,000 hours by market and by year, seven markets](docs/figures/markets_spike_rate_seven.png)

EIA's files are missing between 3.3% and 6.2% of location-hours in the five markets taken from them, and nothing is filled in for this window. EIA's copy holds the prices each operator published first. Checked against the operators' own files, its New York day-ahead prices match to the cent in 100.00% of hours and its real-time prices in 99.77%. In 27 hours on 25 days, EIA's copy of MISO's real-time prices repeats the hour before at every hub. Those hours are 0.07% of MISO's and are left as EIA published them, because MISO's terms rule out reading its own archive to replace them.

## Findings: a forecasting model against the day-ahead price

The last question was whether a model built from public data could forecast the real-time price better than the day-ahead price already does. A gradient-boosted model forecast the gap between the two for every hour at every hub and zone. Each forecast used only data published before that market stopped taking day-ahead bids, and the model was refit every 3 months on past days only. The test it had to pass and every trading rule were written in [docs/plan.md](docs/plan.md) before a model was fit.

### The model made the forecast worse in every market

*Main window: four markets, January 2022 to November 2026.*

Adding the model's forecast of the gap to the day-ahead price raised the average error in all 4 markets, by 6.9% to 48.5%, over 1,243,310 location-hours. The increase is more than chance would explain in 3 of them. CAISO is the exception, with a p-value of 0.093. Counted by market and calendar quarter, the model's error was the higher one in 57 of 80. The rule written in advance for saying the model adds something was met in none of the 4 markets.

The model also gave a probability that the real-time price would land above the day-ahead price. That call scored below a plain rate from the prior year in every market, with Brier skill between -1.5% and -1.1%.

Some of it held up. The model's ranges for the gap scored better than ranges taken from the prior year in all 4 markets, though they were too narrow. The band meant to hold nine outcomes in ten held 82.3% to 84.9% of them.

![Change in forecast error and skill at calling direction, four markets](docs/figures/model_vs_day_ahead.png)

### The preregistered test in seven markets gave the same answer

*Second window: seven markets, January 2022 to June 22, 2025, and to December 31, 2025 in NYISO and ERCOT. PJM, MISO and ISO-NE data ends June 22, 2025.*

This is the test as the plan first set it, scored on 2,398,592 location-hours. The model raised the average error in all 7 markets, by 9.6% to 49.7%, and by more than chance in 6. Its direction calls scored below the base rate in all of them, with Brier skill between -7.6% and -1.1%. Counted by market and calendar quarter, its error was the higher one in 89 of 102.

NYISO's and ERCOT's prices through 2025 are the same in both windows, so their forecasts for those years had to match. 1,227,240 of 1,227,240 did.

![Change in forecast error and skill at calling direction, seven markets](docs/figures/model_vs_day_ahead_seven.png)

### A second model with load and weather, labeled exploratory

*NYISO, ERCOT, SPP and CAISO are scored to November 2026. PJM, MISO and ISO-NE data ends June 22, 2025.*

Outside New York, the preregistered model saw only prices and the calendar. A second model adds 16 inputs in every market: the region's hourly demand and the operator's day-ahead demand forecast, both from EIA's hourly grid monitor, and forecast temperature at 3 cities per market from Open-Meteo's archive of past forecasts. Every input passes the same check on when it became public. This model was added after the first one's results were known. Its inputs and settings were fixed before it was scored, and it was run once.

It still lost. Its error is above the day-ahead price's in all 7 markets, by 8.6% to 88.0%, and by more than chance in each. Against the preregistered model its error is lower in 2 of the 7 markets and lower by more than chance in 1, MISO. It is higher by more than chance in 3: ERCOT, PJM and SPP. The preregistered result is unchanged.

### Trading on the forecast lost money, as its scores predicted

*Seven markets, January 1, 2022 to December 31, 2025. PJM, MISO and ISO-NE data ends June 22, 2025.*

A paper trading test bet on the preregistered model's forecasts, with every rule fixed before a forecast existed. It entered when the predicted gap cleared a $1.00 cost by $2.00 per megawatt-hour, sized each trade at 0.25 of the Kelly fraction under fixed caps, and started with $100,000. Its profit after costs was -$684,575. The model's forecast had no edge over the day-ahead price in any of the seven markets, so a rule that bets on it had nothing to collect.

The size of the loss comes from the sizing. The caps allowed 8,400 megawatt-hours a day on a $100,000 bankroll. The rule was up $1,867,816 on August 12, 2023 and had lost that and its starting money by August 27, 2023. The plan's check was to deal the same signals to random days and rerun the rules 1,000 times. The real run finished below 995 of them.

Two more runs were added after that result, and both are logged as added after.

- **A flat one megawatt-hour per trade.** Over 800,437 trades the total was -$827,409, which is -$1.03 per megawatt-hour.
- **A fixed share of the bankroll.** Each day's trades put 1% of the current bankroll at risk, the day's exposure is capped at 100% of the bankroll, and trading stops if the bankroll reaches zero. Signals and costs are the same. This run finished up $83,852. One day made $67,913 of that, every day outside its ten best together came to -$116,514, and its average daily profit cannot be told apart from zero, with a p-value of 0.40. With each market's signals dealt to random days, 22 of 1,000 runs did at least as well. One winning rule out of three, tried after the first had failed, is not evidence that the forecasts can be traded. The planned run is the test, and it lost.

![Bankroll of the planned trading rule and of the second run](docs/figures/paper_trading.png)

## The daily update

*Four markets, every day from December 1, 2026. PJM, MISO and ISO-NE data ends June 22, 2025, so they are not updated.*

A scheduled job runs once a day on GitHub. It is set for 15:30 UTC and usually starts some hours later. For NYISO, ERCOT, SPP and CAISO it downloads the newest day-ahead and real-time prices from the operator's own files, works out what was behind the highest hour, makes the model's forecast for the day in progress, and rebuilds the [Yesterday on the grid](https://alexanderallen7.github.io/power-price-forensics/yesterday.html) page. For each market that page shows the latest complete day: the average price, the highest hour, and the model's forecast next to what happened. It also says why the highest hour spiked, as far as public data can show.

The page also keeps a running tally of the model against the day-ahead price, starting the day after the main window ends. Those are days the study never saw. The tally changes every day, so its numbers are on the site and in [RESULTS.md](RESULTS.md) under names starting with `live`, and none of them are quoted here.

Five checks were run on the daily files and the daily code:

- **Same prices.** On the days both sources cover, the operators' daily files were compared with the study's copy hour by hour, 40,990 location-hours in all. Day-ahead prices matched within a cent in every hour except 12 location-hours in ERCOT. Real-time prices matched in every hour in NYISO, and in 99.87%, 99.81% and 98.74% of hours in ERCOT, SPP and CAISO. CAISO's 20 differing hours fall on 4 days in June 2025, all in hours that CAISO's own records list as corrected or filled in. 9 are in the three hours of June 3 that CAISO says it corrected. The other 11 are in hours it lists as price fills, with no reason given.
- **Same model.** The daily job reuses the study's code for inputs and fitting. Replayed on the main window's prices for its last block, it reproduced 42,485 of 42,485 stored forecasts exactly.
- **Nothing from the day itself.** For five days in each market, the stored forecasts were made again from a store with every real-time price from the forecast day on removed. 3,480 of 3,480 came out identical.
- **Same answers on causes.** Run on the spike days of 2026, the daily code predicted the same congestion charge as the study's own fit, to the cent, on all 42 New York days, all 34 SPP days, all 9 California days and all 33 Texas days that could be compared. A line can't always be named. On the New York days that needed one the page would have named it on 24 of 42, in SPP on 24 of 36, in California on 2 of 9 and in Texas on 6 of 33. The split of Texas's price that the job makes was also set against ERCOT's settled prices for December 23 to December 26, 2026, and 99.0% of 1,235 location-hours were within two cents.
- **Days NYISO's hourly file lacks.** NYISO's archive of hourly real-time prices is missing 19 days of July 2026, among them days with hourly prices up to $2,200.95. They are built from NYISO's 5-minute archive, each row weighted by the time since the row before it. On the 73 days of June to August 2026 that both archives hold, that rule was within a cent of NYISO's own hourly price in 100.00% of 19,272 zone-hours. A plain mean of the regular intervals matched in 92.1%.

A forecast is stored with the time it was made and is never overwritten. Forecasts for days before the store was built were made in one pass, and the page counts them apart from forecasts committed before their own day was over.

## Findings: two winter storms

![Winter Storm Uri in ERCOT, hour by hour](docs/figures/uri_replay.gif)

### Uri, Texas, February 2021

From February 10, 2021 to February 20, 2021, the real-time price at ERCOT's North Hub averaged $3,868.48 per megawatt-hour. Its median over the month before was $18.51. The price held at or above $8,900 for 82.8 hours without a break, from February 15 at 10:15 p.m. to February 19 at 9:00 a.m. The last 33 of those came after ERCOT had called off its last order to cut customers, which [ERCOT's market monitor](https://www.potomaceconomics.com/wp-content/uploads/2022/05/2021-State-of-the-Market-Report.pdf#page=11) puts just before midnight on February 17.

Load peaked at 69,692 megawatts on February 14 at 7:00 p.m. The largest fall from one hour to the next, 9,927 megawatts, came on February 15 at 2:00 a.m. The load series is what was served. ERCOT ordered rolling blackouts to keep the grid from collapsing, according to the [joint FERC and NERC report](https://www.ferc.gov/news-events/news/final-report-february-2021-freeze-underscores-winterization-recommendations).

The day-ahead market priced most of it. In 87% of North Hub's real-time spike hours, the day-ahead price for that hour was at spike level too.

![North Hub price and ERCOT load during Winter Storm Uri](docs/figures/uri_price_and_load.png)

### Elliott, PJM and New York, December 2022

*PJM data ends June 22, 2025, well after this storm.*

All 33 PJM locations reached spike level within 100 minutes of each other on the morning of December 23. New York was staggered. Long Island reached spike level on December 22 at 10:55 a.m. and the West zone on December 23 at 12:35 p.m.

The day-ahead price ran a day behind. At PJM's Western Hub it averaged $120 for December 23 and the real-time price averaged $774. For December 24 the two were $191 and $1,151. For December 25 the day-ahead price had climbed to $361 and real-time had fallen back to $126. The day-ahead price was at spike level in 51% of Western Hub's real-time spike hours, against 87% at North Hub during Uri.

![Day-ahead and real-time price by day during Winter Storm Elliott](docs/figures/elliott_day_ahead_by_day.png)

The site replays both storms hour by hour, with every location on a map. What failed and why comes from the joint FERC and NERC reports on [Uri](https://www.ferc.gov/news-events/news/final-report-february-2021-freeze-underscores-winterization-recommendations) and [Elliott](https://www.ferc.gov/news-events/news/ferc-nerc-release-final-report-lessons-winter-storm-elliott). The site's page on why prices spiked takes apart New York's hours of Elliott, and the hours of Uri in Texas and SPP.

## Findings: New York in detail

Everything below covers New York's 11 load zones from 2021 through 2025. A spike is a 5-minute real-time price at or above the larger of $200 and 3 times the zone's median price over the prior 30 days. That rule was written in [docs/plan.md](docs/plan.md) before the data was examined.

### Spikes are short, rare and bunched together

The spike rule was met in 1.16% of zone-intervals, 66,949 out of 5,782,040. Joined into events, the median spike lasts 10 minutes, and 49% of events are a single 5-minute interval.

The year 2022 alone had 48% of the spike intervals, and it ended with Winter Storm Elliott. Across the five years, winter months held 50% of the spikes, and 48% came between 4 p.m. and 9 p.m.

![Spike intervals by month and hour of day](docs/figures/spikes_by_month_and_hour.png)

### Long Island spikes most often, and its spikes are local

Long Island had 203 spike hours a year. Genesee, the quietest zone, had 63.

![Spike hours per year by zone](docs/figures/spike_hours_by_zone.png)

The two ends of the state spike for different reasons. In the five upstate zones, 88% of spikes were statewide: the energy price that every zone shares was itself at spike level. On Long Island, 71% were local congestion. The statewide price was ordinary and a full transmission line pushed the local price up. In 47% of Long Island's spike intervals no other zone was in spike.

The highest price in the five years was $7,337.77 on Long Island on June 24, 2025. Congestion made up $5,147.04 of it.

![Share of each zone's spikes by type](docs/figures/spike_type_by_zone.png)

### New York's day-ahead market is right on average

Over 482,064 zone-hours, the mean gap between the day-ahead and real-time price was -$0.04. The average gap can be told apart from zero in 0 of the 11 zones. Of 264 zone-and-hour cells, 2 pass after correcting for the number of tests.

Hour by hour it is a different picture. The typical miss is $13.60, which is 29% of the average price. The day-ahead price was above real-time in 59% of hours, by a median of $1.71. That small premium is given back in spike hours, where the average gap was -$220.17. Spike hours are 1.05% of all hours and they cancel 102% of the premium collected in the rest.

![Running total of the gap between day-ahead and real-time prices](docs/figures/premium_given_back.png)

### The day-ahead market flags tight hours but seldom prices a full spike

In 77% of real-time spike hours, the day-ahead price was above its own 90th percentile for the prior 30 days. That is true of 13% of hours in general, so the market usually knew the hour was tight. It reached spike level in only 26% of them. The median day-ahead price in a spike hour was $152 and the median real-time price was $285.

The warning also ran the other way. When the day-ahead price itself reached spike level, real-time followed 46% of the time.

Part of this is built into the question. A spike hour is picked after the fact, and the day-ahead price is set before anyone knows which tight hours will turn into spikes. A price that is right on average will sit below real-time in the hours that do spike and above it in the tight hours that do not.

![Day-ahead against real-time price in spike hours](docs/figures/day_ahead_vs_real_time.png)

### Spikes go with high load, extreme temperatures and evening hours

In the top hundredth of a zone's load hours, 35.76% had a spike. That is 27.4 times the rate in the bottom half. Hours below 20°F spiked 9.3 times as often as mild hours, and hours at 85°F or above spiked 10.8 times as often. The hours from 4 p.m. to 9 p.m. spiked 6.6 times as often as the hours after midnight.

These are associations in five years of data. Cold days are also high-load days with expensive gas, and the counts above do not separate them. The site has a regression that holds the factors together.

![Share of zone-hours with a spike under different conditions](docs/figures/spike_rate_by_condition.png)

## Methods

- **New York data.** NYISO's public CSV archives, which need no account: 5-minute real-time zonal prices, hourly day-ahead prices, NYISO's hourly real-time prices, hourly load, the day-ahead load forecast and the 5-minute fuel mix. Temperature comes from the ERA5 reanalysis through Open-Meteo, at each zone's largest city. That is 17.1 million rows from 432 source files. Each file is cached with a checksum and never downloaded twice.
- **Data for the other markets.** ERCOT's settlement point price files, its hourly load archive, and its yearly files of system prices, price adders and reserve prices. For PJM, MISO, SPP, CAISO and ISO-NE, the files EIA republished on its Wholesale Electricity Market Portal and stopped updating on June 22, 2025. SPP and CAISO continue after that day from their own files, which also fill hours EIA's copy lacks. SPP reprices some intervals after the fact, and those values, from SPP's own portal, replace EIA's: 4,348 real-time prices replaced and 1,168 added. None of these sources needs an account. ERCOT's archive does, a free one, and only Texas's line costs, dispatch-run prices, plant outages and wind and solar come from it.
- **Time.** Every timestamp is stored as the UTC start of its interval. The 23-hour and 25-hour days at the clock changes are kept as they are. Each market's days and hours follow its own clock.
- **Market numbers.** A market's number is the plain average across its hubs and zones, and one reference location per market is reported next to it. Missing hours are never estimated.
- **Price parts.** NYISO publishes a price as energy plus losses minus congestion. This project stores congestion with the sign flipped so the three parts add up to the price, and a test checks that they do.
- **Spike types.** A spike is system-wide when the energy part alone is at the zone's spike level. It is local congestion when energy plus losses is below that level. Anything else is counted as tipped over by losses.
- **Why prices spiked.** Spike hours at one location join into one event when at most one hour lies between them, and an event's size is the price above its usual level, added up over those hours. A location's congestion charge is a sum over the lines at their limit, each one's cost times a weight. The weights are estimated by ridge regression, one location and one day at a time, on the 45 days on either side with the day hidden, in 5-minute intervals in New York and California, in dispatch runs of about five minutes in Texas and in hours in SPP. The one setting was picked on 2021 alone. A line's range comes from drawing the days again 1,000 times. A line is named when the fit's R-squared at the location is at least 0.5, the lines add up to within 20% of the charge, the top line carries at least a third of it with a range clear of zero, and at least half of the intervals could be used. Texas's settled prices are split with ERCOT's system price and the amounts it adds to every price. Its lines are fit on the prices of each dispatch run, less the system price of that run.
- **Tests of the average gap.** Daily average gaps, Newey-West standard errors with 7 lags, and Benjamini-Hochberg control of the false discovery rate at 5% across the New York zone-and-hour cells and across each window's market tests.
- **Forecasts.** LightGBM models for the gap between real-time and day-ahead: its average, 7 quantiles and the probability of three events. Every input is stored with the time it became public, and the code refuses any input from at or after a market's day-ahead bidding deadline. Models are refit every 3 months on days up to 2 days before the quarter they forecast. In the preregistered model, New York also sees load, the load forecast and temperature, and the other markets see prices and the calendar. The exploratory model adds demand, the demand forecast and forecast temperature in every market.
- **Scoring.** Average absolute error against the day-ahead price with a Diebold-Mariano test, Brier score and log loss against rates from the trailing 365 days, and pinball loss against trailing quantiles. Skill intervals resample whole days.
- **Trading test.** Entry threshold, cost, Kelly fraction, caps, bankroll and stop were fixed in the plan. The shuffle test keeps each location's signals in whole days and deals them to random days, 1,000 times with a fixed seed. Three days of the result were recomputed by hand outside the trading code.
- **Data quality.** Missing intervals, duplicates, clock-change days and extreme prices are counted and logged with what was done about each. Nothing was smoothed or clipped, and no price was estimated. The logs are on the site's New York and seven-market pages.
- **Daily update.** Hourly prices for four markets are kept in `live/` as one small file per market and day. The job fetches every day since the last complete one, so a missed run is made up by the next. The one built series is New York's hourly real-time price on days NYISO's hourly archive lacks, computed from its 5-minute prices. The live numbers have their own registry, and the job stops before publishing if the tally ever shows the model cutting the day-ahead error by more than 10% over a month or more.
- **Changes after the plan.** The plan's amendment log lists all 95 changes and whether each was made before or after seeing results. 66 were made after. Among them are the four-market window, the exploratory model, the second and flat-size trading runs, New York's second count of local and market-wide spikes, and the checks on the daily update. The site's methods page describes each one.
- **Numbers.** The analysis code writes every number in this README and on the site to a registry, and [RESULTS.md](RESULTS.md) lists each one with the function that produced it. The README and site builds fail if a page shows a number that is not in the registry.

## Limitations

- **PJM, MISO and ISO-NE data ends June 22, 2025.** EIA stopped updating its copy that day, and those operators' terms do not allow this project to read and republish their own files. The gaps in EIA's files for those markets stay open for the same reason.
- **Two windows, two sets of markets.** The main window has four markets and the second has seven. A number from one should not be set against a number from the other without checking the dates.
- **The main window came after the first results.** So did the exploratory model. The plan's amendment log marks both.
- **Five markets use first-published prices before June 22, 2025.** Operators correct some prices later and EIA's copy does not have the corrections, apart from SPP's repriced intervals.
- **CAISO has holes.** Its archive no longer serves some older days, and those hours are missing from both windows.
- **Hubs and zones only.** A zone's price averages many locations, so congestion at a single town or plant can be missed here.
- **Markets have different numbers of locations.** PJM has 33 locations and SPP has 2. Each market's number weights its locations equally.
- **Two storms are two events.** The storm pages describe them and do not generalize from them.
- **One unusual year carries a lot of weight.** 2022 holds 48% of New York's spike intervals, and results that pool the years lean on it.
- **What comes with a spike is an association.** The counts by load, temperature and hour do not isolate a cause.
- **Dollars by line are an estimate of how a price was built.** They do not say why a line was full or why reserves were short, and nothing here says a company did anything wrong.
- **Some big spikes stay unexplained.** That is 12 of New York's 50, 7 of SPP's, 13 of California's and 9 of Texas's, where the evidence fell short of the conditions for naming a line.
- **Limits on trade at California's borders get no dollars.** California ISO puts their cost into the price at the border, so this study lists them and can't say what they added at a hub.
- **Fuel prices are not checked.** When expensive gas raises every price, a spike reads as market-wide and the reason has to come from the monitor.
- **Temperature is coarse.** One city per zone, from a weather model's reanalysis instead of station readings.
- **Load forecast error needed an adjustment made after seeing results.** NYISO's published actual load runs 2.3% above its day-ahead forecast in the typical hour, so forecast error is measured against that usual gap. The change is logged in the plan as made after the fact, and the as-published version is reported next to it on the site.
- **Two models, each run once.** Neither result says what a different model could do. Outage schedules, transmission limits and fuel prices are in neither.
- **The trading test is on paper.** A flat cost per megawatt-hour stands in for each market's fees and collateral rules, and a trade is assumed not to move the price. The planned rule's caps were too loose for its bankroll, and it was left as written.
- **Every trading run but the planned one came after the results.** The plan's amendment log marks each one, and none of them can confirm anything.
- **The daily tally is not a test.** It describes one model's record on the days since the study, with no significance test attached.
- **The daily page depends on four public websites.** When an operator changes a file layout, that market keeps its last day, or shows its price without an explanation, until the parser is fixed. A price an operator corrects after the job has fetched it stays as first fetched.
- **Maps draw zones and hubs as points.** No clean public file of NYISO zone boundaries was found, and a hub is a set of nodes with no single address.

## Run it yourself

Python 3.11 or newer.

```
python -m venv .venv
.venv\Scripts\activate          # macOS and Linux: source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest
python -m ppf all
```

Texas's line costs are the one part that needs an account. ERCOT's archive of old reports is open to anyone in the U.S. who signs up, at no cost:

1. Sign up at [ERCOT's API Explorer](https://apiexplorer.ercot.com/), open Products, then Public API, type any name for the subscription and press Subscribe.
2. Open Profile, find the subscription and press Show next to its primary key.
3. Make a file called `.env` in this folder with three lines: `ERCOT_USERNAME=`, `ERCOT_PASSWORD=` and `ERCOT_SUBSCRIPTION_KEY=`, each followed by its value. Git ignores that file.
4. Run `python -m ppf archive` to check that it works.

ERCOT allows three downloads of the same report in twelve months, so keep the files it fetches. Without the account, every step before `lines` in the table below still runs.

`python -m ppf all` downloads the source files into `data/` (cached after the first run), rebuilds the analysis, and rewrites RESULTS.md, the figures, the site and this README. It leaves the live store alone, which `phase4` builds. Fitting the models is the slow part, several hours on a desktop the first time, and later runs skip any market whose stored forecasts are current. The steps can be run one at a time:

| Command | What it does |
|---|---|
| `python -m ppf ingest` | Download and parse the source data |
| `python -m ppf phase1` | The New York study and every output, in order |
| `python -m ppf phase2` | The seven-market comparison, the two storm case studies and every output, in order |
| `python -m ppf phase3` | The forecasting model, its scores, the paper trading test and every output, in order |
| `python -m ppf phase4` | Build the live store, check it against the study's copy, run the daily job once and write every output, in order |
| `python -m ppf phase5` | The four-market window, the exploratory model, their scores and every output, in order |
| `python -m ppf phase6` | Why prices spiked: line costs, their fit, the biggest events, the monitors' reports and every output, in order |
| `python -m ppf refresh` | What the scheduled job runs: the daily job, then RESULTS.md and the site |
| `python -m ppf panel` | Build the New York analysis tables and the data quality log |
| `python -m ppf nyiso` | Run the New York study and register its numbers |
| `python -m ppf markets` | Build the seven-market hourly table and its data quality log |
| `python -m ppf compare` | Run the seven-market comparison and register its numbers |
| `python -m ppf cases` | Run the Uri and Elliott case studies and register their numbers |
| `python -m ppf model` | Fit the walk-forward models and store their forecasts |
| `python -m ppf benchmark` | Score the forecasts against the day-ahead price and register the numbers |
| `python -m ppf backtest` | Run the paper trading test, its second run and the shuffle checks, and register the numbers |
| `python -m ppf inputs` | Download demand, demand forecasts and temperature forecasts for the exploratory model |
| `python -m ppf window` | Build the four-market table through the last complete month, rerun the comparison on it and register the numbers |
| `python -m ppf fit` | Fit the models for the four-market window and the exploratory models |
| `python -m ppf score` | Score every model in both windows and register the numbers |
| `python -m ppf lines` | Download and parse line costs, outages, reserve prices, flows and operators' logs. Needs the ERCOT account for Texas |
| `python -m ppf linefit` | Fit how each line's cost moves each location's price, day by day |
| `python -m ppf explain` | Explain the biggest price events and compare them with the monitors' reports |
| `python -m ppf causes` | Register the numbers on causes and write the words that go with them |
| `python -m ppf livebuild` | Build the live store: the study's prices, then every day since from the operators' files, with forecasts |
| `python -m ppf livecheck` | Compare the operators' files with the study's copy, replay the study's last forecasts through the daily code, and register the numbers |
| `python -m ppf brief --week 2026-12-28` | Write a one-page fact sheet for a week to `notes/facts`: its three biggest events and what can be said about them |
| `python -m ppf linestore` | Build what the daily explanations read: SPP's, California's and Texas's line costs since June 2026, Texas's price parts since November 2026, and the Texas days saved with `collect` |
| `python -m ppf collect` | Save ERCOT's reports on each dispatch run before its public page drops them |
| `python -m ppf archive` | Sign in to ERCOT's archive with a free account's details from `.env` and print how far back its line files go |
| `python -m ppf daily` | Fetch the newest days, explain each day's highest hour, store the day's forecast and compute the Yesterday page's numbers |
| `python -m ppf facts` | Count rows, sources, tests and plan changes for the "How it's built" numbers |
| `python -m ppf results` | Write RESULTS.md from the registry |
| `python -m ppf sitedata` | Write the small JSON files the site draws from |
| `python -m ppf figures` | Draw the static figures in `docs/figures/` and the site's preview image and icons |
| `python -m ppf site` | Build the site into `_site/` and check its numbers |
| `python -m ppf readme` | Write this README from `docs/README.template.md` |
| `python -m ppf serve` | Serve `_site/` on your own machine for a look |

The figures and the site are drawn from the JSON in `site/data/`, which is committed, so `figures`, `site` and `readme` work without downloading anything.

## What is where

| Path | Contents |
|---|---|
| `docs/plan.md` | Every question, threshold and trading rule, written before the analysis, and the log of changes since |
| `docs/primer.md` | Power markets in one page |
| `RESULTS.md` | Every number cited here and on the site, with its source function |
| `docs/figures/` | The charts on this page and the Uri replay |
| `monitors/` | What each market's official monitor wrote about its price events, with a link and a page for each, and the rules for reading the reports |
| `src/ppf/` | Ingest, cleaning, spike rule, price parts, spreads, the New York study, the market comparisons, the storm studies, the study of why prices spiked, the forecasting models, their scoring, the paper trading test, site build |
| `site/` | Page templates, chart scripts and the pre-aggregated data |
| `live/` | The daily update's store: hourly prices and stored forecasts for four markets, line costs for SPP, California and Texas, and ERCOT's dispatch runs and price parts |
| `results/` | The two number registries, the study's and the daily update's, and the printed lists of the numbers on causes |
| `.github/workflows/` | The test run and site build on every push, and the scheduled daily refresh |
| `tests/` | The test suite |

## Sources

Each source's terms of use were read before its files were used. This table is the short version, and the site's methods page links each set of terms.

| Source | What comes from it | What its terms say |
|---|---|---|
| NYISO | Its own price, load, load forecast and fuel mix files, for every date, and its line cost, outage, reserve price, flow and log files. | Says nothing on reusing its data files. It grants no license and names no restriction on data. |
| ERCOT | Its own settlement point price and load files, for every date. Its yearly files of system prices, price adders and reserve prices. Line costs, prices by dispatch run, wind and solar with their forecasts, and plants out: since 2021 from the archive behind its free account, and from its open page for the newest days. | Public data may be used, reproduced and redistributed in compilations, charts and analyses. The archive's own terms, read on December 29, 2026, allow three downloads of a report in twelve months. |
| SPP | Its own price files after June 22, 2025, repriced intervals, and hours EIA's copy lacks before then. Its line cost, reserve price, forecast, outage and flow files, and its market monitor's reports. | Copying and distribution are allowed with a citation, for non-commercial use. |
| CAISO | Its own price files after June 22, 2025, and hours EIA's copy lacks before then. Its line cost, reserve, demand, wind and solar, tie flow and plant outage files, its emergency notices, and its market monitor's reports. | Material may be used if CAISO is credited and its notices are kept. |
| EIA | PJM, MISO, SPP, CAISO and ISO-NE prices to June 22, 2025, and hourly demand, demand forecasts and power traded between grids. | Public domain. It asks for a source line with a date. |
| Open-Meteo | Temperature: ERA5 history and archived GFS forecasts. | Data is under CC BY 4.0. The free service is for non-commercial use. |
| Potomac Economics | Facts from its reports as the market monitor of New York and of Texas, each with a link and a page. None is copied. | No terms page was found. Its site carries a copyright line. |
| PJM | Not read. PJM's prices come from EIA's copy and end June 22, 2025. | Data Miner data may not be redistributed by non-members. |
| MISO | Not read. MISO's prices come from EIA's copy and end June 22, 2025. | Bars reproducing, distributing or making derivative works of site content, and bars scripted access. |
| ISO-NE | Not read. ISO-NE's prices come from EIA's copy and end June 22, 2025. | Says duplication or non-personal use of its content may violate copyright. It grants no permission. |

State outlines: U.S. Census Bureau, through us-atlas. Charts on the site use D3.
