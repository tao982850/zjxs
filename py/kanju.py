# -*- coding: utf-8 -*-
"""
看剧AI / KANJU.AI —— TVBox / FongMi / 影视 5.8.x 系 Python Spider
站点：https://kanju28.com

v2 变更（针对客户端反馈）：
  1. 多线路：详情页按 provider 生成多条线路（看剧AI / 非凡资源 / 1080P-专享O …），可手动切源；
     每集 id 形如 "token@provider_id"，播放时优先用所选线路，失败自动落到其它线路。
  2. 提速：线路列表按 token 缓存 300s；m3u8 直链直接返回不再探测；仅当只有 mp4 时才探测一次。
  3. 翻页兜底：page 传 0/空时按 1 处理；结果为空自动重试一次并去掉 kind 再试；
     返回 page/pagecount/limit/total/list 全为 int + list，防止壳判“没有更多”。
  4. 分类防御：卡片字段非 dict 时跳过，单条异常不影响整页（避免整页空白）。

宿主约定（5.8.x py 运行时）：只用标准库；init 不联网；playerContent 恰好返回 header/parse/url；
公共方法带 *args/**kwargs；异常不外抛。

签名：signature = hex(HMAC_SHA256(key, "METHOD\\npath?query\\ntimestamp\\nnonce"))（换行分隔）

自检：python kanju.py
"""

import hashlib
import hmac
import json
import random
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

API = "https://kanju28.com"
SIGN_KEY = "557d0e4ae929f438da6bd84412374e6086b8af09b3fed54bf22601d5bf8c54a0"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
TIMEOUT = 8
PAGE_LIMIT = 24
CACHE_TTL = 300

CATS = [
    ("movie", "电影"),
    ("series", "电视剧"),
    ("short_drama", "短剧"),
    ("anime", "动漫"),
    ("variety", "综艺"),
    ("documentary", "纪录片"),
    ("sports", "体育"),
]
KIND_CN = dict(CATS)

try:
    from base.spider import Spider as _BaseSpider  # type: ignore
except Exception:
    class _BaseSpider(object):
        def __init__(self, *args, **kwargs):
            pass

        def init(self, *args, **kwargs):
            pass


def _now_ms():
    return str(int(time.time() * 1000))


def _nonce():
    return "%032x" % random.getrandbits(128)


def _sign(method, path, query, timestamp, nonce):
    full = path + (("?" + query) if query else "")
    msg = "%s\n%s\n%s\n%s" % (method.upper(), full, timestamp, nonce)
    return hmac.new(SIGN_KEY.encode("utf-8"), msg.encode("utf-8"), hashlib.sha256).hexdigest()


class Spider(_BaseSpider):
    def __init__(self, *args, **kwargs):
        try:
            super(Spider, self).__init__(*args, **kwargs)
        except Exception:
            pass
        self.extend = ""
        self._cache = {}

    # ---------------- 基础 ----------------
    def init(self, extend="", *args, **kwargs):
        self.extend = extend or ""

    def _query(self, params):
        params = params or {}
        return "&".join(
            "%s=%s" % (quote(str(k), safe=""), quote(str(v), safe=""))
            for k, v in params.items() if v != ""
        )

    def _http(self, url, method="GET", headers=None, body=None, max_bytes=None):
        hdr = {"User-Agent": UA, "Accept": "application/json"}
        hdr.update(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            hdr["Content-Type"] = "application/json; charset=utf-8"
        req = Request(url, headers=hdr, data=data, method=method.upper())
        try:
            with urlopen(req, timeout=TIMEOUT) as r:
                # 大文件（mp4 流）只取前若干字节，避免把整条视频下完导致“加载慢”
                body_bytes = r.read(max_bytes) if max_bytes else r.read()
                return r.status, dict(r.headers), body_bytes
        except HTTPError as e:
            try:
                return e.code, dict(e.headers or {}), e.read(max_bytes) if max_bytes else e.read()
            except Exception:
                return e.code, {}, b""
        except (URLError, Exception):
            return 0, {}, b""

    def api(self, path, params=None, method="GET", body=None):
        query = self._query(params)
        ts, nonce = _now_ms(), _nonce()
        full = API + path + (("?" + query) if query else "")
        headers = {
            "x-ai-movie-timestamp": ts,
            "x-ai-movie-nonce": nonce,
            "x-ai-movie-signature": _sign(method, path, query, ts, nonce),
        }
        status, _h, raw = self._http(full, method, headers, body)
        if status != 200 or not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8", "replace"))
        except Exception:
            return {}

    def _cached(self, key, producer):
        now = time.time()
        item = self._cache.get(key)
        if item and now - item[0] < CACHE_TTL:
            return item[1]
        val = producer()
        if val:
            self._cache[key] = (now, val)
        return val

    def _is_m3u8(self, url):
        u = (url or "").lower()
        return ".m3u8" in u or "mpegurl" in u

    def _stream_ok(self, url):
        if not url or not url.startswith("http"):
            return False
        status, hdrs, raw = self._http(url, "GET", {"Accept": "*/*"}, max_bytes=1024)
        if status != 200:
            return False
        ct = str(hdrs.get("Content-Type") or "").lower()
        peek = raw[:256] if raw else b""
        return bool(b"EXTM3U" in peek or "mpegurl" in ct or "video/" in ct or peek[4:8] == b"ftyp")

    # ---------------- 列表 ----------------
    def _card(self, c):
        if not isinstance(c, dict):
            return None
        cid = c.get("id") or c.get("variant_id") or ""
        if not cid:
            return None
        return {
            "vod_id": cid,
            "vod_name": c.get("title") or c.get("normalized_title") or "",
            "vod_pic": c.get("poster_url") or c.get("carousel_url") or c.get("backdrop_url") or "",
            "vod_remarks": c.get("remarks") or c.get("episode_progress_text") or "",
            "vod_year": str(c.get("year") or ""),
            "vod_area": c.get("area") or "",
        }

    def _cards(self, arr):
        out = []
        for c in (arr or []):
            v = self._card(c)
            if v and v["vod_name"]:
                out.append(v)
        return out

    def homeContent(self, filter=False, *args, **kwargs):
        result = {"class": [{"type_id": k, "type_name": n} for k, n in CATS], "filters": {}, "list": []}
        try:
            j = self.api("/v1/feed/home",
                         {"scope": "public", "mode": "preview", "sections": "4", "cards": "12"})
            seen, vods = set(), []
            for sec in (j.get("sections") or []):
                if not isinstance(sec, dict):
                    continue
                for v in self._cards(sec.get("cards") or []):
                    if v["vod_id"] not in seen:
                        seen.add(v["vod_id"])
                        vods.append(v)
            result["list"] = vods
        except Exception:
            result["list"] = []
        return result

    def homeVideoContent(self, *args, **kwargs):
        try:
            return {"list": self.homeContent().get("list", [])}
        except Exception:
            return {"list": []}

    def homeVod(self, *args, **kwargs):
        return self.homeVideoContent()

    def _browse(self, params):
        """带兜底的分页请求：空结果重试一次；仍空且带 kind 时去掉 kind 再试一次"""
        j = self.api("/v1/browse/catalog", params)
        if j.get("cards"):
            return j
        j = self.api("/v1/browse/catalog", params)
        if j.get("cards"):
            return j
        if params.get("kind"):
            p2 = dict(params)
            p2.pop("kind", None)
            j = self.api("/v1/browse/catalog", p2)
            if j.get("cards"):
                return j
        return j or {}

    def categoryContent(self, tid, pg, filter=False, extend=None, *args, **kwargs):
        try:
            page = int(pg or 1)
        except Exception:
            page = 1
        if page < 1:
            page = 1
        kind = tid if tid in KIND_CN else ""
        params = {"page": str(page), "limit": str(PAGE_LIMIT)}
        if kind:
            params["kind"] = kind
        out = {"page": page, "pagecount": 1, "limit": PAGE_LIMIT, "total": 0, "list": []}
        try:
            j = self._browse(params)
            vods = self._cards(j.get("cards") or [])
            pg_info = j.get("pagination") or {}
            try:
                total = int(pg_info.get("total") or 0)
            except Exception:
                total = 0
            try:
                limit = int(pg_info.get("limit") or PAGE_LIMIT) or PAGE_LIMIT
            except Exception:
                limit = PAGE_LIMIT
            out["limit"] = limit
            out["total"] = total
            out["list"] = vods
            if total:
                out["pagecount"] = max(1, (total + limit - 1) // limit)
            else:
                # 没有总数时：本页满页就允许继续翻，空页或不满页就停
                out["pagecount"] = page + (1 if len(vods) >= limit else 0)
        except Exception:
            pass
        return out

    def searchContent(self, key, quick=False, *args, **kwargs):
        out = {"list": []}
        try:
            params = {"q": (key or "").strip(), "page": "1", "limit": "24"}
            j = self.api("/v1/browse/catalog", params)
            if not j.get("cards"):
                j = self.api("/v1/browse/catalog", params)
            out["list"] = self._cards(j.get("cards") or [])
        except Exception:
            pass
        return out

    # ---------------- 详情 ----------------
    def detailContent(self, ids, *args, **kwargs):
        vid = ""
        try:
            if isinstance(ids, (list, tuple)):
                vid = ids[0] if ids else ""
            else:
                vid = str(ids or "")
        except Exception:
            vid = ""
        if not vid:
            return {"list": []}
        try:
            j = self.api("/v1/catalog/%s" % vid)
            if not j:
                return {"list": []}
            eps = j.get("episodes") or []
            names, tokens = [], []
            for e in eps:
                if not isinstance(e, dict):
                    continue
                tok = e.get("token")
                if not tok:
                    continue
                names.append(e.get("title") or ("第%s集" % (e.get("number") or len(names) + 1)))
                tokens.append(tok)
            if not tokens:
                tokens, names = [vid], ["正片"]

            # 用第一集探一次线路作为详情页线路列表；只有 1 条时再探中间集，尽量多给几条
            providers = self._providers(tokens[0])
            if len(providers) <= 1 and len(tokens) > 2:
                merged, seen_pid = list(providers), set([p[1] for p in providers])
                for extra in self._providers(tokens[len(tokens) // 2]):
                    if extra[1] not in seen_pid:
                        seen_pid.add(extra[1])
                        merged.append(extra)
                providers = merged
            if providers:
                froms = [p[0] for p in providers]
                urls = ["#".join("%s$%s@%s" % (n.replace("$", " "), t, p[1])
                                 for n, t in zip(names, tokens)) for p in providers]
                play_from = "$$$".join(froms)
                play_url = "$$$".join(urls)
            else:
                play_from = "看剧AI"
                play_url = "#".join("%s$%s" % (n.replace("$", " "), t) for n, t in zip(names, tokens))

            vod = {
                "vod_id": vid,
                "vod_name": j.get("title") or "",
                "vod_pic": j.get("poster_url") or "",
                "vod_remarks": j.get("remarks") or j.get("episode_progress_text") or "",
                "vod_year": str(j.get("year") or ""),
                "vod_area": j.get("area") or "",
                "vod_lang": j.get("language") or "",
                "vod_actor": ",".join([a for a in (j.get("actors") or []) if isinstance(a, str)]),
                "vod_director": ",".join([a for a in (j.get("directors") or []) if isinstance(a, str)]),
                "vod_content": j.get("description") or "",
                "vod_play_from": play_from,
                "vod_play_url": play_url,
            }
            return {"list": [vod]}
        except Exception:
            return {"list": []}

    # ---------------- 播放 ----------------
    def _lines(self, token):
        def fetch():
            j = self.api("/v1/playback/episodes/%s" % token)
            return j.get("line_options") or []
        return self._cached(("lines", token), fetch)

    def _providers(self, token):
        """[(线路显示名, provider_id)]，按权重降序；用于生成多条播放线路"""
        try:
            opts = self._lines(token)
            seen, out = set(), []
            for o in sorted(opts, key=lambda x: -int(x.get("preference_weight") or 0)):
                pid = o.get("provider_id") or ""
                name = (o.get("provider_name") or o.get("display_label") or "").strip()
                if not pid or not name or pid in seen:
                    continue
                seen.add(pid)
                out.append((name, pid))
            return out[:6]
        except Exception:
            return []

    def _resolve(self, opt):
        url = (opt.get("url") or "").strip()
        if url.startswith("http"):
            return url
        if url.startswith("resolve://"):
            j = self.api("/v1/playback/resolve-line", {"view": "compact"}, "POST",
                         {"ticket": url[len("resolve://"):]})
            u = ((j.get("line") or {}).get("url") or "").strip()
            if u.startswith("http"):
                return u
        sid = opt.get("playback_source_id") or ""
        if sid:
            j = self.api("/v1/playback/resolve-line", {"view": "compact"}, "POST", {"ticket": sid})
            u = ((j.get("line") or {}).get("url") or "").strip()
            if u.startswith("http"):
                return u
        return ""

    def _pick(self, opts, want):
        """want 指定的 provider 优先，其余按原顺序兜底"""
        if not want:
            return opts
        first = [o for o in opts if o.get("provider_id") == want]
        rest = [o for o in opts if o.get("provider_id") != want]
        return first + rest

    def playerContent(self, flag=None, id="", vipFlags=None, *args, **kwargs):
        raw_id = str(id or "")
        token, _sep, want = raw_id.partition("@")
        if not token:
            return {"header": {"User-Agent": UA}, "parse": 0, "url": ""}
        try:
            opts = self._pick(self._lines(token), want)
            # 第一轮：直链 m3u8 直接返回（最快，通常都活）
            for o in opts:
                url = (o.get("url") or "").strip()
                if url.startswith("http") and self._is_m3u8(url):
                    return {"header": {"User-Agent": UA}, "parse": 0, "url": url}
            # 第二轮：解析票据，拿到 m3u8 就返回
            for o in opts:
                url = self._resolve(o)
                if url and self._is_m3u8(url):
                    return {"header": {"User-Agent": UA}, "parse": 0, "url": url}
            # 第三轮：只剩 mp4 时才探测一次，避免给播放器死链
            for o in opts:
                url = (o.get("url") or "").strip()
                if url.startswith("http") and self._stream_ok(url):
                    return {"header": {"User-Agent": UA}, "parse": 0, "url": url}
            for o in opts:
                url = self._resolve(o)
                if url:
                    return {"header": {"User-Agent": UA}, "parse": 0, "url": url}
        except Exception:
            pass
        return {"header": {"User-Agent": UA}, "parse": 0, "url": ""}


# ---------------- 自检 ----------------
def _self_test():
    sp = Spider()
    sp.init("")
    print("[1] homeContent:", len(sp.homeContent(False)["list"]), "条 | 分类", len(sp.homeContent(False)["class"]))
    for kind, cn in CATS:
        c = sp.categoryContent(kind, "1", False, {})
        print("    %-12s p1 条数=%-3s total=%-5s 首条=%s" % (kind, len(c["list"]), c["total"],
              c["list"][0]["vod_name"] if c["list"] else "-"))
    s2 = sp.categoryContent("series", "2", False, {})
    s1 = sp.categoryContent("series", "1", False, {})
    print("[2] 翻页: p1 首条=%s | p2 首条=%s | p2 page=%s pagecount=%s" % (
        s1["list"][0]["vod_name"] if s1["list"] else "-",
        s2["list"][0]["vod_name"] if s2["list"] else "-", s2["page"], s2["pagecount"]))
    d = sp.detailContent([s1["list"][0]["vod_id"]])
    if not d["list"]:
        print("    详情为空"); return 1
    v = d["list"][0]
    froms = v["vod_play_from"].split("$$$")
    groups = v["vod_play_url"].split("$$$")
    print("[3] detail: %s | 集数=%s | 线路=%s" % (v["vod_name"], len(groups[0].split("#")), froms))
    tok = groups[0].split("#")[0].split("$")[-1]
    t0 = time.time()
    p = sp.playerContent(froms[0], tok, [])
    dt = time.time() - t0
    print("[4] play: %.2fs | keys=%s | url=%s" % (dt, sorted(p.keys()), (p.get("url") or "")[:90]))
    if len(froms) > 1:
        tok2 = groups[1].split("#")[0].split("$")[-1]
        p2 = sp.playerContent(froms[1], tok2, [])
        print("    第二线路 %s -> %s" % (froms[1], (p2.get("url") or "")[:80]))
    ok = sp._is_m3u8(p.get("url", "")) or sp._stream_ok(p.get("url", ""))
    print("    真流校验:", "可播" if ok else "失败")
    try:
        json.dumps(p, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        print("    严格序列化: 通过")
    except Exception as e:
        print("    严格序列化: 失败", e); return 1
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(_self_test())