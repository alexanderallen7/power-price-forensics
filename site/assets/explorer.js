/* Spike explorer: an hour-by-day heatmap for one zone and year. Click a day for its price curve by component. */
(function () {
  const { C, fmt, MONTHS, frame, responsive, showTip, hideTip } = PPF;
  const BINS = [
    { max: 0, name: "below $0", color: "#cfd5db" },
    { max: 50, name: "$0 to $50", color: "#e3eefc" },
    { max: 100, name: "$50 to $100", color: "#b6d5f8" },
    { max: 200, name: "$100 to $200", color: "#84b9f3" },
    { max: 500, name: "$200 to $500", color: "#338ced" },
    { max: 1000, name: "$500 to $1,000", color: "#1757ac" },
    { max: Infinity, name: "$1,000 and up", color: "#0b2f63" },
  ];
  const binColor = (v) => (v == null ? "#f6f7f8" : BINS.find((b) => v < b.max).color);
  const state = { zone: "K", year: 2025, day: null, hours: null, zones: [], cache: new Map() };
  const els = {
    zone: document.querySelector("#zone"), year: document.querySelector("#yr"), date: document.querySelector("#day"),
    prev: document.querySelector("#prev"), next: document.querySelector("#next"), busiest: document.querySelector("#busiest"),
  };

  const load = (path) => { if (!state.cache.has(path)) state.cache.set(path, PPF.json(path)); return state.cache.get(path); };
  const dayDate = (i) => d3.utcDay.offset(new Date(Date.UTC(state.year, 0, 1)), i);
  const iso = (d) => d.toISOString().slice(0, 10);
  const zoneLabel = () => state.zones.find((z) => z.id === state.zone).label;

  function drawHeat() {
    const h = state.hours, n = h.days;
    const wrap = document.querySelector("#heat");
    const width = Math.max(860, wrap.parentElement.clientWidth), cellH = 10, left = 46, top = 20, bottom = 8;
    const cw = (width - left - 6) / n, height = top + 24 * cellH + bottom;
    wrap.innerHTML = "";
    wrap.style.width = width + "px";
    const canvas = document.createElement("canvas");
    const dpr = window.devicePixelRatio || 1;
    canvas.width = width * dpr; canvas.height = height * dpr; canvas.style.width = width + "px"; canvas.style.height = height + "px";
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", `Peak 5-minute real-time price by hour and day, ${zoneLabel()}, ${state.year}`);
    wrap.appendChild(canvas);
    const ctx = canvas.getContext("2d"); ctx.scale(dpr, dpr);
    for (let d = 0; d < n; d++) for (let hr = 0; hr < 24; hr++) {
      ctx.fillStyle = binColor(h.peak[d * 24 + hr]);
      ctx.fillRect(left + d * cw, top + hr * cellH, Math.max(cw - 0.25, 0.5), cellH - 0.5);
    }
    ctx.fillStyle = C.ink2; ctx.font = '12px "DIN Alternate","Bahnschrift","Roboto Condensed","Arial Narrow",sans-serif'; ctx.textBaseline = "middle";
    ctx.textAlign = "right";
    [0, 6, 12, 18].forEach((hr) => ctx.fillText(fmt.hour(hr), left - 6, top + hr * cellH + cellH / 2));
    ctx.textAlign = "left"; ctx.textBaseline = "alphabetic";
    for (let m = 0; m < 12; m++) {
      const i = d3.utcDay.count(new Date(Date.UTC(state.year, 0, 1)), new Date(Date.UTC(state.year, m, 1)));
      ctx.fillText(MONTHS[m], left + i * cw + 2, top - 6);
      if (m > 0) { ctx.fillStyle = "#ffffff"; ctx.fillRect(left + i * cw - 0.75, top, 1.5, 24 * cellH); ctx.fillStyle = C.ink2; }
    }
    if (state.day != null) {
      ctx.strokeStyle = C.orange; ctx.lineWidth = 2;
      ctx.strokeRect(left + state.day * cw - 1, top - 1, Math.max(cw, 2) + 2, 24 * cellH + 1.5);
    }
    const locate = (event) => {
      const rect = canvas.getBoundingClientRect();
      const d = Math.floor((event.clientX - rect.left - left) / cw), hr = Math.floor((event.clientY - rect.top - top) / cellH);
      return d >= 0 && d < n && hr >= 0 && hr < 24 ? { d, hr } : null;
    };
    canvas.onpointermove = (event) => {
      const p = locate(event);
      if (!p) return hideTip();
      const i = p.d * 24 + p.hr, peak = h.peak[i];
      canvas.style.cursor = "pointer";
      showTip(event, peak == null ? `<b>${fmt.date(dayDate(p.d))}</b><br>${fmt.hour(p.hr)}: no data (clock change)` :
        `<b>${fmt.date(dayDate(p.d))}, ${fmt.hour(p.hr)}</b><br>Peak 5-minute price: ${fmt.usd(peak)}<br>Hourly average: ${fmt.usd(h.rt[i])}<br>Day-ahead: ${fmt.usd(h.da[i])}<br>Spike intervals: ${h.spikes[i]} of 12`);
    };
    canvas.onpointerleave = hideTip;
    canvas.onclick = (event) => { const p = locate(event); if (p) selectDay(p.d); };
  }

  async function dayData(d) {
    const h = state.hours, date = dayDate(d), ym = iso(date).slice(0, 7), dd = iso(date).slice(8, 10);
    const da = h.da.slice(d * 24, d * 24 + 24);
    if (h.day_spikes[d] > 0) {
      const [E, Z] = await Promise.all([load(`data/nyiso/min5/energy_${ym}.json`), load(`data/nyiso/min5/${state.zone}_${ym}.json`)]);
      if (E[dd] && Z[dd]) {
        const pts = E[dd].map((e, i) => {
          const c = Z[dd].c[i], l = Z[dd].l[i];
          return e == null || c == null || l == null ? null : { t: i / 12, e: e / 10, c: c / 10, l: l / 10, p: (e + c + l) / 10 };
        });
        return { res: 5, step: 1 / 12, pts, da, hours: E[dd].length / 12 };
      }
    }
    const pts = d3.range(24).map((hr) => {
      const i = d * 24 + hr;
      return h.rt[i] == null ? null : { t: hr, e: h.e[i], c: h.c[i], l: h.l[i], p: h.rt[i] };
    });
    return { res: 60, step: 1, pts, da, hours: 24 };
  }

  function drawDay(data) {
    const d = state.day, h = state.hours, thr = h.threshold[d];
    const pts = data.pts.filter(Boolean);
    const comps = [{ k: "e", color: C.blue }, { k: "c", color: C.orange }, { k: "l", color: C.aqua }];
    pts.forEach((p) => { let up = 0, down = 0; comps.forEach(({ k }) => { const v = p[k]; if (v >= 0) { p[k + "0"] = up; up += v; p[k + "1"] = up; } else { p[k + "0"] = down; down += v; p[k + "1"] = down; } }); p.up = up; p.down = down; });
    const peak = pts.length ? pts.reduce((a, b) => (b.p > a.p ? b : a)) : null;
    document.querySelector("#day-title").textContent = `${zoneLabel()}, ${fmt.date(dayDate(d))}`;
    document.querySelector("#day-sub").textContent = data.res === 5
      ? "Real-time price by component, $/MWh, 5-minute intervals"
      : "Real-time price by component, $/MWh, hourly (no spike in this zone on this day, so hourly detail is shown)";
    const clock = (t) => { const hr = Math.floor(t), mn = Math.round((t - hr) * 60); return `${hr % 12 || 12}:${String(mn).padStart(2, "0")} ${hr < 12 ? "a.m." : "p.m."}`; };
    document.querySelector("#day-note").textContent = peak
      ? `Peak ${fmt.usd(peak.p)} at ${clock(peak.t)}: energy ${fmt.usd(peak.e)}, congestion ${fmt.usd(peak.c)}, losses ${fmt.usd(peak.l)}. ` +
        `Day-ahead price for that hour: ${fmt.usd(data.da[Math.min(23, Math.floor(peak.t))])}. Spike threshold that day: ${fmt.usd(thr)}. Spike intervals: ${h.day_spikes[d]}.`
      : "No data for this day.";
    responsive.current = () => {
      const f = frame("#daychart", { height: (w) => (w < 560 ? 260 : 330), margin: { top: 14, right: 14, bottom: 34, left: 52 },
        label: `Real-time price by component for ${zoneLabel()} on ${fmt.date(dayDate(d))}` });
      const x = d3.scaleLinear().domain([0, 24]).range([0, f.w]);
      const lo = Math.min(0, d3.min(pts, (p) => p.down) || 0), hi = Math.max(d3.max(pts, (p) => Math.max(p.up, p.p)) || 1, d3.max(data.da.filter((v) => v != null)) || 0, thr <= 2 * (d3.max(pts, (p) => p.p) || 0) ? thr : 0);
      const top = d3.nice(0, hi, 5)[1];
      const y = d3.scaleLinear().domain([lo < -0.08 * top ? d3.nice(lo, 0, 4)[0] : Math.min(lo, 0), top]).range([f.h, 0]);
      PPF.axisLeft(f.g, y, f.w, { ticks: 5, format: (v) => fmt.usd(v) });
      PPF.axisBottom(f.g, x, f.h, { values: f.w < 520 ? [0, 6, 12, 18, 24] : [0, 3, 6, 9, 12, 15, 18, 21, 24], format: (v) => (v === 24 ? "12 a.m." : fmt.hour(v)), title: "Hour of day, Eastern time" });
      comps.forEach(({ k, color }) => {
        const area = d3.area().defined(Boolean).curve(d3.curveStepAfter).x((p) => x(p.t)).y0((p) => y(p[k + "0"])).y1((p) => y(p[k + "1"]));
        const series = [];
        data.pts.forEach((p) => { series.push(p); });
        if (data.pts.length && data.pts[data.pts.length - 1]) series.push(Object.assign({}, data.pts[data.pts.length - 1], { t: data.pts.length * data.step }));
        f.g.append("path").attr("d", area(series)).attr("fill", color).attr("fill-opacity", 0.88);
      });
      f.g.append("line").attr("x1", 0).attr("x2", f.w).attr("y1", y(0) + 0.5).attr("y2", y(0) + 0.5).attr("stroke", C.axis);
      const step = (get, src, w) => d3.line().defined((p) => p != null && get(p) != null).curve(d3.curveStepAfter).x((p, i) => x(i * w)).y((p) => y(get(p)))(src.concat([src[src.length - 1]]));
      f.g.append("path").attr("d", step((v) => v, data.da, 1)).attr("fill", "none").attr("stroke", "#7a8591").attr("stroke-width", 2);
      f.g.append("path").attr("d", step((p) => p.p, data.pts, data.step)).attr("fill", "none").attr("stroke", C.ink).attr("stroke-width", 1.5);
      if (thr != null && thr <= y.domain()[1]) {
        f.g.append("line").attr("x1", 0).attr("x2", f.w).attr("y1", y(thr)).attr("y2", y(thr)).attr("stroke", C.ink2).attr("stroke-width", 1.5).attr("stroke-dasharray", "6 4");
        f.g.append("text").attr("x", 6).attr("y", y(thr) - 6).attr("paint-order", "stroke").attr("stroke", "#fff").attr("stroke-width", 3).text(`Spike threshold ${fmt.usd(thr)}`);
      }
      const focus = f.g.append("line").attr("y1", 0).attr("y2", f.h).attr("stroke", C.ink).attr("stroke-width", 1).style("display", "none");
      f.g.append("rect").attr("width", f.w).attr("height", f.h).attr("fill", "transparent")
        .on("pointermove", (event) => {
          const t = x.invert(d3.pointer(event)[0]), i = Math.max(0, Math.min(data.pts.length - 1, Math.floor(t / data.step))), p = data.pts[i];
          if (!p) return hideTip();
          focus.style("display", null).attr("x1", x(p.t)).attr("x2", x(p.t));
          showTip(event, `<b>${clock(p.t)}</b><br>Real-time price: ${fmt.usd2(p.p)}<br>Energy: ${fmt.usd2(p.e)}<br>Congestion: ${fmt.usd2(p.c)}<br>Losses: ${fmt.usd2(p.l)}<br>Day-ahead: ${fmt.usd2(data.da[Math.min(23, Math.floor(p.t))] ?? NaN)}`);
        })
        .on("pointerleave", () => { focus.style("display", "none"); hideTip(); });
    };
    responsive.current();
  }

  async function selectDay(d) {
    state.day = Math.max(0, Math.min(state.hours.days - 1, d));
    els.date.value = iso(dayDate(state.day));
    history.replaceState(null, "", `#${state.zone}-${els.date.value}`);
    drawHeat();
    const col = document.querySelector("#heat").parentElement;
    const target = 46 + (state.day / state.hours.days) * (col.scrollWidth - 52) - col.clientWidth / 2;
    if (col.scrollWidth > col.clientWidth) col.scrollLeft = Math.max(0, target);
    drawDay(await dayData(state.day));
  }

  function busiestDay() {
    const h = state.hours;
    let best = 0, bestPeak = -Infinity;
    for (let d = 0; d < h.days; d++) { const peak = d3.max(h.peak.slice(d * 24, d * 24 + 24)); if (peak > bestPeak) { bestPeak = peak; best = d; } }
    return best;
  }

  async function setView(zone, year, dayIso) {
    state.zone = zone; state.year = year;
    els.zone.value = zone; els.year.value = year;
    els.date.min = `${year}-01-01`; els.date.max = `${year}-12-31`;
    state.hours = await load(`data/nyiso/hours/${zone}_${year}.json`);
    document.querySelector("#heat-title").textContent = `${zoneLabel()}, ${year}: peak 5-minute real-time price in each hour`;
    const d = dayIso ? d3.utcDay.count(new Date(Date.UTC(year, 0, 1)), new Date(dayIso + "T00:00:00Z")) : busiestDay();
    await selectDay(d);
  }

  PPF.json("data/nyiso/index.json").then((index) => {
    state.zones = index.zones;
    els.zone.innerHTML = index.zones.map((z) => `<option value="${z.id}">${z.label} (zone ${z.id})</option>`).join("");
    els.year.innerHTML = index.years.map((y) => `<option>${y}</option>`).join("");
    PPF.stepKey("#heat-key", BINS.map((b) => b.name), BINS.map((b) => b.color), "Peak price, $/MWh:");
    PPF.legend("#day-key", [
      { name: "Energy", color: C.blue }, { name: "Congestion", color: C.orange }, { name: "Losses", color: C.aqua },
      { name: "Real-time price", color: C.ink, kind: "line" }, { name: "Day-ahead price", color: "#7a8591", kind: "line" }, { name: "Spike threshold", color: C.ink2, kind: "dash" },
    ]);
    const m = location.hash.match(/^#([A-K])-(\d{4})-(\d{2})-(\d{2})$/);
    const start = m && index.years.includes(+m[2]) ? [m[1], +m[2], `${m[2]}-${m[3]}-${m[4]}`] : ["K", 2025, null];
    els.zone.addEventListener("change", () => setView(els.zone.value, state.year, els.date.value));
    els.year.addEventListener("change", () => setView(state.zone, +els.year.value, null));
    els.date.addEventListener("change", () => { if (els.date.value && els.date.value.slice(0, 4) === String(state.year)) selectDay(d3.utcDay.count(new Date(Date.UTC(state.year, 0, 1)), new Date(els.date.value + "T00:00:00Z"))); });
    els.prev.addEventListener("click", () => selectDay(state.day - 1));
    els.next.addEventListener("click", () => selectDay(state.day + 1));
    els.busiest.addEventListener("click", () => selectDay(busiestDay()));
    let timer, last = window.innerWidth;
    window.addEventListener("resize", () => { if (window.innerWidth === last) return; last = window.innerWidth; clearTimeout(timer); timer = setTimeout(() => { drawHeat(); if (responsive.current) responsive.current(); }, 150); });
    return setView(...start);
  }).catch((err) => { document.querySelector("#day-note").textContent = "The chart data did not load. Reload the page to try again."; console.error(err); });
})();
