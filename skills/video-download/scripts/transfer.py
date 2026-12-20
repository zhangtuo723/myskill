"""Fetch selected media through the temporary Chrome context, without exporting cookies."""

import ipaddress
import re
import socket
import time
from functools import lru_cache
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from playwright.sync_api import Error as BrowserError


def web_url(url):
    parts = urlsplit(url)
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username is not None
        or "\\" in url
        or any(ord(c) < 32 for c in url)
    ):
        raise RuntimeError("只接受不含账号密码的 HTTP(S) 地址。")
    return parts


@lru_cache(maxsize=128)
def public_host(host):
    addresses = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return all(ipaddress.ip_address(addr[4][0]).is_global for addr in addresses)


class Fetch:
    def __init__(self, context, page_url, timeout):
        self.request = context.request
        self.timeout = timeout * 1000
        self.origin = web_url(page_url)

    def _get(self, url, span=None):
        for _ in range(6):
            target = web_url(url)
            if target.netloc != self.origin.netloc and not public_host(target.hostname):
                raise RuntimeError("拒绝访问页面来源之外的内网媒体地址。")
            headers = {"Accept-Encoding": "identity"}
            if self.origin.scheme != "https" or target.scheme == "https":
                headers["Referer"] = f"{self.origin.scheme}://{self.origin.netloc}/"
            if span is not None:
                headers["Range"] = f"bytes={span[0]}-{span[1]}"
            for attempt in range(3):
                try:
                    response = self.request.get(
                        url, headers=headers, timeout=self.timeout, max_redirects=0
                    )
                except BrowserError:
                    if attempt == 2:
                        raise RuntimeError("媒体请求超时或连接失败，已尝试 3 次。") from None
                else:
                    if response.status not in (408, 500, 502, 503, 504) or attempt == 2:
                        break
                    response.dispose()
                time.sleep(0.5 * (attempt + 1))
            try:
                if response.status in (301, 302, 303, 307, 308) and "location" in response.headers:
                    url = urljoin(url, response.headers["location"])
                    continue
                if response.status not in (200, 206):
                    raise RuntimeError(f"媒体请求失败，HTTP {response.status}。")
                data = response.body()
                if not data:
                    raise RuntimeError("服务器返回了空媒体。")
                return response.url, response.status, response.headers, data
            finally:
                response.dispose()
        raise RuntimeError("媒体地址重定向过多。")

    def text(self, url):
        final_url, status, _, body = self._get(url)
        if status != 200 or len(body) > 8 * 1024 * 1024:
            raise RuntimeError("清单不完整或过大。")
        return final_url, body.decode("utf-8-sig")

    def save(self, url, path: Path, span=None):
        """Write one track, segment or inclusive byte range. Never append an unchecked reply."""
        offset, end = span if span is not None else (0, None)
        total = None
        with path.open("xb") as out:
            while end is None or offset <= end:
                last = offset + 4 * 1024 * 1024 - 1
                if end is not None:
                    last = min(last, end)
                _, status, headers, data = self._get(url, (offset, last))
                if status == 200:
                    if total is not None:
                        raise RuntimeError("分段下载过程中服务器不再支持 Range。")
                    if span is not None:
                        if len(data) <= end:
                            raise RuntimeError("分片长度不足。")
                        data = data[offset : end + 1]
                    out.write(data)
                    return
                match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", headers.get("content-range", ""))
                if not match:
                    raise RuntimeError("服务器未提供有效的 Content-Range。")
                start, stop, size = map(int, match.groups())
                if (
                    start != offset
                    or stop > last
                    or stop >= size
                    or stop - start + 1 != len(data)
                    or total not in (None, size)
                ):
                    raise RuntimeError("服务器返回的字节范围不连续或长度已改变。")
                total = size
                if end is None:
                    end = size - 1
                if end >= size:
                    raise RuntimeError("请求的分片范围超出文件长度。")
                out.write(data)
                offset = stop + 1
