# -*- coding: utf-8 -*-
"""
看剧AI / KANJU.AI —— TVBox / FongMi / 影视 5.8.x 系 Python Spider
站点：https://kanju28.com

宿主约定（针对 5.8.x py 运行时，compatibilityId catvod-python-plugin-v4）：
  1. 只用标准库，不硬依赖 requests / bs4 / lzma 等宿主可能缺失的第三方库；
  2. init 内不联网，首次取数据时才请求；
  3. playerContent 返回键集合恰为 header / parse / url，header 为 dict；
  4. 公共方法带 *args/**kwargs，并补 homeVod 别名；
  5. 全方法 try/except 兜底，异常不外抛（外抛会被壳报成“爬虫加载失败”）。

签名口径（来自 jar 内已分发的 csp_Kanju28 Java 实现）：
  signature = hex(HMAC_SHA256(key, "METHOD\npath?query\ntimestamp\nnonce"))
  注意四段之间是换行符；用空格拼会被服务端判 invalid_request_signature。

失效边界：域名 kanju28.com 与 SIGN_KEY 写死，站点换域或升级构建后需同步更新。

自检：python kanju.py
"""

import hashlib
import hmac
import json
import random
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

API = "https://kanju28.com"
SIGN_KEY = "557d0e4ae929f438da6bd84412374e6086b8af09b3fed54bf22601d5bf8c54a0"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
TIMEOUT = 10
PAGE_LIMIT = 24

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

# 宿主基类：存在就继承（CatVod 系 py 运行时有 base.spider.Spider），否则退化为 object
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
    """16 字节随机 hex（32 字符），与 jar 的 randomHex(16) 一致"""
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

    # ---------------- 基础请求 ----------------
    def init(self, extend="", *args, **kwargs):
        # 不联网，避免初始化超时被壳判成加载失败
        self.extend = extend or ""

    def _query(self, params):
        params = params or {}
        return "&".join(
            "%s=%s" % (quote(str(k), safe=""), quote(str(v), safe=""))
            for k, v in params.items() if v != ""
        )

    def _http(self, url, method="GET", headers=None, body=None):
        """返回 (status, headers_dict, bytes)；失败 (0, {}, b"")"""
        hdr = {"User-Agent": UA, "Accept": "application/json"}
        hdr.update(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            hdr["Content-Type"] = "application/json; charset=utf-8"
        req = Request(url, headers=hdr, data=data, method=method.upper())
        try:
            with urlopen(req, timeout=TIMEOUT) as r:
                return r.status, dict(r.headers), r.read()
        except HTTPError as e:
            try:
                return e.code, dict(e.headers or {}), e.read()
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

    def _stream_ok(self, url):
        """流地址可用性探测：200 且首字节是 m3u8 / mp4 才算真流。该类 CDN 带 Referer 会 403，只发 UA。"""
        if not url or not url.startswith("http"):
            return False
        status, hdrs, raw = self._http(url, "GET", {"Accept": "*/*"})
        if status != 200:
            return False
        ct = str(hdrs.get("Content-Type") or "").lower()
        peek = raw[:256] if raw else b""
        if b"EXTM3U" in peek or "mpegurl" in ct:
            return True
        if "video/" in ct or peek[4:8] == b"ftyp":
            return True
        return False

    # ---------------- 列表 ----------------
    def _card(self, c):
        return {
            "vod_id": c.get("id") or c.get("variant_id") or "",
            "vod_name": c.get("title") or c.get("normalized_title") or "",
            "vod_pic": c.get("poster_url") or c.get("carousel_url") or c.get("backdrop_url") or "",
            "vod_remarks": c.get("remarks") or c.get("episode_progress_text") or "",
            "vod_year": str(c.get("year") or ""),
            "vod_area": c.get("area") or "",
        }

    def homeContent(self, filter=False, *args, **kwargs):
        result = {"class": [{"type_id": k, "type_name": n} for k, n in CATS], "filters": {}, "list": []}
        try:
            j = self.api("/v1/feed/home",
                         {"scope": "public", "mode": "preview", "sections": "4", "cards": "12"})
            seen, vods = set(), []
            for sec in (j.get("sections") or []):
                for c in (sec.get("cards") or []):
                    v = self._card(c)
                    if v["vod_id"] and v["vod_id"] not in seen:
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

    def categoryContent(self, tid, pg, filter=False, extend=None, *args, **kwargs):
        try:
            page = int(pg or 1)
        except Exception:
            page = 1
        kind = tid if tid in KIND_CN else "series"
        out = {"page": page, "pagecount": 1, "limit": PAGE_LIMIT, "total": 0, "list": []}
        try:
            j = self.api("/v1/browse/catalog",
                         {"kind": kind, "page": str(page), "limit": str(PAGE_LIMIT)})
            cards = j.get("cards") or []
            pg_info = j.get("pagination") or {}
            total = int(pg_info.get("total") or 0)
            limit = int(pg_info.get("limit") or PAGE_LIMIT) or PAGE_LIMIT
            out["pagecount"] = (total // limit + 1) if total else 9999
            out["total"] = total
            out["list"] = [self._card(c) for c in cards]
        except Exception:
            pass
        return out

    def searchContent(self, key, quick=False, *args, **kwargs):
        out = {"list": []}
        try:
            j = self.api("/v1/browse/catalog",
                         {"q": (key or "").strip(), "page": "1", "limit": "24"})
            out["list"] = [self._card(c) for c in (j.get("cards") or [])]
        except Exception:
            pass
        return out

    # ---------------- 详情 ----------------
    def _episodes(self, cid):
        out, offset = [], 0
        for _ in range(6):
            j = self.api("/v1/catalog/%s/episodes" % cid, {"offset": str(offset), "limit": "100"})
            eps = j.get("episodes") or []
            out.extend(eps)
            more = (j.get("episode_pagination") or {}).get("has_more")
            if not more or not eps or len(out) >= 500:
                break
            offset += len(eps)
        return out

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
            if not eps:
                eps = self._episodes(vid)
            names, tokens = [], []
            for e in eps:
                tok = e.get("token")
                if not tok:
                    continue
                names.append(e.get("title") or ("第%s集" % (e.get("number") or len(names) + 1)))
                tokens.append(tok)
            if not tokens:
                tokens, names = [vid], ["正片"]
            play_url = "#".join("%s$%s" % (n.replace("$", " "), t) for n, t in zip(names, tokens))
            vod = {
                "vod_id": vid,
                "vod_name": j.get("title") or "",
                "vod_pic": j.get("poster_url") or "",
                "vod_remarks": j.get("remarks") or j.get("episode_progress_text") or "",
                "vod_year": str(j.get("year") or ""),
                "vod_area": j.get("area") or "",
                "vod_lang": j.get("language") or "",
                "vod_actor": ",".join(j.get("actors") or []),
                "vod_director": ",".join(j.get("directors") or []),
                "vod_content": j.get("description") or "",
                "vod_play_from": "看剧AI",
                "vod_play_url": play_url,
            }
            return {"list": [vod]}
        except Exception:
            return {"list": []}

    # ---------------- 播放 ----------------
    def _line_candidates(self, token):
        j = self.api("/v1/playback/episodes/%s" % token)
        opts = j.get("line_options") or []
        try:
            opts.sort(key=lambda o: (0 if str(o.get("url", "")).startswith("http") else 1,
                                     -int(o.get("preference_weight") or 0)))
        except Exception:
            pass
        return opts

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

    def playerContent(self, flag=None, id="", vipFlags=None, *args, **kwargs):
        # 宿主约定：返回键恰为 header / parse / url
        token = str(id or "")
        if "@" in token:
            token = token.split("@")[-1]
        if not token:
            return {"header": {"User-Agent": UA}, "parse": 0, "url": ""}
        try:
            opts = self._line_candidates(token)
            for opt in opts:
                url = self._resolve(opt)
                if url and self._stream_ok(url):
                    return {"header": {"User-Agent": UA}, "parse": 0, "url": url}
            for opt in opts:
                url = self._resolve(opt)
                if url:
                    return {"header": {"User-Agent": UA}, "parse": 0, "url": url}
        except Exception:
            pass
        return {"header": {"User-Agent": UA}, "parse": 0, "url": ""}


# ---------------- 独立运行自检 ----------------
def _self_test():
    sp = Spider()
    sp.init("")
    print("[1] homeContent ...")
    home = sp.homeContent(False)
    print("    分类:", len(home["class"]), "| 首页片:", len(home["list"]))
    if home["list"]:
        print("    首条:", home["list"][0]["vod_name"])
    print("[2] homeVod ...")
    print("    条数:", len(sp.homeVod().get("list", [])))
    print("[3] categoryContent series p1 ...")
    cat = sp.categoryContent("series", "1", False, {})
    print("    条数:", len(cat["list"]), "| total:", cat["total"], "| pagecount:", cat["pagecount"])
    print("[4] searchContent ...")
    key = (cat["list"][0]["vod_name"] if cat["list"] else "庆余年")[:6]
    sr = sp.searchContent(key, True)
    print("    关键词:", key, "| 命中:", len(sr["list"]))
    if not sr["list"] and cat["list"]:
        sr = {"list": [cat["list"][0]]}
    print("[5] detailContent ...")
    vid = sr["list"][0]["vod_id"]
    det = sp.detailContent([vid])
    if not det["list"]:
        print("    详情为空")
        return 1
    d = det["list"][0]
    eps = d["vod_play_url"].split("#")
    print("    剧名:", d["vod_name"], "| 集数:", len(eps))
    print("[6] playerContent ...")
    tok = eps[0].split("$")[-1]
    pl = sp.playerContent("", tok, [])
    print("    keys:", sorted(pl.keys()), "| url:", (pl.get("url") or "")[:100])
    ok = sp._stream_ok(pl.get("url", ""))
    print("    真流校验:", "可播(200)" if ok else "失败")
    try:
        blob = json.dumps(pl, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        print("    严格序列化:", "通过", "| 字节", len(blob))
    except Exception as e:
        print("    严格序列化: 失败", e)
        return 1
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(_self_test())