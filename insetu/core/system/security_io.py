"""Child process environment sanitization, outbound HTTP SSRF/byte-cap guard, and command attestations."""
from collections import Counter
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
from typing import Any, Callable, Dict, List, Optional, Tuple
import urllib.error
import urllib.parse
import urllib.request
import zlib

import insetu.core.attestations as _attestations
from insetu.core.sdk import SettingsManager, decrypt_secret, get_current_origin, get_tenant_control_dir, load_json_config

# Child process environments (S3). Every process insetu starts gets its environment from child_env().
CHILD_ENV_PURPOSES = ("shell", "tool", "repo_code")
# insetu's own process-private variables; no child needs them. (akasa also strips AKASA_BOOT_TOKEN itself.)
HOST_PRIVATE_ENV_VARS = frozenset({"AKASA_BOOT_TOKEN", "INSETU_BOOT_TOKEN", "INSETU_PANIC_DETAILS"})
# Git settings every git a tool starts inherits (#142): no core.fsmonitor command from a repository's config, and no
# bare repository git finds by itself (one a machine could plant in a plain folder). insetu's own git calls pass them as -c.
TOOL_GIT_CONFIG = (("core.fsmonitor", "false"), ("safe.bareRepository", "explicit"))
# Variable names that look like credentials. Stripped from processes that run repository code, unless allowed per repo.
_SECRET_ENV_NAME_RE = re.compile(
    r"(?:^|_)(?:API_?KEY|ACCESS_?KEY|SECRET|SECRET_?KEY|TOKEN|PASSWORD|PASSWD|PRIVATE_?KEY|CREDENTIALS?|AUTH)(?:$|_)",
    re.IGNORECASE,
)

_FERNET_CIPHERTEXT_RE = re.compile(r'\bv1:[A-Za-z0-9_-]{32,}\b')
_FERNET_MARKER, _BOOT_MARKER, _KEY_MARKER = "[REDACTED_FERNET_CIPHERTEXT]", "[REDACTED_BOOT_TOKEN]", "[REDACTED_WORKSPACE_SECRET]"
# A run of 32 or more key characters with a letter and a digit in it, and what is no part of one: a written line break, a plain web address.
_KEY_PIECE_RE = re.compile(r"(?<![\w+/-])(?=[\w+/-]*\d)(?=[\w+/-]*[A-Za-z])[\w+/-]{32,}={0,2}")
_NO_KEY_PIECE_RE = re.compile(r"\\[nrt]|https?://[^\s\"'@]*(?![^\s\"'])")


def _as_written(value: str) -> Tuple[str, ...]:
    """`value` as it stands inside a text that JSON or Python wrote; Python writes a ' bare or as \\', whatever else is in the text."""
    return (json.dumps(value)[1:-1], json.dumps(value, ensure_ascii=False)[1:-1], repr(value)[1:-1], repr('"' + value)[2:-1], ascii(value)[1:-1], ascii('"' + value)[2:-1])


def collect_workspace_secrets(ctx) -> List[str]:
    """
    Collects secret values for outbound and telemetry scrubbing (S9) from this workspace's secrets.json and the
    daemon's (default workspace), where daemon-scope secrets such as LLM keys are kept.
    Stored values are Fernet ciphertext ("v1:..."); each is decrypted, since the plaintext is what can leak into a prompt.
    A value is listed as JSON and Python write it too, once and twice over: that is how it stands in a .json file, a dumped answer or a test's log.
    The long runs of key characters in one of several lines (the body of a key file) are listed by themselves, web addresses aside: an excerpt can
    hold a few lines, or indent them.
    """
    if ctx is None:
        return []
    secrets_list: List[str] = []
    wid = getattr(ctx, "workspace_id", None) or "default"
    for vault_wid in dict.fromkeys([wid, "default"]):
        try:
            sec_path = Path(get_tenant_control_dir(vault_wid)) / "secrets.json"
            if not sec_path.exists():
                continue
            data = load_json_config(sec_path.as_posix(), {})
            for ext_vals in (data or {}).values():
                if not isinstance(ext_vals, dict):
                    continue
                for v in ext_vals.values():
                    if not isinstance(v, str) or not v.strip():
                        continue
                    stored = v.strip()
                    try:
                        plain = (decrypt_secret(stored) or "").strip()
                    except Exception:
                        plain = ""
                    if len(plain) < 8:
                        plain = ""
                    lf = plain.replace("\r\n", "\n").replace("\r", "\n")  # as files are read; a log can have \r\n
                    forms = [plain, lf, lf.replace("\n", "\r\n")]
                    for _ in range(2):
                        forms = list(dict.fromkeys(form for value in forms for form in (value, *_as_written(value))))
                    pieces = _KEY_PIECE_RE.findall(_NO_KEY_PIECE_RE.sub(" ", lf)) if "\n" in lf or "\\n" in lf else []
                    for cand in (*forms, stored, *pieces):
                        if len(cand) >= 8 and cand not in secrets_list:
                            secrets_list.append(cand)
        except Exception:
            continue
    return secrets_list


def stored_secrets(ctx) -> List[str]:
    """Every value whose presence makes a file one that holds a secret of insetu's: the session tokens and what `collect_workspace_secrets` lists."""
    return [*_boot_tokens(), *collect_workspace_secrets(ctx)]


def _boot_tokens() -> List[str]:
    tokens = [os.environ.get(env_key, "").strip() for env_key in ("AKASA_BOOT_TOKEN", "INSETU_BOOT_TOKEN")]
    return [token for token in tokens if len(token) >= 8]


def _secret_spans(text: str, secret_values: Optional[List[str]]) -> List[Tuple[int, int, str]]:
    """(start, end, marker) of each of insetu's own secrets in `text`, in order. Two that overlap are one span: scrubbing only one would leave the rest of the other."""
    found = [(m.start(), m.end(), _FERNET_MARKER) for m in _FERNET_CIPHERTEXT_RE.finditer(text)]
    for marker, values in ((_BOOT_MARKER, _boot_tokens()), (_KEY_MARKER, filter(None, secret_values or []))):
        for value in values:
            at = text.find(value)
            while at >= 0:
                found.append((at, at + len(value), marker))
                at = text.find(value, at + 1)  # it can overlap itself
    spans: List[Tuple[int, int, str]] = []
    for start, end, marker in sorted(found, key=lambda span: (span[0], -span[1])):
        if spans and start < spans[-1][1]:
            spans[-1] = (spans[-1][0], max(end, spans[-1][1]), spans[-1][2])
        else:
            spans.append((start, end, marker))
    return spans


def scrub_part(before: str, part: str, after: str, secret_values: Optional[List[str]] = None) -> str:
    """`part` as it reads in the scrubbed whole, given the text on both sides of it: a secret that starts in it is one
    marker, and nothing is left of one that started before it. A marker keeps its secret's line breaks, so the lines after it keep their numbers."""
    text, at, stop = before + part + after, len(before), len(before) + len(part)
    kept: List[str] = []
    for start, end, marker in _secret_spans(text, secret_values):
        if end > at and start < stop:
            if start >= at:
                kept += [text[at:start], marker, "\n" * text.count("\n", start, end)]
            at = end
    return "".join([*kept, text[at:stop]])


def scrub_outbound_secrets(text: str, secret_values: Optional[List[str]] = None) -> str:
    """Scrubs insetu's own secrets from strings: stored values, their Fernet ciphertext and boot tokens (S5, S9). Never guesses at others."""
    return scrub_part("", str(text or ""), "", secret_values)


def _each_text(change: Callable[[str], str], value: Any) -> Any:
    """`value` with every text in its lists and dicts changed."""
    if isinstance(value, str):
        return change(value)
    if isinstance(value, dict):
        return {_each_text(change, k): _each_text(change, v) for k, v in value.items()}
    return [_each_text(change, v) for v in value] if isinstance(value, (list, tuple)) else value


def blank_markers(scrubbed: str) -> str:
    """A scrubbed text with spaces, just as many, for each marker: what a search may count. The words in a marker aren't the text's own."""
    for marker in (_FERNET_MARKER, _BOOT_MARKER, _KEY_MARKER):
        scrubbed = scrubbed.replace(marker, " " * len(marker))
    return scrubbed


def secret_scrubber(ctx) -> Callable[[Any], Any]:
    """Scrubs what goes to a model, or comes back from a failed call: a text, or every text in a list or dict."""
    secret_values = collect_workspace_secrets(ctx)
    return lambda value: _each_text(lambda text: scrub_outbound_secrets(text, secret_values), value)


def find_in_document(ctx, find: Callable[[str, str, str], Any], filepath: str, content: str, name: str) -> Any:
    """`find(filepath, content, name)`, a lookup in a file by name. In Markdown a part of a heading is enough, so it runs on
    the scrubbed text, and doesn't find the words of a marker either; code is found by whole names and has to parse."""
    scrubbed = scrub_outbound_secrets(content, collect_workspace_secrets(ctx))
    if scrubbed == content or Path(filepath).suffix.lower() not in (".md", ".markdown"):
        return find(filepath, content, name)
    blanks = [(marker, chr(0xFDD0 + n) * len(marker)) for n, marker in enumerate((_FERNET_MARKER, _BOOT_MARKER, _KEY_MARKER))]  # noncharacters: in no file
    for marker, blank in blanks:
        scrubbed = scrubbed.replace(marker, blank)

    def marked(text: str) -> str:
        for marker, blank in blanks:
            text = text.replace(blank, marker)
        return text

    return _each_text(marked, find(filepath, scrubbed, name))


def holds_marker(text: str) -> bool:
    """Whether a text has one of the scrub's markers in it."""
    return any(marker in text for marker in (_FERNET_MARKER, _BOOT_MARKER, _KEY_MARKER))


def markers_over_secrets(ctx, before: Dict[str, str], after: Dict[str, str]) -> Dict[str, str]:
    """
    {file: why} for a write that would put a scrub's marker where the secret it stands for is now. A model sees the marker
    and never the secret, so what it writes back would lose it. `before` and `after` are all the write's files, by name.
    """
    markers = [marker for marker in (_FERNET_MARKER, _BOOT_MARKER, _KEY_MARKER)
               if sum(text.count(marker) for text in after.values()) > sum(text.count(marker) for text in before.values())]
    if not markers:
        return {}
    secrets = {_KEY_MARKER: collect_workspace_secrets(ctx), _BOOT_MARKER: _boot_tokens()}

    def found(texts: Dict[str, str]) -> Counter:
        count = Counter((_FERNET_MARKER, value) for text in texts.values() for value in _FERNET_CIPHERTEXT_RE.findall(text))
        for marker, values in secrets.items():
            count.update({(marker, value): sum(text.count(value) for text in texts.values()) for value in values})
        return count

    gone = {marker for marker, _value in found(before) - found(after)}
    return {fp: (f"this would add {marker} while the secret it stands for goes away. A model is shown that marker in place of a key or token, so "
                 "it can't write the real one back. Leave that line out (a patch can use one block above it and one below). If you mean both, "
                 "take two steps: first take the secret out, then add the marker.")
            for marker in markers if marker in gone for fp, text in after.items() if text.count(marker) > before.get(fp, "").count(marker)}


# Outbound HTTP (S4). Every fetch insetu makes goes through fetch_url(), or open_fetch_stream() for a streamed reply.
FETCH_DEFAULT_TIMEOUT = 15
FETCH_DEFAULT_MAX_BYTES = 10 * 1024 * 1024
_FETCH_SCHEMES = ("http", "https")
_FETCH_MAX_REDIRECTS = 5

def _command_signature(kind: str, repo: str, command: str) -> str:
    """Approval key for one exact command. Test-runner keys keep their original 'repo:hash' form."""
    digest = hashlib.sha256((command or "").strip().encode("utf-8")).hexdigest()[:16]
    return f"{repo}:{digest}" if kind == "test" else f"{kind}:{repo}:{digest}"

def _command_subject(workspace_id: str, signature: str) -> str:
    """Attestation subject for one command approval: approvals are per workspace."""
    return f"{workspace_id}|{signature}"

def get_approved_commands(workspace_id: str) -> set:
    """Returns the approved command signatures for workspace_id from the attestation store (P5, S8)."""
    prefix = f"{workspace_id}|"
    return {r["digest"] for r in _attestations.list_attestations("command") if str(r.get("subject", "")).startswith(prefix)}

def approve_command(workspace_id: str, kind: str, repo: str, command: str) -> str:
    """Records a person's approval of one exact command of a kind ('test', 'preview') for a repository. Call only from human-only routes."""
    sig = _command_signature(kind, repo, command)
    _attestations.attest("command", _command_subject(workspace_id, sig), sig, {"kind": kind, "repo": repo, "command": (command or "").strip()})
    return sig

def is_command_approved(workspace_id: str, kind: str, repo: str, command: str) -> bool:
    """True only when a person approved this exact command of this kind for this repository. Never approves anything itself."""
    clean_cmd = (command or "").strip()
    if not clean_cmd:
        return False
    sig = _command_signature(kind, repo, clean_cmd)
    return _attestations.is_attested("command", _command_subject(workspace_id, sig), sig)



def is_secret_env_name(name: str) -> bool:
    """True for environment variable names that look like credentials (API keys, tokens, passwords, SSH_AUTH_SOCK)."""
    return bool(_SECRET_ENV_NAME_RE.search(name or ""))

def get_child_env_passthrough(workspace_id: str, repo: str) -> set:
    """The credential-like variable names a person allowed through to this repository's processes."""
    raw = SettingsManager('system', workspace_id).get("child_env_passthrough", [], repo=repo) or []
    items = raw if isinstance(raw, (list, tuple)) else re.split(r"[\s,]+", str(raw))
    return {str(item).strip() for item in items if str(item).strip()}

def child_env(
    purpose: str,
    workspace_id: Optional[str] = None,
    repo: Optional[str] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    """
    Builds the environment for a child process. Who chose the command decides what it inherits.

    'shell' is the person's interactive terminal: their full environment, minus insetu's own variables.
    'tool' covers commands insetu or the person configured (git, release tooling, tailscale, hooks, CLIs);
    it matches 'shell', because these tools legitimately need GH_TOKEN, TWINE_PASSWORD and similar, plus
    TOOL_GIT_CONFIG for any git they run (#142).
    'repo_code' covers processes that run a repository's own code (preview servers, test runners) and also
    drops credential-like variables, except the names a person allowed for that repository (system setting
    'child_env_passthrough'). That prevents accidental leaks through debug pages, error reporters and logs;
    a child running as the user can still read any file the user can read.
    """
    if purpose not in CHILD_ENV_PURPOSES:
        raise ValueError(f"Unknown child environment purpose '{purpose}'. Use one of {', '.join(CHILD_ENV_PURPOSES)}.")
    env = {key: value for key, value in os.environ.items() if key not in HOST_PRIVATE_ENV_VARS}
    if purpose == "repo_code":
        allowed = get_child_env_passthrough(workspace_id, repo) if workspace_id and repo else set()
        env = {key: value for key, value in env.items() if key in allowed or not is_secret_env_name(key)}
    if purpose == "tool":
        _add_git_config(env, TOOL_GIT_CONFIG)
    for key, value in (extra or {}).items():
        env[str(key)] = str(value)
    return env


def _add_git_config(env: Dict[str, str], settings) -> None:
    """Appends settings to the GIT_CONFIG_COUNT / GIT_CONFIG_KEY_n / GIT_CONFIG_VALUE_n list git reads, after any
    already given (a malformed count starts the list again)."""
    try:
        count = max(int(env.get("GIT_CONFIG_COUNT", "0")), 0)
    except ValueError:
        count = 0
    for key, value in settings:
        env[f"GIT_CONFIG_KEY_{count}"], env[f"GIT_CONFIG_VALUE_{count}"] = key, value
        count += 1
    env["GIT_CONFIG_COUNT"] = str(count)

class FetchRefused(Exception):
    """A URL was refused before or during the fetch: wrong scheme, a non-public address, or a body over the cap."""

class FetchHTTPError(Exception):
    """The server answered with an HTTP error status. Carries the (capped) response body."""

    def __init__(self, status: int, url: str, body: bytes):
        super().__init__(f"HTTP {status} from {url}")
        self.status = status
        self.code = status
        self.url = url
        self.body = body

    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")

class FetchResult:
    """A completed fetch: final URL after redirects, status, headers and the decoded (decompressed) body."""

    def __init__(self, url: str, status: int, headers, body: bytes):
        self.url = url
        self.status = status
        self.headers = headers
        self.body = body

    def text(self, encoding: str = "utf-8") -> str:
        return self.body.decode(encoding, errors="ignore")

    def json(self):
        return json.loads(self.body.decode("utf-8")) if self.body else {}

# Headers that only describe a request. Any other header a caller sets may carry a secret, whatever its name.
_PLAIN_HEADERS = frozenset({"accept", "accept-encoding", "accept-language", "content-length", "content-type", "user-agent"})
_DEFAULT_PORT_SUFFIX = {"http": ":80", "https": ":443"}

class _FetchRequest(urllib.request.Request):
    """
    A request whose headers belong to the origin (scheme, host and port) it was made for; only the plain ones may go
    anywhere else. The others are "unredirected" to urllib, which leaves them off a redirected request; redirected() puts
    them back when the redirect stays within the origin.
    """

    def __init__(self, url: str, *, headers: Optional[Dict[str, str]] = None, data: Optional[bytes] = None, method: Optional[str] = None):
        super().__init__(url, data=data, method=method)
        # Kept as urllib itself will connect, and before a proxy handler puts the proxy in its place.
        self.origin = (self.type, (self.host or "").lower().removesuffix(_DEFAULT_PORT_SUFFIX.get(self.type, "")))
        self.own_headers = {name: value for name, value in (headers or {}).items() if name.lower() not in _PLAIN_HEADERS}
        for name, value in (headers or {}).items():
            self.add_header(name, value)

    def add_header(self, key: str, val: str) -> None:
        """Also how urllib's proxy handler adds the proxy's own login, for this request and again for a redirected one."""
        if key.lower() in _PLAIN_HEADERS:
            super().add_header(key, val)
        else:
            self.add_unredirected_header(key, val)

    def redirected(self, moved: urllib.request.Request) -> "_FetchRequest":
        """The request to make for a redirect, from the one urllib built: with this one's own headers only within its origin."""
        follow = _FetchRequest(moved.full_url, headers=moved.headers, method=moved.get_method())
        if follow.origin == self.origin:
            follow.own_headers = self.own_headers
            for name, value in self.own_headers.items():
                follow.add_header(name, value)
        return follow

def _is_public_address(addr: str) -> bool:
    ip = ipaddress.ip_address(addr.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    # is_global excludes loopback, private, link-local (cloud metadata), CGNAT/tailnet (100.64.0.0/10) and reserved ranges.
    return ip.is_global and not ip.is_multicast

def _host_is_allowed_private(host: str, port: Optional[int], allowed_private_hosts) -> bool:
    host = (host or "").lower().strip("[]")
    for entry in allowed_private_hosts or ():
        item = str(entry).strip().lower()
        if not item:
            continue
        if item == host or (port is not None and item == f"{host}:{port}"):
            return True
    return False

def _goes_through_proxy(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    proxy = urllib.request.getproxies().get(parts.scheme.lower())
    return bool(proxy) and not urllib.request.proxy_bypass(parts.hostname or "")

def _check_fetch_target(url: str, allow_private: bool, allowed_private_hosts) -> None:
    """Refuses non-http(s) URLs and, unless allowed, hosts that resolve to any non-public address."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme.lower() not in _FETCH_SCHEMES:
        raise FetchRefused(f"Only http and https URLs can be fetched (got '{parts.scheme or 'none'}').")
    if not parts.hostname:
        raise FetchRefused("The URL has no host.")
    if allow_private or _host_is_allowed_private(parts.hostname, parts.port, allowed_private_hosts):
        return
    try:
        literal = ipaddress.ip_address(parts.hostname.split("%", 1)[0])
    except ValueError:
        literal = None
    if literal is not None:
        if not _is_public_address(str(literal)):
            raise FetchRefused(f"'{parts.hostname}' is a non-public address, which is not fetched.")
        return
    port = parts.port or (443 if parts.scheme.lower() == "https" else 80)
    try:
        infos = socket.getaddrinfo(parts.hostname, port, proto=socket.IPPROTO_TCP)
    except socket.gaierror as e:
        if _goes_through_proxy(url):
            return  # The proxy resolves the name; this machine may not be able to.
        raise FetchRefused(f"Could not resolve '{parts.hostname}': {e}") from e
    for info in infos:
        if not _is_public_address(info[4][0]):
            raise FetchRefused(f"'{parts.hostname}' resolves to a non-public address ({info[4][0]}), which is not fetched.")

class _PeerCheckingMixin:
    """Checks the address actually connected to, so a DNS answer that changes after the check is still refused."""

    _fetch_guard = None  # (allow_private, allowed_private_hosts), set per opener

    def connect(self):
        super().connect()
        guard = self._fetch_guard
        if guard is None or guard[0]:
            return
        if _host_is_allowed_private(self.host, self.port, guard[1]):
            return
        peer = self.sock.getpeername()[0]
        if not _is_public_address(peer):
            self.sock.close()
            raise FetchRefused(f"Connected to a non-public address ({peer}); refused.")

def _build_fetch_opener(allow_private: bool, allowed_private_hosts, max_redirects: int, proxied: bool):
    # Through a proxy, the connected address is the proxy's and says nothing about the target, so only the
    # pre-connect resolution check applies there.
    guard = None if proxied else (allow_private, tuple(allowed_private_hosts or ()))

    class _HTTPConnection(_PeerCheckingMixin, http.client.HTTPConnection):
        _fetch_guard = guard

    class _HTTPSConnection(_PeerCheckingMixin, http.client.HTTPSConnection):
        _fetch_guard = guard

    class _HTTPHandler(urllib.request.HTTPHandler):
        def http_open(self, req):
            return self.do_open(_HTTPConnection, req)

    class _HTTPSHandler(urllib.request.HTTPSHandler):
        def https_open(self, req):
            return self.do_open(_HTTPSConnection, req, context=self._context)

    class _RedirectHandler(urllib.request.HTTPRedirectHandler):
        max_redirections = max_redirects

        def redirect_request(self, req, fp, code, msg, headers, newurl):
            _check_fetch_target(newurl, allow_private, allowed_private_hosts)
            return req.redirected(super().redirect_request(req, fp, code, msg, headers, newurl))

    return urllib.request.build_opener(_HTTPHandler, _HTTPSHandler, _RedirectHandler)

def open_fetch_stream(url: str, *, headers: Dict[str, str], data: bytes, timeout: float):
    """
    POSTs to an endpoint a person configured (it may be private) and returns the open response, for a reply that is read
    as it arrives. Redirects follow fetch_url()'s rules. Raises urllib's own errors, and FetchRefused.
    """
    request = _FetchRequest(url, headers=headers, data=data)
    return _build_fetch_opener(True, (), _FETCH_MAX_REDIRECTS, _goes_through_proxy(url)).open(request, timeout=timeout)

def _read_capped(response, max_bytes: int) -> bytes:
    """Reads the body, decompressing gzip or deflate, and refuses anything over max_bytes before or after decoding."""
    encoding = (response.headers.get("Content-Encoding") or "").lower().strip()
    # wbits 32 + MAX_WBITS accepts both gzip and zlib-wrapped deflate streams.
    decoder = zlib.decompressobj(32 + zlib.MAX_WBITS) if encoding in ("gzip", "x-gzip", "deflate") else None
    out = bytearray()
    raw_seen = 0
    while True:
        chunk = response.read(64 * 1024)
        if not chunk:
            break
        raw_seen += len(chunk)
        if raw_seen > max_bytes:
            raise FetchRefused(f"Response is larger than the {max_bytes // 1024} KB limit.")
        if decoder is None:
            out.extend(chunk)
        else:
            out.extend(decoder.decompress(chunk, max_bytes + 1 - len(out)))
            if decoder.unconsumed_tail:
                raise FetchRefused(f"Decompressed response is larger than the {max_bytes // 1024} KB limit.")
        if len(out) > max_bytes:
            raise FetchRefused(f"Decompressed response is larger than the {max_bytes // 1024} KB limit.")
    return bytes(out)

def fetch_url(
    url: str,
    *,
    method: Optional[str] = None,
    headers: Optional[Dict[str, str]] = None,
    data: Optional[bytes] = None,
    timeout: float = FETCH_DEFAULT_TIMEOUT,
    max_bytes: int = FETCH_DEFAULT_MAX_BYTES,
    allow_private: bool = False,
    allowed_private_hosts=(),
    max_redirects: int = _FETCH_MAX_REDIRECTS,
) -> FetchResult:
    """
    The one way insetu makes an outbound HTTP request (S4). Only http and https; a timeout; a byte cap applied
    while reading and after decompression; redirects re-checked. Unless allow_private is set, a host that resolves
    to a loopback, private, link-local (cloud metadata), CGNAT or tailnet address is refused, both before connecting
    and against the address actually connected to. A redirect to another origin gets only the plain headers
    (_FetchRequest). Who chose the URL decides allow_private: a URL a caller supplies
    (ingest) must be public unless a person listed its host in allowed_private_hosts; an endpoint a person
    configured in settings (a local model server) may be private.
    Raises FetchRefused, FetchHTTPError (4xx/5xx, body capped) or URLError/TimeoutError for network failures.
    """
    if get_current_origin() == "public":
        raise FetchRefused("Outbound HTTP requests are refused from unauthenticated public routes.")
    _check_fetch_target(url, allow_private, allowed_private_hosts)
    req_headers = {"User-Agent": "inSetu/1.0", "Accept-Encoding": "gzip, deflate"}
    req_headers.update(headers or {})
    req = _FetchRequest(url, data=data, headers=req_headers, method=method)
    opener = _build_fetch_opener(allow_private, allowed_private_hosts, max_redirects, _goes_through_proxy(url))
    try:
        with opener.open(req, timeout=timeout) as response:
            body = _read_capped(response, max_bytes)
            return FetchResult(response.geturl(), getattr(response, "status", 200), response.headers, body)
    except urllib.error.HTTPError as e:
        try:
            err_body = _read_capped(e, min(max_bytes, 256 * 1024))
        except Exception:
            err_body = b""
        raise FetchHTTPError(e.code, url, err_body) from None
    except urllib.error.URLError as e:
        if isinstance(e.reason, FetchRefused):
            raise e.reason from None
        raise
