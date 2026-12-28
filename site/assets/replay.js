/* The two worked examples of "Why prices spiked": one evening replayed five minutes at a time, from data/causes/<case>.json. */
(function () {
  const { C, fmt, frame, responsive, hover, showTip, hideTip } = PPF;
  const key = document.body.dataset.case;
  const BINS = [200, 500, 1000, 2000, 4000];
  const STEPS = ["#dbe9fb", "#9dc8f7", "#519ced", "#1b64be", "#0e3d7e", "#17212b"];
  const CONGESTION = "#9dc8f7";
  const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
  const clock = (d) => `${d.getUTCHours() % 12 || 12}:${String(d.getUTCMinutes()).padStart(2, "0")} ${d.getUTCHours() < 12 ? "a.m." : "p.m."}`;
  const money = (v) => (v == null ? "no data" : fmt.usd2(v));

  /* What each case draws: the charts, and the values of the table that follows the slider. */
  const CASES = {
    longisland: {
      files: ["data/causes/longisland.json", "data/nyiso/home.json"],
      setUp(S, home) {
        const price = S.zones.find((z) => z.id === S.at).price;
        const colors = [C.blue, C.orange, C.aqua, C.gray];
        return {
          map: { shapes: home.shapes, zones: home.zones.map((z) => Object.assign({}, z, { price: S.zones.find((x) => x.id === z.id).price })), named: { K: "Long Island", J: "New York City" } },
          panels: [
            { sel: "#p-price", key: "#k-price", height: 210, unit: "$/MWh", aria: "Long Island's 5-minute price, split into the part every zone pays and congestion",
              stack: [{ name: "The part every zone pays", values: S.shared, color: C.gray }, { name: "Congestion", values: S.congestion, color: CONGESTION }],
              series: [{ name: "Long Island's price", values: price, color: C.ink, width: 1.5 }, { name: "Day-ahead price", values: S.dayahead, color: C.ink, dash: "4 3", width: 1.5 }] },
            { sel: "#p-lines", key: "#k-lines", height: 190, unit: "$/MWh", aria: "Dollars each full line added to Long Island's price",
              series: S.lines.map((l, i) => ({ name: cap(l.label), values: l.values, color: colors[i] })).reverse() },
            { sel: "#p-reserve", height: 130, unit: "Highest reserve price in the state, $/MWh", aria: "Highest reserve price in the state",
              series: [{ name: "Highest reserve price", values: S.reserve, color: C.ink }] },
          ],
          now: { price, shared: S.shared, congestion: S.congestion, cable: S.lines[0].values, dayahead: S.dayahead, reserve: S.reserve },
        };
      },
    },
    spp1213: {
      files: ["data/causes/spp1213.json"],
      setUp(S) {
        const [north, south] = S.hubs;
        const losses = (hub) => hub.price.map((p, i) => (p == null ? null : p - S.energy[i] - hub.congestion[i]));
        const costs = S.costliest.map((d) => d.cost);
        return {
          panels: [
            { sel: "#p-price", key: "#k-price", height: 200, unit: "$/MWh", aria: "5-minute price at SPP's two hubs",
              series: [{ name: "South Hub", values: south.price, color: C.gray, width: 4 }, { name: "North Hub", values: north.price, color: C.blue, width: 1.5 }] },
            { sel: "#p-cost", height: 200, unit: "Cost of the costliest line anywhere in SPP, $", aria: "Cost of the costliest line limit anywhere in SPP",
              series: [{ name: "Costliest line", values: costs, color: C.ink, say: (i) => (costs[i] == null ? "No line at its limit" : `${S.costliest[i].label}: ${money(costs[i])}`) }] },
            { sel: "#p-regulation", height: 130, unit: "Price of fast reserves, $/MW", aria: "Price paid to plants that can raise output within seconds",
              series: [{ name: "Fast reserves", values: S.regulation, color: C.ink }] },
          ],
          now: { northprice: north.price, southprice: south.price, energy: S.energy, northcongestion: north.congestion, southcongestion: south.congestion,
            northlosses: losses(north), southlosses: losses(south), regulation: S.regulation, cost: costs },
          text: { line: S.costliest.map((d) => (d.cost == null ? "none" : d.label)) },
        };
      },
    },
  };

  const plan = CASES[key];
  Promise.all(plan.files.map(PPF.json)).then(([S, extra]) => {
    const n = S.steps, from = new Date(S.start + ":00Z");       // local wall time, drawn as it reads
    const at = (i) => d3.utcMinute.offset(from, i * S.minutes);
    const parts = plan.setUp(S, extra);
    const state = { i: S.peak, playing: false, started: false, timer: null };
    const cursors = [];
    let paint = () => {};

    /* ------------------------------------------------------------------ the map */
    function drawMap() {
      if (!parts.map) return;
      const ny = parts.map.shapes.find((s) => s.properties.name === "New York");
      const f = frame("#map", { height: (w) => Math.round(Math.min(420, w * 0.76)), margin: { top: 4, right: 4, bottom: 4, left: 4 }, label: "Map of New York's 11 zones colored by the price at the time shown" });
      const proj = d3.geoMercator().fitExtent([[8, 8], [f.w - 8, f.h - 8]], ny), geo = d3.geoPath(proj);
      f.g.append("clipPath").attr("id", "replayclip").append("rect").attr("width", f.w).attr("height", f.h);
      const land = f.g.append("g").attr("clip-path", "url(#replayclip)");
      land.selectAll("path").data(parts.map.shapes.filter((s) => s !== ny).concat([ny])).join("path").attr("d", geo)
        .attr("fill", (s) => (s === ny ? "#fff" : "#f3f5f7")).attr("stroke", (s) => (s === ny ? "#8b96a1" : "#d0d6dc")).attr("stroke-width", 1);
      const r = f.w < 460 ? 11 : 13;
      const nodes = parts.map.zones.map((z) => { const [px, py] = proj([z.lon, z.lat]); return { z, px, py, x: px, y: py }; });
      const sim = d3.forceSimulation(nodes).force("x", d3.forceX((d) => d.px).strength(0.35)).force("y", d3.forceY((d) => d.py).strength(0.35)).force("collide", d3.forceCollide(r + 2)).stop();
      for (let k = 0; k < 260; k++) sim.tick();
      const color = d3.scaleThreshold().domain(BINS).range(STEPS);
      const g = f.g.selectAll("g.zone").data(nodes).join("g").attr("class", "zone").attr("transform", (d) => `translate(${d.x},${d.y})`);
      const dot = g.append("circle").attr("r", r).attr("stroke", "#fff").attr("stroke-width", 2);
      const letter = g.append("text").attr("text-anchor", "middle").attr("dy", "0.35em").style("font-weight", 700).style("font-size", "11.5px").text((d) => d.z.id);
      g.filter((d) => parts.map.named[d.z.id]).append("text").attr("class", "label-strong").attr("x", (d) => (d.z.id === "K" ? r + 5 : -r - 5)).attr("dy", "0.35em")
        .attr("text-anchor", (d) => (d.z.id === "K" ? "start" : "end")).attr("paint-order", "stroke").attr("stroke", "#fff").attr("stroke-width", 4).attr("stroke-linejoin", "round").text((d) => parts.map.named[d.z.id]);
      paint = () => {
        const v = (d) => d.z.price[state.i];
        dot.attr("fill", (d) => (v(d) == null ? "#fff" : color(v(d)))).attr("stroke", (d) => (v(d) == null ? C.axis : "#fff"));
        letter.style("fill", (d) => (v(d) != null && v(d) >= 500 ? "#fff" : C.ink));
      };
      paint();
      hover(g, (d) => `<b>${d.z.label}</b> (zone ${d.z.id}${d.z.city === d.z.label ? "" : `, ${d.z.city}`})<br>${clock(at(state.i))}: ${money(d.z.price[state.i])}`);
    }
    if (parts.map) PPF.stepKey("#map-key", [null].concat(BINS).map((lo, i, all) => (lo == null ? `Under ${fmt.usd(BINS[0])}` : i === all.length - 1 ? `${fmt.usd(lo)} and up` : `${fmt.usd(lo)} to ${fmt.usd(BINS[i])}`)), STEPS, "$/MWh:");

    /* ------------------------------------------------------------------ the charts */
    function panel(opts) {
      const f = frame(opts.sel, { height: opts.height, margin: { top: 28, right: 14, bottom: 24, left: 52 }, label: opts.aria });
      const x = d3.scaleUtc().domain([from, at(n)]).range([0, f.w]);
      const stack = opts.stack || [];
      const totals = d3.range(n).map((i) => d3.sum(stack, (s) => s.values[i] || 0));
      const values = opts.series.flatMap((s) => s.values.filter((v) => v != null)).concat(stack.length ? totals : []);
      const top = d3.scaleLinear().domain([0, d3.max(values)]).nice(4).domain()[1];
      const y = d3.scaleLinear().domain([Math.min(0, d3.min(values)), top]).range([f.h, 0]);
      const step = f.w / n;
      PPF.axisLeft(f.g, y, f.w, { ticks: 4, format: fmt.usd });
      f.g.append("text").attr("x", -f.m.left + 2).attr("y", -15).text(opts.unit);
      const hours = x.ticks(d3.utcHour.every(n > 100 ? (f.w < 420 ? 3 : 2) : 1));
      PPF.axisBottom(f.g, x, f.h, { values: hours, format: (d) => `${d.getUTCHours() % 12 || 12} ${d.getUTCHours() < 12 || +d === +at(n) && d.getUTCHours() === 0 ? "a.m." : "p.m."}` });
      let floor = d3.range(n).map(() => 0);
      stack.forEach((s) => {
        const base = floor, upper = base.map((b, i) => b + (s.values[i] || 0));
        f.g.append("g").selectAll("rect").data(d3.range(n)).join("rect").attr("x", (i) => i * step).attr("width", step + 0.4).attr("y", (i) => y(upper[i])).attr("height", (i) => Math.max(0, y(base[i]) - y(upper[i]))).attr("fill", s.color);
        floor = upper;
      });
      opts.series.forEach((s) => {
        const points = s.values.concat([s.values[n - 1]]);          // the last interval is as wide as the others
        const line = d3.line().defined((v) => v != null).x((v, i) => i * step).y((v) => y(v)).curve(d3.curveStepAfter);
        f.g.append("path").attr("d", line(points)).attr("fill", "none").attr("stroke", s.color).attr("stroke-width", s.width || 2).attr("stroke-dasharray", s.dash || null).attr("stroke-linejoin", "round");
      });
      const cursor = f.g.append("rect").attr("y", -4).attr("height", f.h + 4).attr("width", 2).attr("fill", C.orange).attr("pointer-events", "none");
      cursors.push(() => cursor.attr("x", (state.i + 0.5) * step - 1));
      const under = (event) => Math.max(0, Math.min(n - 1, Math.floor(d3.pointer(event, f.g.node())[0] / step)));
      const said = opts.series.concat(stack);
      f.g.append("rect").attr("width", f.w).attr("height", f.h).attr("fill", "transparent").style("cursor", "pointer")
        .on("pointermove", (event) => { const i = under(event); showTip(event, `<b>${clock(at(i))}</b><br>` + said.map((s) => (s.say ? s.say(i) : `${s.name}: ${money(s.values[i])}`)).join("<br>")); })
        .on("pointerleave", hideTip)
        .on("click", (event) => { stop(); go(under(event)); });
    }
    parts.panels.filter((p) => p.key).forEach((p) => PPF.legend(p.key, (p.stack || []).map((s) => ({ name: s.name, color: s.color }))
      .concat(p.series.slice().reverse().map((s) => ({ name: s.name, color: s.color, kind: s.dash ? "dash" : "line" })))));

    /* ------------------------------------------------------------------ the time shown */
    const slider = document.querySelector("#hour"), play = document.querySelector("#play"), label = document.querySelector("#now"), said = document.querySelector("#said");
    const cells = Array.from(document.querySelectorAll("[data-now]"));
    const steps = new Map((S.log || []).map((d) => [d.key, d.step]));
    const log = Array.from(document.querySelectorAll("#log li")).map((li) => ({ li, step: steps.has(li.dataset.key) ? steps.get(li.dataset.key) : -1 }));
    slider.min = 0; slider.max = n - 1;
    function go(i) {
      state.i = i; slider.value = i;
      label.innerHTML = `${clock(at(i))} to ${clock(at(i + 1))} <span class="zone">${S.clock} time</span>`;
      cells.forEach((td) => {
        const words = parts.text && parts.text[td.dataset.now];
        td.textContent = words ? words[i] : money(parts.now[td.dataset.now][i]);
      });
      if (said && log.length) {
        const past = log.filter((d) => d.step < i + 1);
        said.textContent = past.length ? `Last in the operator's records: ${past[past.length - 1].li.textContent.trim().replace(/\s+/g, " ")}` : "";
      }
      paint(); cursors.forEach((c) => c());
    }
    function stop() { state.playing = false; clearInterval(state.timer); play.textContent = "Play"; play.setAttribute("aria-pressed", "false"); }
    function start() {
      if (!state.started || state.i >= n - 1) go(0);
      state.started = true; state.playing = true; play.textContent = "Pause"; play.setAttribute("aria-pressed", "true");
      state.timer = setInterval(() => { if (state.i >= n - 1) { stop(); return; } go(state.i + 1); }, Math.min(260, 26000 / n));
    }
    play.addEventListener("click", () => (state.playing ? stop() : start()));
    slider.addEventListener("input", () => { stop(); state.started = true; go(+slider.value); });
    responsive(() => { cursors.length = 0; drawMap(); parts.panels.forEach(panel); go(state.i); });
  }).catch((err) => { document.querySelector("#p-price").textContent = "The chart data did not load. Reload the page to try again."; console.error(err); });
})();
