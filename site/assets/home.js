/* Home: the five-year price trace and the zone map with a year slider. */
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

  function initMap(data) {
    const state = { metric: "spike_hours", year: 0 };
    const metrics = {
      spike_hours: { name: "Spike hours", unit: "hours in spike", unitAll: "hours in spike per year", format: (v) => d3.format(",.0f")(v) },
      mean_price: { name: "Average price", unit: "$/MWh, average real-time price", unitAll: "$/MWh, average real-time price", format: (v) => fmt.usd2(v) },
    };
    const byKey = d3.group(data.zone_year, (d) => d.year, (d) => d.zone);
    const colorFor = {};
    Object.keys(metrics).forEach((m) => {
      const vals = data.zone_year.filter((d) => d.year !== 0).map((d) => d[m]);
      colorFor[m] = d3.scaleQuantize().domain([m === "spike_hours" ? 0 : d3.min(vals), d3.max(vals)]).range(C.seq.slice(1));
    });
    const ny = data.shapes.find((s) => s.properties.name === "New York");
    const others = data.shapes.filter((s) => s.properties.name !== "New York");

    function value(zone) { return byKey.get(state.year).get(zone)[0][state.metric]; }

    function draw() {
      const m = metrics[state.metric], color = colorFor[state.metric];
      const f = frame("#map", { height: (w) => Math.round(Math.min(520, w * 0.78)), margin: { top: 6, right: 6, bottom: 6, left: 6 },
        label: `Map of New York's 11 electricity zones colored by ${m.name.toLowerCase()}` });
      const proj = d3.geoMercator().fitExtent([[8, 8], [f.w - 8, f.h - 8]], ny);
      const geo = d3.geoPath(proj);
      f.g.append("clipPath").attr("id", "mapclip").append("rect").attr("width", f.w).attr("height", f.h);
      const land = f.g.append("g").attr("clip-path", "url(#mapclip)");
      land.selectAll("path.other").data(others).join("path").attr("d", geo).attr("fill", "#f3f5f7").attr("stroke", "#d0d6dc").attr("stroke-width", 1);
      land.append("path").attr("d", geo(ny)).attr("fill", "#ffffff").attr("stroke", "#8b96a1").attr("stroke-width", 1.2);
      const r = f.w < 460 ? 12 : 15;
      const nodes = data.zones.map((z) => { const [px, py] = proj([z.lon, z.lat]); return { z, px, py, x: px, y: py }; });
      const sim = d3.forceSimulation(nodes).force("x", d3.forceX((d) => d.px).strength(0.35)).force("y", d3.forceY((d) => d.py).strength(0.35))
        .force("collide", d3.forceCollide(r + 2.5)).stop();
      for (let i = 0; i < 260; i++) sim.tick();
      f.g.selectAll("line.lead").data(nodes).join("line").attr("class", "lead").attr("x1", (d) => d.px).attr("y1", (d) => d.py).attr("x2", (d) => d.x).attr("y2", (d) => d.y).attr("stroke", C.ink2).attr("stroke-width", 1);
      f.g.selectAll("circle.pt").data(nodes).join("circle").attr("class", "pt").attr("cx", (d) => d.px).attr("cy", (d) => d.py).attr("r", 2).attr("fill", C.ink2);
      const zg = f.g.selectAll("g.zone").data(nodes).join("g").attr("class", "zone").attr("transform", (d) => `translate(${d.x},${d.y})`);
      zg.append("circle").attr("r", r).attr("fill", (d) => color(value(d.z.id))).attr("stroke", "#fff").attr("stroke-width", 2);
      zg.append("text").attr("text-anchor", "middle").attr("dy", "0.35em").style("font-weight", 700).style("font-size", r < 14 ? "11px" : "13px")
        .style("fill", (d) => (C.seq.indexOf(color(value(d.z.id))) >= 4 ? "#fff" : C.ink)).text((d) => d.z.id);
      hover(zg, (d) => `<b>${d.z.label}</b> (zone ${d.z.id}, ${d.z.city})<br>${m.name}: ${m.format(value(d.z.id))}`);

      const rows = data.zones.map((z) => ({ z, v: value(z.id) })).sort((a, b) => d3.descending(a.v, b.v));
      const domainMax = d3.max(data.zone_year.filter((d) => d.year !== 0), (d) => d[state.metric]);
      PPF.hbar("#rank", rows, { label: (d) => d.z.label, value: (d) => d.v, format: m.format, max: domainMax, color: (d) => color(d.v),
        unit: state.year === 0 ? m.unitAll : m.unit, left: 108, right: 58, aria: `${m.name} by zone` });
      document.querySelector("#map-title").textContent = `${m.name} by zone, ${state.year === 0 ? "2021 to 2025" : state.year}`;
    }

    const slider = document.querySelector("#year");
    const all = document.querySelector("#all-years");
    slider.min = data.years[0]; slider.max = data.years[data.years.length - 1]; slider.value = slider.max;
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

  PPF.json("data/nyiso/home.json").then((data) => { drawTrace(data.trace); initMap(data); })
    .catch((err) => { document.querySelector("#trace").textContent = "The chart data did not load. Reload the page to try again."; console.error(err); });
})();
