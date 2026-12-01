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
  parseAndRun();
}

async function parseAndRun() {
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

init();
