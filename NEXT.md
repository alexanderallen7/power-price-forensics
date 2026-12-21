# Where this stands

Phase 1 (the New York study) and Phase 2 (seven markets and two storm case studies) were finished on 2026-12-21. Phase 3 was started the same day and is part-way: the rules, inputs, models, scoring code and trading engine are written and tested, and no forecast has been scored yet. Phase 4 has not been started. Nothing has been pushed.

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

The plan's amendment log has eight entries. Two were made after seeing results: the load forecast error baseline in Phase 1, and two descriptive spread numbers in Phase 2. One changes only how numbers are printed.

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

## Phase 3: where it stopped (2026-12-21)

Done and committed:

- `docs/plan.md`: the seven bidding deadlines rechecked (MISO corrected to Eastern prevailing time) and every open detail of Q8 to Q10 fixed before any model was fit. Two later log entries, both made before any forecast existed: the median-based error as one more reported number, and refits every three months in place of every month, for run time.
- `src/ppf/features.py`: model inputs that each carry the time they became public, with a check that refuses anything public after the market's deadline. 38 tests.
- `src/ppf/model.py`: walk-forward LightGBM models (price, mean premium and seven quantiles, three event probabilities). 15 tests. LightGBM is pinned to 4.6.0 because 4.7.0 crashes on this machine.
- `src/ppf/scores.py` and `src/ppf/benchmark.py`: scoring rules, trailing benchmarks, the Diebold-Mariano test, the decision rule and the numbers to register. 17 and 11 tests.
- `src/ppf/backtest.py`: the paper trading engine and the shuffle test. 23 tests. It has no `run(res)` yet.

In the working tree and not committed:

- `src/ppf/cli.py` and `tests/test_cli.py`: the `model`, `benchmark` and `backtest` commands and a `phase3` sequence. `test_readme_lists_every_command` fails until `docs/README.template.md` lists the new commands, and the `backtest` command fails until `backtest.run` exists.

Running when the session ended:

- Six background fits covering all seven markets, writing `data/derived/pred_<market>_<variant>.parquet` and logs under `data/logs/`. If they were cut off, `python -m ppf model` refits only the markets whose stored forecasts are missing or out of date. PJM is the longest at roughly 40 minutes.

Next, in order:

1. Check that all eight forecast files exist: `pred_nyiso_full` and `pred_<market>_prices` for each of the seven markets.
2. Run `python -m ppf benchmark`. Nothing has been scored. If the model's error comes out more than 10% under the day-ahead price's, treat it as a bug and check timestamps and look-ahead first.
3. Write `backtest.run(res)`, test first: build the book from each market's headline forecasts, run the rules, the two cost checks and 1,000 shuffles, and register the `trading.*` numbers. A Sharpe ratio above 3 gets the same audit.
4. Site data, the Model and Trading pages, two figures, the README template and the methods page.
5. Run the whole test suite. It has not been run since Phase 3 began. It had 330 passing tests at the end of Phase 2.

## Phase 3: the starting notes, kept for reference

1. Read `docs/plan.md` section 6 (Q8 to Q10). The forecast targets, the information cutoff for each market, the benchmark and every trading rule are already fixed there. Amend the plan before running anything if a rule has to change, and log it.
2. Build the feature table with a hard rule that every input carries the time it became available, and a test that fails if any feature for operating day D was published after that market's day-ahead deadline on D-1.
3. Start with New York, where load, load forecast, fuel mix and temperature are already stored. The other markets have prices and little else, so decide and log which inputs each one gets before modeling.
4. Benchmark against the day-ahead price walk-forward (log loss, Brier score, calibration, pinball loss).
5. Run the virtual trading test only after the model is frozen, and run the same code on shuffled data. A profitable result is a bug until timestamps and look-ahead have been checked.

## Things worth knowing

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
