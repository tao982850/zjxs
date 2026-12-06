# -*- coding: utf-8 -*-
# 勾勾盘搜（jjsou.com）本地源
#
# 背景：2026-12 起站方把检索改成前端直连 https://wpso.jjsou.com/api/search，
# 站点自己的中转接口 api/index.php?action=search 对任何关键词都返回空列表，
# jar 里的 csp_JjSouFix 抓的就是那个死接口，所以电视端勾勾永远是 0 条。
# 本文件直接抓站方现在真正在用的接口，零依赖、无需登录。
#
# JSON 里这样用（替换原来的 🧲勾勾 • 4K🧲 条目）：
#   {"key":"勾勾4K","name":"🧲勾勾 • 4K🧲","type":3,"api":"./py/jjsou.py",
#    "searchable":1,"quickSearch":1,"filterable":1,"timeout":40}
#
# 可选 ext：{"site":"https://wpso.jjsou.com/api/search","timeout":15}

import base64
import json
import ssl
import urllib.parse
import urllib.request

try:
    from base.spider import Spider as BaseSpider
except Exception:
    class BaseSpider(object):
        pass

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

SITE = "https://www.jjsou.com"
UPSTREAM = "https://wpso.jjsou.com/api/search"

# 接口里的网盘键 -> (显示名, 图标)
DISK_INFO = {
    'quark': ('夸克', 'quark'),
    'baidu': ('百度', 'baidu'),
    'aliyun': ('阿里', 'aliyun'),
    'xunlei': ('迅雷', 'xunlei'),
    'uc': ('UC', 'uc'),
    'guangya': ('光鸭', 'guangya'),
    '123': ('123', '123'),
    '115': ('115', '115'),
    'tianyi': ('天翼', 'tianyi'),
    'mobile': ('移动', 'yidong'),
    'yidong': ('移动', 'yidong'),
    'pikpak': ('PikPak', 'quark'),
    'magnet': ('磁力', 'bt'),
    'bt': ('磁力', 'bt'),
    'torrent': ('磁力', 'bt'),
}
ORDER = ['quark', 'baidu', 'aliyun', 'guangya', 'uc', 'xunlei', '123', '115', 'tianyi', 'mobile', 'pikpak', 'magnet']

_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE

DEFAULT_CLASS = [
    {'type_id': '全部', 'type_name': '全部'},
    {'type_id': 'quark', 'type_name': '夸克'},
    {'type_id': 'baidu', 'type_name': '百度'},
    {'type_id': 'aliyun', 'type_name': '阿里'},
    {'type_id': 'guangya', 'type_name': '光鸭'},
    {'type_id': 'uc', 'type_name': 'UC'},
    {'type_id': 'xunlei', 'type_name': '迅雷'},
    {'type_id': '123', 'type_name': '123'},
    {'type_id': '115', 'type_name': '115'},
    {'type_id': 'tianyi', 'type_name': '天翼'},
    {'type_id': 'mobile', 'type_name': '移动'},
    {'type_id': 'magnet', 'type_name': '磁力'},
]


class Spider(BaseSpider):
    def __init__(self):
        self.site = SITE
        self.upstream = UPSTREAM
        self.timeout = 15
        self._hot = []

    def getName(self):
        return '勾勾4K'

    def init(self, extend=''):
        try:
            if isinstance(extend, dict):
                cfg = extend
            elif isinstance(extend, str) and extend.strip().startswith('{'):
                cfg = json.loads(extend)
            else:
                cfg = {}
        except Exception:
            cfg = {}
        host = str(cfg.get('site') or cfg.get('upstream') or '').strip()
        if host.startswith('http'):
            # 允许只填域名，自动补 /api/search
            if not host.rstrip('/').endswith('/api/search'):
                host = host.rstrip('/') + '/api/search'
            self.upstream = host
        try:
            t = int(cfg.get('timeout') or 0)
            if t > 0:
                self.timeout = min(t, 40)
        except Exception:
            pass
        return None

    # ---------- 基础请求 ----------
    def _fetch(self, url, timeout=None, retries=2, accept='application/json'):
        last = None
        for _ in range(max(1, retries)):
            try:
                req = urllib.request.Request(url, headers={
                    'User-Agent': UA,
                    'Accept': accept,
                    'Referer': self.site + '/',
                })
                raw = urllib.request.urlopen(req, timeout=timeout or self.timeout,
                                             context=_CTX).read()
                return raw.decode('utf-8', 'ignore')
            except Exception as e:
                last = e
        raise last if last else RuntimeError('request failed')

    def _json(self, url, **kw):
        text = self._fetch(url, **kw)
        try:
            return json.loads(text)
        except Exception:
            return None

    # ---------- 业务 ----------
    def _search(self, key):
        key = (key or '').strip()
        if not key:
            return []
        url = '%s?kw=%s' % (self.upstream, urllib.parse.quote(key))
        data = self._json(url)
        merged = {}
        if isinstance(data, dict):
            merged = ((data.get('data') or {}).get('merged_by_type') or {})
        items = []
        for dtype in ORDER:
            for it in (merged.get(dtype) or []):
                if not isinstance(it, dict):
                    continue
                share = (it.get('url') or '').strip()
                if not share.startswith('http'):
                    continue
                note = (it.get('note') or it.get('title') or '').strip() or '(无标题)'
                items.append({
                    'url': share,
                    'password': (it.get('password') or '').strip(),
                    'note': note,
                    'disk': dtype,
                    'time': (it.get('datetime') or '').strip(),
                    'source': (it.get('source') or '').strip(),
                })
        # 去重（同一分享链接保留信息更全的一条）
        seen, out = {}, []
        for it in items:
            base = it['url'].split('?')[0].rstrip('/')
            old = seen.get(base)
            if old is None:
                seen[base] = it
                out.append(it)
            elif len(it['note']) > len(old['note']):
                out[out.index(old)] = it
                seen[base] = it
        return out

    def _vid(self, it):
        raw = json.dumps({'u': it['url'], 'p': it['password'], 'd': it['disk'],
                          'n': it['note'], 't': it['time'], 's': it['source']},
                         ensure_ascii=False).encode('utf-8')
        return base64.urlsafe_b64encode(raw).decode('ascii').rstrip('=')

    def _unvid(self, vid):
        try:
            s = str(vid).strip()
            s += '=' * (-len(s) % 4)
            return json.loads(base64.urlsafe_b64decode(s.encode('ascii')).decode('utf-8'))
        except Exception:
            return {}

    def _to_vod(self, it):
        disk_key = it['disk']
        label, icon = DISK_INFO.get(disk_key, (disk_key, 'quark'))
        return {
            'vod_id': self._vid(it),
            'vod_name': it['note'],
            'vod_pic': '%s/assets/icons/%s.png' % (self.site, icon),
            'vod_remarks': label + (' · ' + it['time'][:10] if it['time'] else ''),
        }

    # ---------- TVBox 接口 ----------
    def homeContent(self, filter):
        classes = list(DEFAULT_CLASS)
        vlist = []
        try:
            hot = self._json('%s/api/index.php?action=search.hot&limit=6' % self.site) or {}
            for row in (hot.get('list') or [])[:6]:
                kw = (row.get('keyword') or '').strip()
                if kw:
                    vlist.append({'vod_id': kw, 'vod_name': kw, 'vod_pic': '',
                                  'vod_remarks': '热搜 ' + str(row.get('cnt') or '')})
        except Exception:
            pass
        return {'class': classes, 'filters': {}, 'list': vlist}

    def homeVideoContent(self):
        return {'list': []}

    def categoryContent(self, tid, pg, filter, extend):
        # 勾勾只支持关键词检索，没有可浏览的列表；首页热搜词点进去走详情/搜索
        used = ''
        if isinstance(extend, dict):
            used = str(extend.get('keyword') or '')
        if used:
            items = self._search(used)
            return {'list': [self._to_vod(it) for it in items], 'page': 1,
                    'pagecount': 1, 'limit': len(items) or 20, 'total': len(items)}
        return {'list': [], 'page': 1, 'pagecount': 1, 'limit': 20, 'total': 0}

    def searchContent(self, key, quick='1', pg='1', *args, **kwargs):
        items = self._search(key)
        return {'list': [self._to_vod(it) for it in items], 'page': 1,
                'pagecount': 1, 'limit': len(items) or 20, 'total': len(items)}

    def detailContent(self, ids):
        if isinstance(ids, (list, tuple)):
            vid = ids[0] if ids else ''
        else:
            vid = str(ids)
        info = self._unvid(vid)
        share = info.get('u') or ''
        if not share:
            return {'list': []}
        disk_key = info.get('d') or ''
        label = DISK_INFO.get(disk_key, (disk_key or '网盘', 'quark'))[0]
        pwd = info.get('p') or ''
        note = info.get('n') or ''
        lines = ['网盘：' + label, '链接：' + share]
        if pwd:
            lines.append('提取码：' + pwd)
        if info.get('t'):
            lines.append('更新：' + str(info['t'])[:19].replace('T', ' '))
        if info.get('s'):
            lines.append('来源：' + str(info['s']))
        lines.append('（勾勾的分享链接需在网盘 App/网页里打开保存，本站不提供在线播放）')
        vod = {
            'vod_id': vid,
            'vod_name': note,
            'vod_pic': '%s/assets/icons/%s.png' % (self.site, DISK_INFO.get(disk_key, ('', 'quark'))[1]),
            'vod_content': '\n'.join(lines),
            'vod_play_from': '网盘链接',
            'vod_play_url': (note or label) + '$' + share,
        }
        return {'list': [vod]}

    def playerContent(self, flag, id, vipFlags=None, *args, **kwargs):
        url = str(id or '').strip()
        if url.startswith('http'):
            return {'parse': 0, 'playUrl': '', 'url': url,
                    'header': {'User-Agent': UA, 'Referer': self.site + '/'}}
        info = self._unvid(url)
        share = info.get('u') or ''
        return {'parse': 0, 'playUrl': '', 'url': share,
                'header': {'User-Agent': UA, 'Referer': self.site + '/'}}

    def isVideoFormat(self, url):
        return False

    def manualVideoCheck(self):
        return False

    def localProxy(self, param):
        return None

    def destroy(self):
        return None