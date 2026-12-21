# Where this stands

Phase 1, the New York study, was finished on 2026-12-21. Phases 2 to 4 have not been started.

## What Phase 1 delivered

- `docs/plan.md`: every question, threshold and trading rule, written before any analysis code. Three amendments are logged, one of them made after seeing results (load forecast error).
- Ingest for NYISO prices, load, load forecast and fuel mix plus Open-Meteo temperature, December 2020 to December 2025. Raw files are cached with checksums under `data/`, which is not committed.
- The study, Q1 to Q5. `RESULTS.md` lists every number it produced.
- The site: home, spike explorer, New York study, primer and methods. `python -m ppf site` builds it into `_site/` and refuses to build if a page shows a number that is not in the registry.
- `README.md`, written from `docs/README.template.md` under the same number check.
- Seven static figures in `docs/figures/`.
- `.github/workflows/ci.yml`: tests, the site build, the README check, and a Pages deploy from `main`.
- The test suite (`python -m pytest`).

`python -m ppf phase1` reruns all of it from the stored data. `python -m ppf all` downloads anything missing first.

## Before the first push

- The links in `src/ppf/sitebuild.py` (`SITE["repo"]` and `SITE["url"]`) assume the repository is `github.com/alexanderallen7/power-price-forensics`. If the name differs, change them there and run `python -m ppf site` and `python -m ppf readme`.
- In the repository settings, Pages needs its source set to "GitHub Actions". Until then the deploy job fails and the "Live site" link in the README leads nowhere.
- The CI workflow has never run. It was written and checked by hand, and the same commands pass locally.

## Phase 2: where to start

1. Confirm the sources before building on them. `docs/plan.md` section 2 marks gridstatus and EIA-930 as "check at start of Phase 2", and nothing about them has been checked yet. For each of ERCOT, PJM, MISO, SPP, CAISO and ISO-NE, confirm free access to day-ahead and real-time hub or zone prices for 2021 through 2025.
2. Some of those will need a free key. The likely ones are EIA, PJM Data Miner, ISO-NE web services and the ERCOT public API, but none of that is confirmed. List what is needed and get the keys before writing ingest code. Keys go in `.env` (ignored by git) and in GitHub Actions secrets.
3. Put each market into the same Parquet layout NYISO uses (`data/lake/<market>/<dataset>/year=/month=`), with the same time rule: UTC interval starts, clock-change days kept as they are.
4. Check each market's price parts and sign convention on a sample month before trusting them, the way it was done for NYISO.
5. Then Q6 (comparison) and Q7 (Uri and Elliott case studies) as the plan lays them out, with their site pages and the Uri GIF.

## Things worth knowing

- The map draws zones as points at each zone's largest city. No clean public file of NYISO zone boundaries was found.
- The explorer shows 5-minute detail for zone-days that had a spike, about a third of them, and hourly detail for the rest. That keeps `site/data/` small.
- Load forecast error is measured against the usual gap between NYISO's published actual load and its forecast. The reason for that gap could not be confirmed from NYISO documents. The plan's amendment log has the details.
- The NYISO load forecast file dated day D is posted on the morning of D-1, after the 5 a.m. day-ahead deadline. The Phase 3 model has to use the file dated D-1 to stay clear of look-ahead.
- The pages were checked in a desktop browser and at phone width in an emulated viewport. They have not been opened on a real phone.
- Figures use a font that ships with matplotlib so they come out the same on every machine.
