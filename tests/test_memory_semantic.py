# -*- coding: utf-8 -*-
"""验证 memory.py 的语义层接线：标签打不中时能用向量近邻召回。"""
import os
import tempfile
import types
import unittest
from pathlib import Path

HOME = tempfile.mkdtemp(prefix="oss_mem_sem_")
os.environ["BOT_HOME"] = HOME

import memory as mm  # noqa: E402


class FakeIndex:
    def __init__(self):
        self.items = {}

    def add(self, rel, vec):
        self.items[rel] = vec

    def maybe_save(self, *a, **k):
        return False

    def search(self, qvec, top=8, floor=0.0):
        if qvec is None:
            return []
        return [(0.9, rel) for rel in list(self.items)[:top]]


class SemanticRecallTest(unittest.TestCase):
    def setUp(self):
        tmp = Path(HOME)
        for d in (tmp / "Mem_Core", tmp / "Mem_Daily", tmp / "Mem_Fuzzy", tmp / "Mem_Archive"):
            if d.is_dir():
                for p in d.glob("*"):
                    p.unlink()
        mm.init()
        self.index = FakeIndex()
        mm._VEC["index"] = self.index
        mm._embed_available = lambda: True
        mm.mem_embed = types.SimpleNamespace(embed_text=lambda text: [1.0, 0.0])

    def test_semantic_hit_when_tags_miss(self):
        path = mm.save_memory("用户：周末去爬山\n助手：好，记得带水。", tags=["出行"])
        rel = mm._rel(Path(path))
        mm._embed_remember(rel, "用户：周末去爬山\n助手：好，记得带水。")
        self.assertIn(rel, self.index.items)

        # 标签「出行」和问题「去登山」打不中 → 走语义兜底
        out = mm.retrieve_memory("去登山")
        self.assertIn("爬山", out)


if __name__ == "__main__":
    unittest.main()
