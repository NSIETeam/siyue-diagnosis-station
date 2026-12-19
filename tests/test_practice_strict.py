#!/usr/bin/env python3
"""个性化推题的严格回归：边界、真实题库、接口协议、缓存失效与并发。

直接运行：python tests/test_practice_strict.py
依赖 tests/test_practice.py 提供的隔离数据库与 WSGI 请求助手。
"""
import io
import json
import os
from pathlib import Path
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_practice as base  # noqa: E402

practice = base.practice
app = base.app
ROOT = Path(base.ROOT)


def ai_question(no=1, kind="解答", choices=None, answer=None, steps=None, pitfalls=None):
    return {
        "prompt": "新编同类题 %d：解方程 x+%d=%d" % (no, no, no * 2),
        "choices": choices or [],
        "answer": answer if answer is not None else "x=%d" % no,
        "type": kind,
        "difficulty": "中",
        "pitfalls": pitfalls if pitfalls is not None else ["去分母时漏乘常数项", "移项时忘记变号"],
        "steps": steps if steps is not None else ["第一步：移项", "第二步：合并同类项", "第三步：解得 x=%d" % no],
    }


def payload(new_questions):
    return json.dumps({
        "analysis": {"knowledge": "测试知识点", "type": "解答", "difficulty": "中",
                     "pitfalls": ["具体卡点一", "具体卡点二"],
                     "steps": ["第一步", "第二步", "第三步"]},
        "bank_notes": [],
        "new_questions": new_questions,
    }, ensure_ascii=False)


def unknown_record():
    return {"id": "strict-unknown", "verdicts": [
        {"n": "1", "topicId": "strict-no-such-topic", "topic": "未入库知识点", "type": "解答",
         "level": "中", "verdict": "wrong", "full": 10, "got": 2, "reason": "步骤缺失"}]}


def test_natural_question_order_and_top_four():
    verdicts = []
    for no in ("10", "2", "11", "1", "3", "12"):
        verdicts.append({"n": no, "topicId": "x", "topic": "x", "type": "解答", "level": "中",
                         "full": 10, "got": 4, "verdict": "wrong"})
    rows = practice.lost_items({"verdicts": verdicts}, 4)
    assert len(rows) == 4
    assert [r["n"] for r in rows] == ["1", "2", "3", "10"], [r["n"] for r in rows]


def test_score_sanitization_rejects_nonfinite_and_clamps():
    assert practice._num(float("nan")) is None
    assert practice._num(float("inf")) is None
    assert practice._num("-inf") is None
    rows = practice.lost_items({"verdicts": [
        {"n": "1", "full": 10, "got": -3, "topicId": "a"},
        {"n": "2", "full": 10, "got": 99, "topicId": "a"},
        {"n": "3", "full": float("inf"), "got": 0, "topicId": "a"},
        {"n": "4", "full": 10, "got": float("nan"), "verdict": "half", "topicId": "a"},
    ]})
    assert [(r["n"], r["lost"]) for r in rows] == [("1", 10), ("4", 5)], rows


def test_every_real_topic_has_three_unique_usable_questions():
    by_topic, topics = practice.load_bank(ROOT)
    distribution = {}
    for tid, topic in topics.items():
        diag = (topic.get("diagnostic_question") or {})
        diag = diag.get("question") if isinstance(diag, dict) else ""
        picks = practice.match_bank(by_topic, tid, {practice._text(diag, 2000)}, 99)
        prompts = [practice._text(q.get("prompt"), 2000) for q in picks]
        assert len(prompts) == len(set(prompts)), tid
        assert all(p and p != practice._text(diag, 2000) for p in prompts), tid
        distribution[len(picks)] = distribution.get(len(picks), 0) + 1
        assert len(picks) >= 3, (tid, topic.get("name"), len(picks))
    assert len(topics) == 4068
    assert distribution == {3: 3831, 4: 164, 5: 73}, distribution


def test_ai_short_output_retries_and_never_duplicates():
    calls = []

    def chat(messages, max_tokens=2000):
        calls.append(max_tokens)
        first = ai_question(1)
        if len(calls) == 1:
            bad_choice = ai_question(9, kind="选择", choices=["A. 1", "B. 2"], answer="B")
            return payload([first, first, bad_choice])
        return payload([ai_question(1), ai_question(2), ai_question(3)])

    out = practice.recommend(unknown_record(), ROOT, chat)
    questions = out["items"][0]["questions"]
    assert len(calls) == 2, calls
    assert calls == [4096, 3400], calls  # 第一次补 3 道，第二次只补剩余 2 道
    assert len(questions) == 3, questions
    prompts = [q["prompt"] for q in questions]
    assert len(set(prompts)) == 3
    assert all(q["source"] == "ai" for q in questions)


def test_ai_question_validation_is_strict():
    item = {"type": "选择", "level": "中"}
    valid = ai_question(1, kind="选择", choices=["A. 1", "B. 2", "C. 3", "D. 4"], answer="B.")
    got = practice._ai_item(valid, item, "知识点")
    assert got and got["answer"] == "B" and len(got["choices"]) == 4
    invalid = [
        ai_question(1, kind="选择", choices=["A. 1", "B. 2"], answer="B"),
        ai_question(1, kind="选择", choices=["A. 1", "B. 2", "C. 3", "D. 4"], answer="E"),
        ai_question(1, steps=["只有一步", "只有两步"]),
        ai_question(1, pitfalls=["只有一条"]),
        ai_question(1, answer="", steps=["没有答案一", "没有答案二", "没有答案三"]),
    ]
    assert [practice._ai_item(raw, item, "知识点") for raw in invalid] == [None] * len(invalid)


def test_missing_topic_id_falls_back_to_unique_topic_name():
    by_name = {}
    for tid, topic in base.TOPICS.items():
        by_name.setdefault(topic.get("name"), []).append(tid)
    tid, topic = next((tid, base.TOPICS[tid]) for tid in base.TOPICS
                      if len(by_name.get(base.TOPICS[tid].get("name"), [])) == 1
                      and len(practice.match_bank(base.BY_TOPIC, tid, {""}, 3)) == 3)
    rec = base.record_of([("", topic["name"])])
    diag = ((topic.get("diagnostic_question") or {}).get("question") or "").strip()
    bank_ids = [q["id"] for q in practice.match_bank(base.BY_TOPIC, tid, {diag}, 3)]
    chat, calls = base.fake_chat(topic["name"], bank_ids, 3)
    out = practice.recommend(rec, ROOT, chat)
    item = out["items"][0]
    assert item["topicId"] == tid
    assert len(item["questions"]) == 3 and all(q["source"] == "bank" for q in item["questions"])
    assert len(calls) == 1  # 仍要生成错题与题库题解析，但不能走 AI 新编题


def test_persistent_shortage_is_explicit_not_fake_success():
    calls = []

    def chat(messages, max_tokens=2000):
        calls.append(max_tokens)
        return payload([])

    out = practice.recommend(unknown_record(), ROOT, chat)
    item = out["items"][0]
    assert len(calls) == 2
    assert item["questions"] == []
    assert "0/3" in item["note"], item["note"]


def test_parse_json_variants_and_rejections():
    assert practice.parse_json('```json\n{"a":1}\n```') == {"a": 1}
    assert practice.parse_json('前言 {"a":{"text":"}"}} 后记') == {"a": {"text": "}"}}
    for bad in ("", "抱歉，无法完成", "[]", "{broken"):
        try:
            value = practice.parse_json(bad)
            assert bad == "[]" and value == []
        except ValueError:
            assert bad != "[]"


def seed(pid, verdicts, staff="00000000-0000-0000-0000-000000000000"):
    with app.closing(app.database()) as conn, conn:
        conn.execute("""INSERT OR REPLACE INTO paper(id,staff,student,student_name,title,subject,grade,
                        created_at,updated_at,pages,status,verdicts,note,score,total)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (pid, staff, "s1", "严格测试", "严格测试卷", "math", "七年级",
                      "2026-12-19T09:00:00+08:00", "2026-12-19T09:00:00+08:00", "{}", "done",
                      json.dumps(verdicts, ensure_ascii=False), "", 0, 10))
    return pid


def raw_request(raw, *, method="POST", content_type="application/json", headers=None):
    env = {
        "PATH_INFO": "/diagnostics/api/practice/recommend", "REQUEST_METHOD": method, "QUERY_STRING": "",
        "CONTENT_TYPE": content_type, "CONTENT_LENGTH": str(len(raw)),
        "wsgi.input": io.BytesIO(raw), "wsgi.url_scheme": "https", "HTTP_HOST": "www.siyuejn.com",
        "HTTP_ORIGIN": app.ORIGIN, "HTTP_SEC_FETCH_SITE": "same-origin", "HTTP_X_DIAGNOSTICS_USER": "dev",
    }
    env.update(headers or {})
    box = {}

    def start(status, hs):
        box["status"] = int(status.split()[0])
        box["headers"] = dict(hs)

    box["body"] = b"".join(app.application(env, start))
    return box


def test_api_protocol_matrix():
    pid = seed("strict-protocol", [])
    assert raw_request(b"{}", method="GET")["status"] == 405
    assert raw_request(b"{}", content_type="text/plain")["status"] == 415
    assert raw_request(b"{}", content_type="application/json; charset=utf-8")["status"] == 400  # 缺 id
    assert raw_request(b"x" * 8193)["status"] == 413
    assert raw_request(b"{broken")["status"] == 400
    assert raw_request(b"[]")["status"] == 400
    assert raw_request(json.dumps({"id": 123}).encode())["status"] == 400
    assert raw_request(json.dumps({"id": pid, "extra": 1}).encode())["status"] == 400
    assert raw_request(json.dumps({"id": pid, "refresh": "yes"}).encode())["status"] == 400
    assert raw_request(json.dumps({"id": pid}).encode(), headers={"HTTP_SEC_FETCH_SITE": "cross-site"})["status"] == 403
    ok = raw_request(json.dumps({"id": pid, "refresh": False}).encode(), content_type="application/json; charset=utf-8")
    assert ok["status"] == 200, ok["body"]
    assert ok["headers"]["Cache-Control"] == "private, no-store"
    assert ok["headers"]["Content-Type"].startswith("application/json")


def test_other_staff_record_is_not_enumerable():
    pid = seed("strict-other-owner", [], staff="11111111-1111-1111-1111-111111111111")
    assert base.post("api/practice/recommend", {"id": pid})["status"] == 404


def test_cache_stamp_refresh_and_corrupt_payload():
    pid = seed("strict-cache", [])
    calls = []
    original = app.practice.recommend

    def fake(rec, root, chat):
        calls.append(rec["updated_at"])
        return {"items": [], "perItem": 3, "maxItems": 4, "errored": [], "ai": True}

    app.practice.recommend = fake
    try:
        assert base.post("api/practice/recommend", {"id": pid})["status"] == 200
        assert base.post("api/practice/recommend", {"id": pid})["status"] == 200
        assert len(calls) == 1
        with app.closing(app.database()) as conn, conn:
            conn.execute("UPDATE paper SET updated_at=? WHERE id=?", ("2026-12-19T10:00:00+08:00", pid))
        assert base.post("api/practice/recommend", {"id": pid})["status"] == 200
        assert len(calls) == 2
        assert base.post("api/practice/recommend", {"id": pid, "refresh": True})["status"] == 200
        assert len(calls) == 3
        with app.closing(app.database()) as conn, conn:
            conn.execute("UPDATE practice SET payload='not-json' WHERE paper_id=?", (pid,))
        assert base.post("api/practice/recommend", {"id": pid})["status"] == 200
        assert len(calls) == 4
    finally:
        app.practice.recommend = original


def test_full_marks_do_not_call_model():
    pid = seed("strict-full-marks", [{"n": "1", "topicId": "x", "topic": "x", "type": "解答",
                                      "level": "中", "verdict": "right", "full": 10, "got": 10}])
    original = app.model_chat

    def forbidden(*args, **kwargs):
        raise AssertionError("满分记录不应调用模型")

    app.model_chat = forbidden
    try:
        res = base.post("api/practice/recommend", {"id": pid})
        assert res["status"] == 200
        assert json.loads(res["body"])["items"] == []
    finally:
        app.model_chat = original


def test_infrastructure_failure_is_json_502():
    pid = seed("strict-infra-error", [])
    original = app.practice.recommend

    def broken(*args, **kwargs):
        raise OSError("题库文件暂时不可读")

    app.practice.recommend = broken
    try:
        res = base.post("api/practice/recommend", {"id": pid, "refresh": True})
        assert res["status"] == 502
        assert res["headers"]["Content-Type"].startswith("application/json")
        assert json.loads(res["body"])["error"] == "推题生成失败"
    finally:
        app.practice.recommend = original


def test_concurrent_opens_generate_only_once():
    pid = seed("strict-concurrency", [])
    original = app.practice.recommend
    calls = []
    count_lock = threading.Lock()

    def slow(rec, root, chat):
        with count_lock:
            calls.append(rec["id"])
        time.sleep(0.25)
        return {"items": [], "perItem": 3, "maxItems": 4, "errored": [], "ai": True}

    app.practice.recommend = slow
    barrier = threading.Barrier(7)
    results = []

    def worker():
        barrier.wait()
        results.append(base.post("api/practice/recommend", {"id": pid}))

    threads = [threading.Thread(target=worker) for _ in range(6)]
    try:
        for thread in threads:
            thread.start()
        barrier.wait()
        for thread in threads:
            thread.join(10)
        assert not any(thread.is_alive() for thread in threads)
        assert [r["status"] for r in results] == [200] * 6, results
        assert len(calls) == 1, calls
    finally:
        app.practice.recommend = original


if __name__ == "__main__":
    import traceback
    tests = [(name, fn) for name, fn in sorted(globals().items()) if name.startswith("test_") and callable(fn)]
    failures = []
    for name, fn in tests:
        started = time.perf_counter()
        try:
            fn()
        except Exception:
            failures.append(name)
            print("FAIL %-52s %.3fs" % (name, time.perf_counter() - started))
            traceback.print_exc()
        else:
            print("PASS %-52s %.3fs" % (name, time.perf_counter() - started))
    print("%d passed, %d failed, %d total" % (len(tests) - len(failures), len(failures), len(tests)))
    if failures:
        print("failed:", ", ".join(failures))
        raise SystemExit(1)
