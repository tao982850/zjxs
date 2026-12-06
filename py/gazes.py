# coding=utf-8
# 注视影视（GAZE / gazes.top）TVBox / FongMi（影视系）Python Spider
#
# 能力说明（与站点现状一致）：
#   1. 首页「热门和推荐」、精选片单（49 个）、片单内容、播放页详情均为服务端渲染，可直接抓取；
#   2. /filter（分类浏览与搜索）由站点 CAP「访问验证」保护，纯 HTTP 取不到，搜索改为本地索引降级；
#   3. 播放页的剧集/线路与取流地址由页面内加密签名接口动态生成，插件不做签名重放，
#      播放键返回播放页地址并置 parse=1，交客户端解析器 / WebView 打开，由站点自身页面取流。
#
# 仅使用标准库，避免宿主缺 requests/bs4 时加载失败。

import gzip
import html as html_mod
import json
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    # dr_py 运行环境提供 Spider 基类；本地直接运行时退回 object，便于离线回归测试
    from base.spider import Spider as BaseSpider
except Exception:
    BaseSpider = object

SITE = "https://gazes.top"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
    # 站点整页约 240KB，移动网络下不压缩极易超时，显式要 gzip 并由 _http 自行解压
    "Accept-Encoding": "gzip",
    "Referer": SITE + "/",
}

# 同站域名池（站点自身的跳转脚本里列出），主域名不可用时自动轮换
DOMAINS = ["https://gazes.top", "https://gaze.host", "https://gazes.site",
           "https://gazes.store", "https://gaze.red"]

_LAST_ERROR = ""

_CARD_RE = re.compile(r"<article class=\"sH[^\"]*\">(.*?)</article>", re.S)
_ALBUM_RE = re.compile(r"data-album-trigger[^>]*?data-aid=\"(\d+)\"[^>]*?data-title=\"([^\"]*)\"", re.S)
_CID_RE = re.compile(r"([0-9a-f]{32})")

# 部分宿主（含 Windows/Android 精简运行环境）缺中间 CA 会导致 HTTPS 证书校验失败。
# 仅针对公开页面取数，校验失败时回退到不校验证书，并在进程内记住该状态避免重复握手。
_TLS_INSECURE = False
_TLS_CTX = None


def _insecure_ctx():
    """惰性创建不校验证书的 SSLContext。

    部分 Android Python（含电视端精简运行时）在模块导入阶段访问 CA 目录会直接失败，
    这里推迟到首次需要时才创建，避免整个蜘蛛在加载阶段就崩掉。
    """
    global _TLS_CTX
    if _TLS_CTX is None:
        try:
            ctx = ssl.create_default_context()
        except Exception:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        _TLS_CTX = ctx
    return _TLS_CTX


def _open(req, timeout):
    global _TLS_INSECURE
    if _TLS_INSECURE:
        return urllib.request.urlopen(req, timeout=timeout, context=_insecure_ctx())
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", None)
        if isinstance(reason, ssl.SSLError) or "CERTIFICATE_VERIFY_FAILED" in str(exc):
            _TLS_INSECURE = True
            return urllib.request.urlopen(req, timeout=timeout, context=_insecure_ctx())
        raise


def _http(url, data=None, timeout=8, headers=None, tries=2):
    """返回 (text, status)。

    本站 URL 在主域名失败时按域名池轮换，但最多尝试 tries 个域名，
    且每次请求都受整体预算约束，避免电视端弱网时 5 个域名各等 15 秒、界面长时间转圈。
    """
    global _LAST_ERROR
    site_url = url.startswith(SITE)
    tries = max(1, int(tries or 1))
    deadline = time.time() + float(timeout) * tries
    result = ("", 0)
    for base in (DOMAINS[:tries] if site_url else DOMAINS[:1]):
        left = deadline - time.time()
        if left <= 0.5:
            _LAST_ERROR = "请求超时"
            break
        cand = url.replace(SITE, base, 1) if site_url else url
        hdrs = dict(HEADERS)
        if headers:
            hdrs.update(headers)
        req = urllib.request.Request(cand, data=data, headers=hdrs)
        host = cand.split("//")[-1].split("/")[0]
        try:
            with _open(req, min(float(timeout), left)) as resp:
                raw = resp.read()
                if "gzip" in (resp.headers.get("Content-Encoding") or "").lower():
                    try:
                        raw = gzip.decompress(raw)
                    except Exception:
                        pass
                charset = resp.headers.get_content_charset() or "utf-8"
                text = raw.decode(charset, "ignore")
                status = getattr(resp, "status", 200)
                if status in (200, 206):
                    return text, status
                result = (text[:2000], status)
                _LAST_ERROR = host + " HTTP " + str(status)
        except Exception as exc:
            result = ("", 0)
            _LAST_ERROR = host + " " + type(exc).__name__
    return result


def _is_cap(text):
    # 站点 CAP 验证页固定标题为「访问验证」；播放页也会预加载 cap.js，不能用组件名判定
    return "<title>访问验证</title>" in text


def _clean(text):
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    text = html_mod.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _cid(value):
    m = _CID_RE.search(value or "")
    return m.group(1) if m else ""


def _vod(cid, title, cover="", remarks="", content="", year="", area="", kind=""):
    return {
        "vod_id": cid,
        "vod_name": title,
        "vod_pic": cover,
        "vod_year": str(year or ""),
        "vod_area": str(area or ""),
        "vod_remarks": str(remarks or ""),
        "vod_content": str(content or ""),
        "vod_play_from": "GAZE",
        "vod_play_url": "正片$" + SITE + "/play/" + cid,
        "vod_tag": str(kind or ""),
    }


class Spider(BaseSpider):
    # ---- dr_py 展示层配置（指南强制项）----
    name = "注视影视"
    base_url = SITE
    site_url = SITE
    class_name = []
    class_url = []

    _home_cache = None
    _home_time = 0.0
    _album_cache = {}
    _album_time = 0.0
    _detail_cache = {}
    _cards_index = {}
    _index_time = 0.0

    def __init__(self, *args, **kwargs):
        try:
            super().__init__()
        except Exception:
            pass
        self.extend = ""

    def init(self, extend="", *args, **kwargs):
        try:
            super().init(extend)
        except Exception:
            pass
        self.extend = extend if isinstance(extend, str) else ""

    # ------------------------------------------------------------------ 首页
    def _load_home(self, force=False):
        now = time.time()
        if not force and self._home_cache is not None and now - self._home_time < 600:
            return self._home_cache
        text, status = _http(SITE + "/", timeout=6, tries=2)
        if status not in (200, 206) or _is_cap(text):
            return self._home_cache if self._home_cache is not None else ""
        self._home_cache = text
        self._home_time = now
        return text

    def _parse_cards(self, text):
        cards = []
        seen = set()
        for block in _CARD_RE.findall(text or ""):
            m = re.search(r"href=\"play/([0-9a-f]{32})\"", block)
            if not m:
                continue
            cid = m.group(1)
            if cid in seen:
                continue
            seen.add(cid)
            label = re.search(r"aria-label=\"播放 ([^\"]*)\"", block)
            title = html_mod.unescape(label.group(1)).strip() if label else ""
            if not title:
                alt = re.search(r"data-src=\"[^\"]+\"[^>]*?alt=\"([^\"]*)\"", block)
                title = html_mod.unescape(alt.group(1)).strip() if alt else ""
            cover = re.search(r"data-src=\"([^\"]+)\"", block)
            grade = re.search(r"badge-default\">\s*豆瓣\s*([0-9.]+)", block)
            kind = re.search(r"badge-danger\">([^<]+)<", block)
            notes = []
            if grade:
                notes.append("豆瓣 " + grade.group(1))
            if kind:
                notes.append(_clean(kind.group(1)))
            cards.append(_vod(cid,
                              title,
                              cover.group(1) if cover else "",
                              " · ".join(notes),
                              kind=_clean(kind.group(1)) if kind else ""))
        return cards

    def _load_albums(self, force=False):
        now = time.time()
        if not force and self._album_cache and now - self._album_time < 3600:
            return self._album_cache
        text, status = _http(SITE + "/collections", timeout=4, tries=2)
        if status != 200 or _is_cap(text):
            return self._album_cache or {}
        albums = {}
        for aid, title in _ALBUM_RE.findall(text):
            title = html_mod.unescape(title).strip()
            if aid and title and aid not in albums:
                albums[aid] = title
        if albums:
            self._album_cache = albums
            self._album_time = now
        return self._album_cache or {}

    def homeContent(self, filter=False, *args, **kwargs):
        # FongMi（影视系）首页只读取 homeContent 返回的 list，不会回退 homeVideoContent。
        # 首页与分类并行抓取，并把等待时间压在上限内；失败也返回诊断卡，避免界面一直转圈。
        preload = threading.Thread(target=self._load_home)
        preload.daemon = True
        preload.start()
        albums = self._load_albums()
        classes = [{"type_id": aid, "type_name": name}
                   for aid, name in albums.items()]
        if not classes:
            classes = [{"type_id": "1", "type_name": "精选片单"}]
        preload.join(timeout=8)
        cards = self._parse_cards(self._home_cache or "")
        if not cards:
            for aid in list(albums.keys())[:1]:
                cards = self._load_album_items(aid, timeout=4, tries=1)
                if cards:
                    break
        if not cards:
            cards = [self._diag_vod()]
        return {"class": classes, "filters": {}, "list": cards}

    def homeVideoContent(self, *args, **kwargs):
        # TVBox 兼容入口：部分宿主在 homeContent.list 为空时才会调用它
        return {"list": self._home_cards()}

    def _home_cards(self, albums=None):
        cards = self._parse_cards(self._load_home())
        if not cards:
            # 首页抓取失败时用首个片单兜底，避免界面空白转圈
            if albums is None:
                albums = self._load_albums()
            for aid in list(albums.keys())[:1]:
                cards = self._load_album_items(aid, timeout=4, tries=1)
                if cards:
                    break
        if not cards:
            # 仍然没有数据时给一张诊断卡片，方便在电视盒/手机上直接看到失败原因
            cards = [self._diag_vod()]
        return cards

    def _diag_vod(self):
        err = _LAST_ERROR or "无返回"
        return {
            "vod_id": "diag",
            "vod_name": "[诊断] 首页加载失败：" + err,
            "vod_pic": "",
            "vod_year": "",
            "vod_area": "",
            "vod_remarks": err,
            "vod_content": "",
            "vod_play_from": "GAZE",
            "vod_play_url": "诊断$" + SITE + "/",
            "vod_tag": "diag",
        }

    def homeVod(self, *args, **kwargs):
        return self.homeVideoContent()

    # ------------------------------------------------------------------ 分类
    def _load_album_items(self, aid, timeout=6, tries=2):
        key = str(aid)
        now = time.time()
        cached = self._album_cache_items_get(key)
        if cached is not None:
            return cached
        body = urllib.parse.urlencode({"aid": key}).encode("utf-8")
        text, status = _http(SITE + "/aitem", data=body, timeout=timeout, tries=tries)
        if status != 200 or not text or _is_cap(text):
            return []
        try:
            data = json.loads(text)
        except Exception:
            return []
        items = data.get("aitem") if isinstance(data, dict) else None
        if not isinstance(items, list):
            return []
        cards = []
        for it in items:
            if not isinstance(it, dict):
                continue
            cid = _cid(str(it.get("cid") or ""))
            if not cid:
                continue
            grade = str(it.get("grade") or "").strip()
            forms = str(it.get("forms") or "").strip()
            notes = []
            if grade:
                notes.append("豆瓣 " + grade)
            if forms:
                notes.append(forms)
            cards.append(_vod(cid,
                              str(it.get("title") or "").strip(),
                              str(it.get("cover_img") or "").strip(),
                              " · ".join(notes),
                              kind=forms))
        self.__class__._album_cache_items_set(key, cards, now)
        return cards

    @classmethod
    def _album_cache_items_get(cls, key):
        entry = cls._album_cache.get("__items__")
        if isinstance(entry, dict) and key in entry:
            cards, ts = entry[key]
            if time.time() - ts < 3600:
                return cards
        return None

    @classmethod
    def _album_cache_items_set(cls, key, cards, ts):
        entry = cls._album_cache.get("__items__")
        if not isinstance(entry, dict):
            entry = {}
        entry[key] = (cards, ts)
        cls._album_cache["__items__"] = entry

    def categoryContent(self, tid, pg=1, filter=False, extend=None, *args, **kwargs):
        cards = self._load_album_items(tid)
        total = len(cards)
        return {
            "page": 1,
            "pagecount": 1,
            "limit": total,
            "total": total,
            "list": cards,
        }

    # ------------------------------------------------------------------ 详情
    def _parse_detail(self, text):
        name = ""
        m = re.search(r"itemprop=\"name\"[^>]*>(.*?)</h1>", text, re.S)
        if m:
            name = _clean(m.group(1))
        if not name:
            m = re.search(r"<meta property=\"og:title\" content=\"([^\"]*)\"", text)
            if m:
                name = _clean(html_mod.unescape(m.group(1)).split(" - ")[0])
        cover = ""
        m = re.search(r"itemprop=\"image\"[^>]*src=\"([^\"]+)\"", text)
        if m:
            cover = m.group(1)
        if not cover:
            m = re.search(r"<meta property=\"og:image\" content=\"([^\"]+)\"", text)
            if m:
                cover = m.group(1)
        desc = ""
        m = re.search(r"itemprop=\"description\">(.*?)</p>", text, re.S)
        if m:
            desc = _clean(m.group(1))
        if not desc:
            m = re.search(r"<meta name=\"description\" content=\"([^\"]*)\"", text)
            if m:
                desc = _clean(html_mod.unescape(m.group(1)))

        grade = ""
        anchor = text.find("itemprop=\"name\"")
        scope = text[anchor:anchor + 4000] if anchor > 0 else text[:4000]
        m = re.search(r"豆瓣\s*([0-9.]+)", scope)
        if m:
            grade = m.group(1)
        genres = [_clean(x) for x in re.findall(r"/filter\?genre=\d+\"[^>]*>([^<]+)<", text)]
        form = [_clean(x) for x in re.findall(r"/filter\?mform=\d+\"[^>]*>([^<]+)<", text)]
        area = [_clean(x) for x in re.findall(r"/filter\?mcountry=\d+\"[^>]*>([^<]+)<", text)]
        years = re.findall(r"/filter\?years=(\d{4})", text)
        imdb = ""
        m = re.search(r"IMDb\s*(tt\d+)", text)
        if m:
            imdb = m.group(1)

        notes = []
        if grade:
            notes.append("豆瓣 " + grade)
        notes.extend(form)
        if years:
            notes.append(years[0])
        return {
            "name": name,
            "cover": cover,
            "desc": desc,
            "grade": grade,
            "genres": [g for g in genres if g],
            "forms": [f for f in form if f],
            "areas": [a for a in area if a],
            "year": years[0] if years else "",
            "imdb": imdb,
            "remarks": " · ".join(notes),
        }

    def detailContent(self, ids, *args, **kwargs):
        if isinstance(ids, (list, tuple)):
            raw = ids[0] if ids else ""
        else:
            raw = ids
        cid = _cid(str(raw or ""))
        if not cid:
            return {"list": [self._diag_vod()]}
        now = time.time()
        cached = self._detail_cache.get(cid)
        if cached and now - cached[0] < 300:
            return {"list": [dict(cached[1])]}
        text, status = _http(SITE + "/play/" + cid, timeout=12)
        if status != 200 or _is_cap(text):
            return {"list": []}
        info = self._parse_detail(text)
        content = info["desc"]
        if info["imdb"]:
            content = (content + "\n" + "IMDb " + info["imdb"]).strip()
        extra = []
        if info["genres"]:
            extra.append("类型：" + "/".join(info["genres"]))
        if info["areas"]:
            extra.append("地区：" + "/".join(info["areas"]))
        if info["year"]:
            extra.append("年份：" + info["year"])
        if extra:
            content = ("\n".join(extra) + "\n" + content).strip()
        # 多线路：用站点域名池给同一影片生成多条播放线路，
        # 某个域名被墙或超时时可在详情页直接切换线路重试。
        play_from = []
        play_url = []
        for index, base in enumerate(DOMAINS):
            if not base:
                continue
            play_from.append("GAZE" if index == 0 else "GAZE-" + str(index + 1))
            play_url.append("正片$" + base + "/play/" + cid)
        vod = {
            "vod_id": cid,
            "vod_name": info["name"],
            "vod_pic": info["cover"],
            "vod_year": info["year"],
            "vod_area": "/".join(info["areas"]),
            "vod_remarks": info["remarks"],
            "vod_content": content,
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
            "vod_tag": "",
        }
        self._detail_cache[cid] = (now, dict(vod))
        return {"list": [vod]}

    # ------------------------------------------------------------------ 搜索
    def searchContent(self, key, quick=False, *args, **kwargs):
        key = (key or "").strip()
        if not key:
            return {"list": []}
        # 站点 /filter?search= 受 CAP 访问验证保护，先尝试直取，失败则走本地索引
        url = SITE + "/filter?search=" + urllib.parse.quote(key)
        text, status = _http(url, timeout=10)
        if status == 200 and text and not _is_cap(text):
            cards = self._parse_cards(text)
            if cards:
                return {"list": cards}
        return {"list": self._search_local(key)}

    def _search_local(self, key):
        now = time.time()
        if now - self._index_time > 1800 or not self._cards_index:
            self._build_index()
        lowered = key.lower()
        hits = []
        for cid, card in self._cards_index.items():
            title = (card.get("vod_name") or "").lower()
            if lowered in title or (title and title in lowered):
                hits.append(dict(card))
            if len(hits) >= 60:
                break
        return hits

    def _build_index(self):
        started = time.time()
        cards = self._parse_cards(self._load_home())
        index = {}
        for card in cards:
            index[card["vod_id"]] = card
        # 片单内容只在搜索需要时抽取，限制数量与总耗时，避免搜索超时
        budget_end = started + 9.0
        for aid in list(self._load_albums().keys())[:24]:
            if time.time() > budget_end:
                break
            for card in self._load_album_items(aid):
                index.setdefault(card["vod_id"], card)
        self.__class__._cards_index = index
        self.__class__._index_time = time.time()

    # ------------------------------------------------------------------ 播放
    def playerContent(self, flag, id, vipFlags=None, *args, **kwargs):
        cid = _cid(str(id or ""))
        url = str(id or "")
        if not url.startswith("http"):
            url = SITE + "/play/" + (cid or url)
        # parse=1：交客户端解析器 / 内置 WebView 打开播放页，由站点自身页面完成取流
        return {
            "parse": 1,
            "url": url,
            "header": {"User-Agent": UA, "Referer": SITE + "/"},
        }