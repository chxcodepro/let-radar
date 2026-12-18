"""把帖子交给 AI（OpenAI 兼容接口）判断是不是 VPS 优惠。"""
from __future__ import annotations

import json
import logging
import re
import time
from urllib.parse import urlsplit

from curl_cffi import requests

from .config import TYPES, Config

log = logging.getLogger(__name__)

PROMPT = f"""你在帮用户盯 LowEndTalk 论坛上的服务器优惠。下面是一条帖子或回复，判断它是不是商家在发布现在能买的优惠方案。

只输出一个 JSON 对象，不要输出别的文字。字段：
- is_deal：布尔值。商家（或代发闪购的管理员）给出了具体价格、折扣或优惠码、用户现在能下单的方案才算 true；
  求购、提问、闲聊、评测、抽奖、只说「补货了」却没写价格、已经结束的活动都算 false。
- types：数组，这条里方案的类型，只能从 {"、".join(TYPES)} 里选，可以多个。
  按方案本身判断，不要看商家名（比如 DewlanceVPS 卖的共享主机是「虚拟主机」）；KVM / OpenVZ / LXC 云主机都算 VPS；
  大硬盘的备份 / 存储机是「存储 VPS」；共享 IPv4、只给端口转发的是「NAT VPS」；cPanel / DirectAdmin 空间、reseller hosting 是「虚拟主机」。
- provider：商家名。
- headline：一句话中文标题，不超过 30 个字，写最划算的那个方案，比如「2核4G VPS 年付 $20，洛杉矶」。
- price：最低价，比如「$10/年」「€3/月」，没有就空字符串。
- price_year_usd：这个最低价折算成每年多少美元，只写数字（月付×12，多年付按年平摊，欧元、英镑、人民币按大致汇率换算）；算不出就 null。
- order_url：最划算那个方案的下单链接，从正文里原样照抄（通常是 cart.php?a=add&pid=… 或 /store/… 这类）；没有就空字符串。
- plan：这个方案在帖子里的原名（英文原样，比如 KVM-2G），没有就空字符串。
- coupon：优惠码，原样照抄（比如 FLASH15）；有好几个就挑最划算方案的那个；没有就空字符串。
- summary：两三行中文要点：主要配置和价格、机房、优惠码、限量或截止时间。
- reason：一句话说明为什么判断是或不是优惠。"""


class AIError(Exception):
    def __init__(self, msg: str, fatal: bool = False) -> None:
        super().__init__(msg)
        self.fatal = fatal  # Key 不对、地址不对这类：别的帖子也会失败，先停下等用户改设置


class AIQuotaError(AIError):
    """余额或账户额度不足，等待恢复，不消耗单条帖子的重试次数。"""


def is_quota_error(status: int, text: str) -> bool:
    # 429 也可能只是请求过快。只认明确的账户额度、余额错误。
    return status == 402 or bool(re.search(
        r"\b(?:insufficient_quota|quota_exceeded|insufficient_balance|billing_hard_limit_reached)\b"
        r"|exceeded your current quota|insufficient (?:account )?balance|credit balance is too low"
        r"|余额不足|账户额度不足|可用额度不足|额度已用尽", text, re.I))


def parse_json(text: str) -> dict:
    """模型有时会包一层 ```json、或先输出思考过程：取第一个 { 到最后一个 }。"""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    try:
        v = json.loads(text)
        if isinstance(v, dict):
            return v
    except ValueError:
        pass
    a, b = text.find("{"), text.rfind("}")
    if a >= 0 and b > a:
        try:
            v = json.loads(text[a:b + 1])
            if isinstance(v, dict):
                return v
        except ValueError:
            pass
    raise AIError(f"AI 没按要求返回 JSON：{' '.join(text.split())[:100] or '（内容为空）'}")


def normalize(v: dict) -> dict:
    is_deal = v.get("is_deal")
    if isinstance(is_deal, str):
        is_deal = is_deal.strip().lower() in ("true", "yes", "1", "是")
    types = v.get("types") or []
    if isinstance(types, str):
        types = [types]
    types = [t for t in (str(x).strip() for x in types) if t in TYPES] or (["其他"] if is_deal else [])
    s = lambda k, n: str(v.get(k) or "").strip()[:n]  # noqa: E731
    return {"is_deal": bool(is_deal), "types": types, "provider": s("provider", 60), "headline": s("headline", 80),
            "price": s("price", 40), "coupon": s("coupon", 40), "summary": s("summary", 400), "reason": s("reason", 200),
            "price_year_usd": _num(v.get("price_year_usd")), "order_url": _url(v.get("order_url")), "plan": s("plan", 80)}


def _url(x) -> str:
    u = str(x or "").strip()
    return u[:500] if u.startswith(("http://", "https://")) else ""


def _num(x) -> float | None:
    try:
        f = float(str(x).replace(",", "").replace("$", "").strip())
    except (TypeError, ValueError):
        return None
    return round(f, 2) if 0 < f < 1_000_000 else None


# 大致汇率（换算成美元，只用来做价格筛选和排序，不求精确）。2026年12月查的：
# EUR/USD ≈ 1.12–1.16，GBP/USD ≈ 1.34（XE、Yahoo Finance），USD/CNY ≈ 6.8–6.9（Yahoo Finance）
USD_RATE = {"$": 1.0, "us$": 1.0, "usd": 1.0, "€": 1.14, "eur": 1.14, "£": 1.34, "gbp": 1.34,
            "¥": 0.145, "￥": 0.145, "元": 0.145, "rmb": 0.145, "cny": 0.145}
_PERIOD = [  # (正则, 一年里有几个这样的周期)；半年要排在年前面
    (r"半年(?:付)?|semi-?annual(?:ly)?|/\s*6\s*(?:个)?月", 2.0),
    (r"(?:/|每|per\s*)?\s*(?:年|yr|year|annual(?:ly)?|annum)|年付", 1.0),
    (r"(?:/|每|per\s*)?\s*(?:月|mo|month(?:ly)?)|月付", 12.0),
    (r"(?:/|每|per\s*)?\s*(?:季度?|quarter(?:ly)?|qtr)|季付", 4.0),
]


def price_per_year(price: str) -> float | None:
    """把 AI 给的价格（如「$10/年」「€3/月」「$5/5年」「¥99/年」）折算成每年多少美元；看不懂就 None。"""
    t = (price or "").strip().lower()
    if not t:
        return None
    m = re.search(r"(us\$|\$|€|£|¥|￥|usd|eur|gbp|rmb|cny)?\s*(\d+(?:[.,]\d+)?)\s*(usd|eur|gbp|rmb|cny|元)?", t)
    if not m:
        return None
    cur = m.group(1) or m.group(3)
    if not cur or cur not in USD_RATE:
        return None
    amount = float(m.group(2).replace(",", ".")) * USD_RATE[cur]
    rest = t[m.end():]
    multi = re.search(r"/\s*(\d+)\s*(?:年|yr|years?)", rest) or re.search(r"(\d+)\s*年付", rest)
    if multi:  # 多年付：按年平摊
        return round(amount / max(1, int(multi.group(1))), 2)
    for pat, per_year in _PERIOD:
        if re.search(pat, rest):
            return round(amount * per_year, 2)
    return None


def should_push(verdict: dict, push_types: list[str]) -> bool:
    return bool(verdict.get("is_deal")) and any(t in push_types for t in verdict.get("types") or [])


# ================================================================ OpenAI 兼容接口
def api_base(url: str) -> str:
    """把用户填的地址整理成接口根（…/v1 这一级），后面再接 /chat/completions、/models：
    - 只填了域名（https://api.deepseek.com）：自动补 /v1
    - 已经带路径（/v1、/api/paas/v4、/compatible-mode/v1、/v1beta/openai）：原样用
    - 填成了完整的 …/chat/completions 或 …/models：去掉末尾
    - 末尾加 #：完全原样用，不补 /v1（给少数把接口放在根路径的服务）"""
    u = (url or "").strip()
    if not u:
        return ""
    if "://" not in u:
        u = "https://" + u
    if u.endswith("#"):
        return u[:-1].rstrip("/")
    u = u.rstrip("/")
    for tail in ("/chat/completions", "/completions", "/models"):
        if u.endswith(tail):
            u = u[: -len(tail)].rstrip("/")
            break
    p = urlsplit(u)
    if p.netloc and p.path in ("", "/"):
        u += "/v1"
    return u


def _headers(key: str) -> dict:
    key = (key or "").strip()
    return {"Authorization": f"Bearer {key}"} if key else {}


def _check(r, url: str) -> None:
    """HTTP 出错 → AIError（中文说明）。fatal=True 表示设置有问题，别的请求也会失败。"""
    if r.status_code >= 400 and is_quota_error(r.status_code, r.text):
        raise AIQuotaError(f"AI 额度不足（HTTP {r.status_code}），请补充额度或更换接口")
    if r.status_code in (401, 403):
        raise AIError(f"AI 接口拒绝了（HTTP {r.status_code}），检查 API Key：{r.text[:150]}", fatal=True)
    if r.status_code == 404:
        raise AIError(f"AI 接口地址或模型名不对（HTTP 404，请求的是 {url}）：{r.text[:150]}", fatal=True)
    if r.status_code >= 400:
        raise AIError(f"AI 接口出错（HTTP {r.status_code}）：{r.text[:200]}", fatal=r.status_code == 400)


def chat(base: str, key: str, req: dict, timeout: float = 120):
    """POST …/chat/completions。接口报 400 说哪个参数不支持，就去掉或换成它要的再试。"""
    url = api_base(base) + "/chat/completions"
    req = dict(req)
    for _ in range(4):
        try:
            r = requests.post(url, json=req, timeout=timeout, headers=_headers(key))
        except Exception as e:
            raise AIError(f"连不上 AI 接口（{url}）：{type(e).__name__}: {e}") from e
        if r.status_code != 400:
            break
        t = r.text
        if "response_format" in req and "response_format" in t:  # 有的模型不支持 JSON 模式
            req.pop("response_format")
        elif "max_tokens" in req and "max_completion_tokens" in t:  # OpenAI 推理模型只认 max_completion_tokens
            req["max_completion_tokens"] = req.pop("max_tokens")
        elif "temperature" in req and "temperature" in t:  # 有的模型只能用默认温度
            req.pop("temperature")
        else:
            break
    _check(r, url)
    return r


def list_models(base: str, key: str) -> list[str]:
    """GET …/models，返回排好序的模型 ID。"""
    url = api_base(base) + "/models"
    try:
        r = requests.get(url, timeout=20, headers=_headers(key))
    except Exception as e:
        raise AIError(f"连不上 AI 接口（{url}）：{type(e).__name__}: {e}") from e
    if r.status_code == 404:
        raise AIError(f"{url} 不存在（HTTP 404）：检查接口地址；有的服务不提供模型列表，那就直接手填模型名")
    _check(r, url)
    try:
        data = r.json()
    except ValueError as e:
        raise AIError(f"模型列表不是 JSON：{r.text[:150]}") from e
    items = (data.get("data") if data.get("data") is not None else data.get("models")) if isinstance(data, dict) else data
    ids = set()
    for m in items or []:
        mid = (m.get("id") or m.get("name")) if isinstance(m, dict) else m
        if mid:
            ids.add(str(mid))
    if not ids:
        raise AIError("接口通了，但返回的模型列表是空的")
    return sorted(ids, key=str.lower)


def ping(base: str, key: str, model: str) -> dict:
    """连通测试：给模型发一句话，看能不能正常回。"""
    t0 = time.perf_counter()
    r = chat(base, key, {"model": model, "messages": [{"role": "user", "content": "连通测试，只回复 OK"}], "max_tokens": 32}, timeout=60)
    ms = round((time.perf_counter() - t0) * 1000)
    try:
        data = r.json()
        msg = data["choices"][0]["message"]
    except Exception as e:
        raise AIError(f"接口通了，但返回的格式看不懂：{r.text[:150]}") from e
    return {"ms": ms, "reply": str(msg.get("content") or "").strip()[:80], "model": str(data.get("model") or model)}


class Analyzer:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg

    def configured(self) -> bool:
        return self.cfg.ai_ready()

    def analyze(self, *, title: str, body: str, author: str, source: str) -> dict:
        text = (body or "").strip()
        if len(text) > 8000:
            text = text[:8000] + "\n……（后面省略）"
        req = {
            "model": str(self.cfg.get("ai_model")).strip(),
            "messages": [{"role": "system", "content": PROMPT},
                         {"role": "user", "content": f"来源：{source}\n帖子标题：{title}\n作者：{author}\n\n正文：\n{text}"}],
            "temperature": 0.1,
            # 推理模型的思考过程也算在 max_tokens 里，给小了会在思考中途截断、正文为空
            "max_tokens": 4096,
            "response_format": {"type": "json_object"},
        }
        base, key = str(self.cfg.get("ai_base_url") or ""), str(self.cfg.get("ai_api_key") or "")
        content, finish = self._ask(base, key, req)
        if finish == "length" or not content.strip():
            req.pop("max_tokens", None)
            req.pop("max_completion_tokens", None)
            log.info("AI 输出被截断（%s），不限输出长度再要一次", "思考用完了额度" if not content.strip() else "长度不够")
            content, finish = self._ask(base, key, req)
            if finish == "length" or not content.strip():
                raise AIError("AI 的输出被截断了：模型思考太长、用完了输出额度，换个不带思考的模型会更稳")
        return normalize(parse_json(content))

    @staticmethod
    def _ask(base: str, key: str, req: dict) -> tuple[str, str]:
        r = chat(base, key, req)
        try:
            choice = r.json()["choices"][0]
            msg = choice.get("message") or {}
        except Exception as e:
            raise AIError(f"AI 接口返回的格式看不懂：{r.text[:150]}") from e
        return str(msg.get("content") or ""), str(choice.get("finish_reason") or "")
