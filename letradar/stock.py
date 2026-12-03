"""库存核实：打开优惠的下单链接，按页面上的实据判断有没有货（从旧版 legacy/app/stock.py 移植，判断规则不变）。

结论四级：
- in       有货：WHMCS 把套餐加进了购物车（跳到 cart.php?a=confproduct），或分组页显示还剩 N 个
- out      售罄：下单页写着缺货、分组页显示 0 个、加购物车失败
- maybe    疑似有货：到了下单 / 配置页，没看到缺货提示，但这类页面确认不了数量
- unknown  未核实：打不开（Cloudflare 人机验证、超时、HTTP 错误）、链接不是下单页、要登录，或看不出来

WHMCS 的行为是在真实站点上验证过的：有货的套餐打开下单链接会直接加进购物车并跳到 cart.php?a=confproduct&i=0；
缺货的套餐停在产品页，显示 “Out of Stock … orders for it have been suspended”；产品分组页每个套餐旁边写 “N Available”。
每次核实都用新的会话（空购物车），所以购物车里有东西只可能是这一次加进去的。

设置里填了过盾服务（sarperavci/CloudflareBypassForScraping）时：被 Cloudflare 拦住就先请它拿通行 Cookie 再看；
页面靠脚本加载就请它用浏览器打开（/html）再判断。这一步慢（几十秒），放在后台线程里做，不耽误推送。
"""
from __future__ import annotations

import logging
import queue
import re
import threading
import time
from urllib.parse import urljoin, urlparse

from curl_cffi.requests import Session

log = logging.getLogger(__name__)

OUT_RE = re.compile(
    r"out\s+of\s+stock|sold\s*out|currently\s+unavailable|no\s+longer\s+available|is\s+currently\s+out|"
    r"orders\s+for\s+it\s+have\s+been\s+suspended|\b0\s+available\b|stock\s*:\s*0\b|not\s+available\s+for\s+purchase|"
    r"缺货|售罄|库存不足|已售完|暂无库存",
    re.I,
)
EMPTY_CART_RE = re.compile(r"cart\s+is\s+empty|no\s+items\s+in\s+your\s+(?:shopping\s+)?cart|购物车(?:是|为)?空", re.I)
CART_ITEM_RE = re.compile(r"removeItem\(\s*'p'|a=remove&(?:amp;)?r=p|class=\"[^\"]*\bitem-title\b", re.I)
ORDER_PAGE_RE = re.compile(
    r"add\s+to\s+cart|continue\s+to\s+checkout|configure\s+(?:your\s+)?(?:server|product|service|order)|order\s+summary|"
    r"billing\s+(?:cycle|term)|choose\s+billing|review\s+(?:and|&)\s+order|review\s+your\s+order|configure\s+and\s+deploy|"
    r"complete\s+your\s+order|review\s+order|立即购买|加入购物车|确认订单",
    re.I,
)
# 下单系统的“先选套餐”页（Blesta 的 Package Selection 等）：链接没指定具体套餐
PICK_PACKAGE_RE = re.compile(r"package\s+selection|select\s+a\s+package|choose\s+a\s+package", re.I)
# 判断“这一页是 WHMCS 下单系统”：看最终地址，或页面里 WHMCS 模板自己的标记。商家官网只是链接到 cart.php 不算
WHMCS_URL_RE = re.compile(r"cart\.php|rp=/store|/store/|clientarea\.php|index\.php\?rp=", re.I)
WHMCS_PAGE_RE = re.compile(r"templates/orderforms|whmcsBaseUrl|/templates/(?:lagom2?|six|twenty-one)/|WHMCS\.(?:hooks|utils|http)", re.I)
DOMAIN_STEP_RE = re.compile(r"choose\s+a\s+domain|register\s+a\s+new\s+domain|use\s+(?:an\s+)?existing\s+domain", re.I)
BLOCK_RE = re.compile(r"cloudflare|cf-ray|just\s+a\s+moment|attention\s+required|challenge-platform|captcha", re.I)
QTY_RE = re.compile(r"(\d+)\s*Available", re.I)
# 帖子里给的链接不是下单页：工单、测速、帮助文档之类
NOT_ORDER_URL_RE = re.compile(
    r"(?P<ticket>submitticket\.php|contact\.php|/contact\b)|(?P<lg>//lg\.|/lg/|looking-?glass|lookingglass|speedtest)|"
    r"(?P<docs>knowledgebase|announcements|serverstatus|/docs?/|/blog/)|(?P<repo>//(?:www\.)?(?:github|gitlab)\.com/)", re.I)
# 介绍页上的下单类按钮字样（只在没看到下单表单时才用来判断“这是介绍页”）
CTA_RE = re.compile(r"order\s+now|buy\s+now|get\s+started|get\s+it\s+now|deploy\s+now|order\s+today|choose\s+(?:a\s+)?plan|select\s+(?:a\s+)?plan|"
                    r"view\s+plans|sign\s+up|\b(?:order|deploy|buy)\b|立即订购", re.I)
JS_SHELL_RE = re.compile(r"loading\s+your\s+order|loading\s+product\s+configuration|please\s+enable\s+javascript|requires?\s+javascript|enable\s+javascript\s+to", re.I)
LOGIN_RE = re.compile(r"\b(?:log\s*in|sign\s*in)\b|登录", re.I)

VERDICT_TEXT = {"in": "有货", "out": "售罄", "maybe": "疑似有货", "unknown": "未核实"}


def _visible_text(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|noscript|template)[^>]*>.*?</\1>", " ", html)
    html = re.sub(r"(?s)<!--.*?-->", " ", html)
    # 隐藏元素里的“缺货”模板文字不算
    html = re.sub(r'(?is)<([a-z0-9]+)[^>]+(?:display:\s*none|class="[^"]*\b(?:hidden|d-none)\b[^"]*")[^>]*>.*?</\1>', " ", html)
    text = re.sub(r"<[^>]+>", " ", html)
    text = text.replace("&nbsp;", " ").replace("&amp;", "&")
    return re.sub(r"\s+", " ", text)


def _around(text: str, m: re.Match, width: int = 70) -> str:
    s, e = max(0, m.start() - width), min(len(text), m.end() + width)
    return ("…" if s else "") + text[s:e].strip() + ("…" if e < len(text) else "")


def _title(html: str) -> str:
    """配置页上的套餐名（证明加进购物车的就是这个套餐）；找不到就留空，不拿网页标题凑数。"""
    m = re.search(r'(?is)class="[^"]*\b(?:product-title|product-name|package-title)\b[^"]*"[^>]*>\s*(?:<[^>]+>\s*)*([^<]{2,80})', html)
    return re.sub(r"\s+", " ", m.group(1)).strip()[:80] if m else ""


def is_group_url(url: str) -> bool:
    """WHMCS 的产品分组页 / 商店首页（不是具体某个套餐）。"""
    u = url.lower()
    if re.search(r"a=(?:add|confproduct|view)|pid=", u):
        return False
    if "gid=" in u or re.search(r"cart\.php/?(?:\?(?!.*a=).*)?$", u):
        return True
    m = re.search(r"/store/([^/?#&]+)(/[^/?#&]+)?", u)
    return bool(m and not m.group(2))


def whmcs_products(html: str, base: str) -> list[dict]:
    """解析 WHMCS 分组页里的套餐卡片：名称、剩余数量、下单链接。"""
    starts = [m for m in re.finditer(r'id="product(\d+)"', html)] or [m for m in re.finditer(r'class="[^"]*\bpackage\b[^"-]*"', html)]
    out = []
    for i, m in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else m.start() + 6000
        blk = html[m.start(): min(end, m.start() + 6000)]
        name = re.search(r'(?is)id="product\d+-name"[^>]*>(.*?)</', blk) \
            or re.search(r'(?is)class="[^"]*\b(?:product-title|product-name|package-title|package-name)\b[^"]*"[^>]*>(.*?)</', blk) \
            or re.search(r"(?is)<h[2-4][^>]*>(.*?)</h[2-4]>", blk)
        qty = QTY_RE.search(_visible_text(blk))
        link = re.search(r'href="([^"]*(?:a=add[^"]*pid=\d+|/store/[^"/?#]+/[^"/?#]+)[^"]*)"', blk)
        nm = re.sub(r"<[^>]+>|\s+", " ", name.group(1)).strip() if name else ""
        if nm:
            out.append({"name": nm[:80], "qty": int(qty.group(1)) if qty else None,
                        "link": urljoin(base, link.group(1).replace("&amp;", "&")) if link else None,
                        "out_text": bool(re.search(r"out\s+of\s+stock", _visible_text(blk), re.I))})
    return out


def _norm(s: str) -> str:
    return re.sub(r"[^0-9a-z一-鿿]+", "", (s or "").lower())


def match_product(products: list[dict], name: str) -> dict | None:
    """按方案名找分组页里对应的套餐：套餐名包含在方案名里（或反过来），取最长的那个。"""
    n, best = _norm(name), None
    if len(n) < 3:
        return None
    for p in products:
        pn = _norm(p["name"])
        if len(pn) >= 3 and (pn in n or n in pn) and (best is None or len(pn) > len(_norm(best["name"]))):
            best = p
    return best


def classify(url: str, status: int, final: str, html: str, headers: dict | None = None, rendered: bool = False) -> dict:
    """只看一次请求的结果下结论。返回 verdict / method / reason / snippet；WHMCS 分组页返回 verdict="group"，由调用方再找具体套餐。
    rendered=True 表示 html 是浏览器执行完脚本后的页面（过盾服务 /html），不再判成“脚本空壳”。"""
    ev = {"url": url, "final": final, "http": status, "snippet": ""}
    m = NOT_ORDER_URL_RE.search(final or url) or NOT_ORDER_URL_RE.search(url)
    if m:
        kind = ("提交工单 / 联系页" if m.group("ticket") else "测速 / Looking Glass 页面" if m.group("lg")
                else "代码仓库页面" if m.group("repo") else "帮助文档 / 公告页")
        return {**ev, "verdict": "unknown", "method": "not-order",
                "reason": f"这个链接是{kind}，不是下单页；帖子里没给具体套餐的下单链接，没法核验"}
    mitigated = {k.lower(): v for k, v in (headers or {}).items()}.get("cf-mitigated", "")
    if status in (403, 429, 503) and (mitigated or BLOCK_RE.search(html)):
        kind = "Cloudflare 人机验证（托管质询）" if mitigated == "challenge" else "Cloudflare 等人机验证"
        return {**ev, "verdict": "unknown", "method": "blocked", "reason": f"站点开了 {kind}，程序打不开下单页，需要你自己点开看"}
    if status >= 400:
        return {**ev, "verdict": "unknown", "method": "http", "reason": f"下单页打不开（HTTP {status}）"}
    text, fl = _visible_text(html), final.lower()
    shell = (len(text) < 300 and re.search(r"<script", html, re.I)) or JS_SHELL_RE.search(text)
    if shell and not rendered:
        return {**ev, "verdict": "unknown", "method": "js", "snippet": text[:120],
                "reason": "下单页是靠脚本加载的，程序只拿到一个空壳页面，需要你自己点开看"}
    if rendered and len(text) < 120:
        return {**ev, "verdict": "unknown", "method": "js", "snippet": text[:120],
                "reason": "用浏览器打开后页面仍然几乎是空的（可能要登录，或页面本身打不开）"}
    if WHMCS_URL_RE.search(final) or WHMCS_PAGE_RE.search(html):
        if "a=confproduct" in fl:
            return {**ev, "verdict": "in", "method": "whmcs-cart", "snippet": _title(html),
                    "reason": "套餐成功加进了购物车，跳到了配置页（WHMCS 不让缺货的套餐加进购物车）"}
        if "a=view" in fl:
            if EMPTY_CART_RE.search(text):
                return {**ev, "verdict": "out", "method": "whmcs-cart", "snippet": _around(text, EMPTY_CART_RE.search(text)),
                        "reason": "下单链接没能把套餐加进购物车（购物车是空的），多半缺货或已下架"}
            if CART_ITEM_RE.search(html):
                return {**ev, "verdict": "in", "method": "whmcs-cart", "snippet": _title(html),
                        "reason": "套餐成功加进了购物车（跳到购物车页，里面有这一项）"}
        if is_group_url(final):
            return {**ev, "verdict": "group", "method": "whmcs-group", "reason": "下单链接是产品分组页"}
        m = OUT_RE.search(text)
        if m:
            return {**ev, "verdict": "out", "method": "page-text", "snippet": _around(text, m), "reason": "下单页显示缺货，没能加进购物车"}
        order = ORDER_PAGE_RE.search(text)
        if rendered and order:
            return {**ev, "verdict": "maybe", "method": "order-page", "snippet": _around(text, order),
                    "reason": "加载出了套餐配置（一步下单页），没看到缺货提示；这种页面确认不了库存数量"}
        if re.search(r"a=add|pid=|/store/[^/?#&]+/[^/?#&]+", fl):
            # 停在了某一个套餐的下单流程里（比如要先选域名），没被拒绝、也没写缺货
            dm = DOMAIN_STEP_RE.search(text)
            return {**ev, "verdict": "maybe", "method": "whmcs-domain", "snippet": _around(text, dm) if dm else "",
                    "reason": ("进入了选择域名这一步" if dm else "进入了这个套餐的下单流程") + "，没看到缺货提示（这一步之后才会加进购物车）"}
        return {**ev, "verdict": "unknown", "method": "whmcs-other", "reason": "WHMCS 页面，但没看到加进购物车或缺货的明确信号"}
    m, order = OUT_RE.search(text), ORDER_PAGE_RE.search(text)
    specific = bool(re.search(r"pid=|product|plan|order|cart|checkout|config|deploy|step=", final, re.I))
    if m and (specific or not order):
        return {**ev, "verdict": "out", "method": "page-text", "snippet": _around(text, m), "reason": "下单页写着缺货"}
    if m and order:
        return {**ev, "verdict": "unknown", "method": "page-text", "snippet": _around(text, m),
                "reason": "页面里既有缺货字样也有下单按钮（像是多个套餐的列表页），没法确定是哪一个"}
    if order:
        return {**ev, "verdict": "maybe", "method": "order-page", "snippet": _around(text, order),
                "reason": "到了下单 / 配置页，没看到缺货提示；这个面板没法确认库存数量"}
    if re.search(r'type="password"', html, re.I) and LOGIN_RE.search(text):
        return {**ev, "verdict": "unknown", "method": "login", "snippet": _around(text, LOGIN_RE.search(text)),
                "reason": "下单页要先登录商家账号才能看到，没法核验"}
    pick = PICK_PACKAGE_RE.search(text)
    if pick:
        return {**ev, "verdict": "unknown", "method": "not-order", "snippet": _around(text, pick),
                "reason": "链接是下单系统的「先选套餐」页，没指定具体套餐，没法核验"}
    cta = CTA_RE.search(text)
    if cta:
        return {**ev, "verdict": "unknown", "method": "not-order", "snippet": _around(text, cta),
                "reason": "链接像是商家的套餐介绍页（只有「Order」之类的按钮，没有下单表单），不是具体套餐的下单页，没法核验"}
    return {**ev, "verdict": "unknown", "method": "page-text", "reason": "页面上看不出有没有货"}


def _resolve_group(ev: dict, html: str, name: str) -> tuple[dict, str | None]:
    """WHMCS 分组页：找到具体套餐。返回（结论, 还需要再打开的套餐下单链接）。

    原链接本来就指向某一个套餐（a=add / pid= / /store/分组/套餐），却被跳回了分组页：说明没能加进购物车。
    这时按套餐编号在分组页里找它的剩余数量；找不到就判“买不了”（多半售罄或下架）。"""
    prods = whmcs_products(html, ev["final"])
    url = ev.get("url") or ""
    pid = re.search(r"[?&]pid=(\d+)", url)
    if pid or re.search(r"a=add|/store/[^/?#&]+/[^/?#&]+", url):
        p = next((x for x in prods if x["link"] and re.search(rf"[?&]pid={pid.group(1)}(?!\d)", x["link"])), None) if pid else None
        if p and p["qty"] is not None:
            return {**ev, "verdict": "in" if p["qty"] > 0 else "out", "method": "whmcs-qty", "product": p["name"],
                    "snippet": f"{p['name']}：{p['qty']} Available",
                    "reason": f"下单链接被跳回了产品分组页，按套餐编号找到「{p['name']}」，页面显示还剩 {p['qty']} 个"}, None
        return {**ev, "verdict": "out", "method": "whmcs-cart", "product": p["name"] if p else None,
                "reason": "下单链接没能把套餐加进购物车，被跳回了产品分组页" + ("" if p else "，分组里也找不到这个套餐") + "——多半已售罄或下架"}, None
    p = match_product(prods, name)
    if p and p["qty"] is not None:
        verdict = "in" if p["qty"] > 0 else "out"
        return {**ev, "verdict": verdict, "method": "whmcs-qty", "product": p["name"], "snippet": f"{p['name']}：{p['qty']} Available",
                "reason": f"下单链接是产品分组页，按方案名找到「{p['name']}」，页面显示还剩 {p['qty']} 个"}, None
    if p and p["out_text"]:
        return {**ev, "verdict": "out", "method": "whmcs-qty", "product": p["name"], "snippet": f"{p['name']}：Out of Stock",
                "reason": f"下单链接是产品分组页，按方案名找到「{p['name']}」，页面显示缺货"}, None
    if p and p["link"]:
        return {**ev, "product": p["name"]}, p["link"]
    known = [x for x in prods if x["qty"] is not None]
    tail = f"；分组里 {sum(1 for x in known if x['qty'] > 0)} 个显示有货、{sum(1 for x in known if x['qty'] == 0)} 个显示 0 个" if known else ""
    return {**ev, "verdict": "unknown", "method": "whmcs-group",
            "reason": f"下单链接是产品分组页（共 {len(prods)} 个套餐），按方案名对不上具体是哪一个{tail}"}, None


VERDICT_TEXT = {"in": "有货", "out": "售罄", "maybe": "疑似有货", "unknown": "库存未知"}
_LINK_RE = re.compile(r"\]\((https?://[^)\s]+)\)")
_SKIP_HOST_RE = re.compile(r"(?:^|\.)(?:lowendtalk\.com|lowendbox\.com|imgur\.com|i\.ibb\.co|youtube\.com|youtu\.be|twitter\.com|t\.me|discord\.gg)$|^(?:www\.)?x\.com$", re.I)


def _rank(url: str) -> int:
    """越像具体套餐的下单链接越靠前：WHMCS 加购物车 > 其他下单 / 结账页 > 别的链接。"""
    u = url.lower()
    if re.search(r"a=add|pid=\d|/store/[^/?#&]+/[^/?#&]+|confproduct", u):
        return 0
    if re.search(r"cart|order|checkout|billing|/store/|clientarea|buy|deploy", u):
        return 1
    return 2


def order_links(body: str, ai_url: str = "", limit: int = 2) -> list[str]:
    """从帖子正文（Markdown）里挑下单链接：AI 给的放最前，其余按像不像下单链接排序；去掉论坛、图片、测速、工单之类。"""
    seen, out = set(), []
    cands = ([ai_url] if ai_url else []) + sorted(_LINK_RE.findall(body or ""), key=_rank)
    for u in cands:
        u = u.strip().rstrip(".,;")
        host = urlparse(u).hostname or ""
        if not u.startswith("http") or u in seen or _SKIP_HOST_RE.search(host) or NOT_ORDER_URL_RE.search(u):
            continue
        if re.search(r"\.(?:png|jpe?g|gif|webp|svg)(?:$|\?)", u, re.I):
            continue
        if u != ai_url and _rank(u) == 2:
            continue  # 普通链接（官网首页、介绍页）不算下单链接
        seen.add(u)
        out.append(u)
        if len(out) >= limit:
            break
    return out


def qty_of(ev: dict) -> int | None:
    m = re.search(r"(\d+)\s*Available", ev.get("snippet") or "", re.I) or re.search(r"还剩\s*(\d+)\s*个", ev.get("reason") or "")
    return int(m.group(1)) if m else None


class StockChecker:
    """同步版：监控线程和设置窗口都会调用。慢的过盾核实交给后台线程（submit_slow）。"""

    def __init__(self, cfg, on_slow_result=None) -> None:
        self.cfg = cfg
        self.on_slow_result = on_slow_result  # 后台核实完的回调：(key, ev)
        self.domain_last: dict[str, float] = {}
        self.cf: dict[str, tuple[dict, str, float]] = {}  # 站点 → (Cloudflare 通行 Cookie, 拿到它的浏览器 UA, 过期时间)
        self.stats = {"checks": 0, "cf_ok": 0, "cf_fail": 0, "render_ok": 0, "render_fail": 0}
        self.lock = threading.Lock()
        self.slow_q: queue.Queue = queue.Queue()
        self.slow_pending: set[str] = set()
        threading.Thread(target=self._slow_loop, daemon=True, name="stock-slow").start()

    # ---------- 过盾服务
    def bypass_url(self) -> str:
        """外部过盾服务地址优先；没填就用内置的（开着的话）。"""
        ext = str(self.cfg.get("cf_bypass_url") or "").strip().rstrip("/")
        if ext:
            return ext
        b = getattr(self, "builtin", None)
        return b.url if b is not None and self.cfg.get("cf_bypass_builtin", True) else ""

    def _bypass_headers(self) -> dict:
        tok = str(self.cfg.get("cf_bypass_token") or "").strip()
        return {"x-auth-token": tok} if tok else {}

    def test_bypass(self, base: str = "", token: str = "") -> dict:
        """只测连不连得上过盾服务（不让它去过任何网站的验证）。"""
        base = (base or self.bypass_url()).strip().rstrip("/")
        if not base:
            b = getattr(self, "builtin", None)
            return {"ok": False, "error": (b.state if b is not None and b.state else "内置过盾服务没在运行") + "；也没填外部过盾服务地址"}
        try:
            with Session(timeout=8) as s:
                r = s.get(base + "/browsers", headers={"x-auth-token": token} if token else self._bypass_headers())
        except Exception as e:
            return {"ok": False, "error": f"连不上 {base}（{type(e).__name__}）：服务没开，或地址、端口不对"}
        if r.status_code == 401:
            return {"ok": False, "error": "连上了，但口令不对"}
        try:
            d = r.json()
            return {"ok": True, "http": r.status_code, "text": f"运行中，浏览器 {d.get('total')} 个（空闲 {d.get('available')} 个）"}
        except ValueError:
            return {"ok": True, "http": r.status_code, "text": f"连上了（HTTP {r.status_code}），但不像过盾服务"}

    def _cf_cached(self, host: str) -> tuple | None:
        hit = self.cf.get(host)
        return hit if hit and hit[2] > time.monotonic() else None

    def _cf_solve(self, url: str) -> tuple:
        """让过盾服务用真浏览器打开页面、过 Cloudflare 验证，取回 cf_clearance 和对应的 UA。"""
        base = self.bypass_url()
        try:
            with Session(timeout=150) as s:
                r = s.get(f"{base}/cookies", params={"url": url}, headers=self._bypass_headers())
        except Exception as e:
            raise RuntimeError(f"连不上过盾服务 {base}（{type(e).__name__}）") from e
        if r.status_code == 401:
            raise RuntimeError("过盾服务口令不对")
        if r.status_code != 200:
            raise RuntimeError(f"过盾服务返回 HTTP {r.status_code}")
        d = r.json()
        cookies, ua = d.get("cookies") or {}, d.get("user_agent") or ""
        if not cookies.get("cf_clearance") or not ua:
            raise RuntimeError("过盾服务没能通过验证（没拿到 cf_clearance）")
        hit = (cookies, ua, time.monotonic() + 20 * 60)
        self.cf[urlparse(url).hostname or ""] = hit
        return hit

    def _render(self, url: str) -> tuple[str, str]:
        """让过盾服务用浏览器打开页面、执行完脚本，返回（最终地址, 渲染后的 HTML）。"""
        base = self.bypass_url()
        try:
            with Session(timeout=150) as s:
                r = s.get(f"{base}/html", params={"url": url}, headers=self._bypass_headers())
        except Exception as e:
            raise RuntimeError(f"连不上过盾服务 {base}（{type(e).__name__}）") from e
        if r.status_code == 401:
            raise RuntimeError("过盾服务口令不对")
        if r.status_code != 200:
            raise RuntimeError(f"过盾服务返回 HTTP {r.status_code}")
        hd = {k.lower(): v for k, v in dict(r.headers).items()}
        return hd.get("x-cf-bypasser-final-url") or url, r.text

    # ---------- 打开下单页
    def _get(self, url: str, cf: tuple | None = None) -> tuple[int, str, str, dict]:
        dom = urlparse(url).netloc
        with self.lock:
            gap = self.domain_last.get(dom, 0) + 3 - time.monotonic()  # 同一站点间隔 ≥3 秒
            self.domain_last[dom] = time.monotonic() + max(0.0, gap)
        if gap > 0:
            time.sleep(gap)
        self.stats["checks"] += 1
        kw: dict = {"impersonate": "chrome", "timeout": 25}
        if cf:  # 通行 Cookie 和拿到它的浏览器 UA 必须一起用，否则 Cloudflare 不认
            kw["headers"] = {"User-Agent": cf[1]}
        with Session(**kw) as s:  # 每次新会话 = 新 Cookie、空购物车
            for k, v in (cf[0] if cf else {}).items():
                s.cookies.set(k, v, domain=urlparse(url).hostname or "")
            r = s.get(url, allow_redirects=True, max_redirects=6)
            return r.status_code, str(r.url), r.text, dict(r.headers)

    def verify(self, url: str, name: str = "", *, use_bypass: bool = True, _cf_tried: bool = False) -> dict:
        host = urlparse(url).hostname or ""
        cf = self._cf_cached(host) if use_bypass else None
        try:
            status, final, html, headers = self._get(url, cf)
        except Exception as e:
            return {"url": url, "final": "", "http": None, "snippet": "", "verdict": "unknown", "method": "error",
                    "reason": f"下单页打不开（{type(e).__name__}）"}
        ev = classify(url, status, final, html, headers)
        bypass = use_bypass and bool(self.bypass_url())
        if ev["method"] == "blocked" and bypass and not _cf_tried:
            self.cf.pop(host, None)  # 缓存的通行 Cookie 失效了也走这里，重新拿
            try:
                self._cf_solve(url)
            except Exception as e:
                self.stats["cf_fail"] += 1
                return {**ev, "reason": f"{ev['reason']}；过盾服务也没过去：{e}"}
            self.stats["cf_ok"] += 1
            sub = self.verify(url, name, use_bypass=True, _cf_tried=True)
            if sub.get("method") == "blocked":
                # 通行 Cookie 绑定出口 IP：过盾服务在别的机器（比如虚拟机走了代理）时本机用不了，改请它直接用浏览器打开
                try:
                    final2, html2 = self._render(url)
                except Exception as e:
                    self.stats["render_fail"] += 1
                    return {**sub, "reason": f"过盾服务拿到了通行 Cookie，但下单页仍然拦截（多半是过盾服务和本机出口 IP 不同），改用浏览器打开也失败了：{e}"}
                self.stats["render_ok"] += 1
                ev2 = classify(url, 200, final2, html2, rendered=True)
                if ev2["verdict"] == "group":
                    ev2, _ = _resolve_group(ev2, html2, name)
                return {**ev2, "reason": f"本机带通行 Cookie 仍被拦截（出口 IP 不同），由过盾服务用浏览器打开后再看：{ev2['reason']}"}
            return {**sub, "reason": f"先由过盾服务通过了 Cloudflare 验证，再核实：{sub['reason']}"}
        if cf and not _cf_tried and ev["method"] != "blocked":
            ev = {**ev, "reason": f"带着过盾服务拿到的 Cloudflare 通行 Cookie 打开：{ev['reason']}"}
        if ev["method"] == "js" and bypass:
            try:
                final2, html2 = self._render(url)
            except Exception as e:
                self.stats["render_fail"] += 1
                return {**ev, "reason": f"{ev['reason']}；交给过盾服务用浏览器打开也失败了：{e}"}
            self.stats["render_ok"] += 1
            ev2 = classify(url, 200, final2, html2, rendered=True)
            ev, html = {**ev2, "reason": f"页面靠脚本加载，交给过盾服务用浏览器打开后再看：{ev2['reason']}"}, html2
        if ev["verdict"] != "group":
            return ev
        ev, link = _resolve_group(ev, html, name)
        if not link:
            return ev
        sub = self.verify(link, "", use_bypass=use_bypass)
        sub = {**sub, "url": url, "product": ev["product"]}
        if sub["verdict"] == "group":
            sub.update(verdict="unknown", reason="套餐链接又跳回了分组页，没法确认")
        sub["reason"] = f"下单链接是产品分组页，按方案名找到「{ev['product']}」再去加购物车：{sub['reason']}"
        return sub

    def check(self, links: list[str], name: str = "", *, use_bypass: bool = True) -> dict:
        """按顺序核实几个下单链接，拿到明确的有货 / 售罄就停；都不明确就取最好的那个结论。"""
        if not links:
            return {"url": "", "verdict": "unknown", "method": "no-link", "snippet": "", "reason": "帖子里没找到下单链接"}
        best = None
        order = {"in": 0, "out": 0, "maybe": 1, "unknown": 2}
        for u in links:
            ev = self.verify(u, name, use_bypass=use_bypass)
            if ev["verdict"] in ("in", "out"):
                return ev
            if best is None or order.get(ev["verdict"], 3) < order.get(best["verdict"], 3):
                best = ev
        return best

    @staticmethod
    def needs_bypass(ev: dict) -> bool:
        return ev.get("method") in ("blocked", "js")

    # ---------- 后台：要过盾的慢核实
    def submit_slow(self, key: str, links: list[str], name: str = "") -> bool:
        if key in self.slow_pending or not self.bypass_url():
            return False
        self.slow_pending.add(key)
        self.slow_q.put((key, links, name))
        return True

    def _slow_loop(self) -> None:
        while True:
            key, links, name = self.slow_q.get()
            try:
                ev = self.check(links, name, use_bypass=True)
            except Exception as e:
                ev = {"url": links[0] if links else "", "verdict": "unknown", "method": "error", "snippet": "",
                      "reason": f"核实出错：{type(e).__name__}: {e}"}
            finally:
                self.slow_pending.discard(key)
            try:
                if self.on_slow_result:
                    self.on_slow_result(key, ev)
            except Exception:
                log.exception("保存库存核实结果失败")
