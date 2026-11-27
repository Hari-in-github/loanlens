"use strict";

// LoanLens web app: a list of checks, three views (#new, #check/<id>, #how), one stream per check.
// The screen speaks the borrower's language; the agents behind it are described in the README.

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const icon = (name, cls = "") => `<svg class="${cls}" aria-hidden="true"><use href="#i-${name}"/></svg>`;
const secs = (ms) => `${Math.max(0, Math.round(ms / 1000))}s`;
const now = () => performance.now();
const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)");

const FIELDS = [["rate_pct", "Rate %"], ["interest", "Interest (₹)"], ["principal", "Principal (₹)"], ["closing_balance", "Balance (₹)"]];
const STAGES = ["read", "rates", "calculate", "compare", "explain"];
// where each step sits on the progress bar, and how long it usually takes (seconds)
const BAR = { read: [0, 32, 25], rates: [32, 48, 16], calculate: [48, 87, 22], compare: [87, 89, 1], explain: [89, 100, 12] };
const SAMPLE_TITLES = { home: "Example: home loan, 2025", personal: "Example: personal loan, 2025",
  car: "Example: car loan, 2025" };
const ALLOWED = ["application/pdf", "image/png", "image/jpeg", "image/webp"];
const MAX_FILES = 5;
const MAX_BYTES = 15 * 1024 * 1024;

const state = { checks: [], view: "new", activeId: null, files: [] };
const active = () => state.checks.find((c) => c.id === state.activeId);

// ================================================================ routing
function route() {
  const [view, id] = location.hash.replace(/^#/, "").split("/");
  if (view === "check" && state.checks.some((c) => c.id === Number(id))) {
    state.view = "check";
    state.activeId = Number(id);
  } else {
    state.view = view === "how" ? "how" : "new";
  }
  document.querySelectorAll(".view").forEach((v) => { v.hidden = v.dataset.view !== state.view; });
  document.querySelectorAll(".nav-item").forEach((n) => {
    if (n.dataset.nav === state.view) n.setAttribute("aria-current", "page");
    else n.removeAttribute("aria-current");
  });
  renderList();
  renderTopbar();
  if (state.view === "check") renderCheck(active(), true);
  $("content").scrollTop = 0;
}
window.addEventListener("hashchange", route);
document.addEventListener("click", (ev) => {
  const nav = ev.target.closest("[data-nav]");
  if (nav) { ev.preventDefault(); location.hash = nav.dataset.nav; }
  const item = ev.target.closest("[data-check]");
  if (item) location.hash = `check/${item.dataset.check}`;
});

function renderTopbar() {
  const c = active();
  if (state.view === "check" && c) {
    $("crumb").textContent = `Checked at ${c.created.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} · ${c.language}`;
    $("page-title").textContent = c.title;
    $("topbar-actions").innerHTML = `${c.comparison ? `<button type="button" class="btn btn-ghost" data-action="report">${icon("doc")}Report (PDF)</button>` : ""}
      ${c.words?.letter ? `<button type="button" class="btn btn-ghost" data-action="download-letter">${icon("download")}Letter</button>` : ""}
      <button type="button" class="btn btn-secondary" data-nav="new">${icon("plus")}New check</button>`;
  } else if (state.view === "how") {
    $("crumb").textContent = "LoanLens";
    $("page-title").textContent = "How it works";
    $("topbar-actions").innerHTML = "";
  } else {
    $("crumb").textContent = "LoanLens";
    $("page-title").textContent = "New check";
    $("topbar-actions").innerHTML = "";
  }
}

// ================================================================ sidebar list
function checkStatus(c) {
  if (c.status === "running") return { dot: "running", text: `Checking · ${secs(now() - c.t0)}` };
  if (c.status === "failed" && !c.comparison) return { dot: "failed", text: "Couldn’t finish" };
  const s = c.comparison?.summary;
  if (!s) return { dot: "", text: "Done" };
  if (s.verdict === "differences") {
    return { dot: "bad", text: s.total_over !== "0.00" ? `₹${s.total_over} overcharged` : "Doesn’t match your terms" };
  }
  if (s.verdict === "all_match") return { dot: "good", text: "Everything matches" };
  return { dot: "running", text: "Needs a closer look" };
}

function renderList() {
  if (!state.checks.length) { $("check-list").innerHTML = '<li class="check-empty">No checks yet</li>'; return; }
  $("check-list").innerHTML = state.checks.map((c) => {
    const st = checkStatus(c);
    const current = state.view === "check" && c.id === state.activeId ? ' aria-current="page"' : "";
    return `<li><button type="button" class="check-item" data-check="${c.id}"${current}>
      <span class="status-dot ${st.dot}"></span><span class="t">${esc(c.title)}</span><span class="s" data-status="${c.id}">${esc(st.text)}</span></button></li>`;
  }).join("");
}

// ================================================================ files
function fmtSize(n) { return n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`; }
function formError(msg) { $("form-error").textContent = msg; $("form-error").hidden = !msg; }

function addFiles(list) {
  const problems = [];
  for (const f of list) {
    if (!ALLOWED.includes(f.type)) { problems.push(`${f.name} isn’t a PDF or a photo`); continue; }
    if (f.size > MAX_BYTES) { problems.push(`${f.name} is larger than 15 MB`); continue; }
    if (state.files.length >= MAX_FILES) { problems.push(`you can add up to ${MAX_FILES} files`); break; }
    if (!state.files.some((x) => x.name === f.name && x.size === f.size)) state.files.push(f);
  }
  renderFiles();
  formError(problems.length ? problems.join("; ") + "." : "");
}

function renderFiles() {
  $("file-list").innerHTML = state.files.map((f, i) => `
    <li class="file-item">${icon("file", "ico")}<span class="name">${esc(f.name)}</span><span class="size">${fmtSize(f.size)}</span>
      <button type="button" data-remove="${i}" aria-label="Remove ${esc(f.name)}">${icon("x")}</button></li>`).join("");
}

$("file-list").addEventListener("click", (ev) => {
  const btn = ev.target.closest("[data-remove]");
  if (!btn) return;
  state.files.splice(Number(btn.dataset.remove), 1);
  renderFiles();
});
$("files").addEventListener("change", (ev) => { addFiles([...ev.target.files]); ev.target.value = ""; });
const drop = $("drop");
["dragenter", "dragover"].forEach((e) => drop.addEventListener(e, (ev) => { ev.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((e) => drop.addEventListener(e, (ev) => { ev.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (ev) => addFiles([...ev.dataTransfer.files]));

// ================================================================ running a check
$("form").addEventListener("submit", (ev) => {
  ev.preventDefault();
  if (!state.files.length) { formError("Add your loan terms and your repayment statement first, or try the example."); return; }
  const body = new FormData();
  state.files.forEach((f) => body.append("files", f));
  body.append("language", $("language").value);
  body.append("password", $("password").value);
  const title = state.files.length > 1 ? `${state.files[0].name} +${state.files.length - 1}` : state.files[0].name;
  formError("");
  // the files stay until the server accepts them, so a wrong password needs no re-upload
  startCheck(title, "/api/check", body, () => { state.files = []; renderFiles(); $("password").value = ""; $("pw").open = false; });
});
document.querySelectorAll("[data-sample]").forEach((btn) => btn.addEventListener("click", () => {
  const body = new FormData();
  body.append("language", $("language").value);
  body.append("sample", btn.dataset.sample);
  startCheck(SAMPLE_TITLES[btn.dataset.sample], "/api/demo", body);
}));

function startCheck(title, url, body, accepted) {
  const c = {
    id: state.checks.length + 1, title, language: $("language").value, created: new Date(), status: "running", t0: now(),
    stages: Object.fromEntries(STAGES.map((s) => [s, { status: "" }])), current: "read",
  };
  state.checks.unshift(c);
  location.hash = `check/${c.id}`;
  stream(c, url, body, accepted);
}

async function stream(c, url, body, accepted) {
  try {
    const res = await fetch(url, { method: "POST", body });
    if (!res.ok) {  // the server refused the request and says why, in words meant for the borrower
      const detail = await res.json().catch(() => ({}));
      fail(c, typeof detail.detail === "string" ? detail.detail : `The server answered ${res.status}.`, "read", "rejected");
      return;
    }
    if (accepted) accepted();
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
        if (line) apply(c, JSON.parse(line));
      }
    }
    if (c.status === "running") fail(c, "The connection closed before the check finished.", null, "network");
  } catch (err) {
    fail(c, err.message, null, "network");
  }
}

function fail(c, detail, stage, kind) {
  const failed = stage || c.current;
  Object.assign(c.stages[failed], { status: "failed", t1: now() });
  Object.assign(c, { status: "failed", t1: now(), failedStage: kind || failed, errorDetail: detail });
  update(c);
}

function apply(c, ev) {
  if (ev.stage === "error") { c.timedOut = !!ev.timeout; fail(c, ev.message, ev.failed); return; }
  if (ev.retry) { c.readAgain = true; update(c); return; }
  if (ev.stage === "done") { c.status = "done"; c.t1 = now(); update(c); return; }
  const st = c.stages[ev.stage];
  c.current = ev.stage;
  if (ev.status === "running") Object.assign(st, { status: "running", t0: now() });
  if (ev.status === "done") {
    Object.assign(st, { status: "done", t1: now() });
    if (ev.stage === "read") { c.read = ev.data; c.title = titleFrom(ev.data) || c.title; }
    if (ev.stage === "rates") c.rates = ev.data;
    if (ev.stage === "compare") { c.comparison = ev.data; c.justCompared = true; }
    if (ev.stage === "explain") c.words = ev.data;
  }
  update(c);
}

function findTerm(read, re, not) {
  return read.loan_terms.find((t) => re.test(t.name) && !(not && not.test(t.name)))?.value;
}

function titleFrom(read) {
  return [findTerm(read, /lender|bank/i, /account|branch/i), findTerm(read, /account/i)].filter(Boolean).join(" · ");
}

function update(c) {
  renderList();
  if (state.view === "check" && state.activeId === c.id) { renderTopbar(); renderCheck(c); }
}

// one clock for every running check: the sidebar and the active status card
setInterval(() => {
  for (const c of state.checks) {
    if (c.status !== "running") continue;
    const el = document.querySelector(`[data-status="${c.id}"]`);
    if (el) el.textContent = checkStatus(c).text;
    if (state.view === "check" && state.activeId === c.id) renderStatus(c);
  }
}, 400);

// ================================================================ rendering one check
function renderCheck(c, fresh = false) {
  if (!c) return;
  if (fresh) c.justCompared = false;  // returning to a finished check: no replayed animations
  renderStatus(c);
  renderError(c);
  renderVerdict(c);
  renderConsistency(c);
  renderKpis(c);
  renderLoan(c);
  $("panel-schedule").innerHTML = scheduleHtml(c);
  $("panel-explain").innerHTML = explainHtml(c);
  $("panel-letter").innerHTML = letterHtml(c);
  $("panel-terms").innerHTML = termsHtml(c);
  c.justCompared = false;
}

function progress(c) {
  if (c.status === "done") return 100;
  let pos = 0;
  for (const s of STAGES) {
    const st = c.stages[s];
    const [start, end, expected] = BAR[s];
    if (st.status === "done") pos = end;
    else if (st.status === "running" || st.status === "failed") {
      const frac = 1 - Math.exp(-((st.t1 || now()) - st.t0) / 1000 / expected);
      pos = start + (end - start) * 0.95 * frac;
    }
  }
  return pos;
}

function renderStatus(c) {
  const card = $("status-card");
  const n = c.read?.instalments;
  const words = {
    read: c.readAgain ? ["Reading your documents again", "Nothing clear came back the first time, so we’re reading once more"]
      : ["Reading your documents", "Finding your loan terms, every instalment and every charge"],
    rates: ["Checking published interest rates", "If your rate follows the RBI repo rate, we look up every change on RBI’s website"],
    calculate: [n ? `Working out all ${n} instalments` : "Working out every instalment",
      "From your loan terms alone, twice, independently"],
    compare: ["Comparing with your bank’s figures", "Every figure, to the paisa"],
    explain: ["Writing your summary", `In ${c.language}, with a letter you can send to your bank`],
  };
  card.classList.toggle("complete", c.status === "done");
  card.classList.toggle("failed", c.status === "failed");
  let title, sub, ico;
  if (c.status === "done") {
    [title, sub, ico] = ["Check complete", `Finished in ${secs(c.t1 - c.t0)}`, `<span class="status-ico ok">${icon("check")}</span>`];
  } else if (c.status === "failed") {
    [title, sub, ico] = ["The check stopped", `After ${secs(c.t1 - c.t0)}`, `<span class="status-ico bad">${icon("alert")}</span>`];
  } else {
    [title, sub] = words[c.current] || words.read;
    ico = '<span class="status-ico"><span class="spinner"></span></span>';
  }
  if ($("status-ico").dataset.key !== c.status) {
    $("status-ico").outerHTML = ico.replace('class="status-ico', `id="status-ico" data-key="${c.status}" class="status-ico`);
  }
  $("status-title").textContent = title;
  $("status-sub").textContent = sub;
  $("status-time").textContent = c.status === "running" ? secs(now() - c.t0) : "";
  $("progress-bar").style.width = `${progress(c)}%`;
  document.querySelectorAll("#mini-steps li").forEach((li) => { li.className = c.stages[li.dataset.stage].status; });
}

const FRIENDLY = {
  read: "We couldn’t find the instalments in these documents. Upload your loan terms together with your repayment statement, and make sure every page is clear.",
  rates: "We couldn’t check the published interest rates this time. Please try again in a moment.",
  calculate: "We couldn’t work out this loan from its terms this time. Please try again in a moment.",
  compare: "We couldn’t work out this loan from its terms this time. Please try again in a moment.",
  explain: "Your result is ready, but we couldn’t write the summary this time. You can run the check again for it.",
  network: "We lost the connection before the check finished. Please try again.",
};

function renderError(c) {
  $("error").hidden = c.status !== "failed";
  if (c.status !== "failed") return;
  const rejected = c.failedStage === "rejected";
  $("error-title").textContent = rejected ? "We couldn’t start this check"
    : c.failedStage === "explain" ? "The summary couldn’t be written" : "We couldn’t finish this check";
  $("error-text").textContent = rejected ? c.errorDetail
    : c.timedOut ? "This check took much longer than usual, so we stopped it. Please try again in a few minutes."
    : FRIENDLY[c.failedStage] || FRIENDLY.network;
  $("error-detail").textContent = c.errorDetail || "";
  document.querySelector(".error-details").hidden = rejected;
}

function renderVerdict(c) {
  const slot = $("verdict-slot");
  const s = c.comparison?.summary;
  if (!s) { slot.innerHTML = ""; return; }  // the status card above is the one place that says "working"
  const total = c.comparison.rows.filter((r) => r.kind !== "prepayment").length;  // a prepayment is not an instalment
  const nCharges = (c.comparison.charges || []).length;
  const anim = c.justCompared ? " appear" : "";
  if (s.verdict === "differences") {
    const over = s.total_over && s.total_over !== "0.00";
    const headline = over ? `Your bank charged ₹${esc(s.total_over)} more than your loan terms allow`
      : s.interest_direction === "under" ? "Your bank charged less interest than your loan terms say"
      : "Your bank’s figures don’t match your loan terms";
    const parts = [];
    if (s.rows_with_difference.length) {
      parts.push(`${s.rows_with_difference.length} of ${total} instalments are wrong, starting ${esc(s.first_difference_date)}`);
    }
    if (s.prepayments_with_difference?.length) {
      parts.push("the balance after your part-prepayment is wrong");
    }
    if (s.charges_with_difference.length) {
      parts.push(`${s.charges_with_difference.length} of ${nCharges} charges aren’t allowed by your terms`);
    }
    const cuts = c.rates?.used && c.rates.changes?.length
      ? ` Your rate is linked to the ${esc(c.rates.benchmark || "published benchmark")}, which changed ${c.rates.changes.length === 1 ? "once" : `${c.rates.changes.length} times`} in this period, as published by its source.` : "";
    slot.innerHTML = `<div class="verdict bad${anim}"><span class="v-ico">${icon("alert")}</span><div>
      <h3>${headline}</h3>
      <p>${parts.join(", and ")}.${cuts} We worked everything out twice, independently, and both agree.</p></div></div>`;
  } else if (s.verdict === "all_match") {
    slot.innerHTML = `<div class="verdict good${anim}"><span class="v-ico">${icon("check")}</span><div>
      <h3>Your statement follows your loan terms</h3><p>All ${total} instalments${nCharges ? ` and ${nCharges} charges` : ""} match, to the paisa.</p></div></div>`;
  } else {
    slot.innerHTML = `<div class="verdict unsure${anim}"><span class="v-ico">${icon("info")}</span><div>
      <h3>Some figures need a closer look</h3><p>For ${s.counts.unconfirmed + s.counts.unreadable} figure(s) we couldn’t be sure. They are
      marked below; please check them against your statement.</p></div></div>`;
  }
}

// rows where the bank's own figures don't add up (checked by code as soon as the documents are read)
function renderConsistency(c) {
  const issues = c.read?.consistency || [];
  const second = c.read?.second_reading;
  const disputes = second?.disputes || [];
  let twoWays = "";
  if (second && (!second.matched || disputes.length)) {  // a photo or a scan, read twice
    twoWays = `<div class="consistency">${icon("doc")}<div><b>We read ${second.matched ? "some figures" : "your statement"} two different ways</b>
      ${second.matched ? `<ul>${disputes.slice(0, 6).map((d) => `<li>${esc(d.where)}, ${esc(d.figure)}: ${esc(d.first ?? "nothing")} or ${esc(d.second ?? "nothing")}</li>`).join("")}</ul>
        ${disputes.length > 6 ? `<p>And ${disputes.length - 6} more.</p>` : ""}` : `<p>${esc(second.note || "")}</p>`}
      <p>Your file is a photo or a scan, so we read it twice, independently. Where the two readings differ we don’t use the figure; please check it on your paper statement.</p></div></div>`;
  }
  if (!issues.length) { $("consistency-slot").innerHTML = twoWays; return; }
  const verified = issues.every((i) => i.verified);
  const title = verified ? "Your statement doesn’t add up on its own figures"
    : "Some figures may have been misread, or don’t add up";
  const note = verified
    ? "These figures are printed in your statement exactly as shown, so the statement itself is inconsistent. Ask your bank to explain these rows."
    : "We couldn’t check these figures against your file’s text (a photo or a scan). Please compare them with your paper statement.";
  const shown = issues.slice(0, 5);
  $("consistency-slot").innerHTML = twoWays + `<div class="consistency">${icon("calc")}<div><b>${title}</b>
    <ul>${shown.map((i) => `<li>Instalment ${esc(i.n)}${i.due_date ? ` (${esc(i.due_date)})` : ""}: ${esc(i.says)}.</li>`).join("")}</ul>
    ${issues.length > shown.length ? `<p>And ${issues.length - shown.length} more.</p>` : ""}<p>${note}</p></div></div>`;
}

function rowNote(c, n) {
  const notes = [];
  if ((c.read?.consistency || []).some((i) => i.n === n)) notes.push("doesn’t add up");
  if ((c.read?.second_reading?.disputes || []).some((d) => d.where === `Instalment ${n}`)) notes.push("read two ways");
  return notes.map((t) => `<span class="cell-unconfirmed">${t}</span>`).join("");
}

function dateCell(r) {  // a part-prepayment is marked as one; it is not an instalment
  return `<td class="l">${esc(r.due_date)}${r.kind === "prepayment" ? '<span class="row-kind">Part-prepayment</span>' : ""}</td>`;
}

function renderKpis(c) {
  const s = c.comparison?.summary;
  if (!s) {
    $("kpis").innerHTML = c.status === "failed" ? "" : Array(4).fill(
      '<div class="card kpi skeleton"><span class="sk" style="width:60%"></span><span class="sk value"></span><span class="sk" style="width:80%"></span></div>').join("");
    return;
  }
  const total = c.comparison.rows.filter((r) => r.kind !== "prepayment").length;  // a prepayment is not an instalment
  const diff = s.verdict === "differences";
  const sure = !s.counts.unconfirmed && !s.counts.unreadable;
  const abs = (v) => String(v || "0.00").replace(/^-/, "");
  const kpi = (tone, label, value, sub, count) => `<div class="card kpi ${tone}${c.justCompared ? " appear" : ""}"><div class="label">${label}</div>
    <div class="value"${count ? ` data-count="${esc(count)}"` : ""}>${value}</div><div class="sub">${sub}</div></div>`;
  const low = String(s.balance_gap || "").startsWith("-");
  const nCharges = (c.comparison.charges || []).length;
  const over = s.total_over && s.total_over !== "0.00";
  const interestPart = s.interest_direction === "over" ? `Interest ₹${esc(s.extra_interest)}` : "";
  const chargesPart = s.charges_over !== "0.00" ? `charges ₹${esc(s.charges_over)}` : "";
  const first = over
    ? kpi("bad", "Total overcharged", `₹${esc(s.total_over)}`, [interestPart, chargesPart].filter(Boolean).join(" · ") || "More than your loan terms allow", s.total_over)
    : s.interest_direction === "under"
      ? kpi("", "Interest charged below terms", `₹${esc(abs(s.extra_interest))}`, "Less than your loan terms say", abs(s.extra_interest))
      : kpi("ok", "Total overcharged", "₹0.00", "No overcharge found");
  // the balance card says "couldn't confirm" when the last balance was not checked: never a reassuring ₹0.00
  const balance = s.balance_status === "match" || s.balance_status === "difference"
    ? kpi(s.balance_gap ? "bad" : "ok", low ? "Loan balance too low by" : "Loan balance too high by", `₹${esc(abs(s.balance_gap))}`,
        "What you still owe, as the bank shows it", s.balance_gap ? abs(s.balance_gap) : "")
    : kpi("", "Loan balance", '<span class="word">Couldn’t confirm</span>', s.balance_status === "unconfirmed"
        ? "Our two calculations differ on your last balance" : "Your last balance couldn’t be read or worked out");
  $("kpis").innerHTML = [
    first,
    balance,
    kpi(diff ? "bad" : "ok", "Instalments affected", `${s.rows_with_difference.length} <small>of ${total}</small>`,
      [s.first_difference_date ? `From ${esc(s.first_difference_date)}` : "None",
        nCharges ? `${s.charges_with_difference.length} of ${nCharges} charges not allowed` : ""].filter(Boolean).join(" · ")),
    kpi(sure ? "ok" : "", "Double-checked", sure ? "Yes" : "Partly", sure ? "Worked out twice; both agree" : "Some figures couldn’t be confirmed"),
  ].join("");
  if (c.justCompared && !reduceMotion.matches) document.querySelectorAll("#kpis [data-count]").forEach(countUp);
}

function countUp(el) {
  const text = el.dataset.count;
  const target = Number(text.replace(/,/g, ""));
  if (!target) return;
  const t0 = now();
  const tick = () => {
    const p = Math.min(1, (now() - t0) / 900);
    const v = target * (1 - Math.pow(1 - p, 3));
    el.textContent = p < 1 ? `₹${v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : `₹${text}`;
    if (p < 1) requestAnimationFrame(tick);
  };
  tick();
}

function renderLoan(c) {
  if (!c.read) {
    $("loan-card").innerHTML = c.status === "failed" ? "" : `<h2>Your loan</h2><span class="sk" style="width:70%"></span><span class="sk"></span>
      <span class="sk" style="width:55%"></span><span class="sk" style="width:80%"></span><span class="sk" style="width:65%"></span>`;
    $("loan-card").hidden = c.status === "failed";
    $("notice-card").innerHTML = "";
    $("rates-card").innerHTML = "";
    return;
  }
  $("loan-card").hidden = false;
  const picks = [
    ["Lender", /lender|bank/i, /account|branch/i], ["Loan amount", /sanction|loan amount|disburs/i],
    ["Interest rate", /rate of interest|interest rate/i, /type|reset|method/i], ["EMI", /\bemi\b|equated|instal?ment amount/i],
    ["Loan term", /^(loan )?term\b|tenure/i], ["Account", /account/i],
  ];
  let facts = picks.map(([label, re, not]) => [label, findTerm(c.read, re, not)]).filter(([, v]) => v);
  if (!facts.length) facts = c.read.loan_terms.slice(0, 5).map((t) => [t.name, t.value]);
  $("loan-card").innerHTML = `<h2>Your loan</h2><dl class="facts">${facts.map(([k, v]) =>
    `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>`;
  $("notice-card").innerHTML = c.read.notices.map((n) => `<div class="notice-card"><b>${icon("bell")}Notice in your statement</b>
    <p>${esc(n.text)}</p></div>`).join("");
  renderRates(c);
}

function fmtDate(iso) {
  const d = new Date(`${iso}T00:00:00`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

function renderRates(c) {
  const r = c.rates;
  if (!r) {
    $("rates-card").innerHTML = c.stages.rates.status === "running"
      ? `<div class="card rail-card"><h2>Published interest rates</h2><span class="sk" style="width:80%"></span><span class="sk" style="width:60%"></span></div>` : "";
    return;
  }
  if (!r.applies) { $("rates-card").innerHTML = ""; return; }  // a fixed rate: nothing to look up
  if (!r.used) {
    $("rates-card").innerHTML = `<div class="card rail-card"><h2>Published interest rates</h2><p class="rates-note">${esc(r.reason)}</p></div>`;
    return;
  }
  const host = (u) => { try { return new URL(u).hostname; } catch { return ""; } };
  const bySite = new Map();  // one link per site, with how many of its pages the search used
  r.sources.forEach((s) => {
    const site = s.title || host(s.uri) || "source";
    if (!bySite.has(site)) bySite.set(site, { uri: s.uri, pages: 0 });
    bySite.get(site).pages += 1;
  });
  const sources = [...bySite].slice(0, 4).map(([site, v]) =>
    `<a href="${esc(v.uri)}" target="_blank" rel="noopener noreferrer">${esc(site)}</a>${v.pages > 1 ? ` (${v.pages} pages)` : ""}`);
  $("rates-card").innerHTML = `<div class="card rail-card rates">
    <h2>${esc(r.benchmark || "Published benchmark rate")}</h2>
    <p class="rates-note">Your rate is linked to this published rate. We looked up every change with Google Search.</p>
    <ol class="rate-steps">
      ${r.value_at_start?.rate ? `<li><span>${r.value_at_start.date ? `On ${esc(fmtDate(r.value_at_start.date))}` : "At the start"}</span><b>${esc(r.value_at_start.rate)}%</b></li>` : ""}
      ${r.changes.map((ch) => `<li class="change"><span>${esc(fmtDate(ch.announced_on))}</span><b>${esc(ch.new_rate)}%</b></li>`).join("")}
    </ol>
    <p class="rates-src">Sources: ${sources.join(" · ") || "none"}</p></div>`;
}

function scheduleHtml(c) {
  if (!c.read) {
    if (c.status === "failed") return '<div class="placeholder">No instalments to show.</div>';
    return `<p class="panel-note">Your instalments will appear here as soon as your documents are read.</p>
      ${Array(6).fill('<span class="sk"></span>').join("")}`;
  }
  const d = c.comparison;
  if (!d) {
    const rows = c.read.statement || [];
    const used = FIELDS.filter(([f]) => rows.some((r) => r[f]));
    return `<p class="panel-note">Your bank’s figures, as printed on your statement. We’re checking each one now.</p>
      <div class="table-scroll"><table class="data-table"><thead><tr><th class="l">#</th><th class="l">Due date</th>
      ${used.map(([, l]) => `<th>${l}</th>`).join("")}<th class="l">Status</th></tr></thead><tbody>
      ${rows.map((r) => `<tr><td class="l">${esc(r.n)}</td>${dateCell(r)}${used.map(([f]) => `<td>${esc(r[f])}</td>`).join("")}
        <td class="l">${c.status === "failed" ? '<span class="pill pill-muted">Not checked</span>'
          : '<span class="pill pill-wait">Checking…</span>'}${rowNote(c, r.n)}</td></tr>`).join("")}</tbody></table></div>${chargesHtml(c)}`;
  }
  const used = FIELDS.filter(([f]) => d.rows.some((r) => r.cells[f]));
  let html = `<p class="panel-note">Where a figure is wrong, the bank’s figure is crossed out and the correct one is shown below it.</p>
    <div class="table-scroll"><table class="data-table${c.justCompared && !reduceMotion.matches ? " reveal" : ""}"><thead><tr><th class="l">#</th><th class="l">Due date</th>
    ${used.map(([, l]) => `<th>${l}</th>`).join("")}<th class="l">Status</th></tr></thead><tbody>`;
  d.rows.forEach((r, i) => {
    const statuses = Object.values(r.cells).map((x) => x.status);
    const isDiff = statuses.includes("difference");
    html += `<tr class="${isDiff ? "diff" : ""}" style="--i:${i}"><td class="l">${r.n}</td>${dateCell(r)}`;
    for (const [f] of used) {
      const x = r.cells[f];
      if (!x) { html += "<td></td>"; continue; }
      if (x.status === "match") html += `<td>${esc(x.bank)}</td>`;
      else if (x.status === "difference") {
        const gap = String(x.gap).startsWith("-") ? `${x.gap.slice(1)} less` : `${x.gap} more`;
        html += `<td><span class="cell-bank" title="Your bank’s figure">${esc(x.bank)}</span><span class="cell-ours" title="What it should be">${esc(x.ours)}</span><span class="cell-gap">bank: ${esc(gap)}</span></td>`;
      } else if (x.status === "unconfirmed") html += `<td>${esc(x.bank)}<span class="cell-unconfirmed">couldn’t confirm</span></td>`;
      else html += `<td>${esc(x.bank ?? "")}<span class="cell-unconfirmed">couldn’t check</span></td>`;
    }
    const over = r.cells.interest?.status === "difference" && !String(r.cells.interest.gap).startsWith("-");
    const pill = isDiff ? `<span class="pill pill-bad">${over ? "Overcharged" : "Doesn’t match"}</span>`
      : statuses.includes("unconfirmed") ? '<span class="pill pill-info">Couldn’t confirm</span>'
      : statuses.includes("unreadable") ? '<span class="pill pill-muted">Couldn’t check</span>'
      : `<span class="pill pill-ok">${icon("check")}Correct</span>`;
    html += `<td class="l">${pill}${rowNote(c, r.n)}</td></tr>`;
  });
  return html + `</tbody></table></div>${chargesHtml(c)}`;
}

function chargesHtml(c) {
  const compared = c.comparison?.charges;
  const printed = c.read?.charges || [];
  if (!printed.length) return "";
  let html = `<h3 class="sub-head">Fees and charges</h3><div class="table-scroll"><table class="data-table${c.justCompared && !reduceMotion.matches ? " reveal" : ""}">
    <thead><tr><th class="l">Date</th><th class="l">Charge</th><th>Charged (₹)</th><th>Your terms allow (₹)</th><th class="l">Status</th></tr></thead><tbody>`;
  if (!compared) {
    html += printed.map((ch) => `<tr><td class="l">${esc(ch.date)}</td><td class="l">${esc(ch.description)}</td><td>${esc(ch.amount)}</td>
      <td></td><td class="l">${c.status === "failed" ? '<span class="pill pill-muted">Not checked</span>' : '<span class="pill pill-wait">Checking…</span>'}</td></tr>`).join("");
    return html + "</tbody></table></div>";
  }
  compared.forEach((ch, i) => {
    const bad = ch.status === "difference";
    const pill = bad ? `<span class="pill pill-bad">${ch.allowed === "0.00" ? "Not allowed" : "Too high"}</span>`
      : ch.status === "match" ? `<span class="pill pill-ok">${icon("check")}Allowed</span>`
      : ch.status === "unconfirmed" ? '<span class="pill pill-info">Couldn’t confirm</span>' : '<span class="pill pill-muted">Couldn’t check</span>';
    html += `<tr class="${bad ? "diff" : ""}" style="--i:${i}"><td class="l">${esc(ch.date)}</td>
      <td class="l charge-name">${esc(ch.description)}${ch.reason && ch.status !== "unreadable" ? `<span class="source">${esc(ch.reason)}</span>` : ""}</td>
      <td>${bad ? `<span class="cell-bank">${esc(ch.bank)}</span>` : esc(ch.bank ?? "")}</td>
      <td>${bad ? `<span class="cell-ours">${esc(ch.allowed)}</span>` : esc(ch.allowed ?? "")}</td><td class="l">${pill}</td></tr>`;
  });
  return html + "</tbody></table></div>";
}

function waitingFor(c, text) {
  if (c.status === "failed") return '<div class="placeholder">Not available for this check.</div>';
  return `<p class="panel-note">${esc(text)}</p>
    <span class="sk" style="width:55%;height:18px"></span><span class="sk"></span><span class="sk"></span><span class="sk" style="width:85%"></span>
    <span class="sk"></span><span class="sk" style="width:70%"></span>`;
}

function explainHtml(c) {
  const w = c.words;
  if (!w) return waitingFor(c, c.comparison ? `Writing your summary in ${c.language}…` : "Your summary will be written once the check is done.");
  const paras = String(w.explanation || "").split(/\n\s*\n|\n/).filter((p) => p.trim());
  return `<div class="explain"><h3>${esc(w.headline)}</h3>${paras.map((p) => `<p>${esc(p)}</p>`).join("")}
    ${w.next_steps?.length ? `<b>What you can do</b><ol class="steps-list">${w.next_steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ol>` : ""}</div>`;
}

function letterHtml(c) {
  const w = c.words;
  if (!w) return waitingFor(c, c.comparison ? "Drafting a letter to your bank…" : "A letter to your bank will be drafted once the check is done.");
  if (!w.letter) return '<div class="placeholder">Nothing to raise with your bank.</div>';
  return `<div class="letter-tools"><p class="panel-note">A draft to your bank’s grievance officer, in English as banks expect. Fill in the [placeholders] before you send it.</p>
    <div class="btn-row"><button type="button" class="btn btn-ghost" data-action="copy-letter">${icon("copy")}<span>Copy</span></button>
    <button type="button" class="btn btn-ghost" data-action="download-letter">${icon("download")}<span>Download</span></button></div></div>
    <article class="letter">${esc(w.letter)}</article>`;
}

function termsHtml(c) {
  const d = c.read;
  if (!d) return waitingFor(c, "Reading your loan terms…");
  const badge = (f) => f === true ? `<span class="pill pill-ok">${icon("check")}Found in your document</span>`
    : f === false ? '<span class="pill pill-bad">Not found, please check</span>' : '<span class="pill pill-muted">Please compare</span>';
  let html = `<p class="panel-note">The terms we used for your check, exactly as printed. ${d.text_layer
    ? "Each one was found in your document." : "Your file is a photo or scan, so please compare these with your document."}</p>
    <div class="table-scroll"><table class="data-table terms-table"><thead><tr><th class="l">Term</th><th class="l">As printed</th><th></th></tr></thead><tbody>`;
  for (const t of d.loan_terms) {
    html += `<tr><td class="l">${esc(t.name)}<span class="source">${esc(t.document)} · page ${esc(t.page)}</span></td>
      <td class="v">${esc(t.value)}</td><td>${badge(t.found_in_file)}</td></tr>`;
  }
  html += "</tbody></table></div>";
  if (d.unreadable?.length) html += `<p class="fine">We couldn’t read these with certainty: ${d.unreadable.map(esc).join("; ")}</p>`;
  return html;
}

// ================================================================ tabs
const tabs = [...document.querySelectorAll('[role="tab"]')];
function selectTab(tab, focus = true) {
  for (const t of tabs) {
    const on = t === tab;
    t.setAttribute("aria-selected", String(on));
    t.tabIndex = on ? 0 : -1;
    const panel = document.querySelector(`[role="tabpanel"][aria-labelledby="${t.id}"]`);
    panel.hidden = !on;
    panel.tabIndex = on ? 0 : -1;
  }
  if (focus) { tab.focus(); tab.scrollIntoView({ block: "nearest", inline: "nearest" }); }
}
tabs.forEach((t) => t.addEventListener("click", () => selectTab(t)));
$("tablist").addEventListener("keydown", (ev) => {
  const i = tabs.indexOf(document.activeElement);
  if (i < 0) return;
  const next = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[ev.key];
  if (next === undefined) return;
  ev.preventDefault();
  selectTab(tabs[(next + tabs.length) % tabs.length]);
});

// ================================================================ letter actions
// ================================================================ the report (print, or save as PDF)
function openReport(c) {
  const when = c.created.toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });
  const letter = c.words?.letter ? `<section class="rep-letter"><h2>Letter to your bank</h2><article class="letter">${esc(c.words.letter)}</article></section>` : "";
  $("report").innerHTML = `
    <header class="rep-head"><span class="brand-mark">${icon("lens")}</span>
      <div><h1>Loan check report</h1><p>${esc(c.title)} · checked ${esc(when)} · explained in ${esc(c.language)}</p></div></header>
    ${$("verdict-slot").innerHTML}${$("consistency-slot").innerHTML}
    <div class="kpis">${$("kpis").innerHTML}</div>
    <div class="rep-two"><div class="card rail-card">${$("loan-card").innerHTML}</div>${$("rates-card").innerHTML}${$("notice-card").innerHTML}</div>
    <h2>Instalments and charges</h2>${$("panel-schedule").innerHTML}
    ${c.words ? `<h2>What this means</h2>${$("panel-explain").innerHTML}` : ""}
    <h2>Loan terms used</h2>${$("panel-terms").innerHTML}
    ${letter}
    <footer class="rep-foot">Made with LoanLens. Every figure is calculated from your documents and, where it applies, RBI’s published
      rates; the explanation and the letter are written by AI from those figures. This is not financial or legal advice.</footer>`;
  window.print();
}

document.addEventListener("click", async (ev) => {
  const btn = ev.target.closest("[data-action]");
  if (btn?.dataset.action === "report" && active()?.comparison) { openReport(active()); return; }
  const letter = active()?.words?.letter;
  if (!btn || !letter) return;
  if (btn.dataset.action === "copy-letter") {
    await navigator.clipboard.writeText(letter);
    const label = btn.querySelector("span");
    if (label) { label.textContent = "Copied"; setTimeout(() => { label.textContent = "Copy"; }, 1500); }
  }
  if (btn.dataset.action === "download-letter") {
    const url = URL.createObjectURL(new Blob([letter], { type: "text/plain;charset=utf-8" }));
    Object.assign(document.createElement("a"), { href: url, download: "letter-to-bank.txt" }).click();
    URL.revokeObjectURL(url);
  }
});

route();
