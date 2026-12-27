"""
insetu.core.agent.prompt_entry
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
What a prompt asks for, read from its payload, and the session as it stands when the prompt's turn starts. Reads only:
`session_turns` decides when a prompt starts, and `engine_agent` records it and queues its turn.
"""

import re
from typing import Any, Dict, List, NamedTuple, Tuple

from insetu.core.agent import session_ledger
from insetu.core.agent.commands import parse_colon_command_tokens, parse_slash_command
from insetu.core.agent.routine_loader import list_available_routines, load_routine_definition
from insetu.core.agent.schemas.plan import normalize_plan_uris
from insetu.core.agent.session_errors import SessionActionError
from insetu.core.agent.session_json import heal_session_row_in_memory
from insetu.core.utils_core import InSetuURI


CORE_COMMANDS = ("auto", "code", "plan", "ask", "yomama", "undo")


class PromptRead(NamedTuple):
    session_id: str
    raw: str
    clean: str  # without its slash command
    mode: str
    routine_id: str
    colon: Dict[str, str]
    attached: List[str]
    read_only: List[str]
    resumes: bool  # it answers a paused turn (a web-chat handoff, a budget checkpoint)
    names_routine: bool  # its mode is only the routine's own name, as a routine typed by name has

    @property
    def words(self) -> str:
        """What the person wrote besides the command: "" for a known command sent alone. A path or an unknown /word is words."""
        known = self.names_routine or self.mode in CORE_COMMANDS
        alone = known and self.colon["target"] == self.mode and " " not in self.raw
        return "" if alone else self.clean or self.raw


def synthesize_session_title(raw_prompt: str) -> str:
    """Derives a concise, human-readable conversation title from the first user prompt."""
    cleaned = re.sub(r'^/(?:user:[a-zA-Z0-9_:-]+|[a-zA-Z0-9_:-]+)\s*', '', (raw_prompt or '').strip())
    if not cleaned or cleaned.startswith("<<<<<<<"):
        return ""
    first_line = next((ln.strip() for ln in cleaned.splitlines() if ln.strip()), "")
    first_line = re.sub(r'vfs://[A-Za-z0-9_./-]+/([A-Za-z0-9_.-]+)', r'\1', first_line)
    if len(first_line) > 54:
        first_line = first_line[:51].rstrip() + "..."
    return first_line


def read_prompt(ctx, data: Dict[str, Any]) -> PromptRead:
    """What a prompt asks for, read from its payload; SessionActionError (400) when it can't be sent."""
    session_id = str(data.get("session_id") or "")
    raw_prompt = str(data.get("prompt") or "").strip()
    try:
        attached_files = normalize_plan_uris(data.get("attached_files"))
        read_only_files = normalize_plan_uris(data.get("read_only_files"))
    except (ValueError, TypeError) as exc:
        raise SessionActionError(str(exc), status_code=400) from exc
    is_checkpoint_resume = bool(data.get("resume_checkpoint"))
    routine_id = str(data.get("routine_id") or "workspace_turn").strip()
    if not raw_prompt and routine_id and routine_id != "workspace_turn":
        raw_prompt = f"/{routine_id}"
    if not raw_prompt and is_checkpoint_resume:
        raw_prompt = "Resume from budget checkpoint"
    if not session_id or not raw_prompt:
        raise SessionActionError("session_id and prompt are required", status_code=400)
    parsed_colon = parse_colon_command_tokens(raw_prompt)
    if parsed_colon["target"] and parsed_colon["target"] not in CORE_COMMANDS:
        cand_target = parsed_colon["target"]
        for r_summary in list_available_routines(ctx):
            r_slash = str(r_summary.get("slash_command") or "").lstrip("/").lower()
            if cand_target in (r_summary.get("id", "").lower(), r_slash):
                routine_id = r_summary["id"]
                break
    try:
        routine_def = load_routine_definition(ctx, routine_id)
    except Exception:
        routine_def = None
    resolved_mode, clean_prompt = parse_slash_command(raw_prompt, data.get("mode"), routine=routine_def)
    resumes = is_checkpoint_resume or (isinstance(data.get("handoff_responses"), dict) and len(data["handoff_responses"]) > 0)
    own_names = (routine_id.lower(), str((routine_def or {}).get("slash_command") or "").lstrip("/").lower())
    names_routine = resolved_mode in own_names and resolved_mode not in CORE_COMMANDS
    return PromptRead(session_id, raw_prompt, clean_prompt, resolved_mode, routine_id, parsed_colon, attached_files, read_only_files, resumes, names_routine)


def command_of(read: PromptRead, data: Dict[str, Any]) -> Dict[str, str]:
    """The command a prompt runs under: waiting prompts with the same one go in together. A routine typed by name has its
    name as its mode, and one that was picked has "user": both count as "user"."""
    return {
        "mode": "user" if read.names_routine else read.mode, "routine_id": read.routine_id,
        "scope": str(read.colon["scope"] or data.get("scope") or ""), "stage": str(read.colon["stage"] or data.get("stage") or ""),
        **{key: str(data.get(key) or "") for key in ("pill", "epistemic_mode", "scope_mode")},
    }


def entry_snapshot(ctx, read: PromptRead, data: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    """The envelope snapshot of a new turn's entry state, and the session's title when it still needs one ("" if not)."""
    pre_s_row = session_ledger.get_session_row(ctx, read.session_id)
    pre_ws, pre_plan, pre_hashes, pre_handoff_test_ts, pre_handoff_test_rid = [], None, {}, 0.0, ""
    pre_plan_path = str((pre_s_row.get("active_plan_path") if pre_s_row else "") or "").strip()
    if pre_s_row:
        healed_pre = heal_session_row_in_memory(
            pre_s_row,
            lambda: session_ledger.list_live_session_messages(ctx, read.session_id, role="assistant"),
        )
        pre_ws = [w for w in healed_pre["working_set"] if isinstance(w, dict) and w.get("filepath")]
        p_loaded = healed_pre["active_plan"]
        pre_plan = p_loaded if (isinstance(p_loaded, dict) and p_loaded.get("tasks")) else None
        wc_loaded = healed_pre["web_chat_state"]
        pre_hashes = wc_loaded.get("sent_hashes") or {}
        pre_handoff_test_ts = float(wc_loaded.get("last_handoff_test_ts") or 0.0)
        pre_handoff_test_rid = str(wc_loaded.get("last_handoff_test_run_id") or "")
    prev_by_fp = {w["filepath"]: w for w in pre_ws if isinstance(w, dict) and w.get("filepath")}
    reconciled_pre_ws: List[Dict[str, Any]] = []
    seen_pre_fp = set()
    for tier_name, default_upin, uri_list in (("pinned", True, read.attached), ("reference", False, read.read_only)):
        for raw_u in uri_list:
            try:
                norm_u = str(InSetuURI(raw_u))
                if norm_u not in seen_pre_fp:
                    prev_e = prev_by_fp.get(norm_u) or {}
                    reconciled_pre_ws.append({
                        "filepath": norm_u,
                        "tier": tier_name,
                        "idle_turns": int(prev_e.get("idle_turns") or 0),
                        "user_pinned": bool(prev_e.get("user_pinned", default_upin)),
                        "run_pin": bool(prev_e.get("run_pin", False)),
                    })
                    seen_pre_fp.add(norm_u)
            except Exception:
                pass
    for prev_e in pre_ws:
        fp_rp = prev_e.get("filepath")
        if prev_e.get("run_pin") and fp_rp and fp_rp not in seen_pre_fp:
            reconciled_pre_ws.append({
                "filepath": fp_rp,
                "tier": prev_e.get("tier") or "pinned",
                "idle_turns": int(prev_e.get("idle_turns") or 0),
                "user_pinned": bool(prev_e.get("user_pinned", False)),
                "run_pin": True,
            })
            seen_pre_fp.add(fp_rp)
    pre_ws = reconciled_pre_ws
    scope_str = str(read.colon["scope"] or data.get("scope") or "").strip()
    cmd_pill = (
        f"/{read.routine_id}{':' + scope_str if scope_str else ''}"
        if (read.mode == "user" and read.routine_id and read.routine_id != "workspace_turn")
        else f"/{read.mode or 'auto'}"
    )
    snapshot = {
        "mode": read.mode or "auto",
        "routine_id": read.routine_id or "workspace_turn",
        "scope": scope_str,
        "command_pill": cmd_pill,
        "prompt_clean": read.clean,
        "working_set": pre_ws,
        "active_plan": pre_plan,
        "active_plan_path": pre_plan_path,
        "sent_hashes": pre_hashes,
        "last_handoff_test_ts": pre_handoff_test_ts,
        "last_handoff_test_run_id": pre_handoff_test_rid,
    }
    title = ""
    if pre_s_row and str(pre_s_row.get("title") or "").startswith("New Conversation"):
        title = synthesize_session_title(ctx.scrub_secrets(read.clean or read.raw))
    return snapshot, title


def turn_inputs(read: PromptRead, data: Dict[str, Any]) -> Dict[str, Any]:
    """The routine inputs a prompt's payload sets."""
    inputs: Dict[str, Any] = {}
    if read.colon["scope"]:
        inputs["scope"] = read.colon["scope"]
        inputs["target"] = read.colon["scope"]
    if read.colon["stage"]:
        inputs["stage"] = read.colon["stage"]
    if data.get("scope"):
        inputs["scope"] = str(data["scope"])
    if data.get("stage"):
        inputs["stage"] = str(data["stage"])
    if isinstance(data.get("pinned_repos"), list) and data["pinned_repos"]:
        inputs["pinned_repos"] = [str(r) for r in data["pinned_repos"] if r]
    if data.get("profile_id"):
        inputs["profile_id"] = str(data["profile_id"]).strip()
    if data.get("transport"):
        inputs["transport"] = data["transport"]
    if data.get("web_chat_window_mode"):
        inputs["web_chat_window_mode"] = str(data["web_chat_window_mode"]).strip()
    for step_k in ("pill", "epistemic_mode", "scope_mode"):
        if data.get(step_k):
            inputs[step_k] = str(data[step_k]).strip()
    if isinstance(data.get("handoff_responses"), dict) and data["handoff_responses"]:
        inputs["is_handoff_resume"] = True
    if isinstance(data.get("handoff_responses"), dict):
        inputs["handoff_responses"] = data["handoff_responses"]
    if data.get("resume_checkpoint"):
        # Resume from the server's own checkpoint (chat_sessions.checkpoint_json); the browser never sends chain state.
        inputs["resume_checkpoint"] = True
    return inputs
