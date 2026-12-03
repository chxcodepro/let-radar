"""库存核实的回归测试（从旧版移植）：页面样例按 2026 年 12 月在真实 WHMCS 站点上看到的行为整理（只留判断要用的部分）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from letradar.stock import StockChecker, classify, is_group_url, match_product, order_links, qty_of, whmcs_products, _resolve_group  # noqa: E402

WHMCS_HEAD = '<link href="/templates/orderforms/standard_cart/css/all.min.css" rel="stylesheet"><a href="/cart.php">Cart</a>'


def test_whmcs_added_to_cart_is_in_stock():
    """有货的套餐：打开下单链接直接加进购物车，跳到 cart.php?a=confproduct&i=0。"""
    html = WHMCS_HEAD + '<p class="product-title">Size L NVMe VPS</p><button>Continue</button>'
    ev = classify("https://members.example.com/store/vps/size-l", 200, "https://members.example.com/cart.php?a=confproduct&i=0", html)
    assert ev["verdict"] == "in" and ev["method"] == "whmcs-cart", ev
    assert ev["snippet"] == "Size L NVMe VPS"


def test_whmcs_out_of_stock_page():
    """缺货的套餐：停在产品页，显示 Out of Stock … orders for it have been suspended。"""
    html = WHMCS_HEAD + ("<h1>Out of Stock</h1><p>We are currently out of stock on this item so orders for it have been "
                         "suspended until more stock is available. For further information, please contact us.</p>")
    url = "https://bill.example.com/store/premium-kvm/cssd1"
    ev = classify(url, 200, url, html)
    assert ev["verdict"] == "out" and "out of stock" in ev["snippet"].lower(), ev


def test_whmcs_cart_view_with_item_and_empty():
    url = "https://my.example.com/cart.php?a=add&pid=7"
    full = WHMCS_HEAD + "<div class=\"item\"><span class=\"item-title\">Virtual 2</span><a onclick=\"removeItem('p','0')\">Remove</a></div>"
    assert classify(url, 200, "https://my.example.com/cart.php?a=view", full)["verdict"] == "in"
    empty = WHMCS_HEAD + "<p>Your Shopping Cart is Empty</p>"
    ev = classify(url, 200, "https://my.example.com/cart.php?a=view", empty)
    assert ev["verdict"] == "out" and "购物车是空的" in ev["reason"], ev


def test_hidden_out_of_stock_text_ignored():
    """隐藏模板里的 Out of Stock 不算；只有下单按钮的非 WHMCS 页面算“疑似有货”。"""
    html = '<div style="display:none">Out of stock</div><button>Add to cart</button>'
    ev = classify("https://shop.example.com/products/nat-256/checkout", 200, "https://shop.example.com/products/nat-256/checkout", html)
    assert ev["verdict"] == "maybe", ev


def test_cloudflare_and_http_errors_are_unknown():
    ev = classify("https://my.example.com/store/x/y", 403, "https://my.example.com/store/x/y", "<title>Just a moment...</title> cf-ray")
    assert ev["verdict"] == "unknown" and "人机验证" in ev["reason"]
    assert classify("https://a.example/x", 404, "https://a.example/x", "")["verdict"] == "unknown"
    # kuroit：挑战页 26 万字，标记在 2 万字之后；以响应头 cf-mitigated: challenge 为准
    big = "<title>Solid VPS Servers</title>" + "x" * 30000 + '<script src="/cdn-cgi/challenge-platform/h/b/orchestrate/chl_page"></script>'
    ev = classify("https://my.example.com/store/a/b", 403, "https://my.example.com/store/a/b", big, {"Server": "cloudflare", "cf-mitigated": "challenge"})
    assert ev["method"] == "blocked" and "托管质询" in ev["reason"], ev


def test_group_page_matches_product_by_name():
    """下单链接是分组页：按方案名找到对应套餐，看它写的 N Available。"""
    html = WHMCS_HEAD + """
<div class="product clearfix" id="product1"><header><span id="product1-name">Commodore</span><span class="qty">3 Available</span></header>
  <a href="/cart.php?a=add&amp;pid=11" id="product1-order-button">Order Now</a></div>
<div class="product clearfix" id="product2"><header><span id="product2-name">Amiga</span><span class="qty">0 Available</span></header>
  <a href="/cart.php?a=add&amp;pid=12" id="product2-order-button">Order Now</a></div>"""
    final = "https://clients.example.com/index.php?rp=/store/kvm-vps-nvme"
    assert is_group_url(final) and not is_group_url("https://x.example/store/vps/size-l")
    ev = classify(final, 200, final, html)
    assert ev["verdict"] == "group"
    prods = whmcs_products(html, final)
    assert [(p["name"], p["qty"]) for p in prods] == [("Commodore", 3), ("Amiga", 0)]
    assert prods[0]["link"] == "https://clients.example.com/cart.php?a=add&pid=11"
    assert match_product(prods, "Commodore - KVM NVMe VPS")["name"] == "Commodore"
    res, link = _resolve_group(ev, html, "Amiga KVM NVMe VPS")
    assert res["verdict"] == "out" and link is None and "0 个" in res["reason"]
    res, _ = _resolve_group(ev, html, "")
    assert res["verdict"] == "unknown" and "1 个显示有货、1 个显示 0 个" in res["reason"], res


def test_script_rendered_page_is_unknown():
    """RAVNIX 这类单页应用：HTML 只有几 KB 的空壳，内容靠脚本加载。"""
    html = '<html><head><title>RAVNIX</title><script src="/app.js"></script></head><body><div id="root"></div></body></html>'
    ev = classify("https://x.example/abc", 200, "https://hub.example/catalog/l/123", html)
    assert ev["verdict"] == "unknown" and ev["method"] == "js", ev


def test_links_that_are_not_order_pages():
    """帖子里的链接是工单页、测速页或商家介绍页：明说“不是下单页”，不笼统写“看不出来”。"""
    ev = classify("https://my.servitro.com/submitticket.php", 200, "https://my.servitro.com/submitticket.php", WHMCS_HEAD + "Submit Ticket")
    assert ev["method"] == "not-order" and "工单" in ev["reason"], ev
    ev = classify("https://lg.ionswitch.com", 200, "https://lg.ionswitch.com/", "<script></script>Looking Glass")
    assert ev["method"] == "not-order" and "测速" in ev["reason"], ev
    # Dewlance 官网：页面只是链接到 WHMCS 的 cart.php，本身不是 WHMCS 页面
    landing = ("<h1>Shared Hosting – 5 Year</h1>" + "<p>Fast NVMe hosting with free SSL and daily backups.</p>" * 8
               + '<a href="https://www.example.com/client/cart.php?a=add&pid=466">Order Now</a>')
    ev = classify("https://www.example.com/5year-shared-hosting#plans", 200, "https://www.example.com/5year-shared-hosting#plans", landing)
    assert ev["method"] == "not-order" and "介绍页" in ev["reason"], ev


def test_more_panels_and_link_kinds():
    """Blesta 配置步骤、Blesta 先选套餐页、GitHub 链接、WHMCS 停在某个套餐的下单流程里。"""
    blesta = ("<h1>Black Friday Bundle: Premium Hosting</h1><p>Menu Home Order Order History Support Tickets</p>"
              + "<p>Step 2 Configuration Step 3 Review Order Step 4 Checkout</p>" * 3)
    ev = classify("https://my.example.net/order/main/index/bf-bundle", 200, "https://my.example.net/order/config/preconfig/bf-bundle", blesta)
    assert ev["verdict"] == "maybe", ev
    pick = "<h1>KVM NAT VPS</h1><p>Package Selection Please select a package group below to continue.</p>" + "<p>NAT IPv4 VPS Canada (KVM)</p>" * 6
    ev = classify("https://hosting.example.me/order/main/index/kvm-nat", 200, "https://hosting.example.me/order/main/index/kvm-nat", pick)
    assert ev["method"] == "not-order" and "先选套餐" in ev["reason"], ev
    ev = classify("https://github.com/example/openclaw-setup", 200, "https://github.com/example/openclaw-setup", "<p>README</p>")
    assert ev["method"] == "not-order" and "代码仓库" in ev["reason"], ev
    # hostnamaste：a=add 被跳到 /store/分组/套餐（共享主机要先选域名），没写缺货
    page = WHMCS_HEAD + "<h1>5 Year Linux Shared Hosting</h1>" + "<p>Register a New Domain | Transfer your domain</p>" * 3
    ev = classify("https://www.example.com/clients/cart.php?a=add&pid=547", 200,
                  "https://www.example.com/clients/store/christmas-deals-2025/5year-linux-shared-hosting", page)
    assert ev["verdict"] == "maybe" and ev["method"] == "whmcs-domain", ev


def test_js_shell_and_rendered_pages():
    """IonSwitch 的一步下单页：HTML 只写着“正在加载订单”，渲染后才出现配置项。"""
    shell = WHMCS_HEAD + ("<p>You're almost there! We're loading your order. Please be patient we're loading product configuration.</p>"
                          + "<footer>Copyright IonSwitch. All Rights Reserved.</footer>" * 6)
    url = "https://clients.example.com/index.php?rp=/store/vps&a=add&pid=104&billingcycle=annually"
    assert classify(url, 200, url, shell)["method"] == "js"
    rendered = WHMCS_HEAD + "<h2>Configure</h2><label>Billing Cycle</label><select><option>Annually $35</option></select>" + "<p>VPS 2GB</p>" * 30
    ev = classify(url, 200, url, rendered, rendered=True)
    assert ev["verdict"] == "maybe" and "一步下单页" in ev["reason"], ev
    # RAVNIX：渲染后是自家的“配置并下单”页（页面脚本里提到 whmcs，但不是 WHMCS 页面）
    ravnix = ('<script>var api="/whmcs/api"</script><h1>Your reserved plan</h1><p>Configure and deploy. LBFMT26-2G 1 vCPU 2 GB 16 GB SSD</p>'
              + "<p>Billing term Annual USD 16.00</p><button>Continue</button><p>Review and order</p>" * 3)
    ev = classify("https://lbfmt26.example.io/4ufsy3r93a", 200, "https://hub.example.io/catalog/l/2310", ravnix, rendered=True)
    assert ev["verdict"] == "maybe" and ev["method"] == "order-page", ev
    ev = classify("https://x.example/new-service", 200, "https://x.example/en/dashboard/new-service",
                  "<h1>Sterile Networks</h1>" + "<p>Welcome back, please sign in to continue.</p>" * 5 + '<input type="password">', rendered=True)
    assert ev["method"] == "login", ev


def test_add_link_redirected_to_group_page():
    """SmartHost：cart.php?a=add&pid=633 被跳回分组页 → 没能加进购物车；分组页里能按编号找到时看它的剩余数量。"""
    group_final = "https://www.example.net/index.php?rp=/store/virtual-private-servers-vps"
    html = WHMCS_HEAD + """
<div class="product clearfix" id="product1"><span id="product1-name">VPS KVM Linux</span><span class="qty">0 Available</span>
  <a href="/cart.php?a=add&amp;pid=630">Order Now</a></div>"""
    ev = classify("https://www.example.net/cart.php?a=add&pid=633", 200, group_final, html)
    assert ev["verdict"] == "group"
    res, link = _resolve_group(ev, html, "")
    assert res["verdict"] == "out" and "找不到这个套餐" in res["reason"] and link is None, res
    ev = classify("https://www.example.net/cart.php?a=add&pid=630", 200, group_final, html)
    res, _ = _resolve_group(ev, html, "")
    assert res["verdict"] == "out" and res["method"] == "whmcs-qty" and "0 个" in res["reason"], res


def test_listing_page_with_mixed_signals_is_unknown():
    html = "<div>Plan A <b>Sold out</b></div><div>Plan B <button>Add to cart</button></div>"
    ev = classify("https://example.com/vps", 200, "https://example.com/vps", html)
    assert ev["verdict"] == "unknown", ev



def _checker(bypass=""):
    return StockChecker({"cf_bypass_url": bypass, "cf_bypass_token": ""})


def test_cf_bypass_retry_flow():
    """被 Cloudflare 托管质询拦住：配了过盾服务就先拿通行 Cookie 再核实一次；没配或失败就如实说明；不让用过盾时直接返回。"""
    url = "https://my.example.com/store/dedicated/in-jal-1"
    blocked = (403, url, "<title>Just a moment...</title>", {"cf-mitigated": "challenge"})
    passed = (200, "https://my.example.com/cart.php?a=confproduct&i=0", WHMCS_HEAD + '<p class="product-title">IN-JAL-1</p>', {})

    def make(bypass, solve_ok=True, still_blocked=False):
        c = _checker(bypass)
        calls = []

        def fake_get(u, cf=None):
            calls.append(cf)
            return blocked if (cf is None or still_blocked) else passed

        def fake_solve(u):
            if not solve_ok:
                raise RuntimeError("连不上过盾服务 http://127.0.0.1:18191（ConnectionError）")
            hit = ({"cf_clearance": "abc"}, "Mozilla/5.0 Chrome/145", 9e18)
            c.cf["my.example.com"] = hit
            return hit
        c._get, c._cf_solve = fake_get, fake_solve
        return c, calls

    c, _ = make("")
    assert c.verify(url)["method"] == "blocked"
    c, _ = make("http://127.0.0.1:18191")
    assert c.verify(url, use_bypass=False)["method"] == "blocked" and c.stats["cf_ok"] == 0
    ev = c.verify(url)
    assert ev["verdict"] == "in" and "过盾服务" in ev["reason"] and c.stats["cf_ok"] == 1, ev
    ev = c.verify(url)  # 第二次直接用缓存的通行 Cookie
    assert ev["verdict"] == "in" and "通行 Cookie" in ev["reason"] and c.stats["cf_ok"] == 1, ev
    c, _ = make("http://127.0.0.1:18191", solve_ok=False)
    ev = c.verify(url)
    assert ev["verdict"] == "unknown" and "连不上过盾服务" in ev["reason"] and c.stats["cf_fail"] == 1, ev
    c, _ = make("http://127.0.0.1:18191", still_blocked=True)
    c._render = lambda u: (_ for _ in ()).throw(RuntimeError("连不上"))
    assert "仍然拦截" in c.verify(url)["reason"]
    # 出口 IP 不同：带 Cookie 仍被拦 → 改请过盾服务用浏览器打开，按渲染后的页面判断
    c, _ = make("http://127.0.0.1:18191", still_blocked=True)
    c._render = lambda u: ("https://my.example.com/cart.php?a=confproduct&i=0", WHMCS_HEAD + '<p class="product-title">IN-JAL-1</p>' + "<p>Configure</p>" * 40)
    ev = c.verify(url)
    assert ev["verdict"] == "in" and "出口 IP 不同" in ev["reason"] and c.stats["render_ok"] == 1, ev


def test_render_flow_uses_bypass_html():
    url = "https://hub.example.com/catalog/l/abc"
    for bypass, want in (("", "js"), ("http://127.0.0.1:18191", "order-page")):
        c = _checker(bypass)
        c._get = lambda u, cf=None: (200, url, '<html><script src="/app.js"></script><div id="root"></div></html>', {})
        c._render = lambda u: (url, "<h1>NAT VPS 256</h1>" + "<p>1 vCPU, 256 MB RAM, 5 GB NVMe</p>" * 6 + "<button>Add to cart</button>")
        ev = c.verify(url)
        assert ev["method"] == want, ev


def test_order_links_and_qty():
    body = ("Deal! [Order KVM-2G](https://bill.x.net/cart.php?a=add&pid=42) | [Website](https://x.net) | "
            "[LG](https://lg.x.net) | ![](https://i.imgur.com/a.png) [Discuss](https://lowendtalk.com/discussion/1) "
            "[Store](https://bill.x.net/store/kvm/kvm-4g)")
    assert order_links(body) == ["https://bill.x.net/cart.php?a=add&pid=42", "https://bill.x.net/store/kvm/kvm-4g"]
    assert order_links(body, "https://bill.x.net/store/kvm/kvm-4g")[0] == "https://bill.x.net/store/kvm/kvm-4g"
    assert order_links("no links here") == []
    assert qty_of({"snippet": "Amiga：3 Available"}) == 3 and qty_of({"reason": "页面显示还剩 0 个"}) == 0


def test_check_stops_at_first_clear_answer():
    c = _checker()
    seen = []

    def fake_verify(u, name="", use_bypass=True):
        seen.append(u)
        return {"url": u, "verdict": {"a": "unknown", "b": "out", "c": "in"}[u[-1]], "method": "x", "reason": u}
    c.verify = fake_verify
    assert c.check(["https://x/a", "https://x/b", "https://x/c"])["verdict"] == "out" and seen == ["https://x/a", "https://x/b"]
    assert c.check([])["method"] == "no-link"
