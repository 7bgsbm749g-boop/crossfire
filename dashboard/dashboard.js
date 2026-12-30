"use strict";

const $ = (id) => document.getElementById(id);
const levels = { P0: "#ff574d", P1: "#ff923e", P2: "#ffca65" };
const colors = {
  "GPT-6.3 Astra": "#ff8a34",
  "GPT-6.2 Astra": "#ffc15c",
  "GPT-6.2 Sol": "#f45931",
  "Claude Fable 5.2": "#c63c4d",
  "Claude Opus 5.6": "#6f8fc9",
  "Claude Opus 5.5": "#9f7899",
  "Gemini Neon": "#4db8a4",
  Other: "#81869a",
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
  interval = "daily",
  mode = "total",
  filter = null,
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
  all: "P0–P2 findings, counted once on their first day (including real P2s tracked for follow-up). Declined and disputed findings are excluded. Models share credit equally.",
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
Object.assign(colors, { First: "#b6b5bd", Score: "#ff8a39", Unrated: "#aaa8b0", Original: "#c3bdba", Reviewed: "#ff8736" });
let scope = null,
  prs = [],
  growth = false,
  confidence = false,
  pinned = -1;
const signed = (n) => (n > 0 ? "+" : "") + format.format(n);
const median = (numbers) => {
  const sorted = numbers.slice().sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length ? (sorted[mid] + sorted[Math.floor((sorted.length - 1) / 2)]) / 2 : 0;
};
// A reviewer is a model plus the review method it followed: "Claude Opus 5.5" means no method,
// "Claude Opus 5.5 + opus-review" means that method. Rounds record each model's method in r[6].
const variants = new Map();
// Reviewers picked in the legend. None picked means all reviewers.
const picked = new Set();
const none = new Set();
function reviewerName(round, model) {
  if (model.includes(" + ")) return model;
  const method = round?.[6]?.[model];
  return method ? model + " + " + method : model;
}
const reviewerNames = (round) => round[3].map((m) => reviewerName(round, m));
function findingNames(row) {
  const round = prs[row[4]].rounds.find((r) => r[0] === row[5]);
  return row[3].map((m) => reviewerName(round, m));
}
function reviewedBy(round, set = picked) {
  return !set.size || reviewerNames(round).some((n) => set.has(n));
}
function foundBy(row, set = picked) {
  return !set.size || findingNames(row).some((n) => set.has(n));
}
function modelColor(name) {
  return colors[name] || variants.get(name)?.color || colors.Other;
}
// Draw a method variant in a lighter tint of its model's color.
function tint(hex) {
  return "#" + [1, 3, 5].map((i) => Math.round(parseInt(hex.slice(i, i + 2), 16) * 0.5 + 127.5)
    .toString(16).padStart(2, "0")).join("");
}
const reviewerOrder = () => [...variants.keys(), "Other"];

function matchesRepo(pr) {
  const repo = $("repo").value;
  return !repo || (pr.repo || "private") === repo;
}

function reviewName(key) {
  const pr = prs[key];
  return pr.repo ? pr.repo.split("/").at(-1) + " #" + pr.number : "Private review";
}

// Keep the original snapshot key for drill-down, even when dates or filters change.
function reviewPoints(points) {
  return [...points].sort((a, b) => a.day.localeCompare(b.day) ||
    (prs[a.key].order ?? a.key) - (prs[b.key].order ?? b.key) || a.key - b.key)
    .map((point, i) => ({ ...point, id: "V" + (i + 1), index: i + 1 }));
}

function comparisonPoints(rows) {
  return reviewPoints(rows.map((row) => ({
    key: row.key, day: row.day, rows: [row], values: {},
  })));
}

function calendar() {
  if (scope) {
    const dates = [...prs[scope.key].rounds.map((r) => r[1]), ...scope.records.map((r) => r[0])].sort();
    const days = [];
    for (let t = Date.parse(dates[0]); t <= Date.parse(dates.at(-1)); t += dayMs)
      days.push({ day: stamp(t), total: 0, values: {}, rows: [] });
    return days;
  }
  const end = Date.parse(stamp(Date.now()));
  const range = Number($("range").value);
  const first = prs.filter(matchesRepo).reduce(
    (min, p) => Math.min(min, Date.parse(p.rounds[0]?.[1]) || end),
    Date.parse(records.find((r) => matchesRepo(prs[r[4]]))?.[0]) || end,
  );
  const start = range ? end - (range - 1) * dayMs : Math.min(first, end - dayMs);
  const days = [];
  for (let t = start; t <= end; t += dayMs) days.push({ day: stamp(t), total: 0, values: {}, rows: [] });
  return days;
}

function series() {
  const byRound = interval === "round";
  const dates = calendar();
  const index = new Map(dates.map((p) => [p.day, p]));
  const rounds = new Map();
  const reviews = new Map();
  const choice = scope ? none : picked;
  // PRs in the date range, whichever reviewers are picked; reviews holds the picked ones.
  const inRange = new Set();
  if (interval === "review") {
    const fallback = new Map();
    for (const row of records) if (!fallback.has(row[4])) fallback.set(row[4], row[0]);
    prs.forEach((pr, key) => {
      const day = pr.rounds[0]?.[1] || fallback.get(key);
      if (!matchesRepo(pr) || !index.has(day)) return;
      inRange.add(key);
      if (pr.rounds.some((r) => reviewedBy(r, choice))) reviews.set(key, { key, day, total: 0, rows: [], values: {} });
    });
  }
  function roundPoint(n, key) {
    if (!rounds.has(n)) rounds.set(n, { day: "R" + n, total: 0, values: {}, rows: [], reviews: new Set() });
    const point = rounds.get(n);
    point.reviews.add(key);
    return point;
  }
  if (byRound) {
    prs.forEach((pr, key) => {
      if (!matchesRepo(pr) || (scope && key !== scope.key)) return;
      for (const r of pr.rounds) if (index.has(r[1]) && reviewedBy(r, choice)) roundPoint(r[0], key);
    });
  }
  const counts = { P0: 0, P1: 0, P2: 0 };
  const totals = {};
  const metric = $("metric").value;
  const everyone = {};
  for (const row of scope ? scope.records : records) {
    const [day, severity, status, models, , round, inFix, , , repeat] = row;
    const pr = prs[row[4]];
    if (!matchesRepo(pr) || (interval === "review" ? !inRange.has(row[4]) : !index.has(day))) continue;
    if (byRound && !pr.rounds.some(([n]) => n === round)) continue;
    const rejected = ["declined", "disagree"].includes(status);
    if (
      rejected !== (metric === "reject") ||
      (metric === "fixed" && !["fixed", "narrowed"].includes(status)) ||
      (metric === "late" && !(round >= 3)) ||
      (metric === "convergence" && (!inFix || !["P0", "P1"].includes(severity))) ||
      (metric === "repeat" && !repeat) ||
      (metric === "solo" && models.length !== 1) ||
      (metric === "shared" && models.length < 2)
    )
      continue;
    const finders = findingNames(row);
    const point = !foundBy(row, choice) ? null
      : interval === "review" ? reviews.get(row[4]) : byRound ? roundPoint(round, row[4]) : index.get(day);
    if (point && severity) counts[severity]++;
    if (filter && filter !== severity) continue;
    // Legend chips show every reviewer's share, whichever reviewers are picked.
    for (const name of finders) everyone[name] = (everyone[name] || 0) + 1 / finders.length;
    if (!point) continue;
    // A finding is split equally among its picked finders.
    const mine = choice.size ? finders.filter((n) => choice.has(n)) : finders;
    const groups = $("group").value === "severity" ? [severity || "Unrated"] : mine;
    point.total++;
    point.rows.push(row);
    for (const name of groups) {
      point.values[name] = (point.values[name] || 0) + 1 / groups.length;
      totals[name] = (totals[name] || 0) + 1 / groups.length;
    }
  }
  const days = interval === "review" ? reviewPoints(reviews.values())
    : byRound ? [...rounds.values()].sort((a, b) => a.day.slice(1) - b.day.slice(1)) : dates;
  if (!days.length) days.push({ day: byRound ? "R1" : stamp(Date.now()), total: 0, values: {}, rows: [] });
  const names = $("group").value !== "severity" ? reviewerOrder().filter((name) => totals[name])
    : scope && !filter ? [...Object.keys(levels), ...(totals.Unrated ? ["Unrated"] : [])]
    : [...Object.keys(levels), "Unrated"].filter((name) => totals[name]);
  const sum = days.reduce((s, day) => s + day.total, 0);
  const running = {};
  let runningTotal = 0;
  for (const point of days) {
    runningTotal += point.total;
    for (const name of names) {
      const n = point.values[name] || 0;
      running[name] = (running[name] || 0) + n;
      point.values[name] = mode === "cumulative" ? running[name] : n;
    }
    if (mode === "cumulative") point.total = runningTotal;
  }
  return { names, days, counts, totals, everyone, sum, hasData: !!sum || !!reviews.size || !!(scope && rounds.size) };
}

function growthSeries() {
  const byRound = interval === "round",
    dates = calendar();
  const groups = new Map(dates.map((p) => [p.day, p]));
  const rounds = new Map(),
    models = new Map(),
    cohort = [],
    everyone = {};
  const reviewer = picked.size > 0;
  prs.forEach((pr, key) => {
    if (!matchesRepo(pr)) return;
    const history = pr.rounds;
    const first = history[0];
    if (!first || !groups.has(first[1])) return;
    let connected = first[0] === 1 && first[5] != null;
    const originalSize = first[5];
    const compared = [];
    // Growth since the original size, credited to the models that reviewed the round before each change.
    const credit = {},
      overall = {};
    for (let i = 1; i < history.length; i++) {
      const prev = history[i - 1],
        next = history[i];
      if (next[0] !== prev[0] + 1 || prev[5] == null || next[5] == null || !next[4]) {
        connected = false;
        continue;
      }
      const delta = next[5] - prev[5];
      const names = reviewerNames(prev);
      for (const name of names) {
        if (!models.has(name)) models.set(name, []);
        models.get(name).push(delta);
      }
      // The legend shows every reviewer's share of the unfiltered comparison.
      if (connected) for (const name of names) overall[name] = (overall[name] || 0) + delta / names.length;
      if (reviewer ? !reviewedBy(prev) : !connected) continue;
      // With reviewers picked, each change is split among the picked reviewers of its round.
      const credited = reviewer ? names.filter((n) => picked.has(n)) : names;
      const step = {};
      for (const name of credited) step[name] = delta / credited.length;
      for (const name of credited) credit[name] = (credit[name] || 0) + step[name];
      const n = prev[0];
      if (!rounds.has(n)) rounds.set(n, { day: "R" + n, rows: [], values: {} });
      const from = reviewer ? prev[5] : originalSize;
      const change = { key, from, to: next[5], round: n, delta: next[5] - from, step: delta,
        credit: reviewer ? step : { ...credit } };
      rounds.get(n).rows.push(change);
      compared.push(change);
    }
    for (const [name, n] of Object.entries(overall)) everyone[name] = (everyone[name] || 0) + n;
    if (!compared.length) return;
    const from = reviewer ? compared.reduce((sum, r) => sum + r.from, 0) : originalSize;
    const to = reviewer ? compared.reduce((sum, r) => sum + r.to, 0) : compared.at(-1).to;
    const row = { key, day: first[1], from, to, delta: to - from, credit: { ...credit } };
    groups.get(first[1]).rows.push(row);
    cohort.push(row);
  });
  const days = interval === "review" ? comparisonPoints(cohort)
    : byRound ? [...rounds.values()].sort((a, b) => a.rows[0].round - b.rows[0].round) : dates;
  const totals = { Original: 0, Reviewed: 0 };
  const parts = {};
  let running = 0;
  for (const point of days) {
    point.parts = {};
    for (const row of point.rows) {
      for (const [name, n] of Object.entries(row.credit)) {
        point.parts[name] = (point.parts[name] || 0) + n;
        parts[name] = (parts[name] || 0) + n;
      }
    }
    for (const name of Object.keys(parts)) {
      point.parts[name] = byRound ? (point.parts[name] || 0) / point.rows.length
        : mode === "cumulative" ? parts[name] : point.parts[name] || 0;
    }
    for (const [name, key] of [
      [original, "from"],
      [reviewed, "to"],
    ]) {
      const n = point.rows.reduce((sum, r) => sum + r[key], 0);
      totals[name] += n;
      point.values[name] = byRound ? n / point.rows.length : mode === "cumulative" ? totals[name] : n;
    }
    point.total = point.values.Reviewed - point.values.Original;
    if (byRound) point.step = point.rows.reduce((sum, r) => sum + r.step, 0) / point.rows.length;
    running += point.rows.length;
    point.count = mode === "cumulative" ? running : point.rows.length;
  }
  if (!days.length) days.push({ day: "R1", rows: [], total: 0, parts: {}, values: { Original: 0, Reviewed: 0 } });
  const from = cohort.reduce((sum, r) => sum + r.from, 0);
  const to = cohort.reduce((sum, r) => sum + r.to, 0);
  return {
    days,
    names: [original, reviewed],
    parts: reviewerOrder().filter((name) => Object.hasOwn(parts, name) && days.some((d) => d.parts[name])),
    everyone,
    models,
    sum: to - from,
    from,
    to,
    count: cohort.length,
    hasData: !!cohort.length || (byRound && !!rounds.size),
  };
}

function byModelScores() {
  return confidence && !scope && $("group").value !== "combined";
}

const validScore = (score) => Number.isInteger(score) && score >= 1 && score <= 5;
const scoreText = (value) => value == null ? "—" : format.format(value) + "/5";

function confidenceSeries() {
  const dates = calendar();
  const groups = new Map(dates.map((point) => [point.day, point]));
  const rounds = new Map();
  const reviewer = !scope && picked.size > 0;
  const cohort = [],
    all = [];
  prs.forEach((pr, key) => {
    if (!matchesRepo(pr) || (scope && key !== scope.key)) return;
    const history = pr.rounds.filter((r) => validScore(r[2]));
    const first = history[0];
    if (!first || !groups.has(first[1])) return;
    const initial = first[2];
    const latest = { key, day: first[1], initial, score: history.at(-1)[2] };
    all.push(latest);
    if (reviewer && !pr.rounds.some((r) => reviewedBy(r))) return;
    cohort.push(latest);
    if (!scope) groups.get(first[1]).rows.push(latest);
    for (const [n, day, score] of history) {
      const row = { key, initial, score, round: n };
      if (!rounds.has(n)) rounds.set(n, { day: "R" + n, rows: [], values: {} });
      rounds.get(n).rows.push(row);
      // The last score recorded that day represents this PR at day end.
      if (scope) groups.get(day).rows = [row];
    }
  });
  const byRound = interval === "round";
  const days = interval === "review" ? comparisonPoints(cohort)
    : byRound ? [...rounds.values()].sort((a, b) => a.rows[0].round - b.rows[0].round) : dates;
  if (!days.length) days.push({ day: "R1", rows: [], values: {} });
  // By model: one score line per model, over the PRs that model reviewed.
  const reviewers = (key) => new Set(prs[key].rounds.flatMap(reviewerNames));
  const models = byModelScores() ? reviewerOrder().filter((m) =>
    (!reviewer || picked.has(m)) && cohort.some((r) => reviewers(r.key).has(m))) : [];
  let count = 0, start = 0, end = 0, lastRound, own = {};
  for (const point of days) {
    if (mode !== "cumulative" || (scope && point.rows.length)) {
      count = start = end = 0;
      lastRound = null;
      own = {};
    }
    for (const row of point.rows) {
      count++;
      start += row.initial;
      end += row.score;
      lastRound = row.round;
      if (models.length) {
        for (const m of reviewers(row.key)) {
          own[m] ??= { n: 0, sum: 0 };
          own[m].n++;
          own[m].sum += row.score;
        }
      }
    }
    if (scope) point.round = lastRound;
    point.count = count;
    point.values = { First: count ? start / count : null, Score: count ? end / count : null };
    point.counts = {};
    for (const m of models) {
      point.values[m] = own[m]?.n ? own[m].sum / own[m].n : null;
      point.counts[m] = own[m]?.n || 0;
    }
  }
  // Legend chips: each reviewer's mean latest score over every PR it reviewed in range.
  const everyone = {};
  for (const m of reviewerOrder()) {
    const mine = all.filter((r) => reviewers(r.key).has(m));
    if (mine.length) everyone[m] = { count: mine.length, score: mine.reduce((sum, r) => sum + r.score, 0) / mine.length };
  }
  return { days, names: models.length ? ["First", ...models] : ["First", "Score"], models, everyone, cohort, hasData: cohort.length > 0 };
}

function confidenceSummary() {
  const { cohort } = graph;
  const count = cohort.length;
  const mean = (field) => count ? cohort.reduce((sum, r) => sum + r[field], 0) / count : null;
  $("total").value = scoreText(mean("score"));
  const clean = cohort.filter((r) => r.score === 5).length;
  const stats = scope
    ? [["First", scoreText(mean("initial"))], ["Rounds", prs[scope.key].rounds.length]]
    : [["First", scoreText(mean("initial"))], ["At 5/5", count ? format.format(100 * clean / count) + "%" : "—"], ["PRs", count]];
  $("sizes").replaceChildren();
  for (const [label, value] of stats) {
    const div = element($("sizes"), "div");
    element(div, "span", label);
    element(div, "strong", value);
    if (label === "At 5/5") div.title = clean + " of " + count + " PRs";
  }
  $("legend").replaceChildren();
  element($("legend"), "span", "First score", "solid baseline");
  if (!graph.models.length) element($("legend"), "span", seriesLabel("Score"), "solid current");
  if (scope) return;
  for (const [m, { count: n, score }] of Object.entries(graph.everyone)) {
    legendButton(m, scoreText(score), "Mean latest score of " + n + (n === 1 ? " PR" : " PRs") + " this model reviewed");
  }
}

function scoreDefinition() {
  const scale = "5 = no unresolved in-scope findings (real P2s tracked in a follow-up issue, declined as a new mechanism, or documented as a known bound do not block 5/5). 4 = unhandled P2s only. 3 = one P1. 2 = multiple P1s. 1 = any P0.";
  if (scope) return "Each round uses its recorded score. Daily shows the last score of each day. Cumulative carries it forward. " + scale;
  return "Average latest score and share at 5/5 for PRs grouped by their first scored review date. Cumulative shows running averages, counting each PR once. By round compares only PRs that reached that round. The model filter includes PRs the model reviewed. By model draws one line per model over the PRs it reviewed, so a PR reviewed by several models counts in each line. " + scale;
}

function seriesLabel(name) {
  if (confidence && graph?.models?.includes(name)) return name;
  if (confidence) return name === "First" ? "First score" : interval === "round" ? "Round score" : "Latest score";
  return growth && name === original && picked.size ? "Before" : name;
}
function growthSummary() {
  const { from, to, sum, count, models } = graph;
  $("total").value = from ? signed((100 * sum) / from) + "%" : "—";
  $("sizes").replaceChildren();
  for (const [label, n] of [
    [seriesLabel(original), from],
    ["Reviewed", to],
    ["PRs", count],
  ]) {
    const div = document.createElement("div");
    div.innerHTML = "<span>" + label + "</span><strong>" + format.format(n) + "</strong>";
    $("sizes").append(div);
  }
  $("legend").innerHTML = '<span class="solid">' + seriesLabel(original) + '</span><span class="dotted">Reviewed</span>';
  for (const name of reviewerOrder().filter((n) => Object.hasOwn(graph.everyone, n))) {
    legendButton(name, signed(Math.round(graph.everyone[name])) + " LOC",
      "Net size change after rounds this model reviewed. Rounds with several reviewers split it equally.");
  }
  $("reviewers").replaceChildren();
  for (const [name, values] of [...models].sort((a, b) => b[1].length - a[1].length)) {
    const b = document.createElement("button");
    b.style.setProperty("--color", modelColor(name));
    b.innerHTML =
      "<span><i></i> " +
      name +
      "</span><span>" +
      values.length +
      " rounds</span><strong>" +
      signed(median(values)) +
      " median LOC</strong>";
    b.setAttribute("aria-pressed", picked.has(name));
    b.onclick = () => {
      togglePick(name);
      $("graph").scrollIntoView({ block: "center" });
    };
    $("reviewers").append(b);
  }
}

function focusSeries(name) {
  const areas = [...$("plot").querySelectorAll(".area")];
  if (name && !areas.some((a) => a.dataset.name === name)) name = null;
  for (const area of areas) {
    area.style.opacity = name && area.dataset.name !== name ? 0.19 : 1;
  }
}

function setLocation(day, pr) {
  if (scope) return;
  const params = new URLSearchParams();
  if (confidence || growth) params.set("view", confidence ? "confidence" : "growth");
  const ids = growth ? ["repo", "range"] : confidence ? ["repo", "group", "range"]
    : ["repo", "metric", "group", "range"];
  for (const id of ids) {
    const selected = $(id).value;
    if (selected && !["0", "all", "model"].includes(selected)) params.set(id, selected);
  }
  if (!growth && !confidence && filter) params.set("level", filter);
  for (const name of reviewerOrder()) if (picked.has(name)) params.append("reviewer", name);
  if (mode !== "total") params.set("mode", mode);
  if (interval !== "daily") params.set("interval", interval);
  if (day) params.set("point", day);
  if (pr?.repo) params.set("pr", pr.repo + "-" + pr.number);
  window.history.replaceState(history.state, "", params.size ? "?" + params : "/");
}

history.scrollRestoration = "manual";
function restoreView() {
  const returning = !!scope;
  scope = null;
  filter = null;
  const params = new URLSearchParams(location.search);
  const view = ["growth", "confidence"].includes(params.get("view")) ? params.get("view") : "findings";
  picked.clear();
  for (const name of params.getAll("reviewer")) if (variants.has(name) || name === "Other") picked.add(name);
  for (const id of ["metric", "range", "group", "repo"]) {
    const el = $(id);
    el.value = { metric: "all", range: "0", group: "model", repo: "" }[id];
    if ([...el.options].some((o) => o.value === params.get(id))) el.value = params.get(id);
    el.parentNode.querySelector("span").textContent = el.selectedOptions[0].text;
  }
  if (Object.hasOwn(levels, params.get("level"))) filter = params.get("level");
  // Older links store both the interval and the scale in a single parameter.
  const saved = params.get("mode");
  const grouping = params.get("interval") || saved;
  interval = ["review", "round"].includes(grouping) ? grouping : "daily";
  mode = interval !== "round" && saved === "cumulative" ? saved : "total";
  setView(view);
  const target = params.get("pr") ?? history.state?.key;
  const i = graph.days.findIndex((d) => {
    if (interval !== "review" || target == null) return (d.id || d.day) === params.get("point");
    const pr = prs[d.key];
    return pr?.repo ? target === pr.repo + "-" + pr.number : d.key === target;
  });
  if (i >= 0 && graph.hasData) explore(i, target);
  if (returning) {
    $("graph").focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }
}

function update() {
  setLocation();
  pinned = -1;
  $("scope").hidden = !scope;
  $("range").parentNode.hidden = $("repoLabel").hidden = !!scope;
  $("range").parentNode.title = growth || confidence || interval === "review" ? "Date of first review" : "Date first found";
  $("stepper").hidden = interval !== "review";
  $("explorer").hidden = !scope;
  // Findings group by model or severity; Confidence by model or combined.
  const group = $("group");
  for (const option of group.options) option.hidden = option.value === (confidence ? "severity" : "combined");
  if (group.selectedOptions[0].hidden) group.value = "model";
  group.parentNode.querySelector("span").textContent = group.selectedOptions[0].text;
  graph = confidence ? confidenceSeries() : growth ? growthSeries() : series();
  graph.today = stamp(Date.now());
  const comparison = growth || confidence;
  $("metricLabel").hidden = $("severity").hidden = comparison;
  group.parentNode.hidden = growth || (confidence && !!scope);
  $("confidenceLabel").hidden = !confidence;
  $("growthLabel").hidden = $("comparison").hidden = !growth;
  $("sizes").hidden = !comparison;
  document.querySelector(".controls").hidden = confidence && !!scope;
  $("definition").textContent = confidence ? scoreDefinition() : growth
    ? "Size counts added and deleted text lines in the PR diff. Daily groups PRs by first review date. Cumulative adds the sizes through each point. By round compares mean original size with mean size after that round. Selecting a reviewer compares only their rounds, summing paired before and after sizes by date. The reviewer table shows median size change after each model’s rounds. Models can review the same PR. Rebased or missing comparisons are skipped."
    : definitions[$("metric").value] + (interval === "round" ? " By round groups first reports by round number within the selected dates. Unknown rounds are excluded." : "");
  if (interval === "review") {
    $("definition").textContent += " Each step is one PR, ordered by its first review. The date filter uses that date.";
  }
  if (!scope) {
    $("definition").textContent += " Select models in the legend to filter; select several to compare them. A model with a method, such as “+ opus-review”, is a separate reviewer" +
      (comparison ? "." : "; the round that first reported a finding decides which one found it. A finding is split equally among its selected finders.");
  }
  if (mode === "cumulative" && !comparison) {
    $("definition").textContent += " Cumulative counts all matching findings through each point.";
  }
  $("graph").setAttribute(
    "aria-label",
    (confidence ? "Confidence score" : growth ? "PR size" : $("metric").selectedOptions[0].text) + ". Use arrow keys and Enter to explore.",
  );
  for (const b of document.querySelectorAll("[data-interval]")) {
    b.hidden = !!scope && (b.dataset.interval === "review" ||
      (b.dataset.interval === "round" && !prs[scope.key].rounds.length));
    b.setAttribute("aria-pressed", b.dataset.interval === interval);
  }
  $("scale").hidden = interval === "round";
  $("raw").textContent = confidence ? "Score" : growth ? "Size" : "Count";
  for (const b of document.querySelectorAll("[data-mode]")) {
    b.setAttribute("aria-pressed", b.dataset.mode === mode);
  }
  if (confidence) confidenceSummary();
  else if (growth) growthSummary();
  else findingSummary();
  $("notice").hidden = graph.hasData;
  $("notice").textContent = confidence ? "No scored reviews" : growth ? "No comparable reviews" : "No matching findings";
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
  $("legend").replaceChildren();
  // Inside a PR the legend is a key for its severity lines; otherwise it picks reviewers.
  if (scope) {
    for (const name of names) legendButton(name, format.format(totals[name] || 0), "", false);
    return;
  }
  const all = Object.values(graph.everyone).reduce((a, b) => a + b, 0) || 1;
  for (const name of reviewerOrder().filter((n) => graph.everyone[n])) {
    legendButton(name, ((100 * graph.everyone[name]) / all).toFixed(1) + "%",
      format.format(graph.everyone[name]) + " findings · shared finds split equally");
  }
}

function togglePick(name) {
  if (!picked.delete(name)) picked.add(name);
  update();
}

// Hovering a chip highlights its series; clicking a reviewer chip adds it to or removes it from the filter.
function legendButton(name, value, title, pick = true) {
  const button = document.createElement("button");
  button.dataset.name = name;
  button.style.setProperty("--color", modelColor(name));
  button.innerHTML = "<i></i><span></span><strong></strong>";
  button.children[1].textContent = name;
  button.lastChild.textContent = value;
  button.title = title;
  button.onpointerenter = () => focusSeries(name);
  button.onpointerleave = () => focusSeries(null);
  if (pick) {
    button.setAttribute("aria-pressed", picked.has(name));
    button.onclick = () => togglePick(name);
  }
  $("legend").append(button);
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
  const lines = !growth && !confidence && $("group").value === "severity";
  const peak = confidence ? 5 : days.reduce((n, p) => Math.max(n, ...(growth || lines ? Object.values(p.values) : [p.total])), 1);
  const target = peak / (h < 330 ? 4 : 6);
  const unit = 10 ** Math.floor(Math.log10(target));
  const step = confidence ? 1 : Math.max(1, [1, 2, 2.5, 3, 4, 5, 6, 8, 10].find((m) => m * unit >= target) * unit);
  const max = Math.ceil(peak / step) * step;
  const left = w < 560 ? 43 : 59,
    right = w - (w < 560 ? 17 : 23),
    bottom = h - 38;
  const dx = (right - left) / Math.max(1, days.length - 1);
  const x = (i) => (days.length === 1 ? (right + left) / 2 : left + i * dx);
  const min = confidence ? 1 : 0;
  const y = (n) => bottom - ((bottom - 12) * (n - min)) / (max - min);
  Object.assign(graph, { x, y, dx, left, bottom });
  for (let n = min; n <= max; n += step) {
    svg("line", {
      x1: left,
      x2: right,
      y1: y(n),
      y2: y(n),
      stroke: n ? "#ffffff21" : "#ffffff38",
      "stroke-dasharray": n ? "3 5" : "none",
    });
    svg("text", { x: left - 14, y: y(n) + 4, "text-anchor": "end" }).textContent =
      n >= 1000 ? +(n / 1000).toFixed(2) + "k" : n;
  }
  const ticks = Math.min(days.length - 1, Math.max(2, Math.floor((right - left) / (w < 560 ? 65 : 100))));
  for (let i = 0; i <= ticks; i++) {
    const j = Math.round((i * (days.length - 1)) / (ticks || 1));
    svg("text", { x: x(j), y: h - 5, "text-anchor": "middle" }).textContent =
      interval === "review" ? (days[j].index ? "#" + days[j].index : "")
        : interval === "round" ? days[j].day : dateLabel(days[j].day);
  }
  const defs = svg("defs");
  const path = (points, reverse = false, offset = 0) => {
    const list = reverse ? [...points].reverse() : points;
    return list
      .map((n, i) => {
        const j = (reverse ? list.length - 1 - i : i) / 3;
        return (
          (i === 0 ? (reverse ? "L" : "M") : i % 3 === 1 ? "C" : " ") +
          x(j + offset).toFixed(2) +
          " " +
          y(n).toFixed(2)
        );
      })
      .join("");
  };
  if (confidence) {
    // A date with no scores is a gap, never a zero or an invented score.
    for (let i = 0; i < days.length;) {
      if (!days[i].count) { i++; continue; }
      const start = i;
      while (i < days.length && days[i].count) i++;
      const segment = days.slice(start, i);
      const first = controls(segment.map((d) => d.values.First));
      const score = controls(segment.map((d) => d.values.Score));
      if (!graph.models.length)
        svg("path", { d: path(score, false, start) + path(first, true, start) + "Z", fill: "#ff862826" });
      for (const [name, curve] of graph.models.length ? [["First", first]] : [["First", first], ["Score", score]]) {
        const color = modelColor(name);
        svg("path", { d: path(curve, false, start), fill: "none", stroke: color,
          "stroke-linecap": "round", "stroke-width": name === "First" ? 1.9 : 2.8,
          "stroke-dasharray": name === "First" ? "4 6" : "none" });
        if (segment.length === 1) svg("circle", { cx: x(start), cy: y(curve[0]), r: 4, fill: color });
      }
    }
    for (const name of graph.models) {
      const area = svg("g", { class: "area", "data-name": name });
      for (let i = 0; i < days.length;) {
        if (days[i].values[name] == null) { i++; continue; }
        const start = i;
        while (i < days.length && days[i].values[name] != null) i++;
        const curve = controls(days.slice(start, i).map((d) => d.values[name]));
        svg("path", { d: path(curve, false, start), fill: "none", stroke: modelColor(name),
          "stroke-linecap": "round", "stroke-width": 2.4 }, area);
        if (i - start === 1) svg("circle", { cx: x(start), cy: y(curve[0]), r: 3.5, fill: modelColor(name) }, area);
      }
    }
    focusSeries(null);
  } else if (growth && graph.hasData) {
    const before = controls(days.map((d) => d.values.Original));
    const after = controls(days.map((d) => d.values.Reviewed));
    svg("path", { d: path(after) + path(before, true) + "Z", fill: graph.parts.length ? "#ff86281a" : "#ff86284d" });
    // Split the gap between the lines by each model's share of the net change. A model whose
    // rounds moved the size against the net direction gets no band; the tooltip lists it.
    const weights = days.map((d) => {
      const sign = Math.sign(d.values.Reviewed - d.values.Original);
      const w = graph.parts.map((name) => Math.max(0, sign * (d.parts[name] || 0)));
      const total = w.reduce((a, b) => a + b, 0);
      return w.map((n) => (total ? n / total : 0));
    });
    let lower = before;
    graph.parts.forEach((name, k) => {
      const cumulative = weights.map((w) => w.slice(0, k + 1).reduce((a, b) => a + b, 0));
      const upper = before.map((b, j) => {
        const day = j / 3, i = Math.floor(day), t = day - i;
        const share = i + 1 < days.length ? cumulative[i] * (1 - t) + cumulative[i + 1] * t : cumulative[i];
        return b + (after[j] - b) * share;
      });
      const area = svg("g", { class: "area", "data-name": name });
      svg("path", { d: path(upper) + path(lower, true) + "Z", fill: modelColor(name), "fill-opacity": 0.42 }, area);
      lower = upper;
    });
    for (const [name, curve] of [
      [original, before],
      [reviewed, after],
    ]) {
      svg("path", {
        d: path(curve),
        stroke: modelColor(name),
        fill: "none",
        "stroke-width": 2.6,
        "stroke-dasharray": name === reviewed ? "4 6" : "none",
        "stroke-linecap": "round",
      });
      if (days.length === 1) svg("circle", { cx: x(0), cy: y(curve[0]), r: 4, fill: modelColor(name) });
    }
    focusSeries(null);
  } else if (lines) {
    for (const name of names) {
      const group = svg("g", { class: "area", "data-name": name });
      const curve = controls(days.map((d) => d.values[name]));
      svg("path", { d: path(curve), stroke: modelColor(name), fill: "none", "stroke-width": 2.7,
        "stroke-linecap": "round" }, group);
      if (days.length === 1) svg("circle", { cx: x(0), cy: y(curve[0]), r: 4, fill: modelColor(name) }, group);
    }
    focusSeries(null);
  } else if (!growth) {
    let stack = Array(days.length * 3 - 2).fill(0);
    names
      .slice()
      .reverse()
      .forEach((name, i) => {
        const color = modelColor(name),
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
    if (names.length || (interval === "review" && graph.hasData)) {
      if (days.length === 1) svg("circle", { cx: x(0), cy: y(stack[0]), r: 4, fill: "#ff8b37" });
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
    focusSeries(null);
  }
  graph.cursor = svg("g", { visibility: "hidden" });
  svg("line", { y1: 10, y2: bottom, stroke: "#ffffff70", "stroke-dasharray": "4 4" }, graph.cursor);
  for (const name of lines || confidence ? names : [""]) {
    svg("circle", { r: 4, fill: (name && modelColor(name)) || "#ff8935", "data-name": name,
      stroke: "#fff0ce", "stroke-width": 1.5 }, graph.cursor);
  }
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
  for (const dot of cursor.querySelectorAll("circle")) {
    const value = dot.dataset.name ? point.values[dot.dataset.name] :
      growth ? point.values.Reviewed : point.total;
    dot.setAttribute("visibility", value == null ? "hidden" : "inherit");
    if (value != null) dot.setAttribute("cy", y(value));
  }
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
  if (interval === "review") row(reviewName(point.key), (mode === "cumulative" ? "Through step " : "Step ") + point.index);
  const heading = pointLabel(point);
  if (confidence) row(heading, point.count + (point.count === 1 ? " PR" : " PRs"));
  else row(heading, growth ? signed(point.total) + " LOC" : format.format(point.total));
  if (!growth && !confidence && interval === "round" && !scope) row("PRs reviewed", point.reviews.size);
  if (growth && point.step != null && !picked.size) row("This round", signed(point.step) + " LOC");
  if (growth) row(interval === "round" ? "PRs · mean size" : "PRs", format.format(point.count));
  if (growth) {
    for (const name of graph.parts) {
      if (point.parts[name]) row(name, signed(Math.round(point.parts[name])) + " LOC", modelColor(name));
    }
  }
  for (const name of names) {
    if (interval === "review" && !confidence && !growth && !point.values[name]) continue;
    if (confidence && point.values[name] == null && graph.models.includes(name)) continue;
    row(
      seriesLabel(name),
      confidence ? scoreText(point.values[name]) : format.format(point.values[name]),
      modelColor(name),
    );
  }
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
  if (e.key === "Escape" && !scope) {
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
for (const button of document.querySelectorAll("[data-interval], [data-mode]")) {
  button.onclick = () => {
    if (button.dataset.interval) interval = button.dataset.interval;
    if (button.dataset.mode) mode = button.dataset.mode;
    if (interval === "round") mode = "total";
    update();
  };
}
$("download").onclick = () => {
  const { days, names } = graph;
  const csv = [
    [
      ...(interval === "review" ? ["Step", "Review"] : []),
      interval === "round" ? (growth ? "After round" : "Round") : "Date (UTC)",
      confidence ? "PRs" : growth ? "Growth (LOC)" : "Total",
      ...(interval === "round" && growth ? ["This round (LOC)"] : []),
      ...names.map(seriesLabel),
      ...(growth ? graph.parts.map((n) => n + " (LOC)") : []),
    ],
    ...days.map((p) => [
      ...(interval === "review" ? [p.index, reviewName(p.key)] : []),
      p.day,
      confidence ? p.count : p.total,
      ...(interval === "round" && growth ? [p.step] : []),
      ...names.map((n) => p.values[n] == null ? "" : +p.values[n].toFixed(4)),
      ...(growth ? graph.parts.map((n) => +(p.parts[n] || 0).toFixed(4)) : []),
    ]),
  ];
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob([csv.map((row) => row.join(",")).join("\r\n")], { type: "text/csv" }),
  );
  a.download =
    [
      "crossfire",
      $("repo").value.replace("/", "-"),
      confidence ? "confidence" : growth ? "growth" : $("metric").value,
      !scope && [...picked].join("-").replace(/[^A-Za-z0-9.-]+/g, "-"),
      !growth && !confidence && filter,
      interval,
      mode !== "total" && mode,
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

function pointLabel(point) {
  if (interval !== "round") return dateLabel(point.day, true);
  return (growth ? "After round " : "Round ") + point.day.slice(1);
}

function trends(content, rounds, rows) {
  if (rounds.length < 2) return;
  const table = element(element(content, "div", null, "trends"), "table");
  const header = element(element(table, "thead"), "tr");
  element(header, "th", "Round");
  for (const [n] of rounds) element(header, "th", "R" + n);
  const body = element(table, "tbody");
  const scores = element(body, "tr", null, "scoreRow");
  element(scores, "th", "Score");
  for (const r of rounds) element(scores, "td", validScore(r[2]) ? r[2] : "—");
  for (const level of Object.keys(levels)) {
    const tr = element(body, "tr");
    element(tr, "th", "New " + level).style.color = levels[level];
    for (const [n] of rounds) {
      const count = rows.filter((r) => r[1] === level && r[5] === n && !["declined", "disagree"].includes(r[2])).length;
      element(tr, "td", count);
    }
  }
}

function openPR(key, details, restoring) {
  const pr = prs[key];
  if (!restoring) {
    const state = pr.repo ? { review: true } : { review: true, key, first: pr.rounds[0]?.[1] };
    history.pushState(state, "", location.href);
  }
  setLocation(graph.days[pinned].id || graph.days[pinned].day, pr);
  scope = { key, records: records.filter((r) => r[4] === key) };
  $("scope").lastElementChild.textContent = [...details.querySelector(".prName").children]
    .map((el) => el.textContent).join(" · ");
  $("list").replaceChildren(details);
  details.querySelector(".numbers").replaceChildren();
  element(details.querySelector(".numbers"), "span", "Close");
  $("selection").textContent = "Review rounds";
  interval = pr.rounds.length ? "round" : "daily";
  mode = "total";
  filter = null;
  for (const [id, value] of [["group", "severity"], ["metric", "all"]]) {
    $(id).value = value;
    $(id).parentNode.querySelector("span").textContent = $(id).selectedOptions[0].text;
  }
  setView(confidence ? "confidence" : "findings");
  $("back").focus({ preventScroll: true });
  window.scrollTo(0, 0);
}

function leavePR() {
  if (history.state?.review) return history.back();
  const params = new URLSearchParams(location.search);
  params.delete("pr");
  history.replaceState(null, "", "?" + params);
  restoreView();
}
$("back").onclick = leavePR;
window.addEventListener("popstate", () => {
  if (graph) restoreView();
});
document.addEventListener("keydown", (event) => {
  if (scope && event.key === "Escape" && !$("definition").matches(":popover-open")) leavePR();
});

function expandPR(parent, key, rows, change, restoring) {
  const pr = prs[key];
  const details = element(parent, "details");
  const summary = element(details, "summary");
  const url = pr.repo && "https://github.com/" + pr.repo + "/pull/" + pr.number;
  const title = element(summary, "span", null, "prName");
  element(title, "b", url ? pr.repo + " #" + pr.number : "Private review " + (key + 1));
  if (pr.title) element(title, "span", pr.title);
  const numbers = element(summary, "span", null, "numbers");
  if (confidence) {
    element(numbers, "b", change.initial + " → " + change.score + "/5", "scorePair");
  } else if (change) {
    element(numbers, "b", signed(change.delta) + " LOC");
    if (change.step != null && !picked.size)
      element(numbers, "span", signed(change.step) + " this round");
  }
  if (!confidence) {
    for (const level of Object.keys(levels)) {
      const label = element(numbers, "span");
      element(label, "small", level).style.color = levels[level];
      label.append(" " + rows.filter((r) => r[1] === level).length);
    }
  }
  if (rows.some((r) => !r[1])) element(numbers, "span", "+" + rows.filter((r) => !r[1]).length + " unrated");
  element(numbers, "span", pr.rounds.length + (pr.rounds.length === 1 ? " round" : " rounds"));
  details.ontoggle = () => {
    if (!details.isConnected) return;
    if (!details.open) return leavePR();
    if (scope || pinned < 0) return;
    openPR(key, details, restoring);
    const content = element(details, "div", null, "review");
    if (url) link(content, url, "Open pull request ↗");
    const all = scope.records;
    trends(content, pr.rounds, all);
    const history = [...pr.rounds];
    if (all.some((r) => !r[5] || !history.some((h) => h[0] === r[5]))) history.push([null, null, null, []]);
    for (const [n, day, score, models, delta, size] of history) {
      const section = element(content, "section");
      const heading = element(section, "div", null, "round");
      heading.dataset.round = "R" + n;
      heading.dataset.day = day;
      element(heading, "b", n ? "Round " + n : "Other findings");
      if (day) element(heading, "span", dateLabel(day));
      if (score != null) element(heading, "span", score + "/5");
      if (models.length) element(heading, "span", models.join(" · "));
      if (size != null) element(heading, "span", format.format(size) + " LOC", "size");
      if (delta) element(heading, "span", "+" + format.format(delta[0]) + " −" + format.format(delta[1]));
      const items = all.filter((r) => (n ? r[5] === n : !pr.rounds.some((h) => h[0] === r[5])));
      for (const row of items) {
        const [, severity, status, finders, , , inFix, claim, anchor, repeated] = row;
        const finding = element(section, "div", null, "finding");
        element(finding, "b", severity || "—").style.color = levels[severity] || "#aaa";
        const label = element(finding, "div");
        if (url && anchor) link(label, url + "#" + anchor, (claim || "Open review") + " ↗");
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
  if (!graph?.hasData || i < 0 || i >= graph.days.length) return;
  pinned = i;
  hide();
  const point = graph.days[i],
    group = new Map();
  setLocation(point.id || point.day);
  if (scope) {
    const headings = [...$("list").querySelectorAll(".round")];
    const target = headings.find((h) => {
      if (confidence) return h.dataset.round === "R" + point.round;
      return (interval === "round" ? h.dataset.round : h.dataset.day) === point.day;
    });
    (target || $("explorer")).scrollIntoView({ block: "start" });
    return;
  }
  if (interval === "review") {
    $("previous").disabled = i === 0;
    $("next").disabled = i === graph.days.length - 1;
    group.set(point.key, { rows: [], change: growth || confidence ? point.rows[0] : null });
  }
  const points = interval === "daily" && mode === "cumulative" ? graph.days.slice(0, i + 1) : [point];
  for (const item of points) {
    for (const row of item.rows) {
      const key = growth || confidence ? row.key : row[4];
      if (!group.has(key)) group.set(key, { rows: [], change: growth || confidence ? row : null });
      if (!growth && !confidence) group.get(key).rows.push(row);
    }
  }
  if (growth) {
    for (const row of records) group.get(row[4])?.rows.push(row);
  }
  $("selection").textContent = interval === "review" ? "Step " + point.index + " · " + pointLabel(point) :
    (mode === "cumulative" ? "Through " : "") + pointLabel(point) +
    " · " +
    group.size +
    (group.size === 1 ? " review" : " reviews");
  const list = $("list");
  list.replaceChildren();
  const ordered = [...group].sort(([, a], [, b]) =>
    confidence ? a.change.score - b.change.score : growth ? b.change.delta - a.change.delta : b.rows.length - a.rows.length,
  );
  let active;
  for (const [key, { rows, change }] of ordered) {
    const pr = prs[key];
    const match = pr.repo
      ? target === pr.repo + "-" + pr.number || target === pr.repo.split("/").at(-1) + "-" + pr.number
      : target === key && history.state?.first === pr.rounds[0]?.[1];
    const d = expandPR(list, key, rows, change, !!match);
    if (match) active = d;
  }
  if (!ordered.length) element(list, "p", "No matching reviews");
  $("explorer").hidden = false;
  if (active) active.open = true;
  (active || $("explorer")).scrollIntoView({ block: interval === "review" ? "nearest" : "start" });
}

$("previous").onclick = () => explore(pinned - 1);
$("next").onclick = () => explore(pinned + 1);

$("graph").onclick = (e) => {
  pointAt(e);
  explore(selected);
};
$("close").onclick = () => {
  if (scope) return leavePR();
  pinned = -1;
  hide();
  $("explorer").hidden = true;
  setLocation();
  $("graph").focus();
};

function setView(next) {
  if (scope && next === "growth") {
    const params = new URLSearchParams(location.search);
    params.delete("pr");
    params.delete("point");
    params.set("view", "growth");
    history.replaceState(null, "", "?" + params);
    restoreView();
    return;
  }
  growth = next === "growth";
  confidence = next === "confidence";
  for (const button of document.querySelectorAll(".views button"))
    button.setAttribute("aria-pressed", button.id === next);
  update();
}
for (const button of document.querySelectorAll(".views button"))
  button.onclick = () => setView(button.id);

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
    if (unchanged) {
      $("notice").hidden = graph.hasData;
      $("notice").textContent = confidence ? "No scored reviews" : growth ? "No comparable reviews" : "No matching findings";
      return;
    }
    prs = data.prs;
    records = data.findings;
    const repos = [...new Set(prs.map((p) => p.repo).filter(Boolean))].sort();
    $("repo").length = 1;
    for (const repo of repos) {
      const name = repo.split("/").at(-1);
      const unique = repos.filter((r) => r.endsWith("/" + name)).length === 1;
      $("repo").add(new Option(unique ? name : repo, repo));
    }
    if (prs.some((p) => !p.repo)) $("repo").add(new Option("Private reviews", "private"));
    // Each model, followed by the review methods recorded for it.
    const methods = new Map();
    for (const r of prs.flatMap((p) => p.rounds)) {
      for (const model of r[3]) {
        const [base, method] = model.split(" + ");
        if (!methods.has(base)) methods.set(base, new Set());
        if (method) methods.get(base).add(method);
        else if (r[6]?.[base]) methods.get(base).add(r[6][base]);
      }
    }
    variants.clear();
    for (const model of Object.keys(colors).filter((m) => methods.has(m) && m !== "Other")) {
      variants.set(model, { model });
      for (const method of [...methods.get(model)].sort())
        variants.set(model + " + " + method, { model, method, color: tint(colors[model]) });
    }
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
