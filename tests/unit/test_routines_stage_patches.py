"""A built-in routine never writes a model's patch: it stages the patch, and the person presses Apply."""

import json
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from insetu.core.agent.engine_agent import _execute_agent_turn, agent_bp
from insetu.core.agent.routine_check import _iter_all_routine_nodes
from insetu.core.agent.routine_grammar import parse_routine_content
from insetu.core.bridge import bridge_commit, engine_bridge
from insetu.core.bridge.engine_bridge import bridge_bp
from insetu.core.cartographer.cartographer import cartographer_bp
from insetu.core.sdk import sync_vfs_barrier
from insetu.core.testing.engine_testing import testing_bp  # noqa: F401  (registers testing.request)
from insetu.core.topology.engine_topology import force_topology_scan

from .bridge_harness import directive, file_patch

FILE, OTHER = "vfs://alpha/mod.py", "vfs://alpha/other.py"
WORDS = "Here is what I changed."


def _reply(search: str) -> str:
    return f"{WORDS}\n\n<<<<<<< FILE: {FILE}\n<<<<<<< SEARCH\n{search}\n=======\nA = 2\n>>>>>>> REPLACE\n"


FITS, MISSES = _reply("A = 1"), _reply("A = 7\nB = 9")


def _built_in(path: Path):
    return parse_routine_content(path.read_text(encoding="utf-8"), fallback_id=path.stem, is_markdown=path.suffix == ".md")


def _calls(node) -> str:
    return str(node.get("action") or node.get("capability") or "").strip()  # read as the orchestrator reads them


BUILT_IN = sorted(p for p in (Path(__file__).resolve().parents[2] / "insetu").rglob("routines/*") if p.suffix in (".md", ".yaml", ".yml"))
# Every built-in routine that patches, a new one too, except /yomama, whose patch is the text the person sent.
ROUTINES = [p.stem for p in BUILT_IN if p.stem != "yomama" and any(_calls(n) == "bridge.sync" for n in _iter_all_routine_nodes(_built_in(p)["nodes"]))]
SENT_ON_BY_AUTO = ["EDIT_CODE", "BUGFIX", "REFACTOR", "IMPLEMENT_PLAN", "EDIT_PLAN"]


@pytest.fixture
def turn(agent_workspace, seed_api_llm_profile):
    """Runs one real turn of a routine on a file holding `A = 1`, with the model's replies given."""
    target = agent_workspace["repo"] / "mod.py"
    target.write_text("A = 1\n", encoding="utf-8")
    target.with_name("other.py").write_text("OLD = 1\n", encoding="utf-8")
    force_topology_scan("default")
    seed_api_llm_profile("default", driver="anthropic")
    ctx = agent_bp.get_context("default")
    ctx.db.insert_or_replace("chat_sessions", {"session_id": "s1", "title": "t", "updated_at": time.time()})
    ctx.db.commit()

    asked = []

    def run(routine: str, reply: str = FITS, intent: str = "", healed: str = FITS, sent: str = "do it"):
        first = {"debt_ratchet": {"verdict": "REFACTOR"}, "workspace_turn": {"intent": intent, "epistemic_mode": "edit", "scope_mode": "turn"}}.get(routine)
        asked.clear()

        def model(*args, **kwargs):
            asked.append(1)
            if first and len(asked) == 1:
                return json.dumps(first), None
            repairs = kwargs.get("output_schema") == "yomama_patch" and "A = 7" in f"{args}{kwargs}"
            return (healed if repairs else reply), None

        with patch("insetu.core.llm.engine_llm._run_single_inference", side_effect=model):
            told = _execute_agent_turn(
                ctx, session_id="s1", user_prompt=sent, mode={"code": "code", "yomama": "yomama", "workspace_turn": "auto"}.get(routine, "user"),
                routine_id=routine, attached_files=[FILE], extra_inputs={"stage": "apply", "repo": "alpha"})["artifact"]
        sync_vfs_barrier("default")
        return told, target
    run.asked = asked  # one entry per call to a model
    return run


def _staged_only(told, target):
    assert target.read_text(encoding="utf-8") == "A = 1\n", "the routine wrote the model's patch"
    assert (told["transaction_ids"], told["committed_files"]) == ([], [])
    assert "Staged 1 patch(es)" in told["response"] and "Applied" not in told["response"]


def _press_apply(told):
    """A live sync of the staged patch, as Apply sends it."""
    answer = bridge_bp.get_context("default").call("bridge.sync", text=told["unapplied_patches"], active_files=[FILE, OTHER], dry_run=False, auto_heal=False, wait=True)
    sync_vfs_barrier("default")
    return answer


def _apply(told, target):
    answer = _press_apply(told)
    assert answer["can_commit"] and answer["transaction_id"]
    assert target.read_text(encoding="utf-8") == "A = 2\n"


@pytest.mark.parametrize("routine", ROUTINES)
def test_a_routine_stages_the_models_patch_and_apply_writes_it(turn, routine):
    """The file stays as it was, the patch is staged beside the reply's words, and Apply writes it."""
    told, target = turn(routine)
    _staged_only(told, target)
    assert WORDS in told["response"]
    _apply(told, target)


@pytest.mark.parametrize("intent", SENT_ON_BY_AUTO)
def test_auto_stages_the_patch_of_the_routine_it_hands_the_turn_to(turn, intent):
    """/auto writes nothing either, whichever routine its classifier picks."""
    _staged_only(*turn("workspace_turn", intent=intent))


@pytest.mark.parametrize("routine", ROUTINES)
def test_a_repaired_patch_is_the_one_staged(turn, routine):
    """A patch that missed is repaired in the dry run. The person gets the repaired one, not the one that missed."""
    told, target = turn(routine, reply=MISSES)
    _staged_only(told, target)
    assert "A = 7" not in told["unapplied_patches"]
    _apply(told, target)


def test_upkeep_marks_no_description_verified_and_asks_for_no_test_run(turn):
    """Nothing is written yet, so a stale description stays stale, and there is nothing new to test."""
    ledger = cartographer_bp.get_context("default").db
    ledger.execute("INSERT OR REPLACE INTO symbol_ledger (symbol_key, repo, filepath, symbol_name, signature, comment, body_hash, verified_hash, status, updated_at) "
                   "VALUES ('k1', 'alpha', 'mod.py', 'f', 'def f()', 'Old words.', 'new', 'old', 'stale', 0)")
    ledger.commit()
    real_call, called = type(agent_bp.get_context("default")).call, []
    with patch.object(type(agent_bp.get_context("default")), "call", lambda self, name, **kw: (called.append(name), real_call(self, name, **kw))[1]):
        turn("upkeep")
    assert "bridge.sync" in called and "testing.request" not in called
    assert ledger.execute("SELECT status FROM symbol_ledger WHERE symbol_key = 'k1'").fetchone()[0] == "stale"


# /yomama: the person sent the patch, so it is applied, but it stops before a file is deleted or replaced.
EDIT = file_patch(FILE, "A = 1", "A = 2")
DELETE, NEW_ON_TAKEN = directive("DELETE_FILE", FILE=OTHER), file_patch(OTHER, "", "NEW = 1")
SENT_WITH = pytest.mark.parametrize("routine", ["yomama", "workspace_turn"])  # /yomama itself, and /auto handing it a patch


@SENT_WITH
def test_a_sent_patch_that_only_edits_or_adds_is_applied(turn, routine):
    """Sending counts as Apply: an edit, a new file, a move to a free name, and a file the patch itself makes and deletes."""
    fresh = "vfs://alpha/fresh.py"
    told, target = turn(routine, sent="\n\n".join([
        EDIT, directive("MOVE_FILE", FROM=OTHER, TO="vfs://alpha/moved.py"), file_patch(fresh, "", "N = 1"), directive("DELETE_FILE", FILE=fresh)]))
    assert told["transaction_ids"] and not told["unapplied_patches"]
    assert target.read_text(encoding="utf-8") == "A = 2\n" and target.with_name("moved.py").exists()


@SENT_WITH
@pytest.mark.parametrize("edit", [EDIT, file_patch(FILE, "A = 7\nB = 9", "A = 2")], ids=["fits", "misses"])
def test_a_sent_patch_that_deletes_a_file_waits_for_apply(turn, routine, edit):
    """Nothing of it is written, and it is staged as sent, no block repaired; the answer names the file."""
    told, target = turn(routine, sent=f"{edit}\n\n{DELETE}")
    other = target.with_name("other.py")
    assert (target.read_text(encoding="utf-8"), other.exists(), told["transaction_ids"]) == ("A = 1\n", True, [])
    assert "staged for you to check and Apply" in told["response"] and OTHER in told["response"]
    assert "Staged 2 patch(es)" in told["response"] and "Failed" not in told["response"] and "as repaired" not in told["response"]
    assert (edit in told["unapplied_patches"], DELETE in told["unapplied_patches"], turn.asked) == (True, True, [])
    if edit == EDIT:
        _apply(told, target)
        assert not other.exists()


def test_the_answer_never_ends_up_in_a_cut_off_block(turn):
    """The staged patch is what was sent. A last block without its end would take in any words put after it."""
    told, _ = turn("yomama", sent=f"{DELETE}\n\n{file_patch('vfs://alpha/new.py', '', 'Q = 1').rsplit('>>>>>>>', 1)[0]}")
    assert "Nothing was written" in told["response"] and told["unapplied_patches"].rstrip().endswith("Q = 1")


def test_a_block_that_waits_on_a_delete_is_not_repaired(turn):
    """An edit of the file that comes after the delete can't match before it. The patch was right, and Apply lands it."""
    told, target = turn("yomama", sent="\n\n".join([DELETE, file_patch(OTHER, "", "A = 7\nB = 9"), file_patch(OTHER, "B = 9", "B = 8")]))
    assert turn.asked == [] and target.with_name("other.py").read_text(encoding="utf-8") == "OLD = 1\n"
    assert _press_apply(told)["can_commit"]
    assert target.with_name("other.py").read_text(encoding="utf-8").strip() == "A = 7\nB = 8"


def test_a_repair_that_deletes_a_file_waits_too(turn):
    """The person sent no delete; the model that repaired their patch added one."""
    told, target = turn("yomama", sent=MISSES, healed=f"{FITS}\n\n{DELETE}")
    assert turn.asked and not told["transaction_ids"] and "as repaired, this patch deletes" in told["response"]
    assert (target.read_text(encoding="utf-8"), target.with_name("other.py").exists()) == ("A = 1\n", True)


LANDS_IN_PART = "\n\n".join([EDIT, file_patch("vfs://alpha/fresh.py", "", "N = 1"), file_patch(f"vfs://alpha/{'x' * 250}.py", "", "Z = 1")])  # no disk takes that name


@pytest.mark.parametrize("breaks", ["one write", "the bridge after its writes"])
def test_a_patch_that_landed_in_part_is_sent_once_and_not_called_unwritten(turn, breaks):
    """Its new file is on disk by then, so a second look at the patch would call it a replace."""
    synced, real = [], engine_bridge.process_sync_transaction

    def sync(vfs, ws, data, *args, **kwargs):
        synced.append(data["dry_run"])
        answer = real(vfs, ws, data, *args, **kwargs)
        if breaks != "one write" and len(synced) == 1:
            sync_vfs_barrier("default")
            raise RuntimeError("database is locked")
        return answer

    with patch.object(engine_bridge, "process_sync_transaction", sync):
        told, target = turn("yomama", sent=LANDS_IN_PART)
    assert target.read_text(encoding="utf-8") == "A = 2\n" and target.with_name("fresh.py").exists()
    assert synced.count(False) == 1 and turn.asked == []
    assert "Nothing was written" not in told["response"]
    assert ("Partly written" if breaks == "one write" else "may have written part") in told["response"]


def test_a_file_saved_while_a_sent_patch_is_applied_keeps_the_saved_text(turn, agent_workspace):
    """The bridge refuses to write over it, and nothing sends the patch again."""
    real, other = bridge_commit.recheck_disk, agent_workspace["repo"] / "other.py"

    def saved_first(tx):
        other.write_text("MINE = 1\n", encoding="utf-8")
        return real(tx)

    with patch.object(bridge_commit, "recheck_disk", saved_first):
        told, target = turn("yomama", sent=f"{EDIT}\n\n{file_patch(OTHER, 'OLD = 1', 'OLD = 2')}")
    assert (target.read_text(encoding="utf-8"), other.read_text(encoding="utf-8")) == ("A = 1\n", "MINE = 1\n")
    assert "Concurrency Guard" in told["response"] and not told["transaction_ids"]


@pytest.mark.parametrize("sent", [MISSES, file_patch(FILE, "A = 1", "A = = 7")], ids=["misses", "breaks the syntax"])
def test_a_sent_patch_that_misses_is_repaired_and_applied(turn, sent):
    """As before, when nothing in it deletes or replaces a file."""
    told, target = turn("yomama", sent=sent)
    assert told["transaction_ids"] and len(turn.asked) == 1 and target.read_text(encoding="utf-8") == "A = 2\n"


@SENT_WITH
def test_a_delete_that_frees_a_name_for_a_move_waits_with_it(turn, routine):
    """Together they replace a file. Neither has failed, and the answer says so."""
    told, target = turn(routine, sent=f"{DELETE}\n\n{directive('MOVE_FILE', FROM=FILE, TO=OTHER)}")
    other = target.with_name("other.py")
    assert (target.exists(), other.read_text(encoding="utf-8")) == (True, "OLD = 1\n")
    assert "staged for you to check and Apply" in told["response"] and "Failed" not in told["response"]
    assert _press_apply(told)["can_commit"]
    assert not target.exists() and other.read_text(encoding="utf-8") == "A = 1\n"


def test_a_sent_patch_with_a_block_that_fits_nowhere_still_says_it_failed(turn):
    """It isn't mistaken for one that waits."""
    told, target = turn("yomama", sent=MISSES, healed=MISSES)
    assert "Patch Verification Failed" in told["response"] and "staged for you to check" not in told["response"]
    assert target.read_text(encoding="utf-8") == "A = 1\n"


OWN = """---
id: own
default_epistemic_mode: edit
nodes:
  - {id: generate_patch, type: llm, tier: thinking, parents: []}
  - {id: apply, type: exec, capability: bridge.sync, parents: [generate_patch], payload: {text: "{{ nodes.generate_patch.text }}"}}
---
## generate_patch
Do it.
"""


def test_a_persons_own_routine_is_left_as_it_was(turn):
    """One without dry_run still writes, a delete included, and a new file on a taken name is reported in the old words."""
    agent_bp.get_context("default").vfs.save("ctx://routines/own.md", OWN)
    sync_vfs_barrier("default")
    told, target = turn("own", reply=f"{WORDS}\n\n{NEW_ON_TAKEN}")
    assert "Patch Verification Failed" in told["response"]
    turn("own", reply=f"{MISSES}\n\n{NEW_ON_TAKEN}")
    assert len(turn.asked) == 2, "a block that missed is still repaired beside one that waits"
    told, target = turn("own", reply=f"{FITS}\n\n{DELETE}")
    assert told["transaction_ids"] and target.read_text(encoding="utf-8") == "A = 2\n"
    assert not target.with_name("other.py").exists()


@SENT_WITH
def test_a_sent_patch_that_replaces_a_file_waits_for_its_confirmation(turn, routine):
    """A new file on a taken name is staged, and Apply still asks to confirm the overwrite."""
    told, target = turn(routine, sent=f"{EDIT}\n\n{NEW_ON_TAKEN}")
    other = target.with_name("other.py")
    assert (target.read_text(encoding="utf-8"), other.read_text(encoding="utf-8")) == ("A = 1\n", "OLD = 1\n")
    assert "staged for you to check and Apply" in told["response"]
    asked = _press_apply(told)
    assert [p["gate"]["code"] for p in asked["patches"] if p.get("gate")] == ["OVERWRITE_EXISTING"]
    assert other.read_text(encoding="utf-8") == "OLD = 1\n"


@pytest.mark.parametrize("routine", ["code", "bugfix"])
def test_a_models_delete_is_staged_too(turn, routine):
    """A routine's patch that deletes a file waits like any other."""
    told, target = turn(routine, reply=f"{WORDS}\n\n{DELETE}")
    _staged_only(told, target)
    assert target.with_name("other.py").exists()


# What a built-in routine's steps may call besides bridge.sync. None of these writes what a model wrote.
CALLS = {
    "agent.ensure_plan_file", "bridge.commit_message", "bridge.turn_diff", "gather.pack_selection", "git.compile_diffs",
    "git.list_dirty_diff_buckets", "testing.request", "topology.audit_upkeep", "topology.overview", "topology.verify_plan_targets",
}


def _writes_unasked(routine):
    """The ways a routine could write a model's text with nobody pressing Apply."""
    found = ["response_path"] if routine.get("response_path") else []
    for node in _iter_all_routine_nodes(routine.get("nodes")):
        if str(node.get("type")).lower() == "routine":  # a step that hands the turn to another routine, which could be one that writes
            found.append(node["id"])
        call = _calls(node)
        payload = node.get("args") or node.get("payload") or {}
        if call == "bridge.sync":
            if payload.get("dry_run") is not True or "validate_only" in payload:
                found.append(node["id"])
        elif call and call not in CALLS:
            found.append(f"{node['id']}: {call}")
    return found


@pytest.mark.parametrize("path", BUILT_IN, ids=lambda p: p.stem)
def test_no_built_in_routine_writes_without_apply(path):
    """Every built-in routine's bridge.sync step is a dry run. Only /yomama writes: its patch is the text the person sent. It stops before a delete."""
    routine = _built_in(path)
    writes = _writes_unasked(routine)
    if path.stem == "yomama":
        assert writes == ["apply_and_verify"] and routine["nodes"][0]["payload"]["unattended"] is True
    elif path.stem == "workspace_turn":  # /auto hands a turn on, only to the routines tested above
        assert writes == ["dispatch_routine"] and set(routine["nodes"][1]["routine_map"].values()) <= {*ROUTINES, "ask", "yomama"}
    else:
        assert writes == [], "give its bridge.sync step dry_run: true"


@pytest.mark.parametrize("step, payload", [
    ("capability: bridge.sync", ""),
    ("capability: bridge.sync", "payload: {dry_run: false}"),
    ("capability: bridge.sync", "payload: {dry_run: '{{ inputs.dry }}'}"),
    ("capability: bridge.sync", "payload: {dry_run: true, validate_only: false}"),
    ("action: bridge.sync", "args: {text: x}"),
    ("capability: fs.save", "payload: {dry_run: true}"),
    ("routine_key: yomama", ""),
])
def test_the_check_sees_a_step_that_writes(step, payload):
    """Also inside a loop, and under the step's other spellings."""
    text = f"---\nid: r\ndefault_epistemic_mode: edit\nnodes:\n  - id: l\n    type: loop\n    body:\n      - id: w\n        type: {'Routine' if 'routine' in step else 'exec'}\n        {step}\n        {payload}\n---\n"
    assert _writes_unasked(parse_routine_content(text))
