"""The parse stage: patch text in, blocks grouped by the file they target. It is the bridge's edge.

Heals chevron damage in the raw text and parses the blocks (the parser turns each header and directive end into its
canonical URI and keeps how each header was spelled), turns the request's own paths (active files, a person's
confirmed candidates) into canonical URIs, and groups the blocks: one group per file, or one group per block when the
batch moves content between files (RELOCATE, RENAME, MOVE, ARCHIVE, DELETE), so each block runs in patch order.
Nothing past this stage turns loose input into a URI: a spelling that isn't canonical is flagged for a person by the
resolve stage, with the canonical URI as its suggestion.
"""
from typing import Any, Dict, List

from insetu.core.utils_core import InSetuURI
from .bridge_fuzzy import heal_chevron_meltdown
from .bridge_transaction import CROSS_FILE_TYPES, BridgeTransaction
from .parser import flatten_parsed_blocks, parse_blocks


def _canonical(raw: Any) -> str:
    return str(InSetuURI.from_external_input(raw)) if raw else ""


def parse_transaction(tx: BridgeTransaction) -> None:
    """Fills in tx.parsed, tx.header_spellings, tx.flat_blocks, tx.active_uris, tx.cross_file and tx.groups, and puts
    the request's paths in canonical form."""
    spellings: Dict[str, List[str]] = {}
    tx.parsed = parse_blocks(heal_chevron_meltdown(tx.data.get("text", "")), header_spellings=spellings)
    for raw in [k for k in tx.parsed if k and "://" not in k]:  # a RENAME SCOPE is kept as written: key it canonically
        canon = _canonical(raw)
        tx.parsed.setdefault(canon, []).extend(tx.parsed.pop(raw))
        spellings.setdefault(canon, []).append(raw)
    tx.header_spellings = spellings
    tx.flat_blocks = flatten_parsed_blocks(tx.parsed)
    tx.active_uris = {af if af == "vfs://" else _canonical(af) for af in tx.active_files if af}  # a RENAME over everything names no file
    tx.confirmed = {k: _canonical(v) if v else v for k, v in tx.confirmed.items()}
    tx.resolutions = {k: ({**v, "selected_uri": _canonical(v["selected_uri"])} if isinstance(v, dict) and v.get("selected_uri") else v)
                      for k, v in tx.resolutions.items()}
    tx.cross_file = any(blk.get("type") in CROSS_FILE_TYPES for _, _, blk in tx.flat_blocks)
    tx.groups = [(raw_fp, [blk]) for raw_fp, _, blk in tx.flat_blocks] if tx.cross_file else list(tx.parsed.items())
