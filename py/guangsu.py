# -*- coding: utf-8 -*-
# =============================================================================
# 盘基地（guangsuys.top）Python Spider —— 按「勾勾4K」思路重构  —— TVBox / FongMi py 插件
# =============================================================================
# 【思路来源：不是猜的，是反编译 jar 里的 csp_JjSou 得来的】
#   勾勾4K 的实现在 com.github.catvod.spider.JjSou（继承 Pan）+ 工具类 JjSou4K。
#   它的主干不是「影视站详情页那套」，而是「网盘搜索 + 文件列表视图」：
#
#   1) searchContent：一次搜索 → 结果列表按 *盘种* 分组
#        grouped()：每个盘一个「文件夹」条目，名字形如「夸克网盘 (25个)」，
#                   vod_tag="folder"、style.type="list"，并把该组存进 GROUP[tid]
#        flat()   ：不分组，直接把每条资源平铺出来
#        两条视图按 panView（"文件夹列表视图"）切换，结果进 CACHE（上限 24 组/240 条目）
#   2) categoryContent(tid)：直接读 GROUP[tid] 把文件夹展开；若 GROUP 没了，
#        就用上次搜索词 LAST 重新 search+grouped 再生一遍（这就是它的兜底逻辑）
#   3) 条目形态 Item.toVod()：vod_id = 网盘链接本体，vod_name = 标题，
#        vod_remarks = 「盘名 · 大小 · 日期(yyyy-MM-dd)」，vod_pic = 盘种图标
#   4) detailContent：Pan.detailContent 把一条网盘链接生成播放组，
#        JjSou4K.fresh() 先保鲜、detailFix() 修字段；vod_name 若与搜索词不一致，
#        把搜索词写回 vod_name、原文件名塞进 vod_remarks
#   5) playerContent：Pan.playerContent 按盘种（夸克/UC/阿里/百度/迅雷/天翼/123/光鸭/移动）
#        分派到各家解析器拿直链，PanHeaderFix.fix() 补 header
#   6) JjSou4K 的增强：多 channel 并发抓取 + deadline（MAIN/TOTAL/REFRESH）、
#        内存 + 磁盘双缓存（CACHE_TTL/DISK_TTL）、后台异步刷新 refreshAsync、
#        转存保鲜（XFER_API transfer.save + XFER_TTL/XFER_COOLDOWN）、
#        4K 优先排序（sort4KFirstByDisk/has4K）、按 pan URL 去重（dedupeSortPans）、
#        清晰度标签归一（labelOf：DV/杜比→4K杜比、HDR→4K HDR、SDR/SD→4K SDR）、
#        集数解析（epNum/EP_NUM_PAT）、版本拆分（splitVersions）
#
# 【搬到 guangsu 上，哪些照搬、哪些搬不了】
#   照搬（本站真有对应物）：
#     · 一次搜索 + 按盘种分文件夹 + 文件夹二级展开 + 分组失效用上次关键词重搜
#     · 条目 vod_id 直指资源、remarks = 盘名 · 清晰度 · 集数 · 日期
#     · 清晰度标签归一、集数解析、盘种内 4K 优先排序、按 payload 去重
#     · 内存缓存 + 可选磁盘缓存 + 可选后台预热 + 搜索超时/空响应重试
#   换成 guangsu 的（jjsou 那些接口不能用）：
#     · jjsou 搜索 https://jjsou.pages.dev/api/search → 本站 /api/other/web_search（SSE）
#     · jjsou 转存保鲜 transfer.save          → 本站 /api/other/save_url（解密出真链）
#     · 盘种图标（51shazhu 图床）                → 本站没有，默认留空，可用 ext.icons 自备
#   搬不了（这是 jar 才有的能力，必须说清）：
#     · Pan.playerContent 那套「网盘 → 直链」解析（夸克/UC/阿里/百度/迅雷/天翼/123/光鸭/移动）
#       依赖各家私有 API 与本地 cookie（quark_cookie.txt 等）。纯 py 插件拿不到，
#       所以本插件的「播放」是把网盘分享链交给客户端，由用户去对应网盘 App 转存打开。
#     · 也就是说：层级、标签、排序、缓存这套「勾勾4K 的皮」能一模一样，
#       「点开就直连播放」这个内核搬不过来。
#
# 【本站可用通道（实测）】
#   搜索  GET /api/other/web_search?title=&is_type=&limit=   → SSE，上限约 100 条
#   解密  POST /api/other/save_url {"url": <quote(加密串)>, "title": ""} → 真实分享链
#   榜单  GET /api/tool/ranking?page=N  → 24 条/页，全站 40 条（分类页唯一可浏览源）
#
# 【vid 约定】
#   gsf_xxx  文件夹（分组后某盘种一整组，交给 categoryContent 展开）
#   gsr_xxx  单条资源（内含 title / 盘种 / 加密 payload，详情与播放都靠它）
#   gsp_xxx  片名（榜单条目或搜索平铺后的按片聚合，detailContent 聚合出多盘线路）
#
# ext（dict 最全；也接受 "https://guangsuys.top" 或 "a.top|b.top" 简写）：
#   {"site": ["https://guangsuys.top"],
#    "view": "group",        group=文件夹视图（勾勾4K 默认）/ flat=平铺
#    "limit": 100,           搜索条数（服务端上限约 100）
#    "perType": 5,           聚合详情里每条盘线路解密几条
#    "maxTypes": 6,          聚合详情最多几条线路
#    "fuzzy": 1,             聚合时把「同片不同季/后缀」也纳入
#    "cacheTTL": 600,        内存缓存秒数
#    "diskCache": 0,         1=把搜索结果落盘到插件同目录（默认关）
#    "prewarm": 0,           1=搜索后后台刷新一次缓存（默认关）
#    "icons": {"quark": "https://…/quark.jpg"},   可选，给文件夹配图标
#    "cookie": "", "cookieFile": "", "ua": "", "timeout": 12, "parse": 0}
#
# 配置：
#   {"key":"guangsu4k","name":"盘基地·4K","type":3,"api":"./py/guangsu4k.py",
#    "searchable":1,"quickSearch":1,"filterable":0,
#    "ext":{"site":["https://guangsuys.top"],"view":"group"}}
# =============================================================================

import json
import re
import time
import base64
import os
import threading
import urllib.parse
import urllib.request

try:
    from base.spider import Spider as BaseSpider
except Exception:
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

# 盘种顺序即文件夹顺序、也即聚合详情里的线路顺序（对应 JjSou4K.CHANNELS）
PAN_ORDER = [
    ("quark", "夸克网盘"),
    ("baidu", "百度网盘"),
    ("uc", "UC网盘"),
    ("xunlei", "迅雷网盘"),
    ("aliyun", "阿里云盘"),
    ("guangya", "光鸭云盘"),
    ("123", "123网盘"),
    ("tianyi", "天翼云盘"),
    ("mobile", "移动云盘"),
    ("115", "115网盘"),
    ("magnet", "磁力"),
]
PAN_NAME = dict(PAN_ORDER)
PAN_INDEX = dict((k, i) for i, (k, _) in enumerate(PAN_ORDER))

PAN_URL_RE = re.compile(
    r"^(?:https?://(?:pan\.baidu\.com|pan\.quark\.cn|drive\.quark\.cn|drive\.uc\.cn|"
    r"cloud\.189\.cn|www\.123pan\.com|www\.alipan\.com|www\.aliyundrive\.com|"
    r"pan\.xunlei\.com|yun\.139\.com|www\.guangyapan\.com|115\.com|"
    r"[a-z0-9-]+\.feishu\.cn)|magnet:\?)", re.I)

VID_FOLDER = "gsf_"
VID_RES = "gsr_"
VID_PIC = "gsp_"

# 清晰度关键词 → 标签（对应 JjSou4K.labelOf，但按语义归，不把 HD 硬标成 4K）
LABEL_RULES = [
    (("杜比视界", "DOLBYVISION", "DOLBY VISION", "DV"), "杜比"),
    (("HDR10+", "HDR10", "HDR"), "HDR"),
    (("REMUX", "原盘", "BLURAY"), "原盘"),
    (("4K", "2160P", "2160"), "4K"),
    (("1080P", "1080"), "1080P"),
    (("720P",), "720P"),
]
LABEL_RANK = {"杜比": 5, "HDR": 4, "原盘": 3, "4K": 2, "1080P": 1, "720P": 0}

# 片名清洗：去掉清晰度/编码/音轨/集数等噪音，留下片名主体
_NOISE_RE = re.compile(
    r"(4K|2160P?|1080P?|720P?|HDR10\+?|HDR|SDR|DV|杜比视界|杜比|DOLBY\s?VISION|"
    r"REMUX|BLU-?RAY|WEB-?DL|WEBRIP|HDRIP|HEVC|H\.?264|H\.?265|AVC|10BIT|8BIT|"
    r"60FPS|50FPS|30FPS|高码率|高帧率|全音轨|国粤双语|国语|粤语|中字|简中|繁中|"
    r"内封|内嵌|外挂|无水印|未删减|导演剪辑|DVDRIP|蓝光|原盘)", re.I)
_EP_RE = re.compile(
    r"(?:全|共|更至|更新至|更到)\s*([0-9]{1,4})\s*集|"
    r"第\s*([0-9]{1,4})\s*集|"
    r"[Ee][Pp]?\s?([0-9]{1,4})\s*(?:集|话|期)")
_BRACKET_RE = re.compile(r"[\[【(（][^\]】)）]{0,40}[\]】)）]")


class Spider(BaseSpider):

    def __init__(self):
        self.host = ""
        self.sites = []
        self.parse_flag = 0
        self.cookie = ""
        self.cookie_host = ""
        self.ua = UA
        self.timeout = 12
        self.limit = 100
        self.per_type = 5
        self.max_types = 6
        self.fuzzy = True
        self.view = "group"        # group=文件夹视图（勾勾4K 默认）/ flat=平铺
        self.cache_ttl = 600
        self.disk_cache = False
        self.prewarm = False
        self.icons = {}
        self.bd_cookie = ""
        self.bd_cookie_file = ""
        self.bd_dir = "/小白点播"
        self.bd_transfer = True
        self.baidu = None
        self.check_agg = False      # 聚合详情是否批量验链（默认关：19 条串行要 13s）
        self.bd_expand = True       # 聚合详情里是否把百度资源展开成文件选集（DT盘 形态）
        self.bd_max = 3             # 聚合详情里最多展开几条百度资源（每条一次转存，多了很慢）
        self._link_states = {}      # link -> (state, reason, ts)
        self._dead_links = set()    # 已判失效：播放时直接拦掉，避免 Container Unsupported
        self.workers = 8
        self._cache = {}           # "g:词"/"f:词"/"items:词" -> (ts, data)
        self._groups = {}          # folder_tid -> [item]
        self._last = ""            # 上次搜索词（对应 JjSou.LAST）
        self._rank_cache = (0, [])

    # ---------------------------------------------------------------- 生命周期
    def getName(self):
        return "盘基地"

    def init(self, extend=""):
        try:
            self.host, self.sites = self._parse_extend(extend)
            self.parse_flag = 0
        except Exception:
            self.host, self.sites = "", []
        if len(self.sites) > 1:
            self.host = self._probe(self.sites) or self.sites[0]
        elif self.sites:
            self.host = self.sites[0]
        if self.host and self.cookie and not self.cookie_host:
            self.cookie_host = self._host_of(self.host)
        try:
            self.baidu = BaiduPan(self.ua, self.timeout, self.bd_cookie,
                                  self.bd_cookie_file, self.bd_dir)
        except Exception:
            self.baidu = None
        return True

    def isVideoFormat(self, url):
        return False

    def manualVideoCheck(self):
        return False

    def destroy(self):
        self._cache = {}
        self._groups = {}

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

        site = cfg.get("site") or cfg.get("host") or cfg.get("url") or ""
        if isinstance(site, str):
            raw = [x.strip() for x in site.replace("|", ",").split(",")]
        elif isinstance(site, (list, tuple)):
            raw = [str(x).strip() for x in site]
        else:
            raw = []
        for one in raw:
            one = self._fix_host(one)
            if one and one not in sites:
                sites.append(one)
        if sites:
            host = sites[0]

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
        self.cache_ttl = _num("cacheTTL", 600, 0, 86400)
        self.fuzzy = str(_num("fuzzy", 1, 0, 1)) == "1"
        self.disk_cache = str(_num("diskCache", 0, 0, 1)) == "1"
        self.check_agg = str(_num("checkAgg", 0, 0, 1)) == "1"
        self.bd_expand = str(_num("baiduExpand", 1, 0, 1)) == "1"
        self.bd_max = _num("baiduMax", 3, 1, 10)
        self.prewarm = str(_num("prewarm", 0, 0, 1)) == "1"

        v = str(cfg.get("view") or "").strip().lower()
        self.view = "flat" if v in ("flat", "list", "平铺") else "group"

        self.bd_cookie = str(cfg.get("baiduCookie") or "").strip()
        self.bd_cookie_file = str(cfg.get("baiduCookieFile") or "").strip()
        self.bd_dir = str(cfg.get("baiduDir") or "/小白点播").strip() or "/小白点播"
        self.bd_transfer = str(_num("baiduTransfer", 1, 0, 1)) == "1"

        icons = cfg.get("icons")
        if isinstance(icons, dict):
            self.icons = dict((str(k), str(v)) for k, v in icons.items() if v)

        parse_val = cfg.get("parse", 0)
        if parse_val is None:
            parse_val = 0
        try:
            self.parse_flag = int(parse_val)
        except Exception:
            self.parse_flag = 0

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
                self.ua = UA

        if self.cookie and host:
            self.cookie_host = self._host_of(host)
        return host, sites

    def _fix_host(self, s):
        s = str(s or "").strip().rstrip("/")
        if not s:
            return ""
        if not s.startswith("http"):
            s = "https://" + s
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
        headers = {"User-Agent": self.ua, "Accept": accept or "*/*",
                   "Accept-Language": "zh-CN,zh;q=0.9"}
        if referer:
            headers["Referer"] = referer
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
        """单次 SSE 搜索。None=本次没拿到响应体（该重试）；[]=服务端明确无结果（不重试）"""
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
                continue
            if not isinstance(obj, dict) or not obj.get("url"):
                continue
            items.append({
                "title": str(obj.get("title") or "").strip(),
                "url": str(obj.get("url")),
                "is_type": str(obj.get("is_type") or "").strip().lower(),
                "datetime": str(obj.get("datetime") or ""),
            })
        return items

    def _search(self, title, is_type=None, limit=None, retry=2):
        """搜索 + 空响应重试（本站实测首请求常 0 字节，隔一次才吐完整 SSE）"""
        for i in range(retry + 1):
            items = self._search_once(title, is_type, limit)
            if items is not None:
                return items
            if i < retry:
                time.sleep(0.35 + 0.3 * i)
        return []

    def _decrypt(self, payload):
        if not payload:
            return ""
        if PAN_URL_RE.match(payload):
            return payload
        body = {"url": urllib.parse.quote(str(payload), safe=""), "title": ""}
        d = self._json(self.host + "/api/other/save_url", post=body, referer=self.host + "/")
        if not d or int(d.get("code") or 0) != 200:
            return ""
        data = d.get("data") or {}
        return str(data.get("url") or "") if isinstance(data, dict) else ""

    def _decrypt_many(self, items):
        todo = [(i, it) for i, it in enumerate(items) if it.get("url")]
        out = {}

        def work(pair):
            idx, it = pair
            return idx, self._decrypt(it.get("url"))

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
        try:
            pg = max(1, int(pg or 1))
        except Exception:
            pg = 1
        if pg == 1:
            ts, rows = self._rank_cache
            if rows and time.time() - ts < 600:
                return rows
        d = self._json("%s/api/tool/ranking?page=%d" % (self.host, pg), referer=self.host + "/")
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
        idx = {}
        for row in self._ranking(1):
            k = self._norm(row.get("title"))
            if k:
                idx.setdefault(k, row)
        return idx

    def _rank_match(self, title):
        k = self._norm(title)
        if not k:
            return {}
        idx = self._rank_lookup()
        hit = idx.get(k)
        if hit:
            return hit
        best = {}
        for key, row in idx.items():
            if key and (k in key or key in k):
                if not best or abs(len(key) - len(k)) < abs(len(self._norm(best.get("title"))) - len(k)):
                    best = row
        return best

    # ---------------------------------------------------------------- 标签/清洗
    @staticmethod
    def _norm(s):
        s = str(s or "").lower()
        s = re.sub(r"\s+", "", s)
        s = re.sub(r"[|｜·・:：\-—_~～()（）\[\]【】<>《》,，.。!！?？/\\'\"]", "", s)
        return s

    def _label(self, title):
        """清晰度标签归一（对应 JjSou4K.labelOf）"""
        t = str(title or "")
        u = t.upper()
        for keys, lab in LABEL_RULES:
            for k in keys:
                if k.isupper() or k in ("杜比视界", "杜比", "原盘", "蓝光"):
                    if k in u or k in t:
                        return lab
                elif k in u:
                    return lab
        return ""

    def _ep(self, title):
        """集数解析（对应 JjSou4K.epNum）"""
        t = str(title or "")
        m = _EP_RE.search(t)
        if not m:
            return ""
        seg = t[max(0, m.start() - 1):m.start() + 1]
        try:
            n = int(m.group(1) or m.group(2) or m.group(3) or 0)
        except Exception:
            n = 0
        if not (1 <= n <= 2000):
            return ""
        if "全" in seg or "共" in seg:
            return "全%d集" % n
        if "更" in seg:
            return "更%d集" % n
        return "%d集" % n

    VARIANT_WORDS = ("原画", "原盘", "REMUX", "无限", "高码率", "蓝光", "4K", "HDR",
                     "杜比", "年番", "剧场版", "合集", "完结", "更新中")

    def _variant(self, title):
        """线路名里的版本特征：取标题里第一个可区分的词，再退化到片名主体前 10 字"""
        t = str(title or "")
        for kw in self.VARIANT_WORDS:
            if kw in t:
                return kw
        short = self._short(t)
        return short[:10] if short else ""

    def _short(self, title):
        """片名主体（去掉清晰度/编码/音轨/集数噪音），用于同片判定"""
        t = str(title or "")
        t = _BRACKET_RE.sub(" ", t)
        t = _NOISE_RE.sub(" ", t)
        t = _EP_RE.sub(" ", t)
        t = re.sub(r"[_\-.·|]+", " ", t)
        t = re.sub(r"\s{2,}", " ", t).strip(" -—·|")
        return t or str(title or "").strip()

    @staticmethod
    def _date(s):
        s = str(s or "")
        if not s or s.startswith("0001-01-01"):
            return ""
        return s[:10]

    def _disk(self, is_type):
        return PAN_NAME.get(is_type, (is_type or "").upper() or "网盘")

    def _remarks(self, it, with_label=True):
        """对应 JjSou$Item.remarks()：盘名 · 大小 · 日期，这里没有大小，用清晰度/集数补"""
        parts = [self._disk(it.get("is_type"))]
        if with_label:
            lab = self._label(it.get("title"))
            if lab:
                parts.append(lab)
            ep = self._ep(it.get("title"))
            if ep:
                parts.append(ep)
        d = self._date(it.get("datetime"))
        if d:
            parts.append(d)
        return " · ".join([p for p in parts if p])

    def _sort_key(self, it):
        """盘种顺序 → 清晰度优先级 → 日期倒序（对应 sort4KFirstByDisk）"""
        lab = self._label(it.get("title"))
        d = self._date(it.get("datetime"))
        return (PAN_INDEX.get(it.get("is_type"), 99),
                -LABEL_RANK.get(lab, -1),
                "" if not d else d)

    def _sort(self, items):
        good = [x for x in items if x.get("is_type") and x.get("url")]
        good.sort(key=self._sort_key)
        passed = set(id(x) for x in good)
        tail = sorted([x for x in items if id(x) not in passed],
                      key=lambda x: -LABEL_RANK.get(self._label(x.get("title")), 0))
        return good + tail

    def _dedupe(self, items):
        seen = set()
        out = []
        for it in items:
            k = (it.get("is_type"), it.get("url"))
            if k in seen:
                continue
            seen.add(k)
            out.append(it)
        return out

    # ---------------------------------------------------------------- vid 编解码
    @staticmethod
    def _b64(s):
        return base64.urlsafe_b64encode(str(s).encode("utf-8")).decode("ascii").rstrip("=")

    @staticmethod
    def _unb64(s):
        try:
            pad = "=" * (-len(s) % 4)
            return base64.urlsafe_b64decode(s + pad).decode("utf-8", "replace")
        except Exception:
            return ""

    def _vid_folder(self, is_type):
        return VID_FOLDER + self._b64(is_type)

    def _vid_pic(self, title):
        return VID_PIC + self._b64(title)

    def _vid_res(self, it):
        blob = json.dumps({"t": it.get("title") or "", "y": it.get("is_type") or "",
                           "u": it.get("url") or "", "d": it.get("datetime") or ""},
                          ensure_ascii=False)
        return VID_RES + self._b64(blob)

    def _parse_vid(self, vid):
        """返回 (kind, payload)；kind ∈ folder/res/pic/raw"""
        v = str(vid or "").strip()
        if v.startswith(VID_FOLDER):
            return "folder", self._unb64(v[len(VID_FOLDER):])
        if v.startswith(VID_RES):
            try:
                obj = json.loads(self._unb64(v[len(VID_RES):]))
                if isinstance(obj, dict):
                    return "res", obj
            except Exception:
                pass
            return "raw", ""
        if v.startswith(VID_PIC):
            return "pic", self._unb64(v[len(VID_PIC):])
        if PAN_URL_RE.match(v):
            return "raw", v
        return "pic", v     # 兼容直接传片名

    # ---------------------------------------------------------------- 分组（对应 grouped/flat）
    def _row_folder(self, is_type, items, n):
        name = "%s (%d个)" % (self._disk(is_type), n)
        lab = ""
        for it in items:
            lab = self._label(it.get("title"))
            if lab:
                break
        row = {
            "vod_id": self._vid_folder(is_type),
            "vod_name": name,
            "vod_tag": "folder",            # 客户端据此调 categoryContent 展开
            "vod_remarks": " · ".join([x for x in [lab, self._date(items[0].get("datetime"))] if x]),
            "style": {"type": "list"},
        }
        pic = self.icons.get(is_type) or self.icons.get("default")
        if pic:
            row["vod_pic"] = pic
        return row

    def _grouped(self, items):
        """按盘种分组出「文件夹」列表，并把每组存进 _groups（对应 JjSou.grouped）"""
        if len(self._groups) > 240:
            self._groups.clear()
        buckets = {}
        order = []
        for it in items:
            t = it.get("is_type") or ""
            if not t:
                continue
            if t not in buckets:
                buckets[t] = []
                order.append(t)
            buckets[t].append(it)
        order.sort(key=lambda x: PAN_INDEX.get(x, 99))
        rows = []
        for t in order:
            grp = self._sort(buckets[t])
            if not grp:
                continue
            self._groups[self._vid_folder(t)] = grp
            rows.append(self._row_folder(t, grp, len(grp)))
        return {"list": rows, "page": 1, "pagecount": 1,
                "limit": len(rows), "total": len(rows)}

    def _flat(self, items):
        """平铺视图：每条资源一行（对应 JjSou.flat），vod_id 直指资源"""
        rows = []
        for it in self._sort(items):
            rows.append({
                "vod_id": self._vid_res(it),
                "vod_name": it.get("title") or "",
                "vod_remarks": self._remarks(it),
                "vod_pic": self.icons.get(it.get("is_type"), ""),
            })
        return {"list": rows, "page": 1, "pagecount": 1,
                "limit": len(rows), "total": len(rows)}

    # ---------------------------------------------------------------- 缓存
    def _cache_get(self, key):
        ts, data = self._cache.get(key, (0, None))
        if data and time.time() - ts < self.cache_ttl:
            return data
        return None

    def _cache_put(self, key, data):
        if len(self._cache) > 24:
            self._cache.clear()
        self._cache[key] = (time.time(), data)
        if self.disk_cache:
            self._cache_disk(key, data)

    def _cache_file(self):
        try:
            return os.path.join(os.path.dirname(os.path.abspath(__file__)), ".guangsu4k_cache.json")
        except Exception:
            return ""

    def _cache_disk(self, key, data):
        fp = self._cache_file()
        if not fp:
            return
        try:
            cur = {}
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    cur = json.load(f) or {}
            except Exception:
                cur = {}
            cur[key] = {"ts": time.time(), "data": data}
            if len(cur) > 40:
                cur = dict(sorted(cur.items(), key=lambda kv: kv[1].get("ts", 0), reverse=True)[:40])
            with open(fp, "w", encoding="utf-8") as f:
                json.dump(cur, f, ensure_ascii=False)
        except Exception:
            pass

    def _cache_disk_get(self, key):
        fp = self._cache_file()
        if not fp:
            return None
        try:
            with open(fp, "r", encoding="utf-8") as f:
                cur = json.load(f) or {}
            one = cur.get(key) or {}
            if one and time.time() - one.get("ts", 0) < self.cache_ttl:
                return one.get("data")
        except Exception:
            pass
        return None

    # ---------------------------------------------------------------- 首页/分类
    def homeContent(self, filter=False):
        return {"class": [{"type_id": "hot", "type_name": "热门榜"}], "filters": {}}

    def homeVideoContent(self):
        try:
            rows = self._ranking(1)
        except Exception:
            rows = []
        return {"list": [self._row_rank(x) for x in rows]}

    def _row_rank(self, item):
        title = (item.get("title") or "").strip()
        remarks = []
        year = str(item.get("year") or "").strip()
        if year and year != "0":
            remarks.append(year)
        score = str(item.get("score_avg") or "").strip()
        if score and score not in ("0", "0.0"):
            remarks.append("评分" + score)
        return {
            "vod_id": self._vid_pic(title),
            "vod_name": title,
            "vod_pic": self._url(item.get("src") or ""),
            "vod_remarks": " ".join(remarks),
            "vod_year": year,
            "vod_area": str(item.get("area") or ""),
            "vod_content": re.sub(r"\s+", " ", str(item.get("desc") or "")).strip(),
        }

    def categoryContent(self, tid, pg, filter, extend=None):
        # 1) 文件夹 tid：直接展开分组（对应 JjSou.categoryContent 读 GROUP）
        kind, payload = self._parse_vid(tid)
        if kind == "folder" and payload:
            grp = self._groups.get(tid)
            if not grp and self._last:
                # 分组失效（进程重启/缓存过期）→ 用上次关键词重新搜索分组（JjSou 的兜底）
                items = self._search(self._last)
                if items:
                    self._grouped(self._dedupe(items))
                    grp = self._groups.get(tid)
            rows = []
            for it in (grp or []):
                rows.append({
                    "vod_id": self._vid_res(it),
                    "vod_name": it.get("title") or "",
                    "vod_remarks": self._remarks(it),
                    "vod_pic": self.icons.get(it.get("is_type"), ""),
                })
            return {"list": rows, "page": 1, "pagecount": 1,
                    "limit": len(rows), "total": len(rows)}

        # 2) 榜单分页（本站唯一可浏览列表）
        try:
            pg = max(1, int(str(pg)))
        except Exception:
            pg = 1
        rows = self._ranking(pg)
        lst = [self._row_rank(x) for x in rows]
        if not rows and pg > 1:
            pagecount = pg - 1
        else:
            pagecount = pg + 1 if len(rows) >= 24 else pg
        return {"list": lst, "page": pg, "pagecount": pagecount, "limit": 24, "total": 40}

    # ---------------------------------------------------------------- 搜索
    def searchContent(self, key, quick=False, pg="1"):
        key = str(key or "").strip()
        empty = {"list": [], "page": 1, "pagecount": 1, "limit": 0, "total": 0}
        if not key:
            return empty
        self._last = key

        ck = ("f:" if self.view == "flat" else "g:") + key
        hit = self._cache_get(ck) or (self._cache_disk_get(ck) if self.disk_cache else None)
        if hit:
            return hit

        items = self._search(key, None, 40 if quick else self.limit)
        if not items:
            return empty
        items = self._sort(self._dedupe(items))
        self._cache_put("items:" + key, items)

        data = self._flat(items) if self.view == "flat" else self._grouped(items)
        if data["list"]:
            self._cache_put(ck, data)
            if self.prewarm:
                self._prewarm(key)
        return data

    def _prewarm(self, key):
        """后台再刷一次缓存（对应 JjSou4K.refreshAsync），失败静默"""
        def run():
            try:
                items = self._search(key)
                if items:
                    items = self._sort(self._dedupe(items))
                    self._cache_put("items:" + key, items)
                    if self.view != "flat":
                        self._grouped(items)
            except Exception:
                pass
        try:
            t = threading.Thread(target=run)
            t.daemon = True
            t.start()
        except Exception:
            pass

    # ---------------------------------------------------------------- 详情
    def detailContent(self, ids):
        vid = ids[0] if isinstance(ids, (list, tuple)) else ids
        kind, payload = self._parse_vid(vid)

        if kind == "res" and isinstance(payload, dict):
            return self._detail_one(vid, payload)
        if kind == "raw" and payload:
            return self._detail_one(vid, {"t": "", "y": "", "u": payload, "d": ""})
        title = payload if isinstance(payload, str) else ""
        if not title:
            return {"list": []}
        return self._detail_group(vid, title)

    def _detail_one(self, vid, obj):
        """单条资源详情：解密 → 给出该资源的盘种线路（对应 Pan.detailContent 的单链入口）"""
        title = obj.get("t") or ""
        is_type = obj.get("y") or ""
        real = self._decrypt(obj.get("u"))
        if real and self._link_state(real) == "invalid":
            return self._detail_dead(vid, title, is_type, real)
        # 百度：有 cookie 就展开成「文件选集」（对照 PanBaidu.play 的转存+m3u8 链路）
        if real and is_type == "baidu" and self.baidu and self.baidu.has_cookie():
            try:
                plan = self.baidu.play_plan(real, self.bd_dir, self.bd_transfer)
            except Exception:
                plan = None
            if plan and plan.get("eps"):
                return self._detail_baidu(vid, title, is_type, real, plan)
        if not real:
            # 解密失败（payload 过期）→ 退回按片名聚合，避免直接白屏
            if title:
                return self._detail_group(vid, title)
            return {"list": []}
        lab = self._label(title)
        ep = self._ep(title)
        disk = self._disk(is_type)
        info = ["网盘：%s" % disk]
        if lab:
            info.append("清晰度：%s" % lab)
        if ep:
            info.append("集数：%s" % ep)
        d = self._date(obj.get("d"))
        if d:
            info.append("更新：%s" % d)
        if is_type == "baidu" and self.baidu and not self.baidu.has_cookie():
            info.extend(["", self.baidu.cookie_hint()])
        info.extend(["", "文件名：%s" % (title or "(未知)"),
                     "", "分享链接：%s" % real,
                     "", "说明：需在%s App 中转存后播放。" % disk])
        row = {
            "vod_id": vid,
            "vod_name": title or real,
            "vod_remarks": self._remarks({"is_type": is_type, "title": title,
                                          "datetime": obj.get("d")}),
            "vod_content": "\n".join(info),
            "vod_play_from": disk,
            "vod_play_url": "打开网盘$%s" % real,
        }
        return {"list": [row]}

    def _detail_baidu(self, vid, title, is_type, real, plan):
        """百度资源且有 cookie：把分享里的文件展开成选集（对照 DT盘 的「文件名[大小]」）"""
        eps = plan.get("eps") or []
        seg = "#".join("%s$bd|%s" % (e["name"], e["path"]) for e in eps)
        info = ["网盘：%s" % self._disk(is_type), "分享：%s" % real, "",
                "已按百度网盘文件列表展开，共 %d 个视频文件。" % len(eps), "",
                "说明：播放时向百度请求 m3u8，需保持百度 cookie 有效。"]
        rk = self._rank_match(title)
        if rk.get("desc"):
            info[3:3] = ["", re.sub(r"\s+", " ", str(rk.get("desc"))).strip()]
        return {"list": [{
            "vod_id": vid,
            "vod_name": title or real,
            "vod_pic": self._url(rk.get("src") or ""),
            "vod_year": str(rk.get("year") or ""),
            "vod_area": str(rk.get("area") or ""),
            "vod_remarks": "%s · %d 个文件" % (self._disk(is_type), len(eps)),
            "vod_content": "\n".join(info),
            "vod_play_from": self._disk(is_type),
            "vod_play_url": seg,
        }]}

    # ---------------------------------------------------------------- 失效检测
    LINK_DEAD_WORDS = ("失效", "不存在", "取消分享", "已过期", "违规", "已被删除", "来晚了")
    LINK_DEAD_ERRNO = re.compile(r"errno:\s*(105|110|115|190|191)\b")

    def _check_links(self, links):
        """批量验链：/api/other/check_links（站点自身接口，resource-url.js 用它）。
        实测它对夸克有效链也会给「无法确认分享状态」，所以只有明确失效措辞或失效
        errno 才判 invalid，其余一律 unknown，宁可不标也不误伤。
        """
        out = {}
        todo = [l for l in dict.fromkeys(links) if l]
        for i in range(0, len(todo), 20):
            batch = todo[i:i + 20]
            d = self._json(self.host + "/api/other/check_links",
                           post={"links": batch}, referer=self.host + "/")
            data = (d or {}).get("data") or {}
            if not data.get("enabled", True):
                return out
            for r in data.get("results") or []:
                if not isinstance(r, dict):
                    continue
                link = r.get("link") or ""
                reason = str(r.get("failureReason") or "")
                if r.get("valid") is True:
                    out[link] = ("valid", "")
                elif r.get("valid") is False:
                    if any(w in reason for w in self.LINK_DEAD_WORDS) or self.LINK_DEAD_ERRNO.search(reason):
                        out[link] = ("invalid", reason)
                    else:
                        out[link] = ("unknown", reason)
                else:
                    out[link] = ("unknown", reason)
        return out

    def _link_state(self, link):
        link = str(link or "")
        if not link:
            return "unknown"
        hit = self._link_states.get(link)
        if hit and time.time() - hit[2] < 600:
            return hit[0]
        state, reason = self._check_links([link]).get(link, ("unknown", ""))
        if state == "unknown" and "pan.baidu.com" in link and self.baidu:
            try:
                info = self.baidu.parse_link(link)
                if info.get("shorturl"):
                    sid, uk, errno = self.baidu.shorturlinfo(info["shorturl"])
                    if not sid or not uk:
                        # 匿名 shorturlinfo 对正常分享恒返 errno=-9 且带 shareid/uk；
                        # 拿不到 shareid/uk 说明分享不可访问（140=参数/链接无效，105/110/115/190=失效）
                        if errno and str(errno) not in ("-9", "0"):
                            state, reason = "invalid", "百度分享不可访问 (errno: %s)" % errno
                    else:
                        state, reason = "valid", ""
            except Exception:
                pass
        self._link_states[link] = (state, reason, time.time())
        if len(self._link_states) > 500:
            self._link_states.clear()
        if state == "invalid":
            self._dead_links.add(link)
        return state

    def _detail_dead(self, vid, title, is_type, real):
        """失效资源：写明失效、不给可点选集（否则客户端会当视频播 → Container Unsupported）"""
        reason = (self._link_states.get(real) or ("", ""))[1]
        rk = self._rank_match(title)
        info = ["片名：%s" % (title or ""), "网盘：%s" % self._disk(is_type)]
        if reason:
            info.append("检测结果：%s" % reason)
        info.extend(["", "分享链接：%s" % real, "", "该资源已失效，无法转存或播放。"])
        return {"list": [{
            "vod_id": vid if isinstance(vid, str) else str(vid),
            "vod_name": (title or "失效资源") + "（已失效）",
            "vod_pic": self._url(rk.get("src") or ""),
            "vod_year": str(rk.get("year") or ""),
            "vod_area": str(rk.get("area") or ""),
            "vod_remarks": "已失效",
            "vod_content": "\n".join(info),
            "vod_play_from": "",
            "vod_play_url": "",
        }]}

    def _detail_group(self, vid, title):
        """片名聚合详情：该片各盘资源聚成多线路（本站榜单/平铺视图点进来的落点）"""
        items = self._cached_search(title)
        if not items:
            return self._empty_detail(title)
        picked = self._pick_items(title, items)
        if not picked:
            picked = items

        buckets = {}
        for it in picked:
            t = it.get("is_type") or ""
            if t:
                buckets.setdefault(t, []).append(it)
        types = [t for t in sorted(buckets.keys(), key=lambda x: PAN_INDEX.get(x, 99)) if buckets[t]]
        types = types[:self.max_types]
        if not types:
            return self._empty_detail(title)

        flat = []
        for t in types:
            for it in self._sort(buckets[t])[:self.per_type]:
                flat.append(it)
        real = self._decrypt_many(flat)
        dead = set()
        # 单条详情必检（一次请求）；聚合详情默认不检——站点验链是逐条串行，
        # 19 条要 13 秒。需要时 ext 里 checkAgg:1 打开。
        if real and self.check_agg:
            for lk, (st, _rs) in self._check_links(list(real.values())).items():
                if st == "invalid":
                    dead.add(lk)
                    self._dead_links.add(lk)

        play_from, play_url, pos = [], [], 0
        bd_err = ""
        for t in types:
            rows = self._sort(buckets[t])[:self.per_type]
            disk = self._disk(t)
            start_pos = pos
            # 百度且已登录：照 DT盘 的形态——每条资源一条线路，选集是该网盘里的文件
            if t == "baidu" and self.bd_expand and self.baidu and self.baidu.has_cookie():
                pairs = []
                for idx, it in enumerate(rows):
                    lk = real.get(pos)
                    pos += 1
                    if not lk or lk in dead:
                        continue
                    if idx < self.bd_max:      # 超出上限的不展开，避免详情页被转存拖死
                        pairs.append((it, lk))
                got, err = self._baidu_lines(pairs)
                if got:
                    for nm, seg in got:
                        play_from.append(nm)
                        play_url.append(seg)
                    continue
                bd_err = err or "百度资源展开失败"
                pos = start_pos
            eps = []
            for it in rows:
                link = real.get(pos)
                pos += 1
                if not link or link in dead:
                    continue
                lab = self._label(it.get("title"))
                ep = self._ep(it.get("title"))
                nm = lab or ep or "资源"
                if lab and ep:
                    nm = "%s %s" % (lab, ep)
                eps.append((nm, link))
            if not eps:
                continue
            name = disk if len(eps) == 1 else "%s(%d)" % (disk, len(eps))
            seg = "#".join("%s$%s" % (n, u) for n, u in eps)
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
            info.extend(["", desc])
        if dead:
            info.append("")
            info.append("已过滤失效资源 %d 条。" % len(dead))
        if self.baidu:
            ok, msg = self.baidu.diag()
            info.append("")
            info.append("百度解析：%s" % msg)
            if not ok:
                info.append("（未登录时百度线路只能给分享链接，无法直连播放）")
            elif bd_err:
                info.append("百度展开失败：%s" % bd_err)
        info.extend(["", "说明：本页是各网盘分享链，需在对应网盘 App 转存后播放。"])

        row = {
            "vod_id": vid if isinstance(vid, str) else str(vid),
            "vod_name": title,
            "vod_pic": self._url(rk.get("src") or ""),
            "vod_year": str(rk.get("year") or ""),
            "vod_area": str(rk.get("area") or ""),
            "vod_remarks": ("%d个网盘" % len(play_from)) + ("（已过滤失效）" if dead else ""),
            "vod_content": "\n".join(info),
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
        }
        return {"list": [row]}

    def _baidu_lines(self, pairs):
        """把百度资源逐条展开成「线路=资源 / 选集=网盘文件」，与 DT盘 的详情形态一致。
        每条资源一次 play_plan（验码→列目录→转存→列自己网盘），并发 3 路。
        """
        if not pairs:
            return [], ""
        def work(pair):
            it, link = pair
            try:
                plan = self.baidu.play_plan(link, self.bd_dir, self.bd_transfer)
            except Exception as e:
                return None, "play_plan 异常 %s" % type(e).__name__
            return plan, ""
        results = []
        if ThreadPoolExecutor and len(pairs) > 1:
            try:
                with ThreadPoolExecutor(max_workers=min(3, len(pairs))) as ex:
                    results = list(ex.map(work, pairs))
            except Exception:
                results = [work(p) for p in pairs]
        else:
            results = [work(p) for p in pairs]

        out, err, used = [], "", set()
        for (it, _link), (plan, perr) in zip(pairs, results):
            if perr:
                err = err or perr
                continue
            if not plan or not plan.get("eps"):
                err = err or ((plan or {}).get("err") or "")
                continue
            feat = self._variant(it.get("title"))
            nm = "百度网盘" + (("·" + feat) if feat else "")
            if nm in used:
                i = 2
                while "%s(%d)" % (nm, i) in used:
                    i += 1
                nm = "%s(%d)" % (nm, i)
            used.add(nm)
            seg = "#".join("%s$bd|%s" % (e.get("name") or "", e.get("path") or "")
                           for e in plan["eps"] if e.get("path"))
            if seg:
                out.append((nm, seg))
        return out, err

    def _cached_search(self, title):
        items = self._cache_get("items:" + title)
        if items:
            return items
        items = self._search(title)
        if items:
            items = self._sort(self._dedupe(items))
            self._cache_put("items:" + title, items)
        return items

    def _pick_items(self, title, items):
        k = self._norm(title)
        exact = [x for x in items if self._norm(x.get("title")) == k]
        out = list(exact)
        if not self.fuzzy:
            return out
        short = self._norm(self._short(title))
        seen = set((x.get("url") or "") for x in exact)
        for x in items:
            kk = self._norm(x.get("title"))
            if not kk or kk == k:
                continue
            hit = bool(k and (k in kk or kk in k))
            if not hit and short and len(short) >= 2:
                ss = self._norm(self._short(x.get("title")))
                hit = bool(ss and (ss == short or short in ss or ss in short))
            if hit:
                u = x.get("url") or ""
                if u and u not in seen:
                    seen.add(u)
                    out.append(x)
        return out

    def _empty_detail(self, title):
        rk = self._rank_match(title)
        desc = re.sub(r"\s+", " ", str(rk.get("desc") or "")).strip()
        info = ["片名：%s" % title]
        for key, lab in (("year", "年份"), ("area", "地区"), ("category", "类型"), ("score_avg", "评分")):
            if rk.get(key):
                info.append("%s：%s" % (lab, rk.get(key)))
        if desc:
            info.extend(["", desc])
        info.extend(["", "站内暂未检索到该片的网盘资源。"])
        return {"list": [{
            "vod_id": self._vid_pic(title),
            "vod_name": title,
            "vod_pic": self._url(rk.get("src") or ""),
            "vod_year": str(rk.get("year") or ""),
            "vod_area": str(rk.get("area") or ""),
            "vod_remarks": "暂无资源",
            "vod_content": "\n".join(info),
            "vod_play_from": "",
            "vod_play_url": "",
        }]}

    # ---------------------------------------------------------------- 播放
    def playerContent(self, flag, id, vipFlags=None):
        url = str(id or "").strip()
        if not url:
            return {"parse": 0, "url": "", "header": ""}
        if url.startswith("bd|"):
            if not (self.baidu and self.baidu.has_cookie()):
                return {"parse": 0, "url": "", "header": ""}
            path = url[3:]
            m3u8 = self.baidu.mediainfo(path)
            if m3u8:
                return {"parse": 0, "url": m3u8,
                        "header": json.dumps({"User-Agent": self.baidu.play_ua(),
                                              "Referer": "https://pan.baidu.com/"})}
            return {"parse": 0, "url": "", "header": ""}
        kind, payload = self._parse_vid(url)
        if kind == "res" and isinstance(payload, dict):
            real = self._decrypt(payload.get("u"))
            return {"parse": 0, "url": real or "", "header": ""}
        if PAN_URL_RE.match(url) or url.startswith("http") or url.startswith("magnet:"):
            if url in self._dead_links:
                return {"parse": 0, "url": "", "header": ""}
            return {"parse": 0, "url": url, "header": ""}
        real = self._decrypt(url)
        return {"parse": 0, "url": real or "", "header": ""}

# =============================================================================
# 百度网盘解析层 —— 对照 jar 里的 PanBaidu.play 逐步实现
#   实测（本机匿名，无百度账号）：
#     · /api/shorturlinfo?shorturl=  匿名可用，返回 shareid / uk
#     · /share/verify?surl=&t=      匿名可用（POST pwd=xxxx），下发 BDCLND
#     · /share/list?uk=&shareid=&sekey=BDCLND  匿名只能看到顶层目录项，且 list 内无 dlink
#   因此「列出文件名 + 取 m3u8」必须带登录 cookie（/sdcard/TVBox/baidu.txt），
#   与 DT盘 能播的前提完全一致：DK 盘把分享转存进你的网盘后调
#   /api/mediainfo?type=M3U8_FLV_264_480&path= 拿 m3u8。
# =============================================================================

BD_LINK_RE = re.compile(r"/s/([A-Za-z0-9_-]{6,})")
BD_PWD_RE = re.compile(r"[?&#]pwd=([A-Za-z0-9]{4})")
BD_SURL_RE = re.compile(r"[?&]surl=([A-Za-z0-9_-]{6,})")
BD_VIDEO_EXT = (".mp4", ".mkv", ".ts", ".avi", ".flv", ".mov", ".rmvb", ".m4v", ".wmv", ".mpg", ".webm", ".m2ts")


class BaiduPan(object):

    # 配置中心（WebView 登录）落盘的 cookie 就在这些位置；jar 的 PanBaidu 读第一个
    COOKIE_FILES = ("/sdcard/TVBox/baidu.txt",
                    "/storage/emulated/0/TVBox/baidu.txt",
                    "/sdcard/Android/data/com.fongmi.android.tv/files/TVBox/baidu.txt",
                    "/storage/emulated/0/Android/data/com.fongmi.android.tv/files/TVBox/baidu.txt",
                    "/sdcard/Android/data/com.fongmi.android.tv/files/baidu.txt",
                    "/sdcard/Download/baidu.txt",
                    "/sdcard/baidu.txt")

    def __init__(self, ua, timeout=12, cookie="", cookie_file="", save_dir="/小白点播"):
        self.ua = ua
        self.timeout = timeout
        self._cookie = (cookie or "").strip()
        self._cookie_file = (cookie_file or "").strip()
        self.save_dir = save_dir or "/小白点播"
        self._bdclnd = ""
        self._cookie_from = ""
        self.logs = []

    # ------------------------------------------------------------ 基础设施
    def _log(self, msg):
        try:
            self.logs.append(str(msg)[:300])
            if len(self.logs) > 20:
                self.logs = self.logs[-20:]
        except Exception:
            pass

    def has_cookie(self):
        return bool(self.cookie())

    def cookie(self):
        if self._cookie:
            return self._cookie
        paths = [self._cookie_file] if self._cookie_file else []
        paths += list(self.COOKIE_FILES)
        for fp in paths:
            if not fp:
                continue
            try:
                with open(fp, "r", encoding="utf-8", errors="replace") as f:
                    raw = f.read()
            except Exception:
                continue
            ck = raw.strip().replace("\r", "").replace("\n", "; ")
            if "BDUSS" in ck or "STOKEN" in ck:
                self._cookie = ck
                self._cookie_from = fp
                return ck
        return ""

    def diag(self):
        """cookie 诊断：读到了什么、从哪读的；没读到就说明试过哪些路径"""
        ck = self.cookie()
        if ck:
            src = getattr(self, "_cookie_from", "") or ("ext.baiduCookie" if self._cookie else "")
            return True, "cookie 已就绪（%d 字符，含 BDUSS=%s，来源 %s）" % (
                len(ck), "是" if "BDUSS" in ck else "否", src or "未知")
        tried = "、".join(list(self.COOKIE_FILES)[:3])
        return False, "未找到 cookie（已尝试 %d 个路径，如 %s 等），ext 也未填 baiduCookie" % (
            len(self.COOKIE_FILES), tried)

    def cookie_hint(self):
        """取 cookie 的指引（与 jar 的错误文案对齐，便于对照配置中心）"""
        return ("百度网盘未登录：未找到有效 cookie。请到【配置中心】登录百度账号；"
                "或在 ext 里用 baiduCookie 直接填，或用 baiduCookieFile 指向 cookie 文件。")

    def play_ua(self):
        return "netdisk;P2SP;2.2.60.26"

    def _full_cookie(self):
        ck = self.cookie()
        if self._bdclnd:
            return (ck + "; " if ck else "") + "BDCLND=" + self._bdclnd
        return ck

    def _req(self, method, url, data=None, referer="https://pan.baidu.com/", need_cookie=True):
        headers = {"User-Agent": self.ua, "Referer": referer,
                   "Accept": "application/json, text/plain, */*"}
        body = None
        if need_cookie:
            ck = self._full_cookie()
            if ck:
                headers["Cookie"] = ck
        if data is not None:
            body = data.encode("utf-8") if isinstance(data, str) else data
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        try:
            if _HAS_REQUESTS:
                if method == "POST":
                    r = requests.post(url, data=body, headers=headers, timeout=self.timeout)
                else:
                    r = requests.get(url, headers=headers, timeout=self.timeout)
                text = r.content.decode("utf-8", "replace") if r.content else ""
                hdrs = r.headers
            else:
                req = urllib.request.Request(url, data=body, headers=headers)
                resp = urllib.request.urlopen(req, timeout=self.timeout)
                text = resp.read().decode("utf-8", "replace")
                hdrs = dict(resp.headers.items())
        except Exception as e:
            self._log("%s %s ERR %s" % (method, url.split("?")[0], type(e).__name__))
            return ""
        try:
            for k, v in (hdrs.items() if hasattr(hdrs, "items") else []):
                if k.lower() == "set-cookie" and "BDCLND=" in str(v):
                    m = re.search(r"BDCLND=([^;]+)", str(v))
                    if m:
                        self._bdclnd = m.group(1)
        except Exception:
            pass
        return text

    def _json(self, method, url, data=None, need_cookie=True):
        t = self._req(method, url, data, need_cookie=need_cookie)
        if not t:
            return {}
        try:
            return json.loads(t)
        except Exception:
            self._log("json 解析失败: " + t[:120])
            return {}

    # ------------------------------------------------------------ 链接解析
    def parse_link(self, url):
        s = str(url or "")
        out = {"shorturl": "", "surl": "", "pwd": ""}
        m = BD_SURL_RE.search(s)
        if m:
            out["surl"] = m.group(1)
            out["shorturl"] = "1" + m.group(1)
        else:
            m = BD_LINK_RE.search(s)
            if m:
                out["shorturl"] = m.group(1)
                out["surl"] = m.group(1)[1:] if m.group(1).startswith("1") else m.group(1)
        m = BD_PWD_RE.search(s)
        if m:
            out["pwd"] = m.group(1)
        return out

    def shorturlinfo(self, shorturl):
        url = ("https://pan.baidu.com/api/shorturlinfo?shorturl=%s"
               "&channel=chunlei&web=1&app_id=250528&clienttype=0" % urllib.parse.quote(shorturl, safe=""))
        d = self._json("GET", url, need_cookie=True)
        if not d:
            return 0, "", ""
        return int(d.get("shareid") or 0), str(d.get("uk") or ""), str(d.get("errno") or 0)

    def verify(self, surl, pwd):
        if not pwd:
            return ""
        url = ("https://pan.baidu.com/share/verify?surl=%s&t=%d"
               "&channel=chunlei&web=1&app_id=250528&clienttype=0"
               % (urllib.parse.quote(surl, safe=""), int(time.time())))
        d = self._json("POST", url, data="pwd=" + pwd, need_cookie=True)
        if not d or int(d.get("errno") or 0) != 0:
            self._log("[verify] errno=%s" % (d.get("errno") if d else "?"))
            return ""
        rk = str(d.get("randsk") or "")
        if rk and not self._bdclnd:
            self._bdclnd = rk
        return rk or self._bdclnd

    def share_list(self, uk, shareid, rel_path="/", sekey=""):
        q = {"uk": uk, "shareid": str(shareid), "dir": rel_path, "root": "1",
             "order": "time", "desc": "1", "showempty": "0", "web": "1",
             "page": "1", "num": "100", "channel": "chunlei",
             "app_id": "250528", "clienttype": "0"}
        if sekey:
            q["sekey"] = sekey
        url = "https://pan.baidu.com/share/list?" + urllib.parse.urlencode(q)
        d = self._json("GET", url)
        if not d or int(d.get("errno") or 0) != 0:
            return []
        return [x for x in (d.get("list") or []) if isinstance(x, dict)]

    def walk_share(self, uk, shareid, sekey, rel="/", depth=0, acc=None, max_depth=3):
        if acc is None:
            acc = []
        if depth > max_depth or len(acc) >= 200:
            return acc
        for f in self.share_list(uk, shareid, rel, sekey):
            name = str(f.get("server_filename") or "")
            if not name:
                continue
            if str(f.get("isdir")) == "1":
                sub = (rel.rstrip("/") + "/" + name) if rel != "/" else "/" + name
                self.walk_share(uk, shareid, sekey, sub, depth + 1, acc, max_depth)
            else:
                acc.append(f)
        return acc

    # ------------------------------------------------------------ 登录态操作
    def bdstoken(self):
        if self._bdstoken:
            return self._bdstoken
        url = ("https://pan.baidu.com/api/gettemplatevariable?channel=chunlei&web=1"
               "&app_id=250528&clienttype=0&fields=%5B%22bdstoken%22%5D")
        t = self._req("GET", url)
        m = re.search(r'"bdstoken"\s*:\s*"([^"]+)"', t or "")
        if not m:
            m = re.search(r'"bdstoken":"([^"]+)"', t or "")
        self._bdstoken = m.group(1) if m else ""
        return self._bdstoken

    def ensure_dir(self, path):
        token = self.bdstoken()
        url = ("https://pan.baidu.com/api/list?dir=%s&order=time&desc=1&channel=chunlei"
               "&web=1&app_id=250528&clienttype=0&bdstoken=%s"
               % (urllib.parse.quote("/", safe=""), token))
        d = self._json("GET", url)
        names = set(str(x.get("server_filename") or "") for x in (d.get("list") or []) if isinstance(x, dict))
        seg = path.strip("/").split("/")[0] if path.strip("/") else ""
        if seg and seg not in names:
            curl = ("https://pan.baidu.com/api/create?a=commit&channel=chunlei&web=1"
                    "&app_id=250528&clienttype=0&bdstoken=%s" % token)
            self._json("POST", curl, data="path=%s&isdir=1&block_list=%%5B%%5D"
                       % urllib.parse.quote(path, safe=""))
        return path

    def transfer(self, shareid, uk, fsids, to_path):
        if not fsids:
            return ""
        self.ensure_dir(to_path)
        token = self.bdstoken()
        url = ("https://pan.baidu.com/share/transfer?shareid=%s&from=%s&ondup=overwrite"
               "&channel=chunlei&web=1&app_id=250528&clienttype=0&bdstoken=%s"
               % (str(shareid), str(uk), token))
        body = "fsidlist=%%5B%s%%5D&path=%s" % (
            "%2C".join(str(x) for x in fsids), urllib.parse.quote(to_path, safe=""))
        d = self._json("POST", url, data=body)
        if not d:
            return ""
        if int(d.get("errno") or 0) != 0:
            self._log("[transfer] errno=%s %s" % (d.get("errno"), d.get("show_msg") or ""))
            return ""
        extra = d.get("extra") or {}
        to = str(extra.get("to") or d.get("to") or "")
        dup = extra.get("duplicated") or {}
        if not to and isinstance(dup, dict):
            to = str(dup.get("path") or "")
        return to

    def list_dir(self, path):
        token = self.bdstoken()
        url = ("https://pan.baidu.com/api/list?dir=%s&order=name&desc=0&channel=chunlei"
               "&web=1&app_id=250528&clienttype=0&bdstoken=%s"
               % (urllib.parse.quote(path, safe=""), token))
        d = self._json("GET", url)
        return [x for x in (d.get("list") or []) if isinstance(x, dict)]

    def mediainfo(self, path):
        url = ("https://pan.baidu.com/api/mediainfo?type=M3U8_FLV_264_480&path=%s"
               "&clienttype=80&origin=dlna" % urllib.parse.quote(path, safe=""))
        t = self._req("GET", url)
        if not t:
            return ""
        m = re.search(r'https?://[^"\s]+?\.m3u8[^"\s]*', t)
        if m:
            return m.group(0).replace("\\u0026", "&")
        self._log("[mediainfo] 无 m3u8: " + t[:120])
        return ""

    # ------------------------------------------------------------ 对外：播放方案
    def play_plan(self, url, to_dir, do_transfer=True):
        """返回 {"eps":[{"name","path"}...], "err": "..."}；path 用于 playerContent 取 m3u8"""
        info = self.parse_link(url)
        if not info.get("shorturl"):
            return {"eps": [], "err": "未识别到百度分享链接"}
        shareid, uk, _ = self.shorturlinfo(info["shorturl"])
        if not shareid or not uk:
            return {"eps": [], "err": "shorturlinfo 失败"}
        sekey = ""
        if info.get("pwd"):
            sekey = self.verify(info["surl"], info["pwd"])
        files = self.walk_share(uk, shareid, sekey)
        vids = [f for f in files
                if str(f.get("server_filename") or "").lower().endswith(BD_VIDEO_EXT)]
        if not vids:
            return {"eps": [], "err": "分享内未列出视频文件（匿名仅可见目录，需 cookie 转存）"}
        if not self.has_cookie():
            return {"eps": [], "err": "未找到百度 cookie（/sdcard/TVBox/baidu.txt），无法转存取流"}
        fsids = [str(f.get("fs_id")) for f in vids if f.get("fs_id")]
        if not do_transfer:
            return {"eps": [], "err": "已关闭转存"}
        to = self.transfer(shareid, uk, fsids, to_dir)
        if not to:
            return {"eps": [], "err": "转存失败"}
        eps = []
        for f in self.list_dir(to):
            if str(f.get("isdir")) == "1":
                continue
            nm = str(f.get("server_filename") or "")
            if not nm.lower().endswith(BD_VIDEO_EXT):
                continue
            sz = int(f.get("size") or 0)
            label = nm if not sz else "%s[%.1fMB]" % (nm, sz / 1048576.0)
            eps.append({"name": label, "path": str(f.get("path") or "")})
        return {"eps": eps, "err": "" if eps else "转存后未列出文件"}
