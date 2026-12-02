# -*- coding: utf-8 -*-
# 站点体检（打开即自动检测）
# 用法：把本文件放到配置仓库 py/ 目录，json 里加一个站点：
#   {"key":"站点检测","name":"🩺站点 • 体检","type":3,"api":"./py/sitecheck.py","searchable":0,"quickSearch":0,"filterable":1,"timeout":60}
# 打开该站点会自动并发探测下列域名，列出“正常 / 慢 / 接口异常 / 疑似失效”。
# 判定口径：连续 2 次连不上才算疑似失效；4xx/5xx 表示域名可达但接口异常；
# 单次失败视为抖动（重试一次）。可在 json 的 ext 里覆盖清单：{"check_sites":[{"name":"xx","url":"https://..."}]}
# 零依赖，只用标准库。

import json
import ssl
import time
import urllib.request
import urllib.error

try:
    from base.spider import Spider as _BaseSpider
except Exception:
    class _BaseSpider(object):
        pass

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

DEFAULT_SITES = [
    ("盘基地", "https://guangsuys.top"),
    ("勾勾4K", "https://www.jjsou.com"),
    ("DT盘4K", "https://soujupan.top"),
    ("KK盘4K", "https://www.kkpans.com"),
    ("玩偶哥哥4K", "https://www.wogg.net"),
    ("玩偶哥哥4K(备)", "https://woggpan.888484.xyz"),
    ("花卷4K", "https://www.hjzhencai.top"),
    ("花卷4K(备1)", "https://www.huanjuanwp.shop"),
    ("花卷4K(备2)", "https://www.aihuajuan.top"),
    ("木偶4K", "http://123.666291.xyz/"),
    ("木偶4K(备)", "https://www.muoua.top"),
    ("木偶4K(备2)", "https://333.333291.xyz"),
    ("木偶4K(备3)", "https://666.666291.xyz"),
    ("虎斑4K", "http://103.40.14.172:16968/"),
    ("虎斑4K(备)", "http://38.76.197.172:16969/"),
    ("傻样4K", "http://103.40.14.172:12512/"),
    ("傻样4K(备)", "http://38.76.197.172:12521/"),
    ("盘杜比4K", "https://sopanya.com"),
    ("爱盘搜索", "https://www.aipan.me"),
]

_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE


def _log(*a):
    try:
        print("[sitecheck]", *[str(x)[:200] for x in a])
    except Exception:
        pass


def _probe(url, timeout=5):
    """单次探测，返回 (状态码字符串, 秒)。"""
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout, context=_CTX) as r:
            return str(r.getcode()), time.time() - t0
    except urllib.error.HTTPError as e:
        return str(e.code), time.time() - t0
    except Exception:
        return "000", time.time() - t0


def _verdict(code, sec, fails):
    if fails >= 2:
        return "疑似失效", "连不上"
    if code == "000":
        return "疑似失效", "连不上"
    if code.startswith("4"):
        return "接口异常", "HTTP " + code
    if code.startswith("5"):
        return "服务端错误", "HTTP " + code
    if code.startswith("3"):
        return "正常", "跳转"
    if code == "200":
        if sec >= 6:
            return "正常但慢", "%.1fs" % sec
        return "正常", "%.1fs" % sec
    return "未知", code


def _check_one(item, attempts=2, timeout=5):
    name, url = item
    best_code, best_sec, fails = "000", 0.0, 0
    for i in range(attempts):
        code, sec = _probe(url, timeout)
        if code == "000":
            fails += 1
            if i + 1 < attempts:
                time.sleep(0.5)
        else:
            best_code, best_sec = code, sec
            if code.startswith(("2", "3")):
                fails = 0
                break
    v, note = _verdict(best_code, best_sec, fails)
    return {
        "name": name, "url": url, "code": best_code,
        "sec": round(best_sec, 2), "fails": fails,
        "verdict": v, "note": note,
    }


class Spider(_BaseSpider):
    def __init__(self):
        try:
            super(Spider, self).__init__()
        except Exception:
            pass
        self._sites = list(DEFAULT_SITES)
        self._timeout = 5
        self._attempts = 2
        self._cache = None
        self._cache_ts = 0

    def getName(self):
        return "站点体检"

    def init(self, extend=""):
        ext = {}
        try:
            if isinstance(extend, dict):
                ext = extend
            elif isinstance(extend, str) and extend.strip():
                s = extend.strip()
                if s.startswith("{"):
                    ext = json.loads(s)
        except Exception:
            ext = {}
        try:
            if isinstance(ext.get("check_sites"), list):
                sites = []
                for x in ext["check_sites"]:
                    if isinstance(x, dict) and x.get("url"):
                        sites.append((x.get("name") or x["url"], x["url"]))
                    elif isinstance(x, str) and "|" in x:
                        n, u = x.split("|", 1)
                        sites.append((n.strip(), u.strip()))
                if sites:
                    self._sites = sites
            if ext.get("timeout"):
                self._timeout = max(2, min(15, int(ext["timeout"])))
            if ext.get("attempts"):
                self._attempts = max(1, min(3, int(ext["attempts"])))
        except Exception as e:
            _log("ext parse fail", e)

    # ---------------- 检测 ----------------
    def _run(self):
        now = time.time()
        if self._cache is not None and now - self._cache_ts < 60:
            return self._cache
        rows = []
        try:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=10) as ex:
                futs = [ex.submit(_check_one, s, self._attempts, self._timeout) for s in self._sites]
                for f in futs:
                    try:
                        rows.append(f.result())
                    except Exception:
                        pass
        except Exception:
            rows = [_check_one(s, self._attempts, self._timeout) for s in self._sites]
        order = {s[0]: i for i, s in enumerate(self._sites)}
        rows.sort(key=lambda r: order.get(r["name"], 999))
        self._cache, self._cache_ts = rows, now
        return rows

    # ---------------- 标准接口 ----------------
    def homeContent(self, filter):
        rows = self._run()
        videos = []
        for i, r in enumerate(rows):
            videos.append({
                "vod_id": str(i),
                "vod_name": "%s %s" % (r["name"], r["verdict"]),
                "vod_remarks": r["note"],
                "vod_pic": "",
            })
        return {
            "class": [
                {"type_id": "all", "type_name": "全部(%d)" % len(rows)},
                {"type_id": "bad", "type_name": "异常"},
            ],
            "filters": {},
            "list": videos,
        }

    def homeVideoContent(self):
        return self.homeContent(False)

    def categoryContent(self, tid, pg, filter, extend):
        rows = self._run()
        if tid == "bad":
            rows = [r for r in rows if r["verdict"] in ("疑似失效", "接口异常", "服务端错误", "正常但慢")]
        videos = [{
            "vod_id": str(i),
            "vod_name": "%s %s" % (r["name"], r["verdict"]),
            "vod_remarks": r["note"],
            "vod_pic": "",
        } for i, r in enumerate(rows)]
        return {"page": 1, "pagecount": 1, "limit": len(videos), "total": len(videos), "list": videos}

    def searchContent(self, key, quick, pg="1"):
        rows = [r for r in self._run() if key and key in r["name"]]
        videos = [{
            "vod_id": str(i),
            "vod_name": "%s %s" % (r["name"], r["verdict"]),
            "vod_remarks": r["note"],
            "vod_pic": "",
        } for i, r in enumerate(rows)]
        return {"list": videos}

    def detailContent(self, ids):
        rows = self._run()
        try:
            idx = int(ids[0] if isinstance(ids, list) else ids)
        except Exception:
            idx = 0
        if idx < 0 or idx >= len(rows):
            return {"list": []}
        r = rows[idx]
        tip = {
            "正常": "域名可达，属正常。若搜索始终没有结果，说明站点接口没数据（限流/维护），不是网址失效。",
            "正常但慢": "域名可达但响应偏慢，可适当调该站在 json 里的 timeout。",
            "接口异常": "域名能打开但接口返回错误，多为需登录/风控/接口变更，属站点侧问题。",
            "服务端错误": "站点服务端故障，不是你的网络或配置问题。",
            "疑似失效": "连续两次连不上：先用浏览器直接打开确认，仍打不开再考虑换域名或删站。",
            "未知": "状态不明，建议浏览器复核。",
        }.get(r["verdict"], "")
        content = ("地址：%s\n状态码：%s\n判定：%s（%s）\n失败次数：%d\n\n%s"
                   % (r["url"], r["code"], r["verdict"], r["note"], r["fails"], tip))
        return {"list": [{
            "vod_id": str(idx),
            "vod_name": r["name"],
            "vod_content": content,
            "vod_remarks": r["verdict"],
        }]}

    def playerContent(self, flag, pid, vipFlags):
        return {"parse": 0, "url": "", "header": {}}

    def isVideoFormat(self, url):
        return False

    def manualVideoCheck(self):
        return False

    def destroy(self):
        self._cache = None


if __name__ == "__main__":
    s = Spider()
    s.init("{}")
    print(json.dumps(s.homeContent(False), ensure_ascii=False, indent=2)[:2000])