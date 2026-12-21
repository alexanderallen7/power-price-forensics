# Power Price Forensics

Day-ahead power prices are right on average and miss the worst hours. Across {{ r('markets.q6.markets') }} U.S. wholesale markets from 2021 to mid-2025, the average gap between the day-ahead price and the real-time price can be told apart from zero in {{ r('markets.q6.markets_with_gap') }} of them. In New York, the day-ahead price was below spike level in {{ r('nyiso.q3.da_miss') }} of the hours when the real-time price spiked. A forecasting model built from public data did not improve on the day-ahead price in any of the seven markets, and a paper trading rule built on it lost its whole bankroll.

![The highest 5-minute price in any New York zone, each day, 2021 to 2025](docs/figures/hero.png)

**Live site:** [power-price-forensics on GitHub Pages]({{ site.url }})

This project studies U.S. wholesale electricity prices using free public data. It asks where and why prices spike, how well the day-ahead market predicts the real-time price, and whether a forecasting model can do better than the day-ahead price.

The New York study, the seven-market comparison, the replays of Winter Storm Uri and Winter Storm Elliott, the forecasting model and the paper trading test are finished, and this page reports them. The daily update is specified in [docs/plan.md](docs/plan.md) and is not built yet.

If power markets are new to you, [docs/primer.md](docs/primer.md) explains the terms in one page.

## Findings: seven markets on one footing

The comparison covers {{ r('markets.data.locations') }} hubs and zones in NYISO, ERCOT, PJM, MISO, SPP, CAISO and ISO-NE, from {{ r('markets.q6.window_start') }} to {{ r('markets.q6.window_end') }}. A spike is an hourly real-time price at or above the larger of {{ r('plan.spike_floor') }} and {{ r('plan.spike_mult') }} times that location's median price over the prior {{ r('plan.baseline_days') }} days. The rule is the same in every market and was written in [docs/plan.md](docs/plan.md) before the data was examined.

### Texas prices spike most often, and the Midwest's least

ERCOT's locations averaged {{ r('markets.q6.ercot.spike_rate') }} spike hours per 1,000 hours, about {{ r('markets.q6.ercot.spike_hours_per_year') }} hours a year. MISO's averaged {{ r('markets.q6.miso.spike_rate') }}, about {{ r('markets.q6.miso.spike_hours_per_year') }} hours a year.

One year carries most of each market's total. 2022 holds {{ r('markets.q6.isone.top_year_share') }} of ISO-NE's spike hours, {{ r('markets.q6.nyiso.top_year_share') }} of NYISO's and {{ r('markets.q6.caiso.top_year_share') }} of CAISO's. In ERCOT, {{ r('markets.q6.ercot.top_month') }} alone holds {{ r('markets.q6.ercot.top_month_share') }}.

![Spike hours per 1,000 hours by market and by year](docs/figures/markets_spike_rate.png)

### Five of the seven markets show no average gap

Day-ahead prices averaged {{ r('markets.q6.caiso.test_all.mean') }} above real-time in CAISO and {{ r('markets.q6.isone.test_all.mean') }} above in ISO-NE. Those are the {{ r('markets.q6.markets_with_gap') }} markets where the gap can be told apart from zero. Of {{ r('markets.q6.tests') }} tests, two per market, {{ r('markets.q6.tests_significant') }} pass after correcting for the number of tests.

SPP has the largest average gap, {{ r('markets.q6.spp.test_all.mean') }} by the daily test, and it cannot be told apart from zero. Nearly all of it is one month. SPP's hourly average is {{ r('markets.q6.spp.spread_mean') }}, and with {{ r('markets.q6.spp.top_month') }} left out it is {{ r('markets.q6.spp.spread_mean_ex_top_month') }}.

In the median hour the day-ahead price is above real-time in all seven markets, by {{ r('markets.q6.nyiso.spread_median') }} in NYISO and by as much as {{ r('markets.q6.spp.spread_median') }} in SPP. Most hours the day-ahead buyer pays a little extra, and a small number of real-time spikes take it back.

### What the data can and cannot support

NYISO and ERCOT prices come from each operator's own files. The other five markets come from files EIA republished, which are missing between {{ r('markets.data.eia_missing_low') }} and {{ r('markets.data.eia_missing_high') }} of location-hours. Nothing is filled in. Every market number is also computed on the {{ r('markets.q6.common_days') }} days that all seven markets cover, and on those days ERCOT's rate is {{ r('markets.q6.ercot.common.spike_rate') }} and it still leads.

EIA's copy holds the prices each operator published first. Checked against the operators' own files, EIA's New York day-ahead prices match to the cent in {{ r('markets.data.nyiso_day_ahead.share') }} of hours and its real-time prices in {{ r('markets.data.nyiso_real_time.share') }}. For ERCOT's hubs the figures are {{ r('markets.data.ercot_day_ahead.share') }} and {{ r('markets.data.ercot_real_time.share') }}.

## Findings: a forecasting model against the day-ahead price

The last question was whether a model built from public data could forecast the real-time price better than the day-ahead price already does. A gradient-boosted model forecast the gap between the two for every hour at the same {{ r('markets.data.locations') }} hubs and zones. Each forecast used only data published before that market stopped taking day-ahead bids. The model was refit every {{ r('model.settings.refit_months') }} months on past days only and scored on {{ r('model.summary.hours') }} location-hours from {{ r('model.settings.first_test') }} on. The test it had to pass and every trading rule were written in [docs/plan.md](docs/plan.md) before a model was fit.

### The model made the forecast worse in every market

Adding the model's forecast of the gap to the day-ahead price raised the average error in all {{ r('model.summary.markets') }} markets, by {{ r('model.summary.mae_change_best') }} to {{ r('model.summary.mae_change_worst') }}. The increase is more than chance would explain in {{ r('model.summary.worse') }} of them. CAISO is the exception, with a p-value of {{ r('model.caiso.dm_p') }}. Counted by market and calendar quarter, the model's error was the higher one in {{ r('model.summary.quarters_worse') }} of {{ r('model.summary.quarters') }}.

The model also gave a probability that the real-time price would land above the day-ahead price. That call scored below a plain rate from the prior year in every market, with Brier skill between {{ r('model.summary.up.bss_low') }} and {{ r('model.summary.up.bss_high') }}.

Some of it held up. The model's ranges for the gap scored better than ranges taken from the prior year in {{ r('model.summary.lower_pinball') }} of the {{ r('model.summary.markets') }} markets, though they were too narrow. The band meant to hold nine outcomes in ten held {{ r('model.summary.cover90_low') }} to {{ r('model.summary.cover90_high') }} of them. Its probability that real-time would land more than {{ r('model.settings.event_level') }} below day-ahead had skill in all {{ r('model.summary.down10.above') }} markets, and a rate that knows only yesterday's day-ahead price has at least half of that skill in {{ r('model.summary.down10.level_most') }} of them. One adjustment with no model in it did lower the error. Moving the day-ahead price by the prior year's median gap helped in all {{ r('model.summary.shift_lower_mae') }} markets, by {{ r('model.summary.shift_gain_low') }} to {{ r('model.summary.shift_gain_high') }}. The last two checks were added after the first scores were in and are logged that way.

![Change in forecast error and skill at calling direction, by market](docs/figures/model_vs_day_ahead.png)

### The paper trading rule lost its whole bankroll

The rule traded the model's forecasts on paper. It entered when the predicted gap cleared a {{ r('trading.rules.cost') }} cost by {{ r('trading.rules.min_edge') }} per megawatt-hour, sized each trade at {{ r('trading.rules.kelly') }} of the Kelly fraction under fixed caps, and started with {{ r('trading.rules.bankroll') }} shared across the seven markets. It was up {{ r('trading.total.peak') }} on {{ r('trading.total.peak_day') }}. By {{ r('trading.total.last_trade_day') }} it had lost that and its starting money, and it finished at {{ r('trading.total.profit') }}.

Most of the fall came through ERCOT, where the trades after the peak came to {{ r('trading.total.fall_market_profit') }}. The model's forecast of the gap in those trades averaged {{ r('trading.total.fall_pred') }} per megawatt-hour and the gap that arrived averaged {{ r('trading.total.fall_prem') }}.

The plan's check was to deal the same signals to random days and rerun the rules {{ r('trading.shuffle.runs') }} times. The real run finished below {{ r('trading.shuffle.beaten_by') }} of them. {{ r('trading.shuffle.lost_all') }} of the shuffled runs lost the whole bankroll too, so that comparison says more about the sizing rule than about the forecasts. The caps allowed far more megawatt-hours in a day than the bankroll could carry.

A second run at a flat one megawatt-hour per trade was added after that result and is logged as added after. Over {{ r('trading.flat.trades') }} trades its total was {{ r('trading.flat.profit') }}. That is {{ r('trading.flat.profit_per_mwh') }} per megawatt-hour. The same signals shuffled across days lost less, with a middle run of {{ r('trading.flat.shuffle_median') }}. CAISO and SPP made money at a flat size, {{ r('trading.flat.caiso.profit_per_mwh') }} and {{ r('trading.flat.spp.profit_per_mwh') }} per megawatt-hour. Selling day-ahead in every hour with no forecast made {{ r('trading.flat.caiso.always_short_per_mwh') }} and {{ r('trading.flat.spp.always_short_per_mwh') }} in the same two markets.

![Cumulative profit of the paper trading rule against shuffled signals](docs/figures/paper_trading.png)

## Findings: two winter storms

![Winter Storm Uri in ERCOT, hour by hour](docs/figures/uri_replay.gif)

### Uri, Texas, February 2021

From {{ r('cases.uri.start') }} to {{ r('cases.uri.end') }}, the real-time price at ERCOT's North Hub averaged {{ r('cases.uri.ercot.ref.rt_mean') }} per megawatt-hour. Its median over the month before was {{ r('cases.uri.ercot.ref.baseline') }}. The price held at or above {{ r('cases.uri.cap_level') }} for {{ r('cases.uri.ercot.ref.cap_run_hours') }} hours without a break, from {{ r('cases.uri.ercot.ref.cap_run_start') }} to {{ r('cases.uri.ercot.ref.cap_run_end') }}.

Load peaked at {{ r('cases.uri.ercot.load_peak') }} megawatts on {{ r('cases.uri.ercot.load_peak_at') }}. The largest fall from one hour to the next, {{ r('cases.uri.ercot.load_drop') }} megawatts, came on {{ r('cases.uri.ercot.load_drop_at') }}. The load series is what was served. ERCOT ordered rolling blackouts to keep the grid from collapsing, according to the [joint FERC and NERC report](https://www.ferc.gov/news-events/news/final-report-february-2021-freeze-underscores-winterization-recommendations).

The day-ahead market priced most of it. In {{ r('cases.uri.ercot.ref.da_caught') }} of North Hub's real-time spike hours, the day-ahead price for that hour was at spike level too.

![North Hub price and ERCOT load during Winter Storm Uri](docs/figures/uri_price_and_load.png)

### Elliott, PJM and New York, December 2022

All {{ r('cases.elliott.pjm.locations') }} PJM locations reached spike level within {{ r('cases.elliott.pjm.hit_spread_minutes') }} minutes of each other on the morning of December 23. New York was staggered. Long Island reached spike level on {{ r('cases.elliott.nyiso.first_hit') }} and the West zone on {{ r('cases.elliott.nyiso.last_hit') }}.

The day-ahead price ran a day behind. At PJM's Western Hub it averaged {{ r('cases.elliott.pjm.ref.day_1223.da') }} for December 23 and the real-time price averaged {{ r('cases.elliott.pjm.ref.day_1223.rt') }}. For December 24 the two were {{ r('cases.elliott.pjm.ref.day_1224.da') }} and {{ r('cases.elliott.pjm.ref.day_1224.rt') }}. For December 25 the day-ahead price had climbed to {{ r('cases.elliott.pjm.ref.day_1225.da') }} and real-time had fallen back to {{ r('cases.elliott.pjm.ref.day_1225.rt') }}. The day-ahead price was at spike level in {{ r('cases.elliott.pjm.ref.da_caught') }} of Western Hub's real-time spike hours, against {{ r('cases.uri.ercot.ref.da_caught') }} at North Hub during Uri.

![Day-ahead and real-time price by day during Winter Storm Elliott](docs/figures/elliott_day_ahead_by_day.png)

The site replays both storms hour by hour, with every location on a map. The reasons behind the prices come from the joint FERC and NERC reports on [Uri](https://www.ferc.gov/news-events/news/final-report-february-2021-freeze-underscores-winterization-recommendations) and [Elliott](https://www.ferc.gov/news-events/news/ferc-nerc-release-final-report-lessons-winter-storm-elliott). The charts only describe what the prices did.

## Findings: New York in detail

Everything below covers New York's {{ r('plan.zones') }} load zones from 2021 through 2025. A spike is a 5-minute real-time price at or above the larger of {{ r('plan.spike_floor') }} and {{ r('plan.spike_mult') }} times the zone's median price over the prior {{ r('plan.baseline_days') }} days. That rule was written in [docs/plan.md](docs/plan.md) before the data was examined.

### Spikes are short, rare and bunched together

The spike rule was met in {{ r('nyiso.q1.spike_share') }} of zone-intervals, {{ r('nyiso.q1.spike_intervals') }} out of {{ r('nyiso.q1.zone_intervals') }}. Joined into events, the median spike lasts {{ r('nyiso.q1.event_median_min') }} minutes, and {{ r('nyiso.q1.event_share_single') }} of events are a single 5-minute interval.

The year 2022 alone had {{ r('nyiso.q1.year.2022.share') }} of the spike intervals, and it ended with Winter Storm Elliott. Across the five years, winter months held {{ r('nyiso.q1.winter_share') }} of the spikes, and {{ r('nyiso.q1.evening_share') }} came between 4 p.m. and 9 p.m.

![Spike intervals by month and hour of day](docs/figures/spikes_by_month_and_hour.png)

### Long Island spikes most often, and its spikes are local

Long Island had {{ r('nyiso.q1.zone.K.hours_per_year') }} spike hours a year. Genesee, the quietest zone, had {{ r('nyiso.q1.zone.B.hours_per_year') }}.

![Spike hours per year by zone](docs/figures/spike_hours_by_zone.png)

The two ends of the state spike for different reasons. In the five upstate zones, {{ r('nyiso.q2.upstate_share_system') }} of spikes were statewide: the energy price that every zone shares was itself at spike level. On Long Island, {{ r('nyiso.q2.zone.K.share_congestion') }} were local congestion. The statewide price was ordinary and a full transmission line pushed the local price up. In {{ r('nyiso.q2.li_alone_share') }} of Long Island's spike intervals no other zone was in spike.

The highest price in the five years was {{ r('nyiso.q1.max_price') }} on Long Island on {{ r('nyiso.q1.max_price_when') }}. Congestion made up {{ r('nyiso.q1.max_price_congestion') }} of it.

![Share of each zone's spikes by type](docs/figures/spike_type_by_zone.png)

### The day-ahead market is right on average

Over {{ r('nyiso.q4.zone_hours') }} zone-hours, the mean gap between the day-ahead and real-time price was {{ r('nyiso.q4.mean') }}. The average gap can be told apart from zero in {{ r('nyiso.q4.zones_significant') }} of the {{ r('plan.zones') }} zones. Of {{ r('nyiso.q4.grid_cells') }} zone-and-hour cells, {{ r('nyiso.q4.grid_significant') }} pass after correcting for the number of tests.

Hour by hour it is a different picture. The typical miss is {{ r('nyiso.q4.mean_abs') }}, which is {{ r('nyiso.q4.mean_abs_share') }} of the average price. The day-ahead price was above real-time in {{ r('nyiso.q4.share_da_above') }} of hours, by a median of {{ r('nyiso.q4.median') }}. That small premium is given back in spike hours, where the average gap was {{ r('nyiso.q4.mean_in_spike') }}. Spike hours are {{ r('nyiso.q3.h1_share') }} of all hours and they cancel {{ r('nyiso.q4.spike_hours_share_of_shortfall') }} of the premium collected in the rest.

![Running total of the gap between day-ahead and real-time prices](docs/figures/premium_given_back.png)

### The day-ahead market flags tight hours but seldom prices a full spike

In {{ r('nyiso.q3.da_elevated_share') }} of real-time spike hours, the day-ahead price was above its own {{ r('plan.da_pctl') }} percentile for the prior {{ r('plan.baseline_days') }} days. That is true of {{ r('nyiso.q3.da_elevated_base') }} of hours in general, so the market usually knew the hour was tight. It reached spike level in only {{ r('nyiso.q3.da_recall') }} of them. The median day-ahead price in a spike hour was {{ r('nyiso.q3.median_da_in_spike') }} and the median real-time price was {{ r('nyiso.q3.median_rt_in_spike') }}.

The warning also ran the other way. When the day-ahead price itself reached spike level, real-time followed {{ r('nyiso.q3.da_precision') }} of the time.

Part of this is built into the question. A spike hour is picked after the fact, and the day-ahead price is set before anyone knows which tight hours will turn into spikes. A price that is right on average will sit below real-time in the hours that do spike and above it in the tight hours that do not.

![Day-ahead against real-time price in spike hours](docs/figures/day_ahead_vs_real_time.png)

### Spikes go with high load, extreme temperatures and evening hours

In the top hundredth of a zone's load hours, {{ r('nyiso.q3.rate.load_bin.99-100') }} had a spike. That is {{ r('nyiso.q3.ratio.load_bin.99-100') }} times the rate in the bottom half. Hours below {{ r('plan.cold') }}°F spiked {{ r('nyiso.q3.ratio.temp_bin.lt20') }} times as often as mild hours, and hours at {{ r('plan.hot') }}°F or above spiked {{ r('nyiso.q3.ratio.temp_bin.ge85') }} times as often. The hours from 4 p.m. to 9 p.m. spiked {{ r('nyiso.q3.ratio.hour_block.16-20') }} times as often as the hours after midnight.

These are associations in five years of data. Cold days are also high-load days with expensive gas, and the counts above do not separate them. The site has a regression that holds the factors together.

![Share of zone-hours with a spike under different conditions](docs/figures/spike_rate_by_condition.png)

## Methods

- **New York data.** NYISO's public CSV archives, which need no account: 5-minute real-time zonal prices, hourly day-ahead prices, NYISO's hourly real-time prices, hourly load, the day-ahead load forecast and the 5-minute fuel mix. Temperature comes from the ERA5 reanalysis through Open-Meteo, at each zone's largest city. That is {{ r('nyiso.data.rows_millions') }} million rows from {{ r('nyiso.data.raw_files') }} source files. Each file is cached with a checksum and never downloaded twice.
- **Data for the other markets.** ERCOT's yearly settlement point price files and hourly load archive. For PJM, MISO, SPP, CAISO and ISO-NE, the files EIA republished on its Wholesale Electricity Market Portal and stopped updating in June 2025. SPP reprices some intervals after the fact, and those values, from SPP's own portal, replace EIA's: {{ r('markets.data.spp_reprice.rt.replaced') }} real-time prices replaced and {{ r('markets.data.spp_reprice.rt.added') }} added. None of these sources needs an account.
- **Time.** Every timestamp is stored as the UTC start of its interval. The 23-hour and 25-hour days at the clock changes are kept as they are. Each market's days and hours follow its own clock.
- **Market numbers.** A market's number is the plain average across its hubs and zones, and one reference location per market is reported next to it. Missing hours are never filled.
- **Price parts.** NYISO publishes a price as energy plus losses minus congestion. This project stores congestion with the sign flipped so the three parts add up to the price, and a test checks that they do.
- **Spike types.** A spike is system-wide when the energy part alone is at the zone's spike level. It is local congestion when energy plus losses is below that level. Anything else is counted as tipped over by losses.
- **Tests of the average gap.** Daily average gaps, Newey-West standard errors with {{ r('plan.hac_lags') }} lags, and Benjamini-Hochberg control of the false discovery rate at {{ r('plan.fdr') }} across the New York zone-and-hour cells and across the {{ r('markets.q6.tests') }} market tests.
- **Forecasts.** LightGBM models for the gap between real-time and day-ahead: its average, {{ r('model.settings.quantiles') }} quantiles and the probability of three events. Every input is stored with the time it became public, and the code refuses any input from at or after a market's day-ahead bidding deadline. Models are refit every {{ r('model.settings.refit_months') }} months on days up to {{ r('model.settings.gap_days') }} days before the quarter they forecast. New York's model also sees load, the load forecast and temperature. The other six see prices and the calendar.
- **Scoring.** Average absolute error against the day-ahead price with a Diebold-Mariano test, Brier score and log loss against rates from the trailing {{ r('model.settings.bench_days') }} days, and pinball loss against trailing quantiles. Skill intervals resample whole days.
- **Trading test.** Entry threshold, cost, Kelly fraction, caps, bankroll and stop were fixed in the plan. The shuffle test keeps each location's signals in whole days and deals them to random days, {{ r('trading.shuffle.runs') }} times with a fixed seed. Three days of the result were recomputed by hand outside the trading code.
- **Data quality.** Missing intervals, duplicates, clock-change days and extreme prices are counted and logged with what was done about each. Nothing was filled in, smoothed or clipped. The logs are on the site's New York and seven-market pages.
- **Changes after the plan.** The plan's amendment log lists every change and whether it was made before or after seeing results. Four were made after, two of them for the model and the trading test. The site's methods page describes each one.
- **Numbers.** The analysis code writes every number in this README and on the site to a registry, and [RESULTS.md](RESULTS.md) lists each one with the function that produced it. The README and site builds fail if a page shows a number that is not in the registry.

## Limitations

- **The comparison stops on {{ r('markets.q6.window_end') }}.** EIA's copy of PJM's prices ends there, and PJM's own data service needs a free account that is not set up yet. The New York study runs through the end of 2025.
- **Five markets use first-published prices.** Operators correct some prices later and EIA's copy does not have the corrections, apart from SPP's repriced intervals.
- **Hubs and zones, not nodes.** A zone's price averages many locations, so congestion inside a zone does not show up here.
- **Markets have different numbers of locations.** PJM has {{ r('markets.q6.pjm.locations') }} locations and SPP has {{ r('markets.q6.spp.locations') }}. Each market's number weights its locations equally.
- **Two storms are two events.** The storm pages describe them and do not generalize from them.
- **One unusual year carries a lot of weight.** 2022 holds {{ r('nyiso.q1.year.2022.share') }} of the spike intervals, and results that pool the five years lean on it.
- **Associations only.** Nothing here isolates a cause.
- **Temperature is coarse.** One city per zone, from a weather model's reanalysis instead of station readings.
- **Load forecast error needed an adjustment made after seeing results.** NYISO's published actual load runs {{ r('nyiso.q3.error_offset') }} above its day-ahead forecast in the typical hour, so forecast error is measured against that usual gap. The change is logged in the plan as made after the fact, and the as-published version is reported next to it on the site.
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
