/* The comparison page: the four-market window from data/markets/main.json and the seven-market one
   from data/markets/markets.json. Both are drawn by the same code into ids that end in the window's name. */
(function () {
  const { C, fmt, frame, responsive, hover } = PPF;
  const one = d3.format(",.1f");
  const SEASONS = [["winter", "Winter"], ["spring", "Spring"], ["summer", "Summer"], ["fall", "Fall"]];
  const BINS = [2, 5, 10, 15, 20, 30];
  const colors = C.seq.slice(1);
  const rateColor = d3.scaleThreshold().domain(BINS).range(colors);
  const darkText = (v) => colors.indexOf(rateColor(v)) < 4;

  function table(sel, columns, rows) {
    const node = document.querySelector(sel);
    const head = columns.map((c) => `<th${c.num ? ' class="num"' : ""}>${c.name}</th>`).join("");
    const body = rows.map((r) => "<tr>" + columns.map((c, i) => `<td${c.num ? ' class="num"' : i === 0 ? ' class="name"' : ""}>${c.cell(r)}</td>`).join("") + "</tr>").join("");
    node.innerHTML = `<thead><tr>${head}</tr></thead><tbody>${body}</tbody>`;
  }

  /* Mean gap per market with its 95% interval. Filled dots are the ones the test tells apart from zero. */
  function gapChart(sel, rows, name) {
    const row = 30;
    const f = frame(sel, { height: rows.length * row + 40, margin: { top: 6, right: 70, bottom: 34, left: 62 },
      label: "Average day-ahead minus real-time price by market, with 95% intervals" });
    const lo = d3.min(rows, (d) => d.mean - 1.96 * d.se), hi = d3.max(rows, (d) => d.mean + 1.96 * d.se);
    const x = d3.scaleLinear().domain([Math.min(lo, 0), Math.max(hi, 0)]).nice().range([0, f.w]);
    const y = d3.scaleBand().domain(rows.map((d) => d.market)).range([0, f.h]);
    f.g.append("g").attr("class", "grid").selectAll("line").data(x.ticks(6)).join("line").attr("x1", (d) => x(d) + 0.5).attr("x2", (d) => x(d) + 0.5).attr("y1", 0).attr("y2", f.h);
    PPF.axisBottom(f.g, x, f.h, { ticks: 6, format: (v) => fmt.usd(v), title: "$/MWh, day-ahead minus real-time" });
    f.g.append("line").attr("x1", x(0) + 0.5).attr("x2", x(0) + 0.5).attr("y1", 0).attr("y2", f.h).attr("stroke", C.ink).attr("stroke-width", 1);
    const g = f.g.selectAll("g.row").data(rows).join("g").attr("class", "row").attr("transform", (d) => `translate(0,${y(d.market) + y.bandwidth() / 2})`);
    g.append("line").attr("x1", (d) => x(d.mean - 1.96 * d.se)).attr("x2", (d) => x(d.mean + 1.96 * d.se)).attr("stroke", (d) => (d.significant ? C.blue : C.ink2)).attr("stroke-width", 2);
    g.append("circle").attr("cx", (d) => x(d.mean)).attr("r", 5).attr("fill", (d) => (d.significant ? C.blue : "#fff")).attr("stroke", (d) => (d.significant ? "#fff" : C.ink2)).attr("stroke-width", 2);
    g.append("text").attr("class", "label-strong").attr("x", -8).attr("dy", "0.35em").attr("text-anchor", "end").text((d) => name(d.market));
    g.append("text").attr("x", (d) => x(d.mean + 1.96 * d.se) + 8).attr("dy", "0.35em").text((d) => fmt.usd2(d.mean));
    g.append("rect").attr("x", -f.m.left).attr("y", -row / 2).attr("width", f.width).attr("height", row).attr("fill", "transparent");
    hover(g, (d) => `<b>${name(d.market)}</b><br>Average gap: ${fmt.usd2(d.mean)}/MWh<br>95% interval: ${fmt.usd2(d.mean - 1.96 * d.se)} to ${fmt.usd2(d.mean + 1.96 * d.se)}<br>${d.significant ? "Different from zero after the correction for many tests" : "Cannot be told apart from zero"}<br>${fmt.int(d.n_days)} days`);
  }

  const SOURCE_OF = {
    main: { nyiso: "NYISO's files", ercot: "ERCOT's files", spp: "EIA to June 22, 2025, then SPP's files", caiso: "EIA to June 22, 2025, then CAISO's files" },
    seven: { nyiso: "NYISO's files", ercot: "ERCOT's files", spp: "EIA, with SPP's repriced intervals" },
  };

  /* Every chart and table of one window. `w` is "main" or "seven"; a target that is not on the page is skipped. */
  function draw(S, w) {
    const at = (id) => `#${id}-${w}`;
    const has = (id) => document.querySelector(at(id));
    const market = new Map(S.markets.map((m) => [m.key, m]));
    const name = (key) => market.get(key).name;
    const order = S.market.slice().sort((a, b) => d3.descending(a.spike_rate, b.spike_rate)).map((d) => d.market);
    const common = new Map(S.market_common.map((d) => [d.market, d]));
    const byMarket = new Map(S.market.map((d) => [d.market, d]));

    if (has("c-rate")) responsive(() => PPF.hbar(at("c-rate"), order.map((k) => byMarket.get(k)), {
      label: (d) => name(d.market), value: (d) => d.spike_rate, format: one, unit: "Spike hours per 1,000 hours, average location", left: 62, right: 50,
      aria: "Spike hours per 1,000 hours by market",
      tip: (d) => `<b>${name(d.market)}</b>, ${market.get(d.market).region}<br>${one(d.spike_rate)} spike hours per 1,000 hours<br>${one(d.ref_spike_rate)} at ${market.get(d.market).reference_label}<br>${fmt.int(d.locations)} locations`,
    }));

    const year = d3.rollup(S.market_year, (v) => v[0].spike_rate, (d) => d.market, (d) => d.year);
    if (has("c-year")) responsive(() => PPF.matrix(at("c-year"), {
      rows: order, cols: S.years, left: 62, cellH: 30, value: (r, c) => year.get(r).get(c), color: (v) => rateColor(v),
      rowLabel: name, cellText: one, darkText, aria: "Spike hours per 1,000 hours by market and year",
      tip: (d) => `<b>${name(d.r)}, ${d.c}</b><br>${one(d.v)} spike hours per 1,000 hours`,
    }));
    const season = d3.rollup(S.market_season, (v) => v[0].spike_rate, (d) => d.market, (d) => d.season);
    if (has("c-season")) responsive(() => PPF.matrix(at("c-season"), {
      rows: order, cols: SEASONS.map((s) => s[0]), left: 62, cellH: 30, value: (r, c) => season.get(r).get(c), color: (v) => rateColor(v),
      rowLabel: name, colLabel: (c) => SEASONS.find((s) => s[0] === c)[1], cellText: one, darkText, aria: "Spike hours per 1,000 hours by market and season",
      tip: (d) => `<b>${name(d.r)}, ${SEASONS.find((s) => s[0] === d.c)[1].toLowerCase()}</b><br>${one(d.v)} spike hours per 1,000 hours`,
    }));
    const key = [`Under ${BINS[0]}`].concat(BINS.map((b, i) => (i === BINS.length - 1 ? `${b} and up` : `${b} to ${BINS[i + 1]}`)));
    if (has("k-year")) PPF.stepKey(at("k-year"), key, colors, "Spike hours per 1,000 hours:");

    if (has("c-locations")) {
      const label = new Map(S.locations.map((l) => [l.m + "|" + l.z, l]));
      const locs = S.loc_year.filter((d) => d.year === 0).sort((a, b) => d3.descending(a.spike_rate, b.spike_rate));
      const ends = locs.slice(0, 8).concat(locs.slice(-8));
      responsive(() => PPF.hbar(at("c-locations"), ends, {
        label: (d) => `${label.get(d.m + "|" + d.z).label}, ${name(d.m)}`, value: (d) => d.spike_rate, format: one, left: 190, right: 50,
        unit: "Spike hours per 1,000 hours", color: (d) => rateColor(d.spike_rate), aria: "The eight locations with the most spike hours and the eight with the fewest",
        tip: (d) => `<b>${label.get(d.m + "|" + d.z).label}</b> (${name(d.m)})<br>${one(d.spike_rate)} spike hours per 1,000 hours<br>Average real-time price: ${fmt.usd2(d.rt_mean)}`,
      }));
    }

    if (has("t-measures")) table(at("t-measures"), [
      { name: "Market", cell: (d) => `${name(d.market)}` },
      { name: "Locations", num: true, cell: (d) => fmt.int(d.locations) },
      { name: "Spike hours per 1,000", num: true, cell: (d) => one(d.spike_rate) },
      { name: "Same, common days", num: true, cell: (d) => one(common.get(d.market).spike_rate) },
      { name: "Average real-time price", num: true, cell: (d) => fmt.usd2(d.rt_mean) },
      { name: "Standard deviation", num: true, cell: (d) => fmt.usd2(d.rt_sd) },
      { name: "Typical hourly move", num: true, cell: (d) => fmt.usd2(d.abs_change) },
      { name: "99th percentile minus median", num: true, cell: (d) => fmt.usd2(d.tail) },
      { name: "Highest hourly price", num: true, cell: (d) => fmt.usd2(d.rt_max) },
    ], order.map((k) => byMarket.get(k)));

    const tests = new Map(S.tests.filter((d) => d.series === "all locations").map((d) => [d.market, d]));
    const gaps = order.map((k) => tests.get(k)).sort((a, b) => d3.descending(a.mean, b.mean));
    if (has("c-gap")) responsive(() => gapChart(at("c-gap"), gaps, name));
    if (has("k-gap")) PPF.legend(at("k-gap"), [{ name: "Different from zero", color: C.blue }, { name: "Cannot be told apart from zero", color: C.ink2, kind: "line" }]);
    if (has("t-gap")) table(at("t-gap"), [
      { name: "Market", cell: (d) => name(d.market) },
      { name: "Average day-ahead", num: true, cell: (d) => fmt.usd2(d.da_mean) },
      { name: "Average real-time", num: true, cell: (d) => fmt.usd2(d.rt_mean) },
      { name: "Average gap", num: true, cell: (d) => fmt.usd2(d.spread_mean) },
      { name: "Gap in the median hour", num: true, cell: (d) => fmt.usd2(d.spread_median) },
      { name: "Average size of the gap", num: true, cell: (d) => fmt.usd2(d.spread_mean_abs) },
      { name: "p-value", num: true, cell: (d) => { const p = tests.get(d.market).p; return p < 0.001 ? "under 0.001" : d3.format(".3f")(p); } },
    ], order.map((k) => byMarket.get(k)));

    const cover = d3.group(S.coverage, (d) => d.market);
    if (has("t-coverage")) table(at("t-coverage"), [
      { name: "Market", cell: (d) => name(d.key) },
      { name: "Prices from", cell: (d) => SOURCE_OF[w][d.key] || "EIA" },
      { name: "Day-ahead hours missing", num: true, cell: (d) => fmt.pct(cover.get(d.key).find((c) => c.price === "da").missing_share, 1) },
      { name: "Real-time hours missing", num: true, cell: (d) => fmt.pct(cover.get(d.key).find((c) => c.price === "rt").missing_share, 1) },
      { name: "Days with no real-time price", num: true, cell: (d) => fmt.int(cover.get(d.key).find((c) => c.price === "rt").days_absent) },
    ], S.markets);
  }

  const failed = (id) => (err) => { const el = document.querySelector(id); if (el) el.textContent = "The chart data did not load. Reload the page to try again."; console.error(err); };
  PPF.json("data/markets/main.json").then((S) => draw(S, "main")).catch(failed("#c-rate-main"));
  PPF.json("data/markets/markets.json").then((S) => draw(S, "seven")).catch(failed("#c-rate-seven"));
})();
