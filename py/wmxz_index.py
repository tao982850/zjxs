# -*- coding: utf-8 -*-
# =====================================================================
# 无名小卒（https://wmxz.click）网盘索引源 —— 蜂蜜影视 5.9.0 / TVBox 系 py 源
#
# 参考 jar 内「勾勾点4K」(com.github.catvod.spider.JjSou4K) 的做法：
#   站内搜索拿到「分享链接 + stoken」→ 按网盘类型取文件列表 → 生成分集 →
#   播放时再取真实播放地址（jar 里走 PanQuark / PanUC 的 CK 解析）。
# 本站点没有「服务端转存」接口（只有磁力转存），所以分集与直链都在脚本内完成。
#
# JSON 配置里这样挂（放在 sites 数组）：
#   {"key":"wmxz","name":"无名小卒","type":3,"api":"./py/wmxz.py",
#    "searchable":1,"quickSearch":1,"filterable":1,"timeout":40}
# 可选 ext：
#   {"site":"https://wmxz.click","timeout":15,"max_line":3,"parse":""}
#     site    站点根地址（默认 https://wmxz.click）
#     timeout 单次请求超时秒（默认 15）
#     max_line 详情页最多解析多少条资源的分集（默认 3，越大越慢）
#     parse   自定义解析接口模板，{url}=分享链接，{name}=文件名，例如
#             "https://自己的解析/api?url={url}"，填了优先走它取直链
#
# 已实测（本机 Python 3.13 直连站点）：
#   - 分类榜单 /api/tool/ranking（电影/电视剧/动漫/综艺/短剧）
#   - 热搜词 /api/other/get_hot_keywords
#   - 搜索 SSE /api/other/web_search（夸克 12/12、百度 8/12 可解密）
#   - 资源链接解密 /api/other/save_url
#   - 夸克分享 token + detail 免登录可读文件列表与分集
# 未实测（缺真实账号，需你在电视上验）：
#   - 夸克网盘 CK 直链（/sdcard/TVBox/quark_cookie.txt 存在时才会走）
#   - 播放器直接播 pan.quark.cn 分享链接（取决于蜂蜜影视是否已登录夸克网盘）
# =====================================================================

import sys
import json
import time
import ssl
import base64
import random
import urllib.parse
import urllib.request

try:
    from base.spider import Spider as BaseSpider
except Exception:
    class BaseSpider(object):
        def init(self, extend=""):
            pass

try:
    from concurrent.futures import ThreadPoolExecutor
except Exception:
    ThreadPoolExecutor = None

SITE = "https://wmxz.click"

UA_PC = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
         "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")
UA_QK = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
         "(KHTML, like Gecko) quark-cloud-drive/3.0.1 Chrome/100.0.4896.160 "
         "Electron/18.3.5.12-a038f7b798 Safari/537.36 Channel/pckk_other_ch")

_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE

# 站点 is_type -> (显示名, 夸克风格网盘键)
PAN_TYPES = {
    0: ("夸克", "quark"),
    1: ("阿里", "ali"),
    2: ("百度", "baidu"),
    3: ("UC", "uc"),
    4: ("迅雷", "xunlei"),
    6: ("115", "115"),
    7: ("天翼", "tianyi"),
    11: ("磁力", "magnet"),
}

# 首页/分类用的站点频道（榜单接口 channel 取值）
CHANNELS = [
    ("电影", "电影"),
    ("电视剧", "电视剧"),
    ("动漫", "动漫"),
    ("综艺", "综艺"),
    ("短剧", "短剧"),
]

# 夸克 CK 文件候选（与 jar 的读取习惯一致）
CK_FILES = [
    "quark_cookie.txt", "quarkck.txt", "quark_cookie", "夸克ck.txt",
    "quark.txt", "夸克.txt",
]
CK_DIRS = [
    "/sdcard/TVBox", "/storage/emulated/0/TVBox",
    "/storage/emulated/0/Download/TVBox", "/sdcard/Download/TVBox",
    "/storage/emulated/0", "/sdcard",
]


def log(*a):
    try:
        print("[wmxz]", " ".join(str(x)[:300] for x in a))
    except Exception:
        pass


def b64e(obj):
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def b64d(text):
    try:
        s = str(text or "").strip()
        s += "=" * (-len(s) % 4)
        return json.loads(base64.urlsafe_b64decode(s.encode("ascii")).decode("utf-8"))
    except Exception:
        return {}


def is_video(name):
    n = (name or "").lower()
    for ext in (".mp4", ".mkv", ".ts", ".avi", ".mov", ".flv", ".wmv", ".m4v", ".rmvb", ".webm"):
        if n.endswith(ext):
            return True
    return False


def ep_num(name):
    """从文件名里抽集数，用于排序（第12集 / 12 / 12-4K / E12 / S01E02）。"""
    n = (name or "")
    import re
    m = re.search(r"[Ss]\d{1,2}[Ee](\d{1,3})", n)
    if m:
        return int(m.group(1))
    m = re.search(r"第\s*(\d{1,4})\s*[集话期]", n)
    if m:
        return int(m.group(1))
    m = re.search(r"(?<!\d)(\d{1,4})(?!\d)", n)
    if m:
        return int(m.group(1))
    return 9999


def clean_title(t):
    t = (t or "").replace("\r", " ").replace("\n", " ").strip()
    # 去掉常见装饰符号，留文字
    for ch in ("🎬", "🚩", "🅰️", "🌈", "🏆", "🔥", "📺", "💩", "🍄", "🌸", "🧲"):
        t = t.replace(ch, "")
    return " ".join(t.split())[:120] or "无名小卒资源"


def season_tag(path):
    """从目录链里取「第X季」，没有就空串。"""
    import re
    m = re.search(r"第[一二三四五六七八九十0-9]+季", path or "")
    return m.group(0) if m else ""


def quality_score(v):
    """同一集合多个版本时挑最好的：4K/杜比视界/HEVC 优先，其次文件大小。"""
    s = (str(v.get("_dir") or "") + " " + str(v.get("file_name") or "")).lower()
    score = 0
    if "4k" in s or "2160" in s:
        score += 4
    if "dv" in s or "杜比视界" in s:
        score += 2
    if "h265" in s or "hevc" in s:
        score += 1
    if "1080" in s:
        score += 1
    try:
        score += min(int(v.get("size") or 0) // (2 * 1024 ** 3), 2)
    except Exception:
        pass
    return score


def dedup_episodes(videos):
    """按「季 + 集数」去重，保留画质最好的一份（225 集压到实际集数）。"""
    seen, order = {}, []
    for v in videos:
        key = (season_tag(str(v.get("_dir") or "")), ep_num(v.get("file_name")))
        if key not in seen:
            seen[key] = v
            order.append(key)
        elif quality_score(v) > quality_score(seen[key]):
            seen[key] = v
    return [seen[k] for k in order]


def ep_label(v, idx):
    """分集名：多层目录时带上「第X季」前缀，避免两季的 01 重名。"""
    name = str(v.get("file_name") or "第%d集" % (idx + 1))
    base = clean_title(name)
    st = season_tag(str(v.get("_dir") or ""))
    return (st + "-" + base) if st else base


class Spider(BaseSpider):
    def __init__(self):
        self.site = SITE
        self.timeout = 15
        self.max_line = 3
        self.parse_tpl = ""
        self._ck_cache = None

    # ------------------------------------------------------------------
    # 初始化
    # ------------------------------------------------------------------
    def getName(self):
        return "无名小卒"

    def init(self, extend=""):
        cfg = {}
        if isinstance(extend, dict):
            cfg = extend
        elif isinstance(extend, str) and extend.strip().startswith("{"):
            try:
                cfg = json.loads(extend)
            except Exception:
                cfg = {}
        host = str(cfg.get("site") or "").strip().rstrip("/")
        if host.startswith("http"):
            self.site = host
        try:
            t = int(cfg.get("timeout") or 0)
            if t > 0:
                self.timeout = min(max(t, 5), 40)
        except Exception:
            pass
        try:
            m = int(cfg.get("max_line") or 0)
            if m > 0:
                self.max_line = min(m, 8)
        except Exception:
            pass
        self.parse_tpl = str(cfg.get("parse") or "").strip()
        return None

    # ------------------------------------------------------------------
    # 基础请求
    # ------------------------------------------------------------------
    def _headers(self, extra=None, referer=None):
        h = {
            "User-Agent": UA_PC,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Referer": (referer or (self.site + "/")),
        }
        if extra:
            h.update(extra)
        return h

    def _get(self, url, referer=None, timeout=None, headers=None):
        req = urllib.request.Request(url, headers=self._headers(headers, referer))
        last = None
        for _ in range(2):
            try:
                resp = urllib.request.urlopen(req, timeout=timeout or self.timeout, context=_CTX)
                return resp.read().decode("utf-8", "ignore")
            except Exception as e:
                last = e
                time.sleep(0.4)
        raise last if last else RuntimeError("get failed")

    def _post(self, url, data, referer=None, timeout=None, headers=None):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        h = self._headers({"Content-Type": "application/json;charset=UTF-8"}, referer)
        if headers:
            h.update(headers)
        req = urllib.request.Request(url, data=body, headers=h, method="POST")
        last = None
        for _ in range(2):
            try:
                resp = urllib.request.urlopen(req, timeout=timeout or self.timeout, context=_CTX)
                return resp.read().decode("utf-8", "ignore")
            except Exception as e:
                last = e
                time.sleep(0.4)
        raise last if last else RuntimeError("post failed")

    def _json(self, url, referer=None):
        try:
            return json.loads(self._get(url, referer))
        except Exception as e:
            log("json fail", url[:90], e)
            return {}

    # ------------------------------------------------------------------
    # 站点接口
    # ------------------------------------------------------------------
    def _hot_words(self, limit=10):
        j = self._json("%s/api/other/get_hot_keywords?limit=%d" % (self.site, limit))
        items = ((j.get("data") or {}).get("items") or [])
        return [(str(i.get("keyword") or "").strip(), int(i.get("count") or 0))
                for i in items if str(i.get("keyword") or "").strip()]

    def _ranking(self, channel, page=1, size=30):
        q = urllib.parse.urlencode({
            "channel": channel,
            "rank_type": "热搜榜",
            "page": page,
            "page_size": size,
        })
        j = self._json("%s/api/tool/ranking?%s" % (self.site, q))
        data = (j.get("data") or {})
        if isinstance(data, dict):
            rows = data.get("data") or data.get("list") or []
        else:
            rows = data or []
        return rows if isinstance(rows, list) else []

    def _search_raw(self, key, types=None, limit=60, max_seconds=12):
        """SSE 搜索：/api/other/web_search 逐行推送 data: {...}"""
        if not key:
            return []
        url = "%s/api/other/web_search?title=%s" % (self.site, urllib.parse.quote(key))
        if types:
            for t in types:
                url += "&is_type%%5B%%5D=%d" % t
        req = urllib.request.Request(url, headers=self._headers({
            "Accept": "text/event-stream",
        }))
        out = []
        start = time.time()
        resp = None
        try:
            resp = urllib.request.urlopen(req, timeout=self.timeout, context=_CTX)
            while len(out) < limit and time.time() - start < max_seconds:
                line = resp.readline()
                if not line:
                    break
                s = line.decode("utf-8", "ignore").strip()
                if not s.startswith("data:"):
                    continue
                payload = s[5:].strip()
                if payload.startswith("[DONE]"):
                    break
                if not payload.startswith("{"):
                    continue
                try:
                    out.append(json.loads(payload))
                except Exception:
                    continue
        except Exception as e:
            log("sse stop", type(e).__name__, "got", len(out))
        finally:
            try:
                if resp:
                    resp.close()
            except Exception:
                pass
        return out

    def _decrypt(self, enc, title=""):
        """把站点的加密串换成真实分享链接。"""
        if not enc:
            return ""
        if enc.startswith("http") or enc.startswith("magnet:"):
            return enc
        try:
            txt = self._post("%s/api/other/save_url" % self.site, {
                "url": urllib.parse.quote(enc, safe=""),
                "title": title or "",
            })
            j = json.loads(txt)
            url = str(((j.get("data") or {}).get("url")) or "")
            if url.startswith("http") or url.startswith("magnet:"):
                return url
            log("decrypt:", j.get("message"))
            return ""
        except Exception as e:
            log("decrypt fail", e)
            return ""

    # ------------------------------------------------------------------
    # 夸克分享（免登录可读文件列表）
    # ------------------------------------------------------------------
    @staticmethod
    def _pwd_id(link):
        try:
            p = urllib.parse.urlparse(link)
            path = p.path or ""
            if "/s/" in path:
                return path.split("/s/")[1].strip("/").split("?")[0]
        except Exception:
            pass
        return ""

    @staticmethod
    def _passcode(link):
        try:
            q = urllib.parse.parse_qs(urllib.parse.urlparse(link).query or "")
            for k in ("pwd", "passcode", "password"):
                if q.get(k):
                    return q[k][0]
            if "#" in link:
                frag = link.split("#", 1)[1].strip()
                if 3 <= len(frag) <= 6:
                    return frag
        except Exception:
            pass
        return ""

    def _qk_token(self, pwd_id, passcode=""):
        url = ("https://drive-pc.quark.cn/1/clouddrive/share/sharepage/token"
               "?pr=ucpro&fr=pc&uc_param_str=")
        txt = self._post(url, {"pwd_id": pwd_id, "passcode": passcode or ""},
                         referer="https://pan.quark.cn/", headers={"User-Agent": UA_QK})
        j = json.loads(txt)
        return str(((j.get("data") or {}).get("stoken")) or "")

    def _qk_list(self, pwd_id, stoken, pdir="0", size=200):
        q = urllib.parse.urlencode({
            "pr": "ucpro", "fr": "pc", "pwd_id": pwd_id, "stoken": stoken,
            "pdir_fid": pdir, "force": "0", "_page": "1", "_size": size,
            "_fetch_banner": "0", "_fetch_share": "0", "_fetch_total": "1",
            "_sort": "file_type:asc,updated_at:desc",
        })
        txt = self._get("https://drive-pc.quark.cn/1/clouddrive/share/sharepage/detail?" + q,
                        referer="https://pan.quark.cn/",
                        headers={"User-Agent": UA_QK})
        j = json.loads(txt)
        return (j.get("data") or {}).get("list") or []

    def _qk_videos(self, pwd_id, stoken):
        """根目录 -> 递归下层（最多 4 层 / 40 个目录），取视频文件。"""
        videos = []
        try:
            rows = self._qk_list(pwd_id, stoken, "0")
        except Exception as e:
            log("qk root fail", e)
            return videos
        if not rows:
            return videos
        queue = [(r.get("fid"), 1, [str(r.get("file_name") or "")]) for r in rows if r.get("dir")]
        dirs_taken = 0
        for r in rows:
            if not r.get("dir") and is_video(r.get("file_name")):
                r["_dir"] = ""
                videos.append(r)
        while queue and dirs_taken < 40:
            fid, depth, chain = queue.pop(0)
            dirs_taken += 1
            try:
                sub = self._qk_list(pwd_id, stoken, fid, 200)
            except Exception:
                continue
            for it in sub:
                if it.get("dir"):
                    if depth < 4:
                        nm = str(it.get("file_name") or "")
                        queue.append((it.get("fid"), depth + 1,
                                      chain + ([nm] if nm else [])))
                elif is_video(it.get("file_name")):
                    it["_dir"] = " / ".join([x for x in chain if x])
                    videos.append(it)
            if len(videos) > 500 and dirs_taken >= 3:
                break
        videos = [v for v in videos if not v.get("dir")]
        videos = dedup_episodes(videos)
        videos.sort(key=lambda x: (season_tag(str(x.get("_dir") or "")),
                                   ep_num(x.get("file_name")),
                                   str(x.get("file_name"))))
        return videos[:500]

    # ------------------------------------------------------------------
    # 内部对象
    # ------------------------------------------------------------------
    def _vod_from_item(self, it):
        title = clean_title(it.get("title"))
        t = int(it.get("is_type") or 0)
        label = PAN_TYPES.get(t, ("网盘", "pan"))[0]
        remark = label
        dt = str(it.get("datetime") or "")[:10]
        if dt:
            remark += " · " + dt
        if "4k" in title.lower():
            remark += " · 4K"
        vid = b64e({
            "u": it.get("url") or "",
            "t": t,
            "k": it.get("stoken") or "",
            "n": title,
        })
        return {
            "vod_id": vid,
            "vod_name": title,
            "vod_pic": "",
            "vod_remarks": remark,
        }

    def _line_label(self, t, idx, name=""):
        base = PAN_TYPES.get(t, ("网盘", "pan"))[0]
        return "%s-%d" % (base, idx)

    # ------------------------------------------------------------------
    # TVBox 接口：首页 / 分类
    # ------------------------------------------------------------------
    def homeContent(self, filter):
        classes = [{"type_id": "hot", "type_name": "🔥热搜"}]
        for cid, cname in CHANNELS:
            classes.append({"type_id": cid, "type_name": cname})
        vlist = []
        for kw, cnt in self._hot_words(12):
            vlist.append({
                "vod_id": "kw:" + kw,
                "vod_name": kw,
                "vod_pic": "",
                "vod_remarks": ("热度 %d" % cnt) if cnt else "热搜",
            })
        return {"class": classes, "filters": {}, "list": vlist}

    def homeVideoContent(self):
        return {"list": []}

    def categoryContent(self, tid, pg, filter, extend):
        pg = int(pg or 1) if str(pg or "1").isdigit() else 1
        tid = str(tid or "")
        if tid == "hot":
            words = self._hot_words(12)
            if not words:
                return {"list": [], "page": pg, "pagecount": 1, "limit": 20, "total": 0}
            kw, _cnt = words[min(pg - 1, len(words) - 1)]
            rows = self._search_raw(kw, limit=40, max_seconds=10)
            lst = [self._vod_from_item(i) for i in rows if i.get("title")]
            return {"list": lst, "page": pg, "pagecount": max(pg, len(words)),
                    "limit": len(lst) or 20, "total": len(lst)}
        rows = self._ranking(tid, page=pg, size=30)
        lst = []
        for r in rows:
            title = clean_title(r.get("title"))
            if not title:
                continue
            lst.append({
                "vod_id": "kw:" + title,
                "vod_name": title,
                "vod_pic": r.get("src") or "",
                "vod_remarks": ("排名%s" % r.get("ranking") if r.get("ranking") else tid),
            })
        return {"list": lst, "page": pg, "pagecount": pg + 1 if lst else 1,
                "limit": len(lst) or 20, "total": len(lst)}

    # ------------------------------------------------------------------
    # TVBox 接口：搜索
    # ------------------------------------------------------------------
    def searchContent(self, key, quick="1", pg="1", *args, **kwargs):
        # 站点不带类型时只回夸克；带上 0/2/3 可同时拿到夸克+百度+UC（约 4~5 秒）
        rows = self._search_raw(key, types=[0, 2, 3], limit=80, max_seconds=12)
        # 标题与关键词弱匹配优先，然后有效链接优先
        kw = (key or "").strip()

        def rank(it):
            t = clean_title(it.get("title"))
            hit = 0 if kw and kw in t else 1
            bad = 1 if str(it.get("verification_status")) == "failed" else 0
            return (hit, bad, 0 if int(it.get("is_type") or 0) == 0 else 1)

        rows.sort(key=rank)
        lst = [self._vod_from_item(i) for i in rows if i.get("title")]
        return {"list": lst, "page": 1, "pagecount": 1,
                "limit": len(lst) or 20, "total": len(lst)}

    # ------------------------------------------------------------------
    # TVBox 接口：详情
    # ------------------------------------------------------------------
    def detailContent(self, ids):
        if isinstance(ids, (list, tuple)):
            vid = str(ids[0]) if ids else ""
        else:
            vid = str(ids or "")
        if vid.startswith("kw:"):
            return self._detail_keyword(vid[3:])
        return self._detail_resource(b64d(vid))

    def _detail_keyword(self, kw):
        rows = self._search_raw(kw, types=[0, 2, 3], limit=80, max_seconds=12)
        rows = [r for r in rows if r.get("title")]
        rows.sort(key=lambda x: (str(x.get("verification_status")) == "failed",
                                 0 if int(x.get("is_type") or 0) == 0 else 1))
        play_from, play_url = [], []

        quark_rows = [r for r in rows if int(r.get("is_type") or 0) == 0][:self.max_line]
        other_rows = [r for r in rows if int(r.get("is_type") or 0) != 0][:2]

        # 夸克资源并行解析分集（串行每条 1~2 秒，3 条容易顶到详情页超时）
        def build(item):
            try:
                link = self._decrypt(item.get("url"), item.get("title"))
                pid = self._pwd_id(link)
                if not pid:
                    return None
                stoken = self._qk_token(pid, self._passcode(link))
                vids = self._qk_videos(pid, stoken) if stoken else []
                if not vids:
                    return None
                eps = []
                for v in vids:
                    p = b64e({
                        "t": 0, "l": link, "p": pid, "k": stoken,
                        "f": v.get("fid"), "ft": v.get("share_fid_token"),
                        "n": v.get("file_name"),
                    })
                    label = ep_label(v, len(eps))
                    eps.append(label + "$" + p)
                return (item, eps)
            except Exception as e:
                log("line fail", e)
                return None

        built = []
        if quark_rows:
            if ThreadPoolExecutor and len(quark_rows) > 1:
                try:
                    with ThreadPoolExecutor(max_workers=min(4, len(quark_rows))) as pool:
                        built = [x for x in pool.map(build, quark_rows) if x]
                except Exception:
                    built = [x for x in (build(r) for r in quark_rows) if x]
            else:
                built = [x for x in (build(r) for r in quark_rows) if x]

        idx = 0
        for item, eps in built:
            idx += 1
            if eps:
                play_from.append("夸克-%d" % idx)
                play_url.append("#".join(eps))

        for r in other_rows:
            t = int(r.get("is_type") or 0)
            link = self._decrypt(r.get("url"), r.get("title"))
            if not link:
                continue
            idx += 1
            p = b64e({"t": t, "l": link, "n": clean_title(r.get("title"))})
            play_from.append("%s-%d" % (PAN_TYPES.get(t, ("网盘", "pan"))[0], idx))
            play_url.append("打开分享$" + p)

        if not play_from:
            play_from.append("无名小卒")
            play_url.append("无可用资源$")
        vod = {
            "vod_id": "kw:" + kw,
            "vod_name": kw,
            "vod_pic": "",
            "vod_content": "来自 无名小卒(wmxz.click) 的网盘搜索结果，共 %d 条。夸克资源已按文件分集，其余网盘资源以分享链接形式给出。" % len(rows),
            "vod_play_from": "$$$".join(play_from) if play_from else "无名小卒",
            "vod_play_url": "$$$".join(play_url) if play_url else "无资源$",
        }
        return {"list": [vod]}

    def _detail_resource(self, info):
        if not info:
            return {"list": []}
        enc = str(info.get("u") or "")
        name = clean_title(info.get("n"))
        t = int(info.get("t") or 0)
        link = self._decrypt(enc, name)
        lines = ["网盘：" + PAN_TYPES.get(t, ("网盘", "pan"))[0]]
        if link:
            lines.append("分享：" + link)
        play_from, play_url = [], []
        if t == 0 and link:
            pid = self._pwd_id(link)
            stoken = self._qk_token(pid, self._passcode(link)) if pid else ""
            vids = self._qk_videos(pid, stoken) if stoken else []
            eps = []
            for v in vids:
                p = b64e({
                    "t": 0, "l": link, "p": pid, "k": stoken,
                    "f": v.get("fid"), "ft": v.get("share_fid_token"),
                    "n": v.get("file_name"),
                })
                eps.append(ep_label(v, len(eps)) + "$" + p)
            if eps:
                lines.append("共 %d 个文件" % len(eps))
                play_from.append("夸克")
                play_url.append("#".join(eps))
        if not play_from:
            play_from.append(PAN_TYPES.get(t, ("网盘", "pan"))[0])
            play_url.append("打开分享$" + b64e({"t": t, "l": link, "n": name}))
        vod = {
            "vod_id": b64e(info),
            "vod_name": name,
            "vod_pic": "",
            "vod_content": "\n".join(lines),
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
        }
        return {"list": [vod]}

    # ------------------------------------------------------------------
    # App 本地代理（jar 的 Proxy.getUrl()，播放网盘资源走 ?do=pan）
    # jar 里 F/a.a()/b() 就是这么拼的：
    #   {proxy}?do=pan&type=2&site=quark&shareId=&fileId=&fileToken=
    # ------------------------------------------------------------------
    def _proxy_base(self):
        """找 App 本地代理：先问 Java 的 Proxy.getUrl()，再用 socket 探端口。"""
        base = getattr(self, "_proxy_url", None)
        if base:
            return base
        now = time.time()
        if getattr(self, "_proxy_failed", False) and now - getattr(self, "_proxy_tried_at", 0) < 30:
            return ""      # 30 秒内不重复扫端口，免得每次点播放都卡十几秒
        self._proxy_tried_at = now

        # 1) 同进程内直接问 Java 的 Proxy.getUrl()（Chaquopy 环境里有 java 模块）
        try:
            from java import jclass
            b = str(jclass("com.github.catvod.spider.Proxy").getUrl() or "")
            if b.startswith("http"):
                self._proxy_url = b.rstrip("/")
                self._proxy_failed = False
                log("proxy via java", self._proxy_url)
                return self._proxy_url
        except Exception:
            pass

        # 2) socket 探端口：connect_ex 被拒是立刻返回的，比 HTTP 快得多
        import socket

        def open_port(port):
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(0.12)
            try:
                return s.connect_ex(("127.0.0.1", port)) == 0
            except Exception:
                return False
            finally:
                try:
                    s.close()
                except Exception:
                    pass

        ports = []
        for p in [9978, 9979, 9999, 5266] + list(range(9978, 10001)):
            if p not in ports:
                ports.append(p)
        opened = []
        if ThreadPoolExecutor:
            try:
                with ThreadPoolExecutor(max_workers=16) as pool:
                    opened = [p for p, ok in zip(ports, pool.map(open_port, ports)) if ok]
            except Exception:
                opened = []
        else:
            opened = [p for p in ports if open_port(p)]

        for p in opened:
            try:
                u = "http://127.0.0.1:%d/proxy?do=ck" % p
                req = urllib.request.Request(u, headers={"User-Agent": UA_PC})
                with urllib.request.urlopen(req, timeout=1.5) as r:
                    body = r.read(32).decode("utf-8", "ignore").strip().lower()
                if "ok" in body:
                    self._proxy_url = "http://127.0.0.1:%d/proxy" % p
                    self._proxy_failed = False
                    log("proxy found", self._proxy_url)
                    return self._proxy_url
            except Exception:
                continue
        self._proxy_failed = True
        return ""

    def _pan_play_url(self, t, link, fid, ftoken):
        """按 jar 的 ?do=pan 拼播放地址；拿不到 App 代理就返回空串。"""
        base = self._proxy_base()
        if not base:
            return ""
        pid = self._pwd_id(link)
        if not pid or not fid:
            return ""
        site = "quark" if t == 0 else ("uc" if t == 3 else "")
        if not site:
            return ""
        q = urllib.parse.urlencode({
            "do": "pan",
            "type": "2",
            "site": site,
            "shareId": pid,
            "fileId": str(fid),
            "fileToken": str(ftoken or ""),
        })
        return base + "?" + q

    # ------------------------------------------------------------------
    # 夸克 CK 直链（best effort，需要设备上有 quark_cookie.txt）
    # ------------------------------------------------------------------
    def _read_quark_ck(self):
        if self._ck_cache is not None:
            return self._ck_cache
        self._ck_cache = ""
        for d in CK_DIRS:
            for f in CK_FILES:
                path = d.rstrip("/") + "/" + f
                try:
                    with open(path, "r", encoding="utf-8", errors="ignore") as fp:
                        raw = fp.read().strip()
                except Exception:
                    continue
                if not raw:
                    continue
                # 兼容配置中心下发的 JSON（{"cookie":"...","userId":"..."}）
                if raw.startswith("{"):
                    try:
                        jd = json.loads(raw)
                        raw = str(jd.get("cookie") or jd.get("ck") or jd.get("Cookie") or "").strip()
                        uid = str(jd.get("userId") or jd.get("user_id") or "").strip()
                        if uid and "b-user-id" not in raw.lower():
                            raw = (raw + "; b-user-id=" + uid).strip("; ")
                    except Exception:
                        pass
                if not raw:
                    continue
                raw = raw.replace("\r", "").replace("\n", "; ")
                for seg in raw.split(";"):
                    if "=" in seg:
                        k, v = seg.split("=", 1)
                        if k.strip().lower() in ("cookie", "ck"):
                            raw = v.strip()
                            break
                raw = " ".join(raw.split())
                if "b-user-id" in raw.lower() or "ctoken" in raw.lower() or len(raw) > 40:
                    self._ck_cache = raw
                    log("quark ck loaded:", path)
                    return raw
        return ""

    def _qk_direct(self, link, stoken, fid, ftoken):
        ck = self._read_quark_ck()
        if not ck or not stoken:
            return ""
        pid = self._pwd_id(link)
        if not pid:
            return ""
        hdr = {"Cookie": ck, "User-Agent": UA_QK}
        try:
            # 1) 转存到根目录（同名会自动重命名，正常）
            save = self._post(
                "https://drive-pc.quark.cn/1/clouddrive/share/sharepage/save"
                "?pr=ucpro&fr=pc&uc_param_str=",
                {
                    "fid_list": [fid],
                    "fid_token_list": [ftoken],
                    "to_pdir_fid": "0",
                    "pwd_id": pid,
                    "stoken": stoken,
                    "pdir_fid": "0",
                    "scene": "link",
                    "create_new_folder": False,
                },
                referer="https://pan.quark.cn/", headers=hdr)
            js = json.loads(save)
            data = js.get("data") or {}
            task_id = data.get("task_id") or ""
            new_fids = data.get("fid_list") or []
            # 2) 等转存任务（最多 10 次 × 0.6s）
            for _ in range(10):
                if new_fids:
                    break
                if not task_id:
                    break
                time.sleep(0.6)
                q = urllib.parse.urlencode({"pr": "ucpro", "fr": "pc",
                                            "uc_param_str": "", "task_id": task_id})
                try:
                    tj = json.loads(self._get(
                        "https://drive-pc.quark.cn/1/clouddrive/task?" + q,
                        referer="https://pan.quark.cn/", headers=hdr))
                except Exception:
                    break
                td = tj.get("data") or {}
                new_fids = td.get("fid_list") or td.get("save_as") or []
                if td.get("status") not in (None, 2):
                    break
            if not new_fids:
                return ""
            nfid = new_fids[0]
            if isinstance(nfid, dict):
                nfid = nfid.get("fid") or ""
            # 3) 取下载直链
            dl = self._post(
                "https://drive-pc.quark.cn/1/clouddrive/file/download"
                "?pr=ucpro&fr=pc&uc_param_str=&sys=win32&ve=1.8.5",
                {"fids": [nfid]},
                referer="https://pan.quark.cn/", headers=hdr)
            dj = json.loads(dl)
            arr = dj.get("data") or []
            for it in arr:
                u = it.get("download_url") or it.get("url") or ""
                if u.startswith("http"):
                    return u
        except Exception as e:
            log("qk direct fail", e)
        return ""

    # ------------------------------------------------------------------
    # TVBox 接口：播放
    # ------------------------------------------------------------------
    def playerContent(self, flag, id, vipFlags=None, *args, **kwargs):
        info = b64d(id)
        link = str(info.get("l") or "")
        t = int(info.get("t") or 0)
        stoken = str(info.get("k") or "")
        fname = str(info.get("n") or "")
        header = {"User-Agent": UA_PC, "Referer": "https://pan.quark.cn/"}

        if link.startswith("magnet:"):
            return {"parse": 0, "playUrl": "", "url": link, "header": header}

        # 1) 自定义解析接口
        if self.parse_tpl and link:
            try:
                url = self.parse_tpl.replace("{url}", urllib.parse.quote(link, safe="")) \
                                    .replace("{name}", urllib.parse.quote(fname, safe=""))
                txt = self._get(url, timeout=self.timeout)
                j = json.loads(txt)
                for key in ("url", "playUrl", "download_url", "data"):
                    v = j.get(key)
                    if isinstance(v, str) and v.startswith("http"):
                        return {"parse": 0, "playUrl": "", "url": v, "header": header}
                    if isinstance(v, dict):
                        for k2 in ("url", "download_url"):
                            if str(v.get(k2) or "").startswith("http"):
                                return {"parse": 0, "playUrl": "", "url": v[k2], "header": header}
                if txt.strip().startswith("http"):
                    return {"parse": 0, "playUrl": "", "url": txt.strip(), "header": header}
            except Exception as e:
                log("parse tpl fail", e)

        # 2) App 本地代理的 ?do=pan：与 jar 里 F/a.a()/b() 拼出来的播放地址同款，
        #    代理内部用配置中心的 CK 去拉夸克文件流（Range、多线程都由它处理），
        #    这是勾勾 · 4K 那几条「夸克原画/普画/无限」线路能播的真正原因。
        if info.get("f"):
            pan = self._pan_play_url(t, link, info.get("f"), info.get("ft"))
            if pan:
                log("play do=pan", pan[:90])
                return {"parse": 0, "playUrl": "", "url": pan, "header": {}}

        # 3) 退一步：夸克 + 本机 CK 自己转存取直链
        if t == 0 and info.get("f") and stoken:
            direct = self._qk_direct(link, stoken, info.get("f"), info.get("ft"))
            if direct:
                return {"parse": 0, "playUrl": "", "url": direct,
                        "header": {"User-Agent": UA_QK, "Referer": "https://pan.quark.cn/"}}

        # 4) 兜底：分享链接本身不是视频流，给空地址让播放器直接提示，避免报
        #    ERROR_CODE_IO_FILE_NOT_FOUND 这类误导性错误
        if not link:
            return {"parse": 0, "playUrl": "", "url": "", "msg": "资源链接已失效"}
        return {"parse": 0, "playUrl": "", "url": "", "header": header,
                "msg": "该网盘分享需在配置中心/AI代理下播放"}

    # ------------------------------------------------------------------
    # 其它
    # ------------------------------------------------------------------
    def isVideoFormat(self, url):
        return False

    def manualVideoCheck(self):
        return False

    def localProxy(self, param):
        return None

    def destroy(self):
        return None