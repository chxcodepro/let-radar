"""解析 LowEndTalk（Vanilla Forums）的列表页、帖子页、增量评论片段和 RSS（沿用旧版的解析）。"""
from __future__ import annotations

import html as htmlmod
import math
import re
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup, NavigableString, Tag

BASE = "https://lowendtalk.com"
PER_PAGE = 30

# 角色里含这些字样的视为商家
PROVIDER_ROLE_HINTS = ("provider", "hostrep", "host")


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "lxml")


def _int(s: str | None) -> int:
    if not s:
        return 0
    s = s.replace(",", "").strip()
    m = re.match(r"([\d.]+)\s*([KkMm]?)", s)
    if not m:
        return 0
    n = float(m.group(1))
    n *= {"k": 1e3, "m": 1e6}.get(m.group(2).lower(), 1)
    return int(n)


def thread_id_from(s: str) -> int | None:
    """从 URL 或纯数字里取帖子 ID。"""
    s = s.strip()
    if s.isdigit():
        return int(s)
    m = re.search(r"/discussion/(\d+)", s)
    return int(m.group(1)) if m else None


def roles_from_classes(classes: list[str]) -> list[str]:
    return [c[5:] for c in classes if c.startswith("Role_")]


def is_provider_roles(roles: list[str]) -> bool:
    return any(h in r.lower() for r in roles for h in PROVIDER_ROLE_HINTS)


# ---------------------------------------------------------------- HTML → Markdown
def html_to_md(node: Tag | BeautifulSoup, *, for_extract: bool = False) -> str:
    """把帖子正文转换成简化 Markdown（前端安全渲染 + 方便 AI 翻译保留链接）。

    for_extract=True 时：去掉引用块（别人的内容）。删除线内容保留为 ~~x~~，由提取器判断。
    """
    out: list[str] = []

    def walk(el, ctx: dict) -> None:
        if isinstance(el, NavigableString):
            t = str(el)
            if el.__class__.__name__ in ("Comment", "Doctype", "Declaration", "ProcessingInstruction"):
                return
            t = re.sub(r"[ \t\r\n]+", " ", t)
            out.append(t)
            return
        if not isinstance(el, Tag):
            return
        name = el.name.lower()
        cls = el.get("class") or []
        if name in ("script", "style", "noscript"):
            return
        if name == "blockquote" or "UserQuote" in cls:
            if for_extract:
                return
            inner = html_to_md(el, for_extract=False).strip()
            if inner:
                out.append("\n" + "\n".join("> " + ln for ln in inner.splitlines()) + "\n")
            return
        if name == "br":
            out.append("\n")
            return
        if name == "img":
            if "emoji" in cls:
                out.append(el.get("alt") or "")
                return
            src = el.get("src") or ""
            if src.startswith("//"):
                src = "https:" + src
            if src:
                out.append(f" [图片]({src}) ")
            return
        if name == "a":
            href = el.get("href") or ""
            if href.startswith("/"):
                href = urljoin(BASE, href)
            text = re.sub(r"\s+", " ", el.get_text(" ", strip=True))
            if not text and el.find("img"):
                text = "图片"
            text = text or href
            if el.find(["del", "s", "strike"]) and el.find(["del", "s", "strike"]).get_text(strip=True) == text:
                text = f"~~{text}~~"
            if href.startswith("http"):
                text = text.replace("[", "(").replace("]", ")")
                out.append(f"[{text}]({href})")
            else:
                out.append(text)
            return
        if name in ("h1", "h2", "h3", "h4", "h5", "h6"):
            inner = _inline(el, for_extract)
            out.append(f"\n\n## {inner}\n\n")
            return
        if name in ("strong", "b"):
            inner = _inline(el, for_extract)
            out.append(f"**{inner}**" if inner.strip() else inner)
            return
        if name in ("em", "i"):
            out.append(_inline(el, for_extract))
            return
        if name in ("del", "s", "strike"):
            inner = _inline(el, for_extract)
            out.append(f"~~{inner}~~" if inner.strip() else inner)
            return
        if name in ("code",) and el.parent and el.parent.name != "pre":
            out.append(f"`{el.get_text()}`")
            return
        if name == "pre":
            out.append("\n```\n" + el.get_text() + "\n```\n")
            return
        if name in ("ul", "ol"):
            out.append("\n")
            for i, li in enumerate(el.find_all("li", recursive=False), 1):
                inner = html_to_md(li, for_extract=for_extract).strip().replace("\n", " ")
                bullet = f"{i}." if name == "ol" else "-"
                out.append(f"{bullet} {inner}\n")
            out.append("\n")
            return
        if name == "tr":
            cells = [html_to_md(td, for_extract=for_extract).strip().replace("\n", " ") for td in el.find_all(["td", "th"], recursive=False)]
            out.append("| " + " | ".join(cells) + " |\n")
            return
        if name == "hr":
            out.append("\n---\n")
            return
        if name == "span" and "VideoWrap" in cls:
            a = el.find("a")
            if a and a.get("href"):
                out.append(f"[视频]({a['href']})")
            return
        block = name in ("p", "div", "table", "tbody", "thead", "section", "li", "figure", "center")
        if block:
            out.append("\n")
        for c in el.children:
            walk(c, ctx)
        if block:
            out.append("\n")

    for c in (node.children if isinstance(node, Tag) else [node]):
        walk(c, {})
    text = "".join(out)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _inline(el: Tag, for_extract: bool) -> str:
    return html_to_md(el, for_extract=for_extract).replace("\n", " ").strip()


def md_from_html_string(html: str, *, for_extract: bool = False) -> str:
    s = _soup(f"<div id='x'>{html}</div>")
    return html_to_md(s.find(id="x"), for_extract=for_extract)


# ---------------------------------------------------------------- 列表页
def parse_listing(html: str) -> list[dict]:
    s = _soup(html)
    out = []
    for li in s.select("li.ItemDiscussion[id^=Discussion_]"):
        did = int(li["id"].split("_")[1])
        a = li.select_one(".Title a")
        if not a:
            continue
        cc = li.select_one(".CommentCount .Number")
        vc = li.select_one(".ViewCount .Number")
        lt = li.select_one(".LastCommentDate time")
        cat = li.select_one(".MItem.Category a")
        author = li.select_one(".DiscussionAuthor a")
        out.append({
            "id": did,
            "title": a.get_text(strip=True),
            "url": a.get("href"),
            "author": author.get_text(strip=True) if author else None,
            "comment_count": _int(cc.get("title") if cc and cc.get("title") else (cc.get_text() if cc else "0")),
            "views": _int(vc.get("title") if vc and vc.get("title") else (vc.get_text() if vc else "0")),
            "last_comment_at": lt.get("datetime") if lt else None,
            "category": cat.get_text(strip=True) if cat else None,
            "announcement": "Announcement" in (li.get("class") or []),
        })
    return out


# ---------------------------------------------------------------- 评论
def _parse_comment_li(li: Tag) -> dict | None:
    if not li.get("id", "").startswith("Comment_"):
        return None
    cid = int(li["id"].split("_")[1])
    roles = roles_from_classes(li.get("class") or [])
    user = li.select_one(".Author a.Username") or li.select_one("a.Username")
    t = li.select_one(".DateCreated time") or li.select_one("time")
    msg = li.select_one(".Message")
    if msg is None:
        return None
    return {
        "comment_id": cid,
        "author": user.get_text(strip=True) if user else "?",
        "roles": roles,
        "is_provider": is_provider_roles(roles),
        "created_at": t.get("datetime") if t else None,
        "body_md": html_to_md(msg),
        "extract_md": html_to_md(msg, for_extract=True),
    }


def parse_comments(html: str) -> list[dict]:
    if not html.strip():
        return []
    s = _soup(html)
    out = []
    for li in s.select("li.ItemComment"):
        c = _parse_comment_li(li)
        if c:
            out.append(c)
    return out


# ---------------------------------------------------------------- 帖子页
def parse_discussion_page(html: str) -> dict:
    """返回 {title, category, op(可能为 None，只有第一页有), comments, max_page}"""
    s = _soup(html)
    title_el = s.select_one("#Item_0 h1, .PageTitle h1, h1")
    title = title_el.get_text(strip=True) if title_el else None
    cat = None
    for a in s.select(".Breadcrumbs a"):
        if "/categories/" in (a.get("href") or ""):
            cat = a.get_text(strip=True)
    op = None
    d = s.select_one("div.ItemDiscussion, .Item.ItemDiscussion")
    if d is not None:
        roles = roles_from_classes(d.get("class") or [])
        user = d.select_one(".Author a.Username") or d.select_one("a.Username")
        t = d.select_one(".DateCreated time") or d.select_one("time")
        msg = d.select_one(".Message")
        if msg is not None:
            op = {
                "author": user.get_text(strip=True) if user else "?",
                "roles": roles,
                "is_provider": is_provider_roles(roles),
                "created_at": t.get("datetime") if t else None,
                "body_md": html_to_md(msg),
                "extract_md": html_to_md(msg, for_extract=True),
            }
    pages = [int(x) for x in re.findall(r"/discussion/\d+/[^\"'#?]*/p(\d+)[\"'#?]", html)]
    max_page = max(pages) if pages else 1
    return {"title": title, "category": cat, "op": op, "comments": parse_comments_from_soup(s), "max_page": max_page}


def parse_comments_from_soup(s: BeautifulSoup) -> list[dict]:
    out = []
    for li in s.select("ul.Comments li.ItemComment, li.ItemComment"):
        c = _parse_comment_li(li)
        if c:
            out.append(c)
    # 去重（选择器可能重复命中）
    seen, uniq = set(), []
    for c in out:
        if c["comment_id"] not in seen:
            seen.add(c["comment_id"])
            uniq.append(c)
    return uniq


def last_page_for(count: int) -> int:
    return max(1, math.ceil(count / PER_PAGE))


# ---------------------------------------------------------------- RSS
def parse_rss(xml: str) -> list[dict]:
    s = BeautifulSoup(xml, "xml")
    out = []
    for it in s.find_all("item"):
        guid = it.find("guid").get_text() if it.find("guid") else ""
        m = re.match(r"(\d+)@", guid)
        link = it.find("link").get_text(strip=True) if it.find("link") else ""
        did = int(m.group(1)) if m else thread_id_from(link)
        if not did:
            continue
        pub = it.find("pubDate").get_text(strip=True) if it.find("pubDate") else None
        try:
            created = parsedate_to_datetime(pub).isoformat() if pub else None
        except (TypeError, ValueError):
            created = None
        desc = it.find("description")
        body_html = desc.get_text() if desc else ""
        creator = it.find("dc:creator") or it.find("creator")
        cat = it.find("category")
        out.append({
            "id": did,
            "title": htmlmod.unescape(it.find("title").get_text(strip=True)) if it.find("title") else "",
            "url": link,
            "author": creator.get_text(strip=True) if creator else None,
            "category": cat.get_text(strip=True) if cat else None,
            "created_at": created,
            "body_md": md_from_html_string(body_html),
            "extract_md": md_from_html_string(body_html, for_extract=True),
        })
    return out
