"""S4: fetch_url() allows only http(s), refuses non-public addresses unless allowed, re-checks redirects, and caps bodies."""
import gzip
import http.server
import os
import socket
import threading
import unittest
from unittest.mock import patch
import urllib.request

import pytest

from insetu.core.llm.llm_drivers import run_single_inference
from insetu.core.system import security_io
from insetu.core.system.security_io import FetchHTTPError, FetchRefused, fetch_url
from insetu.extensions.ingest.engine_ingest import extract_markdown_from_url

PROXY_VARS = ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY", "no_proxy", "NO_PROXY")


class _Handler(http.server.BaseHTTPRequestHandler):
    redirect_to = None

    def log_message(self, *args):
        pass

    def _send(self, status, body, headers=None):
        self.send_response(status)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/ok":
            self._send(200, b"hello")
        elif self.path == "/big":
            self._send(200, b"x" * 4096)
        elif self.path == "/gzip":
            self._send(200, gzip.compress(b"<h1>compressed</h1>"), {"Content-Encoding": "gzip"})
        elif self.path == "/bomb":
            self._send(200, gzip.compress(b"\0" * (8 * 1024 * 1024)), {"Content-Encoding": "gzip"})
        elif self.path == "/redirect":
            self._send(302, b"", {"Location": type(self).redirect_to})
        elif self.path == "/missing":
            self._send(404, b"not here")
        else:
            self._send(500, b"?")


class TestOutboundFetch(unittest.TestCase):
    """fetch_url() against a local server: schemes, address policy, redirects, caps and error bodies."""

    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.env = patch.dict(os.environ, {}, clear=False)
        self.env.start()
        for name in PROXY_VARS:
            os.environ.pop(name, None)
        self.local = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.env.stop()

    def test_only_http_and_https(self):
        for url in ("file:///etc/passwd", "ftp://example.com/x", "gopher://example.com/", "data:text/plain,hi", "/relative"):
            with self.subTest(url=url), self.assertRaises(FetchRefused):
                fetch_url(url)

    def test_non_public_addresses_are_refused_by_default(self):
        for url in (
            f"{self.local}/ok",
            "http://169.254.169.254/latest/meta-data/",
            "http://100.100.100.100/",
            "http://10.0.0.1/",
            "http://[::1]/",
            "http://[::ffff:127.0.0.1]/",
        ):
            with self.subTest(url=url), self.assertRaises(FetchRefused):
                fetch_url(url, timeout=2)

    def test_private_allowed_when_a_person_said_so(self):
        self.assertEqual(fetch_url(f"{self.local}/ok", allow_private=True).body, b"hello")
        self.assertEqual(fetch_url(f"{self.local}/ok", allowed_private_hosts=[f"127.0.0.1:{self.port}"]).body, b"hello")
        with self.assertRaises(FetchRefused):
            fetch_url(f"{self.local}/ok", allowed_private_hosts=["127.0.0.1:1"])

    def test_redirect_into_a_private_address_is_refused(self):
        _Handler.redirect_to = f"http://127.0.0.1:{self.port}/ok"
        with self.assertRaises(FetchRefused):
            fetch_url(f"http://localhost:{self.port}/redirect", allowed_private_hosts=[f"localhost:{self.port}"])
        res = fetch_url(f"http://localhost:{self.port}/redirect", allowed_private_hosts=[f"localhost:{self.port}", f"127.0.0.1:{self.port}"])
        self.assertEqual((res.body, res.url), (b"hello", f"http://127.0.0.1:{self.port}/ok"))

    def test_redirect_to_another_scheme_is_refused(self):
        _Handler.redirect_to = "file:///etc/passwd"
        with self.assertRaises(Exception) as caught:
            fetch_url(f"{self.local}/redirect", allow_private=True)
        self.assertNotIn("root:", str(caught.exception))

    def test_connected_address_is_checked_even_if_resolution_lied(self):
        # Simulates DNS rebinding: the pre-connect check passes, but the socket lands on loopback.
        with patch.object(security_io, "_check_fetch_target", lambda *a, **k: None):
            with self.assertRaises(FetchRefused):
                fetch_url(f"{self.local}/ok")

    def test_body_and_decompression_caps(self):
        with self.assertRaises(FetchRefused):
            fetch_url(f"{self.local}/big", allow_private=True, max_bytes=1024)
        self.assertEqual(fetch_url(f"{self.local}/gzip", allow_private=True).text(), "<h1>compressed</h1>")
        with self.assertRaises(FetchRefused):
            fetch_url(f"{self.local}/bomb", allow_private=True, max_bytes=1024 * 1024)

    def test_http_errors_carry_status_and_body(self):
        with self.assertRaises(FetchHTTPError) as caught:
            fetch_url(f"{self.local}/missing", allow_private=True)
        self.assertEqual((caught.exception.status, caught.exception.text()), (404, "not here"))


class _RecordingServer:
    """A loopback server that keeps the headers of every request and answers each path as told: (status, headers, body)."""

    def __init__(self):
        self.answers, self.seen = {}, []
        outer = self

        class _Recorder(_Handler):
            def do_GET(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                outer.seen.append((self.command, self.path, {k.lower(): v for k, v in self.headers.items()}))
                status, headers, body = outer.answers.get(self.path, (200, {}, b"{}"))
                self._send(status, body, headers)

            do_POST = do_GET

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Recorder)
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def two_servers(monkeypatch):
    """The server a caller names, and another one, with no proxy in between."""
    for name in PROXY_VARS:
        monkeypatch.delenv(name, raising=False)
    servers = _RecordingServer(), _RecordingServer()
    yield servers
    for server in servers:
        server.close()


@pytest.mark.parametrize("header", ["Authorization", "x-api-key", "X-Any-Other-Name"])
def test_a_callers_headers_stay_with_the_address_it_named(two_servers, header):
    """On a redirect to another address only plain headers go along, and no further redirect returns the rest."""
    named, other = two_servers
    named.answers["/start"] = (302, {"Location": f"{other.url}/away"}, b"")
    other.answers["/away"] = (302, {"Location": "/further"}, b"")
    other.answers["/further"] = (302, {"Location": f"{named.url}/back"}, b"")
    res = fetch_url(f"{named.url}/start", headers={header: "s3cret-value", "Accept": "application/json"}, allow_private=True)
    assert res.url == f"{named.url}/back"
    assert named.seen[0][2][header.lower()] == "s3cret-value"
    assert [path for _, path, _ in other.seen] == ["/away", "/further"]
    for _, _, headers in (*other.seen, *named.seen[1:]):
        assert "s3cret-value" not in headers.values()
        assert (headers["accept"], headers["user-agent"]) == ("application/json", "inSetu/1.0")


def test_a_redirect_within_the_same_address_keeps_the_callers_headers(two_servers):
    """Guard: a server that moves a page within itself still gets the headers, over more than one step."""
    named, other = two_servers
    named.answers["/one"] = (301, {"Location": "/two"}, b"")
    named.answers["/two"] = (302, {"Location": f"{named.url}/three"}, b"")
    fetch_url(f"{named.url}/one", headers={"Authorization": "Bearer s3cret-value"}, allow_private=True)
    assert [(path, headers.get("authorization")) for _, path, headers in named.seen] == [
        (path, "Bearer s3cret-value") for path in ("/one", "/two", "/three")]


def test_the_same_rule_holds_behind_a_proxy(two_servers, monkeypatch):
    """The origin is the one the caller named, not the proxy that every request connects to."""
    proxy, _ = two_servers
    monkeypatch.setenv("http_proxy", proxy.url)
    proxy.answers["http://a.example/one"] = (302, {"Location": "/two"}, b"")
    proxy.answers["http://a.example/two"] = (302, {"Location": "http://b.example/three"}, b"")
    fetch_url("http://a.example/one", headers={"Authorization": "Bearer s3cret-value"}, allow_private=True)
    assert [(path, "authorization" in headers) for _, path, headers in proxy.seen] == [
        ("http://a.example/one", True), ("http://a.example/two", True), ("http://b.example/three", False)]


@pytest.mark.parametrize("streams", [False, True])
def test_a_proxys_login_stays_with_the_proxy(two_servers, monkeypatch, streams):
    """Redirects to a server that isn't reached through the proxy, after one that is, don't take the proxy's login there."""
    proxy, direct = two_servers
    monkeypatch.setenv("http_proxy", proxy.url.replace("//", "//user:pr0xy-pass@"))
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    start = "http://a.example/v1/chat/completions"
    proxy.answers[start] = (302, {"Location": "/next"}, b"")
    proxy.answers["http://a.example/next"] = (302, {"Location": f"{direct.url}/away"}, b"")
    if streams:
        run_single_inference("openai_compatible", "k", "m", [{"role": "user", "content": "hi"}], "", base_url="http://a.example/v1")
    else:
        fetch_url(start, allow_private=True)
    assert ["proxy-authorization" in headers for _, _, headers in proxy.seen] == [True, True]
    assert [(path, "proxy-authorization" in headers) for _, path, headers in direct.seen] == [("/away", False)]


@pytest.mark.parametrize("start, target, kept", [
    ("https://a.example/v1", "https://a.example/v2", True),
    ("https://a.example/v1", "https://A.example:443/v2", True),
    ("https://a.example/v1", "http://a.example/v1", False),
    ("http://a.example/v1", "https://a.example/v1", False),
    ("https://a.example/v1", "https://a.example:8443/v1", False),
    ("https://a.example/v1", "https://b.a.example/v1", False),
    ("https://a.example/v1", "https://x@a.example/v1", False),
    ("https://a.example/v1", "https://a.example:nope/v1", False),
])
def test_the_same_address_means_scheme_host_and_port(start, target, kept):
    """Which redirects keep a caller's headers."""
    opener = security_io._build_fetch_opener(True, (), 5, False)
    handler = next(h for h in opener.handlers if isinstance(h, urllib.request.HTTPRedirectHandler))
    request = security_io._FetchRequest(start, headers={"Authorization": "Bearer s3cret-value"})
    moved = handler.redirect_request(request, None, 302, "Found", {}, target)
    assert moved.has_header("Authorization") is kept


@pytest.mark.parametrize("provider, decides", [("openai_compatible", False), ("openrouter", True)])
def test_a_model_calls_key_stays_with_its_endpoint(two_servers, provider, decides):
    """Streaming and decision calls follow the same rule as fetch_url(), within the endpoint and away from it."""
    endpoint, other = two_servers
    path = "/api/alpha/decisions" if decides else "/api/v1/chat/completions"
    endpoint.answers[path] = (303, {"Location": "/next"}, b"")
    endpoint.answers["/next"] = (302, {"Location": f"{other.url}/away"}, b"")
    run_single_inference(provider, "s3cret-value", "m", [{"role": "user", "content": "hi"}], "",
                         base_url=f"{endpoint.url}/api/v1", is_decision_model=decides)
    assert [(at, headers.get("authorization")) for _, at, headers in endpoint.seen + other.seen] == [
        (path, "Bearer s3cret-value"), ("/next", "Bearer s3cret-value"), ("/away", None)]


def test_a_stream_that_never_answers_ends_at_its_timeout(two_servers):
    """Guard: a silent endpoint would otherwise hold the call, and its provider's slot, for good."""
    with socket.create_server(("127.0.0.1", 0)) as silent, pytest.raises(TimeoutError):
        security_io.open_fetch_stream(f"http://127.0.0.1:{silent.getsockname()[1]}/", headers={}, data=b"{}", timeout=0.2)


class TestIngestUsesThePolicy(unittest.TestCase):
    """Ingest refuses file:// and private hosts in both parser modes, unless a person allowed the host."""

    def test_ingest_refuses_local_targets(self):
        class _Settings:
            def __init__(self, hosts):
                self.hosts = hosts

            def get(self, key, default=None, **kwargs):
                return self.hosts if key == "allowed_private_hosts" else default

        ctx = type("Ctx", (), {"settings": _Settings([])})()
        for url in ("file:///etc/passwd", "http://169.254.169.254/latest/meta-data/"):
            with self.subTest(url=url), self.assertRaises((FetchRefused, ValueError)):
                try:
                    extract_markdown_from_url(ctx, url, method="bs4")
                except ImportError:
                    self.skipTest("beautifulsoup4 / markdownify not installed")
        with self.assertRaises(ValueError):
            extract_markdown_from_url(ctx, "file:///etc/passwd", method="jina")


if __name__ == "__main__":
    unittest.main()
