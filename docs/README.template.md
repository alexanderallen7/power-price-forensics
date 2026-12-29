# Power Price Forensics

A study of U.S. wholesale electricity prices in seven markets, built from {{ r('build.rows_millions') }} million rows of free public data, with a site that a scheduled job rebuilds every day.

- **Texas prices spike about three times as often as California's.** From January 2021 to November 2026, the average ERCOT location spent {{ r('main.q6.ercot.spike_rate') }} of every 1,000 hours at spike level and the average CAISO location spent {{ r('main.q6.caiso.spike_rate') }}.
- **Where New York prices rose the most, full power lines usually had a part.** Measured there, {{ r('causes.nyiso.list.needs') }} of the {{ r('causes.nyiso.list.size') }} largest spikes from January 2021 to November 2026 came at least partly from lines at their limit, and the line could be named in {{ r('causes.nyiso.list.named') }}. At the typical zone that spiked, {{ r('causes.nyiso.list.typical.market-wide') }} of the {{ r('causes.nyiso.list.size') }} were market-wide. The line named most often is one of the two cables from Westchester to Long Island (Dunwoodie to Shore Road). In SPP, {{ r('causes.spp.list.market-wide') }} of the {{ r('causes.spp.list.size') }} largest were market-wide, in Texas {{ r('causes.ercot.list.market-wide') }} and in California {{ r('causes.caiso.list.market-wide') }}.
- **In New York the day-ahead price is right on average and misses most spikes.** From 2021 to 2025 its average gap to the real-time price can't be told apart from zero, and it was below spike level in {{ r('nyiso.q3.da_miss') }} of the hours when the real-time price spiked. From January 2021 to November 2026 the gap can't be told apart from zero in {{ r('main.q6.markets_without_gap') }} of {{ r('main.q6.markets') }} markets.
- **A forecasting model built from public data made the day-ahead price less accurate.** From January 2022 to November 2026, adding its forecast raised the average error in {{ of('main.model.summary.markets', 'main.model.summary.markets') }} markets, by {{ r('main.model.summary.mae_change_best') }} to {{ r('main.model.summary.mae_change_worst') }}. Trading on that forecast lost money, as those scores predicted.

**Live site:** [power-price-forensics on GitHub Pages]({{ site.url }})

![The highest 5-minute price in any New York zone, each day, 2021 to 2025](docs/figures/hero.png)

If power markets are new to you, [docs/primer.md](docs/primer.md) explains the terms in one page.

## Which dates a number covers

Every number here comes from one of three sets of dates, and each section says which one.

| | Markets | Dates |
|---|---|---|
| Main window | NYISO, ERCOT, SPP and CAISO | {{ r('main.window.start') }} to {{ r('main.window.end') }} |
| Why prices spiked | NYISO, SPP, CAISO and ERCOT | The main window |
| Second window | Those four plus PJM, MISO and ISO-NE | {{ r('markets.q6.window_start') }} to {{ r('markets.q6.window_end') }} |
| New York study | NYISO's 5-minute prices | 2021 through 2025 |

**PJM, MISO and ISO-NE data ends {{ r('main.window.eia_end') }}.** Their prices come from a copy EIA published and stopped updating that day. PJM's terms bar non-members from redistributing its data, MISO's bar reproducing its site's content and reading it by script, and ISO-NE grants no permission to reuse its content. This project does not read those {{ r('main.window.left_out') }} operators' files, so the main window is the {{ r('main.window.markets') }} markets whose own files it does read. The seven-market numbers are the ones first computed and have not been rerun.

The main window was added after the seven-market results were known. It uses the same rules, and the plan's amendment log records it as an extension made after seeing results.

## How it's built

{% set counted = sources | selectattr('gives', 'equalto', 'rows') | map(attribute='name') | list %}- **{{ r('build.rows_millions') }} million rows** of prices, line costs, load, forecasts and fuel mix from {{ counted[:-1] | join(', ') }} and {{ counted[-1] }}, stored as Parquet and queried with DuckDB. The study also reads Open-Meteo's temperatures, which makes {{ r('build.sources_data') }} public sources of data. A seventh, Potomac Economics, gives facts from its reports as the market monitor of New York and of Texas. Each source's terms of use are listed under [Sources](#sources).
- **{{ r('build.tests') }} automated tests**, run by GitHub Actions on every push. They cover file layouts, the 23-hour and 25-hour days at the clock changes, and a guard that refuses any model input published after a market's bidding deadline.
- **A registry of {{ r('build.numbers') }} numbers.** The analysis code writes every number on the site and in this README to [RESULTS.md](RESULTS.md), or a file it links to, with the function that produced it. The build fails if a page shows a number that is not in the registry.
- **A plan written first.** [docs/plan.md](docs/plan.md) fixed the questions, thresholds and trading rules before the data was examined. Its log lists all {{ r('build.amendments') }} changes since, and the {{ r('build.amendments_after') }} made after seeing a result are labeled that way.
- **A daily refresh.** A scheduled GitHub Actions job reads the newest price files for {{ r('main.window.markets') }} markets, works out what was behind each one's highest hour of the day, stores a forecast that uses only data public before the day-ahead bidding deadline, and rebuilds the site on GitHub Pages.
- **Stack:** Python, DuckDB, Parquet, LightGBM, statsmodels and D3.

## Findings: four markets, January 2021 to November 2026

The main comparison covers {{ r('main.data.locations') }} hubs and zones in NYISO, ERCOT, SPP and CAISO from {{ r('main.window.start') }} to {{ r('main.window.end') }}, {{ r('main.data.rows') }} location-hours in all. A spike is an hourly real-time price at or above the larger of {{ r('plan.spike_floor') }} and {{ r('plan.spike_mult') }} times that location's median price over the prior {{ r('plan.baseline_days') }} days. The rule is the same in every market and was written in [docs/plan.md](docs/plan.md) before the data was examined.

### Texas prices spike most often, and California's least

ERCOT's locations averaged {{ r('main.q6.ercot.spike_rate') }} spike hours per 1,000 hours, about {{ r('main.q6.ercot.spike_hours_per_year') }} hours a year. CAISO's averaged {{ r('main.q6.caiso.spike_rate') }}, about {{ r('main.q6.caiso.spike_hours_per_year') }} hours a year. NYISO at {{ r('main.q6.nyiso.spike_rate') }} and SPP at {{ r('main.q6.spp.spike_rate') }} sit between them. The order is {{ r('main.q6.rank.same_on_common_days') }} on the {{ r('main.q6.common_days') }} days that all four markets cover.

One year carries much of each market's total. 2022 holds {{ r('main.q6.caiso.top_year_share') }} of CAISO's spike hours and {{ r('main.q6.nyiso.top_year_share') }} of NYISO's. In ERCOT, {{ r('main.q6.ercot.top_month') }} alone holds {{ r('main.q6.ercot.top_month_share') }}. Winter is the heaviest season in all four markets.

![Spike hours per 1,000 hours by market and by year, four markets](docs/figures/markets_spike_rate.png)

### Only California shows an average gap that holds up

Day-ahead prices averaged {{ r('main.q6.caiso.test_all.mean') }} above real-time in CAISO, with a p-value {{ r('main.q6.caiso.test_all.p') }}. In the other {{ r('main.q6.markets_without_gap') }} markets the average gap cannot be told apart from zero. Of {{ r('main.q6.tests') }} tests, two per market, {{ r('main.q6.tests_significant') }} pass after correcting for the number of tests, and both are CAISO's.

SPP has the largest average gap, {{ r('main.q6.spp.test_all.mean') }} by the daily test, and its p-value is {{ r('main.q6.spp.test_all.p') }}. Most of it is one month. SPP's hourly average is {{ r('main.q6.spp.spread_mean') }}, and with {{ r('main.q6.spp.top_month') }} left out it is {{ r('main.q6.spp.spread_mean_ex_top_month') }}.

In the median hour the day-ahead price is above real-time in all four markets, by {{ r('main.q6.nyiso.spread_median') }} in NYISO and by as much as {{ r('main.q6.spp.spread_median') }} in SPP. Most hours the day-ahead buyer pays a little extra, and a small number of real-time spikes take it back.

### Gaps closed, and gaps still open

SPP and CAISO come from EIA's copy through {{ r('main.window.eia_end') }} and from each operator's own files after it. Where EIA's copy lacks hours the operator still publishes, the operator's file fills them, {{ r('main.fill.hours_filled') }} location-hours in all. SPP has no missing hours left. CAISO is still missing {{ r('main.data.caiso.da.missing_share') }} of day-ahead and {{ r('main.data.caiso.rt.missing_share') }} of real-time location-hours, on older days its archive no longer serves. NYISO and ERCOT come from their own files throughout and have no missing hours.

On hours both sources hold, SPP's own day-ahead prices agree with EIA's copy within a cent in {{ r('main.fill.spp.da.check_share') }} of {{ r('main.fill.spp.da.check_n') }} location-hours, and its real-time prices in {{ r('main.fill.spp.rt.check_share') }} of {{ r('main.fill.spp.rt.check_n') }}.

## Findings: why prices spiked in New York, SPP, California and Texas

*NYISO, SPP, CAISO and ERCOT, {{ r('main.window.start') }} to {{ r('main.window.end') }}.*

Every price has a part that all locations share and a part that belongs to the location, called congestion. Congestion is the charge for getting power past lines that are full. This part of the study takes the {{ r('rules.causes.list') }} biggest spikes in each market and splits them that way. A spike is local when congestion is {{ r('rules.causes.local_high') }} or more of its rise, market-wide when it is {{ r('rules.causes.local_low') }} or less, and both in between.

The operators also publish what each full line's limit cost. They do not publish how much each line counts at each location, so that is estimated from the {{ r('rules.causes.days') }} days on either side, with the day itself hidden. A line is named only when the estimate meets four conditions set in advance. Otherwise the site says "Not explained by public data."

### In New York the answer depends on where you measure

At the zone where prices rose the most, {{ r('causes.nyiso.list.local') }} of the {{ r('causes.nyiso.list.size') }} were local, {{ r('causes.nyiso.list.both') }} were both and {{ r('causes.nyiso.list.market-wide') }} were market-wide. Of the {{ r('causes.nyiso.list.needs') }} with a local part, the line could be named in {{ r('causes.nyiso.list.named') }}. The Dunwoodie cable carried the most in {{ r('causes.nyiso.line.DUNWODIE_345_SHORE_RD_345_1.top') }} of them.

That zone is usually the most congested one too, so a second count was added after seeing the first. It works out congestion's share of the rise at every zone that spiked, each over its own spike hours, and goes by the middle one. That gives {{ r('causes.nyiso.list.typical.local') }} local, {{ r('causes.nyiso.list.typical.both') }} both and {{ r('causes.nyiso.list.typical.market-wide') }} market-wide, and {{ r('causes.nyiso.list.typical.changed') }} of the {{ r('causes.nyiso.list.needs') }} change to market-wide. For California and Texas the second count was set in advance. SPP is studied at two hubs, too few to have a typical one, so it has none.

On June 24, 2025 at {{ r('causes.nyiso.case.record.at') }}, power on Long Island cost {{ r('causes.nyiso.case.record.price') }} per megawatt-hour, the highest 5-minute price in any New York zone since 2021. Congestion was {{ r('causes.nyiso.case.record.congestion') }} of it, and the Dunwoodie cable added {{ r('causes.nyiso.case.record.line.DUNWODIE_345_SHORE_RD_345_1.dollars') }}. The site replays the evening five minutes at a time.

### Outside New York, more of the biggest spikes were market-wide

In SPP {{ r('causes.spp.list.market-wide') }} of {{ r('causes.spp.list.size') }} were market-wide. The other {{ r('causes.spp.list.needs') }} had a local part, and {{ r('causes.spp.list.named') }} of those have a named line. The same {{ r('causes.spp.line.count') }} pieces of equipment are behind all of them: a transformer just west of Oklahoma City and the line from Nebraska City toward Omaha. Of the transformer's {{ r('causes.spp.line.XFMR_CIMARRON_CIMARRON.top') }}, {{ r('causes.spp.line.XFMR_CIMARRON_CIMARRON.burst') }} came in one stretch, {{ r('causes.spp.line.XFMR_CIMARRON_CIMARRON.burst_days') }}.

In California {{ r('causes.caiso.list.market-wide') }} of {{ r('causes.caiso.list.size') }} were market-wide where prices rose the most, and {{ r('causes.caiso.list.typical.market-wide') }} at the typical hub. {{ r('causes.caiso.list.busiest.month') }} alone holds {{ r('causes.caiso.list.busiest.n') }} of them, a month when the ISO's monitor says natural gas prices in the West were extraordinarily high. The other {{ r('causes.caiso.list.needs') }} had a local part, and the line could be named in {{ r('causes.caiso.list.named') }}. The limit on the lines that bring power in from Oregon carried the most in {{ r('causes.caiso.line.6110_COI_N_S.top') }} of those. The biggest event was the heat wave of September 2022. At the hub for Northern California it cost {{ r('causes.caiso.e01.size') }} more than usual to buy one megawatt through {{ r('causes.caiso.e01.hours') }} spike hours, and that limit added {{ r('causes.caiso.e01.l1.dollars') }}.

In Texas {{ r('causes.ercot.list.market-wide') }} of {{ r('causes.ercot.list.size') }} were market-wide where prices rose the most, and {{ r('causes.ercot.list.typical.market-wide') }} at the typical location. The biggest was Winter Storm Uri in February 2021. One megawatt in LCRA's zone, around central Texas, cost {{ r('causes.ercot.e01.size') }} more than usual over {{ r('causes.ercot.e01.hours') }} spike hours. More than half of that, {{ r('causes.ercot.e01.reliability_charge') }}, was a reliability adder that the state's utility commission had told ERCOT to raise for the customers it had cut off. Nearly half of the adder came after the last of those cuts had been called off. The second biggest event came to {{ r('causes.ercot.e02.size') }}.

Of the {{ r('causes.ercot.list.needs') }} Texas events with a local part, {{ r('causes.ercot.list.named') }} have a named line. In {{ r('causes.ercot.list.led.houston') }} of those it carries power toward Houston, and in {{ r('causes.ercot.list.led.austin') }} it's on the edge of Austin.

Those counts lean toward market-wide, so they can't be set against New York's. Each operator measures congestion from a reference point of its own, and in these three markets the shared part of a price behaves like an average over the whole market. When one big area spikes alone, some of its own rise gets counted as shared. The count to compare markets with leaves the operator's split out. It asks how much of the rise one other location was spared, with the same cutoffs, and averages over every other location in the market. An average of {{ r('causes.nyiso.list.one.market-wide') }} of New York's {{ r('causes.nyiso.list.size') }} are market-wide that way, {{ r('causes.spp.list.one.market-wide') }} of SPP's, {{ r('causes.caiso.list.one.market-wide') }} of California's and {{ r('causes.ercot.list.one.market-wide') }} of Texas's. It was added after the results.

The months from June 10 to November 30, 2023 hold {{ r('causes.ercot.charge.new.n') }} of Texas's {{ r('causes.ercot.list.size') }}. ERCOT's monitor says most of the price spikes that June, August and September did not reflect true shortages, and that a new kind of reserve was holding plants back from the real-time market. ERCOT's charge for scarce reserves came to {{ r('causes.ercot.charge.new.share') }} of the rise in the shared part of the price in those {{ r('causes.ercot.charge.new.n') }}. That fits, though the charge was small in most other periods too. It was large only in 2022, at {{ r('causes.ercot.charge.2022.share') }}. February and July hold {{ r('causes.ercot.charge.2022.short') }} of it in that year's events, and the monitor puts those two months mainly down to shortages. It puts the rest of that year's charge largely down to a change in January, which had the charge reach its top while more power is still in reserve.

### The official monitors often put it differently

Each market has an independent monitor that explains some of the same events in its reports. Their answers were written down before any of the events they cover was explained here, apart from the June 2025 heat wave, which is not scored. In New York the two give the same kind of cause for {{ r('causes.nyiso.monitor.agree') }} of {{ r('causes.nyiso.monitor.with_spike') }} events, or {{ r('causes.nyiso.monitor.agree_share') }}, with a 95% interval of {{ r('causes.nyiso.monitor.agree_range') }}. Calling every event market-wide would have matched {{ r('causes.nyiso.monitor.common') }}, so this is a weak result.

A second comparison was added after seeing that. In {{ r('causes.nyiso.monitor.whole') }} of the {{ r('causes.nyiso.monitor.with_spike') }} New York's monitor is writing about the whole state, so those are taken at the typical zone. Then {{ r('causes.nyiso.monitor.whole_typical') }} of the {{ r('causes.nyiso.monitor.whole') }} agree, up from {{ r('causes.nyiso.monitor.whole_agree') }}, and the total is {{ r('causes.nyiso.monitor.typical_agree') }} of {{ r('causes.nyiso.monitor.with_spike') }}. That is what calling every event market-wide gets, so the match is still weak.

In SPP they agree on {{ r('causes.spp.monitor.agree') }} of {{ r('causes.spp.monitor.with_spike') }}, where calling every one market-wide would have matched {{ r('causes.spp.monitor.common') }}. In California only {{ r('causes.caiso.monitor.with_spike') }} can be compared. They agree on {{ r('causes.caiso.monitor.agree') }}, or {{ r('causes.caiso.monitor.typical_agree') }} at the typical hub, and calling every one market-wide would have matched {{ r('causes.caiso.monitor.common') }}. In Texas {{ r('causes.ercot.monitor.with_spike') }} can be compared. They agree on {{ r('causes.ercot.monitor.agree') }}, or {{ r('causes.ercot.monitor.typical_agree') }} at the typical location, and calling every one market-wide would have matched {{ r('causes.ercot.monitor.common') }}.

On lines the match is better and rests on few cases. New York's monitor names a line or a path for {{ r('causes.nyiso.monitor.paths') }} events, and the line with the most dollars here is on it in {{ r('causes.nyiso.monitor.largest_on_path') }}. Texas's monitor names lines for only one of these events. Two kinds of report were looked up after the results to see if they name the same lines. For {{ r('causes.ercot.context.named_same') }} of the {{ r('causes.ercot.list.named') }} Texas events with a named line, the monitor's yearly report names the same one in a passage about that month or that year. For {{ r('causes.ercot.month.named_same') }} of them, so does ERCOT's own report on that month. Both work from the same line costs, so they support an answer and can't test it.

### How much of the congestion the lines explain

From 2022 on, line costs account for {{ r('causes.nyiso.fit.main.2022_on.all.share') }} of the congestion dollars in New York, {{ r('causes.spp.fit.main.2022_on.all.share') }} in SPP, {{ r('causes.caiso.fit.main.2022_on.all.share') }} in California and {{ r('causes.ercot.fit.main.2022_on.all.share') }} in Texas. With only the {{ r('rules.causes.forward_days') }} days before each day to learn from, the way the daily page has to work, it is {{ r('causes.nyiso.fit.forward.2022_on.all.share') }}, {{ r('causes.spp.fit.forward.2022_on.all.share') }}, {{ r('causes.caiso.fit.forward.2022_on.all.share') }} and {{ r('causes.ercot.fit.forward.2022_on.all.share') }}.

The line whose limit cost the most is not a safe one to blame. In New York, when congestion at a zone was at least {{ r('rules.causes.quick_floor') }}, a different line moved the price more {{ r('causes.nyiso.shortcut.all.wrong') }} of the time. When lines tie for the highest cost, any of them counts as the costliest. In California it was {{ r('causes.caiso.shortcut.all.wrong') }} of {{ r('causes.caiso.shortcut.all.n') }} intervals, in Texas {{ r('causes.ercot.shortcut.all.wrong') }} of {{ r('causes.ercot.shortcut.all.n') }}, and in SPP {{ r('causes.spp.shortcut.all.wrong') }} of {{ r('causes.spp.shortcut.all.n') }} hours. Some of the highest costs come from a rule. New York's tariff sets what a line over its limit costs, up to {{ r('causes.nyiso.cap.most') }}. Lines that SPP marks as over their limit hold {{ r('causes.spp.breached.dollars') }} of its line-cost dollars, and costs at ERCOT's cap hold {{ r('causes.ercot.capped.dollars') }} of Texas's. In California, costs of exactly {{ r('causes.caiso.capped.usual') }} or {{ r('causes.caiso.capped.higher') }}, the ISO's two caps on offers, hold {{ r('causes.caiso.capped.dollars') }}.

The four conditions leave {{ r('causes.nyiso.list.unexplained') }} of New York's events, {{ r('causes.caiso.list.unexplained') }} of California's and {{ r('causes.ercot.list.unexplained') }} of Texas's without a line. A more direct reading of the same files settles on one for {{ r('causes.nyiso.list.second.open') }}, {{ r('causes.caiso.list.second.open') }} and {{ r('causes.ercot.list.second.open') }} of them. It was added after the results for New York and California and set in advance for Texas. The site marks those events, and the counts above leave them out.

Each named line was also left out of the fit, after the results, to see if the other lines could stand in for it. They couldn't in {{ of('causes.nyiso.list.needed', 'causes.nyiso.list.named') }} named events in New York, {{ of('causes.spp.list.needed', 'causes.spp.list.named') }} in SPP, {{ of('causes.caiso.list.needed', 'causes.caiso.list.named') }} in California and {{ of('causes.ercot.list.needed', 'causes.ercot.list.named') }} in Texas. In the rest they come within {{ r('rules.causes.miss') }} of the charge without it, and the site says which events those are.

## Findings: all seven markets, January 2021 to June 22, 2025

This is the comparison as first run, on {{ r('markets.data.locations') }} hubs and zones from {{ r('markets.q6.window_start') }} to {{ r('markets.q6.window_end') }}. PJM, MISO and ISO-NE data ends {{ r('main.window.eia_end') }}, so every market stops there in this window.

| Market | Spike hours per 1,000 hours | Day-ahead minus real-time, daily average | p-value |
|---|---|---|---|
| ERCOT | {{ r('markets.q6.ercot.spike_rate') }} | {{ r('markets.q6.ercot.test_all.mean') }} | {{ r('markets.q6.ercot.test_all.p') }} |
| SPP | {{ r('markets.q6.spp.spike_rate') }} | {{ r('markets.q6.spp.test_all.mean') }} | {{ r('markets.q6.spp.test_all.p') }} |
| ISO-NE | {{ r('markets.q6.isone.spike_rate') }} | {{ r('markets.q6.isone.test_all.mean') }} | {{ r('markets.q6.isone.test_all.p') }} |
| NYISO | {{ r('markets.q6.nyiso.spike_rate') }} | {{ r('markets.q6.nyiso.test_all.mean') }} | {{ r('markets.q6.nyiso.test_all.p') }} |
| CAISO | {{ r('markets.q6.caiso.spike_rate') }} | {{ r('markets.q6.caiso.test_all.mean') }} | {{ r('markets.q6.caiso.test_all.p') }} |
| PJM | {{ r('markets.q6.pjm.spike_rate') }} | {{ r('markets.q6.pjm.test_all.mean') }} | {{ r('markets.q6.pjm.test_all.p') }} |
| MISO | {{ r('markets.q6.miso.spike_rate') }} | {{ r('markets.q6.miso.test_all.mean') }} | {{ r('markets.q6.miso.test_all.p') }} |

ERCOT spikes most in this window too, and MISO least. The average gap can be told apart from zero in {{ r('markets.q6.markets_with_gap') }} of the {{ r('markets.q6.markets') }} markets, CAISO and ISO-NE. Of {{ r('markets.q6.tests') }} tests, two per market, {{ r('markets.q6.tests_significant') }} pass after correcting for the number of tests.

![Spike hours per 1,000 hours by market and by year, seven markets](docs/figures/markets_spike_rate_seven.png)

EIA's files are missing between {{ r('markets.data.eia_missing_low') }} and {{ r('markets.data.eia_missing_high') }} of location-hours in the five markets taken from them, and nothing is filled in for this window. EIA's copy holds the prices each operator published first. Checked against the operators' own files, its New York day-ahead prices match to the cent in {{ r('markets.data.nyiso_day_ahead.share') }} of hours and its real-time prices in {{ r('markets.data.nyiso_real_time.share') }}. In {{ r('markets.copy.miso.repeat_hours') }} hours on {{ r('markets.copy.miso.repeat_days') }} days, EIA's copy of MISO's real-time prices repeats the hour before at every hub. Those hours are {{ r('markets.copy.miso.repeat_share') }} of MISO's and are left as EIA published them, because MISO's terms rule out reading its own archive to replace them.

## Findings: a forecasting model against the day-ahead price

The last question was whether a model built from public data could forecast the real-time price better than the day-ahead price already does. A gradient-boosted model forecast the gap between the two for every hour at every hub and zone. Each forecast used only data published before that market stopped taking day-ahead bids, and the model was refit every {{ r('model.settings.refit_months') }} months on past days only. The test it had to pass and every trading rule were written in [docs/plan.md](docs/plan.md) before a model was fit.

### The model made the forecast worse in every market

*Main window: four markets, {{ r('model.settings.first_test') }} to {{ r('main.window.end_month') }}.*

Adding the model's forecast of the gap to the day-ahead price raised the average error in {{ of('main.model.summary.markets', 'main.model.summary.markets') }} markets, by {{ r('main.model.summary.mae_change_best') }} to {{ r('main.model.summary.mae_change_worst') }}, over {{ r('main.model.summary.hours') }} location-hours. The increase is more than chance would explain in {{ r('main.model.summary.worse') }} of them. CAISO is the exception, with a p-value of {{ r('main.model.caiso.dm_p') }}. Counted by market and calendar quarter, the model's error was the higher one in {{ r('main.model.summary.quarters_worse') }} of {{ r('main.model.summary.quarters') }}. The rule written in advance for saying the model adds something was met in {{ of('main.model.summary.adds', 'main.model.summary.markets') }} markets.

The model also gave a probability that the real-time price would land above the day-ahead price. That call scored below a plain rate from the prior year in every market, with Brier skill between {{ r('main.model.summary.up.bss_low') }} and {{ r('main.model.summary.up.bss_high') }}.

Some of it held up. The model's ranges for the gap scored better than ranges taken from the prior year in {{ of('main.model.summary.lower_pinball', 'main.model.summary.markets') }} markets, though they were too narrow. The band meant to hold nine outcomes in ten held {{ r('main.model.summary.cover90_low') }} to {{ r('main.model.summary.cover90_high') }} of them.

![Change in forecast error and skill at calling direction, four markets](docs/figures/model_vs_day_ahead.png)

### The preregistered test in seven markets gave the same answer

*Second window: seven markets, {{ r('model.settings.first_test') }} to {{ r('model.pjm.last') }}, and to {{ r('model.nyiso.last') }} in NYISO and ERCOT. PJM, MISO and ISO-NE data ends {{ r('main.window.eia_end') }}.*

This is the test as the plan first set it, scored on {{ r('model.summary.hours') }} location-hours. The model raised the average error in {{ of('model.summary.markets', 'model.summary.markets') }} markets, by {{ r('model.summary.mae_change_best') }} to {{ r('model.summary.mae_change_worst') }}, and by more than chance in {{ r('model.summary.worse') }}. Its direction calls scored below the base rate in all of them, with Brier skill between {{ r('model.summary.up.bss_low') }} and {{ r('model.summary.up.bss_high') }}. Counted by market and calendar quarter, its error was the higher one in {{ r('model.summary.quarters_worse') }} of {{ r('model.summary.quarters') }}.

NYISO's and ERCOT's prices through 2025 are the same in both windows, so their forecasts for those years had to match. {{ r('main.model.same.identical') }} of {{ r('main.model.same.n') }} did.

![Change in forecast error and skill at calling direction, seven markets](docs/figures/model_vs_day_ahead_seven.png)

### A second model with load and weather, labeled exploratory

*NYISO, ERCOT, SPP and CAISO are scored to {{ r('main.window.end_month') }}. PJM, MISO and ISO-NE data ends {{ r('main.window.eia_end') }}.*

Outside New York, the preregistered model saw only prices and the calendar. A second model adds {{ r('explore.settings.inputs_extra') }} inputs in every market: the region's hourly demand and the operator's day-ahead demand forecast, both from EIA's hourly grid monitor, and forecast temperature at {{ r('explore.settings.temp_cities') }} cities per market from Open-Meteo's archive of past forecasts. Every input passes the same check on when it became public. This model was added after the first one's results were known. Its inputs and settings were fixed before it was scored, and it was run once.

It still lost. Its error is above the day-ahead price's in {{ of('explore.summary.worse', 'explore.summary.markets') }} markets, by {{ r('explore.summary.mae_change_best') }} to {{ r('explore.summary.mae_change_worst') }}, and by more than chance in each. Against the preregistered model its error is lower in {{ of('explore.summary.vs_lower', 'explore.summary.markets') }} markets and lower by more than chance in {{ r('explore.summary.vs_better') }}, MISO. It is higher by more than chance in {{ r('explore.summary.vs_worse') }}: ERCOT, PJM and SPP. The preregistered result is unchanged.

### Trading on the forecast lost money, as its scores predicted

*Seven markets, {{ r('trading.total.first') }} to {{ r('trading.total.last') }}. PJM, MISO and ISO-NE data ends {{ r('main.window.eia_end') }}.*

A paper trading test bet on the preregistered model's forecasts, with every rule fixed before a forecast existed. It entered when the predicted gap cleared a {{ r('trading.rules.cost') }} cost by {{ r('trading.rules.min_edge') }} per megawatt-hour, sized each trade at {{ r('trading.rules.kelly') }} of the Kelly fraction under fixed caps, and started with {{ r('trading.rules.bankroll') }}. Its profit after costs was {{ r('trading.total.profit') }}. The model's forecast had no edge over the day-ahead price in any of the seven markets, so a rule that bets on it had nothing to collect.

The size of the loss comes from the sizing. The caps allowed {{ r('trading.rules.max_daily_mwh') }} megawatt-hours a day on a {{ r('trading.rules.bankroll') }} bankroll. The rule was up {{ r('trading.total.peak') }} on {{ r('trading.total.peak_day') }} and had lost that and its starting money by {{ r('trading.total.last_trade_day') }}. The plan's check was to deal the same signals to random days and rerun the rules {{ r('trading.shuffle.runs') }} times. The real run finished below {{ r('trading.shuffle.beaten_by') }} of them.

Two more runs were added after that result, and both are logged as added after.

- **A flat one megawatt-hour per trade.** Over {{ r('trading.flat.trades') }} trades the total was {{ r('trading.flat.profit') }}, which is {{ r('trading.flat.profit_per_mwh') }} per megawatt-hour.
- **A fixed share of the bankroll.** Each day's trades put {{ r('trading.run2.rules.risk_share') }} of the current bankroll at risk, the day's exposure is capped at {{ r('trading.run2.rules.exposure_cap') }} of the bankroll, and trading stops if the bankroll reaches zero. Signals and costs are the same. This run finished up {{ r('trading.run2.total.profit') }}. One day made {{ r('trading.run2.total.best_day_profit') }} of that, every day outside its ten best together came to {{ r('trading.run2.total.without_best10') }}, and its average daily profit cannot be told apart from zero, with a p-value of {{ r('trading.run2.test.p') }}. With each market's signals dealt to random days, {{ r('trading.run2.shuffle_market.beaten_by') }} of {{ r('trading.shuffle.runs') }} runs did at least as well. One winning rule out of three, tried after the first had failed, is not evidence that the forecasts can be traded. The planned run is the test, and it lost.

![Bankroll of the planned trading rule and of the second run](docs/figures/paper_trading.png)

## The daily update

*Four markets, every day from December 1, 2026. PJM, MISO and ISO-NE data ends {{ r('main.window.eia_end') }}, so they are not updated.*

A scheduled job runs once a day on GitHub. It is set for 15:30 UTC and usually starts some hours later. For NYISO, ERCOT, SPP and CAISO it downloads the newest day-ahead and real-time prices from the operator's own files, works out what was behind the highest hour, makes the model's forecast for the day in progress, and rebuilds the [Yesterday on the grid]({{ site.url }}yesterday.html) page. For each market that page shows the latest complete day: the average price, the highest hour, and the model's forecast next to what happened. It also says why the highest hour spiked, as far as public data can show.

The page also keeps a running tally of the model against the day-ahead price, starting the day after the main window ends. Those are days the study never saw. The tally changes every day, so its numbers are on the site and in [RESULTS.md](RESULTS.md) under names starting with `live`, and none of them are quoted here.

Five checks were run on the daily files and the daily code:

- **Same prices.** On the days both sources cover, the operators' daily files were compared with the study's copy hour by hour, {{ r('livecheck.all.n') }} location-hours in all. Day-ahead prices matched within a cent in every hour except {{ r('livecheck.ercot.da.outside') }} location-hours in ERCOT. Real-time prices matched in every hour in NYISO, and in {{ r('livecheck.ercot.rt.share') }}, {{ r('livecheck.spp.rt.share') }} and {{ r('livecheck.caiso.rt.share') }} of hours in ERCOT, SPP and CAISO. CAISO's {{ r('livecheck.caiso.rt.outside') }} differing hours fall on {{ r('livecheck.caiso.rt.days_outside') }} days in June 2025, all in hours that CAISO's own records list as corrected or filled in. {{ r('livecheck.caiso.rt.corrected') }} are in the three hours of June 3 that CAISO says it corrected. The other {{ r('livecheck.caiso.rt.filled') }} are in hours it lists as price fills, with no reason given.
- **Same model.** The daily job reuses the study's code for inputs and fitting. Replayed on the main window's prices for its last block, it reproduced {{ r('livecheck.replay.identical') }} of {{ r('livecheck.replay.n') }} stored forecasts exactly.
- **Nothing from the day itself.** For five days in each market, the stored forecasts were made again from a store with every real-time price from the forecast day on removed. {{ r('livecheck.cutoff.identical') }} of {{ r('livecheck.cutoff.n') }} came out identical.
- **Same answers on causes.** Run on the spike days of 2026, the daily code predicted the same congestion charge as the study's own fit, to the cent, on {{ of('causes.nyiso.daily.same', 'causes.nyiso.daily.compared') }} New York days, {{ of('causes.spp.daily.same', 'causes.spp.daily.compared') }} SPP days, {{ of('causes.caiso.daily.same', 'causes.caiso.daily.compared') }} California days and {{ of('causes.ercot.daily.same', 'causes.ercot.daily.compared') }} Texas days that could be compared. A line can't always be named. On the New York days that needed one the page would have named it on {{ r('causes.nyiso.daily.named') }} of {{ r('causes.nyiso.daily.needs') }}, in SPP on {{ r('causes.spp.daily.named') }} of {{ r('causes.spp.daily.needs') }}, in California on {{ r('causes.caiso.daily.named') }} of {{ r('causes.caiso.daily.needs') }} and in Texas on {{ r('causes.ercot.daily.named') }} of {{ r('causes.ercot.daily.needs') }}. The split of Texas's price that the job makes was also set against ERCOT's settled prices for December 23 to December 26, 2026, and {{ r('causes.ercot.saved.close') }} of {{ r('causes.ercot.saved.compared') }} location-hours were within two cents.
- **Days NYISO's hourly file lacks.** NYISO's archive of hourly real-time prices is missing {{ r('livecheck.nyiso_fill.days') }} days of July 2026, among them days with hourly prices up to {{ r('livecheck.nyiso_fill.top_price') }}. They are built from NYISO's 5-minute archive, each row weighted by the time since the row before it. On the {{ r('livecheck.nyiso_fill.days_both') }} days of June to August 2026 that both archives hold, that rule was within a cent of NYISO's own hourly price in {{ r('livecheck.nyiso_fill.share') }} of {{ r('livecheck.nyiso_fill.n') }} zone-hours. A plain mean of the regular intervals matched in {{ r('livecheck.nyiso_fill.plain_share') }}.

A forecast is stored with the time it was made and is never overwritten. Forecasts for days before the store was built were made in one pass, and the page counts them apart from forecasts committed before their own day was over.

## Findings: two winter storms

![Winter Storm Uri in ERCOT, hour by hour](docs/figures/uri_replay.gif)

### Uri, Texas, February 2021

From {{ r('cases.uri.start') }} to {{ r('cases.uri.end') }}, the real-time price at ERCOT's North Hub averaged {{ r('cases.uri.ercot.ref.rt_mean') }} per megawatt-hour. Its median over the month before was {{ r('cases.uri.ercot.ref.baseline') }}. The price held at or above {{ r('cases.uri.cap_level') }} for {{ r('cases.uri.ercot.ref.cap_run_hours') }} hours without a break, from {{ r('cases.uri.ercot.ref.cap_run_start') }} to {{ r('cases.uri.ercot.ref.cap_run_end') }}. The last {{ r('causes.ercot.storm.cap.after') }} of those came after ERCOT had called off its last order to cut customers, which [ERCOT's market monitor]({{ report_page("TX-2021-annual", 11) }}) puts just before midnight on February 17.

Load peaked at {{ r('cases.uri.ercot.load_peak') }} megawatts on {{ r('cases.uri.ercot.load_peak_at') }}. The largest fall from one hour to the next, {{ r('cases.uri.ercot.load_drop') }} megawatts, came on {{ r('cases.uri.ercot.load_drop_at') }}. The load series is what was served. ERCOT ordered rolling blackouts to keep the grid from collapsing, according to the [joint FERC and NERC report](https://www.ferc.gov/news-events/news/final-report-february-2021-freeze-underscores-winterization-recommendations).

The day-ahead market priced most of it. In {{ r('cases.uri.ercot.ref.da_caught') }} of North Hub's real-time spike hours, the day-ahead price for that hour was at spike level too.

![North Hub price and ERCOT load during Winter Storm Uri](docs/figures/uri_price_and_load.png)

### Elliott, PJM and New York, December 2022

*PJM data ends {{ r('main.window.eia_end') }}, well after this storm.*

All {{ r('cases.elliott.pjm.locations') }} PJM locations reached spike level within {{ r('cases.elliott.pjm.hit_spread_minutes') }} minutes of each other on the morning of December 23. New York was staggered. Long Island reached spike level on {{ r('cases.elliott.nyiso.first_hit') }} and the West zone on {{ r('cases.elliott.nyiso.last_hit') }}.

The day-ahead price ran a day behind. At PJM's Western Hub it averaged {{ r('cases.elliott.pjm.ref.day_1223.da') }} for December 23 and the real-time price averaged {{ r('cases.elliott.pjm.ref.day_1223.rt') }}. For December 24 the two were {{ r('cases.elliott.pjm.ref.day_1224.da') }} and {{ r('cases.elliott.pjm.ref.day_1224.rt') }}. For December 25 the day-ahead price had climbed to {{ r('cases.elliott.pjm.ref.day_1225.da') }} and real-time had fallen back to {{ r('cases.elliott.pjm.ref.day_1225.rt') }}. The day-ahead price was at spike level in {{ r('cases.elliott.pjm.ref.da_caught') }} of Western Hub's real-time spike hours, against {{ r('cases.uri.ercot.ref.da_caught') }} at North Hub during Uri.

![Day-ahead and real-time price by day during Winter Storm Elliott](docs/figures/elliott_day_ahead_by_day.png)

The site replays both storms hour by hour, with every location on a map. What failed and why comes from the joint FERC and NERC reports on [Uri](https://www.ferc.gov/news-events/news/final-report-february-2021-freeze-underscores-winterization-recommendations) and [Elliott](https://www.ferc.gov/news-events/news/ferc-nerc-release-final-report-lessons-winter-storm-elliott). The site's page on why prices spiked takes apart New York's hours of Elliott, and the hours of Uri in Texas and SPP.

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

### New York's day-ahead market is right on average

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
- **Data for the other markets.** ERCOT's settlement point price files, its hourly load archive, and its yearly files of system prices, price adders and reserve prices. For PJM, MISO, SPP, CAISO and ISO-NE, the files EIA republished on its Wholesale Electricity Market Portal and stopped updating on {{ r('main.window.eia_end') }}. SPP and CAISO continue after that day from their own files, which also fill hours EIA's copy lacks. SPP reprices some intervals after the fact, and those values, from SPP's own portal, replace EIA's: {{ r('markets.data.spp_reprice.rt.replaced') }} real-time prices replaced and {{ r('markets.data.spp_reprice.rt.added') }} added. None of these sources needs an account. ERCOT's archive does, a free one, and only Texas's line costs, dispatch-run prices, plant outages and wind and solar come from it.
- **Time.** Every timestamp is stored as the UTC start of its interval. The 23-hour and 25-hour days at the clock changes are kept as they are. Each market's days and hours follow its own clock.
- **Market numbers.** A market's number is the plain average across its hubs and zones, and one reference location per market is reported next to it. Missing hours are never estimated.
- **Price parts.** NYISO publishes a price as energy plus losses minus congestion. This project stores congestion with the sign flipped so the three parts add up to the price, and a test checks that they do.
- **Spike types.** A spike is system-wide when the energy part alone is at the zone's spike level. It is local congestion when energy plus losses is below that level. Anything else is counted as tipped over by losses.
- **Why prices spiked.** Spike hours at one location join into one event when at most one hour lies between them, and an event's size is the price above its usual level, added up over those hours. A location's congestion charge is a sum over the lines at their limit, each one's cost times a weight. The weights are estimated by ridge regression, one location and one day at a time, on the {{ r('rules.causes.days') }} days on either side with the day hidden, in 5-minute intervals in New York and California, in dispatch runs of about five minutes in Texas and in hours in SPP. The one setting was picked on 2021 alone. A line's range comes from drawing the days again {{ r('rules.causes.resamples') }} times. A line is named when the fit's R-squared at the location is at least {{ r('rules.causes.r2') }}, the lines add up to within {{ r('rules.causes.miss') }} of the charge, the top line carries at least a third of it with a range clear of zero, and at least half of the intervals could be used. Texas's settled prices are split with ERCOT's system price and the amounts it adds to every price. Its lines are fit on the prices of each dispatch run, less the system price of that run.
- **Tests of the average gap.** Daily average gaps, Newey-West standard errors with {{ r('plan.hac_lags') }} lags, and Benjamini-Hochberg control of the false discovery rate at {{ r('plan.fdr') }} across the New York zone-and-hour cells and across each window's market tests.
- **Forecasts.** LightGBM models for the gap between real-time and day-ahead: its average, {{ r('model.settings.quantiles') }} quantiles and the probability of three events. Every input is stored with the time it became public, and the code refuses any input from at or after a market's day-ahead bidding deadline. Models are refit every {{ r('model.settings.refit_months') }} months on days up to {{ r('model.settings.gap_days') }} days before the quarter they forecast. In the preregistered model, New York also sees load, the load forecast and temperature, and the other markets see prices and the calendar. The exploratory model adds demand, the demand forecast and forecast temperature in every market.
- **Scoring.** Average absolute error against the day-ahead price with a Diebold-Mariano test, Brier score and log loss against rates from the trailing {{ r('model.settings.bench_days') }} days, and pinball loss against trailing quantiles. Skill intervals resample whole days.
- **Trading test.** Entry threshold, cost, Kelly fraction, caps, bankroll and stop were fixed in the plan. The shuffle test keeps each location's signals in whole days and deals them to random days, {{ r('trading.shuffle.runs') }} times with a fixed seed. Three days of the result were recomputed by hand outside the trading code.
- **Data quality.** Missing intervals, duplicates, clock-change days and extreme prices are counted and logged with what was done about each. Nothing was smoothed or clipped, and no price was estimated. The logs are on the site's New York and seven-market pages.
- **Daily update.** Hourly prices for {{ r('main.window.markets') }} markets are kept in `live/` as one small file per market and day. The job fetches every day since the last complete one, so a missed run is made up by the next. The one built series is New York's hourly real-time price on days NYISO's hourly archive lacks, computed from its 5-minute prices. The live numbers have their own registry, and the job stops before publishing if the tally ever shows the model cutting the day-ahead error by more than {{ r('model.settings.tripwire') }} over a month or more.
- **Changes after the plan.** The plan's amendment log lists all {{ r('build.amendments') }} changes and whether each was made before or after seeing results. {{ r('build.amendments_after') }} were made after. Among them are the four-market window, the exploratory model, the second and flat-size trading runs, New York's second count of local and market-wide spikes, and the checks on the daily update. The site's methods page describes each one.
- **Numbers.** The analysis code writes every number in this README and on the site to a registry, and [RESULTS.md](RESULTS.md) lists each one with the function that produced it. The README and site builds fail if a page shows a number that is not in the registry.

## Limitations

- **PJM, MISO and ISO-NE data ends {{ r('main.window.eia_end') }}.** EIA stopped updating its copy that day, and those operators' terms do not allow this project to read and republish their own files. The gaps in EIA's files for those markets stay open for the same reason.
- **Two windows, two sets of markets.** The main window has four markets and the second has seven. A number from one should not be set against a number from the other without checking the dates.
- **The main window came after the first results.** So did the exploratory model. The plan's amendment log marks both.
- **Five markets use first-published prices before {{ r('main.window.eia_end') }}.** Operators correct some prices later and EIA's copy does not have the corrections, apart from SPP's repriced intervals.
- **CAISO has holes.** Its archive no longer serves some older days, and those hours are missing from both windows.
- **Hubs and zones only.** A zone's price averages many locations, so congestion at a single town or plant can be missed here.
- **Markets have different numbers of locations.** PJM has {{ r('markets.q6.pjm.locations') }} locations and SPP has {{ r('markets.q6.spp.locations') }}. Each market's number weights its locations equally.
- **Two storms are two events.** The storm pages describe them and do not generalize from them.
- **One unusual year carries a lot of weight.** 2022 holds {{ r('nyiso.q1.year.2022.share') }} of New York's spike intervals, and results that pool the years lean on it.
- **What comes with a spike is an association.** The counts by load, temperature and hour do not isolate a cause.
- **Dollars by line are an estimate of how a price was built.** They do not say why a line was full or why reserves were short, and nothing here says a company did anything wrong.
- **Some big spikes stay unexplained.** That is {{ r('causes.nyiso.list.unexplained') }} of New York's {{ r('causes.nyiso.list.size') }}, {{ r('causes.spp.list.unexplained') }} of SPP's, {{ r('causes.caiso.list.unexplained') }} of California's and {{ r('causes.ercot.list.unexplained') }} of Texas's, where the evidence fell short of the conditions for naming a line.
- **Limits on trade at California's borders get no dollars.** California ISO puts their cost into the price at the border, so this study lists them and can't say what they added at a hub.
- **Fuel prices are not checked.** When expensive gas raises every price, a spike reads as market-wide and the reason has to come from the monitor.
- **Temperature is coarse.** One city per zone, from a weather model's reanalysis instead of station readings.
- **Load forecast error needed an adjustment made after seeing results.** NYISO's published actual load runs {{ r('nyiso.q3.error_offset') }} above its day-ahead forecast in the typical hour, so forecast error is measured against that usual gap. The change is logged in the plan as made after the fact, and the as-published version is reported next to it on the site.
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
{% for s in sources %}| {{ s.name }} | {{ s.used_for }} | {{ s.terms }} |
{% endfor %}
State outlines: U.S. Census Bureau, through us-atlas. Charts on the site use D3.
