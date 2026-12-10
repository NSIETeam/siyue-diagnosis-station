"""MiMo 接入适配层（零依赖，只用标准库）。

放这里的目的只有一个：两个平台不要各写一份模型调用，踩同一个坑两遍。
诊断平台的服务端（deploy/production/app.py）与教研平台的新代理
（annotate-server.py /api/llm/chat）都 import 这一个模块。

它解决四件事：
  1. 参数归一化：max_tokens -> max_completion_tokens；thinking 与 temperature 的互斥关系；
  2. 多轮兼容：assistant 消息带 reasoning_content 原样回传；
  3. 失败可解释：错误码 -> 中文可执行提示，区分「地址错」与「模型不吃图」；
  4. 可记账：usage + 人民币费用估算，按模型价目表算，不靠猜。

用法：
    from mimo_client import Client
    c = Client.from_env()                       # 读 MIMO_API_KEY / MIMO_MODEL
    r = c.chat([{"role": "user", "content": "ping"}], max_completion_tokens=32)
    data = c.chat_json(messages, schema_hint="...")   # 拿 dict，解析失败自动重问一次
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import random
import re
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

# ---------------------------------------------------------------- 价目表（元/百万 tokens）
# 来源：platform.xiaomimimo.com/docs/zh-CN/pricing，核实于 2026-12-10
MODELS: dict[str, dict[str, Any]] = {
    "mimo-v2.6-flash": {
        "context": 1_000_000,
        "max_output": 131_072,
        "price": {"cached_in": 0.02, "in": 1.00, "out": 2.00},
        "batch": {"cached_in": 0.01, "in": 0.50, "out": 1.00},
        "vision": True,
    },
    "mimo-v2.6-pro": {
        "context": 1_000_000,
        "max_output": 131_072,
        "price": {"cached_in": 0.025, "in": 3.00, "out": 6.00},
        "batch": {"cached_in": 0.0125, "in": 1.50, "out": 3.00},
        "vision": True,
    },
    "mimo-v2.6-pro-ultraspeed": {
        "context": 1_000_000,
        "max_output": 131_072,
        "price": {"cached_in": 0.25, "in": 30.00, "out": 60.00},
        "batch": None,
        "vision": True,
    },
}

DEFAULT_BASE = "https://api.xiaomimimo.com/v1"
DEFAULT_MODEL = "mimo-v2.6-flash"

# 文档里 temperature 上限是 1.5，不是 OpenAI 的 2.0
TEMP_MAX = 1.5


# ---------------------------------------------------------------- 错误
class MiMoError(RuntimeError):
    """带可执行提示的调用失败。code 为 HTTP 状态码，0 表示网络层。"""

    def __init__(self, code: int, message: str, hint: str, body: str = "", retryable: bool = False):
        super().__init__(f"[{code}] {message}" + (f" · {hint}" if hint else ""))
        self.code = code
        self.message = message
        self.hint = hint
        self.body = body
        self.retryable = retryable


# 错误码 -> (默认含义, 可执行提示)。提示必须写成「去改什么」，不是「请联系管理员」。
ERROR_HINTS: dict[int, tuple[str, str]] = {
    400: ("请求格式错误",
          "检查参数：模型名是否在售、max_completion_tokens 是否在 1–131072、"
          "temperature 是否 ≤1.5、开思考的多轮是否漏传了 reasoning_content；"
          "图片要确认是公网可访问 URL 或受支持的 base64 写法。"),
    401: ("认证失败",
          "Key 类型和 Base URL 必须成对：按量付费 sk- 配 api.xiaomimimo.com/v1；"
          "Token Plan tp-/ttp- 配 token-plan-cn.xiaomimimo.com/v1。混用必定 401。"),
    402: ("余额不足", "去控制台充值。接入层应提前预警，不要等上课时才发现。"),
    403: ("拒绝访问", "地区限制或 Key 被风控，换 Key 并检查提交内容是否触发风控。"),
    404: ("资源未找到",
          "两种可能，别混：① 接口路径写错（应到 /chat/completions）；"
          "② 该模型不支持图像输入，而这次请求带了图片。"),
    421: ("内容被拦截", "输入内容触发审核。教辅场景有真实概率，前端要给出「换一种表述/人工录入」的出口。"),
    429: ("请求超限", "限流或 Token Plan 额度耗尽。指数退避后仍失败就切备用模型/降级到规则链路。"),
    500: ("服务端故障", "稍后重试。"),
    503: ("服务端过载", "稍后重试，连续失败切备用模型。"),
}


def _hint_for(code: int) -> tuple[str, str]:
    if code in ERROR_HINTS:
        return ERROR_HINTS[code]
    if code == 0:
        return "网络不可达", "检查出网、代理、DNS；服务端还要确认没被 SSRF 拦截规则误伤。"
    return f"HTTP {code}", ""


# ---------------------------------------------------------------- 工具
def extract_json(text: str) -> Any:
    """从模型回复里抠出 JSON。三层兜底：去围栏 -> 截取首个配对括号 -> 报错。

    教辅场景里模型最常见的三种「多说两句」：```json 围栏、前置解释、结尾补充说明。
    解析层必须自己扛，不能把异常抛到老师的屏幕上。
    """
    if not isinstance(text, str) or not text.strip():
        raise ValueError("空回复")
    raw = text.strip()

    # 1) 去 markdown 围栏
    fence = re.match(r"^```[a-zA-Z0-9_-]*\s*(.*?)\s*```$", raw, re.S)
    if fence:
        raw = fence.group(1).strip()

    try:
        return json.loads(raw)
    except ValueError:
        pass

    # 2) 截取第一个配对的 {...} 或 [...]
    for opener, closer in (("{", "}"), ("[", "]")):
        start = raw.find(opener)
        if start < 0:
            continue
        depth = 0
        in_str = False
        esc = False
        for i in range(start, len(raw)):
            ch = raw[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == opener:
                depth += 1
            elif ch == closer:
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(raw[start:i + 1])
                    except ValueError:
                        break
    raise ValueError(f"回复里没有可用 JSON（前 120 字：{text[:120]!r}）")


def image_part(path_or_url: str, max_bytes: int = 4 * 1024 * 1024) -> dict[str, Any]:
    """图片 content part。本地文件转 data URL，http(s) 直传。

    注意：官方错误码文档提到「多模态文件输入是否可以公开访问」，
    data URL 是否被接受必须先用探针实测（见 src/mimo_probe.py 的 vision 项）。
    """
    src = str(path_or_url)
    if src.startswith(("http://", "https://", "data:")):
        url = src
    else:
        if not os.path.isfile(src):
            raise FileNotFoundError(src)
        size = os.path.getsize(src)
        if size > max_bytes:
            raise ValueError(f"图片 {size/1e6:.1f}MB 超过上限 {max_bytes/1e6:.1f}MB，先压缩再传")
        mime = mimetypes.guess_type(src)[0] or "image/jpeg"
        with open(src, "rb") as fh:
            url = f"data:{mime};base64," + base64.b64encode(fh.read()).decode("ascii")
    return {"type": "image_url", "image_url": {"url": url}}


def user_message(text: str, images: Sequence[str] = ()) -> dict[str, Any]:
    """一条带图（可选）的 user 消息。没有图就是最普通的纯文本消息。"""
    if not images:
        return {"role": "user", "content": text}
    parts: list[dict[str, Any]] = [{"type": "text", "text": text}]
    parts.extend(image_part(p) for p in images)
    return {"role": "user", "content": parts}


def assistant_message(result: "Result") -> dict[str, Any]:
    """把上一轮助手回复变成可回传的 assistant 消息，保住 reasoning_content。

    MiMo 在思考模式下要求多轮把历史 reasoning_content 原样带回，否则 400 或质量塌陷。
    走这个函数就不会漏。
    """
    msg: dict[str, Any] = {"role": "assistant", "content": result.text}
    if result.reasoning:
        msg["reasoning_content"] = result.reasoning
    return msg


# ---------------------------------------------------------------- 结果
@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    reasoning_tokens: int = 0
    cached_tokens: int = 0
    image_tokens: int = 0

    @classmethod
    def from_api(cls, usage: dict[str, Any] | None) -> "Usage":
        u = usage or {}
        details = u.get("completion_tokens_details") or {}
        pdetails = u.get("prompt_tokens_details") or {}
        return cls(
            prompt_tokens=int(u.get("prompt_tokens") or 0),
            completion_tokens=int(u.get("completion_tokens") or 0),
            total_tokens=int(u.get("total_tokens") or 0),
            reasoning_tokens=int(details.get("reasoning_tokens") or 0),
            cached_tokens=int(pdetails.get("cached_tokens") or 0),
            image_tokens=int(pdetails.get("image_tokens") or 0),
        )

    def cost(self, model: str) -> float:
        """人民币费用估算（元）。缓存命中按命中价算，其余按未命中价。"""
        price = (MODELS.get(model) or {}).get("price")
        if not price:
            return 0.0
        miss = max(0, self.prompt_tokens - self.cached_tokens)
        yuan = (miss / 1e6) * price["in"] + (self.cached_tokens / 1e6) * price["cached_in"] \
               + (self.completion_tokens / 1e6) * price["out"]
        return round(yuan, 6)


@dataclass
class Result:
    text: str
    reasoning: str
    finish_reason: str
    model: str
    usage: Usage
    latency_ms: int
    request_id: str = ""
    attempts: int = 1
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def empty(self) -> bool:
        return not self.text.strip()


# ---------------------------------------------------------------- 客户端
class Client:
    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_BASE,
        model: str = DEFAULT_MODEL,
        timeout: float = 60.0,
        max_retries: int = 3,
        thinking: str = "disabled",
        user_agent: str = "siyue-mimo/1.0",
    ):
        if not api_key:
            raise ValueError("缺少 API Key")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.max_retries = max_retries
        self.thinking = thinking
        self.user_agent = user_agent
        # 记账
        self.calls = 0
        self.failures = 0
        self.total_usage = Usage()
        self.total_cost = 0.0

    @classmethod
    def from_env(cls, **kwargs: Any) -> "Client":
        return cls(
            api_key=os.environ.get("MIMO_API_KEY", ""),
            base_url=os.environ.get("MIMO_BASE_URL", DEFAULT_BASE),
            model=os.environ.get("MIMO_MODEL", DEFAULT_MODEL),
            **kwargs,
        )

    # ---------------- 请求体
    def build_payload(
        self,
        messages: Sequence[dict[str, Any]],
        max_completion_tokens: int = 2048,
        thinking: str | None = None,
        temperature: float | None = None,
        top_p: float | None = None,
        json_mode: bool = False,
        stop: Sequence[str] | None = None,
        stream: bool = False,
    ) -> dict[str, Any]:
        mode = thinking or self.thinking
        body: dict[str, Any] = {
            "model": self.model,
            "messages": list(messages),
            # 关键：MiMo 只认这个名字，且默认上限是 131072（等于不限制，必须显式给）
            "max_completion_tokens": int(max(1, min(131_072, max_completion_tokens))),
            "stream": bool(stream),
            "thinking": {"type": mode},
        }
        if mode == "enabled":
            # 思考模式下 temperature/top_p 被强制为 1.0/0.95，传了也白传，干脆不传
            pass
        else:
            if temperature is not None:
                body["temperature"] = max(0.0, min(TEMP_MAX, float(temperature)))
            if top_p is not None:
                body["top_p"] = max(0.01, min(1.0, float(top_p)))
        if json_mode:
            # 文档参数表只列了 type=text，但示例区有结构化输出；收不收由探针定，失败自动回退
            body["response_format"] = {"type": "json_object"}
        if stop:
            body["stop"] = list(stop)[:4]
        return body

    # ---------------- 底层 HTTP（带退避重试）
    def _post(self, payload: dict[str, Any]) -> tuple[dict[str, Any], int, int]:
        url = f"{self.base_url}/chat/completions"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": self.user_agent,
            # 两种鉴权都收，这里用 Bearer，与两个平台现有代码一致
            "Authorization": "Bearer " + self.api_key,
            # 顺手也带上 api-key，避免某些网关只认这个头
            "api-key": self.api_key,
        }
        last: MiMoError | None = None
        for attempt in range(1, self.max_retries + 1):
            started = time.time()
            try:
                req = urllib.request.Request(url, data=data, headers=headers, method="POST")
                ctx = ssl.create_default_context()
                with urllib.request.urlopen(req, timeout=self.timeout, context=ctx) as res:
                    status = res.status
                    raw = res.read()
                latency = int((time.time() - started) * 1000)
            except urllib.error.HTTPError as exc:
                status = exc.code
                raw = exc.read()
                latency = int((time.time() - started) * 1000)
                detail = self._detail(raw)
                meaning, hint = _hint_for(status)
                retryable = status in (429, 500, 502, 503, 504)
                last = MiMoError(status, detail or meaning, hint, raw.decode("utf-8", "replace")[:800], retryable)
                if not retryable or attempt == self.max_retries:
                    self.failures += 1
                    raise last
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                reason = getattr(exc, "reason", exc)
                last = MiMoError(0, str(reason)[:200], _hint_for(0)[1], retryable=True)
                if attempt == self.max_retries:
                    self.failures += 1
                    raise last
            else:
                if status != 200:
                    detail = self._detail(raw)
                    meaning, hint = _hint_for(status)
                    self.failures += 1
                    raise MiMoError(status, detail or meaning, hint, raw.decode("utf-8", "replace")[:800])
                try:
                    return json.loads(raw.decode("utf-8", "replace")), latency, attempt
                except ValueError:
                    self.failures += 1
                    raise MiMoError(200, "返回不是 JSON", "可能是网关错误页或被劫持，检查 Base URL。",
                                    raw.decode("utf-8", "replace")[:400])
            # 指数退避 + 抖动：1s, 2s, 4s …
            time.sleep(min(8.0, (2 ** (attempt - 1))) * (0.7 + random.random() * 0.6))
        raise last or MiMoError(0, "重试耗尽", "检查网络与配额。")

    @staticmethod
    def _detail(raw: bytes) -> str:
        try:
            parsed = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            return raw.decode("utf-8", "replace")[:200].strip()
        if isinstance(parsed, dict):
            err = parsed.get("error") or {}
            if isinstance(err, dict):
                return str(err.get("message") or err.get("code") or "")[:240]
            if err:
                return str(err)[:240]
            return str(parsed.get("message") or "")[:240]
        return ""

    # ---------------- 高层调用
    def chat(
        self,
        messages: Sequence[dict[str, Any]],
        max_completion_tokens: int = 2048,
        thinking: str | None = None,
        temperature: float | None = None,
        top_p: float | None = None,
        json_mode: bool = False,
        stop: Sequence[str] | None = None,
    ) -> Result:
        body = self.build_payload(messages, max_completion_tokens, thinking, temperature, top_p, json_mode, stop)
        data, latency, attempts = self._post(body)
        choice = ((data.get("choices") or [{}])[0]) or {}
        msg = choice.get("message") or {}
        usage = Usage.from_api(data.get("usage"))
        result = Result(
            text=str(msg.get("content") or ""),
            reasoning=str(msg.get("reasoning_content") or ""),
            finish_reason=str(choice.get("finish_reason") or ""),
            model=str(data.get("model") or self.model),
            usage=usage,
            latency_ms=latency,
            request_id=str(data.get("id") or ""),
            attempts=attempts,
            raw=data,
        )
        self.calls += 1
        self.total_usage.prompt_tokens += usage.prompt_tokens
        self.total_usage.completion_tokens += usage.completion_tokens
        self.total_usage.total_tokens += usage.total_tokens
        self.total_usage.reasoning_tokens += usage.reasoning_tokens
        self.total_usage.cached_tokens += usage.cached_tokens
        self.total_usage.image_tokens += usage.image_tokens
        self.total_cost += usage.cost(result.model)
        return result

    def chat_json(
        self,
        messages: Sequence[dict[str, Any]],
        schema_hint: str = "",
        max_completion_tokens: int = 2048,
        thinking: str | None = None,
        temperature: float | None = None,
        retry_on_bad_json: bool = True,
    ) -> tuple[Any, Result, bool]:
        """要 JSON。返回 (数据, 原始结果, 是否靠重问救回来的)。

        json_mode 只是「试着要」，解析兜底才是「保证能拿到」。两条都做。
        重问最多一次，避免在模型面前死循环烧钱。
        """
        attempts = 2 if retry_on_bad_json else 1
        last_err: Exception | None = None
        repaired = False
        for i in range(attempts):
            msgs = list(messages)
            if i > 0:
                repaired = True
                msgs.append({"role": "user", "content": (
                    "上一条回复不是合法 JSON。" + (f"必须严格符合：{schema_hint}" if schema_hint else "")
                    + " 只输出 JSON 本身，不要围栏、不要解释、不要前后缀。")})
            res = self.chat(msgs, max_completion_tokens=max_completion_tokens, thinking=thinking,
                            temperature=temperature, json_mode=(i == 0))
            try:
                return extract_json(res.text), res, repaired
            except ValueError as exc:
                last_err = exc
        raise MiMoError(200, f"两次都没拿到合法 JSON：{last_err}", "收紧 schema/提示词，或改用规则链路兜底。")

    def ping(self, max_completion_tokens: int = 32) -> dict[str, Any]:
        """探活。显式关思考，否则 8–32 个 token 全被思维链吃掉、返回空。"""
        started = time.time()
        res = self.chat([{"role": "user", "content": "ping"}],
                        max_completion_tokens=max_completion_tokens, thinking="disabled", temperature=0)
        return {
            "ok": res.finish_reason == "stop" and not res.empty,
            "latencyMs": res.latency_ms or int((time.time() - started) * 1000),
            "sample": res.text[:80],
            "finishReason": res.finish_reason,
            "model": res.model,
            "usage": res.usage.__dict__,
        }
