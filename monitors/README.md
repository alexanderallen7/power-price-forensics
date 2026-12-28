# The answer key from the official market monitors

Each market has an independent monitor that publishes why its big price events happened. This folder
holds what those reports say about dated events, coded by the rules below before the method in
section 10 of [the plan](../docs/plan.md) was run on any of those events. The reports are linked in
`reports.csv` and none is copied here.

## What was read

New York: Potomac Economics' quarterly and annual reports for 2021 on. SPP: its Market Monitoring
Unit's quarterly and annual reports for 2021 on, and its three reports on single winter events.
There are no fourth-quarter reports for New York, because the annual report covers that quarter.

Every passage that names a day, a named storm, a heat wave or an emergency was read, with the text
around it, and the full page was opened when a passage was not clear on its own.

## What counts as an entry

One mention of one event in one report. All of these must hold:

1. It has dates, and it covers at most ten days in a row. A list of separate days or periods is one
   entry for each. A named storm takes the dates the same report gives it.
2. The report says that energy prices, reserve prices or congestion were high on those days, or that
   the market was short of energy, reserves or ramp.
3. The report gives at least one reason.

Left out: money paid outside the price (uplift) or shortfalls in congestion revenue with no word on
prices or congestion, filings and rule changes, months and seasons, capacity prices, and events in
SPP's western grid.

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

## Two codings

Each market's reports were coded twice, by two passes that saw neither each other's answers nor any
result of this study. `coding_1` and `coding_2` hold them as they were made. Differences were settled
from the report's page, and the settled key is `key_nyiso.csv` and `key_spp.csv`.
