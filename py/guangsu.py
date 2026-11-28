# -*- coding: utf-8 -*-
# =============================================================================
# 盘基地（guangsuys.top）Python Spider —— TVBox / FongMi（影视、OK影视）py 插件
# =============================================================================
# 站点形态：网盘资源索引搜索站（不是 maccms）。前端 Vue + axios，后端 PHP(nginx)。
#   首页标题「盘基地 - 网盘搜索」，window.__PAN_TYPE_MAP__ 含
#   quark/aliyun/baidu/uc/xunlei/123/115/tianyi/mobile/magnet/guangya。
#
# 可用数据通道（2026-11-29 实测）：
#   搜索  GET /api/other/web_search?title=<关键词>&is_type=<a,b>&limit=<n>
#         → SSE 流：每行 "data: {json}"，末尾 "data: [DONE]"。
#         条目不返回链接，url 字段是加密 payload；is_type 过滤有效；
#         limit 服务端上限约 100（limit=200 实测只回 98 条）。
#   解密  POST /api/other/save_url  {"url": <quote(加密串)>, "title": ""}
#         → {"code":200,"message":"链接解密成功","data":{"url":"https://pan.quark.cn/s/xxx"}}
#         实测夸克/百度/UC/迅雷均可还原成真实分享链（百度/迅雷带 ?pwd=）。
#   榜单  GET /api/tool/ranking?page=N → 24 条/页，全站共 40 条（page=2 返 16 条，
#         page>=3 空）。字段：title/src(封面)/desc/year/area/score_avg/category/
#         ranking/hot_score，没有资源链接、没有 id。
#   空接口 /api/other/get_latest_sources、/api/other/get_hot_sources 恒返回 count=0。
#
# 【能力边界 —— 这也决定了它「能像玩偶哥哥到什么程度」】
#   本站没有详情页、没有播放页、没有任何 m3u8。所谓"播放"，最多只能拿到
#   网盘分享链接，再由用户去对应网盘 App 转存/打开。纯 py 插件无法把夸克/百度/
#   UC/迅雷的分享链变成可直连播放的视频流——那需要各家网盘 cookie 与私有 API，
#   是 jar 类插件（QuarkPan / UCPan / PanBaidu / XunleiPan）的活。
#   因此：详情/线路/选集这套骨架与玩偶哥哥一致，但点开选集拿到的是网盘链接。
#
# 插件形态（与 py/wogg.py 同款骨架）：
#   分类  只有一个「热门榜」。站点没有分类浏览接口（channel/rank_type/page_size
#         实测均不影响返回，channel=quark 反而返回空），所以不做假分类误导用户。
#   详情  按片名搜索 → 同一片的多网盘资源聚合为多线路：夸克 / 百度 / UC / 迅雷…
#         每条线路内是该网盘下的多条资源（每条一个"选集"）。
#   播放  返回该条资源的真实网盘分享链接（parse=0），由客户端自行处理。
#
# ext 写法（与 wogg.py 一致，三种都收）：
#   1) "https://guangsuys.top"                  单域名
#   2) "a.top|b.top|c.top"                     竖线分隔，按顺序探测第一个可用
#   3) {
#        "site": ["https://guangsuys.top"],     站点（默认 https://guangsuys.top）
#        "parse": 0,                            0/1，网盘链接本来就不能直解，保持 0
#        "limit": 100,                          搜索条数上限（服务端上限约 100）
#        "perType": 5,                          每条线路最多解密几条资源
#        "maxTypes": 6,                         最多展示几条线路（按网盘类型）
#        "fuzzy": 1,                            1=详情页把「同片不同季/后缀」也聚进来
#        "cookie": "",                          站点目前不需要，留空即可
#        "cookieFile": "",                      每行一个 name=value
#        "ua": "",                              留空用内置 UA
#        "timeout": 12
#      }
#
# 配置示例：
#   {"key":"guangsu","name":"盘基地","type":3,"api":"./py/guangsu.py",
#    "searchable":1,"quickSearch":1,"filterable":0,
#    "ext":{"site":["https://guangsuys.top"],"perType":5,"maxTypes":6}}
# =============================================================================

import json
import re
import time
import base64
import urllib.parse
import urllib.request

try:
    from base.spider import Spider as BaseSpider
except Exception:  # 宿主没有 base.spider 时兜底，保证类可加载
    class BaseSpider(object):
        pass

try:
    import requests
    _HAS_REQUESTS = True
except Exception:
    _HAS_REQUESTS = False

try:
    from concurrent.futures import ThreadPoolExecutor
except Exception:
    ThreadPoolExecutor = None

DEFAULT_HOST = "https://guangsuys.top"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

# 网盘类型 → 中文名。顺序即详情页线路排序。
PAN_ORDER = [
    ("quark", "夸克"),
    ("baidu", "百度"),
    ("uc", "UC"),
    ("xunlei", "迅雷"),
    ("aliyun", "阿里"),
    ("123", "123"),
    ("115", "115"),
    ("tianyi", "天翼"),
    ("mobile", "移动"),
    ("guangya", "光鸭"),
    ("magnet", "磁力"),
]
PAN_NAME = dict(PAN_ORDER)
PAN_INDEX = dict((k, i) for i, (k, _) in enumerate(PAN_ORDER))

# 网盘链接特征（用于判断 playerContent 收到的是直链还是加密 payload）
PAN_URL_RE = re.compile(
    r"^(?:https?://(?:pan\.baidu\.com|pan\.quark\.cn|drive\.quark\.cn|drive\.uc\.cn|"
    r"cloud\.189\.cn|www\.123pan\.com|www\.alipan\.com|www\.aliyundrive\.com|"
    r"pan\.xunlei\.com|yun\.139\.com|www\.guangyapan\.com|115\.com|"
    r"[a-z0-9-]+\.feishu\.cn)|magnet:\?)", re.I)

VID_PREFIX = "gs1_"


class Spider(BaseSpider):

    def __init__(self):
        self.host = ""
        self.sites = []
        self.parse_flag = 0
        self.cookie = ""
        self.cookie_host = ""      # Cookie 只发给这一域名，防止随多域名/跳转外泄
        self.ua = UA
        self.timeout = 12
        self.limit = 100           # 搜索条数（服务端上限约 100）
        self.per_type = 5          # 每条线路最多解密几条
        self.max_types = 6         # 最多几条线路
        self.fuzzy = True          # 详情页是否聚合「同片不同季/后缀」
        self.workers = 8           # 解密并发
        self._cache = {}           # title -> (ts, items)
        self._rank_cache = (0, [])  # (ts, rows)
        self._lock = None
        self._dead = set()

    # ---------------------------------------------------------------- 生命周期
    def getName(self):
        return "盘基地"

    def init(self, extend=""):
        try:
            self.host, self.sites = self._parse_extend(extend)
            self.parse_flag = 0
        except Exception:
            self.host, self.sites = "", []
        # 单域名直接用；配了多个域名时才探活，取第一个真能出数据的
        if len(self.sites) > 1:
            self.host = self._probe(self.sites) or self.sites[0]
        elif self.sites:
            self.host = self.sites[0]
        if self.host and self.cookie and not self.cookie_host:
            self.cookie_host = self._host_of(self.host)
        return True

    def isVideoFormat(self, url):
        # 网盘分享链不是视频流，别让宿主把它当直链去嗅探
        return False

    def manualVideoCheck(self):
        return False

    def destroy(self):
        self._cache = {}

    # ---------------------------------------------------------------- 参数解析
    def _parse_extend(self, extend):
        host, sites = "", []
        if extend is None:
            extend = ""
        if isinstance(extend, dict):
            cfg = extend
        elif isinstance(extend, str):
            s = extend.strip()
            if not s:
                cfg = {}
            elif s.startswith("{"):
                try:
                    cfg = json.loads(s)
                except Exception:
                    cfg = {}
            else:
                cfg = {"site": s}
        else:
            cfg = {}

        # 站点
        site = cfg.get("site") or cfg.get("host") or cfg.get("url") or ""
        if isinstance(site, str):
            raw = [x.strip() for x in site.replace("|", ",").split(",")]
        elif isinstance(site, (list, tuple)):
            raw = [str(x).strip() for x in site]
        else:
            raw = []
        for one in raw:
            if not one:
                continue
            one = self._fix_host(one)
            if one and one not in sites:
                sites.append(one)
        if sites:
            host = sites[0]

        # 数字型参数（0 是合法值，不能用 `or` 兜底）
        def _num(key, default, lo=None, hi=None):
            val = cfg.get(key, None)
            if val is None or val == "":
                return default
            try:
                out = int(float(val))
            except Exception:
                return default
            if lo is not None and out < lo:
                out = lo
            if hi is not None and out > hi:
                out = hi
            return out

        self.limit = _num("limit", 100, 1, 100)
        self.per_type = _num("perType", 5, 1, 20)
        self.max_types = _num("maxTypes", 6, 1, len(PAN_ORDER))
        self.workers = _num("workers", 8, 1, 16)
        self.timeout = _num("timeout", 12, 4, 60)
        self.fuzzy = str(_num("fuzzy", 1, 0, 1)) == "1"

        parse_val = cfg.get("parse", 0)
        if parse_val is None:
            parse_val = 0
        try:
            self.parse_flag = int(parse_val)
        except Exception:
            self.parse_flag = 0

        # Cookie：含非 ASCII 直接丢弃（requests 会在 prepare 阶段抛
        # UnicodeEncodeError，被外层 except 吞成空结果，表现为"整页空白"）
        cookie = cfg.get("cookie") or ""
        if isinstance(cookie, str) and cookie.strip():
            ck = cookie.strip()
            try:
                ck.encode("ascii")
                self.cookie = ck
            except Exception:
                self.cookie = ""
        cf = cfg.get("cookieFile") or ""
        if not self.cookie and isinstance(cf, str) and cf.strip():
            self.cookie = self._load_cookie("", cf.strip())

        ua = cfg.get("ua") or ""
        if isinstance(ua, str) and ua.strip():
            try:
                ua.strip().encode("ascii")
                self.ua = ua.strip()
            except Exception:
                self.ua = UA   # 中文 UA 会让 requests 直接抛编码错，回退默认

        if self.cookie and host:
            self.cookie_host = self._host_of(host)
        return host, sites

    def _fix_host(self, s):
        s = str(s or "").strip().rstrip("/")
        if not s:
            return ""
        if not s.startswith("http"):
            s = "https://" + s
        # 只留 scheme://netloc，去掉误填的路径
        p = urllib.parse.urlsplit(s)
        if not p.netloc:
            return ""
        return "%s://%s" % (p.scheme or "https", p.netloc)

    def _load_cookie(self, inline="", path=""):
        out = (inline or "").strip()
        if out:
            return out
        if not path:
            return ""
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                lines = [x.strip() for x in f if x.strip() and not x.strip().startswith("#")]
            return "; ".join(lines)
        except Exception:
            return ""

    @staticmethod
    def _host_of(url):
        if not url:
            return ""
        try:
            p = urllib.parse.urlsplit(url if "//" in url else "//" + url)
            net = p.netloc or ""
        except Exception:
            net = ""
        if not net:
            net = str(url).split("/")[0]
        return net.split("@")[-1].lower()

    # ---------------------------------------------------------------- 网络
    def _http(self, url, referer=None, post=False, data=None, accept=None, timeout=None):
        to = timeout or self.timeout
        headers = {
            "User-Agent": self.ua,
            "Accept": accept or "*/*",
            "Accept-Language": "zh-CN,zh;q=0.9",
        }
        if referer:
            headers["Referer"] = referer
        # Cookie 只在目标域名与配置域名一致时发送
        if self.cookie and self.cookie_host and self._host_of(url) == self.cookie_host:
            headers["Cookie"] = self.cookie

        body = None
        if post:
            if isinstance(data, (dict, list)):
                body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            elif isinstance(data, str):
                body = data.encode("utf-8")
            else:
                body = data
            headers["Content-Type"] = "application/json"

        try:
            if _HAS_REQUESTS:
                if post:
                    r = requests.post(url, data=body, headers=headers, timeout=to)
                else:
                    r = requests.get(url, headers=headers, timeout=to)
                # SSE / JSON 都没有 charset 声明，统一按 utf-8 解，避免猜成 latin-1
                return r.content.decode("utf-8", "replace") if r.content else ""
            req = urllib.request.Request(url, data=body, headers=headers)
            resp = urllib.request.urlopen(req, timeout=to)
            raw = resp.read()
            if not raw:
                return ""
            try:
                cs = resp.headers.get_content_charset()
            except Exception:
                cs = None
            return raw.decode(cs or "utf-8", "replace")
        except Exception:
            return ""

    def _json(self, url, post=None, referer=None, accept=None):
        text = self._http(url, referer=referer or (self.host + "/"),
                          post=(post is not None), data=post, accept=accept)
        if not text:
            return None
        try:
            return json.loads(text)
        except Exception:
            return None

    def _probe(self, sites):
        for one in sites:
            txt = self._http("%s/api/tool/ranking?page=1" % one, referer=one + "/", timeout=6)
            if txt and '"data"' in txt:
                return one
        for one in sites:
            txt = self._http(one + "/", timeout=6)
            if txt and len(txt) > 500:
                return one
        return sites[0] if sites else ""

    def _url(self, path):
        if not path:
            return ""
        if path.startswith("http"):
            return path
        if not self.host:
            return path
        return self.host.rstrip("/") + "/" + path.lstrip("/")

    # ---------------------------------------------------------------- 数据通道
    def _search_once(self, title, is_type=None, limit=None):
        """单次 SSE 搜索。
        返回 None 表示「这次请求没拿到任何响应体」（站点偶发空响应，值得重试）；
        返回 [] 表示「服务端明确给了响应但没有条目」（真无资源，不重试）。
        """
        if not title or not self.host:
            return []
        params = {"title": title, "limit": str(int(limit or self.limit))}
        if is_type:
            params["is_type"] = is_type
        url = "%s/api/other/web_search?%s" % (self.host, urllib.parse.urlencode(params))
        text = self._http(url, referer=self.host + "/", accept="text/event-stream")
        if not text:
            return None
        items = []
        for line in text.splitlines():
            line = line.strip()
            if not line.startswith("data:"):
                continue
            v = line[5:].strip()
            if not v or v == "[DONE]":
                continue
            try:
                obj = json.loads(v)
            except Exception:
                continue          # 首行 "data: 线路：盘搜" 之类，跳过
            if not isinstance(obj, dict):
                continue
            u = obj.get("url") or ""
            if not u:
                continue
            items.append({
                "title": str(obj.get("title") or "").strip(),
                "url": u,
                "is_type": str(obj.get("is_type") or "").strip().lower(),
                "datetime": str(obj.get("datetime") or ""),
            })
        return items

    def _search(self, title, is_type=None, limit=None, retry=2):
        """SSE 搜索 + 空响应重试。
        实测该接口不稳定：同一关键词首请求常返回 0 字节，隔一次才吐出完整 SSE
        （「空枪」第 1 次 1.3s 空、第 2 次 6.9s 返 98 条）。不重试就会出现
        「同一片第一次点空白、再点又有」的随机空白，必须重试。
        """
        for i in range(retry + 1):
            items = self._search_once(title, is_type, limit)
            if items is not None:
                return items
            if i < retry:
                time.sleep(0.35 + 0.3 * i)
        return []

    def _decrypt(self, payload):
        """加密 payload → 真实网盘分享链。前端也是走这个接口（resource-url.js）。"""
        if not payload:
            return ""
        if PAN_URL_RE.match(payload):
            return payload
        body = {"url": urllib.parse.quote(str(payload), safe=""), "title": ""}
        d = self._json(self.host + "/api/other/save_url", post=body, referer=self.host + "/")
        if not d:
            return ""
        if int(d.get("code") or 0) != 200:
            return ""
        data = d.get("data") or {}
        if isinstance(data, dict):
            return str(data.get("url") or "")
        return ""

    def _decrypt_many(self, items):
        """并发解密；失败项直接丢弃（不返回半成品链接）。"""
        todo = [(i, it) for i, it in enumerate(items) if it.get("url")]
        out = {}

        def work(pair):
            idx, it = pair
            real = self._decrypt(it.get("url"))
            return idx, real

        if ThreadPoolExecutor and len(todo) > 1:
            try:
                with ThreadPoolExecutor(max_workers=min(self.workers, len(todo))) as ex:
                    for idx, real in ex.map(work, todo):
                        if real:
                            out[idx] = real
                return out
            except Exception:
                out = {}
        for pair in todo:
            idx, real = work(pair)
            if real:
                out[idx] = real
        return out

    def _ranking(self, pg=1):
        """榜单/最新列表（本站唯一的可浏览列表）；总量 40 条、2 页。"""
        try:
            pg = max(1, int(pg or 1))
        except Exception:
            pg = 1
        if pg == 1:
            ts, rows = self._rank_cache
            if rows and time.time() - ts < 600:
                return rows
        d = self._json("%s/api/tool/ranking?page=%d" % (self.host, pg),
                       referer=self.host + "/")
        if not d:
            return []
        data = d.get("data")
        if isinstance(data, dict):
            data = data.get("data")
        rows = [x for x in (data or []) if isinstance(x, dict) and (x.get("title") or "").strip()]
        if pg == 1 and rows:
            self._rank_cache = (time.time(), rows)
        return rows

    def _rank_lookup(self):
        """片名 → 榜单条目（拿封面/简介用）。只取第 1 页，够用且省一次请求。"""
        idx = {}
        for row in self._ranking(1):
            k = self._norm_title(row.get("title"))
            if k:
                idx.setdefault(k, row)
        return idx

    # ---------------------------------------------------------------- 工具
    @staticmethod
    def _norm_title(s):
        s = str(s or "").lower()
        s = re.sub(r"\s+", "", s)
        s = re.sub(r"[|｜·・:：\-—_~～()（）\[\]【】<>《》,，.。!！?？/\\'\"]", "", s)
        return s

    @staticmethod
    def _join_dt(s):
        """datetime 有时是 0001-01-01T00:00:00Z（站点没填），当空处理。"""
        s = str(s or "")
        if not s or s.startswith("0001-01-01"):
            return ""
        return s[:10]

    def _enc_vid(self, title):
        raw = base64.urlsafe_b64encode(str(title).encode("utf-8")).decode("ascii")
        return VID_PREFIX + raw.rstrip("=")

    def _dec_vid(self, vid):
        v = str(vid or "").strip()
        if v.startswith(VID_PREFIX):
            v = v[len(VID_PREFIX):]
            try:
                pad = "=" * (-len(v) % 4)
                return base64.urlsafe_b64decode(v + pad).decode("utf-8", "replace")
            except Exception:
                return ""
        return v   # 兼容直接传片名

    def _row_of_rank(self, item):
        title = (item.get("title") or "").strip()
        pic = item.get("src") or ""
        remarks = []
        year = str(item.get("year") or "").strip()
        if year and year != "0":
            remarks.append(year)
        score = str(item.get("score_avg") or "").strip()
        if score and score not in ("0", "0.0"):
            remarks.append("评分" + score)
        return {
            "vod_id": self._enc_vid(title),
            "vod_name": title,
            "vod_pic": self._url(pic),
            "vod_remarks": " ".join(remarks),
            "vod_year": year,
            "vod_area": str(item.get("area") or ""),
            "vod_content": re.sub(r"\s+", " ", str(item.get("desc") or "")).strip(),
        }

    def _row_of_search(self, title, items):
        """搜索结果里同一片名的一堆条目 → 一条 vod 行（详情页再解密拿链接）"""
        pans = []
        for it in items:
            t = it.get("is_type") or ""
            if t and t not in pans:
                pans.append(t)
        pans.sort(key=lambda x: PAN_INDEX.get(x, 99))
        cn = [PAN_NAME.get(p, p.upper()) for p in pans]
        return {
            "vod_id": self._enc_vid(title),
            "vod_name": title,
            "vod_pic": "",
            "vod_remarks": "·".join(cn),
            "vod_content": "",
        }

    # ---------------------------------------------------------------- 首页/分类
    def homeContent(self, filter=False):
        classes = [{"type_id": "hot", "type_name": "热门榜"}]
        return {"class": classes, "filters": {}}

    def homeVideoContent(self):
        try:
            rows = self._ranking(1)
        except Exception:
            rows = []
        return {"list": [self._row_of_rank(x) for x in rows]}

    def categoryContent(self, tid, pg, filter, extend=None):
        try:
            pg = max(1, int(str(pg)))
        except Exception:
            pg = 1
        rows = self._ranking(pg)
        lst = [self._row_of_rank(x) for x in rows]
        # 榜单 24 条/页，最后一页不足 24 条即到头；翻过头的空页回退一页，别让客户端停在空页
        if not rows and pg > 1:
            pagecount = pg - 1
        else:
            pagecount = pg + 1 if len(rows) >= 24 else pg
        return {"list": lst, "page": pg, "pagecount": pagecount,
                "limit": 24, "total": 40}

    # ---------------------------------------------------------------- 搜索
    def searchContent(self, key, quick=False, pg="1"):
        key = str(key or "").strip()
        if not key:
            return {"list": [], "page": 1, "pagecount": 1, "limit": 0, "total": 0}
        # 搜索接口是 SSE，条数越多越慢；quick（边输边搜）时少取一些
        items = self._search(key, None, 40 if quick else self.limit)
        if not items:
            return {"list": [], "page": 1, "pagecount": 1, "limit": 0, "total": 0}

        # 按片名聚合：一条搜索结果 = 一片
        groups = []
        index = {}
        for it in items:
            t = it.get("title") or ""
            if not t:
                continue
            if t in index:
                index[t].append(it)
            else:
                index[t] = [it]
                groups.append(t)

        # 同名（去空格/标点后）合并
        merged, merged_index = [], {}
        for t in groups:
            k = self._norm_title(t)
            if k in merged_index:
                merged_index[k].extend(index[t])
            else:
                merged_index[k] = list(index[t])
                merged.append(k)

        rank = self._rank_lookup()
        lst = []
        for k in merged:
            its = merged_index[k]
            title = its[0]["title"]
            row = self._row_of_search(title, its)
            # 顺手入缓存：点进详情时不用再搜一遍（详情页最费时间的就是这次搜索）
            self._put_cache(title, its)
            rk = rank.get(k) or self._rank_match(title)
            if rk:
                row["vod_pic"] = self._url(rk.get("src") or "")
                row["vod_content"] = re.sub(r"\s+", " ", str(rk.get("desc") or "")).strip()
                y = str(rk.get("year") or "").strip()
                if y and y != "0":
                    row["vod_year"] = y
                row["vod_area"] = str(rk.get("area") or "")
            lst.append(row)
        return {"list": lst, "page": 1, "pagecount": 1, "limit": len(lst), "total": len(lst)}

    # ---------------------------------------------------------------- 详情
    def detailContent(self, ids):
        vid = ids[0] if isinstance(ids, (list, tuple)) else ids
        title = self._dec_vid(vid).strip()
        if not title:
            return {"list": []}

        items = self._cached_search(title)
        if not items:
            return self._empty_detail(title)

        picked = self._pick_items(title, items)
        if not picked:
            picked = items

        # 按网盘类型分组
        buckets = {}
        for it in picked:
            t = it.get("is_type") or ""
            if not t:
                continue
            buckets.setdefault(t, []).append(it)
        types = [t for t in sorted(buckets.keys(), key=lambda x: PAN_INDEX.get(x, 99))
                 if buckets[t]]
        types = types[:self.max_types]
        if not types:
            return self._empty_detail(title)

        # 每类型只解密前 per_type 条
        flat = []
        for t in types:
            rows = buckets[t][:self.per_type]
            for it in rows:
                flat.append(it)
        real = self._decrypt_many(flat)

        play_from, play_url = [], []
        pos = 0
        for t in types:
            rows = buckets[t][:self.per_type]
            eps = []
            for _ in rows:
                link = real.get(pos)
                pos += 1
                if not link:
                    continue
                cn = PAN_NAME.get(t, t.upper())
                eps.append((cn, link))
            if not eps:
                continue
            cn = PAN_NAME.get(t, t.upper())
            name = cn if len(eps) == 1 else "%s(%d)" % (cn, len(eps))
            if len(eps) == 1:
                seg = "%s$%s" % (cn, eps[0][1])
            else:
                seg = "#".join("%s%d$%s" % (cn, i + 1, u) for i, (_, u) in enumerate(eps))
            play_from.append(name)
            play_url.append(seg)

        if not play_from:
            return self._empty_detail(title)

        rk = self._rank_match(title)
        desc = re.sub(r"\s+", " ", str(rk.get("desc") or "")).strip()
        info = ["片名：%s" % title]
        if rk.get("year"):
            info.append("年份：%s" % rk.get("year"))
        if rk.get("area"):
            info.append("地区：%s" % rk.get("area"))
        if rk.get("category"):
            info.append("类型：%s" % rk.get("category"))
        if rk.get("score_avg"):
            info.append("评分：%s" % rk.get("score_avg"))
        if desc:
            info.append("")
            info.append(desc)
        info.append("")
        info.append("说明：本页展示的是网盘分享链接，需在对应网盘 App 中转存后播放。")

        row = {
            "vod_id": vid if isinstance(vid, str) else str(vid),
            "vod_name": title,
            "vod_pic": self._url(rk.get("src") or ""),
            "vod_year": str(rk.get("year") or ""),
            "vod_area": str(rk.get("area") or ""),
            "vod_remarks": "%d个网盘" % len(play_from),
            "vod_content": "\n".join(info),
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
        }
        return {"list": [row]}

    def _empty_detail(self, title):
        """站点没索引到这部片的网盘资源时，给一条只有元信息的详情。
        比返回空 list 友好：客户端不会白屏/退回列表，用户能看到简介与「暂无资源」。
        """
        rk = self._rank_match(title)
        desc = re.sub(r"\s+", " ", str(rk.get("desc") or "")).strip()
        info = ["片名：%s" % title]
        if rk.get("year"):
            info.append("年份：%s" % rk.get("year"))
        if rk.get("area"):
            info.append("地区：%s" % rk.get("area"))
        if rk.get("category"):
            info.append("类型：%s" % rk.get("category"))
        if rk.get("score_avg"):
            info.append("评分：%s" % rk.get("score_avg"))
        if desc:
            info.extend(["", desc])
        info.extend(["", "站内暂未检索到该片的网盘资源。"])
        return {"list": [{
            "vod_id": self._enc_vid(title),
            "vod_name": title,
            "vod_pic": self._url(rk.get("src") or ""),
            "vod_year": str(rk.get("year") or ""),
            "vod_area": str(rk.get("area") or ""),
            "vod_remarks": "暂无资源",
            "vod_content": "\n".join(info),
            "vod_play_from": "",
            "vod_play_url": "",
        }]}

    def _put_cache(self, title, items):
        if not title or not items:
            return
        if len(self._cache) > 400:          # 粗粒度上限，防长跑进程无限涨
            self._cache.clear()
        self._cache[title] = (time.time(), items)

    def _cached_search(self, title):
        ts, items = self._cache.get(title, (0, []))
        if items and time.time() - ts < 300:
            return items
        items = self._search(title)
        self._put_cache(title, items)
        return items

    def _rank_match(self, title):
        """片名 → 榜单条目。先精确，再退到「互相包含」，用来补封面与简介。"""
        k = self._norm_title(title)
        if not k:
            return {}
        idx = self._rank_lookup()
        hit = idx.get(k)
        if hit:
            return hit
        best = {}
        for key, row in idx.items():
            if key and (k in key or key in k):
                # 取长度最接近的那个，避免「凡人修仙传」命中「凡人修仙传 年番4」之外的杂项
                if not best or abs(len(key) - len(k)) < abs(len(self._norm_title(best.get("title"))) - len(k)):
                    best = row
        return best

    def _pick_items(self, title, items):
        """精确同名排在前，再补上「同片不同季/后缀」（如 凡人修仙传 / 凡人修仙传 年番4）。
        注意：不能因为精确条数够了就不补——实测「凡人修仙传」精确同名只有 7 条
        （夸克仅 1 条），不补的话详情页每条线路只有 1 个资源，等于白瞎了后面几十条。
        """
        k = self._norm_title(title)
        exact = [x for x in items if self._norm_title(x.get("title")) == k]
        out = list(exact)
        if not self.fuzzy:
            return out
        seen = set((x.get("url") or "") for x in exact)
        for x in items:
            kk = self._norm_title(x.get("title"))
            if not kk or kk == k:
                continue
            if k and (k in kk or kk in k):
                u = x.get("url") or ""
                if u and u not in seen:
                    seen.add(u)
                    out.append(x)
        return out

    # ---------------------------------------------------------------- 播放
    def playerContent(self, flag, id, vipFlags=None):
        url = str(id or "").strip()
        if not url:
            return {"parse": 0, "url": "", "header": ""}
        if PAN_URL_RE.match(url) or url.startswith("http") or url.startswith("magnet:"):
            return {"parse": 0, "url": url, "header": ""}
        real = self._decrypt(url)
        if real:
            return {"parse": 0, "url": real, "header": ""}
        return {"parse": 0, "url": "", "header": ""}