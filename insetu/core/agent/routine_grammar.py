"""Pure zero-I/O Markdown-as-Code (.md) and YAML (.yaml) routine grammar, parser, serializer, and validator."""

import ast
import copy
import functools
from pathlib import Path
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from insetu.core.agent.expressions import normalize_condition_expr as _default_normalize_cond_expr
from insetu.core.agent.step_state import (
    EPISTEMIC_MODES,
    required_modes_for_routine,
    validate_tier_name,
)
from insetu.core.languages import get_language_provider
from insetu.core.prompts.prompt_uri import resolve_prompt_uri
from insetu.core.sdk import CycleError, extract_template_variables, resolve_dag_wavefronts, slugify
from insetu.core.utils_core import InSetuURI, load_yaml_string, parse_frontmatter, update_frontmatter

RESERVED_ROUTINE_NODE_IDS = frozenset({"sys", "global", "inputs", "nodes", "loop", "holding", "trace", "_ctx"})

ROUTINE_RESPONSE_DOCUMENT_EXTENSIONS = frozenset({
    ".md", ".markdown", ".txt", ".json", ".yaml", ".yml", ".csv",
})


def is_prose_document_uri(uri_or_path: str) -> bool:
    """Returns True when a URI or path represents prose documentation, plans, or notes rather than executable source code."""
    clean = str(uri_or_path or "").strip().split("#", 1)[0].strip()
    if not clean:
        return False
    provider = get_language_provider(clean)
    if provider is not None:
        return not getattr(provider, "indexes_code_symbols", True)
    return Path(clean).suffix.lower() in (".md", ".markdown", ".txt", ".rst", ".adoc")


def compile_node_wavefronts(nodes: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    """Compiles routine nodes into level-order topological wavefronts via Ring 0 resolve_dag_wavefronts."""
    valid_nodes = []
    for idx, n in enumerate(nodes or []):
        if not isinstance(n, dict) or not n.get("id"):
            continue
        nc = dict(n)
        parents = nc.get("parents") or nc.get("depends_on") or []
        if isinstance(parents, str):
            parents = [p.strip() for p in parents.split(",") if p.strip()]
        nc["parents"] = [str(p).strip() for p in parents if str(p).strip()]
        nc.setdefault("order", (idx + 1) * 10)
        valid_nodes.append(nc)
    if not valid_nodes:
        return []
    return resolve_dag_wavefronts(valid_nodes, id_key="id", parents_key="parents", order_key="order")


def _is_valid_canonical_routine_uri(raw_uri: str) -> bool:
    """True when `raw_uri` is a single-line canonical ctx://, vfs://, or ws:// URI with a non-empty path and no '..' segments."""
    if not raw_uri or "://" not in raw_uri or "\n" in raw_uri or "\r" in raw_uri:
        return False
    raw_scheme, rest = raw_uri.split("://", 1)
    if raw_scheme.lower() not in ("ctx", "vfs", "ws"):
        return False
    segs = [s for s in rest.split("/") if s]
    if not segs or ".." in segs:
        return False
    try:
        InSetuURI(raw_uri)
        return True
    except Exception:
        return False


def suggest_canonical_routine_uri(raw_uri: str) -> Optional[str]:
    """Returns an unambiguous canonical URI proposal for a non-canonical routine frontmatter URI, or None when ambiguous or invalid."""
    clean = str(raw_uri or "").replace("\\", "/").strip()
    if not clean or "\n" in clean or "\r" in clean:
        return None
    m_single = re.match(r'^(ctx|vfs|ws):/(?!/)', clean, flags=re.IGNORECASE)
    if m_single:
        rest = clean[m_single.end():].lstrip("/")
        segs = [s for s in rest.split("/") if s]
        if not segs or ".." in segs:
            return None
        return f"{m_single.group(1).lower()}://{rest}"
    stripped = clean.lstrip("/")
    for prefix in ("diffs/", "contexts/", "prompts/", "settings/"):
        if stripped.startswith(prefix):
            rest = stripped[len(prefix):].lstrip("/")
            segs = [s for s in rest.split("/") if s]
            if not segs or ".." in segs:
                return None
            return f"ctx://{prefix}{rest}"
    return None


def format_non_canonical_uri_message(field_name: str, raw_value: str, proposed_fix: Optional[str]) -> str:
    """Formats the refusal reason for a non-canonical routine frontmatter URI, naming proposed_fix when unambiguous."""
    if proposed_fix:
        stripped = str(raw_value or "").replace("\\", "/").strip().lstrip("/")
        if stripped.startswith(("diffs/", "contexts/", "prompts/", "settings/")):
            return (
                f"Routine field '{field_name}' has non-canonical URI '{raw_value}' "
                f"(pre-A2 routines resolved this prefix to ctx://); write '{proposed_fix}' instead."
            )
        return f"Routine field '{field_name}' has non-canonical URI '{raw_value}'; write '{proposed_fix}' instead."
    return (
        f"Routine field '{field_name}' has non-canonical URI '{raw_value}' "
        f"with an ambiguous target; specify the full ctx:// or vfs:// URI explicitly."
    )


def find_non_canonical_routine_uris(routine_dict: Dict[str, Any]) -> List[Tuple[str, str, Optional[str]]]:
    """Returns [(field_name, raw_value, proposed_fix_or_none), ...] for any scheme-less URI in routine frontmatter."""
    if not isinstance(routine_dict, dict):
        return []
    bad: List[Tuple[str, str, Optional[str]]] = []
    for arr_key in ("includes", "show_if_exists", "show_if_missing"):
        val = routine_dict.get(arr_key)
        items = val if isinstance(val, list) else ([val] if isinstance(val, str) else [])
        for x in items:
            raw_s = str(x or "").strip()
            if raw_s and not _is_valid_canonical_routine_uri(raw_s):
                bad.append((arr_key, raw_s, suggest_canonical_routine_uri(raw_s) if "://" not in raw_s else None))
    resp_p = routine_dict.get("response_path")
    if isinstance(resp_p, str) and resp_p.strip() and not _is_valid_canonical_routine_uri(resp_p.strip().replace("{date}", "date")):
        raw_rp = resp_p.strip()
        bad.append(("response_path", raw_rp, suggest_canonical_routine_uri(raw_rp) if "://" not in raw_rp else None))
    return bad


def response_path_error(response_path: Any) -> Optional[str]:
    """Returns an error message when a routine's response_path does not target a document file, else None."""
    if not response_path:
        return None
    if not isinstance(response_path, str):
        return "Routine response_path must be a string URI."
    clean_rp = response_path.strip()
    if "://" not in clean_rp:
        return format_non_canonical_uri_message("response_path", clean_rp, suggest_canonical_routine_uri(clean_rp))
    try:
        target_name = InSetuURI(clean_rp.replace("{date}", "date")).basename
    except (ValueError, TypeError):
        return f"Routine response_path '{response_path}' is not a valid URI."
    suffix = Path(target_name).suffix.lower()
    if suffix not in ROUTINE_RESPONSE_DOCUMENT_EXTENSIONS:
        allowed = ", ".join(sorted(ROUTINE_RESPONSE_DOCUMENT_EXTENSIONS))
        return (
            f"Routine response_path '{response_path}' must target a document ({allowed}). "
            "Code changes must go through bridge.sync so they are validated and recorded."
        )
    return None


def validate_routine_definition(
    routine_dict: Dict[str, Any],
    normalize_cond_fn: Optional[Callable[[str, Optional[Dict[str, Any]]], Tuple[str, Dict[str, Any]]]] = None,
) -> Tuple[bool, str, List[List[str]]]:
    """
    Validates a parsed routine definition dictionary:
    1. Verifies slug-safe 'id', canonical frontmatter URIs, and non-empty 'nodes' list.
    2. Compiles topological wavefronts via Ring 0 resolve_dag_wavefronts (rejecting unknown parents or cycles).
    3. Validates every node's 'when'/'condition' and 'until' expression via ast.parse(..., mode='eval').
    Returns (is_valid, error_message, wavefront_id_groups).
    """
    if not isinstance(routine_dict, dict):
        return False, "Routine definition must be a dictionary.", []
    rid = str(routine_dict.get("id") or "").strip()
    if not rid or not re.match(r'^[a-zA-Z0-9_-]+$', rid):
        return False, f"Invalid or missing routine id '{rid}'.", []
    response_err = response_path_error(routine_dict.get("response_path"))
    if response_err:
        return False, response_err, []
    bad_uris = find_non_canonical_routine_uris(routine_dict)
    if bad_uris:
        fld, raw_v, suggested = bad_uris[0]
        return False, format_non_canonical_uri_message(fld, raw_v, suggested), []
    inc_prompt = routine_dict.get("include_prompt")
    if isinstance(inc_prompt, str) and inc_prompt.strip():
        try:
            resolve_prompt_uri(inc_prompt)
        except ValueError as exc:
            return False, f"Invalid include_prompt in routine '{rid}': {exc}", []
    nodes = routine_dict.get("nodes")
    if not isinstance(nodes, list) or len(nodes) == 0:
        if routine_dict.get("includes") or routine_dict.get("include_prompt"):
            return True, "", []
        return False, f"Routine '{rid}' must define a non-empty 'nodes' list.", []

    cond_normalizer = normalize_cond_fn or _default_normalize_cond_expr

    def _validate_expr_syntax(expr_str: Optional[str], label: str) -> Optional[str]:
        if not expr_str or not str(expr_str).strip():
            return None
        s_expr, _ = cond_normalizer(str(expr_str).strip(), None)
        try:
            ast.parse(s_expr, mode="eval")
            return None
        except SyntaxError as se:
            return f"Invalid {label} expression '{expr_str}': {se.msg}"

    try:
        waves = compile_node_wavefronts(nodes)
        wave_ids = [[n["id"] for n in w] for w in waves]
    except (CycleError, ValueError) as e:
        return False, f"DAG Topology Error in routine '{rid}': {e}", []

    def _validate_single_node(node_obj: Dict[str, Any], label_prefix: str) -> Optional[str]:
        node_id = str(node_obj.get("id", "unknown")).strip()
        if node_id in RESERVED_ROUTINE_NODE_IDS:
            return f"Node id '{node_id}' in routine '{rid}' is a reserved envelope namespace key."
        if str(node_obj.get("type", "llm")).lower() == "llm":
            if isinstance(node_obj.get("prompt_uri"), str) and node_obj["prompt_uri"].strip():
                try:
                    resolve_prompt_uri(node_obj["prompt_uri"])
                except ValueError as exc:
                    return f"Invalid prompt_uri on {label_prefix} '{node_id}' in routine '{rid}': {exc}"
            if node_obj.get("tier") and "{{" not in str(node_obj.get("tier")):
                try:
                    validate_tier_name(node_obj.get("tier"))
                except ValueError as te:
                    return f"Invalid tier on {label_prefix} '{node_id}' in routine '{rid}': {te}"
            m_prompts = node_obj.get("mode_prompts")
            if isinstance(m_prompts, dict) and m_prompts:
                invalid_m = [str(m) for m in m_prompts if str(m).strip().lower() not in EPISTEMIC_MODES]
                if invalid_m:
                    return f"Node '{node_id}' in routine '{rid}' has unknown mode prompt section(s): {', '.join(invalid_m)}."
                if not str(node_obj.get("prompt") or node_obj.get("prompt_uri") or routine_dict.get("include_prompt") or "").strip():
                    missing_m = [m for m in required_modes_for_routine(routine_dict) if not str(m_prompts.get(m) or "").strip()]
                    if missing_m:
                        return f"Node '{node_id}' in routine '{rid}' is missing mode prompt section(s): {', '.join(missing_m)}."
        for cond_key in ("when", "condition", "until"):
            err = _validate_expr_syntax(node_obj.get(cond_key), f"{label_prefix} '{node_id}' {cond_key}")
            if err:
                return err
        return None

    for n in nodes:
        if not isinstance(n, dict):
            continue
        nid = str(n.get("id", "unknown")).strip()
        node_err = _validate_single_node(n, "node")
        if node_err:
            return False, node_err, []
        if str(n.get("type") or "").lower() == "loop":
            body_nodes = n.get("body") or n.get("nodes") or []
            if isinstance(body_nodes, list) and body_nodes:
                try:
                    compile_node_wavefronts(body_nodes)
                except (CycleError, ValueError) as e:
                    return False, f"DAG Topology Error in loop '{nid}': {e}", []
                for bn in body_nodes:
                    if isinstance(bn, dict):
                        bn_err = _validate_single_node(bn, "loop node")
                        if bn_err:
                            return False, bn_err, []

    return True, "", wave_ids


def _extract_markdown_node_sections(body_text: str) -> Dict[str, str]:
    """Splits a Markdown-as-Code routine body by top-level `## <node_id>` headings, ignoring empty `---` artifacts and preserving unheaded bodies under 'execute_prompt'."""
    if not body_text or not body_text.strip():
        return {}
    cleaned_body = re.sub(r'^(?:\s*---\s*\n)+', '', body_text.replace("\r\n", "\n")).strip()
    if not cleaned_body:
        return {}
    sections: Dict[str, List[str]] = {}
    preamble_lines: List[str] = []
    current_node_id: Optional[str] = None
    heading_re = re.compile(r'^##\s+([a-zA-Z0-9_-]+(?::[a-zA-Z0-9_-]+)?)\s*(?:<!--.*?-->)?\s*$')
    for line in cleaned_body.split("\n"):
        m = heading_re.match(line.strip())
        if m:
            current_node_id = m.group(1).strip()
            sections.setdefault(current_node_id, [])
        elif current_node_id is not None:
            sections[current_node_id].append(line)
        else:
            preamble_lines.append(line)
    if not sections and preamble_lines:
        clean_preamble = "\n".join(preamble_lines).strip()
        if clean_preamble:
            return {"execute_prompt": clean_preamble}
    return {nid: "\n".join(lines).strip() for nid, lines in sections.items()}


def parse_routine_content(
    raw_text: str,
    fallback_id: str = "routine",
    is_markdown: bool = True,
    *,
    strict_uris: bool = True,
) -> Dict[str, Any]:
    """
    Parses either a Markdown-as-Code (.md) routine (YAML frontmatter + ## <node_id> sections)
    or a YAML (.yaml/.yml) routine into a normalized definition dict with compiled wavefronts.
    When `strict_uris=False`, routines with scheme-less frontmatter URIs still parse with `refused=True`
    so discovery and `check_routine` can surface findings and proposed fixes.
    """
    return copy.deepcopy(_parse_routine_text(raw_text or "", str(fallback_id), bool(is_markdown), bool(strict_uris)))


@functools.lru_cache(maxsize=512)
def _parse_routine_text(raw_text: str, fallback_id: str, is_markdown: bool, strict_uris: bool = True) -> Dict[str, Any]:
    if not raw_text or not raw_text.strip():
        raise ValueError(f"Routine '{fallback_id}' is empty.")

    section_prompts: Dict[str, str] = {}
    if is_markdown or raw_text.lstrip().startswith("---"):
        yaml_meta, body, fm_match = parse_frontmatter(raw_text)
        if fm_match and isinstance(yaml_meta, dict):
            defn = dict(yaml_meta)
            section_prompts = _extract_markdown_node_sections(body)
        else:
            parsed_yaml = load_yaml_string(raw_text)
            defn = dict(parsed_yaml) if isinstance(parsed_yaml, dict) else {}
    else:
        parsed_yaml = load_yaml_string(raw_text)
        defn = dict(parsed_yaml) if isinstance(parsed_yaml, dict) else {}

    rid = str(defn.get("id") or fallback_id).strip()
    defn["id"] = rid
    title_val = defn.get("title") or defn.get("name") or rid.replace("_", " ").title()
    defn["title"] = str(title_val)
    defn["name"] = str(defn.get("name") or title_val)
    defn["domain"] = str(defn.get("domain") or "Routines")
    defn["description"] = str(defn.get("description") or "")
    slash_cmd = defn.get("slash_command")
    defn["slash_command"] = str(slash_cmd) if slash_cmd else f"/{rid}"
    bad_fm_uris = find_non_canonical_routine_uris(defn)
    if bad_fm_uris:
        if strict_uris:
            fld, raw_v, suggested = bad_fm_uris[0]
            raise ValueError(format_non_canonical_uri_message(fld, raw_v, suggested))
        defn["refused"] = True
    for arr_key in ("includes", "show_if_exists", "show_if_missing"):
        val = defn.get(arr_key)
        if isinstance(val, list):
            defn[arr_key] = [
                str(InSetuURI(str(x).strip())) if _is_valid_canonical_routine_uri(str(x).strip()) else str(x).strip()
                for x in val if str(x).strip()
            ]
        elif isinstance(val, str) and val.strip():
            defn[arr_key] = [str(InSetuURI(val.strip())) if _is_valid_canonical_routine_uri(val.strip()) else val.strip()]
        else:
            defn[arr_key] = []

    if defn.get("include_prompt") and isinstance(defn["include_prompt"], str):
        try:
            defn["include_prompt"] = resolve_prompt_uri(defn["include_prompt"])
        except ValueError:
            if strict_uris:
                raise
            defn["refused"] = True

    raw_nodes = defn.get("nodes")
    nodes: List[Dict[str, Any]] = []
    if isinstance(raw_nodes, list) and raw_nodes:
        for idx, n in enumerate(raw_nodes):
            if not isinstance(n, dict) or not n.get("id"):
                continue
            node_copy = dict(n)
            nid = str(node_copy["id"]).strip()
            node_copy["id"] = nid
            parents = node_copy.get("parents") or node_copy.get("depends_on") or []
            if isinstance(parents, str):
                parents = [p.strip() for p in parents.split(",") if p.strip()]
            node_copy["parents"] = [str(p).strip() for p in parents if str(p).strip()]
            node_copy.setdefault("order", (idx + 1) * 10)
            if node_copy.get("prompt_uri") and isinstance(node_copy["prompt_uri"], str):
                try:
                    node_copy["prompt_uri"] = resolve_prompt_uri(node_copy["prompt_uri"])
                except ValueError:
                    if strict_uris:
                        raise
                    defn["refused"] = True
            mode_prefix = f"{nid}:"
            mode_sections = {
                k[len(mode_prefix):].strip().lower(): v
                for k, v in section_prompts.items()
                if k.startswith(mode_prefix) and v
            }
            if mode_sections:
                node_copy["mode_prompts"] = mode_sections
            if nid in section_prompts and section_prompts[nid]:
                node_copy["prompt"] = section_prompts[nid]
            elif (
                idx == 0
                and str(node_copy.get("type", "llm")).lower() == "llm"
                and not node_copy.get("prompt")
                and not node_copy.get("prompt_uri")
            ):
                if "execute_prompt" in section_prompts and len(section_prompts) == 1:
                    node_copy["prompt"] = section_prompts["execute_prompt"]
                elif defn.get("include_prompt"):
                    node_copy["prompt_uri"] = str(defn["include_prompt"])
            if str(node_copy.get("type") or "").lower() == "loop":
                raw_body = node_copy.get("body") or node_copy.get("nodes") or []
                if isinstance(raw_body, list):
                    hydrated_body = []
                    for b_idx, bn in enumerate(raw_body):
                        if not isinstance(bn, dict) or not bn.get("id"):
                            continue
                        bn_copy = dict(bn)
                        bn_id = str(bn_copy["id"]).strip()
                        bn_copy["id"] = bn_id
                        b_parents = bn_copy.get("parents") or bn_copy.get("depends_on") or []
                        if isinstance(b_parents, str):
                            b_parents = [p.strip() for p in b_parents.split(",") if p.strip()]
                        bn_copy["parents"] = [str(p).strip() for p in b_parents if str(p).strip()]
                        bn_copy.setdefault("order", (b_idx + 1) * 10)
                        if bn_copy.get("prompt_uri") and isinstance(bn_copy["prompt_uri"], str):
                            try:
                                bn_copy["prompt_uri"] = resolve_prompt_uri(bn_copy["prompt_uri"])
                            except ValueError:
                                if strict_uris:
                                    raise
                                defn["refused"] = True
                        bn_mode_prefix = f"{bn_id}:"
                        bn_mode_sections = {
                            k[len(bn_mode_prefix):].strip().lower(): v
                            for k, v in section_prompts.items()
                            if k.startswith(bn_mode_prefix) and v
                        }
                        if bn_mode_sections:
                            bn_copy["mode_prompts"] = bn_mode_sections
                        if bn_id in section_prompts and section_prompts[bn_id]:
                            bn_copy["prompt"] = section_prompts[bn_id]
                        hydrated_body.append(bn_copy)
                    node_copy["body"] = hydrated_body
            nodes.append(node_copy)
    elif defn.get("include_prompt") or section_prompts or defn.get("includes"):
        first_section_id = next(iter(section_prompts.keys()), "execute_prompt")
        single_node: Dict[str, Any] = {
            "id": first_section_id,
            "type": "llm",
            "tier": str(defn.get("tier") or "standard"),
            "parents": [],
            "order": 10,
        }
        if defn.get("include_prompt"):
            single_node["prompt_uri"] = str(defn["include_prompt"])
        if first_section_id in section_prompts:
            single_node["prompt"] = section_prompts[first_section_id]
        nodes.append(single_node)

    defn["nodes"] = nodes
    if nodes:
        try:
            waves = resolve_dag_wavefronts(nodes, id_key="id", parents_key="parents", order_key="order")
            defn["wavefronts"] = [[n["id"] for n in w] for w in waves]
        except (CycleError, ValueError):
            defn["wavefronts"] = [[n["id"]] for n in nodes]
    else:
        defn["wavefronts"] = []
    var_sources = [raw_text]
    for n in nodes:
        if isinstance(n.get("prompt"), str):
            var_sources.append(n["prompt"])
    defn["variables"] = extract_template_variables("\n".join(var_sources))
    return defn


def serialize_routine_to_markdown(defn: Dict[str, Any]) -> str:
    """Serializes a routine definition dict into Markdown-as-Code (YAML frontmatter + ## <node_id> sections)."""
    rid = str(defn.get("id") or slugify(defn.get("title") or defn.get("name") or "routine") or "routine")
    title = str(defn.get("title") or defn.get("name") or rid)
    fm_data: Dict[str, Any] = {
        "id": rid,
        "title": title,
        "domain": str(defn.get("domain") or "Routines"),
        "description": str(defn.get("description") or ""),
        "slash_command": str(defn.get("slash_command") or f"/{rid}"),
    }
    for opt_key in ("scopes", "includes", "show_if_exists", "show_if_missing", "include_prompt", "response_path", "archive_path", "mcp_expose", "transport", "intent_key", "intent_description", "modes", "default_mode", "default_epistemic_mode", "mode_sections", "output"):
        if opt_key in defn and defn[opt_key] not in (None, [], ""):
            fm_data[opt_key] = defn[opt_key]

    nodes_list = defn.get("nodes") or []
    clean_nodes = []
    body_sections = []
    for n in nodes_list:
        if not isinstance(n, dict) or not n.get("id"):
            continue
        n_copy = dict(n)
        prompt_body = str(n_copy.pop("prompt", "") or "").strip()
        mode_prompts = n_copy.pop("mode_prompts", None)
        if str(n_copy.get("type") or "").lower() == "loop" and isinstance(n_copy.get("body"), list):
            clean_body = []
            for bn in n_copy["body"]:
                if not isinstance(bn, dict) or not bn.get("id"):
                    continue
                bn_copy = dict(bn)
                b_prompt = str(bn_copy.pop("prompt", "") or "").strip()
                b_mode_prompts = bn_copy.pop("mode_prompts", None)
                clean_body.append(bn_copy)
                if b_prompt:
                    body_sections.append(f"## {bn_copy['id']}\n{b_prompt}")
                if isinstance(b_mode_prompts, dict):
                    for bm_key, bm_body in b_mode_prompts.items():
                        if str(bm_body or "").strip():
                            body_sections.append(f"## {bn_copy['id']}:{bm_key}\n{str(bm_body).strip()}")
            n_copy["body"] = clean_body
        clean_nodes.append(n_copy)
        if prompt_body:
            body_sections.append(f"## {n_copy['id']}\n{prompt_body}")
        if isinstance(mode_prompts, dict):
            for m_key, m_body in mode_prompts.items():
                if str(m_body or "").strip():
                    body_sections.append(f"## {n_copy['id']}:{m_key}\n{str(m_body).strip()}")
    if clean_nodes:
        fm_data["nodes"] = clean_nodes
    body_str = "\n\n".join(body_sections)
    return update_frontmatter(body_str, fm_data)
