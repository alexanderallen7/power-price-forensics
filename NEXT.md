# Where this stopped

Stopped on 2026-12-20, part way through Phase 1 (the New York study). Phases 2 to 4 have not been started.

## Done and committed

- `docs/plan.md`: every question, threshold and trading rule, written before any analysis code. Three amendments logged, one of them made after seeing results (load forecast error).
- Ingest: NYISO prices, load, load forecast and fuel mix plus Open-Meteo temperature, Dec 2020 to Dec 2025. Raw files cached with checksums, Parquet store, DuckDB reads.
- The New York study, Q1 to Q5: `python -m ppf panel`, then `python -m ppf nyiso`, then `python -m ppf results`. RESULTS.md holds 462 numbers.
- Site data: `python -m ppf sitedata` writes `site/data/` (717 small JSON files, about 25 MB).
- Site source: five page templates (home, spike explorer, New York study, primer, methods), chart scripts, stylesheet and a vendored copy of D3.
- Site build: `python -m ppf site` writes `_site/` and refuses to build if a page shows a number that is not in RESULTS. It builds cleanly today.
- Tests: 151 passing (`python -m pytest`).

## Not done in Phase 1

1. **The pages have never been opened in a browser.** The templates, `home.js`, `explorer.js` and `nyiso.js` build without error, but nothing has been looked at. Expect layout and script fixes. To look: `python -m ppf site`, then `python -m ppf serve`, then open http://127.0.0.1:8377. Check each page at desktop and phone width.
2. `src/ppf/figures.py`: the README hero PNG and about six static PNGs in `docs/figures/`. Plan was to draw them with matplotlib from `site/data/nyiso/study.json` and `home.json`, same palette as the site.
3. `README.md`: answer first, hero image, live-site link, findings, methods, limitations, how to rerun. Plan was to render it from a template so its numbers come from the registry, and to check it with `sitebuild.check_text`.
4. CLI commands `figures`, `readme`, `phase1` and `all`. Today the steps are run one at a time: `ingest`, `panel`, `nyiso`, `results`, `sitedata`, `site`.
5. `.github/workflows/ci.yml` (tests plus the site build check) and a Pages deploy workflow. `daily-refresh.yml` belongs to Phase 4.
6. Tests still to add: `sitedata` output shapes and the TopoJSON decode, the same inputs giving the same Parquet and results files, the README number check, and a run of the study on a small synthetic set of zones.
7. The Phase 1 summary.

## Things to know before going on

- The repo link in `src/ppf/sitebuild.py` (`SITE["repo"]`) assumes the repository will be `github.com/alexanderallen7/power-price-forensics`. Change it there if the name differs.
- The site is meant to deploy from a GitHub Actions Pages artifact built from `_site/`, so Pages needs its source set to "GitHub Actions".
- The map draws zones as points at each zone's largest city. No clean public file of NYISO zone boundaries was found.
- The explorer shows 5-minute detail only for zone-days with a spike (about a third of them) and hourly detail for the rest. That keeps the data small.
- Published actual statewide load runs about 2.3% above the day-ahead forecast in every hour and year. The cause is unconfirmed. See the amendment log in the plan.
- The forecast file dated D is posted the morning of D-1, after the day-ahead market closes. The Phase 3 model must use the file dated D-1 or it will be looking ahead.
- Phase 2 keys have not been checked yet. Likely needed, all free: EIA, PJM Data Miner, ISO-NE web services, possibly ERCOT. Confirm each source works before building on it.
- Python 3.11 venv with pandas 2.x. `gridstatus` needs pandas 2.2 and is not installed yet.
