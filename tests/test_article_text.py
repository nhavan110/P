#!/usr/bin/env python3
"""Test offline: crawl/article_text.py (không gọi mạng, DNS và HTTP đều giả). Chạy: python tests/test_article_text.py"""
import json
import socket
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "crawl"))
import article_text as A

# ── DNS giả: tên miền -> IP cố định ──
HOSTS = {"bao.vn": "93.184.216.34", "news.google.com": "142.250.0.1", "noibo.vn": "10.0.0.5"}


def fake_getaddrinfo(host, port, *a, **k):
    ip = HOSTS.get(host, host if host[0].isdigit() else None)
    if not ip:
        raise socket.gaierror(host)
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))]


_real_getaddrinfo = socket.getaddrinfo
socket.getaddrinfo = fake_getaddrinfo


class Resp:
    def __init__(self, status=200, body="", headers=None):
        self.status_code, self.text, self.content = status, body, body.encode()
        self.headers = {"content-type": "text/html; charset=utf-8", **(headers or {})}

    def iter_content(self, size):
        yield self.content

    def close(self):
        pass

    def raise_for_status(self):
        assert self.status_code == 200


class Session:
    def __init__(self, pages, post=""):
        self.pages, self.posted, self.seen = pages, post, []

    def get(self, url, **k):
        self.seen.append(url)
        return self.pages.get(url, Resp(404))

    def post(self, url, **k):
        return Resp(body=self.posted)


# ── is_public: chặn địa chỉ nội bộ và giao thức lạ ──
assert A.is_public("https://bao.vn/a")
for bad in ("file:///etc/passwd", "ftp://bao.vn/a", "http://127.0.0.1/", "http://noibo.vn/",
            "http://169.254.169.254/", "http://khong-ton-tai.vn/", "https:///x"):
    assert not A.is_public(bad), bad

# ── extract_text: gom <p>, bỏ script/nav/đoạn ngắn/đoạn lặp; quá ngắn thì dùng meta description ──
P1, P2 = "Đoạn một nói về kết quả kinh doanh quý. " * 4, "Đoạn hai nói về kế hoạch cổ tức năm nay. " * 4
page = f"<nav><p>{'menu ' * 20}</p></nav><p>{P1}</p><p>ngắn</p><script>var x</script><p>{P2}</p><p>{P1}</p>"
assert A.extract_text(page) == f"{P1.strip()}\n{P2.strip()}"
assert A.extract_text('<meta property="og:description" content="Tóm tắt bài"><p>ngắn</p>') == "Tóm tắt bài"

# ── fetch_text: cắt độ dài, tự theo redirect và kiểm tra lại địa chỉ, lỗi -> "" ──
s = Session({"https://bao.vn/a": Resp(body=page),
             "https://bao.vn/r": Resp(302, headers={"location": "/a"}),
             "https://bao.vn/ssrf": Resp(302, headers={"location": "http://noibo.vn/"}),
             "https://bao.vn/pdf": Resp(body=page, headers={"content-type": "application/pdf"})})
assert A.fetch_text("https://bao.vn/r", 100, s) == P1[:100]
assert A.fetch_text("https://bao.vn/ssrf", session=s) == "" and "http://noibo.vn/" not in s.seen
assert A.fetch_text("https://bao.vn/pdf", session=s) == "" and A.fetch_text("https://bao.vn/404", session=s) == ""

# ── resolve_url: link thường giữ nguyên; link Google News giải ra link gốc hoặc None ──
assert A.resolve_url("https://bao.vn/a", s) == "https://bao.vn/a"
gn = "https://news.google.com/rss/articles/ABC123?oc=5"
signed = {"https://news.google.com/rss/articles/ABC123": Resp(body='<div data-n-a-sg="sig" data-n-a-ts="1700000000">')}
reply = ")]}'\n\n" + json.dumps([["wrb.fr", "Fbv4je", json.dumps(["garturlres", "https://bao.vn/a"])]])
assert A.resolve_url(gn, Session(signed, reply)) == "https://bao.vn/a"
assert A.resolve_url(gn, Session({})) is None and A.resolve_url(gn, Session(signed, "hỏng")) is None
assert A.resolve_url("https://news.google.com/topics/x", s) is None

# ── read_article: thử link trực tiếp trước Google News ──
A.resolve_url = lambda u: None if A.is_google_news(u) else u
A.fetch_text = lambda u, n=1500: "nội dung" if u.endswith("/ok") else ""
assert A.read_article([gn, "https://bao.vn/hong", "https://bao.vn/ok"]) == ("https://bao.vn/ok", "nội dung")
assert A.read_article([gn]) == (None, "")

# ── parse_rss + search_news: mới nhất trước, lỗi mạng -> [] ──
item = lambda t, link, d: f"<item><title>{t}</title><link>{link}</link><pubDate>{d}</pubDate><source>S</source></item>"
rss = ("<rss><channel>" + item("cũ", gn, "Mon, 05 Jan 2026 08:00:00 GMT")
       + item("mới", "https://bao.vn/ok", "Tue, 06 Jan 2026 08:00:00 GMT") + "</channel></rss>")
assert [r["title"] for r in A.parse_rss(rss, 5)] == ["mới", "cũ"] and len(A.parse_rss(rss, 1)) == 1
A.requests = SimpleNamespace(get=lambda *a, **k: Resp(body=rss))
rows = A.search_news("AAA")
assert (rows[0]["date"], rows[0]["text"]) == ("2026-01-06", "nội dung")
assert rows[1]["url"] == gn and rows[1]["text"] == ""          # không giải được: giữ link cũ
A.requests = SimpleNamespace(get=lambda *a, **k: Resp(503))
assert A.search_news("AAA") == []

# ── SAFE: chặn ở tầng kết nối (DNS rebinding), server nội bộ không nhận được request ──
import http.server, threading
import requests as real_requests
socket.getaddrinfo = _real_getaddrinfo
hits = []


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        hits.append(1)
        self.send_response(200)
        self.end_headers()


srv = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
try:
    A.SAFE.get(f"http://127.0.0.1:{srv.server_port}/", timeout=5)
    raise AssertionError("phải chặn địa chỉ nội bộ")
except real_requests.ConnectionError:
    pass
finally:
    srv.shutdown()
assert not hits

print("PASSED")
