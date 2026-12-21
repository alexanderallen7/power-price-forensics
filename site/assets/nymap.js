/* New York study: the zone map with a year slider. */
(function () {
  const { C, fmt, frame, responsive, hover } = PPF;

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

  PPF.json("data/nyiso/home.json").then(initMap)
    .catch((err) => { document.querySelector("#map").textContent = "The map data did not load. Reload the page to try again."; console.error(err); });
})();
