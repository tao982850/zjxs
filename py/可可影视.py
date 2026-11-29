# -*- coding: utf-8 -*-
# 可可影视 v1.0（站点 www.kkys04.com）—— 替代 csp_XBPQ JSON 规则版
# 影视 5.9.0 适配要点：init 不联网、playerContent 仅返回 {header,parse,url}、纯标准库网络层、
# 取流首字节探测 + 同集自动换源、列表/详情 HTML 直解（不再依赖 rdul 脚本与 [工具:*] 指令）
#
# 站点结构（实测 2026-11-29）：
#   列表/分类卡片：<div class="module-item"> + <a href="/detail/{id}.html">
#                  封面在每个卡片有两张 data-original，第一张是 logo_placeholder 占位图，第二张才是真封面（相对路径 /vod1/...）
#   详情页：detail-title 内 3 个 <strong>（首尾是水印域名）、detail-tags-item（年/地区/类型）、
#          detail-info-row（导演/演员/首映/片长/备注）、detail-desc（简介）
#   线路：<span class="source-item-label"> 与 <div class="episode-list"> 一一对应（顺序一致）
#   选集：<a href="/play/{vid}-{line}-{epid}.html">
#   播放：播放页内 const playSource = { src: "https://...index.m3u8?appId=kkdy&sign=...&timestamp=..." }
#         明文直链，无需 AES；约 5/16 条线路有明文，其余需换源
#   搜索：/search?t={t}&k={kw}，t 取自任意页面 <input type="hidden" name="t" value="...">，URL 编码必须把 + 编成 %2B
import sys, re, json, time, threading, ssl
import urllib.request, urllib.error
from urllib.parse import quote
import html as _ht
sys.path.append('..')

UA = 'Mozilla/5.0 (iPhone; CPU iPhone OS 13_2_3 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/13.0.3 Mobile/15E148 Safari/604.1'
HOST = 'https://www.kkys04.com'
PIC_HOST = 'https://www.kkys04.com'   # 封面相对路径补全域名；若真机封面仍 403，可改这里或改用占位图
CATS = [('1', '电影'), ('2', '电视剧'), ('4', '综艺'), ('3', '动漫'), ('6', '短剧')]
_PH = 'logo_placeholder'

_SSL = ssl.create_default_context()
_SSL.check_hostname = False
_SSL.verify_mode = ssl.CERT_NONE


def _req(url, headers=None, timeout=10):
    hd = {'User-Agent': UA, 'Accept-Encoding': 'identity'}
    if headers:
        hd.update(headers)
    rq = urllib.request.Request(url, headers=hd)
    try:
        r = urllib.request.urlopen(rq, timeout=timeout, context=_SSL)
        return r.getcode(), r.headers, r.read()
    except urllib.error.HTTPError as e:
        try:
            b = e.read() or b''
        except Exception:
            b = b''
        return e.code, e.headers, b


def _txt(s):
    s = re.sub(r'<[^>]+>', ' ', s or '')
    s = _ht.unescape(re.sub(r'\s+', ' ', s))
    return s.strip()


def _hv(hd, name, d=''):
    if not hd:
        return d
    try:
        v = hd.get(name)
        if v is not None:
            return v
    except Exception:
        pass
    try:
        for k in hd.keys():
            if str(k).lower() == name.lower():
                return hd[k]
    except Exception:
        pass
    return d


try:
    from base.spider import Spider
except ImportError:
    class Spider:
        def fetch(self, url, headers=None, **kw):
            kw.pop('timeout', None)
            st, hd, body = _req(url, headers=headers, timeout=15)
            return body


class Spider(Spider):
    def init(self, *a, **kw):
        self.ua = UA
        self.base = HOST
        self._hm = None      # 首页缓存 (ts, data)
        self._t = ('', 0)    # 搜索 t 缓存 (t, ts)
        self._cur = {}       # 当前详情页线路/选集映射
        self._good = {}      # vid -> 上次可播线路
        # 不联网

    # ---------- 基础 ----------
    def _head(self, ref=None):
        return {'User-Agent': self.ua, 'Referer': ref or (HOST + '/'), 'Accept': '*/*'}

    def _get(self, url, timeout=10, ref=None):
        st, hd, body = _req(url, headers=self._head(ref), timeout=timeout)
        return st, body.decode('utf-8', 'replace') if body else ''

    def _pic(self, p):
        p = (p or '').strip()
        if not p or _PH in p:
            return ''
        if p.startswith('//'):
            return 'https:' + p
        if p.startswith('http'):
            return p
        if p.startswith('/'):
            return PIC_HOST + p
        return PIC_HOST + '/' + p

    # ---------- 列表解析 ----------
    def _items(self, page):
        out = []
        for blk in re.findall(r'<div class="module-item">(.*?)</a>', page, re.S):
            m = re.search(r'href="/detail/(\d+)\.html"', blk)
            if not m:
                continue
            vid = m.group(1)
            pic = ''
            for p in re.findall(r'data-original="([^"]*)"', blk):
                if p.startswith('http') or _PH in p:
                    continue
                pic = self._pic(p)
                break
            name = ''
            for tt in re.findall(r'<div class="v-item-title"[^>]*>(.*?)</div>', blk, re.S):
                tt = _txt(tt)
                if tt and 'kekys' not in tt and '可可影视' not in tt:
                    name = tt
                    break
            if not name:
                mm = re.search(r'title="([^"]*)"', blk)
                name = _txt(mm.group(1)) if mm else ''
            remark = ''
            mm = re.search(r'<div class="v-item-bottom">\s*<span>(.*?)</span>', blk, re.S)
            if mm:
                remark = _txt(mm.group(1))
            if not remark:
                mm = re.search(r'<span>\s*豆瓣[:：]?\s*([\d.]+)\s*分\s*</span>', blk)
                if mm:
                    remark = '豆瓣' + mm.group(1)
            out.append({'vod_id': vid, 'vod_name': name, 'vod_pic': pic, 'vod_remarks': remark})
        if not out:
            out = self._search_items(page)
        return out

    def _search_items(self, page):
        out = []
        marks = list(re.finditer(r'<a href="/detail/(\d+)\.html" class="search-result-item">', page))
        for i, m in enumerate(marks):
            start = m.end()
            end = marks[i + 1].start() if i + 1 < len(marks) else page.find('search-result-pagination')
            if end < 0:
                end = start + 5000
            blk = page[start:end]
            pic = ''
            for p in re.findall(r'data-original="([^"]*)"', blk):
                if p.startswith('http') or _PH in p:
                    continue
                pic = self._pic(p)
                break
            mm = re.search(r'title="([^"]*)"', blk)
            name = _txt(mm.group(1)) if mm else ''
            remark = ''
            mm = re.search(r'<div class="search-result-item-header">\s*<div>(.*?)</div>', blk, re.S)
            if mm:
                remark = _txt(mm.group(1))
            out.append({'vod_id': m.group(1), 'vod_name': name, 'vod_pic': pic, 'vod_remarks': remark})
        return out

    # ---------- 首页 / 分类 ----------
    def homeVod(self, *a, **kw):
        return self.homeVideoContent(*a, **kw)

    def homeContent(self, filter=False, *a, **kw):
        r = {'class': [{'type_id': k, 'type_name': v} for k, v in CATS]}
        if filter:
            r['filters'] = {}
        try:
            r['list'] = self.homeVideoContent().get('list', [])
        except Exception:
            r['list'] = []
        return r

    def homeVideoContent(self, *a, **kw):
        c = self._hm
        if c and time.time() - c[0] < 60:
            return c[1]
        res = {'list': []}
        for _ in range(2):
            st, page = self._get(HOST + '/')
            if st == 200 and 'module-item' in page:
                items = self._items(page)
                seen = set()
                uniq = [x for x in items if x['vod_id'] not in seen and not seen.add(x['vod_id'])][:80]
                res = {'list': uniq}
                self._hm = (time.time(), res)
                break
            time.sleep(0.3)
        return res

    def categoryContent(self, tid, pg=1, filter=False, extend='', *a, **kw):
        cid = str(tid).split('|')[0]
        try:
            pn = max(int(str(pg)), 1)
        except Exception:
            pn = 1
        url = '%s/show/%s--------%d.html' % (HOST, cid, pn)
        items = []
        for _ in range(2):
            st, page = self._get(url)
            if st == 200 and 'module-item' in page:
                items = self._items(page)
                break
            time.sleep(0.3)
        return {'page': pn, 'pagecount': (pn + 1 if len(items) >= 18 else pn),
                'limit': 20, 'total': len(items), 'list': items}

    # ---------- 搜索 ----------
    def _tk(self):
        t, ts = self._t
        if t and time.time() - ts < 600:
            return t
        st, page = self._get(HOST + '/')
        m = re.search(r'name="t"\s+value="([^"]+)"', page) or re.search(r'name="t"[^>]*value="([^"]+)"', page)
        if m:
            self._t = (m.group(1), time.time())
            return m.group(1)
        return ''

    def searchContent(self, key, quick=False, pg='1', *a, **kw):
        t = self._tk()
        if not t:
            return {'list': []}
        url = '%s/search?t=%s&k=%s' % (HOST, quote(t, safe=''), quote(str(key)))
        st, page = self._get(url)
        return {'list': self._items(page) if st == 200 else [], 'page': 1}

    # ---------- 详情 ----------
    def detailContent(self, ids, *a, **kw):
        raw = ids[0] if isinstance(ids, list) else ids
        m = re.search(r'(\d+)', str(raw or ''))
        vid = m.group(1) if m else ''
        if not vid:
            return {'list': []}
        st, page = self._get('%s/detail/%s.html' % (HOST, vid))
        if st != 200:
            return {'list': []}

        name = ''
        for blk in re.findall(r'<div class="detail-title">(.*?)</div>', page, re.S):
            for s2 in re.findall(r'<strong>(.*?)</strong>', blk, re.S):
                s2 = _txt(s2)
                if s2 and '𝕜' not in s2 and 'kekys' not in s2 and 'kkys' not in s2.lower():
                    name = s2
                    break
            if name:
                break
        if not name:
            mm = re.search(r'<title>(.*?)-', page, re.S)
            name = _txt(mm.group(1)) if mm else vid

        pic = ''
        mm = re.search(r'<div class="detail-pic">(.*?)</div>', page, re.S)
        if mm:
            for p in re.findall(r'data-original="([^"]*)"', mm.group(1)):
                if p.startswith('http') or _PH in p:
                    continue
                pic = self._pic(p)
                break

        tags = [x for x in (_txt(y) for y in re.findall(r'class="detail-tags-item"[^>]*>(.*?)</a>', page, re.S)) if x]
        year = next((x for x in tags if re.fullmatch(r'(19|20)\d{2}', x)), '')
        rest = [x for x in tags if x != year]
        area = rest[0] if rest else ''
        cls = rest[1] if len(rest) > 1 else ''

        info = {}
        for m in re.finditer(r'<div class="detail-info-row">\s*<div class="detail-info-row-side">(.*?)</div>'
                             r'\s*<div class="detail-info-row-main">(.*?)</div>\s*</div>', page, re.S):
            info[_txt(m.group(1)).rstrip(':：')] = _txt(m.group(2))
        if not year:
            yy = re.search(r'(19|20)\d{2}', info.get('首映', '') or '')
            year = yy.group(0) if yy else ''

        desc = ''
        mm = re.search(r'<div class="detail-desc">(.*?)</div>', page, re.S)
        if mm:
            desc = _txt(mm.group(1))

        names = [_txt(x) for x in re.findall(r'<span class="source-item-label">(.*?)</span>', page, re.S)]
        blocks = re.findall(r'<div class="episode-list"[^>]*>(.*?)</div>', page, re.S)

        lines = []   # [(name, [href], [集标题])]
        idx = {}
        used = set()
        for i, bk in enumerate(blocks):
            hrefs = re.findall(r'href="(/play/[^"]+)"', bk)
            if not hrefs:
                continue
            titles = [_txt(x).replace('#', '-').replace('$', '|')
                      for x in re.findall(r'<a href="/play/[^"]+"[^>]*>(.*?)</a>', bk, re.S)]
            nm = names[i] if i < len(names) and names[i] else ('线路%d' % (i + 1))
            if nm in used:
                nm = '%s-%d' % (nm, i + 1)
            used.add(nm)
            lines.append((nm, hrefs, titles))
            for pi, h in enumerate(hrefs):
                if h not in idx:
                    idx[h] = (len(lines) - 1, pi)

        if not lines:
            return {'list': []}

        g = self._good.get(vid)
        if g:
            for i, it in enumerate(lines):
                if it[0] == g and i > 0:
                    lines.insert(0, lines.pop(i))
                    break

        play_from = '$$$'.join(it[0] for it in lines)
        play_url = '$$$'.join(
            '#'.join('%s$%s' % ((t or '正片'), h) for t, h in zip(it[2], it[1]))
            for it in lines)

        self._cur = {'vid': vid, 'lines': lines, 'idx': idx, 'ts': time.time()}
        d = {'vod_id': vid, 'vod_name': name, 'vod_pic': pic, 'vod_year': year,
             'vod_area': area, 'vod_class': cls, 'vod_actor': info.get('演员', ''),
             'vod_director': info.get('导演', ''), 'vod_content': desc,
             'vod_remarks': info.get('备注', '') or info.get('状态', ''),
             'vod_play_from': play_from, 'vod_play_url': play_url}
        return {'list': [d]}

    # ---------- 播放 ----------
    def _play_src(self, url):
        st, page = self._get(url)
        if st != 200:
            return ''
        for m in re.finditer(r'src\s*:\s*["\']([^"\']+)["\']', page):
            u = m.group(1).strip()
            if u.startswith('http'):
                return u
        return ''

    def _ok_src(self, src):
        """播放页渲染出的 src 多为 .../index.m3u8；带流后缀直接采信（省 2-4s 探测），无后缀才探测。"""
        if re.search(r'\.(m3u8|mp4|flv|ts)(\?|$)', str(src).split('?')[0], re.I):
            return True
        return self._probe(src)

    def _probe(self, u, timeout=3.5):
        try:
            hd = self._head()
            hd['Range'] = 'bytes=0-1023'
            st, rh, body = _req(u, headers=hd, timeout=timeout)
        except Exception:
            return False
        if st not in (200, 206, 416):
            return False
        b = (body or b'')[:512]
        if b.startswith(b'#EXTM3U') or b.startswith(b'#EXTINF'):
            return True
        if b'ftyp' in b[:64] or b[:4] == b'\x1a\x45\xdf\xa3' or (b and b[0] == 0x47):
            return True
        ct = str(_hv(rh, 'Content-Type')).lower()
        return 'mpegurl' in ct or ct.startswith('video/')

    def _alts(self, path):
        cur = self._cur or {}
        lines = cur.get('lines') or []
        idx = cur.get('idx') or {}
        if path not in idx:
            return []
        li, pi = idx[path]
        out = []
        for j, it in enumerate(lines):
            if j != li and pi < len(it[1]):
                out.append((it[0], it[1][pi]))
        return out

    def playerContent(self, flag, id, vipFlags=None, *a, **kw):
        path = str(id)
        url = path if path.startswith('http') else (HOST + path if path.startswith('/') else HOST + '/' + path)
        nm0 = str(flag or '')
        head = self._head()
        try:
            src = self._play_src(url)
            if src and self._ok_src(src):
                self._mark(nm0)
                return {'parse': 0, 'url': src, 'header': head}
            tried = 0
            for nm, h2 in self._alts(path):
                if tried >= 3:
                    break
                tried += 1
                u2 = h2 if h2.startswith('http') else HOST + h2
                s2 = self._play_src(u2)
                if s2 and self._ok_src(s2):
                    self._mark(nm)
                    return {'parse': 0, 'url': s2, 'header': head}
            if src:
                self._mark(nm0)
                return {'parse': 0, 'url': src, 'header': head}
        except Exception:
            pass
        return {'parse': 1, 'url': url, 'header': head}

    def _mark(self, nm):
        vid = (self._cur or {}).get('vid')
        if vid and nm:
            self._good[vid] = nm