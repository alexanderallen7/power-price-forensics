/* The trading page: every chart and table, drawn from data/model/trading.json. */
(function () {
  const { C, fmt, frame, responsive, hover } = PPF;
  const pct1 = d3.format(".1%"), two = d3.format(".2f");
  const GAIN = C.divPos[2], LOSS = C.divNeg[2], BAND = "#dfe5ea";
  const short = (v) => {
    const a = Math.abs(v), sign = v < 0 ? "-$" : "$";
    if (a >= 1e6) return sign + d3.format(",.1~f")(a / 1e6) + "M";
    if (a >= 1e3) return sign + d3.format(",.0f")(a / 1e3) + "k";
    return sign + d3.format(",.0f")(a);
  };
  const day = (s) => new Date(s + "T00:00:00Z");

  function table(sel, columns, rows) {
    const node = document.querySelector(sel);
    const head = columns.map((c) => `<th${c.num ? ' class="num"' : ""}>${c.name}</th>`).join("");
    const body = rows.map((r) => "<tr>" + columns.map((c, i) => `<td${c.num ? ' class="num"' : i === 0 ? ' class="name"' : ""}>${c.cell(r)}</td>`).join("") + "</tr>").join("");
    node.innerHTML = `<thead><tr>${head}</tr></thead><tbody>${body}</tbody>`;
  }

  /* Cumulative profit of the real run over the band the shuffled runs fall in. o: {cum, band, trades, marks, aria} */
  function path(sel, o, days) {
    if (!document.querySelector(sel)) return;
    const f = frame(sel, { height: (w) => Math.min(400, Math.max(270, w * 0.5)), margin: { top: 26, right: 18, bottom: 30, left: 58 }, label: o.aria });
    const x = d3.scaleUtc().domain([days[0], days[days.length - 1]]).range([0, f.w]);
    const lo = Math.min(0, d3.min(o.band.lo), d3.min(o.cum)), hi = Math.max(0, d3.max(o.band.hi), d3.max(o.cum));
    const y = d3.scaleLinear().domain([lo, hi]).nice().range([f.h, 0]);
    PPF.axisLeft(f.g, y, f.w, { ticks: 5, format: short });
    f.g.append("text").attr("x", -f.m.left + 2).attr("y", -14).text("Cumulative profit after costs");
    PPF.axisBottom(f.g, x, f.h, { ticks: Math.min(6, Math.floor(f.w / 80)), format: d3.utcFormat("%Y") });
    const idx = d3.range(days.length);
    f.g.append("path").attr("d", d3.area().x((i) => x(days[i])).y0((i) => y(o.band.lo[i])).y1((i) => y(o.band.hi[i]))(idx)).attr("fill", BAND);
    f.g.append("path").attr("d", d3.line().x((i) => x(days[i])).y((i) => y(o.band.mid[i]))(idx)).attr("fill", "none").attr("stroke", C.ink2).attr("stroke-width", 1.5).attr("stroke-dasharray", "4 3");
    f.g.append("line").attr("x1", 0).attr("x2", f.w).attr("y1", y(0) + 0.5).attr("y2", y(0) + 0.5).attr("stroke", C.ink);
    f.g.append("path").attr("d", d3.line().x((i) => x(days[i])).y((i) => y(o.cum[i]))(idx)).attr("fill", "none").attr("stroke", C.blue).attr("stroke-width", 2).attr("stroke-linejoin", "round");
    (o.marks || []).forEach((m) => {
      const px = x(days[m.i]), py = y(o.cum[m.i]), left = m.side ? m.side === "left" : px > f.w * 0.55;
      f.g.append("circle").attr("cx", px).attr("cy", py).attr("r", 4.5).attr("fill", C.blue).attr("stroke", "#fff").attr("stroke-width", 2);
      const t = f.g.append("text").attr("class", "label-strong").attr("x", px + (left ? -9 : 9)).attr("y", py + (m.dy || 0)).attr("dy", "0.35em").attr("text-anchor", left ? "end" : "start");
      t.append("tspan").text(m.text);
      if (f.w > 420) t.append("tspan").attr("x", px + (left ? -9 : 9)).attr("dy", "1.2em").attr("fill", C.ink2).attr("font-weight", 400).text(m.sub);
    });
    const focus = f.g.append("line").attr("y1", 0).attr("y2", f.h).attr("stroke", C.ink).style("display", "none");
    const last = days.length - 1;
    f.g.append("rect").attr("width", f.w).attr("height", f.h).attr("fill", "transparent")
      .on("pointermove", (event) => {
        const i = Math.max(0, Math.min(last, d3.bisector((d) => d).center(days, x.invert(d3.pointer(event)[0]))));
        focus.style("display", null).attr("x1", x(days[i])).attr("x2", x(days[i]));
        PPF.showTip(event, `<b>${fmt.date(days[i])}</b><br>Model's signals: ${fmt.usd(o.cum[i])}<br>Shuffled, middle run: ${fmt.usd(o.band.mid[i])}<br>Shuffled, middle 90% of runs: ${fmt.usd(o.band.lo[i])} to ${fmt.usd(o.band.hi[i])}` + (o.trades ? `<br>Trades that day: ${fmt.int(o.trades[i])}` : ""));
      })
      .on("pointerleave", () => { focus.style("display", "none"); PPF.hideTip(); });
  }

  /* The bankroll of the planned run and of the second run on one scale. */
  function both(sel, S, days) {
    const f = frame(sel, { height: (w) => Math.min(420, Math.max(290, w * 0.52)), margin: { top: 26, right: 18, bottom: 30, left: 58 }, label: "Bankroll of the planned run and of the second run over the test period" });
    const a = S.bankroll_path, b = S.run2.bankroll;
    const x = d3.scaleUtc().domain([days[0], days[days.length - 1]]).range([0, f.w]);
    const y = d3.scaleLinear().domain([Math.min(0, d3.min(a), d3.min(b)), Math.max(d3.max(a), d3.max(b))]).nice().range([f.h, 0]);
    PPF.axisLeft(f.g, y, f.w, { ticks: 5, format: short });
    f.g.append("text").attr("x", -f.m.left + 2).attr("y", -14).text("Bankroll after costs");
    PPF.axisBottom(f.g, x, f.h, { ticks: Math.min(6, Math.floor(f.w / 80)), format: d3.utcFormat("%Y") });
    f.g.append("line").attr("x1", 0).attr("x2", f.w).attr("y1", y(0) + 0.5).attr("y2", y(0) + 0.5).attr("stroke", C.ink);
    f.g.append("line").attr("x1", 0).attr("x2", f.w).attr("y1", y(S.bankroll)).attr("y2", y(S.bankroll)).attr("stroke", C.ink2).attr("stroke-dasharray", "4 3");
    const line = (v) => d3.line().x((d, i) => x(days[i])).y((d) => y(d))(v);
    f.g.append("path").attr("d", line(a)).attr("fill", "none").attr("stroke", C.blue).attr("stroke-width", 2).attr("stroke-linejoin", "round");
    f.g.append("path").attr("d", line(b)).attr("fill", "none").attr("stroke", C.orange).attr("stroke-width", 2).attr("stroke-linejoin", "round");
    const last = days.length - 1;
    const ends = [{ v: a[last], t: `Planned rule, ${short(a[last])}` }, { v: b[last], t: `Second run, ${short(b[last])}` }];
    ends.forEach((e) => f.g.append("text").attr("class", "label-strong").attr("x", f.w - 4).attr("y", y(e.v) - 8).attr("text-anchor", "end").text(e.t));
    const focus = f.g.append("line").attr("y1", 0).attr("y2", f.h).attr("stroke", C.ink).style("display", "none");
    f.g.append("rect").attr("width", f.w).attr("height", f.h).attr("fill", "transparent")
      .on("pointermove", (event) => {
        const i = Math.max(0, Math.min(last, d3.bisector((d) => d).center(days, x.invert(d3.pointer(event)[0]))));
        focus.style("display", null).attr("x1", x(days[i])).attr("x2", x(days[i]));
        PPF.showTip(event, `<b>${fmt.date(days[i])}</b><br>Planned rule: ${fmt.usd(a[i])}<br>Second run: ${fmt.usd(b[i])}<br>Both started with ${fmt.usd(S.bankroll)}`);
      })
      .on("pointerleave", () => { focus.style("display", "none"); PPF.hideTip(); });
  }

  /* Where the real run falls among the shuffled runs. */
  function shuffles(sel, S) {
    if (!document.querySelector(sel)) return;
    const f = frame(sel, { height: 260, margin: { top: 44, right: 16, bottom: 42, left: 46 }, label: "Final profit of each shuffled run, with the real run marked" });
    const e = S.shuffles.edges, n = S.shuffles.count;
    const x = d3.scaleLinear().domain([Math.min(e[0], S.profit), Math.max(e[e.length - 1], S.profit)]).nice().range([0, f.w]);
    const y = d3.scaleLinear().domain([0, d3.max(n)]).nice().range([f.h, 0]);
    PPF.axisLeft(f.g, y, f.w, { ticks: 4 });
    f.g.append("text").attr("x", -f.m.left + 2).attr("y", -32).text("Shuffled runs");
    PPF.axisBottom(f.g, x, f.h, { ticks: Math.min(6, Math.floor(f.w / 90)), format: short, title: "Final profit after costs" });
    const bars = f.g.append("g").selectAll("rect").data(n.map((c, i) => ({ c, a: e[i], b: e[i + 1] }))).join("rect")
      .attr("x", (d) => x(d.a) + 1).attr("width", (d) => Math.max(1, x(d.b) - x(d.a) - 2)).attr("y", (d) => y(d.c)).attr("height", (d) => f.h - y(d.c)).attr("fill", C.gray);
    hover(bars, (d) => `<b>${fmt.usd(d.a)} to ${fmt.usd(d.b)}</b><br>${fmt.int(d.c)} shuffled runs`);
    const marks = [{ v: S.p95, t: "Bar to clear", color: C.ink, dash: "4 3" }, { v: S.profit, t: "Model's signals", color: C.blue, dash: null }];
    marks.forEach((m, i) => {
      const top = -8 - i * 15;
      f.g.append("line").attr("x1", x(m.v)).attr("x2", x(m.v)).attr("y1", top).attr("y2", f.h).attr("stroke", m.color).attr("stroke-width", 2).attr("stroke-dasharray", m.dash);
      const right = i === 0 || x(m.v) < 150;
      f.g.append("text").attr("class", "label-strong").attr("x", x(m.v) + (right ? 6 : -6)).attr("y", top + 4).attr("text-anchor", right ? "start" : "end").text(`${m.t}: ${short(m.v)}`);
    });
  }

  /* Profit per megawatt-hour by market at a flat size, with a tick for selling day-ahead in every hour. */
  function perMwh(sel, rows, name) {
    const row = 32;
    const f = frame(sel, { height: rows.length * row + 44, margin: { top: 4, right: 62, bottom: 40, left: 62 }, label: "Profit per megawatt-hour by market at a flat size" });
    const all = rows.flatMap((d) => [d.profit_per_mwh, d.always_short_per_mwh, 0]);
    const x = d3.scaleLinear().domain(d3.extent(all)).nice().range([0, f.w]);
    const y = d3.scaleBand().domain(rows.map((d) => d.market)).range([0, f.h]).paddingInner(0.3);
    const ticks = Math.max(3, Math.min(6, Math.floor(f.w / 80)));
    f.g.append("g").attr("class", "grid").selectAll("line").data(x.ticks(ticks)).join("line").attr("x1", (d) => x(d) + 0.5).attr("x2", (d) => x(d) + 0.5).attr("y1", 0).attr("y2", f.h);
    PPF.axisBottom(f.g, x, f.h, { ticks, format: fmt.usd, title: f.w > 340 ? "$ per MWh after costs" : null });
    const bw = Math.min(18, y.bandwidth());
    const g = f.g.selectAll("g.row").data(rows).join("g").attr("class", "row").attr("transform", (d) => `translate(0,${y(d.market) + (y.bandwidth() - bw) / 2})`);
    g.append("rect").attr("x", (d) => Math.min(x(0), x(d.profit_per_mwh))).attr("width", (d) => Math.max(1, Math.abs(x(d.profit_per_mwh) - x(0)))).attr("height", bw).attr("rx", 3).attr("fill", (d) => (d.profit_per_mwh >= 0 ? GAIN : LOSS));
    f.g.append("line").attr("x1", x(0) + 0.5).attr("x2", x(0) + 0.5).attr("y1", 0).attr("y2", f.h).attr("stroke", C.ink);
    g.append("line").attr("x1", (d) => x(d.always_short_per_mwh)).attr("x2", (d) => x(d.always_short_per_mwh)).attr("y1", -5).attr("y2", bw + 5).attr("stroke", C.ink).attr("stroke-width", 3);
    g.append("text").attr("class", "label-strong").attr("x", -8).attr("y", bw / 2).attr("dy", "0.35em").attr("text-anchor", "end").text((d) => name(d.market));
    g.append("text").attr("x", f.w + 8).attr("y", bw / 2).attr("dy", "0.35em").text((d) => fmt.usd2(d.profit_per_mwh));
    g.append("rect").attr("x", -f.m.left).attr("y", -6).attr("width", f.width).attr("height", bw + 12).attr("fill", "transparent");
    hover(g, (d) => `<b>${name(d.market)}</b><br>Model's trades: ${fmt.usd2(d.profit_per_mwh)} per MWh over ${fmt.int(d.trades)} trades<br>Selling every hour: ${fmt.usd2(d.always_short_per_mwh)} per MWh<br>${pct1(d.hit_rate)} of trades made money<br>Above ${pct1(d.shuffle_percentile)} of shuffled runs`);
  }

  /* One small panel per market on a shared scale. */
  function panels(sel, S, days, name) {
    const node = document.querySelector(sel);
    const keys = S.markets.map((d) => d.market);
    node.innerHTML = keys.map((k) => `<figure><h3>${name(k)}</h3><div class="chart" id="mini-${k}"></div></figure>`).join("");
    const all = keys.flatMap((k) => d3.extent(S.by_market[k]));
    const domain = d3.scaleLinear().domain([Math.min(0, d3.min(all)), Math.max(0, d3.max(all))]).nice().domain();
    keys.forEach((k) => {
      const v = S.by_market[k];
      const f = frame(`#mini-${k}`, { height: 170, minWidth: 200, margin: { top: 8, right: 10, bottom: 24, left: 50 }, label: `Cumulative profit in ${name(k)}` });
      const x = d3.scaleUtc().domain([days[0], days[days.length - 1]]).range([0, f.w]);
      const y = d3.scaleLinear().domain(domain).range([f.h, 0]);
      PPF.axisLeft(f.g, y, f.w, { ticks: 4, format: short });
      PPF.axisBottom(f.g, x, f.h, { ticks: 3, format: d3.utcFormat("%Y") });
      f.g.append("line").attr("x1", 0).attr("x2", f.w).attr("y1", y(0) + 0.5).attr("y2", y(0) + 0.5).attr("stroke", C.ink);
      f.g.append("path").attr("d", d3.line().x((d, i) => x(days[i])).y((d) => y(d))(v)).attr("fill", "none").attr("stroke", C.blue).attr("stroke-width", 2).attr("stroke-linejoin", "round");
      f.g.append("rect").attr("width", f.w).attr("height", f.h).attr("fill", "transparent")
        .on("pointermove", (event) => {
          const i = Math.max(0, Math.min(days.length - 1, d3.bisector((d) => d).center(days, x.invert(d3.pointer(event)[0]))));
          PPF.showTip(event, `<b>${name(k)}, ${fmt.date(days[i])}</b><br>Cumulative profit: ${fmt.usd(v[i])}`);
        })
        .on("pointerleave", PPF.hideTip);
    });
  }

  PPF.json("data/model/trading.json").then((S) => {
    const days = S.days.map(day);
    const name = (k) => S.names[k] || k;
    const peak = d3.maxIndex(S.cum), stop = S.days.indexOf(S.last_trade);
    const bandKey = [{ name: "Model's signals", color: C.blue, kind: "line" }, { name: "Shuffled signals, middle run", color: C.ink2, kind: "dash" }, { name: "Shuffled signals, middle 90% of runs", color: BAND }];
    responsive(() => path("#c-path", {
      cum: S.cum, band: S.band, trades: S.trades, aria: "Cumulative profit of the paper trading rule against the range of the shuffled runs",
      marks: [{ i: peak, text: `Peak, ${short(S.cum[peak])}`, sub: fmt.date(days[peak]), dy: -16 }].concat(stop > 0 ? [{ i: stop, text: `Stopped, ${short(S.cum[stop])}`, sub: fmt.date(days[stop]), dy: -30, side: "right" }] : []),
    }, days));
    PPF.legend("#k-path", bandKey);
    responsive(() => shuffles("#c-shuffles", S));
    if (S.run2) {
      const second = S.run2;
      responsive(() => both("#c-both", S, days));
      PPF.legend("#k-both", [{ name: "Planned rule", color: C.blue, kind: "line" }, { name: "Second run, added after the result", color: C.orange, kind: "line" }, { name: "Starting bankroll", color: C.ink2, kind: "dash" }]);
      responsive(() => path("#c-run2", { cum: second.cum, band: second.band, aria: "Cumulative profit of the second run against the range of the shuffled runs" }, days));
      PPF.legend("#k-run2", bandKey);
      responsive(() => shuffles("#c-run2-shuffles", { shuffles: second.shuffles, profit: second.profit, p95: second.p95 }));
      responsive(() => shuffles("#c-run2-together", { shuffles: second.shuffles_market, profit: second.profit, p95: second.p95_market }));
    }
    responsive(() => path("#c-flat", { cum: S.flat.cum, band: S.flat.band, aria: "Cumulative profit at one megawatt-hour a trade against the range of the shuffled runs" }, days));
    PPF.legend("#k-flat", bandKey);
    const flat = S.flat.markets.slice().sort((a, b) => d3.descending(a.profit_per_mwh, b.profit_per_mwh));
    responsive(() => perMwh("#c-flat-markets", flat, name));
    PPF.legend("#k-flat-markets", [{ name: "Model's trades, gain", color: GAIN }, { name: "Model's trades, loss", color: LOSS }, { name: "Selling day-ahead in every hour", color: C.ink, kind: "tick" }]);
    responsive(() => panels("#c-panels", S, days, name));

    const none = (v, f) => (v == null ? "None" : f(v));
    table("#t-flat", [
      { name: "Market", cell: (d) => name(d.market) },
      { name: "Trades", num: true, cell: (d) => fmt.int(d.trades) },
      { name: "Made money", num: true, cell: (d) => none(d.hit_rate, pct1) },
      { name: "Profit per MWh", num: true, cell: (d) => none(d.profit_per_mwh, fmt.usd2) },
      { name: "Selling every hour, per MWh", num: true, cell: (d) => fmt.usd2(d.always_short_per_mwh) },
      { name: "Profit after costs", num: true, cell: (d) => fmt.usd(d.profit) },
      { name: "Sharpe ratio", num: true, cell: (d) => none(d.sharpe, two) },
      { name: "Above this share of its shuffled runs", num: true, cell: (d) => pct1(d.shuffle_percentile) },
    ], flat);
    table("#t-markets", [
      { name: "Market", cell: (d) => name(d.market) },
      { name: "Trades", num: true, cell: (d) => fmt.int(d.trades) },
      { name: "MWh", num: true, cell: (d) => fmt.int(d.mwh) },
      { name: "Made money", num: true, cell: (d) => none(d.hit_rate, pct1) },
      { name: "Profit per MWh", num: true, cell: (d) => none(d.profit_per_mwh, fmt.usd2) },
      { name: "Profit after costs", num: true, cell: (d) => fmt.usd(d.profit) },
      { name: "Sharpe ratio", num: true, cell: (d) => none(d.sharpe, two) },
      { name: "Worst fall from a peak", num: true, cell: (d) => fmt.usd(d.drawdown) },
      { name: "Above this share of its shuffled runs", num: true, cell: (d) => pct1(d.shuffle_percentile) },
    ], S.markets.slice().sort((a, b) => d3.descending(a.profit, b.profit)));
    if (S.run2) table("#t-run2", [
      { name: "Market", cell: (d) => name(d.market) },
      { name: "Trades", num: true, cell: (d) => fmt.int(d.trades) },
      { name: "Made money", num: true, cell: (d) => none(d.hit_rate, pct1) },
      { name: "Profit per MWh", num: true, cell: (d) => none(d.profit_per_mwh, fmt.usd2) },
      { name: "Profit after costs", num: true, cell: (d) => fmt.usd(d.profit) },
      { name: "Sharpe ratio", num: true, cell: (d) => none(d.sharpe, two) },
      { name: "Worst fall from a peak", num: true, cell: (d) => fmt.usd(d.drawdown) },
      { name: "Above this share of its shuffled runs", num: true, cell: (d) => pct1(d.shuffle_percentile) },
    ], S.run2.markets.slice().sort((a, b) => d3.descending(a.profit, b.profit)));
    table("#t-costs", [
      { name: "Assumed cost per MWh", cell: (d) => fmt.usd2(d.cost) + (d.cost === S.cost ? " (planned)" : "") },
      { name: "Trades", num: true, cell: (d) => fmt.int(d.trades) },
      { name: "MWh", num: true, cell: (d) => fmt.int(d.mwh) },
      { name: "Made money", num: true, cell: (d) => none(d.hit_rate, pct1) },
      { name: "Profit per MWh", num: true, cell: (d) => none(d.profit_per_mwh, fmt.usd2) },
      { name: "Profit after costs", num: true, cell: (d) => fmt.usd(d.profit) },
      { name: "Sharpe ratio", num: true, cell: (d) => none(d.sharpe, two) },
      { name: "Worst fall from a peak", num: true, cell: (d) => fmt.usd(d.drawdown) },
    ], S.costs);
  }).catch((err) => { document.querySelector("#c-path").textContent = "The chart data did not load. Reload the page to try again."; console.error(err); });
})();
