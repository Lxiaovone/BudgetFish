# -*- coding: utf-8 -*-
"""mem_embed 的离线测试：不联网，用假向量验证向量库与召回。"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import mem_embed


class VectorIndexTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="oss_vec_"))
        self.path = self.tmp / "memory_vectors.json"
        self.idx = mem_embed.VectorIndex(self.path, model="fake")

    def test_add_search_and_floor(self):
        self.idx.add("Mem_Daily/a.txt", [1.0, 0.0])
        self.idx.add("Mem_Daily/b.txt", [0.0, 1.0])
        self.idx.add("Mem_Daily/c.txt", [0.9, 0.1])
        self.assertEqual(self.idx.dim(), 2)
        hits = self.idx.search([1.0, 0.0], top=2, floor=0.5)
        self.assertEqual(hits[0][1], "Mem_Daily/a.txt")
        self.assertEqual({h[1] for h in hits}, {"Mem_Daily/a.txt", "Mem_Daily/c.txt"})
        # 0.5 的下限把正交的 b 挡掉
        self.assertNotIn("Mem_Daily/b.txt", [h[1] for h in hits])
        self.assertTrue(all(s >= 0.5 for s, _ in hits))

    def test_dim_mismatch_is_rejected(self):
        self.idx.add("a", [1.0, 0.0])
        self.idx.add("bad", [1.0, 0.0, 0.0])
        self.assertIn("a", self.idx)
        self.assertNotIn("bad", self.idx)

    def test_save_load_and_prune(self):
        self.idx.add("a", [1.0, 0.0])
        self.assertTrue(self.idx.save())
        again = mem_embed.VectorIndex(self.path, model="fake")
        self.assertIn("a", again)
        self.assertEqual(again.search([1.0, 0.0], top=1)[0][1], "a")
        self.idx.add("gone", [0.0, 1.0])
        self.assertEqual(self.idx.prune({"a"}), 1)
        self.assertNotIn("gone", self.idx)

    def test_cosine_scalar(self):
        self.assertAlmostEqual(mem_embed.cosine([1, 0], [1, 0]), 1.0)
        self.assertAlmostEqual(mem_embed.cosine([1, 0], [0, 1]), 0.0)
        self.assertAlmostEqual(mem_embed.cosine([2, 0], [3, 0]), 1.0)
        self.assertEqual(mem_embed.cosine(None, [1, 0]), 0.0)

    def test_build_missing_only_adds_absent(self):
        self.idx.add("have", [1.0, 0.0])
        pairs = [("have", "已有"), ("new", "新的正文"), ("empty", "   ")]
        with mock.patch.object(mem_embed, "available", lambda: True), \
                mock.patch.object(mem_embed, "embed_text",
                                  lambda text: [0.0, 1.0] if text.strip() else None):
            n = mem_embed.build_missing(self.idx, pairs)
        self.assertEqual(n, 1)
        self.assertIn("new", self.idx)
        self.assertNotIn("empty", self.idx)


if __name__ == "__main__":
    unittest.main()
