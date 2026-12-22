"""Bridge cut, round 2 (Opus's check of v2): a warm cache never skips the edge; every resolved identity passes the
same banned-target and pinned-repository checks; the ledger records what landed; small items."""
import json
import unittest
from unittest.mock import patch

import akasa.vfs as akasa_vfs
import insetu.core.system.engine_system as engine_system
from insetu.core.bridge import bridge_cache
from insetu.core.bridge.bridge_resolve import resolve_group
from insetu.core.bridge.bridge_transaction import BridgeTransaction
from insetu.core.bridge import bridge_parse
from insetu.core.sdk import execution_frame, get_registered_capabilities, sync_vfs_barrier
from insetu.core.system.engine_system import system_bp
from tests.unit.bridge_harness import BridgeCase, directive, file_patch


def _patch(answer):
    [p] = answer["patches"]
    return p


class TestACacheHitNeverSkipsTheEdge(BridgeCase):
    def test_a_loose_header_waits_for_a_person_even_after_a_warm_dry_run(self):
        self.put("alpha/a.py", "x = 1\n")
        self.sync(file_patch("vfs://alpha/a.py", "x = 1", "x = 2"), dry_run=True)
        answer = self.sync(file_patch("alpha/a.py", "x = 1", "x = 2"))
        self.assertEqual((_patch(answer)["status"], _patch(answer)["resolution_type"]), ("needs_confirmation", "inexact_uri"))
        self.assertEqual(self.text("alpha/a.py"), "x = 1\n")

    def test_the_same_loose_header_cold(self):
        self.put("alpha/a.py", "x = 1\n")
        answer = self.sync(file_patch("alpha/a.py", "x = 1", "x = 2"))
        self.assertEqual(_patch(answer)["status"], "needs_confirmation")

    def test_every_flag_that_can_change_an_outcome_is_in_the_tier_one_key(self):
        self.put("alpha/a.py", "x = 1\n")
        sigs = []
        for unattended in (False, True):
            tx = BridgeTransaction(None, "default", {"text": file_patch("vfs://alpha/a.py", "x = 1", "x = 2"), "unattended": unattended},
                                   ["alpha", "beta"], self.root.as_posix(), ctx=None)
            tx.tree.vfs = type("V", (), {"read": lambda self, fp: None})()
            bridge_parse.parse_transaction(tx)
            [(raw, blocks)] = tx.groups
            sigs.append(bridge_cache.file_signature(tx, resolve_group(tx, raw, blocks)))
        self.assertNotEqual(sigs[0], sigs[1])


class TestOneCheckForEveryResolvedIdentity(BridgeCase):
    def setUp(self):
        super().setUp()
        self.put("alpha/.env", "SECRET=1\n")
        self.put("beta/b.py", "y = 1\n")

    def test_a_confirmed_candidate_is_checked_like_a_header(self):
        answer = self.sync(file_patch("vfs://alpha/nope.py", "SECRET=1", "SECRET=2"),
                           resolutions={"vfs://alpha/nope.py": {"selected_uri": "vfs://alpha/.env"}})
        self.assertEqual((_patch(answer)["status"], _patch(answer)["flags"]), ("failed", ["banned_target"]))
        answer = self.sync(file_patch("vfs://alpha/nope2.py", "y = 1", "y = 2"), pinned_repos=["alpha"],
                           resolutions={"vfs://alpha/nope2.py": {"selected_uri": "vfs://beta/b.py"}})
        self.assertEqual((_patch(answer)["status"], _patch(answer)["flags"]), ("failed", ["execution_locked"]))
        self.assertEqual((self.text("alpha/.env"), self.text("beta/b.py")), ("SECRET=1\n", "y = 1\n"))

    def test_a_move_into_an_unpinned_repository_is_locked(self):
        self.put("alpha/m.py", "m = 1\n")
        answer = self.sync(directive("MOVE_FILE", FROM="vfs://alpha/m.py", TO="vfs://beta/m.py"), pinned_repos=["alpha"])
        self.assertEqual((_patch(answer)["status"], _patch(answer)["flags"]), ("failed", ["execution_locked"]))
        self.assertEqual((self.text("alpha/m.py"), self.text("beta/m.py")), ("m = 1\n", None))

    def test_a_relocate_destination_is_checked(self):
        self.put("alpha/r.py", "def f():\n    return 1\n\n\ndef g():\n    return 2\n")
        for dest in ("vfs://alpha/secrets.json", "vfs://alpha/.env.py", "vfs://alpha/.git/hooks/x.py"):
            answer = self.sync(directive("RELOCATE", FROM="vfs://alpha/r.py", TO=dest, SYMBOL="g"))
            self.assertEqual((_patch(answer)["status"], _patch(answer)["flags"]), ("failed", ["banned_target"]), dest)
        self.assertIsNone(self.text("alpha/.env.py"))

    def test_a_rename_scope_is_resolved_and_checked(self):
        answer = self.sync(directive("RENAME", SCOPE="vfs://core/", TARGET="y", REPLACE_WITH="z"), dry_run=True)
        self.assertEqual((_patch(answer)["status"], _patch(answer)["flags"]), ("failed", ["unresolvable"]))
        answer = self.sync(directive("RENAME", SCOPE="vfs://beta/", TARGET="y", REPLACE_WITH="z"), dry_run=True, pinned_repos=["alpha"])
        self.assertEqual((_patch(answer)["status"], _patch(answer)["flags"]), ("failed", ["execution_locked"]))


class TestTheLedgerRecordsWhatLanded(BridgeCase):
    def test_a_write_that_failed_at_commit_is_not_recorded_and_the_batch_is_not_committed(self):
        self.put("alpha/p.py", "p = 1\n")
        self.put("alpha/q.py", "q = 1\n")
        real = akasa_vfs._execute_single_vfs_op

        def boom(ws, op_type, fp, *a, **k):
            if str(fp).endswith("q.py"):
                raise OSError("disk full")
            return real(ws, op_type, fp, *a, **k)

        with patch.object(akasa_vfs, "_execute_single_vfs_op", boom):
            answer = self.sync(file_patch("vfs://alpha/p.py", "p = 1", "p = 2") + "\n" + file_patch("vfs://alpha/q.py", "q = 1", "q = 2"))
        self.assertEqual(answer["status"], "failed", answer)
        self.assertIn("q.py", answer["message"])
        self.assertEqual(self.text("alpha/q.py"), "q = 1\n")
        landed = [r["filepath"] for r in self.ledger()]
        self.assertNotIn("vfs://alpha/q.py", landed)
        self.assertEqual(landed, ["vfs://alpha/p.py"] if self.text("alpha/p.py") == "p = 2\n" else [])

    def test_a_protected_change_enters_no_ledger(self):
        self.put("alpha/pyproject.toml", "[project]\nname = 'a'\n")
        answer = self.sync(file_patch("vfs://alpha/pyproject.toml", "name = 'a'", "name = 'b'"))
        self.assertEqual(answer["status"], "committed", answer)
        self.assertEqual([c["status"] for c in answer["pending_protected_changes"]], ["pending_confirmation"])
        self.assertEqual(self.ledger(), [])


class TestTheWorkspaceShutdown(BridgeCase):
    def _delete(self, origin):
        ws_dir = self.control_dir / "workspaces" / "scratch"
        ws_dir.mkdir(parents=True)
        index = self.control_dir / "workspaces.json"
        listing = json.loads(index.read_text(encoding="utf-8"))
        listing["workspaces"]["scratch"] = {"config_path": "workspaces/scratch/config.json"}
        index.write_text(json.dumps(listing), encoding="utf-8")
        [route] = [cap for name, cap in get_registered_capabilities().items() if name.startswith("system.workspaces") and name.endswith("delete")]
        with patch.object(engine_system.hooks, "emit", wraps=engine_system.hooks.emit) as emit, execution_frame(origin=origin, workspace_id="default"):
            answer = route["handler"](system_bp.get_context("default", payload={"id": "scratch"}))
        sync_vfs_barrier("default")
        return answer, [c.args[0] for c in emit.call_args_list if c.args]

    def test_a_refused_delete_shuts_nothing_down(self):
        answer, emitted = self._delete("agent")
        self.assertEqual(answer[1], 403)
        self.assertNotIn("workspace_shutdown", emitted)

    def test_an_accepted_delete_shuts_the_workspace_down(self):
        answer, emitted = self._delete("ui")
        self.assertEqual(answer.get("status"), "success", answer)
        self.assertIn("workspace_shutdown", emitted)


if __name__ == "__main__":
    unittest.main()
