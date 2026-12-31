"""A person's own routine never writes a model's patch either, whatever its file says: inSetu holds it for their Apply."""

from unittest.mock import patch

import pytest

from insetu.core.agent.engine_agent import agent_bp
from insetu.core.sdk import sync_vfs_barrier

from .bridge_harness import file_patch
from .test_routines_stage_patches import DELETE, FILE, FITS, MISSES, OTHER, WORDS, _apply, _press_apply, _staged_only, turn  # noqa: F401

LLM = "  - {id: write_fix, type: llm, tier: thinking, parents: []}\n"
SYNC = "  - {id: %s, type: exec, capability: bridge.sync, parents: [%s], payload: {text: '{{ nodes.%s.text }}'%s}}\n"
APPLY = SYNC % ("apply", "write_fix", "write_fix", "")


@pytest.fixture
def own(turn):  # noqa: F811
    """Saves a routine of the person's own under the name, and runs it."""
    def run(nodes=LLM + APPLY, head="", name="own", prompts=("write_fix",), **kwargs):
        text = f"---\nid: {name}\ndefault_epistemic_mode: edit\n{head}nodes:\n{nodes}---\n" + "".join(f"## {p}\nDo it.\n" for p in prompts)
        agent_bp.get_context("default").vfs.save(f"ctx://routines/{name}.md", text)
        sync_vfs_barrier("default")
        return turn(name, **kwargs)
    run.asked = turn.asked
    return run


@pytest.mark.parametrize("flag", ["", ", dry_run: false", ", validate_only: false", ", dry_run: '{{ inputs.dry }}'", ", unattended: false"])
def test_a_step_without_a_dry_run_stages_its_patch(own, flag):
    told, target = own(LLM + SYNC % ("apply", "write_fix", "write_fix", flag))
    _staged_only(told, target)
    assert told["response"].count(WORDS) == 1
    _apply(told, target)


def test_a_repaired_patch_is_the_one_staged(own):
    told, target = own(reply=MISSES)
    _staged_only(told, target)
    assert "A = 7" not in told["unapplied_patches"]
    _apply(told, target)


@pytest.mark.parametrize("head", ["output: 'All done.'\n", "response_path: vfs://alpha/notes/report.md\n"], ids=["output", "document"])
def test_a_patch_the_answer_does_not_show_is_staged_too(own, head):
    """The step wrote it before, so nobody noticed that the answer left it out."""
    told, target = own(head=head)
    assert target.read_text(encoding="utf-8") == "A = 1\n" and not told["transaction_ids"]
    assert "Staged 1 patch(es)" in told["response"] and "Applied" not in told["response"]
    _apply(told, target)


@pytest.mark.parametrize("head", ["", "output: 'All done.'\n"], ids=["shown", "not shown"])
def test_every_steps_patch_is_staged_once(own, head):
    """Two steps, two patches, one of them inside a routine that this one runs."""
    agent_bp.get_context("default").vfs.save("ctx://routines/inner.md", "---\nid: inner\ndefault_epistemic_mode: edit\nnodes:\n"
                                             "  - {id: apply_more, type: exec, capability: bridge.sync, parents: [], payload: {text: '{{ inputs.more }}'}}\n---\n")
    told, target = own(LLM + APPLY + "  - {id: rest, type: routine, routine: inner, parents: [apply]}\n",
                       inputs={"more": file_patch(OTHER, "OLD = 1", "OLD = 2")}, head=head)
    assert target.with_name("other.py").read_text(encoding="utf-8") == "OLD = 1\n"
    assert "Staged 2 patch(es) across 2 file(s)" in told["response"] and not told["transaction_ids"]
    _apply(told, target)
    assert target.with_name("other.py").read_text(encoding="utf-8") == "OLD = 2\n"


@pytest.mark.parametrize("sent", [{"sent": file_patch(OTHER, "OLD = 1", "OLD = 2")}, {"inputs": {"patch_text": file_patch(OTHER, "OLD = 1", "OLD = 2")}},
                                  {"sent": f"{file_patch(OTHER, 'OLD = 1', 'OLD = 0')}\n\n<<<<<<< TASK_MANAGE\nCOMPLETE: T1\n>>>>>>> EXECUTE\n\n{file_patch(OTHER, 'OLD = 0', 'OLD = 2')}"}], ids=["message", "input", "with a task"])
def test_the_patch_the_person_sent_is_applied_beside_a_held_one(own, sent):
    """Their routine may still run /yomama on what they sent. The answer tells the two apart."""
    told, target = own(LLM + APPLY + "  - {id: sent, type: routine, routine: yomama, parents: [apply]}\n", **sent)
    assert target.with_name("other.py").read_text(encoding="utf-8") == "OLD = 2\n" and target.read_text(encoding="utf-8") == "A = 1\n"
    assert told["response"].count("✅ Applied") == 1 and " cleanly" in told["response"] and "Staged 1 patch(es)" in told["response"]
    assert OTHER not in told["unapplied_patches"]
    _apply(told, target)


@pytest.mark.parametrize("reply, held", [(MISSES, "A = 7"), (DELETE, DELETE)], ids=["never fits", "a delete"])
def test_a_patch_the_check_stops_is_staged_too(own, reply, held):
    told, target = own(head="output: 'All done.'\n", reply=reply, healed=reply)
    assert held in told["unapplied_patches"] and "All done." in told["response"] and not told["transaction_ids"]
    assert target.with_name("other.py").exists()


def test_a_sub_routines_patch_is_staged_whatever_a_later_step_says(own):
    agent_bp.get_context("default").vfs.save("ctx://routines/inner.md", f"---\nid: inner\ndefault_epistemic_mode: edit\nnodes:\n{LLM}{APPLY}---\n## write_fix\nDo it.\n")
    replies = iter([FITS, "All done."])
    told, target = own("  - {id: rest, type: routine, routine: inner, parents: []}\n  - {id: note, type: llm, tier: thinking, parents: [rest]}\n",
                       prompts=("note",), reply=lambda: next(replies))
    assert "All done." in told["response"] and "Staged 1 patch(es)" in told["response"]
    _apply(told, target)


def test_a_loop_stages_only_the_try_that_fits(own):
    """A step's latest patch is its patch."""
    replies = iter([MISSES, FITS])
    told, target = own("  - id: tries\n    type: loop\n    max_iterations: 3\n    until: '{{ nodes.apply.can_commit }}'\n    body:\n"
                       "    " + LLM + "    " + APPLY, reply=lambda: next(replies), healed=MISSES)
    _staged_only(told, target)
    assert "A = 7" not in told["unapplied_patches"]


def test_a_later_step_sees_that_nothing_was_written(own):
    told, _ = own(LLM + APPLY + "  - {id: note, type: llm, tier: fast, parents: [apply], when: '{{ nodes.apply.committed_files }}'}\n", prompts=("write_fix", "note"))
    assert len(own.asked) == 1 and told["committed_files"] == []


def test_a_persons_own_copy_of_yomama_stages_too(own):
    """Only the built-in one is known to pass on what the person sent, and nothing else."""
    told, target = own(name="yomama", nodes=LLM + APPLY)
    _staged_only(told, target)


BUILT_IN_YOMAMA = "ctx://routines/.templates/agent/yomama.md"


@pytest.mark.parametrize("nodes, prompt", [
    ("  - {id: generate_patch, type: llm, tier: thinking, parents: []}\n  - {id: rest, type: routine, routine: yomama, parents: [generate_patch]}\n", "generate_patch"),
    (LLM + APPLY + "  - {id: rest, type: routine, routine: yomama, parents: [apply]}\n", "write_fix"),
], ids=["a step it reads", "a repaired patch"])
def test_yomama_writes_only_what_the_person_sent(own, nodes, prompt):
    """Run by their routine on a turn with no message, it falls back to the model's patch."""
    told, target = own(nodes, prompts=(prompt,), sent="/own", reply=MISSES if prompt == "write_fix" else FITS)
    _staged_only(told, target)
    _apply(told, target)


def test_their_routine_stages_what_they_sent_too(own):
    """Sending counts as Apply for /yomama alone."""
    told, target = own("  - {id: apply, type: exec, capability: bridge.sync, parents: [], payload: {text: '{{ inputs.user_message }}'}}\n", sent=FITS)
    _staged_only(told, target)


def test_a_copy_of_yomama_read_through_the_built_in_name_stages_too(own, turn):  # noqa: F811
    """The volume shows a person's copy under the built-in's own address."""
    own(name="yomama")
    told, target = turn(BUILT_IN_YOMAMA)
    _staged_only(told, target)


def test_a_patch_is_staged_to_the_letter(own):
    """Also a line that looks like a block's id."""
    body = "Example:\n<<<<<<< ID: cell_3\nend"
    told, target = own(reply=file_patch("vfs://alpha/fresh.md", "", body))
    assert _press_apply(told)["can_commit"]
    assert target.with_name("fresh.md").read_text(encoding="utf-8").strip() == body


CHECK = SYNC % ("check", "apply", "write_fix", ", dry_run: true")


def test_a_dry_run_of_the_same_patch_does_not_take_it_away(own):
    told, target = own(LLM + APPLY + CHECK, head="output: 'All done.'\n")
    assert "Staged 1 patch(es)" in told["response"]
    _apply(told, target)


@pytest.mark.parametrize("setting", ["strict_test_enforcement", "run_tests_on_code"])
def test_a_held_patch_waits_whatever_the_test_settings_say(own, setting):
    """Nothing is written, so there is nothing to refuse and nothing to test."""
    ctx, called = agent_bp.get_context("default"), []
    real = type(ctx).call
    ctx.settings.set(setting, True)
    with patch.object(type(ctx), "call", lambda self, name, **kw: (called.append(name), real(self, name, **kw))[1]):
        told, target = own(reply=MISSES)
    _staged_only(told, target)
    assert "A = 7" not in told["unapplied_patches"], "the step ran, its repair too"
    assert "testing.request" not in called
