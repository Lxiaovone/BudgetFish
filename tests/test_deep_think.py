# -*- coding: utf-8 -*-
"""深度思考（两段式 + trace）的测试。"""
import json
import os
import tempfile
import unittest
from pathlib import Path

HOME = tempfile.mkdtemp(prefix="oss_deepthink_")
os.environ["BOT_HOME"] = HOME
os.environ["PLATFORM"] = "console"
os.environ["DEEP_THINK_STATE"] = str(Path(HOME) / "deep_think.json")
os.environ["DEEP_THINK_TRACE"] = str(Path(HOME) / "deep_think_trace.jsonl")

import deep_think  # noqa: E402
import main  # noqa: E402


def _read_traces():
    p = Path(os.environ["DEEP_THINK_TRACE"])
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


class DeepThinkTest(unittest.TestCase):
    def setUp(self):
        deep_think.set_on(False)
        p = Path(os.environ["DEEP_THINK_TRACE"])
        if p.exists():
            p.unlink()

    def test_toggle_command(self):
        self.assertFalse(deep_think.is_on())
        self.assertEqual(main._generate_for("&", True), "开")
        self.assertTrue(deep_think.is_on())
        self.assertEqual(main._generate_for("&", True), "关")
        self.assertFalse(deep_think.is_on())
        # 普通话不被当成命令
        self.assertIsNone(deep_think.handle_command("今天吃啥"))
        self.assertFalse(deep_think.need_think("今天吃啥"))

    def test_two_stage_draft_then_final_and_trace(self):
        deep_think.set_on(True)
        calls = []

        def fake(prompt, memory, allow_cloud=True, cloud_memory_context=None):
            calls.append((prompt, memory, allow_cloud))
            if "先别急着回答" in prompt:
                return "先确认时间\n再给方案"
            return "好呀，那就这么办。"

        out = deep_think.two_stage("周末去哪玩", "一条旧记忆", fake)
        self.assertEqual(out, "好呀，那就这么办。")
        self.assertEqual(len(calls), 2, "两段式必须调用两次")
        self.assertTrue(all(c[2] is False for c in calls), "两段都必须强制本地，不许走云端")
        self.assertIn("一条旧记忆", calls[0][1])
        traces = _read_traces()
        self.assertEqual(len(traces), 1)
        self.assertIn("先确认时间", traces[0]["draft"])
        self.assertEqual(traces[0]["final"], "好呀，那就这么办。")
        self.assertFalse(traces[0]["fallback"])

    def test_empty_draft_falls_back_to_one_shot(self):
        deep_think.set_on(True)
        calls = []

        def fake(prompt, memory, allow_cloud=True, cloud_memory_context=None):
            calls.append(prompt)
            return "" if "先别急着回答" in prompt else "直接回答。"

        out = deep_think.two_stage("随便聊聊", "", fake)
        self.assertEqual(out, "直接回答。")
        self.assertEqual(len(calls), 2)
        traces = _read_traces()
        self.assertEqual(len(traces), 1)
        self.assertTrue(traces[0]["fallback"])
        self.assertEqual(_read_traces()[0]["user"], "随便聊聊")


if __name__ == "__main__":
    unittest.main()
