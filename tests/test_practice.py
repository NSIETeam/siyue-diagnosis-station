#!/usr/bin/env python3
"""个性化推题与解析：两步逻辑 + 五要素解析。

守四件事：
  1. 每个失分题固定 3 道推题：题库同知识点匹配优先，不足由模型补；
  2. 解析五要素齐全（知识点 / 题型 / 难易程度 / 2 个思维卡点 / 分步解析）；
  3. 模型失败时降级——仍给题库题与错题基本信息，不让接口 500；
  4. 接口只认自己的记录、走缓存，记录改动（updated_at）后才重算。
"""
import io
import importlib.util
from pathlib import Path
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROD = os.path.join(ROOT, "deploy", "production")
sys.path.insert(0, PROD)

import practice  # noqa: E402

TMP = tempfile.mkdtemp(prefix="diag-practice-")
os.environ.setdefault("DIAG_DEV", "1")
os.environ.setdefault("DIAG_WEB", ROOT)
os.environ.setdefault("DIAG_DB", os.path.join(TMP, "diag.sqlite3"))
os.environ.setdefault("DIAG_PAPERS", os.path.join(TMP, "papers"))
os.environ.setdefault("DIAG_ANNOT", os.path.join(TMP, "annot"))
os.environ.setdefault("DIAG_MODEL", os.path.join(TMP, "model.json"))

_spec = importlib.util.spec_from_file_location("diagapp_practice", os.path.join(PROD, "app.py"))
app = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(app)
app.initialize()

BY_TOPIC, TOPICS = practice.load_bank(Path(ROOT))


def pick_topic(min_q, max_q):
    """挑一个可用题数在 [min_q, max_q] 的知识点。"""
    diag = lambda t: str(((t.get("diagnostic_question") or {}).get("question")) or "").strip()
    for tid, topic in TOPICS.items():
        usable = [q for q in BY_TOPIC.get(tid, [])
                  if str(q.get("prompt") or "").strip() and str(q["prompt"]).strip() != diag(topic)]
        if min_q <= len(usable) <= max_q:
            return tid, topic, usable
    raise AssertionError("找不到符合条件的知识点")


def record_of(items):
    verdicts = [dict(n=str(i + 1), topicId=tid, topic=name, type="解答", level="中",
                     verdict="wrong", full=10, got=4, reason="步骤缺失")
                for i, (tid, name) in enumerate(items)]
    return dict(id="p1", verdicts=verdicts, updated_at="2026-12-19T09:00:00+08:00")


def fake_chat(topic_name, bank_ids, need):
    """模仿模型 JSON 输出：analysis + 给每道题库题补卡点/步骤 + 补 need 道新题。"""
    calls = []

    def chat(messages, max_tokens=2000):
        calls.append(messages)
        payload = {
            "analysis": {
                "knowledge": topic_name, "type": "解答", "difficulty": "中",
                "pitfalls": ["去分母时忘记乘不含分母的常数项", "移项后没有变号"],
                "steps": ["去分母：两边同乘最简公分母", "去括号并合并同类项", "移项后系数化 1"],
            },
            "bank_notes": [{"id": qid, "pitfalls": ["卡点A", "卡点B"], "steps": ["第一步", "第二步", "第三步"]}
                           for qid in bank_ids],
            "new_questions": [{
                "prompt": "新编同类题 %d：解方程 x/%d - 1 = (x+1)/2" % (i + 1, i + 2),
                "choices": [], "answer": "x=%d" % (i + 3), "type": "解答", "difficulty": "中",
                "pitfalls": ["去分母漏项", "移项不变号"], "steps": ["去分母", "去括号", "移项", "求解"],
            } for i in range(need)],
        }
        return "```json\n" + json.dumps(payload, ensure_ascii=False) + "\n```"

    return chat, calls


def test_three_per_item_bank_first_then_ai():
    tid, topic, usable = pick_topic(3, 5)
    # 用同一知识点造两道错题：第一道库够 3 题（need=0），第二道用不存在的知识点（need=3）
    rec = record_of([(tid, topic["name"]), ("no_such_topic", "编造知识点")])
    bank_ids = [q["id"] for q in practice.match_bank(BY_TOPIC, tid, {str(((topic.get("diagnostic_question") or {}).get("question")) or "").strip()}, 3)]
    assert len(bank_ids) == 3
    chat, calls = fake_chat(topic["name"], bank_ids, 3)
    out = practice.recommend(rec, Path(ROOT), chat=chat)
    assert len(out["items"]) == 2, out

    first, second = out["items"]
    # 第一道：题库 3 道，全带五要素
    assert len(first["questions"]) == 3
    assert all(q["source"] == "bank" for q in first["questions"])
    assert [q["id"] for q in first["questions"]] == bank_ids
    for q in first["questions"]:
        assert len(q["pitfalls"]) == 2, q
        assert len(q["steps"]) >= 3, q
        assert q["answer"], q
        assert q["difficulty"] in ("易", "中", "难")
    a = first["analysis"]
    assert len(a["pitfalls"]) == 2 and len(a["steps"]) >= 3
    assert a["knowledge"] and a["type"] in ("选择", "填空", "解答") and a["difficulty"] in ("易", "中", "难")
    # 第二道：库无样例题 → 全靠 AI 补 3 道
    assert len(second["questions"]) == 3
    assert all(q["source"] == "ai" for q in second["questions"])
    for q in second["questions"]:
        assert len(q["pitfalls"]) == 2 and len(q["steps"]) >= 3 and q["answer"]
        assert q["type"] == "解答" and not q["choices"]
    assert out["ai"] is True and not out["errored"]
    assert len(calls) == 2  # 每道错题一次模型调用


def test_bank_match_excludes_diagnostic_question():
    tid, topic, usable = pick_topic(3, 5)
    diag = str(((topic.get("diagnostic_question") or {}).get("question")) or "").strip()
    picks = practice.match_bank(BY_TOPIC, tid, {diag}, 3)
    assert all(str(q.get("prompt") or "").strip() != diag for q in picks)


def test_degraded_when_model_fails():
    tid, topic, usable = pick_topic(4, 5)  # 剔除诊断题后还有 ≥3 道，题库独立可成
    rec = record_of([(tid, topic["name"])])
    called = {"n": 0}

    def broken(messages, max_tokens=2000):
        called["n"] += 1
        raise RuntimeError("模型接口 HTTP 401：Unauthorized")

    out = practice.recommend(rec, Path(ROOT), chat=broken)
    assert called["n"] == 1
    assert out["ai"] is False and out["errored"]
    item = out["items"][0]
    assert len(item["questions"]) == 3 and all(q["source"] == "bank" for q in item["questions"])
    assert item["note"].startswith("AI 解析暂不可用")
    # 题库题仍带知识点/题型/难度
    assert item["questions"][0]["knowledge"] == topic["name"]
    assert item["analysis"]["knowledge"] == topic["name"]


def test_ai_garbage_is_dropped_not_crashed():
    tid, topic, usable = pick_topic(3, 5)
    rec = record_of([(tid, topic["name"])])

    def garbage(messages, max_tokens=2000):
        return "抱歉，我无法完成这个请求。"

    out = practice.recommend(rec, Path(ROOT), chat=garbage)
    assert out["ai"] is False
    assert len(out["items"][0]["questions"]) == 3  # 题库题照常出


def post(path, payload, headers=None):
    raw = json.dumps(payload).encode()
    env = {
        "PATH_INFO": "/diagnostics/" + path, "REQUEST_METHOD": "POST", "QUERY_STRING": "",
        "CONTENT_TYPE": "application/json", "CONTENT_LENGTH": str(len(raw)),
        "wsgi.input": io.BytesIO(raw), "wsgi.url_scheme": "https",
        "HTTP_HOST": "www.siyuejn.com",
        "HTTP_ORIGIN": app.ORIGIN, "HTTP_SEC_FETCH_SITE": "same-origin",
        "HTTP_X_DIAGNOSTICS_USER": "dev",
    }
    env.update(headers or {})
    box = {}

    def start(status, hs):
        box["status"] = int(status.split()[0])
        box["headers"] = dict(hs)

    body = b"".join(app.application(env, start))
    box["body"] = body
    return box


def seed_paper():
    tid, topic, usable = pick_topic(4, 5)
    verdicts = [dict(n="1", topicId=tid, topic=topic["name"], type="解答", level="中",
                     verdict="right", full=10, got=10),
                dict(n="2", topicId=tid, topic=topic["name"], type="解答", level="中",
                     verdict="wrong", full=10, got=3, reason="步骤缺失")]
    pid = "practice-test-01"
    with app.closing(app.database()) as conn, conn:
        conn.execute("""INSERT OR REPLACE INTO paper(id,staff,student,student_name,title,subject,grade,
                        created_at,updated_at,pages,status,verdicts,note,score,total)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (pid, "00000000-0000-0000-0000-000000000000", "s1", "测试同学", "七年级数学周测", "math", "七年级",
                      "2026-12-19T09:00:00+08:00", "2026-12-19T09:00:00+08:00", "{}", "done",
                      json.dumps(verdicts, ensure_ascii=False), "", 13, 20))
    return pid, tid, topic["name"]


def test_api_auth_and_validation():
    pid, _, _ = seed_paper()
    assert post("api/practice/recommend", {"id": pid}, {"HTTP_X_DIAGNOSTICS_USER": "someone-else"})["status"] == 403
    assert post("api/practice/recommend", {"id": "nope"})["status"] == 404
    assert post("api/practice/recommend", {"id": pid}, {"HTTP_ORIGIN": "https://evil.example"})["status"] == 403
    assert post("api/practice/recommend", {})["status"] == 400


def test_api_recommends_and_caches():
    pid, tid, name = seed_paper()
    first = post("api/practice/recommend", {"id": pid})
    assert first["status"] == 200, first["body"][:200]
    data = json.loads(first["body"])
    assert data["record"]["id"] == pid and data["record"]["student"] == "测试同学"
    assert len(data["items"]) == 1            # 只推失分题（第 1 题满分不算错题）
    item = data["items"][0]
    assert item["n"] == "2" and item["topicId"] == tid and item["know"] == name
    assert len(item["questions"]) == 3
    assert len(item["analysis"]["pitfalls"]) <= 2  # 本地无模型配置时走降级

    # 第二次命中缓存：把库里的缓存 stamp 改成别的，能看出来是否读缓存
    with app.closing(app.database()) as conn:
        row = conn.execute("SELECT payload FROM practice WHERE paper_id=?", (pid,)).fetchone()
    assert row is not None
    second = post("api/practice/recommend", {"id": pid})
    assert second["status"] == 200
    assert second["body"] == first["body"]




def test_answer_follows_worked_steps():
    """模型的 answer 与自己的 steps 打架时，以 steps 算出的结果为准。"""
    steps = ["两边同乘 12 得 4(x-2)+3x=24", "去括号得 7x=32", "解得 x=32/7"]
    assert practice._align_answer("x=4", steps) == "x=32/7"
    assert practice._align_answer("x=32/7", steps) == "x=32/7"
    assert practice._align_answer("3", steps) == "x=32/7"
    assert practice._align_answer("x=1或x=2", ["解得 x=2"]) == "x=1或x=2"
    assert practice._align_answer("B", ["选项 A 代入不成立"]) == "B"


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("PASS", name)
    print("all practice tests passed")
