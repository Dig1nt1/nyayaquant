const $ = (id) => document.getElementById(id);
let META = null, kmChart = null;

const inr = (v) => {
  if (v == null || isNaN(v)) return "—";
  const a = Math.abs(v);
  if (a >= 1e7) return "₹" + (v / 1e7).toFixed(2) + " Cr";
  if (a >= 1e5) return "₹" + (v / 1e5).toFixed(2) + " L";
  return "₹" + Math.round(v).toLocaleString("en-IN");
};
const pct = (v) => (v == null || isNaN(v) ? "—" : (v * 100).toFixed(0) + "%");
const yrs = (v) => (v == null || isNaN(v) ? "—" : v.toFixed(1) + " yrs");
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

async function api(path, body) {
  const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

function fillSelect(sel, items, keepFirst = false) {
  const first = keepFirst ? sel.options[0].outerHTML : "";
  sel.innerHTML = first + items.map((x) => `<option>${esc(x)}</option>`).join("");
}

function refreshDistricts() {
  const st = $("state").value;
  fillSelect($("district"), (META.districts[st] || []), true);
  refreshCourts();
}
function refreshCourts() {
  const key = $("state").value + "|" + $("district").value;
  fillSelect($("court"), (META.courts[key] || []), true);
}

async function init() {
  META = await api("/api/meta");
  fillSelect($("case_group"), META.case_groups);
  fillSelect($("state"), META.states);
  $("state").onchange = refreshDistricts;
  $("district").onchange = refreshCourts;
  refreshDistricts();
  const s = META.stats;
  $("ticker").textContent =
    `CASES INDEXED ${s.n_cases.toLocaleString("en-IN")}  ▲  DISPOSED ${s.n_disposed.toLocaleString("en-IN")}  ▲  JUDGES ${s.n_judges.toLocaleString("en-IN")}  ▲  COURTS ${s.n_courts.toLocaleString("en-IN")}  ▲  FILING YEARS ${s.years}  ▲  WIN MODEL AUC ${s.auc ?? "—"}  ▲  ENGINE ${META.llm ? "CLAUDE" : "RULES"}`;
  $("parseBtn").onclick = parseAndRun;
  $("runBtn").onclick = run;
  document.querySelectorAll(".chip").forEach((b) => (b.onclick = () => { $("desc").value = b.dataset.q; parseAndRun(); }));
  const urlCnr = new URLSearchParams(location.search).get("cnr");
  if (urlCnr) lookupCnr(urlCnr); else parseAndRun();
}

async function parseAndRun() {
  $("caseFile").hidden = true;
  history.replaceState(null, "", location.pathname);
  $("engine").textContent = "parsing…";
  try {
    const { parsed, engine } = await api("/api/parse", { text: $("desc").value });
    $("engine").textContent = `parsed by ${engine === "claude" ? "Claude" : "rule engine"} → ${parsed.case_group}${parsed.state ? " · " + parsed.state : ""}`;
    $("case_group").value = parsed.case_group;
    if (parsed.state) { $("state").value = parsed.state; refreshDistricts(); }
    if (parsed.district) {
      const opt = [...$("district").options].find((o) => o.value.toLowerCase().includes(parsed.district.toLowerCase()));
      if (opt) { $("district").value = opt.value; refreshCourts(); }
    }
    $("side").value = parsed.side;
    if (parsed.claim_amount_inr) $("claim").value = Math.round(parsed.claim_amount_inr);
  } catch (e) {
    $("engine").textContent = "parse failed: " + e.message;
  }
  run();
}

async function run() {
  const body = {
    case_group: $("case_group").value, state: $("state").value || null,
    district: $("district").value || null, court: $("court").value || null,
    side: $("side").value, claim: parseFloat($("claim").value) || 0, rate: parseFloat($("rate").value) || 0.18,
  };
  $("results").classList.add("loading");
  try {
    const r = await api("/api/predict", body);
    render(r);
    memo(r, body);
  } catch (e) {
    alert("Prediction failed: " + e.message);
  } finally {
    $("results").classList.remove("loading");
  }
}

function render(r) {
  const v = r.valuation;
  ["kClaim", "kFair", "kBid", "kDisc"].forEach((id, i) => ($(id).previousElementSibling.textContent = v.labels[i]));
  $("kBid").className = "k-val " + ($("side").value === "accused" ? "bad" : "good");
  $("kClaim").textContent = inr(v.claim);
  $("kFair").textContent = inr(v.fair);
  $("kBid").textContent = inr(v.bid);
  $("kDisc").textContent = pct(v.discount);
  $("formula").textContent = v.formula;

  const o = r.odds;
  $("oddsSub").textContent = `n=${o.n_disposed.toLocaleString("en-IN")} decided · ${o.method}`;
  $("winPct").textContent = pct(o.win);
  const parts = [["WIN", o.win, "var(--green)"], ["SETTLE", o.settle, "var(--blue)"], ["LOSE", o.lose, "var(--red)"]];
  $("stack").innerHTML = parts.map(([, p, c]) => `<div style="width:${(p * 100).toFixed(1)}%;background:${c}"></div>`).join("");
  $("oddsLegend").innerHTML = parts.map(([l, p, c]) => `<li><i style="background:${c}"></i>${l} ${pct(p)}</li>`).join("");
  $("drivers").innerHTML = (r.drivers || []).map((d) => Math.abs(d.effect) < 0.005
    ? `<div><span class="muted">•</span> ${esc(d.label)}</div>`
    : `<div><span class="${d.effect > 0 ? "good" : "bad"}">${d.effect > 0 ? "▲" : "▼"} ${(Math.abs(d.effect) * 100).toFixed(0)} pts</span> ${esc(d.label)}</div>`).join("");

  const d = r.duration;
  $("durSub").textContent = `${d.n.toLocaleString("en-IN")} cases · ${esc(r.cohort.label)}`;
  $("dMed").textContent = d.median_years == null ? `> ${d.horizon_years.toFixed(0)} yrs` : yrs(d.median_years);
  $("d1").textContent = pct(d.p1);
  $("d3").textContent = pct(d.p3);
  const data = d.km.map(([t, s]) => ({ x: t, y: 1 - s }));
  if (kmChart) kmChart.destroy();
  kmChart = new Chart($("kmChart"), {
    type: "line",
    data: { datasets: [{ data, borderColor: "#ffb020", backgroundColor: "rgba(255,176,32,.12)", fill: true, pointRadius: 0, stepped: true, borderWidth: 2 }] },
    options: {
      animation: false, plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => `${(c.parsed.y * 100).toFixed(0)}% resolved by ${c.parsed.x.toFixed(1)} yrs` } } },
      scales: {
        x: { type: "linear", title: { display: true, text: "years since filing", color: "#7d8896" }, ticks: { color: "#7d8896" }, grid: { color: "#1f2730" } },
        y: { min: 0, max: 1, ticks: { color: "#7d8896", callback: (v) => v * 100 + "%" }, grid: { color: "#1f2730" } },
      },
    },
  });

  $("judgeSub").textContent = r.judges_scope;
  $("judgeTbl").innerHTML = `<tr><th>JUDGE (anon id)</th><th>POST</th><th class="num">CASES</th><th class="num">MEDIAN</th><th class="num">WIN%</th><th class="num">VS AVG</th></tr>` +
    (r.judges.length ? r.judges.map((j) => `<tr><td>${esc(j.judge)}</td><td>${esc(j.position)}</td><td class="num">${j.cases}</td><td class="num">${yrs(j.median_years)}</td><td class="num">${pct(j.win_rate)}</td><td class="num ${j.vs_avg > 0 ? "good" : "bad"}">${j.vs_avg > 0 ? "+" : ""}${(j.vs_avg * 100).toFixed(0)}</td></tr>`).join("")
      : `<tr><td colspan="6" class="muted">Judge-level data is available for IPC / CrPC case types (e.g. 498A, 420, 302, theft, maintenance).</td></tr>`);

  $("simSub").textContent = `nearest decided cases · ${esc(r.cohort.label)}`;
  $("simTbl").innerHTML = `<tr><th>CNR</th><th>COURT</th><th>FILED</th><th>DECIDED</th><th class="num">DAYS</th><th>OUTCOME</th><th>DISPOSITION</th></tr>` +
    r.similar.map((s) => `<tr><td><a href="https://services.ecourts.gov.in/ecourtindia_v6/" title="Look up this CNR on eCourts" target="_blank" rel="noopener">${esc(s.cnr)}</a></td><td>${esc(s.court)}</td><td>${esc(s.filed)}</td><td>${esc(s.decided)}</td><td class="num">${s.days}</td><td class="${s.outcome === "win" ? "good" : s.outcome === "lose" ? "bad" : ""}">${esc(s.outcome.toUpperCase())}</td><td>${esc(s.disposition)}</td></tr>`).join("");
}

async function memo(r, body) {
  if (!META.llm) return;
  $("memo").className = "memo muted";
  $("memo").textContent = "Claude is writing the memo…";
  try {
    const { memo } = await api("/api/memo", { input: body, valuation: r.valuation, odds: r.odds, duration: { median_years: r.duration.median_years, p1: r.duration.p1, p3: r.duration.p3 }, cohort: r.cohort, judges: r.judges.slice(0, 3) });
    $("memo").className = "memo";
    $("memo").textContent = memo || "Memo unavailable.";
  } catch (e) {
    $("memo").textContent = "Memo failed: " + e.message;
  }
}

// ------------------------------------------------------------------ CNR lookup
const titleCase = (s) => String(s ?? "").toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase());
const fmtDate = (d) => d ? new Date(d).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "—";

function setOption(sel, value) {
  const opt = [...sel.options].find((o) => o.value === value);
  if (opt) sel.value = value;
  return !!opt;
}

async function lookupCnr(raw) {
  const cnr = (raw ?? $("cnr").value).trim();
  if (!cnr) { $("cnrMsg").textContent = "Enter a 16-character CNR."; return; }
  $("cnr").value = cnr.toUpperCase();
  $("cnrMsg").textContent = "looking up…";
  let r;
  try { r = await api("/api/cnr/" + encodeURIComponent(cnr)); }
  catch (e) { $("cnrMsg").textContent = "lookup failed: " + e.message; return; }

  if (!r.found) {
    $("caseFile").hidden = true;
    $("cnrMsg").textContent = r.error;
    const d = r.decoded;
    if (d && d.state && setOption($("state"), d.state)) {
      refreshDistricts();
      if (setOption($("district"), d.district)) { refreshCourts(); if (d.court) setOption($("court"), d.court); }
      $("cnrMsg").textContent = `${r.error}  Decoded: ${d.court ? d.court + ", " : ""}${d.district}, ${d.state} · filed ${d.filing_year}.`;
      run();
    }
    return;
  }

  const q = r.query, f = r.file;
  $("cnrMsg").textContent = `found ✓ ${f.case_group}`;
  $("engine").textContent = "";
  setOption($("case_group"), q.case_group);
  setOption($("state"), q.state); refreshDistricts();
  setOption($("district"), q.district); refreshCourts();
  setOption($("court"), q.court);
  $("side").value = "complainant";
  history.replaceState(null, "", "?cnr=" + f.cnr);
  renderCaseFile(r);
  await run();
  $("caseFile").scrollIntoView({ behavior: "smooth", block: "start" });
}

function renderCaseFile(r) {
  const f = r.file, t = r.timeline, j = r.judge;
  const pending = f.status === "PENDING";
  $("cfSub").textContent = `${f.cnr} · eCourts snapshot ${fmtDate(f.snapshot)}`;
  const item = (k, v) => `<div><div class="k-label">${k}</div><div class="v">${v}</div></div>`;
  $("cfGrid").innerHTML = [
    item("STATUS", `<span class="badge ${pending ? "pending" : "decided"}">${f.status}</span>`),
    item("CASE TYPE", esc(f.case_group) + (f.case_type ? ` <span class="muted">(${esc(f.case_type)})</span>` : "")),
    item("COURT", esc(titleCase(f.court))),
    item("DISTRICT / STATE", `${esc(f.district)}, ${esc(f.state)}`),
    item("FILED", fmtDate(f.filed)),
    item(pending ? "AGE AT SNAPSHOT" : "DECIDED", pending ? yrs(t.elapsed_years) : fmtDate(f.decided)),
    item("JUDGE", f.judge ? `${esc(f.judge)} <span class="muted">${esc(titleCase(f.judge_position || ""))}</span>` : "<span class='muted'>not linked</span>"),
    item(pending ? "RESULT" : "RESULT", pending ? "<span class='muted'>awaiting</span>"
      : `<span class="${f.outcome === "win" ? "good" : f.outcome === "lose" ? "bad" : ""}">${esc((f.outcome === "other" ? "closed" : f.outcome || "").toUpperCase())}</span> <span class="muted">${esc(f.disposition || "")}</span>`),
  ].join("");

  const lines = [];
  if (pending) {
    if (t.already_resolved_share != null)
      lines.push(`Pending for <b>${yrs(t.elapsed_years)}</b>. By this age <b>${pct(t.already_resolved_share)}</b> of similar cases in ${esc(r.cohort.label)} were already over${t.already_resolved_share > 0.6 ? " — this one is in the <b>slow tail</b>" : ""}.`);
    if (t.p_next_1 != null)
      lines.push(`Chance it ends in the <b>next year: ${pct(t.p_next_1)}</b>${t.p_next_3 != null ? ` · next 3 years: <b>${pct(t.p_next_3)}</b>` : ""}.`);
    lines.push(t.median_remaining_years != null
      ? `Expected time still to go (median): <b>${yrs(t.median_remaining_years)}</b>.`
      : `Most cases this old are <b>still pending</b> at the end of our ${t.horizon_years.toFixed(0)}-year window — expect a long wait.`);
  } else {
    lines.push(`Took <b>${yrs(t.took_years)}</b> from filing to decision${t.faster_than_share != null ? ` — faster than <b>${pct(t.faster_than_share)}</b> of similar cases` : ""}.`);
  }
  if (j) {
    const vs = j.vs_avg == null ? "" : ` (<span class="${j.vs_avg >= 0 ? "good" : "bad"}">${j.vs_avg >= 0 ? "+" : ""}${(j.vs_avg * 100).toFixed(0)} pts</span> vs local average)`;
    lines.push(`Judge <b>${esc(j.judge)}</b> has handled <b>${j.cases.toLocaleString("en-IN")}</b> cases of this type · median <b>${yrs(j.median_years)}</b>` +
      (j.win_rate != null ? ` · complainant wins <b>${pct(j.win_rate)}</b>${vs}` : "") + ".");
  }
  $("cfInsight").innerHTML = lines.map((l) => `<div>${l}</div>`).join("");
  $("caseFile").hidden = false;
}

$("cnrBtn").onclick = () => lookupCnr();
$("cnr").addEventListener("keydown", (e) => { if (e.key === "Enter") lookupCnr(); });
$("cfClose").onclick = () => { $("caseFile").hidden = true; history.replaceState(null, "", location.pathname); };
document.querySelectorAll(".cnr-try .link").forEach((b) => (b.onclick = async () => {
  const { cnr } = await api("/api/cnr-sample?status=" + b.dataset.status);
  lookupCnr(cnr);
}));

init();
