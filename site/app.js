// Trade Tracker phone app. Plain JS, no build step.
const $ = (s) => document.querySelector(s);
const QTYS = [1, 2, 3, 4, 5, 10];
const SPAN = 10;                      // strikes shown each side of the money

const ui = { right: "C", expiry: 0, strike: null, qty: null, feeling: null, setup: null, center: null };
let state = null;
let reviewDay = null;

// ---------- helpers ----------
async function api(method, path, body) {
  const r = await fetch(path, {
    method, headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) { const t = await r.text(); toast("Error: " + t.slice(0, 80)); throw new Error(t); }
  return r.json();
}
function toast(msg) {
  const t = $("#toast"); t.textContent = msg; t.classList.add("show");
  clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove("show"), 1600);
}
function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "on") for (const [ev, fn] of Object.entries(v)) e.addEventListener(ev, fn);
    else if (k === "class") e.className = v; else e.setAttribute(k, v);
  }
  for (const k of kids) e.append(k);
  return e;
}
function store(k, v) { try { localStorage.setItem("tt." + k, JSON.stringify(v)); } catch {} }
function load(k, d) { try { const v = localStorage.getItem("tt." + k); return v == null ? d : JSON.parse(v); } catch { return d; } }
function addTradingDays(iso, n) {
  const d = new Date(iso + "T12:00:00");
  while (n > 0) { d.setDate(d.getDate() + 1); if (d.getDay() % 6) n--; }   // skips weekends, not holidays
  return d.toISOString().slice(0, 10);
}
const fmtStrike = (s) => (Number.isInteger(s) ? s : s.toFixed(1));
const timeNY = (iso) => new Date(iso).toLocaleTimeString("en-US", { timeZone: "America/New_York", hour: "numeric", minute: "2-digit" });
function segment(sel, onPick) {
  $(sel).addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    $(sel).querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
    onPick(b.dataset.v);
  });
}
function chips(sel, values, key, label = (v) => v) {
  const box = $(sel); box.innerHTML = "";
  for (const v of values) {
    box.append(el("button", { class: ui[key] === v ? "on" : "", on: { click: () => {
      ui[key] = ui[key] === v ? null : v;                      // tap again to clear
      chips(sel, values, key, label); refreshSave();
    } } }, String(label(v))));
  }
}

// ---------- trade screen ----------
function renderStrikes() {
  const box = $("#strikes"); box.innerHTML = "";
  if (ui.center == null) {
    // No price feed yet: type SPY's price once to center the grid.
    const inp = el("input", { type: "number", inputmode: "decimal", placeholder: "No SPY price yet. Type it to center strikes" });
    inp.addEventListener("change", () => { const v = Math.round(parseFloat(inp.value)); if (v) { ui.center = v; store("center", v); renderStrikes(); } });
    box.append(inp); box.style.gridTemplateColumns = "1fr"; return;
  }
  box.style.gridTemplateColumns = "";
  for (let s = ui.center - SPAN; s <= ui.center + SPAN; s++) {
    box.append(el("button", {
      class: (s === ui.strike ? "on " : "") + (s === state?.atm ? "atm" : ""),
      on: { click: () => { ui.strike = ui.strike === s ? null : s; renderStrikes(); refreshSave(); } },
    }, String(s)));
  }
}
function refreshSave() {
  $("#save").disabled = !(ui.strike && ui.qty);
  $("#save").textContent = ui.strike && ui.qty
    ? `Log ${ui.qty}× ${ui.strike}${ui.right}` : "Log entry";
}
async function refreshSpot() {
  try {
    const { price } = await api("GET", "/api/spot");
    if (price) {
      $("#spot").textContent = price.toFixed(2);
      const atm = Math.round(price);
      if (state) state.atm = atm;
      if (ui.center == null) ui.center = atm;
      store("center", atm);
      renderStrikes();
    }
  } catch {}
}

function renderOpen() {
  const box = $("#open-trades"); box.innerHTML = "";
  for (const t of state.trades.filter((t) => t.status === "open")) {
    const card = el("div", { class: `card pos ${t.right}` });
    card.append(
      el("h3", {}, `${t.open_qty}× SPY ${fmtStrike(t.strike)}${t.right}`),
      el("div", { class: "sub" }, `${t.expiry} · in ${timeNY(t.opened_at)} · ${t.legs.filter(l => l.action === "BUY").length > 1 ? "pyramided" : "single entry"}`),
    );
    const acts = el("div", { class: "acts" });
    for (const n of [1, 2]) acts.append(el("button", { on: { click: () => add(t, n) } }, `+${n}`));
    acts.append(el("button", { on: { click: () => sell(t, 1) } }, "−1"));
    acts.append(el("button", { class: "", on: { click: () => card.classList.toggle("closing") } }, "Close"));
    card.append(acts);

    const closer = el("div", { class: "closer" });
    const feel = el("div", { class: "chips" });
    let exitFeel = null;
    for (const f of state.feelings) {
      const b = el("button", { on: { click: () => {
        exitFeel = exitFeel === f ? null : f;
        feel.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x.textContent === exitFeel));
      } } }, f);
      feel.append(b);
    }
    closer.append(el("div", { class: "label" }, "Feeling at exit"), feel,
      el("button", { class: "primary", on: { click: () => sell(t, null, exitFeel) } }, `Sell all ${t.open_qty}`));
    card.append(closer);
    box.append(card);
  }
}
async function add(t, n) {
  await api("POST", `/api/trades/${t.id}/add`, { qty: n });
  toast(`Added ${n}`); await reload();
}
async function sell(t, n, feeling) {
  const res = await api("POST", `/api/trades/${t.id}/sell`, { qty: n, feeling });
  toast(res.status === "closed" ? "Closed" : `Sold ${n}`); await reload();
}
async function saveTrade() {
  const expiry = addTradingDays(state.today, ui.expiry);
  const spot = parseFloat($("#spot").textContent) || null;
  await api("POST", "/api/trades", {
    right: ui.right, strike: ui.strike, expiry, qty: ui.qty, feeling: ui.feeling, setup: ui.setup, spot,
  });
  toast(`Logged ${ui.qty}× ${ui.strike}${ui.right}`);
  Object.assign(ui, { strike: null, qty: null, feeling: null, setup: null });
  await reload(); window.scrollTo({ top: 0, behavior: "smooth" });
}

// ---------- morning ----------
function renderMorning() {
  const p = state.plan || {};
  $("#bias").querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.v === p.bias));
  $("#premarket").value = p.premarket_read || "";
  $("#plan").value = p.plan || "";
  $("#plan-saved").textContent = p.updated_at ? "Saved " + timeNY(p.updated_at) : "";
}
async function savePlan() {
  const on = $("#bias button.on");
  await api("PUT", `/api/day/${state.today}`, {
    bias: on ? on.dataset.v : null, premarket_read: $("#premarket").value, plan: $("#plan").value,
  });
  toast("Plan saved"); await reload();
}

// ---------- review ----------
async function renderReview() {
  const day = reviewDay || state.today;
  $("#review-day").value = day;
  const s = day === state.day ? state : await api("GET", `/api/state?day=${day}`);
  const p = s.plan;
  $("#review-plan").textContent = p ? `${(p.bias || "").toUpperCase()} · ${p.plan || p.premarket_read || ""}` : "No morning plan logged.";
  const box = $("#review-list"); box.innerHTML = "";
  if (!s.trades.length) box.append(el("div", { class: "muted center" }, "No trades this day."));
  for (const t of s.trades) {
    const legs = t.legs.map((l) => `${l.action === "BUY" ? "+" : "−"}${l.qty} ${timeNY(l.at)}${l.price != null ? " @" + l.price : ""}`).join(" · ");
    const card = el("div", { class: `card rev pos ${t.right}` },
      el("div", { class: "row between" },
        el("h3", {}, `${t.bought_qty}× ${fmtStrike(t.strike)}${t.right}`),
        el("span", { class: "tag" + (t.status === "open" ? " warn" : "") }, t.status)),
      el("div", { class: "legs" }, `${t.setup || "no setup"} · in: ${t.feeling_entry || "—"} · out: ${t.feeling_exit || "—"}`),
      el("div", { class: "legs" }, legs));
    for (const [k, ph] of [["went_right", "What went right"], ["went_wrong", "What went wrong"], ["note", "Notes"]]) {
      const ta = el("textarea", { rows: "2", placeholder: ph });
      ta.value = t[k] || "";
      ta.addEventListener("change", () => api("PATCH", `/api/trades/${t.id}`, { [k]: ta.value }).then(() => toast("Saved")));
      card.append(ta);
    }
    const last = t.legs[t.legs.length - 1];
    const row = el("div", { class: "row" });
    if (t.legs.length > 1) row.append(el("button", { class: "ghost", on: { click: async () => {
      await api("DELETE", `/api/legs/${last.id}`); toast("Undone"); await reload(); } } }, "Undo last fill"));
    row.append(el("button", { class: "ghost", on: { click: async () => {
      if (!confirmDelete(card)) return;
      await api("DELETE", `/api/trades/${t.id}`); toast("Deleted"); await reload(); } } }, "Delete trade"));
    card.append(row);
    box.append(card);
  }
}
// Two taps to delete, no browser dialog.
function confirmDelete(card) {
  if (card.dataset.armed) return true;
  card.dataset.armed = "1"; toast("Tap delete again to confirm");
  setTimeout(() => delete card.dataset.armed, 3000);
  return false;
}

// ---------- wiring ----------
async function reload() {
  state = { ...(await api("GET", "/api/state")), atm: state?.atm };
  $("#day").textContent = new Date(state.today + "T12:00:00").toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
  chips("#qty", QTYS, "qty");
  chips("#feeling", state.feelings, "feeling");
  chips("#setup", state.setups, "setup");
  renderStrikes(); refreshSave(); renderOpen(); renderMorning();
  if ($("#tab-review").classList.contains("active")) renderReview();
}
function showTab(name) {
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.id === "tab-" + name));
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === name));
  if (name === "review") renderReview();
  store("tab", name);
}

segment("#right", (v) => { ui.right = v; store("right", v); refreshSave(); });
segment("#expiry", (v) => { ui.expiry = Number(v); });
segment("#bias", () => {});
$("#shift-up").onclick = () => { ui.center += 5; renderStrikes(); };
$("#shift-down").onclick = () => { ui.center -= 5; renderStrikes(); };
$("#save").onclick = saveTrade;
$("#save-plan").onclick = savePlan;
$("#review-day").onchange = (e) => { reviewDay = e.target.value; renderReview(); };
$("#prev-day").onclick = () => { reviewDay = shiftDay(-1); renderReview(); };
$("#next-day").onclick = () => { reviewDay = shiftDay(1); renderReview(); };
function shiftDay(n) { const d = new Date((reviewDay || state.today) + "T12:00:00"); d.setDate(d.getDate() + n); return d.toISOString().slice(0, 10); }
document.querySelectorAll(".tabs button").forEach((b) => (b.onclick = () => showTab(b.dataset.tab)));

ui.right = load("right", "C");
$("#right").querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.v === ui.right));
ui.center = load("center", null);
// Before 9:30 New York time, open on Morning; otherwise on Trade.
const nyHour = Number(new Date().toLocaleString("en-US", { timeZone: "America/New_York", hour: "numeric", hour12: false }));
const nyMin = new Date().toLocaleString("en-US", { timeZone: "America/New_York", minute: "numeric" });
showTab(nyHour < 9 || (nyHour === 9 && Number(nyMin) < 30) ? "morning" : "trade");

reload().then(refreshSpot);
setInterval(refreshSpot, 15000);
