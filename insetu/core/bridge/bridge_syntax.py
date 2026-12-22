"""Syntax checks for the apply stage: whole-buffer validation (Tree-sitter, with ast / node to confirm), and the
per-file end-of-file gate that blames and rolls back the block that broke a file while keeping its valid siblings."""
import ast
import base64
import difflib
import json
import threading
from pathlib import Path
from typing import Iterable, Optional, Tuple

from insetu.core.languages import PythonLanguageProvider
from .bridge_fuzzy import apply_block_in_memory, apply_textedit_in_memory, rebase_overlapping_block_in_memory
from .bridge_transaction import BridgeTransaction

try:
    from tree_sitter import Language as _TSLanguage, Parser as _TSParser
except ImportError:
    _TSLanguage = None
    _TSParser = None

try:
    import tree_sitter_python as _ts_python
except ImportError:
    _ts_python = None
try:
    import tree_sitter_javascript as _ts_javascript
except ImportError:
    _ts_javascript = None

_TS_PARSER_LOCAL = threading.local()


def _get_cached_ts_parser(ext: str):
    """Returns a thread-local cached Tree-sitter Parser for .py or .js/.ts files."""
    if not _TSLanguage or not _TSParser:
        return None
    cache = getattr(_TS_PARSER_LOCAL, "parsers", None)
    if cache is None:
        cache = {}
        _TS_PARSER_LOCAL.parsers = cache
    lang_key = "py" if ext == ".py" else ("js" if ext in (".js", ".mjs", ".cjs", ".ts", ".tsx") else "")
    if not lang_key:
        return None
    if lang_key not in cache:
        lang_mod = _ts_python if lang_key == "py" else _ts_javascript
        if not lang_mod:
            return None
        cache[lang_key] = _TSParser(_TSLanguage(lang_mod.language()))
    return cache[lang_key]


def _check_python_module_forward_refs(tree: ast.Module) -> Optional[str]:
    """Delegates module-level import-time forward reference checking to PythonLanguageProvider."""
    return PythonLanguageProvider.check_module_forward_refs(tree)


def validate_buffer_syntax(ctx, resolved_path: str, new_content: str) -> Tuple[bool, str]:
    """
    Validates full-buffer syntax for .json, .py, and .js/.ts/.mjs files using
    Tree-sitter (with ast.parse / node --input-type=module -c verification).
    Returns (has_syntax_error, error_message).
    """
    ext = Path(resolved_path).suffix.lower()
    try:
        if ext == '.json':
            json.loads(new_content)
            return False, ""
        if not _TSLanguage or not _TSParser:
            raise ImportError("Tree-sitter core bindings unavailable.")

        parser = _get_cached_ts_parser(ext)
        if parser is not None:
            tree = parser.parse(bytes(new_content, "utf8"))
            if tree.root_node.has_error:
                if ext == '.py':
                    try:
                        ast.parse(new_content)
                    except SyntaxError as py_err:
                        return True, f"Line {py_err.lineno}: {py_err.msg}"
                elif ext in ('.js', '.ts', '.mjs'):
                    try:
                        res = ctx.exec.run(['node', '--input-type=module', '-c'], input=new_content, encoding='utf-8', timeout=5.0)
                        if res.returncode != 0:
                            return True, res.stderr.strip()
                    except Exception:
                        return True, "Tree-sitter detected a syntax error, and node fallback verification failed."
                else:
                    return True, "Tree-sitter detected a syntax error in the modified AST."
            if ext == '.py':
                py_tree = ast.parse(new_content)
                fwd_err = _check_python_module_forward_refs(py_tree)
                if fwd_err:
                    return True, fwd_err
            return False, ""
        raise ImportError("Language not mapped for Tree-sitter.")
    except ImportError:
        if ext == '.py':
            try:
                py_tree = ast.parse(new_content)
                fwd_err = _check_python_module_forward_refs(py_tree)
                if fwd_err:
                    return True, fwd_err
            except SyntaxError as e:
                return True, f"Line {e.lineno}: {e.msg}"
        elif ext in ('.js', '.ts', '.mjs'):
            try:
                res = ctx.exec.run(['node', '--input-type=module', '-c'], input=new_content, encoding='utf-8', timeout=5.0)
                if res.returncode != 0:
                    return True, res.stderr.strip()
            except Exception:
                pass
        return False, ""
    except SyntaxError as e:
        return True, f"Line {e.lineno}: {e.msg}"
    except ValueError as e:
        return True, str(e)
    except Exception as e:
        return True, str(e)


def isolate_syntax_errors(tx: BridgeTransaction, target_uris: Iterable[str]) -> None:
    """
    O(1) Per-File End-of-File AST Syntax Gate + Fault-Isolating Rollback:
    Validates the final buffer of each modified file once; if a syntax error is detected,
    walks that file's transition log to blame and isolate the offending chunk(s) while
    preserving valid sibling chunks.
    """
    for res_fp in sorted(target_uris):
        tl = tx.tree.timelines.get(res_fp)
        if tl is None or not tl.transitions or tl.is_deleted:
            continue
        applied_records = tl.transitions
        if all(tx.gate_approved(rec["cell_id"], "SYNTAX_ERROR", rec["target_file"], res_fp) for rec in applied_records):
            continue

        final_buf = tl.current or ""
        has_syn_err, syn_err_str = validate_buffer_syntax(tx.ctx, res_fp, final_buf)
        if not has_syn_err:
            continue

        clean_running_buf = applied_records[0]["pre_buffer"]
        isolated_culprit = False
        for idx_rec, rec in enumerate(applied_records):
            if tx.gate_approved(rec["cell_id"], "SYNTAX_ERROR", rec["target_file"], res_fp):
                clean_running_buf = rec["post_buffer"]
                continue
            if idx_rec == 0 or tx.cross_file:
                cand_buf = rec["post_buffer"]
            else:
                b_cand = rec["block"]
                fn_cand = apply_textedit_in_memory if b_cand.get("type") == "textedit" else apply_block_in_memory
                ok_c, cand_buf, _ = fn_cand(clean_running_buf, b_cand, silent=True)
                if not ok_c and tl.baseline:
                    ok_c, cand_buf, _ = rebase_overlapping_block_in_memory(
                        tl.baseline, clean_running_buf, b_cand, silent=True
                    )
                if not ok_c:
                    cand_buf = rec["post_buffer"]

            chunk_err, chunk_err_str = validate_buffer_syntax(tx.ctx, res_fp, cand_buf)
            if chunk_err and idx_rec < len(applied_records) - 1:
                if tx.cross_file:
                    lookahead_buf = applied_records[-1]["post_buffer"]
                else:
                    lookahead_buf = cand_buf
                    for rem_rec in applied_records[idx_rec + 1:]:
                        rem_b = rem_rec["block"]
                        rem_fn = apply_textedit_in_memory if rem_b.get("type") == "textedit" else apply_block_in_memory
                        ok_rem, next_buf, _ = rem_fn(lookahead_buf, rem_b, silent=True)
                        if ok_rem:
                            lookahead_buf = next_buf
                healed_later_err, _ = validate_buffer_syntax(tx.ctx, res_fp, lookahead_buf)
                if not healed_later_err:
                    chunk_err = False

            if chunk_err:
                isolated_culprit = True
                pt = rec["patch_tel"]
                if pt["status"] == "resolved":
                    tx.telemetry["summary"]["resolved"] = max(0, tx.telemetry["summary"]["resolved"] - 1)
                pt["status"] = "syntax_error"
                pt["error_message"] = chunk_err_str or syn_err_str
                diff = list(difflib.unified_diff(clean_running_buf.splitlines(), cand_buf.splitlines(), lineterm=""))
                err_b64 = base64.b64encode(("\n".join(diff)).encode("utf-8")).decode("utf-8")
                pt["syntax_error"] = err_b64
                pt["gate"] = {
                    "code": "SYNTAX_ERROR",
                    "target_uri": res_fp,
                    "reason": chunk_err_str or syn_err_str,
                }
                for act_name in ("approve_gate", "ignore_syntax_error", "deselect_patch"):
                    if act_name not in pt["available_actions"]:
                        pt["available_actions"].append(act_name)
                tx.telemetry["can_commit"] = False
                tx.telemetry["summary"]["action_required"] += 1
                tx.deferred_failures.append({
                    "filepath": res_fp,
                    "raw_target_file": rec["raw_target_file"],
                    "block": rec["block"],
                    "block_index": rec.get("block_index", idx_rec),
                    "pre_buffer": clean_running_buf,
                    "post_buffer": cand_buf,
                    "patch_tel": pt,
                })
                tx.ctx.emit_background(
                    "bridge_error",
                    filepath=res_fp,
                    error_type="syntax_error",
                    details=chunk_err_str or syn_err_str,
                    file_content=cand_buf,
                    patch_payload=json.dumps(rec["block"]),
                )
            else:
                clean_running_buf = cand_buf

        if isolated_culprit:
            tl.current = clean_running_buf
            tl.transitions = [
                tr for tr in tl.transitions
                if tr["patch_tel"].get("status") == "resolved"
            ]
