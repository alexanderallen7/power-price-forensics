/* Shared chart helpers. Everything is drawn with d3 from pre-aggregated JSON. */
(function () {
  const C = {
    ink: "#17212b", ink2: "#5a6570", grid: "#e7e7e7", axis: "#c2c2c2", surface: "#ffffff",
    blue: "#257de0", orange: "#f47230", aqua: "#00b894", gray: "#b8c0c8",
    seq: ["#eaf2fd", "#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#1b64be", "#0f4a96", "#0e3d7e"],
    divNeg: ["#f8d4d4", "#f0a3a3", "#e56b6c", "#c93637"],
    divPos: ["#cce3fd", "#9dc8f7", "#519ced", "#1b64be"],
    mid: "#efefef",
  };
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const fmt = {
    int: d3.format(",.0f"),
    usd: (v) => (v < 0 ? "-$" : "$") + d3.format(",.0f")(Math.abs(v)),
    usd2: (v) => (v < 0 ? "-$" : "$") + d3.format(",.2f")(Math.abs(v)),
    pct: (v, d = 0) => d3.format(`.${d}%`)(v),
    hour: (h) => (h % 12 || 12) + (h < 12 ? " a.m." : " p.m."),
    date: (d) => `${MONTHS[d.getUTCMonth()]} ${d.getUTCDate()}, ${d.getUTCFullYear()}`,
  };

  // Tooltip shared by every chart
  let tipEl;
  function tip() {
    if (!tipEl) { tipEl = document.createElement("div"); tipEl.className = "tip"; tipEl.setAttribute("role", "status"); document.body.appendChild(tipEl); }
    return tipEl;
  }
  function showTip(event, html) {
    const el = tip(); el.innerHTML = html; el.classList.add("on");
    const p = event.touches ? event.touches[0] : event;
    const w = el.offsetWidth, h = el.offsetHeight;
    let x = p.clientX + 14, y = p.clientY - h - 12;
    if (x + w > window.innerWidth - 6) x = p.clientX - w - 14;
    if (x < 6) x = 6;
    if (y < 6) y = p.clientY + 16;
    el.style.left = x + "px"; el.style.top = y + "px";
  }
  function hideTip() { if (tipEl) tipEl.classList.remove("on"); }
  function hover(sel, html) {
    sel.on("pointermove", (event, d) => showTip(event, html(d, event)))
      .on("pointerleave", hideTip)
      .on("touchstart", (event, d) => showTip(event, html(d, event)), { passive: true });
  }

  // A responsive SVG frame. `draw` is called again when the container width changes.
  function frame(el, opts) {
    const node = typeof el === "string" ? document.querySelector(el) : el;
    const m = Object.assign({ top: 10, right: 12, bottom: 30, left: 44 }, opts.margin || {});
    const width = Math.max(opts.minWidth || 280, Math.floor(node.clientWidth || 600));
    const height = typeof opts.height === "function" ? opts.height(width) : opts.height;
    d3.select(node).selectAll("svg").remove();
    const svg = d3.select(node).append("svg").attr("viewBox", `0 0 ${width} ${height}`).attr("width", width).attr("height", height);
    if (opts.label) svg.attr("role", "img").attr("aria-label", opts.label);
    const g = svg.append("g").attr("transform", `translate(${m.left},${m.top})`);
    return { svg, g, w: width - m.left - m.right, h: height - m.top - m.bottom, m, width, height, node };
  }
  const drawn = [];
  function responsive(draw) {
    draw();
    drawn.push(draw);
  }
  let timer, lastWidth = window.innerWidth;
  window.addEventListener("resize", () => {
    if (window.innerWidth === lastWidth) return;
    lastWidth = window.innerWidth;
    clearTimeout(timer);
    timer = setTimeout(() => drawn.forEach((d) => d()), 150);
  });

  // A chart inside a closed Details box has no width to measure, so it is drawn again when the box opens.
  document.addEventListener("toggle", (event) => {
    if (!event.target.open) return;
    clearTimeout(timer);
    timer = setTimeout(() => drawn.forEach((d) => d()), 0);
  }, true);

  function axisBottom(g, scale, h, opts = {}) {
    const a = g.append("g").attr("class", "axis").attr("transform", `translate(0,${h})`)
      .call(d3.axisBottom(scale).ticks(opts.ticks || 6).tickSize(4).tickFormat(opts.format || null).tickValues(opts.values || null));
    a.select(".domain").attr("stroke", C.axis);
    if (opts.title) g.append("text").attr("x", scale.range()[1]).attr("y", h + 28).attr("text-anchor", "end").text(opts.title);
    return a;
  }
  function axisLeft(g, scale, w, opts = {}) {
    const a = g.append("g").attr("class", "axis")
      .call(d3.axisLeft(scale).ticks(opts.ticks || 5).tickSize(0).tickPadding(6).tickFormat(opts.format || null).tickValues(opts.values || null));
    a.select(".domain").remove();
    if (opts.grid !== false) {
      g.append("g").attr("class", "grid").selectAll("line").data(opts.values || scale.ticks(opts.ticks || 5)).join("line")
        .attr("x1", 0).attr("x2", w).attr("y1", (d) => scale(d) + 0.5).attr("y2", (d) => scale(d) + 0.5);
    }
    if (opts.title) g.append("text").attr("x", -a.node().getBBox().width).attr("y", -8).attr("text-anchor", "start").attr("dx", 0).text(opts.title)
      .attr("x", -(opts.titleOffset || 40));
    return a;
  }

  /* Horizontal bars: one row per item. opts: {label, value, format, color, unit, tip, height} */
  function hbar(el, data, opts) {
    const row = opts.row || 26;
    const f = frame(el, { height: data.length * row + 34, margin: { top: 4, right: opts.right || 64, bottom: 30, left: opts.left || 118 }, label: opts.aria });
    const x = d3.scaleLinear().domain([0, opts.max || d3.max(data, opts.value) * 1.02]).nice().range([0, f.w]);
    const y = d3.scaleBand().domain(data.map(opts.label)).range([0, f.h]).paddingInner(0.3);
    f.g.append("g").attr("class", "grid").selectAll("line").data(x.ticks(5)).join("line")
      .attr("x1", (d) => x(d) + 0.5).attr("x2", (d) => x(d) + 0.5).attr("y1", 0).attr("y2", f.h);
    axisBottom(f.g, x, f.h, { ticks: 5, format: opts.tickFormat, title: opts.unit });
    const bw = Math.min(18, y.bandwidth());
    const rows = f.g.selectAll("g.row").data(data).join("g").attr("class", "row").attr("transform", (d) => `translate(0,${y(opts.label(d)) + (y.bandwidth() - bw) / 2})`);
    rows.append("path").attr("fill", (d) => (opts.color ? opts.color(d) : C.blue))
      .attr("d", (d) => { const w = Math.max(1, x(opts.value(d))); const r = Math.min(4, w); return `M0,0H${w - r}a${r},${r} 0 0 1 ${r},${r}V${bw - r}a${r},${r} 0 0 1 ${-r},${r}H0Z`; });
    rows.append("text").attr("x", -8).attr("y", bw / 2).attr("dy", "0.35em").attr("text-anchor", "end").attr("class", "label-strong").text(opts.label);
    rows.append("text").attr("x", (d) => x(opts.value(d)) + 6).attr("y", bw / 2).attr("dy", "0.35em").text((d) => (opts.format || fmt.int)(opts.value(d)));
    rows.append("rect").attr("x", -f.m.left).attr("y", -3).attr("width", f.width).attr("height", bw + 6).attr("fill", "transparent");
    if (opts.tip) hover(rows, opts.tip);
  }

  /* 100% stacked horizontal bars. opts: {label, parts:[{key,color,name}], tip} */
  function stackedShare(el, data, opts) {
    const row = 28;
    const f = frame(el, { height: data.length * row + 30, margin: { top: 4, right: 14, bottom: 28, left: opts.left || 118 }, label: opts.aria });
    const x = d3.scaleLinear().domain([0, 1]).range([0, f.w]);
    const y = d3.scaleBand().domain(data.map(opts.label)).range([0, f.h]).paddingInner(0.3);
    axisBottom(f.g, x, f.h, { ticks: 5, format: d3.format(".0%"), title: opts.unit });
    const bw = Math.min(18, y.bandwidth());
    const rows = f.g.selectAll("g.row").data(data).join("g").attr("class", "row").attr("transform", (d) => `translate(0,${y(opts.label(d)) + (y.bandwidth() - bw) / 2})`);
    rows.append("text").attr("x", -8).attr("y", bw / 2).attr("dy", "0.35em").attr("text-anchor", "end").attr("class", "label-strong").text(opts.label);
    rows.each(function (d) {
      let acc = 0;
      const g = d3.select(this);
      opts.parts.forEach((p) => {
        const v = d[p.key] || 0, x0 = x(acc), x1 = x(acc + v);
        acc += v;
        if (x1 - x0 < 0.5) return;
        g.append("rect").attr("x", x0 + 1).attr("width", Math.max(0, x1 - x0 - 2)).attr("height", bw).attr("rx", 2).attr("fill", p.color);
        if (x1 - x0 > 34) g.append("text").attr("x", x0 + 6).attr("y", bw / 2).attr("dy", "0.35em").attr("fill", "#fff").style("fill", p.dark ? "#0b0b0b" : "#fff").text(d3.format(".0%")(v));
      });
    });
    rows.append("rect").attr("x", -f.m.left).attr("y", -3).attr("width", f.width).attr("height", bw + 6).attr("fill", "transparent");
    if (opts.tip) hover(rows, opts.tip);
  }

  /* Matrix heatmap. opts: {rows, cols, value(r,c), color(v), rowLabel, colLabel, cell, tip, left} */
  function matrix(el, opts) {
    const left = opts.left || 110, top = opts.top || 22;
    const f = frame(el, { height: (w) => top + opts.rows.length * (opts.cellH || Math.max(16, Math.min(30, (w - left) / opts.cols.length))) + (opts.bottom || 26), margin: { top, right: 6, bottom: opts.bottom || 26, left }, minWidth: opts.minWidth, label: opts.aria });
    const x = d3.scaleBand().domain(opts.cols).range([0, f.w]);
    const y = d3.scaleBand().domain(opts.rows).range([0, f.h]);
    const cells = [];
    opts.rows.forEach((r) => opts.cols.forEach((c) => cells.push({ r, c, v: opts.value(r, c) })));
    const rects = f.g.selectAll("rect.cell").data(cells).join("rect").attr("class", "cell")
      .attr("x", (d) => x(d.c) + 1).attr("y", (d) => y(d.r) + 1).attr("width", Math.max(1, x.bandwidth() - 2)).attr("height", Math.max(1, y.bandwidth() - 2)).attr("rx", 2)
      .attr("fill", (d) => (d.v == null ? (opts.empty || "#f6f7f8") : opts.color(d.v, d)));
    if (opts.empty) rects.filter((d) => d.v == null).attr("stroke", C.axis).attr("stroke-dasharray", "2 2");
    if (opts.mark) {
      f.g.selectAll("circle.mark").data(cells.filter(opts.mark)).join("circle").attr("class", "mark")
        .attr("cx", (d) => x(d.c) + x.bandwidth() / 2).attr("cy", (d) => y(d.r) + y.bandwidth() / 2).attr("r", 2.2).attr("fill", C.ink).attr("pointer-events", "none");
    }
    if (opts.cellText && x.bandwidth() > 30) {
      f.g.selectAll("text.cellv").data(cells.filter((d) => d.v != null)).join("text").attr("class", "cellv")
        .attr("x", (d) => x(d.c) + x.bandwidth() / 2).attr("y", (d) => y(d.r) + y.bandwidth() / 2).attr("dy", "0.35em").attr("text-anchor", "middle")
        .style("fill", (d) => (opts.darkText ? (opts.darkText(d.v) ? C.ink : "#fff") : C.ink)).attr("pointer-events", "none").text((d) => opts.cellText(d.v));
    }
    f.g.selectAll("text.rl").data(opts.rows).join("text").attr("class", "rl label-strong").attr("x", -8).attr("y", (d) => y(d) + y.bandwidth() / 2).attr("dy", "0.35em").attr("text-anchor", "end").text(opts.rowLabel || ((d) => d));
    const every = Math.ceil(opts.cols.length / Math.max(1, Math.floor(f.w / (opts.colSpace || 34))));
    f.g.selectAll("text.cl").data(opts.cols.filter((d, i) => i % every === 0)).join("text").attr("class", "cl").attr("x", (d) => x(d) + x.bandwidth() / 2).attr("y", -7).attr("text-anchor", "middle").text(opts.colLabel || ((d) => d));
    if (opts.xTitle) f.g.append("text").attr("x", 0).attr("y", f.h + 18).text(opts.xTitle);
    if (opts.tip) hover(rects, opts.tip);
    if (opts.click) rects.style("cursor", "pointer").on("click", (e, d) => opts.click(d));
    return f;
  }

  function legend(el, items) {
    const node = typeof el === "string" ? document.querySelector(el) : el;
    node.innerHTML = items.map((i) => `<li><span class="swatch ${i.kind || ""}" style="${i.kind ? "border-color" : "background"}:${i.color}"></span>${i.name}</li>`).join("");
  }

  /* Stepped color key for a binned scale */
  function stepKey(el, bins, colors, label) {
    const node = typeof el === "string" ? document.querySelector(el) : el;
    node.innerHTML = (label ? `<li>${label}</li>` : "") + bins.map((b, i) => `<li><span class="swatch" style="background:${colors[i]}"></span>${b}</li>`).join("");
  }


  /* Vertical columns, optionally stacked. opts: {x, parts:[{key|value,color,name}], xTicks, xFormat, yFormat, yTitle, xTitle, tip, height} */
  function columns(el, data, opts) {
    const f = frame(el, { height: opts.height || 250, margin: Object.assign({ top: opts.valueLabel ? 38 : 22, right: 10, bottom: 40, left: 50 }, opts.margin || {}), label: opts.aria, minWidth: opts.minWidth });
    const x = d3.scaleBand().domain(data.map(opts.x)).range([0, f.w]).paddingInner(data.length > 40 ? 0.12 : 0.28).paddingOuter(0.1);
    const total = (d) => d3.sum(opts.parts, (p) => p.value(d));
    const y = d3.scaleLinear().domain([0, opts.max || d3.max(data, total)]).nice().range([f.h, 0]);
    axisLeft(f.g, y, f.w, { ticks: 4, format: opts.yFormat });
    if (opts.yTitle) f.g.append("text").attr("x", -f.m.left + 2).attr("y", -f.m.top + 12).text(opts.yTitle);
    const shown = opts.xTicks ? data.map(opts.x).filter(opts.xTicks) : data.map(opts.x);
    f.g.append("g").selectAll("text").data(shown).join("text").attr("x", (d) => x(d) + x.bandwidth() / 2).attr("y", f.h + 16).attr("text-anchor", "middle").text(opts.xFormat || ((d) => d));
    f.g.append("line").attr("x1", 0).attr("x2", f.w).attr("y1", f.h + 0.5).attr("y2", f.h + 0.5).attr("stroke", C.axis);
    if (opts.xTitle) f.g.append("text").attr("x", f.w).attr("y", f.h + 34).attr("text-anchor", "end").text(opts.xTitle);
    const bw = Math.min(24, x.bandwidth());
    const cols = f.g.selectAll("g.col").data(data).join("g").attr("class", "col").attr("transform", (d) => `translate(${x(opts.x(d)) + (x.bandwidth() - bw) / 2},0)`);
    cols.each(function (d) {
      let acc = 0;
      const g = d3.select(this), last = opts.parts.filter((p) => p.value(d) > 0).slice(-1)[0];
      opts.parts.forEach((p) => {
        const v = p.value(d); if (!(v > 0)) return;
        const y0 = y(acc), y1 = y(acc + v); acc += v;
        const hgt = Math.max(0.5, y0 - y1 - (p === last ? 0 : 1)), r = p === last ? Math.min(4, bw / 2, hgt) : 0;
        g.append("path").attr("fill", p.color(d)).attr("d", `M0,${y0}V${y0 - hgt + r}a${r},${r} 0 0 1 ${r},${-r}H${bw - r}a${r},${r} 0 0 1 ${r},${r}V${y0}Z`);
      });
      if (opts.valueLabel) g.append("text").attr("x", bw / 2).attr("y", y(acc) - 5).attr("text-anchor", "middle").text(opts.valueLabel(d));
    });
    cols.append("rect").attr("x", -(x.step() - bw) / 2).attr("y", 0).attr("width", x.step()).attr("height", f.h).attr("fill", "transparent");
    if (opts.tip) hover(cols, opts.tip);
    return { f, x, y };
  }

  /* Lines over time with labels at the right end. opts: {series:[{name,color,values:[{t,v}]}], yFormat, yTitle, tip} */
  function lines(el, opts) {
    const f = frame(el, { height: opts.height || 300, margin: Object.assign({ top: 22, right: 128, bottom: 30, left: 54 }, opts.margin || {}), label: opts.aria });
    const all = opts.series.flatMap((s) => s.values);
    const x = d3.scaleUtc().domain(d3.extent(all, (d) => d.t)).range([0, f.w]);
    const y = d3.scaleLinear().domain(d3.extent(all, (d) => d.v)).nice().range([f.h, 0]);
    axisLeft(f.g, y, f.w, { ticks: 5, format: opts.yFormat });
    if (opts.yTitle) f.g.append("text").attr("x", -f.m.left + 2).attr("y", -10).text(opts.yTitle);
    axisBottom(f.g, x, f.h, { ticks: Math.min(6, Math.floor(f.w / 80)), format: d3.utcFormat("%Y") });
    if (y.domain()[0] < 0) f.g.append("line").attr("x1", 0).attr("x2", f.w).attr("y1", y(0) + 0.5).attr("y2", y(0) + 0.5).attr("stroke", C.axis);
    const line = d3.line().x((d) => x(d.t)).y((d) => y(d.v)).curve(d3.curveLinear);
    const ends = opts.series.map((s) => ({ s, yEnd: y(s.values[s.values.length - 1].v) })).sort((a, b) => a.yEnd - b.yEnd);
    for (let i = 1; i < ends.length; i++) if (ends[i].yEnd - ends[i - 1].yEnd < 15) ends[i].yEnd = ends[i - 1].yEnd + 15;
    opts.series.forEach((s) => {
      f.g.append("path").attr("d", line(s.values)).attr("fill", "none").attr("stroke", s.color).attr("stroke-width", 2).attr("stroke-linejoin", "round");
      const last = s.values[s.values.length - 1], e = ends.find((q) => q.s === s);
      f.g.append("circle").attr("cx", x(last.t)).attr("cy", y(last.v)).attr("r", 4).attr("fill", s.color).attr("stroke", "#fff").attr("stroke-width", 2);
      f.g.append("line").attr("x1", x(last.t) + 6).attr("x2", x(last.t) + 12).attr("y1", y(last.v)).attr("y2", e.yEnd).attr("stroke", C.axis);
      f.g.append("text").attr("class", "label-strong").attr("x", x(last.t) + 15).attr("y", e.yEnd).attr("dy", "0.35em").text(s.name);
    });
    const focus = f.g.append("line").attr("y1", 0).attr("y2", f.h).attr("stroke", C.ink).attr("stroke-width", 1).style("display", "none");
    const base = opts.series[0].values;
    f.g.append("rect").attr("width", f.w).attr("height", f.h).attr("fill", "transparent")
      .on("pointermove", (event) => {
        const t = x.invert(d3.pointer(event)[0]);
        const i = Math.max(0, Math.min(base.length - 1, d3.bisector((d) => d.t).center(base, t)));
        focus.style("display", null).attr("x1", x(base[i].t)).attr("x2", x(base[i].t));
        showTip(event, opts.tip(i, base[i].t));
      })
      .on("pointerleave", () => { focus.style("display", "none"); hideTip(); });
  }

  window.PPF = { C, MONTHS, fmt, frame, responsive, axisBottom, axisLeft, hbar, stackedShare, matrix, columns, lines, legend, stepKey, hover, showTip, hideTip,
    json: (path) => fetch(window.PPF_BUILD ? `${path}?v=${window.PPF_BUILD}` : path).then((r) => { if (!r.ok) throw new Error(`${path}: ${r.status}`); return r.json(); }) };
})();
