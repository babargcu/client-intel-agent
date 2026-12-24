"use strict";
// Vanilla JS front end for the client intelligence agent. No build step, no dependencies.

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (n) => (n == null ? "–" : Number(n).toLocaleString("en-GB"));

const state = { meta: null, trigger: null, mode: "offline", result: null, portfolio: [], sort: { key: "risk_score", asc: false } };

async function api(path, body) {
  const res = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body) } : undefined);
  const data = await res.json().catch(() => ({ error: `HTTP ${res.status}` }));
  if (!res.ok) throw Object.assign(new Error(data.error || `HTTP ${res.status}`), { data, status: res.status });
  return data;
}

// ---- minimal markdown renderer (headings, lists, bold/italic/code, quotes, tables, citations) ----
const CIT = /\[([a-z_]+:[^\[\]\s]+)\]/g;
function inline(text) {
  return esc(text)
    .replace(CIT, (_, id) => `<button type="button" class="chip" data-cite="${esc(id)}">${esc(id)}</button>`)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[\s(])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>");
}
function renderMarkdown(md) {
  const lines = md.split(/\r?\n/);
  let html = "", list = null, table = null;
  const close = () => {
    if (list) { html += `</${list}>`; list = null; }
    if (table) { html += "</tbody></table>"; table = null; }
  };
  for (const line of lines) {
    let m;
    if (/^\|.*\|\s*$/.test(line)) {
      const cells = line.trim().slice(1, -1).split("|").map((c) => c.trim());
      if (cells.every((c) => /^:?-+:?$/.test(c))) continue;
      if (!table) { close(); html += `<table><thead><tr>${cells.map((c) => `<th>${inline(c)}</th>`).join("")}</tr></thead><tbody>`; table = true; continue; }
      html += `<tr>${cells.map((c) => `<td>${inline(c)}</td>`).join("")}</tr>`;
      continue;
    }
    if ((m = line.match(/^(#{1,3}) (.*)/))) { close(); html += `<h${m[1].length}>${inline(m[2])}</h${m[1].length}>`; }
    else if ((m = line.match(/^\s*- (.*)/))) { if (list !== "ul") { close(); html += "<ul>"; list = "ul"; } html += `<li>${inline(m[1])}</li>`; }
    else if ((m = line.match(/^\s*\d+\. (.*)/))) { if (list !== "ol") { close(); html += "<ol>"; list = "ol"; } html += `<li>${inline(m[1])}</li>`; }
    else if ((m = line.match(/^> ?(.*)/))) { close(); html += `<blockquote>${inline(m[1])}</blockquote>`; }
    else if (line.trim() === "") { close(); }
    else { close(); html += `<p>${inline(line)}</p>`; }
  }
  close();
  return html;
}

// ---- setup ----
async function init() {
  $$(".tab").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
  $$(".subtab").forEach((b) => b.addEventListener("click", () => showSub(b.dataset.sub)));
  $("#brief-form").addEventListener("submit", (e) => { e.preventDefault(); generate(); });
  document.addEventListener("click", (e) => {
    const chip = e.target.closest(".chip[data-cite]");
    if (chip) openEvidence(chip.dataset.cite);
  });
  $("#drawer-close").addEventListener("click", closeDrawer);
  $("#scrim").addEventListener("click", closeDrawer);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDrawer(); });
  $$("[data-job]").forEach((b) => b.addEventListener("click", () => runJob(b.dataset.job)));
  $$("#pf-table th").forEach((th) => th.addEventListener("click", () => sortPortfolio(th.dataset.key)));
  $("#pf-filter").addEventListener("input", renderPortfolio);

  try {
    state.meta = await api("/api/meta");
  } catch (e) {
    $("#form-error").textContent = `Could not load data: ${e.message}`;
    return;
  }
  const m = state.meta;
  setupClientCombo(m.clients);
  $("#triggers").innerHTML = m.triggers.map((t) => `<button type="button" role="radio" data-trigger="${esc(t.id)}" aria-checked="false">${esc(t.id.replace("_", " "))}</button>`).join("");
  $$("#triggers button").forEach((b) => b.addEventListener("click", () => setTrigger(b.dataset.trigger)));
  setTrigger(m.triggers[0].id);

  const labels = { offline: "Offline", groq: "Groq (free)", anthropic: "Claude" };
  $("#modes").innerHTML = Object.entries(m.providers).map(([k, ok]) =>
    `<button type="button" role="radio" data-mode="${k}" aria-checked="false" ${ok ? "" : "disabled"} title="${ok ? "" : "No API key set in the terminal"}">${labels[k]}</button>`).join("");
  $$("#modes button").forEach((b) => b.addEventListener("click", () => setMode(b.dataset.mode)));
  setMode(m.providers.groq ? "groq" : m.providers.anthropic ? "anthropic" : "offline");

  $("#providers").innerHTML = Object.entries(m.providers).filter(([k]) => k !== "offline").map(([k, ok]) =>
    `<span class="badge ${ok ? "ok" : ""}">${labels[k]}: ${ok ? "key set" : "no key"}</span>`).join("");
  $("#eval-live").disabled = !(m.providers.groq || m.providers.anthropic);

  $("#samples").innerHTML = m.samples.map((s, i) =>
    `<button type="button" data-sample="${i}"><b>${esc(s.client)} · ${esc(s.trigger.replace("_", " "))}</b>${esc(s.rep_context)}</button>`).join("");
  $$("#samples button").forEach((b) => b.addEventListener("click", () => {
    const s = m.samples[+b.dataset.sample];
    $("#client").value = s.client; $("#context").value = s.rep_context; setTrigger(s.trigger); generate();
  }));

  // Deep links: /#client=C001&trigger=at_risk[&context=...][&tab=portfolio]
  const h = new URLSearchParams(location.hash.slice(1));
  if (h.get("tab")) showTab(h.get("tab"));
  if (h.get("client")) {
    $("#client").value = h.get("client");
    if (h.get("trigger")) setTrigger(h.get("trigger"));
    $("#context").value = h.get("context") || "";
    generate();
  }
}

// ---- client combobox (custom, so the list opens under the field in every browser) ----
function setupClientCombo(clients) {
  const input = $("#client"), list = $("#client-options");
  let items = [], active = -1;

  const hl = (text, q) => {
    const i = q ? text.toLowerCase().indexOf(q) : -1;
    return i < 0 ? esc(text) : esc(text.slice(0, i)) + `<mark>${esc(text.slice(i, i + q.length))}</mark>` + esc(text.slice(i + q.length));
  };
  const open = (on) => { list.classList.toggle("hidden", !on); input.setAttribute("aria-expanded", on); if (!on) active = -1; };
  const render = () => {
    const q = input.value.trim().toLowerCase();
    items = clients.filter((c) => !q || `${c.client_name} ${c.client_id} ${c.segment}`.toLowerCase().includes(q));
    if (active >= items.length) active = items.length - 1;
    list.innerHTML = items.length ? items.map((c, i) =>
      `<li role="option" id="opt-${i}" data-i="${i}" aria-selected="${i === active}">
         <span class="name">${hl(c.client_name, q)}<small>${hl(c.segment, q)}</small></span><span class="meta">${hl(c.client_id, q)}</span></li>`).join("")
      : '<li class="none" role="option" aria-disabled="true">No match: press Enter to search anyway</li>';
    input.setAttribute("aria-activedescendant", active >= 0 ? `opt-${active}` : "");
    const el = list.querySelector(`[data-i="${active}"]`);
    if (el) el.scrollIntoView({ block: "nearest" });
  };
  const choose = (i) => { input.value = items[i].client_name; open(false); };

  input.addEventListener("focus", () => { render(); open(true); });
  input.addEventListener("input", () => { active = -1; render(); open(true); });
  input.addEventListener("blur", () => setTimeout(() => open(false), 120));
  input.addEventListener("keydown", (e) => {
    const isOpen = !list.classList.contains("hidden");
    if (e.key === "ArrowDown") { e.preventDefault(); if (!isOpen) open(true); active = Math.min(active + 1, items.length - 1); render(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); active = Math.max(active - 1, 0); render(); }
    else if (e.key === "Enter" && isOpen && active >= 0) { e.preventDefault(); choose(active); }
    else if (e.key === "Escape") { open(false); }
  });
  list.addEventListener("mousedown", (e) => {
    const li = e.target.closest("li[data-i]");
    if (li) { e.preventDefault(); choose(+li.dataset.i); }
  });
}

function showTab(name) {
  $$(".tab").forEach((b) => { const on = b.dataset.tab === name; b.classList.toggle("active", on); b.setAttribute("aria-selected", on); });
  $$(".panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${name}`));
  if (name === "portfolio" && !state.portfolio.length) loadPortfolio();
}
function showSub(name) {
  $$(".subtab").forEach((b) => b.classList.toggle("active", b.dataset.sub === name));
  $$(".sub").forEach((s) => s.classList.toggle("hidden", s.id !== `sub-${name}`));
}
function setTrigger(id) {
  state.trigger = id;
  $$("#triggers button").forEach((b) => b.setAttribute("aria-checked", b.dataset.trigger === id));
  $("#trigger-question").textContent = state.meta.triggers.find((t) => t.id === id)?.question || "";
}
function setMode(mode) {
  state.mode = mode;
  $$("#modes button").forEach((b) => b.setAttribute("aria-checked", b.dataset.mode === mode));
}

// ---- briefing ----
async function generate() {
  const client = $("#client").value.trim();
  $("#form-error").textContent = "";
  if (!client) { $("#form-error").textContent = "Enter a client name or ID."; return; }
  $("#generate").disabled = true;
  $("#empty").classList.add("hidden"); $("#output").classList.add("hidden"); $("#loading").classList.remove("hidden");
  $("#loading-text").textContent = state.mode === "offline" ? "Running tools and checks…"
    : "Running tools, then the model writes and the verifier checks… (can take a minute on a free tier)";
  try {
    state.result = await api("/api/brief", { client, trigger: state.trigger, context: $("#context").value, mode: state.mode, redteam: $("#redteam").checked });
    renderResult();
    history.replaceState(null, "", `#client=${encodeURIComponent(client)}&trigger=${state.trigger}`);
  } catch (e) {
    let msg = e.message;
    const r = e.data?.resolution;
    $("#form-error").innerHTML = esc(msg.split(" Candidates:")[0]) + (r?.matches?.length
      ? `<br>Did you mean: ${r.matches.map((c) => `<a href="#" data-pick="${esc(c.client_name)}">${esc(c.client_name)}</a>`).join(", ")}?` : "");
    $$("#form-error [data-pick]").forEach((a) => a.addEventListener("click", (ev) => {
      ev.preventDefault(); $("#client").value = a.dataset.pick; generate();
    }));
    $("#empty").classList.remove("hidden");
  } finally {
    $("#generate").disabled = false;
    $("#loading").classList.add("hidden");
  }
}

function confidenceOf(r) {
  const q = r.evidence.find((e) => e.tool === "check_data_quality");
  return q ? q.output.confidence : "–";
}

function renderResult() {
  const r = state.result, v = r.verification, t = r.trace.totals;
  const fcOk = r.factcheck.ok;
  const conf = confidenceOf(r);
  $("#summary").innerHTML = [
    ["Claims verified", `${v.claims_checked - v.removed - v.flagged} / ${v.claims_checked}`],
    ["Removed by verifier", v.removed, v.removed ? "warn" : "ok"],
    ["Independent fact check", fcOk ? "pass" : "fail", fcOk ? "ok" : "bad"],
    ["Data confidence", conf, conf === "high" ? "ok" : conf === "medium" ? "warn" : "bad"],
    ["Writer", r.trace.writer.replace(/^llm \((.*)\)$/, "$1")],
    ["Time / tokens", `${t.seconds}s · ${fmt(t.input_tokens + t.output_tokens)}`],
  ].map(([k, val, cls]) => `<div class="stat"><div class="v">${cls ? `<span class="badge ${cls}">${esc(val)}</span>` : esc(val)}</div><div class="k">${esc(k)}</div></div>`).join("");

  const problems = r.trace.steps.filter((s) => s.error || s.step === "quality_guard");
  const banner = problems.length ? `<div class="issue bad" role="alert"><b>The model's draft was not used.</b>
    The briefing below was written by the offline writer instead (same verified numbers).<br>
    ${problems.map((s) => esc(s.error || s.detail)).join("<br>")}
    ${problems.some((s) => /too large|rate limit|busy/i.test(s.error || "")) ? "<br>Free tiers allow a limited number of tokens per minute: wait a minute and try again." : ""}</div>` : "";
  const rt = r.verification.redteam;
  const rtBox = rt ? `<div class="issue ${rt.detected === rt.injected ? "ok" : "bad"} redteam-box" role="status">
    <b>Red-team mode: ${rt.detected} of ${rt.injected} injected bad claims were caught</b>
    (${rt.removed} removed${rt.repaired ? `, ${rt.repaired} corrected by the model's repair` : ""}).
    Faults planted: ${rt.faults.map(esc).join(", ")}. See the Verification tab for each one and the reason it failed.</div>` : "";
  $("#sub-md").innerHTML = rtBox + banner + renderMarkdown(r.markdown) +
    `<p class="muted">Saved to <code>${esc(r.files.briefing)}</code>, <code>${esc(r.files.evidence)}</code></p>`;
  renderVerification(); renderEvidence(); renderTrace();
  $("#output").classList.remove("hidden");
  showSub("md");
}

function renderVerification() {
  const r = state.result, v = r.verification, fc = r.factcheck;
  const list = (items, label) => items.length ? `<h3>${label}</h3>` + items.map(([a, line]) =>
    `<div class="issue bad"><b>${esc(a)}</b> in: ${esc(line)}</div>`).join("") : "";
  $("#sub-verify").innerHTML = `
    <h2>In-pipeline verifier</h2>
    <div class="kv">
      <span>Claims checked</span><b>${v.claims_checked}</b>
      <span>Passed first time</span><b>${v.passed_first_pass}</b>
      <span>Fixed by repair</span><b>${v.repaired}</b>
      <span>Removed / flagged</span><b>${v.removed} / ${v.flagged}</b>
      <span>Policy on failure</span><b>${esc(v.policy)}</b>
    </div>
    ${(v.removed_claims.concat(v.flagged_claims)).map((c) =>
      `<div class="issue bad"><b>${esc(c.text)}</b><br>${esc(c.problems.join("; "))}</div>`).join("") ||
      '<p class="muted">Every claim was supported by the evidence it cites.</p>'}
    <h2 style="margin-top:1.2rem">Independent fact check of the saved file</h2>
    <p class="muted">Re-reads the Markdown and the evidence JSON: numbers and dates not in any tool output, numbers
      not in the cited evidence, citations that do not resolve, claim lines with no citation.</p>
    ${fc.ok ? '<span class="badge ok">all checks pass</span>' : ""}
    ${list(fc.unsupported_numbers, "Numbers not in any tool output")}
    ${list(fc.not_in_cited_evidence, "Numbers not in the cited evidence")}
    ${list(fc.unsupported_dates, "Dates not in any tool output")}
    ${list(fc.bad_citations, "Citations that do not resolve")}
    ${fc.uncited_lines.map((l) => `<div class="issue bad">Uncited: ${esc(l)}</div>`).join("")}`;
}

function renderEvidence() {
  const r = state.result;
  $("#sub-evidence").innerHTML = `<p class="muted">Every tool call in this run, in order. These outputs are the only
    source of figures in the briefing. Plan: <b>${esc(r.plan.planner)}</b>.</p>` +
    r.evidence.map((e) => `<details class="call" id="call-${esc(e.call_id)}">
      <summary><code>calc:${esc(e.call_id)}</code> <span>${esc(e.tool)}</span>
        <span class="muted">· ${e.source_ids.length} source rows</span></summary>
      <pre class="json">${esc(JSON.stringify(e.output, null, 2))}</pre></details>`).join("");
}

function renderTrace() {
  const tr = state.result.trace;
  $("#sub-trace").innerHTML = `<div class="kv" style="margin-bottom:.8rem">
      <span>LLM calls</span><b>${tr.totals.llm_calls}</b><span>Tool calls</span><b>${tr.totals.tool_calls}</b>
      <span>Tokens in / out</span><b>${fmt(tr.totals.input_tokens)} / ${fmt(tr.totals.output_tokens)}</b>
      <span>Cost</span><b>$${tr.totals.cost_usd}</b></div>
    <table class="trace"><thead><tr><th>Kind</th><th>Step</th><th>Seconds</th><th>Detail</th></tr></thead><tbody>` +
    tr.steps.map((s) => {
      const { kind, step, seconds, ...rest } = s;
      const detail = Object.entries(rest).filter(([, x]) => x !== null && x !== undefined && !(Array.isArray(x) && !x.length))
        .map(([k, x]) => `${k}: ${typeof x === "object" ? JSON.stringify(x) : x}`).join(" · ");
      return `<tr><td><span class="badge">${esc(kind)}</span></td><td>${esc(step)}</td><td>${seconds ?? ""}</td><td class="muted">${esc(detail)}</td></tr>`;
    }).join("") + "</tbody></table>";
}

// ---- evidence drawer ----
function openEvidence(cite) {
  const r = state.result;
  if (!r) return;
  let calls;
  if (cite.startsWith("calc:")) calls = r.evidence.filter((e) => `calc:${e.call_id}` === cite);
  else calls = r.evidence.filter((e) => e.source_ids.includes(cite));
  const [table, id] = cite.split(":");
  const needle = id;
  $("#drawer-title").textContent = cite;
  $("#drawer-body").innerHTML = !calls.length ? '<p class="error">This citation does not resolve to any evidence.</p>' :
    (cite.startsWith("calc:") ? "" : `<p class="muted">Source row <b>${esc(id)}</b> from <b>${esc(table)}</b> was used by
      ${calls.length} tool call(s). Matching parts are highlighted.</p>`) +
    calls.map((e) => {
      let json = esc(JSON.stringify(e.output, null, 2));
      if (!cite.startsWith("calc:")) json = json.split(esc(needle)).join(`<mark>${esc(needle)}</mark>`);
      return `<h3><code>calc:${esc(e.call_id)}</code> · ${esc(e.tool)}</h3><pre class="json">${json}</pre>`;
    }).join("");
  $("#drawer").classList.add("open"); $("#drawer").setAttribute("aria-hidden", "false");
  $("#scrim").classList.remove("hidden");
  $("#drawer-close").focus();
}
function closeDrawer() {
  $("#drawer").classList.remove("open"); $("#drawer").setAttribute("aria-hidden", "true");
  $("#scrim").classList.add("hidden");
}

// ---- portfolio ----
async function loadPortfolio() {
  $("#pf-table tbody").innerHTML = '<tr><td colspan="9" class="muted">Scoring all clients…</td></tr>';
  try {
    state.portfolio = (await api("/api/portfolio")).rows;
    renderPortfolio();
  } catch (e) {
    $("#pf-table tbody").innerHTML = `<tr><td colspan="9" class="error">${esc(e.message)}</td></tr>`;
  }
}
function sortPortfolio(key) {
  const s = state.sort;
  s.asc = s.key === key ? !s.asc : ["client_name", "tier", "end_date"].includes(key);
  s.key = key;
  renderPortfolio();
}
function renderPortfolio() {
  const { key, asc } = state.sort;
  const q = $("#pf-filter").value.toLowerCase();
  const rows = state.portfolio.filter((r) => `${r.client_id} ${r.client_name}`.toLowerCase().includes(q))
    .sort((a, b) => {
      const x = a[key] ?? -Infinity, y = b[key] ?? -Infinity;
      return (x > y ? 1 : x < y ? -1 : 0) * (asc ? 1 : -1);
    });
  $$("#pf-table th").forEach((th) => { th.classList.toggle("sorted", th.dataset.key === key); th.classList.toggle("asc", th.dataset.key === key && asc); });
  $("#pf-table tbody").innerHTML = rows.map((r) => `<tr data-client="${esc(r.client_name)}">
    <td><b>${esc(r.client_name)}</b><br><span class="muted">${esc(r.client_id)}</span></td>
    <td>${esc(r.tier)}</td><td class="num">${r.arr_eur == null ? '<span class="badge bad">none in force</span>' : fmt(r.arr_eur)}</td>
    <td>${esc(r.end_date || "–")}</td>
    <td class="num"><span class="badge b-${esc(r.risk_level)}">${esc(r.risk_level)} ${r.risk_score}</span></td>
    <td class="muted">${esc(r.top_risk)}</td>
    <td class="num"><span class="badge ${r.growth_level === "high" ? "ok" : r.growth_level === "medium" ? "warn" : ""}">${esc(r.growth_level)} ${r.growth_score}</span></td>
    <td class="muted">${esc(r.top_growth)}</td>
    <td><span class="badge b-${esc(r.confidence)}-conf">${esc(r.confidence)}</span></td></tr>`).join("");
  $$("#pf-table tbody tr").forEach((tr) => tr.addEventListener("click", () => {
    $("#client").value = tr.dataset.client; setTrigger("at_risk"); $("#context").value = "";
    showTab("brief"); generate();
  }));
}

// ---- jobs ----
async function runJob(kind) {
  $("#job-error").textContent = "";
  let id;
  try { id = (await api("/api/jobs", { kind })).id; }
  catch (e) { $("#job-error").textContent = e.message; return; }
  $$("[data-job]").forEach((b) => (b.disabled = true));
  $("#job-results").innerHTML = "";
  const status = $("#job-status"), log = $("#job-log");
  status.className = "badge running"; status.textContent = `${kind}: running`;
  const poll = async () => {
    let job;
    try { job = await api(`/api/jobs/${id}`); } catch (e) { setTimeout(poll, 2000); return; }
    log.textContent = job.output || "Starting…";
    log.scrollTop = log.scrollHeight;
    if (job.status === "running") { setTimeout(poll, 1000); return; }
    status.className = `badge ${job.status === "passed" ? "ok" : "bad"}`;
    status.textContent = `${kind}: ${job.status}`;
    if (job.results_md) $("#job-results").innerHTML = renderMarkdown(job.results_md);
    $$("[data-job]").forEach((b) => (b.disabled = false));
    $("#eval-live").disabled = !(state.meta.providers.groq || state.meta.providers.anthropic);
  };
  poll();
}

init();
