"""Lấy NỘI DUNG bài báo (không chỉ tiêu đề RSS) và tìm tin theo từ khoá — không cần search grounding.

- resolve_url: đổi link news.google.com/rss/articles/... thành link gốc của toà soạn. Google không công bố API này
  (đọc chữ ký trên trang rồi gọi batchexecute) nên có thể hỏng bất cứ lúc nào -> trả None, nơi gọi dùng tiêu đề như cũ.
- fetch_text: tải trang, gom các đoạn <p>. Trang trả phí / chặn bot -> chuỗi rỗng.
- search_news: Google News RSS + nội dung từng bài, dùng thay cho công cụ Google Search của Gemini.
Chỉ phụ thuộc requests + thư viện chuẩn.
"""
import html, ipaddress, json, re, socket, time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import quote, quote_plus, urljoin, urlsplit

import requests
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
TIMEOUT = 12
MAX_BYTES = 2_000_000
MAX_SECONDS = 30        # trần thời gian tải thân bài (timeout của requests chỉ tính giữa 2 gói tin)
MIN_TEXT = 200          # ngắn hơn mức này coi như không đọc được (trang chặn, trang video...)
BATCH_URL = "https://news.google.com/_/DotsSplashUi/data/batchexecute"


def is_public(url):
    """Chỉ http/https tới địa chỉ công khai (link đến từ RSS và trang lạ)."""
    try:
        p = urlsplit(url)
        if p.scheme not in ("http", "https") or not p.hostname:
            return False
        return all(ipaddress.ip_address(a[4][0]).is_global for a in socket.getaddrinfo(p.hostname, None))
    except (OSError, ValueError):
        return False


# Chống DNS rebinding: is_public() phân giải tên trước, nhưng lúc kết nối DNS có thể trả IP khác.
# Vì vậy kiểm tra lại IP của kết nối THẬT, trước khi bắt tay TLS / gửi request.
class _Guard:
    def _new_conn(self):
        sock = super()._new_conn()
        if not ipaddress.ip_address(sock.getpeername()[0]).is_global:
            sock.close()
            raise OSError("địa chỉ nội bộ")
        return sock


class _HTTP(_Guard, HTTPConnection): pass
class _HTTPS(_Guard, HTTPSConnection): pass
class _HTTPPool(HTTPConnectionPool): ConnectionCls = _HTTP
class _HTTPSPool(HTTPSConnectionPool): ConnectionCls = _HTTPS


class _PublicOnly(requests.adapters.HTTPAdapter):
    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = {"http": _HTTPPool, "https": _HTTPSPool}


SAFE = requests.Session()
SAFE.trust_env = False          # qua proxy thì IP kết nối là của proxy, không kiểm tra được đích
SAFE.mount("http://", _PublicOnly())
SAFE.mount("https://", _PublicOnly())


def is_google_news(url):
    return urlsplit(url).hostname == "news.google.com"


def resolve_url(url, session=requests):
    """Link thường: trả nguyên. Link Google News: trả link gốc, hoặc None nếu không giải được."""
    if not is_google_news(url):
        return url
    m = re.search(r"/(?:rss/)?(?:articles|read)/([A-Za-z0-9_-]+)", urlsplit(url).path)
    if not m:
        return None
    aid = m.group(1)
    try:
        page = session.get(f"https://news.google.com/rss/articles/{aid}", headers={"User-Agent": UA}, timeout=TIMEOUT)
        sig = re.search(r'data-n-a-sg="([^"]+)"', page.text)
        ts = re.search(r'data-n-a-ts="(\d+)"', page.text)
        if not sig or not ts:
            return None
        inner = ["garturlreq", [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1, None, None, None, None, None, 0, 1],
                                "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0], aid, int(ts.group(1)), sig.group(1)]
        body = "f.req=" + quote(json.dumps([[["Fbv4je", json.dumps(inner)]]]))
        r = session.post(BATCH_URL, data=body, timeout=TIMEOUT,
                         headers={"User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"})
        for line in r.text.splitlines():
            if "garturlres" not in line:
                continue
            for row in json.loads(line):
                if len(row) > 2 and row[1] == "Fbv4je" and row[2]:
                    real = json.loads(row[2])[1]
                    return real if str(real).startswith("http") else None
    except Exception:
        return None
    return None


class _Paragraphs(HTMLParser):
    SKIP = {"script", "style", "noscript", "nav", "header", "footer", "aside", "form", "figure"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip, self.buf, self.out, self.desc = 0, None, [], ""

    def _flush(self):
        if self.buf is not None:
            t = re.sub(r"\s+", " ", "".join(self.buf)).strip()
            if len(t) >= 40 and t not in self.out:
                self.out.append(t)
            self.buf = None

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag == "p" and not self.skip:
            self._flush()
            self.buf = []
        elif tag == "meta":
            a = dict(attrs)
            if (a.get("property") or a.get("name")) in ("og:description", "description"):
                self.desc = self.desc or (a.get("content") or "").strip()

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag == "p":
            self._flush()

    def handle_data(self, data):
        if self.buf is not None and not self.skip:
            self.buf.append(data)


def extract_text(page):
    p = _Paragraphs()
    try:
        p.feed(page)
        p.close()
    except Exception:
        pass
    p._flush()
    text = "\n".join(p.out)
    return text if len(text) >= MIN_TEXT else p.desc


def fetch_text(url, max_chars=1500, session=SAFE):
    """-> nội dung bài (cắt ở max_chars) hoặc "" nếu không đọc được."""
    try:
        for _ in range(4):                       # tự theo redirect để kiểm tra từng địa chỉ
            if not is_public(url):
                return ""
            r = session.get(url, headers={"User-Agent": UA, "Accept": "text/html"}, timeout=TIMEOUT,
                            allow_redirects=False, stream=True)
            if r.status_code in (301, 302, 303, 307, 308):
                url = urljoin(url, r.headers.get("location", ""))
                r.close()
                continue
            if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
                r.close()
                return ""
            raw, deadline = b"", time.monotonic() + MAX_SECONDS
            for chunk in r.iter_content(16384):
                raw += chunk
                if len(raw) >= MAX_BYTES or time.monotonic() > deadline:
                    break
            r.close()
            charset = re.search(r"charset=([\w-]+)", r.headers.get("content-type", ""))
            try:
                page = raw.decode(charset.group(1) if charset else "utf-8", "replace")
            except LookupError:                  # charset lạ do máy chủ khai sai
                page = raw.decode("utf-8", "replace")
            text = extract_text(page)
            return text[:max_chars] if len(text) >= 80 else ""
    except Exception:
        return ""
    return ""


def read_article(urls, max_chars=1500):
    """Thử lần lượt các link của cùng một tin (link trực tiếp trước, Google News sau) -> (link gốc, nội dung)."""
    for u in sorted(urls, key=is_google_news)[:3]:
        real = resolve_url(u)
        text = fetch_text(real, max_chars) if real else ""
        if text:
            return real, text
    return None, ""


def read_many(url_lists, max_chars=1500, workers=4):
    with ThreadPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(lambda u: read_article(u, max_chars), url_lists))


def parse_rss(xml, limit):
    rows = []
    for item in ET.fromstring(xml).iter("item"):
        get = lambda k: html.unescape((item.findtext(k) or "").strip())
        try:
            when = parsedate_to_datetime(get("pubDate"))
            stamp, day = when.timestamp(), when.date().isoformat()
        except (TypeError, ValueError):
            stamp, day = 0, ""
        rows.append((stamp, {"title": get("title"), "url": get("link"), "source": get("source"), "date": day}))
    rows.sort(key=lambda r: r[0], reverse=True)
    return [r for _, r in rows[:limit]]


def search_news(query, n=4, days=120, max_chars=1200):
    """-> [{title, url, source, date, text}] mới nhất trước. Lỗi mạng -> []."""
    url = f"https://news.google.com/rss/search?q={quote_plus(f'{query} when:{days}d')}&hl=vi&gl=VN&ceid=VN:vi"
    try:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=TIMEOUT)
        r.raise_for_status()
        rows = parse_rss(r.content, n)
    except Exception as e:
        print(f"[tin] {query}: {type(e).__name__}: {str(e)[:80]}")
        return []
    for row, (real, text) in zip(rows, read_many([[x["url"]] for x in rows], max_chars)):
        row["url"], row["text"] = real or row["url"], text
    return rows
