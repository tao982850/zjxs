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
        self.prewarm = str(_num("prewarm", 0, 0, 1)) == "1"

        v = str(cfg.get("view") or "").strip().lower()
        self.view = "flat" if v in ("flat", "list", "平铺") else "group"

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

        play_from, play_url, pos = [], [], 0
        for t in types:
            eps = []
            for it in self._sort(buckets[t])[:self.per_type]:
                link = real.get(pos)
                pos += 1
                if not link:
                    continue
                lab = self._label(it.get("title"))
                ep = self._ep(it.get("title"))
                nm = lab or ep or "资源"
                if lab and ep:
                    nm = "%s %s" % (lab, ep)
                eps.append((nm, link))
            if not eps:
                continue
            disk = self._disk(t)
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
        info.extend(["", "说明：本页是各网盘分享链，需在对应网盘 App 转存后播放。"])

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
        kind, payload = self._parse_vid(url)
        if kind == "res" and isinstance(payload, dict):
            real = self._decrypt(payload.get("u"))
            return {"parse": 0, "url": real or "", "header": ""}
        if PAN_URL_RE.match(url) or url.startswith("http") or url.startswith("magnet:"):
            return {"parse": 0, "url": url, "header": ""}
        real = self._decrypt(url)
        return {"parse": 0, "url": real or "", "header": ""}