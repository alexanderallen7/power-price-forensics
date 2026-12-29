/* Why prices spiked: one interval taken apart, the fit by location, and the filters of the event list. */
(function () {
  const { C, fmt, frame, responsive, hover } = PPF;
  const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
  const NAMES = { nyiso: "New York", spp: "SPP", caiso: "California", ercot: "Texas" };

  /* ------------------------------------------------------------------ one interval, line by line */
  const NAMED = 7;                    // lines with a bar of their own, the rest are added up
  function method(data) {
    const all = data.record.rows, top = all.slice(0, NAMED), rest = all.slice(NAMED);
    const rows = [{ label: "What Long Island was charged for congestion", from: 0, to: data.record.actual, color: C.ink, total: true }];
    let sum = 0;
    top.forEach((d) => { rows.push({ d, label: cap(d.plain || d.label), from: sum, to: sum + d.dollars, color: d.dollars < 0 ? C.orange : C.blue }); sum += d.dollars; });
    const left = d3.sum(rest, (d) => d.dollars);
    rows.push({ label: `${rest.length} other lines`, from: sum, to: sum + left, color: left < 0 ? C.orange : C.blue, others: true });
    rows.push({ label: "What the lines add up to", from: 0, to: data.record.predicted, color: C.gray, total: true });
    PPF.legend("#k-method", [{ name: "Charged", color: C.ink }, { name: "Added to the price", color: C.blue }, { name: "Took off the price", color: C.orange }, { name: "Sum of the lines", color: C.gray }]);
    responsive(() => {
      const row = 43, bar = 14, narrow = document.querySelector("#c-method").clientWidth < 560;
      const f = frame("#c-method", { height: rows.length * row + 34, margin: { top: 4, right: narrow ? 62 : 110, bottom: 30, left: 4 }, label: "Dollars each line added to Long Island's congestion charge, adding up to the charge the fit predicts" });
      const x = d3.scaleLinear().domain([0, 5600]).range([0, f.w]);
      const ticks = x.ticks(narrow ? 3 : 6), edge = f.w + f.m.right - 2;
      f.g.append("g").attr("class", "grid").selectAll("line").data(ticks).join("line").attr("x1", (d) => x(d) + 0.5).attr("x2", (d) => x(d) + 0.5).attr("y1", 0).attr("y2", f.h);
      const axis = PPF.axisBottom(f.g, x, f.h, { values: ticks, format: fmt.usd });
      axis.select(".tick:first-of-type text").attr("text-anchor", "start");
      const g = f.g.selectAll("g.row").data(rows).join("g").attr("class", "row").attr("transform", (d, i) => `translate(0,${i * row})`);
      g.append("text").attr("class", "label-strong").attr("y", 13).style("font-weight", (d) => (d.total ? 700 : 400)).text((d) => d.label)
        .each(function (d) {
          if (!d.d || !d.d.plain || narrow) return;
          d3.select(this).append("tspan").attr("dx", 8).style("fill", C.ink2).text(d.d.label);
        });
      f.g.append("text").attr("x", edge).attr("y", 13).attr("text-anchor", "end").style("font-weight", 600).text(narrow ? "Limit cost" : "Cost of the limit");
      g.filter((d) => d.d).append("text").attr("x", edge).attr("y", 19 + bar / 2).attr("dy", "0.35em").attr("text-anchor", "end").text((d) => fmt.usd(d.d.cost));
      g.append("rect").attr("x", (d) => x(Math.min(d.from, d.to))).attr("y", 19).attr("width", (d) => Math.max(2, Math.abs(x(d.to) - x(d.from)))).attr("height", bar).attr("rx", 3).attr("fill", (d) => d.color);
      g.filter((d, i) => i > 0 && i < rows.length - 1).append("line").attr("x1", (d) => x(d.to)).attr("x2", (d) => x(d.to)).attr("y1", 19 + bar).attr("y2", row + 19).attr("stroke", C.axis);
      g.append("text").attr("y", 19 + bar / 2).attr("dy", "0.35em").text((d) => fmt.usd(d.to - d.from))
        .each(function (d) {
          const right = x(Math.max(d.from, d.to)) + 6, fits = right + this.getComputedTextLength() <= (d.d ? f.w : edge);
          d3.select(this).attr("x", fits ? right : x(Math.min(d.from, d.to)) - 6).attr("text-anchor", fits ? "start" : "end");
        });
      g.append("rect").attr("width", edge).attr("height", row).attr("fill", "transparent");
      hover(g, (d) => (d.d ? `<b>${cap(d.d.plain || d.d.label)}</b><br>${d.d.plain ? d.d.label + "<br>" : ""}Limit cost: ${fmt.usd2(d.d.cost)}<br>On Long Island: ${fmt.usd2(d.d.dollars)}<br>Range: ${fmt.usd(d.d.low)} to ${fmt.usd(d.d.high)}`
        : `<b>${d.label}</b><br>${fmt.usd2(d.to - d.from)}`));
    });
  }

  /* ------------------------------------------------------------------ the fit at each location */
  const FITS = [["main", "Days on both sides", C.blue], ["forward", "Only the days before", C.orange]];
  function fits(data) {
    const state = { market: "nyiso", span: "2022 on" };
    const pick = document.querySelector("#fit-span");
    const floor = -0.5;               // two shares in one early year sit far below zero and are marked at the edge
    pick.innerHTML = data.nyiso.spans.map((s) => `<option value="${s}">${s === "2022 on" ? "2022 to 2026" : s}</option>`).join("");
    PPF.legend("#k-fit", FITS.map(([, name, color]) => ({ name, color, kind: "dot" })));
    function draw() {
      const S = data[state.market], rows = S.zones.map((z, i) => ({ z, main: S.main[state.span][i], forward: S.forward[state.span][i] }));
      const row = 27, narrow = document.querySelector("#c-fit").clientWidth < 480;
      const f = frame("#c-fit", { height: rows.length * row + 40, margin: { top: 4, right: 16, bottom: 36, left: narrow ? 104 : 124 }, label: "Share of congestion dollars accounted for at each location, with both ways of picking the days" });
      const least = Math.min(0, Math.max(floor, d3.min(rows, (d) => Math.min(d.main[1], d.forward[1]))));
      const x = d3.scaleLinear().domain([least, 1]).range([0, f.w]).clamp(true);
      const ticks = x.ticks(narrow ? 4 : 6);
      f.g.append("g").attr("class", "grid").selectAll("line").data(ticks).join("line").attr("x1", (d) => x(d) + 0.5).attr("x2", (d) => x(d) + 0.5).attr("y1", 0).attr("y2", f.h);
      PPF.axisBottom(f.g, x, f.h, { values: ticks, format: d3.format(".0%") });
      const g = f.g.selectAll("g.row").data(rows).join("g").attr("class", "row").attr("transform", (d, i) => `translate(0,${i * row + row / 2})`);
      g.append("text").attr("class", "label-strong").attr("x", -10).attr("dy", "0.35em").attr("text-anchor", "end").style("font-weight", (d) => (d.z.key === "all" ? 700 : 400)).text((d) => d.z.label);
      g.append("line").attr("x1", (d) => x(d.main[1])).attr("x2", (d) => x(d.forward[1])).attr("stroke", C.gray).attr("stroke-width", 2);
      FITS.forEach(([key, , color]) => g.append("circle").attr("cx", (d) => x(d[key][1])).attr("r", 5).attr("fill", color).attr("stroke", "#fff").attr("stroke-width", 2));
      g.append("rect").attr("x", -f.m.left).attr("y", -row / 2).attr("width", f.width).attr("height", row).attr("fill", "transparent");
      hover(g, (d) => `<b>${d.z.label}</b><br>` + FITS.map(([key, name]) => `${name}: ${fmt.pct(d[key][1])} (R-squared ${d3.format(".2f")(d[key][0])})`).join("<br>"));
      document.querySelector("#fit-title").textContent = `Share of congestion dollars the line costs account for, ${NAMES[state.market]}, ${pick.selectedOptions[0].textContent}`;
    }
    document.querySelectorAll("[data-fit]").forEach((b) => b.addEventListener("click", () => {
      state.market = b.dataset.fit;
      document.querySelectorAll("[data-fit]").forEach((o) => o.setAttribute("aria-pressed", String(o === b)));
      draw();
    }));
    pick.addEventListener("change", () => { state.span = pick.value; draw(); });
    responsive(draw);
  }

  /* ------------------------------------------------------------------ the list */
  const controls = document.querySelector("#event-controls");
  const lists = Array.from(document.querySelectorAll(".event-list"));
  const kind = document.querySelector("#f-kind"), sure = document.querySelector("#f-sure"), text = document.querySelector("#f-text");
  const held = lists.flatMap((list) => Array.from(list.querySelectorAll("li[data-rank]")).map((li) => ({ li, market: list.dataset.list, words: li.textContent.toLowerCase().replace(/\s+/g, " ") })));
  let market = "nyiso";
  function filter() {
    const asked = text.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
    let shown = 0;
    held.forEach((h) => {
      const on = h.market === market && (!kind.value || h.li.dataset.kind === kind.value) && (!sure.value || h.li.dataset.sure === sure.value) && asked.every((w) => h.words.includes(w));
      h.li.hidden = !on;
      shown += on;
    });
    lists.forEach((list) => { list.hidden = list.dataset.list !== market || !shown; });
    document.querySelector("#event-none").hidden = shown > 0;
    document.querySelector("#event-count").textContent = `Showing ${shown} of ${held.filter((h) => h.market === market).length} events in ${NAMES[market]}, the largest first.`;
  }
  function show(name) {
    market = name;
    controls.querySelectorAll("[data-market]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.market === name)));
    filter();
  }
  function openLinked() {               // a link to one event, from another page or from the table of the monitors
    const box = /^#(nyiso|spp|caiso|ercot)-e\d\d$/.test(location.hash) && document.querySelector(location.hash);
    if (!box) return;
    kind.value = sure.value = text.value = "";
    show(location.hash.slice(1).split("-")[0]);
    box.open = true;
    box.scrollIntoView({ block: "start" });
  }
  controls.hidden = false;
  document.body.classList.add("filtered");
  controls.querySelectorAll("[data-market]").forEach((b) => b.addEventListener("click", () => show(b.dataset.market)));
  [kind, sure].forEach((el) => el.addEventListener("change", filter));
  text.addEventListener("input", filter);
  window.addEventListener("hashchange", openLinked);
  filter();

  Promise.all([PPF.json("data/causes/longisland.json").then(method), PPF.json("data/causes/scores.json").then(fits)])
    .then(openLinked)                   // after the charts, so nothing above the event moves once it is in view
    .catch((err) => { document.querySelector("#c-method").textContent = "The chart data did not load. Reload the page to try again."; console.error(err); });
})();
