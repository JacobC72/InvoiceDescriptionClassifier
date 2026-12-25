// Metrics page: draws /v1/metrics as stat tiles and bar tables. A rate with nothing behind it
// arrives as null and is shown as "no data", never as 0%.
"use strict";

const $ = (id) => document.getElementById(id);

function el(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  if (props.className) node.className = props.className;
  if (props.text !== undefined) node.textContent = String(props.text);
  for (const child of children) node.append(child);
  return node;
}

const pct = (x) => (x === null ? "no data" : `${(100 * x).toFixed(1)}%`);
const usd = (x, digits) => (x === null ? "no data" : `$${x.toFixed(digits)}`);
const time = (s) => (s < 1 ? `${Math.round(1000 * s)} ms` : `${s.toFixed(1)} s`);

function tile(label, value, note) {
  return el("div", { className: "panel tile" }, [
    el("div", { className: "muted", text: label }),
    el("div", { className: "tile-value", text: value }),
    el("div", { className: "muted tile-note", text: note }),
  ]);
}

// Rows of [label, count]. The bar is the share of all rows; the numbers sit beside it.
function barTable(title, rows) {
  const total = rows.reduce((sum, [, n]) => sum + n, 0);
  const body = rows.map(([label, n]) => {
    const share = total ? n / total : 0;
    const bar = el("div", { className: "bar" });
    bar.style.width = `${100 * share}%`;
    const name = el("th", { text: label });
    name.scope = "row";
    return el("tr", {}, [
      name,
      el("td", { className: "bar-cell" }, n ? [bar] : []),
      el("td", { className: "num", text: n }),
      el("td", { className: "num", text: pct(share) }),
    ]);
  });
  return el("section", { className: "panel" }, [
    el("h2", { text: title }),
    el("table", {}, [el("tbody", {}, body)]),
  ]);
}

function feedbackSection(f) {
  if (!f.total) {
    return el("section", { className: "panel" }, [
      el("h2", { text: "Reviewer feedback" }),
      el("p", { className: "muted", text: "No feedback yet in this period." }),
    ]);
  }
  const a = f.assign;
  const lines = [
    `ASSIGN: ${a.reviewed} reviewed, ${a.confirmed} confirmed, ${a.changed_code} changed to ` +
      `another code, ${a.none_fits} "none fits".`,
    `REVIEW: ${f.review.reviewed} reviewed, ${f.review.code_chosen} given a code, ` +
      `${f.review.none_fits} "none fits".`,
    `NO_MATCH: ${f.no_match.reviewed} reviewed, ${f.no_match.code_chosen} given a code after ` +
      `all, ${f.no_match.none_fits} confirmed.`,
  ];
  if (a.unknown) {
    lines.push(`${a.unknown} ASSIGN record(s) don't say which code was shown, so they aren't counted.`);
  }
  return el("section", { className: "panel" }, [
    el("h2", { text: "Reviewer feedback" }),
    el("ul", {}, lines.map((text) => el("li", { text }))),
    el("p", {
      className: "muted",
      text: "Reviewers choose which lines to check, so these rates describe the reviewed lines, not all lines.",
    }),
  ]);
}

function draw(m) {
  const parts = [];
  const a = m.feedback.assign;
  const override = tile(
    "Override rate",
    pct(a.override_rate),
    a.reviewed
      ? `${a.changed_code + a.none_fits} of ${a.reviewed} reviewed ASSIGN lines`
      : "no reviewed ASSIGN lines yet"
  );
  if (m.lines) {
    parts.push(
      el("section", { className: "tiles" }, [
        tile("Lines resolved", m.lines, `${pct(m.decisions.ASSIGN / m.lines)} assigned`),
        override,
        tile("Fallbacks", pct(m.fallback_rate), `${m.fallbacks} lines answered partly by rules`),
        tile(
          "LLM spend",
          usd(m.spend_usd, 4),
          `${usd(m.pipeline_cost_per_1k_usd, 2)} per 1k lines without the cache`
        ),
        tile("Time per line", time(m.latency_median_s), `median; 95th percentile ${time(m.latency_p95_s)}`),
      ]),
      barTable("Decisions", Object.entries(m.decisions)),
      barTable("Judge confidence", Object.entries(m.judge_confidence))
    );
  } else {
    parts.push(
      el("section", { className: "panel" }, [
        el("p", { className: "muted", text: "No lines resolved yet in this period." }),
      ])
    );
    if (m.feedback.total) parts.push(el("section", { className: "tiles" }, [override]));
  }
  parts.push(feedbackSection(m.feedback));
  if (m.unreadable) {
    parts.push(el("p", { className: "error", text: `${m.unreadable} unreadable record(s) skipped.` }));
  }
  $("metrics").replaceChildren(...parts);
}

let latest = 0; // a slow answer for an earlier period must not overwrite a newer one
async function load() {
  const request = ++latest;
  const days = $("days").value;
  const status = $("status");
  status.className = "muted";
  status.textContent = "Loading…";
  try {
    const response = await fetch(`/v1/metrics${days ? `?days=${days}` : ""}`);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const m = await response.json();
    if (request !== latest) return;
    draw(m);
    status.textContent = "";
  } catch (e) {
    if (request !== latest) return;
    $("metrics").replaceChildren();
    status.className = "error";
    status.textContent = `Metrics not loaded: ${e.message}`;
  }
}

$("days").addEventListener("change", load);
load();
