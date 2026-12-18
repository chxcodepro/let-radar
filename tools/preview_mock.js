// 预览用的假 window.pywebview.api（只在 tools/preview.py 里注入，不进安装包）
// 数据照着效果图 B：Servitro、HostBilby 闪购、D4Networks、SmokyHosts；被过滤 4 条；AI 超时 1 条。
(function () {
  const now = Date.now();
  const at = (min) => new Date(now - min * 60000).toISOString();
  const q = new URLSearchParams(location.search);
  const empty = q.has("empty");
  const mk = (o) => Object.assign({ found_at: o.created_at, analyzed_at: o.created_at, note: "", tries: 0, body: "" }, o);
  const posts = empty ? [] : [
    mk({ key: "d224384", source: "新帖", author: "Servitro", provider: "Servitro", title: "$12/Year EPYC VPS in Frankfurt + $100 Christmas Giveaway (10 Winners) – Servitro",
      url: "https://lowendtalk.com/discussion/224384", created_at: at(4), status: "deal", status_text: "是优惠", pushed: true, is_deal: true,
      headline: "1核1G EPYC VPS 年付 $12，法兰克福", price: "$12/年", types: ["VPS"],
      summary: "1 vCPU / 1GB / 10GB NVMe / 1TB 流量，法兰克福；限量，圣诞抽奖 10 名", reason: "商家给出具体价格、配置和下单链接，活动进行中" }),
    mk({ key: "c4992601", source: "Megathread", author: "FAT32", provider: "HostBilby", title: "[MEGATHREAD + FLASH SALE] Black Friday / Cyber Monday 2026",
      url: "https://lowendtalk.com/discussion/comment/4992601", created_at: at(27), status: "deal", status_text: "是优惠", pushed: true, is_deal: true,
      headline: "闪购：2核2G KVM 年付 $15，洛杉矶", price: "$15/年", types: ["VPS"], coupon: "FLASH15",
      summary: "2 vCPU / 2GB / 30GB NVMe，洛杉矶；优惠码 FLASH15，限 30 台", reason: "管理员代发的商家闪购，有价格和优惠码" }),
    mk({ key: "d224365", source: "新帖", author: "D4Networks", provider: "D4Networks", title: "D4 Networks, December to Remember, KVM from 28 USD a year",
      url: "https://lowendtalk.com/discussion/224365", created_at: at(52), status: "deal", status_text: "是优惠", pushed: true, is_deal: true,
      headline: "2核2G KVM 年付 $28，纽约 / 达拉斯", price: "$28/年", types: ["VPS"],
      summary: "2 vCPU / 2GB / 40GB SSD，续费同价；每天一个新优惠", reason: "有具体价格，KVM VPS" }),
    mk({ key: "c4992270", source: "楼主回复", author: "SmokyHosts", provider: "SmokyHosts", title: "SmokyHosts Black Friday — Double RAM",
      url: "https://lowendtalk.com/discussion/comment/4992270", created_at: at(101), status: "deal", status_text: "是优惠", pushed: true, is_deal: true,
      headline: "16G 内存 VPS 年付 $100，5 个机房", price: "$100/年", types: ["VPS"],
      summary: "2 vCPU / 16GB / 80GB，Buffalo、洛杉矶、Tampa、孟买、香港；各机房优惠码不同", reason: "楼主回帖加了方案，有价格" }),
    mk({ key: "d224397", source: "新帖", author: "Verimin", provider: "Verimin", title: "[FINAL 24H SALE] Verimin – 35% OFF All Hosting & Server Plans – LASTDAY35",
      url: "https://lowendtalk.com/discussion/224397", created_at: at(130), status: "deal", status_text: "是优惠", pushed: false, is_deal: true,
      headline: "全场 35% off", price: "", types: ["虚拟主机"], summary: "虚拟主机和独服全场 35% off，码 LASTDAY35",
      reason: "是优惠", note: "是优惠但类型是 虚拟主机，没勾选推送" }),
    mk({ key: "c4992418", source: "楼主回复", author: "kuroit", provider: "", title: "kuroit Black Friday Dedicated",
      url: "https://lowendtalk.com/discussion/comment/4992418", created_at: at(150), status: "skipped", status_text: "没有价格", pushed: false, is_deal: false,
      headline: "", price: "", types: [], summary: "", reason: "", note: "没有价格信息，没交给 AI", body: "Thanks everyone" }),
    mk({ key: "d224275", source: "新帖", author: "IonSwitch", provider: "IonSwitch", title: "IonSwitch Black Friday — Bare Metal from $39/m",
      url: "https://lowendtalk.com/discussion/224275", created_at: at(190), status: "deal", status_text: "是优惠", pushed: false, is_deal: true,
      headline: "独服 $39/月", price: "$39/月", types: ["独立服务器"], summary: "", reason: "独服优惠", note: "是优惠但类型是 独立服务器，没勾选推送" }),
    mk({ key: "d223993", source: "新帖", author: "Antihost", provider: "", title: "Black Friday Sale — 9950X3D 4GB $49/yr",
      url: "https://lowendtalk.com/discussion/223993", created_at: at(60 * 30), status: "stale", status_text: "太旧，没推送", pushed: false, is_deal: false,
      headline: "", price: "", types: [], summary: "", reason: "", note: "发布超过 24 小时，不推送" }),
    mk({ key: "c4992950", source: "Megathread", author: "HostDare", provider: "", title: "[MEGATHREAD + FLASH SALE] Black Friday / Cyber Monday 2026",
      url: "https://lowendtalk.com/discussion/comment/4992950", created_at: at(2), status: "pending", status_text: "等待分析", pushed: false, is_deal: false,
      headline: "", price: "", types: [], summary: "", reason: "", note: "连不上 AI 接口：Timeout", tries: 1 }),
  ];
  if (!empty) posts.push(
    mk({ key: "c4993901", source: "Megathread", author: "NatHost", provider: "NatHost", title: "[MEGATHREAD + FLASH SALE] Black Friday / Cyber Monday 2026",
      url: "https://lowendtalk.com/discussion/comment/4993901", created_at: at(35), status: "deal", pushed: true, is_deal: true,
      headline: "NAT VPS 512M €3/月，德国", price: "€3/月", types: ["NAT VPS"], summary: "1 vCPU / 512MB / 共享 IPv4 + 20 端口", reason: "商家闪购，有价格" }),
    mk({ key: "d224401", source: "新帖", author: "StoreBox", provider: "StoreBox", title: "1TB Storage VPS $36/yr — Amsterdam",
      url: "https://lowendtalk.com/discussion/224401", created_at: at(70), status: "deal", pushed: true, is_deal: true,
      headline: "1TB 存储 VPS 年付 $36，阿姆斯特丹", price: "$36/年", types: ["存储 VPS"], summary: "1 vCPU / 1GB / 1TB HDD / 5TB 流量", reason: "存储机，有价格" }),
    mk({ key: "c4993842", source: "Megathread", author: "DewlanceVPS", provider: "DewlanceVPS", title: "[MEGATHREAD + FLASH SALE] Black Friday / Cyber Monday 2026",
      url: "https://lowendtalk.com/discussion/comment/4993842", created_at: at(80), status: "deal", pushed: false, is_deal: true,
      headline: "4GB 共享主机 5 年 $5，美英澳", price: "$5/5年", types: ["虚拟主机"], reason: "共享主机优惠", note: "是优惠但类型是 虚拟主机，没勾选推送" }),
    mk({ key: "d224410", source: "新帖", author: "lowbuyer", provider: "", title: "[WTB] Japan CN2 GIA VPS under $10/mo",
      url: "https://lowendtalk.com/discussion/224410", created_at: at(40), status: "not", pushed: false, is_deal: false,
      headline: "", price: "", types: [], reason: "这是求购帖，不是商家发布的优惠", body: "Looking for a Japan CN2 GIA VPS, budget $10/mo, 1GB RAM is enough." }),
    mk({ key: "c4993827", source: "Megathread", author: "AlteredParadox", provider: "", title: "[MEGATHREAD + FLASH SALE] Black Friday / Cyber Monday 2026",
      url: "https://lowendtalk.com/discussion/comment/4993827", created_at: at(85), status: "skipped", pushed: false, is_deal: false,
      note: "没有价格信息，没交给 AI", body: "> Quote: when restock?\n\nRestocking the Ryzen nodes in about 30 minutes, stay tuned!" }),
    mk({ key: "c4993790", source: "楼主回复", author: "VirMach", provider: "", title: "VirMach Cyber Monday",
      url: "https://lowendtalk.com/discussion/comment/4993790", created_at: at(95), status: "error", pushed: false, is_deal: false, tries: 3,
      note: "AI 接口出错（HTTP 500）：upstream error", body: "New plans added: 2GB $9.99/yr in LAX and NYC" }),
  );
  const PER = [[/半年/, 2], [/\/\s*(\d+)\s*年/, 0], [/年|yr|year/i, 1], [/月|mo/i, 12], [/季/, 4]];
  const RATE = { "$": 1, "€": 1.14, "£": 1.34, "¥": 0.145 };
  const perYear = (price) => {
    const m = /([$€£¥])\s?([\d.]+)(.*)/.exec(price || "");
    if (!m) return null;
    const amt = Number(m[2]) * RATE[m[1]];
    for (const [re, k] of PER) { const r = re.exec(m[3]); if (r) return Math.round((k ? amt * k : amt / Number(r[1])) * 100) / 100; }
    return null;
  };
  for (const p of posts) {
    p.status_text = p.status_text || p.status;
    p.price_year = perYear(p.price);
    p.snippet = (p.body || "").split("\n").map((x) => x.replace(/^[>#*\-\s]+/, "").trim()).find((x) => x.length >= 4 && !/^quote/i.test(x)) || "";
    p.why = p.status === "deal" ? (p.pushed ? "" : "type") : ["not", "skipped", "stale", "error"].includes(p.status) ? p.status : "";
  }
  posts.sort((a, b) => new Date(b.created_at) - new Date(a.created_at));
  const STK = { d224384: ["in", 7, "页面显示还剩 7 个"], c4992601: ["in", null, "套餐成功加进了购物车"], d224365: ["maybe", null, "到了下单页，没看到缺货提示"],
    c4992270: ["unknown", null, "站点开了 Cloudflare 人机验证，程序打不开下单页"], c4993901: ["out", null, "下单页显示缺货"],
    d224401: ["in", 2, "页面显示还剩 2 个"], c4993842: ["unknown", null, "帖子里没找到下单链接"] };
  for (const p of posts) {
    const s = STK[p.key];
    if (s) Object.assign(p, { stock: s[0], stock_qty: s[1], stock_note: s[2], stock_at: at(12), stock_url: "https://example.com/cart.php?a=add&pid=1" });
  }
  const sold = posts.find((p) => p.key === "c4993901");
  if (sold) Object.assign(sold, { pushed: false, why: "soldout", note: "已售罄，没推送：下单页显示缺货（补货了会自动再推）" });
  const ck = posts.find((p) => p.key === "d224365");
  if (ck) ck.stock_checking = true;
  const excluded = posts.filter((p) => p.why);
  const views = { deals: posts.filter((p) => p.status === "deal"), excluded, filtered: excluded, pushed: posts.filter((p) => p.pushed), all: posts };
  let paused = false;
  let quota = q.has("quota"), recovered = false;
  function retryQuota() {
    if (quota) { quota = false; recovered = true; }
    return true;
  }
  const settings = { ai_base_url: "https://api.deepseek.com/v1", ai_api_key: "<YOUR_AI_API_KEY>", ai_model: "deepseek-chat",
    push_types: ["VPS", "NAT VPS", "存储 VPS", "VDS"], types: ["VPS", "NAT VPS", "存储 VPS", "VDS", "独立服务器", "虚拟主机", "其他"],
    watch_replies: true, watch_megathread: true, interval_sec: 90, max_age_hours: 24, autostart: false, start_minimized: true,
    data_dir: "C:\\Users\\you\\AppData\\Roaming\\LetRadar" };
  const timeline = (p) => {
    const t = (m) => new Date(new Date(p.created_at).getTime() + m * 60000).toISOString();
    if (p.status === "skipped") return [
      { at: t(0), stage: "filter", state: "stop", text: "没有价格，没交给 AI", detail: "回复里看不到价格、折扣或优惠码" },
      { at: t(0), stage: "found", state: "done", text: "抓到" + p.source, detail: "作者 " + p.author }];
    if (p.status === "stale") return [
      { at: t(0), stage: "filter", state: "stop", text: "太旧，没交给 AI", detail: p.note },
      { at: t(0), stage: "found", state: "done", text: "抓到" + p.source, detail: "作者 " + p.author }];
    if (p.status === "pending") return [
      { at: null, stage: "ai", state: "wait", text: "等待 AI（已重试 1 次）", detail: p.note },
      { at: t(0), stage: "filter", state: "done", text: "交给 AI 判断", detail: "" },
      { at: t(0), stage: "found", state: "done", text: "抓到" + p.source, detail: "作者 " + p.author }];
    const s = [{ at: t(0), stage: "found", state: "done", text: "抓到" + p.source, detail: "作者 " + p.author },
               { at: t(0), stage: "filter", state: "done", text: "交给 AI 判断", detail: "" },
               { at: t(1), stage: "ai", state: "done", text: "AI：是优惠（" + p.types.join("、") + "）", detail: p.reason }];
    s.push(p.pushed ? { at: t(1), stage: "push", state: "done", text: "已弹出 Windows 通知", detail: "" }
                    : { at: t(1), stage: "push", state: "stop", text: "没推送", detail: p.note });
    return s.reverse();
  };
  const api = {
    state: async () => ({ version: recovered ? 2 : 1, app_version: "2.0.0", paused, state: "ok", error: "",
      quota_retry_at: quota ? now / 1000 + 300 : 0, warn: empty || quota || recovered ? "" : "连不上 AI 接口：Timeout",
      last_check: now / 1000 - 32, next_check: now / 1000 + 58, now: Date.now() / 1000, ai_ready: !q.has("noai"), ai_model: "deepseek-chat",
      baseline_done: true, threads: 101, mega: ["[MEGATHREAD + FLASH SALE] Black Friday / Cyber Monday 2026"],
      today: empty ? { seen: 0, analyzed: 0, pushed: 0 } : { seen: 47, analyzed: 18, pushed: 6 }, day: { seen: 63, analyzed: 22, pushed: 7 },
      pending: empty || recovered ? 0 : quota ? 8 : 1, filtered_24h: empty ? 0 : 29, interval_sec: settings.interval_sec }),
    posts: async (view, qq) => (views[view] || posts).filter((p) => !qq || JSON.stringify(p).toLowerCase().includes(String(qq).toLowerCase())),
    post: async (key) => { const p = posts.find((x) => x.key === key); return p && Object.assign({}, p, { timeline: timeline(p) }); },
    settings: async () => settings,
    save_settings: async (v) => { Object.assign(settings, v); retryQuota(); return { ok: true, settings }; },
    ai_url: async (u) => {
      let b = (u || "").trim();
      if (!b) return { base: "", chat: "" };
      if (!b.includes("://")) b = "https://" + b;
      if (b.endsWith("#")) b = b.slice(0, -1).replace(/\/+$/, "");
      else { b = b.replace(/\/+$/, "").replace(/\/(chat\/completions|completions|models)$/, ""); if (!/^https?:\/\/[^/]+\/./.test(b)) b += "/v1"; }
      return { base: b, chat: b + "/chat/completions" };
    },
    list_models: async () => (await new Promise((r) => setTimeout(r, 500)), { ok: true, models: ["deepseek-chat", "deepseek-reasoner"] }),
    test_model: async (v) => (await new Promise((r) => setTimeout(r, 600)), { ok: true, ms: 642, reply: "OK", model: v.ai_model }),
    recheck_stock: async () => (await new Promise((r) => setTimeout(r, 700)), { ok: true, text: "有货：页面显示还剩 7 个" }),
    test_bypass: async (v) => (v.cf_bypass_url ? { ok: true, http: 404 } : { ok: false, error: "先填过盾服务地址" }),
    set_interval: async (sec) => { settings.interval_sec = sec; return { ok: true, interval_sec: sec }; },
    test_ai: async () => ({ ok: true, sample: { title: posts[0]?.title || "", url: "" }, verdict: { is_deal: true, types: ["VPS"], headline: "1核1G EPYC VPS 年付 $12", price: "$12/年", summary: "", reason: "有价格" } }),
    test_notify: async () => ({ ok: true }),
    check_now: async () => retryQuota(), toggle_pause: async () => (paused = !paused), reanalyze: async () => true,
    open_url: async (u) => { console.log("open", u); return true; }, open_data_dir: async () => true,
    logs: async () => ["12-02 14:32:05 INFO letradar.watcher: d224384 $12/Year EPYC VPS → 优惠，已推送", "12-02 14:31:40 WARNING letradar.watcher: AI 分析 c4992950 失败：连不上 AI 接口：Timeout"],
    hide: async () => true,
  };
  window.pywebview = { api };
  setTimeout(() => window.dispatchEvent(new Event("pywebviewready")), 0);
})();
