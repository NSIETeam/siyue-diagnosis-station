"""诊断平台 · 试卷识别（唯一需要模型的环节）

产品口径：诊断平台里只有「上传试卷」这一步会调模型，其他（判分规则、掌握度判定、
组卷、报告排版）全是本地确定性逻辑。所以这里的边界要划得很死：

  模型只做「把卷面读成结构化数据」：
    第几题 / 题干 / 学生作答转写 / 是否作答 / 大致对错 / 题型
  模型不做：
    打分（满分与评分标准由老师提供）、定知识点（题库里查，模型会编编号）、
    写结论（报告由规则引擎算，模型的结论没法复核）

字段校验比提示词重要。模型一定会给出：
  · 题库里没有的题号 → 用卷面题号，不用模型编的编号
  · 满分与得分 → 不给模型决定权，拿不到就留空让老师填
  · 看不懂的作答 → 必须允许「unknown」，不能让模型硬猜（猜错比空着更糟）
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Sequence

from mimo_client import image_part, user_message
from mimo_gateway import Gateway, LimitExceeded, TaskSpec

VERDICTS = {"right", "half", "wrong", "blank", "unknown"}
TYPES = {"choice", "fill", "answer", "unknown"}
CAUSES = {"concept", "method", "calc", "read", "express", "none", "unknown"}

SYSTEM = """你是初中数学阅卷助手。用户给你一张试卷页面照片，你要把卷面内容读成结构化数据。

铁律：
1. 只报告你在图上真实看到的内容。看不清、被遮挡、字迹无法辨认时，对应字段填 null，
   verdict 填 "unknown"，confidence 填 0.3 以下。绝对不要猜测或补全。
2. 不要给满分、不要给得分。这两项由老师填，你填了就是错。
3. 不要生成知识点编号或题目编号。题号只用卷面上印的题号（1、2、3…）。
4. 学生没作答的题，student_answer 填 ""，verdict 填 "blank"。
5. 只输出 JSON，不要解释、不要 markdown 围栏。

输出格式：
{"items":[{"n":1,"stem":"题干原文（可截断到 80 字）","student_answer":"学生写的答案原文",
"verdict":"right|half|wrong|blank|unknown","type":"choice|fill|answer|unknown",
"cause":"concept|method|calc|read|express|none|unknown","confidence":0.0}],
"page_note":"这一页的备注，没有就空串"}

cause 只在 verdict 为 wrong/half 时填，其余填 "none"：
concept 概念不清 / method 方法用错 / calc 计算失误 / read 审题偏差 / express 表达不规范。"""


def schema_text() -> str:
    return ('{"items":[{"n":1,"stem":"","student_answer":"","verdict":"right|half|wrong|blank|unknown",'
            '"type":"choice|fill|answer|unknown","cause":"concept|method|calc|read|express|none|unknown",'
            '"confidence":0.0}],"page_note":""}')


def build_task(max_tokens: int = 4096) -> TaskSpec:
    return TaskSpec(
        system=SYSTEM,
        schema=schema_text(),
        max_tokens=max_tokens,
        # 识图不需要长思考：一次 3 页，开思考会把延迟推到十几秒，老师等不了
        thinking="disabled",
        json_mode=True,
        temperature=0.2,
        max_images=3,
        label="试卷识别",
    )


def build_messages(images: Sequence[str], page_hint: str = "", subject: str = "数学", grade: str = "") -> list[dict[str, Any]]:
    """images: 本地路径或 http(s) URL，最多 3 张（网关也会再拦一次）。"""
    head = [f"科目：{subject}。"]
    if grade:
        head.append(f"年级：{grade}。")
    if page_hint:
        head.append(f"这是第 {page_hint} 页。")
    head.append("请逐题读出卷面内容，按 schema 输出 JSON。多页时按页内题号顺序合并，不要跨页合并同一题。")
    return [
        {"role": "system", "content": SYSTEM},
        user_message("".join(head), images),
    ]


def _num(value: Any, low: int, high: int) -> int | None:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if low <= n <= high else None


def _text(value: Any, limit: int) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()[:limit]


def normalize_items(data: Any, max_n: int = 60) -> dict[str, Any]:
    """把模型输出收紧成能直接喂给核对表格的结构。宁缺勿错。"""
    items_in = (data or {}).get("items") if isinstance(data, dict) else None
    out: list[dict[str, Any]] = []
    dropped = {"n_bad": 0, "dup": 0, "verdict": 0}
    seen: set[int] = set()
    for raw in items_in or []:
        if not isinstance(raw, dict):
            continue
        n = _num(raw.get("n"), 1, max_n)
        if n is None:
            dropped["n_bad"] += 1
            continue
        if n in seen:
            dropped["dup"] += 1
            continue
        verdict = _text(raw.get("verdict"), 12).lower()
        if verdict not in VERDICTS:
            dropped["verdict"] += 1
            verdict = "unknown"
        qtype = _text(raw.get("type"), 12).lower()
        cause = _text(raw.get("cause"), 12).lower()
        if verdict in ("right", "blank"):
            cause = "none"
        elif cause not in CAUSES or cause == "none":
            cause = "unknown"
        try:
            conf = float(raw.get("confidence"))
        except (TypeError, ValueError):
            conf = 0.0
        conf = max(0.0, min(1.0, conf))
        seen.add(n)
        out.append({
            "n": n,
            "stem": _text(raw.get("stem"), 120),
            "student_answer": _text(raw.get("student_answer"), 200),
            "verdict": verdict,
            "type": qtype if qtype in TYPES else "unknown",
            "cause": cause,
            # 低置信一律标「待人工」，前端据此高亮，不给老师错觉
            "confidence": round(conf, 2),
            "need_human": conf < 0.6 or verdict == "unknown",
        })
    out.sort(key=lambda x: x["n"])
    return {
        "items": out,
        "page_note": _text((data or {}).get("page_note") if isinstance(data, dict) else "", 120),
        "dropped": dropped,
    }


def recognize(
    gateway: Gateway,
    actor: str,
    images: Sequence[str],
    page_hint: str = "",
    subject: str = "数学",
    grade: str = "",
) -> dict[str, Any]:
    """识别一页（或多页）。返回 {items, page_note, dropped, model, cost, latencyMs}。

    抛 LimitExceeded（配额/频控）与 MiMoError（上游故障），调用方据此提示或降级到人工录入。
    """
    if not images:
        raise ValueError("没有可识别的页面")
    for path in images:
        if not path.startswith(("http://", "https://")) and not os.path.isfile(path):
            raise FileNotFoundError(path)
    messages = build_messages(images, page_hint, subject, grade)
    text_hint = messages[0]["content"] + page_hint
    data, res = gateway.run(actor, "paper_recognize", messages, text=text_hint, images=len(images))
    normalized = normalize_items(data)
    normalized.update({
        "model": res.model,
        "cost": round(res.usage.cost(res.model), 6),
        "latencyMs": res.latency_ms,
        "usage": res.usage.__dict__,
    })
    return normalized


if __name__ == "__main__":
    import sys

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from mimo_client import Client

    imgs = sys.argv[1:]
    gw = Gateway(db_path=os.path.join(os.path.dirname(__file__), "..", "out", "diag-llm.db"),
                 client_factory=lambda: Client.from_env(),
                 tasks={"paper_recognize": build_task()})
    try:
        out = recognize(gw, "cli", imgs, page_hint="1")
        print(json.dumps(out, ensure_ascii=False, indent=2))
    except (LimitExceeded, Exception) as exc:  # noqa: BLE001
        print("失败：", exc)
        raise SystemExit(1)
