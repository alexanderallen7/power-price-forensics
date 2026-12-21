/* Home: the five-year New York price trace and the seven-market map with a year slider. */
(function () {
  const { C, fmt, frame, responsive, hover, showTip, hideTip } = PPF;

  function drawTrace(trace) {
    const start = new Date(trace.start + "T00:00:00Z");
    const days = trace.max_price.map((v, i) => ({ date: d3.utcDay.offset(start, i), v, n: trace.spikes[i] }));
    responsive(() => {
      const f = frame("#trace", { height: (w) => (w < 560 ? 170 : 210), margin: { top: 26, right: 10, bottom: 24, left: 46 },
        label: "Highest 5-minute real-time price in any New York zone on each day from 2021 through 2025" });
      const x = d3.scaleUtc().domain([days[0].date, d3.utcDay.offset(days[days.length - 1].date, 1)]).range([0, f.w]);
      const y = d3.scaleLinear().domain([0, d3.max(days, (d) => d.v)]).range([f.h, 0]);
      const ticks = [0, 2000, 4000, 6000];
      f.g.append("g").attr("class", "grid").selectAll("line").data(ticks).join("line").attr("x1", 0).attr("x2", f.w).attr("y1", (d) => y(d) + 0.5).attr("y2", (d) => y(d) + 0.5);
      f.g.append("g").selectAll("text").data(ticks).join("text").attr("x", -8).attr("y", (d) => y(d)).attr("dy", "0.35em").attr("text-anchor", "end").text((d) => (d === 0 ? "$0" : "$" + d3.format(",")(d)));
      f.g.append("text").attr("x", -f.m.left + 2).attr("y", -12).text("$/MWh");
      PPF.axisBottom(f.g, x, f.h, { values: d3.utcYear.range(days[0].date, d3.utcDay.offset(days[days.length - 1].date, 1)), format: d3.utcFormat("%Y") });
      const path = d3.path();
      days.forEach((d) => { if (d.v == null) return; const px = x(d.date) + 0.5; path.moveTo(px, y(0)); path.lineTo(px, y(Math.max(0, d.v))); });
      f.g.append("path").attr("d", path.toString()).attr("stroke", C.ink).attr("stroke-width", Math.max(0.6, f.w / days.length)).attr("fill", "none");
      const narrow = f.w < 560;
      const labels = narrow ? trace.labels.slice().sort((a, b) => b.price - a.price).slice(0, 2) : trace.labels;
      // Place the tallest labels first. A label that would sit on another label or on another
      // labeled peak moves beside its dot. A peak with no free spot is left unmarked.
      const placed = [];
      const hits = (b) => placed.some((p) => b.x0 < p.x1 + 6 && b.x1 > p.x0 - 6 && b.y0 < p.y1 + 2 && b.y1 > p.y0 - 2);
      labels.map((d) => Object.assign({}, d)).sort((a, b) => b.price - a.price).forEach((d) => {
        d.text = `${fmt.usd(d.price)}, ${d.zone}`;
        const px = x(new Date(d.date + "T00:00:00Z")), py = y(d.price), wd = d.text.length * 6.6;
        const ownDot = { x0: px - 5, x1: px + 5, y0: py - 5, y1: py + 5 };
        if (hits(ownDot)) return;
        const above = px > f.w - wd / 2 ? { anchor: "end", dx: 4, dy: -9, x0: px + 4 - wd, x1: px + 4 }
          : px < wd / 2 ? { anchor: "start", dx: -4, dy: -9, x0: px - 4, x1: px - 4 + wd }
          : { anchor: "middle", dx: 0, dy: -9, x0: px - wd / 2, x1: px + wd / 2 };
        const options = [above,
          { anchor: "start", dx: 9, dy: 4, x0: px + 9, x1: px + 9 + wd },
          { anchor: "end", dx: -9, dy: 4, x0: px - 9 - wd, x1: px - 9 },
          Object.assign({}, above, { dy: -24 })].filter((o) => o.x0 >= -f.m.left && o.x1 <= f.w + f.m.right);
        options.forEach((o) => { o.y0 = py + o.dy - 11; o.y1 = py + o.dy + 3; });
        const others = labels.filter((o) => o.date !== d.date).map((o) => {
          const ox = x(new Date(o.date + "T00:00:00Z")), oy = y(o.price);
          return { x0: ox - 5, x1: ox + 5, y0: oy - 5, y1: oy + 5 };
        });
        const onDot = (b) => others.some((p) => b.x0 < p.x1 && b.x1 > p.x0 && b.y0 < p.y1 && b.y1 > p.y0);
        const pick = options.find((o) => !hits(o) && !onDot(o));
        if (!pick) return;
        placed.push(pick, ownDot);
        Object.assign(d, { px, py, pick });
        placed.d = (placed.d || []).concat([d]);
      });
      const lab = f.g.selectAll("g.lab").data(placed.d || []).join("g").attr("class", "lab").attr("transform", (d) => `translate(${d.px},${d.py})`);
      lab.append("circle").attr("r", 4).attr("fill", C.orange).attr("stroke", "#f3f5f7").attr("stroke-width", 2);
      lab.append("text").attr("class", "label-strong").attr("x", (d) => d.pick.dx).attr("y", (d) => d.pick.dy)
        .attr("text-anchor", (d) => d.pick.anchor).attr("paint-order", "stroke").attr("stroke", "#f3f5f7").attr("stroke-width", 3)
        .text((d) => d.text);
      const focus = f.g.append("line").attr("y1", 0).attr("y2", f.h).attr("stroke", C.orange).attr("stroke-width", 1).style("display", "none");
      f.g.append("rect").attr("width", f.w).attr("height", f.h).attr("fill", "transparent")
        .on("pointermove", (event) => {
          const [mx] = d3.pointer(event);
          const i = Math.max(0, Math.min(days.length - 1, d3.utcDay.count(days[0].date, x.invert(mx))));
          const d = days[i];
          focus.style("display", null).attr("x1", x(d.date) + 0.5).attr("x2", x(d.date) + 0.5);
          showTip(event, `<b>${fmt.date(d.date)}</b><br>Highest 5-minute price: ${fmt.usd(d.v)}/MWh<br>Spike intervals, all zones: ${fmt.int(d.n)}`);
        })
        .on("pointerleave", () => { focus.style("display", "none"); hideTip(); });
    });
  }

  /* The seven markets on one map. Each dot is a hub or zone; the bars rank the markets. */
  function initMarkets(data) {
    const state = { metric: "spike_rate", year: 0 };
    const metrics = {
      spike_rate: { name: "Spike hours", title: "Spike hours per 1,000 hours", unit: "Spike hours per 1,000 hours, average location",
        format: (v) => d3.format(",.1f")(v), edge: (v) => String(v), bins: [2, 5, 10, 15, 20, 30] },
      rt_mean: { name: "Average price", title: "Average real-time price", unit: "$/MWh, average real-time price, average location",
        format: (v) => fmt.usd2(v), edge: (v) => fmt.usd(v), bins: [30, 40, 50, 60, 75, 100] },
    };
    const colors = C.seq.slice(1);
    // Label spots [longitude, latitude] for markets whose dots sit too close together for a label above them.
    const PLACED = [
      { m: "pjm", at: [-79.4, 35.3] }, { m: "nyiso", at: [-77.4, 45.5] }, { m: "isone", at: [-68.6, 46.6] },
      { m: "miso", at: [-88.2, 30.7], extra: true },      // MISO's southern hubs sit far from its northern ones
    ];
    const market = new Map(data.markets.map((m) => [m.key, m]));
    const byLoc = d3.group(data.loc_year, (d) => d.year, (d) => d.m + "|" + d.z);
    const byMarket = d3.group(data.market_year, (d) => d.year, (d) => d.market);
    const allYears = new Map(data.market.map((d) => [d.market, d]));
    const lastYear = data.years[data.years.length - 1];
    const endDate = new Date(data.window.end + "T00:00:00Z");
    const partial = endDate.getUTCMonth() < 11;
    const span = (y) => (y === 0 ? `2021 to ${PPF.MONTHS[endDate.getUTCMonth()]} ${lastYear}`
      : y === lastYear && partial ? `${y} through ${PPF.MONTHS[endDate.getUTCMonth()]} ${endDate.getUTCDate()}` : String(y));
    const land = { type: "FeatureCollection", features: data.shapes };

    function value(loc) { const row = byLoc.get(state.year).get(loc.m + "|" + loc.z); return row ? row[0][state.metric] : null; }
    function marketValue(key) { return state.year === 0 ? allYears.get(key)[state.metric] : (byMarket.get(state.year).get(key) || [{}])[0][state.metric]; }

    function draw() {
      const m = metrics[state.metric];
      const color = d3.scaleThreshold().domain(m.bins).range(colors);
      const f = frame("#map", { height: (w) => Math.round(w * 0.62), margin: { top: 4, right: 4, bottom: 4, left: 4 },
        label: `Map of 79 hubs and zones in seven U.S. power markets colored by ${m.title.toLowerCase()}` });
      const proj = d3.geoAlbersUsa().fitExtent([[2, 2], [f.w - 2, f.h - 2]], land);
      const geo = d3.geoPath(proj);
      f.g.selectAll("path.state").data(data.shapes).join("path").attr("class", "state").attr("d", geo).attr("fill", "#f3f5f7").attr("stroke", "#cfd5db").attr("stroke-width", 0.8);
      const r = f.w < 460 ? 4 : f.w < 700 ? 5.5 : 7;
      const nodes = data.locations.map((loc) => { const p = proj([loc.lon, loc.lat]); return { loc, px: p[0], py: p[1], x: p[0], y: p[1], v: value(loc) }; });
      const sim = d3.forceSimulation(nodes).force("x", d3.forceX((d) => d.px).strength(0.4)).force("y", d3.forceY((d) => d.py).strength(0.4))
        .force("collide", d3.forceCollide(r + 1)).stop();
      for (let i = 0; i < 200; i++) sim.tick();
      const dots = f.g.selectAll("circle.loc").data(nodes).join("circle").attr("class", "loc").attr("cx", (d) => d.x).attr("cy", (d) => d.y).attr("r", r)
        .attr("fill", (d) => (d.v == null ? "#ffffff" : color(d.v))).attr("stroke", (d) => (d.v == null ? C.axis : "#fff")).attr("stroke-width", 1.5);
      hover(dots, (d) => `<b>${d.loc.label}</b> (${market.get(d.loc.m).name} ${d.loc.kind})<br>${m.title}: ${d.v == null ? "no data" : m.format(d.v)}`);
      // one name per market, above its dots, except where the eastern markets crowd each other
      const groups = d3.group(nodes, (d) => d.loc.m);
      const names = Array.from(groups, ([key, list]) => ({ key, x: d3.mean(list, (d) => d.x), y: d3.min(list, (d) => d.y) - r - 6 }))
        .filter((d) => !PLACED.some((p) => p.m === d.key && !p.extra))
        .concat(PLACED.map((p) => { const xy = proj(p.at); return { key: p.m, x: xy[0], y: xy[1] }; }));
      f.g.selectAll("text.mk").data(names).join("text").attr("class", "mk label-strong").attr("x", (d) => d.x).attr("y", (d) => Math.max(11, d.y))
        .attr("text-anchor", "middle").style("font-weight", 700).style("font-size", f.w < 460 ? "10px" : "12px")
        .attr("paint-order", "stroke").attr("stroke", "#fff").attr("stroke-width", 3).attr("stroke-linejoin", "round").text((d) => market.get(d.key).name);

      const rows = data.markets.map((mk) => ({ mk, v: marketValue(mk.key) })).filter((d) => d.v != null).sort((a, b) => d3.descending(a.v, b.v));
      const top = d3.max(data.market_year, (d) => d[state.metric]);
      PPF.hbar("#rank", rows, { label: (d) => d.mk.name, value: (d) => d.v, format: m.format, max: top, color: (d) => color(d.v), unit: m.unit,
        left: 62, right: 58, aria: `${m.title} by market`,
        tip: (d) => `<b>${d.mk.name}</b>, ${d.mk.region}<br>${m.title}: ${m.format(d.v)}<br>Average over its hubs and zones` });
      document.querySelector("#map-title").textContent = `${m.title} by location, ${span(state.year)}`;
      const edges = [null].concat(m.bins);
      PPF.stepKey("#map-key", edges.map((lo, i) => (lo == null ? `Under ${m.edge(m.bins[0])}` : i === edges.length - 1 ? `${m.edge(lo)} and up` : `${m.edge(lo)} to ${m.edge(m.bins[i])}`)), colors);
    }

    const slider = document.querySelector("#year");
    const all = document.querySelector("#all-years");
    slider.min = data.years[0]; slider.max = lastYear; slider.value = lastYear;
    document.querySelector("#year-ticks").innerHTML = data.years.map((y) => `<span>${y}</span>`).join("");
    slider.addEventListener("input", () => { state.year = +slider.value; all.setAttribute("aria-pressed", "false"); draw(); });
    all.addEventListener("click", () => { state.year = 0; all.setAttribute("aria-pressed", "true"); draw(); });
    document.querySelectorAll("[data-metric]").forEach((b) => b.addEventListener("click", () => {
      state.metric = b.dataset.metric;
      document.querySelectorAll("[data-metric]").forEach((o) => o.setAttribute("aria-pressed", String(o === b)));
      draw();
    }));
    responsive(draw);
  }

  PPF.json("data/nyiso/home.json").then((data) => drawTrace(data.trace))
    .catch((err) => { document.querySelector("#trace").textContent = "The chart data did not load. Reload the page to try again."; console.error(err); });
  PPF.json("data/markets/markets.json").then(initMarkets)
    .catch((err) => { document.querySelector("#map").textContent = "The map data did not load. Reload the page to try again."; console.error(err); });
})();
