# -*- coding: utf-8 -*-
"""consolidate 的验收：dry-run 只出报告；--go 才下架重复项且保护集不动。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "consolidate.py"

MEM_A = "用户：下周三考高数\n助手：知道了，下周三高数考试，带计算器。"
MEM_B = MEM_A + "\n助手：复习重点也看过了，下周三高数考试。"
MEM_C = "用户：下周三考高数\n助手：这件事很重要，考高数。密码是 123456。"


class ConsolidateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="oss_consolidate_"))
        self.mem = self.tmp / "Mem_Daily"
        self.mem.mkdir()
        self.out = self.tmp / "out"
        self._write("mem_001.txt", MEM_A, "考试, 高数")
        self._write("mem_002.txt", MEM_B, "考试, 高数")
        # 2026-12-09：保护词表收窄后「重要」不再算保护，改用真正不可再生的「密码」
        self._write("mem_003.txt", MEM_C, "考试, 高数")     # MEM_C 现含「密码」→ 保护集
        self._write("mem_004.txt", "用户：今天吃了面\n助手：好。", "吃饭")

    def _write(self, name, body, tags):
        (self.mem / name).write_text(
            "# tags: %s\n# created: 2026-12-08T10:00:00\n# tier: daily\n---\n%s\n" % (tags, body),
            encoding="utf-8")

    def _run(self, *args):
        env = dict(os.environ)
        env["BOT_HOME"] = str(self.tmp)
        return subprocess.run([sys.executable, str(SCRIPT), "--threshold", "0.3",
                               "--out", str(self.out), *args],
                              env=env, capture_output=True, text=True, encoding="utf-8")

    def test_dry_run_does_not_touch_files(self):
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(any(self.out.glob("consolidate-*.md")))
        self.assertEqual(len(list(self.mem.glob("mem_*.txt"))), 4)
        self.assertEqual(len(list(self.mem.glob("*.dup"))), 0)
        report = next(self.out.glob("consolidate-*.md")).read_text(encoding="utf-8")
        self.assertIn("只出报告，未动原文", report)

    def test_go_renames_duplicates_but_keeps_protected(self):
        r = self._run("--go")
        self.assertEqual(r.returncode, 0, r.stderr)
        names = {p.name for p in self.mem.glob("mem_*.txt")}
        self.assertIn("mem_002.txt", names, "最长的一条应保留")
        self.assertNotIn("mem_001.txt", names, "重复项应被下架为 .dup")
        self.assertIn("mem_003.txt", names, "保护集不参与合并")
        self.assertEqual(len(list(self.mem.glob("*.dup"))), 1)
        manifests = list(self.out.glob("consolidate-*.json"))
        self.assertEqual(len(manifests), 1)
        data = json.loads(manifests[0].read_text(encoding="utf-8"))
        self.assertEqual(data[0]["dropped"], "mem_001.txt")
        self.assertEqual(data[0]["kept"], "mem_002.txt")

    def test_unrelated_tags_not_clustered(self):
        r = self._run()
        report = next(self.out.glob("consolidate-*.md")).read_text(encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("mem_004.txt", report)


if __name__ == "__main__":
    unittest.main()
