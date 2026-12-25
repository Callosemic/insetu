"""JavaScript and TypeScript language provider for ES/CommonJS imports, exports, JSDoc, and interface slicing."""

import re
from typing import Any, Dict, List, Optional, Set, Tuple

import threading

from .base import (
    BaseLanguageProvider,
    compute_normalized_text_body_hash,
    find_brace_balanced_end,
    first_sentence,
    normalize_symbol_query,
)

try:
    from tree_sitter import Language as _TSLanguage, Parser as _TSParser
    import tree_sitter_javascript as _ts_javascript
except ImportError:
    _TSLanguage = None
    _TSParser = None
    _ts_javascript = None

_JS_TS_LOCAL = threading.local()


def _get_js_ts_parser():
    if not _TSLanguage or not _TSParser or not _ts_javascript:
        return None
    parser = getattr(_JS_TS_LOCAL, "parser", None)
    if parser is None:
        parser = _TSParser(_TSLanguage(_ts_javascript.language()))
        _JS_TS_LOCAL.parser = parser
    return parser


_JS_PATH_COMMENT_RE = re.compile(r'^//\s*[\w./@-]+\.(?:js|mjs|ts|tsx)\s*$')

_IMPORT_RE = re.compile(
    r'(?:import\s+(?:(?P<default>[A-Za-z0-9_$]+)\s*,?\s*)?(?:\{\s*(?P<named>[^}]+)\s*\}|\*\s+as\s+(?P<namespace>[A-Za-z0-9_$]+))?\s+from\s+[\'"](?P<module>[^\'"]+)[\'"]'
    r'|const\s+\{\s*(?P<req_named>[^}]+)\s*\}\s*=\s*require\([\'"](?P<req_module>[^\'"]+)[\'"]\))',
    re.MULTILINE,
)

_EXPORT_RE = re.compile(
    r'^export\s+(?:default\s+)?(?:async\s+)?(?:(?P<kind>function|class|const|let|var)\s+(?P<name>[A-Za-z0-9_$]+)|(?P<decl>\{[^}]+\}))',
    re.MULTILINE,
)

_DEFINITION_RE = re.compile(
    r'^(?P<indent>[ \t]*)'
    r'(?:export\s+(?:default\s+)?)?'
    r'(?:(?P<async>async)\s+)?'
    r'(?:(?P<kind>class|function)\s+(?P<name>[A-Za-z_$][A-Za-z0-9_$]*)\s*(?P<params>\([^\n]*\))?'
    r'|(?:const|let|var)\s+(?P<cname>[A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*(?:async\s*)?(?:(?P<cparams>\([^=;]*\)|[A-Za-z0-9_$]+)\s*=>|(?P<ccall>[A-Za-z0-9_$.]+\s*\()))',
    re.MULTILINE,
)

_CALL_SITE_RE = re.compile(r'\b(?P<ident>[A-Za-z0-9_$]+)\s*\(', re.MULTILINE)


def extract_preceding_jsdoc(lines: List[str], target_line_idx: int) -> Tuple[str, int]:
    """Returns (first_sentence_jsdoc, earliest_start_line_1based) preceding target_line_idx (0-based)."""
    idx = target_line_idx - 1
    while idx >= 0 and not lines[idx].strip():
        idx -= 1
    if idx < 0:
        return "", target_line_idx + 1
    if lines[idx].strip().endswith("*/"):
        end_comment = idx
        while idx >= 0 and "/*" not in lines[idx]:
            idx -= 1
        if idx >= 0:
            block = "\n".join(lines[idx:end_comment + 1])
            block = re.sub(r'^/\*+|\*+/$', '', block.strip())
            return first_sentence(block), idx + 1
    elif lines[idx].strip().startswith("//"):
        comment_lines = []
        while idx >= 0 and lines[idx].strip().startswith("//"):
            comment_lines.insert(0, lines[idx].strip().lstrip("/").strip())
            idx -= 1
        return first_sentence("\n".join(comment_lines)), idx + 2
    return "", target_line_idx + 1


class JavaScriptLanguageProvider(BaseLanguageProvider):
    """Resilient JS/TS language provider with regex-based AST extraction and brace balancing."""

    def describe_file(self, filepath: str, content: str) -> str:
        lines = (content or "").splitlines()
        idx = 0
        if lines and lines[0].startswith("#!"):
            idx = 1
        while idx < len(lines) and (not lines[idx].strip() or _JS_PATH_COMMENT_RE.match(lines[idx].strip())):
            idx += 1
        if idx >= len(lines):
            return ""

        block_text = ""
        end_idx = idx
        first = lines[idx].strip()
        if first.startswith("/**"):
            while end_idx < len(lines) and "*/" not in lines[end_idx]:
                end_idx += 1
            if end_idx >= len(lines):
                return ""
            block = "\n".join(lines[idx:end_idx + 1]).strip()
            block_text = re.sub(r'^/\*+|\*+/$', '', block).strip()
        elif first.startswith("//"):
            comment_lines = []
            while end_idx < len(lines) and lines[end_idx].strip().startswith("//"):
                stripped = lines[end_idx].strip()
                if not _JS_PATH_COMMENT_RE.match(stripped):
                    comment_lines.append(stripped.lstrip("/").strip())
                end_idx += 1
            end_idx -= 1
            block_text = "\n".join(comment_lines)
        else:
            return ""

        next_idx = end_idx + 1
        if next_idx < len(lines):
            next_line = lines[next_idx].strip()
            if next_line and not next_line.startswith(("import ", "import{", "'use strict'", '"use strict"')):
                return ""
        return first_sentence(block_text)

    def imports(self, filepath: str, content: str) -> List[Dict[str, Any]]:
        results = []
        for m in _IMPORT_RE.finditer(content or ""):
            mod = m.group("module") or m.group("req_module") or ""
            named = m.group("named") or m.group("req_named")
            default = m.group("default")
            ns = m.group("namespace")
            names = []
            if default:
                names.append(default)
            if ns:
                names.append(ns)
            if named:
                names.extend([n.strip().split()[0] for n in named.split(",") if n.strip()])
            line_no = content.count("\n", 0, m.start()) + 1
            results.append({
                "module": mod,
                "names": names,
                "is_from": True,
                "line": line_no,
            })
        return results

    def exports(self, filepath: str, content: str) -> List[Dict[str, Any]]:
        results = []
        for m in _EXPORT_RE.finditer(content or ""):
            name = m.group("name")
            kind = m.group("kind") or "export"
            line_no = content.count("\n", 0, m.start()) + 1
            if name:
                results.append({"name": name, "kind": kind, "line": line_no})
            elif m.group("decl"):
                clean_decl = re.sub(r'//[^\n]*|/\*[\s\S]*?\*/', '', m.group("decl")).strip("{} \t\r\n")
                for sym in clean_decl.split(","):
                    tokens = sym.strip().split()
                    if not tokens:
                        continue
                    clean = tokens[-1] if (len(tokens) >= 3 and tokens[1] == "as") else tokens[0]
                    if clean:
                        results.append({"name": clean, "kind": "export", "line": line_no})
        return results

    def _definitions_via_treesitter(self, content: str, include_private: bool = False) -> Optional[List[Dict[str, Any]]]:
        parser = _get_js_ts_parser()
        if parser is None:
            return None
        source_bytes = (content or "").encode("utf-8")
        tree = parser.parse(source_bytes)
        lines = (content or "").splitlines()
        symbols: List[Dict[str, Any]] = []
        seen_names: Set[str] = set()

        def _node_text(n) -> str:
            return source_bytes[n.start_byte:n.end_byte].decode("utf-8", errors="replace")

        for top_node in tree.root_node.children:
            stmt_node = top_node
            inner = top_node
            if top_node.type == "export_statement":
                decl = top_node.child_by_field_name("declaration")
                if decl is not None:
                    inner = decl
                else:
                    continue

            name = ""
            kind = "function"
            sig = ""

            if inner.type in ("function_declaration", "generator_function_declaration"):
                name_node = inner.child_by_field_name("name")
                name = _node_text(name_node).strip() if name_node else ""
                params_node = inner.child_by_field_name("parameters")
                raw_params = _node_text(params_node).strip() if params_node else "()"
                clean_params = re.sub(r'\s+', ' ', raw_params)
                if len(clean_params) > 36:
                    clean_params = clean_params[:33].rstrip() + "...)"
                sig = f"function {name}{clean_params}"
            elif inner.type == "class_declaration":
                name_node = inner.child_by_field_name("name")
                name = _node_text(name_node).strip() if name_node else ""
                kind = "class"
                sig = f"class {name}"
            elif inner.type in ("lexical_declaration", "variable_declaration"):
                declarators = [c for c in inner.children if c.type == "variable_declarator"]
                if len(declarators) != 1:
                    continue
                decl_node = declarators[0]
                name_node = decl_node.child_by_field_name("name")
                val_node = decl_node.child_by_field_name("value")
                if not name_node or name_node.type != "identifier" or not val_node:
                    continue
                name = _node_text(name_node).strip()
                if val_node.type == "arrow_function":
                    params_node = val_node.child_by_field_name("parameters") or val_node.child_by_field_name("parameter")
                    raw_params = _node_text(params_node).strip() if params_node else "()"
                    if not raw_params.startswith("("):
                        raw_params = f"({raw_params})"
                    clean_params = re.sub(r'\s+', ' ', raw_params)
                    if len(clean_params) > 36:
                        clean_params = clean_params[:33].rstrip() + "...)"
                    sig = f"function {name}{clean_params}"
                elif include_private:
                    kind = "variable"
                    sig = f"const {name}"
                else:
                    continue
            else:
                continue

            if not name or name in seen_names:
                continue
            if not include_private and name.startswith("_"):
                continue
            seen_names.add(name)

            line_idx = stmt_node.start_point[0]
            end_line = stmt_node.end_point[0] + 1
            doc, start_line = extract_preceding_jsdoc(lines, line_idx)
            full_slice = "\n".join(lines[max(0, line_idx):min(len(lines), end_line)])
            snippet = "\n".join(lines[max(0, start_line - 1):min(len(lines), start_line - 1 + 30)])
            symbols.append({
                "name": name,
                "kind": kind,
                "signature": sig,
                "docstring": doc,
                "start_line": start_line,
                "name_line": line_idx + 1,
                "end_line": end_line,
                "snippet": snippet,
                "body_hash": compute_normalized_text_body_hash(full_slice),
                "top_level": not name.startswith("_") and kind in ("class", "function"),
            })
        return symbols

    def definitions(self, filepath: str, content: str, include_private: bool = False) -> List[Dict[str, Any]]:
        ts_defs = self._definitions_via_treesitter(content or "", include_private=include_private)
        if ts_defs is not None:
            return ts_defs
        lines = (content or "").splitlines()
        symbols: List[Dict[str, Any]] = []
        seen_names = set()
        for m in _DEFINITION_RE.finditer(content or ""):
            indent = m.group("indent") or ""
            if len(indent) > 0:
                continue
            name = m.group("name") or m.group("cname") or ""
            if not name or (not include_private and name.startswith("_")) or name in seen_names:
                continue
            if m.group("ccall") and not include_private:
                continue
            seen_names.add(name)
            line_idx = content.count("\n", 0, m.start())
            kind = m.group("kind")
            if kind == "class":
                sig, resolved_kind = f"class {name}", "class"
            elif m.group("ccall"):
                sig, resolved_kind = f"const {name}", "variable"
            else:
                raw_params = (m.group("params") or m.group("cparams") or "()").strip()
                if not raw_params.startswith("("):
                    raw_params = f"({raw_params})"
                clean_params = re.sub(r'\s+', ' ', raw_params)
                if len(clean_params) > 36:
                    clean_params = clean_params[:33].rstrip() + "...)"
                sig, resolved_kind = f"function {name}{clean_params}", "function"
            doc, start_line = extract_preceding_jsdoc(lines, line_idx)
            end_line = find_brace_balanced_end(lines, line_idx)
            full_slice = "\n".join(lines[max(0, line_idx):min(len(lines), end_line)])
            snippet = "\n".join(lines[max(0, start_line - 1):min(len(lines), start_line - 1 + 30)])
            symbols.append({
                "name": name,
                "kind": resolved_kind,
                "signature": sig,
                "docstring": doc,
                "start_line": start_line,
                "name_line": line_idx + 1,
                "end_line": end_line,
                "snippet": snippet,
                "body_hash": compute_normalized_text_body_hash(full_slice),
                "top_level": not name.startswith("_") and resolved_kind in ("class", "function"),
            })
        return symbols

    def _class_members_via_treesitter(self, content: str) -> Optional[Dict[str, List[Dict[str, Any]]]]:
        """Extracts class members grouped by top-level class name using tree-sitter when available (skipping classes with parse errors)."""
        parser = _get_js_ts_parser()
        if parser is None:
            return None
        source_bytes = (content or "").encode("utf-8")
        tree = parser.parse(source_bytes)
        lines = (content or "").splitlines()
        by_class: Dict[str, List[Dict[str, Any]]] = {}

        def _node_text(n) -> str:
            return source_bytes[n.start_byte:n.end_byte].decode("utf-8", errors="replace")

        for top_node in tree.root_node.children:
            inner = top_node
            if top_node.type == "export_statement":
                decl = top_node.child_by_field_name("declaration")
                if decl is not None:
                    inner = decl
                else:
                    continue
            if inner.type != "class_declaration" or inner.has_error:
                continue
            name_node = inner.child_by_field_name("name")
            body_node = inner.child_by_field_name("body")
            if not name_node or not body_node or body_node.has_error:
                continue
            cls_name = _node_text(name_node).strip()
            if not cls_name:
                continue
            cls_open_row = body_node.start_point[0]
            cls_close_row = body_node.end_point[0]
            body_min_line = cls_open_row + 2
            members: List[Dict[str, Any]] = []
            for child in body_node.children:
                if child.type not in ("method_definition", "field_definition", "public_field_definition"):
                    continue
                m_line_idx = child.start_point[0]
                m_end_row = child.end_point[0]
                if m_line_idx <= cls_open_row or m_end_row >= cls_close_row:
                    continue
                m_name_node = child.child_by_field_name("name") or child.child_by_field_name("property")
                if not m_name_node:
                    continue
                m_name = _node_text(m_name_node).strip()
                if not m_name:
                    continue
                m_end_line = m_end_row + 1
                _, m_start_line = extract_preceding_jsdoc(lines, m_line_idx)
                m_start_line = max(body_min_line, m_start_line)
                members.append({
                    "name": m_name,
                    "symbol": f"{cls_name}.{m_name}",
                    "signature": f"{cls_name}.{m_name}",
                    "start_line": m_start_line,
                    "name_line": m_line_idx + 1,
                    "end_line": m_end_line,
                    "source": "\n".join(lines[m_start_line - 1:m_end_line]),
                })
            by_class[cls_name] = members
        return by_class

    @staticmethod
    def _is_method_header_line(lines: List[str], start_idx: int, open_paren_col: int, limit_idx: int) -> bool:
        """True when `name(...)` starting at (start_idx, open_paren_col) is followed by `{` (after optional TS return type), not a call."""
        depth = 0
        in_str: Optional[str] = None
        closed_at: Optional[Tuple[int, int]] = None
        for r in range(start_idx, min(len(lines), limit_idx + 1, start_idx + 12)):
            ln = lines[r]
            c = open_paren_col if r == start_idx else 0
            while c < len(ln):
                ch = ln[c]
                if in_str is not None:
                    if ch == "\\":
                        c += 2
                        continue
                    if ch == in_str:
                        in_str = None
                    c += 1
                    continue
                if ch == "/" and c + 1 < len(ln) and ln[c + 1] == "/":
                    break
                if ch in ('"', "'", "`"):
                    in_str = ch
                elif ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        closed_at = (r, c + 1)
                        break
                c += 1
            if closed_at is not None:
                break
        if closed_at is None:
            return False
        r_end, c_end = closed_at
        tail = lines[r_end][c_end:]
        if r_end + 1 <= limit_idx and r_end + 1 < len(lines) and not tail.strip():
            tail = lines[r_end + 1]
        tail_no_comment = re.sub(r'//[^\n]*$', '', tail).strip()
        if tail_no_comment.startswith("{"):
            return True
        if tail_no_comment.startswith(":"):
            return "{" in tail_no_comment and (";" not in tail_no_comment or tail_no_comment.index("{") < tail_no_comment.index(";"))
        return False

    def _find_top_level_owner_span(self, filepath: str, content: str, owner_name: str) -> Optional[Tuple[int, int, str]]:
        """Returns (header_line_1based, end_line_1based, kind) for a top-level class or const/let/var named `owner_name`."""
        for sym in self.definitions(filepath, content, include_private=True):
            if sym["name"] == owner_name:
                return sym["start_line"], sym["end_line"], sym["kind"]
        lines = (content or "").splitlines()
        owner_re = re.compile(
            r'^(?:export\s+(?:default\s+)?)?(?:abstract\s+)?'
            r'(?:(?P<cls>class)\s+' + re.escape(owner_name) + r'\b'
            r'|(?:const|let|var)\s+' + re.escape(owner_name) + r'\b[ \t]*(?::[^=\n]+)?=)',
            re.MULTILINE,
        )
        m = owner_re.search(content or "")
        if not m:
            return None
        line_idx = content.count("\n", 0, m.start())
        end_line = find_brace_balanced_end(lines, line_idx)
        return line_idx + 1, end_line, ("class" if m.group("cls") else "variable")

    @staticmethod
    def _find_member_end_line(lines: List[str], start_idx: int, max_end_line: int) -> int:
        """Finds the 1-based end line of a JS/TS member (brace block or expression arrow ending in `,`/`;`), bounded by `max_end_line`."""
        brace_depth = paren_depth = bracket_depth = 0
        opened_brace = False
        in_str: Optional[str] = None
        in_block = False
        limit_idx = min(len(lines), max_end_line)
        for r in range(start_idx, limit_idx):
            ln = lines[r]
            i, n = 0, len(ln)
            while i < n:
                ch, nxt = ln[i], (ln[i + 1] if i + 1 < n else "")
                if in_block:
                    if ch == "*" and nxt == "/":
                        in_block = False
                        i += 2
                        continue
                    i += 1
                    continue
                if in_str is not None:
                    if ch == "\\":
                        i += 2
                        continue
                    if ch == in_str:
                        in_str = None
                    i += 1
                    continue
                if ch == "/" and nxt == "/":
                    break
                if ch == "/" and nxt == "*":
                    in_block = True
                    i += 2
                    continue
                if ch in ('"', "'", "`"):
                    in_str = ch
                    i += 1
                    continue
                if ch == "(":
                    paren_depth += 1
                elif ch == ")":
                    paren_depth = max(0, paren_depth - 1)
                elif ch == "[":
                    bracket_depth += 1
                elif ch == "]":
                    bracket_depth = max(0, bracket_depth - 1)
                elif ch == "{" and paren_depth == 0 and bracket_depth == 0:
                    brace_depth += 1
                    opened_brace = True
                elif ch == "}" and paren_depth == 0 and bracket_depth == 0 and opened_brace:
                    brace_depth -= 1
                    if brace_depth <= 0:
                        rest = re.sub(r'//[^\n]*$', '', ln[i + 1:]).lstrip()
                        if re.match(r'^(?:\{|=>|>|:|\?|\||&|=|\.|as\b)', rest):
                            opened_brace = False
                        else:
                            return r + 1
                i += 1
            if not in_block and in_str is None and paren_depth == 0 and bracket_depth == 0 and brace_depth == 0 and not opened_brace:
                stripped = re.sub(r'//[^\n]*$', '', ln).rstrip()
                if stripped.endswith((",", ";")):
                    return r + 1
        return min(max_end_line, find_brace_balanced_end(lines, start_idx))

    def _find_members_in_span_by_text(
        self, lines: List[str], owner_name: str, owner_start_line: int, owner_end_line: int, target_member: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Scans direct members strictly inside `(owner_start_line, owner_end_line)`, skipping each member's nested body."""
        if owner_end_line - owner_start_line < 2:
            return []
        member_re = re.compile(
            r'^[ \t]*(?:(?:public|private|protected|readonly|override|static|async|get|set)\s+)*\*?'
            r'(?P<mname>[A-Za-z_$][A-Za-z0-9_$]*)'
            r'(?:(?P<call>[ \t]*(?:<[^>\n]*>)?[ \t]*\()|'
            r'[ \t]*[=:][ \t]*(?:async\s+)?(?:function\b|\([^)]*\)(?:[ \t]*:[^=\n]+)?[ \t]*=>|[A-Za-z_$][A-Za-z0-9_$]*[ \t]*=>))'
        )
        skip_keywords = frozenset({"if", "for", "while", "switch", "catch", "return", "throw", "case", "new", "typeof", "await", "delete"})
        matches: List[Dict[str, Any]] = []
        body_start_idx = max(0, owner_start_line)
        body_end_idx = min(len(lines), owner_end_line - 1)
        idx = body_start_idx
        while idx < body_end_idx:
            m = member_re.match(lines[idx])
            if not m:
                idx += 1
                continue
            m_name = m.group("mname") or ""
            if not m_name or m_name in skip_keywords:
                idx += 1
                continue
            if m.group("call") is not None:
                open_col = lines[idx].find("(", m.start())
                if open_col == -1 or not self._is_method_header_line(lines, idx, open_col, body_end_idx - 1):
                    idx += 1
                    continue
            _, s_line = extract_preceding_jsdoc(lines, idx)
            s_line = max(owner_start_line + 1, s_line)
            e_line = self._find_member_end_line(lines, idx, owner_end_line - 1)
            if target_member is None or m_name == target_member:
                matches.append({
                    "name": m_name,
                    "symbol": f"{owner_name}.{m_name}",
                    "signature": f"{owner_name}.{m_name}",
                    "start_line": s_line,
                    "name_line": idx + 1,
                    "end_line": e_line,
                    "source": "\n".join(lines[s_line - 1:e_line]),
                })
            idx = max(idx + 1, e_line)
        return matches

    def _members_for_owner(
        self, lines: List[str], ts_classes: Optional[Dict[str, List[Dict[str, Any]]]], sym: Dict[str, Any], target_member: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        if sym["kind"] == "class" and ts_classes is not None and sym["name"] in ts_classes:
            mems = ts_classes[sym["name"]]
            return [m for m in mems if target_member is None or m["name"] == target_member]
        return self._find_members_in_span_by_text(lines, sym["name"], sym["start_line"], sym["end_line"], target_member=target_member)

    def extract_symbol_slices(self, filepath: str, content: str, symbol_query: str) -> List[Dict[str, Any]]:
        """Extracts all matching JS/TS definitions: strict Owner.member lookup, or bare name across top-level defs, classes, and top-level constants."""
        clean_query = normalize_symbol_query(symbol_query)
        if not clean_query:
            return []

        lines = (content or "").splitlines()
        target_owner, has_dot, target_member = clean_query.partition(".")
        ts_classes = self._class_members_via_treesitter(content or "")

        if has_dot:
            if ts_classes is not None and target_owner in ts_classes:
                return [
                    {k: v for k, v in m.items() if k not in ("name", "name_line")}
                    for m in ts_classes[target_owner]
                    if m["name"] == target_member
                ]
            owner_span = self._find_top_level_owner_span(filepath, content or "", target_owner)
            if owner_span is None:
                return []
            o_start, o_end, _ = owner_span
            return [
                {k: v for k, v in m.items() if k not in ("name", "name_line")}
                for m in self._find_members_in_span_by_text(lines, target_owner, o_start, o_end, target_member=target_member)
            ]

        defs = self.definitions(filepath, content or "", include_private=True)
        top_matches: List[Dict[str, Any]] = []
        for sym in defs:
            if sym["name"] == target_owner:
                s_line, e_line = sym["start_line"], sym["end_line"]
                top_matches.append({
                    "symbol": sym["name"],
                    "signature": sym["signature"],
                    "start_line": s_line,
                    "end_line": e_line,
                    "source": "\n".join(lines[s_line - 1:e_line]),
                })

        if not top_matches:
            decl_re = re.compile(
                r'^(?:export\s+(?:default\s+)?)?(?:abstract\s+)?(?:async\s+)?'
                r'(?:function\*?\s+|class\s+|(?:const|let|var)\s+)'
                + re.escape(target_owner)
                + r'\b',
                re.MULTILINE,
            )
            m = decl_re.search(content or "")
            if m:
                line_idx = content.count("\n", 0, m.start())
                _, s_line = extract_preceding_jsdoc(lines, line_idx)
                e_line = find_brace_balanced_end(lines, line_idx)
                top_matches.append({
                    "symbol": target_owner,
                    "signature": target_owner,
                    "start_line": s_line,
                    "end_line": e_line,
                    "source": "\n".join(lines[s_line - 1:e_line]),
                })

        class_matches: List[Dict[str, Any]] = []
        const_matches: List[Dict[str, Any]] = []
        for sym in defs:
            if sym["kind"] == "class":
                for mem in self._members_for_owner(lines, ts_classes, sym, target_member=target_owner):
                    class_matches.append({k: v for k, v in mem.items() if k not in ("name", "name_line")})
            elif sym["kind"] == "variable":
                for mem in self._members_for_owner(lines, ts_classes, sym, target_member=target_owner):
                    const_matches.append({k: v for k, v in mem.items() if k not in ("name", "name_line")})
        return top_matches + class_matches + const_matches

    def call_sites(self, filepath: str, content: str) -> Set[str]:
        calls = set()
        for m in _CALL_SITE_RE.finditer(content or ""):
            ident = m.group("ident")
            if ident and ident not in ("if", "for", "while", "switch", "catch", "function"):
                calls.add(ident)
        return calls

    def scope_boundaries(self, filepath: str, content: str) -> List[Dict[str, Any]]:
        lines = (content or "").splitlines()
        scopes: List[Dict[str, Any]] = []
        defs = self.definitions(filepath, content or "", include_private=True)
        ts_classes = self._class_members_via_treesitter(content or "")
        for sym in defs:
            scopes.append({
                "name": sym["name"],
                "kind": sym["kind"],
                "start_line": sym["start_line"],
                "name_line": sym.get("name_line", sym["start_line"]),
                "end_line": sym["end_line"],
                "body_start_line": sym["start_line"],
                "body_end_line": sym["end_line"],
            })
            if sym["kind"] == "class":
                for mem in self._members_for_owner(lines, ts_classes, sym):
                    scopes.append({
                        "name": mem["symbol"],
                        "kind": "method",
                        "start_line": mem["start_line"],
                        "name_line": mem.get("name_line", mem["start_line"]),
                        "end_line": mem["end_line"],
                        "body_start_line": mem["start_line"],
                        "body_end_line": mem["end_line"],
                    })
        return scopes

    def slice_interface(self, filepath: str, content: str, requested_symbols: Optional[List[str]] = None) -> str:
        lines = (content or "").splitlines()
        cuts: List[Tuple[int, int, str]] = []
        clean_requested = set(requested_symbols or [])

        for m in _DEFINITION_RE.finditer(content or ""):
            name = m.group("name") or m.group("cname")
            kind = m.group("kind")
            if not name or name in clean_requested:
                continue
            if kind == "class":
                continue
            open_bracket_idx = content.find("{", m.start())
            if open_bracket_idx == -1:
                continue
            start_line_idx = content.count("\n", 0, open_bracket_idx)
            end_line = find_brace_balanced_end(lines, start_line_idx)
            if end_line > start_line_idx + 1:
                cuts.append((start_line_idx + 1, end_line - 1, "    /* ... body omitted ... */"))

        cuts.sort(key=lambda c: c[0], reverse=True)
        res_lines = list(lines)
        for s_idx, e_idx, rep in cuts:
            if s_idx < e_idx:
                res_lines[s_idx:e_idx] = [rep]
        return "\n".join(res_lines)
