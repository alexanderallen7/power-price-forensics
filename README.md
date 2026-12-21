# Power Price Forensics

Day-ahead power prices in New York are right on average and miss most spikes. From 2021 through 2025 the day-ahead price averaged $47.66 per megawatt-hour and the real-time price averaged $47.70. In 74% of the hours when the real-time price spiked, the day-ahead price for that hour was below spike level.

![The highest 5-minute price in any New York zone, each day, 2021 to 2025](docs/figures/hero.png)

**Live site:** [power-price-forensics on GitHub Pages](https://alexanderallen7.github.io/power-price-forensics/)

This project studies U.S. wholesale electricity prices using free public data. It asks where and why prices spike, how well the day-ahead market predicts the real-time price, and whether a forecasting model can do better than the day-ahead price.

The New York study is finished and is what this page reports. The other six U.S. markets, the Winter Storm Uri and Elliott case studies, the forecasting model and the trading test are specified in [docs/plan.md](docs/plan.md) and are not built yet.

If power markets are new to you, [docs/primer.md](docs/primer.md) explains the terms in one page.

## Findings

Everything below covers New York's 11 load zones from 2021 through 2025. A spike is a 5-minute real-time price at or above the larger of $200 and 3 times the zone's median price over the prior 30 days. That rule was written in [docs/plan.md](docs/plan.md) before the data was examined.

### Spikes are short, rare and bunched together

The spike rule was met in 1.16% of zone-intervals, 66,949 out of 5,782,040. Joined into events, the median spike lasts 10 minutes, and 49% of events are a single 5-minute interval.

The year 2022 alone had 48% of the spike intervals. Natural gas prices were high that year, and it ended with Winter Storm Elliott. Across the five years, winter months held 50% of the spikes, and 48% came between 4 p.m. and 9 p.m.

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

- **Data.** NYISO's public CSV archives, which need no account: 5-minute real-time zonal prices, hourly day-ahead prices, NYISO's hourly real-time prices, hourly load, the day-ahead load forecast and the 5-minute fuel mix. Temperature comes from the ERA5 reanalysis through Open-Meteo, at each zone's largest city. That is 17.1 million rows from 432 source files. Each file is cached with a checksum and never downloaded twice.
- **Time.** Every timestamp is stored as the UTC start of its interval. The 23-hour and 25-hour days at the clock changes are kept as they are.
- **Price parts.** NYISO publishes a price as energy plus losses minus congestion. This project stores congestion with the sign flipped so the three parts add up to the price, and a test checks that they do.
- **Spike types.** A spike is system-wide when the energy part alone is at the zone's spike level. It is local congestion when energy plus losses is below that level. Anything else is counted as tipped over by losses.
- **Convergence tests.** Daily average gaps, Newey-West standard errors with 7 lags, and Benjamini-Hochberg control of the false discovery rate at 5% across the zone-and-hour cells.
- **Data quality.** Missing intervals, duplicates, clock-change days and extreme prices are counted and logged with what was done about each. Nothing was filled in, smoothed or clipped. The log is on the site's New York page.
- **Numbers.** The analysis code writes every number in this README and on the site to a registry, and [RESULTS.md](RESULTS.md) lists each one with the function that produced it. The README and site builds fail if a page shows a number that is not in the registry.

## Limitations

- **One market so far.** These results are for New York. The other six markets are not built.
- **Zones, not nodes.** A zone's price averages many locations, so congestion inside a zone does not show up here.
- **One unusual year carries a lot of weight.** 2022 holds 48% of the spike intervals, and results that pool the five years lean on it.
- **Associations only.** Nothing here isolates a cause.
- **Temperature is coarse.** One city per zone, from a weather model's reanalysis instead of station readings.
- **Load forecast error needed an adjustment made after seeing results.** NYISO's published actual load runs 2.3% above its day-ahead forecast in the typical hour, so forecast error is measured against that usual gap. The change is logged in the plan as made after the fact, and the as-published version is reported next to it on the site.
- **No trading result.** The gaps between day-ahead and real-time are averages before any cost. The trading test belongs to a later phase and its rules are already fixed in the plan.
- **The map draws zones as points.** No clean public file of NYISO zone boundaries was found.

## Run it yourself

Python 3.11 or newer.

```
python -m venv .venv
.venv\Scripts\activate          # macOS and Linux: source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest
python -m ppf all
```

`python -m ppf all` downloads the source files into `data/` (cached after the first run), rebuilds the analysis, and rewrites RESULTS.md, the figures, the site and this README. The steps can be run one at a time:

| Command | What it does |
|---|---|
| `python -m ppf ingest` | Download and parse the source data |
| `python -m ppf phase1` | The New York study and every output, in order |
| `python -m ppf phase2` | The seven-market comparison, the two storm case studies and every output, in order |
| `python -m ppf panel` | Build the New York analysis tables and the data quality log |
| `python -m ppf nyiso` | Run the New York study and register its numbers |
| `python -m ppf markets` | Build the seven-market hourly table and its data quality log |
| `python -m ppf compare` | Run the seven-market comparison and register its numbers |
| `python -m ppf cases` | Run the Uri and Elliott case studies and register their numbers |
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
| `src/ppf/` | Ingest, cleaning, spike rule, price parts, spreads, the study, site build |
| `site/` | Page templates, chart scripts and the pre-aggregated data |
| `tests/` | The test suite |

## Sources

Prices, load, forecasts and fuel mix: New York Independent System Operator, public market data. Temperature: [Open-Meteo](https://open-meteo.com/) historical weather API, ERA5 reanalysis, licensed CC BY 4.0. State outlines: U.S. Census Bureau, through us-atlas. Charts on the site use D3.
