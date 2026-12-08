# -*- coding: utf-8 -*-
"""mind_window.py —— 实时看「深度思考模式」的打草稿过程（零依赖 tkinter）

读两个文件（只读，绝不影响机器人）：
  deep_think.json        开关状态
  deep_think_trace.jsonl 每次思考的记录（user / draft / final / 耗时）

每 2 秒刷新一次，新记录自动滚到底。窗口关了不影响任何后台进程。
运行：python mind_window.py
"""
import json
import os
import tkinter as tk
from pathlib import Path
from tkinter import ttk

try:
    import config
    BOT = config.BOT_HOME
except Exception:
    BOT = Path(os.getenv("BOT_HOME") or (Path(__file__).resolve().parent / "data")).resolve()

STATE = Path(os.getenv("DEEP_THINK_STATE") or (BOT / "deep_think.json"))
TRACE = Path(os.getenv("DEEP_THINK_TRACE") or (BOT / "deep_think_trace.jsonl"))
MAX_SHOW = 40          # 窗口里最多显示最近 40 条
REFRESH_MS = 2000

BG = "#1e1f24"
FG = "#d8d8d8"
DIM = "#8a8f98"
USER_BG = "#2a2430"
DRAFT_BG = "#232630"
FINAL_BG = "#1f2a23"

_FONT = "Microsoft YaHei UI"


def load_state() -> bool:
    try:
        return bool(json.loads(STATE.read_text(encoding="utf-8")).get("on"))
    except Exception:
        return False


def load_traces():
    out = []
    try:
        for line in TRACE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except Exception:
                continue
    except FileNotFoundError:
        pass
    except Exception:
        pass
    return out[-MAX_SHOW:]


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("深度思考 · 思维链")
        root.geometry("760x640")
        root.configure(bg=BG)

        top = ttk.Frame(root)
        top.pack(fill="x", padx=10, pady=(8, 2))
        self.status = tk.Label(top, text="", bg=BG, fg=FG, font=(_FONT, 11, "bold"), anchor="w")
        self.status.pack(side="left")
        self.hint = tk.Label(top, text="发「&」切换开关", bg=BG, fg=DIM,
                             font=(_FONT, 9), anchor="e")
        self.hint.pack(side="right")

        bar = ttk.Frame(root)
        bar.pack(fill="x", padx=10, pady=(0, 6))
        tk.Button(bar, text="清屏", bg="#2c2f38", fg=FG, relief="flat", padx=10,
                  font=(_FONT, 9), command=self.clear_view).pack(side="right")
        tk.Button(bar, text="刷新", bg="#2c2f38", fg=FG, relief="flat", padx=10,
                  font=(_FONT, 9), command=self.refresh).pack(side="right", padx=(0, 6))

        self.text = tk.Text(root, bg=BG, fg=FG, relief="flat", wrap="word",
                            font=(_FONT, 10), padx=12, pady=8,
                            insertbackground=FG, state="disabled")
        self.text.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        self.text.tag_configure("t_at", foreground=DIM, font=(_FONT, 9))
        self.text.tag_configure("t_user", foreground="#c9b1ff", background=USER_BG)
        self.text.tag_configure("t_draft", foreground="#a8c5ff", background=DRAFT_BG)
        self.text.tag_configure("t_final", foreground="#9ece6a", background=FINAL_BG)
        self.text.tag_configure("t_lbl", foreground=DIM, font=(_FONT, 9))

        self._shown = -1
        self._cleared_upto = 0
        self.refresh()
        root.after(REFRESH_MS, self._tick)

    def clear_view(self):
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")
        self._shown = len(load_traces()) + self._cleared_upto

    def _tick(self):
        self.refresh()
        self.root.after(REFRESH_MS, self._tick)

    def refresh(self):
        on = load_state()
        traces = load_traces()
        total = self._cleared_upto + len(traces)
        self.status.config(
            text=("● 深度思考：开" if on else "○ 深度思考：关"),
            fg=("#9ece6a" if on else DIM),
        )
        if total == self._shown:
            return
        new = traces[self._shown - self._cleared_upto:] if self._shown >= 0 else traces
        self._shown = total
        self.text.configure(state="normal")
        for r in new:
            at = r.get("at", "?")
            secs = r.get("secs", "?")
            fb = r.get("fallback")
            head = "%s · %ss" % (at, secs) + ("（草稿失败，退回单段）" if fb else "")
            self.text.insert("end", head + "\n", "t_at")
            self.text.insert("end", " 你说：", "t_lbl")
            self.text.insert("end", (r.get("user") or "").strip() + "\n", "t_user")
            draft = (r.get("draft") or "").strip()
            if draft:
                self.text.insert("end", " 草稿：", "t_lbl")
                self.text.insert("end", draft.replace("\n", " / ") + "\n", "t_draft")
            self.text.insert("end", " 回复：", "t_lbl")
            self.text.insert("end", (r.get("final") or "（空）").strip() + "\n", "t_final")
            self.text.insert("end", "─" * 46 + "\n", "t_at")
        self.text.configure(state="disabled")
        self.text.see("end")


def main():
    root = tk.Tk()
    try:
        ttk.Style().theme_use("clam")
    except Exception:
        pass
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
