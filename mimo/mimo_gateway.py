"""MiMo 调用网关：把「谁能调、调多少、花多少、什么时候停」收在一处。

两个平台共用同一份限制逻辑，理由：一旦两边各写一份，就一定会有一边忘了限流，
而漏的那一边通常就是暴露在公网的那一边。

限制分五层（从外到内）：
  1. 任务白名单   —— 前端只能选任务名，不能自带 system prompt；任务表在服务端
  2. 单请求体量   —— 文本 / 图片数量 / 单图体积
  3. 用户级频控   —— 每分钟次数（内存滑动窗口）+ 每日次数 + 每日费用上限
  3b.平台级频控   —— 全平台每分钟调用上限，护住 MiMo 那把 key（实测约 100/min 触顶）
  4. 平台级预算   —— 全局每日费用上限（防一个校区把额度烧光）
  5. 熔断         —— 同一用户连续失败 N 次，冷却期内直接拒，逼回退规则链路

另外还有两件必须做的事：
  · 审计：每次调用落 SQLite（谁、什么任务、多少 token、多少钱、多久、成功否）
  · 急停：MIMO_KILL_SWITCH=1 时所有调用立即拒绝，不需要改代码或发版

用法：
    gw = Gateway(db_path="/var/lib/siyue-diagnostics/llm.db",
                 client_factory=lambda: Client.from_env(),
                 tasks={"paper_recognize": {...}})
    gw.run(actor="teacher-01", task="paper_recognize", messages=[...])
"""

from __future__ import annotations

import os
import sqlite3
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from mimo_client import Client, MiMoError, Result


class LimitExceeded(RuntimeError):
    """拒绝调用。code 给前端分辨：该提示什么、要不要降级。"""

    def __init__(self, code: str, message: str, retry_after: int = 0):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retry_after = retry_after


@dataclass
class Limits:
    user_daily_calls: int = 60          # 单个老师一天最多 60 次（一份卷子 1–3 次，够用）
    user_daily_cost: float = 3.0        # 元；flash 单价下 3 元约等于 1.5M 输入 token
    user_rpm: int = 6                   # 每分钟次数，防手抖连点与脚本刷
    max_inflight: int = 6               # 本进程同时在飞的请求数；必须 ≥ 作业队列 worker 数
    global_rpm: int = 60                # 全平台每分钟调用上限：MiMo 单 key 实测约 100/min 触顶，
                                        # 留四成余量给突发和别的工具共用同一把 key
    global_daily_cost: float = 60.0     # 全平台每日预算
    max_text_bytes: int = 64 * 1024
    max_images: int = 3
    max_image_bytes: int = 4 * 1024 * 1024
    fail_threshold: int = 5             # 连续失败几次触发熔断
    cooldown_seconds: int = 300


@dataclass
class TaskSpec:
    """一个任务的全部服务端约定。前端只传 payload，看不到这些。"""

    system: str
    schema: str = ""
    max_tokens: int = 2048
    thinking: str = "disabled"
    json_mode: bool = False
    temperature: float | None = 0.3
    max_images: int = 0
    label: str = ""


@dataclass
class DayUsage:
    calls: int = 0
    cost: float = 0.0
    denied: int = 0
    failed: int = 0


class _RateWindow:
    """滑动窗口限流。内存实现：单机单进程够用，多进程部署要换 Redis。"""

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str) -> int:
        """返回需要等待的秒数；0 表示放行。"""
        now = time.time()
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= self.per_minute:
                return max(1, int(60 - (now - q[0])) + 1)
            q.append(now)
            return 0


class Gateway:
    def __init__(
        self,
        db_path: str,
        client_factory: Callable[[], Client],
        tasks: dict[str, TaskSpec],
        limits: Limits | None = None,
        kill_switch_env: str = "MIMO_KILL_SWITCH",
        coord: Any = None,
    ):
        self.db_path = db_path
        self.client_factory = client_factory
        self.tasks = dict(tasks)
        self.limits = limits or Limits()
        self.kill_switch_env = kill_switch_env
        self._coord = coord
        # 多机部署必须让限流和配额走同一个共享后端：否则每台机器各算各的 rpm 与预算，
        # 三台机器就会把「全平台 ¥60/天」变成 ¥180/天，而且没人看得出来。
        shared = bool(coord is not None and getattr(coord, "shared", False))
        if shared:
            self._rate = coord.rate.window("user", self.limits.user_rpm)
            self._global_rate = coord.rate.window("global", self.limits.global_rpm)
        else:
            self._rate = _RateWindow(self.limits.user_rpm)
            self._global_rate = _RateWindow(self.limits.global_rpm)   # 全平台一把，护住 key 本身
        self._sem = threading.Semaphore(self.limits.max_inflight)
        self._fails: dict[str, tuple[int, float]] = {}   # actor -> (连续失败数, 冷却截止)
        self._lock = threading.Lock()
        self._ensure_db()

    # ------------------------------------------------------------ 存储
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _ensure_db(self) -> None:
        parent = os.path.dirname(os.path.abspath(self.db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with self._connect() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS llm_calls(
                ts TEXT NOT NULL, day TEXT NOT NULL, actor TEXT NOT NULL, task TEXT NOT NULL,
                model TEXT, prompt_tokens INT DEFAULT 0, completion_tokens INT DEFAULT 0,
                reasoning_tokens INT DEFAULT 0, cached_tokens INT DEFAULT 0,
                cost REAL DEFAULT 0, latency_ms INT DEFAULT 0, ok INT DEFAULT 0,
                note TEXT DEFAULT '')""")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_llm_day_actor ON llm_calls(day, actor)")
            conn.execute("""CREATE TABLE IF NOT EXISTS llm_denied(
                ts TEXT NOT NULL, day TEXT NOT NULL, actor TEXT NOT NULL, task TEXT NOT NULL,
                code TEXT NOT NULL, note TEXT DEFAULT '')""")

    @staticmethod
    def _day() -> str:
        return time.strftime("%Y-%m-%d")

    def usage_today(self, actor: str | None = None) -> DayUsage:
        day = self._day()
        with self._connect() as conn:
            if actor:
                row = conn.execute(
                    "SELECT COUNT(*) c, COALESCE(SUM(cost),0) s, "
                    "COALESCE(SUM(CASE WHEN ok=0 THEN 1 ELSE 0 END),0) f "
                    "FROM llm_calls WHERE day=? AND actor=?", (day, actor)).fetchone()
                denied = conn.execute("SELECT COUNT(*) FROM llm_denied WHERE day=? AND actor=?",
                                      (day, actor)).fetchone()[0]
            else:
                row = conn.execute(
                    "SELECT COUNT(*) c, COALESCE(SUM(cost),0) s, "
                    "COALESCE(SUM(CASE WHEN ok=0 THEN 1 ELSE 0 END),0) f "
                    "FROM llm_calls WHERE day=?", (day,)).fetchone()
                denied = conn.execute("SELECT COUNT(*) FROM llm_denied WHERE day=?", (day,)).fetchone()[0]
        usage = DayUsage(calls=row["c"], cost=round(row["s"], 4), denied=denied, failed=row["f"])
        if self._coord is not None and getattr(self._coord, "quota", None) is not None:
            # 决策要用共享计数：本机 sqlite 只记「这台机器发过什么」，
            # 多机时它天然少算别人的量，拿它做限额判断等于没限。
            calls, cost = self._coord.quota.get(day, actor)
            usage.calls, usage.cost = calls, cost
        return usage

    def _record(self, actor: str, task: str, result: Result | None, ok: bool, note: str = "") -> None:
        r = result
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO llm_calls(ts,day,actor,task,model,prompt_tokens,completion_tokens,"
                "reasoning_tokens,cached_tokens,cost,latency_ms,ok,note) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (time.strftime("%Y-%m-%d %H:%M:%S"), self._day(), actor, task,
                 (r.model if r else ""), (r.usage.prompt_tokens if r else 0),
                 (r.usage.completion_tokens if r else 0), (r.usage.reasoning_tokens if r else 0),
                 (r.usage.cached_tokens if r else 0),
                 (r.usage.cost(r.model) if r else 0.0), (r.latency_ms if r else 0),
                 1 if ok else 0, note[:200]))
        # 共享配额跟着记账：次数一定 +1（失败也算一次尝试，与 sqlite 的 COUNT 对齐），
        # 花费按实际 token 计。全平台花费单独一把 key，用来守 ¥/天 总预算。
        if self._coord is not None and getattr(self._coord, "quota", None) is not None:
            cost = r.usage.cost(r.model) if r else 0.0
            try:
                self._coord.quota.add(self._day(), actor, 1, cost)
                if cost:
                    self._coord.quota.add(self._day(), None, 0, cost)
            except Exception:      # 记账失败不能让已经成功的调用变成失败
                pass

    def _deny(self, actor: str, task: str, code: str, note: str) -> None:
        try:
            with self._connect() as conn:
                conn.execute("INSERT INTO llm_denied(ts,day,actor,task,code,note) VALUES(?,?,?,?,?,?)",
                             (time.strftime("%Y-%m-%d %H:%M:%S"), self._day(), actor, task, code, note[:200]))
        except sqlite3.Error:
            pass

    # ------------------------------------------------------------ 限制
    def guard(self, actor: str, task: str, text: str = "", images: int = 0) -> TaskSpec:
        """在发请求之前把该拦的全拦掉。抛 LimitExceeded。"""
        spec = self.tasks.get(task)
        if spec is None:
            raise LimitExceeded("unknown_task", "这个任务不在白名单里")
        if os.environ.get(self.kill_switch_env) == "1":
            raise LimitExceeded("kill_switch", "模型调用已被管理员临时关闭，请用规则链路")

        # 体量
        if len(text.encode("utf-8")) > self.limits.max_text_bytes:
            raise LimitExceeded("too_large", f"文本超过 {self.limits.max_text_bytes // 1024}KB")
        cap = min(self.limits.max_images, spec.max_images) if spec.max_images else self.limits.max_images
        if images > cap:
            raise LimitExceeded("too_many_images", f"一次最多 {cap} 张图")

        # 频控：先量全平台的量，再量这个人的量
        # 顺序不能反：反了就是「先扣掉个人额度再被平台拦住」，老师白白少一次
        gwait = self._global_rate.hit("")
        if gwait:
            raise LimitExceeded("global_rate", f"平台整体排满，{gwait} 秒后自动重试",
                                retry_after=gwait)
        wait = self._rate.hit(actor)
        if wait:
            raise LimitExceeded("rate", f"点太快了，{wait} 秒后再试", retry_after=wait)

        # 熔断
        with self._lock:
            fails, until = self._fails.get(actor, (0, 0.0))
        if fails >= self.limits.fail_threshold and time.time() < until:
            raise LimitExceeded("cooldown", f"连续失败 {fails} 次，已暂停 {int(until - time.time())} 秒", 
                                retry_after=int(until - time.time()))

        # 用户/平台预算
        mine = self.usage_today(actor)
        if mine.calls >= self.limits.user_daily_calls:
            raise LimitExceeded("quota_calls", f"今天的调用次数用完了（{self.limits.user_daily_calls} 次）")
        if mine.cost >= self.limits.user_daily_cost:
            raise LimitExceeded("quota_cost", f"今天的额度用完了（¥{self.limits.user_daily_cost}）")
        total = self.usage_today()
        if total.cost >= self.limits.global_daily_cost:
            raise LimitExceeded("budget", "平台今日预算已用完，请联系管理员")
        return spec

    def _mark_fail(self, actor: str) -> None:
        with self._lock:
            fails, _ = self._fails.get(actor, (0, 0.0))
            fails += 1
            until = time.time() + self.limits.cooldown_seconds if fails >= self.limits.fail_threshold else 0.0
            self._fails[actor] = (fails, until)

    def _mark_ok(self, actor: str) -> None:
        with self._lock:
            self._fails.pop(actor, None)

    # ------------------------------------------------------------ 调用
    def run(
        self,
        actor: str,
        task: str,
        messages: Sequence[dict[str, Any]],
        text: str = "",
        images: int = 0,
        want_json: bool | None = None,
    ) -> tuple[Any, Result]:
        """返回 (解析后的数据或文本, 原始 Result)。失败抛 LimitExceeded / MiMoError。"""
        try:
            spec = self.guard(actor, task, text=text, images=images)
        except LimitExceeded as exc:
            # 拒绝也要留痕：老师被拦了却没人知道，是运维最讨厌的情况
            self._deny(actor, task, exc.code, exc.message)
            raise
        if not self._sem.acquire(timeout=8):
            self._deny(actor, task, "busy", "并发已满")
            raise LimitExceeded("busy", "这个账号已有请求在跑，稍后再试", retry_after=5)
        try:
            client = self.client_factory()
            use_json = spec.json_mode if want_json is None else want_json
            try:
                if use_json:
                    data, res, repaired = client.chat_json(
                        messages, schema_hint=spec.schema,
                        max_completion_tokens=spec.max_tokens,
                        thinking=spec.thinking, temperature=spec.temperature)
                    self._record(actor, task, res, True, "repaired" if repaired else "")
                    self._mark_ok(actor)
                    return data, res
                res = client.chat(messages, max_completion_tokens=spec.max_tokens,
                                  thinking=spec.thinking, temperature=spec.temperature)
                self._record(actor, task, res, True, "")
                self._mark_ok(actor)
                return res.text, res
            except MiMoError as exc:
                self._record(actor, task, None, False, str(exc)[:160])
                self._mark_fail(actor)
                raise
        finally:
            self._sem.release()


# ---------------------------------------------------------------- 自测
if __name__ == "__main__":
    import json
    import sys

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    db = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "out", "gateway-test.db")
    tasks = {
        "ping": TaskSpec(system="只回一个字。", max_tokens=32, label="连通性"),
        "json_probe": TaskSpec(system="只输出 JSON。", schema='{"ok":true}', max_tokens=128,
                               json_mode=True, label="结构化"),
    }
    lim = Limits(user_daily_calls=3, user_daily_cost=1.0, user_rpm=2, max_inflight=1)
    gw = Gateway(db_path=db, client_factory=lambda: Client.from_env(), tasks=tasks, limits=lim)

    msgs = [{"role": "user", "content": "ping"}]
    for i in range(5):
        try:
            out, res = gw.run("selftest", "ping", msgs)
            print(f"#{i+1} ok: {out!r} · {res.latency_ms}ms · ¥{res.usage.cost(res.model):.6f}")
        except LimitExceeded as exc:
            print(f"#{i+1} denied[{exc.code}]: {exc.message}")
        except MiMoError as exc:
            print(f"#{i+1} mimo-error: {exc}")
    print("usage:", gw.usage_today("selftest"))
    print("unknown task:", end=" ")
    try:
        gw.run("selftest", "rm -rf", msgs)
    except LimitExceeded as exc:
        print(exc.code, exc.message)
