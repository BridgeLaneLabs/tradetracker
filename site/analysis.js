// Analysis (local only): what the option and SPY did before, during and after each trade.
// Shown only when /api/config says analysis is on (LOCAL_ANALYSIS=1 on this machine).
const anOpen = new Set();
const nyTime = (iso) => iso ? new Date(iso).toLocaleTimeString("en-US", { timeZone: "America/New_York", hour: "numeric", minute: "2-digit" }) : "—";
const px = (v) => v == null ? "—" : "$" + Number(v).toFixed(2);
const spy = (v) => v == null ? "—" : Number(v).toFixed(2);
const sgn = (v) => v == null ? "—" : (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(0) + "%";
const tone = (v, goodUp = true) => v == null || v === 0 ? "" : (v > 0) === goodUp ? "win" : "loss";

async function renderAnalysis() {
  const d = await api("GET", `/api/analysis?${rangeQuery("#an-range", "#an-from", "#an-to")}`);
  const box = $("#an-body"); box.innerHTML = "";
  const s = d.summary;
  if (!s.trades) { box.append(el("div", { class: "card muted center pad" }, "No trades in this range.")); return; }
  if (!s.with_bars) {
    box.append(el("div", { class: "card muted center pad" }, "No price bars for these trades yet. Run scripts/fetch_bars.py."));
  } else {
    const kpi = el("div", { class: "kpis" });
    for (const [l, v, cls] of [
      ["Ran up 15 min before entry", sgn(s.avg_runup_15_pct), ""],
      ["Bought after a 20%+ run", s.chased_15_pct == null ? "—" : s.chased_15_pct + "%", ""],
      ["Best while held", sgn(s.avg_max_up_pct), "win"],
      ["Worst while held", sgn(s.avg_max_down_pct), "loss"],
      ["30 min after exit", sgn(s.avg_after_30_pct), ""],
      ["Kept going after exit", s.kept_going_30_pct == null ? "—" : s.kept_going_30_pct + "%", ""]]) {
      kpi.append(el("div", { class: "kpi" }, el("div", { class: "kpi-v " + cls }, String(v)), el("div", { class: "kpi-l" }, l)));
    }
    box.append(el("div", { class: "card" }, kpi,
      el("div", { class: "muted small-text an-note" }, `Averages of the option's price, over ${s.with_bars} of ${s.trades} trades with price bars. Percent moves are against your average entry or exit fill.`)));
  }
  let lastDay = null;
  for (const t of d.trades) {
    if (t.day !== lastDay) { box.append(el("div", { class: "day-head" }, dayLabel(t.day))); lastDay = t.day; }
    box.append(analysisCard(t));
  }
}

function analysisCard(t) {
  const r = t.review, p = t.prices;
  const card = el("div", { class: `card ticket pos ${t.right}` + (anOpen.has(t.id) ? " open" : "") });
  const pnlCls = t.pnl == null ? "" : t.pnl > 0 ? "win" : "loss";
  const expired = t.legs.some((l) => l.source === "expired");
  card.append(el("div", { class: "tk-head", on: { click: () => { card.classList.toggle("open"); card.classList.contains("open") ? anOpen.add(t.id) : anOpen.delete(t.id); } } },
    el("div", {},
      el("div", { class: "tk-title" }, contractLabel(t.bought_qty, t.strike, t.right, t.underlying !== "SPY" ? t.underlying + " " : "")),
      el("div", { class: "sub muted small-text" }, `${nyTime(t.opened_at)} → ${expired ? "expired" : nyTime(t.closed_at)} · in ${px(t.avg_in)} · out ${px(t.avg_out)}`)),
    el("div", { class: "tk-right" },
      el("div", { class: "tk-pnl " + pnlCls }, money(t.pnl)),
      el("div", { class: "an-mini small-text" },
        el("span", { class: "muted" }, "pre "), el("span", {}, sgn(r.runup_15_pct)),
        el("span", { class: "muted" }, " · hi "), el("span", { class: "win" }, sgn(r.max_up_pct)),
        el("span", { class: "muted" }, " · lo "), el("span", { class: "loss" }, sgn(r.max_down_pct)),
        el("span", { class: "muted" }, " · +30 "), el("span", { class: tone(r.after_30_pct, false) }, sgn(r.after_30_pct))))));

  const body = el("div", { class: "tk-body" });
  if (r.high == null) {
    body.append(el("div", { class: "muted small-text" }, "No price bars for this contract."));
  } else {
    body.append(el("div", { class: "an-held small-text" },
      el("span", {}, "While held: high ", el("b", { class: "win" }, px(r.high)), ` at ${nyTime(r.high_at)}, low `, el("b", { class: "loss" }, px(r.low)), ` at ${nyTime(r.low_at)}`),
      r.left_on_table > 0 ? el("span", { class: "muted" }, ` · left ${money(r.left_on_table * 100 * t.bought_qty)} on the table at the high`) : ""));
    body.append(ladder("Around entry", p.entry, t.avg_in));
    if (p.exit) body.append(ladder("Around exit", p.exit, t.avg_out));
  }
  if (expired) body.append(el("div", { class: "tag warn" }, "expired, closed at $0"));
  card.append(body);
  return card;
}

function ladder(title, pts, fill) {
  const tbl = el("div", { class: "an-ladder" });
  tbl.append(el("div", { class: "an-row an-head" }, el("span", {}, title), el("span", {}, "Option"), el("span", {}, "vs fill"), el("span", {}, "SPY")));
  for (const k of ["-30", "-15", "0", "+15", "+30"]) {
    const q = pts[k];
    const vs = q.option != null && fill ? (q.option - fill) / fill * 100 : null;
    tbl.append(el("div", { class: "an-row" + (k === "0" ? " an-now" : "") },
      el("span", { class: "muted" }, k === "0" ? `fill ${nyTime(q.at)}` : `${k} min`),
      el("span", { title: q.stale ? `last trade ${q.stale_min} min earlier` : "" }, px(q.option) + (q.stale ? " ·" + q.stale_min + "m" : "")),
      el("span", { class: tone(vs) }, k === "0" ? "" : sgn(vs)),
      el("span", { class: "muted" }, spy(q.spy))));
  }
  return tbl;
}

// ---------- wiring: only if this copy has analysis switched on ----------
api("GET", "/api/config").then((c) => {
  if (!c.analysis) return;
  const b = document.querySelector('.tabs button[data-tab="analysis"]');
  b.hidden = false;
  document.querySelector(".tabs").classList.add("five");
  rangeSelect("#an-range", "#an-custom", "anRange", renderAnalysis);
}).catch(() => {});
