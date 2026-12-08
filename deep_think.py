# -*- coding: utf-8 -*-
"""deep_think.py —— 「深度思考」开关：先打草稿，再照草稿说话（两段式）

打开后：主人的每条消息都走两段调用
  第一段：只列 2~3 条要点（不管语气）
  第二段：照要点、用助手自己的口气回一句
关掉后：和以前一样，一次调用。

为什么：小参数量的本地模型没有可用的思维链（大一点/推理型模型有，但更慢，
草稿还容易和人设缠在一起）。用两次调用模拟"打草稿"：先定内容，再定语气。
草稿只用于第二段，**不入记忆库**；成稿才走原来的保存流程。

命令（唯一一个）：单独发一个 & → 切换开/关（开了回「开」，关了回「关」）。
其它任何词都不当命令，正常聊天。

trace：每次两段式（或回退）写一行 JSON 到 deep_think_trace.jsonl，
字段 user / draft / final / secs / fallback；`mind_window.py` 读它实时显示。
"""
from __future__ import annotations

import datetime
import json
import logging
import os
import re
import time
from pathlib import Path

try:
    import config
    BOT = config.BOT_HOME
    NAME = config.ASSISTANT_NAME
except Exception:                                    # 单独拷走也能用，不强制依赖主程序
    BOT = Path(os.getenv("BOT_HOME") or (Path(__file__).resolve().parent / "data")).resolve()
    NAME = (os.getenv("ASSISTANT_NAME") or "YourAI").strip()

log = logging.getLogger(__name__)

STATE = Path(os.getenv("DEEP_THINK_STATE") or (BOT / "deep_think.json"))
TRACE = Path(os.getenv("DEEP_THINK_TRACE") or (BOT / "deep_think_trace.jsonl"))
TRACE_MAX_BYTES = 2_000_000          # 超过就轮转，别无限膨胀
LABELS = {True: "开", False: "关"}

_DRAFT_PROMPT = (
    "先别急着回答，也不要扮演角色。\n"
    "把你要回答的 2~3 条要点列出来，每条不超过 12 个字，一行一条，不要编号、不要语气词。\n"
    "对方说的：{user}"
)
_FINAL_PROMPT = (
    "用「{name}」的口气回他一句话（≤60 字，短句，可以有语气词）。\n"
    "参考下面的要点，但**别照抄、别分点、别提「要点」两个字**：\n{points}\n"
    "他说的是：{user}"
)


def _trace(user_text: str, draft: str, final: str, secs: float, fallback: bool = False):
    """把一次"思考→成稿"追加到 trace 文件（思维链窗口读它）。失败绝不影响聊天。"""
    try:
        if TRACE.exists() and TRACE.stat().st_size > TRACE_MAX_BYTES:
            os.replace(TRACE, TRACE.with_name(TRACE.name + ".1"))
        rec = {
            "at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "user": str(user_text or "")[:200],
            "draft": str(draft or "")[:500],
            "final": str(final or "")[:300],
            "secs": round(float(secs), 1),
            "fallback": bool(fallback),
            "on": is_on(),
        }
        with TRACE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception as e:
        log.warning("深度思考 trace 写入失败（忽略）：%s", e)


def _load() -> dict:
    try:
        d = json.loads(STATE.read_text(encoding="utf-8"))
        return {"on": bool(d.get("on"))}
    except Exception:
        return {"on": False}


def _save(d: dict) -> None:
    try:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE.with_name(STATE.name + ".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, STATE)
    except Exception as e:
        log.warning("深度思考状态写不进去：%s", e)


def is_on() -> bool:
    return bool(_load().get("on"))


def set_on(flag: bool) -> bool:
    _save({"on": bool(flag)})
    log.info("深度思考：%s", LABELS[bool(flag)])
    return bool(flag)


def handle_command(text: str):
    """主人只发一个「&」= 切换深度思考。其它任何话都不拦（会正常聊天）。

    只认单个 &：说「深度思考开」这种词会误伤正常聊天。
    返回：切换后的回话（就一个字）；不是 & 返回 None。
    """
    t = re.sub(r"[\s\u3000]", "", str(text or ""))
    if t != "&":
        return None
    on = set_on(not is_on())
    return "开" if on else "关"


def need_think(_text: str = "") -> bool:
    return is_on()


def two_stage(user_text: str, memory: str, call) -> str:
    """先草稿、再成稿。`call` 形如 router.generate_reply。

    两段都强制本地（allow_cloud=False），别让草稿偷偷花云端钱。
    每次运行写一条 trace（思维链窗口显示用）；草稿不落记忆库。
    """
    t0 = time.time()
    mem = str(memory or "")
    try:
        draft = (call(_DRAFT_PROMPT.format(user=user_text), mem,
                      allow_cloud=False, cloud_memory_context="") or "").strip()
        if not draft:
            log.info("深度思考：草稿为空，退回单段")
            final = call(user_text, mem, allow_cloud=False, cloud_memory_context="") or ""
            _trace(user_text, draft, final, time.time() - t0, fallback=True)
            return final
        log.info("深度思考：草稿 %d 字 → 成稿", len(draft))
        final = (call(_FINAL_PROMPT.format(points=draft, user=user_text, name=NAME), mem,
                      allow_cloud=False, cloud_memory_context="") or "").strip()
        out = final or draft
        _trace(user_text, draft, out, time.time() - t0)
        return out
    except Exception as e:
        log.warning("深度思考失败，退回单段：%s", e)
        final = call(user_text, mem, allow_cloud=False, cloud_memory_context="") or ""
        _trace(user_text, "", final, time.time() - t0, fallback=True)
        return final
