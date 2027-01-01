"""
Router Gemini có SỔ HẠN MỨC dùng chung (data/news/gemini_usage.json).

Dùng chung cho crawl/news_pipeline.py, market/ai_outlook.py, market/ai_events.py,
market/ai_forecast.py và portfolio/overview_ai.py: free tier tính hạn mức theo
project/model nên mọi nơi gọi Gemini phải cộng vào CÙNG sổ.
Chỉ phụ thuộc thư viện chuẩn (google-genai nạp lười khi gọi).
crawl/gemini_router.py giữ làm shim tương thích ngược cho CI merge driver & import cũ.
"""
import os, re, json, time, sys
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

if str(Path(__file__).resolve().parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.common import VN_TZ  # noqa: E402

PT = ZoneInfo("America/Los_Angeles")


# ================= Gemini — router có sổ hạn mức (notebook ô 10) =================
def api_key():
    """Đọc key lúc dùng (không chốt ở lúc import) để test/đổi env có hiệu lực."""
    return os.environ.get("GEMINI_API_KEY", "").strip()


GEMINI_API_KEY = api_key()   # giữ tên cũ cho news_pipeline

# ---- Chuỗi model: mạnh -> yếu ----
MODEL_CHAIN = ["gemini-helium", "gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]
MODEL_LIMITS = {                       # (RPM, RPD) free tier — đối chiếu với https://aistudio.google.com/rate-limit
    "gemini-helium":         (5, 20),
    "gemini-4-hydrogen":     (5, 20),
    "gemini-3.8-flash":      (5, 20),
    "gemini-3.6-flash":      (5, 20),
    "gemini-3.5-flash-lite": (15, 500),
}
RPD_RESERVE   = 1      # chừa lại mỗi model 1 request/ngày cho việc thử tay trong AI Studio
MAX_WAIT_SEC  = 25     # sẵn sàng đợi tối đa chừng này giây để dùng model mạnh hơn (RPM 5 = 12s/request)
MAX_ATTEMPTS_PER_CALL = 6   # trần cứng: một lệnh gọi không bao giờ đốt quá 6 request


def parse_json_response(resp):
    """Ưu tiên resp.parsed (pydantic); không có thì đọc resp.text. JSON bị cắt giữa chừng -> giữ phần tử đã hoàn chỉnh."""
    if getattr(resp, "parsed", None) is not None: return resp.parsed
    txt = (resp.text or "").strip()
    if not txt: raise ValueError("Gemini trả rỗng (bị lọc an toàn hoặc hết max_output_tokens)")
    txt = re.sub(r"^```(?:json)?|```$", "", txt, flags=re.M).strip()
    try: return json.loads(txt)
    except json.JSONDecodeError:
        cut = txt.rfind("},")
        if cut < 0: raise
        print("  (JSON bị cắt giữa chừng - giữ phần đã hoàn chỉnh)")
        return json.loads(txt[:cut + 1] + "]")


class GeminiRouter:
    def __init__(self, chain, limits, path):
        self.chain, self.limits, self.path = chain, limits, Path(path)
        self.events = []                                    # mỗi request (kể cả lỗi) -> dùng cho file log
        self.recent = {m: deque() for m in chain}           # thời điểm các request trong 60s qua (RPM)
        self.cool, self.err_n, self._client, self.fatal = {}, {}, None, None
        st = {}
        if self.path.exists():
            try:
                with open(self.path, encoding="utf-8") as f:
                    st = json.load(f)
            except Exception:
                st = {}
        if not isinstance(st, dict): st = {}
        if st.get("day") != self.today_pt():                # qua mốc reset -> sổ mới (giữ cờ khả năng của model)
            st = {"day": self.today_pt(), "used": {}, "dead": {}, "flags": st.get("flags", {})}
        for k in ("used", "dead", "flags"): st.setdefault(k, {})
        self.st = st; self._save()

    @staticmethod
    def today_pt(): return datetime.now(PT).strftime("%Y-%m-%d")
    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.st, f, ensure_ascii=False)
        tmp.replace(self.path)
    def left(self, m): return self.limits[m][1] - RPD_RESERVE - self.st["used"].get(m, 0)
    def usable(self, m): return m not in self.st["dead"] and self.left(m) > 0

    def _rpm_wait(self, m):
        now, q = time.time(), self.recent[m]
        while q and now - q[0] >= 61: q.popleft()
        w = (61 - (now - q[0])) if len(q) >= self.limits[m][0] else 0
        return max(w, self.cool.get(m, 0) - now, 0)

    def _pick(self, exclude, avoid=()):
        alive = [m for m in self.chain if self.usable(m) and m not in exclude]
        alive = [m for m in alive if m not in avoid] or alive   # ưu tiên model chưa dính 429 trong lệnh gọi này
        if not alive: return None, 0
        waits = {m: self._rpm_wait(m) for m in alive}
        for m in alive:                                      # mạnh -> yếu: lấy model mạnh nhất chờ được trong MAX_WAIT_SEC
            if waits[m] <= MAX_WAIT_SEC: return m, waits[m]
        m = min(alive, key=waits.get); return m, waits[m]

    def _count(self, m):                                     # tính request TRƯỚC khi gọi: request lỗi vẫn bị Google tính vào RPD
        self.st["used"][m] = self.st["used"].get(m, 0) + 1
        self.recent[m].append(time.time()); self._save()

    def _kill(self, m, why):
        self.st["dead"][m] = why; self._save()

    def _ev(self, m, ok, tag, err="", resp=None, sec=0):
        u = getattr(resp, "usage_metadata", None)
        self.events.append({"ok": ok, "model": m, "tag": tag, "err": err, "sec": round(sec, 1),
                            "in": getattr(u, "prompt_token_count", None), "out": getattr(u, "candidates_token_count", None),
                            "think": getattr(u, "thoughts_token_count", None)})

    def _generate(self, m, contents, schema, temperature, max_out, thinking):
        from google import genai
        from google.genai import types
        if self._client is None: self._client = genai.Client(api_key=api_key(), http_options=types.HttpOptions(timeout=180_000))
        cfg = {"temperature": temperature, "max_output_tokens": max_out}
        if schema is not None: cfg.update(response_mime_type="application/json", response_schema=schema)
        if thinking and not self.st["flags"].get(m, {}).get("no_thinking"):
            try: cfg["thinking_config"] = types.ThinkingConfig(thinking_level=thinking)
            except Exception: pass                           # SDK không có thinking_level -> gọi không kèm cấu hình thinking
        if getattr(self, "tools", None): cfg["tools"] = self.tools   # vd Google Search
        return self._client.models.generate_content(model=m, contents=contents, config=types.GenerateContentConfig(**cfg))

    def _on_error(self, m, e, tag):
        """True = đã xử lý, thử lại (có thể ở model khác); False = lỗi không xử lý được (vd key sai) -> dừng."""
        code, msg = getattr(e, "code", None), str(e)
        self._ev(m, False, tag, f"{code}: {msg[:300]}")
        print(f"  ! {m} lỗi {code}: {msg[:300]}")
        if code == 404: self._kill(m, "404 - model không tồn tại (kiểm tra tên model)"); return True
        if code == 429:
            if re.search(r"PerDay|per day|daily|limit: 0", msg, re.I):
                self.st["used"][m] = self.limits[m][1]; self._kill(m, "hết quota ngày / không có free tier"); return True
            d = re.search(r"retry\s*(?:in|Delay)?\W{0,6}([\d.]+)\s*s", msg, re.I)
            self.err_n[m] = self.err_n.get(m, 0) + 1
            self.cool[m] = time.time() + (300 if self.err_n[m] >= 2 else (float(d.group(1)) if d else 20) + 1)
            return True
        if code in (500, 503, 504):
            self.err_n[m] = self.err_n.get(m, 0) + 1
            self.cool[m] = time.time() + (300 if self.err_n[m] >= 2 else 15 * self.err_n[m]); return True
        if code == 400 and re.search(r"thinking", msg, re.I) and not self.st["flags"].get(m, {}).get("no_thinking"):
            self.st["flags"].setdefault(m, {})["no_thinking"] = True; self._save(); return True
        return False

    def call(self, contents, schema=None, temperature=0.1, max_output_tokens=16384, thinking="low", validate=None, tag=""):
        """-> (dữ liệu đã parse, model đã dùng). Tối đa MAX_ATTEMPTS_PER_CALL request.
        Mọi lỗi không cứu được đều ném RuntimeError để nơi gọi chuyển sang phương án dự phòng (không làm sập cả lượt chạy)."""
        if self.fatal: raise RuntimeError(self.fatal)
        if not api_key(): raise RuntimeError("Chưa có GEMINI_API_KEY — bỏ qua Gemini")
        try: from google.genai import errors
        except ImportError as e: raise RuntimeError(f"Chưa cài google-genai: {e}")
        exclude, limited = set(), set()
        for _ in range(MAX_ATTEMPTS_PER_CALL):
            m, wait = self._pick(exclude, limited)
            if m is None: raise RuntimeError("Không còn model nào dùng được lúc này. " + self.brief())
            if wait > 0.5: print(f"  … đợi {wait:.0f}s để dùng {m}"); time.sleep(wait)
            self._count(m); t0 = time.time()
            try:
                resp = self._generate(m, contents, schema, temperature, max_output_tokens, thinking)
            except errors.APIError as e:
                if self._on_error(m, e, tag):
                    if getattr(e, "code", None) == 429: limited.add(m)
                    continue
                self.fatal = f"Gemini lỗi không xử lý được ({getattr(e, 'code', '?')}): {str(e)[:200]}"
                raise RuntimeError(self.fatal) from e
            except Exception as e:                           # lỗi mạng / SDK: bỏ model này cho lệnh gọi này, thử model kế
                self._ev(m, False, tag, f"{type(e).__name__}: {str(e)[:200]}")
                print(f"  ! {m} {type(e).__name__}: {str(e)[:200]}")
                exclude.add(m); continue
            try:
                data = parse_json_response(resp) if schema is not None else (resp.text or "")
                ok = bool(data) if validate is None else bool(validate(data))
                why = "" if ok else "output không đạt kiểm tra (quá ít/rỗng)"
            except Exception as ex:
                data, ok, why = None, False, f"output hỏng: {type(ex).__name__}: {str(ex)[:100]}"
            self._ev(m, ok, tag, why, resp, time.time() - t0)
            if not ok:
                print(f"  ! {m}: {why}")
                exclude.add(m); continue
            self.err_n[m] = 0
            return data, m
        raise RuntimeError(f"Đã thử {MAX_ATTEMPTS_PER_CALL} request mà không có kết quả hợp lệ. " + self.brief())

    def brief(self):
        return "; ".join(f"{m.replace('gemini-', '')}: còn {max(self.left(m), 0)}" + (" (cạn)" if m in self.st["dead"] else "") for m in self.chain)

    def show(self):
        nxt = (datetime.now(PT) + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        print("Sổ hạn mức Gemini: " + self.brief())
        print(f"  (hạn mức ngày reset lúc {nxt.astimezone(VN_TZ):%H:%M %d/%m} giờ VN)")


# ───────────────────────── Gộp sổ hạn mức khi 2 workflow cùng ghi (merge driver của git) ─────────────────────────
# news.yml và market.yml chạy cùng lúc 08:00 và cùng sửa data/news/gemini_usage.json (1 dòng JSON) -> `git pull --rebase`
# sẽ xung đột văn bản. Driver này gộp theo nghĩa: số request = bản A + bản B − bản gốc (cộng dồn, không mất request nào).
# Cài trong workflow:  git config merge.geminiusage.driver "python3 crawl/gemini_router.py merge-driver %O %A %B"
# (.gitattributes đã gán `data/news/gemini_usage.json merge=geminiusage`)

def merge_ledgers(base, a, b):
    base, a, b = (x if isinstance(x, dict) else {} for x in (base, a, b))
    if a.get("day") != b.get("day"):                      # khác ngày PT: lấy sổ của ngày mới hơn
        return a if (a.get("day") or "") > (b.get("day") or "") else b
    day = a.get("day")
    a_used = a.get("used") if isinstance(a.get("used"), dict) else {}
    b_used = b.get("used") if isinstance(b.get("used"), dict) else {}
    base_ok = base.get("day") == day and isinstance(base.get("used"), dict)
    used = {}
    for m in set(a_used) | set(b_used):
        av, bv = a_used.get(m, 0), b_used.get(m, 0)
        if base_ok:
            used[m] = max(av, bv, av + bv - base["used"].get(m, 0))
        elif base.get("day") and base["day"] < day:
            used[m] = av + bv          # base là sổ ngày cũ: 2 bên đều đếm lại từ 0 -> cộng dồn
        else:
            # base lỗi/rỗng: không biết phần chung -> lấy max để không đếm đúp
            used[m] = max(av, bv)
    flags = {}
    for src in (base, a, b):
        for m, f in (src.get("flags") or {}).items():
            flags.setdefault(m, {}).update(f if isinstance(f, dict) else {})
    return {"day": day, "used": used, "dead": {**a.get("dead", {}), **b.get("dead", {})}, "flags": flags}


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) == 4 and argv[0] == "merge-driver":      # %O %A %B ; kết quả ghi đè %A
        out = merge_ledgers(_load(argv[1]), _load(argv[2]), _load(argv[3]))
        with open(argv[2], "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False)
        return 0
    print("Dùng: python3 crawl/gemini_router.py merge-driver BASE OURS THEIRS", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
