# -*- coding: utf-8 -*-
"""consolidate.py —— 夜间记忆巩固（默认只出报告，不动原文）

做法：读记忆 TXT，用二元组 Jaccard 找「近重复簇」，每个簇保留最长的一条。

安全设计：
  · 默认 dry-run：只读，写一份报告，不改任何记忆；
  · 加 --go 才把重复项改名成 `xxx.txt.dup`（相当于下架，正文还在，改名即可回滚）；
  · 保护集不参与合并：情绪高 / 含决策·承诺·身份类关键词 / 两条 tag 交集为空；
  · 每次 --go 都写一份清单 JSON（dropped / kept / cluster / at），可人工回滚。

用法：
  python consolidate.py                 # 出报告（默认）
  python consolidate.py --go            # 真下架重复项
  python consolidate.py --threshold 0.55
  python consolidate.py --dirs Mem_Daily,Mem_Fuzzy

环境变量：
  BOT_HOME / MEM_DIR   记忆根目录，默认本文件旁边的 data/
  CONSOLIDATE_OUT      报告输出目录，默认记忆根目录
"""
import argparse
import datetime
import json
import os
import re
import sys
from pathlib import Path

try:
    import config
    BOT = config.BOT_HOME
except Exception:
    BOT = Path(os.getenv("BOT_HOME") or (Path(__file__).resolve().parent / "data")).resolve()

MEM_DIR = Path(os.getenv("MEM_DIR") or BOT)
OUT_DIR = Path(os.getenv("CONSOLIDATE_OUT") or MEM_DIR)
DEFAULT_DIRS = ("Mem_Daily", "Mem_Fuzzy")
TAG_RE = re.compile(r"^#\s*tags:\s*(.+)$", re.M)
# 2026-12-09：保护词表收窄。以前 EMO_KW 含「喜欢 / 重要 / 记住 / 别忘」这类高频词，
#   实测把绝大多数记忆都判成「必须保护」，几乎不合（豆包审查第 4 条）。
#   现在：情绪只留真正的强情绪；「重要/记住/别忘」这类泛化提醒不算保护；
#   承诺/身份/健康/账号这类不可再生的才保护。
EMO_KW = ("生气", "难过", "开心", "害怕", "哭", "骂", "讨厌")
KEEP_KW = ("决定", "答应", "承诺", "以后不", "再也不", "生日", "名字", "身份",
           "密码", "医院", "药", "过敏", "钥匙")


def bigrams(s):
    s = re.sub(r"[\s\W_]+", "", s.lower())
    return {s[i:i + 2] for i in range(len(s) - 1)} or {s}


def jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _tag_dirs(extra):
    """默认扫日常/模糊两层；找不到就退回记忆根目录。"""
    if extra:
        return [d if d.is_absolute() else (MEM_DIR / d) for d in extra]
    dirs = [MEM_DIR / d for d in DEFAULT_DIRS if (MEM_DIR / d).is_dir()]
    return dirs or [MEM_DIR]


def load(dirs):
    items = []
    seen = set()
    for d in dirs:
        for p in sorted(Path(d).glob("mem_*.txt")):
            if p in seen:
                continue
            seen.add(p)
            try:
                raw = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            m = TAG_RE.search(raw)
            tags = set(t.strip() for t in (m.group(1).split(",") if m else []) if t.strip())
            if "\n---\n" in raw:
                body = raw.split("\n---\n", 1)[1]
            else:
                body = "\n".join(ln for ln in raw.splitlines() if not ln.startswith("#")).strip()
            body = body.strip()
            if not body:
                continue
            items.append({"path": p, "name": p.name, "tags": tags,
                          "body": body, "bg": bigrams(body)})
    return items


def protected(it):
    t = it["body"]
    return any(k in t for k in EMO_KW) or any(k in t for k in KEEP_KW)


def cluster(items, threshold):
    """并查集：jaccard >= threshold 且 tag 相交 且 至少一条非保护。"""
    parent = list(range(len(items)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i, j):
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri

    n = len(items)
    for i in range(n):
        for j in range(i + 1, n):
            a, b = items[i], items[j]
            if a["tags"] and b["tags"] and not (a["tags"] & b["tags"]):
                continue
            if jaccard(a["bg"], b["bg"]) >= threshold:
                if protected(a) and protected(b):
                    continue
                union(i, j)

    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    return [g for g in groups.values() if len(g) > 1]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--threshold", type=float, default=0.60)
    ap.add_argument("--go", action="store_true")
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--dirs", default="", help="只扫这些子目录，逗号分隔；默认 Mem_Daily,Mem_Fuzzy")
    ap.add_argument("--out", default=str(OUT_DIR))
    a = ap.parse_args(argv)

    dirs = _tag_dirs([x for x in a.dirs.split(",") if x.strip()] if a.dirs else [])
    out_dir = Path(a.out)
    items = load(dirs)
    groups = cluster(items, a.threshold)
    groups.sort(key=len, reverse=True)

    today = datetime.date.today().isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = [
        "# 记忆巩固报告 · %s" % today,
        "",
        "- 扫描目录：%s" % "、".join(str(d) for d in dirs),
        "- 总条目：**%d**" % len(items),
        "- 相似阈值：%.2f（二元组 Jaccard）" % a.threshold,
        "- 找到近重复簇：**%d** 个，涉及 **%d** 条" % (len(groups), sum(len(g) for g in groups)),
        "- 模式：%s" % ("已下架重复项（--go）" if a.go else "**只出报告，未动原文**"),
        "",
        "## 簇明细（前 %d 个）" % a.top,
        "",
    ]

    manifest = []
    for gi, g in enumerate(groups[:a.top], 1):
        members = [items[i] for i in g]
        canonical = max(members, key=lambda x: len(x["body"]))    # 保留最长的一条
        lines.append("### 簇 %d（%d 条）" % (gi, len(members)))
        lines.append("")
        lines.append("保留：`%s` — %s" % (canonical["name"], canonical["body"][:60]))
        lines.append("")
        for m in members:
            if m is canonical:
                continue
            mark = "⛔" if protected(m) else "❌"
            lines.append("%s `%s` — %s" % (mark, m["name"], m["body"][:60]))
            if a.go and not protected(m):
                # 2026-12-09：同一天重跑 / 之前留下过同名 .dup 时，
                #   rename 会抛 FileExistsError 把整个 --go 中断（后面的清单也不全）。
                #   现在撞名就加序号，绝不因为一条撞名放弃整批。
                dup = m["path"].with_suffix(".txt.dup")
                n = 1
                while dup.exists():
                    dup = m["path"].with_suffix(".txt.dup.%d" % n)
                    n += 1
                m["path"].rename(dup)
                manifest.append({"dropped": m["name"], "kept": canonical["name"],
                                 "cluster": gi, "at": today})
        lines.append("")

    report = out_dir / ("consolidate-%s.md" % today)
    report.write_text("\n".join(lines), encoding="utf-8")

    if manifest:
        mf = out_dir / ("consolidate-%s.json" % today)
        mf.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    print("报告:", report)
    print("簇数: %d  涉及 %d 条" % (len(groups), sum(len(g) for g in groups)))
    if a.go:
        print("已下架: %d 条（改名 .txt.dup，回滚：去掉 .dup 即可）" % len(manifest))
    else:
        print("（dry-run，原文没动；加 --go 才真正下架）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
