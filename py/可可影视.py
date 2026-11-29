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
import sys, re, json, time, threading, hashlib
try:
    import ssl
except Exception:          # 极少数裁剪过的宿主 python 没有 ssl 模块，不能让加载就此失败
    ssl = None
import urllib.request, urllib.error
import http.server
from urllib.parse import quote, urljoin, parse_qs, urlparse, unquote
import html as _ht
sys.path.append('..')

UA = 'Mozilla/5.0 (iPhone; CPU iPhone OS 13_2_3 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/13.0.3 Mobile/15E148 Safari/604.1'
HOST = 'https://www.kkys04.com'
PIC_HOST = 'https://www.kkys04.com'   # 封面相对路径补全域名；若真机封面仍 403，可改这里或改用占位图
CATS = [('1', '电影'), ('2', '电视剧'), ('4', '综艺'), ('3', '动漫'), ('6', '短剧')]
_PH = 'logo_placeholder'

_SSL = None
if ssl is not None:
    try:
        _SSL = ssl.create_default_context()
        _SSL.check_hostname = False
        _SSL.verify_mode = ssl.CERT_NONE
    except Exception:      # 某些 Android 环境取 CA 路径会抛异常
        try:
            _SSL = ssl._create_unverified_context()
        except Exception:
            _SSL = None


def _req(url, headers=None, timeout=10, maxbytes=0):
    """maxbytes>0 时只读到这么多就断开（探测清单/分片用，避免整份 200KB 清单白下载）。"""
    hd = {'User-Agent': UA, 'Accept-Encoding': 'identity'}
    if headers:
        hd.update(headers)
    rq = urllib.request.Request(url, headers=hd)
    try:
        r = urllib.request.urlopen(rq, timeout=timeout, context=_SSL)
        code, rh = r.getcode(), r.headers
        body = r.read(maxbytes) if maxbytes else r.read()
        try:
            r.close()
        except Exception:
            pass
        return code, rh, body
    except urllib.error.HTTPError as e:
        try:
            b = e.read() or b''
        except Exception:
            b = b''
        return e.code, e.headers, b


_WAF = {'ck': '', 'ts': 0}   # cdndefend_js_cookie（站点 2026-11-29 起对无 cookie 请求返回 HTTP 850 挑战页）


def _waf_solve(html):
    """解析 cdndefend 挑战页：旋转字符串数组 → 取 40 位种子 c 与下标 → 暴力 SHA1 找 i，
    使 sha1(c+i) 第 n1、n1+1 字节为 0xB0、0x0B；cookie 值为数组首项 + c + i。"""
    try:
        m = re.search(r"const a0_0x2a54=\[(.*?)\];", html, re.S)
        if not m:
            return ''
        items = re.findall(r"'([^']*)'", m.group(1))
        n = re.search(r"\(a0_0x2a54,\s*0x([0-9a-fA-F]+)\)", html)
        if not items or len(items) < 3 or not n:
            return ''
        k = int(n.group(1), 16) % len(items)
        rot = items[k:] + items[:k]
        c = rot[2]
        n1 = int(c[0], 16)
        i = 0
        while i < 3000000:
            d = hashlib.sha1((c + str(i)).encode()).digest()
            if d[n1] == 0xB0 and d[n1 + 1] == 0x0B:
                return rot[0] + c + str(i)
            i += 1
    except Exception:
        pass
    return ''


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


RANK_BY_BITRATE = True   # 详情页按码率从高到低排列线路（站点线路名与真实清晰度无关，如“4K”实为 1080P/800kbps）
RANK_PROBE = False       # True=进详情时现场探测码率（准但慢、且易被站点限流）；False=用实测学习值+经验表（详情页不额外发请求）
RANK_BUDGET = 5.0        # RANK_PROBE=True 时的探测预算（秒）

# 线路经验码率（kbps，来自 2026-11-29 实测：master BANDWIDTH / ffprobe 分片估算）。
# 仅用于首次排序的先验值；播放成功后会以实测值覆盖（见 _learn）。站点新增线路名默认 0（排后）。
LINE_PRIOR = {
    'IK线路': 4996, 'FF线路': 800, '蓝光3': 800,
    'HN线路': 503, '蓝光7': 503, 'XL线路': 503, 'JY线路': 503, 'SB线路': 503, 'GS线路': 503,
    '蓝光9': 431,
}

PIC_MODE = 'proxy'   # proxy=插件本地转发（能补 Referer/UA，源站 403 时自动落到占位图）；direct=直接给源站地址；placeholder=统一占位图
PIC_PH = 'https://vf.jzxjlj.com/vod_pc_static_kkdy/images/p/logo_placeholder_vertical.png?ver=aabdssds'


class _PicHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *a):
        pass

    def do_GET(self):
        try:
            q = parse_qs(urlparse(self.path).query)
            u = unquote(q.get('u', [''])[0])
            if u.startswith('http'):
                hd = {'User-Agent': UA, 'Referer': HOST + '/', 'Accept': 'image/*,*/*;q=0.8'}
                if _WAF['ck']:
                    hd['Cookie'] = _WAF['ck']
                st, rh, body = _req(u, headers=hd, timeout=8)
                if st in (200, 206) and body:
                    ct = str(_hv(rh, 'Content-Type') or 'image/jpeg')
                    if not ct.startswith('image/'):
                        ct = 'image/jpeg'
                    self.send_response(200)
                    self.send_header('Content-Type', ct)
                    self.send_header('Content-Length', str(len(body)))
                    self.send_header('Cache-Control', 'public, max-age=86400')
                    self.end_headers()
                    self.wfile.write(body)
                    return
        except Exception:
            pass
        self.send_response(302)
        self.send_header('Location', PIC_PH)
        self.send_header('Content-Length', '0')
        self.end_headers()


_pic_srv = {'srv': None, 'port': 0}


def _picsrv():
    """按需起一个只监听 127.0.0.1 的图片转发服务；失败返回 0（调用方回退直链）。"""
    if _pic_srv['srv'] is not None:
        return _pic_srv['port']
    try:
        srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _PicHandler)
        srv.daemon_threads = True
        t = threading.Thread(target=srv.serve_forever)
        t.daemon = True
        t.start()
        _pic_srv['srv'] = srv
        _pic_srv['port'] = srv.server_address[1]
        return _pic_srv['port']
    except Exception:
        _pic_srv['srv'] = None
        _pic_srv['port'] = 0
        return 0


try:
    from base.spider import Spider
except Exception:          # 不同内核的 base.spider 可能抛非 ImportError，一律降级到自带基类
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
        self._rk = {}        # vid -> (ts, {线路名: (height, bitrate)}) 码率探测快照
        self._lm = {}        # 线路名 -> (height, bitrate) 跨片复用：站点线路名与 CDN 固定，探一次即可
        self._sc = {}        # play 页 url -> (ts, src) 取流地址短缓存（详情探测后播放可直接命中）
        self._good = {}      # vid -> 上次可播线路
        self._bad = {}       # 线路名 -> 判定坏线路的时间（CDN 级，TTL 600s）
        # 不联网

    # ---------- 基础 ----------
    def _head(self, ref=None):
        return {'User-Agent': self.ua, 'Referer': ref or (HOST + '/'), 'Accept': '*/*'}

    def _site(self, url, timeout=10, maxbytes=0):
        """访问站点页面：自动带 cdndefend cookie，遇 850 挑战页现解现试。"""
        hd = self._head()
        if _WAF['ck']:
            hd['Cookie'] = _WAF['ck']
        st, rh, body = _req(url, headers=hd, timeout=timeout, maxbytes=maxbytes)
        if st == 850 or (body and b'cdndefend' in body[:600]):
            ck = _waf_solve((body or b'').decode('utf-8', 'replace'))
            if ck:
                _WAF['ck'] = ck
                _WAF['ts'] = time.time()
                hd = self._head()
                hd['Cookie'] = ck
                st, rh, body = _req(url, headers=hd, timeout=timeout, maxbytes=maxbytes)
        return st, rh, body

    def _get(self, url, timeout=10, ref=None):
        st, hd, body = self._site(url, timeout=timeout)
        return st, body.decode('utf-8', 'replace') if body else ''

    def _pic(self, p):
        p = (p or '').strip()
        if not p or _PH in p:
            return ''
        if p.startswith('//'):
            p = 'https:' + p
        if not p.startswith('http'):
            p = PIC_HOST + (p if p.startswith('/') else '/' + p)
        if PIC_MODE == 'placeholder':
            return PIC_PH
        if PIC_MODE == 'proxy':
            port = _picsrv()
            if port:
                return 'http://127.0.0.1:%d/i?u=%s' % (port, quote(p, safe=''))
        return p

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
                if s2 and '\U0001d55c' not in s2 and 'kekys' not in s2 and 'kkys' not in s2.lower():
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

        if RANK_BY_BITRATE:                             # 按码率从高到低排线路
            try:
                sc = self._probe_scores(vid, lines) if RANK_PROBE else self._score_of(lines)
                if sc:
                    base = {it[0]: i for i, it in enumerate(lines)}

                    def k(it):
                        v = sc.get(it[0]) or (0, 0)
                        return (0 if v[1] > 0 else 1, -v[1], -v[0], base[it[0]])

                    lines.sort(key=k)
            except Exception:
                pass

        if self._bad:                                   # 已判定坏掉的 CDN 线路排到最后，避免默认选中黑屏线路
            now = time.time()
            lines.sort(key=lambda it: 1 if (self._bad.get(it[0]) and now - self._bad[it[0]] < 600) else 0)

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
        c = self._sc.get(url)
        if c and time.time() - c[0] < 90:
            return c[1]
        st, page = self._get(url)
        src = ''
        if st == 200:
            for m in re.finditer(r'src\s*:\s*["\']([^"\']+)["\']', page):
                u = m.group(1).strip()
                if u.startswith('http'):
                    src = u
                    break
        if len(self._sc) > 300:
            self._sc.clear()
        self._sc[url] = (time.time(), src)
        return src

    def _seg_ok(self, b):
        """分片真实性：TS 同步字节 0x47 / fMP4 ftyp|moof|styp|sidx / AAC ADTS 0xFFF。"""
        b = b or b''
        if len(b) >= 188 and b[0] == 0x47:
            return True
        if len(b) >= 12 and b[4:8] in (b'ftyp', b'moof', b'styp', b'sidx'):
            return True
        if len(b) >= 7 and b[0] == 0xFF and (b[1] & 0xF0) == 0xF0:
            return True
        return False

    def _stream_ok(self, u, depth=0):
        """线路可用性判定：清单能取 + 首个分片真是媒体数据。
        站点部分 CDN（IP 直连 142.248.96.x:21302）会返回 200 + Content-Type: video/mp2t 但正文只有 3 字节 'OK'，
        播放器据此判成坏分片 → 黑屏空白，所以必须下探到分片这一层。"""
        try:
            hd = self._head()
            hd['Range'] = 'bytes=0-4095'
            st, rh, body = _req(u, headers=hd, timeout=3, maxbytes=4096)
        except Exception:
            return False
        if st not in (200, 206) or not body:
            return False
        b = body
        if not b.startswith(b'#EXTM3U'):
            return self._seg_ok(b)
        txt = b.decode('utf-8', 'replace')
        if '#EXT-X-STREAM-INF' in txt:                    # 主清单：正规 HLS 即判可用（再拉子清单会因慢 CDN 超时误杀）
            return True
        seg = ''
        for ln in txt.splitlines():
            ln = ln.strip()
            if ln and not ln.startswith('#'):
                seg = ln
                break
        if not seg:
            return False
        try:
            hd2 = self._head()
            hd2['Range'] = 'bytes=0-1023'
            st2, rh2, b2 = _req(urljoin(u, seg), headers=hd2, timeout=3, maxbytes=1024)
        except Exception:
            return False
        if st2 not in (200, 206):
            return False
        return self._seg_ok(b2)

    # ---------- 码率探测（用于线路排序） ----------
    def _seg_size(self, u):
        """分片字节数：优先 Content-Range 的总长度，其次 Content-Length，最后实拉 256KB。"""
        try:
            hd = self._head()
            hd['Range'] = 'bytes=0-0'
            st, rh, _b = _req(u, headers=hd, timeout=4, maxbytes=1)
            m = re.search(r'/(\d+)\s*$', str(_hv(rh, 'Content-Range') or ''))
            if m:
                return int(m.group(1))
            cl = str(_hv(rh, 'Content-Length') or '')
            if cl.isdigit():
                return int(cl)
            hd2 = self._head()
            hd2['Range'] = 'bytes=0-262143'
            st2, rh2, b2 = _req(u, headers=hd2, timeout=4, maxbytes=262144)
            if st2 in (200, 206):
                return len(b2 or b'')
        except Exception:
            pass
        return 0

    def _seg_meta(self, m3u8_url):
        """返回 (height, bitrate_bps)：master 取最大 RESOLUTION/BANDWIDTH；media 用首分片字节数/时长估算。"""
        try:
            st, rh, body = _req(m3u8_url, headers=self._head(), timeout=4, maxbytes=16384)
        except Exception:
            return (0, 0)
        if st not in (200, 206) or not body or not body.startswith(b'#EXTM3U'):
            return (0, 0)
        txt = body.decode('utf-8', 'replace')
        if '#EXT-X-STREAM-INF' in txt:
            best = (0, 0)
            for m in re.finditer(r'#EXT-X-STREAM-INF:([^\r\n]+)', txt):
                ln = m.group(1)
                h = 0
                bw = 0
                r = re.search(r'RESOLUTION=(\d+)x(\d+)', ln)
                if r:
                    h = int(r.group(2))
                b = re.search(r'BANDWIDTH=(\d+)', ln)
                if b:
                    bw = int(b.group(1))
                if bw > best[1] or (bw == best[1] and h > best[0]):
                    best = (h, bw)
            return best
        dur = 0.0
        seg = ''
        for ln in txt.splitlines():
            ln = ln.strip()
            if ln.startswith('#EXTINF:'):
                try:
                    dur = float(ln[8:].split(',')[0])
                except Exception:
                    dur = 0.0
            elif ln and not ln.startswith('#') and not seg:
                seg = ln
                if dur:
                    break
        if not seg or dur <= 0:
            return (0, 0)
        size = self._seg_size(urljoin(m3u8_url, seg))
        if not size:
            return (0, 0)
        return (0, int(size * 8 / dur))

    def _score_of(self, lines):
        """详情页排序用的码率：优先实测学习值，其次经验表，都没有则为 0（排最后、保持原序）。"""
        out = {}
        for it in lines:
            nm = it[0]
            if nm in self._lm:
                out[nm] = self._lm[nm]
            else:
                bw = LINE_PRIOR.get(nm, 0)
                out[nm] = (0, bw * 1000)
        return out

    def _learn(self, nm, src):
        """播放成功后异步回填该线路的真实码率，供后续详情页排序直接使用。"""
        try:
            r = self._seg_meta(src)
            if r and r[1] > 0:
                self._lm[nm] = r
        except Exception:
            pass

    def _kick_learn(self, nm, src):
        if not nm or not src:
            return
        t = threading.Thread(target=self._learn, args=(nm, src))
        t.daemon = True
        t.start()

    def _probe_scores(self, vid, lines):
        c = self._rk.get(vid) if vid else None
        if c and time.time() - c[0] < 600:
            return c[1]
        out = {}
        need = []
        for it in lines:
            nm = it[0]
            if nm in self._lm:                 # 已知线路码率：跨片复用，不再请求
                out[nm] = self._lm[nm]
            elif it[1] and not self._is_bad(nm):
                need.append((nm, it[1][0]))
            else:
                out[nm] = (0, 0)
        if not need:
            if vid:
                self._rk[vid] = (time.time(), out)
            return out
        lk = threading.Lock()
        sem = threading.Semaphore(6)           # 并发压低，避免站点/ CDN 限流导致大面积探测失败

        def run(nm, href):
            r = (0, 0)
            try:
                with sem:
                    u = href if str(href).startswith('http') else HOST + str(href)
                    src = self._play_src(u)
                    if src:
                        r = self._seg_meta(src)
            except Exception:
                r = (0, 0)
            with lk:
                out[nm] = r
                if r[1] > 0:
                    self._lm[nm] = r

        ths = []
        for nm, href in need:
            t = threading.Thread(target=run, args=(nm, href))
            t.daemon = True
            t.start()
            ths.append(t)
        end = time.time() + RANK_BUDGET
        for t in ths:
            left = end - time.time()
            if left <= 0:
                break
            t.join(left)
        snap = dict(out)          # 快照：超时后仍在跑的线程不会再改动缓存内容
        if vid:
            self._rk[vid] = (time.time(), snap)
        return snap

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
        vid = str((self._cur or {}).get('vid') or '')
        try:
            # 候选顺序：已知好线路 > 当前线路 > 其他未判坏线路；全部并发，谁先验证通过谁先用
            order = []
            g = self._good.get(vid)
            if g:
                for nm, h2 in self._alts(path):
                    if nm == g:
                        order.append((nm, h2))
                        break
            order.append((nm0, path))
            for nm, h2 in self._alts(path):
                if nm != nm0 and not any(nm == x[0] for x in order):
                    order.append((nm, h2))
            order = order[:4]

            got, fall = {}, {}
            lk = threading.Lock()

            def run(nm, h2):
                if self._is_bad(nm):              # 已知坏线路（CDN 级回 3 字节 OK）直接跳过
                    return
                s2 = ''
                try:
                    u2 = h2 if str(h2).startswith('http') else HOST + str(h2)
                    s2 = self._play_src(u2)
                except Exception:
                    s2 = ''
                if s2:
                    with lk:
                        fall[nm] = s2
                if s2 and self._stream_ok(s2):
                    with lk:
                        got[nm] = s2
                else:
                    self._badline(nm)

            ths = []
            for nm, h2 in order:
                t = threading.Thread(target=run, args=(nm, h2))
                t.daemon = True
                t.start()
                ths.append(t)
            end = time.time() + 5.5
            while time.time() < end and not got:
                time.sleep(0.05)
            if got:
                nm = next((x for x, _h in order if x in got), list(got)[0])
                self._mark(nm)
                self._bad.pop(nm, None)
                self._kick_learn(nm, got[nm])
                return {'parse': 0, 'url': got[nm], 'header': head}
            if fall:                              # 全部未验证通过：给最靠前的一条，交播放器再试
                nm = next((x for x, _h in order if x in fall), list(fall)[0])
                return {'parse': 0, 'url': fall[nm], 'header': head}
        except Exception:
            pass
        return {'parse': 1, 'url': url, 'header': head}

    def _badline(self, nm):
        if nm:
            self._bad[nm] = time.time()

    def _is_bad(self, nm):
        ts = self._bad.get(nm)
        return bool(ts and time.time() - ts < 600)

    def _mark(self, nm):
        vid = (self._cur or {}).get('vid')
        if vid and nm:
            self._good[vid] = nm