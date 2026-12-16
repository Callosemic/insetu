"""Pure zero-I/O resolver for typed prompt references (`ctx://prompts/...`, `vfs://...`, `ws://...`)."""

import re
from typing import Any

from insetu.core.utils_core import InSetuURI

_ALLOWED_PROMPT_SCHEMES = frozenset({"ctx", "vfs", "ws"})


def resolve_prompt_uri(raw_uri: Any, default_uri: str = "") -> str:
    """Normalizes a typed prompt reference into a canonical ctx://, vfs://, or ws:// URI; refuses traversal, absolute paths, and unknown schemes."""
    clean = str(raw_uri or "").replace("\\", "/").strip()
    if not clean:
        return default_uri
    m_single = re.match(r'^([a-zA-Z][a-zA-Z0-9_-]*):/(?!/)', clean)
    if m_single:
        scheme_l = m_single.group(1).lower()
        if scheme_l not in _ALLOWED_PROMPT_SCHEMES:
            raise ValueError(f"Unsupported prompt URI scheme '{m_single.group(1)}' in '{raw_uri}'.")
        clean = f"{scheme_l}://{clean[m_single.end():]}"
    if "://" in clean:
        raw_scheme, rest = clean.split("://", 1)
        scheme_l = raw_scheme.lower()
        if scheme_l not in _ALLOWED_PROMPT_SCHEMES:
            raise ValueError(f"Unsupported prompt URI scheme '{raw_scheme}' in '{raw_uri}'.")
        segs = [s for s in rest.split("/") if s]
        if not segs or ".." in segs:
            raise ValueError(f"Invalid prompt URI '{raw_uri}'.")
        return str(InSetuURI(f"{scheme_l}://{rest}"))
    if clean.startswith("/") or ":" in clean.partition("/")[0]:
        raise ValueError(f"Invalid prompt URI '{raw_uri}': absolute paths and unsupported schemes are refused.")
    segs = [s for s in clean.split("/") if s]
    if not segs or ".." in segs:
        raise ValueError(f"Invalid prompt URI '{raw_uri}': path traversal is refused.")
    rel = clean.lstrip("/")
    if rel.startswith("prompts/"):
        rel = rel[len("prompts/"):].lstrip("/")
    if not rel:
        raise ValueError(f"Invalid prompt URI '{raw_uri}': empty prompt path.")
    return f"ctx://prompts/{rel}"
