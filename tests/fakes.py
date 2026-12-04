"""测试用的假论坛页面、假 AI、假通知。"""
from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone


def ago(hours: float = 0.1) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).replace(microsecond=0).isoformat()


def listing(items: list[dict]) -> str:
    """items: {id, title, author, count, category, last(最后回复时间，可选)}，结构和 LowEndTalk 列表页一致（只留解析要用的部分）。"""
    lis = []
    for it in items:
        lis.append(f"""<li id="Discussion_{it['id']}" class="Item ItemDiscussion{' Announcement' if it.get('announcement') else ''}">
          <div class="Title"><a href="https://lowendtalk.com/discussion/{it['id']}/x">{html.escape(it['title'])}</a></div>
          <span class="MItem MCount CommentCount"><span class="Number" title="{it['count']}">{it['count']}</span></span>
          <span class="MItem DiscussionAuthor"><a href="/profile/{it['author']}">{it['author']}</a></span>
          <span class="MItem Category"><a href="/categories/x">{it.get('category', 'Offers')}</a></span>
          {f'<span class="MItem LastCommentDate"><time datetime="{it["last"]}">x</time></span>' if it.get('last') else ''}</li>""")
    return f"<ul class='DataList Discussions'>{''.join(lis)}</ul>"


def comment(cid: int, author: str, body: str, roles=("Member",), created: str | None = None) -> str:
    cls = " ".join(f"Role_{r}" for r in roles)
    return f"""<li class="Item ItemComment {cls}" id="Comment_{cid}"><div class="Author"><a class="Username" href="/profile/{author}">{author}</a></div>
      <span class="DateCreated"><time datetime="{created or ago()}">x</time></span><div class="Message">{body}</div></li>"""


def page(title: str, comments: list[str], op: tuple[str, str] | None = None) -> str:
    op_html = ""
    if op:
        op_html = f"""<div class="Item ItemDiscussion Role_Member"><a class="Username">{op[0]}</a><span class="DateCreated"><time datetime="{ago()}">x</time></span>
                      <div class="Message">{op[1]}</div></div>"""
    return f"<html><h1>{html.escape(title)}</h1>{op_html}<ul class='Comments'>{''.join(comments)}</ul></html>"


def rss(items: list[dict]) -> str:
    out = []
    for it in items:
        pub = datetime.fromisoformat(it.get("created", ago())).strftime("%a, %d %b %Y %H:%M:%S +0000")
        out.append(f"""<item><title>{html.escape(it['title'])}</title><link>https://lowendtalk.com/discussion/{it['id']}/x</link>
          <guid isPermaLink="false">{it['id']}@/discussions</guid><pubDate>{pub}</pubDate>
          <dc:creator>{it['author']}</dc:creator><category>Offers</category>
          <description><![CDATA[{it['body']}]]></description></item>""")
    return f"""<?xml version="1.0" encoding="utf-8"?><rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/"><channel>{''.join(out)}</channel></rss>"""


class FakeClient:
    def __init__(self) -> None:
        self.pages: dict[str, str] = {}
        self.calls: list[str] = []

    def get(self, path: str) -> str:
        self.calls.append(path)
        if path not in self.pages:
            raise RuntimeError(f"没准备这个页面：{path}")
        v = self.pages[path]
        if isinstance(v, Exception):  # 模拟 404 之类
            raise v
        return v


class FakeAnalyzer:
    """标题 / 正文里有 VPS 和 $ 就算 VPS 优惠，有 Dedicated 就算独服优惠。"""

    def __init__(self) -> None:
        self.seen: list[str] = []
        self.ready = True

    def configured(self) -> bool:
        return self.ready

    def analyze(self, *, title, body, author, source):
        self.seen.append(body)
        text = f"{title} {body}"
        deal = "$" in text
        types = ["独立服务器"] if "Dedicated" in text else (["VPS"] if "VPS" in text else ["其他"])
        return {"is_deal": deal, "types": types if deal else [], "provider": author, "headline": f"{title[:20]}", "price": "$10/年",
                "summary": "1C1G", "reason": "测试"}


class FakeNotifier:
    def __init__(self) -> None:
        self.shown: list[tuple] = []

    def show(self, title, lines, url=None, *, attribution=None) -> bool:
        self.shown.append((title, lines, url, attribution))
        return True


class FakeStock:
    """假的库存核实：按设定返回结论，记下被查过哪些链接、哪些交给了后台。"""

    def __init__(self, verdict: str = "in", method: str = "whmcs-cart") -> None:
        self.verdict, self.method = verdict, method
        self.checked: list = []
        self.slow: list = []
        self.slow_pending: set = set()

    def check(self, links, name="", use_bypass=True):
        self.checked.append((tuple(links), use_bypass))
        return {"url": links[0] if links else "", "verdict": self.verdict, "method": self.method, "snippet": "",
                "reason": f"测试：{self.verdict}"}

    @staticmethod
    def needs_bypass(ev):
        return ev.get("method") in ("blocked", "js")

    def submit_slow(self, key, links, name=""):
        self.slow.append(key)
        return True

    def bypass_url(self):
        return "http://127.0.0.1:18191"
