"use strict";

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const FIELDS = [
  ["rate_pct", "Rate %"],
  ["interest", "Interest (₹)"],
  ["principal", "Principal (₹)"],
  ["closing_balance", "Balance (₹)"],
];

let state = {};

// ---- file picking -------------------------------------------------------
const drop = $("drop");
const input = $("files");
function showFiles() {
  $("file-list").textContent = [...input.files].map((f) => f.name).join(" · ");
}
input.addEventListener("change", showFiles);
["dragenter", "dragover"].forEach((e) => drop.addEventListener(e, (ev) => { ev.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((e) => drop.addEventListener(e, (ev) => { ev.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (ev) => { input.files = ev.dataTransfer.files; showFiles(); });

// ---- running a check ----------------------------------------------------
$("form").addEventListener("submit", (ev) => {
  ev.preventDefault();
  if (!input.files.length) { showError("Choose your loan documents first, or try the demo loan."); return; }
  const body = new FormData();
  [...input.files].forEach((f) => body.append("files", f));
  body.append("language", $("language").value);
  start("/api/check", body);
});
$("demo").addEventListener("click", () => {
  const body = new FormData();
  body.append("language", $("language").value);
  start("/api/demo", body);
});

function busy(on) {
  $("check").disabled = on;
  $("demo").disabled = on;
}

function showError(msg) {
  $("error").textContent = msg;
  $("error").classList.remove("hidden");
}

function setStep(stage, status, msg) {
  const el = document.querySelector(`.step[data-stage="${stage}"]`);
  if (!el) return;
  el.classList.remove("running", "done", "failed");
  el.classList.add(status);
  let m = el.querySelector(".msg");
  if (msg) {
    if (!m) { m = document.createElement("p"); m.className = "msg"; el.querySelector("div").appendChild(m); }
    m.textContent = msg;
  } else if (m) { m.remove(); }
}

async function start(url, body) {
  state = {};
  busy(true);
  $("error").classList.add("hidden");
  $("result").classList.add("hidden");
  $("steps").classList.remove("hidden");
  document.querySelectorAll(".step").forEach((s) => { s.classList.remove("running", "done", "failed"); s.querySelector(".msg")?.remove(); });
  let current = "read";
  try {
    const res = await fetch(url, { method: "POST", body });
    if (!res.ok) {
      const detail = await res.json().catch(() => ({}));
      throw new Error(detail.detail || `The server answered ${res.status}`);
    }
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n")) >= 0) {
        const line = buf.slice(0, i).trim();
        buf = buf.slice(i + 1);
        if (!line) continue;
        const ev = JSON.parse(line);
        if (ev.stage !== "error" && ev.stage !== "done") current = ev.stage;
        handle(ev, current);
      }
    }
  } catch (err) {
    setStep(current, "failed");
    showError(err.message);
  } finally {
    busy(false);
  }
}

function handle(ev, current) {
  if (ev.stage === "error") {
    setStep(current, "failed");
    showError(ev.message);
    if (ev.data?.calls) renderCalls(ev.data.calls);
    return;
  }
  if (ev.stage === "done") { renderCalls(ev.data.calls); return; }
  setStep(ev.stage, ev.status, ev.status === "running" ? ev.message : null);
  if (ev.status !== "done") return;
  state[ev.stage] = ev.data;
  if (ev.stage === "read") renderRead(ev.data);
  if (ev.stage === "calculate") renderCalcs(ev.data.calculations);
  if (ev.stage === "compare") { renderCompare(ev.data); $("result").classList.remove("hidden"); }
  if (ev.stage === "explain") renderWords(ev.data);
}

// ---- rendering ----------------------------------------------------------
function renderRead(d) {
  const found = (f) => f === true ? '<span class="tag ok">✓ in file</span>' : f === false ? '<span class="tag no">not found in file</span>' : "";
  let html = '<table class="kv">';
  for (const t of d.loan_terms) {
    html += `<tr><td>${esc(t.name)}</td><td>${esc(t.value)} ${found(t.found_in_file)}<br><span class="fine">${esc(t.document)}, page ${esc(t.page)}</span></td></tr>`;
  }
  html += "</table>";
  for (const n of d.notices) html += `<div class="notice"><b>Notice</b> (${esc(n.document)}, page ${esc(n.page)}): ${esc(n.text)}</div>`;
  if (d.unreadable?.length) html += `<p class="fine">Not read with certainty: ${d.unreadable.map(esc).join("; ")}</p>`;
  html += `<p class="fine">${d.instalments} instalment rows read. ${d.text_layer ? "Each value was checked against the PDF’s own text." : "No text layer to check against (a photo or scan): check the values above."}</p>`;
  $("terms").innerHTML = html;
}

function renderCalcs(calcs) {
  $("calcs").innerHTML = calcs.map((c) => `
    <div class="calc">
      <h3>Calculation ${esc(c.label)} <span class="fine">· ${esc(c.model)}</span></h3>
      <p>${esc(c.method)}</p>
      ${c.assumptions.length ? `<b>Assumptions</b><ul>${c.assumptions.map((a) => `<li>${esc(a)}</li>`).join("")}</ul>` : ""}
      ${c.missing.length ? `<b>Missing from the documents</b><ul>${c.missing.map((a) => `<li>${esc(a)}</li>`).join("")}</ul>` : ""}
      <pre class="code">${esc(c.code)}</pre>
    </div>`).join("");
}

function renderCompare(d) {
  const s = d.summary;
  const v = $("verdict");
  if (s.verdict === "differences") {
    v.className = "verdict bad";
    v.innerHTML = `<div class="big">₹${esc(s.extra_interest)}<small>extra interest charged</small></div>
      <div><h2>The bank’s figures differ from your loan terms</h2>
      <p>${s.rows_with_difference.length} instalment(s) differ, starting ${esc(s.first_difference_date)}.
      ${s.balance_gap ? `Your outstanding balance is overstated by ₹${esc(s.balance_gap)}.` : ""}
      Both independent calculations agree on every corrected figure.</p></div>`;
  } else if (s.verdict === "all_match") {
    v.className = "verdict good";
    v.innerHTML = `<div class="big">✓<small>all figures match</small></div><div><h2>Your statement follows your loan terms</h2>
      <p>Every instalment matches both independent calculations to the paisa.</p></div>`;
  } else {
    v.className = "verdict unsure";
    v.innerHTML = `<div class="big">?<small>not settled</small></div><div><h2>Some figures could not be confirmed</h2>
      <p>${s.counts.unconfirmed} figure(s) where the two calculations disagree and ${s.counts.unreadable} that could not be read or computed. They are shown with both figures below; nothing is settled by picking one.</p></div>`;
  }

  const used = FIELDS.filter(([f]) => d.rows.some((r) => r.cells[f]));
  let html = `<tr><th>#</th><th>Due date</th>${used.map(([, l]) => `<th>${l}</th>`).join("")}</tr>`;
  for (const r of d.rows) {
    const diff = Object.values(r.cells).some((c) => c.status === "difference");
    html += `<tr class="${diff ? "diff" : ""}"><td>${r.n}</td><td>${esc(r.due_date)}</td>`;
    for (const [f] of used) {
      const c = r.cells[f];
      if (!c) { html += "<td></td>"; continue; }
      if (c.status === "match") html += `<td>${esc(c.bank)}</td>`;
      else if (c.status === "difference") {
        const gap = String(c.gap).startsWith("-") ? `−${c.gap.slice(1)}` : `+${c.gap}`;
        html += `<td><span class="bank">${esc(c.bank)}</span><span class="ours">${esc(c.ours)}</span><span class="gap">bank ${esc(gap)}</span></td>`;
      }
      else if (c.status === "unconfirmed") html += `<td>${esc(c.bank)}<span class="unconfirmed">not confirmed: ${esc(c.first)} / ${esc(c.second)}</span></td>`;
      else html += `<td>${esc(c.bank ?? "")}<span class="unconfirmed">could not be checked</span></td>`;
    }
    html += "</tr>";
  }
  $("sched").innerHTML = html;
}

function renderWords(w) {
  $("tab-explanation").innerHTML = `<h3>${esc(w.headline)}</h3><p>${esc(w.explanation)}</p>
    ${w.next_steps?.length ? `<b>What you can do</b><ul>${w.next_steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>` : ""}`;
  $("letter").textContent = w.letter || "Nothing to raise with the bank.";
}

function renderCalls(calls) {
  if (!calls?.length) return;
  let html = '<table class="kv"><tr><td><b>Job</b></td><td><b>Model · seconds · tokens in / out / thinking</b></td></tr>';
  for (const c of calls) html += `<tr><td>${esc(c.job)}</td><td>${esc(c.model)} · ${esc(c.seconds)}s · ${esc(c.input_tokens ?? "?")} / ${esc(c.output_tokens ?? "?")} / ${esc(c.thought_tokens ?? "?")}</td></tr>`;
  $("calls").innerHTML = html + "</table>";
}

document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => {
  document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === t));
  $("tab-explanation").classList.toggle("hidden", t.dataset.tab !== "explanation");
  $("tab-letter").classList.toggle("hidden", t.dataset.tab !== "letter");
}));
$("copy-letter").addEventListener("click", () => navigator.clipboard.writeText($("letter").textContent));
