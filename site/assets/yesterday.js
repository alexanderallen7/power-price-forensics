/* The "Yesterday on the grid" page, drawn from data/live/yesterday.json. */
(function () {
  const { C, fmt, frame, responsive, hover } = PPF;
  const signed = d3.format("+.1%");
  const signed0 = (v) => (Math.abs(v) < 1e-9 ? "0%" : d3.format("+.0%")(v));
  const BAND = "#cce3fd";
  // The same steps and colors as the quarter-by-quarter chart on the model page.
  const DIV = {
    bins: [-0.05, -0.01, 0.01, 0.05, 0.15, 0.4],
    colors: [C.divPos[3], C.divPos[1], C.mid, C.divNeg[0], C.divNeg[1], C.divNeg[2], C.divNeg[3]],
    names: ["Error down 5% or more", "Down 1% to 5%", "Within 1%", "Up 1% to 5%", "Up 5% to 15%", "Up 15% to 40%", "Up 40% or more"],
  };
  const changeColor = d3.scaleThreshold().domain(DIV.bins).range(DIV.colors);
  const money = (v) => (v == null ? "not published" : fmt.usd2(v));

  /* One market's day at its reference location: day-ahead, the model's forecast with its range, and real-time. */
  function day(sel, m) {
    const c = m.chart, n = c.hours.length;
    const f = frame(sel, { height: (w) => Math.max(190, Math.min(250, w * 0.62)), margin: { top: 12, right: 10, bottom: 26, left: 46 },
      label: `${m.name} at ${m.reference} on ${m.day_text}: day-ahead price, the model's forecast and the real-time price by hour` });
    const x = d3.scaleLinear().domain([0, n - 1]).range([0, f.w]);
    const values = [].concat(c.da, c.rt, c.pred, c.lo, c.hi).filter((v) => v != null);
    const y = d3.scaleLinear().domain([Math.min(0, d3.min(values)), d3.max(values)]).nice(4).range([f.h, 0]);
    PPF.axisLeft(f.g, y, f.w, { ticks: 4, format: fmt.usd });
    const marks = [0, 6, 12, 18].filter((h) => h < n);
    PPF.axisBottom(f.g, x, f.h, { values: marks, format: (i) => fmt.hour(c.clock[i]) });
    if (y.domain()[0] < 0) f.g.append("line").attr("x1", 0).attr("x2", f.w).attr("y1", y(0) + 0.5).attr("y2", y(0) + 0.5).attr("stroke", C.axis);

    const idx = d3.range(n);
    const has = (arr) => (i) => arr[i] != null;
    if (c.lo.some((v) => v != null)) {
      f.g.append("path").attr("fill", BAND).attr("opacity", 0.75)
        .attr("d", d3.area().defined((i) => c.lo[i] != null && c.hi[i] != null).x((i) => x(i)).y0((i) => y(c.lo[i])).y1((i) => y(c.hi[i]))(idx));
    }
    const line = (arr) => d3.line().defined(has(arr)).x((i) => x(i)).y((i) => y(arr[i]))(idx);
    // The model's line is drawn wider and under the day-ahead line, so both show where they coincide.
    [[c.pred, C.blue, 3.5, 0], [c.da, C.orange, 1.5, 0], [c.rt, C.ink, 2, 4]].forEach(([arr, color, width, halo]) => {
      if (halo) f.g.append("path").attr("d", line(arr)).attr("fill", "none").attr("stroke", "#fff").attr("stroke-width", halo).attr("stroke-linejoin", "round");
      f.g.append("path").attr("d", line(arr)).attr("fill", "none").attr("stroke", color).attr("stroke-width", width).attr("stroke-linejoin", "round");
    });

    const focus = f.g.append("line").attr("y1", 0).attr("y2", f.h).attr("stroke", C.ink).attr("stroke-width", 1).style("display", "none");
    f.g.append("rect").attr("width", f.w).attr("height", f.h).attr("fill", "transparent")
      .on("pointermove", (event) => {
        const i = Math.max(0, Math.min(n - 1, Math.round(x.invert(d3.pointer(event)[0]))));
        focus.style("display", null).attr("x1", x(i)).attr("x2", x(i));
        const range = c.lo[i] == null ? "" : `<br>Model's range: ${fmt.usd2(c.lo[i])} to ${fmt.usd2(c.hi[i])}`;
        const model = c.pred[i] == null ? "" : `<br>Day-ahead plus the model: ${fmt.usd2(c.pred[i])}`;
        PPF.showTip(event, `<b>${m.name}, hour starting ${fmt.hour(c.clock[i])}</b><br>Real-time: ${money(c.rt[i])}<br>Day-ahead: ${money(c.da[i])}${model}${range}`);
      })
      .on("pointerleave", () => { focus.style("display", "none"); PPF.hideTip(); });
  }

  /* One row per market: the change in error over the study's test period and over the days since. */
  function tally(sel, rows) {
    const row = 34, narrow = (document.querySelector(sel).clientWidth || 600) < 480;
    const f = frame(sel, { height: rows.length * row + 32, margin: { top: 6, right: narrow ? 56 : 70, bottom: 26, left: 62 },
      label: "Change in error from adding the model to the day-ahead price, by market, in the study and since" });
    const all = rows.flatMap((d) => [d.change, d.study_change == null ? 0 : d.study_change, 0]);
    const x = d3.scaleLinear().domain(d3.extent(all)).nice().range([0, f.w]);
    const y = d3.scaleBand().domain(rows.map((d) => d.key)).range([0, f.h]);
    const ticks = Math.max(3, Math.min(6, Math.floor(f.w / 80)));
    f.g.append("g").attr("class", "grid").selectAll("line").data(x.ticks(ticks)).join("line").attr("x1", (d) => x(d) + 0.5).attr("x2", (d) => x(d) + 0.5).attr("y1", 0).attr("y2", f.h);
    PPF.axisBottom(f.g, x, f.h, { ticks, format: signed0 });
    f.g.append("line").attr("x1", x(0) + 0.5).attr("x2", x(0) + 0.5).attr("y1", 0).attr("y2", f.h).attr("stroke", C.ink).attr("stroke-width", 1);
    const g = f.g.selectAll("g.row").data(rows).join("g").attr("class", "row").attr("transform", (d) => `translate(0,${y(d.key) + y.bandwidth() / 2})`);
    const withStudy = g.filter((d) => d.study_change != null);
    withStudy.append("line").attr("x1", (d) => x(d.study_change)).attr("x2", (d) => x(d.change)).attr("stroke", C.gray).attr("stroke-width", 2);
    withStudy.append("circle").attr("cx", (d) => x(d.study_change)).attr("r", 4.5).attr("fill", "#fff").attr("stroke", C.ink2).attr("stroke-width", 2);
    g.append("circle").attr("cx", (d) => x(d.change)).attr("r", 5.5).attr("fill", C.blue).attr("stroke", "#fff").attr("stroke-width", 2);
    g.append("text").attr("class", "label-strong").attr("x", -8).attr("dy", "0.35em").attr("text-anchor", "end").text((d) => d.name);
    g.append("text").attr("x", f.w + 8).attr("dy", "0.35em").text((d) => signed(d.change));
    g.append("rect").attr("x", -f.m.left).attr("y", -row / 2).attr("width", f.width).attr("height", row).attr("fill", "transparent");
    hover(g, (d) => `<b>${d.name}</b><br>Since the study: ${signed(d.change)} over ${fmt.int(d3.sum(d.months, (q) => q.n_days))} days`
      + (d.study_change == null ? "" : `<br>In the study: ${signed(d.study_change)}`));
  }

  PPF.json("data/live/yesterday.json").then((S) => {
    S.markets.forEach((m) => responsive(() => day(`#c-${m.key}`, m)));
    PPF.legend("#k-day", [
      { name: "Real-time price, what happened", color: C.ink, kind: "line" },
      { name: "Day-ahead price", color: C.orange, kind: "line" },
      { name: "Day-ahead plus the model's forecast", color: C.blue, kind: "line" },
      { name: "The model's 5% to 95% range", color: BAND },
    ]);

    const rows = S.markets.filter((m) => m.tallied);
    if (!rows.length) return;
    responsive(() => tally("#c-tally", rows));
    PPF.legend("#k-tally", [{ name: "Since the study ended", color: C.blue, kind: "dot" }, { name: "In the study's test period", color: C.ink2, kind: "ring" }]);

    const name = new Map(rows.map((d) => [d.key, d.name]));
    const months = Array.from(new Set(rows.flatMap((d) => d.months.map((q) => q.month)))).sort();
    const cell = new Map(rows.map((d) => [d.key, new Map(d.months.map((q) => [q.month, q]))]));
    const label = (c) => `${PPF.MONTHS[+c.slice(5) - 1]} ${c.slice(0, 4)}`;
    responsive(() => PPF.matrix("#c-months", {
      rows: rows.map((d) => d.key), cols: months, left: 62, cellH: 28, colSpace: 1, minWidth: 560, empty: "#ffffff",
      value: (r, c) => { const q = cell.get(r).get(c); return q ? q.change : null; }, color: (v) => changeColor(v),
      rowLabel: (k) => name.get(k), colLabel: (c) => (c.endsWith("-01") ? c.slice(0, 4) : c === months[0] ? label(c) : ""),
      aria: "Change in error against the day-ahead price by market and month since the study ended",
      tip: (d) => { const q = cell.get(d.r).get(d.c); return q ? `<b>${name.get(d.r)}, ${label(d.c)}</b><br>Day-ahead misses by ${fmt.usd2(q.mae_da)}<br>With the model: ${fmt.usd2(q.mae_model)}<br>Change in error: ${signed(q.change)}<br>${fmt.int(q.n_days)} days scored` : `<b>${name.get(d.r)}, ${label(d.c)}</b><br>No forecasts scored`; },
    }));
    PPF.stepKey("#k-months", DIV.names, DIV.colors);
    document.querySelector("#k-months").insertAdjacentHTML("beforeend", '<li><span class="swatch empty"></span>Not scored</li>');
  }).catch((err) => {
    const first = document.querySelector(".day-grid .chart");
    if (first) first.textContent = "The chart data did not load. Reload the page to try again.";
    console.error(err);
  });
})();
