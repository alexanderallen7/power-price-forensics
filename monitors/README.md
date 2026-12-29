# The answer key from the official market monitors

Each market has an independent monitor that publishes why its big price events happened. This folder
holds what those reports say about dated events, coded by the rules below before the method in
section 10 of [the plan](../docs/plan.md) was run on any of those events. The June 2025 heat wave is
the exception, and it is never scored. The reports are linked in `reports.csv` and none is copied here.

## What was read

New York: Potomac Economics' quarterly and annual reports for 2021 on. SPP: its Market Monitoring
Unit's quarterly and annual reports for 2021 on, and its three reports on single winter events.
There are no fourth-quarter reports for New York, because the annual report covers that quarter.
California: the Department of Market Monitoring's 23 quarterly reports for 2021 to the third quarter of
2026 and its five annual reports for 2021 to 2025. Texas: Potomac Economics' five yearly State of the
Market reports for 2021 to 2025. Its monthly and quarterly reports on Texas are charts and tables and
give no causes, so they were left out.

Every passage that names a day, a named storm, a heat wave or an emergency was read, with the text
around it, and the full page was opened when a passage was not clear on its own. The reports on California
and Texas cite a great many dated documents, so there a passage also had to say something about prices,
congestion, a shortage, an outage or an emergency, and citations were set aside.

## What counts as an entry

One mention of one event in one report. All of these must hold:

1. It has dates, and it covers at most ten days in a row. A list of separate days or periods is one
   entry for each. A named storm takes the dates the same report gives it.
2. The report says that energy prices, reserve prices or congestion were high on those days, or that
   the market was short of energy, reserves or ramp.
3. The report gives at least one reason.

Left out: money paid outside the price (uplift) or shortfalls in congestion revenue with no word on
prices or congestion, filings and rule changes, months and seasons, capacity prices, events in SPP's
western grid, and events in the parts of the western real-time market outside California ISO.

## What is coded

| Field | Meaning |
|---|---|
| `report`, `page` | The report's short name in `reports.csv` and the page of the PDF |
| `first_day`, `last_day` | The event's dates |
| `area` | The area in the report's own terms |
| `zones` | The locations of this study that area covers, by the table below |
| `effect` | `energy`, `reserves` or `congestion`: what the report says was high or short. More than one if it says so |
| `run` | `rt`, `da`, `both` or `unstated`: the real-time market, the day-ahead market, or both |
| `reasons` | Codes from the table below, only those the report gives for this event |
| `kind` | `market-wide`, `local` or `both`, from the reasons |
| `lines` | Any line, path or interface named for this event, as the report writes it |
| `note` | What happened, in at most 25 words of our own |

| Reason | Acts on | Used when the report says |
|---|---|---|
| `reserves_short` | the whole market | reserves, regulation or energy ran short across the market |
| `ramp_short` | the whole market | the market could not raise output fast enough |
| `high_demand` | the whole market | demand was high, from heat, cold or anything else |
| `demand_over_forecast` | the whole market | demand came in above the forecast |
| `plant_outages` | the whole market | plants were out, cut back, tripped or did not start |
| `fuel_cost` | the whole market | gas or oil was expensive or hard to get |
| `low_imports` | the whole market | imports were low or cut, or exports were high |
| `low_wind` | the whole market | wind or solar output was low or below forecast |
| `operator_action` | the whole market | a step by the operator set or moved the price: a call on demand response, an emergency purchase, a reserve pickup, a price cap |
| `line_limits` | one area | a line or path was at its limit, or congestion is named as the reason |
| `line_outages` | one area | a line or other grid equipment was out or cut back |
| `thunderstorm_alert` | one area | limits into Southeast New York were cut for a thunderstorm alert |
| `local_shortage` | one area | reserves or energy ran short in an area smaller than the market |

`kind` is `market-wide` when every reason acts on the whole market, `local` when every reason acts on
one area, and `both` when there is at least one of each.

A step the operator took counts as a reason for the whole market even in a row about one or two zones. Two
New York rows turn on that. Both are about steps taken for part of the state, and both would be scored as
matches if the step counted as that area's own reason. The rule was set before any event was explained, so
the score keeps it, and the site gives the other count next to it.

| Area in a New York report | Zones |
|---|---|
| Statewide, NYCA, or no area given | all |
| Eastern New York, east of Central-East | F, G, H, I, J, K |
| Southeast New York (SENY) | G, H, I, J, K |
| Lower Hudson Valley, Hudson Valley | G, H, I |
| New York City | J |
| Long Island | K |
| Capital | F |
| North | D |
| Mohawk Valley | E |
| Central | C |
| Genesee | B |
| West | A |
| Western New York | A, B |
| Upstate | A, B, C, D, E, F |

| Area in an SPP report | Hub |
|---|---|
| The whole market, or no area given | north, south |
| Nebraska, the Dakotas, Iowa, Minnesota, Montana, Wyoming | north |
| Oklahoma, Texas, New Mexico, Arkansas, Louisiana | south |
| Kansas, Missouri | north, south |

| Area in a California report | Hub |
|---|---|
| The whole ISO, the system, or no area given | np15, zp26, sp15 |
| Northern California, Pacific Gas and Electric's area (PG&E) | np15, zp26 |
| NP15, the Bay Area, Fresno and anywhere north of Path 15 | np15 |
| ZP26, Kern and anywhere between Path 15 and Path 26 | zp26 |
| Southern California, the areas of Southern California Edison (SCE) and San Diego Gas & Electric (SDG&E), SP15, Los Angeles, San Diego | sp15 |
| Path 15 from south to north | np15 |
| Path 15 from north to south | zp26, sp15 |
| Path 26 from north to south | sp15 |
| Path 26 from south to north | np15, zp26 |

| Area in a Texas report | Locations |
|---|---|
| All of ERCOT, the system, or no area given | all 13 |
| West zone, West Texas, Far West, the Permian Basin | the West hub and zone |
| Panhandle | the Panhandle hub |
| North zone, Dallas-Fort Worth | the North hub, the North zone and Rayburn |
| Houston, the Houston zone | the Houston hub and zone |
| South zone, South Texas | the South hub and zone, Austin Energy, CPS Energy (San Antonio) and LCRA |
| Rio Grande Valley, Corpus Christi, Laredo, the Gulf Coast south of Houston | the South hub and zone |
| Austin | Austin Energy |
| San Antonio | CPS Energy (San Antonio) |

The monitor counts Austin Energy, CPS Energy and LCRA in the South zone and Rayburn in the North zone, so
this table does too. When a Texas report names a limit on power leaving one area for another, the area is
the one the power was going to.

When a California report says that congestion raised prices in one area and lowered them in another, the
area is the one where prices rose. A chart or table on its own is not an entry in a California or a Texas
report. The text has to say that something was high or short on the day.

## Two codings

Each market's reports were coded twice, by two passes that did not see each other's answers. Both knew
this project's published numbers on how often prices spike. Neither had seen anything from it on why a
price spiked in that market, because none of that had been worked out. New York's and SPP's answers were
already public when California's reports were coded, and California's were known when Texas's were. The table
that splits Texas's prices into parts had been built by the time its key was settled. It had been checked on
the quarter hours when every location paid the same, and no event had been looked up in it.
`coding_1.csv` and `coding_2.csv` hold the passes as they were made.

Two mentions count as the same one when they come from the same report and share a day, a location and
something said to be high or short. Each is used once, starting with the pairs that overlap most.

| Market | First pass | Second pass | Found by both | Same kind |
|---|---|---|---|---|
| New York | 42 | 45 | 39 | 34 |
| SPP | 12 | 13 | 11 | 10 |
| California | 29 | 29 | 29 | 29 |
| Texas | 15 | 19 | 15 | 15 |

## How differences were settled

Every difference was settled from the report's page. `settled_nyiso.csv`, `settled_spp.csv`,
`settled_caiso.csv` and `settled_ercot.csv` list each mention with the decision and the reason for it,
including the eleven that were dropped. The rules above left some cases open, and these were added while
settling. No event of the market had been run through the method.

- **Charts.** A chart of a named day counts as the report saying so when it shows a statewide reserve
  price of $300 or more, or a cost of $1,000 or more for a named line. Only the days that pass are kept.
- **Congestion.** When congestion is the only thing a report says was high, lines at their limits are
  part of the reason, so `line_limits` is always coded.
- **Paths.** A path covers the zones it leads into. The reports define `Capital to Hudson Valley` as
  lines leading into Southeast New York, and `Central to East` as lines into eastern New York.
- **Lines at their limit and lines that were out** are kept apart, as `at_limit` and `out`. Only the first
  can be compared with the lines this study names. `paths.csv` says which of the operator's lines sit on
  each path or line a monitor names.
- **Ramping**, added with California. A report that says a market relaxed its own ramping requirement is
  saying that ramping ran short, so `ramp_short` is coded.
- **Short supply**, added with California. When too little supply is the only thing a report says was wrong
  on a day, `reserves_short` is one of the reasons.
- **Calls and appeals**, added with Texas. A call on customers to cut use, or an appeal to save power, is not
  by itself a word on prices or a shortage. The page has to say one of those too.
- **A date inside a storm**, added with Texas. The day a yearly limit was passed during a storm is not the
  storm's own date.

## The key

`key_nyiso.csv`, `key_spp.csv`, `key_caiso.csv` and `key_ercot.csv` are made from the settled mentions. Mentions
of the same locations whose dates overlap are one event, with the dates, reasons and lines of all of them. The
`use` column says what happens to it:

- `scored`: compared with this study's answer, if a price spiked there under the study's rule.
- `day-ahead only`: listed and not scored. The spikes in this study are in real-time prices.
- `worked example`: June 23 to 25, 2025, which was looked at before the rules were written.

One entry in Texas's key is thinner than the rest. For January 16, 2024 the 2024 report has a single line, on
one dispatch run in which the charge for scarce reserves reached $88. Without that entry the two answers would
agree on 3 of 7 Texas events, and on 5 of 7 at the typical location.

## Passages about a month or a season

`context_nyiso.csv`, `context_spp.csv`, `context_caiso.csv` and `context_ercot.csv` hold what the reports say
about a month, a season or a long outage that covers one of the 50 biggest events. The key only takes mentions
of ten days or less, so a cable that was out for eight months isn't in it, and neither is a month of expensive
gas. The cards used to say that the reports give no dated cause and stop there. Separate reviews, of Texas's
results and then of New York's, pointed out how much that leaves out.

There are 20 for New York, 20 for SPP, 24 for California and 21 for Texas, each in our own words with its page.
They were looked up after the results and they score nothing. The first search went by the dates of the events
and the lines named for them. A later review found cards that said nothing was found over a report that did
describe the month or the season, so the reports were searched again for every event with nothing. One event in
California and four in Texas still have nothing.

They're printed on events that have no entry in the key. The `about` column says whether a passage is about the
whole `market` or about an `area` or a line in it. A market-wide event gets the first kind, and the second only
when there is none of the first. "Central Texas" is read as Austin Energy and LCRA. The search was for the
events on the list, so the files don't hold everything the reports say about those months.

Texas's file has one more column, `lines`, with ERCOT's names for the lines a passage is about. When one of them
is the line with the most dollars in an event, the card says so, and it prints that passage next to a dated
cause too. That supports an answer and doesn't test it, because the monitor works from the same line costs.

## ERCOT's own report on a month

The monitor gives a dated cause that names a line for only one Texas event that had a spike, so the score can't
say much about the lines this study names there. ERCOT puts out a Monthly Operational Overview that gives the limits behind most
of the congestion in the areas where it cost the most. `months_ercot.csv` holds what those reports name, for
the 17 months that have a Texas event with a local part: the month, the page, ERCOT's area, its name for the
limit in the file of line costs, and the link. Two of the reports name only the line that would be lost, and
the note says which limit that is.

They were read after the results and score nothing. ERCOT works these figures out from the same line costs
this study reads, so a match shows that the line mattered in that month. It doesn't show what the line added
in the hours of the event.
