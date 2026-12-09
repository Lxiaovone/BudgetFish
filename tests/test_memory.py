# -*- coding: utf-8 -*-
"""V6 双轨记忆的测试（2026-11-13 跟着 memory.py 一起升级）。

老测试是按「7 天转模糊 / 30 天归档」写的，那套已经废了；
现在是 real = fast + slow，real<=0 归档，0<real<25 算模糊。
"""
import datetime
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

HOME = tempfile.mkdtemp(prefix="oss_memory_")
os.environ["BOT_HOME"] = HOME

import memory as mm  # noqa: E402


def _rel_of(path):
    return mm._rel(Path(path))


def _patch_item(rel, **kw):
    """直接改索引里某条记忆的分数/日期，用来模拟时间流逝。"""
    data = mm._read_index()
    item = data["items"].setdefault(rel, {})
    item.update(kw)
    mm._atomic_write_json(mm.INDEX_PATH, data)


class MemoryTest(unittest.TestCase):
    def setUp(self):
        self._reset()

    def _reset(self):
        for d in (mm.CORE_DIR, mm.DAILY_DIR, mm.FUZZY_DIR, mm.ARCHIVE_DIR):
            for p in d.glob("*.txt"):
                p.unlink()
        if mm.INDEX_PATH.exists():
            mm.INDEX_PATH.unlink()
        mm.init()

    # ---------------- 基础 ----------------
    def test_one_file_per_memory(self):
        p1 = mm.save_memory("用户说周三考试", ["考试"], False)
        p2 = mm.save_memory("用户说周五交论文", ["论文"], False)
        self.assertNotEqual(p1, p2)
        self.assertEqual(len(list(mm.DAILY_DIR.glob("*.txt"))), 2)

    def test_index_mounts_paths_only(self):
        mm.save_memory("周三考试", ["考试"], False)
        data = json.loads(mm.INDEX_PATH.read_text(encoding="utf-8"))
        blob = json.dumps(data, ensure_ascii=False)
        self.assertIn("Mem_Daily/", blob)
        self.assertNotIn("用户说周三考试", blob)
        self.assertEqual(data["version"], 2)

    def test_filename_cleanup(self):
        p = Path(mm.save_memory('路径 C:\\a/b:c*?"<>| 测试', ["测试"], False))
        for ch in '\\/:*?"<>|':
            self.assertNotIn(ch, p.name)
        self.assertTrue(p.name.endswith(".txt"))

    def test_tag_and_emotion(self):
        self.assertTrue(mm.is_high_emotion("太开心了！！！"))
        self.assertFalse(mm.is_high_emotion("今天中午吃了白饭"))
        self.assertIn("考试", mm.extract_tags("下周三考试"))

    # ---------------- V6 双轨 ----------------
    def test_new_memory_starts_full_fast(self):
        p = mm.save_memory("周三考试很重要", ["考试"], False)
        item = mm._read_index()["items"][_rel_of(p)]
        self.assertAlmostEqual(item["fast"], mm.INIT_FAST, places=2)
        self.assertAlmostEqual(item["slow"], mm.INIT_SLOW, places=2)
        # 快轨封顶：绝不能超过 FAST_CAP
        self.assertLessEqual(item["fast"], mm.FAST_CAP)

    def test_emotion_memory_stays_daily(self):
        # 2026-12-09：高情绪不再写 Mem_Core，而是留 daily、慢轨起点 8（INIT_SLOW_EMOTION）
        p = mm.save_memory("生日是 5 月 1 日", ["生日"], True)
        self.assertEqual(Path(p).parent.name, mm.DAILY_DIR.name)
        item = mm._read_index()["items"][_rel_of(p)]
        self.assertAlmostEqual(item["slow"], mm.INIT_SLOW_EMOTION, places=2)

    def test_emotion_memory_decays_slower(self):
        p = mm.save_memory("特别难过的事", ["心情"], True)
        item = mm._read_index()["items"][_rel_of(p)]
        self.assertGreaterEqual(item["slow"], mm.INIT_SLOW_EMOTION)

    def test_fuzzy_state_adds_uncertain_prefix(self):
        p = mm.save_memory("周三考试很重要", ["考试"], False)
        rel = _rel_of(p)
        # real = 10 + 5 = 15 < 25 → 模糊
        _patch_item(rel, fast=10.0, slow=5.0)
        ctx = mm.retrieve_memory("考试")
        self.assertIn("【这是一段模糊的记忆", ctx)

    def test_dead_memory_not_recalled(self):
        p = mm.save_memory("周三考试很重要", ["考试"], False)
        rel = _rel_of(p)
        _patch_item(rel, fast=0.0, slow=0.0)
        self.assertEqual(mm.retrieve_memory("考试"), "")

    def test_hit_reinforces_scores(self):
        p = mm.save_memory("周三考试很重要", ["考试"], False)
        rel = _rel_of(p)
        _patch_item(rel, fast=10.0, slow=5.0)
        mm.retrieve_memory("考试")
        item = mm._read_index()["items"][rel]
        self.assertAlmostEqual(item["fast"], 20.0, places=2)   # +10
        self.assertGreaterEqual(item["slow"], 6.0)             # 慢轨也涨

    def test_decay_tombstone_archives(self):
        p = mm.save_memory("临时记一句", ["闲聊"], False)
        rel = _rel_of(p)
        old = (datetime.date.today() - datetime.timedelta(days=40)).isoformat()
        _patch_item(rel, fast=4.0, slow=1.0, last_decay=old)
        counts = mm.decay_task()
        self.assertEqual(counts["tombstoned"], 1)
        self.assertEqual(len(list(mm.ARCHIVE_DIR.glob("*.txt"))), 1)
        self.assertNotIn(rel, mm._read_index()["items"])

    def test_core_never_decays(self):
        # 2026-12-09：高情绪不再自动进永久区（改留 daily、慢轨起点 8）。
        # 永久区现在是「手工放进 Mem_Core 的条目」，这里直接构造一条来验证"不衰减"。
        mm.CORE_DIR.mkdir(parents=True, exist_ok=True)
        f = mm.CORE_DIR / "mem_900.txt"
        f.write_text("# tags: 生日\n# created: 2026-12-08T10:00:00\n# tier: core\n---\n"
                     "生日是 5 月 1 日\n", encoding="utf-8")
        mm.rebuild_index()
        rel = mm._rel(f)
        old = (datetime.date.today() - datetime.timedelta(days=365)).isoformat()
        _patch_item(rel, last_decay=old)
        before = mm._read_index()["items"][rel]["slow"]
        mm.decay_task()
        self.assertTrue(f.exists())
        self.assertAlmostEqual(mm._read_index()["items"][rel]["slow"], before, places=2)

    def test_decay_aborts_when_too_many_die(self):
        paths = [mm.save_memory("第%d条" % i, ["测试"], False) for i in range(5)]
        old = (datetime.date.today() - datetime.timedelta(days=40)).isoformat()
        data = mm._read_index()
        for p in paths:
            data["items"][_rel_of(p)].update({"fast": 2.0, "slow": 0.5, "last_decay": old})
        mm._atomic_write_json(mm.INDEX_PATH, data)
        counts = mm.decay_task()
        self.assertTrue(counts["aborted"])
        self.assertEqual(counts["tombstoned"], 0)          # 熔断后一个都不动

    def test_rebuild_from_txt(self):
        mm.save_memory("周三考试", ["考试", "学习"], False)
        mm.INDEX_PATH.write_text("{broken", encoding="utf-8")
        mm.init()
        data = json.loads(mm.INDEX_PATH.read_text(encoding="utf-8"))
        self.assertIn("考试", data["tags"])
        self.assertEqual(data["version"], 2)

    def test_stats_reports_alive(self):
        mm.save_memory("周三考试", ["考试"], False)
        s = mm.stats()
        self.assertGreaterEqual(s.get("alive", 0), 1)


class DecayBandsTest(unittest.TestCase):
    """分段遗忘曲线（2026-12-08 移植）：分数越高掉得越慢；回血随命中次数饱和。"""

    def setUp(self):
        for d in (mm.CORE_DIR, mm.DAILY_DIR, mm.FUZZY_DIR, mm.ARCHIVE_DIR):
            for f in d.glob("*.txt"):
                f.unlink()
        mm._atomic_write_json(mm.INDEX_PATH, {"version": 2, "items": {}})

    def test_fast_bands(self):
        # ≥25 → ×0.80；≥8 → ×0.90；<8 → −2/天
        self.assertEqual(mm.decay_step(30.0, 0.0), (24.0, 0.0))
        self.assertEqual(mm.decay_step(10.0, 0.0), (9.0, 0.0))
        self.assertEqual(mm.decay_step(5.0, 0.0), (3.0, 0.0))

    def test_slow_bands(self):
        # ≥20 → −0.2/天；≥5 → −0.4/天；<5 → −0.6/天
        self.assertEqual(mm.decay_step(0.0, 25.0), (0.0, 24.8))
        self.assertEqual(mm.decay_step(0.0, 10.0), (0.0, 9.6))
        self.assertEqual(mm.decay_step(0.0, 3.0), (0.0, 2.4))

    def test_emotion_damp(self):
        # 高情绪：乘法段比例向 1 靠（0.80→0.88），慢轨步长打 6 折（0.4→0.24）
        fast, slow = mm.decay_step(30.0, 10.0, high_emotion=True)
        self.assertAlmostEqual(fast, 26.4, places=2)
        self.assertAlmostEqual(slow, 9.76, places=2)

    def test_hit_saturation(self):
        # hit_total 到顶（30）后，一次命中只回 15%：fast +1.5、slow +0.15
        path = mm.save_memory("周三考试很重要", ["考试"], False)
        rel = _rel_of(path)
        _patch_item(rel, fast=10.0, slow=5.0, hit_total=30, slow_date="")
        mm.retrieve_memory("考试")
        item = mm._read_index()["items"][rel]
        self.assertAlmostEqual(item["fast"], 11.5, places=2)
        self.assertAlmostEqual(item["slow"], 5.15, places=2)
        self.assertEqual(item["hit_total"], 31)

    def test_fresh_hit_full_recovery(self):
        # 没命中过的记忆（hit_total=0）回血不打折：fast +10
        path = mm.save_memory("周三考试很重要", ["考试"], False)
        rel = _rel_of(path)
        _patch_item(rel, fast=10.0, slow=5.0)
        mm.retrieve_memory("考试")
        item = mm._read_index()["items"][rel]
        self.assertAlmostEqual(item["fast"], 20.0, places=2)
        self.assertEqual(item.get("hit_total"), 1)

    def test_old_mode_compat(self):
        # BF_MEM_CURVE=old：回到单段老行为（×0.8 / <5 减 2；慢轨 −1/天）
        old = mm.CURVE_MODE
        try:
            mm.CURVE_MODE = "old"
            self.assertEqual(mm.decay_step(30.0, 10.0), (24.0, 9.0))
            self.assertEqual(mm.decay_step(4.0, 10.0), (2.0, 9.0))
        finally:
            mm.CURVE_MODE = old

    def test_sanity_slow_tail_below_hit(self):
        # 慢轨低段每日减量必须小于一次命中给的加分，否则慢轨永远攒不起来
        self.assertLess(mm.SLOW_TAIL_STEP, mm.HIT_SLOW)

class IndexResetTest(unittest.TestCase):
    """回归用例（2026-12-09 豆包审查第 1 条）：重启/重建索引绝不能清零分数。"""

    def setUp(self):
        for d in (mm.CORE_DIR, mm.DAILY_DIR, mm.FUZZY_DIR, mm.ARCHIVE_DIR):
            for f in d.glob("*.txt"):
                f.unlink()
        mm._atomic_write_json(mm.INDEX_PATH, {"version": 2, "items": {}})

    def test_init_keeps_scores(self):
        p = mm.save_memory("周三考试很重要", ["考试"], False)
        rel = _rel_of(p)
        _patch_item(rel, fast=23.0, slow=11.0, hit_total=7, last_decay="2026-12-01")
        mm.init()
        item = mm._read_index()["items"][rel]
        self.assertAlmostEqual(item["fast"], 23.0, places=2)
        self.assertAlmostEqual(item["slow"], 11.0, places=2)
        self.assertEqual(item.get("hit_total"), 7)

    def test_rebuild_keeps_scores(self):
        p = mm.save_memory("周三考试很重要", ["考试"], False)
        rel = _rel_of(p)
        _patch_item(rel, fast=12.5, slow=6.5, hit_total=3, last_decay="2026-12-02")
        mm.rebuild_index()
        item = mm._read_index()["items"][rel]
        self.assertAlmostEqual(item["fast"], 12.5, places=2)
        self.assertAlmostEqual(item["slow"], 6.5, places=2)
        self.assertEqual(item.get("hit_total"), 3)

    def test_rebuild_still_sees_new_files(self):
        # 重建时新文件仍要能补进来（保留旧分数不能变成"不认新文件"）
        p = mm.save_memory("周三考试很重要", ["考试"], False)
        rel = _rel_of(p)
        data = mm._read_index()
        data["items"].pop(rel, None)          # 模拟索引里缺这一条
        mm._atomic_write_json(mm.INDEX_PATH, data)
        mm.rebuild_index()
        self.assertIn(rel, mm._read_index()["items"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
