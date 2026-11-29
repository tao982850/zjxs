# -*- coding: utf-8 -*-
# 橘汁TV v1.1 — 适配影视 5.9.0（手机 / 电视）
# 橘汁3.0.2.4 协议端到端打通（TV版3.0.2.3 域名池 gdsaj）
# RSA握手 + AES安全通道 + proto接口；fakePos=3；safeCode32 静态；424 教训：publicParams 数值字段必须 int
#
# v1.1 相对 v1.0 的修复（针对 5.9.0 手机/电视「无法播放」「加载慢」）：
# 1) playerContent 返回键集合严格为 {header, parse, url}，header 为 dict（原版三处 return 均无 header，
#    5.9.0 取流契约不满足 → 播放器拿不到 UA/Referer，电视端尤其直接失败）。
# 2) 网络层改为标准库 urllib，不再顶层 import requests（宿主缺库会表现为「爬虫失败」）。
# 3) 取流后做首字节探测（只认 #EXTM3U / ftyp / TS 同步字节），失败自动切到同集其它线路，
#    解决默认选中网页类/过期 token 线路时点开不播。
# 4) 线路静态排序：.m3u8/.mp4 直链 > 无后缀直链 > 站内 token > 腾讯/爱奇艺/优酷/B站网页（需嗅探，电视端弱）。
# 5) AES 改为查表实现（预计算 ×2/×3/×9/×11/×13/×14），首页 75KB 双段解密 3.2s → 0.4s。
# 6) init 不联网；域名池仅在握手失败时惰性拉取一次（三个 txt 当前已 451 欠费）。
# 7) 超时放宽（握手/接口 8s，探测 3.5s），首页结果缓存 60s。
import sys, json, time, base64, random, re, threading, ssl
import urllib.request, urllib.error
from urllib.parse import quote
sys.path.append('..')

UA = 'okhttp/4.9.0'
HOSTS = ['https://gdsaj.hzhcbkj.cn']
TXT_URLS = ['https://tv-1349250429.cos.ap-guangzhou.myqcloud.com/tv1.txt',
            'https://tv2-1349250429.cos.ap-chengdu.myqcloud.com/tv2.txt',
            'https://tv3-1349250429.cos.ap-shanghai.myqcloud.com/tv3.txt']
CATS = {'1': '电影', '2': '剧集', '3': '综艺', '4': '动漫', '5': '短剧', '6': '直播'}
TID = {'1': 20, '2': 21, '3': 22, '4': 23, '5': 24, '6': 25}
PUB1_N = 0xabf12cd9863632fabb326b52b4f6df1dd8ae74a56168064814a8ca4a3a25bedc811529de1e4ddbe0f5148e8d0f36932a4be91f419ec9ab4b557cb383d50f08d06d4b588533cf0bd1f3d7aa98eeba43ea6d1ddafaf4f7f529590e6e3b2f4f474413aec8a8bde67e0c87bd8dcdc2fb3042bbf919498fd1f2cb702688a2b648b783
PUB1_E = 65537
SAFE32 = 'SGNWTJHSK05SU3NBYITNB2FJD3FNPT0='
SAFESECRET = 'OC1A06E197EF10CF3F6058CA7A803B5E'
VAPP = '3023'

_SSL = ssl.create_default_context()
_SSL.check_hostname = False
_SSL.verify_mode = ssl.CERT_NONE

_STREAM_RE = re.compile(r'\.(m3u8|mp4|flv|ts)(\?|$)', re.I)
_WEB_HOSTS = ('v.qq.com', 'qq.com', 'iqiyi.com', 'youku.com', 'bilibili.com', 'b23.tv',
              'mgtv.com', 'pptv.com', 'le.com', 'sohu.com', 'pplive.com', 'wasu.tv')


def _req(url, data=None, headers=None, timeout=8):
    """标准库 HTTP，返回 (status, headers, body-bytes)。不依赖 requests。"""
    hd = {'User-Agent': UA, 'Accept-Encoding': 'identity'}
    if headers:
        hd.update(headers)
    rq = urllib.request.Request(url, data=data, headers=hd)
    try:
        r = urllib.request.urlopen(rq, timeout=timeout, context=_SSL)
        return r.getcode(), r.headers, r.read()
    except urllib.error.HTTPError as e:
        try:
            body = e.read() or b''
        except Exception:
            body = b''
        return e.code, e.headers, body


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


SBOX = [99,124,119,123,242,107,111,197,48,1,103,43,254,215,171,118,202,130,201,125,250,89,71,240,173,212,162,175,156,164,114,192,183,253,147,38,54,63,247,204,52,165,229,241,113,216,49,21,4,199,35,195,24,150,5,154,7,18,128,226,235,39,178,117,9,131,44,26,27,110,90,160,82,59,214,179,41,227,47,132,83,209,0,237,32,252,177,91,106,203,190,57,74,76,88,207,208,239,170,251,67,77,51,133,69,249,2,127,80,60,159,168,81,163,64,143,146,157,56,245,188,182,218,33,16,255,243,210,205,12,19,236,95,151,68,23,196,167,126,61,100,93,25,115,96,129,79,220,34,42,144,136,70,238,184,20,222,94,11,219,224,50,58,10,73,6,36,92,194,211,172,98,145,149,228,121,231,200,55,109,141,213,78,169,108,86,244,234,101,122,174,8,186,120,37,46,28,166,180,198,232,221,116,31,75,189,139,138,112,62,181,102,72,3,246,14,97,53,87,185,134,193,29,158,225,248,152,17,105,217,142,148,155,30,135,233,206,85,40,223,140,161,137,13,191,230,66,104,65,153,45,15,176,84,187,22]
IS = [0] * 256
for _i, _v in enumerate(SBOX):
    IS[_v] = _i
RCON = [1,2,4,8,16,32,64,128,27,54,108,216,171,77]


def _xt(x):
    x <<= 1
    if x & 256:
        x ^= 0x11b
    return x & 255


def _mul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = _xt(a)
        b >>= 1
    return r


def _mkt(b):
    t = [0] * 256
    for _k in range(256):
        t[_k] = _mul(_k, b)
    return t


# v1.1：乘法表预计算，把逐位循环换成查表（AES 主要耗时在 _mc）
_M2 = _mkt(2); _M3 = _mkt(3); _M9 = _mkt(9); _M11 = _mkt(11); _M13 = _mkt(13); _M14 = _mkt(14)


def _ke(key):
    nk = len(key) // 4
    nr = nk + 6
    w = [list(key[4*i:4*i+4]) for i in range(nk)]
    for i in range(nk, 4 * (nr + 1)):
        t = w[i - 1][:]
        if i % nk == 0:
            t = t[1:] + t[:1]
            t = [SBOX[x] for x in t]
            t[0] ^= RCON[i // nk - 1]
        elif nk > 6 and i % nk == 4:
            t = [SBOX[x] for x in t]
        w.append([w[i - nk][j] ^ t[j] for j in range(4)])
    return w


def _sr(s, dec=False):
    for r in range(1, 4):
        row = s[r][:]
        for c in range(4):
            s[r][c] = row[(c - r) % 4] if dec else row[(c + r) % 4]


def _sbx(s, dec=False):
    T = IS if dec else SBOX
    for r in range(4):
        s[r][0] = T[s[r][0]]; s[r][1] = T[s[r][1]]; s[r][2] = T[s[r][2]]; s[r][3] = T[s[r][3]]


def _mc(s, dec=False):
    if not dec:
        for c in range(4):
            a0 = s[0][c]; a1 = s[1][c]; a2 = s[2][c]; a3 = s[3][c]
            s[0][c] = _M2[a0] ^ _M3[a1] ^ a2 ^ a3
            s[1][c] = a0 ^ _M2[a1] ^ _M3[a2] ^ a3
            s[2][c] = a0 ^ a1 ^ _M2[a2] ^ _M3[a3]
            s[3][c] = _M3[a0] ^ a1 ^ a2 ^ _M2[a3]
    else:
        for c in range(4):
            a0 = s[0][c]; a1 = s[1][c]; a2 = s[2][c]; a3 = s[3][c]
            s[0][c] = _M14[a0] ^ _M11[a1] ^ _M13[a2] ^ _M9[a3]
            s[1][c] = _M9[a0] ^ _M14[a1] ^ _M11[a2] ^ _M13[a3]
            s[2][c] = _M13[a0] ^ _M9[a1] ^ _M14[a2] ^ _M11[a3]
            s[3][c] = _M11[a0] ^ _M13[a1] ^ _M9[a2] ^ _M14[a3]


def _blk(b, w, dec=False):
    s = [[b[r + 4*c] for c in range(4)] for r in range(4)]
    nr = len(w) // 4 - 1
    if not dec:
        for r in range(4):
            for c in range(4):
                s[r][c] ^= w[c][r]
        for n in range(1, nr):
            _sbx(s); _sr(s); _mc(s)
            for r in range(4):
                for c in range(4):
                    s[r][c] ^= w[n * 4 + c][r]
        _sbx(s); _sr(s)
        for r in range(4):
            for c in range(4):
                s[r][c] ^= w[nr * 4 + c][r]
    else:
        for r in range(4):
            for c in range(4):
                s[r][c] ^= w[nr * 4 + c][r]
        for n in range(nr - 1, 0, -1):
            _sr(s, True); _sbx(s, True)
            for r in range(4):
                for c in range(4):
                    s[r][c] ^= w[n * 4 + c][r]
            _mc(s, True)
        _sr(s, True); _sbx(s, True)
        for r in range(4):
            for c in range(4):
                s[r][c] ^= w[c][r]
    return bytes(s[r][c] for c in range(4) for r in range(4))


def aes_ecb(key, data, mode=1, strip=True):
    w = _ke(key)
    out = b''
    if mode:
        pad = 16 - len(data) % 16
        data += bytes([pad]) * pad
        for i in range(0, len(data), 16):
            out += _blk(data[i:i+16], w)
    else:
        for i in range(0, len(data), 16):
            out += _blk(data[i:i+16], w, True)
        if strip and out and 0 < out[-1] <= 16:
            out = out[:-out[-1]]
    return out


def _vi(n):
    o = bytearray()
    while True:
        b = n & 127
        n >>= 7
        if n:
            o.append(b | 128)
        else:
            o.append(b)
            break
    return bytes(o)


def _ld(f, s):
    return _vi(f * 8 + 2) + _vi(len(s)) + s


def _vint(f, n):
    return _vi(f * 8) + _vi(n)


def _pd(b):
    """protobuf 解析（v1.1 补 fixed32/fixed64，越界保护）。"""
    o = []
    i = 0
    n = len(b) if b else 0
    while i < n:
        v = 0; s = 0
        while True:
            if i >= n:
                return o
            x = b[i]; i += 1
            v |= (x & 127) << s; s += 7
            if not x & 128:
                break
        f = v >> 3; w = v & 7
        if w == 0:
            z = 0; s = 0
            while True:
                if i >= n:
                    return o
                x = b[i]; i += 1
                z |= (x & 127) << s; s += 7
                if not x & 128:
                    break
            o.append((f, z))
        elif w == 2:
            ln = 0; s = 0
            while True:
                if i >= n:
                    return o
                x = b[i]; i += 1
                ln |= (x & 127) << s; s += 7
                if not x & 128:
                    break
            o.append((f, b[i:i+ln])); i += ln
        elif w == 5:
            o.append((f, int.from_bytes(b[i:i+4], 'little'))); i += 4
        elif w == 1:
            o.append((f, int.from_bytes(b[i:i+8], 'little'))); i += 8
        else:
            break
    return o


class Spider(Spider):
    def init(self, *a, **kw):
        self.base = HOSTS[0].rstrip('/')
        self.ua = UA
        self.types = dict(CATS)
        self.filters = {}
        self._n = None; self._e = None; self._t0 = 0
        self._sm = {}
        self._lock = threading.Lock()
        self._pool_tried = False
        self._hm = None          # 首页缓存 (ts, data)
        self._uc = {}            # 取流地址缓存 key -> (ts, url)
        self._cur = {}           # 当前详情页线路/剧集映射
        self._good = {}          # vid -> 上次可播线路（同片再次播放时置顶，电视端反复点播更快）
        # v1.1：init 不联网（原版在此起线程拉 3 个域名池 txt，冷启动白耗 4-12s）

    # ---------- 域名池（仅握手失败时兜底，且只试一次） ----------
    def _load_pool(self):
        if self._pool_tried:
            return False
        self._pool_tried = True
        for u in TXT_URLS:
            try:
                st, hd, body = _req(u, timeout=2)
                if st != 200:
                    continue
                d = json.loads(body.decode('utf-8', 'replace'))
                dom = str(d.get('domain') or '').rstrip('/')
                if d.get('enabled') and dom.startswith('http'):
                    self.base = dom
                    return True
            except Exception:
                pass
        return False

    def _rnd(self, n):
        cs = '1234567890ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'
        o = ''; u = set()
        while len(o) < n - 1:
            c = random.choice(cs)
            if c not in u:
                o += c; u.add(c)
        return o + '='

    def _rsa_pkcs1(self, n, e, m):
        k = (n.bit_length() + 7) // 8
        if len(m) > k - 11:
            raise ValueError('msg too long')
        ps = b''
        while len(ps) < k - len(m) - 3:
            ps += bytes([random.randrange(1, 256)])
        em = b'\x00\x02' + ps + b'\x00' + m
        return pow(int.from_bytes(em, 'big'), e, n).to_bytes(k, 'big')

    def _pub_ne(self, b64s):
        d = base64.b64decode(b64s)
        ni = d.rfind(b'\x02\x81\x81')
        n = int.from_bytes(d[ni+4:ni+132], 'big')
        return n, 65537

    def _sig1(self, m):
        return base64.b64encode(self._rsa_pkcs1(PUB1_N, PUB1_E, m)).decode()

    def _hd(self, ts, r16, withsig=True):
        p = {'plat': 'tv', 'vOs': '11', 'vApp': VAPP, 'vName': '3.0.2.3', 'pkg': 'com.exxammpea.a1',
             'appName': '橘汁TV', 'udid': 'a'*32, 'uuid': 'a'*32, 'androidID': 'a'*16, 'chid': '10000',
             'test_timestamp': int(ts), 'young': 0, 'timestamp': int(ts), 'random_str': r16}
        if withsig and self._n:
            p['sig'] = base64.b64encode(self._rsa_pkcs1(self._n, self._e, (ts + r16 + VAPP).encode())).decode()
            z = base64.b64encode(aes_ecb(SAFESECRET.encode(), (ts + r16).encode())).decode()
            p['sig2'] = z[:8]; p['sig3'] = z[8:]
        return {'publicParams': json.dumps(p, separators=(',', ':')),
                'Content-Type': 'application/x-protobuf', 'User-Agent': self.ua,
                'Accept': 'application/x-protobuf'}

    def _hs(self):
        with self._lock:
            self._n = None
            t = str(int(time.time() * 1000)); r = self._rnd(16)
            body = (_vint(1, int(t)) + _ld(2, self._sig1((t + r).encode()).encode())
                    + _ld(3, self._rnd(16).encode()) + _ld(4, r.encode()) + _ld(5, self._rnd(16).encode()))
            try:
                st, hd, ct = _req(self.base + '/api/v5/find/app/zone', data=body,
                                  headers=self._hd(t, r, False), timeout=8)
            except Exception:
                return False
            if st != 200 or not ct:
                return False
            try:
                fields = _pd(ct)
                data = next((v for f, v in fields if f == 3 and isinstance(v, bytes)), b'')
                if not data:
                    return False
                ss = {}
                for f, v in _pd(data):
                    if isinstance(v, bytes):
                        ss[f] = v.decode()
                if len(ss) < 5:
                    return False
                self._n, self._e = self._pub_ne(ss[1] + ss[2] + ss[4] + ss[5])
                self._t0 = time.time()
                return True
            except Exception:
                return False

    def _need_hs(self):
        return (not self._n) or (time.time() - self._t0 > 3600)

    def _call(self, path, par):
        for _ in range(2):
            if self._need_hs():
                if not self._hs():
                    if self._load_pool():          # 域名池兜底：换域名后再试一次握手
                        if not self._hs():
                            return None
                    else:
                        return None
            try:
                t = str(int(time.time() * 1000)); r16 = self._rnd(16); r8 = self._rnd(8); fake = self._rnd(20)
                plain = par + t
                enc = base64.b64encode(aes_ecb(SAFE32.encode(), plain.encode())).decode()
                s3 = r8 + enc
                body = (_ld(1, s3[:20].encode()) + _ld(2, s3[20:].encode()) + _ld(3, fake.encode())
                        + _vint(4, int(t)) + _ld(5, r8.encode()))
                st, hd, ct = _req(self.base + path, data=body, headers=self._hd(t, r16), timeout=8)
            except Exception:
                self._n = None
                continue
            if st == 424:
                self._n = None
                continue
            if st != 200:
                return None
            try:
                return _pd(ct)
            except Exception:
                return None
        return None

    def _dr(self, flds, fn):
        for f, v in flds:
            if f == fn and isinstance(v, bytes):
                return v.decode('utf-8', 'replace')
        return ''

    def _di(self, flds, fn):
        for f, v in flds:
            if f == fn and isinstance(v, int):
                return v
        return 0

    def _cover(self, cv):
        for f, v in _pd(cv or b''):
            if f == 2 and isinstance(v, bytes):
                return v.decode('utf-8', 'replace')
        return ''

    def _list_items(self, ar):
        data = next((v for f, v in ar if f == 3 and isinstance(v, bytes)), b'') if ar else b''
        out = []
        for f, v in _pd(data):
            if f == 1 and isinstance(v, bytes):
                d = _pd(v)
                out.append({'vod_id': str(self._di(d, 3)), 'vod_name': self._dr(d, 5),
                            'vod_pic': self._cover(next((w for g, w in d if g == 2), None)),
                            'vod_remarks': self._dr(d, 13) or (str(self._di(d, 14)) if self._di(d, 14) else '')})
        return out

    def homeVod(self, *a, **kw):
        return self.homeVideoContent(*a, **kw)

    def homeContent(self, filter=False, *a, **kw):
        r = {'class': [{'type_id': k, 'type_name': v} for k, v in self.types.items()]}
        if filter:
            r['filters'] = {}
        try:
            r['list'] = self.homeVideoContent().get('list', [])
        except Exception:
            r['list'] = []
        return r

    def homeVideoContent(self, *a, **kw):
        c = self._hm
        if c and time.time() - c[0] < 60:          # v1.1：首页缓存 60s，切页不再重复解密
            return c[1]
        empty = {'list': []}
        for attempt in (0, 1):
            if self._need_hs():
                if not self._hs():
                    if attempt == 0 and self._load_pool():
                        continue
                    return empty
            try:
                t = str(int(time.time() * 1000)); r16 = self._rnd(16)
                hd = dict(self._hd(t, r16), Accept='application/json')
                st, rh, body = _req(self.base + '/api/ex/v3/security/tag/list', headers=hd, timeout=8)
                if st != 200:
                    continue
                enc = json.loads(body.decode('utf-8', 'replace')).get('data', '')
                if not enc:
                    return empty
                b1 = base64.b64decode(enc)
                m1 = aes_ecb(SAFE32.encode(), b1, 0)
                b2 = base64.b64decode(m1)
                m2 = aes_ecb(SAFESECRET.encode(), b2, 0)
                j = json.loads(m2)
                items = []

                def walk(o):
                    if isinstance(o, dict):
                        vs = o.get('vodList')
                        if isinstance(vs, list):
                            for v in vs:
                                if not isinstance(v, dict):
                                    continue
                                cimg = v.get('coverImage') or {}
                                items.append({'vod_id': str(v.get('id', '')), 'vod_name': v.get('name', ''),
                                              'vod_pic': cimg.get('path', '') if isinstance(cimg, dict) else (v.get('pic') or ''),
                                              'vod_remarks': v.get('remark', '') or (v.get('episodeText') or '')})
                        if isinstance(o.get('carousels'), list):
                            for c2 in o['carousels']:
                                if isinstance(c2, dict) and str(c2.get('link', '')).startswith('/navigate/video?id='):
                                    items.append({'vod_id': str(c2['link']).rsplit('=', 1)[-1], 'vod_name': c2.get('title', ''),
                                                  'vod_pic': c2.get('cover', '') or c2.get('picLink', ''), 'vod_remarks': ''})
                        for v in o.values():
                            walk(v)
                    elif isinstance(o, list):
                        for v in o:
                            walk(v)

                walk(j)
                seen = set(); uniq = []
                for it in items:
                    if it['vod_id'] and it['vod_id'] not in seen:
                        seen.add(it['vod_id']); uniq.append(it)
                        if len(uniq) >= 80:
                            break
                res = {'list': uniq}
                self._hm = (time.time(), res)
                return res
            except Exception:
                continue
        return empty

    def categoryContent(self, tid, pg=1, filter=False, extend='', *a, **kw):
        try:
            pn = max(int(str(pg)), 1)
        except Exception:
            pn = 1
        cid = str(tid).split('|')[0]
        tidn = TID.get(cid, '20')
        ar = self._call('/api/proto/v5/drama/category', 'typeId1=%d&page=%d&pagesize=20' % (tidn, pn))
        items = self._list_items(ar) if ar else []
        return {'page': pn, 'pagecount': (pn + 1 if len(items) >= 20 else pn),
                'limit': 20, 'total': len(items), 'list': items}

    def _rank_path(self, p):
        """0=站内 token / http 直链（需现场取地址，实测多数可直接出 m3u8）
           2=PAN/JD 前缀 token（只能交客户端），3=网页类（需嗅探，电视端弱）"""
        p = str(p or '')
        if p.startswith('http'):
            return 3 if self._web(p) else 0
        if p.startswith('PAN') or p.startswith('JD'):
            return 2
        return 0

    def detailContent(self, ids, *a, **kw):
        vid = str(ids[0] if isinstance(ids, list) else ids or '')
        m = re.search(r'(\d+)', vid)
        vid = m.group(1) if m else ''
        if not vid:
            return {'list': []}
        ar = self._call('/api/proto/v5/drama/getDetail', 'id=' + vid)
        if not ar:
            return {'list': []}
        data = next((v for f, v in ar if f == 3 and isinstance(v, bytes)), b'')
        d = _pd(data)
        name = self._dr(d, 9) or vid
        pic = self._cover(next((w for g, w in d if g == 2), None))
        year = self._di(d, 18); year = str(year) if year else ''
        dct = {'vod_id': vid, 'vod_name': name, 'vod_pic': pic, 'vod_year': year,
               'vod_area': self._dr(d, 1), 'vod_class': self._dr(d, 13), 'vod_director': self._dr(d, 12),
               'vod_actor': self._dr(d, 25), 'vod_content': self._dr(d, 7) or self._dr(d, 6),
               'vod_remarks': self._dr(d, 26), 'vod_play_from': '', 'vod_play_url': ''}
        grp = {}
        order = []
        for f, v in d:
            if f == 29 and isinstance(v, bytes):
                vd = _pd(v)
                src = self._dr(vd, 9); scn = self._dr(vd, 10) or src
                ep = self._di(vd, 13); title = self._dr(vd, 2) or str(ep)
                path = self._dr(vd, 4)
                if not path:
                    continue
                if src not in grp:
                    grp[src] = {'scn': scn, 'eps': {}}; order.append(src)
                if ep not in grp[src]['eps']:
                    grp[src]['eps'][ep] = title.replace('#', '-').replace('$', '|') + '$' + path
        if order:
            # v1.1：直链组保持站点原顺序排前，只把 token / 网页类（需客户端二次解析或嗅探）后置
            keep = [o for o in order if self._rank_path(list(grp[o]['eps'].values())[0].split('$')[-1]) <= 1]
            keep += [o for o in order if o not in keep]
            if 'KZNB' in keep:
                keep.remove('KZNB')
                keep.insert(0, 'KZNB')
            g = self._good.get(vid)
            if g and g in keep:                        # 同片上次可播线路提到最前
                keep.remove(g)
                keep.insert(1 if keep and keep[0] == 'KZNB' else 0, g)
            shown = []; used = set()
            for o in keep:
                n = grp[o].get('scn') or o
                if n in used:
                    n = o
                used.add(n); self._sm[n] = o; shown.append(n)
            dct['vod_play_from'] = '$$$'.join(shown)
            dct['vod_play_url'] = '$$$'.join(
                '#'.join(grp[o]['eps'][k] for k in sorted(grp[o]['eps'].keys())) for o in keep)
            # v1.1：缓存同集各线路，供取流失败时自动换源
            lines = []
            idx = {}
            for o in keep:
                eps = grp[o]['eps']
                paths = [eps[k].split('$')[-1] for k in sorted(eps.keys())]
                lines.append((o, paths))
                for pi, p in enumerate(paths):
                    if p not in idx:
                        idx[p] = (len(lines) - 1, pi)
            self._cur = {'lines': lines, 'idx': idx, 'vid': vid, 'ts': time.time()}
        return {'list': [dct]}

    def searchContent(self, key, quick=False, pg='1', *a, **kw):
        try:
            pn = max(int(str(pg)), 1)
        except Exception:
            pn = 1
        ar = self._call('/api/proto/v5/drama/search', 'searchKeys=%s&page=%d&pagesize=20' % (quote(str(key)), pn))
        return {'list': self._list_items(ar) if ar else [], 'page': pn}

    def _url1(self, src, path):
        key = '%s|%s' % (src, path)
        c = self._uc.get(key)
        if c and time.time() - c[0] < 25:          # 地址带短时效签名，只缓存 25s
            return c[1]
        ar = self._call('/api/proto/v5/videoUsableUrl',
                        'vodPlayFrom=%s&playUrl=%s' % (quote(str(src)), quote(str(path))))
        u = ''
        if ar:
            data = next((v for f, v in ar if f == 3 and isinstance(v, bytes)), b'')
            for f, v in _pd(data):
                if f == 1 and isinstance(v, bytes):
                    u = v.decode('utf-8', 'replace')
        if len(self._uc) > 200:
            self._uc.clear()
        self._uc[key] = (time.time(), u)
        return u

    def _web(self, u):
        l = str(u or '').lower()
        p = l.split('?', 1)[0]
        if p.endswith('.html') or p.endswith('.htm'):
            return True
        for h in _WEB_HOSTS:
            if h in l:
                return True
        for seg in ('/cover/', '/v_show/', '/x/cover/', '/bangumi/play/', '/play/ep'):
            if seg in p:
                return True
        return False

    def _hd_play(self):
        return {'User-Agent': self.ua, 'Referer': self.base + '/', 'Accept': '*/*'}

    def _probe_raw(self, u, timeout=2.2):
        """首字节探测：只认 #EXTM3U / ftyp / TS 同步字节 0x47 / m3u8、video 的 Content-Type。"""
        try:
            hd = dict(self._hd_play()); hd['Range'] = 'bytes=0-1023'
            st, rh, body = _req(u, headers=hd, timeout=timeout)
        except Exception:
            return False
        if st in (401, 403, 404, 410):
            return False
        if st not in (200, 206, 416):
            return False
        ct = str(_hv(rh, 'Content-Type')).lower()
        b = (body or b'')[:512]
        if b.startswith(b'#EXTM3U') or b.startswith(b'#EXTINF'):
            return True
        if b'ftyp' in b[:64] or b[:4] == b'\x1a\x45\xdf\xa3':
            return True
        if b and b[0] == 0x47:
            return True
        if 'mpegurl' in ct or ct.startswith('video/'):
            return True
        if 'html' in ct or b.startswith(b'<') or b.startswith(b'{') or b.startswith(b'expired'):
            return False
        return False

    def _tmo(self, sec, fn):
        """硬超时执行：DNS 解析挂起等情况不受 socket timeout 约束，用线程 join 兜底。"""
        box = {'v': False}

        def run():
            try:
                box['v'] = fn()
            except Exception:
                box['v'] = False

        t = threading.Thread(target=run)
        t.daemon = True
        t.start()
        t.join(sec)
        return box.get('v', False)

    def _probe(self, u, timeout=2.2):
        return bool(self._tmo(timeout, lambda: self._probe_raw(u, 1.9)))

    def _probe_many(self, urls, timeout=2.4):
        """并发探测多条候选，总耗时上限 timeout（不叠加）。"""
        out = [False] * len(urls)
        ths = []

        def run(i, u):
            out[i] = self._probe_raw(u, 1.9)

        for i, u in enumerate(urls):
            t = threading.Thread(target=run, args=(i, u))
            t.daemon = True
            t.start()
            ths.append(t)
        end = time.time() + timeout
        for t in ths:
            left = end - time.time()
            if left <= 0:
                break
            t.join(left)
        return out

    def _cands(self, path):
        lines = (self._cur or {}).get('lines') or []
        idx = (self._cur or {}).get('idx') or {}
        if path not in idx:
            return []
        li, pi = idx[path]
        out = [lines[li]]
        for j, (s, ps) in enumerate(lines):
            if j != li and pi < len(ps):
                out.append((s, ps[pi]))
        return out

    def playerContent(self, flag, id, vipFlags=None, *a, **kw):
        path = str(id)
        src = self._sm.get(str(flag), str(flag))
        head = self._hd_play()
        t0 = time.time()
        try:
            cands = self._cands(path) or [(src, path)]
        except Exception:
            cands = [(src, path)]
        cands = cands[:6]
        # 直链组（rank<=1）在前且保持站点原顺序；token / 网页类留作兜底
        try:
            cands.sort(key=lambda sp: 0 if self._rank_path(sp[1]) <= 1 else 1)
        except Exception:
            pass

        def fetch(sp):
            def go():
                try:
                    u = self._url1(sp[0], sp[1]) if sp[0] else ''
                except Exception:
                    u = ''
                if not u and str(sp[1]).startswith('http'):
                    u = str(sp[1])
                return str(u or '')
            return str(self._tmo(2.0, go) or '')

        web = None; tok = None; bad = None; streams = []; ssrc = []
        vid = str((self._cur or {}).get('vid') or '')

        def mark(src):
            if vid and src:
                self._good[vid] = src

        def good(u, src):
            mark(src)
            return {'parse': 0, 'url': u, 'header': head}

        def friendly(u):
            # 带 .m3u8/.mp4 后缀的地址 ExoPlayer 才稳定识别为 HLS/MP4；m.php?data= 这类无后缀流先当兜底
            return bool(_STREAM_RE.search(str(u).split('?')[0]))

        soft = None; soft_src = ''
        for sp in cands:
            if time.time() - t0 > 3.5:                      # 取流总预算（电视端不无限等）
                break
            if self._rank_path(sp[1]) > 1:                 # token / 网页类：只取兜底地址，不探测
                u = fetch(sp)
                if u.startswith('http') and self._web(u):
                    web = web or u
                elif u and not u.startswith('http'):
                    tok = tok or u
                elif str(sp[1]).startswith('http'):
                    web = web or str(sp[1])
                if streams and (web or tok):
                    break
                continue
            u = fetch(sp)
            if not u:
                continue
            if not u.startswith('http'):
                tok = tok or u
                continue
            if self._web(u):
                web = web or u
                continue
            streams.append(u); ssrc.append(sp[0])
            if len(streams) == 1:                          # 快路径：首条直链即验即回（约 1s）
                if self._probe(u):
                    if friendly(u):
                        return good(u, sp[0])
                    soft = u; soft_src = sp[0]             # 真流但无后缀：先记兜底，继续找带后缀的
                else:
                    bad = bad or u
            if len(streams) >= 3:                          # 最多 3 条候选，控制最坏耗时
                break
        best = None; best_src = ''
        rest = streams[1:3]
        if rest:                                           # 其余直链并发探测，总上限 2.2s
            oks = self._probe_many(rest, 2.2)
            for k, isok in enumerate(oks):
                if not isok:
                    bad = bad or rest[k]
                    continue
                src_k = ssrc[1 + k] if len(ssrc) > 1 + k else ''
                if friendly(rest[k]):
                    return good(rest[k], src_k)
                if best is None:
                    best = rest[k]; best_src = src_k
        if soft:                                           # 无后缀真流：可播但不带 .m3u8，不记为优选线路
            return {'parse': 0, 'url': soft, 'header': head}
        if best:
            return {'parse': 0, 'url': best, 'header': head}
        if tok:
            return {'parse': 1, 'url': tok, 'header': head}
        if web:
            return {'parse': 1, 'url': web, 'header': head}
        if bad:
            return {'parse': 0, 'url': bad, 'header': head}
        if path.startswith('http'):
            return {'parse': 1, 'url': path, 'header': head}
        return {'parse': 1, 'url': path, 'header': head}