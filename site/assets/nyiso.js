/* The New York study: every chart on the page, drawn from data/nyiso/study.json. */
(function () {
  const { C, fmt, MONTHS, responsive } = PPF;
  const CLASS = [
    { key: "share_system", name: "System-wide", color: C.blue },
    { key: "share_congestion", name: "Local congestion", color: C.orange },
    { key: "share_losses", name: "Losses-tipped", color: C.aqua },
  ];
  const seq = (max, min = 0) => d3.scaleQuantize().domain([min, max]).range(C.seq);

  PPF.json("data/nyiso/study.json").then((S) => {
    const zone = new Map(S.zones.map((z) => [z.id, z]));
    const label = (id) => zone.get(id).label;
    const order = S.zones.map((z) => z.id);

    // Q1: where
    const byZone = S.spike_zone.slice().sort((a, b) => b.hours_per_year - a.hours_per_year);
    responsive(() => PPF.hbar("#c-zone", byZone, {
      label: (d) => label(d.zone), value: (d) => d.hours_per_year, format: (v) => d3.format(",.0f")(v), unit: "Hours in spike per year, 2021 to 2025",
      aria: "Hours in spike per year by zone",
      tip: (d) => `<b>${label(d.zone)}</b><br>${fmt.int(d.spikes)} spike intervals<br>${fmt.int(d.events)} events<br>${fmt.int(d.ge1000)} intervals at $1,000 or more`,
    }));

    // Q1: when
    const mh = d3.rollup(S.spike_month_hour, (v) => v[0].spikes, (d) => d.local_month, (d) => d.local_hour);
    const mhColor = seq(d3.max(S.spike_month_hour, (d) => d.spikes));
    responsive(() => PPF.matrix("#c-month-hour", {
      rows: d3.range(1, 13), cols: d3.range(24), left: 40, minWidth: 560, colSpace: 44,
      value: (r, c) => (mh.get(r) && mh.get(r).get(c)) || 0, color: (v) => mhColor(v),
      rowLabel: (m) => MONTHS[m - 1], colLabel: (h) => fmt.hour(h), xTitle: "Hour of day, Eastern time",
      aria: "Spike intervals by month and hour of day",
      tip: (d) => `<b>${MONTHS[d.r - 1]}, ${fmt.hour(d.c)}</b><br>${fmt.int(d.v)} spike intervals, all zones and years`,
    }));
    PPF.stepKey("#k-month-hour", mhColor.range().map((c) => { const [a, b] = mhColor.invertExtent(c); return `${fmt.int(a)} to ${fmt.int(b)}`; }), mhColor.range(), "Spike intervals:");

    // Q1: timeline by class
    const months = S.monthly_class.months.map((m, i) => ({ m, system: S.monthly_class.system[i], congestion: S.monthly_class.congestion[i], losses: S.monthly_class.losses[i] }));
    responsive(() => PPF.columns("#c-monthly", months, {
      x: (d) => d.m, height: 270, minWidth: 620, yTitle: "Spike intervals per month, all zones", yFormat: d3.format(","),
      parts: [{ value: (d) => d.system, color: () => C.blue }, { value: (d) => d.congestion, color: () => C.orange }, { value: (d) => d.losses, color: () => C.aqua }],
      xTicks: (m) => m.endsWith("-01"), xFormat: (m) => m.slice(0, 4),
      aria: "Spike intervals per month from 2021 through 2025, split by class",
      tip: (d) => `<b>${MONTHS[+d.m.slice(5) - 1]} ${d.m.slice(0, 4)}</b><br>System-wide: ${fmt.int(d.system)}<br>Local congestion: ${fmt.int(d.congestion)}<br>Losses-tipped: ${fmt.int(d.losses)}`,
    }));
    PPF.legend("#k-monthly", CLASS);

    // Q1: event length
    const ev = S.event_minutes, evTotal = d3.sum(ev, (d) => d.events);
    const evBins = [[5, 5, "5"], [10, 10, "10"], [15, 15, "15"], [20, 30, "20 to 30"], [35, 60, "35 to 60"], [65, 120, "65 to 120"], [125, 1e9, "over 120"]]
      .map(([lo, hi, name]) => ({ name, share: d3.sum(ev.filter((d) => d.minutes >= lo && d.minutes <= hi), (d) => d.events) / evTotal }));
    responsive(() => PPF.columns("#c-events", evBins, {
      x: (d) => d.name, height: 230, yTitle: "Share of spike events", yFormat: d3.format(".0%"), xTitle: "Event length, minutes",
      parts: [{ value: (d) => d.share, color: () => C.blue }], valueLabel: (d) => d3.format(".0%")(d.share),
      aria: "Share of spike events by length in minutes",
      tip: (d) => `<b>${d.name} minutes</b><br>${d3.format(".1%")(d.share)} of events`,
    }));

    // Q2: class mix
    const an = S.anatomy_zone.slice().sort((a, b) => order.indexOf(a.zone) - order.indexOf(b.zone));
    responsive(() => PPF.stackedShare("#c-class", an, {
      label: (d) => `${label(d.zone)} (${d.zone})`, parts: CLASS, left: 138, unit: "Share of the zone's spike intervals",
      aria: "Share of each zone's spike intervals classed system-wide, local congestion or losses-tipped",
      tip: (d) => `<b>${label(d.zone)}</b><br>System-wide: ${fmt.pct(d.share_system)}<br>Local congestion: ${fmt.pct(d.share_congestion)}<br>Losses-tipped: ${fmt.pct(d.share_losses)}<br>Mean spike price ${fmt.usd(d.mean_lbmp)}: energy ${fmt.usd(d.mean_energy)}, congestion ${fmt.usd(d.mean_congestion)}, losses ${fmt.usd(d.mean_losses)}`,
    }));
    PPF.legend("#k-class", CLASS);

    // Q2: which zones spike together
    const co = d3.rollup(S.co_spike, (v) => v[0].p, (d) => d.given, (d) => d.other);
    const coColor = seq(1);
    responsive(() => PPF.matrix("#c-cospike", {
      rows: order, cols: order, left: 126, minWidth: 520, colSpace: 20,
      value: (r, c) => co.get(r).get(c), color: (v) => coColor(v), cellText: (v) => Math.round(v * 100), darkText: (v) => v < 0.5,
      rowLabel: (id) => `${label(id)} (${id})`, colLabel: (id) => id, xTitle: "Chance, in percent, that the column zone is also in spike",
      aria: "For each zone in spike, the chance that each other zone is in spike at the same time",
      tip: (d) => `When <b>${label(d.r)}</b> is in spike,<br>${label(d.c)} is too ${fmt.pct(d.v)} of the time`,
    }));

    // Q2: breadth
    const total = d3.sum(S.breadth, (d) => d.stamps);
    responsive(() => PPF.columns("#c-breadth", S.breadth, {
      x: (d) => d.zones, height: 230, yTitle: "Share of spike intervals", yFormat: d3.format(".0%"), xTitle: "Zones in spike at the same time",
      parts: [{ value: (d) => d.stamps / total, color: () => C.blue }], valueLabel: (d) => d3.format(".0%")(d.stamps / total),
      aria: "How many zones are in spike at once",
      tip: (d) => `<b>${d.zones} zone${d.zones > 1 ? "s" : ""} at once</b><br>${fmt.int(d.stamps)} intervals, ${d3.format(".1%")(d.stamps / total)}`,
    }));

    // Q3: drivers
    const drivers = d3.group(S.driver_rates, (d) => d.driver);
    const BIN = {
      load_bin: { "0-50": "Bottom half", "50-80": "50th to 80th", "80-95": "80th to 95th", "95-99": "95th to 99th", "99-100": "Top 1%" },
      temp_bin: { "<20": "Below 20\u00b0F", "20-40": "20 to 40\u00b0F", "40-75": "40 to 75\u00b0F", "75-85": "75 to 85\u00b0F", ">=85": "85\u00b0F and up" },
      hour_block: { "0-5": "12 to 6 a.m.", "6-9": "6 to 10 a.m.", "10-15": "10 a.m. to 4 p.m.", "16-20": "4 to 9 p.m.", "21-23": "9 p.m. to 12 a.m." },
      error_bin: { "<-3": "Over 3% below", "-3 to -1": "1 to 3% below", "-1 to 1": "Within 1%", "1 to 3": "1 to 3% above", ">3": "Over 3% above" },
    };
    const binName = (d) => { const m = BIN[d.driver]; const s = (m && m[d.bin]) || d.bin; return s.charAt(0).toUpperCase() + s.slice(1); };
    const shownDrivers = ["load_bin", "temp_bin", "hour_block", "error_bin", "gas_bin", "wind_bin"];
    const driverMax = d3.max(S.driver_rates.filter((d) => shownDrivers.includes(d.driver)), (d) => d.rate);
    [["load_bin", "#c-d-load"], ["temp_bin", "#c-d-temp"], ["hour_block", "#c-d-hour"], ["error_bin", "#c-d-error"], ["gas_bin", "#c-d-gas"], ["wind_bin", "#c-d-wind"]].forEach(([key, el]) => {
      const rows = drivers.get(key);
      responsive(() => PPF.hbar(el, rows, {
        label: binName, value: (d) => d.rate, format: (v) => d3.format(".1%")(v), tickFormat: d3.format(".0%"), left: 116, right: 50, max: driverMax,
        unit: "Share of zone-hours with a spike", aria: rows[0].title,
        tip: (d) => `<b>${binName(d)}</b><br>${fmt.int(d.spikes)} spike hours in ${fmt.int(d.n)} zone-hours<br>${d.bin === d.base ? "This is the comparison group" : d3.format(".1f")(d.ratio_to_base) + " times the rate of the comparison group (" + binName({ driver: d.driver, bin: d.base }).toLowerCase() + ")"}`,
      }));
    });

    // Q3: day-ahead against real-time in spike hours
    const ratios = S.da_vs_rt.da.map((da, i) => da / S.da_vs_rt.rt[i]);
    const rBins = d3.range(0, 10).map((i) => ({ name: `${i * 10} to ${i * 10 + 10}`, tick: `${i * 10}`, lo: i / 10, hi: (i + 1) / 10 }));
    rBins.push({ name: "over 100", tick: "100+", lo: 1, hi: Infinity });
    rBins.forEach((b) => { b.share = ratios.filter((r) => r >= b.lo && r < b.hi).length / ratios.length; });
    responsive(() => PPF.columns("#c-ratio", rBins, {
      x: (d) => d.tick, height: 250, yTitle: "Share of real-time spike hours", yFormat: d3.format(".0%"),
      xTitle: "Day-ahead as % of real-time (each bar starts at its label)",
      parts: [{ value: (d) => d.share, color: (d) => (d.lo >= 1 ? C.gray : C.blue) }], valueLabel: (d) => d3.format(".0%")(d.share),
      aria: "Day-ahead price as a percent of real-time price in spike hours",
      tip: (d) => `<b>Day-ahead at ${d.name}% of real-time</b><br>${d3.format(".1%")(d.share)} of spike hours`,
    }));
    const byYear = S.da_warning.filter((d) => d.by === "year");
    responsive(() => PPF.hbar("#c-recall", byYear, {
      label: (d) => d.value, value: (d) => d.recall, format: (v) => d3.format(".0%")(v), tickFormat: d3.format(".0%"), left: 48, max: 1,
      unit: "Share of real-time spike hours", aria: "Share of real-time spike hours where day-ahead was also at spike level, by year",
      tip: (d) => `<b>${d.value}</b><br>${fmt.int(d.rt_spike_hours)} real-time spike hours<br>${fmt.int(d.hits)} also at spike level day-ahead`,
    }));

    // Q4: zone by hour grid
    const grid = d3.rollup(S.spread_grid, (v) => v[0], (d) => d.zone, (d) => d.local_hour);
    const lim = 8, steps = [-lim, -6, -4, -2, -0.5, 0.5, 2, 4, 6, lim];
    const divColors = C.divNeg.slice().reverse().concat([C.mid], C.divPos);
    const div = d3.scaleThreshold().domain(steps.slice(1, -1)).range(divColors);
    responsive(() => PPF.matrix("#c-grid", {
      rows: order, cols: d3.range(24), left: 126, minWidth: 640, colSpace: 44,
      value: (r, c) => grid.get(r).get(c).mean, color: (v) => div(v), mark: (d) => grid.get(d.r).get(d.c).significant,
      rowLabel: (id) => `${label(id)} (${id})`, colLabel: (h) => fmt.hour(h), xTitle: "Hour of day, Eastern time. A dot marks a cell that differs from zero after false discovery control.",
      aria: "Mean day-ahead minus real-time price by zone and hour of day",
      tip: (d) => { const g = grid.get(d.r).get(d.c); return `<b>${label(d.r)}, ${fmt.hour(d.c)}</b><br>Mean day-ahead minus real-time: ${fmt.usd2(g.mean)}<br>t = ${d3.format(".1f")(g.t)} over ${fmt.int(g.n_days)} days${g.significant ? "<br>Differs from zero after false discovery control" : ""}`; },
    }));
    PPF.stepKey("#k-grid", ["real-time higher by $6 or more", "$4 to $6", "$2 to $4", "$0.50 to $2", "within $0.50", "$0.50 to $2", "$2 to $4", "$4 to $6", "day-ahead higher by $6 or more"], divColors, "");

    // Q4: cumulative spread
    const start = new Date(S.spread_cumulative.start + "T00:00:00Z");
    const mk = (arr) => arr.map((v, i) => ({ t: d3.utcDay.offset(start, i), v }));
    const cum = [
      { name: "All other hours", color: C.blue, values: mk(S.spread_cumulative.outside_spikes) },
      { name: "Every hour", color: C.ink, values: mk(S.spread_cumulative.all) },
      { name: "Spike hours", color: C.orange, values: mk(S.spread_cumulative.in_spikes) },
    ];
    responsive(() => PPF.lines("#c-cum", {
      series: cum, yFormat: (v) => fmt.usd(v), yTitle: "Running total of daily mean (day-ahead minus real-time), $/MWh", height: 320,
      aria: "Running total of the day-ahead premium, split into spike hours and all other hours",
      tip: (i, t) => `<b>${fmt.date(t)}</b><br>All other hours: ${fmt.usd(cum[0].values[i].v)}<br>Spike hours: ${fmt.usd(cum[2].values[i].v)}<br>Every hour: ${fmt.usd(cum[1].values[i].v)}`,
    }));

    // Q4: histogram
    const hTotal = d3.sum(S.spread_hist.counts);
    const hist = S.spread_hist.counts.map((c, i) => ({ lo: S.spread_hist.edges[i], hi: S.spread_hist.edges[i + 1], share: c / hTotal }));
    responsive(() => PPF.columns("#c-hist", hist, {
      x: (d) => d.lo, height: 240, minWidth: 520, yTitle: "Share of zone-hours", yFormat: d3.format(".0%"),
      xTitle: "Day-ahead minus real-time, $/MWh (ends include everything beyond)",
      parts: [{ value: (d) => d.share, color: (d) => (d.lo >= 0 ? C.blue : C.orange) }],
      xTicks: (lo) => lo % 25 === 0, xFormat: (lo) => fmt.usd(lo),
      aria: "Distribution of the hourly day-ahead minus real-time spread",
      tip: (d) => `<b>${fmt.usd(d.lo)} to ${fmt.usd(d.hi)}</b><br>${d3.format(".1%")(d.share)} of zone-hours`,
    }));
    PPF.legend("#k-hist", [{ name: "Day-ahead above real-time", color: C.blue }, { name: "Real-time above day-ahead", color: C.orange }]);
  }).catch((err) => { document.querySelector("#c-zone").textContent = "The chart data did not load. Reload the page to try again."; console.error(err); });
})();
