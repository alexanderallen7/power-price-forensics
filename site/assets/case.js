/* Storm case pages: an hour-by-hour replay and its supporting charts, from data/cases/<key>.json. */
(function () {
  const { C, fmt, frame, responsive, hover, showTip, hideTip } = PPF;
  const key = document.body.dataset.case;
  const STEPS = ["#dbe9fb", "#9dc8f7", "#519ced", "#1b64be", "#0e3d7e", "#17212b"];
  const SERIES = [C.blue, C.orange];
  const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const when = (s) => new Date(s + ":00Z");            // market local wall time, drawn as it reads
  const clock = (d) => `${d.getUTCHours() % 12 || 12}${d.getUTCMinutes() ? ":" + String(d.getUTCMinutes()).padStart(2, "0") : ""} ${d.getUTCHours() < 12 ? "a.m." : "p.m."}`;
  const stamp = (d) => `${DAYS[d.getUTCDay()]}, ${PPF.MONTHS[d.getUTCMonth()]} ${d.getUTCDate()}, ${clock(d)}`;
  const short = (d) => `${PPF.MONTHS[d.getUTCMonth()]} ${d.getUTCDate()}, ${clock(d)}`;
  const hrs = (v) => (v == null ? "" : d3.format(",.1f")(v));

  PPF.json(`data/cases/${key}.json`).then((S) => {
    const hours = S.markets[0].hours.map(when);
    const n = hours.length;
    const color = d3.scaleThreshold().domain(S.bins).range(STEPS);
    const refs = S.markets.map((m, i) => ({ m, color: S.markets.length === 1 ? C.ink : SERIES[i], label: m.locations.find((l) => l.key === m.reference).label,
      rt: m.rt[m.reference], da: m.da[m.reference] }));
    const peakAt = d3.maxIndex(refs[0].rt, (v) => (v == null ? -1 : v));
    const state = { i: peakAt, playing: false, started: false, timer: null };
    const cursors = [];          // one function per chart that moves its cursor to the current hour
    const CURSOR = S.markets.length === 1 ? C.orange : C.ink;
    const STRONG = S.key === "uri" ? ["Dallas", "Houston"] : ["Chicago", "New York City"];
    const STRONG_COLORS = [C.ink, C.aqua];
    const dayTicks = hours.filter((h) => h.getUTCHours() === 0);
    const dayFormat = (d) => `${PPF.MONTHS[d.getUTCMonth()]} ${d.getUTCDate()}`;

    /* ------------------------------------------------------------------ the map */
    let paint = () => {};
    function drawMap() {
      const f = frame("#map", { height: (w) => Math.round(Math.min(560, w * (S.key === "uri" ? 0.92 : 0.7))), margin: { top: 4, right: 4, bottom: 4, left: 4 },
        label: `Map of ${S.title} prices by location for the hour shown` });
      const all = S.markets.flatMap((m) => m.locations.map((loc) => ({ loc, m })));
      const points = { type: "MultiPoint", coordinates: all.map((d) => [d.loc.lon, d.loc.lat]) };
      const pad = f.w < 460 ? 26 : 44;
      const proj = d3.geoMercator().fitExtent([[pad, pad], [f.w - pad, f.h - pad]], points);
      const geo = d3.geoPath(proj);
      f.g.append("clipPath").attr("id", "caseclip").append("rect").attr("width", f.w).attr("height", f.h);
      f.g.append("g").attr("clip-path", "url(#caseclip)").selectAll("path").data(S.shapes).join("path").attr("d", geo).attr("fill", "#f3f5f7").attr("stroke", "#cfd5db").attr("stroke-width", 1);
      const r = f.w < 460 ? 7 : S.key === "uri" ? 11 : 8;
      const nodes = all.map((d) => { const p = proj([d.loc.lon, d.loc.lat]); return Object.assign({ px: p[0], py: p[1], x: p[0], y: p[1] }, d); });
      const sim = d3.forceSimulation(nodes).force("x", d3.forceX((d) => d.px).strength(0.4)).force("y", d3.forceY((d) => d.py).strength(0.4)).force("collide", d3.forceCollide(r + 1.5)).stop();
      for (let k = 0; k < 220; k++) sim.tick();
      const dots = f.g.selectAll("circle.loc").data(nodes).join("circle").attr("class", "loc").attr("cx", (d) => d.x).attr("cy", (d) => d.y).attr("r", r).attr("stroke", "#fff").attr("stroke-width", 1.5);
      const value = (d) => d.m.rt[d.loc.key][state.i];
      paint = () => dots.attr("fill", (d) => (value(d) == null ? "#fff" : color(value(d)))).attr("stroke", (d) => (value(d) == null ? C.axis : "#fff"));
      paint();
      hover(dots, (d) => `<b>${d.loc.label}</b> (${d.m.name} ${d.loc.kind})<br>${stamp(hours[state.i])}<br>Real-time: ${value(d) == null ? "no price" : fmt.usd(value(d)) + "/MWh"}<br>Day-ahead: ${d.m.da[d.loc.key] && d.m.da[d.loc.key][state.i] != null ? fmt.usd(d.m.da[d.loc.key][state.i]) + "/MWh" : "no price"}`);
    }
    const edges = [null].concat(S.bins);
    PPF.stepKey("#map-key", edges.map((lo, i) => (lo == null ? `Under ${fmt.usd(S.bins[0])}` : i === edges.length - 1 ? `${fmt.usd(lo)} and up` : `${fmt.usd(lo)} to ${fmt.usd(S.bins[i])}`)), STEPS, "$/MWh:");

    /* ------------------------------------------------------------------ time panels */
    function panel(sel, opts) {
      const f = frame(sel, { height: opts.height || 150, margin: { top: 20, right: opts.right || 14, bottom: 24, left: 52 }, label: opts.aria });
      const x = d3.scaleUtc().domain([hours[0], d3.utcHour.offset(hours[n - 1], 1)]).range([0, f.w]);
      const vals = opts.series.flatMap((s) => s.values.filter((v) => v != null));
      const floor = opts.min == null ? 0 : opts.min;
      const top = d3.scaleLinear().domain([floor, d3.max(vals)]).nice(4).domain()[1];
      const y = d3.scaleLinear().domain([Math.min(floor, d3.min(vals)), top]).range([f.h, 0]);
      PPF.axisLeft(f.g, y, f.w, { ticks: 4, format: opts.format });
      f.g.append("text").attr("x", -f.m.left + 2).attr("y", -8).text(opts.unit);
      const every = Math.ceil(dayTicks.length / Math.max(2, Math.floor(f.w / 62)));
      PPF.axisBottom(f.g, x, f.h, { values: dayTicks.filter((d, i) => i % every === 0), format: dayFormat });
      if (opts.rule != null) {
        f.g.append("line").attr("x1", 0).attr("x2", f.w).attr("y1", y(opts.rule) + 0.5).attr("y2", y(opts.rule) + 0.5).attr("stroke", C.ink2).attr("stroke-dasharray", "3 3");
      }
      opts.series.forEach((s) => {
        const line = d3.line().defined((v) => v != null).x((v, i) => x(hours[i]) + (s.step ? 0 : (x(hours[1]) - x(hours[0])) / 2)).y((v) => y(v)).curve(s.step ? d3.curveStepAfter : d3.curveLinear);
        f.g.append("path").attr("d", line(s.values)).attr("fill", "none").attr("stroke", s.color).attr("stroke-width", s.width || 2).attr("stroke-dasharray", s.dash || null).attr("stroke-linejoin", "round");
      });
      if (opts.rule != null) {            // drawn after the lines so the label stays readable on top of them
        f.g.append("text").attr("x", f.w).attr("y", y(opts.rule) - 4).attr("text-anchor", "end").attr("class", "label-strong")
          .attr("paint-order", "stroke").attr("stroke", "#fff").attr("stroke-width", 4).attr("stroke-linejoin", "round").text(opts.ruleLabel);
      }
      const cursor = f.g.append("line").attr("y1", -4).attr("y2", f.h).attr("stroke", CURSOR).attr("stroke-width", 1.5).attr("pointer-events", "none");
      const half = (x(hours[1]) - x(hours[0])) / 2;
      cursors.push(() => cursor.attr("x1", x(hours[state.i]) + half).attr("x2", x(hours[state.i]) + half));
      cursors[cursors.length - 1]();
      const at = (event) => Math.max(0, Math.min(n - 1, d3.utcHour.count(hours[0], x.invert(d3.pointer(event, f.g.node())[0]))));
      f.g.append("rect").attr("width", f.w).attr("height", f.h).attr("fill", "transparent").style("cursor", "pointer")
        .on("pointermove", (event) => { const i = at(event); showTip(event, `<b>${stamp(hours[i])}</b><br>` + opts.series.filter((s) => s.name).map((s) => `${s.name}: ${s.values[i] == null ? "no value" : opts.tipFormat(s.values[i])}`).join("<br>")); })
        .on("pointerleave", hideTip)
        .on("click", (event) => { stop(); go(at(event)); });
    }

    function drawPanels() {
      cursors.length = 0;
      const price = refs.flatMap((r) => [
        { name: `${r.label}, real-time`, values: r.rt, color: r.color, width: 2 },
        { name: `${r.label}, day-ahead`, values: r.da, color: r.color, width: 1.5, dash: "4 3", step: true },
      ]);
      panel("#p-price", { series: price, unit: "$/MWh", format: (v) => fmt.usd(v), tipFormat: (v) => fmt.usd(v) + "/MWh", height: 190,
        aria: "Hourly real-time and day-ahead price at the reference location" });
      S.markets.forEach((m, i) => {
        const lo = d3.min(m.load.filter((v) => v != null));
        panel(`#p-load-${i}`, { series: [{ name: `${m.name} load`, values: m.load.map((v) => (v == null ? null : v / 1000)), color: refs[i].color }], unit: `${m.name} load, thousand MW`,
          min: Math.floor(lo / 1000 * 0.9), format: d3.format(",.0f"), tipFormat: (v) => d3.format(",.1f")(v) + " thousand MW", height: 130, aria: `${m.name} hourly load` });
      });
      const temps = S.temps.cities.map((c) => ({ name: c.name, values: c.values, color: STRONG.includes(c.name) ? STRONG_COLORS[STRONG.indexOf(c.name)] : C.gray, width: STRONG.includes(c.name) ? 2 : 1 }))
        .sort((a, b) => a.width - b.width);
      panel("#p-temp", { series: temps, unit: "Temperature, °F", min: 0, rule: 32, ruleLabel: "Freezing", format: d3.format(",.0f"), tipFormat: (v) => d3.format(",.0f")(v) + "°F", height: 150,
        aria: "Hourly temperature in the cities named below" });
    }
    PPF.legend("#k-price", refs.flatMap((r) => [{ name: `${r.label}, real-time`, color: r.color, kind: "line" }, { name: "day-ahead", color: r.color, kind: "dash" }]));
    PPF.legend("#k-temp", STRONG.map((c, i) => ({ name: c, color: STRONG_COLORS[i], kind: "line" })).concat([{ name: S.temps.cities.map((c) => c.name).filter((c) => !STRONG.includes(c)).join(", "), color: C.gray, kind: "line" }]));

    /* ------------------------------------------------------------------ replay controls */
    const slider = document.querySelector("#hour");
    const play = document.querySelector("#play");
    const label = document.querySelector("#now");
    slider.min = 0; slider.max = n - 1;
    function go(i) {
      state.i = i; slider.value = i;
      label.innerHTML = `${stamp(hours[i])} <span class="zone">${S.markets[0].clock} time</span>`;
      paint(); cursors.forEach((c) => c());
    }
    function stop() { state.playing = false; clearInterval(state.timer); play.textContent = "Play"; play.setAttribute("aria-pressed", "false"); }
    function start() {
      if (!state.started || state.i >= n - 1) go(0);
      state.started = true; state.playing = true; play.textContent = "Pause"; play.setAttribute("aria-pressed", "true");
      state.timer = setInterval(() => { if (state.i >= n - 1) { stop(); return; } go(state.i + 1); }, 220);
    }
    play.addEventListener("click", () => (state.playing ? stop() : start()));
    slider.addEventListener("input", () => { stop(); state.started = true; go(+slider.value); });
    responsive(() => { drawMap(); drawPanels(); go(state.i); });

    /* ------------------------------------------------------------------ who was hit first */
    function firstHit(sel, m) {
      const rows = m.locations.filter((l) => l.first_hit).sort((a, b) => d3.ascending(a.first_hit, b.first_hit) || d3.ascending(a.label, b.label));
      const row = 19;
      const narrow = document.querySelector(sel).clientWidth < 480;
      const f = frame(sel, { height: rows.length * row + 38, margin: { top: 4, right: narrow ? 104 : 96, bottom: 34, left: narrow ? 150 : 168 }, label: `When each ${m.name} location first reached spike level` });
      const t = rows.map((l) => when(l.first_hit));
      const spanMs = Math.max(d3.max(t) - d3.min(t), 3600e3);
      const x = d3.scaleUtc().domain([new Date(+d3.min(t) - spanMs * 0.04), new Date(+d3.max(t) + spanMs * 0.04)]).range([0, f.w]);
      const y = d3.scaleBand().domain(rows.map((l) => l.key)).range([0, f.h]);
      // On a phone there is no room for tick labels, and every row already carries its own time.
      const ticks = f.w < 260 ? [] : x.ticks(Math.max(2, Math.floor(f.w / 110)));
      f.g.append("g").attr("class", "grid").selectAll("line").data(ticks).join("line").attr("x1", (d) => x(d) + 0.5).attr("x2", (d) => x(d) + 0.5).attr("y1", 0).attr("y2", f.h);
      PPF.axisBottom(f.g, x, f.h, { values: ticks, format: (d) => (spanMs > 6 * 3600e3 ? short(d) : clock(d)), title: `${m.clock} time` });
      const g = f.g.selectAll("g.row").data(rows).join("g").attr("class", "row").attr("transform", (l) => `translate(0,${y(l.key) + y.bandwidth() / 2})`);
      g.append("line").attr("x1", 0).attr("x2", (l) => x(when(l.first_hit))).attr("stroke", C.grid);
      g.append("circle").attr("cx", (l) => x(when(l.first_hit))).attr("r", 4.5).attr("fill", (l) => (l.key === m.reference ? C.orange : C.blue)).attr("stroke", "#fff").attr("stroke-width", 1.5);
      g.append("text").attr("class", "label-strong").attr("x", -8).attr("dy", "0.35em").attr("text-anchor", "end").text((l) => l.label);
      g.append("text").attr("x", (l) => x(when(l.first_hit)) + 9).attr("dy", "0.35em").text((l) => (spanMs > 6 * 3600e3 ? short(when(l.first_hit)) : clock(when(l.first_hit))));
      g.append("rect").attr("x", -f.m.left).attr("y", -row / 2).attr("width", f.width).attr("height", row).attr("fill", "transparent");
      hover(g, (l) => `<b>${l.label}</b><br>First at spike level: ${stamp(when(l.first_hit))}<br>Hours at spike level: ${hrs(l.hours_spike)}<br>Highest price: ${fmt.usd(l.peak)}/MWh`);
    }
    S.markets.forEach((m, i) => responsive(() => firstHit(`#c-first-${i}`, m)));

    /* ------------------------------------------------------------------ day-ahead against real-time, by day */
    function dayBars(sel, m, ink) {
      const dayOf = hours.map((h) => d3.utcDay.floor(h).getTime());
      const days = Array.from(new Set(dayOf)).map((d) => {
        const idx = d3.range(n).filter((i) => dayOf[i] === d);
        return { date: new Date(d), da: d3.mean(idx, (i) => m.da[m.reference][i]), rt: d3.mean(idx, (i) => m.rt[m.reference][i]) };
      });
      const f = frame(sel, { height: 230, margin: { top: 24, right: 8, bottom: 26, left: 52 }, label: `${m.name}: average day-ahead and real-time price by day` });
      const x = d3.scaleBand().domain(days.map((d) => +d.date)).range([0, f.w]).paddingInner(0.16).paddingOuter(0.06);
      const brief = (v) => (v >= 1000 && x.bandwidth() < 90 ? "$" + d3.format(".1f")(v / 1000) + "k" : fmt.usd(v));
      const y = d3.scaleLinear().domain([0, d3.max(days, (d) => Math.max(d.da, d.rt))]).nice(4).range([f.h, 0]);
      PPF.axisLeft(f.g, y, f.w, { ticks: 4, format: (v) => fmt.usd(v) });
      f.g.append("text").attr("x", -f.m.left + 2).attr("y", -12).text("$/MWh, daily average");
      f.g.append("line").attr("x1", 0).attr("x2", f.w).attr("y1", f.h + 0.5).attr("y2", f.h + 0.5).attr("stroke", C.axis);
      const bw = Math.min(30, (x.bandwidth() - 2) / 2);
      const g = f.g.selectAll("g.day").data(days).join("g").attr("class", "day").attr("transform", (d) => `translate(${x(+d.date) + x.bandwidth() / 2},0)`);
      const bar = (sel2, get, fill, dx) => sel2.append("path").attr("fill", fill).attr("d", (d) => { const top = y(get(d)), h = Math.max(0.5, f.h - top), r = Math.min(4, bw / 2, h); return `M${dx},${f.h}V${top + r}a${r},${r} 0 0 1 ${r},${-r}H${dx + bw - r}a${r},${r} 0 0 1 ${r},${r}V${f.h}Z`; });
      bar(g, (d) => d.da, C.gray, -bw - 1);
      bar(g, (d) => d.rt, ink, 1);
      if (bw >= 24) {
        g.append("text").attr("x", -bw / 2 - 1).attr("y", (d) => y(d.da) - 4).attr("text-anchor", "middle").style("font-size", "10.5px").text((d) => brief(d.da));
        g.append("text").attr("class", "label-strong").attr("x", bw / 2 + 1).attr("y", (d) => y(d.rt) - 4).attr("text-anchor", "middle").style("font-size", "10.5px").text((d) => brief(d.rt));
      }
      g.append("text").attr("y", f.h + 16).attr("text-anchor", "middle").text((d) => (x.bandwidth() > 40 ? dayFormat(d.date) : d.date.getUTCDate()));
      g.append("rect").attr("x", -x.step() / 2).attr("width", x.step()).attr("height", f.h).attr("fill", "transparent");
      hover(g, (d) => `<b>${dayFormat(d.date)}</b>, ${m.locations.find((l) => l.key === m.reference).label}<br>Day-ahead: ${fmt.usd(d.da)}/MWh<br>Real-time: ${fmt.usd(d.rt)}/MWh<br>Gap: ${fmt.usd(d.da - d.rt)}`);
    }
    S.markets.forEach((m, i) => {
      responsive(() => dayBars(`#c-days-${i}`, m, refs[i].color));
      PPF.legend(`#k-days-${i}`, [{ name: "Day-ahead", color: C.gray }, { name: "Real-time", color: refs[i].color }]);
    });

    /* ------------------------------------------------------------------ every interval at one location */
    const pick = document.querySelector("#loc");
    pick.innerHTML = S.markets.map((m, i) => `<optgroup label="${m.name}">` + m.locations.slice().sort((a, b) => d3.ascending(a.label, b.label))
      .map((l) => `<option value="${i}|${l.key}"${l.key === m.reference && i === 0 ? " selected" : ""}>${l.label}</option>`).join("") + "</optgroup>").join("");
    function drawFine() {
      const [mi, zone] = pick.value.split("|");
      const m = S.markets[+mi], loc = m.locations.find((l) => l.key === zone), step = m.fine.minutes, values = m.fine.series[zone];
      const t = (i) => d3.utcMinute.offset(hours[0], i * step);
      const f = frame("#c-fine", { height: 260, margin: { top: 22, right: 14, bottom: 26, left: 56 }, label: `Every ${step}-minute real-time price at ${loc.label}` });
      const x = d3.scaleUtc().domain([hours[0], d3.utcHour.offset(hours[n - 1], 1)]).range([0, f.w]);
      const top = d3.scaleLinear().domain([0, d3.max(values)]).nice(5).domain()[1];
      const y = d3.scaleLinear().domain([Math.min(0, d3.min(values)), top]).range([f.h, 0]);
      PPF.axisLeft(f.g, y, f.w, { ticks: 5, format: (v) => fmt.usd(v) });
      f.g.append("text").attr("x", -f.m.left + 2).attr("y", -10).text("$/MWh");
      const every = Math.ceil(dayTicks.length / Math.max(2, Math.floor(f.w / 62)));
      PPF.axisBottom(f.g, x, f.h, { values: dayTicks.filter((d, i) => i % every === 0), format: dayFormat });
      f.g.append("line").attr("x1", 0).attr("x2", f.w).attr("y1", y(loc.threshold) + 0.5).attr("y2", y(loc.threshold) + 0.5).attr("stroke", C.orange).attr("stroke-dasharray", "3 3");
      f.g.append("text").attr("x", f.w).attr("y", y(loc.threshold) - 4).attr("text-anchor", "end").text(`Spike level, ${fmt.usd(loc.threshold)}`);
      const line = d3.line().defined((v) => v != null).x((v, i) => x(t(i))).y((v) => y(v)).curve(d3.curveStepAfter);
      f.g.append("path").attr("d", line(values)).attr("fill", "none").attr("stroke", C.ink).attr("stroke-width", 1.4);
      const focus = f.g.append("line").attr("y1", 0).attr("y2", f.h).attr("stroke", C.ink2).style("display", "none");
      f.g.append("rect").attr("width", f.w).attr("height", f.h).attr("fill", "transparent")
        .on("pointermove", (event) => {
          const i = Math.max(0, Math.min(values.length - 1, Math.floor((x.invert(d3.pointer(event)[0]) - hours[0]) / (step * 60e3))));
          focus.style("display", null).attr("x1", x(t(i))).attr("x2", x(t(i)));
          showTip(event, `<b>${stamp(t(i))}</b><br>${loc.label}: ${values[i] == null ? "no price" : fmt.usd(values[i]) + "/MWh"}`);
        })
        .on("pointerleave", () => { focus.style("display", "none"); hideTip(); });
      document.querySelector("#fine-title").textContent = `Every ${step}-minute real-time price at ${loc.label}`;
    }
    pick.addEventListener("change", drawFine);
    responsive(drawFine);

    /* ------------------------------------------------------------------ the table */
    const capped = S.cap != null;
    const rows = S.markets.flatMap((m) => m.locations.map((l) => ({ m, l }))).sort((a, b) => d3.ascending(a.l.first_hit || "9", b.l.first_hit || "9"));
    const cols = [
      { name: "Location", cell: (d) => d.l.label + (S.markets.length > 1 ? `, ${d.m.name}` : "") },
      { name: "First at spike level", cell: (d) => (d.l.first_hit ? short(when(d.l.first_hit)) : "never") },
      { name: "Hours at spike level", num: true, cell: (d) => hrs(d.l.hours_spike) },
      { name: "Hours at $1,000 or more", num: true, cell: (d) => hrs(d.l.hours_1000) },
    ].concat(capped ? [{ name: `Hours at ${fmt.usd(S.cap)} or more`, num: true, cell: (d) => hrs(d.l.hours_cap) }] : []).concat([
      { name: "Highest price", num: true, cell: (d) => fmt.usd(d.l.peak) },
      { name: "Average real-time", num: true, cell: (d) => fmt.usd(d.l.rt_mean) },
      { name: "Average day-ahead", num: true, cell: (d) => (d.l.da_mean == null ? "" : fmt.usd(d.l.da_mean)) },
    ]);
    document.querySelector("#t-locations").innerHTML = `<thead><tr>${cols.map((c) => `<th${c.num ? ' class="num"' : ""}>${c.name}</th>`).join("")}</tr></thead><tbody>`
      + rows.map((d) => "<tr>" + cols.map((c, i) => `<td${c.num ? ' class="num"' : i === 0 ? ' class="name"' : ""}>${c.cell(d)}</td>`).join("") + "</tr>").join("") + "</tbody>";
  }).catch((err) => { document.querySelector("#map").textContent = "The chart data did not load. Reload the page to try again."; console.error(err); });
})();
