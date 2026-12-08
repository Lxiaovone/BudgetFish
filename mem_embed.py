#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mem_embed.py —— 记忆的语义层（可选）：本地 embedding + 余弦召回

为什么要有这一层
----------------
原来召回只有标签 + 正文 bigram 两道闸。同一件事换个说法，两道闸都可能过不去。
这里加一层向量：写入时把正文压成一个向量存本地，召回时按余弦取近的。

铁律
----
1. **默认纯本地**：走 Ollama 的 `/api/embeddings`，不出网、不花钱；
   也可以显式配一个 OpenAI 兼容的 embedding 接口（`EMBED_PROVIDER=openai`）。
2. **不拖慢主流程**：取不到向量就静默降级（返回 None），召回退回标签 + bigram。
3. **向量库独立文件**：`memory_vectors.json`，不塞进 `tag_index.json`（那个每轮都在写）。
   存 float32 + base64；没装 numpy 也能跑，只是慢一点。
4. 只读不删：`prune()` 只清「实体已经不在」的向量。

环境变量（都可不填）：
  EMBED_PROVIDER   ollama（默认）| openai | auto
  OLLAMA_BASE      http://127.0.0.1:11434
  EMBED_MODEL      nomic-embed-text
  EMBED_API_BASE   仅 openai 用，例：https://api.example.com/v1
  EMBED_API_KEY    仅 openai 用
  EMBED_TIMEOUT    请求超时秒数，默认 12
"""
from __future__ import annotations

import base64
import json
import os
import threading
import time
import urllib.request
from pathlib import Path

try:
    import numpy as np
except Exception:                                   # 没 numpy 也能跑，只是慢
    np = None

OLLAMA_BASE = (os.getenv("OLLAMA_BASE") or "http://127.0.0.1:11434").rstrip("/")
EMBED_MODEL = (os.getenv("EMBED_MODEL") or "nomic-embed-text").strip()
EMBED_TIMEOUT = float(os.getenv("EMBED_TIMEOUT") or "12")
MAX_CHARS = 1000                                    # 一条记忆喂进去的正文上限

EMBED_PROVIDER = (os.getenv("EMBED_PROVIDER") or "ollama").strip().lower()
EMBED_API_BASE = (os.getenv("EMBED_API_BASE") or "").rstrip("/")
EMBED_API_KEY = (os.getenv("EMBED_API_KEY") or "").strip()


def _post_json(url: str, payload: dict, headers=None) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **(headers or {})}, method="POST")
    with urllib.request.urlopen(req, timeout=EMBED_TIMEOUT) as r:
        return json.loads(r.read().decode("utf-8"))


def _as_vec(values):
    if not values:
        return None
    return np.asarray(values, dtype="float32") if np is not None else [float(x) for x in values]


def _remote_embed(text: str):
    if not (EMBED_API_BASE and EMBED_API_KEY):
        return None
    data = _post_json(EMBED_API_BASE + "/embeddings",
                      {"model": EMBED_MODEL, "input": text[:MAX_CHARS]},
                      {"Authorization": "Bearer " + EMBED_API_KEY})
    vec = ((data.get("data") or [{}])[0] or {}).get("embedding")
    return _as_vec(vec)


def _local_embed(text: str):
    try:
        d = _post_json(OLLAMA_BASE + "/api/embeddings",
                       {"model": EMBED_MODEL, "prompt": text[:MAX_CHARS]})
        return _as_vec(d.get("embedding"))
    except Exception:
        return None


def _ollama_models() -> set:
    try:
        with urllib.request.urlopen(OLLAMA_BASE + "/api/tags", timeout=3) as r:
            tags = json.loads(r.read().decode("utf-8"))
        return {str(m.get("name") or "") for m in (tags.get("models") or [])}
    except Exception:
        return set()


def available() -> bool:
    """能用吗：本地有模型 → True；否则看 openai 兼容通道的 key 在不在。"""
    if EMBED_PROVIDER in ("auto", "ollama", "local"):
        names = _ollama_models()
        if any(EMBED_MODEL.split(":")[0] in n for n in names):
            return True
        if EMBED_PROVIDER != "auto":
            return False
    if EMBED_PROVIDER in ("auto", "openai"):
        return bool(EMBED_API_BASE and EMBED_API_KEY)
    return False


def active_model() -> str:
    """实际在用的模型名（写进向量库，换模型就作废旧向量）。"""
    if EMBED_PROVIDER == "openai":
        return "openai:" + EMBED_MODEL
    if any(EMBED_MODEL.split(":")[0] in n for n in _ollama_models()):
        return EMBED_MODEL
    return "openai:" + EMBED_MODEL if (EMBED_API_BASE and EMBED_API_KEY) else EMBED_MODEL


def embed_text(text: str):
    """一句话 → float32 向量。先按 EMBED_PROVIDER 走，失败就换另一条道；全失败返回 None。"""
    t = str(text or "").strip()
    if not t:
        return None
    if EMBED_PROVIDER == "openai":
        return _remote_embed(t)
    if EMBED_PROVIDER in ("ollama", "local"):
        return _local_embed(t)
    v = _remote_embed(t)                # auto：远程优先，本地兜底
    return v if v is not None else _local_embed(t)


def cosine(a, b) -> float:
    if a is None or b is None:
        return 0.0
    if np is not None:
        na = float(np.linalg.norm(a))
        nb = float(np.linalg.norm(b))
        if na <= 1e-9 or nb <= 1e-9:
            return 0.0
        return float(np.dot(a, b) / (na * nb))
    dot = sum(float(x) * float(y) for x, y in zip(a, b))
    na = sum(float(x) * float(x) for x in a) ** 0.5
    nb = sum(float(y) * float(y) for y in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


class VectorIndex:
    """一份「记忆路径 → 向量」的本地库。线程安全。"""

    def __init__(self, path: Path, model: str = ""):
        self.path = Path(path)
        self.model = model or active_model()
        self._lock = threading.RLock()
        self._vec: dict[str, object] = {}
        self._mat = None          # 惰性拼矩阵
        self._dirty = False
        self._last_save = 0.0
        self._load()

    # ---------------- 落盘 ----------------
    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except Exception:
            return
        if not isinstance(raw, dict):
            return
        items = raw.get("items")
        if not isinstance(items, dict):
            return
        for k, b64 in items.items():
            v = self._decode(b64)
            if v is not None:
                self._vec[str(k)] = v
        self._mat = None

    @staticmethod
    def _decode(b64):
        try:
            buf = base64.b64decode(str(b64))
            if np is not None:
                return np.frombuffer(buf, dtype="float32")
            return list(memoryview(buf).cast("f"))
        except Exception:
            return None

    @staticmethod
    def _encode(v) -> str:
        if np is not None:
            return base64.b64encode(np.asarray(v, dtype="float32").tobytes()).decode("ascii")
        import array
        return base64.b64encode(array.array("f", [float(x) for x in v]).tobytes()).decode("ascii")

    def save(self) -> bool:
        with self._lock:
            if not self._dirty:
                return False
            payload = {"model": self.model, "dim": self.dim(),
                       "items": {k: self._encode(v) for k, v in self._vec.items()}}
            tmp = self.path.with_name(self.path.name + ".tmp")
            try:
                tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, self.path)
            except OSError:
                return False
            self._dirty = False
            self._last_save = time.time()
            return True

    def maybe_save(self, interval: float = 60.0, force: bool = False) -> bool:
        """节流落盘：记忆写一条就落一次会白搓一个 JSON，没意义。"""
        with self._lock:
            if not self._dirty:
                return False
            if not force and (time.time() - self._last_save) < float(interval):
                return False
        return self.save()

    # ---------------- 增删查 ----------------
    def dim(self) -> int:
        for v in self._vec.values():
            return int(len(v))
        return 0

    def __len__(self) -> int:
        return len(self._vec)

    def __contains__(self, target: str) -> bool:
        return str(target) in self._vec

    def get(self, target: str):
        return self._vec.get(str(target))

    def add(self, target: str, vec) -> None:
        """加一条向量。维度跟库里现有的一致才收——两条通道维度不同，混进来会把库搅坏。"""
        if vec is None:
            return
        with self._lock:
            cur = self.dim()
            if cur and int(len(vec)) != cur:
                return
            self._vec[str(target)] = vec
            self._dirty = True
            self._mat = None

    def prune(self, alive: set) -> int:
        with self._lock:
            gone = [k for k in self._vec if k not in alive]
            for k in gone:
                self._vec.pop(k, None)
            if gone:
                self._dirty = True
                self._mat = None
            return len(gone)

    def _matrix(self):
        if np is None:
            return None
        if self._mat is None and self._vec:
            keys = list(self._vec)
            try:
                m = np.vstack([np.asarray(self._vec[k], dtype="float32") for k in keys])
                norm = np.linalg.norm(m, axis=1, keepdims=True)
                norm[norm < 1e-9] = 1.0
                self._mat = (keys, m / norm)
            except Exception:
                self._mat = None
        return self._mat

    def search(self, qvec, top: int = 8, floor: float = 0.0) -> list:
        """返回 [(相似度, 记忆路径)]，按相似度降序。取不到/没库就空列表。"""
        if qvec is None or not self._vec:
            return []
        qdim = int(len(qvec))
        if np is not None:
            mat = self._matrix()
            if not mat:
                return []
            keys, m = mat
            if int(m.shape[1]) != qdim:                # 换过模型 → 维度对不上，宁可不用
                return []
            q = np.asarray(qvec, dtype="float32")
            nq = float(np.linalg.norm(q))
            if nq <= 1e-9:
                return []
            sims = m @ (q / nq)
            idx = np.argsort(-sims)[:max(1, int(top) * 3)]
            out = [(float(sims[i]), keys[i]) for i in idx if float(sims[i]) >= floor]
            return out[: max(1, int(top))]
        scored = [(cosine(qvec, v), k) for k, v in self._vec.items()]
        scored.sort(reverse=True)
        return [(s, k) for s, k in scored[: max(1, int(top))] if s >= floor]


def build_missing(index: VectorIndex, pairs, limit=None) -> int:
    """把还没有向量的实体补齐（写进 index，不落盘；调用方决定何时 save）。

    pairs: 可迭代的 (记忆路径, 正文) 对。
    """
    if not available():
        return 0
    todo = []
    for key, body in pairs:
        if str(key) in index:
            continue
        body = str(body or "").strip()
        if body:
            todo.append((str(key), body))
    if limit:
        todo = todo[:int(limit)]
    n = 0
    for key, body in todo:
        v = embed_text(body)
        if v is not None:
            index.add(key, v)
            n += 1
    return n


if __name__ == "__main__":  # pragma: no cover
    print("provider:", EMBED_PROVIDER, "ollama:", OLLAMA_BASE,
          "model:", EMBED_MODEL, "available:", available())
    v = embed_text("今天下午去吃饭，吃了酸辣粉")
    print("embed dim:", None if v is None else len(v))
