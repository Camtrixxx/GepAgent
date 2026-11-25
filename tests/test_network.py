"""SSRF boundary and snapshot regressions; never connect to real private services."""
import io
import socket
import ssl
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx
import pytest

from gep_core import network
from gep_core.network import PublicWebError, fetch_public, validate_public_url
from gep_core.service import GepService


PUBLIC_IP = "93.184.216.34"


def mock_web(monkeypatch, handler, resolve=None):
    calls, options = [], []

    def transport(request):
        calls.append(request)
        return handler(request)

    def client(**kwargs):
        options.append(kwargs)
        return httpx.Client(transport=httpx.MockTransport(transport), trust_env=False)

    monkeypatch.setattr(network, "_resolve", resolve or (lambda *args: [PUBLIC_IP]))
    monkeypatch.setattr(network, "_client", client)
    return calls, options


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "ftp://example.org/file", "gopher://example.org/",
    "//example.org/a", "https://", "https://user:secret@example.org/a",
    "https://user@example.org/", "https://@example.org/", "http://example.org:0/",
    "http://example.org:65536/", "https://example.org\\@127.0.0.1/",
    "https://example.org\n.evil/", "https://example.org/ a", "http://%31%32%37.0.0.1/",
    "http://[fe80::1%25eth0]/", "http://localhost/", "http://LOCALHOST./",
    "http://machine.local/", "http://metadata.google.internal/", "http://machine.internal/",
    "http://127.0.0.1/", "http://0.0.0.0/", "http://10.1.2.3/", "http://172.16.0.1/",
    "http://192.168.1.1/", "http://169.254.169.254/latest/meta-data/",
    "http://168.63.129.16/", "http://100.100.100.200/",
    "http://100.64.0.1/", "http://192.0.0.9/", "http://224.0.0.1/", "http://255.255.255.255/",
    "http://192.0.2.1/", "http://198.51.100.1/", "http://203.0.113.1/",
    "http://[::1]/", "http://[::]/", "http://[fc00::1]/", "http://[fe80::1]/",
    "http://[ff02::1]/", "http://[2001:db8::1]/", "http://[::ffff:127.0.0.1]/",
    "http://[64:ff9b::7f00:1]/", "http://[2002:7f00:1::]/",
])
def test_rejects_unsafe_url_before_network(monkeypatch, url):
    monkeypatch.setattr(network, "_client", lambda **kw: pytest.fail("must not open an HTTP connection"))
    monkeypatch.setattr(network, "_resolve", lambda *a: pytest.fail("literal/rejected URL must not resolve"))
    with pytest.raises(PublicWebError):
        fetch_public(url)


@pytest.mark.parametrize("addresses", [
    [], ["127.0.0.1"], ["169.254.169.254"], ["10.1.2.3"], ["::1"],
    [PUBLIC_IP, "192.168.1.1"], [PUBLIC_IP, "::ffff:127.0.0.1"], ["not-an-ip"],
])
def test_rejects_dns_when_any_address_is_non_public(monkeypatch, addresses):
    calls, _ = mock_web(monkeypatch, lambda r: pytest.fail("blocked DNS opened socket"), lambda *a: addresses)
    with pytest.raises(PublicWebError):
        fetch_public("https://reports.example.org/a")
    assert not calls


@pytest.mark.parametrize("host", ["2130706433", "0177.0.0.1", "127.1", "0x7f000001"])
def test_obfuscated_ipv4_is_checked_after_resolution(monkeypatch, host):
    # Platform resolvers can interpret these forms as 127.0.0.1.
    resolved = []
    def resolve(name, port, **kw):
        resolved.append(name)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]
    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    with pytest.raises(PublicWebError):
        validate_public_url(f"http://{host}/")
    # Some URL parsers reject octal dotted forms even before resolution; both
    # rejection paths are safe and neither may reach an HTTP transport.
    assert not resolved or resolved == [host]


def test_local_harmless_server_is_never_contacted(tmp_path):
    reached = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            reached.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"harmless-test-only")
        def log_message(self, *args):
            pass
    server = HTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        service = GepService(tmp_path)
        with pytest.raises(PublicWebError):
            service.snapshot_url(f"http://127.0.0.1:{server.server_port}/test")
        assert not reached and not list((tmp_path / "snapshots").iterdir())
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=1)


def test_public_request_pins_ip_keeps_host_tls_and_explicit_proxy(monkeypatch):
    calls, options = mock_web(monkeypatch, lambda r: httpx.Response(200, text="source text"))
    monkeypatch.setenv("ALL_PROXY", "http://unwanted-env-proxy.invalid:80")
    response = fetch_public("https://EXAMPLE.ORG:8443/a?q=1", proxy="http://configured-proxy:3128")
    assert str(calls[0].url) == f"https://{PUBLIC_IP}:8443/a?q=1"
    assert calls[0].headers["host"] == "example.org:8443"
    assert calls[0].headers["accept-encoding"] == "identity"
    assert calls[0].extensions["sni_hostname"] == "example.org"
    assert options[0]["trust_env"] is False and options[0]["follow_redirects"] is False
    assert options[0]["proxy"] == "http://configured-proxy:3128"
    assert options[0]["verify"].hostname == "example.org"
    assert options[0]["verify"].check_hostname
    assert options[0]["verify"].verify_mode == ssl.CERT_REQUIRED
    assert str(response.url) == "https://example.org:8443/a?q=1"
    assert response.text == "source text"


def test_public_ipv6_literal_keeps_bracketed_host_and_needs_no_dns(monkeypatch):
    address = "2606:4700:4700::1111"
    calls, _ = mock_web(monkeypatch, lambda r: httpx.Response(200, text="ok"),
                        lambda *a: pytest.fail("numeric IPv6 must not resolve"))
    response = fetch_public(f"https://[{address}]:8443/a")
    assert calls[0].url.host == address
    assert calls[0].headers["host"] == f"[{address}]:8443"
    assert str(response.url) == f"https://[{address}]:8443/a"


@pytest.mark.parametrize("method", ["wrap_socket", "wrap_bio"])
def test_tls_context_checks_original_hostname_for_direct_and_proxy_tls(monkeypatch, method):
    captured = []
    def wrap(self, *args, **kwargs):
        captured.append(kwargs["server_hostname"])
        return "tls-sentinel"
    monkeypatch.setattr(ssl.SSLContext, method, wrap)
    context = network._HostnameTLSContext("reports.example.org")
    assert getattr(context, method)(object(), server_hostname=PUBLIC_IP) == "tls-sentinel"
    assert captured == ["reports.example.org"]


def test_relative_redirect_uses_original_domain_and_revalidates_dns(monkeypatch):
    resolved = []
    def resolve(host, port, timeout):
        resolved.append((host, port))
        return [PUBLIC_IP]
    def handler(request):
        if request.url.path == "/old":
            return httpx.Response(302, headers={"location": "/new"})
        return httpx.Response(200, text="final")
    calls, _ = mock_web(monkeypatch, handler, resolve)
    out = fetch_public("https://example.org/old")
    assert resolved == [("example.org", 443), ("example.org", 443)]
    assert len(calls) == 2 and str(out.url) == "https://example.org/new"


@pytest.mark.parametrize("location", [
    "http://127.0.0.1/private", "http://169.254.169.254/latest/meta-data/",
    "http://user:secret@example.org/", "file:///tmp/private", "http://localhost/",
    "//127.0.0.1/private",
])
def test_redirect_to_private_or_unsupported_url_is_blocked(monkeypatch, location):
    calls, _ = mock_web(monkeypatch, lambda r: httpx.Response(302, headers={"location": location}))
    with pytest.raises(PublicWebError):
        fetch_public("https://example.org/first")
    assert len(calls) == 1


def test_dns_rebinding_at_next_hop_is_blocked(monkeypatch):
    answers = iter([[PUBLIC_IP], ["127.0.0.1"]])
    calls, _ = mock_web(monkeypatch, lambda r: httpx.Response(302, headers={"location": "/next"}),
                        lambda *a: next(answers))
    with pytest.raises(PublicWebError):
        fetch_public("https://example.org/first")
    assert len(calls) == 1


def test_dns_is_not_resolved_again_by_http_transport(monkeypatch):
    # Resolving once then sending a hostname to httpx would permit rebinding.
    resolved = []
    def resolve(*args):
        resolved.append(args)
        return [PUBLIC_IP] if len(resolved) == 1 else ["127.0.0.1"]
    calls, _ = mock_web(monkeypatch, lambda r: httpx.Response(200, text="ok"), resolve)
    fetch_public("https://example.org/source")
    assert len(resolved) == 1 and calls[0].url.host == PUBLIC_IP


def test_redirect_hops_are_bounded(monkeypatch):
    calls, _ = mock_web(monkeypatch, lambda r: httpx.Response(302, headers={"location": "/again"}))
    with pytest.raises(PublicWebError, match="跳转次数"):
        fetch_public("https://example.org/a", max_redirects=2)
    assert len(calls) == 3


class Chunks(httpx.SyncByteStream):
    def __iter__(self):
        yield b"a" * 100
        yield b"b" * 100


@pytest.mark.parametrize("headers,body", [
    ({"content-length": "10000001"}, b"a"),
    ({"content-length": "-1"}, b"a"),
    ({"content-length": "invalid"}, b"a"),
    ({"content-encoding": "gzip"}, b"unused"),
    ({}, Chunks()),
])
def test_length_encoding_and_stream_body_limits(monkeypatch, headers, body):
    def handler(request):
        return httpx.Response(200, headers=headers, **({"content": body} if isinstance(body, bytes) else {"stream": body}))
    mock_web(monkeypatch, handler)
    with pytest.raises(PublicWebError):
        fetch_public("https://example.org/a", max_bytes=150)


def test_http_error_and_timeouts_are_readable_and_hide_proxy_credentials(monkeypatch):
    secret = "proxy-secret-example"
    def handler(request):
        raise httpx.ReadTimeout(f"proxy error {secret}")
    mock_web(monkeypatch, handler)
    with pytest.raises(PublicWebError, match="超时") as error:
        fetch_public("https://example.org/a", proxy=f"http://user:{secret}@proxy.invalid:80")
    assert secret not in str(error.value)
    mock_web(monkeypatch, lambda r: httpx.Response(404, text=secret))
    with pytest.raises(PublicWebError, match="404") as error:
        fetch_public("https://example.org/a")
    assert secret not in str(error.value)


def test_elapsed_budget_stops_slow_stream(monkeypatch):
    clock = [0.0]
    class SlowStream(httpx.SyncByteStream):
        def __iter__(self):
            clock[0] = 6.0
            yield b"x"
    mock_web(monkeypatch, lambda r: httpx.Response(200, stream=SlowStream()))
    monkeypatch.setattr(network.time, "monotonic", lambda: clock[0])
    with pytest.raises(PublicWebError, match="超时"):
        fetch_public("http://example.org/a", timeout=5)


def test_dns_timeout_is_bounded_without_starting_unlimited_workers(monkeypatch):
    release = threading.Event()
    entered, exited = threading.Event(), threading.Event()
    calls = []
    def resolve(*a, **kw):
        calls.append(a)
        entered.set()
        release.wait(1)
        exited.set()
        return []
    monkeypatch.setattr(network, "_DNS_SLOTS", threading.BoundedSemaphore(1))
    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    try:
        with pytest.raises(PublicWebError, match="解析超时"):
            network._resolve("example.org", 443, 0.01)
        assert entered.is_set()
        with pytest.raises(PublicWebError, match="解析繁忙"):
            network._resolve("another.example.org", 443, 0.01)
        assert len(calls) == 1
    finally:
        release.set()
        assert exited.wait(1)


def test_html_snapshot_preserves_unicode_normalization_and_original_url(tmp_path, monkeypatch):
    content = "森林面积１０００公顷，年度调查来源正文。" * 30
    mock_web(monkeypatch, lambda r: httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"},
            text=f"<html><body><article><p>{content}</p></article></body></html>"))
    result = GepService(tmp_path).snapshot_url("https://example.org/source")
    text = Path(result["snapshot"]).read_text()
    assert "森林面积1000公顷" in text
    assert text.startswith("URL: https://example.org/source\n")
    assert PUBLIC_IP not in text


def test_pdf_parser_is_retained_including_final_redirect_extension(tmp_path, monkeypatch):
    import pypdf
    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=100, height=100)
    document = io.BytesIO()
    writer.write(document)
    def handler(request):
        if request.url.path == "/report":
            return httpx.Response(302, headers={"location": "/report.pdf"})
        return httpx.Response(200, content=document.getvalue(), headers={"content-type": "application/octet-stream"})
    mock_web(monkeypatch, handler)
    result = GepService(tmp_path).snapshot_url("https://example.org/report")
    assert result["chars"] == 0
    assert Path(result["snapshot"]).read_text().startswith("URL: https://example.org/report\n")


def test_configured_proxy_preserves_explicit_server_setting(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://configured-proxy:3128")
    assert network.configured_proxy() == "http://configured-proxy:3128"
    monkeypatch.delenv("HTTPS_PROXY")
    monkeypatch.setenv("https_proxy", "http://lowercase-proxy:3128")
    assert network.configured_proxy() == "http://lowercase-proxy:3128"
