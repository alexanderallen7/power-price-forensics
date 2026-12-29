# Where this stands

The four phases were finished on 2026-12-21. A fifth round on 2026-12-22 made the study current, read every source's terms of use, added a second trading run and an exploratory model, and reworked the site for a first-time reader. The repository went public on 2026-12-22 and the site is live. "On GitHub" below says what has run there and what has not. A sixth round began on 2026-12-28 and asks why prices spiked. New York and SPP went public that day. California and Texas were added on 2026-12-29 and went public the same day.

## What changed on 2026-12-29

**California.** Its part of section 10 of `docs/plan.md` was written, and its monitor's 28 reports were read and coded twice, before any of its events was explained.

- 25 of the 50 biggest events were market-wide where prices rose the most, 23 were both and 2 were local. At the typical hub, a count set in advance, it is 30, 18 and 2. Nine of the 25 began in December 2022, when natural gas was very expensive in the West.
- 12 of the 25 with a local part have a named line. The limit on the lines that bring power in from Oregon leads 6 of them. The other 13 are not explained.
- From 2022 on, line costs account for 76% of California's congestion dollars, and for 68% with only the 90 days before each day.
- The monitor gives a cause for 15 events. Seven are about the day-ahead market only, and 5 of the other 8 had a spike here. The kind agrees in 2 of the 5, or 3 at the typical hub. Calling every event market-wide would also get 3.
- May 12, 2022 alone holds 72% of the squared error in California's fit since 2022. The R-squared is 0.58 with it and 0.88 without. No rule was changed for it, so the 4 events near that day that fail on the fit stay unexplained.
- A limit on trade over a tie has no dollars here. California ISO puts its cost into the price at the tie, so none of it is in a hub's price.

**A separate review of California** by a reader who had not seen the work found four things to fix:

- California's demand, wind and solar are now set against the same clock hour. Their forecasts miss by the most at midday, so against all hours no evening could stand out.
- Its imports now come from Form EIA-930. The ISO's own schedules leave out power traded in the wider western real-time market. Imports went from unusually low at the peak of 12 of 50 events to 2 of 48.
- "Every location paid more" is printed only when the least affected location's rise is above zero. For New York's June 8, 2022 event it was not true, and the live causes and home pages said it of all 27 market-wide events until this round was published.
- California ISO's own table of causes is shown next to this study's answer. It names the same line in 10 of the 12 named events, and names a limit in 12 of the 13 this study can't settle.

One suggestion was not taken: leaving a limit on a line from Utah out of the fit. Hub prices moved with its cost on days when nothing else was at its limit.

**Texas.** ERCOT's yearly files of system prices, adders and reserve prices are open to anyone, and with them the settled price splits into the shared part and the local part back to January 2021. Its page keeps what each line's limit cost for seven days. Older files come from the archive behind its free account, which was set up on December 29. The rules for fitting Texas's lines went into the plan's log before any were fit.

- 28 of the 50 biggest events were market-wide where prices rose the most, 15 were both and 7 were local. At the typical location, a count set in advance, it is 40, 9 and 1.
- Winter Storm Uri is the biggest: $1,028,606 more than usual for one megawatt in LCRA's zone over 168 spike hours. ERCOT's reliability adder was $560,705 of that, and $273,714 of the adder came after the last order to cut customers off had been called back.
- Reserve prices were unusually high at the peak of 31 of 49 events, and in 17 of those they were under 5% of the price of power.
- From June 10 to November 30, 2023, ERCOT's charge for scarce reserves was 3% of the rise in the shared part over 17 events. The monitor's own account is that most of the price spikes of June, August and September 2023 did not reflect true shortages. The small charge fits that and is thin support for it: it was 7% in 2021 after the storm, 2% in early 2023 and 4% from December 2023 on. Only 2022 stands out, at 23%. February and July hold 74% of that year's charge in these events, and the monitor puts those two months mainly down to shortages and the rest largely down to a change in the charge that January.
- The monitor gives a cause for 12 events and 8 are scored. The kind agrees in 4, or 6 at the typical location, and calling every event market-wide would get 6.
- The table that splits the prices was built before the answer key was settled. No event had been looked up in it. The plan's log and the methods page both say so.
- 13 of the 22 events with a local part have a named line, 9 of them firm. In 5 of the 13 it carries power toward Houston and in 3 it's on the edge of Austin. The second reading, set in advance for Texas, settles on a line in 4 of the other 9.
- From 2022 on, line costs account for 82% of Texas's congestion dollars, and for 74% with only the 90 days before each day. The forward fit beats the main one in 10 of 78 location-years, under the third at which the plan calls for an audit.
- The line whose limit cost the most is the wrong one to blame 22% of the time. ERCOT caps what a limit can cost, and costs at a cap hold 31% of its line-cost dollars.
- Where a line's dollars can be read directly, 17 of 28 fall inside the printed range, and no miss is more than 1% of the event's congestion charge past the end of it. An event's first line can be further off. Where the second reading puts the same line first, its dollars are inside the range in 6 of 14 events, and the farthest miss is 16% of the charge.
- ERCOT's own reports on the month name the same line in 9 of the 13, and the monitor's yearly reports do in 8, in passages about a month or a year. Both were looked up after the results and are worked out from the same line costs, so they score nothing. They are in `monitors/months_ercot.csv` and `monitors/context_ercot.csv`.
- A line the monitor names for February 2021, near the Decordova plant, had been matched to the wrong one of two circuits. It is put right, and no score changed.
- On December 18, 2026, 5 to 10 p.m. Central, the South load zone ran $101 to $120 while most of Texas ran $39 to $56. No hour reached the $200 a spike needs, so it is on no page. Run through the daily code, one line near Mission in the Rio Grande Valley (Frontera to South Mission, 138 kV) comes to $240 of the $250 of congestion over those five hours, and its cost sat at or near ERCOT's $3,500 cap. The fit at that zone is just under the bar, 0.48 against 0.50.

**A separate review of Texas** by a reader who had not seen the work rebuilt all 50 events from the raw files. The counts, the split, the answer key and the citations held, and it found no use of later information. These were fixed:

- In SPP, California and Texas the shared part of a price behaves like an average over the whole market. When one big area spikes alone, some of its own rise gets counted as shared. None of the 30 Texas events that hit only Houston comes out local. So the first count leans toward market-wide there, and each market now has a third row that goes by the least affected location: 19 market-wide in SPP, 23 in California, 15 in Texas and 3 in New York. The planned counts and scores stand.
- The page had put the whole February 2021 adder down to customers ERCOT had cut off. Nearly half of it came after the last of those cuts, while the price stayed at the cap for another 33 hours. The Uri page said something similar and is fixed too.
- ERCOT's charge for scarce reserves drops away when the price of power is at its cap, so a small charge in those hours says nothing about reserves. The page says so.
- A call on customers that ran past midnight had counted for a spike the next evening. The check went from 6 events to 5.
- The monitor's yearly reports do say what drove congestion in some months. Those passages are printed now, from `monitors/context_ercot.csv`. They are not in the key and score nothing.
- ERCOT's price pages were read in row order, and now they are read by their time labels.

**Two more reviews, after Texas's lines were named,** by two readers who had not seen the work.

One worked ten Texas events out again from the raw files, refit all 22 with a local part and looked for later information in the forward scores and the daily job. Every event figure matched, all 13 named lines came first in their event's own hours, and it found no later information. These were fixed:

- The test of the costliest line set each limit against each other limit and took the first of any that tied. Counted by line and with ties allowed, it was the wrong line in 22% of Texas's cases and not 40%. New York goes from 21% to 19%, Long Island from 28% to 27%, SPP from 57% to 55% and California from 42% to 41%. The live page says 21% for New York, 29% for Long Island and 57% for SPP until this round is published.
- The printed ranges miss by more than the pages said. An event's first line is now held against its range too: inside it in 17 of 27 events in New York, 9 of 10 in California and 6 of 14 in Texas, with the farthest miss at 16% of the charge in each.
- A row says when a second line carried a third of the charge as well, which is so in 5 of the 69 named events.
- Each named line is left out of the fit once. The others can't make up the charge in 25 of New York's 29 named events, 11 of SPP's 15, 10 of California's 12 and 9 of Texas's 13. The other 14 entries say that they could.
- A Texas limit keeps its sign when one of its stations gets a new name. It changed nothing that is printed, but a costly limit renamed later would have thrown off the daily page.
- ERCOT's price sat at its cap in 49 quarter hours and not 45, because the cap was $2,000 from March 3 to the end of 2021.

The other read every page as a hiring manager at a market monitor would, and checked all 50 Texas entries and about 30 cited report pages. These were fixed:

- 35 entries said that the monitor's reports had nothing on those hours. The reports were searched again, and 5 have nothing now.
- The home page's headline read as if it covered every market. New York's day-ahead price was below spike level in 74% of its spike hours, and in Texas that is 47%, so the headline names New York.
- Texas's larger charge for scarce reserves in 2022 had been put down to a rule change. The monitor puts the months that hold most of it mainly down to shortages.
- California also has a rule that sets what a line over its limit costs. The pages had left it out.

Nobody has checked ERCOT's station names against a map of its own, and most entries for New York, SPP and California were not read again in these two.

**Separate reviews of New York and SPP** by two readers who had not seen the work. They rebuilt the events from the raw files. The counts by kind, the split, the comparison with the monitors and the forward scores held. These were fixed, and the fixes went live on 2026-12-29:

- An event's size now adds up all of a location's spike hours, as the plan says. New York's second biggest event is Mohawk Valley's, $23,678, where it was West's, and one California event goes from 7th on its list to 3rd. No event joined or left a list, and no kind changed.
- NYISO stamps a price when its interval ends, and an extra dispatch adds a stamp. Long Island's record began at 5:49 p.m., and the live page says 5:45. Reserve prices had been read one interval late.
- Two spellings of one limit had split it in two. 29 of New York's 41 are named now, where it was 28.
- A second and more direct reading of the line costs, in `src/ppf/direct.py`, settles 5 of New York's 12 open events and 5 of California's 13. In all 30 events that already had a line it puts the same one first. It is printed next to the planned answer and changes no count.
- The printed ranges run too narrow. Where a line's dollars can be read directly, they fall inside the range for 41 of 51 lines in New York and 18 of 21 in California.
- The count by the least affected location can't be compared across markets, because a market with more locations is more likely to hold one that was spared. Set against one other location at a time, 13.2 of New York's 50 are market-wide, 19.0 of SPP's, 26.0 of California's and 28.6 of Texas's. The home page uses this one now.
- Many line costs are set by a rule. New York's $4,000 is a cap in its tariff, and lines marked as over their limit hold 53% of SPP's line-cost dollars. In California costs of exactly $1,000 or $2,000, the ISO's two caps on offers, hold 12%.
- The page on December 13, 2026 said none of the changes in output was unusual. Coal and gas rose 654 MW in the five minutes of the record, a step that size came in 0.3% of the month's intervals, and the page says so. It also says that the shortage of reserves explains less than half of the jump.
- What the monitors' reports say about a month or a season is printed for New York, SPP and California too, from `monitors/context_<market>.csv`. It scores nothing.

Four suggestions were not taken:

- Printing the failure each limit guards against. The operators' names for those would have to be put into plain words one by one.
- Joining a renamed line by its id number. No event on New York's list has a station rename inside its window.
- Counting an outage at the voltage of the line that went out. The plan's words allow both readings, and by the other one two New York outages would be called likely triggers, June 24, 2025 among them. The rule stays and the pages say so.
- Leaving a limit on a line from Utah out of California's fit, looked at again. The evidence points both ways.

**Some ERCOT hours in the published study are misdated.** ERCOT's real-time page skips a quarter hour now and then, and the study took its rows in order. So 1,117 location-hours on 9 days of 2026 are stored 15 or 30 minutes early, and are off by up to $37.73. With them put right, 5 of the 195 numbers in the four-market comparison would print differently, each by one in the last digit. ERCOT would have 10,919 spike hours in place of 10,918, and its 2026 rate would be 9.3 in place of 9.2. The 16.2 per 1,000 hours and the $1.86 average gap hold. The model's scores used the same hours and can't be restated without fitting it again. Nothing was rerun, and `live/history/ercot_prices.parquet` still holds those hours as they were. The methods page says all of this. Rerunning would change published numbers, so it is left as a decision.

**The daily job** has a part for California. For each day it asks OASIS for five files, about 25 seconds in all, and explaining an hour takes about 3 seconds. Run on December 24 and 27, 2026, it stored the same line costs and congestion as the study's own tables. For Texas it reads the prices and line costs of each dispatch run from the copies it already saves, and names a line by the same rules as the others. The days from June 1 to December 22, 2026 came from the archive once, 4.2 MB of files. Run on every spike day of 2026 through December 21, it would have called 11 of 44 market-wide and named a line on 6 of the other 33. Both ran on GitHub on December 29 and stored December 28. Neither has had to name a line there yet. In a clean copy with no account details, a whole run took 4 min 17 s on December 29, with a day of prices and line costs to fetch in all four markets.

SPP's explanation had been held back on about one day in four, because SPP never posts one or more of those days' five-minute files. A day counts as covered at 95% of its intervals now. The live page held those days back until 2026-12-29.

**SPP's committed line costs had a hole from December 1 to 22, 2026.** The study reads its newest days from a file per day. The function that fills the daily job's store read only the monthly tables, so the daily fit took those 22 days for ones with no line at its limit. It was found on 2026-12-29 by checking what that day's run had read. On December 28 it lowered the fit's score from 0.85 to 0.72 at South Hub and from 0.90 to 0.84 at North Hub, and it would have moved the dollars by line until late March. Nothing published used it. The live page had not explained an SPP hour yet, and the replay of 2026's spike days gives the same answer on all 75, because the three in December were market-wide. The study and the daily job now read SPP's line costs through one function, a table that lacks hours it counts as covered is refused, and a test checks the committed files of SPP, California and Texas.

**A weekly fact sheet.** `python -m ppf brief --week 2026-12-28` writes one page on the week's three biggest events to `notes/facts`. Outside New York it needs the 90 days of line costs before the event. Those are stored from June 2026 on, so it can't explain weeks before September 2026. Texas's price parts are stored from November 1, 2026 on, and it needs the 30 days before the event to know the usual level, so Texas starts in December 2026.

**A clash in the stylesheet.** The tables of lines on the causes and Long Island pages shared a class name with the home page's "Stack" paragraph, which made them grey and narrow. The table class is now `stacked`.

**Notes.** A Markdown file in `notes/` becomes a note on the site. The page and its place in the menu stay hidden until there is one. `notes/README.md` has the steps.

**Counts.** 51,208,946 rows, 1,600 tests, 11,038 numbers and 95 plan changes, 66 of them after a result. Before Texas's lines it was 40,200,664 rows, 1,484 tests, 10,315 numbers and 80 changes, 54 after. No number from before the study of causes changed. New York's part of that study did, for the reasons above.

**ERCOT's account.** Its three values are in `.env`, which git ignores. `python -m ppf archive` signs in and prints how far back each report goes. Everything the study needs is downloaded: 375 monthly files in `data/raw/ercot_archive`. Keep them, because ERCOT allows three downloads of a report in twelve months and wants them stored. They are cut down to what the study reads. `try/` in the same folder has six of ERCOT's files as they came, five of them for February 2021. Use the account only from the laptop. Nothing that runs every day reads it, and a test checks that. A run that needs it and can't find it stops at the start and says so.

## What changed on 2026-12-28

**Why prices spiked.** Section 10 of `docs/plan.md` has the rules, written before any spike was explained apart from the worked examples it lists. For the 50 biggest events in each market from January 2021 to November 2026, the price is split into a shared part and congestion, and congestion is put in dollars by power line. The operators publish what each full line's limit cost and not how much it counts at each location, so that part is estimated.

- New York: 41 of the 50 came at least partly from full lines, measured where prices rose the most, and the line could be named in 28. One of the two cables from Westchester to Long Island (Dunwoodie to Shore Road) leads the most, 9.
- New York at the typical zone that spiked: 17 local, 6 both and 27 market-wide. This second count was added after seeing the first, 23, 18 and 9, and is printed next to it.
- SPP: 28 of the 50 were market-wide. Of the other 22, 15 have a named line, and two pieces of equipment lead all of those.
- From 2022 on, line costs account for 86.9% of New York's congestion dollars and 74.0% of SPP's. With only the 90 days before each day it is 81.3% and 65.4%.
- Against the official monitors, the kind of cause agrees in 6 of 23 New York events and 4 of 7 in SPP. With the ten statewide entries taken at the typical zone New York's is 11 of 23, added after seeing the 6. Calling every event market-wide would have matched 11 and 6. That is a weak result and the page says so.

**Two cables.** Two 345 kV cables run from Westchester to Long Island: Dunwoodie to Shore Road (Y50 in NYISO's files) and Sprain Brook to East Garden City (Y49, whose far end is called Uniondale Hub since 2025). A page says which one it means the first time and "the Dunwoodie cable" after that. `line_names.PLAIN` holds the first form and `line_names.AFTER` the second.

**New pages.** `causes.html`, with `longisland.html` and `sppspike.html` replaying one evening each. The methods page has a section on all of it.

**The daily job** explains each day's highest hour in New York and SPP. On 42 New York days and 34 SPP days of 2026 it predicts the same congestion charge as the study's own fit, to the cent. In two clean copies of the repository on one laptop the job took 2 min 15 s with the new part and 1 min 37 s without.

**Texas files are being saved.** ERCOT's page keeps the prices of each dispatch run for about five days. The daily job stores a cut-down copy of each finished day, from December 23, 2026 on. If the job misses several days in a row, run `python -m ppf collect` by hand before ERCOT's page drops them. `python -m ppf linestore --market ercot` turns what it saved into the committed files. The hourly split of the price for December 22, 2026 is missing. It is one of the 30 days behind a usual level until January 21, and the prices and line costs of that day's runs are there.

**No earlier number changed.** All 3,361 registered before this round are the same, apart from the counts of the project itself. After this round: 36,195,643 rows, 1,092 tests, 6,723 numbers and 43 plan changes, 25 of them after a result. The rows come from NYISO, ERCOT, SPP and EIA. The daily price files read since those archives end, CAISO's own among them, and Open-Meteo's temperatures are stored apart and have never been in that count.

## What changed on 2026-12-22

**Data terms.** Each source's terms were read and are listed in the methods page's source table and the README. Three operators' own files are not used:

- PJM: its terms bar non-members from redistributing its data, and no key was requested.
- MISO: its terms bar reproducing its site's content, making derivative works and reading the site by script.
- ISO-NE: its terms grant no permission to reuse its content.

The request was for six markets. It became four because of MISO and ISO-NE. Both left the daily job and the live store, and their test fixtures were deleted. All three markets keep their place in the seven-market window through June 22, 2025, from EIA's public copy, and every page carries "PJM, MISO and ISO-NE data ends June 22, 2025."

**Two windows.** The main window is NYISO, ERCOT, SPP and CAISO from January 1, 2021 to November 30, 2026. The seven-market window through June 22, 2025 is kept as the second table and was not recomputed. Registry keys for the main window start with `main.`. Every page, the home page cards and the README name the window a number comes from.

**Q6 and Q9 rerun on the main window.** Texas spikes most (16.2 hours per 1,000) and California least (5.6). Only California's average day-ahead gap holds up ($3.89). The preregistered model raised the error in all four markets, by 6.9% to 48.5%, and met its rule in none. NYISO's and ERCOT's forecasts for 2022 to 2025 came out identical in both windows (1,227,240 of 1,227,240), and rerunning the seven-market scoring on the new code changed none of its 622 numbers.

**Gaps closed.** SPP's and CAISO's own archives filled 12,735 location-hours that EIA's copy lacks. SPP has no day left short.

**A second trading run**, labeled as added after the result: 1% of the current bankroll at risk per day, exposure capped at the bankroll, stop at zero. It finished up $83,852. One day made $67,913 of that, and the average day cannot be told apart from zero. A stricter shuffle that keeps a market's locations together was added with it. The trading page, the home page card and the README now lead with the finding that trading on the forecast lost money. No number of the planned run changed.

**An exploratory model** with demand, the operators' demand forecasts (both from EIA-930) and forecast temperature (Open-Meteo), in all seven markets, with the same deadline rule. It lost to the day-ahead price in all seven and did worse than the preregistered model in five. Registry keys start with `explore.`.

**The site.** An "In short" box under every title, "Details" toggles around the method sections, a "How it's built" section on the home page, grouped navigation with a menu button under 700 px, Open Graph and Twitter tags with a 1200 by 630 preview image, and a favicon. The README opens with one sentence, three findings and the site link.

**The live store** was rebuilt for four markets. The tally now starts on December 1, 2026 in all four. The cut-off check caught a real problem on the way: the first rebuild kept forecasts for December 1 to 21 that the old six-market store had made from its own prices and model fits. A rebuild now makes every forecast again, and all 3,480 checked forecasts match.

**The plan's amendment log** has 31 entries, 19 made after seeing a result and 12 before. Section 9 of `docs/plan.md` defines everything added in this round.

`python -m ppf phase5` reruns this round from the stored data: the exploratory inputs, the main window, the model fits and the scoring, then every output. `python -m ppf livebuild` and `python -m ppf livecheck` rebuild and check the live store.

## On GitHub

The repository is `github.com/alexanderallen7/power-price-forensics` and the site is at `https://alexanderallen7.github.io/power-price-forensics/`. Pages deploys from GitHub Actions. `SITE["repo"]` and `SITE["url"]` in `src/ppf/sitebuild.py` hold both addresses. If either changes, change them there and run `python -m ppf site` and `python -m ppf readme`.

**What has run.**

- CI passed on the first push: the tests, the site build with its number check, the README check and the deploy.
- "Daily refresh" was started once by hand on 2026-12-22 and passed. The store already held prices and forecasts through that day, so the run downloaded nothing and fit no model. Its commit changed only the times each market was last checked.
- The live site was opened at 1280 px and 390 px after the first deploy, every page with its toggles open. The link preview image loads from the live address.
- The scheduled run on 2026-12-23 was the first to download prices and fit models on GitHub. All four operators' sites answered it, and the step that downloads, fits and builds took a little over six minutes. The runs from 2026-12-24 to 2026-12-27 each stored a new day of prices and forecasts on their own, using the models kept from the 23rd.
- The run of 2026-12-29 at 21:54 UTC was the first with the explanations for all four markets. It took 3 min 47 s from start to publish and stored December 28 for each. GitHub's machines could read SPP's line costs, prices and reserve prices, California's line costs and reserves, and ERCOT's report pages.

**What has not.**

- Naming a line for SPP, California or Texas in the daily job. The highest hour in each of them was market-wide on December 28, so their fits were not needed. If GitHub's machines can't reach one of the files on some day, that market shows its price without an explanation and the rest of the page still updates.
- A refit at the start of a new three-month block. The next block starts on 2027-01-01, so the run that makes that day's forecast has to fit all four markets again.
- A link preview checker and a real phone. Both are still worth a look.

**Worth knowing about the workflows.**

- A push made by the daily job does not start CI, so the job builds and publishes the site itself.
- A run with nothing new still makes a commit, because it records when each market was last checked.
- GitHub turns off scheduled workflows in a public repository after 60 days with no activity. The job commits every day, which should count. If the page stops updating, look in the Actions tab first.

**The history.** The first 59 commits are as they were written. The 43 after them, from December 21 and 22, were combined into one before the first push. Some of them held files copied from MISO's and ISO-NE's own sites, and numbers computed from those files sat in the registry, RESULTS.md, the README and the pages of many more, so they could not be taken out one commit at a time. No commit in the repository holds them.

## Still open

1. **Four markets update, not six.** Adding MISO or ISO-NE needs written permission from the operator. Adding PJM needs a member account or its permission.
2. **NYISO's terms say nothing about reusing its price data.** The plan's rule is to use an operator's files where its terms allow republication or do not restrict it. NYISO falls under the second half. That is a judgment, and it is written that way on the methods page.
3. **MISO's repeated hours stay.** EIA's copy of MISO repeats the hour before at every hub in 27 hours on 25 days (216 location-hours, 0.07% of MISO's real-time data). Correcting them would take MISO's own archive, which its terms do not allow.
4. **Gaps in EIA's copy stay for PJM, MISO and ISO-NE**, for the same reason.
5. **CAISO is still short in 2021 to 2023.** Its archive only answers for about the last three years of prices, though its line costs reach back to 2020. 48 day-ahead days and 126 real-time days are missing at least one hour.
6. **The added months are not untouched data.** The daily tally had already scored the same model on most of the days from June 23, 2025 on before the main window was run.
7. **The second trading run's profit is not evidence of an edge.** It is one of three sizing rules tried on the same signals, chosen after the first failed, and the other two lost.
8. **MISO is where the exploratory model helped** (18.8% lower error than the preregistered model, p = 0.007). That is one of seven comparisons, made after results, on a market whose data ends in June 2025. It would need new data to count.
9. **Most of the tally's forecasts were made in one pass on 2026-12-22.** Only a forecast committed during its own day can be verified from the repository's history. The Yesterday page counts the two kinds apart, and that column grows by one a day once the job runs.
10. **ERCOT's real-time prices have no second source in the daily job.** A settled day-ahead day whose daily page has no table is read from ERCOT's yearly file. Real-time has no such fallback.
11. **Two sets of real-time differences in the overlap check were not traced.** ERCOT: 13 location-hours on December 4, 2025, by as much as $1.87, all in the last hour before ERCOT moved to a new real-time system at midnight. SPP: 2 on June 10, 2025. CAISO's 20, by as much as $43.70, match hours its own records say it corrected (9 on June 3, 2025) or filled in (11 on June 11 to 13, with no reason given). Those records list the hours but no prices, so the cause is not proven.
12. **A correction an operator posts after the job has fetched a day is not picked up.**
13. **A file layout change stops one market.** The parsers refuse a file whose columns they do not know. The market keeps its last day and the run's log names the file. The fix is a new fixture in `tests/fixtures/daily/` and a parser change.
14. **Page length.** With the toggles closed, the main pages run 600 to 850 words of text and captions. That is closer to three minutes than two at an ordinary reading pace.
15. **CAISO's evening hours** are the one place the first model's forecast tracked the gap. That was seen after the results and is written up as unconfirmed.
16. **Some Texas stations print as ERCOT's codes.** A name goes into words only when one of ERCOT's reports spells it out. HWRDTP to WELLBR, which the daily page would have named for August 23, 2026, is one that isn't settled.
17. **The fit's one setting sits at an end of its list.** In New York and SPP the largest penalty tried, 5,000, had the lowest error on 2021. In New York the error was 1.048 against 1.058 at 1,000, so a larger one might gain a little. In California the smallest, 1, had the lowest. The list was fixed first and was not extended.
18. **The outage at Astoria before Long Island's record price is not called likely.** Two circuits went out four minutes before it. The plan allows "likely" only when a new outage turns up in at most 20% of ordinary hours, and here it was 21.7%. The page gives both numbers.
19. **ERCOT's misdated hours of 2026** stay in the four-market window until someone decides to run it again. See December 29 above.
20. **SPP's tables end on December 22, 2026,** the last daily price file on hand when they were read. Running `python -m ppf lines --market spp` again would add later days and change the comparison counts of the daily page.

## What each phase delivered

- **Phase 1.** `docs/plan.md`, the NYISO ingest, the New York study (Q1 to Q5), the site's first pages, the README and the number check that guards both. `python -m ppf phase1`.
- **Phase 2.** Six more markets from ERCOT's files and EIA's copy, the seven-market comparison (Q6), and the Uri and Elliott case studies (Q7) with replay pages. `python -m ppf phase2`.
- **Phase 3.** Model inputs that carry the time they became public, walk-forward LightGBM models, the scoring (Q9) and the paper trading test (Q10). `python -m ppf phase3`. The first run fits every model and takes more than an hour on a 20-thread desktop.
- **Phase 4.** The daily job, the committed live store in `live/`, the Yesterday page and `.github/workflows/daily-refresh.yml`, which is set to run `python -m ppf refresh` at 15:30 UTC and usually starts some hours later. `python -m ppf phase4`.
- **Phase 5.** Everything under "What changed on 2026-12-22". `python -m ppf phase5`.
- **Phase 6.** Why prices spiked (Q13 to Q16), for all four markets. `python -m ppf phase6`, or `python -m ppf phase6 --market caiso` for one market.

`python -m ppf all` runs the study end to end and downloads anything missing first.

## Things worth knowing

- LightGBM is pinned to 4.6.0. Version 4.7.0 crashes with an access violation on this Windows machine.
- `PPF_THREADS` sets how many threads a model fit uses.
- `python -m ppf score` takes about a minute and a half, `python -m ppf backtest` a few minutes, most of it the shuffled runs. `python -m ppf livebuild` took about three minutes with the downloads cached, and `python -m ppf livecheck` about five.
- `live/` is 28 MB and `site/data/` is 28 MB. Both are committed. Every daily run adds or rewrites a few small files per market and makes one commit. The files behind the explanations add about 2.6 MB a year for SPP, 5.2 MB for California and 7 MB for Texas. New York's are read again from its monthly archives on every run and nothing is stored.
- `screenshots/` is not committed. It holds the last set of page pictures at desktop and phone width.
- Chrome will not open a headless window narrower than about 500 px, so a phone-width picture has to be taken through a 390 px frame.
- NYISO's load forecast file dated day D is posted on the morning of D-1, after the 5 a.m. day-ahead deadline. The model has to use the file dated D-1 to stay clear of look-ahead.
- Open-Meteo's archive of past temperature forecasts starts on March 25, 2021, so the exploratory model has no temperature forecast before then.
- EIA's bulk CSV server refuses requests that carry a browser-style user agent, so that source is fetched with none.
- EIA's ERCOT load file has no rows for February 10 through 18, 2021. Uri load comes from ERCOT's own archive.
- EIA's copy of SPP shows 5-minute prices near $53,000 in February 2021 that SPP later repriced to about $4,300. The repriced values are applied on top of EIA's, latest revision first.
- MISO runs on Eastern Standard Time all year. Its operating day and local hour follow that clock.
- ERCOT and SPP hours are the plain mean of their settlement intervals. CAISO uses the 5-minute market, not the 15-minute one.
- SPP posts its real-time day file about five days late, so the job reads yesterday's 288 five-minute files. On about one day in four it never posts one or more of them. A day's line costs and price parts are stored once each series covers 95% of the intervals, the last one included. An hour with a gap keeps its split and never gets a named line.
- NYISO keeps a daily price file for about ten days. Older days come out of its monthly zip, and a day that zip lacks is built from the 5-minute zip. New York's real-time prices for 19 days of July 2026 were built that way.
- Registered text rounds exact halves away from zero so a page table and RESULTS.md never disagree in the last digit. The site's market tables are formatted in the browser from full-precision JSON for the same reason.
- `live.*` numbers change every day, so they stay out of the README. CI checks that the committed README matches its template.
- A kept model is named by its settings and not by the prices it was fit on. `livebuild.build` removes a market's kept models and its stored forecasts before it forecasts, so a rebuilt store never reuses either.
- The site maps draw zones and hubs as points. No clean public file of NYISO zone boundaries was found, and a hub has no single address.
- The explorer shows 5-minute detail for zone-days that had a spike, about a third of them, and hourly detail for the rest. That keeps `site/data/` small.
- Load forecast error is measured against the usual gap between NYISO's published actual load and its forecast. The reason for that gap could not be confirmed from NYISO documents.
- NYISO stamps line costs by the minute of the dispatch run and prices by the interval. When it runs extra dispatches the two drift apart, and matching by nearest time picks the wrong lines. `pairing.py` matches them run by run.
- SPP's file server has no reserve prices for July 25 and December 10, 2026, and no load or wind for September 6, 2026.
- ERCOT has published notices of stale line-limit data (August 30, 2026) and of corrected prices (March 18, 2026). On both days its prices by dispatch run match the settled ones to the cent at every location and hour, and none of the 50 events is within 45 days of either.
- A script that starts worker processes needs an `if __name__ == "__main__":` guard on Windows.
- A test keeps every printed list of numbers under 512 KB so GitHub will show it. RESULTS.md is close to that, which is why the numbers on causes are in one file for each market, `results/causes_<market>.md`.
- Figures use a font that ships with matplotlib so they come out the same on every machine. The GIF uses one fixed palette for every frame.
