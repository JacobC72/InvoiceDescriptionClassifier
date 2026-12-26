// Reviewer page for the resolver service. Invoice text goes only to this service, and is
// only ever put on the page as text (textContent), never parsed as HTML.
"use strict";

const MAX_LINES = 100;
const $ = (id) => document.getElementById(id);

function el(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  if (props.className) node.className = props.className;
  if (props.text !== undefined) node.textContent = String(props.text);
  if (props.title) node.title = props.title;
  if (props.type) node.type = props.type;
  if (props.placeholder) node.placeholder = props.placeholder;
  if (props.onClick) node.addEventListener("click", props.onClick);
  for (const child of children) node.append(child);
  return node;
}

async function postJSON(path, body) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof data.detail === "string" ? data.detail : `HTTP ${response.status}`;
    throw new Error(detail);
  }
  return data;
}

function showVersions(v, spend) {
  const parts = [
    `package ${v.package}`,
    `catalogue ${v.catalogue_version} (${v.catalogue_sha256.slice(0, 12)})`,
    `${v.model}, ${v.extract_prompt} / ${v.judge_prompt}`,
    `τ_assign ${v.tau_assign}, τ_review ${v.tau_review.toFixed(4)}`,
  ];
  if (spend) parts.push(`LLM spend this process $${spend.run.toFixed(4)} of $${spend.cap.toFixed(2)}`);
  $("versions").textContent = parts.join(" · ");
}

async function loadHealth() {
  try {
    const response = await fetch("/healthz");
    const h = await response.json();
    showVersions(h.versions, { run: h.llm_run_spend_usd, cap: h.llm_run_cap_usd });
  } catch {
    $("versions").textContent = "Service not reachable.";
  }
}

// One feedback control row per line: candidate picks (REVIEW), confirm (ASSIGN), none fits,
// or any other catalogue code.
function feedbackControls(line, result) {
  const status = el("span");
  const buttons = [];

  async function send(code) {
    buttons.forEach((b) => (b.disabled = true));
    status.className = "muted";
    status.textContent = "Saving…";
    try {
      await postJSON("/v1/feedback", {
        text: line.text,
        line_id: line.id,
        chosen_code: code,
        decision_shown: result.decision,
        code_shown: result.code,
      });
      status.className = "saved";
      status.textContent = code ? `Saved: ${code}` : "Saved: none fits";
    } catch (e) {
      status.className = "error";
      status.textContent = `Not saved: ${e.message}`;
      buttons.forEach((b) => (b.disabled = false));
    }
  }

  const button = (text, code, className) => {
    const b = el("button", { text, type: "button", className, onClick: () => send(code) });
    buttons.push(b);
    return b;
  };

  const parts = [];
  if (result.decision === "REVIEW" && result.candidates.length) {
    const list = el(
      "ul",
      { className: "candidates" },
      result.candidates.map((c) =>
        el("li", {}, [
          button("Pick", c.code, "primary"),
          el("span", { className: "code", text: c.code }),
          el("span", { text: c.title }),
          el("span", { className: "score", text: c.score.toFixed(3), title: "score" }),
        ])
      )
    );
    parts.push(list);
  }

  const other = el("input", { type: "text", placeholder: "other code" });
  const otherButton = el("button", {
    text: "Save code",
    type: "button",
    onClick: () => {
      const code = other.value.trim();
      if (code) send(code);
    },
  });
  buttons.push(otherButton);

  const row = el("div", { className: "row feedback" });
  if (result.decision === "ASSIGN") row.append(button("Confirm", result.code, "primary"));
  row.append(button("None fits", null), other, otherButton, status);
  parts.push(row);
  return parts;
}

function card(line, result) {
  const head = el("div", { className: "card-head" }, [
    el("span", { className: `badge ${result.decision}`, text: result.decision }),
    el("span", { className: "line-text", text: line.text }),
  ]);
  const meta = el("div", { className: "row" });
  if (result.code) {
    meta.append(el("span", { className: "code", text: result.code }));
    meta.append(el("span", { text: result.title ?? "" }));
  }
  meta.append(
    el("span", { className: "flag", text: `judge: ${result.judge_confidence ?? "did not run"}` })
  );
  if (result.altered) meta.append(el("span", { className: "badge flag", text: "altered" }));
  if (result.missing_range) {
    meta.append(
      el("span", {
        className: "badge flag",
        text: "range not in catalogue",
        title: "The line names a range the catalogue doesn't have, so the pick wasn't assigned",
      })
    );
  }
  if (result.fallback) {
    meta.append(
      el("span", {
        className: "badge flag",
        text: "fallback",
        title: "An LLM stage failed or the budget is spent: rules-only answer",
      })
    );
  }
  return el("article", { className: "card" }, [head, meta, ...feedbackControls(line, result)]);
}

function summarise(results) {
  const count = (d) => results.filter((r) => r.decision === d).length;
  const summary = $("summary");
  summary.replaceChildren(
    el("span", { className: "ASSIGN", text: `ASSIGN ${count("ASSIGN")}` }),
    el("span", { className: "REVIEW", text: `REVIEW ${count("REVIEW")}` }),
    el("span", { className: "NO_MATCH", text: `NO_MATCH ${count("NO_MATCH")}` })
  );
  summary.hidden = false;
}

async function resolveLines() {
  const texts = $("lines")
    .value.split(/\r?\n/)
    .map((t) => t.trim())
    .filter(Boolean);
  const status = $("status");
  status.className = "muted";
  if (!texts.length) {
    status.textContent = "Paste at least one line.";
    return;
  }
  if (texts.length > MAX_LINES) {
    status.textContent = `At most ${MAX_LINES} lines per request (you have ${texts.length}).`;
    return;
  }
  const lines = texts.map((text, i) => ({ id: `L${i + 1}`, text }));
  $("resolve").disabled = true;
  status.textContent = `Resolving ${lines.length} line(s)…`;
  try {
    const data = await postJSON("/v1/resolve", { lines });
    const byId = new Map(lines.map((l) => [l.id, l]));
    $("results").replaceChildren(...data.results.map((r) => card(byId.get(r.id), r)));
    summarise(data.results);
    showVersions(data.versions);
    loadHealth();
    status.textContent = "";
  } catch (e) {
    status.className = "error";
    status.textContent = `Failed: ${e.message}`;
  } finally {
    $("resolve").disabled = false;
  }
}

$("resolve").addEventListener("click", resolveLines);
loadHealth();
