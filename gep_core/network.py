"""Bounded public-web reads with validated, pinned destinations.

This is an application boundary, not an egress firewall. A configured proxy and
the host's routing/TLS trust configuration remain trusted infrastructure. Both
direct requests and proxy CONNECT requests target the validated numeric IP; the
original hostname is retained for HTTP Host, SNI and certificate verification.
"""
from __future__ import annotations

import concurrent.futures
import ipaddress
import os
import socket
import ssl
import threading
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx


class PublicWebError(ValueError):
    """A safe, user-readable failure; never includes proxy credentials."""


_DNS_SLOTS = threading.BoundedSemaphore(4)
_REDIRECTS = {301, 302, 303, 307, 308}
# Azure's host WireServer has a public-looking address but is platform-local:
# https://learn.microsoft.com/azure/virtual-network/what-is-ip-address-168-63-129-16
_PLATFORM_ADDRESSES = {ipaddress.ip_address("168.63.129.16")}


def _resolve(host: str, port: int, timeout: float) -> list[str]:
    """Bound resolver waiting and concurrent resolver threads.

    The OS resolver cannot be cancelled portably. A stalled resolver retains a
    slot until it exits, rather than creating unbounded threads on each request.
    """
    started = time.monotonic()
    slots = _DNS_SLOTS
    if not slots.acquire(timeout=timeout):
        raise PublicWebError("网页域名解析繁忙，请稍后重试。")
    future = concurrent.futures.Future()

    def work():
        try:
            future.set_result([item[4][0] for item in socket.getaddrinfo(
                host, port, type=socket.SOCK_STREAM)])
        except Exception as exc:
            future.set_exception(exc)
        finally:
            slots.release()

    threading.Thread(target=work, daemon=True, name="gep-public-dns").start()
    try:
        remaining = max(0.001, timeout - (time.monotonic() - started))
        return future.result(timeout=remaining)
    except concurrent.futures.TimeoutError:
        raise PublicWebError("网页域名解析超时，请稍后重试。") from None
    except Exception:
        raise PublicWebError("网页域名无法解析，请检查网址。") from None


def _public_ip(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    if address in _PLATFORM_ADDRESSES or not address.is_global or any((address.is_private, address.is_loopback,
            address.is_link_local, address.is_multicast, address.is_reserved,
            address.is_unspecified)):
        return False
    if isinstance(address, ipaddress.IPv6Address):
        # No transition/tunnel destinations: embedded addresses can bypass an
        # otherwise public-looking IPv6 check (including NAT64 and 6to4).
        return (address in ipaddress.ip_network("2000::/3")
                and address.ipv4_mapped is None
                and address.sixtofour is None and address.teredo is None)
    return address not in ipaddress.ip_network("192.0.0.0/24")


@dataclass(frozen=True)
class PublicTarget:
    url: httpx.URL
    hostname: str
    port: int
    addresses: tuple[str, ...]


def validate_public_url(url: str, *, dns_timeout: float = 5) -> PublicTarget:
    """Resolve and reject the entire destination if ANY address is non-public."""
    if (not isinstance(url, str) or not url or len(url) > 8192
            or any(ord(ch) <= 32 or ord(ch) == 127 for ch in url) or "\\" in url):
        raise PublicWebError("请输入完整的 HTTP 或 HTTPS 公网网址。")
    try:
        parsed = urlsplit(url)
        if (parsed.scheme.lower() not in {"http", "https"}
                or not parsed.netloc or parsed.username is not None
                or parsed.password is not None or "%" in parsed.netloc):
            raise ValueError()
        hostname = (parsed.hostname or "").rstrip(".").encode("idna").decode("ascii").lower()
        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
        if not hostname or not 1 <= port <= 65535 or parsed.port == 0:
            raise ValueError()
        target = httpx.URL(url).copy_with(host=hostname, fragment=None)
        # Parsing must agree before DNS or sockets are touched.
        if target.host != hostname or target.scheme not in {"http", "https"}:
            raise ValueError()
    except (ValueError, UnicodeError, httpx.InvalidURL):
        raise PublicWebError("仅支持不含账号密码的 HTTP 或 HTTPS 公网网址。") from None
    if (hostname == "localhost" or hostname.endswith((".localhost", ".local", ".internal"))
            or hostname in {"metadata", "metadata.google.internal"}):
        raise PublicWebError("网页来源必须是公网地址，不能访问本机或内网服务。")
    try:
        literal = ipaddress.ip_address(hostname)
    except ValueError:
        addresses = _resolve(hostname, port, max(0.001, dns_timeout))
    else:
        addresses = [str(literal)]
    if not addresses or any(not _public_ip(address) for address in addresses):
        raise PublicWebError("网页来源必须解析到公网地址，不能访问本机或内网服务。")
    # Use numeric destinations only after validation. Prefer IPv4 for hosts with
    # IPv6 DNS records on servers that do not have IPv6 routing.
    addresses = tuple(sorted(set(addresses), key=lambda value: (":" in value, value)))
    return PublicTarget(target, hostname, port, addresses)


class _HostnameTLSContext(ssl.SSLContext):
    """Keep hostname verification when an HTTP proxy tunnels to a numeric IP.

    httpcore's proxy tunnel does not use the request's sni_hostname extension.
    The public SSLContext entry points cover both direct TLS and TLS-in-TLS.
    Proxy TLS uses httpx's separate proxy context; this is the origin context.
    """
    def __new__(cls, hostname: str):
        return super().__new__(cls, ssl.PROTOCOL_TLS_CLIENT)

    def __init__(self, hostname: str):
        self.hostname = hostname
        self.load_default_certs()
        self.check_hostname = True
        self.verify_mode = ssl.CERT_REQUIRED

    def wrap_socket(self, *args, server_hostname=None, **kwargs):
        return super().wrap_socket(*args, server_hostname=self.hostname, **kwargs)

    def wrap_bio(self, *args, server_hostname=None, **kwargs):
        return super().wrap_bio(*args, server_hostname=self.hostname, **kwargs)


def _client(**kwargs) -> httpx.Client:
    return httpx.Client(**kwargs)


def configured_proxy() -> str | None:
    """Explicit server configuration only, preserving the existing HTTPS_PROXY."""
    return os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or None


def fetch_public(url: str, *, timeout: float = 30, max_bytes: int = 10_000_000,
                 max_redirects: int = 4, proxy: str | None = None) -> httpx.Response:
    """Download a bounded response, validating and pinning every redirect hop.

    ``timeout`` is the request budget, checked between DNS/HTTP operations and
    chunks; each blocking I/O also has a timeout. OS DNS work can outlive the
    caller but is bounded to four concurrent daemon threads.
    """
    if timeout <= 0 or max_bytes <= 0 or max_redirects < 0:
        raise ValueError("Invalid public-web limits")
    deadline = time.monotonic() + timeout

    def remaining() -> float:
        value = deadline - time.monotonic()
        if value <= 0:
            raise PublicWebError("读取网页超时，请稍后重试或提供其他来源。")
        return value

    current = url
    try:
        for hop in range(max_redirects + 1):
            target = validate_public_url(current, dns_timeout=min(5, remaining()))
            address = target.addresses[0]
            pinned_url = target.url.copy_with(host=address)
            host_header = target.url.netloc.decode("ascii")
            headers = {"Host": host_header, "User-Agent": "Mozilla/5.0 GEP-agent",
                       "Accept-Encoding": "identity"}
            context = _HostnameTLSContext(target.hostname) if target.url.scheme == "https" else True
            with _client(verify=context, proxy=proxy, trust_env=False,
                         follow_redirects=False, timeout=min(10, remaining())) as client:
                with client.stream("GET", pinned_url, headers=headers,
                                   extensions={"sni_hostname": target.hostname}) as response:
                    remaining()
                    if response.status_code in _REDIRECTS:
                        location = response.headers.get("location")
                        if not location:
                            raise PublicWebError("网页跳转缺少目标地址。")
                        if hop == max_redirects:
                            raise PublicWebError("网页跳转次数过多，请提供最终来源网址。")
                        # Resolve relative locations using the original domain,
                        # never the transport's pinned numeric URL.
                        current = str(target.url.join(location))
                        continue
                    if not 200 <= response.status_code < 300:
                        raise PublicWebError(f"来源网站返回 HTTP {response.status_code}，请换一个可访问的来源。")
                    # We requested identity. Reject encoded bodies rather than
                    # allowing a small compressed payload to expand unbounded.
                    if response.headers.get("content-encoding", "identity").lower() not in {"", "identity"}:
                        raise PublicWebError("来源网站未提供可限量读取的原始内容，请换一个来源。")
                    try:
                        length = int(response.headers.get("content-length", "0"))
                    except ValueError:
                        raise PublicWebError("来源网站返回了无效的内容长度。") from None
                    if length < 0 or length > max_bytes:
                        raise PublicWebError("来源文件超过网页读取大小上限。")
                    chunks, size = [], 0
                    # Do not request an accumulated chunk size: a slow peer
                    # sending tiny chunks must reach the budget check on every
                    # read, rather than keeping a 64 KiB buffer open forever.
                    for chunk in response.iter_bytes():
                        remaining()
                        size += len(chunk)
                        if size > max_bytes:
                            raise PublicWebError("来源文件超过网页读取大小上限。")
                        chunks.append(chunk)
                    return httpx.Response(response.status_code, headers=response.headers,
                        content=b"".join(chunks), request=httpx.Request("GET", target.url))
    except PublicWebError:
        raise
    except httpx.TimeoutException:
        raise PublicWebError("读取网页超时，请稍后重试或提供其他来源。") from None
    except (httpx.HTTPError, OSError, ValueError):
        raise PublicWebError("暂时无法安全读取此网页，请检查网址或换一个来源。") from None
    raise PublicWebError("网页读取未完成。")
