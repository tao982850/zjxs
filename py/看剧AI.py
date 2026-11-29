# -*- coding: utf-8 -*-
"""
看剧AI / KANJU.AI —— TVBox / FongMi / 影视 5.8.x 系 Python Spider

站点：https://kanju28.com
说明：
  1. 该站是 SPA + 自有接口（/v1/*），所有业务接口都要请求签名，没有苹果CMS采集接口。
  2. 签名口径来自 jar 内已分发的 csp_Kanju28 实现（Java 侧 HmacSHA256），本文件用纯 Python 复刻：
     signature = hex(HMAC_SHA256(key, "METHOD\npath?query\ntimestamp\nnonce"))
     注意四段之间是换行符（前端 JS 用空格会被服务端判 invalid_request_signature）。
  3. 播放链路：catalog id -> /v1/catalog/{id} 取 episodes(token)
             -> /v1/playback/episodes/{token} 取 line_options
             -> 直链直接用；resolve:// 票据走 POST /v1/playback/resolve-line 换真链
             -> 多线路自动换源，取到能 200 的流才返回（真流可播）。
  4. 失效边界：域名 kanju28.com 写死；站点换域或升级签名/客户端版本后，需要同步改 SIGN_KEY / API。

自检：python 看剧AI.py
"""

import hashlib
import hmac
import json
import random
import re
import sys
import time
from urllib.parse import quote, urlencode

try:
    import requests
except ImportError:  # TVBox 内置一般都有 requests，缺失时给出明确提示
    requests = None

API = "https://kanju28.com"
SIGN_KEY = "557d0e4ae929f438da6bd84412374e6086b8af09b3fed54bf22601d5bf8c54a0"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
TIMEOUT = 12
PAGE_LIMIT = 24          # 分类/搜索分页条数，与 jar 的 limit=24 一致

# 分类：站点 content_kind 取值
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


def _now_ms():
    return str(int(time.time() * 1000))


def _nonce():
    """16 字节随机 hex（32 字符），与 jar 的 randomHex(16) 一致"""
    return "%032x" % random.getrandbits(128)


def _sign(method, path, query, timestamp, nonce):
    full = path + (("?" + query) if query else "")
    msg = "%s\n%s\n%s\n%s" % (method.upper(), full, timestamp, nonce)
    return hmac.new(SIGN_KEY.encode("utf-8"), msg.encode("utf-8"), hashlib.sha256).hexdigest()


class Spider(object):
    def __init__(self, t=None):
        self.extend = ""
        self.session = None

    # ---------------- 基础 ----------------
    def init(self, extend=""):
        # 不做联网初始化，避免首页拖慢
        self.extend = extend or ""

    def _sess(self):
        if self.session is None:
            if requests is None:
                raise RuntimeError("缺少 requests 模块")
            s = requests.Session()
            s.headers.update({
                "User-Agent": UA,
                "Accept": "application/json",
                "Referer": API + "/",
            })
            self.session = s
        return self.session

    def api(self, path, params=None, method="GET", body=None):
        """带签名请求；返回 dict，失败返回 {}"""
        params = params or {}
        # 保持插入顺序拼 query（与 jar 的 LinkedHashMap 行为一致）
        query = "&".join("%s=%s" % (quote(str(k), safe=""), quote(str(v), safe=""))
                         for k, v in params.items() if v != "")
        ts, nonce = _now_ms(), _nonce()
        headers = {
            "x-ai-movie-timestamp": ts,
            "x-ai-movie-nonce": nonce,
            "x-ai-movie-signature": _sign(method, path, query, ts, nonce),
        }
        url = API + path + (("?" + query) if query else "")
        try:
            if method.upper() == "POST":
                headers["Content-Type"] = "application/json; charset=utf-8"
                r = self._sess().post(url, headers=headers, data=json.dumps(body or {}, ensure_ascii=False),
                                      timeout=TIMEOUT)
            else:
                r = self._sess().get(url, headers=headers, timeout=TIMEOUT)
            if r.status_code >= 400:
                return {}
            return r.json()
        except Exception:
            return {}

    def _stream_ok(self, url):
        """流地址可用性探测：200 且是 m3u8 / mp4 才算真流"""
        if not url or not url.startswith("http"):
            return False
        try:
            # 注意：该类 CDN 带 Referer 会 403，这里只给 UA
            r = self._sess().get(url, headers={"User-Agent": UA, "Referer": ""},
                                 timeout=TIMEOUT, stream=True)
            if r.status_code != 200:
                return False
            ct = (r.headers.get("Content-Type") or "").lower()
            peek = next(r.iter_content(256), b"") or b""
            r.close()
            if b"EXTM3U" in peek or "mpegurl" in ct:
                return True
            if "video/" in ct or peek[4:8] == b"ftyp":
                return True
            return False
        except Exception:
            return False

    # ---------------- 列表 ----------------
    def _card(self, c):
        cid = c.get("id") or c.get("variant_id") or ""
        title = c.get("title") or c.get("normalized_title") or ""
        return {
            "vod_id": cid,
            "vod_name": title,
            "vod_pic": c.get("poster_url") or c.get("carousel_url") or c.get("backdrop_url") or "",
            "vod_remarks": c.get("remarks") or c.get("episode_progress_text") or "",
            "vod_year": str(c.get("year") or ""),
            "vod_area": c.get("area") or "",
        }

    def homeContent(self, filter=False):
        result = {"class": [{"type_key": k, "type_name": n} for k, n in CATS], "list": []}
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
            pass
        return result

    def homeVideoContent(self):
        return {"list": self.homeContent().get("list", [])}

    def categoryContent(self, tid, pg, filter=False, extend=None):
        page = int(pg or 1)
        kind = tid if tid in KIND_CN else "series"
        # 站点参数名是 kind（用 content_kind 会被服务端忽略，退化成“最新结果”）
        j = self.api("/v1/browse/catalog",
                     {"kind": kind, "page": str(page), "limit": str(PAGE_LIMIT)})
        cards = j.get("cards") or []
        pg_info = j.get("pagination") or {}
        total = int(pg_info.get("total") or 0)
        limit = int(pg_info.get("limit") or PAGE_LIMIT)
        return {
            "page": page,
            "pagecount": (total // limit + 1) if total else 9999,
            "limit": limit,
            "total": total,
            "list": [self._card(c) for c in cards],
        }

    def searchContent(self, key, quick=False):
        j = self.api("/v1/browse/catalog",
                     {"q": (key or "").strip(), "page": "1", "limit": "24"})
        return {"list": [self._card(c) for c in (j.get("cards") or [])]}

    # ---------------- 详情 ----------------
    def _episodes(self, cid):
        """翻页取全部剧集（上限 500）"""
        out, offset = [], 0
        for _ in range(6):
            j = self.api("/v1/catalog/%s/episodes" % cid,
                         {"offset": str(offset), "limit": "100"})
            eps = j.get("episodes") or []
            out.extend(eps)
            more = (j.get("episode_pagination") or {}).get("has_more")
            if not more or not eps or len(out) >= 500:
                break
            offset += len(eps)
        return out

    def detailContent(self, ids):
        vid = ids[0] if isinstance(ids, (list, tuple)) else ids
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
        # 单文件（电影）没有 token 时，用详情 id 作为播放标识
        if not tokens:
            tokens = [vid]
            names = ["正片"]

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

    # ---------------- 播放 ----------------
    def _line_candidates(self, token):
        """拿该集的线路候选，按权重排序；m3u8 直链优先"""
        j = self.api("/v1/playback/episodes/%s" % token)
        opts = j.get("line_options") or []
        opts.sort(key=lambda o: (0 if str(o.get("url", "")).startswith("http") else 1,
                                 -int(o.get("preference_weight") or 0)))
        return opts

    def _resolve(self, opt):
        """把一条线路换算成可直接播放的 http 地址"""
        url = (opt.get("url") or "").strip()
        if url.startswith("http"):
            return url
        if url.startswith("resolve://"):
            ticket = url[len("resolve://"):]
            j = self.api("/v1/playback/resolve-line", {"view": "compact"}, "POST", {"ticket": ticket})
            line = j.get("line") or {}
            u = (line.get("url") or "").strip()
            if u.startswith("http"):
                return u
        # 有些线路用 playback_source_id 作为票据
        sid = opt.get("playback_source_id") or ""
        if sid:
            j = self.api("/v1/playback/resolve-line", {"view": "compact"}, "POST", {"ticket": sid})
            u = ((j.get("line") or {}).get("url") or "").strip()
            if u.startswith("http"):
                return u
        return ""

    def playerContent(self, flag, id, vipFlags=None):
        token = id.split("@")[-1] if id else ""
        if not token:
            return {"parse": 0, "url": "", "header": {"User-Agent": UA}}

        for opt in self._line_candidates(token):
            url = self._resolve(opt)
            if url and self._stream_ok(url):
                return {
                    "parse": 0,
                    "jx": 0,
                    "url": url,
                    "header": {"User-Agent": UA},
                }
        # 全部线路失败时，退回第一条能解析出的地址，交给播放器再试
        for opt in self._line_candidates(token):
            url = self._resolve(opt)
            if url:
                return {"parse": 0, "jx": 0, "url": url, "header": {"User-Agent": UA}}
        return {"parse": 0, "jx": 0, "url": "", "header": {"User-Agent": UA}}


# ---------------- 独立运行自检 ----------------
def _self_test():
    sp = Spider()
    sp.init("")
    print("[1] homeContent ...")
    home = sp.homeContent()
    print("    分类:", len(home["class"]), "| 首页片:", len(home["list"]))
    if home["list"]:
        print("    首条:", home["list"][0]["vod_name"])
    print("[2] categoryContent series p1 ...")
    cat = sp.categoryContent("series", 1, False, {})
    print("    条数:", len(cat["list"]), "| total:", cat["total"], "| pagecount:", cat["pagecount"])
    name = cat["list"][0]["vod_name"] if cat["list"] else ""
    print("    首条:", name)
    print("[3] searchContent ...")
    key = re.sub(r"[（(].*?[)）]", "", name)[:6] or "庆余年"
    sr = sp.searchContent(key)
    print("    关键词:", key, "| 命中:", len(sr["list"]))
    if not sr["list"] and cat["list"]:
        sr = {"list": [cat["list"][0]]}
    print("[4] detailContent ...")
    vid = sr["list"][0]["vod_id"]
    det = sp.detailContent([vid])
    d = det["list"][0]
    eps = d["vod_play_url"].split("#")
    print("    剧名:", d["vod_name"], "| 集数:", len(eps), "| 线路:", d["vod_play_from"])
    print("[5] playerContent ...")
    tok = eps[0].split("$")[-1]
    pl = sp.playerContent("", tok)
    print("    url:", pl.get("url", "")[:110])
    if pl.get("url"):
        ok = sp._stream_ok(pl["url"])
        print("    真流校验:", "可播(200)" if ok else "失败")
        return 0 if ok else 1
    return 1


if __name__ == "__main__":
    sys.exit(_self_test())