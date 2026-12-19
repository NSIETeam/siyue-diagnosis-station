"""诊断后的个性化推题与解析。

两步逻辑（每个失分题推 3 道）：
  1. 先匹配本地题库 data/questions.json 里同知识点（topicId）的题；
  2. 题库不够 3 道时，把同知识点的题库题当模板，交给对话模型补题。

解析统一五要素：知识点 / 题型 / 难易程度 / 2 个思维卡点 / 分步解析。
题库题自带的 answer、explanation、题型、难度直接沿用，缺的思维卡点与
分步解析由模型补；模型新编的题则一次给全五要素。

模型不可用时整体降级：仍返回题库能匹配到的题、错题的知识点/题型/难度，
带上 note 让页面提示，而不是让接口直接 500。
"""
import json
import re
import threading

DIFF_CN = {"basic": "易", "standard": "中", "challenge": "难", "advanced": "难"}
DIFF_RANK = {"basic": 0, "standard": 1, "challenge": 2, "advanced": 3}
TYPE_CN = {"choice": "选择", "numeric": "填空", "fill": "填空", "self": "解答", "short": "解答"}

MAX_ITEMS = 4      # 与报告学生版「重做错题」口径一致：失分最多的 4 道
PER_ITEM = 3       # 每道错题推 3 道

_BANK_LOCK = threading.Lock()
_BANK_CACHE = {}

SYSTEM_PROMPT = (
    "你是一位数学教研员，负责给学生的错题配同类巩固题和解析。"
    "只输出一个 JSON 对象，不要 markdown 代码块，不要任何解释文字。"
)


def _num(value):
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out else None


def _text(value, limit=400):
    text = re.sub(r"[\x00-\x1f\x7f]", " ", str(value or "")).strip()
    return text[:limit]


def _type_cn(value):
    text = str(value or "").strip()
    low = text.lower()
    if "选择" in text or low == "choice":
        return "选择"
    if "填空" in text or low in ("fill", "numeric", "blank"):
        return "填空"
    if "解答" in text or "计算" in text or low in ("answer", "self", "short"):
        return "解答"
    return ""


def _diff_cn(value):
    text = str(value or "").strip()
    if text in ("易", "中", "难"):
        return text
    return DIFF_CN.get(text.lower(), "")


def _string_list(value, low, high):
    """把模型/题库给的列表收成 low..high 条非空字符串。"""
    if isinstance(value, str):
        value = [x for x in re.split(r"[\n；;]+", value) if x.strip()]
    if not isinstance(value, (list, tuple)):
        return []
    out = []
    for item in value:
        if isinstance(item, dict):
            item = item.get("text") or item.get("step") or item.get("content") or ""
        text = _text(item, 300)
        if text:
            out.append(text)
        if len(out) >= high:
            break
    # 只有一条时，若要求至少 2 条也照实返回，不强造
    return out if len(out) >= max(1, low) else out


def load_bank(root):
    """读题库与知识点表，按 topicId 建索引；进程内缓存一份。"""
    key = str(root)
    with _BANK_LOCK:
        cached = _BANK_CACHE.get(key)
        if cached is not None:
            return cached
        questions = json.loads((root / "data" / "questions.json").read_text(encoding="utf-8"))
        topics = json.loads((root / "data" / "topics.json").read_text(encoding="utf-8"))
        by_topic = {}
        for q in questions if isinstance(questions, list) else []:
            if not isinstance(q, dict):
                continue
            by_topic.setdefault(str(q.get("topicId") or ""), []).append(q)
        topic_map = {}
        for t in topics if isinstance(topics, list) else []:
            if isinstance(t, dict) and t.get("id"):
                topic_map[str(t["id"])] = t
        _BANK_CACHE[key] = (by_topic, topic_map)
        return _BANK_CACHE[key]


def lost_items(record, limit=MAX_ITEMS):
    """本次失分题：按丢分从多到少取 limit 道，再按题号排。"""
    rows = []
    for v in record.get("verdicts") or []:
        if not isinstance(v, dict):
            continue
        full = _num(v.get("full"))
        got = _num(v.get("got"))
        if full is None or full <= 0:
            continue
        if got is None:
            verdict = str(v.get("verdict") or "")
            got = full if verdict == "right" else full / 2 if verdict == "half" else 0.0
        if got >= full:
            continue
        rows.append({
            "n": _text(v.get("n"), 12),
            "topicId": _text(v.get("topicId"), 40),
            "know": _text(v.get("topic"), 60),
            "type": _type_cn(v.get("type")),
            "level": _diff_cn(v.get("level")) or "中",
            "mod": _text(v.get("mod"), 40),
            "reason": _text(v.get("reason"), 80),
            "full": full,
            "got": got,
            "lost": round(full - got, 2),
        })
    rows.sort(key=lambda r: (-r["lost"], r["n"]))
    rows = rows[:max(0, limit)]
    rows.sort(key=lambda r: r["n"])
    return rows


def match_bank(by_topic, topic_id, exclude, limit=PER_ITEM):
    """同一知识点的题库题：去掉与诊断例题重复的题干，按易→中→难排着取。"""
    seen, picks = set(), []
    for q in by_topic.get(topic_id) or []:
        prompt = _text(q.get("prompt"), 2000)
        if not prompt or prompt in exclude or prompt in seen:
            continue
        seen.add(prompt)
        picks.append(q)
    picks.sort(key=lambda q: (DIFF_RANK.get(str(q.get("difficulty") or ""), 1), str(q.get("id") or "")))
    return picks[:limit]


def _bank_item(q, topic_name):
    choices = q.get("choices")
    if not isinstance(choices, list):
        choices = []
    return {
        "source": "bank",
        "id": _text(q.get("id"), 80),
        "prompt": _text(q.get("prompt"), 2000),
        "choices": [_text(c, 300) for c in choices if _text(c, 300)],
        "answer": _text(q.get("answer"), 300),
        "explanation": _text(q.get("explanation"), 800),
        "knowledge": topic_name,
        "type": _type_cn(q.get("type")) or "解答",
        "difficulty": _diff_cn(q.get("difficulty")) or "中",
        "pitfalls": [],
        "steps": [],
    }


def _prompt(topic, item, bank, need):
    name = _text(topic.get("name") or item["know"] or "未标注知识点", 60)
    desc = _text(topic.get("description"), 300)
    diag = topic.get("diagnostic_question") if isinstance(topic.get("diagnostic_question"), dict) else {}
    example = _text(diag.get("question"), 600)
    lines = [
        "请为下面这道错题做「个性化推题与解析」。",
        "",
        "【错题】",
        "题号：第 %s 题" % (item["n"] or "?"),
        "题型：%s　难度：%s" % (item["type"] or "未填", item["level"] or "中"),
        "知识点：%s" % name,
        "学生失分：%s 分%s" % (("%g" % item["lost"]), ("；错因：" + item["reason"]) if item.get("reason") else ""),
    ]
    if desc:
        lines.append("知识点说明：%s" % desc)
    if example:
        lines.append("该知识点的诊断例题：%s" % example)
    lines += ["", "【题库里同知识点的样例题（只作题型、难度、写法的参照，严禁照抄题干或数字）】"]
    if bank:
        for i, q in enumerate(bank, 1):
            extra = ("　选项：" + " / ".join(q["choices"])) if q["choices"] else ""
            lines.append("%d. [id=%s] %s%s（答案：%s）" % (i, q["id"], q["prompt"], extra, q["answer"]))
    else:
        lines.append("（这道题的知识点题库里没有样例题，请按知识点自行把握难度）")
    lines += [
        "",
        "【任务】",
        "1. analysis：写这道错题的解析，字段 knowledge(知识点) / type(选择题/填空题/解答题) / difficulty(易|中|难) / pitfalls(恰好 2 个思维卡点) / steps(分步解析)。",
        "2. bank_notes：为上面每一道样例题补 pitfalls（恰好 2 个思维卡点）与 steps（分步解析），按该题 id 回填；没有样例题就给空数组。",
        "3. new_questions：题库样例题共 %d 道，还差 %d 道同类题，请以样例题为模板新编 %d 道（同知识点、同题型，换数字不换解法）；若还差 0 道就给空数组。" % (len(bank), need, need),
        "",
        "【错误答案示例（不要这样写）】",
        "- pitfalls 写空话（如“要细心”“多练习”）；要写学生会卡住的具体一步，例如“去分母时忘记乘不含分母的常数项”。",
        "- steps 写成一段话；要拆成至少 3 步，每步一个动作。",
        "- 结论与过程对不上：answer 必须等于 steps 最后一步算出的结果，二者不一致的题直接不要交。",
        "",
        "【硬性要求】",
        "1. analysis 与 new_questions 的 answer 必须与各自 steps 里算出的最终结果完全一致；steps 的最后一步要写“检验：把结果代回原方程左右相等”。",
        "2. 新编的题自己挑数字，让解是整数或简单分数，不要出难算的数；题干末尾不要抄“（只填 x 的值）”这类答题指令。",
        "3. 选择题必须给 4 个选项且 answer 写选项字母；填空题、解答题的 choices 给空数组。",
        "4. pitfalls 必须恰好 2 条，必须是学生做这道题会卡住的具体一步；steps 至少 3 步。",
        "",
        "【输出 JSON】",
        "{",
        '  "analysis": {"knowledge": "≤20字", "type": "选择|填空|解答", "difficulty": "易|中|难", "pitfalls": ["卡点1", "卡点2"], "steps": ["第一步…", "第二步…", "第三步…"]},',
        '  "bank_notes": [{"id": "题库题id", "pitfalls": ["卡点1", "卡点2"], "steps": ["第一步…", "第二步…"]}],',
        '  "new_questions": [{"prompt": "题干", "choices": ["A. …", "B. …", "C. …", "D. …"], "answer": "答案", "type": "选择|填空|解答", "difficulty": "易|中|难", "pitfalls": ["卡点1", "卡点2"], "steps": ["第一步…", "第二步…"]}]',
        "}",
        "注意：选择题必须给 4 个选项且 answer 写选项字母；填空题、解答题 choices 给空数组。",
    ]
    return "\n".join(lines)


def parse_json(text):
    """模型常会包 ```json 或带前后废话，这里只抠第一个 { 到最后一个 }。"""
    raw = str(text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
    try:
        return json.loads(raw)
    except ValueError:
        pass
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("模型没有返回 JSON")
    return json.loads(raw[start:end + 1])


def ask(chat, topic, item, bank, need):
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": _prompt(topic, item, bank, need)},
    ]
    text = chat(messages, 2000)
    data = parse_json(text)
    if not isinstance(data, dict):
        raise ValueError("模型返回的不是 JSON 对象")
    return data


def _norm_analysis(raw, item, topic):
    raw = raw if isinstance(raw, dict) else {}
    return {
        "knowledge": _text(raw.get("knowledge"), 60) or _text(topic.get("name") or item["know"], 60) or "未标注知识点",
        "type": _type_cn(raw.get("type")) or item["type"] or "解答",
        "difficulty": _diff_cn(raw.get("difficulty")) or item["level"] or "中",
        "pitfalls": _string_list(raw.get("pitfalls"), 2, 2),
        "steps": _string_list(raw.get("steps"), 1, 12),
    }


def _align_answer(answer, steps):
    """模型常把 answer 写成模板值，和自己的 steps 算出的结果不一致。
    解方程类题目（steps 里能抽出 x=…）就以最后一步算出的结果为准，答案从过程来。"""
    text = " ".join(steps or [])
    found = re.findall(r"[xX]\s*=\s*(-?\d+(?:/\d+)?(?:\.\d+)?)", text)
    if not found or any(k in str(answer or "") for k in ("或", "无解", "不存在")):
        return answer
    tail = found[-1]
    current = re.sub(r"\s+", "", str(answer or ""))
    got = re.search(r"-?\d+(?:/\d+)?(?:\.\d+)?", current)
    if got and got.group(0) == tail:
        return answer
    return "x=" + tail


def _ai_item(raw, item, topic_name):
    if not isinstance(raw, dict):
        return None
    prompt = _text(raw.get("prompt"), 2000)
    if not prompt:
        return None
    choices = raw.get("choices")
    choices = [_text(c, 300) for c in choices if _text(c, 300)] if isinstance(choices, list) else []
    kind = _type_cn(raw.get("type")) or item["type"] or ("选择" if choices else "解答")
    if kind == "选择" and len(choices) < 2:
        # 说是选择题却没给选项，按解答题处理
        kind = "解答"
    steps = _string_list(raw.get("steps"), 1, 12)
    answer = _text(raw.get("answer"), 300)
    if kind != "选择":
        answer = _align_answer(answer, steps)
    return {
        "source": "ai",
        "id": "",
        "prompt": prompt,
        "choices": choices if kind == "选择" else [],
        "answer": answer,
        "explanation": "",
        "knowledge": _text(raw.get("knowledge"), 60) or topic_name,
        "type": kind,
        "difficulty": _diff_cn(raw.get("difficulty")) or item["level"] or "中",
        "pitfalls": _string_list(raw.get("pitfalls"), 2, 2),
        "steps": steps,
    }


def recommend(record, root, chat, *, per_item=PER_ITEM, max_items=MAX_ITEMS):
    """生成个性化推题与解析。

    chat(messages, max_tokens) -> str：由调用方提供，便于测试替身。
    """
    by_topic, topics = load_bank(root)
    items = lost_items(record, max_items)
    out, notes = [], []
    for item in items:
        topic = topics.get(item["topicId"]) or {}
        tname = _text(topic.get("name") or item["know"], 60) or "未标注知识点"
        diag = topic.get("diagnostic_question") if isinstance(topic.get("diagnostic_question"), dict) else {}
        exclude = {_text(diag.get("question"), 2000)}
        matched = match_bank(by_topic, item["topicId"], exclude, per_item)
        bank = [_bank_item(q, tname) for q in matched]
        need = max(0, per_item - len(bank))

        payload, err = None, ""
        try:
            payload = ask(chat, topic, item, bank, need)
        except Exception as exc:  # 模型不可用/超时/输出坏 → 降级而不是整个失败
            err = _text(exc, 200)
            notes.append({"no": item["n"], "error": err})

        bank_notes = {}
        if payload and isinstance(payload.get("bank_notes"), list):
            for row in payload["bank_notes"]:
                if isinstance(row, dict) and row.get("id"):
                    bank_notes[str(row["id"])] = row
        for b in bank:
            note = bank_notes.get(b["id"]) or {}
            b["pitfalls"] = _string_list(note.get("pitfalls"), 2, 2)
            b["steps"] = _string_list(note.get("steps"), 1, 12)

        fresh = []
        if need > 0 and payload and isinstance(payload.get("new_questions"), list):
            for raw in payload["new_questions"]:
                q = _ai_item(raw, item, tname)
                if q:
                    fresh.append(q)
                if len(fresh) >= need:
                    break

        out.append({
            "n": item["n"],
            "topicId": item["topicId"],
            "know": tname,
            "type": item["type"] or "解答",
            "level": item["level"] or "中",
            "lost": item["lost"],
            "prompt": _text(diag.get("question"), 1000),
            "analysis": _norm_analysis((payload or {}).get("analysis"), item, topic),
            "questions": bank + fresh,
            "note": ("AI 解析暂不可用，题库题仍可先练：" + err) if err else "",
        })

    return {
        "items": out,
        "perItem": per_item,
        "maxItems": max_items,
        "errored": notes,
        "ai": not notes,
    }
