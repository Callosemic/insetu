"""The bridge as five stages over one transaction object (the bridge cut, phase 2): the stages' shape, and the two
caches' counters."""
import unittest

from insetu.core.bridge import bridge_resolve
from insetu.core.bridge.bridge_transaction import BridgeTransaction
from insetu.core.bridge.bridge_vfs import bridge_cache_stats, reset_bridge_cache_stats
from insetu.core.sdk import execution_frame
from tests.unit.bridge_harness import BridgeCase, file_patch


class TestTheTransactionObject(unittest.TestCase):
    def test_it_carries_its_surface_and_author(self):
        tx = BridgeTransaction(None, "default", {"text": ""}, ["alpha"], "/tmp", ctx=None)
        self.assertEqual((tx.surface, tx.author), ("bridge", "machine"), "a missing origin counts as a machine's")
        with execution_frame(origin="ui"):
            tx = BridgeTransaction(None, "default", {"text": ""}, ["alpha"], "/tmp", ctx=None)
        self.assertEqual(tx.author, "person", "a person's call: their content, unless the caller says otherwise")
        tx = BridgeTransaction(None, "default", {"text": ""}, ["alpha"], "/tmp", ctx=None, surface="agent_chat", author="person")
        self.assertEqual((tx.surface, tx.author), ("agent_chat", "person"))

    def test_pinned_repositories_narrow_the_allowed_ones(self):
        tx = BridgeTransaction(None, "default", {"pinned_repos": ["beta"]}, ["alpha", "beta"], "/tmp", ctx=None)
        self.assertEqual(tx.allowed_repos, ["beta"])


class TestTheResolvers(unittest.TestCase):
    def test_the_block_resolvers_are_module_functions_in_one_ordered_list(self):
        self.assertEqual([f.__name__ for f in bridge_resolve.BLOCK_RESOLVERS], [
            "resolve_noop", "resolve_unknown_repository", "resolve_confirmed", "resolve_genesis",
            "resolve_direct_path", "resolve_moved_away", "resolve_fuzzy_path", "resolve_deep_search",
        ])
        for resolver in bridge_resolve.BLOCK_RESOLVERS:
            self.assertIs(getattr(bridge_resolve, resolver.__name__), resolver)


class TestCacheCounters(BridgeCase):
    def test_each_tier_counts_its_lookups_hits_and_stores(self):
        self.put("alpha/c.py", "v = 0\n")
        text = file_patch("vfs://alpha/c.py", "v = 0", "v = 1")
        reset_bridge_cache_stats()
        self.sync(text, dry_run=True)
        self.sync(text, dry_run=True)
        stats = bridge_cache_stats()
        self.assertEqual({k: stats["tier1"][k] for k in ("lookups", "hits", "stale", "stores")},
                         {"lookups": 2, "hits": 1, "stale": 0, "stores": 1})
        self.assertEqual({k: stats["tier2"][k] for k in ("lookups", "hits", "stores")}, {"lookups": 1, "hits": 0, "stores": 1})
        self.assertGreater(stats["tier1"]["miss_seconds"], 0)
        self.assertGreater(stats["tier1"]["hit_seconds"], 0)


if __name__ == "__main__":
    unittest.main()
