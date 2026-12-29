# Analysis plan

Written 2026-12-20, before any analysis code. The only data opened before writing this were sample
files used to learn each source's layout: column names, time stamp conventions, the sign of the
congestion column, and file posting times. No price distribution, spike count or spread was
computed first.

Rules for this document:

- Questions, definitions, thresholds and trading rules are fixed here before the code that answers
  them runs.
- A section for a later phase may be amended before that phase's analysis runs. Every amendment
  goes in the log at the bottom with a date and a reason.
- A change made after seeing results is marked "post hoc" wherever its result is reported.

## 1. What the project asks

1. Where and when do U.S. wholesale electricity prices spike, and what are the spikes made of?
2. How well does the day-ahead market predict the real-time price?
3. Can a forecasting model built on public data add anything to the day-ahead price?

Scope: 2021-01-01 through 2025-12-31, hubs and zones (no individual nodes), day-ahead and
real-time, seven markets: NYISO, ERCOT, PJM, MISO, SPP, CAISO, ISO New England. December 2020 is
loaded as warm-up for trailing baselines and is never reported.

## 2. Sources and what was confirmed

| Source | Used for | Access | Status on 2026-12-20 |
|---|---|---|---|
| NYISO MIS, `csv/realtime/` monthly zips (P-24A) | 5-minute real-time zonal prices | no account | confirmed |
| NYISO MIS, `csv/damlbmp/` (P-2A) | hourly day-ahead zonal prices | no account | confirmed |
| NYISO MIS, `csv/rtlbmp/` (P-4A) | hourly time-weighted real-time zonal prices | no account | confirmed |
| NYISO MIS, `csv/palIntegrated/` (P-58C) | hourly integrated real-time load by zone | no account | confirmed |
| NYISO MIS, `csv/isolf/` (P-7) | ISO zonal load forecast, six days per file | no account | confirmed |
| NYISO MIS, `csv/rtfuelmix/` (P-63) | 5-minute generation by fuel category | no account | confirmed |
| Open-Meteo historical weather API | hourly temperature at load centers | no key | confirmed |
| U.S. Census boundaries via us-atlas | state outlines for maps | public domain | used from Phase 1 |

Checked on 2026-12-21, at the start of Phase 2, with one small request to each:

| Source | Used for | Access | Status on 2026-12-21 |
|---|---|---|---|
| EIA Wholesale Electricity Market Portal, bulk CSV files (`eia.gov/electricity/wholesalemarkets/csv/`) | hourly day-ahead and real-time prices at hubs and zones for PJM, MISO, SPP, CAISO and ISO-NE; 5-minute prices for the Elliott days; hourly load; a second copy of NYISO and ERCOT prices to check against | no key | confirmed, with two limits. EIA stopped updating the files on 2025-06-24, so they end on 2025-06-22 or 2025-06-23. EIA publishes them as-is and they have missing hours. |
| ERCOT yearly settlement point price files (report types 13060 and 13061) | ERCOT hourly day-ahead and 15-minute real-time prices at hubs and load zones, every year | no account | confirmed |
| MISO daily market report files (`docs.misoenergy.org/marketreports/`) | MISO after June 2025 | no account | reachable, not yet loaded |
| SPP portal monthly files of hourly prices by settlement location | SPP after June 2025 and to fill missing days | no account | reachable, not yet loaded |
| CAISO OASIS (`PRC_LMP`, `PRC_INTVL_LMP`) | CAISO after June 2025 | no key | reachable, not yet loaded |
| ISO-NE daily hourly price reports | ISO-NE after June 2025 | no account | reachable, not yet loaded |
| SPP portal, `RePrice` folders | SPP's repriced real-time and day-ahead intervals, laid over EIA's copy | no account | confirmed |
| ERCOT hourly load archive (`ercot.com/gridinfo/load/load_hist`) | System and weather-zone load by hour, one spreadsheet per year | no account | confirmed |
| PJM Data Miner API | PJM after June 2025 | free account and key | needs a sign-up. Not registered yet, so PJM ends on 2025-06-22 until it is. |
| gridstatus (open-source Python package) | not used | | dropped. Every source above is read directly, which keeps the parsers and their tests in this repository. |
| EIA-930 hourly grid monitor | not used | free key | dropped. The portal files above already carry hourly load. |

No clean public file of NYISO zone boundaries was found, so maps show a point at each zone's main
load center on a state outline.

### NYISO file conventions (checked on sample months 2022-03 and 2022-11)

- Price columns: `LBMP`, `Marginal Cost Losses`, `Marginal Cost Congestion`, all in $/MWh.
- **Sign convention: LBMP = energy + losses - congestion.** NYISO publishes congestion with the
  sign flipped, so a negative value raises the price. Under this convention the implied energy
  price is the same in every zone to within $0.02. Under the opposite sign the zones disagree by
  up to $625. This project stores `congestion = -(published congestion)` so that
  `price = energy + losses + congestion` and a positive number always means "adds to the price."
- NYISO does not publish the energy component for zones. It is computed as
  `LBMP - losses + published congestion` and taken as the median across zones for each interval.
- 5-minute real-time rows are stamped at the **end** of the interval. Day-ahead, hourly real-time
  and load rows are stamped at the **start** of the hour.
- All stamps are Eastern prevailing time. Price files carry no time zone marker. On the fall-back
  day the 1 a.m. hour appears twice and the first occurrence is daylight time. Load and fuel mix
  files carry an EDT/EST column.
- Real-time files include extra rows stamped off the 5-minute grid (for example 14:02:18). These
  come from extra dispatch runs between the regular ones.
- The 15 names in the price files are the 11 load zones plus four proxy buses for neighboring
  areas (H Q, NPX, O H, PJM). Analyses use the 11 load zones.
- The load forecast file dated D is posted about 7:15 a.m. Eastern on D-1 and covers D through
  D+5. Day-ahead prices for D are posted about 9:30 a.m. on D-1. Both times were read from the
  HTTP Last-Modified headers of current files.

### Phase 2 file conventions (read from sample files on 2026-12-21, before any analysis)

Only layouts, column names, row counts and first and last time stamps were read. No price
distribution, spike count or spread was computed for any of the six new markets first.

- EIA files: three title lines, then a header. Each row has a UTC stamp at the **end** of the
  interval, the local start and end, the local date and the hour number. Each location has a
  price column and, where EIA carries them, congestion, energy and loss columns. MISO has no
  energy column. ERCOT has the price only.
- The stored time stamp is EIA's UTC stamp minus the interval length. Local time is derived from
  it, so clock-change days need no special handling for these files. The check on that is the
  NYISO comparison below, which covers every clock change in the window.
- EIA's server turns away requests whose client name it does not know. Requests to EIA go out
  under the HTTP library's own default name. Everything else keeps the project's name.
- ERCOT's own files are one spreadsheet per year. Each row has the delivery date, the hour ending
  (1 to 24), the 15-minute interval (real-time only), a repeated-hour flag for the fall clock
  change, the settlement point name and type, and the settlement point price. Settlement point
  prices include ERCOT's real-time scarcity adders. They have no congestion or loss parts.
- ERCOT comes from ERCOT's own files rather than EIA's because they add the load zones and cover
  all of 2025.

## 3. Storage

- Downloads are cached under `data/raw/` and never fetched twice. Each file's URL, size, SHA-256
  and download time go into `data/raw/manifest.json`.
- Parsed rows are written to `data/lake/<market>/<dataset>/year=YYYY/month=MM/part.parquet`.
- Every time stamp is stored in UTC as the start of its interval, with the interval length next
  to it. Local time is derived for reporting. An "operating day" is the local calendar day.
- Analysis queries run in DuckDB over the Parquet files.
- `data/` is not committed. Small pre-aggregated files for the site are.

## 4. Phase 1: NYISO

### Q1. Spikes: how often, where, when

**Primary definition (S1).** A 5-minute real-time interval in a zone is a spike when

    price >= max($200, 3 x baseline)

where baseline is the median of that zone's on-grid 5-minute real-time prices over the 30
operating days before the day in question.

Reasons:

- A percentile rule for each zone and month (for example the top 1%) labels the same share of
  intervals as spikes everywhere by construction. It cannot say which zones or months spike more,
  which is the question.
- A fixed dollar level alone confuses spikes with expensive fuel. In the winters of 2022 and 2025
  gas prices put ordinary downstate prices in the hundreds of dollars for days. The 3x condition
  moves the bar up when the usual price is high.
- A multiple alone fires on trivial prices when the usual price is near zero. The $200 floor
  stops that. $200 is several times the typical energy price in these years and is a round number
  chosen before looking.
- The baseline looks only backward, so a spike cannot raise its own bar.

**Severity tiers**, counted within S1: at least $500, at least $1,000.

**Robustness definitions**, reported next to S1 and never substituted for it:

- R1: price >= $200 (fixed level only).
- R2: price above the zone's 99th percentile for that calendar month. Used for composition
  comparisons only, since its frequency is fixed by construction.

**Events.** Spike intervals in the same zone are merged into one event when consecutive spike
intervals are at most 15 minutes apart. Reported for each event: start, length, peak price, mean
price.

**Hourly version (H1).** The same rule on hourly time-weighted real-time prices with a 30-day
trailing median of hourly prices. H1 is used wherever real-time is compared with day-ahead, and
for every cross-market comparison in Phase 2.

**Reported:** spike intervals and events by zone, year, month, hour of day and day of week; share
of all intervals; events per year; duration distribution; the same tables under R1.

Only on-grid intervals count. Off-grid rows are kept and flagged.

### Q2. Anatomy

For every S1 spike interval:

- energy, congestion and losses in dollars and as shares of the price, summarized by zone and
  year (mean and median).
- **Classification rule**, with T the zone's spike threshold on that day:
  - *system-wide*: energy >= T. The system energy price alone is at spike level.
  - *local congestion*: energy + losses < T. The zone is only in spike because of congestion.
  - *losses-tipped*: energy < T <= energy + losses. Expected to be rare.
- **Breadth:** the number of the 11 zones in spike at the same time stamp, as a distribution.
- **Which zones spike together:** an 11 by 11 table of P(zone j in spike | zone i in spike), and
  the Jaccard overlap for each pair.

Known limit, stated wherever this is reported: the split between energy and congestion depends on
NYISO's choice of reference bus. A different reference would move dollars between the two.

### Q3. Causes

Unit: zone-hour. Outcome: the hour contains at least one S1 spike interval.

Drivers, defined before looking:

- zone load, as a percentile rank within that zone over 2021 to 2025
- statewide load forecast error: (actual - forecast) / forecast, using the forecast file dated
  the operating day (posted the morning before)
- temperature at the zone's load center in degrees F, binned: below 20, 20 to 40, 40 to 75
  (base), 75 to 85, above 85
- hour block: 0-5, 6-9, 10-15, 16-20, 21-23 local
- season: winter (Dec-Feb), spring (Mar-May), summer (Jun-Aug), fall (Sep-Nov)
- fuel mix, statewide hourly average: wind share of generation, gas plus dual-fuel share, and the
  change in wind output from the previous hour

Method:

1. Spike rate by bin of each driver, with the ratio to the base bin.
2. One pooled logistic regression with zone and year fixed effects and standard errors clustered
   by operating day. Odds ratios with 95% intervals.
3. These are associations. Nothing here is called a cause without that caveat.

**Did the day-ahead price see it coming?** For each zone-hour that is an H1 spike in real time:

- *day-ahead hit*: the day-ahead price for that hour was also at or above the H1 threshold.
- *elevated*: the day-ahead price was above the 90th percentile of that zone's day-ahead prices
  over the prior 30 days. Chance would be about 10%.
- the median ratio of day-ahead to real-time price in spike hours.
- the reverse error: hours where day-ahead was at or above the threshold and real-time was not.
  Together these give recall and precision of the day-ahead price as a spike warning.

### Q4. Convergence

Spread = day-ahead minus real-time (hourly time-weighted), by zone and local hour.

- Mean, median, standard deviation, mean absolute spread, share of hours with day-ahead above
  real-time; by zone, hour, year and season.
- Test of mean = 0 for each zone: Newey-West standard error on the series of daily mean spreads,
  7 lags.
- Zone by hour grid (264 cells): the same test in each cell, with Benjamini-Hochberg control of
  the false discovery rate at 5% across the grid. Only cells that survive are called nonzero.
- The spread in H1 spike hours against all other hours.

### Q5. Data quality

Each check writes to `data/quality/nyiso_exceptions.csv` with what was found and what was done.

| Check | Action fixed in advance |
|---|---|
| Missing on-grid intervals (expect 288, or 276 and 300 on clock-change days) | Left missing, never filled. Zone-days missing more than 12 intervals are flagged. |
| Duplicate (time, zone) rows after clock-change handling | Identical rows: keep one. Different values: keep the last in file order and log both. |
| Clock changes | First repeated 1 a.m. hour is daylight time. Every year must show one 23-hour and one 25-hour day. |
| Off-grid rows | Kept and flagged, excluded from interval counts. |
| Price caps and floors | Every price at or beyond +/- $1,000 is logged. Nothing is clipped or removed. |
| Component check | Implied energy must agree across zones within $0.03 (three rounded numbers). Exceptions logged. |
| 5-minute against hourly | The mean of on-grid 5-minute prices is compared with NYISO's hourly time-weighted price. Hours differing by more than $1 are logged. |
| Load | Missing hours and non-positive loads logged. Missing forecast files logged. |
| Revisions | The first download cannot see revisions. Each file's checksum is stored, and a refresh that finds a changed file logs it. |

## 5. Phase 2: seven markets on one footing

### Q6. Comparison

- Locations: each market's main trading hubs plus its load zones. The list is fixed at the start
  of Phase 2 once each source is confirmed, and logged below.
- Resolution: hourly, day-ahead and real-time, in each market's local prevailing time.
- Spikes: rule H1, identical in every market.
- Measures: H1 spike hours per 1,000 hours; standard deviation of the hourly real-time price;
  mean absolute hour-to-hour change; 99th percentile minus median; mean and mean absolute
  day-ahead minus real-time spread with the same Newey-West test; all by year and season.
- Market-level numbers are the equal-weighted mean across that market's locations, with the main
  hub reported next to it.
- Known limit: ERCOT has no loss component and prices scarcity through an adder, and price caps
  differ by market ($9,000 in ERCOT until 2022, then $5,000). The comparison says so where it
  matters.

Fixed on 2026-12-21, after the sources were confirmed and before any comparison was run:

| Market | Locations | Reference location | Market clock |
|---|---|---|---|
| NYISO | the 11 load zones of Phase 1 | Hudson Valley (zone G) | Eastern |
| ERCOT | 5 hubs (Houston, North, South, West, Panhandle) and 8 load zones (AEN, CPS, Houston, LCRA, North, Rayburn, South, West) | North Hub | Central |
| PJM | 12 hubs and 21 zones as EIA lists them | Western Hub | Eastern |
| MISO | 8 hubs (Arkansas, Illinois, Indiana, Louisiana, Michigan, Minnesota, Mississippi, Texas) | Indiana Hub | Eastern Standard Time all year |
| SPP | North Hub and South Hub | South Hub | Central |
| CAISO | NP-15, SP-15 and ZP-26 | SP-15 | Pacific |
| ISO-NE | the Internal Hub and 8 load zones | Internal Hub | Eastern |

- Averages that a source publishes next to its locations are left out: PJM Total, and ERCOT's
  hub average and bus average.
- MISO runs its market on Eastern Standard Time with no daylight time. Its operating day and local
  hour follow that clock. Every other market uses its prevailing local time.
- Hourly real-time price: the source's own hourly price where it publishes one (NYISO, PJM, MISO,
  ISO-NE). Where it does not, the plain mean of the settlement intervals in the hour: ERCOT's four
  15-minute prices, SPP's and CAISO's twelve 5-minute prices. An hour with fewer than half of its
  intervals is dropped and counted in the quality log.
- CAISO runs a 15-minute and a 5-minute real-time market. This study uses the 5-minute one, the
  nearest match to the 5-minute dispatch behind the other markets' real-time prices.
- Window: 2021-01-01 through the last operating day on which every market has both a day-ahead and
  a real-time price. That date is computed from the data and registered. While PJM ends in June
  2025 the window ends there for all seven, and 2025 is labeled a part year.
- A location-hour enters a spread only when both prices exist. Missing hours are never filled.
- EIA's files have runs of missing days, the longest about ten weeks in the summer of 2023, while
  NYISO and ERCOT have none. So every market-level measure is computed a second time on only the
  days when all seven markets have a full day of both prices at their reference locations, and
  the two versions are reported side by side.
- EIA's files hold the prices each operator published first. SPP later repriced some intervals and
  posts each repriced interval as a file. Those values replace EIA's, latest revision first. The
  other operators' corrections are not in EIA's files, and the two second-source checks below
  measure how much that matters.
- Rates are per 1,000 hours that have a real-time price and a defined baseline.
- The Newey-West test is run per market on the daily mean spread at the reference location and on
  the daily mean across the market's locations. Seven markets by two series is 14 tests, with
  Benjamini-Hochberg at 5% across them.

Quality checks for the new markets, with the action fixed in advance:

| Check | Action |
|---|---|
| Missing hours per market, location and price | Left missing, counted and reported. Days missing entirely are listed. |
| Duplicate (time, location) rows | Identical rows: keep one. Different values: keep the last in file order and log both. |
| Prices at or beyond +/- $1,000 | Logged. Nothing is clipped or removed. |
| Parts against price, where a source gives energy, congestion and loss | Rows where price differs from the sum of its parts by more than $0.03 are logged. |
| Second source, NYISO | EIA's hourly NYISO prices against this project's NYISO store, every zone and hour. Share within $0.01 and the largest difference are reported. |
| Second source, ERCOT | EIA's ERCOT hub prices against ERCOT's own files, every hub and hour. Same two numbers. |

### Q7. Case studies

- Winter Storm Uri, ERCOT, 2021-02-10 through 2021-02-20.
- Winter Storm Elliott, PJM and NYISO, 2022-12-22 through 2022-12-26.

For each: prices at the finest resolution the source has, load, temperature at load centers,
which zones were hit and in what order, and what the day-ahead market cleared for those hours the
day before. Captions describe what the data show. Explanations of why come from the operators'
and regulators' published reports and are cited.

Fixed on 2026-12-21, before either window was opened:

- Resolution: ERCOT's 15-minute settlement point prices for Uri. EIA's 5-minute PJM prices and
  this project's 5-minute NYISO prices for Elliott.
- A location is "hit" at its first interval at or above the spike threshold of Q1, computed from
  that location's own prior 30 days. Order is by that first time.
- Reported for each location: first hit, hours at or above the threshold, hours at or above
  $1,000 and at or above $5,000, the peak and when, and the mean real-time and day-ahead price
  over the window.
- For Uri, hours at or above $8,900 are counted as hours at the cap. ERCOT's cap was $9,000 and
  settlement point prices sit a little above or below it.
- Day-ahead for each hour is the price cleared the day before for that hour. The gap is day-ahead
  minus real-time, as in Q4.
- Load is each operator's hourly load as EIA republished it (NYISO's from this project's store).
  During Uri much of the demand was cut off, so the load series is what was served, and the page
  says so.
- Temperature is Open-Meteo's hourly ERA5 value at fixed cities: Dallas, Houston, San Antonio and
  Austin for Uri; Chicago, Columbus, Pittsburgh, Philadelphia, Washington and Richmond for PJM;
  the Phase 1 load centers for New York.
- The replay steps through the window one hour at a time, each location colored by its mean
  real-time price in that hour on one fixed color scale per case.

## 6. Phase 3: model against the market

### Q8. Forecasts

Target: hourly real-time price for every hour of operating day D, by market and location.

Information rule: a feature may be used only if it was published before that market's day-ahead
bidding deadline on D-1. Each feature carries its publication time, and a test asserts
publication < deadline for every row.

| Market | Day-ahead deadline on D-1 (local prevailing time) | Checked on 2026-12-21 against |
|---|---|---|
| NYISO | 5:00 a.m. Eastern | Phase 1 |
| PJM | 11:00 a.m. Eastern | PJM's notice of the move from 10:30 to 11:00 |
| ISO New England | 10:30 a.m. Eastern | ISO-NE's 2020 filing moving the cutoff from 10:00 to 10:30 |
| MISO | 10:30 a.m. Eastern | FERC's December 2015 order on MISO's day-ahead timeline |
| SPP | 9:30 a.m. Central | trade press report of the committee vote that set it |
| ERCOT | 10:00 a.m. Central | ERCOT's day-ahead market training slides |
| CAISO | 10:00 a.m. Pacific | CAISO tariff section 30 |

The plan first listed MISO at 10:30 a.m. Eastern Standard all year. FERC's order gives the deadline
in prevailing time, so on MISO's standard-time clock it is 10:30 a.m. in winter and 9:30 a.m. while
daylight time is in effect. The earlier time is used for those months. The other six were
confirmed as first written. None of these was read from an operator's current manual page, which
the plan had promised. The MISO and CAISO pages tried would not load, so the sources in the table
stand in.

Features:

- calendar: hour, day of week, month, holiday flag
- prices: real-time and day-ahead prices through the last hour published at least one hour before
  the deadline; day-ahead prices for D-1; trailing means and volatility
- load: the newest ISO load forecast for D posted before the deadline. For NYISO that is the file
  dated D-1, since the file dated D posts after the 5 a.m. deadline. Recent actual load.
- weather: observed temperatures up to the deadline. Archived weather forecasts are not available
  free for all of 2021 to 2025, so the ISO load forecast stands in for the weather forecast.
  Observed weather for day D is never a feature in the headline model.

Models (LightGBM, settings fixed here, no tuning on test data): 400 trees, learning rate 0.05,
31 leaves, minimum 50 rows per leaf, row and column sampling 0.8, fixed seed.

- M-price: quantiles of the real-time price (5, 10, 25, 50, 75, 90, 95%) and its mean, made
  before the day-ahead price is known.
- M-spread: mean and the same quantiles of (real-time minus day-ahead), made before the deadline.
- M-prob: probability that real-time minus day-ahead exceeds $0, exceeds +$10, and is below -$10.

Walk-forward: train on everything before the test month, predict the month, add it, repeat. First
test month 2022-01, last 2025-12.

Fixed on 2026-12-21, before any model was fit. Only the stored tables' column names, row counts and
date ranges were read first.

**The number being forecast.** The real-time premium: real-time price minus day-ahead price, in
$/MWh, for one location and hour. It is the Q4 spread with the sign turned around, so a positive
premium means real time came in above day-ahead.

**When each input counts as public.** These are assumptions, each chosen to be late.

| Input | Counted as public |
|---|---|
| Day-ahead price for operating day X | at the start of day X. It is posted the afternoon before. |
| Real-time price, load or temperature for one hour | at the end of that hour. A feature may use it only if the hour ended at least one hour before the deadline. |
| NYISO load forecast file dated F | at noon on F-1. The files were seen posting about 7:15 a.m. |

The deadline for operating day D is the market's deadline on D-1. The feature builder returns, next
to every feature, the time its newest input became public, and refuses to finish if any of those
times is at or after the deadline. A second test changes every stored value that became public at
or after the deadline and checks that the features for D do not move.

**Inputs by market.** New York has load, a load forecast and temperature in the store. The other
six markets have prices only.

- *Prices model*, all seven markets: calendar and prices.
- *Full model*, New York only: the prices model plus load forecast, recent load and temperature.
- The headline model is the full model in New York and the prices model in the other six. New
  York's prices model is reported next to its full model to show what the missing inputs are worth.

Features of the prices model, for location L, operating day D and local hour h:

- calendar: hour, day of week, month, U.S. federal holiday flag, and the location itself
- day-ahead prices for D-1: the price in hour h, and the day's mean, highest and lowest
- real-time prices for D-2: the price in hour h, and the day's mean and highest
- the premium on D-2: in hour h, and the day's mean
- the morning of D-1, over the hours that ended at least one hour before the deadline: mean
  real-time price, mean premium, and the last real-time price
- trailing, ending D-2: mean premium in hour h over 7 and 30 days; mean premium over all hours for
  7 and 30 days; standard deviation of the hourly premium over 30 days; mean real-time price over
  30 days; highest real-time price in 7 days. Mean day-ahead price over the 7 days ending D-1.
- the market around it: the mean across the market's locations of the D-1 day-ahead mean, of the
  D-2 mean premium and of the D-1 morning real-time mean, and this location's D-1 day-ahead mean
  minus the market's

Added in the full model:

- the zone's forecast load for hour h of D, its forecast peak and mean for D, and the change from
  the same file's forecast for hour h of D-1. The file is the newest one dated D-1 or earlier.
- the statewide forecast for hour h of D and its peak for D
- actual zone load on D-2 in hour h and at its peak, the statewide peak on D-2, and the forecast
  peak for D divided by the actual peak on D-2
- temperature at the zone's load center: on D-2 in hour h and the day's mean, highest and lowest,
  and on the morning of D-1 the mean and the last reading before the cutoff

Fuel mix is not a feature. The plan's list did not include it.

A day with a repeated hour (the fall clock change) gives both hours the same values for anything
looked up by hour. A day with a missing hour leaves that lookup empty. LightGBM handles empty
values itself, and nothing is filled.

**Test months.** 2022-01 through 2025-12 for New York and ERCOT. 2022-01 through June 22, 2025 for
the other five, where EIA's files end.

**Training cut.** The test period is cut into three-month blocks starting in January 2022. The
models that predict a block are trained on operating days up to two days before the block starts.
The last day before the block is left out because its real-time prices are not known when the
block's first forecast is made. The inputs to each day's forecast still update every day. Only the
fitted models wait three months.

**Models.** One model per market and target, pooled across that market's locations with the
location as a categorical input.

- M-price is fit for the mean and the median only. Q9 scores nothing else from it, and the other
  six quantiles would add about a third to the run time.
- M-spread is fit for the mean and all seven quantiles. The seven predictions for a row are sorted
  so they never cross.
- M-prob is fit as written.
- LightGBM 4.6.0, with the plan's settings plus `deterministic` and column-wise histograms so the
  same data gives the same model. Version 4.7.0 crashes on this machine when a label is set.
- The mean models minimize squared error. No target is clipped or transformed. A handful of
  extreme hours can dominate such a fit, and that is reported as it comes out.

Predictions are stored so that scoring and the trading test can be rerun without refitting.

### Q9. Benchmark

| Forecast | Model | Market benchmark |
|---|---|---|
| Real-time price, point | M-price mean and median | the day-ahead price |
| Real-time price, point | day-ahead price + M-spread mean | the day-ahead price |
| Quantiles | day-ahead price + M-spread quantiles | day-ahead price + trailing 365-day empirical quantiles of the spread |
| Probabilities | M-prob | trailing 365-day base rate of the event for that location |

Scores: MAE and RMSE for points, pinball loss for quantiles, log loss and Brier score for
probabilities, and reliability curves in ten equal-count bins.

**Decision rule, fixed now.** The model "adds to the market" in a market only if both hold:

1. day-ahead + M-spread has lower MAE than the day-ahead price alone, by a Diebold-Mariano test on
   daily loss differences (Newey-West, 7 lags), p < 0.05 after Benjamini-Hochberg across the seven
   markets;
2. the Brier skill score of M-prob for "real-time above day-ahead" is above zero with a
   day-block bootstrap 95% interval that excludes zero.

Anything else is reported as "no measurable improvement over the day-ahead price." A loss is
reported as plainly as a win.

**Tripwire.** If MAE improves on the day-ahead price by more than 10%, or the backtest Sharpe is
above 3, the result is treated as a bug until time stamps, publication times and joins have been
audited, and the audit is written up.

Fixed on 2026-12-21, before any model was fit:

- Scores pool every location and hour of a market's test months. A day's loss is the mean over that
  day's location-hours, and days are the unit for every test and interval.
- The Diebold-Mariano p-value is two-sided. Rule 1 also needs the model's MAE to be the lower one.
- Trailing benchmarks use the 365 days ending D-2 for the same location and need at least 180 days.
  The quantile benchmark is the day-ahead price plus that window's quantiles of the premium. The
  probability benchmark is that window's share of hours in which the event happened.
- Pinball loss is the mean over the seven quantiles. The share of outcomes inside the 5% to 95% and
  25% to 75% bands is reported next to it.
- Probabilities are clipped to between 0.000001 and 0.999999 before the log loss.
- The Brier skill score is one minus the model's Brier score over the benchmark's. Its interval
  comes from 2,000 resamples of whole days with a fixed seed.
- Rule 2 and the Benjamini-Hochberg step use each market's headline model.
- Reported next to the rule and not part of it: the MAE of the day-ahead price plus M-spread's
  median. The median is the forecast that minimizes absolute error, so it shows whether a miss by
  the mean comes from the model or from the choice of the mean.

### Q10. Virtual trading test

All rules fixed here before any backtest runs.

- Trades: one-hour virtual positions at hubs and zones. *Buy day-ahead, sell real-time* earns
  (real-time - day-ahead) per MWh. *Sell day-ahead, buy real-time* earns the reverse. Positions
  are assumed to clear at the published prices with no effect on them.
- Signal: M-spread's predicted mean spread, made before the deadline.
- Entry: trade the direction of the predicted spread when |predicted spread| - cost >= $2.00.
- Cost: $1.00 per MWh on every trade, covering market fees, uplift charges and the cost of posted
  collateral. Sensitivity runs at $0.50 and $2.50 are reported and never promoted to the headline.
- Sizing: quarter Kelly. MWh = 0.25 x bankroll x (predicted edge after cost) / variance, where
  variance is that location's realized spread variance over the 60 days ending D-2, with the
  standard deviation floored at $5.
- Limits: 25 MWh per location-hour; 50 MWh per market-hour across locations, scaled down pro
  rata. Bankroll starts at $100,000 and is taken as of the end of D-2. Trading stops for good if
  the bankroll reaches zero.
- Period: the walk-forward test months only.
- Reported: net profit, annualized Sharpe ratio of daily profit, worst peak-to-trough drawdown in
  dollars and percent, hit rate, trade count, MWh, and profit per MWh; in total and by market.
- **Shuffle test.** Within each location the model's daily signal vectors are reassigned to
  random operating days, 1,000 times, and the same rules are run. This keeps each location's mix
  of buys and sells but breaks any link to the right day. The real result is reported as a
  percentile of that distribution. The rule is called profitable only if net profit is positive
  and above the 95th percentile of the shuffles.
- A second check runs the full backtest on synthetic prices where the spread is pure noise. It
  must find nothing.

Fixed on 2026-12-21, before any backtest ran:

- The signal is each market's headline model.
- One bankroll of $100,000 is shared by all seven markets. Every position for operating day D, in
  any market, is sized from the bankroll after the profit of day D-2.
- Variance is the sample variance of the location's hourly premium over the 60 operating days
  ending D-2. A location with fewer than 30 of those days is not traded.
- The edge after cost is the size of the predicted premium minus the cost. A trade needs an edge of
  at least $2.00. MWh is 0.25 x bankroll x edge / variance, cut to 25 MWh for the location-hour,
  then scaled down so the market-hour total is at most 50 MWh.
- Profit per MWh is the premium in the direction traded, minus the cost. An hour with either price
  missing is not traded.
- The Sharpe ratio is the mean of daily profit over its standard deviation, times the square root
  of 365. A day with no trade counts as zero.
- Drawdown is measured on the bankroll, in dollars and as a share of its peak.
- Hit rate is the share of traded location-hours that made money after cost.
- In the shuffle test a day's signal is its 24 values by local hour. A location's days are
  permuted among its own test days with a fixed seed.
- The noise check and a second check with a planted, predictable premium run as tests. The first
  must find nothing and the second must find the planted edge, which shows the test can see one.
- Every position is assumed to clear at the published price at any hub or zone. Each market has
  its own rules on where virtual bids are allowed, and those are not modeled.

## 7. Phase 4: live site

Everything in this section was fixed on 2026-12-21, after the sources below were confirmed and
before any price after a market's test period was loaded or any live number was computed.

### Sources for the daily update

EIA's portal stopped updating on 2025-06-24, so the update reads each operator's own files. Each
was checked on 2026-12-21 with a request for yesterday and one for a day in June 2025.

| Market | Day-ahead | Real-time | Access |
|---|---|---|---|
| NYISO | `csv/damlbmp/YYYYMMDDdamlbmp_zone.csv` | `csv/rtlbmp/YYYYMMDDrtlbmp_zone.csv`, NYISO's own hourly price. NYISO keeps a daily file for about ten days. Older days are read from the same files inside its monthly zip. | no account |
| ERCOT | settlement point price display page `YYYYMMDD_dam_spp.html` | `YYYYMMDD_real_time_spp.html`, 15-minute | no account |
| MISO | `marketreports/YYYYMMDD_da_expost_lmp.csv` | `YYYYMMDD_rt_lmp_final.csv`, and `YYYYMMDD_rt_lmp_prelim.csv` until the final file is posted | no account |
| SPP | `By_Day/DA-LMP-SL-YYYYMMDD0100.csv` | the day's `RTBM-LMP-DAILY-SL` file, or its 288 five-minute files while that is not posted. Closed months come from SPP's monthly files of hourly prices. | no account |
| CAISO | OASIS `PRC_LMP`, day-ahead market | OASIS `PRC_INTVL_LMP`, the 5-minute market | no key |
| ISO-NE | `da-lmp/WW_DALMP_ISO_YYYYMMDD.csv` | `rt-lmp/lmp_rt_final_YYYYMMDD.csv`, and `lmp_rt_prelim_YYYYMMDD.csv` until the final file is posted | no account |
| PJM | not updated | not updated | PJM's API needs a free account. Until a key exists PJM stays at 2025-06-22 and the live page says so. |

The requests were made from a desktop. They have not been made from a GitHub runner, and an
operator that turns away cloud addresses would show up on the first scheduled run.

### Q11. The daily update

- **What updates.** The study's scope stays 2021 through 2025 and none of its registered numbers
  is recomputed. The daily job adds a second set of numbers, the live ones defined under Q12, in
  their own registry file. `RESULTS.md` lists both and the site's number check reads both.
- **The live store** is the folder `live/`, committed to the repository so the job can read
  history on a clean runner. It holds hourly day-ahead and real-time prices for the six updated
  markets at the locations of Q6: one file per market up to the day the store was first built,
  then one small file per market and operating day. It also holds every stored forecast: the
  mean premium, its 5%, 50% and 95% quantiles, and the probability that real-time comes in above
  day-ahead, which are the numbers Q12 reports.
- **History.** Up to the end of each market's Q9 test period the store holds the same hourly
  prices the models of Q8 were fit on. After that it holds the operator's files: from 2025-06-23
  for MISO, SPP, CAISO and ISO-NE, and from 2026-01-01 for NYISO and ERCOT.
- **Hourly prices** follow Q6. ERCOT hours are the mean of four 15-minute prices, SPP and CAISO
  hours the mean of twelve 5-minute prices, and NYISO, MISO and ISO-NE publish an hourly price.
- **Overlap check.** Before the switch, the operator's files are read for 2025-06-01 through
  2025-06-22, where EIA's copy also exists, for the four markets that change source. Registered
  for each: the share of location-hours where the two agree within $0.01 and the largest gap.
  The same check compares SPP's monthly hourly file with the mean of its 5-minute prices, and
  the daily files of NYISO and ERCOT with their archive files for December 2025.
- **Preliminary and final prices.** MISO and ISO-NE post a preliminary real-time price the next
  morning and a final one some days later. The job stores the preliminary price and replaces it
  with the final one when that appears, looking back ten days. Every other series is kept as
  first published.
- **Schedule.** Once a day at 15:30 UTC. Each run fetches every day from the last complete one in
  the store through yesterday, plus today's day-ahead prices, so a missed run is made up by the
  next. A market whose files cannot be read is skipped for that run and keeps its last day.
- **Nothing is filled.** A missing hour stays missing. (Amended 2026-12-21: a NYISO real-time day that no
  hourly file holds is built from NYISO's own 5-minute prices. See the amendment log.)

### Q12. "Yesterday on the grid"

"Yesterday" is, for each market, the latest operating day on its own clock with at least 23 hours
of both prices at its reference location. The page prints each market's date.

For each market and that day:

- **Average price.** The mean of the day's hourly real-time prices at the reference location, with
  the mean day-ahead price next to it.
- **Largest spike.** Rule H1 from Q6 on every location of the market: an hour is a spike when its
  real-time price is at or above the larger of $200 and three times the location's median price
  over the prior 30 days. Reported: how many location-hours spiked and the highest of them. On a
  day with none, the highest hourly price in the market is shown as the day's high, not as a spike.
- **Forecast against outcome.** The Q8 prices model, on the Q8 schedule: refit every three months
  on operating days up to two days before the block, with the same check that every input was
  public before the market's bidding deadline on the day before. New York uses the prices model
  here, because the fuller model's load and weather inputs are not part of the daily update.
  Reported for the day, over all of the market's locations: the mean absolute error of the
  day-ahead price, the same for day-ahead plus the model's mean premium, and the share of hours in
  which the model's call on direction (above day-ahead when its probability is at least one half)
  was right. The chart shows the reference location hour by hour: day-ahead, day-ahead plus the
  predicted premium with its 5% to 95% range, and the real-time price.
- **When a forecast is made.** The forecast for an operating day is made on the first run that has
  the previous day's real-time prices, which is normally the morning of the operating day itself.
  It is stored with the time it was made and is never overwritten, including when a preliminary
  price it used is later replaced. Forecasts for days before the store was first built were made
  in one pass by the same walk-forward function and are marked as such.

**Running tally.** Each market also shows the same measures from the first day after its Q9 test
period through yesterday: days scored, mean absolute error of day-ahead and of day-ahead plus the
model's mean premium, the percent change, the number of days on which the model's error was the
lower one, the share of outcomes inside the 5% to 95% range, and the Brier skill of the direction
probability against the trailing-year base rate of Q9. These prices were not loaded until Q9 and
Q10 were finished and registered, so the tally is an out-of-sample extension of Q9. It is
descriptive: no test and no decision rule is attached, and the Q9 verdict stands whatever it
shows. The tripwire of Q9 applies. If the tally shows the model cutting the day-ahead error by
more than 10% over 30 days or more, the code is audited for look-ahead before the page is
published.

## 8. Reporting rules

- Every number in the README and on the site is registered in `RESULTS.md` with the function that
  produced it. The site build fails on a number that is not registered.
- Nulls are reported as plainly as positives. "Beats the market" is used only if the decision rule
  in Q9 is met.
- All charts carry units on each axis and a source line.

## 9. Extension, added 2026-12-22

Everything in this section was written after the results of sections 4 to 7 were known, and after
the daily update had already scored the model on the days the extension covers. Each rule below
was fixed before any number it produces was computed. The results of sections 4 to 7 stay as they
were registered.

### Source terms

Each source's terms of use were read on 2026-12-22. An operator's own files are used only where
its terms allow republication or do not restrict it.

| Source | What its terms say | Used for |
|---|---|---|
| NYISO | Silent on reuse of its data files. Grants no license and names no restriction on data. | Own files, all dates |
| ERCOT | Public data may be used, reproduced and redistributed in compilations, charts and analyses. | Own files, all dates |
| SPP | Copying and distribution allowed with citation for non-commercial use. | Own files after June 22, 2025, and gaps before |
| CAISO | Material may be used if CAISO is credited and notices are kept. | Own files after June 22, 2025, and gaps before |
| MISO | Bars reproducing, distributing or making derivative works of site content, and bars scripted access. | Not used. EIA's copy only |
| ISO-NE | Says duplication or non-personal use of its content may violate copyright. Grants no permission. | Not used. EIA's copy only |
| PJM | Data Miner data may not be redistributed by non-members. | Not used. EIA's copy only |
| EIA | Public domain. Asks for a source line with a date. | PJM, MISO, SPP, CAISO, ISO-NE prices to June 22, 2025; hourly demand and demand forecasts |
| Open-Meteo | Data under CC BY 4.0. The free service is for non-commercial use. | Temperature |

MISO's and ISO-NE's own files had been read by the daily update since it was built. They are
taken out: the daily update covers NYISO, ERCOT, SPP and CAISO, and the days, checks and tallies
that came from MISO's and ISO-NE's own files are removed. PJM, MISO and ISO-NE end on
June 22, 2025, where EIA's copy ends.

### The four-market window (Q6 and Q9 again)

- **Markets.** NYISO, ERCOT, SPP and CAISO, the four whose own files may be used.
- **Window.** January 1, 2021 to the end of the last complete month the four operators' files
  cover. That is November 30, 2026 if every reference location has a full day of both prices on
  that day.
- **Prices.** The study's prices up to where each market's part of the study ended (December 31,
  2025 for NYISO and ERCOT, June 22, 2025 for SPP and CAISO), and the operator's own daily files
  after that, read by the daily update's parsers. New York's July 2026 days come from the
  5-minute rule of amendment 21.
- **Gaps before June 22, 2025.** Where EIA's copy has no price for an hour, SPP's own archive and
  CAISO's OASIS service are asked for it. Only missing hours are filled. A price EIA has is never
  replaced. CAISO's service answers for about the last three years only, so older gaps stay. As a
  check, the operator's values are compared with EIA's on the hours of the fetched days and
  months that EIA does have.
- **Comparison.** Rule H1, the Q6 measures and the Newey-West tests exactly as in Q6, with the
  false discovery rate controlled across the four markets' tests.
- **Model.** The same models, inputs, settings, three-month refits, scores and decision rule as
  Q8 and Q9. Each market's headline model is the one named in Q8: New York's full model and the
  prices model elsewhere. The test period is January 1, 2022 to the end of the window.
- **Reproduction check.** NYISO's and ERCOT's prices are unchanged up to December 31, 2025, so
  their forecasts for that period must come out identical to the stored ones. The count is
  registered.
- **How it is shown.** The four-market window is the main result. The seven-market comparison to
  June 22, 2025 and its model scores stay on the pages as a second table, unchanged. Every number
  says which window it is from.
- **The daily tally** starts the day after the window ends, in all four markets.

### A second trading run (Q10 again)

The planned run stays exactly as recorded. A second run is added after seeing its result. Its
rules, fixed before it was run:

- The same signals, the same seven markets and test period, the same $1.00 per MWh cost, the same
  entry rule (a predicted gap of at least $2.00 after cost) and the same rule on which locations
  can be traded.
- **Risk per day.** The risk of a position is its MWh times that location's standard deviation of
  the hourly gap over the 60 days ending D-2, floored at $5. Each day's positions are sized so
  that their risks add up to 1% of the bankroll. The day's risk is split among its trades in
  proportion to edge over variance, the shape the planned rule used.
- **Exposure cap.** The day-ahead value of the energy traded in a day, MWh times the size of the
  day-ahead price summed over trades, may not exceed 100% of the bankroll. Positions are scaled
  down pro rata when it would.
- **Bankroll.** $100,000 at the start, shared by all markets, and known as of the end of D-2, as
  in the planned run. Trading stops for good when that bankroll is at or below zero.
- **Shuffle test.** The same 1,000 reassignments of each location's daily signals, run through
  these rules.
- Reported next to the planned run, with both bankroll paths on one chart. It is labeled as added
  after the result and is never the headline.

### An exploratory model (Q8 and Q9 again)

A second model with more inputs, added after the results were known. It changes nothing in the
preregistered result and is labeled exploratory wherever it appears. Fixed before any of its
scores were computed:

- **Markets and periods.** All seven markets, each over the prices this study holds for it: the
  four-market window for NYISO, ERCOT, SPP and CAISO, and through June 22, 2025 for PJM, MISO and
  ISO-NE.
- **Inputs.** Every input of the market's headline model, plus the three groups below. One run,
  with the settings, refits and scoring of Q8 and Q9, and no tuning.
- **Load.** Hourly demand of the market's balancing authority from Form EIA-930 (NYIS, ERCO, PJM,
  MISO, SWPP, CISO, ISNE), as reported. A value at or below zero or above 250,000 MW is treated
  as missing: no U.S. balancing authority has served that much, and the files hold a few values in
  the millions and billions (seen when the files were first read, before any model was fit). EIA
  requires each hour within 60 minutes of its end, so an hour counts as public one hour after it
  ends. Inputs: the same hour two days back, that day's
  peak and mean, the mean of the morning hours of the day before that were public before the
  deadline, and the mean of the seven days ending two days back.
- **The operator's load forecast.** The day-ahead demand forecast each operator reports on Form
  EIA-930. EIA receives the forecast for a day on the morning of that day (due 7 a.m. Eastern) and
  says it is typically out by 11 a.m. Eastern, so a day's forecast counts as public at noon
  Eastern on that day. The forecast for the day being predicted is therefore never an input. The
  inputs are the peak and mean of the newest day's forecast that was public before the deadline
  (the day before in CAISO, two days before elsewhere), and the forecast's error two days back:
  actual over forecast, as a mean over the day and at the peak hour, and its seven-day mean.
- **Temperature.** Open-Meteo's archive of past GFS forecasts (Previous Runs API, 2 m temperature
  as forecast 48 hours ahead) at three cities per market, averaged. A value comes from the newest
  six-hourly run that started at least 48 hours before the hour, and counts as public six hours
  after that run started. Inputs: the forecast for the hour, the day's forecast mean, high and
  low, the change in the forecast mean from the day before, and the forecast mean against its
  mean over the prior 30 days. The archive starts on March 25, 2021. Earlier rows have no value.
- **Cities.** NYISO: New York City, Albany, Buffalo. ERCOT: Dallas, Houston, San Antonio. PJM:
  Philadelphia, Chicago, Washington. MISO: Minneapolis, Indianapolis, New Orleans. SPP: Oklahoma
  City, Kansas City, Omaha. CAISO: Los Angeles, San Francisco, Fresno. ISO-NE: Boston, Hartford,
  Portland.
- **The same look-ahead check.** Every input carries the time it became public, and the build
  stops if any value was public at or after the market's deadline.
- **Scoring.** The same scores against the day-ahead price, on the same rows as the headline
  model, with the Diebold-Mariano test. The 10% tripwire applies. Whatever it finds is reported.
- **Limits known in advance.** EIA's files hold revised values and no publication times, so the
  rule above rests on EIA's reporting deadlines. The 48-hour temperature forecast is older than
  the one a trader would have had at the deadline.

## 10. Why prices spiked, added 2026-12-28

Sections 4 to 9 say what prices did, and they say plainly that they do not show why. This section
asks why, for the biggest spikes in New York, SPP, Texas and California, and then checks the
answers against what each market's official monitor published. It was written after every result
in sections 4 to 9 was known, and it changes none of them. Its own rules were fixed before any
spike was explained, apart from the two worked examples below.

### What had been seen before this was written

All of it on 2026-12-28, in tests of whether the method could work:

- **New York, June 2025.** How well line costs explain each zone's congestion in 5-minute prices,
  with half the hours hidden, with June 24 hidden, and with June 23 to 25 hidden. Long Island
  scored an R-squared of 0.89 or better every time. New York City and the zones just north of it
  scored 0.93 or better until all three days were hidden, and below zero then. North, Mohawk
  Valley and Genesee scored 0.37 or worse with June 24 hidden.
- **New York, August 2021.** The same scores with each day hidden in turn, at penalties of 5, 50
  and 500. Ten of the eleven zones scored 0.93 or better, and the penalty made almost no
  difference.
- **Long Island on June 24, 2025, in full:** the split of the record price, the dollars by line,
  the operator's log, reserve prices, and the circuits that went out that evening.
- **SPP on December 13, 2026, in full:** hub prices and their parts, line costs, reserve prices.
- **California, December 1 to 26, 2026.** One fit at SP-15: 0.99 with hours hidden, 0.57 on days
  after the ones it was fit on.
- **Texas:** prices by zone for the evening of December 18, 2026.
- **New York's price events of 2021 to 2025,** ranked by dollars above the usual price and by
  peak. Prices only, with no cause attached.
- **Part of the market monitor's report** on New York's second quarter of 2025.

June 23 to 25, 2025 and December 13, 2026 are therefore worked examples and never count in a
score. No other spike's lines and no other monitor's report had been opened.

### Events

- **Spikes.** Rule H1 from Q1 on hourly real-time prices, at the locations of Q6, over the
  four-market window of section 9: January 1, 2021 to November 30, 2026. It is the one rule that
  runs in all four markets.
- **Event.** Spike hours at one location join into one event when at most one hour lies between
  them. Events at different locations of a market that share an hour are one market event.
- **Size.** For each location in the event, its price minus its usual price, added up over its
  spike hours. That is what one megawatt bought at the real-time price through the event cost
  above the usual price. The usual price is H1's 30-day median.
- **Headline location.** The location with the largest size. The event is explained there, and the
  page says how many locations spiked.
- **The list.** The 50 largest events by size in each market. The peak is shown next to the size
  and is not used to rank, because it favors a few minutes at a very high price over a long day
  at a high one.

### Q13. What kind of spike was it?

An event's price is split into the part every location shares (energy plus losses) and the part
that belongs to the location (congestion). Each is measured above its own usual level, the median
of that part over the same 30 days, and summed over the event's spike hours at the headline
location.

    local share = congestion above usual / (congestion above usual + shared part above usual)

- *Market-wide*: a local share of 25% or less.
- *Local*: 75% or more.
- *Both*: anything between.

Reasons:

- Losses move with the energy price, so they are counted with it.
- A part behind less than a quarter of the rise is not the reason for the spike. This line was
  drawn knowing that congestion was 70% of Long Island's record price, on a day when the market
  monitor says reserves were short across the state. That should read as both.
- A high shared price is not always a shortage. It also rises with expensive fuel. The word
  "shortage" is used only when reserve prices show one (Q15).

Reported next to it and never substituted for it: the same counts with the lines at one third and
two thirds, and the classes of Q2 on the same hours. The limit stated in Q2 applies here too: the
split depends on each operator's choice of reference.

### Q14. Which lines, and how many dollars each?

By market design, a location's congestion charge is a sum over every line at its limit: that
line's cost times a weight for the location. Operators publish the charge and the costs. No public
file of the weights for a zone or hub was found, so they are estimated here with ridge regression.
There is no intercept, because the charge is zero when no line is at its limit.

**One constraint** is a line together with the failure it is being protected against (its
contingency), as the operator lists them. The same line under a different contingency is a
different constraint with its own weight. On the pages, a line's dollars are added up over its
contingencies.

**Grain.** 5-minute dispatch runs in New York and California, dispatch runs in Texas, and hours in
SPP. SPP's 5-minute prices after June 2025 exist only in files of about 50 MB a day, while its
monthly files hold hourly prices with the same parts. A line's hourly cost is the mean of its
twelve 5-minute costs, counting an interval without one as zero. SPP hours that hold a repriced
interval are left out, because the line costs belong to the first run. Only the eastern grid is
read.

**Pairing New York's two files.** Line costs are stamped to the minute of the dispatch run and
prices to the interval, and the two drift apart when NYISO runs extra dispatches.

1. A price row that repeats the row before it, in every zone and every part, belongs to the same
   run.
2. A stamp on the five-minute grid with no off-grid stamp less than five minutes away pairs with
   the same stamp in the other file.
3. Inside a stretch with off-grid stamps, runs pair in order. If the two files hold different
   numbers of runs, price runs with no congestion in any zone are set aside, since a run with
   nothing at its limit has no line costs. If the numbers still differ, the stretch is not used.
4. A price stamp with no line costs counts as nothing at its limit when no zone has congestion.
   Otherwise it is a gap in the line file and is not used.
5. A line file stamp that lists the same constraint twice holds two runs and is not used.

Off-grid rows are used only to pair the files. Fits, scores and dollars use on-grid intervals, as
in Q1. The number of intervals left out is reported.

The test for this rule is June 24, 2025. The price stamped 17:43:15 belongs to the run stamped
17:45, those stamped 17:45:00 and 17:49:09 to the run stamped 17:52, and those stamped 17:50 and
17:55 to the run stamped 17:58.

**Three fits for each day explained:**

- *Main*: the 45 days before the day and the 45 days after it, with the day itself hidden.
- *Week hidden*: the same window with the three days on either side of the day hidden as well. It
  shows how much an answer leans on neighboring days.
- *Forward*: the 90 days before the day and nothing later. The daily page uses this one.

An event that covers several days adds them up, each from its own fit.

**Penalty.** One for each market, used in all three fits. It is picked on 2021 alone from 1, 5, 10,
50, 100, 500, 1,000 and 5,000: the value with the lowest mean absolute error in the main fit over
all of the market's locations. If the files for Texas or California do not reach 2021, that market
uses New York's penalty.

**Rare lines.** A constraint enters a fit when it has a cost in at least six of the window's
intervals. One that does not is listed as at its limit and too rare to weigh.

**Lines that move together.** When the costs of two constraints have a correlation of 0.95 or more
over the window, in either direction, a fit cannot separate them. They are reported as one entry.

**Scores,** by location and year and for each of the three fits: R-squared, mean absolute error,
and the share of congestion dollars accounted for,

    1 - sum of |actual - predicted| / sum of |actual|

The headline for a market is that share from January 1, 2022 on, in the main fit, over all of its
locations. 2021 is shown apart, because the penalty was picked on it. The forward score is printed
next to the main one wherever either appears, because explaining a past day and predicting a new
one are different claims. The main fit is run again with 30 and with 90 days on each side, and
those scores are reported and never substituted.

**The range on a line's dollars.** The window's days are resampled whole 1,000 times with a fixed
seed and the weights are refit each time. The range is the middle 95%. A line whose range includes
zero is not named. A line at its limit on only two or three other days will usually fail that way,
and that is intended.

**When a line is named.** For local events and events that are both, all of these must hold:

1. At the headline location, the main fit's predictions for the other days of the window, each made
   with its own day hidden, have an R-squared of at least 0.5.
2. The predicted congestion over the event's spike hours is within 20% of the actual.
3. The top line carries at least a third of the actual congestion, and its range does not include
   zero.
4. At least half of the event's intervals could be paired.

If any fails, the page says "Not explained by public data" and shows the numbers anyway. An event
that also passes with the week hidden is marked firm. One that passes only with the day hidden is
marked as leaning on nearby days. If a market's R-squared from 2022 on is below 0.5 over all of
its locations, no line is named anywhere in that market. Dollars by line plus an unexplained
amount always add up to the actual charge.

**The shortcut.** It is tempting to name the line with the highest cost. Over all intervals with
fitted congestion of at least $200 at a location, the share in which the costliest line is also
the one that moved the price most is reported. In June 2025 on Long Island it was 47 of 142.

**Audit rule.** If the forward fit scores better than the main fit in more than a third of
location-years, the code is checked for look-ahead before anything is published.

### Q15. What else was going on?

Each check looks at the event's peak hour, the one with the highest price at the headline
location. Percentiles are taken over every hour of the same market's previous 30 days.

| Check | Seen when | New York | SPP |
|---|---|---|---|
| Reserve prices | the highest price of any reserve or regulation product is above the 95th percentile | `rtasp` (P-6B) | `rtbm-mcp` |
| Demand against forecast | actual over the forecast posted the morning before is above the 95th percentile | `pal` and `isolf` | `mtlf-vs-actual` |
| Wind and solar against forecast | actual minus forecast is below the 5th percentile | not published | `midterm-resource-forecast` and `generation-mix-historical` |
| Plant capacity on outage | megawatts out are above the 95th percentile | not published: the one public file is a schedule of days ahead | `capacity-of-generation-on-outage` |
| Net imports | scheduled flow in, each outside tie counted once, is below the 5th percentile | `ExternalLimitsFlows` (P-32) | `historical-tie-flow` |
| Operator's log | a reserve pickup, an alert or emergency state, a thunderstorm alert, a call on demand response or an emergency purchase is logged that day by the end of the peak hour | `RealTimeEvents` (P-35) and `OperMessages` (P-25) | no file found |
| Lines going out | a circuit of 138 kV or more goes out in the 60 minutes before the highest 5-minute price | `realtimelineoutages` (P-54B) | no file found |

- Each check is reported as seen, not seen or not published.
- **Base rate.** The same checks are run on the same clock hour of the previous 30 days that had no
  spike in the market. The share seen on those ordinary days is printed next to the share seen in
  events. A check that is seen as often on ordinary days explains nothing.
- **"Likely."** An outage minutes before a jump is called a likely trigger only when a new outage
  at that voltage shows up in at most 20% of the previous 30 days' hours. Otherwise it is listed
  without the word.
- **"Shortage"** is used only when the reserve price check is seen.

### Q16. Do the answers agree with the official monitors?

**The key comes first.** For each market the monitor's reports are read and coded before the
method above is run on any event in that market, and the key is committed on its own.

- **Reports.** New York: Potomac Economics' quarterly and annual reports for 2021 on. SPP: its
  Market Monitoring Unit's quarterly and annual reports and its reports on single events. Texas:
  Potomac Economics' reports. California: the Department of Market Monitoring's quarterly and
  annual reports. The copy on the operator's own site is preferred. A report that cannot be opened
  is listed.
- **An entry** is an event of at most ten days with a date and a stated cause: market, dates, area,
  kind, any line or path named, any driver named, and the link and page. Reports are linked and
  never copied into this repository.
- **Coding the kind.** Market-wide when the reasons given act on the whole market: short reserves,
  high demand, plant outages, fuel cost, low imports, low wind. Local when they are line limits,
  line outages or a shortage behind a line. Both when at least one of each is given.
- **Two codings.** The same reports are coded a second time, independently, without sight of the
  first coding or of any result. Reported: how many events each found, how many both found, and
  how often those agree on the kind. Differences are settled from the report's page before the
  method is run, and both versions are kept.
- **Paths.** Which lines belong to a path a monitor names is written down with the key.

**Matching.** An entry is matched to the largest market event with a spike hour in the monitor's
area on its dates, and compared at the location in that area where the event was largest. An entry
with no spike under H1 is counted and listed, and not scored.

**Scores:**

1. *Kind*: how often the two agree, next to always guessing the key's most common kind.
2. *Line or path*, where the monitor names one: whether a named line is on it, and how often this
   method had no answer.
3. *Drivers*: of the drivers a monitor names that Q15 can check, how many were seen.

June 23 to 25, 2025 and December 13, 2026 are left out. A market with fewer than 20 scored entries
is listed without a percentage. With 20 or more, the percentage carries a 95% interval. Monitors
usually explain a season or a week and rarely one hour, so there may be few.

### Words

- Dollars and "accounted for" are used for a line, since that is how the price is built.
- "Likely" is the strongest word for anything that rests on timing.
- Never "proved," and never that a company did something wrong. Plants and lines trip for ordinary
  reasons.
- The answers are checked against the monitors. The monitors are not graded.
- Every explanation is a fixed sentence filled with registered numbers.

### Files and terms

Terms were read again on 2026-12-28 for the files this section adds.

| Source | What its terms say | New use |
|---|---|---|
| NYISO | Unchanged from section 9. The new files sit on the same site as its price files. | Line costs, outages, reserve prices, flows, operator's log |
| SPP | Copying and distribution with citation for non-commercial use, across its whole site. | Line costs, reserve prices, forecasts, outages, tie flows, its monitoring unit's reports |
| ERCOT | Public data and reports may be used, reproduced and redistributed in compilations, charts and analyses. | Line costs, system price, adders, reserves, forecasts, outages |
| CAISO | Material may be used if CAISO is credited and notices are kept. | Line costs, outages, reserves, its monitoring department's reports |
| Potomac Economics | No terms page found. Its site carries a copyright line. | Facts only, with a link and page, from the operators' copies where they exist |

### The daily page

- "Yesterday on the grid" gets one line for each finished market about the day's highest hour: the
  kind, and the lines when the forward fit clears the bar. For the forward fit, the first condition
  uses its own predictions over the 90 days before. On a day with no spike it says so.
- Only days that are over are shown. Some of the files above list outages for days to come. Those
  rows are dropped when the file is read and are never stored.
- If a market's new files cannot be read, that market shows its price without an explanation and
  the rest of the page updates.
- `live/` keeps only constraints with a cost and only the fields the pages use.
- The two worked examples get case pages like those of Q7.

### Order of work

New York and SPP first, then Texas, then California. For each: the key, then the penalty, then the
run, then the scores. The file list for Texas and California, and anything their data force, go in
the log before either is run.

### California: what its files allow, added 2026-12-29

California is run before Texas. ERCOT's older files need a free account that was not set up when this
was written, and California ISO's need none. The rules of Q13 to Q16 hold as written. This part
settles what they left open for California. It was written before any California event was explained
and before the monitor's reports were coded.

**What had been seen.** The December 2026 fit at SP-15 listed at the top of this section. The line
cost files for about ten single days and for January 2021: their columns, row counts, names and costs.
How complete the parts of the hub prices are. How many emergency notices each year had. A few
sentences of the monitor's reports on how limits are named. No price was set against a cause, and
nothing was fit.

**Dates.** OASIS, California ISO's data service, drops most files after about three years. It still
answers for line costs, demand, demand forecasts, reserves and tie flows back to October 2020. So
California's files run from October 1, 2020 to December 27, 2026, its events come from the same window
as New York's and SPP's, and its penalty is picked on its own 2021.

**Price parts** come from the files behind the study's hourly prices: EIA's 5-minute copy up to June
22, 2025, and OASIS after that and for hours EIA lacks. An hour's part is the mean of its 5-minute
values. An hour needs at least six of its twelve, the study's own rule for hourly prices: EIA's when its
copy has that many and OASIS's when it does not. Since May 2026 the price has had a fourth part, the cost
of the power's greenhouse gas emissions, which is the same at all three hubs. It counts with the energy
part, in what every location pays.

**One constraint** is a name in California ISO's two reports on 5-minute line costs,
`PRC_RTM_NOMOGRAM` and `PRC_RTM_FLOWGATE`, with the failure it is protected against. The first holds
single lines, transformers and limits on several lines together. The second gives a direction, into
an area or out of it, and each direction is its own constraint. A cost keeps the sign it is published
with.

**Limits on the ties.** The second report also holds limits on how much may be scheduled over a tie to
a neighbor. California ISO's tariff (Appendix C, parts A.3 and A.8) puts their cost in the price at the
tie itself. They are listed as at their limit and get no weight at a hub. They are the names ending in
`_ITC` or `_ISL`, as all 55 names on the service's own lists of tie limits do. Limits inside the
neighboring areas that share the western real-time market stay in the fit, because the same tariff
counts every line in that market.

**Limits set for an outage.** Some names begin with `OMS`, for California ISO's outage management
system, and carry an outage's number. The monitor calls them outage nomograms. When a named line is
one of these, the page says the limit was set for an outage. It does not say that the outage caused the
spike.

**Intervals.** The line cost files and OASIS prices are stamped with the start of a 5-minute interval
and EIA's copy with its end, so the files line up without a pairing rule. An interval is used when all
three hubs have every price part, and either a limit other than a tie's has a cost or no hub has
congestion of a cent or more. Any other is a gap in the line files.

**Second counts.** New York got these after its results were seen. California's are set here. The kind is
also read at the middle hub of those that spiked, and printed next to the planned count. For events
the monitor describes for the whole market, the comparison is printed with both.

**Checks for Q15:**

| Check | California |
|---|---|
| Reserve prices | not checked: OASIS gives them one hour at a time, and only for about three years. In their place, operating reserves held, in percent of demand (`AS_OP_RSRV`), are seen as low when the hour's mean is below the 5th percentile. "Shortage" is not used on the strength of it |
| Demand against forecast | `SLD_FCST`: the whole ISO, actual over the forecast made the day before |
| Wind and solar against forecast | `SLD_REN_FCST`: the three hubs' areas added up, from September 2023. Earlier months are no longer posted |
| Plant capacity on outage | the ISO's daily list of plants on outage, from June 18, 2021: megawatts out halfway through the hour, each plant counted up to its full size |
| Net imports | `ENE_SLRS`: scheduled imports less exports over every tie. Trades in the western real-time market are not in it |
| Operator's log | the ISO's history of emergency notices, to October 9, 2026: a Flex Alert, a transmission emergency, or an energy emergency notice (Watch, Alert, Warning or a numbered stage) in effect that day by the end of the peak hour, for the whole grid or the part that holds the headline hub. Northern California is NP-15 and ZP-26 here, and Southern California is SP-15. Notices that only put off maintenance are left out, since they go out ahead of hot days as a precaution |
| Lines going out | no file for past days: the ISO's public list holds current and coming outages only |

**The monitor (Q16)** is California ISO's Department of Market Monitoring. Its quarterly reports from the
first quarter of 2021 to the third quarter of 2026 and its annual reports for 2021 to 2025 are read, 28
in all. What each area in them covers is in `monitors/README.md`. Events in other parts of the western
real-time market are left out.

**The monitor's reasons.** Short reserves are checked against the reserves held. Short ramping and a
shortage in one area have no check here, because no file above shows either. A step by the operator is
checked against the notices that bring one in by the ISO's own definitions: a Warning, an energy
emergency of level 2 or 3, or a stage 2 emergency. A Flex Alert asks the public to save power and is not
counted as one. No event is left out of California's score for having been worked out in advance: the
December 2026 fit is of days after the window.

### Texas: what its files allow, added 2026-12-29

ERCOT's account was still not set up when this was written. Its open page turned out to hold more
than this section expected: files by year, back to 2014, with the price every location shares and the
amounts ERCOT added to it. So a Texas price can be split into its shared and local parts for the
whole window. Its line costs cannot be had that way. The open page keeps them for seven days, and
older ones need the account. The rules of Q13, Q15 and Q16 hold as written. This part settles what they left
open for Texas. It was written before any price in the window was split and before the monitor's
reports were read.

**What had been seen.**

- Prices by zone for the evening of December 18, 2026, listed at the top of this section, and the
  files of December 23 to 27, 2026, which the daily job saves. All of these days are after the window.
- The case study of Winter Storm Uri (Q7): prices, demand and temperature hour by hour, and that ERCOT
  cut power to customers. The storm's causes are widely known, so a match there says little.
- The columns of the yearly files, their first two rows, how many days they cover, and how many
  dispatch runs a year have each kind of emergency step in them.
- A test of the split on days outside the window. Every location had the same price in 7,597 quarter
  hours of January to September 2020, so nothing local was in it. The split left at most five cents
  there. On December 23 to 26, 2026 it was set against the price of every dispatch run saved from
  ERCOT's page: 99% of 1,248 location-hours agreed to within 1.3 cents, and the largest gap was $0.56.
- Three of the monitor's monthly reports and one quarterly, which hold charts and tables and no words
  on causes, and the titles and lengths of its yearly ones.

**What is run.** Q13, Q15 and Q16 over the whole window. Q14 is not run, so no line is named in Texas.
The pages say that this is for want of the files. They do not call those events "not explained by
public data," which is the verdict of a test that was run and failed.

**Price parts.** ERCOT settles every 15 minutes. By its protocols (6.6.1.2 and the definition of System
Lambda) a settled price is the location's price in each dispatch run, averaged by how long the run was in
force, plus what ERCOT adds at every location. The shared part is the system price (`System Lambda`),
averaged the same way, plus those additions. The local part is the rest of the settled price. Texas
prices carry no charge for losses. An hour's part is the mean of its 15-minute values, and an hour
needs at least two of its four.

- Through December 4, 2025 ERCOT added two amounts: the price of reserves (`RTRSVPOR`), which rises as
  spare capacity runs down, and the reliability adder (`RTRDP`), an estimate of what its own steps to
  keep the grid safe had taken off the price.
- Since December 5, 2025 reserves are bought in the same run as energy, so the system price carries the
  value of scarce reserves itself. Only the reliability adder is left.

Either way the shared part is what every location pays, and the kinds of Q13 mean the same thing on both
sides of that date.

**Second counts.** Set in advance, as in California. The kind is also read at the middle location of those
that spiked, and the monitor's entries about the whole market are compared both ways.

**Checks for Q15:**

| Check | Texas |
|---|---|
| Reserve prices | through December 4, 2025 the price of reserves in the hour (`RTRSVPOR`), and from December 5, 2025 the highest price of any reserve or regulation product. The two are different things, so an hour is never set against days on the other side of that date |
| Demand against forecast | actual over the forecast made the day before, for all of ERCOT, from Form EIA-930 |
| Wind and solar against forecast | not checked: ERCOT's page keeps these for seven days |
| Plant capacity on outage | not checked: ERCOT's page keeps these for 31 days |
| Net imports | power in less power out over ERCOT's ties, from Form EIA-930. The ties are small next to its demand |
| Operator's log | the emergency steps in the yearly file: customers paid to cut their use were called on for 100 MW or more (`RTDNCLR`, `RTDERS`) in any dispatch run that day by the end of the peak hour. Plants ordered to run are left out, because ERCOT does that in one run out of ten or more |
| Lines going out | no file for past days was found |

**The monitor (Q16)** is Potomac Economics. Its yearly State of the Market reports for 2021 to 2025 are read,
five in all. Its monthly and quarterly reports are not, because they give no causes. What each area in the
reports covers is in `monitors/README.md`.

**The monitor's reasons.** Short reserves are checked against the price of reserves, and a step by the operator
against the emergency steps. Short ramping, a shortage in one area, plant outages, low wind and line outages
have no check here.

**The daily page** gives the kind of Texas's highest hour, from the dispatch runs saved for that day, and names
no line.

**If the older line costs are fetched later,** Q14 is run by its own rules with these choices, and the change goes in
the log. A constraint is a name and a contingency in `NP6-86-CD`. The interval is the dispatch run. A location's
congestion is its price in the run (`NP6-788-CD`) less the system price. A run is used when all 13 locations
and the system price are there, and either a limit has a cost or no location has congestion of a cent or more. Each
run counts toward an hour by how long it was in force.

### Limits known in advance

- Dollars by line say how the price was built. They do not say why the line was full. Q15 can only
  point at that.
- The weights are estimates. They move when lines go out or the grid is rewired, so a fit goes
  stale.
- An operator can correct a price later without correcting the line costs. Such intervals add error.

## Amendment log

| Date | Section | Change | Reason | Before or after results |
|---|---|---|---|---|
| 2026-12-20 | Q3, load forecast error | The error is measured relative to the median gap between published actual load and the forecast (about 2.3%), not relative to zero. The as-published version stays in RESULTS.md next to it. | Published actual statewide load runs a steady 2.0 to 2.6% above the forecast in every hour of the day and every year, and by very different amounts across zones. A gap that steady points to the two series counting different things. The reason could not be confirmed from NYISO documents. Left alone, the base bin of "-1 to 1%" would sit well below the typical hour. | After. Post hoc: made after the first run of Q3, on seeing the gap. It moves the error bins and leaves the regression unchanged, since that standardizes the error. |
| 2026-12-20 | Q1, baseline | The baseline is undefined, and no spike is flagged, when fewer than 15 of the prior 30 days have data. | Implementation detail the plan left open. December 2020 warm-up means it never binds in the study window. | Before |
| 2026-12-20 | Q3, driver bins | Bins the plan left open: load percentile 0-50, 50-80, 80-95, 95-99, 99-100; forecast error below -3, -3 to -1, -1 to 1, 1 to 3, above 3 percent; wind and gas shares in quarters; wind change as bottom quarter, middle half, top quarter. | Needed to compute the tables. Chosen without reference to spike outcomes. | Before |
| 2026-12-21 | Section 2, Q6, Q7 | Phase 2 sources replaced and confirmed. Locations, reference locations, market clocks, the hourly real-time rule, the comparison window, the quality checks and the case study measures were fixed. | The plan left the location list open until sources were confirmed. gridstatus and EIA-930 were dropped for EIA's portal files and each operator's own files, which need no key except PJM after June 2025. | Before. Only file layouts and row counts had been read. |
| 2026-12-21 | Q6, data | Two additions after the first run of the quality checks and before any comparison number was computed. SPP's repriced intervals replace EIA's first-published prices. Each market-level measure is also computed on only the days all seven markets cover. | The quality log showed SPP 5-minute prices near $53,000 in February 2021 that SPP later repriced to about $4,300, and runs of missing days in every EIA file. | Before any comparison result, after seeing the quality log. |
| 2026-12-21 | Q7, data | Uri load comes from ERCOT's own hourly load archive, not from EIA's copy. | EIA's ERCOT load file has no rows for February 10 through 18, 2021, the days of the storm. | Before any case study result was written up. The gap was found on the first run. |
| 2026-12-21 | Q6 | Two descriptive numbers added per market: the median spread, and the mean spread with the market's heaviest spike month left out. Neither is tested for significance. | The first run showed SPP's day-ahead price averaging far above real time, and nearly all of it came from February 2021. These two numbers show how much of an average gap is one month. | After seeing the comparison results. |
| 2026-12-21 | Section 8, reporting | Registered text rounds an exact half away from zero (152.25 hours prints as 152.3). | Python's default rounds halves to the even digit and a browser rounds them away from zero, so a page table and RESULTS.md could differ by one in the last digit. | After. Six printed hour counts in the Uri case moved by 0.1. No stored value changed. |
| 2026-12-21 | Q8, deadlines | MISO's deadline changed from 10:30 a.m. Eastern Standard all year to 10:30 a.m. Eastern prevailing time. The other six were confirmed. | The plan said the deadlines would be rechecked. FERC's order on MISO's timeline states the deadline in prevailing time, an hour earlier on MISO's clock during daylight time. | Before any model was fit. |
| 2026-12-21 | Q8 | Publication times for each input, the feature list, the prices model for six markets and the full model for New York, test months by market, the two-day training cut, M-price cut to mean and median, LightGBM pinned to 4.6.0 with deterministic settings. | The plan left the feature list general and the other six markets have no load or weather in the store. The training cut closes a one-day look-ahead the plan's wording allowed. The M-price cut saves run time on output Q9 never scores. | Before any model was fit. |
| 2026-12-21 | Q9, Q10 | Details the plan left open: pooled scoring by day, a two-sided test, the trailing benchmark windows, the bootstrap, one shared bankroll, the variance window, the Sharpe and drawdown definitions, how a day's signal is shuffled. | Needed to write the code. Chosen with no forecast or backtest result in hand. | Before any model was fit. |
| 2026-12-21 | Q9 | One more number reported outside the decision rule: the MAE of day-ahead plus the predicted median premium. | The rule was written around the predicted mean, and the mean is not the forecast that minimizes absolute error. | Before any forecast was scored. The models were still being fit. |
| 2026-12-21 | Q8 | Models are refit every three months, not every month. | Run time. Each refit is 13 models per market. Fitting monthly, PJM reached its ninth test month of 42 in 14 minutes with its fits getting slower as the training data grew, which put one full run at about two hours on a 20-thread desktop. Quarterly refits cut that by two thirds. A model up to three months old can only hurt the forecasts, so the change does not favor the model. | Before any forecast was stored, scored or looked at. The monthly fits had been started and stopped part-way, and none of them had finished a market. |
| 2026-12-21 | Q9 | Three descriptive additions, none of them part of the decision rule and none tested for significance. (1) The error of the day-ahead price moved by the trailing year's median premium, which is a forecast with no model in it. (2) For each event, the Brier skill of a rate that knows only yesterday's day-ahead price for the same hour, sorted into five equal groups over the trailing year and walked forward on the models' schedule. (3) The range and mean of the predicted mean premium and its correlation with what happened. | The first run showed the model's median helping in four markets and one event, real time more than $10 below day-ahead, forecast with skill in all seven. The first could be the known day-ahead premium in the median hour, and the second could be the price level alone. These numbers check both. Five groups was the first setting tried and nothing was tuned. | After seeing results. |
| 2026-12-21 | Q10 | One more run reported next to the planned one: the same signals and the same entry threshold at a flat one megawatt-hour per trade, with no bankroll, no caps and no stop, scored with the same shuffle test and a Newey-West test of its average daily profit. The planned rule's result stands as the answer to Q10. | The planned rule lost its whole bankroll, and so did most of the shuffled runs, usually sooner. The caps allow far more megawatt-hours in a day than the bankroll can carry, so the result says more about the sizing than about the forecasts. The flat run separates the two. | After seeing results. |
| 2026-12-21 | Section 7, Q11, Q12 | Phase 4 written out: the operator files that replace EIA's frozen portal, the live store, what the daily job recomputes, the overlap check, how preliminary prices are replaced, what the "Yesterday" page reports, when a forecast is made and stored, and a running tally since each market's test period. PJM is left out until a key exists. | The plan gave Phase 4 two short paragraphs and named no source. | Before. Only file layouts and a few sample rows had been read. No price after a market's test period had been loaded into a table. |
| 2026-12-21 | Q11 | Three details. (1) The overlap check also compares the daily files of NYISO and ERCOT with the archive files the study read, for December 2025. (2) NYISO days older than about ten days are read from its monthly zip, because the daily file is gone by then. (3) The store keeps five numbers of each forecast (mean premium, 5%, 50% and 95% quantiles, probability of real-time above day-ahead) and not all thirteen model outputs. | (1) NYISO and ERCOT change file format at the switch even though the operator is the same, so they get the same check as the other four. (2) Found when the first download returned 11 of 386 days. (3) Thirteen columns at full precision would add about 90 MB a year to the repository, and the page reports only these five. | Before any overlap figure, forecast or tally was computed. Downloads were under way and nothing had been scored. |
| 2026-12-21 | Q11, overlap check | One descriptive count added to the overlap check: of the location-hours where the operator's file and the study's copy differ, how many have the study's copy repeating its own price of the hour before. | MISO's real-time comparison showed differences in the last hour of some days, where EIA's file repeats the row of the hour before. The count tells a fault in the study's copy apart from a disagreement between sources. No study number was changed, and those hours stay in the study as EIA published them. The figures this entry first quoted came from MISO's own file and were taken out on 2026-12-22 along with it. | After seeing the overlap result for MISO, ERCOT and ISO-NE. Before any forecast or tally was computed. |
| 2026-12-21 | Q12, checks | One more check on the stored forecasts: for five days in each market's latest block, the forecast is made again from a store with every real-time price from the forecast day on removed and every price after that day removed, and compared with the stored one. | The first look at four markets' tallies showed CAISO's model error 1.1% below the day-ahead price's over 546 days, where the study had it 9.6% above. That is inside the tripwire, but it is the favorable direction, so the inputs were checked for look-ahead before anything was published. All 3,960 forecasts checked in those four markets came out identical. | After a first look at the tallies of CAISO, ISO-NE, MISO and ERCOT. No tally number was changed. |
| 2026-12-21 | Q11, overlap check | The overlap check also lists the operating days, on the market's clock, on which at least one hour differs. | With all six markets compared, the real-time differences outside MISO fell on a handful of days: 20 location-hours in CAISO on four days, 13 in ERCOT in one hour of one day, and 2 in SPP on one day. Naming the days lets a reader look them up. The cause of those three was not traced. No number was changed. | After seeing all six overlap results and the first tallies. |
| 2026-12-21 | Q11, sources | A fallback for NYISO's hourly real-time price. When a day more than three days old is in neither NYISO's daily file nor its monthly archive of hourly files, the day's hourly prices are built from NYISO's 5-minute real-time archive. Each row's price counts for the time since the row before it, extra dispatch runs included, and an hour in which a single row would stand for more than 15 minutes is left out. New York's store is rebuilt from the start with this rule, which fills July 1 to 18 and July 20, 2026, and every New York forecast is made again in one pass. One check is added: the rule against NYISO's own hourly file on every day of June, July and August 2026 that both archives hold. | NYISO's hourly archive for July 2026 holds 12 of the month's 31 days. A one-off look showed the 5-minute archive holds all 31, and that the weighted rule matched NYISO's hourly price within a cent in all 19,272 zone-hours of those three months, where a plain mean of the regular intervals matched 92.1%. The 19 missing days include the highest hourly prices of 2026 and about a tenth of the day-ahead price's absolute error for the year so far, so a tally without them leaves out the days that weigh most. | After seeing New York's tally (the model's error 1.2% above the day-ahead price's over 333 days) and the one-off look at the archive. Before any forecast for the filled days was made or scored. New York's tally changes, and the number it replaces stays on the methods page. |
| 2026-12-22 | Sources | MISO's and ISO-NE's own files are no longer read. The daily update covers NYISO, ERCOT, SPP and CAISO. The stored days, the overlap checks and the tallies that came from MISO's and ISO-NE's own files are removed. PJM, MISO and ISO-NE end on June 22, 2025, on EIA's copy. | Each source's terms of use were read. MISO's bar reproducing, distributing and making derivative works of its site content, and scripted access. ISO-NE's say duplication or non-personal use of its content may violate copyright, and grant no permission. PJM's bar non-members from redistributing its data. | After results. No study number changes. Two markets leave the daily tally. |
| 2026-12-22 | Q6, Q9, window | A four-market window is added and becomes the main result: NYISO, ERCOT, SPP and CAISO from January 1, 2021 to the end of the last complete month their own files cover, with the rules of section 9. The seven-market comparison to June 22, 2025 stays as registered and is shown as a second table. The daily tally starts the day after the new window ends. | EIA's copy stopped in June 2025, so the study ended at a different date on each page and a reader could not tell why. The operators' own files run on. | After seeing the original results, and after the daily tally had scored the same model on the added days in these four markets (model error above the day-ahead price's in three and 1.1% below in CAISO). The rules are unchanged, so the added months were not chosen by their outcome. |
| 2026-12-22 | Q6, missing hours | In the four-market window, hours EIA's copy lacks for SPP and CAISO before June 22, 2025 are filled from SPP's archive and from CAISO's OASIS service where it still answers. Only missing hours are filled. | EIA's copy has no price for about 5% of these markets' location-hours, most of them in July to September 2023 and February 2024. | After results. The seven-market numbers are not recomputed. |
| 2026-12-22 | Q10, second run | A second paper trading run with the rules of section 9: 1% of the bankroll at risk per day, the day-ahead value of a day's trades capped at the bankroll, the same signals, costs, entry rule and stop. It is shown next to the planned run and is never the headline. | The planned rule's caps allowed 50 MWh in every market-hour whatever the bankroll, so a $100,000 bankroll carried positions that could and did lose more than all of it. A rule sized to the bankroll shows what the signals were worth without that. | After seeing the planned run's result. Its two sizes, 1% and 100%, were fixed before it was run and were not tuned. |
| 2026-12-22 | Q8, Q9, exploratory model | A second model with load, the operator's load forecast and forecast temperature as extra inputs, defined in section 9, scored the same way and shown beside the preregistered model as exploratory. | The preregistered model outside New York saw only prices. This asks whether public load and weather data change the answer. | After results. Its inputs, sources, timing rules and settings were fixed before any of its scores were computed, and it was run once. |
| 2026-12-22 | Q10, checks on the second run | Three checks are reported next to the second run: a Newey-West test that its average daily profit is zero, the same test the one-megawatt-hour run has; how much of its profit sits in its ten best and ten worst days, and its profit by year; and a second shuffle test that gives every location in a market the same donor day, run for the planned run, the one-megawatt-hour run and the second run. | The second run finished with a profit and above every shuffled run, which this plan says to treat as a bug until checked. No look-ahead was found: sizing sees the bankroll and the price swings as of the end of D-2, and longer lags give about the same result. The planned shuffle moves each location's days on its own, which breaks the way a market's locations move together, so its shuffled runs swing less than a real run can. | After seeing the second run's result. The planned shuffle test and every number from it stay as registered. |
| 2026-12-22 | Q6, four-market window | ERCOT's day-ahead prices for November 1, 2026 are read from ERCOT's yearly file of the same prices. A settled ERCOT day-ahead day whose daily page has no price table is read this way from now on. | ERCOT's daily display page for that day, the day the clocks fell back, has no price table, so the first build of the window had no day-ahead price for its 25 hours. The yearly file has them, and it matches the daily pages to the cent on the days around it. | After the four-market comparison was first run, where the coverage table showed the missing day, and before any model was scored on the window. ERCOT's average gap is the same to the cent. |
| 2026-12-22 | Q6, data checks | A count of the hours in which EIA's copy of a market's real-time prices repeats the hour before at every location, reported for MISO. | The daily job's check had found such hours on five days of June 2025 by comparing EIA's copy with MISO's own file, which is no longer read. This count needs only EIA's copy and covers the whole window. | After results. It changes no price and no study number. |
| 2026-12-22 | Daily update | A rebuild of the live store now makes every stored forecast again. Before this, a rebuild kept any forecast already stored for a day on or after the first live day. | The first build of the four-market store kept the forecasts for December 1 to 21, 2026 that the six-market store had made from its own prices and model fits. The cut-off check caught it: those forecasts did not match ones made again from the new store in ERCOT, SPP and CAISO. With every forecast made again, all of them match. | After the study's results, and before any tally on the four-market store was computed. No study number changed. |
| 2026-12-28 | Q11, overlap check | CAISO's 20 differing real-time location-hours are set against the hours CAISO's own records say it corrected or filled in. 9 fall in the three hours of June 3, 2025 (hours ending 10 to 12) that the minutes of CAISO's June 12, 2025 market update call say it corrected. The other 11 fall in hours of June 11 to 13 that CAISO's Price Correction Summary on OASIS lists as price fills. Both counts are registered, along with one hour's two prices. The methods page also says that ERCOT's 13 are the last hour before ERCOT moved its real-time market to a new system. | The methods page said the cause was not traced and that CAISO's correction notices had not been checked. The summary was read for all 22 days compared. It lists changes to the 5-minute market on five of them: the four with differences, and June 7, where the two copies agree. It gives a data input error as the reason for June 3 and no reason for the price fills. The records list the hours but no prices, so the match does not prove what caused the gaps. | After all results. No price and no study number changed. |
| 2026-12-28 | Section 10, new | Questions Q13 to Q16 are added: what kind of spike each of the biggest events was, which lines carried its congestion charge and for how many dollars, what else the operator's public files show, and whether the answers agree with each market's official monitor. | The study showed what prices did and said that it did not show why. The operators publish the cost of every line at its limit, which makes part of the question answerable. | After all results of sections 4 to 9. Written before any spike was explained, apart from the worked examples section 10 lists. No price and no study number changed. |
| 2026-12-28 | Q16, the key | The rules for coding a report are in `monitors/README.md`: what counts as an entry, the codes for reasons, which zones an area covers, and when two codings found the same mention. Four rules were added while settling the differences between the two codings, from the reports' pages: when a chart counts as a statement, that congestion always carries line limits, that a path covers the zones it leads into, and that lines at their limit are kept apart from lines that were out. Mentions of the same locations with overlapping dates are one entry. An entry about day-ahead prices alone is listed and not scored. The key holds 37 entries for New York, 26 of them to be scored, and 7 for SPP. | The plan named the fields and left the details open. The spikes in this study are in real-time prices, so a reason given for day-ahead prices answers a different question. With seven entries, SPP will be listed without a percentage. | Before. The key was made from the reports alone and committed before any event was run through Q13 to Q15. |
| 2026-12-28 | Q16, scores | Details of the comparison. (1) An entry is compared over the hours of the largest run of spike hours, at one location of its area, that touches its dates. (2) Named lines are those the bar of Q14 lets the page name. How often the top line alone is on the monitor's path is reported next to the planned score. (3) Drivers a check can see: short reserves, short ramp and a local shortage by reserve prices; demand above the forecast by demand against forecast; low imports by imports; plant outages and low wind by SPP's outage and wind checks; a line that was out by New York's outage file; a step by the operator and a thunderstorm alert by New York's log, and only by an entry of that kind. High demand and fuel cost have no check. The count is printed for each driver. | The plan fixed the three scores and left these open. The outage check looks only at the last hour, and monitors often mean a line that had been out for weeks, so the drivers are shown one by one and not only as a total. | Before. |
| 2026-12-28 | Q13, Q14, details | (1) An event with a missing price part in any of its hours is not classed. (2) New York's hourly price parts are built from its 5-minute rows with the time-weighting rule of section 7. They add up to the study's hourly price to the cent in 570,185 of 570,240 zone-hours. (3) A line's dollars come from the intervals that could be paired, and conditions 2 and 3 of the bar are checked on those. What the other intervals held is part of the unexplained amount. (4) Firm also needs the week-hidden fit to give the same top line. (5) The files run from October 1, 2020 to December 27, 2026, and a window at either end holds the days there are. (6) The days of a long event share one set of resamples, so a day drawn twice counts twice in every window that holds it. | Needed to write the code. On (6): neighboring days are fit on nearly the same window, so their errors move together, and separate draws would make the range too narrow. | Before. |
| 2026-12-28 | Q14, SPP's files | (1) A constraint is SPP's constraint name. The line shown for it is the facility SPP monitors, with its two ends in one order. A limit on several lines together is shown by SPP's name for it. (2) An hour is used when the line file covers all twelve of its intervals, none of them was repriced, and both hubs have a price: 52,990 of 54,577 hours. (3) Rows SPP lists twice count once. (4) The energy part is the price less losses and congestion, because most monthly files leave it out. (5) SPP's own monthly prices, which the parts come from, match the study's price to the cent in 101,756 of 103,680 hub-hours and within $1 in 103,222. (6) The western grid SPP added to its files in 2026 is left out. | Needed to read the files. SPP's data end on December 22, 2026, the last of its daily price files on hand when they were read. | Before. |
| 2026-12-28 | Q15, details | (1) A percentile needs at least 15 of the 30 days, and the 30 days end the day before the peak hour's day. (2) An ordinary day is one with no spike at any location of the market. It is read at the same clock hour, and for lines going out at the same clock time as the start of the event's highest 5-minute price. (3) The reserve check uses the hour's mean of the highest price in each interval. Payments for regulation movement are left out, since they are not a price of capacity. (4) The forecast is the one in New York's file dated the day before, and in SPP's 9 a.m. file of the day before. SPP's plant outages are those it knew that morning. (5) New York lists its Quebec tie twice, and it is counted once. (6) New York's outage file also lists capacitors, reactors and limits on trading with neighbors. Only lines and transformers count as going out, by the voltage in their names. | Needed to write the code. On (6): the first version read a trading limit of 800 MW as an 800 kV line. It was found while checking the files. | Before. |
| 2026-12-28 | Q16, scores | Two counts are added next to the planned scores. (1) How many entries contradict each other outright, where one side says market-wide and the other says local. (2) How often the line with the most dollars is on the monitor's path, whether or not the bar of Q14 let the page name it. | In New York the kind agreed in 6 of 23 entries, and five of the six entries with a path had no answer. The first count separates opposite answers from ones where one side says both. The second shows whether the bar held back a line the monitor names or a different one. The planned scores stand as they are. | After seeing the first comparison for New York and SPP. |
| 2026-12-28 | Q14, Q15, what the pages print | (1) An event's page lists a line when its range is clear of zero and it carried at least 3% of the charge. Every other line with a weight is added up in one row, so the listed lines, the others and the part not accounted for still equal the charge. (2) An outage is never called a likely trigger of a market-wide event. (3) The lines that come up most are counted over events with a named line only. (4) When the line with the most dollars fails the third condition of the bar, the page says whether its share or its range failed. | Q14 fixed when a line may be named and left open how many the page lists. New York's events have up to 36 lines with a weight, and half of those amounts are about $2 or less. Q15's rule for "likely" looks only at how common an outage is, and an outage in one place cannot raise the part of a price that every location shares. | After seeing the New York and SPP results. No score, verdict or dollar amount depends on it. One market-wide event in New York (January 21, 2022) would have carried the word under Q15's rule alone. |
| 2026-12-28 | Q14, the daily page | (1) The daily page's rule is run on every spike day of 2026 so far, to December 27 in New York and December 22 in SPP, with the code the daily job calls. The page prints how many of those days were market-wide and on how many of the others a line could be named. (2) The charge the daily code predicts for each of those hours is compared with the study's own forward prediction. (3) The daily sentence names at most two lines. When the leading line's estimate is above the whole charge, the sentence says the line accounted for all of it and gives the estimate. | Readers should know how often the page finds an answer before it has its first spike to explain, and that the daily code and the study's agree. | After results. It describes the page. It scores nothing and changed no rule. |
| 2026-12-28 | Section 10, Texas files | The daily job saves a cut-down copy of ERCOT's reports for each finished day, from December 23, 2026 on: prices at the hubs and zones in every dispatch run, the system price and the adders, the cost of every limit that has one, reserve prices, and each hour's demand, wind, solar, forecasts and plant outages. Rows about days that are not over are dropped when a file is read. | ERCOT's public page keeps the prices of each dispatch run for about five days, and section 10 needs them. | Before any Texas spike was explained. No number uses these files yet. |
| 2026-12-28 | Q13, a second count | New York's biggest events are also classed at their typical zone. Each zone that spiked is split over its own spike hours, and the median of those local shares is held to the same 25% and 75% lines. The planned count, at the location where prices rose the most, stands and comes first on every page. SPP is studied at two hubs, too few for a median to say much, so it has no second count. | The location where prices rose the most is usually the most congested one too: in 37 of the 42 New York events that hit more than one zone, congestion added the most dollars there. An event can be local there and market-wide for most of the state. By the planned count 23 of the 50 are local, 18 both and 9 market-wide. By the second they are 17, 6 and 27, and 18 of the 41 with a local part become market-wide. | After seeing the planned count. No line, dollar amount or verdict depends on the second one. |
| 2026-12-28 | Q16, a second comparison | For New York's entries about the whole market, this study's kind is also taken from the second count of Q13. An entry about a smaller area keeps the kind it had. The second total is printed next to the planned one and never in place of it. | In those entries the monitor is writing about the whole state, and the planned comparison sets that against one zone. Of the ten scored ones with a spike, 7 agree this way and 2 did before. The other 13 stay as they were, with 4 agreeing. The total is 11 of 23 against 6. Calling every event market-wide also gets 11, so the match is still weak. | After seeing the planned comparison, which stands as it is. |
| 2026-12-29 | Section 10, order of work | California is run before Texas. | ERCOT's older files need a free account that is not set up yet. California ISO's files need none, and its line costs reach back to 2020, further than expected. | Before either was run. |
| 2026-12-29 | Section 10, California's files | The part on California is added: its files and dates, what counts as one constraint, limits on the ties, which intervals are used, the checks of Q15 it can make, the reports of its monitor, and two second counts. | Section 10 asks for the file list and anything the data force to be logged before a market is run. The second counts are set in advance because New York's were added after its results were seen. | Before any California event was explained and before the monitor's reports were coded. |
| 2026-12-29 | Section 10, California's details | Five points the part on California left open: the greenhouse gas part of the price counts with energy, how many 5-minute values make an hour, "no congestion" means under a cent, which hubs a notice for the north or the south covers, and which check answers each of the monitor's reasons. | Found while writing the code that reads the files. The greenhouse part was zero until May 2026 and was not in the first files looked at. | Before any California event was explained and before anything was fit. The monitor's reports were being coded, and none of that had been read. |
| 2026-12-29 | Section 10, California's answer key | The 28 reports of California's monitor were read and coded twice. Both passes found the same 29 mentions and gave each the same kind. Six differences in a reason or in how a line is named were settled from the pages, and the two rules that took are in `monitors/README.md`. Two mentions are of August 2020, before this study's window, and were dropped. The rest make 15 events: 8 that involve the real-time market and 7 about the day-ahead market only. With 8 at most to score, California's comparison is listed without a percentage. | Q16 asks for the key before the method is run. | Before any California event was explained and before anything was fit. |
| 2026-12-29 | Q15, California | Wind and solar are added over the rows for the three hubs only. OASIS has listed wind at ZP-26 since February 2024 and a neighboring utility's solar in the forecast since September 2026. Wind at ZP-26 counts when it has a row, and an hour is complete without it. The neighbor's row is left out. The day-ahead forecast is asked for in two parts in March, because OASIS has none for the day before the spring clock change and answers any request that takes in that day with nothing. | The section was written from the files of 2023, which hold five rows an hour. The first build of the table was empty from February 2024 on, because it accepted only hours with exactly five. Wind at ZP-26 has never reached 100 MW. | Before. The gap was found by looking at what each column covers. California's fits had been run, and none of its events had been explained or looked at. |
| 2026-12-29 | Section 10, how good a fit is | For each market, the day from 2022 on that holds the most of the main fit's squared error is printed, with the R-squared without it. It changes no rule and no result. | California's R-squared from 2022 on is 0.58, and one day, May 12, 2022, holds 72% of its squared error: a line with a cost in 14 other intervals of the window got a weight no line can have, and on that day the estimate was up to $5,463 off. Without that day it is 0.88. New York's goes from 0.89 to 0.90 and SPP's from 0.91 to 0.92. The bar for naming a line stays where it was, so events near that day that fail on the fit stay unexplained. | After seeing California's results. |
| 2026-12-29 | Section 10, Texas's files | The part on Texas is added. Its spikes are split into shared and local, checked and compared with the monitor from ERCOT's open files by year. No line is named, because older line costs need the account. The part lists the price parts, the checks of Q15 it can make, the monitor's reports, the second counts, and the choices for Q14 if the files are fetched later. | ERCOT's open page holds the system price and the adders for every dispatch run since 2014. That was found while looking for files that do not need the account. | Before any price in the window was split, before any Texas event was explained and before the monitor's reports were read. |
| 2026-12-29 | Q15, Texas's log | Customers cutting their use count from 100 MW in a dispatch run, and not from any figure above zero. Emergency power from a neighbor is no longer part of the check. | The file holds more than 100 stretches of a few megawatts, too small to be a call on customers. It has emergency power in one stretch only, in 2021, at the same 20,000 MW in every run, which is more than ERCOT's ties can carry. | Before any price in the window was split. The sizes were looked at by year, without their dates. |
| 2026-12-29 | Section 10, Texas's answer key | The five yearly reports of Texas's monitor were read and coded twice. One pass found 15 mentions and the other 19. All 15 are in both, with the same kind each time. The four that only one pass had were dropped, for want of a word on prices or a shortage or of a date for the storm. One more is of August 2019, before this study's window. The rest make 12 events: 8 that involve the real-time market and 4 about the day-ahead market only. With 8 at most to score, Texas's comparison is listed without a percentage. | Q16 asks for the key before the method is run. | Before any Texas event was explained. The table that splits its prices had been built, and checked on the quarter hours when every location paid the same. No event had been looked up in it. |
| 2026-12-29 | Q15, California's demand, wind and solar | These two checks are set against the same clock hour on the 30 days before, with at least 15 values, where every hour of those days was used. No other check or market changes. | A separate review of California's results found that these forecasts miss by the most at midday on nearly every day, so no evening could pass. At noon the median gap between demand and its forecast went from 3.7% in 2021 to 40.0% in 2026. With the old rule no hour from 5 p.m. to 6 a.m. passed the demand check in the whole window, against 29% of noon hours. In New York, SPP and Texas every clock hour passes 2% to 12% of the time, so their rule stands. Demand was seen in 1 of the 50 events before and in 4 now, and wind and solar in none of 11 before and in 2 now. | After results. |
| 2026-12-29 | Q15, California's imports | Imports come from the interchange in Form EIA-930, as Texas's do, and not from the schedules OASIS lists over the ISO's ties. | The same review. The schedules leave out power traded in the wider western real-time market. By them imports were unusually low at the peak of 12 of the 50 events, and by the federal figures at 2 of 48, against 3% of ordinary days. EIA's file has no figure for the other two. | After results. |
| 2026-12-29 | Q13, the location that rose the least | For every event the location whose price rose the least over the headline location's spike hours is found, and that rise is printed. A market-wide event says every location paid more only when that one did. Events are also counted by the share of the rise it was spared, with the cutoffs of Q13, a count that needs no reference point. The planned kinds stand. This holds for Texas as well. | The same review. The pages described market-wide as every location paying more at once. That is false for one of the 27 events New York has at its typical zone, June 8, 2022, and for one of California's 25, January 13, 2024. | After results for New York, SPP and California, and before any Texas event was explained. |
| 2026-12-29 | Section 10, California ISO's own table | The table of causes in the ISO's market performance reports is set next to this study's answers, for the days of the 50 events. A row counts when it covers a spike hour of the event at its main hub. It scores nothing. An event below the bar for naming a line says so when that table names a limit, and says whose answer it is. "Not explained by public data" stays where neither has one. | The same review found the reports and had compared them with the results by hand before the rows were coded. Every row was then read against the report's own words. | After results. |
| 2026-12-29 | Q14, a limit California's review questioned | No change. LDWP_IPP_NORTH, a limit on a line from Utah, keeps its weight in the fit. | The review asked whether it is a limit on schedules at a tie, which could not be in a hub's price. On May 2 to 4, 2023 it was the only line with a cost in about 60 intervals, and hub prices moved with that cost in a fixed ratio, about 0.29 at NP-15 and 0.41 at ZP-26. A limit on schedules would leave the hubs alone. | After results. |
| 2026-12-29 | Section 10, what ERCOT added in Texas | Each Texas event also gives two pieces of its shared part in dollars: ERCOT's charge for scarce reserves, which ended when December 5, 2025 began, and its reliability adder. The first is also given as a share of the rise in the shared part, for the events that began from June 10 to November 30, 2023 and for the ones before them without the February 2021 storm. So is the number of events in which a reserve price that was high for the month was under 5% of the price of power. The planned check, the kinds and the scores stand. | Reserve prices were high for the month at the peak of 31 of 49 events. In 17 of the 31 they were under 5% of the price of power, because this charge is close to zero on most days in Texas. The monitor's 2023 report says most of that summer's price spikes came from artificial shortages, and the size of the charge is what these files can show about that. The dates are the ones the report puts a cost on. | After results. |
| 2026-12-29 | Section 10, what ERCOT added in Texas | The charge for scarce reserves is given as a share of the rise by period: 2021 after the February storm, 2022, 2023 before June 10, June 10 to November 30, 2023, and December 1, 2023 to December 4, 2025. This replaces the one group of events before June 10, 2023. | That group was 3% against 20%, and nearly all of the 20% was 2022. ERCOT reset the charge on January 1, 2022 to start while more power is in reserve, and the monitor's 2022 report says that year's higher charge was largely because of it. In 2021 after the storm it was 7%, and from December 2023 on 4%, so a small charge is not special to the summer of 2023. | After results. |
| 2026-12-29 | Q6, ERCOT's hours in 2026 | ERCOT's real-time price page labels each row with the time its quarter hour ends. The code took the rows in order, and now it goes by the label. 1,117 location-hours on 9 days of 2026 had been stored 15 or 30 minutes early, because the page had skipped a quarter hour before them. The main window is not run again. What its numbers for ERCOT would be is printed on the methods page. The daily page and Texas's part of section 10 go by the label. | A separate review of Texas's results found it. With those hours put right ERCOT has 10,919 spike hours in place of 10,918, 9.3 per 1,000 hours in 2026 in place of 9.2, and the same 16.2 per 1,000 hours and $1.86 average gap over the window. The model's scores on it have not been worked out again. | After results. |
| 2026-12-29 | Q15, Texas's log | A call on customers is one entry, from the first dispatch run with 100 MW or more to the first one with less. Runs with a call and no more than an hour between them belong to the same entry. It counts on the day it began, and past midnight only in the hours when it was still on. | The same review. A call of the evening of September 6, 2023 ran until 12:45 a.m., and that made it count for a spike at 7 p.m. on the 7th. The check goes from 6 of 50 events to 5, and from 1% of ordinary days to 0%. | After results. |
| 2026-12-29 | Q13, the reference point | For each market the energy part of the price is fitted as a weighted average of the locations' prices, on March 2021 through 2023, and tried on later hours. The kinds of all events that hit one area and nowhere else are counted. The count by the least affected location, logged above, becomes a third row for each market in the main table, and an event says so when that count would call it something else. The pages now say that market-wide means congestion was 25% of the rise or less. They had said that most of the rise was in the part of the price every location pays. | The same review found that Texas's shared part is an average over the whole market, so when one large area spikes alone, some of its own rise counts as shared. None of the 30 events that hit only Houston comes out local. The same goes for SPP and California. In New York the weights of New York City and Long Island are zero, and 158 of the 190 events that hit only Long Island are local. The planned kinds and scores stand. | After results. |
| 2026-12-29 | Section 10, what ERCOT added in Texas | The storm of February 2021 is split at midnight as February 18 began: its spike hours, its size and its reliability adder from then on, and the hours at the cap on each side. The charge for scarce reserves is also given for the quarter hours when the system price was within a dollar of its highest cap. | The same review. The page put the whole adder down to the customers ERCOT had cut off. The monitor's 2021 report says the last order to cut customers off was called back just before that midnight, and 34 of the 168 spike hours and 49% of the adder came after it. The charge was never above $0.97 at the cap, so a small charge there says nothing about reserves. | After results. |
| 2026-12-29 | Q16, Texas's reports on a month | Eight passages of the monitor's yearly reports are printed on the events with a local part whose dates and main location they cover. Seven are about a month or two, and one gives prices for a day and no cause. They are in `monitors/context_ercot.csv`. They are not in the key and score nothing. | The same review. The pages said the reports give no dated cause for these events and left out that they do say what drove congestion in some of those months. 10 of the 22 events with a local part have a passage now. | After results. |
| 2026-12-29 | Section 10, what the pages print | A local share that would round onto 25% or 75% from the other side is printed with one more digit. A check whose hour has a value but too few earlier days to set it against prints the value and no verdict. | The same review. Three events print a share that read as if it were on the cutoff. One Texas event is from the first days after the reserve price came to mean something else, and its page said the figure was not published. | After results. |
| 2026-12-29 | Events, how size is added up | The code now does what the plan says: a location's size is the sum over all of its spike hours in the event. It had used only the location's largest run of hours when a gap split them into several. | A separate review of New York's results found it. The event of January 23 to 26, 2026 moves from the West zone, $22,593, to Mohawk Valley, $23,678. In California the event of December 9 to 10, 2022 moves from NP-15 to ZP-26, $6,253, and from 7th on the list to 3rd. No event joins or leaves either list, and no kind changes. SPP and Texas do not change. | After results. |
| 2026-12-29 | Q14 and Q15, when a New York price begins | A New York price begins at the stamp before its own, off-grid stamps included. The hour's reserve price, the start of the highest 5-minute price and the Long Island page go by that. | The same review. NYISO stamps a price when its interval ends. The code had taken five minutes off every stamp, which is wrong when an extra dispatch run adds a stamp in between, and it had read reserve prices one interval late. The record on Long Island began at 5:49 p.m. and not at 5:45. The hour then averages to NYISO's own hourly price. The reserve check at one event's peak hour goes from seen to not seen, so it is 38 of 50 where it was 39. | After results. |
| 2026-12-29 | Q14, one limit under two spellings | Two spellings of one contingency count as one constraint. | The same review. NYISO added a colon to a contingency's name on December 13, 2022, and the fit had learned the limit under one spelling and met it under the other. The event of December 12, 2022 at Capital now passes the bar and is named, leaning on nearby days. That makes 29 of 41 named in place of 28. No other verdict changes in any market. | After results. |
| 2026-12-29 | Q14, a second reading | New York's and California's events with a local part are read a second way. When one limit is the only one with a cost, the location's congestion over that cost is its weight there. Weights are read that way on the days of the main window and never on the event's own days, used when the cost was at least $5, the readings fall on 3 days or more and their 5th to 95th percentiles lie within 0.05. Their dollars are taken out and the search repeats. What no other day shows is solved, between -1 and 1, on every other interval of the event and tried on the intervals left out. It settles on a line when the bar of Q14 holds on those intervals, both halves put the same line first, the event has 4 intervals for each weight it has to show itself, and the first line's weight was read on other days or the charge cannot be matched without it. | The same review said that the page's "Not explained by public data" was wrong for 13 events, because public files do hold the answer. That holds for 5 of the 12 still open in New York, and for 5 of 13 in California. Where an event already had a line, the second reading puts the same one first in 25 of 25 and 5 of 5. The planned verdicts and counts stand, and the pages print the second reading next to them, marked as added after the results. | After results. |
| 2026-12-29 | Q14, a test of the printed ranges | Listed lines whose weight could be read directly on other days are counted, and so are the ones whose directly read dollars fall inside the printed 95% range. | The same review. The count is 41 of 51 in New York and 18 of 21 in California, so the ranges are somewhat narrow. The pages say so. The ranges themselves are left as the plan has them. | After results. |
| 2026-12-29 | Q14, what an entry lists | A line is listed when its range is clear of zero and it carried 3% of the charge, up or down, or when its range reaches zero and it carried 10%. An entry also gives the line that led in the highest hour alone when that is a different one, the kind of that hour when it differs, and a note when the two parts of the rise are 1% or more from adding up to the whole. | Both reviews. The first line of 16 events with no named line was missing from its own table, because its range reached zero. The two parts are measured from two medians, which need not add up to the median of the price. In the highest hour alone the named line also led in 19 of 29 events in New York, 13 of 15 in SPP and 11 of 12 in California. | After results. |
| 2026-12-29 | Q14, the bar and the charge it is held against | No change. The pages say that the bar is held against the intervals whose line costs can be used, and how many named events would miss it on their whole charge: 2 in New York, 1 in SPP and none in California. | The same review. The plan's rule on paired intervals implied it, and no page said it. | After results. |
| 2026-12-29 | Q14, a limit California's review questioned | No change. LDWP_IPP_NORTH keeps its weight in the fit. | Checked again with the second reading. When it is the only limit with a cost, hub prices move with it on some days (May 2022, May 2023) and not on others (March 13, 2022, March 19, 2025, November 29, 2026). California ISO's own table never names it for an event on the list. It is never the first line where the second reading settles on one. The evidence is mixed and one limit is not worth a rule of its own. | After results. |
| 2026-12-29 | Q13, one other location at a time | Next to the count by the least affected location, each event is set against every other location in turn, with the same cutoffs, and the counts are averaged. | A separate review of SPP's results. The count by the least affected location is easier to call local in a market with more locations, so it cannot be set side by side across markets, and the home page did that. Averaged, 13.2 of New York's 50 are market-wide, 19.0 of SPP's, 26.0 of California's and 28.6 of Texas's. The planned kinds stand. | After results. |
| 2026-12-29 | Q13, New York's reference point | The methods page names it: the Marcy 345 kV substation, near Utica, from section 2.18 of NYISO's Market Services Tariff. | The review of New York. The page had said that no public file names it. The zones around Marcy pay little congestion whatever happens, so the count at the typical zone leans toward market-wide in New York, and the page now says that too. | After results. |
| 2026-12-29 | Q14, costs a rule sets | The pages say how much of the line costs come from a rule. NYISO's tariff, section 17.1.4, raises the cost of a line over its limit in steps up to $4,000. The rows on a step are counted from November 14, 2023, when the monitor's 2023 report says the present steps began. SPP marks a line over its limit as breached, and those rows are counted over the whole window. | Both reviews. The page gave $4,000 as the highest cost reached and it is a cap. Since the steps began, 43% of New York's costs of $200 or more are on one. Breached lines hold 53% of SPP's line-cost dollars. | After results. |
| 2026-12-29 | Q15, the voltage of an outage | No change. The check for a likely trigger counts a circuit of 138 kV or more. How many events the other reading would change is printed. | The review of New York. The table above says "a new outage at that voltage", which can mean 138 kV or more, or the voltage of the circuit that went out. By the second reading the outages before two events, June 24, 2025 and March 28, 2022, would be called likely triggers. The code has used the first reading from the start. | After results. |
| 2026-12-29 | Q16, the reports on a month or a season | Passages of the monitors' reports about a month, a season or a long outage are printed for New York, SPP and California as well, in `monitors/context_<market>.csv`. A market-wide event prints only those about the whole market. This extends the row above on Texas. | Both reviews. The pages said that the reports give no dated cause and left out what they do say. The passages are not in the key and score nothing. | After results. |
| 2026-12-29 | Q16, New York's key | One citation is corrected: the reasons for August 25 to 27, 2021 are on page 32 of the 2021 annual report as well as page 139. Four notes now say that the monitor found Long Island short of reserves and that its reserve prices never showed it. The score is also counted with a step the operator took for one or two zones as that area's own cause. | The review of New York. No reason, kind or score changes. Counted the other way, 8 of 23 would agree in place of 6. The rule that a step by the operator acts on the whole market was set before any event was explained, so it stands. | After results. |
| 2026-12-29 | Section 10, the SPP case page | The page gives the size of the changes in output in the five minutes of the record price and how rare they are, the $600 cap on the price of regulation, and how many of the lines at $1,000 or more were over their limit. | The review of SPP. The page had said that none of the changes in output was unusual for the month. Coal and gas rose 654 MW in five minutes, as large a step as 0.3% of that month's, and hydro fell 260 MW, as large as 0.1%. The shortage of reserves that the files show explains less than half of the jump, and the page now says that the rest is not in them. | After results. |
| 2026-12-29 | Q14, Texas | Q14 is run for Texas, with the choices written under "Texas: what its files allow." Five things are added. (1) ERCOT gives every cost above zero and lists a line's two ends in the direction the power went. A limit that was full the other way round stays the same constraint, and its cost there gets a minus sign. (2) A run is in force until the next run ERCOT made, whether or not that one can be used, and no later than midnight. Before a gap of more than two hours it counts for five minutes. (3) The second reading is made for Texas too. (4) The four lines the monitor names for February 2021 are matched to ERCOT's names in `monitors/paths.csv`, from their stations and voltages alone. (5) The daily page names a line in Texas by the rule the other markets have. | The account at ERCOT was set up on December 29, 2026, and its archive holds the line costs and the prices by dispatch run back to January 2018. The sign was tested on October to December 2020, before the window: with the line from Pawnee to Calaveras full, its weight at the South zone was -0.20, and with the same line full the other way it was 0.31. New York's file marks the direction with a minus sign itself. | Before any line cost was set against a price in the window. The names, directions, days and total costs in the line files had been seen. |
| 2026-12-29 | Q15, Texas | Two checks are added for Texas from the same archive. Wind and solar against forecast: what ERCOT says they could have produced (`SYSTEM_WIDE_HSL`), less its forecast for the hour (`STWPF`, `STPPF`) in the last report posted before 10 a.m. the day before, set against the same clock hour on the 30 days before, with at least 15 values. Plant capacity on outage: the megawatts out in ERCOT's hourly report, without wind, solar and plants not yet in service, from the last report posted that day, by the rule SPP has. They also answer two of the monitor's reasons, plant outages and low wind. | ERCOT's open page keeps these reports for days, and the archive keeps them for years. ERCOT forecasts what wind and solar could produce, so power held back by a full line did not fall short of a forecast. The same clock hour is California's rule, and Texas has as much solar. | Before either report was read for any day in the window. |
| 2026-12-29 | Q15, Texas | Two details of the older files change how the row above is carried out. An hour's plants out are read from the report posted as that hour began. In 2021 a report listed only the hours still to come, so the last one of a day has nothing on that day. Files from before ERCOT added `SYSTEM_WIDE_HSL` say what wind and solar produced and not what they could have, so for those dates the check on wind and solar is not made, and the page says so. What they produced is not used in its place, because power held back by a full line would look like a forecast that failed. | February 2021 was the first month read, and it is laid out that way. | Before either check was run or any hour was set against an event. For February 2021 the average, the lowest and the highest of each figure had been seen (wind 648 to 22,414 MW, plants out 11,098 to 32,379 MW). |
| 2026-12-29 | Q16, one line the monitor names in Texas | The monitor's "Carmichael Bend to Decordova Dam 138 kV Line" of February 2021 is ERCOT's constraint 915__E. It had been matched to 805__A, the line from Carmichael Bend to the plant beside the dam. | ERCOT's operations report for December 2022 gives 915__E the name "Decordova Dam - Carmichael Bend Switch". The monitor says its line had a cost only in that February. 915__E had one in 425 runs that month and 805__A in none. The event is market-wide, so no line is named for it and no score or number changes. | After results. |
| 2026-12-29 | Q16, ERCOT's reports on a month | Each Texas event with a local part is set next to the limits that ERCOT's own report on that month gives as what drove congestion, in `monitors/months_ercot.csv`. The pages say how often the line with the most dollars is one of them, and how often the limit with the highest cost in the event's own hours is. | The monitor names a line for only one Texas event that had a spike, so its reports can't say much about the lines named here. ERCOT works its figures out from the same line costs this study reads, so a match supports an answer and doesn't test it. | After results. It scores nothing. |
| 2026-12-29 | Q14, how far the printed ranges miss | Next to how many of the direct readings fall inside the printed ranges, the pages give how far past the end of its range the farthest one lies, as a share of the event's congestion charge. | In Texas 17 of 28 fall inside, fewer than in New York and California, and that alone makes the ranges look worse than they are: no miss there is more than 1% of the charge past the end. California has one that is 16% past it, so the farthest is what gets printed. | After results. No range, verdict or count changes. |
| 2026-12-29 | Q16, the reports on a month or a season | The four markets' reports were searched again for every event whose entry had nothing from them, and 33 passages were added. A market-wide event prints a passage about its area when there is none about the whole market. Texas's file gains ERCOT's names for the lines a passage is about. When one of them is the line with the most dollars, the entry says so and prints the passage next to a dated cause too, and the pages count how often that happens. | A separate review. 35 entries said that the reports had nothing on those hours, and for all but 5 of them the reports do say something about the month, the season or the year. In 8 of Texas's 13 events with a named line a passage names the same line. The monitor works from the same line costs, so that supports an answer and can't test it. The passages are not in the key and score nothing. | After results. |
| 2026-12-29 | Section 10, what ERCOT added in Texas | The reason given above for 2022's higher charge is corrected. The monitor's 2022 report puts the charges of February and July mainly down to shortages, and only the other months' largely down to the change of January 1, 2022. That change made the charge reach its top while 3,000 MW are still in reserve, and cut the top from $9,000 to $5,000. The pages now give the share of the charge that February and July hold in the events of 2022. | The same review. The row above puts the whole year's higher charge down to the change, and those two months hold 74% of it. | After results. No share by period changes. |
| 2026-12-29 | Q14, costs a rule sets | California is added. Its tariff, section 27.4.3.2.2, sets the cost of a line let over its limit at the ISO's cap on offers, $1,000. On days when the higher cap applies the ISO scales that to $2,000 (its training on Order 831, April 28, 2021, pages 34 and 35). The pages give the share of its line costs that are exactly one of the two. | The same review. The pages said that New York, SPP and Texas have such a rule and left California out. Those costs are 2% of its rows and hold 12% of its line-cost dollars. | After results. |
| 2026-12-29 | Q14, the shortcut | The costliest line is compared with the line that moved the price most one line against another, whatever failure each limit guards against. When several lines tie for the highest cost, any of them counts as the costliest. | A second review of Texas's results, by a reader who worked ten events out again from ERCOT's raw files. The code had set each limit against each other limit, so one line under two failures counted as two lines, and in a tie it took whichever came first in the file. Costs at a cap tie often: in Texas two or more lines shared the highest cost in 3,842 of 11,959 cases. The share in which another line moved the price more goes from 40% to 22% in Texas, 21% to 19% in New York, 28% to 27% on Long Island, 57% to 55% in SPP and 42% to 41% in California. | After results. No event, range or verdict changes. |
| 2026-12-29 | Q14, Texas | When one of a limit's two stations gets a new name, the one that kept its own says which direction is which. | The same review. A Texas cost gets its sign from the alphabetical order of the two ends, so a new name could turn the sign round with the power going the same way. It had in 267 of 2,180,968 rows. Only one limit was renamed within the days of a single fit, 6217__B in August 2026, when its cost was small. A later rename of a costly limit would have thrown off the daily page for as long as 90 days. | After results. Texas was fit again. No event, line, range or verdict changes, and no printed score. |
| 2026-12-29 | Section 10, what ERCOT added in Texas | The quarter hours with the system price at its cap are counted against the cap in force: $9,000 to March 2, 2021, $2,000 from March 3 to the end of that year, and $5,000 since. | The same review. The count had used $9,000 for all of 2021. The monitor's 2021 report (pages 11, 12 and 40) says that the lower cap applied for the rest of the year, once the high gas prices of the February storm were over. The count goes from 45 to 49, and the highest charge for scarce reserves in any of them is still $0.97. | After results. |
| 2026-12-29 | Q14, how far the printed ranges miss | An event's first line is held against its printed range as well, in every event where the second reading puts the same line first. A pair is held against its range as one figure. | The same review. The row above says that no miss in Texas is more than 1% of the charge past the end. That covers only lines whose weights could be read on other days, and some entries print a second reading that lies well outside the range beside it. The first line is inside its range in 6 of 14 events in Texas, 17 of 27 in New York and 9 of 10 in California, and the farthest miss in each is 16% of the charge. In 4 of Texas's 8 misses the line also had a cost under a failure too rare to weigh, which its range leaves out. | After results. No range, verdict or count of named lines changes. |
| 2026-12-29 | Q14, naming a line | An event's row says so when a second line also carried at least a third of the charge with a range clear of zero. The event still counts once, under the first line. | The same review. On May 9, 2022 in Houston two limits on power from the north carried 38% and 35% of the charge, and the row named only the first. | After results. 5 of the 69 named events: 2 in New York, 1 in SPP and 2 in Texas. |
| 2026-12-29 | Q14, naming a line | Each named line is left out, both of the days the fit reads and of the event, and the other lines are added up again. When they still come within 20% of the charge, the entry says that they could stand in for it. | The same review. It found four of Texas's named events in which the test that the lines add up to the charge is passed without the named line, so that test says little about which line it was. | After results, and it changes no verdict. The others can't make up the charge in 25 of New York's 29 named events, 11 of SPP's 15, 10 of California's 12 and 9 of Texas's 13. |
