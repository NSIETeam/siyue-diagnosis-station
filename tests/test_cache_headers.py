#!/usr/bin/env python3
"""静态资源缓存头：只有「文件名带版本号」的东西才配长缓存。

背景：整站原来是 `Cache-Control: private, no-store` 一把梭，连 683KB 的
tabler.min.css 和 1.1MB 的 pdf.worker 每次刷新都整包重下。但也不能反过来
全站长缓存——HTML 是按登录人注入的，JSON 是实时数据。

这里守三件事：
  1. assets/vendor/ → 7 天（文件名带版本，换版本就换名）；
  2. assets/ 其它 + v2/ 的脚本样式 → 5 分钟（部署就变）；
  3. HTML、JSON、API → 还是 no-store。
"""
import importlib.util
import io
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROD = os.path.join(ROOT, "deploy", "production")
APP = os.path.join(PROD, "app.py")
sys.path.insert(0, PROD)  # app.py 里 import bank_search 等就地模块

TMP = tempfile.mkdtemp(prefix="diag-cache-")
os.environ.setdefault("DIAG_DEV", "1")
os.environ.setdefault("DIAG_WEB", ROOT)
os.environ.setdefault("DIAG_DB", os.path.join(TMP, "diag.sqlite3"))
os.environ.setdefault("DIAG_PAPERS", os.path.join(TMP, "papers"))
os.environ.setdefault("DIAG_ANNOT", os.path.join(TMP, "annot"))

_spec = importlib.util.spec_from_file_location("diagapp_cache", APP)
app = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(app)
app.initialize()  # 建表：HTML 页会写一条 activity 记录


def fetch(path, method="GET"):
    captured = {}
    env = {
        "PATH_INFO": path,
        "REQUEST_METHOD": method,
        "QUERY_STRING": "",
        "CONTENT_LENGTH": "",
        "wsgi.input": io.BytesIO(b""),
        "wsgi.url_scheme": "https",
        "HTTP_HOST": "www.siyuejn.com",
    }

    def start(status, headers):
        captured["status"] = int(status.split()[0])
        captured["headers"] = dict(headers)

    body = b"".join(app.application(env, start))
    captured["body"] = body
    return captured


def cache_of(path):
    got = fetch(path)
    return got["status"], got["headers"].get("Cache-Control")


def test_vendor_is_long_lived():
    code, cc = cache_of("/diagnostics/assets/vendor/cytoscape.min.js")
    assert code == 200, code
    assert cc == "private, max-age=604800", cc


def test_own_scripts_are_short():
    code, cc = cache_of("/diagnostics/assets/annotate.js")
    assert code == 200, code
    assert cc == "private, max-age=300", cc


def test_html_stays_no_store():
    code, cc = cache_of("/diagnostics/v2/index.html")
    assert code == 200, code
    assert cc == "private, no-store", cc


def test_api_json_stays_no_store():
    code, cc = cache_of("/diagnostics/api/session")
    assert code == 200, code
    assert cc == "private, no-store", cc


def test_missing_file_is_not_cached():
    code, cc = cache_of("/diagnostics/assets/vendor/nope-1.0.0.js")
    assert code == 404, code
    assert cc == "private, no-store", cc


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
    print("缓存头 5 项全过")
