"""Workspace routine discovery, 3-tier override cascade loader, prompt resolution, and CRUD persistence."""

from datetime import datetime
import hashlib
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from insetu.core.agent.routine_grammar import (
    find_non_canonical_routine_uris as _find_non_canonical_routine_uris,
    parse_routine_content as _parse_routine_content,
    response_path_error as _response_path_error,
    serialize_routine_to_markdown as _serialize_routine_to_markdown,
    validate_routine_definition as _validate_routine_definition,
)
from insetu.core.prompts.engine_prompts import require_prompt_text, resolve_prompt_text
from insetu.core.prompts.prompt_uri import resolve_prompt_uri
from insetu.core.sdk import TemplateOverlayVFSDriver, resolve_dag_wavefronts, slugify
from insetu.core.utils_core import InSetuURI

_ROUTINES_DRIVER = TemplateOverlayVFSDriver(module_subdir="routines")


def persist_routine_response(ctx, routine: Dict[str, Any], response_text: str) -> Optional[str]:
    """
    Saves a routine's declared report (response_path) directly through the VFS and returns its URI.
    Only document targets are allowed, so response_path can never bypass bridge.sync for code.
    """
    resp_path_tpl = routine.get("response_path")
    if not (resp_path_tpl and response_text and isinstance(resp_path_tpl, str)):
        return None
    err = _response_path_error(resp_path_tpl)
    if err:
        raise PermissionError(err)
    date_str = datetime.now().strftime("%Y-%m-%d")
    resolved_resp_uri = str(InSetuURI(resp_path_tpl.replace("{date}", date_str)))
    save_meta: Dict[str, Any] = {"original_response_path": resp_path_tpl}
    if routine.get("archive_path"):
        save_meta["archive_path"] = routine["archive_path"]
    ctx.vfs.save(resolved_resp_uri, response_text, data=save_meta)
    return resolved_resp_uri


def resolve_raw_node_prompt(
    ctx,
    node: Dict[str, Any],
    routine: Dict[str, Any],
    epistemic_mode: Optional[str] = None,
) -> str:
    """Resolves the raw un-interpolated prompt template for a routine node, selecting `mode_prompts[epistemic_mode]` when present."""
    mode_prompts = node.get("mode_prompts") if isinstance(node, dict) else None
    mode_key = str(epistemic_mode or "").strip().lower()
    raw_p = ""
    if isinstance(mode_prompts, dict) and mode_key and mode_prompts.get(mode_key):
        raw_p = str(mode_prompts[mode_key]).strip()
    if not raw_p:
        raw_p = str(node.get("prompt") or node.get("user_message") or "").strip()
    if re.fullmatch(r'[-\s]+', raw_p):
        raw_p = ""
    p_uri = str(node.get("prompt_uri") or routine.get("include_prompt") or "").strip()
    if p_uri:
        p_uri = resolve_prompt_uri(p_uri)
    if not raw_p and not p_uri and isinstance(mode_prompts, dict) and mode_prompts:
        nid = node.get("id", "unknown") if isinstance(node, dict) else "unknown"
        rid = routine.get("id", "unknown") if isinstance(routine, dict) else "unknown"
        raise ValueError(
            f"Node '{nid}' in routine '{rid}' has no prompt section for mode '{mode_key or 'default'}' (available: {', '.join(sorted(mode_prompts))})."
        )
    base_fp = p_uri or str(routine.get("filepath") or "ctx://prompts/routine.md")
    if raw_p:
        return resolve_prompt_text(ctx, target_uri=base_fp, raw_content=raw_p, interpolate_vars=False) or ""
    if p_uri:
        return require_prompt_text(resolve_prompt_text(ctx, target_uri=p_uri, interpolate_vars=False), p_uri, routine.get("id"))
    return ""

def _format_routine_summary(rid: str, loaded: Dict[str, Any]) -> Dict[str, Any]:
    modes_dict = loaded.get("modes") or {}
    modes_list = [
        {
            "id": m_id,
            "label": m_cfg.get("label") or f"/{m_id}",
            "routine": m_cfg.get("routine") or rid,
            "description": m_cfg.get("description") or "",
            "effective_intent": m_cfg.get("effective_intent"),
        }
        for m_id, m_cfg in modes_dict.items()
        if isinstance(m_cfg, dict)
    ]
    nodes_list = loaded.get("nodes") or []
    wavefronts = loaded.get("wavefronts")
    if not wavefronts and nodes_list:
        try:
            waves = resolve_dag_wavefronts(nodes_list, id_key="id", parents_key="parents", order_key="order")
            wavefronts = [[n["id"] for n in w] for w in waves]
        except Exception:
            wavefronts = [[n.get("id")] for n in nodes_list if isinstance(n, dict) and n.get("id")]

    title_val = loaded.get("title") or loaded.get("name") or rid.replace("_", " ").title()
    return {
        "id": loaded.get("id") or rid, "name": loaded.get("name") or title_val, "title": title_val,
        "domain": loaded.get("domain") or "Routines", "slash_command": loaded.get("slash_command") or f"/{rid}",
        "scopes": list(loaded.get("scopes") or []), "description": loaded.get("description") or "",
        "default_mode": loaded.get("default_mode") or "auto", "transport": loaded.get("transport") or "auto",
        "intent_key": loaded.get("intent_key"), "intent_description": loaded.get("intent_description"),
        "modes": modes_list, "nodes": nodes_list, "node_count": len(nodes_list),
        "wavefronts": wavefronts or [], "variables": loaded.get("variables") or [],
        "includes": loaded.get("includes") or [], "show_if_exists": loaded.get("show_if_exists") or [],
        "show_if_missing": loaded.get("show_if_missing") or [], "include_prompt": loaded.get("include_prompt"),
        "response_path": loaded.get("response_path"), "archive_path": loaded.get("archive_path"),
        "filepath": loaded.get("filepath") or f"ctx://routines/.templates/agent/{rid}.md",
        "source": loaded.get("source") or "builtin", "has_override": bool(loaded.get("has_override", False)),
        "is_shared": bool(loaded.get("is_shared", False)), "source_workspace": loaded.get("source_workspace"),
        "refused": bool(loaded.get("refused", False)),
    }

def _iter_module_routine_files(ctx) -> List[Tuple[str, str, Path]]:
    results: List[Tuple[str, str, Path]] = []
    active_mods = ctx.get_active_modules() if ctx is not None else ["agent"]
    if "agent" not in active_mods:
        active_mods = ["agent"] + list(active_mods)
    seen = set()
    for mod_name in active_mods:
        if mod_name in seen:
            continue
        seen.add(mod_name)
        mod_dir = _ROUTINES_DRIVER.resolve_module_dir(mod_name, ctx.workspace_id if ctx else "default")
        if not mod_dir or not mod_dir.exists():
            continue
        seen_stems: Set[str] = set()
        for ext in ("*.md", "*.yaml", "*.yml"):
            for p in sorted(mod_dir.glob(ext)):
                if p.is_file() and p.stem not in seen_stems:
                    seen_stems.add(p.stem)
                    results.append((mod_name, p.stem, p))
    return results

def _read_routine_uri_or_path(ctx, uri_str: str, fallback_path: Optional[Path] = None) -> Optional[str]:
    """Reads a routine through the VFS write-through cache first, falling back to VFS absolute artifact read."""
    if ctx is not None:
        val = ctx.vfs.read(uri_str)
        if val is not None:
            return val
        if fallback_path is not None:
            return ctx.vfs.read(fallback_path.as_posix(), is_absolute_artifact=True)
        return None
    if fallback_path is not None and fallback_path.is_file():
        return fallback_path.read_text(encoding="utf-8")
    return None

def list_available_routines(ctx=None) -> List[Dict[str, Any]]:
    """Discovers all declarative routines (.md and .yaml) across Built-in Module .templates, Global User Templates, Workspace Overrides, and Shared Mounts."""
    routines_map: Dict[str, Dict[str, Any]] = {}

    for mod_name, stem, fpath in _iter_module_routine_files(ctx):
        try:
            tpl_uri = f"ctx://routines/.templates/{mod_name}/{fpath.name}"
            raw = _read_routine_uri_or_path(ctx, tpl_uri, fpath)
            if not raw:
                continue
            parsed = _parse_routine_content(raw, fallback_id=stem, is_markdown=(fpath.suffix.lower() == ".md"), strict_uris=False)
            rid = parsed["id"]
            parsed["source"] = "builtin"
            parsed["module"] = mod_name
            parsed["filepath"] = tpl_uri
            routines_map[rid] = _format_routine_summary(rid, parsed)
        except Exception:
            continue

    try:
        user_dir = _ROUTINES_DRIVER.ensure_global_user_templates_dir(ctx.workspace_id if ctx else "default")
        if user_dir.exists():
            for ext in ("*.md", "*.yaml", "*.yml"):
                for p in sorted(user_dir.glob(ext)):
                    if not p.is_file():
                        continue
                    try:
                        user_uri = f"ctx://routines/.templates/user/{p.name}"
                        raw = _read_routine_uri_or_path(ctx, user_uri, p)
                        if not raw:
                            continue
                        parsed = _parse_routine_content(raw, fallback_id=p.stem, is_markdown=(p.suffix.lower() == ".md"), strict_uris=False)
                        rid = parsed["id"]
                        parsed["has_override"] = rid in routines_map
                        parsed["source"] = "user_template"
                        parsed["filepath"] = user_uri
                        routines_map[rid] = _format_routine_summary(rid, parsed)
                    except Exception:
                        continue
    except Exception:
        pass

    if ctx is not None:
        ws_uris = list(ctx.vfs.walk("ctx://routines", exts=[".md", ".yaml", ".yml"]))
        for ws_uri in sorted(ws_uris):
            if "/.templates/" in ws_uri:
                continue
            try:
                raw = ctx.vfs.read(ws_uri)
                if not raw:
                    continue
                fname = InSetuURI(ws_uri).basename
                stem = Path(fname).stem
                parsed = _parse_routine_content(raw, fallback_id=stem, is_markdown=fname.lower().endswith(".md"), strict_uris=False)
                rid = parsed["id"]
                parsed["has_override"] = rid in routines_map
                parsed["source"] = "workspace"
                parsed["filepath"] = f"ctx://routines/{fname}"
                routines_map[rid] = _format_routine_summary(rid, parsed)
            except Exception:
                continue

        legacy_dir = Path(ctx.paths["control_dir"]).joinpath("routines")
        if legacy_dir.exists() and legacy_dir.is_dir():
            for ext in ("*.md", "*.yaml", "*.yml"):
                for fpath in sorted(legacy_dir.glob(ext)):
                    if not fpath.is_file():
                        continue
                    try:
                        ws_uri = f"ctx://routines/{fpath.name}"
                        raw = _read_routine_uri_or_path(ctx, ws_uri, fpath)
                        if not raw:
                            continue
                        parsed = _parse_routine_content(raw, fallback_id=fpath.stem, is_markdown=(fpath.suffix.lower() == ".md"), strict_uris=False)
                        rid = parsed["id"]
                        if rid in routines_map and routines_map[rid].get("source") == "workspace":
                            continue
                        parsed["has_override"] = rid in routines_map
                        parsed["source"] = "workspace"
                        parsed["filepath"] = ws_uri
                        routines_map[rid] = _format_routine_summary(rid, parsed)
                    except Exception:
                        continue

        for domain_name in ("agent",):
            try:
                for target_ws, ws_uri in ctx.iter_shared_mount_files(domain=domain_name, exts=[".md", ".yaml", ".yml"]):
                    raw = ctx.vfs.read(ws_uri)
                    if not raw:
                        continue
                    try:
                        parsed = _parse_routine_content(raw, fallback_id=Path(ws_uri).stem, is_markdown=ws_uri.endswith(".md"), strict_uris=False)
                        rid = f"{target_ws}__{parsed['id']}"
                        parsed["id"] = rid
                        parsed["title"] = f"[🌐 {target_ws}] {parsed.get('title') or rid}"
                        parsed["name"] = parsed["title"]
                        parsed["filepath"] = ws_uri
                        parsed["source"] = "shared"
                        parsed["is_shared"] = True
                        parsed["source_workspace"] = target_ws
                        routines_map[rid] = _format_routine_summary(rid, parsed)
                    except Exception:
                        pass
            except Exception:
                pass

    return list(routines_map.values())

def resolve_routine_mode(routine: Dict[str, Any], requested_mode: Optional[str] = None) -> Tuple[str, str, Optional[str]]:
    """
    Resolves a requested slash mode against the routine's declarative `modes:` block.
    Returns (canonical_mode_id, initial_effective_intent, handoff_routine_id).
    """
    modes_map = routine.get("modes") or {}
    default_mode = str(routine.get("default_mode") or "auto").strip().lower()
    raw = str(requested_mode or default_mode).strip().lower().lstrip("/")

    if raw in modes_map and isinstance(modes_map[raw], dict):
        m_cfg = modes_map[raw]
        target_routine = m_cfg.get("routine")
        return raw, str(m_cfg.get("effective_intent") or "EDIT_CODE"), target_routine

    if default_mode in modes_map and isinstance(modes_map[default_mode], dict):
        m_cfg = modes_map[default_mode]
        return default_mode, str(m_cfg.get("effective_intent") or "EDIT_CODE"), m_cfg.get("routine")
    return raw or "auto", "EDIT_CODE", None

def load_routine_definition(ctx, routine_id: str = "workspace_turn") -> Dict[str, Any]:
    """
    Loads a declarative routine (.md or .yaml) across the 3-Tier Same-Name Override Cascade:
    1. Workspace Override (ctx://routines/<id>.md|.yaml or .insetu/routines/<id>.yaml)
    2. Global User Template (ctx://routines/.templates/user/<id>.md|.yaml)
    3. Built-in Module Template (ctx://routines/.templates/<mod>/<id>.md|.yaml)
    """
    raw_input = str(routine_id or "workspace_turn").strip()
    if ctx is not None and raw_input.startswith(("ctx://", "ws://", "vfs://")):
        raw_content = ctx.vfs.read(raw_input)
        if raw_content:
            parsed = _parse_routine_content(raw_content, fallback_id=Path(raw_input).stem, is_markdown=raw_input.endswith(".md"))
            parsed["filepath"] = raw_input
            return parsed

    clean_id = re.sub(r'[^a-zA-Z0-9_-]', '', raw_input.lstrip("/"))
    if not clean_id:
        clean_id = "workspace_turn"
    if ctx is not None:
        for ext in (".md", ".yaml", ".yml"):
            ws_uri = f"ctx://routines/{clean_id}{ext}"
            raw_ws = ctx.vfs.read(ws_uri)
            if raw_ws:
                parsed = _parse_routine_content(raw_ws, fallback_id=clean_id, is_markdown=(ext == ".md"))
                parsed["filepath"] = ws_uri
                parsed["source"] = "workspace"
                return parsed
            legacy_path = Path(ctx.paths["control_dir"]).joinpath("routines", f"{clean_id}{ext}")
            if legacy_path.exists():
                raw_leg = ctx.vfs.read(legacy_path.as_posix(), is_absolute_artifact=True)
                if raw_leg:
                    parsed = _parse_routine_content(raw_leg, fallback_id=clean_id, is_markdown=(ext == ".md"))
                    parsed["filepath"] = f"ctx://routines/{clean_id}{ext}"
                    parsed["source"] = "workspace"
                    return parsed
        for ext in (".md", ".yaml", ".yml"):
            user_uri = f"ctx://routines/.templates/user/{clean_id}{ext}"
            raw_user = ctx.vfs.read(user_uri)
            if raw_user:
                parsed = _parse_routine_content(raw_user, fallback_id=clean_id, is_markdown=(ext == ".md"))
                parsed["filepath"] = user_uri
                parsed["source"] = "user_template"
                return parsed

    for mod_name, stem, fpath in _iter_module_routine_files(ctx):
        if stem == clean_id:
            tpl_uri = f"ctx://routines/.templates/{mod_name}/{fpath.name}"
            raw = _read_routine_uri_or_path(ctx, tpl_uri, fpath)
            if not raw:
                continue
            parsed = _parse_routine_content(raw, fallback_id=clean_id, is_markdown=(fpath.suffix.lower() == ".md"))
            parsed["filepath"] = tpl_uri
            parsed["source"] = "builtin"
            parsed["module"] = mod_name
            return parsed

    raise FileNotFoundError(f"Agent routine '{clean_id}' not found.")


def save_routine_definition_payload(ctx, raw_payload: Dict[str, Any]) -> Tuple[Dict[str, Any], int]:
    """Validates and persists a workspace or user-template routine override (`POST agent/routines/save`)."""
    data = dict(raw_payload or {})
    if isinstance(data.get("routine"), dict):
        nested = dict(data.pop("routine"))
        nested.update(data)
        data = nested
    scope = str(data.pop("scope", "workspace") or "workspace").strip().lower()
    raw_content = data.pop("raw_content", None) or data.pop("markdown_text", None)
    original_id = str(data.pop("original_id", "") or "").strip()

    try:
        if raw_content and isinstance(raw_content, str) and raw_content.strip():
            parsed = _parse_routine_content(raw_content, fallback_id=data.get("id") or "routine", is_markdown=True)
            rid = slugify(data.get("id") or parsed.get("id") or parsed.get("title") or "routine")
            parsed["id"] = rid
            is_valid, err_msg, wave_ids = _validate_routine_definition(parsed)
            if not is_valid:
                return {"error": err_msg}, 422
            parsed["wavefronts"] = wave_ids
            md_content = raw_content if raw_content.lstrip().startswith("---") else _serialize_routine_to_markdown(parsed)
        else:
            rid = slugify(data.get("id") or data.get("title") or data.get("name") or "routine")
            if not rid:
                return {"error": "Routine id or title is required."}, 400
            data["id"] = rid
            is_valid, err_msg, wave_ids = _validate_routine_definition(data)
            if not is_valid:
                return {"error": err_msg}, 422
            md_content = _serialize_routine_to_markdown(data)
            parsed = _parse_routine_content(md_content, fallback_id=rid, is_markdown=True)
            parsed["wavefronts"] = wave_ids
    except Exception as val_err:
        return {"error": str(val_err)}, 422

    target_uri = (
        f"ctx://routines/.templates/user/{rid}.md"
        if scope in ("user", "global", "user_template")
        else f"ctx://routines/{rid}.md"
    )
    if original_id and original_id != rid:
        old_uri = (
            f"ctx://routines/.templates/user/{original_id}.md"
            if scope in ("user", "global", "user_template")
            else f"ctx://routines/{original_id}.md"
        )
        if ctx.vfs.read(old_uri) is not None:
            ctx.vfs.delete(old_uri)

    ctx.vfs.save(target_uri, md_content)
    return {
        "status": "success",
        "filepath": target_uri,
        "routine": {**parsed, "filepath": target_uri, "source": "user_template" if "user/" in target_uri else "workspace"},
        "routines": list_available_routines(ctx),
        "job_id": None,
    }, 200


def delete_routine_override_payload(ctx, raw_payload: Dict[str, Any]) -> Dict[str, Any]:
    """Deletes a workspace or user-template routine override (`POST agent/routines/delete`)."""
    data = raw_payload or {}
    rid = str(data.get("id") or "").strip().lstrip("/")
    fp = str(data.get("filepath") or "").strip()
    scope = str(data.get("scope") or "workspace").strip().lower()

    candidates = []
    if fp and fp.startswith("ctx://routines/") and not InSetuURI(fp).is_readonly_template:
        candidates.append(fp)
    if rid:
        if scope in ("user", "global", "user_template"):
            candidates.extend([f"ctx://routines/.templates/user/{rid}.md", f"ctx://routines/.templates/user/{rid}.yaml"])
        else:
            candidates.extend([f"ctx://routines/{rid}.md", f"ctx://routines/{rid}.yaml"])

    deleted = []
    for cand in candidates:
        if ctx.vfs.read(cand) is not None:
            ctx.vfs.delete(cand)
            deleted.append(cand)

    return {
        "status": "success",
        "deleted": deleted,
        "routines": list_available_routines(ctx),
        "job_id": None,
    }


def approve_routine_uri_fix_payload(ctx, raw_payload: Dict[str, Any]) -> Tuple[Dict[str, Any], int]:
    """Applies a human-approved non-canonical URI fix to a routine file through bridge.sync after verifying file hash."""
    data = raw_payload or {}
    raw_filepath = str(data.get("filepath") or "")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_filepath):
        return {"error": "Routine filepath must not contain control characters."}, 400
    filepath = raw_filepath.strip()
    raw_uri = str(data.get("raw_uri") or "").strip()
    proposed_fix = str(data.get("proposed_fix") or "").strip()
    expected_hash = str(data.get("expected_hash") or "").strip()

    if not filepath or not raw_uri or not proposed_fix or not expected_hash:
        return {"error": "filepath, raw_uri, proposed_fix, and expected_hash are required."}, 400
    if not filepath.startswith("ctx://routines/") or InSetuURI(filepath).is_readonly_template:
        return {"error": f"Routine '{filepath}' is not an editable workspace or user routine."}, 400
    if "\n" in proposed_fix or "\r" in proposed_fix or "\n" in raw_uri or "\r" in raw_uri or "://" not in proposed_fix:
        return {"error": f"proposed_fix '{proposed_fix}' must be a single-line canonical URI."}, 400
    p_scheme, p_rest = proposed_fix.split("://", 1)
    p_segs = [s for s in p_rest.split("/") if s]
    if p_scheme.lower() not in ("ctx", "vfs", "ws") or not p_segs or ".." in p_segs:
        return {"error": f"proposed_fix '{proposed_fix}' is not a valid canonical URI."}, 400

    current_content = ctx.vfs.read(filepath)
    if current_content is None:
        return {"error": f"Routine '{filepath}' not found."}, 404
    actual_hash = hashlib.sha256(current_content.encode("utf-8")).hexdigest()
    if actual_hash != expected_hash:
        return {"error": "Routine file changed since the fix was proposed; refresh and review again."}, 409

    field_name = str(data.get("field") or "").strip()
    if field_name not in ("includes", "show_if_exists", "show_if_missing", "response_path"):
        return {"error": f"Unsupported frontmatter field '{field_name}'."}, 400

    is_md = filepath.lower().endswith(".md")
    try:
        parsed_cur = _parse_routine_content(current_content, fallback_id=Path(filepath).stem, is_markdown=is_md, strict_uris=False)
    except Exception as exc:
        return {"error": f"Routine '{filepath}' could not be parsed: {exc}"}, 400
    matching_findings = [
        (fld, rv, sug)
        for fld, rv, sug in _find_non_canonical_routine_uris(parsed_cur)
        if fld == field_name and rv == raw_uri
    ]
    if not matching_findings:
        return {"error": f"URI '{raw_uri}' not found under frontmatter field '{field_name}' in '{filepath}'."}, 404
    if not any(sug == proposed_fix for _, _, sug in matching_findings):
        return {"error": f"proposed_fix '{proposed_fix}' does not match the recomputed proposal for '{raw_uri}'."}, 400

    lines = current_content.splitlines()
    if is_md:
        fm_start = next((i for i, ln in enumerate(lines) if ln.strip() == "---"), -1)
        fm_end = next((i for i in range(fm_start + 1, len(lines)) if lines[i].strip() == "---"), -1) if fm_start != -1 else -1
        if fm_start == -1 or fm_end == -1:
            return {"error": f"Routine '{filepath}' has no YAML frontmatter."}, 404
        scan_range = range(fm_start + 1, fm_end)
    else:
        scan_range = range(0, len(lines))

    esc_uri = re.escape(raw_uri)
    scalar_re = re.compile(rf"^({re.escape(field_name)}\s*:\s*)(['\"]?){esc_uri}\2(\s*(?:#.*)?)$")
    flow_re = re.compile(rf"([\[,]\s*)(['\"]?){esc_uri}\2(\s*[,\]])")
    item_re = re.compile(rf"^(\s*-\s+)(['\"]?){esc_uri}\2(\s*(?:#.*)?)$")
    field_re = re.compile(rf"^{re.escape(field_name)}\s*:")

    match_idx = -1
    replaced_line = ""
    in_field = False
    for i in scan_range:
        ln = lines[i]
        if field_re.match(ln):
            in_field = True
            m_scalar = scalar_re.match(ln)
            if m_scalar:
                match_idx = i
                replaced_line = f"{m_scalar.group(1)}{m_scalar.group(2)}{proposed_fix}{m_scalar.group(2)}{m_scalar.group(3)}"
                break
            key_part, sep, val_part = ln.partition(":")
            m_flow = flow_re.search(val_part)
            if m_flow:
                match_idx = i
                new_val = val_part[:m_flow.start()] + f"{m_flow.group(1)}{m_flow.group(2)}{proposed_fix}{m_flow.group(2)}{m_flow.group(3)}" + val_part[m_flow.end():]
                replaced_line = f"{key_part}{sep}{new_val}"
                break
            continue
        if in_field:
            if ln.strip() and not ln[0].isspace():
                in_field = False
                continue
            m_item = item_re.match(ln)
            if m_item:
                match_idx = i
                replaced_line = f"{m_item.group(1)}{m_item.group(2)}{proposed_fix}{m_item.group(2)}{m_item.group(3)}"
                break
    if match_idx == -1:
        return {"error": f"URI '{raw_uri}' not found under frontmatter field '{field_name}' in '{filepath}'."}, 404

    start_i = max(0, match_idx - 1)
    end_i = min(len(lines), match_idx + 2)
    search_block = "\n".join(lines[start_i:end_i])
    replaced_lines = list(lines[start_i:end_i])
    replaced_lines[match_idx - start_i] = replaced_line
    replace_block = "\n".join(replaced_lines)

    patch_text = (
        f"<<<<<<< FILE: {filepath}\n"
        f"<<<<<<< COMMENT\n"
        f"Approve canonical routine URI fix ({raw_uri} -> {proposed_fix})\n"
        f"<<<<<<< SEARCH\n"
        f"{search_block}\n"
        f"=======\n"
        f"{replace_block}\n"
        f">>>>>>> REPLACE"
    )
    bridge_res = ctx.call("bridge.sync", text=patch_text, active_files=[filepath], dry_run=False, wait=True)
    if isinstance(bridge_res, dict) and bridge_res.get("status") == "not_confirmed":  # sent; it may still land
        return {"status": "not_confirmed", "message": bridge_res.get("message"), "filepath": filepath,
                "transaction_id": bridge_res.get("transaction_id")}, 202
    if not isinstance(bridge_res, dict) or not bridge_res.get("can_commit"):
        return {"error": "Bridge failed to apply routine URI fix.", "bridge": bridge_res}, 422
    return {
        "status": "success",
        "filepath": filepath,
        "transaction_id": bridge_res.get("transaction_id"),
        "routines": list_available_routines(ctx),
    }, 200
