"use strict";

const $ = (id) => document.getElementById(id);
const levels = { P0: "#ff574d", P1: "#ff923e", P2: "#ffca65" };
const colors = {
  "GPT-6.3 Astra": "#ff8a34",
  "GPT-6.2 Astra": "#ffc15c",
  "GPT-6.2 Sol": "#f45931",
  "Claude Fable 5.2": "#c63c4d",
  "Claude Opus 5.5": "#9f7899",
  Other: "#81869a",
  Unknown: "#96959c",
  ...levels,
};
const format = new Intl.NumberFormat("en-US", { maximumFractionDigits: 1 });
const dateLabel = (day, year = false) =>
  new Date(day).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: year ? "numeric" : undefined,
    timeZone: "UTC",
  });
const dayMs = 86400000;
const stamp = (time) => new Date(time).toISOString().slice(0, 10);
let records = [],
  mode = "daily",
  filter = null,
  highlight = null,
  graph,
  selected = -1;

function svg(tag, attributes = {}, parent = $("plot")) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  parent.append(node);
  return node;
}

for (const [index, level] of Object.keys(levels).entries()) {
  const button = document.createElement("button");
  button.style.setProperty("--color", colors[level]);
  button.title = "Show only " + level + " · select again to reset";
  button.innerHTML = '<span><svg viewBox="0 0 16 16"></svg>' + level + "</span><strong>—</strong>";
  for (let i = 0; i < 3; i++) {
    svg(
      "rect",
      {
        x: i * 5 + 1,
        y: 10 - i * 4,
        width: 3.5,
        height: 5 + i * 4,
        rx: 0.7,
        opacity: i < 3 - index ? 1 : 0.22,
      },
      button.querySelector("svg"),
    );
  }
  button.onclick = () => {
    filter = filter === level ? null : level;
    update();
  };
  $("severity").append(button);
}

const definitions = {
  all: "P0–P2 findings, counted once on their first day. Declined and disputed findings are excluded. Models share credit equally.",
  fixed: "Findings recorded as fixed or narrowed with approval.",
  convergence:
    "New P0 or P1 findings on lines added or changed since the previous review. A match flags a possible problem in a fix. It does not establish cause. Missing or rebased comparisons are excluded.",
  repeat:
    "New findings in a file that already had new findings in two earlier rounds of the same PR. Use these to look for repeated edge cases. Different bugs can share a file.",
  late: "Findings first reported in round 3 or later. Carryovers are counted only on their first appearance.",
  reject:
    "Findings marked declined or disputed. Older reviews may omit rejections. Unrated findings count toward the total only.",
  solo: "Findings credited to exactly one known model.",
  shared: "Findings credited to at least two models. Each model gets an equal share.",
};
const original = "Original",
  reviewed = "Reviewed";
Object.assign(colors, { Unrated: "#aaa8b0", Original: "#c3bdba", Reviewed: "#ff8736" });
let prs = [],
  growth = false,
  pinned = -1;
const signed = (n) => (n > 0 ? "+" : "") + format.format(n);
const median = (numbers) => {
  const sorted = numbers.slice().sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length ? (sorted[mid] + sorted[Math.floor((sorted.length - 1) / 2)]) / 2 : 0;
};
function calendar() {
  const end = Date.parse(stamp(Date.now()));
  const range = Number($("range").value);
  const first = prs.reduce(
    (min, p) => Math.min(min, Date.parse(p.rounds[0]?.[1]) || end),
    Date.parse(records[0]?.[0]) || end,
  );
  const start = range ? end - (range - 1) * dayMs : Math.min(first, end - dayMs);
  const days = [];
  for (let t = start; t <= end; t += dayMs) days.push({ day: stamp(t), total: 0, values: {}, rows: [] });
  return days;
}

function series() {
  const days = calendar(),
    index = new Map(days.map((p) => [p.day, p]));
  const counts = { P0: 0, P1: 0, P2: 0 };
  const totals = {};
  const metric = $("metric").value;
  for (const row of records) {
    const [day, severity, status, models, , round, inFix, , , repeat] = row;
    const point = index.get(day);
    const rejected = ["declined", "disagree"].includes(status);
    if (
      !point ||
      rejected !== (metric === "reject") ||
      (metric === "fixed" && !["fixed", "narrowed"].includes(status)) ||
      (metric === "late" && !(round >= 3)) ||
      (metric === "convergence" && (!inFix || !["P0", "P1"].includes(severity))) ||
      (metric === "repeat" && !repeat) ||
      (metric === "solo" && (models.length !== 1 || models[0] === "Unknown")) ||
      (metric === "shared" && models.length < 2)
    )
      continue;
    if (severity) counts[severity]++;
    if (filter && filter !== severity) continue;
    const groups = $("group").value === "model" ? models : [severity || "Unrated"];
    point.total++;
    point.rows.push(row);
    for (const name of groups) {
      point.values[name] = (point.values[name] || 0) + 1 / groups.length;
      totals[name] = (totals[name] || 0) + 1 / groups.length;
    }
  }
  const names = Object.keys(colors).filter((name) => totals[name]);
  const sum = days.reduce((s, day) => s + day.total, 0);
  const running = {};
  let runningTotal = 0;
  for (const point of days) {
    runningTotal += point.total;
    for (const name of names) {
      const n = point.values[name] || 0;
      running[name] = (running[name] || 0) + n;
      point.values[name] =
        mode === "cumulative" ? running[name] : mode === "share" ? (100 * n) / (point.total || 1) : n;
    }
    if (mode === "cumulative") point.total = runningTotal;
  }
  return { names, days, counts, totals, sum, hasData: !!sum };
}

function growthSeries() {
  const byRound = mode === "round",
    dates = calendar();
  const groups = new Map(dates.map((p) => [p.day, p]));
  const rounds = new Map(),
    models = new Map(),
    cohort = [];
  const reviewer = $("reviewer").value;
  prs.forEach(({ rounds: history }, key) => {
    const first = history[0],
      last = history.at(-1);
    if (!first || first[0] !== 1 || first[5] == null || !groups.has(first[1])) return;
    const originalSize = first[5];
    const compared = [];
    for (let i = 1; i < history.length; i++) {
      const prev = history[i - 1],
        next = history[i];
      if (next[0] !== prev[0] + 1 || prev[5] == null || next[5] == null || !next[4]) continue;
      const delta = next[5] - prev[5];
      for (const model of prev[3]) {
        if (!models.has(model)) models.set(model, []);
        models.get(model).push(delta);
      }
      if (reviewer && !prev[3].includes(reviewer)) continue;
      const n = prev[0];
      if (!rounds.has(n)) rounds.set(n, { day: "R" + n, rows: [], values: {} });
      const change = { key, from: originalSize, to: next[5], round: n, delta };
      rounds.get(n).rows.push(change);
      compared.push(change);
    }
    if (last[5] == null || !compared.length) return;
    const row = { key, from: originalSize, to: last[5], delta: last[5] - originalSize };
    groups.get(first[1]).rows.push(row);
    cohort.push(row);
  });
  const days = byRound ? [...rounds.values()].sort((a, b) => a.rows[0].round - b.rows[0].round) : dates;
  const totals = { Original: 0, Reviewed: 0 };
  let running = 0;
  for (const point of days) {
    for (const [name, key] of [
      [original, "from"],
      [reviewed, "to"],
    ]) {
      const n = point.rows.reduce((sum, r) => sum + r[key], 0);
      totals[name] += n;
      point.values[name] = byRound ? n / point.rows.length : mode === "cumulative" ? totals[name] : n;
    }
    point.total = point.values.Reviewed - point.values.Original;
    running += point.rows.length;
    point.count = mode === "cumulative" ? running : point.rows.length;
  }
  if (!days.length) days.push({ day: "R1", rows: [], total: 0, values: { Original: 0, Reviewed: 0 } });
  const from = cohort.reduce((sum, r) => sum + r.from, 0);
  const to = cohort.reduce((sum, r) => sum + r.to, 0);
  return {
    days,
    names: [original, reviewed],
    models,
    sum: to - from,
    from,
    to,
    count: cohort.length,
    hasData: !!cohort.length || (byRound && !!rounds.size),
  };
}

function growthSummary() {
  const { from, to, sum, count, models } = graph;
  $("total").value = from ? signed((100 * sum) / from) + "%" : "—";
  $("sizes").replaceChildren();
  for (const [label, n] of [
    ["Original", from],
    ["Reviewed", to],
    ["PRs", count],
  ]) {
    const div = document.createElement("div");
    div.innerHTML = "<span>" + label + "</span><strong>" + format.format(n) + "</strong>";
    $("sizes").append(div);
  }
  $("legend").innerHTML = '<span class="solid">Original</span><span class="dotted">Reviewed</span>';
  $("reviewers").replaceChildren();
  for (const [name, values] of [...models].sort((a, b) => b[1].length - a[1].length)) {
    const b = document.createElement("button");
    b.style.setProperty("--color", colors[name]);
    b.innerHTML =
      "<span><i></i> " +
      name +
      "</span><span>" +
      values.length +
      " rounds</span><strong>" +
      signed(median(values)) +
      " median LOC</strong>";
    b.setAttribute("aria-pressed", $("reviewer").value === name);
    b.onclick = () => {
      $("reviewer").value = $("reviewer").value === name ? "" : name;
      $("reviewer").onchange();
      $("graph").scrollIntoView({ block: "center" });
    };
    $("reviewers").append(b);
  }
}

function focusSeries(name) {
  for (const area of $("plot").querySelectorAll(".area")) {
    area.style.opacity = name && area.dataset.name !== name ? 0.19 : 1;
  }
}

function setLocation(day, pr) {
  const params = new URLSearchParams();
  if (growth) params.set("view", "growth");
  const ids = growth ? ["reviewer", "range"] : ["metric", "group", "range"];
  for (const id of ids) {
    const selected = $(id).value;
    if (selected && !["0", "all", "model"].includes(selected)) params.set(id, selected);
  }
  if (!growth && filter) params.set("level", filter);
  if (mode !== "daily") params.set("mode", mode);
  if (day) params.set("point", day);
  if (pr?.repo) params.set("pr", pr.repo.split("/").at(-1) + "-" + pr.number);
  window.history.replaceState(null, "", params.size ? "?" + params : "/");
}

function restoreView() {
  const params = new URLSearchParams(location.search);
  const view = params.get("view") === "growth";
  for (const id of ["metric", "range", "group", "reviewer"]) {
    const el = $(id);
    if ([...el.options].some((o) => o.value === params.get(id))) el.value = params.get(id);
    el.parentNode.querySelector("span").textContent = el.selectedOptions[0].text;
  }
  if (Object.hasOwn(levels, params.get("level"))) filter = params.get("level");
  if (["daily", "cumulative", view ? "round" : "share"].includes(params.get("mode")))
    mode = params.get("mode");
  setView(view);
  const i = graph.days.findIndex((d) => d.day === params.get("point"));
  if (i >= 0 && graph.hasData) explore(i, params.get("pr"));
}

function update() {
  setLocation();
  pinned = -1;
  $("explorer").hidden = true;
  graph = growth ? growthSeries() : series();
  graph.today = stamp(Date.now());
  $("metricLabel").hidden = $("severity").hidden = $("group").parentNode.hidden = growth;
  $("growthLabel").hidden =
    $("sizes").hidden =
    $("comparison").hidden =
    $("reviewer").parentNode.hidden =
      !growth;
  $("definition").textContent = growth
    ? "Size counts added and deleted text lines in the PR diff. Daily groups PRs by first review date. Cumulative adds those groups. By round compares the same PRs’ original and average size at the next review. The reviewer table shows median size change after each model’s rounds. Models can review the same PR. Rebased or missing comparisons are skipped."
    : definitions[$("metric").value];
  $("graph").setAttribute(
    "aria-label",
    (growth ? "PR size" : $("metric").selectedOptions[0].text) + ". Use arrow keys and Enter to explore.",
  );
  for (const b of document.querySelectorAll("[data-mode]")) {
    b.hidden = b.dataset.mode === (growth ? "share" : "round");
    b.setAttribute("aria-pressed", b.dataset.mode === mode);
  }
  if (growth) growthSummary();
  else findingSummary();
  $("notice").hidden = graph.hasData;
  $("notice").textContent = growth ? "No comparable reviews" : "No matching findings";
  $("download").disabled = !graph.hasData;
  draw();
}

function findingSummary() {
  const { sum, counts, totals, names } = graph;
  $("total").value = format.format(sum);
  [...$("severity").children].forEach((button, i) => {
    const level = Object.keys(levels)[i];
    button.lastChild.textContent = format.format(counts[level]);
    button.setAttribute("aria-pressed", !filter || filter === level);
  });
  if (!names.includes(highlight)) highlight = null;
  $("legend").replaceChildren();
  for (const name of names) {
    const button = document.createElement("button");
    button.style.setProperty("--color", colors[name]);
    button.innerHTML = "<i></i><span></span><strong></strong>";
    button.children[1].textContent = name;
    button.lastChild.textContent = ((totals[name] / sum) * 100).toFixed(1) + "%";
    button.title =
      format.format(totals[name]) + ($("group").value === "model" ? " · Shared finds split equally" : "");
    button.setAttribute("aria-pressed", name === highlight);
    button.onpointerenter = () => focusSeries(name);
    button.onpointerleave = () => focusSeries(highlight);
    button.onclick = () => {
      highlight = name === highlight ? null : name;
      for (const b of $("legend").children)
        b.setAttribute("aria-pressed", b.children[1].textContent === highlight);
      focusSeries(highlight);
    };
    $("legend").append(button);
  }
}

// Smooth each individual band before stacking. Monotone control points
// prevent a thin band from crossing the one below it around a steep peak.
function controls(values) {
  const slope = values.map((v, i) => {
    const a = v - values[i - 1],
      b = values[i + 1] - v;
    return a * b > 0 ? (2 * a * b) / (a + b) : 0;
  });
  return values.flatMap((v, i) =>
    i === values.length - 1 ? [v] : [v, v + slope[i] / 3, values[i + 1] - slope[i + 1] / 3],
  );
}

function draw() {
  if (!graph) return;
  hide();
  const { names, days } = graph;
  const plot = $("plot"),
    w = plot.clientWidth,
    h = plot.clientHeight;
  plot.replaceChildren();
  const peak = days.reduce((n, p) => Math.max(n, ...(growth ? Object.values(p.values) : [p.total])), 1);
  const target = peak / (h < 330 ? 4 : 6);
  const unit = 10 ** Math.floor(Math.log10(target));
  const step =
    mode === "share"
      ? 25
      : Math.max(1, [1, 2, 2.5, 3, 4, 5, 6, 8, 10].find((m) => m * unit >= target) * unit);
  const max = mode === "share" ? 100 : Math.ceil(peak / step) * step;
  const left = w < 560 ? 43 : 59,
    right = w - (w < 560 ? 17 : 23),
    bottom = h - 38;
  const dx = (right - left) / Math.max(1, days.length - 1);
  const x = (i) => (days.length === 1 ? (right + left) / 2 : left + i * dx);
  const y = (n) => bottom - ((bottom - 12) * n) / max;
  Object.assign(graph, { x, y, dx, left, bottom });
  for (let n = 0; n <= max; n += step) {
    svg("line", {
      x1: left,
      x2: right,
      y1: y(n),
      y2: y(n),
      stroke: n ? "#ffffff21" : "#ffffff38",
      "stroke-dasharray": n ? "3 5" : "none",
    });
    svg("text", { x: left - 14, y: y(n) + 4, "text-anchor": "end" }).textContent =
      (n >= 1000 ? +(n / 1000).toFixed(2) + "k" : n) + (mode === "share" ? "%" : "");
  }
  const ticks = Math.min(days.length - 1, Math.max(2, Math.floor((right - left) / (w < 560 ? 65 : 100))));
  for (let i = 0; i <= ticks; i++) {
    const j = Math.round((i * (days.length - 1)) / (ticks || 1));
    svg("text", { x: x(j), y: h - 5, "text-anchor": "middle" }).textContent =
      mode === "round" ? days[j].day : dateLabel(days[j].day);
  }
  const defs = svg("defs");
  const path = (points, reverse = false) => {
    const list = reverse ? [...points].reverse() : points;
    return list
      .map((n, i) => {
        const j = (reverse ? list.length - 1 - i : i) / 3;
        return (
          (i === 0 ? (reverse ? "L" : "M") : i % 3 === 1 ? "C" : " ") +
          x(j).toFixed(2) +
          " " +
          y(n).toFixed(2)
        );
      })
      .join("");
  };
  if (growth && graph.hasData) {
    const before = controls(days.map((d) => d.values.Original));
    const after = controls(days.map((d) => d.values.Reviewed));
    svg("path", { d: path(after) + path(before, true) + "Z", fill: "#ff86284d" });
    for (const [name, curve] of [
      [original, before],
      [reviewed, after],
    ]) {
      svg("path", {
        d: path(curve),
        stroke: colors[name],
        fill: "none",
        "stroke-width": 2.6,
        "stroke-dasharray": name === reviewed ? "4 6" : "none",
        "stroke-linecap": "round",
      });
      if (days.length === 1) svg("circle", { cx: x(0), cy: y(curve[0]), r: 4, fill: colors[name] });
    }
  } else if (!growth) {
    let stack = Array(days.length * 3 - 2).fill(0);
    names
      .slice()
      .reverse()
      .forEach((name, i) => {
        const color = colors[name],
          id = "band-" + i;
        const gradient = svg(
          "linearGradient",
          { id, gradientUnits: "userSpaceOnUse", x1: 0, x2: 0, y1: 0, y2: bottom },
          defs,
        );
        for (const [offset, opacity] of [
          [0, 0.76],
          [0.65, 0.44],
          [1, 0.16],
        ]) {
          svg("stop", { offset, "stop-color": color, "stop-opacity": opacity }, gradient);
        }
        const values = controls(days.map((d) => d.values[name]));
        const next = stack.map((n, j) => n + values[j]);
        const area = svg("g", { class: "area", "data-name": name });
        svg("path", { d: path(next) + path(stack, true) + "Z", fill: "url(#" + id + ")" }, area);
        if (i < names.length - 1) {
          svg(
            "path",
            { d: path(next), stroke: color, "stroke-width": 1.35, "stroke-opacity": 0.83, fill: "none" },
            area,
          );
        }
        stack = next;
      });
    if (names.length) {
      for (const [width, opacity] of [
        [9, 0.055],
        [5, 0.12],
        [2.8, 1],
      ]) {
        svg("path", {
          d: path(stack),
          stroke: "#ff8b37",
          "stroke-width": width,
          opacity,
          fill: "none",
          "stroke-linecap": "round",
        });
      }
    }
    focusSeries(highlight);
  }
  graph.cursor = svg("g", { visibility: "hidden" });
  svg("line", { y1: 10, y2: bottom, stroke: "#ffffff70", "stroke-dasharray": "4 4" }, graph.cursor);
  svg("circle", { r: 5, fill: "#ff8935", stroke: "#fff0ce", "stroke-width": 2 }, graph.cursor);
}

function inspect(i) {
  if (!graph?.hasData) return;
  const { days, cursor, x, y, names } = graph;
  selected = Math.min(days.length - 1, Math.max(0, i));
  const point = days[selected],
    tip = $("tooltip"),
    pos = x(selected);
  cursor.setAttribute("visibility", "visible");
  cursor.setAttribute("transform", "translate(" + pos + " 0)");
  cursor.lastChild.setAttribute(
    "cy",
    y(growth ? point.values.Reviewed : mode === "share" && point.total ? 100 : point.total),
  );
  tip.replaceChildren();
  function row(label, value, color) {
    const line = document.createElement("div");
    if (color) line.append(document.createElement("i"));
    line.style.setProperty("--color", color);
    line.append(label);
    const b = document.createElement("b");
    b.textContent = value;
    line.append(b);
    tip.append(line);
  }
  const heading = mode === "round" ? "After round " + point.day.slice(1) : dateLabel(point.day, true);
  row(heading, growth ? signed(point.total) + " LOC" : format.format(point.total));
  if (growth) row(mode === "round" ? "PRs · mean size" : "PRs", format.format(point.count));
  for (const name of names)
    row(name, format.format(point.values[name]) + (mode === "share" ? "%" : ""), colors[name]);
  tip.hidden = false;
  tip.style.top = "6px";
  tip.style.left =
    Math.max(
      0,
      Math.min(
        $("graph").clientWidth - tip.offsetWidth,
        pos + tip.offsetWidth + 16 < $("graph").clientWidth ? pos + 16 : pos - tip.offsetWidth - 16,
      ),
    ) + "px";
}

function hide() {
  selected = -1;
  if (pinned >= 0 && graph?.cursor) {
    inspect(pinned);
    selected = pinned;
  } else graph?.cursor?.setAttribute("visibility", "hidden");
  $("tooltip").hidden = true;
}

function pointAt(e) {
  if (graph)
    inspect(Math.round((e.clientX - $("plot").getBoundingClientRect().left - graph.left) / graph.dx));
}
$("graph").onpointermove = pointAt;
$("graph").onpointerdown = pointAt;
$("graph").onpointerleave = (e) => {
  if (e.pointerType !== "touch") hide();
};
$("graph").onblur = hide;
$("graph").onkeydown = (e) => {
  if (!graph) return;
  if (e.key === "Escape") {
    pinned = -1;
    hide();
  }
  if (e.key === "Enter") explore(selected < 0 ? graph.days.length - 1 : selected);
  if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) {
    e.preventDefault();
    if (e.key === "Home" || e.key === "End") inspect(e.key === "Home" ? 0 : graph.days.length - 1);
    else inspect(selected < 0 ? graph.days.length - 1 : selected + (e.key === "ArrowLeft" ? -1 : 1));
  }
};
for (const control of document.querySelectorAll("select")) {
  control.onchange = () => {
    if (control.id === "metric") filter = null;
    control.parentNode.querySelector("span").textContent = control.selectedOptions[0].text;
    update();
  };
}
for (const button of document.querySelectorAll("[data-mode]")) {
  button.onclick = () => {
    mode = button.dataset.mode;
    for (const b of button.parentNode.children) b.setAttribute("aria-pressed", b === button);
    update();
  };
}
$("download").onclick = () => {
  const { days, names } = graph;
  const csv = [
    [
      mode === "round" ? "After round" : "Date (UTC)",
      growth ? "Growth (LOC)" : "Total",
      ...names.map((n) => n + (mode === "share" ? " (%)" : "")),
    ],
    ...days.map((p) => [p.day, p.total, ...names.map((n) => +p.values[n].toFixed(4))]),
  ];
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob([csv.map((row) => row.join(",")).join("\r\n")], { type: "text/csv" }),
  );
  a.download =
    [
      "crossfire",
      growth ? "growth" : $("metric").value,
      growth ? $("reviewer").value : filter,
      mode,
      days.at(-1).day,
    ]
      .filter(Boolean)
      .join("-") + ".csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
};
function element(parent, name, text, className) {
  const node = document.createElement(name);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  parent.append(node);
  return node;
}

function link(parent, url, text) {
  const a = element(parent, "a", text);
  a.href = url;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  return a;
}

function expandPR(parent, key, rows, change) {
  const pr = prs[key];
  const details = element(parent, "details");
  const summary = element(details, "summary");
  const url = pr.repo && "https://github.com/" + pr.repo + "/pull/" + pr.number;
  const title = element(summary, "span", null, "prName");
  element(title, "b", url ? pr.repo.split("/").at(-1) + " #" + pr.number : "Private review " + (key + 1));
  if (pr.title) element(title, "span", pr.title);
  const numbers = element(summary, "span", null, "numbers");
  if (change) element(numbers, "b", signed(change.delta) + " LOC");
  for (const level of Object.keys(levels)) {
    const label = element(numbers, "span");
    element(label, "small", level).style.color = levels[level];
    label.append(" " + rows.filter((r) => r[1] === level).length);
  }
  if (rows.some((r) => !r[1])) element(numbers, "span", "+" + rows.filter((r) => !r[1]).length + " unrated");
  element(numbers, "span", pr.rounds.length + (pr.rounds.length === 1 ? " round" : " rounds"));
  details.ontoggle = () => {
    if (!details.isConnected || pinned < 0) return;
    if (details.open) setLocation(graph.days[pinned].day, pr);
    else if (!$("list").querySelector("details[open]")) setLocation(graph.days[pinned].day);
    if (!details.open || details.childElementCount > 1) return;
    const content = element(details, "div", null, "review");
    if (url) link(content, url, "Open pull request ↗");
    const all = records.filter((row) => row[4] === key);
    if (all.length > rows.length) {
      const toggle = element(content, "button", "All findings (" + all.length + ")", "context");
      toggle.onclick = () => {
        content.classList.toggle("expanded");
        toggle.textContent = content.classList.contains("expanded")
          ? "Matching only"
          : "All findings (" + all.length + ")";
      };
    }
    const history = [...pr.rounds];
    if (all.some((r) => !r[5] || !history.some((h) => h[0] === r[5]))) history.push([null, null, null, []]);
    for (const [n, day, score, models, delta, size] of history) {
      const section = element(content, "section");
      const heading = element(section, "div", null, "round");
      element(heading, "b", n ? "Round " + n : "Other findings");
      if (day) element(heading, "span", dateLabel(day));
      if (score != null) element(heading, "span", score + "/5");
      if (models.length) element(heading, "span", models.join(" · "));
      if (size != null) element(heading, "span", format.format(size) + " LOC", "size");
      if (delta) element(heading, "span", "+" + format.format(delta[0]) + " −" + format.format(delta[1]));
      const items = all.filter((r) => (n ? r[5] === n : !pr.rounds.some((h) => h[0] === r[5])));
      for (const row of items) {
        const [, severity, status, finders, , , inFix, claim, anchor, repeated] = row;
        const finding = element(section, "div", null, rows.includes(row) ? "finding" : "finding extra");
        element(finding, "b", severity || "—").style.color = levels[severity] || "#aaa";
        const label = element(finding, "div");
        if (url && claim && anchor) link(label, url + "#" + anchor, claim + " ↗");
        else if (claim) element(label, "span", claim);
        element(
          label,
          "small",
          [finders.join(" + "), inFix && "Changed line", repeated && "Repeat file"]
            .filter(Boolean)
            .join(" · "),
        );
        element(finding, "span", status);
      }
    }
  };
  return details;
}

function explore(i, target) {
  if (!graph?.hasData || i < 0) return;
  pinned = i;
  hide();
  const point = graph.days[i],
    group = new Map();
  setLocation(point.day);
  const points = mode === "cumulative" ? graph.days.slice(0, i + 1) : [point];
  for (const item of points) {
    for (const row of item.rows) {
      const key = growth ? row.key : row[4];
      if (!group.has(key)) group.set(key, { rows: [], change: growth ? row : null });
      if (!growth) group.get(key).rows.push(row);
    }
  }
  if (growth) {
    for (const row of records) group.get(row[4])?.rows.push(row);
  }
  $("selection").textContent =
    (mode === "round"
      ? "After round " + point.day.slice(1)
      : (mode === "cumulative" ? "Through " : "") + dateLabel(point.day, true)) +
    " · " +
    group.size +
    (group.size === 1 ? " review" : " reviews");
  const list = $("list");
  list.replaceChildren();
  const ordered = [...group].sort(([, a], [, b]) =>
    growth ? b.change.delta - a.change.delta : b.rows.length - a.rows.length,
  );
  let active;
  for (const [key, { rows, change }] of ordered) {
    const d = expandPR(list, key, rows, change);
    const pr = prs[key];
    if (pr.repo && target === pr.repo.split("/").at(-1) + "-" + pr.number) active = d;
  }
  if (!ordered.length) element(list, "p", "No matching reviews");
  if (ordered.length === 1) list.firstChild.open = true;
  $("explorer").hidden = false;
  if (active) active.open = true;
  (active || $("explorer")).scrollIntoView({ block: "start" });
}

$("graph").onclick = (e) => {
  pointAt(e);
  explore(selected);
};
$("close").onclick = () => {
  pinned = -1;
  hide();
  $("explorer").hidden = true;
  setLocation();
  $("graph").focus();
};

function setView(next) {
  growth = next;
  if (mode === (growth ? "share" : "round")) mode = "daily";
  $("findings").setAttribute("aria-pressed", !growth);
  $("growth").setAttribute("aria-pressed", growth);
  $("range").parentNode.title = growth ? "Date of first review" : "Date first found";
  update();
}
$("growth").onclick = () => setView(true);
$("findings").onclick = () => setView(false);

new ResizeObserver(draw).observe($("graph"));
async function refresh() {
  try {
    const response = await fetch("/data/daily.json", { cache: "no-cache" });
    if (!response.ok) throw Error(response.status);
    const data = await response.json();
    const unchanged =
      graph &&
      JSON.stringify(data) === JSON.stringify({ prs, findings: records }) &&
      graph.today === stamp(Date.now());
    if (unchanged) return;
    prs = data.prs;
    records = data.findings;
    const reviewers = new Set(prs.flatMap((p) => p.rounds.flatMap((r) => r[3])));
    const reviewer = $("reviewer").value;
    $("reviewer").length = 1;
    for (const name of reviewers) $("reviewer").add(new Option(name, name));
    if (reviewers.has(reviewer)) $("reviewer").value = reviewer;
    restoreView();
  } catch (error) {
    console.error(error);
    $("notice").hidden = false;
    $("notice").textContent = "Couldn’t load findings. Refresh to retry.";
  }
}
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) refresh();
});
refresh();
