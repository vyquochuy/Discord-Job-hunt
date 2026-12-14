"""SSRF hardening: DNS is resolved once and the validated IP is pinned."""

import importlib
import socket

# `app.services.extraction` re-exports the `url_fetcher` singleton, so import the
# module object explicitly to monkeypatch its `socket` reference.
url_fetcher = importlib.import_module("app.services.extraction.url_fetcher")


def _addrinfo(ip: str, family: int = socket.AF_INET):
    return [(family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, 0))]


def test_build_pinned_request_uses_validated_ip_and_original_host(monkeypatch):
    monkeypatch.setattr(
        url_fetcher.socket,
        "getaddrinfo",
        lambda host, port: _addrinfo("93.184.216.34"),
    )

    pinned, err = url_fetcher.build_pinned_request("https://example.com/jobs/42?ref=1")

    assert err is None
    url, headers, extensions = pinned
    assert url == "https://93.184.216.34/jobs/42?ref=1"
    assert headers == {"Host": "example.com"}
    assert extensions == {"sni_hostname": "example.com"}


def test_build_pinned_request_keeps_non_default_port(monkeypatch):
    monkeypatch.setattr(
        url_fetcher.socket,
        "getaddrinfo",
        lambda host, port: _addrinfo("93.184.216.34"),
    )

    pinned, err = url_fetcher.build_pinned_request("http://example.com:8080/path")

    assert err is None
    url, headers, extensions = pinned
    assert url == "http://93.184.216.34:8080/path"
    assert headers == {"Host": "example.com:8080"}
    assert extensions == {}


def test_build_pinned_request_rejects_private_resolution(monkeypatch):
    monkeypatch.setattr(
        url_fetcher.socket,
        "getaddrinfo",
        lambda host, port: _addrinfo("10.0.0.5"),
    )

    pinned, err = url_fetcher.build_pinned_request("https://rebind.example.com/")

    assert pinned is None
    assert "SSRF_BLOCKED" in (err or "")


def test_build_pinned_request_rejects_mixed_public_and_private(monkeypatch):
    """DNS returning both a public and a private address must fail closed."""

    def fake_addrinfo(host, port):
        return _addrinfo("93.184.216.34") + _addrinfo("169.254.169.254")

    monkeypatch.setattr(url_fetcher.socket, "getaddrinfo", fake_addrinfo)

    pinned, err = url_fetcher.build_pinned_request("https://rebind.example.com/")

    assert pinned is None
    assert "169.254.169.254" in (err or "")


def test_localhost_rejected_without_dns_lookup(monkeypatch):
    def explode(*args, **kwargs):  # pragma: no cover - should never run
        raise AssertionError("DNS lookup must not run for literal localhost")

    monkeypatch.setattr(url_fetcher.socket, "getaddrinfo", explode)

    safe, err = url_fetcher.is_safe_public_url("http://127.0.0.1:8000/health")

    assert safe is False
    assert "SSRF_BLOCKED" in (err or "")


def test_is_safe_public_url_accepts_public_resolution(monkeypatch):
    monkeypatch.setattr(
        url_fetcher.socket,
        "getaddrinfo",
        lambda host, port: _addrinfo("93.184.216.34"),
    )

    safe, err = url_fetcher.is_safe_public_url("https://example.com/job")

    assert safe is True
    assert err is None
