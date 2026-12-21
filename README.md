# Power Price Forensics

Day-ahead power prices are right on average and miss the worst hours. Across 7 U.S. wholesale markets from 2021 to mid-2025, the average gap between the day-ahead price and the real-time price can be told apart from zero in 2 of them. In New York, the day-ahead price was below spike level in 74% of the hours when the real-time price spiked. A forecasting model built from public data did not improve on the day-ahead price in any of the seven markets, and a paper trading rule built on it lost its whole bankroll.

![The highest 5-minute price in any New York zone, each day, 2021 to 2025](docs/figures/hero.png)

**Live site:** [power-price-forensics on GitHub Pages](https://alexanderallen7.github.io/power-price-forensics/)

This project studies U.S. wholesale electricity prices using free public data. It asks where and why prices spike, how well the day-ahead market predicts the real-time price, and whether a forecasting model can do better than the day-ahead price.

The New York study, the seven-market comparison, the replays of Winter Storm Uri and Winter Storm Elliott, the forecasting model and the paper trading test are finished, and this page reports them. The daily update is specified in [docs/plan.md](docs/plan.md) and is not built yet.

If power markets are new to you, [docs/primer.md](docs/primer.md) explains the terms in one page.

## Findings: seven markets on one footing

The comparison covers 79 hubs and zones in NYISO, ERCOT, PJM, MISO, SPP, CAISO and ISO-NE, from January 1, 2021 to June 22, 2025. A spike is an hourly real-time price at or above the larger of $200 and 3 times that location's median price over the prior 30 days. The rule is the same in every market and was written in [docs/plan.md](docs/plan.md) before the data was examined.

### Texas prices spike most often, and the Midwest's least

ERCOT's locations averaged 19.0 spike hours per 1,000 hours, about 166 hours a year. MISO's averaged 6.4, about 56 hours a year.

One year carries most of each market's total. 2022 holds 65% of ISO-NE's spike hours, 63% of NYISO's and 61% of CAISO's. In ERCOT, February 2021 alone holds 24%.

![Spike hours per 1,000 hours by market and by year](docs/figures/markets_spike_rate.png)

### Five of the seven markets show no average gap

Day-ahead prices averaged $4.94 above real-time in CAISO and $1.28 above in ISO-NE. Those are the 2 markets where the gap can be told apart from zero. Of 14 tests, two per market, 4 pass after correcting for the number of tests.

SPP has the largest average gap, $8.96 by the daily test, and it cannot be told apart from zero. Nearly all of it is one month. SPP's hourly average is $8.99, and with February 2021 left out it is $2.67.

In the median hour the day-ahead price is above real-time in all seven markets, by $1.67 in NYISO and by as much as $5.33 in SPP. Most hours the day-ahead buyer pays a little extra, and a small number of real-time spikes take it back.

### What the data can and cannot support

NYISO and ERCOT prices come from each operator's own files. The other five markets come from files EIA republished, which are missing between 3.3% and 6.2% of location-hours. Nothing is filled in. Every market number is also computed on the 1,397 days that all seven markets cover, and on those days ERCOT's rate is 16.1 and it still leads.

EIA's copy holds the prices each operator published first. Checked against the operators' own files, EIA's New York day-ahead prices match to the cent in 100.00% of hours and its real-time prices in 99.77%. For ERCOT's hubs the figures are 98.48% and 99.92%.

## Findings: a forecasting model against the day-ahead price

The last question was whether a model built from public data could forecast the real-time price better than the day-ahead price already does. A gradient-boosted model forecast the gap between the two for every hour at the same 79 hubs and zones. Each forecast used only data published before that market stopped taking day-ahead bids. The model was refit every 3 months on past days only and scored on 2,398,592 location-hours from January 2022 on. The test it had to pass and every trading rule were written in [docs/plan.md](docs/plan.md) before a model was fit.

### The model made the forecast worse in every market

Adding the model's forecast of the gap to the day-ahead price raised the average error in all 7 markets, by 9.6% to 49.7%. The increase is more than chance would explain in 6 of them. CAISO is the exception, with a p-value of 0.070. Counted by market and calendar quarter, the model's error was the higher one in 89 of 102.

The model also gave a probability that the real-time price would land above the day-ahead price. That call scored below a plain rate from the prior year in every market, with Brier skill between -7.6% and -1.1%.

Some of it held up. The model's ranges for the gap scored better than ranges taken from the prior year in 6 of the 7 markets, though they were too narrow. The band meant to hold nine outcomes in ten held 77.7% to 84.4% of them. Its probability that real-time would land more than $10 below day-ahead had skill in all 7 markets, and a rate that knows only yesterday's day-ahead price has at least half of that skill in 6 of them. One adjustment with no model in it did lower the error. Moving the day-ahead price by the prior year's median gap helped in all 7 markets, by 1.4% to 5.9%. The last two checks were added after the first scores were in and are logged that way.

![Change in forecast error and skill at calling direction, by market](docs/figures/model_vs_day_ahead.png)

### The paper trading rule lost its whole bankroll

The rule traded the model's forecasts on paper. It entered when the predicted gap cleared a $1.00 cost by $2.00 per megawatt-hour, sized each trade at 0.25 of the Kelly fraction under fixed caps, and started with $100,000 shared across the seven markets. It was up $1,867,816 on August 12, 2023. By August 27, 2023 it had lost that and its starting money, and it finished at -$684,575.

Most of the fall came through ERCOT, where the trades after the peak came to -$2,624,364. The model's forecast of the gap in those trades averaged $218.14 per megawatt-hour and the gap that arrived averaged -$182.60.

The plan's check was to deal the same signals to random days and rerun the rules 1,000 times. The real run finished below 995 of them. 76.1% of the shuffled runs lost the whole bankroll too, so that comparison says more about the sizing rule than about the forecasts. The caps allowed far more megawatt-hours in a day than the bankroll could carry.

A second run at a flat one megawatt-hour per trade was added after that result and is logged as added after. Over 800,437 trades its total was -$827,409. That is -$1.03 per megawatt-hour. The same signals shuffled across days lost less, with a middle run of -$325,648. CAISO and SPP made money at a flat size, $3.45 and $1.28 per megawatt-hour. Selling day-ahead in every hour with no forecast made $3.20 and $1.81 in the same two markets.

![Cumulative profit of the paper trading rule against shuffled signals](docs/figures/paper_trading.png)

## Findings: two winter storms

![Winter Storm Uri in ERCOT, hour by hour](docs/figures/uri_replay.gif)

### Uri, Texas, February 2021

From February 10, 2021 to February 20, 2021, the real-time price at ERCOT's North Hub averaged $3,868.48 per megawatt-hour. Its median over the month before was $18.51. The price held at or above $8,900 for 82.8 hours without a break, from February 15 at 10:15 p.m. to February 19 at 9:00 a.m.

Load peaked at 69,692 megawatts on February 14 at 7:00 p.m. The largest fall from one hour to the next, 9,927 megawatts, came on February 15 at 2:00 a.m. The load series is what was served. ERCOT ordered rolling blackouts to keep the grid from collapsing, according to the [joint FERC and NERC report](https://www.ferc.gov/news-events/news/final-report-february-2021-freeze-underscores-winterization-recommendations).

The day-ahead market priced most of it. In 87% of North Hub's real-time spike hours, the day-ahead price for that hour was at spike level too.

![North Hub price and ERCOT load during Winter Storm Uri](docs/figures/uri_price_and_load.png)

### Elliott, PJM and New York, December 2022

All 33 PJM locations reached spike level within 100 minutes of each other on the morning of December 23. New York was staggered. Long Island reached spike level on December 22 at 10:55 a.m. and the West zone on December 23 at 12:35 p.m.

The day-ahead price ran a day behind. At PJM's Western Hub it averaged $120 for December 23 and the real-time price averaged $774. For December 24 the two were $191 and $1,151. For December 25 the day-ahead price had climbed to $361 and real-time had fallen back to $126. The day-ahead price was at spike level in 51% of Western Hub's real-time spike hours, against 87% at North Hub during Uri.

![Day-ahead and real-time price by day during Winter Storm Elliott](docs/figures/elliott_day_ahead_by_day.png)

The site replays both storms hour by hour, with every location on a map. The reasons behind the prices come from the joint FERC and NERC reports on [Uri](https://www.ferc.gov/news-events/news/final-report-february-2021-freeze-underscores-winterization-recommendations) and [Elliott](https://www.ferc.gov/news-events/news/ferc-nerc-release-final-report-lessons-winter-storm-elliott). The charts only describe what the prices did.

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

### The day-ahead market is right on average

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
- **Data for the other markets.** ERCOT's yearly settlement point price files and hourly load archive. For PJM, MISO, SPP, CAISO and ISO-NE, the files EIA republished on its Wholesale Electricity Market Portal and stopped updating in June 2025. SPP reprices some intervals after the fact, and those values, from SPP's own portal, replace EIA's: 4,348 real-time prices replaced and 1,168 added. None of these sources needs an account.
- **Time.** Every timestamp is stored as the UTC start of its interval. The 23-hour and 25-hour days at the clock changes are kept as they are. Each market's days and hours follow its own clock.
- **Market numbers.** A market's number is the plain average across its hubs and zones, and one reference location per market is reported next to it. Missing hours are never filled.
- **Price parts.** NYISO publishes a price as energy plus losses minus congestion. This project stores congestion with the sign flipped so the three parts add up to the price, and a test checks that they do.
- **Spike types.** A spike is system-wide when the energy part alone is at the zone's spike level. It is local congestion when energy plus losses is below that level. Anything else is counted as tipped over by losses.
- **Tests of the average gap.** Daily average gaps, Newey-West standard errors with 7 lags, and Benjamini-Hochberg control of the false discovery rate at 5% across the New York zone-and-hour cells and across the 14 market tests.
- **Forecasts.** LightGBM models for the gap between real-time and day-ahead: its average, 7 quantiles and the probability of three events. Every input is stored with the time it became public, and the code refuses any input from at or after a market's day-ahead bidding deadline. Models are refit every 3 months on days up to 2 days before the quarter they forecast. New York's model also sees load, the load forecast and temperature. The other six see prices and the calendar.
- **Scoring.** Average absolute error against the day-ahead price with a Diebold-Mariano test, Brier score and log loss against rates from the trailing 365 days, and pinball loss against trailing quantiles. Skill intervals resample whole days.
- **Trading test.** Entry threshold, cost, Kelly fraction, caps, bankroll and stop were fixed in the plan. The shuffle test keeps each location's signals in whole days and deals them to random days, 1,000 times with a fixed seed. Three days of the result were recomputed by hand outside the trading code.
- **Data quality.** Missing intervals, duplicates, clock-change days and extreme prices are counted and logged with what was done about each. Nothing was filled in, smoothed or clipped. The logs are on the site's New York and seven-market pages.
- **Changes after the plan.** The plan's amendment log lists every change and whether it was made before or after seeing results. Four were made after, two of them for the model and the trading test. The site's methods page describes each one.
- **Numbers.** The analysis code writes every number in this README and on the site to a registry, and [RESULTS.md](RESULTS.md) lists each one with the function that produced it. The README and site builds fail if a page shows a number that is not in the registry.

## Limitations

- **The comparison stops on June 22, 2025.** EIA's copy of PJM's prices ends there, and PJM's own data service needs a free account that is not set up yet. The New York study runs through the end of 2025.
- **Five markets use first-published prices.** Operators correct some prices later and EIA's copy does not have the corrections, apart from SPP's repriced intervals.
- **Hubs and zones, not nodes.** A zone's price averages many locations, so congestion inside a zone does not show up here.
- **Markets have different numbers of locations.** PJM has 33 locations and SPP has 2. Each market's number weights its locations equally.
- **Two storms are two events.** The storm pages describe them and do not generalize from them.
- **One unusual year carries a lot of weight.** 2022 holds 48% of the spike intervals, and results that pool the five years lean on it.
- **Associations only.** Nothing here isolates a cause.
- **Temperature is coarse.** One city per zone, from a weather model's reanalysis instead of station readings.
- **Load forecast error needed an adjustment made after seeing results.** NYISO's published actual load runs 2.3% above its day-ahead forecast in the typical hour, so forecast error is measured against that usual gap. The change is logged in the plan as made after the fact, and the as-published version is reported next to it on the site.
- **One model, fixed in advance.** It did not improve on the day-ahead price, and that says nothing about what a different model could do. Six of the seven markets' models see only prices and the calendar. Outage schedules, transmission limits, fuel prices and weather forecasts are in none of them.
- **The trading test is on paper.** A flat cost per megawatt-hour stands in for each market's fees and collateral rules, and a trade is assumed not to move the price. The planned rule's caps were too loose for its bankroll, and it was left as written.
- **The flat-size run came after the results.** So did the comparison with selling every hour and two of the model's descriptive checks. The plan's amendment log marks each one.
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

`python -m ppf all` downloads the source files into `data/` (cached after the first run), rebuilds the analysis, and rewrites RESULTS.md, the figures, the site and this README. Fitting the models is the slow part, more than an hour on a desktop the first time, and later runs skip any market whose stored forecasts are current. The steps can be run one at a time:

| Command | What it does |
|---|---|
| `python -m ppf ingest` | Download and parse the source data |
| `python -m ppf phase1` | The New York study and every output, in order |
| `python -m ppf phase2` | The seven-market comparison, the two storm case studies and every output, in order |
| `python -m ppf phase3` | The forecasting model, its scores, the paper trading test and every output, in order |
| `python -m ppf panel` | Build the New York analysis tables and the data quality log |
| `python -m ppf nyiso` | Run the New York study and register its numbers |
| `python -m ppf markets` | Build the seven-market hourly table and its data quality log |
| `python -m ppf compare` | Run the seven-market comparison and register its numbers |
| `python -m ppf cases` | Run the Uri and Elliott case studies and register their numbers |
| `python -m ppf model` | Fit the walk-forward models and store their forecasts |
| `python -m ppf benchmark` | Score the forecasts against the day-ahead price and register the numbers |
| `python -m ppf backtest` | Run the paper trading test and its shuffle check and register the numbers |
| `python -m ppf results` | Write RESULTS.md from the registry |
| `python -m ppf sitedata` | Write the small JSON files the site draws from |
| `python -m ppf figures` | Draw the static figures in `docs/figures/` |
| `python -m ppf site` | Build the site into `_site/` and check its numbers |
| `python -m ppf readme` | Write this README from `docs/README.template.md` |
| `python -m ppf serve` | Serve `_site/` on your own machine for a look |

The figures and the site are drawn from the JSON in `site/data/`, which is committed, so `figures`, `site` and `readme` work without downloading anything.

## What is where

| Path | Contents |
|---|---|
| `docs/plan.md` | Every question, threshold and trading rule, written before the analysis |
| `docs/primer.md` | Power markets in one page |
| `RESULTS.md` | Every number cited here and on the site, with its source function |
| `docs/figures/` | The charts on this page and the Uri replay |
| `src/ppf/` | Ingest, cleaning, spike rule, price parts, spreads, the New York study, the market comparison, the storm studies, the forecasting model, its scoring, the paper trading test, site build |
| `site/` | Page templates, chart scripts and the pre-aggregated data |
| `tests/` | The test suite |

## Sources

New York prices, load, forecasts and fuel mix: New York Independent System Operator, public market data. Texas prices and load: Electric Reliability Council of Texas, public market data. PJM, MISO, SPP, CAISO and ISO-NE prices and PJM load: U.S. Energy Information Administration, Wholesale Electricity Market Portal. SPP repriced intervals: Southwest Power Pool, public market data. Temperature: [Open-Meteo](https://open-meteo.com/) historical weather API, ERA5 reanalysis, licensed CC BY 4.0. State outlines: U.S. Census Bureau, through us-atlas. Charts on the site use D3.
