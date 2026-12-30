// Tickets (answer and edit every trade) and Stats (what the numbers say).
const RANGES = [["today", "Today"], ["7", "Last 7 days"], ["30", "Last 30 days"], ["90", "Last 90 days"], ["ytd", "Year to date"], ["all", "All time"], ["custom", "Custom range…"]];
const FILTERS = [["needs", "Needs answers"], ["unlogged", "Not logged"], ["missing", "Not in Webull"], ["all", "All"]];
let tkShow = "needs";
let syncTimer = null;
const openCards = new Set();

const money = (v) => v == null ? "—" : (v < 0 ? "−$" : "$") + Math.abs(v).toLocaleString("en-US", { maximumFractionDigits: 0 });
const pct = (v) => v == null ? "—" : Math.round(v) + "%";
const dayLabel = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });

function rangeSelect(sel, customSel, key, onChange) {
  const s = $(sel);
  s.innerHTML = RANGES.map(([v, l]) => `<option value="${v}">${l}</option>`).join("");
  s.value = load(key, "30");
  const custom = () => { $(customSel).hidden = s.value !== "custom"; };
  custom();
  s.onchange = () => { store(key, s.value); custom(); onChange(); };
  $(customSel).querySelectorAll("input").forEach((i) => (i.onchange = onChange));
}
function rangeQuery(sel, from, to) {
  const v = $(sel).value;
  if (v === "custom") {
    const today = new Date().toLocaleDateString("en-CA", { timeZone: "America/New_York" });
    if (!$(to).value) $(to).value = today;
    if (!$(from).value) { const d = new Date($(to).value + "T12:00:00"); d.setDate(d.getDate() - 29); $(from).value = d.toISOString().slice(0, 10); }
    return `range=custom&frm=${$(from).value}&to=${$(to).value}`;
  }
  return `range=${v}`;
}

// ---------- tickets ----------
async function renderTickets() {
  const d = await api("GET", `/api/tickets?${rangeQuery("#tk-range", "#tk-from", "#tk-to")}&show=${tkShow}`);
  const f = $("#tk-filters"); f.innerHTML = "";
  for (const [k, l] of FILTERS) {
    const n = d.counts[k];
    f.append(el("button", { class: tkShow === k ? "on" : "", on: { click: () => { tkShow = k; renderTickets(); } } }, `${l} ${n}`));
  }
  badge(d.counts.needs);
  const box = $("#tk-list"); box.innerHTML = "";
  if (!d.trades.length) {
    box.append(el("div", { class: "muted center pad" }, tkShow === "needs" ? "Nothing left to answer in this range." : "No trades in this range."));
    return;
  }
  let lastDay = null;
  for (const t of d.trades) {
    if (t.day !== lastDay) { box.append(el("div", { class: "day-head" }, dayLabel(t.day))); lastDay = t.day; }
    box.append(ticketCard(t, d));
  }
}
function badge(n) {
  const b = $("#tab-badge"); b.hidden = !n; b.textContent = n > 99 ? "99+" : n;
}

function ticketCard(t, d) {
  const card = el("div", { class: `card ticket pos ${t.right}` + (openCards.has(t.id) ? " open" : "") });
  const pnlCls = t.pnl == null ? "" : t.pnl > 0 ? "win" : "loss";
  const head = el("div", { class: "tk-head", on: { click: () => { card.classList.toggle("open"); card.classList.contains("open") ? openCards.add(t.id) : openCards.delete(t.id); } } },
    el("div", {},
      el("div", { class: "tk-title" }, contractLabel(t.bought_qty, t.strike, t.right, t.underlying && t.underlying !== "SPY" ? t.underlying + " " : "")),
      el("div", { class: "sub" }, [timeNY(t.opened_at), t.hold_min != null ? `${Math.round(t.hold_min)} min` : null, t.adds ? `${t.adds} add${t.adds > 1 ? "s" : ""}` : null, t.setup].filter(Boolean).join(" · "))),
    el("div", { class: "tk-right" },
      el("div", { class: "tk-pnl " + pnlCls }, t.status === "open" ? "open" : money(t.pnl)),
      el("div", { class: "tags" }, ...tagsFor(t))));
  card.append(head);

  const body = el("div", { class: "tk-body" });
  const legs = t.legs.map((l) => `${l.action === "BUY" ? "+" : "−"}${l.qty} ${timeNY(l.at)}${l.price != null ? " @ " + l.price.toFixed(2) : ""}`).join("  ·  ");
  body.append(el("div", { class: "legs" }, legs || "No fills"));
  if (t.avg_in != null) body.append(el("div", { class: "legs" }, `Avg in ${t.avg_in.toFixed(2)}${t.avg_out != null ? ` · avg out ${t.avg_out.toFixed(2)}` : ""}${t.pnl_pct != null ? ` · ${t.pnl_pct > 0 ? "+" : ""}${t.pnl_pct}%` : ""}`));
  body.append(chipField("Setup", d.setups, t, "setup"));
  body.append(chipField("Feeling at entry", d.feelings, t, "feeling_entry"));
  body.append(chipField("Feeling at exit", d.feelings, t, "feeling_exit"));
  for (const [k, ph] of [["went_right", "What went right"], ["went_wrong", "What went wrong"], ["note", "Why I took it / notes"]]) {
    const ta = el("textarea", { rows: "2", placeholder: ph });
    ta.value = t[k] || "";
    ta.addEventListener("change", () => save(t, { [k]: ta.value }));
    body.append(ta);
  }
  const row = el("div", { class: "row" });
  if (t.source !== "webull" && !t.broker_key && t.legs.length > 1) {
    const last = t.legs[t.legs.length - 1];
    row.append(el("button", { class: "ghost", on: { click: async () => { await api("DELETE", `/api/legs/${last.id}`); toast("Undone"); refreshAll(); } } }, "Undo last fill"));
  }
  row.append(el("button", { class: "ghost", on: { click: async () => {
    if (!confirmDelete(card)) return;
    await api("DELETE", `/api/trades/${t.id}`); toast("Deleted"); refreshAll(); } } }, "Delete"));
  body.append(row);
  card.append(body);
  return card;
}
function tagsFor(t) {
  const out = [];
  if (t.needs.includes("unlogged")) out.push(el("span", { class: "tag warn" }, "not logged"));
  if (t.not_in_broker) out.push(el("span", { class: "tag warn" }, "not in Webull"));
  const missing = t.needs.filter((n) => n !== "unlogged");
  if (missing.length) out.push(el("span", { class: "tag" }, "needs " + missing.join(", ")));
  return out;
}
function chipField(label, values, t, key) {
  const wrap = el("div", {});
  wrap.append(el("div", { class: "label" }, label));
  const box = el("div", { class: "chips" });
  const draw = () => {
    box.innerHTML = "";
    for (const v of values) box.append(el("button", { class: t[key] === v ? "on" : "", on: { click: async () => {
      t[key] = t[key] === v ? null : v; draw(); await save(t, { [key]: t[key] });
    } } }, v));
  };
  draw(); wrap.append(box);
  return wrap;
}
async function save(t, fields) {
  await api("PATCH", `/api/trades/${t.id}`, fields);
  toast("Saved");
}
function refreshAll() { renderTickets(); if (typeof reload === "function") reload(); }
function confirmDelete(card) {
  if (card.dataset.armed) return true;
  card.dataset.armed = "1"; toast("Tap again to delete");
  setTimeout(() => delete card.dataset.armed, 3000);
  return false;
}

// ---------- sync ----------
async function startSync() {
  const v = $("#tk-range").value;
  const body = v === "custom" ? { range: "custom", frm: $("#tk-from").value, to: $("#tk-to").value } : { range: v };
  const r = await api("POST", "/api/sync", body);
  if (!r.started) toast(r.message);
  pollSync();
}
async function pollSync() {
  clearTimeout(syncTimer);
  const s = await api("GET", "/api/sync");
  const line = $("#sync-status");
  $("#sync").disabled = s.running || !s.configured;
  if (!s.configured) line.textContent = "Webull keys aren't set on the server yet (WEBULL_APP_KEY / WEBULL_APP_SECRET in .env).";
  else if (s.running) line.textContent = s.message || "Working…";
  else if (s.message) line.textContent = s.message;
  else if (s.last) line.textContent = `Last sync ${new Date(s.last.started_at).toLocaleString("en-US", { timeZone: "America/New_York", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}: ${s.last.status === "done" ? `${s.last.orders} orders, ${s.last.matched} matched, ${s.last.new_trades} new` : s.last.message}`;
  else line.textContent = "Pulls your filled option orders for the range above and matches them to what you logged.";
  if (s.running) syncTimer = setTimeout(pollSync, 2000);
  else if (pollSync.wasRunning) { renderTickets(); }
  pollSync.wasRunning = s.running;
}

// ---------- stats ----------
async function renderStats() {
  const d = await api("GET", `/api/stats?${rangeQuery("#st-range", "#st-from", "#st-to")}`);
  const box = $("#st-body"); box.innerHTML = "";
  const o = d.overall;
  if (!d.scored) {
    box.append(el("div", { class: "card muted center pad" }, d.count ? "Trades here don't have prices yet. Run Get trades on the Tickets tab." : "No closed trades in this range."));
    return;
  }
  const kpi = el("div", { class: "kpis" });
  for (const [l, v, cls] of [["Net P&L", money(o.net), o.net >= 0 ? "win" : "loss"], ["Win rate", pct(o.win_rate), ""], ["Profit factor", o.profit_factor ?? "—", ""],
    ["Avg win", money(o.avg_win), "win"], ["Avg loss", money(o.avg_loss), "loss"], ["Trades", o.n, ""]]) {
    kpi.append(el("div", { class: "kpi" }, el("div", { class: "kpi-v " + cls }, String(v)), el("div", { class: "kpi-l" }, l)));
  }
  box.append(el("div", { class: "card" }, kpi, curve(d.daily)));
  const sections = [["setup", "By setup"], ["feeling", "By feeling at entry"], ["exit_feeling", "By feeling at exit"], ["hour", "By time of entry"],
    ["hold", "By hold time"], ["size", "By contracts"], ["pyramid", "Pyramiding"], ["right", "Calls vs puts"], ["weekday", "By weekday"], ["logged", "Logged live vs not"],
    ["dte", "By days to expiry"], ["exit", "Sold vs rode to expiry"], ["nth", "Trade number of the day"], ["after", "After a win or a loss"], ["underlying", "By ticker"]];
  for (const [k, title] of sections) if (d[k]?.length) box.append(breakdown(title, d[k]));
  box.append(el("div", { class: "card muted small-text" }, "Coming with option price history: how far each trade went for and against you while held, the price 15 and 30 minutes after you sold, and how often you exit early or late."));
}
function breakdown(title, rows) {
  const max = Math.max(...rows.map((r) => Math.abs(r.net)), 1);
  const card = el("div", { class: "card" }, el("h3", { class: "st-h" }, title));
  const tbl = el("div", { class: "bd" });
  tbl.append(el("div", { class: "bd-row bd-head" }, el("span", {}, ""), el("span", {}, "Net"), el("span", {}, "Win"), el("span", {}, "n")));
  for (const r of rows) {
    const bar = el("div", { class: "bar " + (r.net >= 0 ? "win" : "loss") });
    bar.style.width = (Math.abs(r.net) / max * 100).toFixed(1) + "%";
    tbl.append(el("div", { class: "bd-row" },
      el("span", { class: "bd-k" }, r.key),
      el("span", { class: "bd-net " + (r.net >= 0 ? "win" : "loss") }, money(r.net)),
      el("span", {}, pct(r.win_rate)),
      el("span", { class: "muted" }, String(r.n)),
      el("div", { class: "bd-bar" }, bar)));
  }
  card.append(tbl);
  return card;
}
function curve(daily) {
  const wrap = el("div", { class: "curve" });
  if (daily.length < 2) return wrap;
  const W = 600, H = 140, P = 6;
  const ys = daily.map((d) => d.cum), lo = Math.min(0, ...ys), hi = Math.max(0, ...ys), span = hi - lo || 1;
  const x = (i) => P + i * (W - 2 * P) / (daily.length - 1), y = (v) => H - P - (v - lo) / span * (H - 2 * P);
  const pts = daily.map((d, i) => `${x(i).toFixed(1)},${y(d.cum).toFixed(1)}`).join(" ");
  const last = ys[ys.length - 1];
  wrap.innerHTML = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-label="Cumulative P&L">
    <line x1="0" x2="${W}" y1="${y(0)}" y2="${y(0)}" class="zero"/>
    <polyline points="${pts}" class="${last >= 0 ? "up" : "down"}" vector-effect="non-scaling-stroke"/></svg>
    <div class="curve-l muted"><span>${dayLabel(daily[0].day)}</span><span>Cumulative P&amp;L</span><span>${dayLabel(daily[daily.length - 1].day)}</span></div>`;
  return wrap;
}

// ---------- wiring ----------
rangeSelect("#tk-range", "#tk-custom", "tkRange", renderTickets);
rangeSelect("#st-range", "#st-custom", "stRange", renderStats);
$("#sync").onclick = startSync;
pollSync();
api("GET", "/api/tickets?range=30&show=needs").then((d) => badge(d.counts.needs)).catch(() => {});
