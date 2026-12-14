# -*- coding: utf-8 -*-
"""
wmxz.py —— 无名小卒（wmxz.click）网盘索引站 TVBox Python 源
适配 影视/FongMi 5.8.x / 5.9.x，type:3（./py/wmxz.py）

数据链路（已实测 2026-12-14）：
  搜索   GET  /api/other/web_search?title=<kw>[&is_type=N]   SSE，每行 data:{title,url,is_type,...}
  解密   POST /api/other/save_url  {url: quote(加密串), title}  -> data.url 真实网盘分享链接
  分类   GET  /category  服务端渲染 __initialList（仅最新一页）
  热搜   GET  /api/other/get_hot_keywords?limit=N
  验链   POST /panchek/api.php {links:[...]} -> results[].valid

v2 变更（针对 5.9.0 首页空白）：
  - 首页请求超时压到 5s，宿主等待窗口内必定返回
  - SSL 证书校验失败自动降级为不校验证书重试（Android 常见）
  - https / http 双协议回退
  - 首页取不到数据时，依次降级：最新列表 -> 热搜词 -> 诊断卡（把真实错误显示在首页）
  - 所有异常都不向宿主抛出

注意：阿里云盘（is_type=1）服务端解密返回 500（登录状态异常），默认不搜；
其余盘给出的是「网盘分享链接」，播放依赖客户端的网盘模块（账号需自行配置）。
"""
import base64
import json
import re
import socket
import ssl
import threading
import time
import urllib.parse
import urllib.request

# 宿主（蜂蜜/OK影视）要求 Spider 继承 base.spider.Spider；独立测试环境无该模块时给空基类
try:
    import sys as _sys
    _sys.path.append("..")
    from base.spider import Spider as _BaseSpider
except Exception:
    class _BaseSpider(object):
        def init(self, extend=""):
            return self

HOSTS = ["https://wmxz.click", "http://wmxz.click"]
HOST = HOSTS[0]
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# 网盘类型 -> (中文名, 播放 flag 关键字)
# flag 供客户端网盘模块分派盘种；若你的内核认中文名，把第二项改成 "夸克"/"百度" 等即可
PANS = {
    0: ("夸克网盘", "quark"),
    1: ("阿里云盘", "ali"),
    2: ("百度网盘", "baidu"),
    3: ("UC网盘", "uc"),
    4: ("迅雷云盘", "xunlei"),
    5: ("123云盘", "123"),
    6: ("115网盘", "115"),
    7: ("天翼云盘", "tianyi"),
    8: ("移动云盘", "mobile"),
    9: ("磁力链接", "magnet"),
    10: ("光鸭网盘", "guangya"),
}
# 默认参与搜索的盘种（阿里服务端取链失败，暂不搜）
SEARCH_PANS = [0, 2, 3, 7, 5, 6, 4, 10]
SEARCH_LIMIT = 60
TIMEOUT = 8
HOME_TIMEOUT = 5            # 首页请求超时：必须短于宿主等待窗口，否则宿主先判空白
SEARCH_TIMEOUT = 8          # 单盘搜索超时
SEARCH_DEADLINE = 9         # 搜索总等待上限
SEARCH_WORKERS = 4          # 并发上限：8 路并发会被站点拖住（实测百度某次挂 18.9s）


def _headers():
    return {"User-Agent": UA, "Accept": "*/*", "Referer": HOST + "/"}


def _open(url, data=None, timeout=TIMEOUT):
    body = None
    headers = _headers()
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", "ignore")
    except Exception as e:
        low = (str(e) + " " + type(e).__name__).upper()
        # Android 上常见证书链不被系统信任：降级为不校验证书重试一次
        if "CERTIFICATE" in low or "SSL" in low or "TLS" in low:
            ctx = ssl._create_unverified_context()
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                return resp.read().decode("utf-8", "ignore")
        raise


def api(path, data=None, timeout=TIMEOUT):
    """按 https -> http 依次尝试，返回 (文本, 错误描述)"""
    errs = []
    for host in HOSTS:
        try:
            return _open(host + path, data, timeout), ""
        except Exception as e:
            errs.append("%s %s: %s" % (host, type(e).__name__, str(e)[:90]))
    return "", " | ".join(errs)


def _sse_items(text):
    line_name = ""
    items = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("线路"):
            line_name = line.replace("线路：", "").replace("线路:", "").strip()
            continue
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload or payload.startswith("[DONE]") or not payload.startswith("{"):
            continue
        try:
            d = json.loads(payload)
        except Exception:
            continue
        if isinstance(d, dict) and d.get("title"):
            items.append(d)
    return line_name, items


def _b64(obj):
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(s):
    s = str(s or "").strip()
    s += "=" * (-len(s) % 4)
    try:
        return json.loads(base64.urlsafe_b64decode(s.encode()).decode("utf-8"))
    except Exception:
        return {}


def _clean_title(t):
    t = re.sub(r"[\u2600-\u27bf\U0001F000-\U0001FAFF\u2b00-\u2bff\ufe0f\u200d]", "", t or "")
    t = re.sub(r"[【】\[\]()（）\s\.\-_|]+", " ", t)
    return t.strip()[:60]


def _is_direct(url):
    return isinstance(url, str) and url.startswith(("http://", "https://", "magnet:"))


def decrypt(enc_url, title=""):
    if not enc_url:
        return ""
    if _is_direct(enc_url):
        return enc_url
    try:
        txt, err = api("/api/other/save_url",
                       {"url": urllib.parse.quote(enc_url, safe=""), "title": title or ""})
        d = json.loads(txt)
        if int(d.get("code", 0)) == 200 and isinstance(d.get("data"), dict):
            return d["data"].get("url") or ""
    except Exception:
        pass
    return ""


def check_links(links):
    out = {}
    if not links:
        return out
    try:
        txt, err = api("/panchek/api.php", {"links": list(links)[:20]})
        d = json.loads(txt)
        for r in (d.get("results") or []):
            link = r.get("link")
            if link:
                out[link] = bool(r.get("valid"))
    except Exception:
        pass
    return out


class Spider(_BaseSpider):
    def __init__(self):
        try:
            super(Spider, self).__init__()
        except Exception:
            pass
        self.extend = ""
        self.last_err = ""

    def getName(self):
        return "无名小卒"

    def init(self, extend=""):
        self.extend = extend or ""
        try:
            super(Spider, self).init(extend)
        except Exception:
            pass
        try:
            socket.setdefaulttimeout(TIMEOUT)
        except Exception:
            pass
        return self

    def fetch(self, url, timeout=TIMEOUT):
        txt, err = api(url, timeout=timeout)
        return txt

    # ---------------- 首页 ----------------
    def _classes(self):
        cls = [
            {"type_id": "latest", "type_name": "最新更新"},
            {"type_id": "hot", "type_name": "热搜榜"},
        ]
        for t in SEARCH_PANS:
            if t in PANS:
                cls.append({"type_id": "pan_%d" % t, "type_name": PANS[t][0]})
        return cls

    def _diag(self, err):
        """诊断卡：把真实失败原因显示在首页，避免静默空白"""
        msg = (err or "未知错误")[:300]
        return [{
            "vod_id": _b64({"d": msg}),
            "vod_name": "⚠ 首页加载失败（点开看原因）",
            "vod_pic": "",
            "vod_remarks": "诊断",
        }]

    def _latest_items(self):
        items = []
        txt, err = api("/category", timeout=HOME_TIMEOUT)
        self.last_err = err
        if txt:
            m = re.search(r"const __initialList\s*=\s*(\[.*?\]);", txt, re.S)
            if m:
                try:
                    items = json.loads(m.group(1))
                except Exception as e:
                    self.last_err = "解析 __initialList 失败: %s" % str(e)[:80]
            else:
                self.last_err = "页面未包含 __initialList（可能被拦截或改版）"
        result = []
        for it in items:
            url = it.get("url") or ""
            y = int(it.get("is_type") or 0)
            pan = PANS.get(y, ("网盘", "网盘"))[0]
            vid = _b64({"u": url, "t": it.get("title") or "", "y": y})
            result.append({
                "vod_id": vid,
                "vod_name": _clean_title(it.get("title") or "") or "未命名资源",
                "vod_pic": "",
                "vod_remarks": pan,
            })
        return result

    def homeContent(self, filter=False):
        classes = self._classes()
        try:
            items = self._latest_items()
        except Exception as e:
            items = []
            self.last_err = "%s: %s" % (type(e).__name__, str(e)[:120])
        if not items:
            try:
                items = self._hot_items()
            except Exception:
                items = []
        if not items:
            items = self._diag(self.last_err)
        return {"class": classes, "filters": {}, "list": items}

    def homeVideoContent(self):
        try:
            items = self._latest_items()
        except Exception as e:
            self.last_err = "%s: %s" % (type(e).__name__, str(e)[:120])
            items = []
        if not items:
            items = self._hot_items() or self._diag(self.last_err)
        return {"list": items}

    def homeVod(self):
        """部分壳调 homeVod()，保留同名别名"""
        return self.homeVideoContent()

    # ---------------- 分类 ----------------
    def categoryContent(self, tid, pg=1, filter=False, extend=None):
        tid = str(tid or "latest")
        page = int(pg or 1)
        items = []
        try:
            if tid == "latest":
                items = self._latest_items()
            elif tid == "hot":
                items = self._hot_items()
            elif tid.startswith("pan_"):
                t = int(tid.split("_", 1)[1])
                items = [i for i in self._latest_items() if _unb64(i["vod_id"]).get("y") == t]
            else:
                items = self._latest_items()
        except Exception as e:
            self.last_err = "%s: %s" % (type(e).__name__, str(e)[:120])
            items = []
        if not items and page == 1:
            items = self._diag(self.last_err)
        if page > 1:
            items = []
        return {"page": page, "pagecount": 1, "limit": len(items) or 20,
                "total": len(items), "list": items}

    def _hot_items(self):
        out = []
        try:
            txt, err = api("/api/other/get_hot_keywords?limit=30", timeout=HOME_TIMEOUT)
            if not txt:
                self.last_err = err
            d = json.loads(txt)
            for kw in ((d.get("data") or {}).get("items") or []):
                k = kw.get("keyword") or ""
                if not k:
                    continue
                out.append({
                    "vod_id": _b64({"k": k}),
                    "vod_name": k,
                    "vod_pic": "",
                    "vod_remarks": "热搜 %s" % kw.get("count", ""),
                })
        except Exception as e:
            self.last_err = "%s: %s" % (type(e).__name__, str(e)[:120])
        return out

    # ---------------- 搜索 ----------------
    def _search_pan(self, key, pan_type, bag, lock, sem=None):
        if sem is not None:
            sem.acquire()
        try:
            txt, err = api("/api/other/web_search?title=" + urllib.parse.quote(key)
                           + "&is_type=%d" % pan_type, timeout=SEARCH_TIMEOUT)
            _, items = _sse_items(txt)
            with lock:
                bag[pan_type] = items
        except Exception:
            with lock:
                bag[pan_type] = []
        finally:
            if sem is not None:
                sem.release()

    def searchContent(self, key, quick=False, pg="1"):
        key = (key or "").strip()
        if not key:
            return {"list": []}
        bag = {}
        lock = threading.Lock()
        sem = threading.Semaphore(SEARCH_WORKERS)
        threads = []
        for t in SEARCH_PANS:
            th = threading.Thread(target=self._search_pan, args=(key, t, bag, lock, sem))
            th.daemon = True
            th.start()
            threads.append(th)
        deadline = time.time() + SEARCH_DEADLINE
        for th in threads:
            th.join(max(0.05, deadline - time.time()))
        per_pan = {}
        for t in SEARCH_PANS:
            rows = []
            for it in bag.get(t) or []:
                if str(it.get("verification_status") or "") == "failed":
                    continue
                title = it.get("title") or ""
                y = int(it.get("is_type", t) or t)
                u = it.get("url") or ""
                if not u:
                    continue
                rows.append((y, title, u, str(it.get("datetime") or "")))
            per_pan[t] = rows
        result = []
        seen = set()
        idx = 0
        while len(result) < SEARCH_LIMIT:
            advanced = False
            for t in SEARCH_PANS:
                rows = per_pan.get(t) or []
                if idx >= len(rows):
                    continue
                y, title, u, date = rows[idx]
                k = (y, _clean_title(title))
                if k not in seen:
                    seen.add(k)
                    pan_name = PANS.get(y, ("网盘", "网盘"))[0]
                    result.append({
                        "vod_id": _b64({"u": u, "t": title, "y": y}),
                        "vod_name": _clean_title(title) or "未命名资源",
                        "vod_pic": "",
                        "vod_remarks": pan_name + (" " + date[:10] if date else ""),
                    })
                    advanced = True
                    if len(result) >= SEARCH_LIMIT:
                        break
            if not advanced:
                break
            idx += 1
        return {"list": result}

    # ---------------- 详情 ----------------
    def _resource_play(self, info):
        url = info.get("u") or ""
        title = info.get("t") or ""
        y = int(info.get("y") or 0)
        pan_name, flag = PANS.get(y, ("网盘资源", "网盘"))
        real = decrypt(url, title)
        content = "来源：%s\n标题：%s" % (pan_name, title)
        if real:
            content += "\n链接：" + real
            label = "%s" % pan_name
        else:
            content += "\n取链失败（分享链接已失效或需登录）"
            label = pan_name + "（取链失败）"
        return {
            "vod_id": _b64(info),
            "vod_name": _clean_title(title) or "未命名资源",
            "vod_pic": "",
            "vod_remarks": pan_name,
            "vod_content": content,
            "vod_play_from": "wmxz-网盘",
            "vod_play_url": "%s$%s" % (label, _b64(info)),
        }

    def detailContent(self, ids):
        try:
            vid = ids[0] if isinstance(ids, (list, tuple)) else ids
            info = _unb64(vid)
        except Exception:
            info = {}
        if not info:
            return {"list": []}
        try:
            if info.get("d"):
                return {"list": [{
                    "vod_id": _b64({"d": info["d"]}),
                    "vod_name": "首页加载失败诊断",
                    "vod_pic": "",
                    "vod_content": "请求站点失败的原因：\n%s\n\n排查：\n"
                                   "1. 手机浏览器直接打开 https://wmxz.click/ 能否访问\n"
                                   "2. 能开则是站内接口/证书问题，把这段文字发我\n"
                                   "3. 打不开则是本机网络或该域名被墙/DNS 污染" % info["d"],
                    "vod_play_from": "诊断",
                    "vod_play_url": "",
                }]}
            if info.get("k"):
                return self._keyword_detail(info["k"])
            return {"list": [self._resource_play(info)]}
        except Exception:
            return {"list": []}

    def _keyword_detail(self, key):
        res = self.searchContent(key).get("list") or []
        if not res:
            return {"list": [{
                "vod_id": _b64({"k": key}), "vod_name": key, "vod_pic": "",
                "vod_content": "该关键词暂无搜索结果", "vod_play_from": "wmxz",
                "vod_play_url": "",
            }]}
        plays = []
        for it in res[:12]:
            info = _unb64(it["vod_id"])
            pan_name, _ = PANS.get(int(info.get("y") or 0), ("网盘", "网盘"))
            plays.append("%s$%s" % (pan_name + "-" + _clean_title(it["vod_name"])[:18], it["vod_id"]))
        return {"list": [{
            "vod_id": _b64({"k": key}),
            "vod_name": key,
            "vod_pic": "",
            "vod_remarks": "%d 条结果" % len(res),
            "vod_content": "关键词：%s\n共 %d 条网盘资源，可在下方选集切换线路" % (key, len(res)),
            "vod_play_from": "wmxz-搜索",
            "vod_play_url": "#".join(plays),
        }]}

    # ---------------- 播放 ----------------
    def playerContent(self, flag, id, vipFlags=None):
        try:
            info = _unb64(id)
        except Exception:
            info = {}
        if not info or info.get("d"):
            return {"parse": 0, "url": "", "header": {}}
        url = info.get("u") or ""
        y = int(info.get("y") or 0)
        real = decrypt(url, info.get("t") or "")
        if not real:
            return {"parse": 0, "url": "", "header": {}}
        pan_name, pan_flag = PANS.get(y, ("网盘", "网盘"))
        header = {"User-Agent": UA, "Referer": HOST + "/"}
        return {"parse": 0, "url": real, "header": header, "flag": pan_flag}

    # ---------------- 其他 ----------------
    def isVideoFormat(self, url):
        return False

    def manualVideoCheck(self):
        return False

    def localProxy(self, param):
        return None

    def destroy(self):
        return None