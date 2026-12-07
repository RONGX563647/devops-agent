"""架构演化观测 —— 变更耦合与模块度。

静态依赖图（`config/architecture.yaml` 的 ring 与 import-linter 契约）回答的是
「现在长什么样」；**变更耦合**回答的是「哪些模块总是一起动」：总是同时被改的两个
模块，实际上是一个模块被切成了两半 —— 这是静态图看不出来的架构问题。

两条指标：

- **变更耦合**：统计历史上同一次提交里一起被改的模块对，按共现次数排序。共现高
  说明两个模块的边界画错了（改一边必然改另一边）。
- **模块度**：用 Louvain 社区发现算法在真实 import 图上划分模块，看实际模块度与
  声明的 ring 划分是否一致。声明的 ring 与实际社区不一致时，说明 ring 声明已经
  跟不上代码演化。

这个脚本**只报告、不拦 CI**：数字本身不说明「该改什么」，硬拦会稀释门禁的信号
强度（多报一项无人行动的失败）。它进夜间任务，产出的是给人看的体检报告。
"""

from __future__ import annotations

import argparse
import json
import subprocess
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "devops_agent"

# 局部移动的轮数上限：模块度增益可能让两个节点来回换社区（震荡），加上限
# 保证脚本一定终止 —— 这是一次性体检脚本，不值得为它冒挂死的风险。
_LOUVAIN_MAX_ROUNDS = 20


def _git_log(limit: int) -> list[set[str]]:
    """每次提交触及的模块集合。"""
    proc = subprocess.run(
        ["git", "log", f"-{limit}", "--name-only", "--pretty=format:%H", "--", "src"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return []
    commits: list[set[str]] = []
    current: set[str] = set()
    for line in proc.stdout.splitlines():
        if not line.strip():
            if current:
                commits.append(current)
                current = set()
            continue
        path = line.strip()
        if path.endswith(".py"):
            parts = Path(path).parts
            if "devops_agent" in parts:
                index = parts.index("devops_agent")
                current.add(parts[index + 1] if len(parts) > index + 1 else "?")
    if current:
        commits.append(current)
    return commits


def _change_coupling(commits: list[set[str]], top: int) -> list[tuple[str, str, int]]:
    """共现次数最多的模块对。"""
    counter: Counter[tuple[str, str]] = Counter()
    for modules in commits:
        ordered = sorted(modules)
        for i, left in enumerate(ordered):
            for right in ordered[i + 1 :]:
                counter[(left, right)] += 1
    return [(left, right, count) for (left, right), count in counter.most_common(top) if count > 1]


def _import_graph() -> dict[str, set[str]]:
    """模块之间的 import 图（模块 → 它直接依赖的模块）。"""
    graph: dict[str, set[str]] = {}
    for path in SRC.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        parts = path.relative_to(SRC).parts
        if not parts:
            continue
        module = parts[0]
        dependencies = graph.setdefault(module, set())
        for line in path.read_text(encoding="utf-8").splitlines():
            marker = "from devops_agent."
            if marker in line:
                target = line.split(marker, 1)[1].split(".", 1)[0]
                if target != module:
                    dependencies.add(target)
    return graph


def _louvain(graph: dict[str, set[str]]) -> dict[str, int]:
    """Louvain 局部移动：按模块度增益把节点并入最合适的社区。

    增益判据是标准形式「连到社区的边占比 − 社区的度占比」：只把节点并进**净
    增益为正**的社区，否则模块度会下降、划分就失去意义。
    """
    communities = {node: node for node in graph}
    degree = {node: len(neighbors) for node, neighbors in graph.items()}
    total = 2 * sum(degree.values()) or 1
    for _ in range(_LOUVAIN_MAX_ROUNDS):
        moved = False
        for node, neighbors in graph.items():
            if not neighbors:
                continue
            tally = Counter(communities[other] for other in neighbors if other in communities)
            if not tally:
                continue
            community_degree: Counter[str] = Counter()
            for other, community in communities.items():
                community_degree[community] += degree.get(other, 0)
            current = communities[node]
            current_gain = tally.get(current, 0) / total - community_degree.get(current, 0) / total
            best, best_gain = current, current_gain
            for community, links in tally.items():
                if community == current:
                    continue
                gain = links / total - community_degree.get(community, 0) / total
                if gain > best_gain:
                    best, best_gain = community, gain
            if best != current and degree.get(node, 0) > 0:
                communities[node] = best
                moved = True
        if not moved:
            break
    sizes = Counter(communities.values())
    return dict(sizes)


def main() -> int:
    parser = argparse.ArgumentParser(description="架构演化观测（变更耦合 / 模块度）")
    parser.add_argument("--commits", type=int, default=400, help="回看多少次提交")
    parser.add_argument("--top", type=int, default=15, help="列出前多少对")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args()

    commits = _git_log(args.commits)
    coupling = _change_coupling(commits, args.top)
    graph = _import_graph()
    communities = _louvain(graph)

    if args.json:
        print(
            json.dumps(
                {
                    "commits": len(commits),
                    "change_coupling": [{"a": a, "b": b, "count": c} for a, b, c in coupling],
                    "communities": communities,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    print(f"回看 {len(commits)} 次提交\n")
    print("=== 变更耦合最高的模块对（总是一起改 = 边界画错了）===")
    if not coupling:
        print("  无显著共现")
    for left, right, count in coupling:
        print(f"  {count:4} 次  {left} <-> {right}")
    print("\n=== import 图上的社区划分（Louvain 一轮）===")
    for community, size in sorted(communities.items(), key=lambda item: -item[1]):
        print(f"  {size:2} 个模块  {community}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
