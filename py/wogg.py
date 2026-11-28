# -*- coding: utf-8 -*-
# =============================================================================
# 玩偶哥哥（wogg）Python Spider  ——  TVBox / FongMi（影视、OK影视）py 插件
# =============================================================================
# 站点形态：苹果CMS（maccms10）。路由依据 spider-single.jar / spider.jar 中
#   csp_Wogg 的字符串：/voddetail/、/vodshow/、/vodsearch/-------------.html。
#
# 【重要】v3：JSON 接口优先，HTML 兜底
#   新版 maccms10（2026 版模板）的“分类页 / 搜索页”HTML 是前端 AJAX 空壳：
#     分类 show.html 只留 <ul class="vodlist ..."></ul>，由 type-show.js 再请求
#       /api.php/vod/get_list?type_id=&limit=&offset=
#     搜索 search.html 同样空壳，由 vod-search-page.js 请求
#       /api.php/search/index?module=all&limit=&page=&wd=
#   也就是说：只解析 HTML 的插件在新模板站点上“分类能进但一条不显示、搜索永远空”。
#   故本版按下列顺序取数据（命中即止，失败接口在进程内记住不再重试，避免拖慢）：
#     分类目录  /api.php/provide/vod/?ac=list&pg=1        → class[]
#     分类列表  /api.php/provide/vod/?ac=list&t=&pg=      → list[] + pagecount
#               ↓ 失败则 /api.php/vod/get_list?type_id=&limit=&offset=
#               ↓ 再失败则 HTML 解析（仅老模板有效）
#     搜索      /api.php/search/index?module=all&wd=       → info.vod.list[]
#               ↓ 失败则 /api.php/provide/vod/?ac=videolist&wd=
#               ↓ 再失败则 HTML 解析
#     详情      /api.php/provide/vod/?ac=detail&ids=      → vod_play_from/url
#               ↓ 失败则 /api.php/provide/vod/?ac=videolist&ids=
#               ↓ 再失败则 HTML 解析（module-play-list）+ 网盘链接提取
#   注意：采集接口有总开关，站主关闭时返回纯文本 "closed"，本插件会自动落到后两条。
#
# 关于 Cloudflare 人机验证（cf-mitigated: challenge）
#   woggpan.888484.xyz 从普通 IP 访问首页/接口全部 403，头带 cf-mitigated: challenge；
#   jar 版在客户端能出图，是因为借用了 WebView 已通过的 cf_clearance。Python 插件
#   是独立会话，需要把 cf_clearance 注入 ext：
#     "ext": {"site": ["woggpan.888484.xyz"],
#             "cookie": "cf_clearance=xxxxxxxx",
#             "ua": "<与取 cookie 时浏览器一致的 UA>"}
#   或用 cookieFile 指向本地文件（每行一个 name=value）。
#   cf_clearance 绑 IP 与 UA，换网络/换 UA 即失效（一般几小时）。
# =============================================================================
#
# ext 支持三种写法：
#   1) "https://www.wogg.net"                    单域名
#   2) "a.com|b.com|c.com"                       竖线分隔，按顺序探测第一个可用
#   3) {"site":["a.com"],"parse":1,"cookie":"","cookieFile":"","ua":""}
#
# 配置示例：
#   {"key":"wogg","name":"玩偶哥哥","type":3,"api":"./py/wogg.py",
#    "searchable":1,"quickSearch":1,"filterable":1,
#    "ext":{"site":["woggpan.888484.xyz","www.wogg.net"]}}
# =============================================================================

import json
import re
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

UA = ("Mozilla/5.0 (Linux; Android 12; SM-G991B) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36")

# 网盘识别顺序：序号即详情页线路排序
PAN_LIST = [
    ("baidu", "百度"),
    ("quark", "夸克"),
    ("uc", "UC"),
    ("tianyi", "天翼"),
    ("123", "123"),
    ("ali", "阿里"),
    ("xunlei", "迅雷"),
    ("mobile", "移动"),
    ("guangya", "光鸭"),
]

PAN_RE = re.compile(
    r"https?://(?:pan\.baidu\.com|pan\.quark\.cn|drive\.quark\.cn|drive\.uc\.cn|"
    r"cloud\.189\.cn|www\.123pan\.com|www\.aliyundrive\.com|www\.alipan\.com|"
    r"pan\.xunlei\.com|yun\.139\.com|www\.guangyapan\.com)/[^\s\"'<>]*", re.I)

VIDEO_RE = re.compile(r"\.(m3u8|mp4|flv|mkv)(\?|$)", re.I)

# 详情链接的两种常见写法：/voddetail/123.html 与 /detail/123.html、/vod/123.html
DETAIL_PATHS = [r'/voddetail/', r'/(?:detail|vod)/', r'/index\.php/vod/detail/id/']


class Spider(BaseSpider):

    def __init__(self):
        self.host = ""
        self.sites = []
        self.parse_flag = 1
        self.cookie = ""
        self.cookie_host = ""   # Cookie 只发给这一域名，防止随 ext 多域名或跳转外泄
        self.ua = UA
        self.timeout = 12
        # 接口探活缓存：dead 记下已确认不可用的接口，live 记下已确认可用的接口
        self._dead = set()
        self._live = set()

    # ---------------------------------------------------------------- 生命周期
    def getName(self):
        return "玩偶哥哥"

    def init(self, extend=""):
        try:
            self.host, self.sites, self.parse_flag = self._parse_extend(extend)
        except Exception:
            self.host, self.sites, self.parse_flag = "", [], 1
        if not self.host and self.sites:
            self.host = self._probe(self.sites)
        return True

    def isVideoFormat(self, url):
        return bool(url and VIDEO_RE.search(url))

    def manualVideoCheck(self):
        return False

    def destroy(self):
        pass

    # ---------------------------------------------------------------- 基础工具
    def _parse_extend(self, extend):
        """ext 解析：字符串 / 竖线串 / JSON 对象，返回 (host, sites, parse_flag)"""
        sites, flag = [], 1
        self.cookie = ""
        self.ua = UA   # 先复位，防止多次 init 残留上一个 ext 的 UA
        self._dead = set()
        self._live = set()
        raw, ck, ck_file, ua = "", "", "", ""
        if isinstance(extend, dict):
            raw = extend.get("site") or extend.get("sites") or extend.get("host") or ""
            val = extend.get("parse", 1)
            flag = 1 if val is None else int(val)
            ck = str(extend.get("cookie") or "")
            ck_file = str(extend.get("cookieFile") or extend.get("cookie_file") or "")
            ua = str(extend.get("ua") or "")
        elif isinstance(extend, str) and extend.strip().startswith("{"):
            try:
                obj = json.loads(extend)
                raw = obj.get("site") or obj.get("sites") or obj.get("host") or ""
                val = obj.get("parse", 1)
                flag = 1 if val is None else int(val)
                ck = str(obj.get("cookie") or "")
                ck_file = str(obj.get("cookieFile") or obj.get("cookie_file") or "")
                ua = str(obj.get("ua") or "")
            except Exception:
                raw = extend
        else:
            raw = extend or ""

        if isinstance(raw, (list, tuple)):
            items = list(raw)
        else:
            items = re.split(r"[|,\s]+", str(raw))
        for it in items:
            it = str(it).strip().rstrip("/")
            if not it:
                continue
            if not it.startswith("http"):
                it = "https://" + it
            sites.append(it)

        # UA 只接受 ASCII：中文或未替换的占位符会让 requests 在编码阶段抛
        # UnicodeEncodeError，被 _http 吞成空串，表现为「站点整页空白」且毫无提示
        ua = ua.strip()
        if ua and all(ord(ch) < 128 for ch in ua):
            self.ua = ua
        self.cookie = self._load_cookie(ck, ck_file)
        # 含非 ASCII 的 cookie（例如没替换的「你的值」）一律丢弃，发了也只会被拒
        if self.cookie and any(ord(ch) > 127 for ch in self.cookie):
            self.cookie = ""
        # Cookie 归属域名：ext.cookieHost 优先，否则取 ext 里第一个域名
        ch = ""
        if isinstance(extend, dict):
            ch = str(extend.get("cookieHost") or extend.get("cookie_host") or "")
        elif isinstance(extend, str) and extend.strip().startswith("{"):
            try:
                ch = str(json.loads(extend).get("cookieHost") or "")
            except Exception:
                ch = ""
        self.cookie_host = self._host_of(ch) if ch else self._host_of(sites[0] if sites else "")
        return (sites[0] if sites else ""), sites, flag

    def _load_cookie(self, inline="", path=""):
        ck = (inline or "").strip()
        if not ck and path:
            try:
                with open(path, "r", encoding="utf-8", errors="ignore") as f:
                    lines = [x.strip() for x in f.read().splitlines() if x.strip()]
                ck = "; ".join(lines)
            except Exception:
                ck = ""
        if ck and "=" not in ck:
            ck = "cf_clearance=" + ck
        return ck

    @staticmethod
    def _host_of(url):
        """取域名（含端口）。兼容三种写法：完整 URL、裸域名、裸域名:端口"""
        s = (url or "").strip()
        if not s:
            return ""
        try:
            net = urllib.parse.urlsplit(s).netloc or ""
            if not net:
                # 裸域名 / 域名:端口 没有 // 前缀，urlsplit 不给 netloc
                net = s.split("/")[0].split("?")[0]
            if "@" in net:
                net = net.rsplit("@", 1)[1]
            return net.lower()
        except Exception:
            return ""

    def _http(self, url, referer=None, post=False, data=None):
        """出网唯一入口。三条安全约束：
        1) Cookie 只发给 cookie_host 这一个域名；ext 写多个域名时也只认它，
           _probe 逐个探测不会把 Cookie 撒给别的域名；
        2) 重定向手动跟随，跨域名不携带 Cookie（不依赖 requests 的内部行为）；
        3) 宿主没有 requests 时不带 Cookie，宁可降级也不外发。
        """
        cur = url
        for _ in range(4):
            headers = {"User-Agent": self.ua, "Accept": "text/html,application/json,*/*",
                       "Referer": referer or (self.host + "/")}
            if self.cookie and self.cookie_host and self._host_of(cur) == self.cookie_host:
                headers["Cookie"] = self.cookie
            try:
                if _HAS_REQUESTS:
                    if post:
                        r = requests.post(cur, headers=headers, data=data,
                                          timeout=self.timeout, allow_redirects=False)
                    else:
                        r = requests.get(cur, headers=headers,
                                         timeout=self.timeout, allow_redirects=False)
                    if r.status_code in (301, 302, 303, 307, 308):
                        loc = r.headers.get("Location")
                        if loc:
                            cur = urllib.parse.urljoin(cur, loc)
                            continue
                        return ""
                    r.encoding = r.apparent_encoding or "utf-8"
                    return r.text or ""
                headers.pop("Cookie", None)
                req = urllib.request.Request(cur, headers=headers)
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return resp.read().decode("utf-8", "ignore")
            except Exception:
                return ""
        return ""

    def _probe(self, sites):
        """按顺序探测可用域名：返回第一个能取到列表特征（或至少非挑战页）的基址"""
        for s in sites:
            html = self._http(s + "/")
            if not html:
                continue
            if ("/voddetail/" in html) or ("module-item" in html) or ("/detail/" in html):
                return s
        for s in sites:
            if self._http(s + "/"):
                return s
        return sites[0] if sites else ""

    def _url(self, path):
        if not path:
            return ""
        if path.startswith("http"):
            return path
        if path.startswith("//"):
            return "https:" + path
        return self.host + "/" + path.lstrip("/")

    @staticmethod
    def _pick(text, pattern, idx=1):
        m = re.search(pattern, text or "", re.S | re.I)
        return (m.group(idx) or "").strip() if m else ""

    @staticmethod
    def _jstr(row, *keys):
        for k in keys:
            if k in row:
                v = row.get(k)
                if v not in (None, ""):
                    return str(v).strip()
        return ""

    # ---------------------------------------------------------------- JSON 接口层
    def _api(self, mod, params=None, tag=""):
        """调用 /api.php/<mod>。<mod> 例：provide/vod、vod/get_list、search/index。
        返回 dict（code 为 1/200）或 None。失败的接口在本次进程内记死，不重复重试。"""
        key = tag or mod
        if key in self._dead:
            return None
        url = "%s/api.php/%s" % (self.host, mod)
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        txt = self._http(url)
        if not txt:
            self._dead.add(key)
            return None
        s = txt.strip()
        # 站主关闭采集接口时返回纯文本 closed；CF 挑战返回 HTML，两者都不当数据
        if s[:1] not in ("{", "["):
            self._dead.add(key)
            return None
        try:
            data = json.loads(s)
        except Exception:
            self._dead.add(key)
            return None
        if not isinstance(data, dict):
            self._dead.add(key)
            return None
        try:
            code = int(data.get("code", 0) or 0)
        except Exception:
            code = 0
        if code not in (1, 200):
            self._dead.add(key)
            return None
        self._live.add(key)
        return data

    def _norm(self, rows):
        """把三种接口的行归一成 TVBox 列表项（字段名各不相同）"""
        out, seen = [], set()
        for r in rows or []:
            if not isinstance(r, dict):
                continue
            name = self._jstr(r, "vod_name", "name")
            link = self._jstr(r, "vod_link", "link", "url")
            vid = self._jstr(r, "vod_id", "id")
            if not vid and link:
                vid = (self._pick(link, r'/(?:voddetail|detail|vod)/([^/.?#]+)')
                       or self._pick(link, r'/id/(\d+)') or link)
            if not vid or vid in seen:
                continue
            seen.add(vid)
            out.append({
                "vod_id": vid,
                "vod_name": name or vid,
                "vod_pic": self._url(self._jstr(r, "vod_pic", "pic", "vod_pic_thumb")),
                "vod_remarks": self._jstr(r, "vod_remarks", "remarks", "note", "vod_sub"),
            })
        return out

    def _api_catalog(self):
        """分类目录：只有 ac=list 会给 class[]，但它的 $field 写死、不含 vod_pic
        （源码：vod_id,vod_name,type_id,vod_en,vod_time,vod_remarks,vod_play_from），
        所以列表改用 vod/get_list 取带封面的条目，拿不到才退回 ac=list 的条目。"""
        data = self._api("provide/vod", {"ac": "list", "pg": 1}, "prov_list")
        cats, seen = [], set()
        for c in (data.get("class") or []) if data else []:
            if not isinstance(c, dict):
                continue
            tid = self._jstr(c, "type_id", "id")
            name = self._jstr(c, "type_name", "name")
            if tid and name and tid not in seen:
                seen.add(tid)
                cats.append({"type_id": tid, "type_name": name})
        items = self._api_latest()
        if not items and data:
            items = self._norm(data.get("list"))
        return cats, items

    def _api_cate(self, tid, pg):
        """分类列表：返回 (items, pagecount, total)；失败返回 None。
        优先 vod/get_list（带 vod_pic 与 total）；采集接口 ac=list 的字段里没有封面，
        只能当兜底，否则客户端会把整页封面都画成首字色块。"""
        tid = str(tid or "").strip()
        if not tid.isdigit():
            return None
        page_size = 24
        data = self._api("vod/get_list", {"type_id": tid, "limit": page_size,
                                          "offset": (pg - 1) * page_size, "orderby": "time"}, "vget")
        if data:
            info = data.get("info") if isinstance(data.get("info"), dict) else {}
            items = self._norm(info.get("rows") or data.get("list"))
            try:
                total = int(info.get("total") or 0)
            except Exception:
                total = 0
            try:
                limit = int(info.get("limit") or page_size) or page_size
            except Exception:
                limit = page_size
            if total:
                pc = max(1, (total + limit - 1) // limit)
            else:
                # 拿不到总数时按「这一页是否装满」判断还有没有下一页
                pc = pg + 1 if len(items) >= limit else pg
            return (items, max(pc, 1), total or len(items) * pc)
        # 采集接口 videolist 走 $field='*'，带 vod_pic 与 pagecount；
        # 老模板没有 vod/get_list 时，这是唯一能拿到封面的路
        data = self._api("provide/vod", {"ac": "videolist", "t": tid, "pg": pg}, "prov_vl")
        if data:
            items = self._norm(data.get("list"))
            if items:
                try:
                    pc = int(data.get("pagecount") or 0)
                except Exception:
                    pc = 0
                try:
                    total = int(data.get("total") or 0)
                except Exception:
                    total = 0
                if not pc and total:
                    pc = max(1, (total + len(items) - 1) // len(items))
                return (items, max(pc, 1), total or len(items) * max(pc, 1))
        data = self._api("provide/vod", {"ac": "list", "t": tid, "pg": pg}, "prov_list")
        if data is None:
            return None
        items = self._norm(data.get("list"))
        try:
            pc = int(data.get("pagecount") or 0)
        except Exception:
            pc = 0
        try:
            total = int(data.get("total") or 0)
        except Exception:
            total = 0
        limit = len(items) or 20
        if not pc and total:
            pc = max(1, (total + limit - 1) // limit)
        return (items, max(pc, 1), total)

    def _api_search(self, key, pg):
        """搜索：新版 search/index 优先，其次采集接口 videolist；失败返回 None"""
        data = self._api("search/index",
                         {"module": "all", "limit": 20, "page": pg, "wd": key}, "sidx")
        if data:
            info = data.get("info") if isinstance(data.get("info"), dict) else {}
            vod = info.get("vod") if isinstance(info.get("vod"), dict) else {}
            items = self._norm(vod.get("list"))
            if items:
                return items
        data = self._api("provide/vod", {"ac": "videolist", "wd": key, "pg": pg}, "prov_vl")
        if data:
            return self._norm(data.get("list"))
        return None

    def _api_detail(self, vid):
        """详情：ac=detail 直接给 vod_play_from / vod_play_url（$$$ 分组）"""
        for ac, tag in (("detail", "prov_detail"), ("videolist", "prov_vl")):
            data = self._api("provide/vod", {"ac": ac, "ids": vid}, tag)
            if not data:
                continue
            lst = data.get("list") or []
            if lst and isinstance(lst[0], dict):
                return lst[0]
        # 新版模板详情页自己用的接口：/api.php/vod/get_detail?vod_id=
        # 它删掉了 vod_play_url，只给 vod_play_list[{from, urls:[{name,url}]}]
        if str(vid).isdigit():
            data = self._api("vod/get_detail", {"vod_id": vid}, "vdetail")
            if data:
                info = data.get("info")
                if isinstance(info, dict):
                    return info
        return None

    # ---------------------------------------------------------------- 列表解析
    def _parse_list(self, html):
        """多种模板兜底：/voddetail/ → /detail/ 或 /vod/ → /index.php/vod/detail/id/"""
        for p in DETAIL_PATHS:
            items = self._parse_list_by(html, p)
            if items:
                return items
        return []

    def _parse_list_by(self, html, path):
        items, seen = [], set()
        html = html or ""
        # 片名常在 <a> 自身的 title 属性上，故 block 必须含开标签，不能只取标签内容
        for m in re.finditer(r'<a[^>]+href="([^"]*%s[^"]+)"[^>]*>' % path, html, re.S | re.I):
            href = m.group(1)
            open_tag = m.group(0)
            tail = html[m.end():m.end() + 1600]
            cut = tail.find("</a>")
            inner = tail[:cut] if cut >= 0 else tail.split("<a ")[0]
            block = open_tag + inner
            vid = self._pick(href, path.rstrip('/') + r'/([^/.?#]+)') or \
                self._pick(href, r'/id/(\d+)')
            if not vid or vid in seen:
                continue
            title = (self._pick(block, r'title="([^"]{1,80})"')
                     or self._pick(block, r'alt="([^"]{1,80})"')
                     or self._pick(block, r'class="[^"]*module-poster-item-title[^"]*"[^>]*>([^<]{1,80})<')
                     or self._pick(block, r'class="[^"]*module-item-title[^"]*"[^>]*>([^<]{1,80})<')
                     or self._pick(block, r'class="[^"]*vodlist_title[^"]*"[^>]*>([^<]{1,80})<')
                     or self._pick(block, r'<div[^>]*>([^<]{2,60})</div>'))
            # 封面各模板写法差异大：懒加载属性、内联 background-image、普通 src 都要认
            pic = (self._pick(block, r'(?:data-original|data-src|data-bg|data-background|data-lazy|'
                                     r'data-echo|data-url|src)="([^"]+\.(?:jpg|jpeg|png|webp|gif|avif)[^"]*)"')
                   or self._pick(block, r'url\(\s*[\'"]?([^\'")\s]+\.(?:jpg|jpeg|png|webp|gif)[^\'")\s]*)')
                   or self._pick(block, r'(?:data-original|data-src|data-bg|src)="([^"\s]+)"'))
            note = (self._pick(block, r'class="[^"]*module-item-note[^"]*"[^>]*>([^<]{0,40})<')
                    or self._pick(block, r'class="[^"]*module-item-text[^"]*"[^>]*>([^<]{0,40})<')
                    or self._pick(block, r'class="[^"]*vodlist_sub[^"]*"[^>]*>([^<]{0,40})<'))
            if not title:
                continue
            seen.add(vid)
            items.append({
                "vod_id": vid,
                "vod_name": title,
                "vod_pic": self._url(pic),
                "vod_remarks": note,
            })
        return items

    def _parse_cats(self, html):
        """分类：数字型 /vodshow/1-----------.html 与非数字型 /vodshow/xxx 都接。
        必须排掉分页链接 /vodshow/1--------2---.html，否则会把页码当成分类。"""
        cats, seen = [], set()
        for m in re.finditer(r'<a[^>]+href="([^"]*/(?:vodshow|vodtype|vodlist|type)/[^"]+)"[^>]*>([^<]{1,20})</a>',
                             html or "", re.I):
            href, name = m.group(1), m.group(2).strip()
            seg = self._pick(href, r'/(?:vodshow|vodtype|vodlist|type)/([^"/?]+)')
            tid = self._pick(seg, r'^([A-Za-z0-9_]{1,20})')
            if not tid or not name or tid in seen:
                continue
            if name in ("首页", "全部", "搜索", "留言", "排行", "更多"):
                continue
            # 纯数字名字 = 页码；id 后接 -数字- 的 URL = 分页
            if name.isdigit():
                continue
            if re.match(r'^%s-+\d+-+' % re.escape(tid), seg):
                continue
            seen.add(tid)
            cats.append({"type_id": tid, "type_name": name})
        # 有些模板导航写 ?type=2 而不是伪静态，与上面并行补充，不做互斥
        for m in re.finditer(r'<a[^>]+href="[^"]*[?&]type=(\d{1,6})"[^>]*>([^<]{1,20})</a>', html or "", re.I):
            tid, name = m.group(1), m.group(2).strip()
            if tid and name and not name.isdigit() and tid not in seen:
                seen.add(tid)
                cats.append({"type_id": tid, "type_name": name})
        for m in re.finditer(r'<a[^>]+data-id="([A-Za-z0-9_-]{1,20})"[^>]*>([^<]{1,20})</a>', html or "", re.I):
            tid, name = m.group(1), m.group(2).strip()
            if tid and name and not name.isdigit() and tid not in seen:
                seen.add(tid)
                cats.append({"type_id": tid, "type_name": name})
        return cats

    # ---------------------------------------------------------------- 首页/分类
    def homeContent(self, filter=False):
        cats, items = self._api_catalog()
        # 接口给的分类常常只有一级（或只回一个「推荐」），而站点导航里还有
        # 「臻彩视觉」这类非 maccms 栏目的入口，所以分类少时用首页导航补齐
        if len(cats) <= 2 or not items:
            html = self._http(self.host + "/")
            if html:
                cats = self._merge_cats(cats, self._parse_cats(html))
                if not items:
                    items = self._parse_list(html)
        if not items:
            items = self._api_latest()
        return {
            "class": cats,
            "filters": {},
            "list": items[:60],
        }

    @staticmethod
    def _merge_cats(base, extra):
        """按 type_id 去重合并，接口给的名字优先，导航补充接口没有的"""
        out, seen = [], set()
        for c in (base or []) + (extra or []):
            tid = str(c.get("type_id") or "")
            if not tid or tid in seen:
                continue
            seen.add(tid)
            out.append(c)
        return out

    def _api_latest(self):
        """首页列表：优先带封面的接口。
        vod/get_list 字段含 vod_pic；ac=list 的字段里没有图；
        ac=videolist 走 $field='*'，老新模板都有，是拿封面的通用兜底。"""
        data = self._api("vod/get_list", {"limit": 24, "offset": 0, "orderby": "time"}, "vget")
        if data:
            info = data.get("info") if isinstance(data.get("info"), dict) else {}
            items = self._norm(info.get("rows") or data.get("list"))
            if items:
                return items
        data = self._api("provide/vod", {"ac": "videolist", "pg": 1}, "prov_vl")
        if data:
            return self._norm(data.get("list"))
        return []

    def categoryContent(self, tid, pg, filter, extend=None):
        try:
            pg = int(pg or 1)
        except Exception:
            pg = 1
        pg = max(pg, 1)
        tid = str(tid or "").strip()

        got = self._api_cate(tid, pg)
        if got and got[0]:
            items, pc, total = got
            return {
                "page": pg,
                "pagecount": max(pc, pg),
                "limit": len(items),
                "total": total or len(items) * max(pc, pg),
                "list": items,
            }

        # HTML 兜底（仅老模板有效）：四种常见伪静态都试
        urls = [
            "%s/vodshow/%s--------%d---.html" % (self.host, tid, pg),
            "%s/vodshow/%s----------%d---.html" % (self.host, tid, pg),
            "%s/vodshow/%s-----------.html?page=%d" % (self.host, tid, pg),
            "%s/vodshow/%s/page/%d.html" % (self.host, tid, pg),
            "%s/index.php/vod/show/id/%s/page/%d.html" % (self.host, tid, pg),
            "%s/vodtype/%s-%d.html" % (self.host, tid, pg),
        ]
        items = []
        last_html = ""
        for u in urls:
            last_html = self._http(u)
            items = self._parse_list(last_html)
            if items:
                break
        pc = self._parse_pagecount(last_html, tid) or (9999 if items else 0)
        return {
            "page": pg,
            "pagecount": pc,
            "limit": len(items),
            "total": len(items) * pc if items else 0,
            "list": items,
        }

    def _parse_pagecount(self, html, tid):
        """从 HTML 分页推断总页数：data-page-total / 共N页 / 最大页码链接"""
        html = html or ""
        n = (self._pick(html, r'data-page-total="(\d+)"')
             or self._pick(html, r'data-page-mode="ajax"[^>]*data-page-total="(\d+)"')
             or self._pick(html, r'共\s*(\d+)\s*页'))
        if not n:
            nums = [int(x) for x in re.findall(r'%s-+(\d+)-+\.html' % re.escape(str(tid)), html)]
            n = max(nums) if nums else ""
        try:
            return int(n)
        except Exception:
            return 0

    # ---------------------------------------------------------------- 详情
    def detailContent(self, ids):
        vid = (ids[0] if isinstance(ids, (list, tuple)) else str(ids)).strip()
        if not vid:
            return {"list": []}

        # 1) JSON 接口详情：最省一次请求，播放组已就绪
        api_vid = vid
        if vid.startswith("http"):
            api_vid = self._pick(vid, r'/(?:voddetail|detail|vod)/([^/.?#]+)') or ""
        if api_vid:
            r = self._api_detail(api_vid)
            if r:
                row = self._row_from_api(r, api_vid)
                if row.get("vod_play_url"):
                    return {"list": [row]}

        # 2) HTML 详情
        if vid.startswith("http"):
            urls = [vid]
            vid = self._pick(vid, r'/(?:voddetail|detail|vod)/([^/.?#]+)') or vid
        else:
            vid = vid.split("|")[0]
            urls = [
                "%s/voddetail/%s.html" % (self.host, vid),
                "%s/detail/%s.html" % (self.host, vid),
                "%s/index.php/vod/detail/id/%s.html" % (self.host, vid),
            ]
        html = ""
        for u in urls:
            html = self._http(u)
            if html and ("play" in html or "module" in html):
                break

        title = (self._pick(html, r'<h1[^>]*>(.*?)</h1>')
                 or self._pick(html, r'<title>([^<]{1,80})</title>'))
        title = re.sub(r"<[^>]+>", "", title).strip()
        pic = self._pick(html, r'(?:og:image"\s+content|data-original|data-src|poster)="([^"]+)"')
        desc = (self._pick(html, r'class="[^"]*(?:module-info-introduction-content|vod_content|module-info-content)[^"]*"[^>]*>(.*?)</div>')
                or self._pick(html, r'<meta\s+name="description"\s+content="([^"]+)"'))
        desc = re.sub(r"<[^>]+>", "", desc or "").strip()

        plays = self._parse_plays(html)
        pans = self._parse_pans(html)

        play_from, play_url = [], []
        for name, eps in plays:
            if not eps:
                continue
            play_from.append(name)
            # 网页详情页的集名往往是 01/1/03/2 两套编号交错，同样要走整理
            play_url.append(self._norm_plays("#".join("%s$%s" % (n, u) for n, u in eps)))
        if pans:
            name, eps = self._pans_to_line(pans)
            if eps:
                play_from.append(name)
                play_url.append("#".join("%s$%s" % (n, u) for n, u in eps))

        row = {
            "vod_id": vid,
            "vod_name": title or vid,
            "vod_pic": self._url(pic),
            "vod_content": desc,
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
        }
        return {"list": [row]}

    def _row_from_api(self, r, vid):
        """采集接口返回的行 → TVBox detail 行，保留站方线路名与原始播放地址"""
        froms = str(r.get("vod_play_from") or "")
        urls = str(r.get("vod_play_url") or "")
        # vod/get_detail 通道：把 vod_play_list 还原成 $$$ 分组的播放串
        if not urls:
            fs, us = [], []
            for grp in (r.get("vod_play_list") or []):
                if not isinstance(grp, dict):
                    continue
                eps = []
                for e in (grp.get("urls") or []):
                    if not isinstance(e, dict):
                        continue
                    u = str(e.get("url") or "").strip()
                    if not u:
                        continue
                    n = str(e.get("name") or "").strip() or ("第%d集" % (len(eps) + 1))
                    eps.append("%s$%s" % (n, u))
                if eps:
                    fs.append(str(grp.get("from") or ("线路%d" % (len(fs) + 1))))
                    us.append("#".join(eps))
            if us:
                froms, urls = "$$$".join(fs), "$$$".join(us)
        # ac=list 把组名用逗号连，ac=detail/videolist 用 $$$ 连；这里统一成 $$$
        if froms and "$$$" not in froms and "," in froms:
            parts = [x.strip() for x in froms.split(",") if x.strip()]
            froms = "$$$".join(parts)
        if froms and urls and urls.count("$$$") != froms.count("$$$"):
            # 组数对不上就不动，交给 HTML 通道重算
            froms = froms if urls.count("$$$") == len(froms.split("$$$")) - 1 else ""
        # 站方网盘数据常见 "01$u1#1$u2#03$u3#2$u4" 这种两套编号交错的集名，
        # 客户端会原样显示成 01 1 03 2 05 3…，这里按集号排序并统一成「第N集」
        if urls:
            urls = "$$$".join(self._norm_plays(one) for one in urls.split("$$$"))
        pic = self._jstr(r, "vod_pic")
        return {
            "vod_id": self._jstr(r, "vod_id") or vid,
            "vod_name": self._jstr(r, "vod_name") or vid,
            "vod_pic": self._url(pic),
            "vod_content": re.sub(r"<[^>]+>", "", self._jstr(r, "vod_content", "vod_blurb") or "").strip(),
            "vod_play_from": froms,
            "vod_play_url": urls,
        }

    @staticmethod
    def _norm_plays(seg):
        """整理一组播放串：按集号稳定排序、集名统一为「第N集」、同集同址去重。
        没有集号的条目（预告/花絮）保留原名排在最后，不丢弃任何地址。"""
        items = []
        for part in (seg or "").split("#"):
            part = part.strip()
            if not part:
                continue
            if "$" in part:
                name, url = part.split("$", 1)
            else:
                name, url = "", part
            name, url = name.strip(), url.strip()
            if not url:
                continue
            num = None
            # 只认「纯数字或数字+集/话/期」且落在 1–2000 的集名，
            # 避免把 2026 这类年份、4K 这类画质标记误当集号
            if re.fullmatch(r'(?:第)?\s*0*\d{1,4}\s*(?:集|话|期)?', name):
                cand = int(re.search(r'\d+', name).group(0))
                if 1 <= cand <= 2000:
                    num = cand
            items.append((num, name, url))
        items.sort(key=lambda x: (x[0] is None, x[0] if x[0] is not None else 0))
        out, seen, dup = [], set(), {}
        # 同一集站在网盘站常有多个来源（如 01=夸克、1=百度），
        # 只靠名字分不清，用 ①②③ 后缀区分，避免出现两个一模一样的「第1集」
        marks = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
        for num, name, url in items:
            if (num, url) in seen:
                continue
            seen.add((num, url))
            label = ("第%d集" % num) if num is not None else (name or "正片")
            if num is not None:
                dup[num] = dup.get(num, 0) + 1
                n = dup[num]
                if n > 1:
                    label += marks[n - 2] if n - 2 < len(marks) else ("(%d)" % n)
            out.append("%s$%s" % (label, url))
        return "#".join(out)

    def _parse_plays(self, html):
        """maccms 播放列表：按每个 module-play-list 块切分，块内取 /vodplay/ 链接"""
        html = html or ""
        names = [re.sub(r"<[^>]+>", "", b).strip()
                 for b in re.findall(r'<div[^>]*class="[^"]*module-tab-item[^"]*"[^>]*>(.*?)</div>', html, re.S)
                 if re.sub(r"<[^>]+>", "", b).strip()]
        marks = [m.start() for m in re.finditer(r'class="[^"]*module-play-list[^"]*"', html)]
        if not marks:
            marks = [m.start() for m in re.finditer(r'class="[^"]*module-playlist[^"]*"', html)]
        bounds = marks + [len(html)]
        out = []
        for i, st in enumerate(marks):
            seg = html[st:bounds[i + 1]]
            for stop in ("module-info", "module-tab"):
                j = seg.find(stop, 10)
                if j > 0:
                    seg = seg[:j]
            eps = []
            for m in re.finditer(r'<a[^>]+href="([^"]*(?:/vodplay/|/play/)[^"]*)"[^>]*>([^<]{1,40})</a>', seg, re.I):
                eps.append((m.group(2).strip(), self._url(m.group(1))))
            if eps:
                out.append((names[i] if i < len(names) else ("线路%d" % (i + 1)), eps))
        return out

    def _parse_pans(self, html):
        found = []
        for m in PAN_RE.finditer(html or ""):
            u = m.group(0).rstrip("\"'<>,.;")
            if u not in found:
                found.append(u)
        res = []
        for key, name in PAN_LIST:
            for u in found:
                if key == "ali" and ("aliyundrive" in u or "alipan" in u):
                    res.append((name, u))
                elif key == "123" and "123pan" in u:
                    res.append((name, u))
                elif key == "tianyi" and "189.cn" in u:
                    res.append((name, u))
                elif key == "guangya" and "guangyapan" in u:
                    res.append((name, u))
                elif key in u:
                    res.append((name, u))
        return res

    def _pans_to_line(self, pans):
        eps = [("%s#%d" % (pan, idx + 1), urllib.parse.quote(u, safe=":/?&=%.~-"))
               for idx, (pan, u) in enumerate(pans)]
        return "网盘", eps

    # ---------------------------------------------------------------- 搜索
    def searchContent(self, key, quick=False, pg="1"):
        key = (key or "").strip()
        if not key:
            return {"list": []}
        try:
            page = int(pg or 1)
        except Exception:
            page = 1
        page = max(page, 1)

        items = self._api_search(key, page)
        if items:
            return {"list": items}

        kw = urllib.parse.quote(key)
        urls = [
            "%s/vodsearch/%s----------%d---.html" % (self.host, kw, page),
            "%s/vodsearch/%s-------------.html" % (self.host, kw),
            "%s/index.php/vod/search/wd/%s.html" % (self.host, kw),
            "%s/index.php/vod/search.html?wd=%s" % (self.host, kw),
            "%s/?s=%s" % (self.host, kw),
        ]
        for u in urls:
            items = self._parse_list(self._http(u))
            if items:
                return {"list": items}
        # 兜底：参数式搜索建议接口
        html = self._http("%s/index.php/ajax/suggest?mid=1&wd=%s" % (self.host, kw))
        items = []
        try:
            data = json.loads(html or "{}")
            for it in (data.get("list") or []):
                items.append({
                    "vod_id": str(it.get("id") or it.get("vod_id") or ""),
                    "vod_name": it.get("name") or it.get("vod_name") or "",
                    "vod_pic": self._url(it.get("pic") or ""),
                    "vod_remarks": "",
                })
        except Exception:
            items = []
        return {"list": items}

    # ---------------------------------------------------------------- 播放
    def playerContent(self, flag, id, vipFlags=None):
        url = urllib.parse.unquote(id or "").strip()
        if not url:
            return {"parse": 0, "url": ""}
        # 站方有时给相对地址（/vodplay/...），先补成绝对地址再去取
        if not url.startswith("http"):
            url = self._url(url)
        # 已经是视频直链或图片之外的可播地址，直接交出去
        if VIDEO_RE.search(url):
            return {"parse": 0, "url": url, "header": {"User-Agent": self.ua}}
        # 网盘分享页：本身没有视频流，交给客户端网盘模块，不要再套解析接口
        if PAN_RE.search(url):
            return {"parse": 0, "url": url, "header": {"User-Agent": self.ua}}
        # 播放页（/vodplay/xxx.html 之类）：必须进去取真实地址，否则客户端会报
        # 「播放地址解析失败」——这是把 HTML 页面当视频地址的后果
        real = self._resolve_play(url)
        if real:
            return real
        return {"parse": int(self.parse_flag or 1), "url": url, "jx": 0}

    def _resolve_play(self, url):
        """请求播放页，取出真实播放地址。
        苹果CMS 标准把地址放在 player_aaaa 里（url/from/encrypt），
        取不到时再退回页面正文里的 m3u8/mp4 或网盘链接。"""
        html = self._http(url, referer=url)
        if not html:
            return None
        m = (re.search(r'player_aaaa\s*=\s*(\{.*?\})\s*;?\s*</script>', html, re.S)
             or re.search(r'player_aaaa\s*=\s*(\{.*?\})\s*[,;]', html, re.S)
             or re.search(r'player_aaaa\s*=\s*(\{.*\})', html, re.S))
        if m:
            try:
                data = json.loads(m.group(1))
            except Exception:
                data = None
            if isinstance(data, dict):
                real = str(data.get("url") or "").strip()
                frm = str(data.get("from") or "").strip()
                # encrypt=1 时 url 是加密串，直接交出去没有意义
                if real and not int(data.get("encrypt") or 0):
                    return self._play_result(real, frm)
        m = re.search(r'https?://[^\s"\'<>]+\.(?:m3u8|mp4|flv)(?:\?[^\s"\'<>]*)?', html)
        if m:
            return {"parse": 0, "url": m.group(0),
                    "header": {"User-Agent": self.ua, "Referer": url}}
        m = PAN_RE.search(html)
        if m:
            return {"parse": 0, "url": m.group(0).rstrip("\"'<>,.;"),
                    "header": {"User-Agent": self.ua}}
        return None

    def _play_result(self, real, frm=""):
        """把取到的地址归一成客户端能播的形式"""
        real = real.strip()
        if real.startswith("//"):
            real = "https:" + real
        if VIDEO_RE.search(real) or PAN_RE.search(real):
            return {"parse": 0, "url": real,
                    "header": {"User-Agent": self.ua}}
        # 剩下的是解析接口地址（如 https://jx.xx/?url=），让客户端再解析一次
        return {"parse": int(self.parse_flag or 1), "url": real, "jx": 0}