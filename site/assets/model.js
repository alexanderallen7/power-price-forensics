/* The model page. The four-market window comes from data/model/main.json, the seven-market one from
   data/model/model.json and the exploratory model from data/model/explore.json. The two windows are drawn
   by the same code into ids that end in the window's name. */
(function () {
  const { C, fmt, frame, responsive, hover } = PPF;
  const signed = d3.format("+.1%"), pct1 = d3.format(".1%"), three = d3.format(".3f"), four = d3.format(".4f");
  const pValue = (p) => (p < 0.001 ? "under 0.001" : three(p));
  const signed0 = (v) => (Math.abs(v) < 1e-9 ? "0%" : d3.format("+.0%")(v));
  const EVENT_COLORS = [C.blue, C.orange, C.aqua];
  const DIV = {
    bins: [-0.05, -0.01, 0.01, 0.05, 0.15, 0.4],
    colors: [C.divPos[3], C.divPos[1], C.mid, C.divNeg[0], C.divNeg[1], C.divNeg[2], C.divNeg[3]],
    names: ["Error down 5% or more", "Down 1% to 5%", "Within 1%", "Up 1% to 5%", "Up 5% to 15%", "Up 15% to 40%", "Up 40% or more"],
  };
  const changeColor = d3.scaleThreshold().domain(DIV.bins).range(DIV.colors);

  function table(sel, columns, rows) {
    const node = document.querySelector(sel);
    const head = columns.map((c) => `<th${c.num ? ' class="num"' : ""}>${c.name}</th>`).join("");
    const body = rows.map((r) => "<tr>" + columns.map((c, i) => `<td${c.num ? ' class="num"' : i === 0 ? ' class="name"' : ""}>${c.cell(r)}</td>`).join("") + "</tr>").join("");
    node.innerHTML = `<thead><tr>${head}</tr></thead><tbody>${body}</tbody>`;
  }

  /* One row per market: a value with its 95% interval against zero. Filled dots have an interval clear of zero. */
  function intervals(sel, rows, o) {
    const row = 32, narrow = (document.querySelector(sel).clientWidth || 600) < 480;
    const f = frame(sel, { height: rows.length * row + 46, margin: { top: 6, right: narrow ? 58 : 76, bottom: 40, left: 62 }, label: o.aria });
    const all = rows.flatMap((d) => [o.lo(d), o.hi(d), o.ref ? o.ref(d) : 0, 0]);
    const x = d3.scaleLinear().domain(d3.extent(all)).nice().range([0, f.w]);
    const y = d3.scaleBand().domain(rows.map((d) => d.key)).range([0, f.h]);
    const ticks = Math.max(3, Math.min(6, Math.floor(f.w / 80)));
    f.g.append("g").attr("class", "grid").selectAll("line").data(x.ticks(ticks)).join("line").attr("x1", (d) => x(d) + 0.5).attr("x2", (d) => x(d) + 0.5).attr("y1", 0).attr("y2", f.h);
    PPF.axisBottom(f.g, x, f.h, { ticks, format: o.format, title: narrow ? null : o.title });
    f.g.append("line").attr("x1", x(0) + 0.5).attr("x2", x(0) + 0.5).attr("y1", 0).attr("y2", f.h).attr("stroke", C.ink).attr("stroke-width", 1);
    const g = f.g.selectAll("g.row").data(rows).join("g").attr("class", "row").attr("transform", (d) => `translate(0,${y(d.key) + y.bandwidth() / 2})`);
    g.append("line").attr("x1", (d) => x(o.lo(d))).attr("x2", (d) => x(o.hi(d))).attr("stroke", (d) => (o.filled(d) ? C.blue : C.ink2)).attr("stroke-width", 2);
    if (o.ref) g.append("line").attr("x1", (d) => x(o.ref(d))).attr("x2", (d) => x(o.ref(d))).attr("y1", -9).attr("y2", 9).attr("stroke", C.orange).attr("stroke-width", 3);
    g.append("circle").attr("cx", (d) => x(o.value(d))).attr("r", 5).attr("fill", (d) => (o.filled(d) ? C.blue : "#fff")).attr("stroke", (d) => (o.filled(d) ? "#fff" : C.ink2)).attr("stroke-width", 2);
    g.append("text").attr("class", "label-strong").attr("x", -8).attr("dy", "0.35em").attr("text-anchor", "end").text((d) => d.name);
    g.append("text").attr("x", f.w + 8).attr("dy", "0.35em").text(o.label);
    g.append("rect").attr("x", -f.m.left).attr("y", -row / 2).attr("width", f.width).attr("height", row).attr("fill", "transparent");
    hover(g, o.tip);
  }

  /* One row per market, one dot per way of adjusting the day-ahead price. */
  function versions(sel, rows, series) {
    const row = 32;
    const f = frame(sel, { height: rows.length * row + 46, margin: { top: 6, right: 16, bottom: 40, left: 62 }, label: "Change in error from three adjustments to the day-ahead price, by market" });
    const all = rows.flatMap((d) => series.map((s) => s.v(d))).concat([0]);
    const x = d3.scaleLinear().domain(d3.extent(all)).nice().range([0, f.w]);
    const y = d3.scaleBand().domain(rows.map((d) => d.key)).range([0, f.h]);
    const ticks = Math.max(3, Math.min(7, Math.floor(f.w / 80)));
    f.g.append("g").attr("class", "grid").selectAll("line").data(x.ticks(ticks)).join("line").attr("x1", (d) => x(d) + 0.5).attr("x2", (d) => x(d) + 0.5).attr("y1", 0).attr("y2", f.h);
    PPF.axisBottom(f.g, x, f.h, { ticks, format: signed0, title: f.w > 380 ? "Change in average error against the day-ahead price alone" : null });
    f.g.append("line").attr("x1", x(0) + 0.5).attr("x2", x(0) + 0.5).attr("y1", 0).attr("y2", f.h).attr("stroke", C.ink).attr("stroke-width", 1);
    const g = f.g.selectAll("g.row").data(rows).join("g").attr("class", "row").attr("transform", (d) => `translate(0,${y(d.key) + y.bandwidth() / 2})`);
    g.append("line").attr("x1", (d) => x(d3.min(series, (s) => s.v(d)))).attr("x2", (d) => x(d3.max(series, (s) => s.v(d)))).attr("stroke", C.gray).attr("stroke-width", 2);
    series.forEach((s) => g.append("circle").attr("cx", (d) => x(s.v(d))).attr("r", 5.5).attr("fill", s.color).attr("stroke", "#fff").attr("stroke-width", 2));
    g.append("text").attr("class", "label-strong").attr("x", -8).attr("dy", "0.35em").attr("text-anchor", "end").text((d) => d.name);
    g.append("rect").attr("x", -f.m.left).attr("y", -row / 2).attr("width", f.width).attr("height", row).attr("fill", "transparent");
    hover(g, (d) => `<b>${d.name}</b><br>Day-ahead price alone misses by ${fmt.usd2(d.mae_da)}<br>` + series.map((s) => `${s.name}: ${fmt.usd2(s.mae(d))} (${signed(s.v(d))})`).join("<br>"));
  }

  /* Forecast probability against how often the event happened, ten equal groups per event. */
  function reliability(sel, groups, events) {
    const f = frame(sel, { height: (w) => Math.min(360, Math.max(250, w * 0.7)), margin: { top: 22, right: 16, bottom: 40, left: 46 }, label: "Forecast probability against how often the event happened" });
    const all = groups.flatMap((g) => g.rows);
    const top = Math.min(1, d3.max(all, (d) => Math.max(d.mean_p, d.share)) * 1.08);
    const x = d3.scaleLinear().domain([0, top]).nice().range([0, f.w]);
    const y = d3.scaleLinear().domain(x.domain()).range([f.h, 0]);
    PPF.axisLeft(f.g, y, f.w, { ticks: 5, format: d3.format(".0%") });
    PPF.axisBottom(f.g, x, f.h, { ticks: Math.min(6, Math.floor(f.w / 70)), format: d3.format(".0%"), title: "Forecast probability" });
    f.g.append("text").attr("x", -f.m.left + 2).attr("y", -10).text("Share of hours it happened");
    const end = x.domain()[1];
    f.g.append("line").attr("x1", x(0)).attr("y1", y(0)).attr("x2", x(end)).attr("y2", y(end)).attr("stroke", C.ink2).attr("stroke-dasharray", "4 3");
    const line = d3.line().x((d) => x(d.mean_p)).y((d) => y(d.share));
    groups.forEach((grp, i) => {
      const color = EVENT_COLORS[i];
      f.g.append("path").attr("d", line(grp.rows)).attr("fill", "none").attr("stroke", color).attr("stroke-width", 2);
      const dots = f.g.append("g").selectAll("circle").data(grp.rows).join("circle").attr("cx", (d) => x(d.mean_p)).attr("cy", (d) => y(d.share)).attr("r", 4.5).attr("fill", color).attr("stroke", "#fff").attr("stroke-width", 2);
      hover(dots, (d) => `<b>${events[i].label}</b><br>Forecast: ${pct1(d.mean_p)}<br>Happened: ${pct1(d.share)}<br>${fmt.int(d.n)} hours in this group`);
    });
  }

  /* Average premium by hour of day: what happened and what the model forecast. */
  function hourly(sel, rows) {
    const f = frame(sel, { height: (w) => Math.min(360, Math.max(250, w * 0.7)), margin: { top: 22, right: 14, bottom: 40, left: 54 }, label: "Average real-time minus day-ahead price by hour of day, actual and forecast" });
    const x = d3.scaleLinear().domain([0, 23]).range([0, f.w]);
    const vals = rows.flatMap((d) => [d.prem, d.predicted]);
    const y = d3.scaleLinear().domain([Math.min(0, d3.min(vals)), Math.max(0, d3.max(vals))]).nice().range([f.h, 0]);
    PPF.axisLeft(f.g, y, f.w, { ticks: 5, format: fmt.usd2 });
    f.g.append("text").attr("x", -f.m.left + 2).attr("y", -10).text("$/MWh, real-time minus day-ahead");
    PPF.axisBottom(f.g, x, f.h, { values: [0, 6, 12, 18, 23], format: fmt.hour, title: "Hour of day, local time" });
    f.g.append("line").attr("x1", 0).attr("x2", f.w).attr("y1", y(0) + 0.5).attr("y2", y(0) + 0.5).attr("stroke", C.ink);
    const series = [{ color: C.ink2, v: (d) => d.prem }, { color: C.blue, v: (d) => d.predicted }];
    series.forEach((s) => f.g.append("path").attr("d", d3.line().x((d) => x(d.hour)).y((d) => y(s.v(d)))(rows)).attr("fill", "none").attr("stroke", s.color).attr("stroke-width", 2));
    const focus = f.g.append("line").attr("y1", 0).attr("y2", f.h).attr("stroke", C.ink).style("display", "none");
    f.g.append("rect").attr("width", f.w).attr("height", f.h).attr("fill", "transparent")
      .on("pointermove", (event) => {
        const d = rows[Math.max(0, Math.min(23, Math.round(x.invert(d3.pointer(event)[0]))))];
        focus.style("display", null).attr("x1", x(d.hour)).attr("x2", x(d.hour));
        PPF.showTip(event, `<b>${fmt.hour(d.hour)}</b><br>What happened: ${fmt.usd2(d.prem)}<br>Model's forecast: ${fmt.usd2(d.predicted)}`);
      })
      .on("pointerleave", () => { focus.style("display", "none"); PPF.hideTip(); });
  }

  const COUNT = { 4: "four", 7: "seven" };

  /* Every chart and table of one window. `w` is "main" or "seven"; a target that is not on the page is skipped. */
  function draw(S, w) {
    const at = (id) => `#${id}-${w}`;
    const has = (id) => document.querySelector(at(id));
    const rows = S.markets;
    const name = new Map(rows.map((d) => [d.key, d.name]));
    const eventRows = d3.group(S.events, (d) => d.event, (d) => d.key);

    // error against the day-ahead price
    const byGain = rows.slice().sort((a, b) => d3.descending(a.dm_mean, b.dm_mean));
    if (has("c-mae")) responsive(() => intervals(at("c-mae"), byGain, {
      value: (d) => d.dm_mean, lo: (d) => d.dm_mean - 1.96 * d.dm_se, hi: (d) => d.dm_mean + 1.96 * d.dm_se, filled: (d) => d.rule1 || d.worse,
      format: fmt.usd, label: (d) => signed(d.mae_change), title: "$/MWh of error removed by the model",
      aria: "Day-ahead error minus model error by market, with 95% intervals",
      tip: (d) => `<b>${d.name}</b><br>Day-ahead price misses by ${fmt.usd2(d.mae_da)} on average<br>Day-ahead plus the model misses by ${fmt.usd2(d.mae_model)}<br>Change in error: ${signed(d.mae_change)}<br>p-value: ${pValue(d.dm_p)}<br>${fmt.int(d.n_days)} days`,
    }));
    if (has("k-mae")) PPF.legend(at("k-mae"), [{ name: `Differs from zero after the correction for ${COUNT[rows.length] || rows.length} markets`, color: C.blue, kind: "dot" }, { name: "Cannot be told apart from zero", color: C.ink2, kind: "ring" }]);

    // three adjustments to the day-ahead price
    const series = [
      { name: "Plus the model's average gap", color: C.blue, v: (d) => d.mae_change, mae: (d) => d.mae_model },
      { name: "Plus the model's median gap", color: C.orange, v: (d) => d.mae_median / d.mae_da - 1, mae: (d) => d.mae_median },
      { name: "Plus last year's median gap, no model", color: C.aqua, v: (d) => d.mae_shift_change, mae: (d) => d.mae_shift },
    ];
    if (has("c-versions")) responsive(() => versions(at("c-versions"), byGain, series));
    if (has("k-versions")) PPF.legend(at("k-versions"), series.map((s) => ({ name: s.name, color: s.color, kind: "dot" })));

    // skill of the probability forecasts
    let event = S.event_names[0].key;
    const seg = document.querySelector(at("seg-event"));
    if (seg) {
    seg.innerHTML = S.event_names.map((e) => `<button type="button" data-k="${e.key}" aria-pressed="${e.key === event}">${e.label}</button>`).join("");
    const drawSkill = () => {
      const data = rows.map((m) => Object.assign({ key: m.key, name: m.name }, eventRows.get(event).get(m.key)[0])).sort((a, b) => d3.descending(a.bss, b.bss));
      intervals(at("c-skill"), data, {
        value: (d) => d.bss, lo: (d) => d.lo, hi: (d) => d.hi, ref: (d) => d.bss_level, filled: (d) => d.lo > 0 || d.hi < 0, format: signed0, label: (d) => signed(d.bss),
        title: "Brier skill against the trailing-year base rate", aria: "Brier skill score by market with 95% intervals",
        tip: (d) => `<b>${d.name}</b><br>Happened in ${pct1(d.rate)} of hours<br>Brier score, model: ${four(d.brier_model)}<br>Brier score, base rate: ${four(d.brier_base)}<br>Model's skill: ${signed(d.bss)} (${signed(d.lo)} to ${signed(d.hi)})<br>Skill of yesterday's price alone: ${signed(d.bss_level)}`,
      });
    };
    seg.addEventListener("click", (e) => {
      const b = e.target.closest("button"); if (!b) return;
      event = b.dataset.k;
      seg.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      drawSkill();
    });
    responsive(drawSkill);
    }
    if (has("k-skill")) PPF.legend(at("k-skill"), [{ name: "Model, interval clear of zero", color: C.blue, kind: "dot" }, { name: "Model, interval includes zero", color: C.ink2, kind: "ring" }, { name: "Yesterday's price alone", color: C.orange, kind: "tick" }]);

    // quarter by quarter
    const quarter = d3.rollup(S.by_quarter, (v) => v[0], (d) => d.key, (d) => d.quarter);
    if (has("c-quarter")) responsive(() => PPF.matrix(at("c-quarter"), {
      rows: rows.map((d) => d.key), cols: S.quarters, left: 62, cellH: 28, colSpace: 1, minWidth: 560, empty: "#ffffff",
      value: (r, c) => { const q = quarter.get(r).get(c); return q ? q.change : null; }, color: (v) => changeColor(v),
      rowLabel: (k) => name.get(k), colLabel: (c) => (c.endsWith("Q1") ? c.slice(0, 4) : ""), aria: "Change in error against the day-ahead price by market and quarter",
      tip: (d) => { const q = quarter.get(d.r).get(d.c); return q ? `<b>${name.get(d.r)}, ${d.c}</b><br>Day-ahead misses by ${fmt.usd2(q.mae_da)}<br>With the model: ${fmt.usd2(q.mae_model)}<br>Change in error: ${signed(q.change)}` : `<b>${name.get(d.r)}, ${d.c}</b><br>No forecasts`; },
    }));
    if (has("k-quarter")) PPF.stepKey(at("k-quarter"), DIV.names, DIV.colors);
    if (has("k-quarter")) document.querySelector(at("k-quarter")).insertAdjacentHTML("beforeend", '<li><span class="swatch empty"></span>No forecasts</li>');

    // one market at a time
    const pick = document.querySelector(at("pick-market"));
    if (pick) {
    pick.innerHTML = rows.map((d) => `<option value="${d.key}">${d.name}</option>`).join("");
    const rel = d3.group(S.reliability, (d) => d.key, (d) => d.event), hours = d3.group(S.by_hour, (d) => d.key);
    const drawOne = () => {
      reliability(at("c-reliability"), S.event_names.map((e) => ({ rows: rel.get(pick.value).get(e.key) })), S.event_names);
      hourly(at("c-hour"), hours.get(pick.value));
    };
    pick.addEventListener("change", drawOne);
    responsive(drawOne);
    }
    if (has("k-reliability")) PPF.legend(at("k-reliability"), S.event_names.map((e, i) => ({ name: e.label, color: EVENT_COLORS[i], kind: "line" })).concat([{ name: "Forecast equals outcome", color: C.ink2, kind: "dash" }]));
    if (has("k-hour")) PPF.legend(at("k-hour"), [{ name: "What happened", color: C.ink2, kind: "line" }, { name: "Model's forecast", color: C.blue, kind: "line" }]);

    // tables
    const up = (d) => eventRows.get(S.event_names[0].key).get(d.key)[0];
    if (has("t-scores")) table(at("t-scores"), [
      { name: "Market", cell: (d) => d.name },
      { name: "Hours scored", num: true, cell: (d) => fmt.int(d.n_hours) },
      { name: "Day-ahead error", num: true, cell: (d) => fmt.usd2(d.mae_da) },
      { name: "With the model's average gap", num: true, cell: (d) => fmt.usd2(d.mae_model) },
      { name: "Change", num: true, cell: (d) => signed(d.mae_change) },
      { name: "p-value", num: true, cell: (d) => pValue(d.dm_p) + (d.worse || d.rule1 ? "" : " (not significant)") },
      { name: "With the model's median gap", num: true, cell: (d) => fmt.usd2(d.mae_median) },
      { name: "With last year's median gap", num: true, cell: (d) => fmt.usd2(d.mae_shift) },
      { name: "Direction skill", num: true, cell: (d) => `${signed(up(d).bss)} (${signed(up(d).lo)} to ${signed(up(d).hi)})` },
    ], rows);
    if (has("t-bands")) table(at("t-bands"), [
      { name: "Market", cell: (d) => d.name },
      { name: "Inside the model's 90% band", num: true, cell: (d) => pct1(d.cover90_model) },
      { name: "Inside the trailing-year 90% band", num: true, cell: (d) => pct1(d.cover90_bench) },
      { name: "Inside the model's 50% band", num: true, cell: (d) => pct1(d.cover50_model) },
      { name: "Inside the trailing-year 50% band", num: true, cell: (d) => pct1(d.cover50_bench) },
      { name: "Pinball loss, model", num: true, cell: (d) => fmt.usd2(d.pinball_model) },
      { name: "Pinball loss, trailing year", num: true, cell: (d) => fmt.usd2(d.pinball_bench) },
      { name: "Change", num: true, cell: (d) => signed(d.pinball_change) },
    ], rows);
  }

  /* The exploratory model beside each market's preregistered one: each one's change in error against the day-ahead price. */
  function compare(sel, rows) {
    const row = 34;
    const f = frame(sel, { height: rows.length * row + 46, margin: { top: 6, right: 16, bottom: 40, left: 62 }, label: "Change in error against the day-ahead price, preregistered and exploratory model, by market" });
    const all = rows.flatMap((d) => [d.headline_change_vs_da, d.change_vs_da, 0]);
    const x = d3.scaleLinear().domain(d3.extent(all)).nice().range([0, f.w]);
    const y = d3.scaleBand().domain(rows.map((d) => d.market)).range([0, f.h]);
    const ticks = Math.max(3, Math.min(7, Math.floor(f.w / 80)));
    f.g.append("g").attr("class", "grid").selectAll("line").data(x.ticks(ticks)).join("line").attr("x1", (d) => x(d) + 0.5).attr("x2", (d) => x(d) + 0.5).attr("y1", 0).attr("y2", f.h);
    PPF.axisBottom(f.g, x, f.h, { ticks, format: signed0, title: f.w > 380 ? "Change in average error against the day-ahead price alone" : null });
    f.g.append("line").attr("x1", x(0) + 0.5).attr("x2", x(0) + 0.5).attr("y1", 0).attr("y2", f.h).attr("stroke", C.ink).attr("stroke-width", 1);
    const g = f.g.selectAll("g.row").data(rows).join("g").attr("class", "row").attr("transform", (d) => `translate(0,${y(d.market) + y.bandwidth() / 2})`);
    g.append("line").attr("x1", (d) => x(d.headline_change_vs_da)).attr("x2", (d) => x(d.change_vs_da)).attr("stroke", C.gray).attr("stroke-width", 2);
    g.append("circle").attr("cx", (d) => x(d.headline_change_vs_da)).attr("r", 5.5).attr("fill", C.blue).attr("stroke", "#fff").attr("stroke-width", 2);
    g.append("circle").attr("cx", (d) => x(d.change_vs_da)).attr("r", 5.5).attr("fill", C.orange).attr("stroke", "#fff").attr("stroke-width", 2);
    g.append("text").attr("class", "label-strong").attr("x", -8).attr("dy", "0.35em").attr("text-anchor", "end").text((d) => d.name);
    g.append("rect").attr("x", -f.m.left).attr("y", -row / 2).attr("width", f.width).attr("height", row).attr("fill", "transparent");
    hover(g, (d) => `<b>${d.name}</b><br>Day-ahead price alone misses by ${fmt.usd2(d.mae_da)}<br>With the preregistered model: ${fmt.usd2(d.mae_headline)} (${signed(d.headline_change_vs_da)})<br>With the exploratory model: ${fmt.usd2(d.mae_explore)} (${signed(d.change_vs_da)})<br>${fmt.int(d.n_hours)} location-hours`);
  }

  function drawExplore(E) {
    const rows = E.markets.slice().sort((a, b) => d3.ascending(a.change_vs_da, b.change_vs_da));
    responsive(() => compare("#c-explore", rows));
    PPF.legend("#k-explore", [{ name: "Preregistered model", color: C.blue, kind: "dot" }, { name: "Exploratory model, with load and temperature", color: C.orange, kind: "dot" }]);
    const verdict = (d) => (d.better ? "Lower, by more than chance" : d.worse ? "Higher, by more than chance" : "Cannot be told apart");
    table("#t-explore", [
      { name: "Market", cell: (d) => d.name },
      { name: "Scored through", cell: (d) => (d.window === "main" ? "November 30, 2026" : "June 22, 2025") },
      { name: "Hours scored", num: true, cell: (d) => fmt.int(d.n_hours) },
      { name: "Day-ahead error", num: true, cell: (d) => fmt.usd2(d.mae_da) },
      { name: "With the preregistered model", num: true, cell: (d) => `${fmt.usd2(d.mae_headline)} (${signed(d.headline_change_vs_da)})` },
      { name: "With the exploratory model", num: true, cell: (d) => `${fmt.usd2(d.mae_explore)} (${signed(d.change_vs_da)})` },
      { name: "Exploratory against preregistered", num: true, cell: (d) => signed(d.change) },
      { name: "p-value", num: true, cell: (d) => pValue(d.dm_p) },
      { name: "Reading", cell: verdict },
    ], E.markets);
  }

  const failed = (id) => (err) => { const el = document.querySelector(id); if (el) el.textContent = "The chart data did not load. Reload the page to try again."; console.error(err); };
  PPF.json("data/model/main.json").then((S) => draw(S, "main")).catch(failed("#c-mae-main"));
  PPF.json("data/model/model.json").then((S) => draw(S, "seven")).catch(failed("#c-mae-seven"));
  PPF.json("data/model/explore.json").then(drawExplore).catch(failed("#c-explore"));
})();
