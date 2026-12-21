# Where this stands

Phase 1 (the New York study), Phase 2 (seven markets and two storm case studies) and Phase 3 (the forecasting model and the paper trading test) were finished on 2026-12-21. Phase 4, the daily update, has not been started. Nothing has been pushed.

## What Phase 1 delivered

- `docs/plan.md`: every question, threshold and trading rule, written before any analysis code.
- Ingest for NYISO prices, load, load forecast and fuel mix plus Open-Meteo temperature, December 2020 to December 2025. Raw files are cached with checksums under `data/`, which is not committed.
- The study, Q1 to Q5. `RESULTS.md` lists every number it produced.
- The site: home, spike explorer, New York study, primer and methods. `python -m ppf site` builds it into `_site/` and refuses to build if a page shows a number that is not in the registry.
- `README.md`, written from `docs/README.template.md` under the same number check.
- Seven static figures in `docs/figures/`.
- `.github/workflows/ci.yml`: tests, the site build, the README check, and a Pages deploy from `main`.

`python -m ppf phase1` reruns all of it from the stored data.

## What Phase 2 delivered

- Sources confirmed before anything was built on them, and the plan's source table rewritten. gridstatus and EIA-930 were dropped. Prices now come from ERCOT's yearly settlement point price files, EIA's Wholesale Electricity Market Portal (PJM, MISO, SPP, CAISO, ISO-NE) and SPP's repriced-interval files. None of them needs a key.
- Ingest for those sources into the same Parquet layout NYISO uses, plus ERCOT's hourly load archive and Open-Meteo temperature for the storm cities.
- Q6, the comparison: 79 hubs and zones, January 1, 2021 to June 22, 2025, one hourly spike rule, every market number also computed on the days all seven markets cover. Two second-source checks (EIA's copy against NYISO's and ERCOT's own files) and a data quality log.
- Q7, the case studies: Uri in ERCOT and Elliott in PJM and NYISO, at the finest resolution each source has.
- Site pages: "Seven markets", "Winter Storm Uri" and "Winter Storm Elliott", the last two with an hour-by-hour replay. The home page map now covers all seven markets, and the New York zone map moved to the New York page. The methods page covers both phases.
- Three more figures and `docs/figures/uri_replay.gif`.
- The README reports both phases.

`python -m ppf phase2` reruns Phase 2 from the stored data. `python -m ppf all` downloads anything missing first and runs both phases.

## What Phase 3 delivered

- `docs/plan.md`: the seven bidding deadlines rechecked and every open detail of Q8 to Q10 fixed before a model was fit.
- `src/ppf/features.py`: model inputs that each carry the time they became public, with a check that refuses anything public at or after a market's deadline.
- `src/ppf/model.py`: walk-forward LightGBM models, refit every three months. A prices model for all seven markets and a fuller one for New York. `python -m ppf model` stores forecasts under `data/derived/` and skips any market whose stored forecasts are current.
- `src/ppf/scores.py` and `src/ppf/benchmark.py`: Q9. The model did not pass its test in any market. Its error was higher than the day-ahead price's in all seven, by more than chance in six.
- `src/ppf/backtest.py`: Q10. The planned rule lost its whole bankroll in August 2023 and finished below 995 of 1,000 shuffled runs. A flat-size run, added after that result, also lost.
- Site pages "Forecast model" and "Trading test", two more figures, and the README, home page, methods page and primer updated.
- Checks made on the result: three days of the trading run recomputed by hand, and a test that day-ahead and real-time prices share a clock in every market.

`python -m ppf phase3` reruns Phase 3 from the stored data. The first run fits every model and takes more than an hour on a 20-thread desktop. PJM is the longest at roughly 40 minutes.

The plan's amendment log has fifteen entries. Four were made after seeing results: the load forecast error baseline in Phase 1, two descriptive spread numbers in Phase 2, and in Phase 3 the model's three descriptive checks and the flat-size trading run. One changes only how numbers are printed.

## Open items from Phase 2

1. **PJM needs a free account to go past June 22, 2025.** EIA stopped updating its copy of every market's files on 2025-06-24. PJM's own Data Miner API answers 401 without a key. The key is free and needs a sign-up at PJM's API portal (`apiportal.pjm.com`). Until it exists the comparison window ends on June 22, 2025 for all seven markets, because the window runs to the last day every market has both prices. With the key in `.env` as `PJM_API_KEY`, the next step is a small PJM ingest module and a rerun.
2. **July to December 2025 is not loaded for MISO, SPP, CAISO and ISO-NE either.** Each operator publishes its own files without a key, and none of that ingest is written. It only pays off once PJM is extended too, since the window is the shortest market.
3. **EIA's files have gaps**, between 3.3% and 6.2% of location-hours, with the longest run in the summer of 2023. Nothing is filled. Pulling those days from each operator's own archive would close them.
4. **Five markets use first-published prices.** Only SPP's corrections are applied. The two second-source checks put a size on what that misses for NYISO and ERCOT.
5. **Phase 4's daily update has to use each operator's own files**, since EIA's portal is frozen. That is the same work as items 1 and 2.

## Before the first push

- The links in `src/ppf/sitebuild.py` (`SITE["repo"]` and `SITE["url"]`) assume the repository is `github.com/alexanderallen7/power-price-forensics`. If the name differs, change them there and run `python -m ppf site` and `python -m ppf readme`.
- In the repository settings, Pages needs its source set to "GitHub Actions". Until then the deploy job fails and the "Live site" link in the README leads nowhere.
- The CI workflow has never run. It was written and checked by hand, and the same commands pass locally.
- `site/data/` is committed and is about 29 MB, most of it the spike explorer's per-day files.

## Open items from Phase 3

1. **The planned sizing rule is the weak part of Q10.** The caps allow up to 8,400 megawatt-hours a day against a $100,000 bankroll, so both the real run and most shuffled runs went broke. The result is reported as planned. A second preregistered test with caps tied to the bankroll would need new data to mean anything, since every setting would now be chosen after seeing 2022 to 2025.
2. **Six markets' models see only prices and the calendar.** Load, load forecasts and weather for the other six markets are not in the store. Adding them is the most direct way to give the model a fair second try, and it would be a new test on the same period, so it should be logged as exploratory.
3. **The model's test period ends June 22, 2025 for the five EIA markets**, for the same reason the comparison does.
4. **CAISO's evening hours are the one place the forecast tracked the gap.** That was seen after the results and is written up as unconfirmed.

## Phase 4: where to start

1. Read `docs/plan.md` for what the daily update has to produce and the "Yesterday on the grid" page.
2. Confirm a daily source for each market before building on it. EIA's portal is frozen, so the update has to read each operator's own files. NYISO's daily CSVs are already handled by the Phase 1 ingest. PJM needs the free key described under Phase 2's open items. The other five are not checked yet.
3. Write `.github/workflows/daily-refresh.yml`: fetch yesterday, rebuild the tables that changed, rerun the number check, build the site and deploy. Any key goes in a GitHub Actions secret and is read from the environment.
4. Decide whether the daily run refits models. Refitting is too slow for a daily job. Scoring yesterday's stored forecast against yesterday's prices is cheap.
5. `data/` is not committed, so the workflow needs the history it reads from somewhere. `site/data/` is committed and small. Work out what the daily job needs before choosing between a cache, a release asset and a slimmer history file.

## Things worth knowing

- LightGBM is pinned to 4.6.0. Version 4.7.0 crashes with an access violation on this Windows machine.
- `python -m ppf benchmark` takes about a minute and `python -m ppf backtest` about two, most of it the 2,000 shuffled runs.
- NYISO's load forecast file dated day D is posted on the morning of D-1, after the 5 a.m. day-ahead deadline. The model has to use the file dated D-1 to stay clear of look-ahead.
- EIA's bulk CSV server refuses requests that carry a browser-style user agent, so that source is fetched with none.
- EIA's ERCOT load file has no rows for February 10 through 18, 2021. Uri load comes from ERCOT's own archive.
- EIA's copy of SPP shows 5-minute prices near $53,000 in February 2021 that SPP later repriced to about $4,300. The repriced values are applied on top of EIA's, latest revision first.
- MISO runs on Eastern Standard Time all year. Its operating day and local hour follow that clock.
- ERCOT and SPP hours are the plain mean of their settlement intervals. CAISO uses the 5-minute market, not the 15-minute one.
- Registered text rounds exact halves away from zero so a page table and RESULTS.md never disagree in the last digit. The site's market tables are formatted in the browser from full-precision JSON for the same reason.
- The site maps draw zones and hubs as points. No clean public file of NYISO zone boundaries was found, and a hub has no single address.
- The explorer shows 5-minute detail for zone-days that had a spike, about a third of them, and hourly detail for the rest. That keeps `site/data/` small.
- Load forecast error is measured against the usual gap between NYISO's published actual load and its forecast. The reason for that gap could not be confirmed from NYISO documents.
- The pages were checked in a desktop browser and at phone width in an emulated viewport. They have not been opened on a real phone.
- Figures use a font that ships with matplotlib so they come out the same on every machine. The GIF uses one fixed palette for every frame.
