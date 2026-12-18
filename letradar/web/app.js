// LET 优惠雷达 · 窗口逻辑：通过 window.pywebview.api 调 Python（letradar/webapi.py）
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const icon = (id) => `<svg><use href="img/icons.svg#i-${id}"/></svg>`;
const pad = (n) => String(n).padStart(2, "0");
const hm = (iso) => { if (!iso) return ""; const d = new Date(iso); return `${pad(d.getHours())}:${pad(d.getMinutes())}`; };
const hms = (sec) => { const d = new Date(sec * 1000); return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`; };
// 今天的只写时分，更早的写月-日 时分
const when = (iso) => {
  if (!iso) return "";
  const d = new Date(iso), now = new Date();
  return d.toDateString() === now.toDateString() ? hm(iso) : `${d.getMonth() + 1}-${pad(d.getDate())} ${hm(iso)}`;
};
const NEW_MS = 10 * 60 * 1000; // 10 分钟内发现的标「新」
const LIST_VIEWS = ["deals", "excluded"];
const TYPES = ["VPS", "NAT VPS", "存储 VPS", "VDS", "独立服务器", "虚拟主机", "其他"];
const PRICES = [[0, "不限"], [10, "≤ $10"], [20, "≤ $20"], [50, "≤ $50"], [100, "≤ $100"], [300, "≤ $300"]];
const WHY = {
  not: ["AI 判断不是优惠", "求购、提问、闲聊、评测、抽奖、已结束的活动等，AI 认为不是现在能买的优惠。"],
  type: ["是优惠，但类型没勾选", "AI 认为是优惠，但类型不在「设置 → 推送哪些类型」里，所以没弹通知。"],
  soldout: ["已售罄", "AI 认为是优惠，但下单页显示已经卖完了，所以没推送。24 小时内会定时复查，补货了自动再推。"],
  skipped: ["没有价格，没交给 AI", "楼主或商家的回复里看不到价格、折扣或优惠码，为了省钱没问 AI。觉得漏了可以点开让 AI 再判断。"],
  stale: ["发布太久", "发布时间超过「只推送多少小时内的」设置，不推送。"],
  error: ["AI 分析出错", "重试 3 次都失败了，点开能看到错误，也可以让 AI 再判断一次。"],
};
const WHY_ORDER = ["not", "type", "soldout", "skipped", "stale", "error"];
const STOCK = { in: ["ok", "有货"], maybe: ["maybe", "疑似有货"], out: ["out", "已售罄"], unknown: ["unknown", "库存未知"] };

let api = null;
const saved = (() => { try { return JSON.parse(localStorage.getItem("letradar.filters") || "{}"); } catch (e) { return {}; } })();
const ui = {
  view: "deals", sel: null, all: [], posts: [], details: {}, version: -1, state: null, settings: null,
  known: new Set(), firstLoad: true, animSel: null, sig: "",
  f: Object.assign({ type: "all", price: 0, sort: "new", pushed: false, hideOut: false, why: "all" }, saved),
};
const saveFilters = () => localStorage.setItem("letradar.filters", JSON.stringify(ui.f));

// ---------------------------------------------------------------- 启动
function ready() {
  if (api) return;
  api = window.pywebview && window.pywebview.api;
  if (!api) return;
  bind();
  const start = location.hash.slice(1);
  if (["excluded", "settings", "logs"].includes(start)) setView(start);
  tick();
  setInterval(tick, 1500);
  setInterval(countdown, 1000);
}
window.addEventListener("pywebviewready", ready);
document.addEventListener("DOMContentLoaded", () => setTimeout(ready, 50));

function bind() {
  $$("[data-view]").forEach((b) => b.addEventListener("click", () => setView(b.dataset.view)));
  $("#monWarn").addEventListener("click", (e) => {
    if (!e.target.closest('[data-go="settings"]')) return;
    if (ui.view === "settings") $("#f-url")?.focus();
    else setView("settings");
  });
  $("#checkBtn").addEventListener("click", async () => {
    $("#checkBtn").disabled = true;
    $("#checkBtn").textContent = "检查中…";
    await api.check_now();
    setTimeout(tick, 400);
  });
  $("#pauseBtn").addEventListener("click", async () => { await api.toggle_pause(); tick(); });
  $("#intervalSel").addEventListener("change", async (e) => {
    const r = await api.set_interval(Number(e.target.value));
    toast(r.ok ? `改好了：每 ${e.target.selectedOptions[0].textContent}检查一次` : r.error);
    if (ui.settings) ui.settings.interval_sec = r.interval_sec;
    tick();
  });
  $("#feedList").addEventListener("click", onFeedClick);
  $("#feedBar").addEventListener("click", onBarClick);
  $("#filtRows").addEventListener("click", (e) => {
    const li = e.target.closest("li[data-key]");
    if (li) { ui.f.why = "all"; setView("excluded", li.dataset.key); }
  });
  document.addEventListener("keydown", (e) => {
    if (e.target.closest("input, textarea, select") || !LIST_VIEWS.includes(ui.view)) return;
    if (e.key === "ArrowDown" || e.key === "j") { move(1); e.preventDefault(); }
    if (e.key === "ArrowUp" || e.key === "k") { move(-1); e.preventDefault(); }
    if (e.key === "Enter" && ui.sel) { const p = ui.posts.find((x) => x.key === ui.sel); if (p) api.open_url(p.url); }
  });
}

function setView(view, selectKey) {
  ui.view = view;
  $$(".tab").forEach((t) => (t.dataset.view === view ? t.setAttribute("aria-current", "page") : t.removeAttribute("aria-current")));
  const list = LIST_VIEWS.includes(view);
  $("#feed").hidden = !list;
  $("#settingsPane").hidden = view !== "settings";
  $("#logsPane").hidden = view !== "logs";
  if (list) { ui.sel = selectKey || null; ui.all = []; ui.posts = []; $("#feedList").scrollTop = 0; loadPosts(true); }
  if (view === "settings") renderSettings();
  if (view === "logs") loadLogs();
}

// ---------------------------------------------------------------- 定时刷新
async function tick() {
  let st;
  try { st = await api.state(); } catch (e) { return; }
  const changed = st.version !== ui.version;
  ui.state = st;
  ui.version = st.version;
  renderStatus(st);
  if (changed) {
    if (LIST_VIEWS.includes(ui.view)) loadPosts();
    loadFiltered();
    if (ui.view === "logs") loadLogs();
  }
}

function countdown() {
  const st = ui.state;
  if (!st) return;
  const el = $("#monNext");
  if (st.paused) { el.textContent = "已暂停"; return; }
  if (st.state === "checking") { el.textContent = "正在检查…"; return; }
  if (!st.next_check) { el.textContent = ""; return; }
  const left = Math.max(0, Math.round(st.next_check - Date.now() / 1000));
  el.textContent = left >= 120 ? `${Math.ceil(left / 60)} 分钟后再查` : `${left} 秒后再查`;
}

// ---------------------------------------------------------------- 顶栏 + 监控卡
function renderStatus(st) {
  const dot = $("#statusDot"), text = $("#statusText");
  const btn = $("#checkBtn");
  const checking = st.state === "checking";
  const quota = st.ai_ready && st.quota_retry_at;
  btn.disabled = checking || st.paused;
  btn.textContent = checking ? "检查中…" : "立即检查";
  let cls = "", label;
  if (st.paused) { cls = "off"; label = "已暂停"; }
  else if (st.error) { cls = "bad"; label = "出错了，会自动重试"; }
  else if (quota) { cls = "warn"; label = "AI 分析暂停"; }
  else if (checking) { cls = "warn"; label = "正在检查…"; }
  else if (st.state === "starting") { cls = "off"; label = "启动中"; }
  else label = "监控中";
  if (st.last_check && !checking) label += ` · 上次检查 ${hms(st.last_check)}`;
  dot.className = "dot " + cls;
  text.textContent = label;

  const mon = $("#mon");
  mon.className = "mon" + (st.paused ? " paused" : st.error ? " error" : quota ? " quota" : checking ? " checking" : "");
  const ic = st.paused ? "pause" : st.error || quota ? "alert" : checking ? "dash" : "check";
  $("#monIcon").innerHTML = `<use href="img/icons.svg#i-${ic}"/>`;
  $("#monTitle").textContent = st.paused ? "已暂停" : st.error ? "检查出错" : quota ? "AI 额度不足" :
    checking ? "正在检查" : st.baseline_done ? "监控正常" : "正在启动";
  $("#cSeen").textContent = st.today.seen;
  $("#cAi").textContent = st.today.analyzed;
  $("#cPush").textContent = st.today.pushed;
  $("#pauseBtn").textContent = st.paused ? "继续监控" : "暂停监控";
  const sel = $("#intervalSel");
  if (document.activeElement !== sel && st.interval_sec) {
    if (![...sel.options].some((o) => Number(o.value) === st.interval_sec)) sel.add(new Option(`${st.interval_sec} 秒`, st.interval_sec));
    sel.value = String(st.interval_sec);
  }

  const s = ui.settings || {};
  const src = (name, on, extra) => {
    let cls2 = "", txt = "正常";
    if (on === false) { cls2 = "off"; txt = "已关闭"; }
    else if (st.error) { cls2 = "bad"; txt = "出错"; }
    else if (extra) { cls2 = "off"; txt = extra; }
    return `<li><span class="dot ${cls2 === "off" ? "off" : cls2 === "bad" ? "bad" : ""}"></span>${esc(name)}<span class="st ${cls2}">${txt}</span></li>`;
  };
  $("#monSources").innerHTML =
    src("Offers 新帖", true) +
    src("楼主回复", s.watch_replies === undefined ? true : s.watch_replies) +
    src("Megathread", s.watch_megathread === undefined ? true : s.watch_megathread, st.mega && st.mega.length ? "" : "暂无大促帖");

  const warn = $("#monWarn");
  let html = "", bad = false;
  if (!st.ai_ready) {
    html = `<span class="dot"></span><span>还没填 AI 设置，新帖先攒着</span><button class="btn btn-coral act" data-go="settings">去设置</button>`;
  } else if (quota) {
    const queue = st.pending ? `${st.pending} 条待分析，额度恢复后自动补分析。` : "有新内容时会自动重试。";
    const detail = st.paused ? "AI 额度不足，继续监控后会重试。" :
      st.error ? `${esc(st.error)}<br>AI 额度不足。` : esc(st.warn || "论坛监控仍在运行。");
    html = `<span>${detail}<br>${queue}</span><button class="btn btn-coral act" data-go="settings">去设置</button>`;
  } else if (st.error) {
    bad = true;
    html = `<span class="dot"></span><span>${esc(st.error)}</span>`;
  } else if (st.pending && st.warn) {
    const kind = /timeout|超时/i.test(st.warn) ? "超时" : "出错";
    html = `<span class="dot"></span><span>AI ${kind} ${st.pending} 条，稍后自动重试</span>`;
  } else if (st.warn) {
    html = `<span class="dot"></span><span>${esc(st.warn)}</span>`;
  }
  warn.hidden = !html;
  warn.className = "mon-warn" + (bad ? " bad" : quota ? " quota" : "");
  if (warn.innerHTML !== html) warn.innerHTML = html;
  if (!ui.settings) api.settings().then((v) => { ui.settings = v; });
  countdown();
}

// ---------------------------------------------------------------- 列表：优惠 / 排除
async function loadPosts(reset) {
  const view = ui.view;
  const rows = await api.posts(view, "", 400);
  if (view !== ui.view) return;
  const fresh = !ui.firstLoad && !reset ? rows.filter((p) => !ui.known.has(p.key)).map((p) => p.key) : [];
  rows.forEach((p) => ui.known.add(p.key));
  ui.firstLoad = false;
  ui.all = rows;
  applyFilters();
  if (ui.sel && !ui.details[ui.sel]) await loadDetail(ui.sel);
  const st = ui.state || {};
  const sig = JSON.stringify([view, ui.sel, rows, ui.f, ui.sel && ui.details[ui.sel], rows.length ? 0 : [st.baseline_done, st.threads], st.pending]);
  if (!reset && sig === ui.sig && !fresh.length) return;
  ui.sig = sig;
  renderBar();
  renderFeed(new Set(fresh));
}

async function loadDetail(key) {
  const d = await api.post(key);
  if (d) ui.details[key] = d;
  return d;
}

const priceOk = (p, max) => !max || (p.price_year != null && p.price_year <= max);
const pushedOk = (p) => (!ui.f.pushed || p.pushed) && (!ui.f.hideOut || p.stock !== "out");
const typeOk = (p, t) => t === "all" || (p.types || []).includes(t);

// 按当前筛选算出要显示的列表；选中的那条不在了就取消选中（不自动选第一条，列表更清爽）
function applyFilters() {
  const f = ui.f;
  let rows = ui.all;
  if (ui.view === "deals") {
    rows = rows.filter((p) => typeOk(p, f.type) && priceOk(p, f.price) && pushedOk(p));
    if (f.sort === "cheap") rows = [...rows].sort((a, b) => (a.price_year ?? Infinity) - (b.price_year ?? Infinity));
  } else {
    rows = f.why === "all" ? [...rows].sort((a, b) => WHY_ORDER.indexOf(a.why) - WHY_ORDER.indexOf(b.why)) : rows.filter((p) => p.why === f.why);
  }
  ui.posts = rows;
  if (ui.sel && !rows.some((p) => p.key === ui.sel)) ui.sel = null;
}

function renderBar() {
  const bar = $("#feedBar");
  const f = ui.f, st = ui.state || {};
  const chip = (attr, val, label, n, on, dim) =>
    `<button type="button" class="fchip${on ? " on" : ""}${dim ? " dim" : ""}" data-${attr}="${esc(val)}" ${dim ? "disabled" : ""} aria-pressed="${on}">${esc(label)}${n != null ? `<span class="n">${n}</span>` : ""}</button>`;
  if (ui.view === "deals") {
    const base = ui.all.filter((p) => priceOk(p, f.price) && pushedOk(p));
    const count = (t) => base.filter((p) => typeOk(p, t)).length;
    const types = TYPES.map((t) => chip("type", t, t === "独立服务器" ? "独服" : t, count(t), f.type === t, !count(t) && f.type !== t)).join("");
    const prices = PRICES.map(([v, l]) => chip("price", v, l, null, f.price === v)).join("");
    const pend = st.pending ? `<span class="bar-note">另有 ${st.pending} 条在等 AI 分析</span>` : "";
    bar.innerHTML = `<div class="bar-row"><span class="bar-k">类型</span>${chip("type", "all", "全部", base.length, f.type === "all")}${types}</div>
      <div class="bar-row"><span class="bar-k">年付价</span>${prices}
        <span class="bar-sep"></span><span class="bar-k">排序</span>${chip("sort", "new", "最新", null, f.sort === "new")}${chip("sort", "cheap", "最便宜", null, f.sort === "cheap")}
        <label class="bar-check"><input type="checkbox" id="onlyPushed" ${f.pushed ? "checked" : ""}>只看推送过的</label>
        <label class="bar-check"><input type="checkbox" id="hideOut" ${f.hideOut ? "checked" : ""}>隐藏售罄</label>${pend}</div>`;
  } else {
    const count = (w) => ui.all.filter((p) => p.why === w).length;
    const chips = WHY_ORDER.map((w) => chip("why", w, WHY[w][0].replace("，没交给 AI", "").replace("是优惠，但", ""), count(w), f.why === w, !count(w) && f.why !== w)).join("");
    const hint = f.why !== "all" ? `<p class="bar-hint">${esc(WHY[f.why][1])}</p>` : `<p class="bar-hint">没弹通知的都在这里，按原因分组。点开一条能看原文和 AI 的理由，觉得判断错了可以让 AI 再看一遍。</p>`;
    bar.innerHTML = `<div class="bar-row"><span class="bar-k">原因</span>${chip("why", "all", "全部", ui.all.length, f.why === "all")}${chips}</div>${hint}`;
  }
  const only = $("#onlyPushed", bar);
  if (only) only.addEventListener("change", (e) => { ui.f.pushed = e.target.checked; filtersChanged(); });
  const hide = $("#hideOut", bar);
  if (hide) hide.addEventListener("change", (e) => { ui.f.hideOut = e.target.checked; filtersChanged(); });
}

function onBarClick(e) {
  const b = e.target.closest(".fchip");
  if (!b || b.disabled) return;
  const f = ui.f;
  if (b.dataset.type) f.type = b.dataset.type;
  if (b.dataset.price != null) f.price = Number(b.dataset.price);
  if (b.dataset.sort) f.sort = b.dataset.sort;
  if (b.dataset.why) f.why = b.dataset.why;
  filtersChanged();
}

function filtersChanged() {
  saveFilters();
  applyFilters();
  ui.sig = "";
  renderBar();
  renderFeed();
  $("#feedList").scrollTop = 0;
}

function renderFeed(fresh = new Set()) {
  const list = $("#feedList");
  if (!ui.posts.length) { list.innerHTML = emptyHtml(); return; }
  if (ui.view === "excluded" && ui.f.why === "all") {
    let html = "", cur = null;
    for (const p of ui.posts) {
      if (p.why !== cur) { cur = p.why; html += `<h4 class="grp">${esc((WHY[cur] || ["其他"])[0])}<span>${ui.posts.filter((x) => x.why === cur).length}</span></h4>`; }
      html += entryHtml(p, p.key === ui.sel, fresh.has(p.key));
    }
    list.innerHTML = html;
    return;
  }
  list.innerHTML = ui.posts.map((p) => entryHtml(p, p.key === ui.sel, fresh.has(p.key))).join("");
}

function emptyHtml() {
  const st = ui.state || {};
  if (ui.all.length) return `<div class="empty"><h2>没有符合筛选的${ui.view === "deals" ? "优惠" : "内容"}</h2><p>换个类型或价格试试。</p><button class="btn btn-outline" data-act="clear">清除筛选</button></div>`;
  if (ui.view === "excluded") return `<div class="empty"><h2>没有排除的内容</h2><p>AI 判断不是优惠的、没价格的、太旧的、类型没勾选的，都会列在这里，方便你确认没漏掉。</p></div>`;
  if (!st.baseline_done) return `<div class="empty"><h2>正在第一次检查</h2><p>先记下 LowEndTalk 上现有的帖子，之后有新帖、新回复才会分析和推送。</p></div>`;
  return `<div class="empty"><h2>还没有优惠</h2><p>已经记下现有的 ${st.threads || 0} 个帖子。之后 AI 判断是优惠的都会列在这里，你勾选的类型还会弹出 Windows 通知。</p></div>`;
}

// 库存标签：有货（剩 N）/ 疑似有货 / 已售罄 / 库存未知 / 核实中
function stockChip(p) {
  if (p.status !== "deal") return "";
  if (p.stock_checking) return `<span class="chip stock checking" title="下单页被 Cloudflare 拦住，正在请过盾服务核实">核实库存中…</span>`;
  if (!p.stock) return "";
  const [cls, label] = STOCK[p.stock] || STOCK.unknown;
  const qty = p.stock === "in" && p.stock_qty != null ? ` · 剩 ${p.stock_qty}` : "";
  const tip = `${p.stock_note || ""}${p.stock_at ? `（${when(p.stock_at)} 查的）` : ""}`;
  return `<span class="chip stock ${cls}" title="${esc(tip)}">${label}${qty}</span>`;
}

// 优惠列表里：推送状态写在时间那一行，不再占一个标签
function pushMark(p) {
  if (p.pushed) return `<span class="m-push ok">${icon("check")}已推送</span>`;
  if (p.status === "deal") return `<span class="m-push warn">${p.stock === "out" ? "已售罄，没推送" : "类型没勾选，没推送"}</span>`;
  return "";
}

function stateChip(p) {
  if (p.pushed) return `<span class="chip state ok">已推送</span>`;
  const map = { deal: ["warn", "类型没勾选，没推送"], not: ["off", "不是优惠"], skipped: ["off", "没有价格"], stale: ["off", "太旧"], pending: ["warn", "等待分析"], error: ["bad", "分析出错"] };
  const [c, t] = map[p.status] || ["off", p.status_text];
  return `<span class="chip state ${c}">${t}</span>`;
}

const isYearUsd = (price) => /^\$\s?[\d.,]+\s*\/\s*年$/.test(price || "");

function entryHtml(p, sel, arrive) {
  const isNew = p.found_at && Date.now() - new Date(p.found_at).getTime() < NEW_MS && p.pushed;
  const who = p.provider || p.author || "";
  const meta = [when(p.created_at || p.found_at), p.source, who].filter(Boolean).map(esc).join(" · ");
  const reply = p.source && p.source !== "新帖";
  // 标题：AI 写的一句话 > 回复自己的第一句 > 帖子标题（回复不再都显示成同一个帖子标题）
  const headline = p.headline || (reply && p.snippet) || p.title || p.snippet || "";
  const compact = ui.view === "excluded";
  let price = "";
  if (p.price) {
    const yr = p.price_year != null && !isYearUsd(p.price) ? `<small>约 $${p.price_year >= 10 ? Math.round(p.price_year) : Math.round(p.price_year * 10) / 10}/年</small>` : "";
    price = `<div class="e-price">${esc(p.price)}${yr}</div>`;
  } else price = `<div class="e-price none"></div>`;
  const chips = [...(p.types || []).map((t) => `<span class="chip">${esc(t)}</span>`)];
  if (p.coupon) chips.push(`<span class="chip coupon" data-copy="${esc(p.coupon)}" title="点击复制优惠码"><span class="k">优惠码：</span>${esc(p.coupon)}</span>`);
  const sc = stockChip(p);
  if (sc) chips.push(sc);
  const why = compact && !sel ? (p.reason || p.note) : "";
  const sub = reply && p.title ? `<div class="e-sub">在《${esc(p.title)}》里</div>` : "";
  return `<article class="entry${sel ? " sel" : ""}${arrive ? " arrive" : ""}${compact ? " compact" : ""}" data-key="${esc(p.key)}" tabindex="0">
    <div class="e-meta">${meta}${compact ? "" : pushMark(p)}${isNew ? `<span class="badge-new">新</span>` : ""}</div>
    <div class="e-main"><h3 class="e-headline" title="${esc(headline)}">${esc(headline)}</h3>${price}
      ${chips.length ? `<div class="chips">${chips.join("")}</div>` : ""}</div>${sub}
    ${why ? `<div class="e-why">${esc(why)}</div>` : ""}
    ${sel ? aiHtml(ui.details[p.key] || p, ui.animSel === p.key) : ""}
  </article>`;
}

function aiHtml(p, anim) {
  let cls = "", ic = "check", title;
  if (p.status === "deal") title = `AI 判断：是${(p.types || []).length ? " " + p.types.join(" / ") + " " : ""}优惠`;
  else if (p.status === "not") { cls = "no"; ic = "dash"; title = "AI 判断：不是优惠"; }
  else if (p.status === "skipped") { cls = "no"; ic = "dash"; title = "没交给 AI：没有价格"; }
  else if (p.status === "stale") { cls = "no"; ic = "dash"; title = "没交给 AI：太旧"; }
  else if (p.status === "pending") { cls = "wait"; ic = "dash"; title = "等待 AI 分析"; }
  else { cls = "err"; ic = "alert"; title = "AI 分析出错"; }
  const lines = [];
  const why = p.reason || p.note;
  if (why) lines.push(`<p><span class="k">${p.reason ? "判断理由：" : "说明："}</span><span class="v">${esc(why)}</span></p>`);
  if (p.note && p.reason && !p.pushed) lines.push(`<p><span class="k">没推送：</span><span class="v">${esc(p.note)}</span></p>`);
  if (p.summary) lines.push(`<p><span class="k">优惠摘要：</span><span class="v">${esc(p.summary.replace(/\n+/g, "；"))}</span></p>`);
  if (p.status === "deal" && (p.stock || p.stock_checking)) {
    const st = p.stock_checking ? "正在请过盾服务核实" : `${(STOCK[p.stock] || STOCK.unknown)[1]}${p.stock === "in" && p.stock_qty != null ? `（剩 ${p.stock_qty} 个）` : ""}`;
    lines.push(`<p><span class="k">库存：</span><span class="v">${esc(st)}${p.stock_note && !p.stock_checking ? " — " + esc(p.stock_note) : ""}${p.stock_at ? `（${when(p.stock_at)} 查的）` : ""}</span></p>`);
  }
  const body = (p.body || "").trim();
  const orig = !p.summary && body ? `<div class="ai-orig"><span class="k">原文</span><p>${esc(body.length > 600 ? body.slice(0, 600) + "…" : body)}</p></div>` : "";
  const trail = p.timeline
    ? `<div class="ai-trail">${[...p.timeline].reverse().map((s) => `<span class="${s.state === "stop" ? "stop" : s.state === "error" ? "bad" : ""}">${s.at ? hm(s.at) + " " : ""}${esc(s.text)}</span>`).join("")}</div>` : "";
  const again = ["not", "skipped", "stale", "error"].includes(p.status) ? "让 AI 再判断" : "重新分析";
  return `<div class="ai${anim ? " anim" : ""}">
    <div class="ai-title ${cls}"><svg><use href="img/icons.svg#i-${ic}"/></svg>${esc(title)}</div>
    ${lines.length ? `<div class="ai-lines">${lines.join("")}</div>` : ""}${orig}${trail}
    <div class="ai-actions">
      <button class="btn btn-coral" data-act="open">打开原帖${icon("external")}</button>
      <button class="btn btn-dark-outline" data-act="reanalyze">${again}${icon("refresh")}</button>
      ${p.status === "deal" ? `<button class="btn btn-dark-outline" data-act="restock">重查库存${icon("refresh")}</button>` : ""}
    </div>
  </div>`;
}

async function onFeedClick(e) {
  const copy = e.target.closest("[data-copy]");
  if (copy) { navigator.clipboard?.writeText(copy.dataset.copy); toast(`已复制优惠码 ${copy.dataset.copy}`); return; }
  const act = e.target.closest("[data-act]");
  if (act && act.dataset.act === "clear") { Object.assign(ui.f, { type: "all", price: 0, pushed: false, why: "all" }); filtersChanged(); return; }
  const art = e.target.closest(".entry");
  if (!art) return;
  const key = art.dataset.key;
  const p = ui.posts.find((x) => x.key === key);
  if (act && p) {
    if (act.dataset.act === "open") api.open_url(p.url);
    if (act.dataset.act === "reanalyze") { await api.reanalyze(key); toast("已重新排队，稍后由 AI 再看一遍"); tick(); }
    if (act.dataset.act === "restock") {
      act.disabled = true; act.firstChild.textContent = "正在查库存…";
      const r = await api.recheck_stock(key);
      toast(r.ok ? r.text : r.error);
      delete ui.details[key];
      ui.sig = "";
      tick();
    }
    return;
  }
  select(key === ui.sel ? null : key);
}

async function select(key) {
  ui.sel = key;
  ui.animSel = key;
  if (key && !ui.details[key]) await loadDetail(key);
  renderFeed();
  ui.animSel = null;
  ui.sig = "";
  if (!key) return;
  const el = $(`.entry[data-key="${CSS.escape(key)}"]`);
  el?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  el?.focus({ preventScroll: true });
}

function move(d) {
  if (!ui.posts.length) return;
  const i = ui.posts.findIndex((p) => p.key === ui.sel);
  const j = i < 0 ? 0 : Math.min(ui.posts.length - 1, Math.max(0, i + d));
  if (j !== i) select(ui.posts[j].key);
}

// ---------------------------------------------------------------- 右下：排除的内容
async function loadFiltered() {
  const rows = await api.posts("excluded", "", 30);
  const st = ui.state || {};
  $("#filtCount").textContent = st.filtered_24h ?? rows.length;
  const reason = (p) => ({ skipped: "没有价格", stale: "太旧", error: "分析出错", soldout: "已售罄", type: `${(p.types || []).join("、") || "这类"}没勾选` }[p.why] || "不是优惠");
  const what = (p) => p.headline || p.snippet || p.title || "";
  $("#filtRows").innerHTML = rows.length
    ? rows.slice(0, 12).map((p) => `<li data-key="${esc(p.key)}" title="${esc(p.title)}"><span class="n">${esc(p.provider || p.author || "")}</span><span class="w">${esc(what(p))}</span><span class="r">— ${esc(reason(p))}</span></li>`).join("")
    : `<li class="none">最近没有排除的内容</li>`;
}

// ---------------------------------------------------------------- 设置
async function renderSettings() {
  const s = (ui.settings = await api.settings());
  const pane = $("#settingsPane");
  const typeChecks = s.types.map((t) => `<label class="check"><input type="checkbox" name="push_types" value="${esc(t)}" ${s.push_types.includes(t) ? "checked" : ""}>${esc(t)}</label>`).join("");
  pane.innerHTML = `<form class="settings" id="settingsForm" autocomplete="off">
    <h2>设置</h2>
    <p class="lead">填好 AI 接口后，新帖和商家回复会交给 AI 判断，是你勾选的类型就弹 Windows 通知。</p>
    <div class="group"><h3>AI 接口</h3>
      <div class="field"><label for="f-url">接口地址</label><input class="input" id="f-url" name="ai_base_url" value="${esc(s.ai_base_url)}" placeholder="OpenAI 兼容地址，如 https://api.deepseek.com"></div>
      <p class="field"><span></span><span class="hint url-hint" id="urlHint"></span></p>
      <div class="field"><label for="f-key">API Key</label><div class="key-wrap"><input class="input" id="f-key" name="ai_api_key" type="password" value="${esc(s.ai_api_key)}" placeholder="填你的 API Key"><button type="button" class="btn btn-outline" id="showKey">显示</button></div></div>
      <div class="field"><label for="f-model">模型</label><div class="key-wrap"><input class="input" id="f-model" name="ai_model" value="${esc(s.ai_model)}" placeholder="如 deepseek-chat，或点右边从接口获取"><button type="button" class="btn btn-outline" id="fetchModels">获取模型</button></div></div>
      <div class="field" id="pickRow" hidden><span></span><select class="input model-pick" id="modelPick" aria-label="从接口返回的模型里选"></select></div>
      <div class="row-actions"><button type="button" class="btn btn-outline" id="testModel">测试连通</button><button type="button" class="btn btn-outline" id="testAi">用 Offers 最新一帖试分析</button></div>
      <div id="aiResult"></div>
    </div>
    <div class="group"><h3>推送哪些类型</h3>
      <div class="checks">${typeChecks}</div>
      <label class="toggle"><input type="checkbox" name="watch_replies" ${s.watch_replies ? "checked" : ""}>楼主在自己优惠帖里的新回复也看<small>加方案、补货</small></label>
      <label class="toggle"><input type="checkbox" name="watch_megathread" ${s.watch_megathread ? "checked" : ""}>Megathread 里商家和管理员发的闪购也看<small>黑五等大促合集帖</small></label>
      <div class="field"><label for="f-int">检查间隔</label><div><input class="input short" id="f-int" name="interval_sec" type="number" min="30" value="${esc(s.interval_sec)}"> 秒</div></div>
      <div class="field"><label for="f-age">只推送多少小时内的</label><div><input class="input short" id="f-age" name="max_age_hours" type="number" min="1" value="${esc(s.max_age_hours)}"> 小时</div></div>
      <p class="field"><span></span><span class="hint">电脑关机很久后再开，不补推更早的帖子</span></p>
      <div class="row-actions"><button type="button" class="btn btn-outline" id="testNotify">发一条测试通知</button></div>
    </div>
    <div class="group"><h3>库存核实</h3>
      <label class="toggle"><input type="checkbox" name="stock_check" ${s.stock_check ? "checked" : ""}>推送前打开下单链接查库存，售罄的不推<small>查不出来的照推，免得漏掉</small></label>
      <label class="toggle"><input type="checkbox" name="stock_recheck" ${s.stock_recheck ? "checked" : ""}>24 小时内的优惠每 30 分钟复查一次，补货了再推</label>
      <label class="toggle"><input type="checkbox" name="cf_bypass_builtin" ${s.cf_bypass_builtin ? "checked" : ""}>用内置的过盾服务<small>下单页被 Cloudflare 拦住时，在后台用本机的 Chrome / Edge 无窗口打开再看，不耽误推送</small></label>
      <p class="field"><span></span><span class="hint">${s.cf_bypass_state ? `现在：${esc(s.cf_bypass_state)}` : "现在：没在运行"}</span></p>
      <div class="field"><label for="f-cf">外部过盾服务</label><input class="input" id="f-cf" name="cf_bypass_url" value="${esc(s.cf_bypass_url)}" placeholder="可选，填了就改用它，不用内置的"></div>
      <div class="field"><label for="f-cft">口令</label><input class="input" id="f-cft" name="cf_bypass_token" type="password" value="${esc(s.cf_bypass_token)}" placeholder="可选，外部服务设了 CF_AUTH_TOKEN 时填同一个值"></div>
      <div class="row-actions"><button type="button" class="btn btn-outline" id="testCf">测试过盾服务</button><span class="msg" id="cfMsg"></span></div>
    </div>
    <div class="group"><h3>启动</h3>
      <label class="toggle"><input type="checkbox" name="autostart" ${s.autostart ? "checked" : ""}>开机自动启动<small>启动后直接缩在托盘里</small></label>
      <label class="toggle"><input type="checkbox" name="start_minimized" ${s.start_minimized ? "checked" : ""}>手动打开程序时也只缩在托盘里</label>
    </div>
    <div class="save-bar"><button type="submit" class="btn btn-coral">保存设置</button><span class="msg" id="saveMsg"></span>
      <button type="button" class="link-btn data" id="openData" style="color:var(--muted)">打开数据文件夹</button></div>
  </form>`;
  const form = $("#settingsForm");
  const values = () => {
    const fd = new FormData(form);
    return {
      ai_base_url: fd.get("ai_base_url"), ai_api_key: fd.get("ai_api_key"), ai_model: fd.get("ai_model"),
      push_types: fd.getAll("push_types"), watch_replies: !!fd.get("watch_replies"), watch_megathread: !!fd.get("watch_megathread"),
      interval_sec: fd.get("interval_sec"), max_age_hours: fd.get("max_age_hours"), autostart: !!fd.get("autostart"), start_minimized: !!fd.get("start_minimized"),
      stock_check: !!fd.get("stock_check"), stock_recheck: !!fd.get("stock_recheck"), cf_bypass_url: fd.get("cf_bypass_url"), cf_bypass_token: fd.get("cf_bypass_token"),
      cf_bypass_builtin: !!fd.get("cf_bypass_builtin"),
    };
  };
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const r = await api.save_settings(values());
    const msg = $("#saveMsg");
    msg.className = "msg" + (r.ok ? "" : " bad");
    msg.textContent = r.ok ? `已保存 ${hms(Date.now() / 1000)}` : r.error;
    if (r.ok) { ui.settings = r.settings; tick(); }
  });
  $("#showKey").addEventListener("click", () => { const k = $("#f-key"); const show = k.type === "password"; k.type = show ? "text" : "password"; $("#showKey").textContent = show ? "隐藏" : "显示"; });
  // 接口地址：实时显示最后真正请求的地址（只填域名会自动补 /v1）
  let urlTimer;
  const showUrl = async () => {
    const r = await api.ai_url($("#f-url").value);
    $("#urlHint").innerHTML = r.chat
      ? `实际请求 <code>${esc(r.chat)}</code><br>只填域名会自动补 /v1；末尾加 # 则完全按你填的地址用`
      : "只填域名会自动补 /v1（OpenAI 兼容格式）；末尾加 # 则完全按你填的地址用";
  };
  showUrl();
  $("#f-url").addEventListener("input", () => { clearTimeout(urlTimer); urlTimer = setTimeout(showUrl, 200); });
  // 按钮跑的时候先禁用，文字换成「正在…」
  const busy = async (btn, text, fn) => {
    const old = btn.textContent;
    btn.disabled = true; btn.textContent = text;
    try { await fn(); } finally { btn.disabled = false; btn.textContent = old; }
  };
  $("#fetchModels").addEventListener("click", (e) => busy(e.currentTarget, "正在获取…", async () => {
    const r = await api.list_models(values());
    const out = $("#aiResult");
    if (!r.ok) { out.innerHTML = `<div class="result bad">没拿到模型列表：${esc(r.error)}</div>`; return; }
    out.innerHTML = "";
    const cur = $("#f-model").value.trim();
    const pick = $("#modelPick");
    pick.innerHTML = `<option value="" disabled ${r.models.includes(cur) ? "" : "selected"}>从 ${r.models.length} 个模型里选一个…</option>` +
      r.models.map((m) => `<option ${m === cur ? "selected" : ""}>${esc(m)}</option>`).join("");
    $("#pickRow").hidden = false;
    pick.focus();
  }));
  $("#modelPick").addEventListener("change", (e) => { $("#f-model").value = e.target.value; $("#aiResult").innerHTML = ""; });
  $("#testModel").addEventListener("click", (e) => busy(e.currentTarget, "正在测试…", async () => {
    const out = $("#aiResult");
    const r = await api.test_model(values());
    if (!r.ok) { out.innerHTML = `<div class="result bad">连不通：${esc(r.error)}</div>`; return; }
    out.innerHTML = `<div class="result ok">连通了 · ${r.ms} 毫秒 · 模型 ${esc(r.model)}\n${r.reply ? "回复：" + esc(r.reply) : "（模型没回文字，但接口是通的）"}</div>`;
  }));
  $("#testAi").addEventListener("click", (e) => busy(e.currentTarget, "正在分析…", async () => {
    const out = $("#aiResult");
    out.innerHTML = `<div class="result">正在拿 Offers 最新一帖问 AI…</div>`;
    const r = await api.test_ai(values());
    if (!r.ok) { out.innerHTML = `<div class="result bad">AI 不能用：${esc(r.error)}</div>`; return; }
    const v = r.verdict;
    out.innerHTML = `<div class="result ok">AI 能用。拿来测试的帖子：${esc(r.sample.title)}\nAI 判断：${v.is_deal ? "是优惠" : "不是优惠"}（${esc((v.types || []).join("、") || "无类型")}）${v.headline ? "\n" + esc(v.headline) : ""}${v.price ? " · " + esc(v.price) : ""}\n理由：${esc(v.reason)}</div>`;
  }));
  $("#testCf").addEventListener("click", (e) => busy(e.currentTarget, "正在连…", async () => {
    const r = await api.test_bypass(values());
    const m = $("#cfMsg");
    m.className = "msg" + (r.ok ? " ok" : " bad");
    m.textContent = r.ok ? r.text || `连上了（HTTP ${r.http}）` : r.error;
  }));
  $("#testNotify").addEventListener("click", async () => { const r = await api.test_notify(); toast(r.ok ? "已发出测试通知，看看屏幕右下角" : r.error); });
  $("#openData").addEventListener("click", () => api.open_data_dir());
}

// ---------------------------------------------------------------- 日志
async function loadLogs() {
  const lines = await api.logs();
  const pre = $("#logText");
  const atBottom = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 30;
  pre.textContent = lines.join("\n") || "还没有日志";
  if (atBottom) pre.scrollTop = pre.scrollHeight;
}

// ---------------------------------------------------------------- 提示
let toastTimer;
function toast(text) {
  const t = $("#toast");
  t.textContent = text;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), 2600);
}
