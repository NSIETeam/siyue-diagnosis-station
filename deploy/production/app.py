"""Same-origin campus diagnosis. The existing printing service owns staff sessions."""
import hashlib
import html
import json
import mimetypes
import os
import re
import secrets
import shutil
import sqlite3
import sys
import threading
import uuid
import weakref
from contextlib import closing
from datetime import datetime, timezone, timedelta
from http import HTTPStatus
from http.client import HTTPConnection, HTTPException
from http.cookies import SimpleCookie, CookieError
from pathlib import Path
from urllib.parse import parse_qs, urlencode

import bank_search
import practice

ROOT = Path(os.environ.get("DIAG_WEB", "/opt/siyue-diagnostics/current/web")).resolve()
DB = os.environ.get("DIAG_DB", "/var/lib/siyue-diagnostics/activity.sqlite3")
ORIGIN = os.environ.get("DIAG_ORIGIN", "https://www.siyuejn.com")
AUTH_PORT = int(os.environ.get("DIAG_AUTH_PORT", "5082"))
BASE = "/diagnostics/"
SUBJECTS = dict(math="数学", chinese="语文", english="英语", physics="物理", chemistry="化学",
                biology="生物", history="历史", geography="地理", science="科学", morality="道德与法治")
PAPERS = Path(os.environ.get("DIAG_PAPERS", "/var/lib/siyue-diagnostics/papers")).resolve()
PAPER_ROLES = ("original", "student", "answer")
PAPER_MAX_PAGE = 6 * 1024 * 1024
PAPER_MAX_BODY = 320 * 1024
PAPER_MAX_REPORT = 256 * 1024
PAPER_PAGE_EXT = dict(jpg="image/jpeg", png="image/png", pdf="application/pdf")
ANNOT = Path(os.environ.get("DIAG_ANNOT", "/var/lib/siyue-diagnostics/annotations")).resolve()
MODEL = Path(os.environ.get("DIAG_MODEL", "/var/lib/siyue-diagnostics/model.json")).resolve()
ANNOT_TAGS = ("copy", "layout", "interact", "data", "bug")
ANNOT_TAG_NAME = dict(copy="文案", layout="布局", interact="交互", data="数据", bug="问题")
ANNOT_PAGE_RE = re.compile(r"^[A-Za-z0-9_./-]{1,120}$")
ANNOT_LOCK = threading.Lock()
# 同一份诊断同时被打开多次时只生成一次，避免重复调用模型。弱引用不会累积空锁。
_PRACTICE_LOCKS = weakref.WeakValueDictionary()
_PRACTICE_LOCKS_GUARD = threading.Lock()
DEV = os.environ.get("DIAG_DEV") == "1"
EVENTS = dict(bank_searched="查找联合题库", report_observation_saved="保存报告观察", practice_printed="打印诊断练习题单", practice_recommended="生成个性化推题", school_paper_updated="更新校卷样本", diagnostic_started="开始诊断", diagnostic_paused="暂存诊断", diagnostic_resumed="继续诊断",
              diagnostic_completed="完成诊断", diagnostic_abandoned="结束未完成诊断",
              diagnostic_report_opened="查看诊断报告", report_opened="查看诊断报告",
              diagnostic_retest_started="开始复测", retest_started="开始复测", student_saved="保存学生登记",
              lead_added="加入线索池", lead_removed="移出线索池", profile_saved="保存学生档案",
              wrongbook_printed="打开错题打印", plan_saved="保存补漏计划", question_answered="提交作答",
              profile_deleted="删除学生档案", backup_exported="导出档案备份", backup_imported="导入档案备份",
              wrongbook_changed="更新错题本", graph_selected="查看知识点")
PAGES = {"v2/index.html":"打开新版学情诊断","v2/sample.html":"查看示例诊断报告","v2/paper.html":"打开试卷诊断",
         "v2/practice.html":"打开个性化推题",
         "index.html":"打开诊断首页","explore/index.html":"打开知识图谱","diagnose/index.html":"打开高级诊断",
         "children/history.html":"打开诊断历史","children/index.html":"打开学生档案","wrongbook/index.html":"打开错题本",
         "finals/index.html":"打开补漏计划","kp/index.html":"打开知识点索引","kp/detail":"打开知识点资料",
         "leads":"打开线索池","manual":"打开校区操作手册","activity":"查看操作记录"}
TZ = timezone(timedelta(hours=8))

def database():
    conn = sqlite3.connect(DB, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn

def initialize():
    with closing(database()) as conn, conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("""CREATE TABLE IF NOT EXISTS activity (
                    seq INTEGER PRIMARY KEY, staff TEXT NOT NULL, actor TEXT NOT NULL, event_id TEXT NOT NULL,
                    action TEXT NOT NULL, subject TEXT NOT NULL, quantity INTEGER, at TEXT NOT NULL,
                    UNIQUE (staff,event_id))""")
        conn.execute("CREATE INDEX IF NOT EXISTS activity_staff ON activity(staff,seq DESC)")
        conn.execute("""CREATE TABLE IF NOT EXISTS paper (
                    id TEXT PRIMARY KEY, staff TEXT NOT NULL, student TEXT NOT NULL,
                    student_name TEXT NOT NULL, title TEXT NOT NULL, subject TEXT NOT NULL,
                    grade TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    pages TEXT NOT NULL DEFAULT '{}', status TEXT NOT NULL DEFAULT 'draft',
                    verdicts TEXT NOT NULL DEFAULT '[]', note TEXT NOT NULL DEFAULT '',
                    score REAL, total REAL)""")
        conn.execute("CREATE INDEX IF NOT EXISTS paper_staff ON paper(staff,created_at DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS paper_student ON paper(staff,student,created_at DESC)")
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(paper)")}
        if "share_token" not in cols:
            conn.execute("ALTER TABLE paper ADD COLUMN share_token TEXT")
        if "report" not in cols:
            conn.execute("ALTER TABLE paper ADD COLUMN report TEXT")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS paper_share_token ON paper(share_token) WHERE share_token IS NOT NULL")
        # 诊断后的个性化推题：按记录缓存，记录改了就重算
        conn.execute("""CREATE TABLE IF NOT EXISTS practice (
                    paper_id TEXT PRIMARY KEY, stamp TEXT NOT NULL,
                    payload TEXT NOT NULL, updated_at TEXT NOT NULL)""")

def record(actor, event_id, action, subject="", count=None):
    with closing(database()) as conn, conn:
        conn.execute("""INSERT INTO activity(staff,actor,event_id,action,subject,quantity,at) VALUES (?,?,?,?,?,?,?)
                        ON CONFLICT(staff,event_id) DO NOTHING""",
                     (actor["id"], actor["name"], event_id, action, subject, count, datetime.now(TZ).isoformat(timespec="seconds")))

def session_token(env):
    cookies = SimpleCookie()
    try:
        cookies.load(env.get("HTTP_COOKIE", ""))
    except CookieError:
        return None
    # The host-only cookie takes precedence over the legacy cookie, matching the printing platform.
    value = cookies.get("__Host-siyue_web_session") or cookies.get("siyue_print_session")
    return value.value if value and re.fullmatch(r"[0-9a-fA-F]{64}", value.value) else None


def session(env):
    token = session_token(env)
    if not token:
        return 401, None
    conn = HTTPConnection("127.0.0.1", AUTH_PORT, timeout=5)
    try:
        conn.request("GET", "/api/me", headers={"Authorization":"Bearer "+token,"Accept":"application/json"})
        res = conn.getresponse()
        if res.status in (401, 403):
            return res.status, None
        if res.status != 200:
            return 503, None
        staff = json.loads(res.read(16000))
        if staff.get("mustChangePassword"):
            return 403, None
        staff_id = str(uuid.UUID(staff["id"]))
        return 200, {"id":staff_id, "key":hashlib.sha256(("siyue-diagnostic:"+staff_id).encode()).hexdigest()[:32],
                     "name":str(staff["name"])[:160], "admin":staff.get("role") == "admin"}
    except (ValueError, KeyError, TypeError, OSError, HTTPException):
        return 503, None
    finally:
        conn.close()

NO_STORE = "private, no-store"

def cache_for(rel):
    """静态资源才是唯一能长缓存的东西：文件名带版本号，内容不会变。

    HTML 每页都按登录人注入（inject），JSON 都是实时数据，一律 no-store；
    自家脚本改一次就变，给 5 分钟；vendor 目录带版本号，给 7 天。
    """
    if rel.startswith("assets/vendor/"):
        return "private, max-age=604800"
    if rel.startswith(("assets/", "v2/")) and not rel.endswith((".html", "/")):
        return "private, max-age=300"
    return NO_STORE

def result(start, code, body=b"", mime="text/plain; charset=utf-8", headers=(), head=False, cache=NO_STORE):
    if isinstance(body,str):
        body = body.encode()
    start(f"{code} {HTTPStatus(code).phrase}", [("Content-Type",mime),("Content-Length",str(len(body))),
          ("Cache-Control",cache),("X-Content-Type-Options","nosniff"),("X-Robots-Tag","noindex, nofollow"),
          ("Referrer-Policy","same-origin"), *headers])
    return [] if head else [body]

def event_input(env):
    if env.get("HTTP_ORIGIN") != ORIGIN or env.get("HTTP_SEC_FETCH_SITE") not in (None,"same-origin"):
        return 403, None
    if env.get("CONTENT_TYPE","").split(";")[0] != "application/json":
        return 415, None
    try:
        size = int(env.get("CONTENT_LENGTH") or "0")
        if not 1 <= size <= 1024:
            return 413, None
        e = json.loads(env["wsgi.input"].read(size))
        if not isinstance(e,dict) or e.keys()-{"id","event","subject","count"}:
            return 400, None
        ident = str(uuid.UUID(e["id"]))
        name, sub, count = e["event"], e.get("subject",""), e.get("count")
        if name not in EVENTS or (sub and sub not in SUBJECTS) or not isinstance(sub,str):
            return 400, None
        if count is not None and (type(count) is not int or not 0 <= count <= 100000):
            return 400, None
        return 200, (ident, name, sub, count)
    except (ValueError, KeyError, TypeError, AttributeError):
        return 400, None

VERDICTS = ("right", "half", "wrong")

def paper_dir(actor, pid):
    return PAPERS / actor["id"] / pid

def paper_pages(folder):
    counts = {}
    for role in PAPER_ROLES:
        n = 0
        while (folder / f"{role}-{n+1}.jpg").is_file() or (folder / f"{role}-{n+1}.png").is_file() or (folder / f"{role}-{n+1}.pdf").is_file():
            n += 1
        counts[role] = n
    return counts

def paper_owned(actor, pid, conn):
    return conn.execute("SELECT * FROM paper WHERE id=? AND staff=?", (pid, actor["id"])).fetchone()

def paper_text(value, limit):
    text = re.sub(r"[\x00-\x1f\x7f]", " ", str(value or "")).strip()
    return text[:limit]

def paper_api(env, action, actor, method, head, reply):
    query = parse_qs(env.get("QUERY_STRING", "")[:2048])
    def one(name, default=""):
        return str((query.get(name) or [default])[0])[:120]
    if action in ("start", "page", "save", "delete", "share", "unshare", "report", "recognize") and method != "POST":
        return reply(405)
    if action in ("list", "get", "file") and method not in ("GET", "HEAD"):
        return reply(405)

    if action == "recognize":
        # 只做「把这一页卷面读成逐题草稿」。不判分、不算掌握度、不写报告。
        if env.get("HTTP_SEC_FETCH_SITE") not in (None, "same-origin"):
            return reply(403)
        pid = one("id")
        role = one("role") or "student"
        if role not in PAPER_ROLES:
            return reply(400, "角色不正确")
        try:
            page = int(one("page") or "1")
        except ValueError:
            return reply(400, "页码不正确")
        with closing(database()) as conn:
            if not paper_owned(actor, pid, conn):
                return reply(404)
        folder = paper_dir(actor, pid)
        target = None
        for ext in ("jpg", "png"):
            path = folder / f"{role}-{page}.{ext}"
            if path.is_file():
                target = path
                break
        if target is None:
            return reply(404, "这一页还没上传")
        if target.stat().st_size > PAPER_MAX_PAGE:
            return reply(413, "这一页太大，先压缩再识别")
        gw = llm_gateway()
        if gw is None:
            return reply(503, json.dumps({"error": "model_unavailable", "detail": _LLM["err"]},
                                         ensure_ascii=False), "application/json; charset=utf-8")
        import mimo_gateway as _mg
        import mimo_paper as _mp
        try:
            out = _mp.recognize(gw, actor["key"], [str(target)], page_hint=str(page))
        except _mg.LimitExceeded as exc:
            return reply(429, json.dumps({"error": "limited", "code": exc.code, "message": exc.message,
                                          "retryAfter": exc.retry_after}, ensure_ascii=False),
                         "application/json; charset=utf-8")
        except Exception as exc:  # noqa: BLE001
            return reply(502, json.dumps({"error": "upstream", "message": str(exc)[:160]},
                                         ensure_ascii=False), "application/json; charset=utf-8")
        items = [recognize_item(r) for r in out.get("items") or []]
        return reply(200, json.dumps({"page": page, "role": role, "items": items,
                                      "pageNote": out.get("page_note"), "model": out.get("model"),
                                      "cost": out.get("cost"), "latencyMs": out.get("latencyMs")},
                                     ensure_ascii=False), "application/json; charset=utf-8")

    if action == "start":
        if env.get("HTTP_SEC_FETCH_SITE") not in (None, "same-origin"):
            return reply(403)
        pid = uuid.uuid4().hex[:12]
        subject = one("subject")
        if subject not in SUBJECTS:
            return reply(400, "学科不正确")
        row = dict(id=pid, staff=actor["id"], student=paper_text(one("student"), 40) or "未命名",
                   student_name=paper_text(one("name"), 12) or "未命名",
                   title=paper_text(one("title"), 40) or "未命名试卷", subject=subject,
                   grade=paper_text(one("grade"), 8), created_at=datetime.now(TZ).isoformat(timespec="seconds"),
                   updated_at=datetime.now(TZ).isoformat(timespec="seconds"))
        folder = paper_dir(actor, pid)
        folder.mkdir(parents=True, exist_ok=True)
        with closing(database()) as conn, conn:
            conn.execute("""INSERT INTO paper(id,staff,student,student_name,title,subject,grade,created_at,updated_at)
                            VALUES (:id,:staff,:student,:student_name,:title,:subject,:grade,:created_at,:updated_at)""", row)
        return reply(200, json.dumps({"id": pid}, ensure_ascii=False), "application/json")

    if action == "page":
        pid = one("id")
        role = one("role")
        ext = one("ext").lower()
        try:
            page = int(one("page"))
        except ValueError:
            return reply(400, "页码不正确")
        if role not in PAPER_ROLES or ext not in PAPER_PAGE_EXT or not 1 <= page <= 60:
            return reply(400, "文件参数不正确")
        if env.get("CONTENT_TYPE", "").split(";")[0] != PAPER_PAGE_EXT[ext]:
            return reply(415)
        with closing(database()) as conn:
            if not paper_owned(actor, pid, conn):
                return reply(404)
        try:
            size = int(env.get("CONTENT_LENGTH") or "0")
        except ValueError:
            return reply(411)
        if not 1 <= size <= PAPER_MAX_PAGE:
            return reply(413)
        folder = paper_dir(actor, pid)
        folder.mkdir(parents=True, exist_ok=True)
        for stale in folder.glob(f"{role}-{page}.*"):
            stale.unlink(missing_ok=True)
        (folder / f"{role}-{page}.{ext}").write_bytes(env["wsgi.input"].read(size))
        counts = paper_pages(folder)
        with closing(database()) as conn, conn:
            conn.execute("UPDATE paper SET pages=?, updated_at=? WHERE id=?", (json.dumps(counts), datetime.now(TZ).isoformat(timespec="seconds"), pid))
        return reply(200, json.dumps(counts), "application/json")

    if action == "save":
        pid = one("id")
        try:
            size = int(env.get("CONTENT_LENGTH") or "0")
            if not 1 <= size <= PAPER_MAX_BODY:
                return reply(413)
            body = json.loads(env["wsgi.input"].read(size))
        except ValueError:
            return reply(400, "内容格式不正确")
        if not isinstance(body, dict) or body.keys() - {"verdicts", "note"}:
            return reply(400)
        raw = body.get("verdicts")
        if not isinstance(raw, list) or len(raw) > 200:
            return reply(400)
        verdicts, earned, total = [], 0.0, 0.0
        for item in raw:
            if not isinstance(item, dict):
                return reply(400)
            n = paper_text(item.get("n"), 12)
            verdict = item.get("verdict")
            if not n or verdict not in VERDICTS:
                return reply(400)
            full = item.get("full")
            if not isinstance(full, (int, float)) or not 0 < full <= 200:
                points = item.get("points")
                full = 1.0 if not isinstance(points, (int, float)) or not 0 < points <= 100 else float(points)
            full = float(full)
            got = item.get("got")
            if not isinstance(got, (int, float)) or got < 0 or got > full:
                got = full if verdict == "right" else full / 2 if verdict == "half" else 0.0
            got = float(got)
            avg = item.get("avg")
            avg = round(float(avg), 2) if isinstance(avg, (int, float)) and 0 <= avg <= full else None
            kind = paper_text(item.get("type"), 8)
            level = paper_text(item.get("level"), 4)
            verdicts.append(dict(
                n=n, topicId=paper_text(item.get("topicId"), 40), topic=paper_text(item.get("topic"), 60),
                verdict=verdict, reason=paper_text(item.get("reason"), 80),
                type=kind if kind in ("选择", "填空", "解答") else "", level=level if level in ("易", "中", "难") else "中",
                mod=paper_text(item.get("mod"), 40), full=round(full, 2), got=round(got, 2), avg=avg,
                points=round(full, 2)))
            total += full
            earned += got
        with closing(database()) as conn, conn:
            if not paper_owned(actor, pid, conn):
                return reply(404)
            conn.execute("""UPDATE paper SET verdicts=?, note=?, score=?, total=?, status='done', updated_at=?
                            WHERE id=?""", (json.dumps(verdicts, ensure_ascii=False), paper_text(body.get("note"), 400),
                                            round(earned, 2), round(total, 2), datetime.now(TZ).isoformat(timespec="seconds"), pid))
        return reply(200, "{}", "application/json")

    if action == "report":
        # 报告正文（文字部分）：错题解析、三维度建议、巩固练习。只认自己名下、已出诊断的记录。
        pid = one("id")
        try:
            size = int(env.get("CONTENT_LENGTH") or "0")
            if not 1 <= size <= PAPER_MAX_REPORT:
                return reply(413)
            body = json.loads(env["wsgi.input"].read(size))
        except ValueError:
            return reply(400, "内容格式不正确")
        if env.get("HTTP_SEC_FETCH_SITE") not in (None, "same-origin"):
            return reply(403)
        if not isinstance(body, dict) or not isinstance(body.get("meta", {}), dict):
            return reply(400)
        for key in ("wrongs", "practice"):
            if key in body and (not isinstance(body[key], list) or len(body[key]) > 60):
                return reply(400)
        if "advice" in body and not isinstance(body["advice"], dict):
            return reply(400)
        payload = json.dumps(body, ensure_ascii=False)
        with closing(database()) as conn, conn:
            row = paper_owned(actor, pid, conn)
            if not row:
                return reply(404)
            conn.execute("UPDATE paper SET report=?, updated_at=? WHERE id=? AND staff=?",
                         (payload, datetime.now(TZ).isoformat(timespec="seconds"), pid, actor["id"]))
        return reply(200, "{}", "application/json")

    if action in ("share", "unshare"):
        pid = one("id")
        if env.get("HTTP_SEC_FETCH_SITE") not in (None, "same-origin"):
            return reply(403)
        with closing(database()) as conn, conn:
            if not paper_owned(actor, pid, conn):
                return reply(404)
            if action == "share":
                token = secrets.token_urlsafe(18)
                conn.execute("UPDATE paper SET share_token=? WHERE id=? AND staff=?", (token, pid, actor["id"]))
                return reply(200, json.dumps({"token": token, "url": BASE + "s/" + token}, ensure_ascii=False), "application/json")
            conn.execute("UPDATE paper SET share_token=NULL WHERE id=? AND staff=?", (pid, actor["id"]))
            return reply(200, "{}", "application/json")

    if action == "delete":
        pid = one("id")
        with closing(database()) as conn, conn:
            if not paper_owned(actor, pid, conn):
                return reply(404)
            conn.execute("DELETE FROM paper WHERE id=? AND staff=?", (pid, actor["id"]))
        shutil.rmtree(paper_dir(actor, pid), ignore_errors=True)
        return reply(204)

    if action == "list":
        student = one("student")
        sql = "SELECT id,student,student_name,title,subject,grade,created_at,status,pages,score,total FROM paper WHERE staff=?"
        args = [actor["id"]]
        if student:
            sql += " AND student=?"
            args.append(student)
        with closing(database()) as conn:
            rows = conn.execute(sql + " ORDER BY created_at DESC LIMIT 60", args).fetchall()
        return reply(200, json.dumps([dict(r) for r in rows], ensure_ascii=False), "application/json")

    if action == "get":
        with closing(database()) as conn:
            row = paper_owned(actor, one("id"), conn)
        if not row:
            return reply(404)
        data = dict(row)
        data["verdicts"] = json.loads(data["verdicts"] or "[]")
        data["pages"] = json.loads(data["pages"] or "{}")
        data["report"] = json.loads(data["report"] or "null")
        return reply(200, json.dumps(data, ensure_ascii=False), "application/json")

    if action == "file":
        pid, role, page = one("id"), one("role"), one("page")
        if role not in PAPER_ROLES or not page.isdigit():
            return reply(404)
        with closing(database()) as conn:
            if not paper_owned(actor, pid, conn):
                return reply(404)
        for ext, mime in PAPER_PAGE_EXT.items():
            path = paper_dir(actor, pid) / f"{role}-{page}.{ext}"
            if path.is_file():
                return reply(200, path.read_bytes(), mime)
        return reply(404)

    return reply(404)


def annot_file(actor):
    return ANNOT / (actor["id"] + ".json")

def annot_read(actor):
    try:
        data = json.loads(annot_file(actor).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"annotations": [], "overrides": []}
    if not isinstance(data, dict):
        return {"annotations": [], "overrides": []}
    if not isinstance(data.get("annotations"), list):
        data["annotations"] = []
    if not isinstance(data.get("overrides"), list):
        data["overrides"] = []
    return data

def annot_write(actor, data):
    ANNOT.mkdir(parents=True, exist_ok=True)
    tmp = ANNOT / (actor["id"] + ".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, annot_file(actor))

def annot_markdown(actor, data):
    """导出成可读的 md：按页面分组，方便直接照着改源码。"""
    pages = {}
    for item in data["annotations"]:
        pages.setdefault(item.get("page", "?"), []).append(item)
    for item in data["overrides"]:
        pages.setdefault(item.get("page", "?"), []).append(item)
    lines = ["# 页面批注汇总", "", "账号：" + actor["name"], ""]
    for page in sorted(pages):
        lines.append("## " + page)
        lines.append("")
        for item in pages[page]:
            if item.get("kind") == "override":
                lines.append("- [改字] `" + str(item.get("original", ""))[:80] + "` → `" + str(item.get("text", ""))[:80] + "`")
                lines.append("  - 位置：`" + str(item.get("selector", "")) + "`")
            else:
                box = "x" if item.get("status") == "done" else " "
                lines.append("- [" + box + "] **(" + ANNOT_TAG_NAME.get(item.get("tag"), str(item.get("tag", ""))) + ")** " + str(item.get("comment", "")))
                lines.append("  - 位置：`" + str(item.get("selector", "")) + "`")
                if item.get("snippet"):
                    lines.append("  - 片段：" + str(item.get("snippet", "")))
                lines.append("  - 时间：" + str(item.get("at", "")))
        lines.append("")
    return "\n".join(lines) + "\n"

def annot_api(env, action, actor, method, head, reply):
    """页面批注：按账号各存一份，读写都要带上平台注入的身份头。"""
    if action == "revision" and method in ("GET", "HEAD"):
        # 页面开着时用它判断自己是不是旧版；本站资源带 ?v= 版本号，这里只回一个常量。
        return reply(200, '{"v":null}', "application/json; charset=utf-8")
    if env.get("HTTP_X_DIAGNOSTICS_USER") != actor["key"]:
        return reply(403)
    if action == "state" and method in ("GET", "HEAD"):
        data = annot_read(actor)
        return reply(200, json.dumps({"annotations": data["annotations"], "overrides": data["overrides"], "online": True},
                                     ensure_ascii=False), "application/json; charset=utf-8")
    if action == "export" and method in ("GET", "HEAD"):
        return reply(200, annot_markdown(actor, annot_read(actor)), "text/markdown; charset=utf-8")
    if action not in ("add", "update", "delete", "override", "reset"):
        return reply(404)
    if method != "POST":
        return reply(405)
    if env.get("HTTP_SEC_FETCH_SITE") not in (None, "same-origin"):
        return reply(403)
    if env.get("CONTENT_TYPE", "").split(";")[0] != "application/json":
        return reply(415)
    try:
        size = int(env.get("CONTENT_LENGTH") or "0")
        if not 1 <= size <= 64 * 1024:
            return reply(413)
        body = json.loads(env["wsgi.input"].read(size))
    except (ValueError, KeyError, TypeError):
        return reply(400)
    if not isinstance(body, dict):
        return reply(400)

    def text(name, limit=120):
        return paper_text(body.get(name), limit)

    def page_of():
        page = text("page", 120)
        return page if ANNOT_PAGE_RE.match(page) else None

    with ANNOT_LOCK:
        data = annot_read(actor)
        if action == "add":
            page, selector = page_of(), text("selector", 600)
            tag, comment = text("tag"), text("comment", 500)
            if not page or not selector or not comment or tag not in ANNOT_TAGS:
                return reply(400)
            x, y = body.get("x"), body.get("y")
            item = dict(id=uuid.uuid4().hex[:8], kind="ann", page=page, selector=selector,
                        snippet=text("snippet"), tag=tag, comment=comment, status="open",
                        x=round(float(x), 1) if isinstance(x, (int, float)) else None,
                        y=round(float(y), 1) if isinstance(y, (int, float)) else None,
                        at=datetime.now(TZ).isoformat(timespec="seconds"))
            data["annotations"].append(item)
            annot_write(actor, data)
            return reply(200, json.dumps({"item": item}, ensure_ascii=False), "application/json; charset=utf-8")

        if action == "update":
            ident = text("id", 40)
            for item in data["annotations"]:
                if item.get("id") == ident:
                    if "status" in body:
                        if body["status"] not in ("open", "done"):
                            return reply(400)
                        item["status"] = body["status"]
                    if "comment" in body:
                        comment = text("comment", 500)
                        if not comment:
                            return reply(400)
                        item["comment"] = comment
                    annot_write(actor, data)
                    return reply(200, json.dumps({"item": item}, ensure_ascii=False), "application/json; charset=utf-8")
            return reply(404)

        if action == "delete":
            ident = text("id", 40)
            keep = [i for i in data["annotations"] if i.get("id") != ident]
            if len(keep) == len(data["annotations"]):
                return reply(404)
            data["annotations"] = keep
            annot_write(actor, data)
            return reply(200, "{}", "application/json")

        if action == "override":
            page, selector, original = page_of(), text("selector", 600), text("original", 500)
            value = text("text", 500)
            if not page or not selector:
                return reply(400)
            data["overrides"] = [o for o in data["overrides"]
                                 if not (o.get("page") == page and o.get("selector") == selector)]
            if value:
                data["overrides"].append(dict(kind="override", page=page, selector=selector,
                                              original=original, text=value,
                                              at=datetime.now(TZ).isoformat(timespec="seconds")))
            annot_write(actor, data)
            return reply(200, "{}", "application/json")

        if action == "reset":
            scope = body.get("scope")
            if scope in ("annotations", "all"):
                data["annotations"] = []
            if scope in ("overrides", "all"):
                data["overrides"] = []
            if scope not in ("annotations", "overrides", "all"):
                return reply(400)
            annot_write(actor, data)
            return reply(200, "{}", "application/json")
    return reply(404)


def history_page(actor, query):
    all_staff = actor["admin"] and query.get("scope")==["all"]
    try:
        before = max(1, min(int(query.get("before",["0"])[0]) or (2**63-1), 2**63-1))
    except (ValueError, IndexError):
        before = 2**63-1
    sql = "SELECT * FROM activity WHERE seq < ?"
    args = [before]
    if not all_staff:
        sql += " AND staff = ?"
        args.append(actor["id"])
    with closing(database()) as conn:
        rows = conn.execute(sql+" ORDER BY seq DESC LIMIT 51",args).fetchall()
    esc = html.escape
    title = "全部诊断操作记录" if all_staff else "我的操作记录"
    links = '<a href="/diagnostics/">返回学情诊断</a>'
    if actor["admin"]:
        links += (' · <a href="./">只看自己</a>' if all_staff else ' · <a href="?scope=all">查看所有账号</a>')
    cells = []
    for row in rows[:50]:
        label = EVENTS.get(row["action"]) or PAGES.get(row["action"],row["action"])
        values = [row["at"][5:16].replace("T"," "),row["actor"], label,SUBJECTS.get(row["subject"],"—"),
                  str(row["quantity"]) if row["quantity"] is not None else "—"]
        cells.append("<tr>"+"".join("<td>"+esc(v)+"</td>" for v in values)+"</tr>")
    more = ''
    if len(rows)>50:
        more = f'<p><a href="?before={rows[49]["seq"]}'+('&amp;scope=all' if all_staff else '')+'">更早的记录</a></p>'
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>{title} · 学情诊断</title><style>body{{font:16px/1.55 system-ui,sans-serif;max-width:64rem;margin:2rem auto;padding:0 1rem}}a{{color:inherit}}table{{border-collapse:collapse;width:100%;text-align:left}}th,td{{padding:.55rem .35rem;border-bottom:1px solid #ccc}}.scroll{{overflow-x:auto}}td:first-child{{white-space:nowrap}}</style></head>
    <body><nav>{links}</nav><h1>{title}</h1><div class="scroll"><table><thead><tr><th>时间（北京时间）</th><th>操作人</th><th>操作</th><th>学科</th><th>数量</th></tr></thead>
    <tbody>{''.join(cells)}</tbody></table></div>{more}</body></html>'''

POLICY = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
          "font-src 'self' data:; connect-src 'self'; worker-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'self'; form-action 'self'")

def inject(page, actor):
    """平台注入：账号标识、登录态校验，以及页面批注套件的入口。

    批注套件只在地址带 ?annotate=1 时才出现，普通访问者看到的页面与以前一致。
    """
    tag = '<meta name="siyue-diagnostics-user" content="'+actor["key"]+'">'
    if not DEV:
        # 这一页已经过打印站会话校验，前端可以直连统一后端（凭 cookie 鉴权）
        tag += '<meta name="siyue-backend" content="api">'
        tag += '<style>html[data-diagnostics-pending] body{visibility:hidden!important}html[data-diagnostics-pending]::after{content:"正在验证工作台登录信息…";position:fixed;top:45%;left:0;right:0;text-align:center}</style>'
        tag += '<script src="/diagnostics/assets/siyue-client.js"></script>'
        tag += '<script src="/diagnostics/assets/platform.js"></script>'
    tag += '<script src="/diagnostics/assets/annotate.js" defer></script>'
    if not DEV:
        page = re.sub(r'<html\b', '<html data-diagnostics-pending', page, count=1, flags=re.I)
    return page.replace("<head>", "<head>"+tag, 1)

SHARE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{24}$")

SHARE_PAGE = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>学业诊断报告 · 分享</title>
<link rel="stylesheet" href="/diagnostics/s/-/report.css">
<link rel="stylesheet" href="/diagnostics/s/-/report-extra.css">
<link rel="stylesheet" href="/diagnostics/s/-/report-roles.css">
<link rel="stylesheet" href="/diagnostics/s/-/share.css"></head>
<body><main class="share" id="rpt-root"><div class="rpt-loading">正在读取诊断报告…</div></main>
<script src="/diagnostics/s/-/report-roles.js"></script>
<script src="/diagnostics/s/-/share.js"></script></body></html>"""

def share_route(env, rel, method, head, reply):
    """只读分享：token 化链接，免登录，不记录操作，不能列目录或写入。"""
    if not rel.startswith("s/"):
        return None
    rest = rel[2:]
    csp = [("Content-Security-Policy", POLICY)]
    shared_assets = ("-/share.js", "-/share.css", "-/report.js", "-/report-roles.js", "-/report.css", "-/report-extra.css", "-/report-roles.css")
    if rest in shared_assets:
        if method not in ("GET", "HEAD"):
            return reply(405)
        target = ROOT / "v2" / rest.split("/")[-1]
        if not target.is_file():
            return reply(404)
        mime = "text/javascript; charset=utf-8" if target.suffix == ".js" else "text/css; charset=utf-8"
        return reply(200, target.read_bytes(), mime, csp)
    parts = rest.split("/")
    token = parts[0]
    if not SHARE_TOKEN_RE.fullmatch(token):
        return reply(404)
    if len(parts) > 2 or (len(parts) == 2 and parts[1] not in ("data", "file")):
        return reply(404)
    if method not in ("GET", "HEAD"):
        return reply(405)
    with closing(database()) as conn:
        row = conn.execute("SELECT * FROM paper WHERE share_token=? AND status='done'", (token,)).fetchone()
    if not row:
        return reply(404)
    if len(parts) == 2 and parts[1] == "data":
        data = dict(id=row["id"], title=row["title"], student_name=row["student_name"], subject=row["subject"],
                    grade=row["grade"], created_at=row["created_at"], updated_at=row["updated_at"],
                    note=row["note"], score=row["score"], total=row["total"],
                    verdicts=json.loads(row["verdicts"] or "[]"), pages=json.loads(row["pages"] or "{}"),
                    report=json.loads(row["report"] or "null"))
        return reply(200, json.dumps(data, ensure_ascii=False), "application/json; charset=utf-8", csp)
    if len(parts) == 2 and parts[1] == "file":
        query = parse_qs(env.get("QUERY_STRING", "")[:256])
        role = str((query.get("role") or [""])[0])
        page = str((query.get("page") or [""])[0])
        if role not in PAPER_ROLES or not re.fullmatch(r"[1-9]\d?", page) or int(page) > 60:
            return reply(404)
        for ext, mime in PAPER_PAGE_EXT.items():
            path = paper_dir({"id": row["staff"]}, row["id"]) / f"{role}-{page}.{ext}"
            if path.is_file():
                return reply(200, path.read_bytes(), mime, csp)
        return reply(404)
    return reply(200, SHARE_PAGE, "text/html; charset=utf-8", csp)

SIGN_IN = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>登录学情诊断</title><style>body{font:16px/1.65 system-ui,sans-serif;margin:10vh auto;padding:20px;max-width:34rem;color:#161616}
h1{font-size:1.75rem}nav{display:flex;flex-wrap:wrap;gap:12px}a,button{font:inherit;color:inherit;border:1px solid #222;border-radius:8px;padding:6px 16px;background:white;cursor:pointer;text-decoration:none}
a{background:#151515;color:white}#status{min-height:1.7rem}</style></head><body><main><h1>登录学情诊断</h1>
<p>使用校区错题打印账号。在新标签页完成登录，回到本页即可继续。</p><nav><a href="/miniapp/workbench/" target="_blank" rel="noopener">登录工作台账号</a>
<button id="enter" type="button">已登录，进入诊断</button></nav><p role="status" id="status"></p></main><script src="/diagnostics/login.js"></script></body></html>"""

# ---------------------------------------------------------------- 试卷识别（唯一用模型的环节）
# 边界：模型只把「上传的卷面」读成结构化数据；判分规则、掌握度、报告排版全在本地。
# 限制：任务白名单、每用户每日次数/费用、每分钟频控、并发、连错熔断、急停开关，
#       全部在 mimo_gateway 里；这里只做「读哪几页、传给谁、怎么映射成逐题明细」。
# 适配模块位置：先看环境变量，再按「部署布局 → 仓库布局」依次找，找到即用。
# 线上是 current/{web,mimo}；本地开发 DIAG_WEB 指向仓库根，模块在 <repo>/mimo。
_MIMO_CANDIDATES = [
    os.environ.get("SIYUE_MIMO_SRC") or "",
    ROOT.parent / "mimo",
    ROOT / "mimo",
    Path(__file__).resolve().parent / "mimo",
]
MIMO_SRC = next((Path(c).resolve() for c in _MIMO_CANDIDATES
                 if c and Path(c).is_dir() and (Path(c) / "mimo_gateway.py").is_file()), None)
if MIMO_SRC and str(MIMO_SRC) not in sys.path:
    sys.path.insert(0, str(MIMO_SRC))
LLM_RECOGNIZE_PAGES = 3          # 一次最多喂 3 页，超出的由前端分页调用
_LLM = {"gw": None, "err": "", "sig": None}


def llm_gateway():
    """按当前模型配置构造网关；配置改了（地址/模型/密钥）就重建。"""
    try:
        import mimo_client
        import mimo_gateway
        import mimo_paper
    except Exception as exc:  # 缺模块 → 功能不可用，但站点照常跑
        _LLM["err"] = str(exc)[:160]
        return None
    cfg = model_read()
    key = str(cfg.get("apiKey") or "")
    if not key:
        _LLM["err"] = "还没配置模型密钥"
        return None
    sig = (str(cfg.get("baseUrl") or ""), str(cfg.get("model") or ""), hashlib.sha256(key.encode()).hexdigest()[:12])
    if _LLM["gw"] is not None and _LLM["sig"] == sig:
        return _LLM["gw"]
    try:
        client = mimo_client.Client(api_key=key, base_url=str(cfg.get("baseUrl") or ""),
                                   model=str(cfg.get("model") or "mimo-v2.6-flash"),
                                   timeout=float(cfg.get("timeout") or 90), thinking="disabled")
        _LLM["gw"] = mimo_gateway.Gateway(
            db_path=str(MODEL.parent / "llm-usage.db"),
            client_factory=lambda: client,
            tasks={"paper_recognize": mimo_paper.build_task()})
        _LLM["sig"] = sig
        _LLM["err"] = ""
        return _LLM["gw"]
    except Exception as exc:
        _LLM["err"] = str(exc)[:160]
        return None


REASON_MAP = {"concept": "概念不清", "calc": "计算失误", "read": "审题偏差",
              "method": "步骤缺失", "express": "书写不规范"}
TYPE_MAP = {"choice": "选择", "fill": "填空", "answer": "解答"}


def recognize_item(row):
    """模型输出 → 逐题明细字段（与 v2/paper.js 的 blankItem 对齐）。"""
    verdict = str(row.get("verdict") or "unknown")
    reason = REASON_MAP.get(str(row.get("cause") or ""), "")
    note = []
    if verdict in ("blank", "unknown"):
        note.append("未作答" if verdict == "blank" else "卷面未能辨认")
    if row.get("need_human"):
        note.append("待人工核对")
    if row.get("student_answer"):
        note.append("作答：" + str(row["student_answer"])[:60])
    return {"n": row.get("n"), "verdict": "wrong" if verdict in ("blank", "unknown") else verdict,
            "type": TYPE_MAP.get(str(row.get("type") or ""), ""), "reason": reason,
            "note": "；".join(note), "confidence": row.get("confidence")}


MODEL_LOCK = threading.Lock()
MODEL_NETLOC_RE = re.compile(r"^([A-Za-z0-9.\-]+)(:\d{2,5})?$")

def model_read():
    try:
        data = json.loads(MODEL.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}

def model_public():
    """给页面的样子：密钥只回打码片段，永远不回原文。"""
    data = model_read()
    key = str(data.get("apiKey") or "")
    return {"baseUrl": str(data.get("baseUrl") or ""), "model": str(data.get("model") or ""),
            "temperature": data.get("temperature", 0.3), "maxTokens": data.get("maxTokens", 1200),
            "timeout": data.get("timeout", 30), "hasKey": bool(key),
            "keyHint": (key[:6] + "…" + key[-4:]) if len(key) > 12 else "",
            "updatedAt": str(data.get("updatedAt") or ""), "updatedBy": str(data.get("updatedBy") or "")}

def model_save(data):
    with MODEL_LOCK:
        MODEL.parent.mkdir(parents=True, exist_ok=True)
        tmp = MODEL.with_name(MODEL.name + ".tmp")
        handle = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(data, out, ensure_ascii=False, indent=2)
        os.replace(tmp, MODEL)

def model_endpoint(base):
    """把基址补成 chat/completions 的完整地址，并挡掉内网目标，避免被当成探测工具。"""
    import ipaddress
    import socket
    from urllib.parse import urlsplit
    base = str(base or "").strip().rstrip("/")
    if not base:
        return None, None, "请填接口地址"
    if not base.lower().startswith("https://"):
        return None, None, "接口地址必须以 https:// 开头"
    if len(base) > 300:
        return None, None, "接口地址过长"
    parts = urlsplit(base)
    if not parts.hostname or not MODEL_NETLOC_RE.match(parts.netloc):
        return None, None, "接口地址只能包含主机、端口和路径"
    if parts.query or parts.fragment:
        return None, None, "接口地址不要带查询参数"
    caller = parts.path or ""
    if not re.fullmatch(r"(/[A-Za-z0-9._\-]*)*", caller):
        return None, None, "接口路径只能包含字母、数字与 - _ . /"
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or 443, proto=socket.IPPROTO_TCP)
    except (OSError, UnicodeError):
        return None, None, "域名解析失败，检查接口地址是否写错"
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return None, None, "接口地址指向内网或保留地址，已拒绝"
    url = base if base.endswith("/chat/completions") else base + "/chat/completions"
    return url, parts, None

def model_probe(cfg):
    """服务端发一次最小请求验证可用性；密钥不出服务端，浏览器也就无从跨域。"""
    import ssl
    import time as _time
    from http.client import HTTPSConnection
    from urllib.parse import urlsplit
    url, _, err = model_endpoint(cfg.get("baseUrl"))
    if err:
        return {"ok": False, "error": err}
    if not str(cfg.get("apiKey") or ""):
        return {"ok": False, "error": "还没填 API 密钥"}
    if not str(cfg.get("model") or ""):
        return {"ok": False, "error": "还没填模型名"}
    parts = urlsplit(url)
    try:
        timeout = min(60, max(5, int(cfg.get("timeout") or 30)))
    except (TypeError, ValueError):
        timeout = 20
    payload = json.dumps({"model": str(cfg.get("model")),
                          "messages": [{"role": "user", "content": "ping"}],
                          # MiMo 只认 max_completion_tokens；开思考时小预算会被推理吃光、content 为空
                          "max_completion_tokens": 64, "temperature": 0,
                          "thinking": {"type": "disabled"}, "stream": False}).encode()
    conn = None
    status = 0
    raw = b""
    started = _time.time()
    try:
        conn = HTTPSConnection(parts.hostname, parts.port or 443, timeout=timeout,
                               context=ssl.create_default_context())
        conn.request("POST", parts.path or "/chat/completions", body=payload,
                     headers={"Content-Type": "application/json", "Accept": "application/json",
                              "User-Agent": "siyue-diagnostics/model-check",
                              "Authorization": "Bearer " + str(cfg.get("apiKey"))})
        res = conn.getresponse()
        status = res.status
        raw = res.read(8000)
        latency = int((_time.time() - started) * 1000)
    except (OSError, HTTPException) as exc:
        return {"ok": False, "error": "连不上：" + str(exc)[:160]}
    finally:
        if conn is not None:
            conn.close()
    if status != 200:
        detail = ""
        try:
            parsed = json.loads(raw.decode("utf-8", "replace"))
            error = parsed.get("error") if isinstance(parsed, dict) else None
            detail = str((error or {}).get("message") if isinstance(error, dict) else
                         (error or parsed.get("message") or ""))[:200]
        except (ValueError, AttributeError):
            detail = raw.decode("utf-8", "replace")[:200]
        return {"ok": False, "latencyMs": latency, "error": "HTTP " + str(status) + ("：" + detail if detail else "")}
    sample = ""
    try:
        parsed = json.loads(raw.decode("utf-8", "replace"))
        choice = (parsed.get("choices") or [{}])[0] or {}
        sample = str(((choice.get("message") or {}).get("content")) or "")[:80]
    except (ValueError, AttributeError, IndexError):
        sample = ""
    return {"ok": True, "latencyMs": latency, "sample": sample}

def model_api(env, action, actor, method, head, reply):
    """模型配置：读回打码值；保存与测试都要带平台身份头，且只允许同源 POST。"""
    if env.get("HTTP_X_DIAGNOSTICS_USER") != actor["key"]:
        return reply(403)
    if action == "get" and method in ("GET", "HEAD"):
        return reply(200, json.dumps(model_public(), ensure_ascii=False), "application/json; charset=utf-8")
    if action not in ("save", "test"):
        return reply(404)
    if method != "POST":
        return reply(405)
    if env.get("HTTP_ORIGIN") != ORIGIN or env.get("HTTP_SEC_FETCH_SITE") not in (None, "same-origin"):
        return reply(403)
    if env.get("CONTENT_TYPE", "").split(";")[0] != "application/json":
        return reply(415)
    try:
        size = int(env.get("CONTENT_LENGTH") or "0")
        if not 1 <= size <= 16 * 1024:
            return reply(413)
        body = json.loads(env["wsgi.input"].read(size))
    except (ValueError, KeyError, TypeError):
        return reply(400)
    if not isinstance(body, dict):
        return reply(400)

    def bad(message):
        return reply(400, json.dumps({"error": message}, ensure_ascii=False), "application/json; charset=utf-8")

    saved = model_read()
    cfg = {"baseUrl": paper_text(body.get("baseUrl"), 300),
           "model": paper_text(body.get("model"), 120),
           "apiKey": paper_text(body.get("apiKey"), 300) or str(saved.get("apiKey") or "")}

    def number(value, low, high, fallback):
        try:
            num = float(value)
        except (TypeError, ValueError):
            return fallback
        return min(high, max(low, num))

    # MiMo temperature 上限 1.5（OpenAI 是 2.0），超了直接 400
    cfg["temperature"] = round(number(body.get("temperature"), 0, 1.5, saved.get("temperature", 0.3)), 2)
    cfg["maxTokens"] = int(number(body.get("maxTokens"), 1, 131072, saved.get("maxTokens", 1200)))
    cfg["timeout"] = int(number(body.get("timeout"), 5, 120, saved.get("timeout", 30)))

    if action == "test":
        return reply(200, json.dumps(model_probe(cfg), ensure_ascii=False), "application/json; charset=utf-8")

    _, _, err = model_endpoint(cfg["baseUrl"])
    if err:
        return bad(err)
    if not cfg["model"]:
        return bad("请填模型名，例如 deepseek-chat")
    if not cfg["apiKey"]:
        return bad("请填 API 密钥")
    model_save({"baseUrl": cfg["baseUrl"], "model": cfg["model"], "apiKey": cfg["apiKey"],
                "temperature": cfg["temperature"], "maxTokens": cfg["maxTokens"], "timeout": cfg["timeout"],
                "updatedAt": datetime.now(TZ).isoformat(timespec="seconds"), "updatedBy": actor["name"]})
    return reply(200, json.dumps(model_public(), ensure_ascii=False), "application/json; charset=utf-8")


def model_chat(cfg, messages, max_tokens=2000):
    """用当前模型配置发一次对话，返回回复正文。服务端出站前先过 model_endpoint 的白名单。"""
    import ssl
    from http.client import HTTPSConnection
    from urllib.parse import urlsplit
    if not str(cfg.get("apiKey") or ""):
        raise RuntimeError("还没配置模型密钥")
    if not str(cfg.get("model") or ""):
        raise RuntimeError("还没配置模型名")
    url, _, err = model_endpoint(cfg.get("baseUrl"))
    if err:
        raise RuntimeError(err)
    parts = urlsplit(url)
    try:
        timeout = min(150, max(10, int(cfg.get("timeout") or 60)))
    except (TypeError, ValueError):
        timeout = 60
    try:
        temperature = min(1.0, max(0.0, float(cfg.get("temperature", 0.3))))
    except (TypeError, ValueError):
        temperature = 0.3
    payload = json.dumps({
        "model": str(cfg["model"]), "messages": messages, "temperature": temperature,
        "max_completion_tokens": int(max_tokens), "thinking": {"type": "disabled"}, "stream": False,
    }).encode("utf-8")
    conn = None
    try:
        conn = HTTPSConnection(parts.hostname, parts.port or 443, timeout=timeout,
                               context=ssl.create_default_context())
        conn.request("POST", parts.path or "/chat/completions", body=payload,
                     headers={"Content-Type": "application/json", "Accept": "application/json",
                              "User-Agent": "siyue-diagnostics/practice",
                              "Authorization": "Bearer " + str(cfg["apiKey"])})
        res = conn.getresponse()
        raw = res.read(4 * 1024 * 1024)
    except (OSError, HTTPException) as exc:
        raise RuntimeError("模型接口连不上：" + str(exc)[:120])
    finally:
        if conn is not None:
            conn.close()
    if res.status != 200:
        raise RuntimeError("模型接口 HTTP %d：%s" % (res.status, raw[:200].decode("utf-8", "replace")))
    try:
        parsed = json.loads(raw.decode("utf-8", "replace"))
        choice = (parsed.get("choices") or [{}])[0] or {}
        text = str((choice.get("message") or {}).get("content") or "")
    except (ValueError, AttributeError, IndexError):
        raise RuntimeError("模型返回格式看不懂")
    if not text.strip():
        raise RuntimeError("模型没有返回内容")
    return text


def practice_lock(actor_id, pid):
    key = (actor_id, pid)
    with _PRACTICE_LOCKS_GUARD:
        lock = _PRACTICE_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _PRACTICE_LOCKS[key] = lock
        return lock


def practice_cache_get(pid, stamp):
    with closing(database()) as conn:
        row = conn.execute("SELECT payload FROM practice WHERE paper_id=? AND stamp=?", (pid, stamp)).fetchone()
    if not row:
        return None
    try:
        return json.loads(row["payload"])
    except ValueError:
        return None


def practice_cache_put(pid, stamp, payload):
    text = json.dumps(payload, ensure_ascii=False)
    with closing(database()) as conn, conn:
        conn.execute("""INSERT INTO practice(paper_id, stamp, payload, updated_at) VALUES (?,?,?,?)
                        ON CONFLICT(paper_id) DO UPDATE SET stamp=excluded.stamp, payload=excluded.payload,
                        updated_at=excluded.updated_at""",
                     (pid, stamp, text, datetime.now(TZ).isoformat(timespec="seconds")))


def practice_api(env, actor, method, head, reply):
    """诊断后的个性化推题与解析：同源 POST，只能读自己的记录；记录没改就走缓存。"""
    if method != "POST":
        return reply(405)
    if env.get("HTTP_X_DIAGNOSTICS_USER") != actor["key"]:
        return reply(403)
    if env.get("HTTP_ORIGIN") != ORIGIN or env.get("HTTP_SEC_FETCH_SITE") not in (None, "same-origin"):
        return reply(403)
    if env.get("CONTENT_TYPE", "").split(";")[0] != "application/json":
        return reply(415)
    try:
        size = int(env.get("CONTENT_LENGTH") or "0")
        if not 1 <= size <= 8192:
            return reply(413)
        body = json.loads(env["wsgi.input"].read(size))
    except (ValueError, TypeError):
        return reply(400)
    if not isinstance(body, dict):
        return reply(400)

    def bad(message):
        return reply(400, json.dumps({"error": message}, ensure_ascii=False), "application/json; charset=utf-8")

    if body.keys() - {"id", "refresh"}:
        return bad("请求参数不正确")
    if "refresh" in body and type(body["refresh"]) is not bool:
        return bad("refresh 必须是布尔值")
    if not isinstance(body.get("id"), str):
        return bad("诊断记录编号必须是字符串")
    pid = paper_text(body.get("id"), 40)
    if not pid:
        return bad("缺少诊断记录编号")
    with closing(database()) as conn:
        row = paper_owned(actor, pid, conn)
    if not row:
        return reply(404, "没有找到这条诊断记录")
    rec = dict(row)
    try:
        rec["verdicts"] = json.loads(rec.get("verdicts") or "[]")
    except ValueError:
        rec["verdicts"] = []
    stamp = str(rec.get("updated_at") or "")
    refresh = body.get("refresh") is True

    if not refresh:
        cached = practice_cache_get(pid, stamp)
        if cached is not None:
            return reply(200, json.dumps(cached, ensure_ascii=False), "application/json; charset=utf-8")

    # 先查缓存只是快速路径；拿到同记录锁后再查一次，6 个并发打开也只生成一次。
    with practice_lock(actor["id"], pid):
        if not refresh:
            cached = practice_cache_get(pid, stamp)
            if cached is not None:
                return reply(200, json.dumps(cached, ensure_ascii=False), "application/json; charset=utf-8")
        cfg = model_read()

        def chat(messages, max_tokens=2000):
            return model_chat(cfg, messages, max_tokens)

        try:
            result = practice.recommend(rec, ROOT, chat=chat)
        except Exception as exc:  # 题库文件缺失等基础设施错误
            return reply(502, json.dumps({"error": "推题生成失败", "detail": str(exc)[:200]},
                                         ensure_ascii=False), "application/json; charset=utf-8")
        result["record"] = {
            "id": pid, "student": str(rec.get("student_name") or ""), "title": str(rec.get("title") or ""),
            "subject": str(rec.get("subject") or ""), "created_at": str(rec.get("created_at") or ""),
        }
        try:
            practice_cache_put(pid, stamp, result)
        except sqlite3.Error:
            pass  # 缓存写不进去不影响这次返回
        try:
            record(actor, str(uuid.uuid4()), "practice_recommended", rec.get("subject") or "")
        except Exception:
            pass
        return reply(200, json.dumps(result, ensure_ascii=False), "application/json; charset=utf-8")


def application(env, start):
    path, method = env["PATH_INFO"], env["REQUEST_METHOD"]
    head = method=="HEAD"
    def reply(status,body=b"",mime="text/plain; charset=utf-8",headers=(),cache=NO_STORE):
        return result(start,status,body,mime,headers,head,cache)
    if not path.startswith(BASE):
        return reply(404)
    rel = path[len(BASE):]
    if any(p in (".","..") or p.startswith(".") for p in rel.split("/") if p) or "\\" in rel or "\x00" in rel:
        return reply(404)
    api = rel.startswith("api/")
    if (method not in ("GET","HEAD","POST") or (method=="POST" and rel!="api/events"
            and not rel.startswith(("api/paper/", "api/annotate/", "api/model/", "api/practice/")))):
        return reply(405)
    if rel=="login.js" and method in ("GET","HEAD"):
        return reply(200,(ROOT/rel).read_bytes(),"text/javascript; charset=utf-8")
    shared = share_route(env, rel, method, head, reply)
    if shared is not None:
        return shared
    if DEV:
        status, actor = 200, {"id":"00000000-0000-0000-0000-000000000000","key":"dev","name":"本地开发","admin":True}
    else:
        status, actor = session(env)
    document = not rel or rel.endswith(("/","html")) or (not api and "." not in rel.split("/")[-1])
    if status!=200:
        if status in (401,403) and (document or rel=="manual.pdf") and not api and method in ("GET","HEAD"):
            return reply(status,SIGN_IN,"text/html; charset=utf-8",[("Content-Security-Policy",POLICY)])
        return reply(status,"登录服务暂不可用，请稍后重试。" if status==503 else "")
    if rel.startswith("api/paper/"):
        return paper_api(env, rel[len("api/paper/"):], actor, method, head, reply)
    if rel.startswith("api/annotate/"):
        return annot_api(env, rel[len("api/annotate/"):], actor, method, head, reply)
    if rel.startswith("api/model/"):
        return model_api(env, rel[len("api/model/"):], actor, method, head, reply)
    if rel == "api/practice/recommend":
        return practice_api(env, actor, method, head, reply)
    if rel == "api/bank/search":
        if method != "GET":
            return reply(405)
        if env.get("HTTP_X_DIAGNOSTICS_USER") != actor["key"]:
            return reply(403)
        args = env.get("QUERY_STRING", "")
        if len(args) > 14500:
            return reply(400)
        try:
            params = parse_qs(args, max_num_fields=110)
            found = bank_search.search(session_token(env), params, ROOT/"data/topics.json", SUBJECTS)
        except ValueError:
            return reply(400, "筛选条件无效")
        return reply(200, json.dumps(found, ensure_ascii=False), "application/json; charset=utf-8")
    query = parse_qs(env.get("QUERY_STRING","")[:2048])
    if not rel:
        query_string = urlencode(parse_qs(env.get("QUERY_STRING", "")[:2048], keep_blank_values=True), doseq=True)
        location = BASE + "v2/" + ("?" + query_string if query_string else "")
        return reply(302, headers=[("Location", location)])
    if api:
        if rel=="api/session" and method in ("GET","HEAD"):
            return reply(200,json.dumps({"userKey":actor["key"]}),"application/json")
        if rel=="api/events" and method=="POST":
            if env.get("HTTP_X_DIAGNOSTICS_USER")!=actor["key"]:
                return reply(403)
            code,event=event_input(env)
            if event:
                record(actor,*event)
                return reply(204)
            return reply(code)
        return reply(405 if rel in ("api/session","api/events") else 404)
    if rel=="activity/":
        if method=="GET" and "before" not in query:
            record(actor,str(uuid.uuid4()),"activity")
        return reply(200,inject(history_page(actor,query),actor),"text/html; charset=utf-8",[("Content-Security-Policy",POLICY)])
    if rel.endswith("/") or not rel:
        rel+="index.html"
    target=(ROOT/rel).resolve()
    if ROOT not in target.parents:
        return reply(404)
    if target.is_dir():
        return reply(308,headers=[("Location",path+"/")])
    if not target.is_file() and rel.startswith("kp/") and not target.suffix:
        target=target.with_suffix(".html")
    if not target.is_file():
        return reply(404)
    if target.suffix==".html":
        label=PAGES.get(rel) and rel
        if rel=="children/history.html" and query.get("view")==["leads"]:
            label="leads"
        if not label and rel.startswith("kp/"):
            label="kp/detail"
        if label and method=="GET":
            record(actor,str(uuid.uuid4()),label)
        page = target.read_text(encoding="utf-8")
        page = inject(page, actor)
        return reply(200,page,"text/html; charset=utf-8",[("Content-Security-Policy",POLICY)])
    if rel=="manual.pdf" and method=="GET":
        record(actor,str(uuid.uuid4()),"manual")
    return reply(200,target.read_bytes(),mimetypes.guess_type(target.name)[0] or "application/octet-stream",
                 cache=cache_for(rel))

if __name__ == "__main__":
    from waitress import serve
    initialize()
    serve(application,host="127.0.0.1",port=int(os.environ.get("DIAG_PORT","5097")),threads=8,
          max_request_body_size=PAPER_MAX_PAGE+64*1024, channel_timeout=60, ident="diagnostics")

