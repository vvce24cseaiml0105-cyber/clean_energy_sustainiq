/* SatyaLedger front-end. Plain JS + Chart.js (vendored). Visual first: numbers, icons, charts. */
"use strict";
const S = { token: localStorage.getItem("sl_token"), user: null, sites: [], site: null, view: "overview",
  consts: null, charts: {}, ov: null, levers: { efficiency_pct: 10, shift_kw: 100, extra_kwp: 150, battery_kwh: 300 },
  prices: null, lastTamper: null, lastVerify: null, claim: null };

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const h = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const I = (n, cls = "") => `<svg class="ic ${cls}"><use href="#i-${n}"/></svg>`;
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const n0 = (x) => (x == null ? "–" : Number(x).toLocaleString("en-IN", { maximumFractionDigits: 0 }));
const n1 = (x) => (x == null ? "–" : Number(x).toLocaleString("en-IN", { maximumFractionDigits: 1, minimumFractionDigits: 1 }));
const n2 = (x) => (x == null ? "–" : Number(x).toLocaleString("en-IN", { maximumFractionDigits: 2, minimumFractionDigits: 2 }));
const pct = (x, d = 1) => (x == null ? "–" : (x * 100).toFixed(d) + "%");
const inr = (x) => { if (x == null) return "–"; const a = Math.abs(x), s = x < 0 ? "−" : "";
  if (a >= 1e7) return `${s}₹${(a / 1e7).toFixed(2)} cr`; if (a >= 1e5) return `${s}₹${(a / 1e5).toFixed(1)} L`; return `${s}₹${n0(a)}`; };
const role = () => S.user?.role; const can = (r) => ({ viewer: 1, auditor: 2, admin: 3 })[role()] >= ({ viewer: 1, auditor: 2, admin: 3 })[r];
const toast = (m, ms = 2600) => { const t = document.createElement("div"); t.className = "toast"; t.textContent = m; document.body.appendChild(t); setTimeout(() => t.remove(), ms); };
const loading = `<div class="loading"><div class="spin"></div></div>`;

async function api(path, opt = {}) {
  const r = await fetch(path, { method: opt.body ? "POST" : (opt.method || "GET"),
    headers: { "Content-Type": "application/json", Authorization: "Bearer " + (S.token || "") },
    body: opt.body ? JSON.stringify(opt.body) : undefined });
  if (r.status === 401 && !path.includes("login")) { logout(); throw new Error("Please sign in"); }
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || j.detail || r.statusText);
  return j;
}

/* ------------------------------------------------------------------ charts */
function chart(id, cfg) {
  if (S.charts[id]) S.charts[id].destroy();
  const el = document.getElementById(id); if (!el) return;
  Chart.defaults.font.family = 'system-ui, -apple-system, "Segoe UI", sans-serif';
  Chart.defaults.color = css("--ink-2");
  Chart.defaults.borderColor = css("--grid");
  const base = { responsive: true, maintainAspectRatio: false, animation: { duration: 350 },
    plugins: { legend: { display: false }, tooltip: { backgroundColor: css("--ink"), titleColor: css("--surface"), bodyColor: css("--surface"), padding: 10, cornerRadius: 8, boxPadding: 4 } } };
  cfg.options = deepMerge(base, cfg.options || {});
  S.charts[id] = new Chart(el, cfg);
  return S.charts[id];
}
function deepMerge(a, b) { const o = { ...a }; for (const k in b) o[k] = b[k] && typeof b[k] === "object" && !Array.isArray(b[k]) && typeof a[k] === "object" ? deepMerge(a[k], b[k]) : b[k]; return o; }
const axes = (yTitle, extra = {}) => ({
  x: { grid: { display: false }, border: { color: css("--axis") }, ...(extra.x || {}) },
  y: { grid: { color: css("--grid") }, border: { display: false }, title: { display: !!yTitle, text: yTitle }, beginAtZero: true, ...(extra.y || {}) } });
const COL = () => ({ solar: css("--solar"), grid: css("--gridc"), diesel: css("--diesel"), unused: css("--unused"), loss: css("--loss"),
  good: css("--good"), crit: css("--critical"), warn: css("--warning"), ink: css("--ink"), ink2: css("--ink-2") });
const bar = (label, data, color, more = {}) => ({ label, data, backgroundColor: color, borderRadius: 4, borderSkipped: "start", borderWidth: 0, barPercentage: 0.82, categoryPercentage: 0.9, ...more });
const legend = (items) => `<div class="legend">${items.map(([c, t]) => `<span><i style="background:${c}"></i>${h(t)}</span>`).join("")}</div>`;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const mlabel = (m) => MONTHS[+m.slice(5, 7) - 1] + " " + m.slice(2, 4);

/* ------------------------------------------------------------------ shell */
const NAV = [
  ["sec", "Ledger"],
  ["overview", "Overview", "home", "P1-3"], ["twin", "3D Campus", "cube", "Live"], ["data", "Data & upload", "upload", "P1"], ["gaps", "Gap filling", "puzzle", "P4"],
  ["checks", "Double counting", "scale", "P5"], ["proof", "Proof & verify", "lock", "P6"], ["claims", "Claim checker", "chat", "G"],
  ["sec", "Tools"], ["calc", "Calculator", "calc", "A"], ["efficiency", "Efficiency rank", "trophy", "B"],
  ["sec", "Reduce"], ["planner", "Planner", "sliders", "H"], ["roadmap", "Roadmap", "map", "I"], ["limits", "Limits", "gauge", "J"],
];
function renderNav() {
  $("#nav").innerHTML = NAV.map((n) => n[0] === "sec" ? `<div class="sec">${n[1]}</div>` :
    `<a data-v="${n[0]}" class="${S.view === n[0] ? "on" : ""}">${I(n[2])}${n[1]}<span class="tag">${n[3]}</span></a>`).join("");
}
function go(v) { S.view = v; location.hash = v; renderNav(); render(); }
document.addEventListener("click", (e) => {
  const a = e.target.closest("nav a[data-v]"); if (a) return go(a.dataset.v);
  const g = e.target.closest("[data-goto]"); if (g) return go(g.dataset.goto);
  const t = e.target.closest("[data-trace]"); if (t) { const [k, ...rest] = t.dataset.trace.split(":"); return openTrace(k, rest.join(":")); }
});

async function boot() {
  try {
    const me = await api("/api/me");
    S.user = me.user; S.sites = me.sites;
    S.consts = S.consts || await api("/api/constants");
    S.prices = S.prices || { ...S.consts.prices };
    const saved = +localStorage.getItem("sl_site");
    S.site = S.sites.find((s) => s.id === saved) || S.sites[0];
    $("#login").classList.add("hidden"); $("#app").classList.remove("hidden");
    $("#orgchip").innerHTML = `${I("layers")} ${h(S.user.org)}`;
    $("#rolechip").innerHTML = `${I(role() === "admin" ? "user" : role() === "auditor" ? "search" : "eye")} ${h(S.user.name)} · <b>${role()}</b>`;
    fillSites();
    S.view = (location.hash || "#overview").slice(1);
    if (!NAV.some((n) => n[0] === S.view)) S.view = "overview";
    renderNav(); render();
  } catch (e) { showLogin(); }
}
function fillSites() {
  $("#sitesel").innerHTML = S.sites.map((s) => `<option value="${s.id}" ${s.id === S.site?.id ? "selected" : ""}>${s.kind === "factory" ? "🏭" : "🎓"} ${h(s.name)}</option>`).join("");
  $("#fychip").textContent = S.site?.fy || "";
}
$("#sitesel").onchange = (e) => { S.site = S.sites.find((s) => s.id === +e.target.value); localStorage.setItem("sl_site", S.site.id); S.ov = null; S.lastVerify = null; S.lastTamper = null; S.claim = null; fillSites(); render(); };
function showLogin() { $("#app").classList.add("hidden"); $("#login").classList.remove("hidden"); }
function logout() { S.token = null; localStorage.removeItem("sl_token"); showLogin(); }
$("#outbtn").onclick = logout;
async function doLogin(u, p) {
  $("#lerr").textContent = "";
  try { const r = await api("/api/login", { body: { username: u, password: p } }); S.token = r.token; localStorage.setItem("sl_token", r.token); boot(); }
  catch (e) { $("#lerr").textContent = e.message; }
}
$$(".role-btn").forEach((b) => (b.onclick = () => doLogin(b.dataset.u, b.dataset.p)));
$("#lbtn").onclick = () => doLogin($("#lu").value, $("#lp").value);
$("#lp").onkeydown = (e) => e.key === "Enter" && doLogin($("#lu").value, $("#lp").value);
const theme = localStorage.getItem("sl_theme"); if (theme) document.documentElement.dataset.theme = theme;
$("#themebtn").onclick = () => { const t = document.documentElement.dataset.theme === "dark" ? "light" : "dark"; document.documentElement.dataset.theme = t; localStorage.setItem("sl_theme", t); render(); };
$("#dclose").onclick = () => $("#drawer").classList.remove("open");
document.addEventListener("keydown", (e) => e.key === "Escape" && $("#drawer").classList.remove("open"));

async function overview(force) { if (!S.ov || force) S.ov = await api(`/api/site/${S.site.id}/overview`); setVerifyChip(); return S.ov; }
function setVerifyChip() {
  const v = S.lastVerify || S.ov?.last_verify;
  const c = $("#verifychip");
  if (!v) { c.className = "chip"; c.innerHTML = `${I("shield")} Not verified yet`; return; }
  c.className = "chip " + (v.ok ? "ok" : "bad");
  c.innerHTML = v.ok ? `${I("check")} Ledger verified` : `${I("x")} Tampering detected`;
}
const tip = (t) => (t ? `<span class="info" tabindex="0" data-tip="${h(String(t).replace(/<[^>]+>/g, ""))}">i</span>` : "");
const title = (icon, t, sub, tag) => `<div class="page-title">${I(icon, "lg")}<h2>${t}</h2>${tag ? `<span class="prob">${tag}</span>` : ""}${tip(sub)}</div><div style="height:14px"></div>`;
/* Any card sub-caption becomes an ⓘ tip beside its heading: the screen stays numbers + charts. */
function tipify(root) {
  $$(".card > .sub, .card .between .sub", root).forEach((s) => {
    const card = s.closest(".card"), h3 = card && card.querySelector("h3");
    if (h3 && !h3.querySelector(".info")) h3.insertAdjacentHTML("beforeend", tip(s.textContent.trim()));
    s.remove();
  });
}
new MutationObserver(() => tipify($("#main"))).observe(document.getElementById("main"), { childList: true, subtree: true });

async function render() {
  // Each render gets a fresh container, so a slow page that finishes late cannot overwrite the current one.
  const main = $("#main"); main.classList.toggle("full", S.view === "twin");
  const m = document.createElement("div"); m.className = "view"; m.innerHTML = loading; main.replaceChildren(m);
  Object.values(S.charts).forEach((c) => c.destroy()); S.charts = {};
  try { await (VIEWS[S.view] || VIEWS.overview)(m); }
  catch (e) { if (m.isConnected) { m.innerHTML = `<div class="card"><b>Could not load:</b> ${h(e.message)}</div>`; console.error(e); } }
}

/* ================================================================== OVERVIEW (C) */
async function vOverview(m) {
  const o = await overview(); const t = o.totals, sh = o.shares, q = o.quality, c = COL();
  const hiddenPos = t.hidden_co2_t >= 0;
  m.innerHTML = title("home", `${h(o.site.name)}`, `${o.fy} · ${n0(o.hours)} hourly rows · solar ${n0(o.site.kwp)} kWp · CEA ${o.cea_factor} t/MWh`, "Problems 1 · 2 · 3") + `
  <div class="grid g4">
    <div class="card tile hero" data-trace="metric:co2"><span class="trace-hint">${I("link")}</span><div class="k">${I("co2")} Total CO₂</div><div class="v">${n0(t.co2_t)}<small>t</small></div><div class="d">${n2(t.intensity_kg_per_kwh)} kg/kWh</div></div>
    <div class="card tile hero" data-trace="metric:solar_share"><span class="trace-hint">${I("link")}</span><div class="k">${I("sun")} Solar actually used</div><div class="v">${pct(sh.hourly_solar)}</div><div class="d">${n0(t.solar_used_kwh / 1000)} / ${n0(t.solar_made_kwh / 1000)} MWh</div></div>
    <div class="card tile hero" data-trace="metric:hidden"><span class="trace-hint">${I("link")}</span><div class="k">${I("clock")} Hidden by averaging</div><div class="v" style="color:${hiddenPos ? c.crit : c.grid}">${t.hidden_co2_t >= 0 ? "+" : "−"}${n1(Math.abs(t.hidden_co2_t))}<small>t</small></div><div class="d">${n0(t.grid_co2_t)} vs ${n0(t.flat_grid_co2_t)} t</div></div>
    <div class="card tile hero" data-goto="proof" style="cursor:pointer"><div class="k">${I("shield")} Trust</div><div class="v" style="font-size:26px">${o.last_verify ? (o.last_verify.ok ? `<span style="color:${c.good}">✔ Verified</span>` : `<span style="color:${c.crit}">✖ Altered</span>`) : "Sealed"}</div><div class="d mono">${I("lock")} ${h((o.year_seal || "").slice(0, 12))}…</div></div>
  </div>
  <div class="grid g2 mt">
    <div class="card"><h3>${I("sun")} Solar share: bill vs real</h3><div class="sub">Yearly totals count solar that was exported. The hourly ledger counts only what the campus used.</div>
      <div class="vs"><div class="side bad"><div class="small muted">${I("bill")} Bill view</div><div class="v strike">${pct(sh.bill_view_solar)}</div></div>
      <div style="font-size:28px;color:var(--ink-3)">→</div>
      <div class="side good"><div class="small muted">${I("clock")} Hour by hour</div><div class="v">${pct(sh.hourly_solar)}</div></div></div>
      <div class="sharerow mt"><span>${I("sun")} Made</span><div class="sharebar"><div style="flex:${t.solar_used_kwh};background:${c.solar}">used ${pct(1 - sh.export_pct, 0)}</div><div title="exported ${pct(sh.export_pct, 1)}" style="flex:${Math.max(t.solar_unused_kwh, 1)};background:${c.unused};color:var(--ink)">${sh.export_pct > 0.12 ? "exported " + pct(sh.export_pct, 0) : ""}</div></div></div>

    </div>
    <div class="card"><h3>${I("co2")} CO₂ by source</h3><div class="sub">Grid: kWh × hourly factor. Diesel: litres × 2.68.</div>
      <div class="grid g3">
        <div class="tile"><div class="k"><span class="swatch" style="background:${c.grid}"></span>${I("bolt")} Grid</div><div class="v">${n0(t.grid_co2_t)}<small>t</small></div><div class="d">${n0(t.grid_kwh / 1000)} MWh</div></div>
        <div class="tile"><div class="k"><span class="swatch" style="background:${c.diesel}"></span>${I("fuel")} Diesel</div><div class="v">${n1(t.diesel_co2_t)}<small>t</small></div><div class="d">${n0(t.diesel_l)} L</div></div>
        <div class="tile"><div class="k"><span class="swatch" style="background:${c.solar}"></span>${I("sun")} Solar</div><div class="v">0<small>t</small></div><div class="d">${n0(t.solar_used_kwh / 1000)} MWh used</div></div>
      </div>
      <div class="sharerow mt"><span>Energy</span>${shareBar(sh.energy, c)}</div>
      <div class="sharerow"><span>Carbon</span>${shareBar(sh.carbon, c)}</div>
    </div>
  </div>
  <div class="grid g3 mt">
    <div class="card"><h3>${I("layers")} Energy mix</h3><div class="sub">Share of ${n0(t.load_kwh / 1000)} MWh used on site</div><div class="chart md"><canvas id="c-donut"></canvas></div>
      ${legend([[c.solar, "Solar used"], [c.grid, "Grid"], [c.diesel, "Diesel"]])}</div>
    <div class="card span2"><h3>${I("clock")} Average day</h3><div class="sub">kWh per hour. Solar fills the noon; the evening peak is grid when the grid is dirtiest.</div>
      ${legend([[c.solar, "Solar used"], [c.grid, "Grid"], [c.diesel, "Diesel"], [c.unused, "Solar exported (not counted)"]])}
      <div class="chart md"><canvas id="c-avgday"></canvas></div>
      <div class="small muted" style="margin-top:6px">${I("co2")} kg CO₂/kWh</div><div class="chart sm"><canvas id="c-factor"></canvas></div></div>
  </div>
  <div class="grid g2 mt">
    <div class="card"><h3>${I("co2")} Monthly CO₂</h3><div class="sub">Tonnes. Click a month for its audit trail.</div>${legend([[c.grid, "Grid"], [c.diesel, "Diesel"]])}<div class="chart"><canvas id="c-month"></canvas></div></div>
    <div class="card"><h3>${I("clock")} Hidden CO₂ by month</h3><div class="sub">Hourly-factor CO₂ minus flat-factor CO₂ (t). Above zero: the flat average under-reports.</div><div class="chart"><canvas id="c-hidden"></canvas></div></div>
  </div>
  <div class="card mt"><div class="between"><div><h3>${I("search")} Pick a day</h3><div class="sub">Click an hour to see the meter readings, hashes and seals behind it.</div></div>
    <input type="date" id="daypick" style="width:auto" min="${o.monthly.month[0]}-01" max="${o.monthly.month.at(-1)}-28" value="${o.monthly.month[4]}-14"></div>
    ${legend([[c.solar, "Solar used"], [c.unused, "Exported"], [c.grid, "Grid"], [c.diesel, "Diesel"]])}<div class="chart"><canvas id="c-day"></canvas></div></div>`;

  chart("c-donut", { type: "doughnut", data: { labels: ["Solar used", "Grid", "Diesel"], datasets: [{ data: [t.solar_used_kwh, t.grid_kwh, t.diesel_kwh].map((x) => x / 1000), backgroundColor: [c.solar, c.grid, c.diesel], borderColor: css("--surface"), borderWidth: 2 }] },
    options: { cutout: "62%", plugins: { tooltip: { callbacks: { label: (x) => `${x.label}: ${n0(x.raw)} MWh (${pct(x.raw / (t.load_kwh / 1000))})` } } } } });
  const hrs = [...Array(24).keys()].map((x) => String(x).padStart(2, "0"));
  const a = o.avg_day;
  chart("c-avgday", { type: "bar", data: { labels: hrs, datasets: [bar("Solar used", a.solar_used, c.solar), bar("Grid", a.imp, c.grid), bar("Diesel", a.diesel, c.diesel), bar("Solar exported", a.unused, c.unused)] },
    options: { interaction: { mode: "index", intersect: false }, scales: { ...axes("kWh"), x: { stacked: true, grid: { display: false } }, y: { stacked: true, grid: { color: css("--grid") }, border: { display: false } } } } });
  chart("c-factor", { type: "line", data: { labels: hrs, datasets: [{ label: "kg CO₂/kWh", data: a.factor, borderColor: c.ink, borderWidth: 2, pointRadius: 0, tension: 0.3 }] },
    options: { interaction: { mode: "index", intersect: false }, scales: axes("", { y: { beginAtZero: false } }) } });
  const ml = o.monthly.month.map(mlabel);
  chart("c-month", { type: "bar", data: { labels: ml, datasets: [bar("Grid", o.monthly.grid_co2, c.grid), bar("Diesel", o.monthly.diesel_co2, c.diesel)] },
    options: { onClick: (e, els) => els.length && openTrace("month", o.monthly.month[els[0].index]), interaction: { mode: "index", intersect: false },
      scales: { x: { stacked: true, grid: { display: false } }, y: { stacked: true, grid: { color: css("--grid") }, border: { display: false }, title: { display: true, text: "t CO₂" } } } } });
  const hid = o.monthly.grid_co2.map((g, i) => g - o.monthly.flat[i]);
  chart("c-hidden", { type: "bar", data: { labels: ml, datasets: [bar("Hidden CO₂ (t)", hid, hid.map((v) => (v >= 0 ? c.crit : c.grid)), { borderSkipped: false })] },
    options: { scales: axes("t CO₂", { y: { beginAtZero: true } }), plugins: { tooltip: { callbacks: { label: (x) => `${x.raw >= 0 ? "+" : ""}${n2(x.raw)} t vs flat factor` } } } } });
  const loadDay = async () => {
    const d = await api(`/api/site/${S.site.id}/day/${$("#daypick").value}`);
    const est = d.origin_solar.map((o2, i) => o2 !== "meter" || d.origin_grid[i] !== "meter");
    chart("c-day", { type: "bar", data: { labels: d.ts.map((x) => x.slice(11, 13) + (est[d.ts.indexOf(x)] ? "*" : "")), datasets: [bar("Solar used", d.solar_used, c.solar), bar("Exported", d.solar_unused, c.unused), bar("Grid", d.imp, c.grid), bar("Diesel", d.diesel_kwh, c.diesel)] },
      options: { onClick: (e, els) => els.length && openTrace("hour", d.ts[els[0].index]), interaction: { mode: "index", intersect: false },
        plugins: { tooltip: { callbacks: { footer: (it) => { const i = it[0].dataIndex; return `CO₂ ${n1(d.co2[i])} kg · factor ${d.factor[i].toFixed(3)}\nsolar: ${d.origin_solar[i]} · grid: ${d.origin_grid[i]}\nclick for audit trail`; } } } },
        scales: { x: { stacked: true, grid: { display: false } }, y: { stacked: true, grid: { color: css("--grid") }, border: { display: false }, title: { display: true, text: "kWh" } } } } });
  };
  $("#daypick").onchange = loadDay; loadDay();
}
function shareBar(s, c) {
  const parts = [["solar", c.solar], ["grid", c.grid], ["diesel", c.diesel]];
  return `<div class="sharebar">${parts.map(([k, col]) => `<div title="${k} ${pct(s[k])}" style="flex:${Math.max(s[k], 0.0001)};background:${col}">${s[k] > 0.08 ? pct(s[k], 0) : ""}</div>`).join("")}</div>`;
}

/* ================================================================== TRACE DRAWER */
async function openTrace(kind, key) {
  $("#drawer").classList.add("open"); $("#dbody").innerHTML = loading;
  $("#dtitle").textContent = kind === "hour" ? `Hour ${key}` : kind === "month" ? `Month ${key}` : "Audit trail";
  $("#dsub").textContent = S.site.name;
  try {
    const t = await api(`/api/site/${S.site.id}/trace?kind=${kind}&key=${encodeURIComponent(key)}`);
    let html = `<h4 style="margin:0 0 6px">${I("calc")} How it is calculated</h4><div class="formula">${t.formula.map(h).join("<br>")}</div>`;
    if (kind === "hour") {
      html += `<h4>${I("db")} Meter readings (SHA-256 each)</h4><table class="t"><tr><th>Source</th><th class="r">kWh</th><th>Status</th><th>Hash</th></tr>${t.readings.map((r) => `
        <tr><td>${h(r.source)}<div class="small muted">${h(r.file)} · ${r.n_raw} raw rows</div></td><td class="r">${n2(r.kwh)}</td><td>${r.status === "duplicate" ? `<span class="st fail">blocked duplicate</span>` : `<span class="st ${r.status === "partial" ? "warn" : "info"}">${r.status}</span>`}</td>
        <td><span class="st ${r.hash_ok ? "pass" : "fail"}">${r.hash_ok ? "✔" : "✖ changed"}</span><div class="mono small">${r.hash.slice(0, 20)}…</div></td></tr>`).join("")}</table>`;
      if (t.hour.flag) html += `<div class="warnbox mt">${I("warn")} Rule flag: ${h(t.hour.flag)}. Reading excluded unless a human approves an estimate.</div>`;
      if (t.estimates.length) html += `<h4>${I("puzzle")} Estimates</h4>` + t.estimates.map((e) => `<div class="card" style="padding:10px"><b>${h(e.source)}: ${n1(e.kwh)} kWh</b> <span class="muted">(${n1(e.low)}–${n1(e.high)}${e.cap != null ? `, cap ${n1(e.cap)}` : ""})</span> · ${h(e.reason)}<div class="small">${e.history.length ? e.history.map((d) => `${d.decision} by ${h(d.actor)} at ${h(d.at)}`).join("<br>") : "Undecided: treated as rejected"}</div></div>`).join("");
      html += `<h4>${I("lock")} Seals</h4><div class="chain">
        ${sealBlk("hash", "Reading hashes", `${t.readings.length} readings in this hour`)}
        ${sealBlk("layers", "Day seal " + key.slice(0, 10), t.day_seal?.root)}
        ${sealBlk("layers", "Month seal " + key.slice(0, 7), t.month_seal?.root)}
        ${sealBlk("qr", "Year seal (on report + QR)", t.year_seal)}</div>`;
    } else {
      if (t.month_seal) html += `<h4>${I("lock")} Month seal</h4><div class="mono">${h(t.month_seal.root)}</div>`;
      if (t.uploads) html += `<h4>${I("file")} Source files (${n0(t.n_readings)} sealed hourly readings)</h4><table class="t">${t.uploads.map((u) => `<tr><td>${h(u.filename)}<div class="small muted">${h(u.kind)} · ${h(u.uploaded_by)} · ${h(u.uploaded_at)}</div></td><td class="mono small">${u.sha256.slice(0, 16)}…</td></tr>`).join("")}</table>`;
      html += `<h4>${I("lock")} Year seal</h4><div class="mono">${h(t.year_seal)}</div>`;
      if (t.audit) html += `<h4>${I("link")} Latest actions (hash-chained)</h4><div class="chain">${t.audit.map((a) => sealBlk("link", `#${a.id} ${a.action}`, `${a.actor} (${a.role}) · ${a.at}<br><span class="mono">${a.hash.slice(0, 24)}…</span>`, true)).join("")}</div>`;
    }
    html += `<div class="mt small muted">${t.last_verify ? (t.last_verify.ok ? "✔ Last verification passed " : "✖ Last verification FAILED ") + h(t.last_verify.at) : "Run Verify on the Proof page to check every hash."}</div>`;
    $("#dbody").innerHTML = html;
  } catch (e) { $("#dbody").innerHTML = h(e.message); }
}
const sealBlk = (icon, t, sub, raw) => `<div class="blk"><div class="dot">${I(icon)}</div><div><b>${h(t)}</b><div class="${raw ? "small" : "mono"} muted">${raw ? sub : h(sub || "–")}</div></div></div>`;

/* ================================================================== CALCULATOR (A) */
function vCalc(m) {
  const cea = S.consts.cea, c = COL();
  m.innerHTML = title("calc", "Carbon calculator", "Type the numbers from any bill or logbook. Instant CO₂.", "A") + `
  <div class="grid g3">
    <div class="card">
      <h3>${I("sun")} Solar</h3><input type="number" id="ca-s" value="70000" min="0"><div class="small muted mb">kWh</div>
      <h3>${I("bolt")} Grid</h3><input type="number" id="ca-g" value="180000" min="0"><div class="small muted mb">kWh</div>
      <h3>${I("fuel")} Generator</h3><input type="number" id="ca-d" value="1200" min="0"><div class="small muted mb">litres</div>
      <h3>${I("bill")} CEA grid factor</h3><select id="ca-f">${Object.entries(cea).map(([k, v]) => `<option value="${v}" ${k === "FY25-26" ? "selected" : ""}>${k}: ${v} t/MWh</option>`).join("")}</select>
      <button class="btn ghost sm mt" id="ca-fill">${I("download")} Use this site</button>
    </div>
    <div class="span2 grid" style="align-content:start">
      <div class="grid g3">
        <div class="card tile hero span2"><div class="k">${I("co2")} Total CO₂</div><div class="v" id="ca-tot"></div><div class="d" id="ca-int"></div></div>
        <div class="card tile"><div class="k">${I("leaf")} Solar avoided</div><div class="v" id="ca-av"></div></div>
      </div>
      <div class="grid g2">
        <div class="card"><h3>${I("co2")} CO₂ by source</h3><div class="sub">tonnes</div><div class="chart md"><canvas id="ca-bar"></canvas></div></div>
        <div class="card"><h3>${I("layers")} Energy vs carbon</h3><div class="sub">Diesel and grid carry the carbon</div><div id="ca-share"></div>
          ${legend([[c.solar, "Solar"], [c.grid, "Grid"], [c.diesel, "Diesel"]])}</div>
      </div>
    </div>
  </div>`;
  const upd = () => {
    const s = +$("#ca-s").value || 0, g = +$("#ca-g").value || 0, l = +$("#ca-d").value || 0, f = +$("#ca-f").value;
    const dk = l * S.consts.diesel_kwh_per_l, gc = g * f / 1000, dc = l * S.consts.diesel_kg_per_l / 1000, tot = gc + dc, e = s + g + dk;
    $("#ca-tot").innerHTML = `${n2(tot)}<small>t CO₂</small>`; $("#ca-int").textContent = `${n2(e ? tot * 1000 / e : 0)} kg per kWh · ${n0(e)} kWh total`;
    $("#ca-av").innerHTML = `${n1(s * f / 1000)}<small>t</small>`;
    chart("ca-bar", { type: "bar", data: { labels: ["Solar", "Grid", "Diesel"], datasets: [bar("t CO₂", [0, gc, dc], [c.solar, c.grid, c.diesel])] }, options: { scales: axes("t CO₂") } });
    const es = { solar: s / (e || 1), grid: g / (e || 1), diesel: dk / (e || 1) }, cs = { solar: 0, grid: gc / (tot || 1), diesel: dc / (tot || 1) };
    $("#ca-share").innerHTML = `<div class="sharerow"><span>Energy</span>${shareBar(es, c)}</div><div class="sharerow"><span>Carbon</span>${shareBar(cs, c)}</div>`;
  };
  $$("#main input, #main select").forEach((x) => (x.oninput = upd));
  $("#ca-fill").onclick = async () => { const o = await overview(); $("#ca-s").value = Math.round(o.totals.solar_used_kwh); $("#ca-g").value = Math.round(o.totals.grid_kwh); $("#ca-d").value = Math.round(o.totals.diesel_l); upd(); };
  upd();
}

/* ================================================================== EFFICIENCY (B) */
async function vEfficiency(m) {
  const o = await overview(), P = S.prices, c = COL();
  const gridK = o.totals.grid_co2_t * 1000 / (o.totals.grid_kwh || 1);
  const src = [
    { k: "Solar", icon: "sun", col: c.solar, kg: 0, rs: P.solar_ipp_per_kwh },
    { k: "Grid", icon: "bolt", col: c.grid, kg: gridK, rs: P.grid_per_kwh },
    { k: "Diesel", icon: "fuel", col: c.diesel, kg: S.consts.diesel_kg_per_l / S.consts.diesel_kwh_per_l, rs: P.diesel_per_l / S.consts.diesel_kwh_per_l },
  ];
  const score = src.map((s) => ({ ...s, sc: s.kg / 0.8 + s.rs / 26 })).sort((a, b) => a.sc - b.sc);
  m.innerHTML = title("trophy", "Efficiency ranking", "Cost and carbon of every kWh, by source. Lower is better.", "B") + `
  <div class="grid g3">${score.map((s, i) => `<div class="card tile" style="${i === 0 ? `border:2px solid ${c.good}` : i === 2 ? `border:2px solid ${c.crit}` : ""}">
    <div class="between"><div class="k">${I(s.icon, "lg")} <span style="font-size:16px;color:var(--ink)">${s.k}</span></div>${i === 0 ? `<span class="st pass">${I("trophy")} Best</span>` : i === 2 ? `<span class="st fail">${I("warn")} Worst</span>` : `<span class="st info">#2</span>`}</div>
    <div class="grid g2 mt"><div><div class="v">${s.kg.toFixed(2)}</div><div class="d">kg CO₂ / kWh</div></div><div><div class="v">₹${s.rs.toFixed(1)}</div><div class="d">per kWh</div></div></div></div>`).join("")}</div>
  <div class="grid g2 mt">
    <div class="card"><h3>${I("co2")} kg CO₂ per kWh</h3><div class="sub">Grid = this site's hourly-weighted average</div><div class="chart md"><canvas id="ef-kg"></canvas></div></div>
    <div class="card"><h3>${I("rupee")} ₹ per kWh</h3><div class="sub">Diesel: ₹${P.diesel_per_l}/L ÷ ${S.consts.diesel_kwh_per_l} kWh/L</div><div class="chart md"><canvas id="ef-rs"></canvas></div></div>
  </div>
  <div class="card mt"><h3>${I("bulb")} Top 5 cuts · t / yr</h3><div class="sub">Each re-simulates all 8,760 hours of this site. Pink = costs more than today.</div><div id="ef-tips">${loading}</div></div>`;
  const hb = (id, vals, fmt) => chart(id, { type: "bar", data: { labels: src.map((s) => s.k), datasets: [bar("", vals, src.map((s) => s.col))] },
    options: { indexAxis: "y", scales: { x: { grid: { color: css("--grid") }, border: { display: false }, beginAtZero: true }, y: { grid: { display: false } } }, plugins: { tooltip: { callbacks: { label: (x) => fmt(x.raw) } } } } });
  hb("ef-kg", src.map((s) => s.kg), (v) => v.toFixed(3) + " kg/kWh"); hb("ef-rs", src.map((s) => s.rs), (v) => "₹" + v.toFixed(2));
  const e = await api(`/api/site/${S.site.id}/efficiency`);
  if (!$("#ef-tips")) return;
  const mx = Math.max(...e.tips.map((t) => t.t_saved));
  $("#ef-tips").innerHTML = e.tips.map((t, i) => `<div class="row" style="padding:8px 0;border-bottom:1px solid var(--grid)"><b style="width:24px;font-size:18px;color:var(--ink-3)">${i + 1}</b>${I(t.tip.includes("Shift") ? "clock" : t.tip.includes("LED") ? "bulb" : t.tip.includes("solar") ? "sun" : t.tip.includes("battery") ? "battery" : "leaf", "lg")}
    <div style="flex:1;min-width:200px"><b>${h(t.tip)}</b><div class="gauge" style="height:10px;margin:6px 0 0"><div class="fill" style="width:${(t.t_saved / mx) * 100}%;background:${t.inr_saved < 0 ? c.loss : c.good}"></div></div></div>
    <div style="text-align:right;min-width:150px"><div style="font-size:22px;font-weight:800">${n0(t.t_saved)} t</div><div class="small ${t.inr_saved < 0 ? "" : "muted"}" style="${t.inr_saved < 0 ? `color:${c.crit}` : ""}">${t.inr_saved < 0 ? "costs " + inr(-t.inr_saved) : "saves " + inr(t.inr_saved)}/yr</div></div></div>`).join("");
}

/* ================================================================== DATA (C ingest) */
async function vData(m) {
  const o = await overview(), c = COL();
  m.innerHTML = title("upload", "Data & upload", "Any meter, any interval → one row per hour. Every file is fingerprinted (SHA-256) and kept.", "Problem 1") + `
  <div class="grid g4">${[["sun", "Solar inverter", "solar"], ["bolt", "Grid meter", "grid"], ["fuel", "Diesel logbook", "diesel"], ["layers", "Combined CSV", "combined"]].map(([ic, t, k]) =>
    `<div class="fmt"><b>${I(ic)} ${t}</b><code>${h(o.formats[k])}</code></div>`).join("")}</div>
  <div class="grid g3 mt">
    <div class="card"><h3>${I("upload")} Upload a CSV</h3><div class="sub">Type is detected from the columns. Exact re-uploads are refused; overlapping hours are blocked.</div>
      ${can("admin") ? `<label class="drop" id="drop">${I("upload", "xl")}<div><b>Drop CSV</b></div><input type="file" id="file" accept=".csv" multiple hidden></label><div id="upres" class="mt"></div>`
      : `<div class="warnbox">${I("lock")} Admin only</div>`}
      <div class="row mt"><a class="btn ghost sm" href="/api/site/${S.site.id}/export.csv" id="dl">${I("download")} 8,760-hour CSV</a>
      ${can("admin") ? `<button class="btn ghost sm" id="nasa">${I("cloud")} NASA weather</button>` : ""}</div></div>
    <div class="card span2"><h3>${I("clock")} Every hour of the year</h3><div class="sub">Each column is a day, each row an hour (00 at top). Top block: solar. Bottom block: grid.</div>
      <canvas id="cov" width="365" height="52"></canvas>
      ${legend([[css("--brand-2"), "Meter"], [c.grid, "Estimated (approved)"], [c.warn, "Partial hour"], [c.crit, "Missing"], [css("--serious"), "Rule-flagged"], [css("--surface-2"), "Night (0 by physics)"]])}
      <div class="grid g4 mt">
        <div class="tile"><div class="k">${I("db")} Hourly rows</div><div class="v">${n0(o.hours)}</div></div>
        <div class="tile"><div class="k">${I("file")} Files</div><div class="v">${o.uploads.length}</div></div>
        <div class="tile"><div class="k">${I("puzzle")} Estimated</div><div class="v">${o.quality.estimated_hours}</div></div>
        <div class="tile"><div class="k">${I("x")} Missing</div><div class="v">${o.quality.missing_hours}</div></div></div></div>
  </div>
  <div class="card mt"><h3>${I("file")} Files ${tip("Append-only. Every file is kept with its SHA-256 fingerprint.")}</h3><table class="t"><tr><th>#</th><th>File</th><th>Type</th><th class="r">Rows</th><th>SHA-256</th><th>By</th><th>When</th></tr>
    ${o.uploads.map((u) => `<tr><td>${u.id}</td><td><b>${h(u.filename)}</b></td><td><span class="st info">${h(u.kind)}</span></td><td class="r">${n0(u.n_rows)}</td><td class="mono">${u.sha256.slice(0, 16)}…</td><td>${h(u.uploaded_by)}</td><td class="small">${h(u.uploaded_at)}</td></tr>`).join("")}</table></div>
  ${can("admin") ? `<div class="card mt"><h3>${I("plus")} Add site</h3><div class="sub">Campus, factory, hostel block: each gets its own sealed ledger.</div>
    <div class="row"><input id="ns-name" type="text" placeholder="Site name" style="max-width:220px"><select id="ns-kind" style="max-width:130px"><option value="college">College</option><option value="factory">Factory</option></select>
    <input id="ns-lat" type="number" placeholder="Lat" value="12.97" style="max-width:100px"><input id="ns-lon" type="number" placeholder="Lon" value="77.59" style="max-width:100px"><input id="ns-kwp" type="number" placeholder="kWp" value="300" style="max-width:100px">
    <button class="btn" id="ns-go">${I("plus")} Create</button></div></div>` : ""}`;
  $("#dl").onclick = async (e) => { e.preventDefault(); const r = await fetch(`/api/site/${S.site.id}/export.csv`, { headers: { Authorization: "Bearer " + S.token } }); const b = await r.blob(); const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = `satyaledger_${S.site.id}_hourly.csv`; a.click(); };
  drawCoverage();
  if (can("admin")) {
    const drop = $("#drop"), inp = $("#file");
    const send = async (files) => {
      for (const f of files) {
        $("#upres").innerHTML = loading;
        try { const r = await api(`/api/site/${S.site.id}/upload`, { body: { filename: f.name, content: await f.text() } });
          $("#upres").innerHTML = `<div class="card" style="padding:12px"><span class="st pass">${I("check")} ${h(r.kind)}</span> <b>${h(r.file)}</b>
            <div class="grid g3 mt">${r.raw_rows != null ? `<div class="tile"><div class="k">Raw rows</div><div class="v" style="font-size:22px">${n0(r.raw_rows)}</div></div><div class="tile"><div class="k">→ Hourly rows</div><div class="v" style="font-size:22px">${n0(r.hourly_rows)}</div></div><div class="tile"><div class="k">Duplicates blocked</div><div class="v" style="font-size:22px;color:${r.duplicates_blocked ? c.crit : "inherit"}">${n0(r.duplicates_blocked)}</div></div>` : `<div class="tile"><div class="k">Rows</div><div class="v" style="font-size:22px">${n0(r.rows)}</div></div>`}</div>
            <div class="mono mt">${r.sha256}</div></div>`;
          toast("Ingested and re-sealed"); S.ov = null;
        } catch (e) { $("#upres").innerHTML = `<div class="warnbox">${I("warn")} ${h(e.message)}</div>`; }
      }
    };
    inp.onchange = () => send(inp.files);
    drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
    drop.ondragleave = () => drop.classList.remove("over");
    drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); send(e.dataTransfer.files); };
    $("#nasa").onclick = async () => { toast("Contacting NASA POWER …"); try { const r = await api(`/api/site/${S.site.id}/weather/nasa`, { body: {} }); toast(`Weather loaded: ${n0(r.rows)} hours`); } catch (e) { toast("NASA POWER unavailable: " + e.message, 4000); } };
    $("#ns-go").onclick = async () => {
      try { await api("/api/sites", { body: { name: $("#ns-name").value || "New site", kind: $("#ns-kind").value, lat: +$("#ns-lat").value, lon: +$("#ns-lon").value, kwp: +$("#ns-kwp").value } });
        const me = await api("/api/me"); S.sites = me.sites; S.site = S.sites.at(-1); localStorage.setItem("sl_site", S.site.id); S.ov = null; fillSites(); toast("Site created: upload its meter files"); render();
      } catch (e) { toast(e.message); }
    };
  }
}
async function drawCoverage() {
  const cv = await api(`/api/site/${S.site.id}/coverage`);
  const cnv = $("#cov"); if (!cnv) return; const ctx = cnv.getContext("2d");
  const col = { m: css("--brand-2"), e: css("--gridc"), p: css("--warning"), x: css("--critical"), f: css("--serious"), n: css("--surface-2") };
  const days = Math.floor(cv.solar.length / 24);
  cnv.width = days; ctx.fillStyle = css("--surface"); ctx.fillRect(0, 0, days, 52);
  [["solar", 0], ["grid_import", 28]].forEach(([k, y0]) => {
    for (let i = 0; i < cv[k].length; i++) { const d = Math.floor(i / 24), hr = i % 24; ctx.fillStyle = col[cv[k][i]] || col.m; ctx.fillRect(d, y0 + hr, 1, 1); }
  });
}

/* ================================================================== GAPS (D) */
async function vGaps(m) {
  const g = await api(`/api/site/${S.site.id}/gaps`), c = COL(), q = g.quality, mc = g.monte_carlo;
  const est = g.estimates;
  const rs = Object.entries(g.reasons);
  const icon = { "meter gap": "x", "partial hour": "clock", "solar at night": "moon", "stuck meter": "lock", "above clear-sky physics cap": "sun" };
  m.innerHTML = title("puzzle", "Gap filling", `Missing hours are estimated by ${h(g.method)}, capped by ${h(g.physics)}, and need a human decision. Undecided counts as rejected.`, "Problem 4") + `
  <div class="grid g5">${rs.map(([r, n]) => `<div class="card tile"><div class="k">${I(icon[r] || "puzzle")} ${h(r)}</div><div class="v">${n}</div><div class="d">hours</div></div>`).join("")}
    <div class="card tile"><div class="k">${I("check")} Decisions</div><div class="v" style="font-size:22px"><span style="color:${c.good}">${g.counts.approved}✔</span> <span style="color:${c.crit}">${g.counts.rejected}✖</span> <span class="muted">${g.counts.undecided}?</span></div><div class="d">approved · rejected · undecided</div></div></div>
  <div class="grid g3 mt">
    <div class="card"><h3>${I("gauge")} Materiality</h3><div class="sub">CO₂ in estimated hours ÷ total CO₂. Over 5% must be disclosed.</div>
      <div class="v" style="font-size:34px;font-weight:800">${pct(q.materiality, 2)}</div>
      <div class="gauge"><div class="fill" style="width:${Math.min(q.materiality / 0.1, 1) * 100}%;background:${q.material ? c.crit : c.good}"></div><div class="mark" style="left:50%"></div></div>
      <div class="between small muted"><span>0%</span><span>5% threshold</span><span>10%</span></div>
      <div class="mt"><span class="st ${q.material ? "fail" : "pass"}">${q.material ? I("warn") + " Disclose" : I("check") + " Below 5%"}</span></div></div>
    <div class="card"><h3>${I("layers")} Monte Carlo: ${n0(mc.runs)} runs</h3><div class="sub">Every approved estimate drawn from its q10–q90 band. P5–P95 range.</div>
      <div class="small muted">Total CO₂</div><div style="font-size:24px;font-weight:800">${n1(mc.co2_t[0])} – ${n1(mc.co2_t[2])} t</div>
      <div class="small muted mt">Solar share</div><div style="font-size:24px;font-weight:800">${pct(mc.solar_share[0], 2)} – ${pct(mc.solar_share[2], 2)}</div>
      <div class="small muted mt">${I("puzzle")} ${mc.n} estimates</div></div>
    <div class="card"><h3>${I("search")} Strangest readings</h3><div class="sub">Measured hours ranked by anomaly score, for a human to look at</div>
      <div class="scroll" style="max-height:200px">${g.anomalies.slice(0, 8).map((a) => `<div class="row" style="padding:4px 0;cursor:pointer" data-trace="hour:${a.ts}"><span class="mono" style="width:120px">${a.ts}</span>
        <div class="gauge" style="flex:1;height:8px;margin:0"><div class="fill" style="width:${a.score * 100}%;background:${a.flag ? c.crit : c.warn}"></div></div><span class="small" style="width:150px">${n0(a.solar_kwh)} vs ~${n0(a.expected_kwh)} kWh${a.flag ? " · " + h(a.flag.split(" (")[0]) : ""}</span></div>`).join("")}</div></div>
  </div>
  <div class="card mt"><div class="between"><div><h3>${I("puzzle")} Estimates</h3><div class="sub">Bar = q10–q90 range · black tick = estimate · red line = physics cap. Click a row to see its day.</div></div>
    ${can("admin") ? `<div class="row"><button class="btn sm" id="g-appr">${I("check")} Approve all</button><button class="btn ghost sm" id="g-rej">${I("x")} Reject all</button><button class="btn ghost sm" id="g-rerun">${I("layers")} Re-run</button></div>` : `<span class="st info">${I("lock")} Admin</span>`}</div>
    <div class="grid g3"><div class="span2 scroll"><table class="t"><tr><th>Hour</th><th></th><th>Why</th><th>Range</th><th class="r">kWh</th><th></th>${can("admin") ? "<th></th>" : ""}</tr>
    ${est.map((e) => { const mx = Math.max(e.cap || e.high, e.high, 1) * 1.1; return `<tr data-ts="${e.ts}" class="erow" style="cursor:pointer"><td class="mono">${e.ts}</td><td>${I(e.source === "solar" ? "sun" : "bolt")}</td><td class="small">${h(e.reason)}</td>
      <td><div class="rng"><div class="band ${e.source === "solar" ? "" : "g"}" style="left:${e.low / mx * 100}%;width:${Math.max((e.high - e.low) / mx * 100, 1)}%"></div><div class="mid" style="left:${e.kwh / mx * 100}%"></div>${e.cap != null ? `<div class="cap" style="left:${e.cap / mx * 100}%"></div>` : ""}</div></td>
      <td class="r" style="white-space:nowrap">${n1(e.kwh)}<div class="small muted">${n0(e.low)}–${n0(e.high)}</div></td>
      <td>${e.decision === "approve" ? `<span class="st pass">✔ Estimated</span>` : e.decision === "reject" ? `<span class="st fail">✖ Rejected</span>` : `<span class="st info">?</span>`}</td>
      ${can("admin") ? `<td style="white-space:nowrap"><button class="btn sm" data-d="approve" data-id="${e.id}" title="Approve">✔</button> <button class="btn ghost sm" data-d="reject" data-id="${e.id}" title="Reject">✖</button></td>` : ""}</tr>`; }).join("")}</table></div>
    <div><h3 id="g-dtitle">${I("sun")} Day view</h3><div class="sub">Measured hours vs the estimate band</div><div class="chart"><canvas id="g-day"></canvas></div></div></div></div>`;
  const decide = async (ids, d) => { await api(`/api/site/${S.site.id}/gaps/decide`, { body: { ids, decision: d } }); S.ov = null; toast(`${ids.length} ${d === "approve" ? "approved" : "rejected"}`); render(); };
  $$("[data-d]").forEach((b) => (b.onclick = (e) => { e.stopPropagation(); decide([+b.dataset.id], b.dataset.d); }));
  if (can("admin")) {
    $("#g-appr").onclick = () => decide(est.filter((e) => e.cap == null || e.kwh <= e.cap).map((e) => e.id), "approve");
    $("#g-rej").onclick = () => decide(est.map((e) => e.id), "reject");
    $("#g-rerun").onclick = async () => { toast("Training models …"); await api(`/api/site/${S.site.id}/gaps/rerun`, { body: {} }); S.ov = null; render(); };
  }
  const showDay = async (ts) => {
    const d = await api(`/api/site/${S.site.id}/day/${ts.slice(0, 10)}`);
    if (!$("#g-dtitle")) return;
    const dayEst = est.filter((e) => e.ts.slice(0, 10) === ts.slice(0, 10));
    const src = dayEst.find((e) => e.ts === ts)?.source || "solar";
    const meas = d.ts.map((t, i) => (src === "solar" ? d.solar_used[i] + d.solar_unused[i] : d.imp[i]));
    const byTs = Object.fromEntries(dayEst.filter((e) => e.source === src).map((e) => [e.ts, e]));
    $("#g-dtitle").innerHTML = `${I(src === "solar" ? "sun" : "bolt")} ${ts.slice(0, 10)} · ${src}`;
    chart("g-day", { type: "bar", data: { labels: d.ts.map((t) => t.slice(11, 13)), datasets: [
      bar("Ledger value", d.ts.map((t, i) => (byTs[t] ? null : meas[i])), src === "solar" ? c.solar : c.grid),
      bar("Estimate range q10–q90", d.ts.map((t) => (byTs[t] ? [byTs[t].low, byTs[t].high] : null)), css("--axis"), { borderSkipped: false }),
      { type: "line", label: "Estimate (q50)", data: d.ts.map((t) => (byTs[t] ? byTs[t].kwh : null)), borderColor: c.ink, backgroundColor: c.ink, pointRadius: 5, showLine: false }] },
      options: { scales: { x: { stacked: true, grid: { display: false } }, y: { beginAtZero: true, grid: { color: css("--grid") }, border: { display: false } } } } });
  };
  $$(".erow").forEach((r) => (r.onclick = () => showDay(r.dataset.ts)));
  if (est.length) showDay(est.find((e) => e.reason === "meter gap" && e.source === "solar")?.ts || est[0].ts);
}

/* ================================================================== CHECKS (E) */
async function vChecks(m) {
  const { checks } = await api(`/api/site/${S.site.id}/checks`), c = COL();
  const st = { pass: ["pass", "check", "Pass"], warn: ["warn", "warn", "Review"], fail: ["fail", "x", "Caught"] };
  const ov = checks.find((x) => x.id === "overlap"), bill = checks.find((x) => x.id === "bill"), cert = checks.find((x) => x.id === "certs");
  m.innerHTML = title("scale", "Double counting", "Five checks run on every hour. Solar is counted once, by one source, and only if it was not sold.", "Problem 5") + `
  <div class="grid g5">${checks.map((k) => `<div class="card tile"><div class="between"><span>${I(k.icon, "lg")}</span><span class="st ${st[k.status][0]}">${I(st[k.status][1])} ${st[k.status][2]}</span></div>
    <div style="font-weight:700;margin-top:10px">${h(k.title)} ${tip(k.detail)}</div><div style="font-size:20px;font-weight:800;margin:8px 0 0">${h(k.value)}</div></div>`).join("")}</div>
  <div class="grid g3 mt">
    <div class="card"><h3>${I("layers")} Made vs reported</h3><div class="sub">Hours re-sent in an overlapping upload</div><div class="chart md"><canvas id="ck-dup"></canvas></div>
      ${ov.made ? `<div class="row" style="justify-content:center;font-size:22px;font-weight:800"><span style="color:var(--solar)">100</span>→<span style="color:var(--loss)">${Math.round(ov.reported / ov.made * 100)}</span>${I("x")}<span class="st pass">${I("check")} 100 kept</span></div>` : ""}</div>
    <div class="card"><h3>${I("bill")} Ledger vs bill</h3><div class="sub">Difference by month; ±2% allowed</div><div class="chart md"><canvas id="ck-bill"></canvas></div></div>
    <div class="card"><h3>${I("cert")} Certificates</h3><div class="sub">A certificate can be sold once. Sold solar can't be claimed again.</div>
      <div class="scroll" style="max-height:230px"><table class="t"><tr><th>Certificate</th><th class="r">MWh</th><th>Status</th></tr>${(cert.certs || []).map((x) => {
        const dup = (cert.certs || []).filter((y) => y.cert_id === x.cert_id && y.status === "sold").length > 1;
        return `<tr><td class="mono">${h(x.cert_id)}<div class="small muted">${h(x.buyer)}</div></td><td class="r">${n1(x.mwh)}</td><td>${dup ? `<span class="st fail">✖ sold twice</span>` : x.status === "sold" ? `<span class="st warn">sold</span>` : `<span class="st pass">retained</span>`}</td></tr>`; }).join("")}</table></div></div>
  </div>`;
  if (ov.made) chart("ck-dup", { type: "bar", data: { labels: ["Made (counted)", "Re-upload reported", "If summed"], datasets: [bar("kWh", [ov.made, ov.reported, ov.made + ov.reported], [c.solar, c.loss, c.crit])] }, options: { scales: axes("kWh") } });
  const months = bill.months || [];
  chart("ck-bill", { type: "bar", data: { labels: months.map((x) => mlabel(x.month)), datasets: [bar("Ledger − bill", months.map((x) => x.diff * 100), months.map((x) => (x.ok ? c.good : c.crit)), { borderSkipped: false }),
    { type: "line", label: "+2%", data: months.map(() => 2), borderColor: c.ink2, borderWidth: 1, borderDash: [4, 4], pointRadius: 0 }, { type: "line", label: "−2%", data: months.map(() => -2), borderColor: c.ink2, borderWidth: 1, borderDash: [4, 4], pointRadius: 0 }] },
    options: { scales: axes("%", { y: { beginAtZero: true } }), plugins: { tooltip: { callbacks: { label: (x) => `${x.dataset.label}: ${(+x.raw).toFixed(2)}%` } } } } });
}

/* ================================================================== PROOF (F) */
async function vProof(m) {
  const o = await overview(), c = COL();
  const L = [["db", "DB triggers", "UPDATE/DELETE refused"], ["hash", "Reading hash", "SHA-256 per reading"], ["layers", "Day & month seals", "Merkle roots"], ["file", "Raw files", "original kept + hashed"], ["link", "Action chain", "every action linked"], ["qr", "Year seal + QR", "printed on report"]];
  m.innerHTML = title("lock", "Proof & verify", "Records can't be quietly edited later. If one is, Verify names the exact reading.", "Problem 6") + `
  <div class="layers" id="layers">${L.map((l, i) => `<div class="layer" id="ly${i}">${I(l[0])}<b>${l[1]}</b><span>${l[2]}</span></div>`).join("")}</div>
  <div class="grid g3 mt">
    <div class="card span2"><div class="between"><h3>${I("shield")} Verify</h3>${can("auditor") ? `<button class="btn" id="vbtn">${I("search")} Verify now</button>` : `<span class="st info">${I("lock")} Auditor or Admin</span>`}</div>
      <div id="vres" class="mt">${S.lastVerify ? "" : `<div class="row muted" style="font-size:22px;gap:18px">${I("hash", "lg")}${I("layers", "lg")}${I("file", "lg")}${I("link", "lg")}${I("qr", "lg")}</div>`}</div></div>
    <div class="card"><h3>${I("qr")} Year seal</h3><div class="sub">Printed on the report with a QR that re-checks it</div><div class="mono">${h(o.year_seal)}</div>
      ${can("auditor") ? `<button class="btn ghost sm mt" id="rep">${I("file")} Report</button>` : ""}</div>
  </div>
  ${can("admin") ? `<div class="card mt" style="border:2px dashed ${c.crit}"><div class="between"><div><h3>${I("warn")} Demo: tamper</h3><div class="sub">Plays an insider who wants a better number: shrink one hour's grid reading so a ~40% solar hour reads 80%.</div></div>
    <div class="row"><button class="btn danger" id="t-naive">${I("bolt")} Edit value</button><button class="btn danger" id="t-insider">${I("hash")} Edit + rehash</button><button class="btn ghost" id="t-restore">${I("check")} Restore</button></div></div><div id="tres"></div></div>` : ""}
  ${can("auditor") ? `<div class="card mt"><div class="between"><h3>${I("link")} Action chain</h3><span id="chainst"></span></div><div class="scroll" id="alog">${loading}</div></div>` : ""}`;
  if (S.lastVerify) showVerify(S.lastVerify);
  if (S.lastTamper) showTamper(S.lastTamper);
  if (can("auditor")) {
    $("#vbtn").onclick = runVerify;
    $("#rep").onclick = () => window.open(`/report/${S.site.id}?token=${encodeURIComponent(S.token)}`, "_blank");
    loadAudit();
  }
  if (can("admin")) {
    const tam = async (mode) => { try { const r = await api(`/api/site/${S.site.id}/tamper`, { body: { mode } }); S.lastTamper = r; S.ov = null; showTamper(r); toast("Reading altered. Now press Verify."); } catch (e) { toast(e.message); } };
    $("#t-naive").onclick = () => tam("naive"); $("#t-insider").onclick = () => tam("insider");
    $("#t-restore").onclick = async () => { const r = await api(`/api/site/${S.site.id}/restore`, { body: {} }); S.lastTamper = null; S.ov = null; toast(`${r.restored} reading(s) restored`); $("#tres").innerHTML = ""; runVerify(); };
  }
}
function showTamper(r) {
  const el = $("#tres"); if (!el) return;
  el.innerHTML = `<div class="grid g3 mt">
    <div class="tile"><div class="k">${I("db")} 1. UPDATE</div><div style="font-weight:800;color:var(--good-ink);margin-top:6px;font-size:18px">✔ Blocked</div></div>
    <div class="tile"><div class="k">${I("warn")} 2. Superuser edit</div><div style="font-weight:800;margin-top:6px">${h(r.source)} · ${h(r.ts)}</div><div>${n1(r.from_kwh)} → <b style="color:var(--critical)">${n1(r.to_kwh)} kWh</b>${r.mode === "insider" ? " + hash rewritten" : ""}</div></div>
    <div class="tile"><div class="k">${I("sun")} That hour</div><div style="font-size:26px;font-weight:800">${pct(r.share_before, 0)} → <span style="color:var(--critical)">${pct(r.share_after, 0)}</span> solar</div><div class="small muted">CO₂ ${n0(r.co2_before_kg)} → ${n0(r.co2_after_kg)} kg</div></div></div>`;
}
async function runVerify() {
  const b = $("#vbtn"); if (b) { b.disabled = true; b.innerHTML = `<div class="spin" style="width:16px;height:16px;border-width:2px"></div> Verifying`; }
  $$(".layer").forEach((l) => (l.className = "layer"));
  try { const v = await api(`/api/site/${S.site.id}/verify`); S.lastVerify = v; setVerifyChip(); await animateLayers(v); showVerify(v); loadAudit(); }
  catch (e) { toast(e.message); }
  if (b) { b.disabled = false; b.innerHTML = `${I("search")} Verify now`; }
}
const layerState = (v) => [true, !v.changed.some((x) => !x.hash_matches_fields), !v.bad_days.length, !v.files_bad.length, v.chain.ok, v.year_seal === v.published_year_seal && !v.bad_days.length];
async function animateLayers(v) { if (!$("#ly0")) return; const s = layerState(v); for (let i = 0; i < 6; i++) { await new Promise((r) => setTimeout(r, 140)); const l = $("#ly" + i); if (l) l.className = "layer " + (s[i] ? "ok" : "bad"); } }
function showVerify(v) {
  if (!$("#vres")) return;
  const s = layerState(v); s.forEach((ok, i) => { const l = $("#ly" + i); if (l) l.className = "layer " + (ok ? "ok" : "bad"); });
  $("#vres").innerHTML = `<div class="bigstatus ${v.ok ? "ok" : "bad"}">${I(v.ok ? "check" : "x", "xl")}<div><div class="v">${v.ok ? "Intact" : `${v.changed.length} reading${v.changed.length === 1 ? "" : "s"} changed`}</div>
    <div class="row" style="gap:16px">${I("hash")} ${n0(v.checked_readings)} ${I("layers")} ${v.checked_days} + ${v.checked_months} ${I("link")} ${v.chain.n} ${I("clock")} ${v.ms} ms</div></div></div>
    ${v.changed.map((x) => `<div class="caught"><div class="between"><b>${I("search")} Reading #${x.reading_id} · ${h(x.source)} · ${h(x.ts)}</b><button class="btn ghost sm" data-trace="hour:${x.ts}">${I("link")} Trail</button></div>
      <div class="row mt"><div><div class="small muted">${I("lock")} Sealed</div><div class="was">${n2(x.original_kwh)} kWh</div></div><div style="font-size:26px">→</div><div><div class="small muted">${I("db")} Now</div><div class="now">${n2(x.now_kwh)} kWh</div></div>
      <div class="row" style="flex:1;min-width:220px;justify-content:flex-end">${x.hash_matches_fields ? "" : `<span class="st fail">${I("hash")} hash</span>`}${x.day_seal_broken ? `<span class="st fail">${I("layers")} day seal</span>` : ""}<span class="st pass">${I("file")} ${h(x.file)}</span></div></div></div>`).join("")}`;
}
async function loadAudit() {
  const el = $("#alog"); if (!el) return;
  const a = await api(`/api/site/${S.site.id}/audit`);
  if (!$("#alog")) return;
  $("#chainst").innerHTML = a.chain.ok ? `<span class="st pass">${I("check")} chain intact · ${a.chain.n} actions</span>` : `<span class="st fail">${I("x")} broken at #${a.chain.broken_at}</span>`;
  el.innerHTML = `<div class="chain">${a.entries.slice(0, 60).map((e) => sealBlk(e.action.startsWith("GAP") ? "puzzle" : e.action === "VERIFY" ? "search" : e.action === "SEAL" ? "lock" : e.action.includes("UPLOAD") ? "upload" : "link",
    `#${e.id} ${e.action}`, `${h(e.actor)} (${h(e.role)}) · ${h(e.at)}<br><span class="mono">prev ${e.prev_hash.slice(0, 12)}… → ${e.hash.slice(0, 12)}…</span>`, true)).join("")}</div>`;
}

/* ================================================================== CLAIMS (G) */
async function vClaims(m) {
  const ex = ["We are 60% solar", "Our campus runs on 29% solar power", "In May we were 45% solar", "We are carbon neutral", "We emitted 1,300 tonnes of CO2 this year", "We cut emissions by 20%"];
  m.innerHTML = title("chat", "Claim checker", "Paste a sustainability sentence. The ledger judges it. Verdicts mean “consistent with this ledger”, never “certified”.", "G") + `
  <div class="card"><div class="row"><input type="text" id="cl-in" placeholder="e.g. We are 60% solar" style="flex:1;font-size:16px;padding:12px"><button class="btn" id="cl-go" style="padding:12px 20px">${I("search")} Check</button></div>
    <div class="chips mt">${ex.map((x) => `<button>${h(x)}</button>`).join("")}</div>
    </div>
  <div id="cl-out" class="mt"></div>`;
  const run = async () => {
    const text = $("#cl-in").value.trim(); if (!text) return;
    $("#cl-out").innerHTML = loading;
    const r = await api(`/api/site/${S.site.id}/claim`, { body: { text } }); S.claim = r; showClaim(r);
  };
  $("#cl-go").onclick = run; $("#cl-in").onkeydown = (e) => e.key === "Enter" && run();
  $$(".chips button").forEach((b) => (b.onclick = () => { $("#cl-in").value = b.textContent; run(); }));
  if (S.claim) { $("#cl-in").value = S.claim.text; showClaim(S.claim); }
}
function showClaim(r) {
  if (!$("#cl-out")) return;
  const ic = { Supported: "check", "Partly true": "warn", "Not supported": "x", "Cannot check": "q" }[r.verdict];
  const f = r.facts;
  $("#cl-out").innerHTML = `<div class="verdict ${r.verdict.split(" ")[0]}">${I(ic, "xl")}<div><div class="v">${h(r.verdict)}</div><div style="color:var(--ink)">“${h(r.text)}”</div></div></div>
  <div class="grid g3 mt"><div class="card span2"><h3>${I("search")} Why</h3><p style="font-size:16px;font-weight:600">${h(r.why)}</p>
    ${r.better ? `<h3>${I("chat")} Say this instead</h3><p style="font-size:15px;padding:12px;border-radius:10px;background:var(--brand-2)">${h(r.better)}</p>` : ""}
    <div class="small muted">${I("shield")} consistent with this ledger, not certified ${tip("Parsed by " + r.parser + ": " + JSON.stringify(r.parsed))}</div></div>
  <div class="card"><h3>${I("db")} Ledger · ${h(r.scope)}</h3>
    <div class="tile mt"><div class="k">${I("sun")} Solar used</div><div class="v" style="font-size:24px">${f.hourly_solar_pct.toFixed(1)}%</div></div>
    <div class="tile mt"><div class="k">${I("cert")} Claimable</div><div class="v" style="font-size:24px">${f.claimable_solar_pct.toFixed(1)}%</div></div>
    <div class="tile mt"><div class="k">${I("bill")} Bill view</div><div class="v" style="font-size:24px">${f.bill_view_solar_pct.toFixed(1)}%</div></div>
    <div class="tile mt"><div class="k">${I("co2")} CO₂</div><div class="v" style="font-size:24px">${n0(f.co2_t)} t</div></div></div></div>`;
}

/* ================================================================== PLANNER (H) */
const PRICE_LABELS = { grid_per_kwh: ["Grid", "₹/kWh"], solar_ipp_per_kwh: ["Solar IPP", "₹/kWh"], export_credit_per_kwh: ["Export credit", "₹/kWh"], diesel_per_l: ["Diesel", "₹/L"],
  battery_per_kwh: ["Battery", "₹/kWh"], efficiency_per_kwh_yr: ["Efficiency", "₹ per kWh/yr saved"], green_power_premium_per_kwh: ["Green power premium", "₹/kWh"] };
function sliders() {
  const sl = [["efficiency_pct", "Efficiency", "%", 0, 30, 1, "bulb"], ["shift_kw", "Load shift 18–21h → 11–14h", "kW", 0, 300, 10, "clock"], ["extra_kwp", "Extra solar", "kWp", 0, 600, 10, "sun"], ["battery_kwh", "Battery", "kWh", 0, 1500, 50, "battery"]];
  return sl.map(([k, t, u, a, b, s, ic]) => `<div class="slider"><div class="top"><span>${I(ic)} ${t}</span><b><span id="v-${k}">${S.levers[k]}</span> <small class="muted">${u}</small></b></div><input type="range" data-k="${k}" min="${a}" max="${b}" step="${s}" value="${S.levers[k]}"></div>`).join("");
}
function priceBox() {
  return `<div class="prices">${Object.entries(PRICE_LABELS).map(([k, [t, u]]) => `<span>${t} <span class="small muted">${u}</span></span><input type="number" data-p="${k}" value="${S.prices[k]}">`).join("")}</div>`;
}
async function vPlanner(m) {
  m.innerHTML = title("sliders", "Reduction planner", "Move a slider: all 8,760 hours are re-simulated. Battery charges only from surplus solar, keeps a 40% outage reserve and discharges in the evening.", "H") + `
  <div class="grid g3"><div class="card">${sliders()}<details><summary style="cursor:pointer;font-weight:600">${I("rupee")} Prices</summary><div class="mt">${priceBox()}</div></details></div>
    <div class="span2"><div class="grid g3" id="pl-tiles">${loading}</div><div id="pl-warn" class="mt"></div>
      <div class="card mt"><h3>${I("trophy")} Options <span class="small" style="color:var(--loss)">■ loses money</span></h3><div class="sub">t CO₂ saved per year. <span style="color:var(--loss);font-weight:700">Pink = loses money</span> (no saving, or payback longer than the asset's life).</div><div class="chart md"><canvas id="pl-opt"></canvas></div><div id="pl-optt"></div></div></div></div>`;
  let tm;
  const run = async () => {
    const r = await api(`/api/site/${S.site.id}/plan`, { body: { levers: S.levers, prices: S.prices } }), c = COL();
    if (!$("#pl-tiles")) return;
    $("#pl-tiles").innerHTML = [
      ["co2", "CO₂ per year", `${n0(r.new.co2_t)}<small>t</small>`, `▼ ${n0(r.co2_saved_t)} t (${pct(r.co2_saved_t / r.base.co2_t, 0)})`],
      ["rupee", "₹ saved / yr", inr(r.inr_saved), ""],
      ["bill", "Investment", inr(r.investment), ""],
      ["clock", "Payback", r.payback_yr == null ? "never" : r.payback_yr === 0 ? "instant" : `${n1(r.payback_yr)}<small>yr</small>`, ""],
      ["export", "Solar exported", pct(r.new.export_pct), r.new.export_pct > 0.1 ? "⚠ over 10%" : ""],
      ["sun", "Solar share", pct(r.new.solar_used_kwh / r.new.load_kwh), `was ${pct(r.base.solar_used_kwh / r.base.load_kwh)}`],
    ].map(([ic, k, v, d]) => `<div class="card tile"><div class="k">${I(ic)} ${k}</div><div class="v">${v}</div><div class="d">${d}</div></div>`).join("");
    $("#pl-warn").innerHTML = r.export_warn ? `<div class="warnbox">${I("warn")} ${pct(r.new.export_pct)} exported ${I("export")} → add battery or shift load</div>` : "";
    const o = r.options;
    chart("pl-opt", { type: "bar", data: { labels: o.map((x) => x.label), datasets: [bar("t CO₂ saved/yr", o.map((x) => x.co2_saved_t), o.map((x) => (x.loses_money ? c.loss : c.grid)))] },
      options: { indexAxis: "y", scales: { x: { beginAtZero: true, grid: { color: css("--grid") }, border: { display: false }, title: { display: true, text: "t CO₂ saved per year" } }, y: { grid: { display: false } } },
        plugins: { tooltip: { callbacks: { label: (x) => { const k = o[x.dataIndex]; return [`${n1(k.co2_saved_t)} t/yr`, `${inr(k.inr_saved)}/yr saved`, `invest ${inr(k.investment)}`, `payback ${k.payback_yr == null ? "never" : k.payback_yr === 0 ? "instant" : n1(k.payback_yr) + " yr"}`]; } } } } } });
    $("#pl-optt").innerHTML = `<table class="t mt"><tr><th>Option</th><th class="r">t CO₂/yr</th><th class="r">₹/yr</th><th class="r">Invest</th><th class="r">Payback</th><th></th></tr>${o.map((k) => `<tr><td>${h(k.label)}</td><td class="r">${n1(k.co2_saved_t)}</td><td class="r">${inr(k.inr_saved)}</td><td class="r">${inr(k.investment)}</td><td class="r">${k.payback_yr == null ? "never" : k.payback_yr === 0 ? "instant" : n1(k.payback_yr) + " yr"}</td><td>${k.loses_money ? `<span class="st fail" style="color:var(--loss)">${I("rupee")} loss</span>` : `<span class="st pass">${I("check")}</span>`}</td></tr>`).join("")}</table>`;
  };
  $$("input[type=range]").forEach((x) => (x.oninput = () => { S.levers[x.dataset.k] = +x.value; $("#v-" + x.dataset.k).textContent = x.value; clearTimeout(tm); tm = setTimeout(run, 120); }));
  $$("[data-p]").forEach((x) => (x.oninput = () => { S.prices[x.dataset.p] = +x.value; clearTimeout(tm); tm = setTimeout(run, 250); }));
  run();
}

/* ================================================================== ROADMAP (I) */
async function vRoadmap(m) {
  const camp = +(localStorage.getItem("sl_campuses") || 100);
  const r = await api(`/api/site/${S.site.id}/roadmap`, { body: { levers: S.levers, prices: S.prices, campuses: camp } }), c = COL(), st = r.stages;
  const icons = ["home", "clock", "sun", "battery", "leaf"];
  m.innerHTML = title("map", "Roadmap to near-zero", "Five steps, each building on the last. Uses the planner's slider values.", "I") + `
  <div class="steps">${st.map((s, i) => `<div class="step"><div class="n">${I(icons[i])} ${i === 0 ? "TODAY" : i === 4 ? "YEAR 4+" : "YEAR " + i}</div><div class="v">${n0(s.co2_t)} t</div>
    <div class="small">${h(s.label.replace(/^.*· /, ""))}</div><div class="small muted">${i ? "−" + pct(1 - s.co2_t / st[0].co2_t, 0) + " · " + inr(s.inr_saved) + "/yr" : "baseline"}</div></div>`).join("")}</div>
  <div class="grid g3 mt">
    <div class="card span2"><h3>${I("co2")} CO₂ per step</h3><div class="sub">tonnes</div><div class="chart"><canvas id="rm-bar"></canvas></div></div>
    <div class="grid" style="align-content:start">
      <div class="card tile hero"><div class="k">${I("rupee")} Saved · 25 yrs</div><div class="v">${inr(r.savings_25y_inr)}</div><div class="d">net of investment</div></div>
      <div class="card tile"><div class="k">${I("leaf")} CO₂ avoided · 25 yrs</div><div class="v">${n0(r.co2_saved_25y_t)}<small>t</small></div></div></div>
  </div>
  <div class="grid g3 mt">
    <div class="card span2"><h3>${I("rupee")} Savings over time</h3><div class="sub">₹ crore, year by year</div><div class="chart md"><canvas id="rm-cum"></canvas></div></div>
    <div class="card"><h3>${I("layers")} × <input type="number" id="rm-n" value="${camp}" style="width:80px;display:inline-block;padding:3px 6px"> campuses</h3><div class="sub">Rough scale-up: assumes campuses like this one</div>
      <div class="tile mt"><div class="k">${I("co2")} CO₂ / yr</div><div class="v">${n0(r.scale.co2_t_per_yr / 1000)}<small>kt</small></div></div>
      <div class="tile mt"><div class="k">${I("rupee")} ₹ / yr</div><div class="v">${inr(r.scale.inr_per_yr)}</div></div>
      <div class="tile mt"><div class="k">${I("leaf")} CO₂ in 25 yrs</div><div class="v">${r.scale.co2_t_25y >= 1e6 ? n2(r.scale.co2_t_25y / 1e6) + "<small>Mt</small>" : n0(r.scale.co2_t_25y / 1000) + "<small>kt</small>"}</div></div></div>
  </div>`;
  chart("rm-bar", { type: "bar", data: { labels: st.map((s) => s.label), datasets: [bar("t CO₂/yr", st.map((s) => s.co2_t), st.map((s, i) => (i === 0 ? c.ink2 : c.good)))] },
    options: { scales: axes("t CO₂ / yr"), plugins: { tooltip: { callbacks: { label: (x) => `${n0(x.raw)} t · saves ${inr(st[x.dataIndex].inr_saved)}/yr` } } } } });
  chart("rm-cum", { type: "line", data: { labels: r.years.map((y) => "Y" + y.year), datasets: [{ label: "Cumulative ₹ cr", data: r.years.map((y) => y.cum_inr / 1e7), borderColor: c.good, borderWidth: 2, pointRadius: 0, fill: { target: "origin", above: "rgba(10,172,35,.10)", below: "rgba(220,60,61,.10)" }, tension: 0.2 }] },
    options: { interaction: { mode: "index", intersect: false }, scales: axes("₹ crore", { y: { beginAtZero: true } }), plugins: { tooltip: { callbacks: { label: (x) => `${x.raw.toFixed(2)} cr` } } } } });
  $("#rm-n").onchange = (e) => { localStorage.setItem("sl_campuses", e.target.value); render(); };
}

/* ================================================================== LIMITS (J) */
async function vLimits(m) {
  const o = await overview();
  const saved = (await api(`/api/site/${S.site.id}/limits`)).limits;
  const L = saved || { co2_limit_t: Math.round(o.totals.co2_t * 0.85), grid_cap_t: "", diesel_cap_l: Math.round(o.totals.diesel_l * 0.6), battery_kwh: 300 };
  m.innerHTML = title("gauge", "Carbon limits: enforced", "Set a yearly budget. Hour by hour, once the budget is spent, grid and diesel switch OFF: only solar (+ battery) remains.", "J") + `
  <div class="grid g4">
    <div class="card"><h3>${I("co2")} Yearly CO₂ limit</h3><input type="number" id="lm-co2" value="${L.co2_limit_t ?? ""}"><div class="small muted">t · now ${n0(o.totals.co2_t)}</div></div>
    <div class="card"><h3>${I("bolt")} Grid CO₂ cap</h3><input type="number" id="lm-grid" value="${L.grid_cap_t ?? ""}" placeholder="none"><div class="small muted">t</div></div>
    <div class="card"><h3>${I("fuel")} Diesel cap</h3><input type="number" id="lm-dsl" value="${L.diesel_cap_l ?? ""}" placeholder="none"><div class="small muted">L · now ${n0(o.totals.diesel_l)}</div></div>
    <div class="card"><h3>${I("battery")} Battery</h3><input type="number" id="lm-bat" value="${L.battery_kwh ?? 0}"><div class="small muted">kWh</div></div>
  </div>
  <div class="row mt"><button class="btn" id="lm-run">${I("gauge")} Simulate</button>${can("admin") ? `<button class="btn ghost" id="lm-save">${I("lock")} Save policy</button>` : ""}
    <span class="small muted">${saved ? `${I("lock")} ${h(saved.set_by)} · ${h(saved.at.slice(0, 10))}` : ""}</span></div>
  <div id="lm-out" class="mt"></div>`;
  const run = async () => {
    $("#lm-out").innerHTML = loading;
    const body = { co2_limit_t: $("#lm-co2").value, grid_cap_t: $("#lm-grid").value, diesel_cap_l: $("#lm-dsl").value, battery_kwh: $("#lm-bat").value };
    const r = await api(`/api/site/${S.site.id}/limits/simulate`, { body }), c = COL();
    if (!$("#lm-out")) return;
    const B = r.breach;
    const card = (hit, ic, t, sub) => `<div class="off ${hit ? "hit" : ""}">${I(ic, "lg")}<div><div class="small muted">${t}</div><div class="v">${hit ? h(hit) : "Not reached ✔"}</div><div class="small">${sub}</div></div></div>`;
    $("#lm-out").innerHTML = `<div class="grid g4">
      ${card(B.total, "power", "Limit → grid + diesel OFF", "")}
      ${card(B.grid, "bolt", "Grid OFF", "")}
      ${card(B.diesel, "fuel", "Diesel OFF", "")}
      <div class="off ${r.ens_kwh > 0 ? "hit" : ""}">${I("x", "lg")}<div><div class="small muted">Not supplied</div><div class="v">${n0(r.ens_kwh / 1000)} MWh</div><div class="small">${pct(r.ens_pct)} · ${n0(r.ens_hours)} h dark</div></div></div></div>
      ${r.need_cut ? `<div class="warnbox mt">${I("warn")} Cut ${pct(r.need_cut, 0)} to avoid blackouts <a style="margin-left:auto;cursor:pointer;text-decoration:underline" data-goto="planner">Planner →</a></div>` : ""}
      <div class="grid g2 mt"><div class="card"><h3>${I("co2")} CO₂ vs limit</h3><div class="sub">t CO₂, day by day</div>${legend([[c.ink2, "Without limit"], [c.grid, "With limit enforced"], [c.crit, "Limit"]])}<div class="chart"><canvas id="lm-cum"></canvas></div></div>
      <div class="card"><h3>${I("x")} Blackout kWh / day</h3><div class="sub">kWh per day, the price of the limit</div><div class="chart"><canvas id="lm-ens"></canvas></div></div></div>`;
    const lbl = r.dates.map((d) => d.slice(5));
    const ds = [{ label: "Without limit", data: r.cum_unlimited_t, borderColor: c.ink2, borderWidth: 2, pointRadius: 0 }, { label: "With limit", data: r.cum_limited_t, borderColor: c.grid, borderWidth: 2, pointRadius: 0 }];
    if (r.limit_t) ds.push({ label: "Limit", data: r.dates.map(() => r.limit_t), borderColor: c.crit, borderWidth: 1.5, borderDash: [6, 4], pointRadius: 0 });
    chart("lm-cum", { type: "line", data: { labels: lbl, datasets: ds }, options: { interaction: { mode: "index", intersect: false }, scales: axes("t CO₂", { x: { ticks: { maxTicksLimit: 12 } } }) } });
    chart("lm-ens", { type: "bar", data: { labels: lbl, datasets: [bar("kWh not supplied", r.ens_daily_kwh, c.crit, { barPercentage: 1, categoryPercentage: 1, borderRadius: 0 })] }, options: { scales: axes("kWh", { x: { ticks: { maxTicksLimit: 12 } } }) } });
  };
  $("#lm-run").onclick = run;
  if (can("admin")) $("#lm-save").onclick = async () => { await api(`/api/site/${S.site.id}/limits`, { body: { co2_limit_t: +$("#lm-co2").value || null, grid_cap_t: +$("#lm-grid").value || null, diesel_cap_l: +$("#lm-dsl").value || null, battery_kwh: +$("#lm-bat").value || 0 } }); toast("Policy saved and audit-logged"); };
  run();
}

/* ================================================================== 3D CAMPUS (digital twin, served at /3d/) */
function vTwin(m) {
  m.innerHTML = `<iframe class="twin" src="/3d/" title="3D campus digital twin" allow="fullscreen"></iframe>`;
}

const VIEWS = { overview: vOverview, twin: vTwin, calc: vCalc, efficiency: vEfficiency, data: vData, gaps: vGaps, checks: vChecks, proof: vProof, claims: vClaims, planner: vPlanner, roadmap: vRoadmap, limits: vLimits };
window.addEventListener("hashchange", () => { const v = location.hash.slice(1); if (v !== S.view && VIEWS[v]) { S.view = v; renderNav(); render(); } });
if (S.token) boot(); else showLogin();
